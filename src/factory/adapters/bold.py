"""Step 11: the BOLD (Liquity v2) adapter - three CDP branches, one common schema.

BOLD is archetype #1 as LUSD is, three times over: each branch is its own trove system
(TroveManager, Stability Pool, ActivePool, DefaultPool, price feed) on one collateral,
and the CollateralRegistry routes redemptions across them (BOLD sheet; P-11.06, P-11.09).
Reuses LUSD's read shapes - closure from signed roots, trove array enumeration, the
`fetchPrice()` eth_call simulation, absence reads for the admin surface - with a branch
loop and an interest-aware debt read (DET-03: BOLD has interest, so there is no
`interest_absence` read).
"""

from __future__ import annotations

import hashlib
import json
import pathlib
from decimal import Decimal

from eth_utils import function_signature_to_4byte_selector

from factory.adapters.lusd import ABSENT_SELECTORS, EIP1967_ADMIN, EIP1967_IMPL, POWERS
from factory.config import sell_side_for
from factory.discovery import (
    AssemblyStopFromDiscovery,
    build_pool_rows,
    catalog_get,
    last_run_ratios,
)
from factory.feeds import condition_from_row
from factory.logbook import is_first_run, load_prior
from factory.offvenue import read_share
from factory.provenance import AbsenceRead, AnalystSupplied, ContractRead
from factory.rpc import Call
from factory.schema import (
    AdminRow,
    Branch,
    BranchedBlock,
    Bridge,
    Bundle,
    CollateralNode,
    Counts,
    FirstRunLiterals,
    Header,
    Market,
    OracleRow,
    PositionCompleteness,
    RedemptionPath,
    StabilizerBlock,
    Supply,
)

_BUNDLES = pathlib.Path("out/bundles")
AR_ROOTS = ("addresses_registry_weth", "addresses_registry_wsteth", "addresses_registry_reth")
# LatestTroveData / LatestBatchData: static structs, decoded as their words
TROVE_DATA = ("uint256",) * 10     # entireDebt, entireColl, redistDebt, redistColl,
#   accruedInterest, recordedDebt, annualRate, weightedRecordedDebt, batchFee, lastAdj
BATCH_DATA = ("uint256",) * 12     # totalDebtShares, entireDebtWithoutRedist, entireColl,
#   accruedInterest, recordedDebt, annualRate, weighted, annualFee, accruedFee, ...
TROVE = ("uint256", "uint256", "uint256", "uint8", "uint64", "uint64", "uint64",
         "uint256", "address", "uint256")
RD = ("uint80", "int256", "uint256", "uint256", "uint80")
ORACLE = ("address", "uint256", "uint8")             # aggregator, stalenessThreshold, decimals
ACTIVE, ZOMBIE = 1, 4
ZERO = "0x" + "0" * 40
# the market feed each branch's signed oracle row names (BOLD sheet, Oracle feed table)
PRIMARY_ORACLE = {"WETH": "ethUsdOracle()", "wstETH": "stEthUsdOracle()",
                  "rETH": "rEthEthOracle()"}
CANONICAL_RATE = {"wstETH": "stEthPerToken()", "rETH": "getExchangeRate()"}
COMPLETENESS = Decimal("1e-9")                      # DET-82's bound


class BoldAdapterStop(Exception):
    """`run.py` re-raises as `AssemblyStop`."""


def _cr(contract: str, fn: str, block: int, args=None) -> ContractRead:
    return ContractRead(source_contract=contract.lower(), function=fn,
                        args=[str(a) for a in (args or [])], block=block)


def _one(rpc, target: str, sig: str, out: str = "address", args=()):
    v = rpc.read([Call(target, sig, (out,), tuple(args))])[0].one()
    return v.lower() if out == "address" else v


def _many(rpc, calls: list[Call]) -> list:
    return [r.one() for r in rpc.read(calls)]


# ------------------------------------------------------------- closure ------


def read_closure(rpc, anchor: str, ar_roots: list[str]) -> tuple[str, list[dict], int]:
    """BOLD sheet, Contracts to read, steps 1-4; every mismatch stops."""
    anchor = anchor.lower()
    registry = _one(rpc, anchor, "collateralRegistryAddress()")
    back = _one(rpc, registry, "boldToken()")
    if back != anchor:
        raise BoldAdapterStop(f"CollateralRegistry.boldToken() {back} != anchor {anchor}")
    n = int(_one(rpc, registry, "totalCollaterals()", "uint256"))
    tms = [a.lower() for a in _many(rpc, [Call(registry, "getTroveManager(uint256)",
                                               ("address",), (i,)) for i in range(n)])]
    colls = [a.lower() for a in _many(rpc, [Call(registry, "getToken(uint256)",
                                                 ("address",), (i,)) for i in range(n)])]
    reads = 3 + 2 * n
    if n != len(ar_roots):
        raise BoldAdapterStop(f"totalCollaterals() {n} != {len(ar_roots)} signed "
                              "AddressesRegistry roots (immutable protocol, T-15)")
    ar_tm = {a.lower(): _one(rpc, a, "troveManager()") for a in ar_roots}
    reads += len(ar_roots)
    out = []
    for i, (tm, coll) in enumerate(zip(tms, colls, strict=True)):
        fwd = {k: v.lower() for k, v in zip(
            ("stability_pool", "active_pool", "borrower_operations", "sorted_troves",
             "trove_nft"),
            _many(rpc, [Call(tm, s, ("address",)) for s in
                        ("stabilityPool()", "activePool()", "borrowerOperations()",
                         "sortedTroves()", "troveNFT()")]), strict=True)}
        dp, router = (a.lower() for a in _many(rpc, [
            Call(fwd["active_pool"], "defaultPoolAddress()", ("address",)),
            Call(fwd["active_pool"], "interestRouter()", ("address",))]))
        match = [a for a, t in ar_tm.items() if t == tm]
        if len(match) != 1:
            raise BoldAdapterStop(f"branch {i}: no signed AddressesRegistry root names "
                                  f"TroveManager {tm}")
        ar = match[0]
        getters = ("collToken()", "stabilityPool()", "activePool()", "borrowerOperations()",
                   "sortedTroves()", "troveNFT()", "defaultPool()", "interestRouter()",
                   "boldToken()", "collateralRegistry()", "priceFeed()", "gasPoolAddress()",
                   "collSurplusPool()")
        got = dict(zip(getters, (a.lower() for a in _many(
            rpc, [Call(ar, g, ("address",)) for g in getters])), strict=True))
        want = {"collToken()": coll, "stabilityPool()": fwd["stability_pool"],
                "activePool()": fwd["active_pool"],
                "borrowerOperations()": fwd["borrower_operations"],
                "sortedTroves()": fwd["sorted_troves"], "troveNFT()": fwd["trove_nft"],
                "defaultPool()": dp, "interestRouter()": router, "boldToken()": anchor,
                "collateralRegistry()": registry}
        bad = {k: (got[k], v) for k, v in want.items() if got[k] != v}
        if bad:
            raise BoldAdapterStop(f"branch {i}: AddressesRegistry {ar} disagrees with the "
                                  f"forward chain: {bad}")
        csp = got["collSurplusPool()"]
        if _one(rpc, csp, "troveManagerAddress()") != tm:
            raise BoldAdapterStop(f"branch {i}: CollSurplusPool reverse closure broken")
        symbol = _one(rpc, coll, "symbol()", "string")
        decimals = int(_one(rpc, coll, "decimals()", "uint8"))
        if decimals != 18:
            raise BoldAdapterStop(f"branch {i}: collateral decimals() = {decimals}")
        reads += 5 + 2 + len(getters) + 3
        out.append(dict(fwd, index=i, symbol=symbol, coll_token=coll, trove_manager=tm,
                        default_pool=dp, interest_router=router, addresses_registry=ar,
                        price_feed=got["priceFeed()"], gas_pool=got["gasPoolAddress()"],
                        coll_surplus_pool=csp))
    return registry, out, reads


# -------------------------------------------------------------- troves ------


def read_troves(rpc, br: dict) -> tuple[list[dict], int]:
    """Every active and zombie trove of one branch, gross and principal from two
    independent reads (DET-03; P-11.06 ruling 4)."""
    tm = br["trove_manager"]
    n = int(_one(rpc, tm, "getTroveIdsCount()", "uint256"))
    ids = [int(v) for v in _many(rpc, [Call(tm, "getTroveFromTroveIdsArray(uint256)",
                                            ("uint256",), (k,)) for k in range(n)])]
    latest = [r.require() for r in rpc.read(
        [Call(tm, "getLatestTroveData(uint256)", TROVE_DATA, (t,)) for t in ids])]
    stored = [r.require() for r in rpc.read(
        [Call(tm, "Troves(uint256)", TROVE, (t,)) for t in ids])]
    managers = sorted({s[8].lower() for s in stored if int(s[8], 16)})
    batches = {m: r.require() for m, r in zip(managers, rpc.read(
        [Call(tm, "getLatestBatchData(address)", BATCH_DATA, (m,)) for m in managers]),
        strict=True)}
    rows = []
    for tid, ld, st in zip(ids, latest, stored, strict=True):
        status = int(st[3])
        if status not in (ACTIVE, ZOMBIE):
            raise BoldAdapterStop(f"{br['symbol']}: trove {tid} in the id array has status "
                                  f"{status}")
        gross, coll, redist = int(ld[0]), int(ld[1]), int(ld[2])
        accrued = int(ld[4]) + int(ld[8])
        manager = st[8].lower() if int(st[8], 16) else None
        if manager is None:
            recorded = int(st[0])                         # Troves(id).debt
        else:                                             # batch shares
            bd = batches[manager]
            # the deployed rule (_getLatestTroveDataFromBatch): pro-rata of the batch's
            # recorded debt, and zero where the batch holds no shares
            recorded = int(bd[4]) * int(st[9]) // int(bd[0]) if int(bd[0]) else 0
        principal = recorded + redist
        if gross != principal + accrued:
            raise BoldAdapterStop(
                f"{br['symbol']}: trove {tid} gross {gross} != principal {principal} + "
                f"accrued {accrued} (two independent reads disagree, DET-03)")
        rows.append({"branch": br["symbol"], "id": str(tid), "debt": gross, "coll": coll,
                     "principal": principal, "accrued": accrued, "redistributed_debt": redist,
                     "status": status, "batch": manager, "annual_rate": int(ld[6])})
    return rows, 1 + 3 * n + len(managers)


# -------------------------------------------------------------- branch ------


def read_branch(rpc, br: dict) -> tuple[dict, int]:
    tm, ap, dp, sp, bo, csp, ar = (br[k] for k in (
        "trove_manager", "active_pool", "default_pool", "stability_pool",
        "borrower_operations", "coll_surplus_pool", "addresses_registry"))
    spec = [("ccr", bo, "CCR()"), ("mcr", bo, "MCR()"), ("scr", bo, "SCR()"),
            ("bcr", bo, "BCR()"), ("penalty_sp", ar, "LIQUIDATION_PENALTY_SP()"),
            ("penalty_redistribution", ar, "LIQUIDATION_PENALTY_REDISTRIBUTION()"),
            ("shutdown_time", tm, "shutdownTime()"),
            ("sp_deposits", sp, "getTotalBoldDeposits()"),
            ("ap_coll", ap, "getCollBalance()"), ("dp_coll", dp, "getCollBalance()"),
            ("csp_coll", csp, "getCollBalance()"),
            ("agg_recorded_debt", ap, "aggRecordedDebt()"),
            ("ap_bold_debt", ap, "getBoldDebt()"),
            ("dp_debt", dp, "getBoldDebt()"),
            ("branch_debt", tm, "getEntireBranchDebt()")]
    vals = _many(rpc, [Call(t, s, ("uint256",)) for _, t, s in spec])
    out = {k: int(v) for (k, _, _), v in zip(spec, vals, strict=True)}
    out["has_been_shut_down"] = bool(_one(rpc, bo, "hasBeenShutDown()", "bool"))
    reads = {k: _cr(t, s, rpc.run_block) for k, t, s in spec}
    reads["has_been_shut_down"] = _cr(bo, "hasBeenShutDown()", rpc.run_block)
    out["reads"] = reads
    return out, len(spec) + 1


def read_oracle(rpc, br: dict) -> tuple[dict, int]:
    """The protocol price is the `fetchPrice()` eth_call SIMULATION (LUSD R4's shape);
    the composition's inputs are recorded beside it."""
    pf, sym = br["price_feed"], br["symbol"]
    q = rpc.read([Call(pf, "fetchPrice()", ("uint256", "bool")),
                  Call(pf, "fetchRedemptionPrice()", ("uint256", "bool")),
                  Call(pf, "lastGoodPrice()", ("uint256",)),
                  Call(pf, "priceSource()", ("uint8",)),
                  Call(pf, PRIMARY_ORACLE[sym], ORACLE),
                  Call(pf, "ethUsdOracle()", ORACLE)])
    price, down = q[0].require()
    if down:
        raise BoldAdapterStop(f"{sym}: fetchPrice() reports a new oracle failure at "
                              "run_block - the branch would shut down; needs re-ruling")
    agg, stale_after, dec = q[4].require()
    agg = agg.lower()
    rd = rpc.read([Call(agg, "latestRoundData()", RD),
                   Call(agg, "description()", ("string",))])
    _, answer, _, updated, _ = rd[0].require()
    out = {"price": int(price), "redemption_price": int(q[1].require()[0]),
           "last_good_price": int(q[2].one()), "price_source": int(q[3].one()),
           "aggregator": agg, "aggregator_decimals": int(dec),
           "staleness_threshold": int(stale_after), "description": rd[1].one(),
           "eth_usd_aggregator": q[5].require()[0].lower(),
           "answer": int(answer), "updated_at": int(updated), "canonical_rate": None,
           "rate_provider": None}
    n = 8
    if sym in CANONICAL_RATE:
        rp = _one(rpc, pf, "rateProviderAddress()")
        out["rate_provider"] = rp
        out["canonical_rate"] = int(_one(rpc, rp, CANONICAL_RATE[sym], "uint256"))
        n += 2
    return out, n


# --------------------------------------------------------------- admin ------


def read_admin_surface(rpc, contracts: list[str], anchor: str) -> tuple[list[AdminRow], int]:
    """Nine rows, every holder `none`, in absence form over the whole set (A-59,
    DET-71): `owner()` answers zero or its selector is absent, both EIP-1967 slots
    zero, and the nine powers' setter selectors absent from every bytecode."""
    reads = 0
    for a in contracts:
        impl, adm = rpc.storage(a, EIP1967_IMPL), rpc.storage(a, EIP1967_ADMIN)
        reads += 2
        if int(impl, 16) or int(adm, 16):
            raise BoldAdapterStop(f"EIP-1967 slot non-zero on {a} - immutability contradicted")
    code_of = {a: rpc.code(a) for a in contracts}
    reads += len(contracts)
    codes = "".join(code_of.values())
    sel = function_signature_to_4byte_selector("owner()").hex()
    got = rpc.read([Call(a, "owner()", ("address",)) for a in contracts])
    reads += len(contracts)
    owner_reads: dict = {}
    zero = absent = 0
    for a, r in zip(contracts, got, strict=True):
        if r.ok:
            if int(r.one(), 16) != 0:
                raise BoldAdapterStop(f"owner() at {a} = {r.one()} - needs re-ruling")
            owner_reads[f"owner:{a}"] = r.provenance
            zero += 1
        elif sel not in code_of[a]:
            owner_reads[f"owner:{a}"] = AbsenceRead(
                contract=a, method="selector_absence_scan",
                evidence=f"owner() selector 0x{sel} absent", block=rpc.run_block)
            absent += 1
        else:
            raise BoldAdapterStop(f"owner() present at {a} but reverted")
    rows = []
    for power in POWERS:
        if power == "upgrade":
            prov = AbsenceRead(contract=anchor, method="eip1967_slot_read",
                               evidence=f"impl+admin slots all-zero across the "
                                        f"{len(contracts)} contracts", block=rpc.run_block)
        else:
            sigs = ABSENT_SELECTORS.get(power, ())
            present = [s for s in sigs
                       if function_signature_to_4byte_selector(s).hex() in codes]
            if present:
                raise BoldAdapterStop(f"admin selector(s) {present} PRESENT for {power!r}")
            prov = AbsenceRead(
                contract=anchor, method="selector_absence_scan",
                evidence=(f"owner() = 0x0 on {zero} contracts, no owner() on {absent}; "
                          f"{len(sigs)} selector(s) absent from every bytecode across the "
                          f"{len(contracts)} contracts"), block=rpc.run_block)
        rows.append(AdminRow(power=power, holder_address=None, holder_type="none",
                             delay_seconds=0, delay_bucket="none", upgradeability="immutable",
                             scope=[], provenance=prov, reads=dict(owner_reads),
                             live_model_input=False, consumed_by=[]))
    return rows, reads


def contract_set(registry: str, anchor: str, branches: list[dict]) -> list[str]:
    """The closed set, in a fixed order: token, registry, each branch's eleven, the
    interest router (once)."""
    keys = ("trove_manager", "borrower_operations", "stability_pool", "active_pool",
            "default_pool", "gas_pool", "coll_surplus_pool", "sorted_troves", "trove_nft",
            "price_feed", "addresses_registry")
    out = [anchor.lower(), registry] + [br[k] for br in branches for k in keys]
    for br in branches:
        if br["interest_router"] not in out:
            out.append(br["interest_router"])
    return out


# ------------------------------------------------------------- assemble -----


def assemble(cfg, rpc, repo, token: str, http_get=None):
    """P-4.02's adapter signature."""
    res = build(cfg, rpc, http_get=http_get or catalog_get)
    return res["bundle"], res


def build(cfg, rpc, http_get=catalog_get):
    anchor = cfg.root("bold_token").address.lower()
    rb = rpc.run_block
    registry, branches, reads = read_closure(
        rpc, anchor, [cfg.root(r).address for r in AR_ROOTS])
    token_decimals = int(_one(rpc, anchor, "decimals()", "uint8"))
    if token_decimals != 18:
        raise BoldAdapterStop(f"BOLD decimals() = {token_decimals}; base units assume 18")
    total_supply = int(_one(rpc, anchor, "totalSupply()", "uint256"))
    base_rate, redemption_rate = (int(v) for v in _many(rpc, [
        Call(registry, "baseRate()", ("uint256",)),
        Call(registry, "getRedemptionRateWithDecay()", ("uint256",))]))
    reads += 4

    markets, nodes_raw, oracle_rows, branch_rows, all_troves = [], [], [], [], []
    oracles: dict[str, dict] = {}
    for br in branches:
        sym = br["symbol"]
        troves, n = read_troves(rpc, br)
        reads += n
        state, n = read_branch(rpc, br)
        reads += n
        oracle, n = read_oracle(rpc, br)
        reads += n
        oracles[sym] = oracle
        price = oracle["price"]
        principal = sum(t["principal"] for t in troves)
        accrued = sum(t["accrued"] for t in troves)
        gross = sum(t["debt"] for t in troves)
        # DET-82 (A-59, the LUSD form): Σ trove gross debt vs ActivePool.getBoldDebt() +
        # DefaultPool.getBoldDebt() - gross against gross; `aggRecordedDebt` also carries
        # interest minted for troves not yet touched, so principal never closes on it.
        system_debt = state["ap_bold_debt"] + state["dp_debt"]
        rel = (abs(Decimal(gross - system_debt)) / Decimal(system_debt)
               if system_debt else Decimal(0))
        if rel > COMPLETENESS:
            raise BoldAdapterStop(f"{sym}: Σ trove gross debt {gross} vs ActivePool.getBoldDebt() "
                                  f"+ DefaultPool {system_debt} (rel {rel}, DET-82)")
        coll = state["ap_coll"] + state["dp_coll"]
        trove_coll = sum(t["coll"] for t in troves)
        if coll and abs(Decimal(trove_coll - coll)) / Decimal(coll) > COMPLETENESS:
            raise BoldAdapterStop(f"{sym}: Σ trove coll {trove_coll} vs ActivePool + "
                                  f"DefaultPool {coll}")
        value = coll * price // 10 ** 18
        tm = br["trove_manager"]
        markets.append(Market(
            address=tm, collateral_address=br["coll_token"], symbol=sym,
            origination_class="mint", decimals=18, n_positions=len(troves),
            principal_sum=principal, accrued_interest_sum=accrued, gross_debt_sum=gross,
            net_debt_sum=gross, surplus_sum=0, stablecoin_in_position_sum=0,
            external_collateral_sum=coll, external_collateral_value=value,
            position_completeness=PositionCompleteness(
                sum_position_gross_debt=gross, controller_total_debt=system_debt,
                relative_diff=rel),
            reads={
                "total_debt": _cr(br["active_pool"], "getBoldDebt()", rb),
                "principal": _cr(tm, "Troves(uint256)", rb),
                "gross_debt": _cr(tm, "getLatestTroveData(uint256)", rb),
                "accrued_interest": _cr(tm, "getLatestTroveData(uint256)", rb),
                "batch_principal": _cr(tm, "getLatestBatchData(address)", rb),
                "collateral": _cr(br["active_pool"], "getCollBalance()", rb),
                "n_positions": _cr(tm, "getTroveIdsCount()", rb),
                "collateral_price": _cr(br["price_feed"], "fetchPrice()", rb),
                "decimals": _cr(br["coll_token"], "decimals()", rb)},
            lineage=["debt_read", "collateral_read", "price_read"]))
        tcr = Decimal(coll * price) / Decimal(gross * 10 ** 18) if gross else Decimal(0)
        redeemable = bool(state["shutdown_time"] == 0
                          and tcr * 10 ** 18 >= state["scr"])
        sp_cr = state["reads"]["sp_deposits"]
        branch_rows.append(Branch(
            index=br["index"], symbol=sym, collateral_address=br["coll_token"],
            trove_manager=tm, borrower_operations=br["borrower_operations"],
            stability_pool=br["stability_pool"], active_pool=br["active_pool"],
            default_pool=br["default_pool"], price_feed=br["price_feed"],
            addresses_registry=br["addresses_registry"], gas_pool=br["gas_pool"],
            coll_surplus_pool=br["coll_surplus_pool"],
            interest_router=br["interest_router"], ccr=state["ccr"], mcr=state["mcr"],
            scr=state["scr"], bcr=state["bcr"], penalty_sp=state["penalty_sp"],
            penalty_redistribution=state["penalty_redistribution"],
            shutdown_time=state["shutdown_time"],
            has_been_shut_down=state["has_been_shut_down"],
            sp_deposits=state["sp_deposits"], collateral=coll,
            default_pool_collateral=state["dp_coll"],
            coll_surplus_collateral=state["csp_coll"],
            agg_recorded_debt=state["agg_recorded_debt"], default_pool_debt=state["dp_debt"],
            branch_debt=state["branch_debt"], gross_debt=gross, price=price,
            redemption_price=oracle["redemption_price"], tcr=tcr, redeemable=redeemable,
            n_troves=len(troves), n_batched=sum(1 for t in troves if t["batch"]),
            n_zombie=sum(1 for t in troves if t["status"] == ZOMBIE),
            reads=dict(state["reads"],
                       interest_router=_cr(br["active_pool"], "interestRouter()", rb),
                       price=_cr(br["price_feed"], "fetchPrice()", rb),
                       redemption_price=_cr(br["price_feed"], "fetchRedemptionPrice()", rb),
                       stability_pool_deposits=sp_cr)))
        nodes_raw.append((br, value, price))
        all_troves += troves

        row_cfg = cfg.oracle_feeds[br["coll_token"]]
        ref = next((f for f in cfg.reference_feeds if f["node_address"] == br["coll_token"]),
                   None)
        if ref is None:
            raise BoldAdapterStop(f"{sym}: no signed reference_feed row (DET-55)")
        gap = "no_reference_feed"
        reference = "no_reference_feed"
        if ref["kind"] == "chainlink":
            rr = rpc.read([Call(ref["feed_address"], "latestRoundData()", RD),
                           Call(ref["feed_address"], "decimals()", ("uint8",)),
                           Call(ref["feed_address"], "description()", ("string",))])
            if rr[2].one() != ref["description"]:
                raise BoldAdapterStop(f"{sym}: reference feed description() {rr[2].one()!r} "
                                      f"!= signed {ref['description']!r}")
            reads += 3
            ref_price = Decimal(int(rr[0].require()[1])) / Decimal(10) ** int(rr[1].one())
            gap = (Decimal(price) / Decimal(10 ** 18) - ref_price) / ref_price
            reference = AnalystSupplied(source=ref["source"], date=ref["date"])
        composite = sym != "WETH"
        parts = [f"protocol price from a fetchPrice() simulation; primary feed "
                 f"{oracle['description']} (staleness threshold "
                 f"{oracle['staleness_threshold']} s)"]
        if composite:
            parts.append(f"composed with ETH/USD {oracle['eth_usd_aggregator']} and the "
                         f"canonical rate {CANONICAL_RATE[sym]} = {oracle['canonical_rate']}")
        parts.append(f"redemption price {oracle['redemption_price']}, lastGoodPrice "
                     f"{oracle['last_good_price']}, priceSource() = {oracle['price_source']} "
                     "(0 = primary)")
        oracle_rows.append(OracleRow(
            node_address=br["coll_token"], market_or_reserve_address=tm,
            feed_or_source=oracle["aggregator"],
            update_condition=condition_from_row(
                row_cfg, oracle["aggregator"], oracle["answer"], oracle["updated_at"],
                [_cr(oracle["aggregator"], "latestRoundData()", rb),
                 _cr(br["price_feed"], "fetchPrice()", rb),
                 _cr(br["price_feed"], "priceSource()", rb),
                 _cr(br["price_feed"], PRIMARY_ORACLE[sym], rb)]),
            assumption_applied="instant", counterfactual_ref=None,
            reference_feed=reference, market_vs_protocol_oracle_gap=gap,
            staleness_check=None, adapter_class="other" if composite else "raw",
            use_chainlink=True, disclosure="; ".join(parts)))

    backing = sum(v for _, v, _ in nodes_raw)
    nodes = []
    for br, value, _price in nodes_raw:
        row = cfg.labels[br["coll_token"]]
        nodes.append(CollateralNode(
            address=br["coll_token"], symbol=row.symbol, label=row.label,
            label_source_address=br["coll_token"], node_class=row.node_class,
            lst_discount_applies=row.lst_discount_applies,
            sell_side_capacity=sell_side_for(cfg, br["coll_token"], row.node_class),
            value=value, share_of_backing=Decimal(value) / Decimal(backing),
            reads={"balance": _cr(br["active_pool"], "getCollBalance()", rb),
                   "price": _cr(br["price_feed"], "fetchPrice()", rb)},
            lineage=["collateral_read", "price_read"]))

    # --- redemption paths (BOLD sheet: two) --------------------------------------
    redeemable_value = sum(b.collateral * b.price // 10 ** 18
                           for b in branch_rows if b.redeemable)
    shutdown_value = sum(b.collateral * b.price // 10 ** 18
                         for b in branch_rows if b.shutdown_time)
    colls = [b.collateral_address for b in branch_rows]
    floor = Decimal(5) / Decimal(1000)
    paths = [
        RedemptionPath(
            r1_path="direct_on_chain", r2_who="anyone", r3_received=colls,
            r4_rate=f"face_minus_fee({floor:.4f}-1.0000)", r5_minimum="none",
            r6_gates=[{"kind": "state_conditional",
                       "param": "branched.redeemable_branch_count"},
                      {"kind": "capacity_limited", "param": None}],
            r7_capacity="redeemable_collateral_value",
            r8="enforceable_unless_no redeemable branch (see R7)",
            r9_legal_claim="no_pure_protocol",
            r10_provenance=_cr(registry, "redeemCollateral(uint256,uint256,uint256)", rb)),
        RedemptionPath(
            r1_path="direct_on_chain", r2_who="anyone", r3_received=colls,
            r4_rate="face_value", r5_minimum="none",
            r6_gates=[{"kind": "state_conditional",
                       "param": "branched.shut_down_branch_count"},
                      {"kind": "capacity_limited", "param": None}],
            r7_capacity="branched.shutdown_collateral_value",
            r8="enforceable_unless_branch not shut down (see R7)",
            r9_legal_claim="no_pure_protocol",
            r10_provenance=_cr(branch_rows[0].trove_manager,
                               "urgentRedemption(uint256,uint256[],uint256)", rb)),
    ]

    branched = BranchedBlock(
        collateral_registry=registry, branches=branch_rows, base_rate=base_rate,
        redemption_rate=redemption_rate,
        redeemable_branch_count=sum(1 for b in branch_rows if b.redeemable),
        shut_down_branch_count=sum(1 for b in branch_rows if b.shutdown_time),
        shutdown_collateral_value=shutdown_value,
        contract_set=contract_set(registry, anchor, branches),
        reads={"collateral_registry": _cr(anchor, "collateralRegistryAddress()", rb),
               "base_rate": _cr(registry, "baseRate()", rb),
               "redemption_rate": _cr(registry, "getRedemptionRateWithDecay()", rb)})

    # --- supply ------------------------------------------------------------------
    bridge_rows = []
    for b in cfg.bridges:
        r = rpc.read([Call(anchor, "balanceOf(address)", ("uint256",), (b["address"],))])[0]
        reads += 1
        bridge_rows.append(Bridge(
            bridge_address=b["address"], amount=int(r.one()), bridge_type=b["bridge_type"],
            reads={"amount": r.provenance,
                   "bridge_type": AnalystSupplied(source=b["source"], date=str(b["date"]))}))
    origination = sum(b.agg_recorded_debt + b.default_pool_debt for b in branch_rows)
    sp_total = sum(b.sp_deposits for b in branch_rows)
    supply = Supply(
        total_supply=total_supply, supply_ruled=total_supply,
        bridge_state="populated" if bridge_rows else "not_configured",
        bridge_disclosure=(
            f"{len(bridge_rows)} lock_and_mint bridge row(s) (CCIP); burn_and_mint "
            "component zero - BOLD has no external minter on mainnet. Stability Pools hold "
            f"{sp_total} BOLD across the branches: deposited supply and liquidation "
            "capacity, never backing"),
        bridges=bridge_rows, origination_sum=origination,
        residual=total_supply - origination,
        residual_unexplained=total_supply - origination,
        stabilizer_over_supply=Decimal(0), stability_pool_deposits=sp_total,
        reads={"total_supply": _cr(anchor, "totalSupply()", rb),
               "decimals": _cr(anchor, "decimals()", rb),
               "stability_pool_deposits": _cr(branch_rows[0].stability_pool,
                                              "getTotalBoldDeposits()", rb)})

    admin, n = read_admin_surface(rpc, branched.contract_set, anchor)
    reads += n

    # --- pools ---------------------------------------------------------------------
    fs = json.loads(cfg.frozen_set_path.read_text(encoding="utf-8"))
    fs_hash = hashlib.sha256(cfg.frozen_set_path.read_bytes()).hexdigest()[:8]
    prior = load_prior(_BUNDLES, cfg.token, rb)
    prior_pools = ({p.address: {"tvl_at_par": p.tvl_at_par} for p in prior.pools}
                   if prior else {})
    try:
        pool_rows, below_floor, detectors = build_pool_rows(
            rpc, cfg, fs, http_get, anchor, set(), prior_pools, rb)
    except AssemblyStopFromDiscovery as exc:
        raise BoldAdapterStop(str(exc)) from exc

    from factory.run import static_metadata_of
    first = is_first_run(_BUNDLES, "BOLD") if _BUNDLES else True
    raw = json.dumps(sorted(all_troves, key=lambda t: (t["branch"], int(t["id"]))),
                     sort_keys=True, separators=(",", ":"))
    system_tcr = (Decimal(sum(b.collateral * b.price for b in branch_rows))
                  / Decimal(sum(b.gross_debt for b in branch_rows) * 10 ** 18))
    bundle = Bundle(
        header=Header(token="BOLD", run_block=rb, block_timestamp=rpc.block_timestamp,
                      run_start_time=rpc.run_start_time, first_run=first,
                      pipeline_version="0.1.0", sheet_hash=cfg.sheet["sheet_hash"],
                      frozen_set_hash=fs_hash, freeze_date=fs["freeze_date"],
                      raw_positions_hash=hashlib.sha256(raw.encode()).hexdigest()),
        markets=markets, facilitators=[], gsms=[],
        stabilizer=StabilizerBlock(operations=[], ceiling_aggregate=0,
                                   ceiling_aggregate_lineage=[]),
        supply=supply, nodes=nodes, oracle_rows=oracle_rows,
        redemption_paths=paths, admin_surface=admin, lend_markets=[],
        redeemable_collateral_value=redeemable_value, system_tcr=system_tcr,
        redeemable_collateral_reads={
            f"collateral:{b.symbol}": _cr(b.active_pool, "getCollBalance()", rb)
            for b in branch_rows},
        pools=pool_rows, pool_detectors=detectors, offvenue_share=read_share(anchor),
        static_metadata=static_metadata_of(cfg),
        counts=Counts(mint_market_count=len(markets), below_floor_pool_count=below_floor,
                      lend_market_count=cfg.lend.market_count_field,
                      lend_market_count_note=(
                          "explicitly empty: BOLD has no lend factory; the Stability Pools "
                          "are liquidation capacity, not lending venues"),
                      facilitator_count="n/a", gsm_count=0),
        attribution_method=cfg.sheet["attribution_method"],
        first_run_literals=FirstRunLiterals() if first else None,
        branched=branched)
    return {"bundle": bundle, "raw": raw, "troves": all_troves, "oracles": oracles,
            "closure": {"collateral_registry": registry, "branches": branches},
            "reads": reads,
            "last_run_ratio": last_run_ratios(_BUNDLES, cfg.token, cfg.frozen_set_path, rb)}
