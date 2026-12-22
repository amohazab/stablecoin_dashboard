"""B-6(1): end-to-end assembly — live reads -> models -> harness -> promotion.

Promotion is reachable only through the gate: `run_harness` raises, so every
line after it is unreachable on a Level 3. That is the B-3b lesson (P-3.27)
applied to the last composition seam in Step 3.
"""

from __future__ import annotations

import hashlib
import json
import pathlib
import sys
import time
from decimal import Decimal

from factory.adapters import bold as bold_adapter
from factory.adapters import gho as gho_adapter
from factory.adapters import lusd as lusd_adapter
from factory.adapters import rlusd as rlusd_adapter
from factory.adapters import usde as usde_adapter
from factory.adapters import usds as usds_adapter
from factory.adapters import usdtb as usdtb_adapter
from factory.adapters.crvusd import discover_lend_markets
from factory.config import Config, load, sell_side_for
from factory.disclosure import disclosure_fields
from factory.discovery import (
    AssemblyStopFromDiscovery,
    build_pool_rows,
    catalog_get,
    fs_members,
    last_run_ratios,
)
from factory.eventlog import last_event
from factory.eventlog import read as read_event_log
from factory.labels_runtime import resolve_wallet_registry_label
from factory.logbook import is_first_run, load_prior
from factory.logs_pointer import PointerError, default_transport, get_logs
from factory.logs_pointer import env as _env
from factory.offvenue import read_share
from factory.provenance import AbsenceRead, AnalystSupplied, ContractRead
from factory.reads import (
    EIP1967_IMPL_SLOT,
    aggregate_positions,
    decode_killed,
    loan_slot,
    verify_slot_layout,
)
from factory.rpc import Call, RpcClient
from factory.schema import (
    AdminRow,
    Bridge,
    Bundle,
    CollateralNode,
    Counts,
    EmaWindow,
    FirstRunLiterals,
    Header,
    LendMarket,
    Market,
    OracleRow,
    PositionCompleteness,
    RedemptionPath,
    ResidualCause,
    Signers,
    StabilizerBlock,
    StabilizerOperation,
    StaticMetadata,
    Supply,
    finalise,
    serialise_for_disk,
)
from factory.spotcheck import write as write_spotcheck
from factory.spotcheck import write_bold as write_spotcheck_bold
from factory.spotcheck import write_gho as write_spotcheck_gho
from factory.spotcheck import write_lusd as write_spotcheck_lusd
from factory.validate import harness as _harness
from factory.validate.harness import run_harness

PIPELINE_VERSION = "0.1.0"
BUNDLES = "out/bundles"
CRVUSD = "0xf939e0a03fb07f59a73314e73794be0e57ac1b4e"
A1_POWERS = ("mint", "set_ceiling", "upgrade", "pause", "freeze_asset",
             "blacklist_address", "set_oracle", "set_parameters", "seize")


class AssemblyStop(Exception):
    """A precondition the bundle cannot be assembled without. Not a gate
    failure — a statement that the inputs are incomplete."""


def _cr(contract: str, fn: str, block: int, args=()) -> ContractRead:
    return ContractRead(source_contract=contract.lower(), function=fn,
                        args=[str(a) for a in args], block=block)


def resolve_ema_window(rpc, oracle: str, seen: set[str] | None = None,
                       constituents: dict[str, list[str]] | None = None) -> tuple[int, list]:
    """Transitive-max price-EMA window (P-3.32), live.

    Route (a): zero-arg address getters -> pool `ma_time` / `ma_exp_time`.
    Route (b): indexed `POOLS(i)` up to `POOL_COUNT`.
    Chained oracles recurse; the max over the whole chain wins.
    Raises AssemblyStop where neither route yields a window — the constructor-arg
    route (P-3.32 route 2) needs a dated config entry, which does not exist yet.
    """
    seen = seen or set()
    if oracle in seen:
        return 0, []
    seen.add(oracle)
    hops: list[dict] = []
    best = 0

    def window_of(addr: str) -> int | None:
        for sig in ("ma_time()", "ma_exp_time()"):
            r = rpc.read([Call(addr, sig, ("uint256",))])[0]
            if r.ok:
                return int(r.one())
        return None

    cands: list[str] = []
    for g in ("STABLESWAP", "TRICRYPTO", "STAKEDSWAP", "POOL", "stableswap",
              "staked_swap", "AGG"):
        r = rpc.read([Call(oracle, f"{g}()", ("address",))])[0]
        if r.ok:
            cands.append(r.one().lower())
    # route 2 (P-3.32): addresses from the signed config entry, windows from chain
    for a in (constituents or {}).get(oracle, []):
        cands.append(a)
    pc = rpc.read([Call(oracle, "POOL_COUNT()", ("uint256",))])[0]
    if pc.ok:
        for i in range(int(pc.one())):
            r = rpc.read([Call(oracle, "POOLS(uint256)", ("address",), (i,))])[0]
            if r.ok:
                cands.append(r.one().lower())

    for a in dict.fromkeys(cands):
        w = window_of(a)
        if w is not None:
            hops.append({"hop": a, "window_s": w, "via": "pool"})
            best = max(best, w)
            continue
        sub, subhops = resolve_ema_window(rpc, a, seen, constituents)  # chained oracle
        if sub:
            hops.append({"hop": a, "window_s": sub, "via": "oracle_chain"})
            hops.extend(subhops)
            best = max(best, sub)
    if best == 0:
        raise AssemblyStop(
            f"oracle {oracle}: no constituent window via getters or POOLS walk. "
            "P-3.32 route 2 (verified constructor args) ruled the provenance form "
            "but no dated config entry was ever created for it."
        )
    return best, hops


def _admin_delay(cfg: Config, holder: str) -> dict:
    """DET-68 A4 for an off-chain-governed holder, from its dated
    `[[admin_delay]]` row, looked up by the HOLDER ADDRESS this run discovered
    (P-5.01 R13). No row is a stop, never a null: the delay of a key that can
    rewrite backing is not optional."""
    row = cfg.admin_delays.get(holder.lower())
    if row is None:
        raise AssemblyStop(f"DET-68 A4: admin holder {holder} has no [[admin_delay]] "
                           "row; an off-chain-governed holder's delay is never null "
                           "(P-5.01 R13)")
    return {"delay_seconds": row["delay_seconds"], "delay_bucket": row["delay_bucket"],
            "reads": {"delay_seconds": AnalystSupplied(source=row["source"],
                                                       date=row["date"])}}


def owner_proxy_parties(rpc, cfg: Config, factory_admin: str, rb: int) -> dict:
    """The factory admin must be the owner proxy the signed sheet names (DET-68 A4, fail-closed);
    its `dao()` and `emergency_dao()` are the two holders. Any other admin stops the run."""
    named = cfg.admin_proxy and cfg.admin_proxy["address"]
    if factory_admin != named:
        raise AssemblyStop(f"DET-68 A4: ControllerFactory.admin() {factory_admin} is not the "
                           f"owner proxy the sheet names ({named})")
    dao = rpc.read([Call(factory_admin, "dao()", ("address",))])[0].one().lower()
    emergency = rpc.read([Call(factory_admin, "emergency_dao()", ("address",))])[0].one().lower()
    return {"dao": dao, "emergency": emergency}


def safe_signers(rpc, cfg: Config, holder: str, rb: int) -> tuple[Signers, dict]:
    """A multisig holder's A3: m-of-n from the Safe, identity from its dated sheet row."""
    threshold = rpc.read([Call(holder, "getThreshold()", ("uint256",))])[0].one()
    owners = rpc.read([Call(holder, "getOwners()", ("address[]",))])[0].one()
    row = cfg.admin_signers.get(holder)
    if row is None:
        raise AssemblyStop(f"DET-68 A3: multisig {holder} has no [[admin_signers]] row")
    if not 0 < int(threshold) <= len(owners):
        raise AssemblyStop(f"DET-68 A2: {holder} reads {threshold}-of-{len(owners)}")
    return (Signers(threshold=int(threshold), count=len(owners), identity=row["identity"]),
            {"signers_threshold": _cr(holder, "getThreshold()", rb),
             "signers_owners": _cr(holder, "getOwners()", rb),
             "signers_identity": AnalystSupplied(source=row["source"], date=row["date"])})


def pools_under_proxy(rpc, cfg: Config, proxy: str, pools: list[str]) -> list[str]:
    """P-15.01 / M1b (gate 14 E): the pools whose factory names `proxy` as admin, so the
    Emergency DAO reaches them with no vote. The factories are the discovery roots
    `pool_factory_*`, never a list; a factory counts only if its `admin()` is the proxy.
    NAMED IMPLEMENTER DEFAULT: membership is `get_n_coins(pool)` > 0; a factory without that
    getter (it reverts) is asked `get_coins(pool)` as `address[2]` or `address[3]` instead, a
    non-zero coin meaning member - stable-ng pools carry no
    `factory()` getter, so the pool cannot name its own factory."""
    if not pools:
        return []
    facs = sorted(r.address.lower() for k, r in cfg.roots.items() if k.startswith("pool_factory_"))
    admins = rpc.read([Call(f, "admin()", ("address",)) for f in facs])
    mine = [f for f, a in zip(facs, admins, strict=True) if a.ok and a.one().lower() == proxy]
    found = []
    for p in dict.fromkeys(x.lower() for x in pools):
        for f in mine:
            n = rpc.read([Call(f, "get_n_coins(address)", ("uint256",), (p,))])[0]
            hit = n.ok and int(n.one()) > 0
            # only a factory without `get_n_coins` falls back to its fixed-size `get_coins`;
            # a dynamic-array reply decoded as `address[2]` would read its offset as a coin
            for ret in ((("address[2]",), ("address[3]",)) if not n.ok else ()):
                if hit:
                    break
                c = rpc.read([Call(f, "get_coins(address)", ret, (p,))])[0]
                hit = c.ok and any(int(x, 16) for x in c.one())
            if hit:
                found.append(p)
                break
    return found


def crvusd_admin_rows(rpc, cfg: Config, cf: str, reg: str, rb: int, *, immutable: bool,
                      markets: list, oracle_rows: list, scans: dict,
                      keeper_pools: tuple = ()) -> list:
    """Sheet § Admin-power surface (2026-11-28; P-15.01): the DAO's route through the owner
    proxy (the vote delay) and, beside it, the Emergency DAO's direct calls with no delay -
    on the mint markets and oracles, and on the PegKeeper pools and the oracles' constituent
    pools whose factory names the same proxy (M1b)."""
    cf_admin = rpc.read([Call(cf, "admin()", ("address",))])[0].one().lower()
    parties = owner_proxy_parties(rpc, cfg, cf_admin, rb)
    dao, emergency = parties["dao"], parties["emergency"]
    reg_emergency = rpc.read([Call(reg, "emergency_admin()", ("address",))])[0].one().lower()
    if reg_emergency != emergency:
        raise AssemblyStop(f"DET-68: the regulator's emergency_admin {reg_emergency} is not "
                           f"the proxy's emergency_dao {emergency} (sheet states one Safe)")
    signers, signer_reads = safe_signers(rpc, cfg, emergency, rb)
    switches = [o.feed_or_source for o in oracle_rows if o.use_chainlink is not None]

    def dao_row(power: str) -> AdminRow:
        delay = _admin_delay(cfg, dao)
        live = power == "set_parameters"            # DET-69: alpha, beta move through it
        return AdminRow(power=power, holder_address=dao, holder_type="dao_governance",
                        scope=[cf, reg], live_model_input=live,
                        consumed_by=["DET-45 alpha", "DET-45 beta"] if live else [],
                        provenance=_cr(cf_admin, "dao()", rb),
                        delay_seconds=delay["delay_seconds"], delay_bucket=delay["delay_bucket"],
                        reads={**delay["reads"], "factory_admin": _cr(cf, "admin()", rb)})

    def em_row(power: str, scope: list, provenance, *, live: bool = False,
               consumed: tuple = ()) -> AdminRow:
        delay = _admin_delay(cfg, emergency)
        return AdminRow(power=power, holder_address=emergency, holder_type="multisig",
                        scope=scope, live_model_input=live, consumed_by=list(consumed),
                        provenance=provenance, signers=signers,
                        delay_seconds=delay["delay_seconds"], delay_bucket=delay["delay_bucket"],
                        reads={**delay["reads"], **signer_reads})

    via_proxy = _cr(cf_admin, "emergency_dao()", rb)
    hops = [h["hop"] for o in oracle_rows
            for h in (getattr(getattr(o, "update_condition", None), "constituents", None) or [])
            if h.get("via") == "pool"]
    oc_pools = pools_under_proxy(rpc, cfg, cf_admin, hops)
    pk_pools = pools_under_proxy(rpc, cfg, cf_admin, list(keeper_pools))
    rows = []
    for p in A1_POWERS:
        if p == "mint":
            rows.append(dao_row(p))
        elif p == "set_ceiling":
            rows += [dao_row(p), em_row(p, [cf], via_proxy)]
        elif p == "set_oracle":
            rows += [dao_row(p), em_row(p, switches + oc_pools, via_proxy)]
        elif p == "set_parameters":
            rows += [dao_row(p), em_row(p, [m.address for m in markets] + pk_pools, via_proxy)]
        elif p == "pause":
            rows.append(em_row(p, [reg], _cr(reg, "emergency_admin()", rb), live=True,
                               consumed=("DET-45 is_killed",)))
        else:
            # R14 (P-5.01): no holder -> DET-68's replay `0 -> none`, never null.
            rows.append(AdminRow(
                power=p, holder_address=None, holder_type="none",
                delay_seconds=0, delay_bucket="none",
                upgradeability="immutable" if (p == "upgrade" and immutable) else None,
                provenance=AbsenceRead(contract=cf, method="selector_absence_scan",
                                       evidence={"freeze_asset": scans["FR-29"],
                                                 "blacklist_address": scans["FR-30"]}.get(
                                           p, "no matching selector"), block=rb)))
    return rows


def _getter_of(cfg: Config, factory: str) -> str:
    """The signed `market_getter` for a factory address (3.1b)."""
    for row in cfg.lend.rows:
        if row["address"].lower() == factory:
            return row["market_getter"]
    raise AssemblyStop(f"no signed lend row for factory {factory}")


def _bridge_disclosure(rows: list[Bridge]) -> str:
    """DET-33's bridged-component line, derived from the rows' `bridge_type`
    counts rather than asserting a type the rows may not carry (3.5).

    The old string hardcoded "lock_and_mint escrow(s)" while counting EVERY
    row, so a burn_and_mint or unresolved row would have been mislabelled the
    moment one appeared. Phrasing is byte-identical for a pure lock_and_mint
    set, which is what today's three rows are.
    """
    if not rows:
        return ("no bridge classification data configured - "
                "bridged component unassessed")
    counts: dict[str, int] = {}
    for r in rows:
        counts[r.bridge_type] = counts.get(r.bridge_type, 0) + 1
    lock, burn = counts.get("lock_and_mint", 0), counts.get("burn_and_mint", 0)
    unresolved = counts.get("unresolved", 0)
    parts = []
    if lock:
        parts.append(f"{lock} lock_and_mint escrow(s)")
    if burn:
        parts.append(f"{burn} burn_and_mint bridge(s)")
    if unresolved:
        parts.append(f"{unresolved} unresolved")
    tail = ("burn_and_mint component zero" if not burn
            else f"burn_and_mint rows: {burn}")
    return f"bridged component assessed: {'; '.join(parts)}; {tail}"


def stabilizer_positions(rpc, ops: list, rb: int) -> list:
    """DET-05 (B-9, P-7.05 S13): each keeper's LP position in its own pool at
    `run_block`, so (c) and (d) replay from the bundle. NAMED DEFAULT: values in
    18-dp stablecoin units at par - the unit `current_debt` is carried in - with
    the paired coin scaled by its `decimals()`; floor division throughout.

    (c) `net_non_self_referential_value = lp_balance x paired_18 // lp_supply`
        (the paired leg attributable to the protocol's LP share, par);
    (d) `residual = lp_balance x (paired_18 + stablecoin leg) // lp_supply - debt`.
    """
    out = []
    for o in ops:
        pool = o.paired_pool_address
        q = rpc.read([Call(pool, "coins(uint256)", ("address",), (0,)),
                      Call(pool, "coins(uint256)", ("address",), (1,)),
                      Call(pool, "balances(uint256)", ("uint256",), (0,)),
                      Call(pool, "balances(uint256)", ("uint256",), (1,)),
                      Call(pool, "balanceOf(address)", ("uint256",), (o.operation_address,)),
                      Call(pool, "totalSupply()", ("uint256",))])
        if not all(x.ok for x in q):
            raise AssemblyStop(f"DET-05: keeper pool {pool} did not answer coins/balances/LP")
        coins = [q[0].one().lower(), q[1].one().lower()]
        if CRVUSD not in coins:
            raise AssemblyStop(f"DET-05: keeper pool {pool} does not hold crvUSD: {coins}")
        j = 1 - coins.index(CRVUSD)
        paired = coins[j]
        dec = rpc.read([Call(paired, "decimals()", ("uint8",))])[0]
        if not dec.ok:
            raise AssemblyStop(f"DET-05: paired asset {paired} decimals() reverted")
        bals = [int(q[2].one()), int(q[3].one())]
        lp, sup, d = int(q[4].one()), int(q[5].one()), int(dec.one())
        paired_18 = bals[j] * 10 ** (18 - d)
        stable_leg = bals[1 - j]
        net = lp * paired_18 // sup if sup else 0
        value = lp * (paired_18 + stable_leg) // sup if sup else 0
        out.append(o.model_copy(update={
            "paired_asset_address": paired,
            "protocol_lp_share": Decimal(lp) / Decimal(sup) if sup else Decimal(0),
            "net_non_self_referential_value": net,
            "residual": value - o.current_debt,
            "pool_composition": {coins[0]: bals[0], coins[1]: bals[1]},
            "coin_decimals": {paired: d, CRVUSD: 18},
            "lp_balance": lp, "lp_total_supply": sup,
            "reads": {**o.reads,
                      "pool_composition": _cr(pool, "balances(uint256)", rb, (0, 1)),
                      "coins": _cr(pool, "coins(uint256)", rb, (0, 1)),
                      "lp_balance": _cr(pool, "balanceOf(address)", rb, (o.operation_address,)),
                      "lp_total_supply": _cr(pool, "totalSupply()", rb),
                      "paired_decimals": _cr(paired, "decimals()", rb)}}))
    return out


SET_DEBT_CEILING = "0x" + __import__("eth_utils").keccak(
    text="SetDebtCeiling(address,uint256)").hex()
# P-3.39 ruling 1's families, CODE-OWNED LABELS (P-7.05 S2; P-4.01 #5 closes).
# Family (iv)'s signed wording carried run-1 amounts; the per-row `amount` is
# the run's own, so the label keeps the wording and drops the figures.
F_CONTROLLER = "mint-controller pre-mint inventory"
F_PEGKEEPER = "PegKeeper undrawn inventory"
F_OTHER = ("non-mint-market minting facilitators enumerated from `SetDebtCeiling` history "
           "— the lend factories (zero ceilings, confirmed non-originating), the "
           "FlashLender, the FastBridgeVaults, and an unclassified minting factory "
           "(`0x370a449f…`, verified name Factory) pending perimeter re-ruling; "
           "amount = held + deployed (ceiling − held, floor 0)")


def residual_causes(rpc, repo: pathlib.Path, cf: str, markets: list, ops: list,
                    rb: int, http_get=None, key: str | None = None) -> tuple[list, dict]:
    """DET-15(c) (B-9, P-7.01 R2): the named causes of `supply_ruled - O`.

    The recipient set is the ControllerFactory's full `SetDebtCeiling` history -
    the POINTER (Etherscan logs, P-4.04 R3) - and every amount is a pinned read.
    No list: controllers and keepers are recognised by the bundle's own rows,
    everything else is family (iv)."""
    http_get = http_get or default_transport(repo)
    key = key if key is not None else _env(repo, "ETHERSCAN_API_KEY")
    try:
        ptr = get_logs(cf, [SET_DEBT_CEILING], 0, rb, http_get, key)
    except PointerError as exc:
        raise AssemblyStop(f"DET-15(c): SetDebtCeiling pointer failed: {exc}") from exc
    recips = sorted({"0x" + r.topics[1][-40:] for r in ptr.rows})
    ctrls = {m.address for m in markets}
    keepers = {o.operation_address: o for o in ops}
    fresh = [a for a in recips if a not in keepers]
    # P-8.12 (yRisk review): no mint-market AMM row - crvUSD inside a LLAMMA is already
    # inside borrower debt
    res = rpc.read([Call(CRVUSD, "balanceOf(address)", ("uint256",), (a,)) for a in fresh]
                   + [Call(cf, "debt_ceiling(address)", ("uint256",), (a,)) for a in fresh])
    if not all(x.ok for x in res):
        raise AssemblyStop("DET-15(c): a cause read reverted")
    k = len(fresh)
    bal = {a: int(r.one()) for a, r in zip(fresh, res[:k], strict=True)}
    ceil = {a: int(r.one()) for a, r in zip(fresh, res[k:2 * k], strict=True)}
    causes = []
    for a in recips:
        if a in keepers:
            o = keepers[a]
            causes.append(ResidualCause(family=F_PEGKEEPER, address=a, amount=o.balance,
                                        reads={"balance": o.reads["balance"],
                                               "debt_ceiling": o.reads["debt_ceiling"]}))
            continue
        reads = {"balance": _cr(CRVUSD, "balanceOf(address)", rb, (a,)),
                 "debt_ceiling": _cr(cf, "debt_ceiling(address)", rb, (a,))}
        if a in ctrls:
            causes.append(ResidualCause(family=F_CONTROLLER, address=a, amount=bal[a],
                                        reads=reads))
        else:
            causes.append(ResidualCause(family=F_OTHER, address=a,
                                        amount=bal[a] + max(ceil[a] - bal[a], 0), reads=reads))
    return causes, ptr.record()


def assemble(cfg: Config, rpc: RpcClient, repo: pathlib.Path, token: str,
             http_get=None) -> tuple[Bundle, dict]:
    rb = rpc.run_block
    http_get = http_get or catalog_get
    cf = cfg.root("controller_factory").address
    # The set file is READ here (its bytes hash into the header, DET-10(a)
    # limb 1) but is no longer COMPARED here: the self-comparison — the
    # bundle recording the hash of the file it just read — is replaced by
    # `det_10(a)`'s chain to the event log (P-3.43 ruling 1). Both sides of
    # the old comparison came from one read, so it could never detect an
    # edit.
    _fs_path = cfg.frozen_set_path
    fs = json.loads(_fs_path.read_text(encoding="utf-8"))
    fs_hash = hashlib.sha256(_fs_path.read_bytes()).hexdigest()[:8]
    _prior = load_prior(repo / BUNDLES, token, rb)
    prior_pools = ({p.address: {"tvl_at_par": p.tvl_at_par}
                    for p in _prior.pools} if _prior else {})
    reg = cfg.root("pegkeeper_regulator").address

    # ---- markets + positions -----------------------------------------------
    n = int(rpc.read([Call(cf, "n_collaterals()", ("uint256",))])[0].one())
    markets, raw_rows, node_values = [], [], {}
    for i in range(n):
        ctrl, amm, col = (r.one().lower() for r in rpc.read([
            Call(cf, "controllers(uint256)", ("address",), (i,)),
            Call(cf, "amms(uint256)", ("address",), (i,)),
            Call(cf, "collaterals(uint256)", ("address",), (i,))]))
        td, nl, mp, af = (r.one() for r in rpc.read([
            Call(ctrl, "total_debt()", ("uint256",)),
            Call(ctrl, "n_loans()", ("uint256",)),
            Call(ctrl, "monetary_policy()", ("address",)),
            Call(ctrl, "admin_fees()", ("uint256",))]))                     # A-27
        a_coef = int(rpc.read([Call(amm, "A()", ("uint256",))])[0].one())
        px = int(rpc.read([Call(amm, "price_oracle()", ("uint256",))])[0].one())
        dec = int(rpc.read([Call(col, "decimals()", ("uint8",))])[0].one())
        sym_r = rpc.read([Call(col, "symbol()", ("string",))])[0]
        sym = sym_r.one() if sym_r.ok else "?"

        users = [r.one().lower() for r in rpc.read(
            [Call(ctrl, "loans(uint256)", ("address",), (k,)) for k in range(int(nl))])]
        states = rpc.read([Call(ctrl, "user_state(address)", ("uint256[4]",), (u,))
                           for u in users])
        debts = {u: int(r.one()) for u, r in zip(users, rpc.read(
            [Call(ctrl, "debt(address)", ("uint256",), (u,)) for u in users]), strict=True)}

        def storage(contract, slot):
            return int.from_bytes(rpc._w3.eth.get_storage_at(
                rpc._w3.to_checksum_address(contract), slot, block_identifier=rb), "big")

        ver = verify_slot_layout(storage, ctrl, users, debts)
        rows = []
        for u, s in zip(users, states, strict=True):
            c, stbl, gross, _N = s.one()
            rows.append({"user": u, "collateral": int(c), "stablecoin_in_position": int(stbl),
                         "gross_debt": int(gross),
                         "principal": storage(ctrl, loan_slot(ver.base_slot, u))})
        agg = aggregate_positions(ctrl, rows, int(td), ver, {})
        raw_rows.extend({"controller": ctrl, **r} for r in rows)

        value = int(Decimal(agg.external_collateral_sum) / Decimal(10 ** dec)
                    * Decimal(px) / Decimal(10 ** 18))
        node_values[col] = node_values.get(col, 0) + value
        markets.append(Market(
            address=ctrl, amm_address=amm, collateral_address=col,
            monetary_policy_address=mp.lower(), symbol=sym, origination_class="mint",
            decimals=dec, a_coefficient=a_coef, n_positions=agg.n_positions,
            principal_sum=agg.principal_sum, accrued_interest_sum=agg.accrued_interest_sum,
            gross_debt_sum=agg.gross_debt_sum, net_debt_sum=agg.net_debt_sum,
            surplus_sum=agg.surplus_sum,
            stablecoin_in_position_sum=agg.stablecoin_in_position_sum,
            external_collateral_sum=agg.external_collateral_sum,
            external_collateral_value=value,
            position_completeness=PositionCompleteness(
                sum_position_gross_debt=agg.gross_debt_sum, controller_total_debt=int(td),
                relative_diff=agg.det82_relative_diff, controller_admin_fees=int(af)),
            slot_base_verified=ver.base_slot,
            reads={"gross_debt": _cr(ctrl, "debt(address)", rb),
                   "principal": AbsenceRead(contract=ctrl, method="storage_slot_read",
                                            evidence=f"slot base {ver.base_slot}", block=rb),
                   "total_debt": _cr(ctrl, "total_debt()", rb),
                   "admin_fees": _cr(ctrl, "admin_fees()", rb),                # A-27
                   "decimals": _cr(col, "decimals()", rb),
                   "collateral_price": _cr(amm, "price_oracle()", rb)},
            lineage=["debt_read", "position_netting", "collateral_read", "price_read"]))

    # ---- stabilizer ---------------------------------------------------------
    # R8 / R-B3.3: the kill switch is ONE regulator-level flag applied to every
    # keeper, not a per-keeper read - `PegKeeper.is_killed()` reverts on all
    # five. It is a vyper enum, i.e. a bit flag, from the VERIFIED source of the
    # deployed regulator (`Peg Keeper Regulator`, vyper 0.3.10, 0x36a04caf…),
    # lines 65-67:
    #
    #     enum Killed:
    #         Provide  # 1
    #         Withdraw  # 2
    #
    # and `is_killed: public(Killed)` (line 84) returns those bits. The guards
    # read `if self.is_killed in Killed.Provide` (line 192) and
    # `... in Killed.Withdraw` (line 232), so bit 0 kills Provide and bit 1
    # kills Withdraw, independently. Both keepers' flags therefore carry the
    # SAME provenance - the regulator's own read - which is why it is taken once
    # here rather than per operation.
    killed_raw = rpc.read([Call(reg, "is_killed()", ("uint256",))])[0]
    killed_provide, killed_withdraw = decode_killed(int(killed_raw.one()))
    killed_prov = _cr(reg, "is_killed()", rb)
    ops = []
    for i in range(64):
        r = rpc.read([Call(reg, "peg_keepers(uint256)",
                           ("address", "address", "bool", "bool"), (i,))])[0]
        if not r.ok:
            break
        pk, pool, _iv, _ii = r.require()
        pk, pool = pk.lower(), pool.lower()
        debt, bal, ceil_ = (int(x.one()) for x in rpc.read([
            Call(pk, "debt()", ("uint256",)),
            Call(CRVUSD, "balanceOf(address)", ("uint256",), (pk,)),
            Call(cf, "debt_ceiling(address)", ("uint256",), (pk,))]))
        ops.append(StabilizerOperation(
            operation_address=pk, paired_pool_address=pool, debt_ceiling=ceil_,
            current_debt=debt, balance=bal,
            utilization=None if ceil_ == 0 else Decimal(debt) / Decimal(ceil_),
            utilization_na_reason="ceiling_zero" if ceil_ == 0 else None,
            is_killed_provide=killed_provide, is_killed_withdraw=killed_withdraw,
            reads={"current_debt": _cr(pk, "debt()", rb),
                   "balance": _cr(CRVUSD, "balanceOf(address)", rb, (pk,)),
                   "debt_ceiling": _cr(cf, "debt_ceiling(address)", rb, (pk,)),
                   "is_killed": killed_prov},
            lineage=["stabilizer_debt"]))
    ops = stabilizer_positions(rpc, ops, rb)
    alpha, beta = (int(x.one()) for x in rpc.read([
        Call(reg, "alpha()", ("uint256",)), Call(reg, "beta()", ("uint256",))]))
    stab = StabilizerBlock(
        operations=ops, ceiling_aggregate=sum(o.debt_ceiling for o in ops),
        ceiling_aggregate_lineage=["stabilizer_debt"],
        alpha=Decimal(alpha) / Decimal(10**18), beta=Decimal(beta) / Decimal(10**18),
        reads={"alpha": _cr(reg, "alpha()", rb), "beta": _cr(reg, "beta()", rb)})

    # ---- supply + bridges (three-state) -------------------------------------
    ts = int(rpc.read([Call(CRVUSD, "totalSupply()", ("uint256",))])[0].one())
    # B-11d (DET-89): the token's own `decimals()`, read with provenance at run_block -
    # the one declared leaf `supply.reads.decimals`. The page's base-unit formatter
    # divides by 1e18, so any other value stops assembly before the harness.
    token_decimals = int(rpc.read([Call(CRVUSD, "decimals()", ("uint8",))])[0].one())
    if token_decimals != 18:
        raise AssemblyStop(f"crvUSD decimals() = {token_decimals}; base units assume 18")
    bridge_rows = []
    for b in getattr(cfg, "bridges", []):
        amt = int(rpc.read([Call(CRVUSD, "balanceOf(address)", ("uint256",),
                                 (b["address"],))])[0].one())
        bridge_rows.append(Bridge(
            bridge_address=b["address"], amount=amt, bridge_type=b["bridge_type"],
            reads={"amount": _cr(CRVUSD, "balanceOf(address)", rb, (b["address"],)),
                   "bridge_type": AnalystSupplied(source=b["source"], date=b["date"])}))
    state = "populated" if bridge_rows else "not_configured"
    disclosure = _bridge_disclosure(bridge_rows)
    burn = sum(b.amount for b in bridge_rows if b.bridge_type == "burn_and_mint")
    supply = Supply(total_supply=ts, supply_ruled=ts + burn, bridge_state=state,
                    bridge_disclosure=disclosure, bridges=bridge_rows,
                    # A-27 (P-8.12): Σ (total_debt() - admin_fees()) = Σ (minted - redeemed)
                    origination_sum=sum(m.position_completeness.controller_total_debt
                                        - m.position_completeness.controller_admin_fees
                                        for m in markets)
                    + sum(o.current_debt for o in ops),
                    residual=0, stabilizer_over_supply=Decimal(
                        sum(o.current_debt for o in ops)) / Decimal(ts),
                    reads={"total_supply": _cr(CRVUSD, "totalSupply()", rb),
                           "decimals": _cr(CRVUSD, "decimals()", rb)})
    supply.residual = supply.supply_ruled - supply.origination_sum
    causes, pointer = residual_causes(rpc, repo, cf, markets, ops, rb)
    supply.residual_causes = causes
    supply.residual_unexplained = supply.residual - sum(c.amount for c in causes)
    supply.residual_unexplained_abs = abs(supply.residual_unexplained)     # [residual_gap]
    supply.residual_pointer = pointer

    # ---- nodes --------------------------------------------------------------
    total_value = sum(node_values.values()) or 1
    wr_by_node = {w["node_address"]: w for w in cfg.wallet_registries}
    nodes = []
    for addr, val in node_values.items():
        row = cfg.labels.get(addr)
        resolved, resolved_prov = None, None
        if row is not None and row.label is None and addr in wr_by_node:
            got = resolve_wallet_registry_label(rpc, wr_by_node[addr])
            if got:
                resolved, resolved_prov = got
        label = (row.label if row and row.label else (resolved or "unlisted"))
        disc, _n = (disclosure_fields(cfg, rpc, addr) if label == "recurses" else ({}, 0))
        # DET-81's "price_source provenance per node" (B-9): the node is valued at
        # each of its markets' `price_oracle()`, already read; 0 RPC.
        price_reads = {f"price:{m.address}": m.reads["collateral_price"]
                       for m in markets if m.collateral_address == addr}
        nodes.append(CollateralNode(
            address=addr, symbol=row.symbol if row else "?",
            label=label,
            label_source_address=addr,
            disclosure_cadence=disc.get("disclosure_cadence"),
            last_disclosure_date=disc.get("last_disclosure_date"),
            last_disclosure_block=disc.get("last_disclosure_block"),
            flags=disc.get("flags", []),
            node_class=row.node_class if row else "volatile",
            lst_discount_applies=bool(row.lst_discount_applies) if row else False,
            sell_side_capacity=sell_side_for(cfg, addr,
                                          row.node_class if row else "volatile"),
            value=val, share_of_backing=Decimal(val) / Decimal(total_value),
            reads=({"collateral": _cr(addr, "balanceOf(address)", rb)}
                   | ({"label": resolved_prov} if resolved_prov else {})
                   | price_reads | disc.get("reads", {})),
            lineage=["collateral_read", "price_read"]))

    # ---- oracle rows --------------------------------------------------------
    oracle_rows = []
    for m in markets:
        oc = rpc.read([Call(m.amm_address, "price_oracle_contract()", ("address",))])[0]
        if not oc.ok:
            raise AssemblyStop(f"{m.symbol}: price_oracle_contract() reverted")
        ocl = oc.one().lower()
        win, hops = resolve_ema_window(rpc, ocl, None, cfg.oracle_constituents)
        uc = rpc.read([Call(ocl, "use_chainlink()", ("bool",))])[0]
        ref = next((f for f in cfg.reference_feeds
                    if f["node_address"] == m.collateral_address), None)
        oracle_rows.append(OracleRow(
            node_address=m.collateral_address, market_or_reserve_address=m.address,
            feed_or_source=ocl,
            update_condition=EmaWindow(ema_window_s=win, constituents=hops,
                                       provenance=[_cr(ocl, "ma_exp_time()", rb)]),
            assumption_applied="instant_optimistic_counterfactual",
            counterfactual_ref="EMA_lag",
            reference_feed=(AnalystSupplied(source=ref["source"], date=ref["date"])
                            if ref and ref["kind"] == "chainlink" else "no_reference_feed"),
            market_vs_protocol_oracle_gap=("no_reference_feed"
                                           if not ref or ref["kind"] != "chainlink"
                                           else Decimal(0)),
            staleness_check="not_applicable_ema_oracle",
            use_chainlink=bool(uc.one()) if uc.ok else None))

    # ---- admin surface ------------------------------------------------------
    immutable = all(int.from_bytes(rpc._w3.eth.get_storage_at(
        rpc._w3.to_checksum_address(m.address), EIP1967_IMPL_SLOT,
        block_identifier=rb), "big") == 0 for m in markets)
    # E9 (P-10.13): FR-29 / FR-30 / FR-18's scans; a selector found, or a dispatcher the
    # scan cannot read, contradicts the registered `none` and stops the run (fail-closed)
    from factory.reads import absence_scan
    scans = {}
    for tag in ("FR-18", "FR-29", "FR-30"):
        verdict, evidence = absence_scan(rpc, tag, {CRVUSD: "transfer(address,uint256)",
                                                    cf: "admin()"})
        if verdict != "absent":
            raise AssemblyStop(f"E9: {evidence} - the registry expects absence")
        scans[tag] = evidence
    admin = crvusd_admin_rows(rpc, cfg, cf, reg, rb, immutable=immutable,
                              markets=markets, oracle_rows=oracle_rows, scans=scans,
                              keeper_pools=tuple(o.paired_pool_address for o in ops))

    # ---- per-run pool pass: EXTRACTED to `discovery.py` (P-4.11) ----------
    # The 85 lines that used to sit here now live with the module both adapters
    # import, so GHO runs the same code rather than a second copy. crvUSD passes
    # its keeper pools as the stabilizer set; the rest was already Config-borne.
    try:
        pool_rows, below_floor_count, detectors = build_pool_rows(
            rpc, cfg, fs, http_get, CRVUSD,
            {o.paired_pool_address for o in ops}, prior_pools, rb)
    except AssemblyStopFromDiscovery as exc:
        raise AssemblyStop(str(exc)) from exc

    # ---- lend markets (3.1b): enumerated ONLY to exclude, DET-07 ------------
    lend_rows = [
        LendMarket(address=a, factory=f, index=i,
                   reads={"enumeration": _cr(f, _getter_of(cfg, f), rb, (i,))})
        for a, f, i in discover_lend_markets(rpc, cfg)]
    # P-3.14-class disclosure (3.1b): the prior run carried the three-state
    # STRING, so no lend delta is computable this run. Stated, not triggered -
    # DET-63's letter logs lend counts and never fires on them.
    lend_note = None
    if lend_rows and (_prior is None
                      or not isinstance(_prior.counts.lend_market_count, int)):
        lend_note = ("first integer lend count, no delta - prior run carried "
                     "the three-state string; logged, not triggered (DET-63)")

    # ---- raw dump + header --------------------------------------------------
    raw = json.dumps(raw_rows, sort_keys=True, separators=(",", ":"))
    raw_hash = hashlib.sha256(raw.encode()).hexdigest()
    first = is_first_run(repo / BUNDLES, token)

    bundle = Bundle(
        header=Header(token=token, run_block=rb, block_timestamp=rpc.block_timestamp,
                      run_start_time=rpc.run_start_time, first_run=first,
                      pipeline_version=PIPELINE_VERSION,
                      sheet_hash=cfg.sheet["sheet_hash"], frozen_set_hash=fs_hash,
                      freeze_date=fs["freeze_date"], raw_positions_hash=raw_hash),
        markets=markets, stabilizer=stab, supply=supply, nodes=nodes,
        oracle_rows=oracle_rows,
        redemption_paths=[RedemptionPath(
            r1_path="none", r2_who="no_one", r3_received="n/a", r4_rate="n/a",
            r5_minimum="n/a", r6_gates=[{"kind": "none", "param": None}],
            r7_capacity="n/a", r8="n/a", r9_legal_claim="no_pure_protocol",
            r10_provenance=AbsenceRead(contract=CRVUSD, method="selector_absence_scan",
                                       evidence=scans["FR-18"], block=rb))],
        admin_surface=admin, lend_markets=lend_rows,
        pools=pool_rows, pool_detectors=detectors,
        offvenue_share=read_share(CRVUSD),
        static_metadata=static_metadata_of(cfg),
        counts=Counts(mint_market_count=len(markets),
                      # 3.1b: the ON-CHAIN total across the signed factories,
                      # not the factory count and not the rows' `vaults` field.
                      # Falls back to the three-state string when the lend list
                      # is absent or explicitly empty (P-3.17's three states).
                      lend_market_count=(len(lend_rows) if cfg.lend.det07_exercisable
                                         else cfg.lend.market_count_field),
                      lend_market_count_note=lend_note,
                      below_floor_pool_count=below_floor_count),
        attribution_method="direct",
        first_run_literals=FirstRunLiterals() if first else None)
    return bundle, {"raw": raw, "raw_hash": raw_hash, "rows": raw_rows}



def static_metadata_of(cfg: Config) -> StaticMetadata:
    """DET-73 (B-9): the signed structured block and the counterparty line, from
    the mirror - replacing the three adapters' hardcoded `none` literals."""
    a = cfg.audit_status
    return StaticMetadata(audits=a["audits"], bug_bounty=a["bug_bounty"],
                          last_material_change_audited=a["last_material_change_audited"],
                          staleness_date=a["staleness_date"],
                          counterparties=cfg.sheet["counterparties"])


def _event_log(repo: pathlib.Path, token: str) -> pathlib.Path:
    """The per-token event log. `crvUSD` -> `out/logs/events_crvusd.jsonl`,
    the committed path unchanged (P-3.46)."""
    return repo / f"out/logs/events_{token.lower()}.jsonl"


# ---- token dispatch --------------------------------------------------------
# P-4.02: `run.py` takes one required positional token and dispatches on this
# dict. NAMED IMPLEMENTER DEFAULT, the DET-66 `NotYetImplemented` pattern
# (P-3.44): a token with no assembly raises `AssemblyStop` naming the token
# and the step that owes it. The lookup runs BEFORE the config load and
# before `RpcClient` is constructed, so an unbuilt adapter cannot reach the
# network. Steps 4B and 4C delete their `OWED` row when the adapter lands.
ASSEMBLIES = {"crvUSD": assemble, "GHO": gho_adapter.assemble,
              "LUSD": lusd_adapter.assemble,
              "USDe": usde_adapter.assemble,                    # P-10.06
              "USDtb": usdtb_adapter.assemble,                  # P-12.04
              "USDS": usds_adapter.assemble,                    # P-13.04
              "RLUSD": rlusd_adapter.assemble,                  # P-14.04
              "BOLD": bold_adapter.assemble}                    # P-11.10
# EMPTY at P-4.16: the three pilot adapters all exist. The dict stays because
# the shape is the contract - a fourth token (USDe, Step 10) gets a row here
# and stops before any RPC call until its adapter lands.
OWED: dict[str, str] = {}


# R8's helper. The token address is a per-token fact, so it comes from that
# token's own signed root - crvUSD's is the module constant it has always been,
# and a token with no such root returns "" rather than a wrong address, which
# `fetch_supply_confirmations` reads as a MISSING confirmation (P-4.16).
_TOKEN_ROOT = {"GHO": "gho_token", "LUSD": "lusd_token",
               "USDe": "usde_token",                     # P-10.05, with TOKEN_FILES["USDe"]
               "USDtb": "usdtb_token",                   # P-12.04
               "USDS": "usds_token",                     # P-13.04
               "RLUSD": "rlusd_token",                   # P-14.04
               "BOLD": "bold_token"}                     # P-11.10


def _token_address(cfg: Config, token: str) -> str:
    if token == "crvUSD":
        return CRVUSD
    root_id = _TOKEN_ROOT.get(token)
    return cfg.roots[root_id].address if root_id in cfg.roots else ""


def _assembly_for(token: str):
    if token in ASSEMBLIES:
        return ASSEMBLIES[token]
    if token in OWED:
        raise AssemblyStop(f"no adapter for {token} yet - owed by {OWED[token]}")
    raise AssemblyStop(f"unknown token {token!r} - pilot tokens are "
                       f"{', '.join([*ASSEMBLIES, *OWED])}")


def execute(repo: pathlib.Path, rpc_url: str, token: str) -> dict:
    """Assemble, gate, promote. Promotion is unreachable on a Level 3."""
    assembly = _assembly_for(token)     # before config load, before any RPC
    cfg = load(repo / "config", token)
    rpc = RpcClient(rpc_url)
    t0 = time.time()
    bundle, extra = assembly(cfg, rpc, repo, token)
    ctx = harness_ctx(repo, cfg, bundle, token)
    outcome = run_harness(bundle, ctx)            # raises => nothing below runs
    return _promote(repo, cfg, token, bundle, extra, outcome, t0)


def harness_ctx(repo: pathlib.Path, cfg: Config, bundle: Bundle, token: str) -> dict:
    """The S0/S1 context, shared by `execute` and the gate record (B-10), which
    re-evaluates S0/S1 over the promoted bundle without raising."""
    from factory.rubric import read_archetype_markers, read_trigger_table
    # B-12 (finding 8): DET-12 S0's comparand is rubric §3 as printed, parsed here -
    # the harness does no file I/O (P-3.43 R1).
    return {"labels": cfg.labels, "printed_trigger_table": read_trigger_table(repo),
            # archetype #2 (P-10.07): DET-55's attested rows (A-35), DET-90's label rows
            "attested_rows": cfg.attested_rows, "label_rows": cfg.label_rows,
            "category_nodes": cfg.category_nodes,       # archetype #3: DET-08's node set
            "class_nodes": cfg.class_nodes,             # archetype #4: DET-55's class rows
            "archetype_markers": read_archetype_markers(repo),                # A-48
           "sheet": cfg.sheet, "roots": cfg.roots,
           "today": _harness.today(),     # one date source, pinnable in tests (P-14.02)
           "is_first_run": bundle.header.first_run,
           # the delta checks (DET-62/63/65) need the last successful run; it is
           # None exactly when first_run is true, which DET-86 cross-checks.
           "prior_bundle": load_prior(repo / BUNDLES, token,
                                      bundle.header.run_block),
           "ledger_baseline": cfg.ledger_baseline,             # A-82 (P-15.03)
           # DET-62's two confirmation legs (P-3.19 / P-3.39). Injected rather
           # than imported inside the harness so the branch is stubbable; the
           # legs are read ONLY if the > 0.25 jump branch opens, so an ordinary
           # run makes zero HTTP calls for DET-62.
           "http_get": catalog_get,
           # R8 (P-4.13): the TOKEN'S OWN address, never crvUSD's constant.
           "token_address": _token_address(cfg, token),
           "etherscan_api_key": _env(repo, "ETHERSCAN_API_KEY"),
           # DET-10(a) and DET-77's second limb chain to the event log; the
           # harness does no file I/O of its own (P-3.43 ruling 1).
           "event_log": read_event_log(_event_log(repo, token)),
           "last_event": last_event,
           # DET-10(b)'s comparand and (d)-ii's last-run ratios. Both come from
           # OUTSIDE the bundle so the gate compares the emitted table against
           # the signed set file and the prior run, never against itself.
           # P-10.06: a token before its first freeze has no set file; the three
           # set-derived entries are empty and the DET-10/29 rows that read them
           # route on the absence (USDe's first runs).
           "frozen_set_members": (fs_members(cfg.frozen_set_path)
                                  if cfg.frozen_set_path.exists() else set()),
           # DET-29(a) (B-8): the set file's own properties, parsed here so
           # the harness stays free of file I/O.
           "frozen_set": (json.loads(cfg.frozen_set_path.read_text(encoding="utf-8"))
                          if cfg.frozen_set_path.exists() else None),
           "last_run_ratio": (last_run_ratios(repo / BUNDLES, token,
                                              cfg.frozen_set_path,
                                              bundle.header.run_block)
                              if cfg.frozen_set_path.exists() else {})}


def write_raw(repo, token: str, run_block: int, raw: str, *, disclosures: bool = False) -> None:
    """The raw dump at `out/raw/<run_block>.json` (gitignored), which
    `stress.assert_raw_hash` reads. A token whose raw dump IS its disclosure
    snapshot set also writes the same bytes, tracked, to
    `out/disclosures/<token>/<run_block>.json` (Q42, P-10.03): the copy at
    `out/raw` keeps the stress loader unchanged."""
    (repo / "out/raw").mkdir(parents=True, exist_ok=True)
    (repo / f"out/raw/{run_block}.json").write_text(raw, encoding="utf-8", newline="")
    if disclosures:
        d = repo / "out/disclosures" / token
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{run_block}.json").write_text(raw, encoding="utf-8", newline="")


def _promote(repo, cfg, token, bundle, extra, outcome, t0) -> dict:

    # B-9 (P-7.05 S14): S0/S1 results are NOT stamped onto the bundle - they
    # were written after `finalise()`, outside the hash preimage, so the stored
    # artifact never replayed its own hash. They are returned and printed; the
    # gate record (R13, B-10) is their home.
    stamped, h = finalise(bundle)

    # PROMOTION IS LAST (ruled 2026-09-09, P-4.11). It used to be the first
    # thing after the gate, so a failure in the sheet generator left a PROMOTED
    # bundle behind - which is not a cosmetic mess: a file in
    # `out/bundles/<token>/` is what `is_first_run` and `load_prior` read, so a
    # crashed run silently became the next run's prior and flipped its
    # first-run state. GHO's first invocation did exactly that. Everything that
    # can still fail now runs BEFORE the write.
    biggest = None
    if extra.get("rows"):
        biggest = max(extra["rows"], key=lambda r: r["gross_debt"])
    # The sheet is per-token: crvUSD's ten items are LLAMMA-shaped and GHO's
    # are facilitator/GSM-shaped, so the generator dispatches rather than one
    # sheet pretending to cover both (P-4.11).
    if token == "GHO":
        sheet_path = write_spotcheck_gho(stamped, repo / "out/spotcheck/GHO",
                                         gho=cfg.root("gho_token").address)
    elif token == "USDe":                              # P-10.09: archetype #2's sheet
        from factory.spotcheck import write_spotcheck_usde
        sheet_path = write_spotcheck_usde(stamped, repo / "out/spotcheck")
    elif token == "USDtb":                             # P-12.04: archetype #3
        from factory.spotcheck import write_spotcheck_usdtb
        sheet_path = write_spotcheck_usdtb(stamped, repo / "out/spotcheck")
    elif token == "RLUSD":                             # P-14.04: archetype #3, A-80
        from factory.spotcheck import write_spotcheck_rlusd
        sheet_path = write_spotcheck_rlusd(stamped, repo / "out/spotcheck")
    elif token == "USDS":                              # P-13.04: archetype #4
        from factory.spotcheck import write_spotcheck_usds
        sheet_path = write_spotcheck_usds(stamped, repo / "out/spotcheck")
    elif token == "BOLD":                              # P-11.10
        sheet_path = write_spotcheck_bold(stamped, repo / "out/spotcheck/BOLD",
                                          bold=cfg.root("bold_token").address,
                                          extra=extra)
    elif token == "LUSD":
        sheet_path = write_spotcheck_lusd(stamped, repo / "out/spotcheck/LUSD",
                                          lusd=cfg.root("lusd_token").address,
                                          extra=extra)
    else:
        sheet_path = write_spotcheck(
            stamped, repo / "out/spotcheck", crvusd=CRVUSD,
            controller_factory=cfg.root("controller_factory").address,
            biggest_position=biggest)

    write_raw(repo, token, stamped.header.run_block, extra["raw"],
              disclosures=bool(extra.get("disclosures")))
    out = repo / BUNDLES / token
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{stamped.header.run_block}.json").write_text(
        serialise_for_disk(stamped), encoding="utf-8", newline="")
    return {"bundle": stamped, "hash": h, "outcome": outcome, "spotcheck": sheet_path,
            "seconds": round(time.time() - t0, 1)}


# --------------------------------------------------------------- entry ------
# 0.5(c), P-3.42: the run entry point. Ruled in because the record could not
# otherwise state how a run is invoked, and the Step-8 cron needs the same
# entry point. Minimal by ruling: no argparse, no options.
#
# P-4.02: ONE REQUIRED POSITIONAL TOKEN -- `sys.argv[1]`, nothing else. No
# default and no env var: a run must say which token it is for, and a typo
# must stop rather than silently produce the wrong token's report.
#
# RPC URL source, named implementer default: `ETH_RPC_URL` from the process
# environment, falling back to the `ETH_RPC_URL=` line of `.env` at the repo
# root. The fallback exists because NOTHING in the tracked tree has ever read
# an environment variable (runs 1 and 2 passed the URL into `execute()` from
# an uncommitted one-liner), while `.env` is the ruled home for the key
# (P-3.05; `.env.example`). Without it the documented invocation would not
# run on this repo as configured.


def _rpc_url(repo: pathlib.Path) -> str:
    url = _env(repo, "ETH_RPC_URL")
    if not url:
        raise AssemblyStop("ETH_RPC_URL not set in the environment or .env")
    return url


if __name__ == "__main__":
    _repo = pathlib.Path(__file__).resolve().parents[2]
    _token = sys.argv[1] if len(sys.argv) > 1 else None
    try:
        if _token is None:
            raise AssemblyStop("usage: python -m factory.run <TOKEN>  "
                               "(crvUSD | GHO | LUSD)")
        _r = execute(_repo, _rpc_url(_repo), _token)
    except Exception as exc:                                  # a raised stop
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        from factory import halt  # A-63: a refusal is logged
        _fired = halt.refusal(exc)
        if _fired is not None:
            print(halt.line("run", f"{type(exc).__name__}: {exc}", _fired), flush=True)
        raise SystemExit(1) from None
    _o = _r["outcome"]
    print(f"token {_token} | run_block {_r['bundle'].header.run_block} | "
          f"bundle {_r['hash'][:8]} | "
          f"gates {sum(1 for g in _o.results if g.result == 'pass')}/{len(_o.results)} pass"
          f" | worst_level {_o.worst_level} | {_r['seconds']}s | spotcheck {_r['spotcheck']}")
    print("S0/S1: " + " ".join(f"{g.entry_id}={g.result}" for g in _o.results))
    print("triggers: " + (", ".join(f"{t}(L{lvl})" for t, lvl in _o.triggers) or "none"))
