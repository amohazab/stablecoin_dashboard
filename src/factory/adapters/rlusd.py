"""Step 14: the RLUSD adapter - archetype #3's second token (memo #3 and its RLUSD deltas).

It reads the signed sheet's registry (intake-sheet-rlusd.md, FR-R01..FR-R14) and reuses
the USDtb adapter's archetype-#3 machinery (the as-of bisection, the supply-fall replay,
the Ethena cross-reference, pool discovery). RLUSD's differences are the sheet's: six
AccessControl roles (A-80), an account freeze in place of a blocklist role, a UUPS proxy
(no ProxyAdmin), a Wormhole NTT manager in burning mode as the bridge, and Ripple's
weighted MultiSign as the role holders. Every read carries `run_block` except A-64's
as-of supply read.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import time

from eth_utils import keccak

from factory import reserve_profile as rp
from factory.adapters.gho import role_holders
from factory.adapters.usde import _cr, _cs, _has_selector, holder_kind
from factory.adapters.usdtb import (
    ASSET_FREEZERS,
    CEILING_SETTERS,
    FALL_SPAN_BLOCKS,
    FALL_WINDOW_BLOCKS,
    ORACLE_SETTERS,
    SLOT_ADMIN,
    SLOT_IMPLEMENTATION,
    TRANSFER_TOPIC,
    ZERO_TOPIC,
    as_of_block,
    ethena_addresses,
    largest_fall,
)
from factory.discovery import (
    AssemblyStopFromDiscovery,
    build_pool_rows,
    catalog_get,
    fetch_candidates,
    value_candidates,
)
from factory.logbook import is_first_run, load_prior
from factory.logs_pointer import default_transport, env, get_logs
from factory.offvenue import read_share
from factory.provenance import AbsenceRead, AnalystSupplied
from factory.rpc import Call
from factory.schema import (
    AdminRow,
    AsOfRead,
    Bridge,
    Bundle,
    Counts,
    FirstRunLiterals,
    Header,
    PoolDetectors,
    RedemptionPath,
    ReserveBlock,
    Signers,
    StabilizerBlock,
    Supply,
    SyntheticRead,
)

_BUNDLES = __import__("pathlib").Path("out/bundles")
# NAMED IMPLEMENTER DEFAULT: the role and freeze log walks start before RLUSD's deployment
# (its first `Upgraded` event is at block 20492031, 2024-08-09; P-14.01).
LOGS_FROM_BLOCK = 20_000_000
NTT_MODE_BURNING = 1                       # Wormhole NttManager.Mode {LOCKING, BURNING}
ACCOUNT_PAUSED = "0x" + keccak(text="AccountPaused(address)").hex().removeprefix("0x")
ACCOUNT_UNPAUSED = "0x" + keccak(text="AccountUnpaused(address)").hex().removeprefix("0x")


class RlusdAdapterStop(Exception):
    """A read the sheet requires failed, or a fact the sheet signs no longer holds."""


def ripple_holder_kind(rpc, addr: str) -> tuple[str, int | None, dict | None]:
    """Ripple's `MultiSign` answers `quorum()` and `signers()` (weighted signers, no delay;
    P-14.01) and no `getThreshold()`, so the shared probe would call it automated. Either
    getter failing leaves the shared classifier's answer."""
    if rpc.code(addr) in ("0x", "0x0", ""):
        return "eoa", None, None
    r = rpc.read([Call(addr, "quorum()", ("uint256",)), Call(addr, "signers()", ("address[]",))])
    if r[0].ok and r[1].ok:
        signers = [s.lower() for s in r[1].one()]
        w = rpc.read([Call(addr, "signerWeight(address)", ("uint8",), (_cs(s),)) for s in signers])
        return "multisig", None, {"quorum": int(r[0].one()), "signers": len(signers),
                                  "weight_sum": sum(int(x.one()) for x in w)}
    kind, delay = holder_kind(rpc, addr)
    return kind, delay, None


def frozen_accounts(tkn: str, rpc, http, key: str) -> tuple[list[str], int, list]:
    """POINTER: AccountPaused / AccountUnpaused (the account in `data`); VERDICT:
    `accountPaused` at `run_block`."""
    cand, walked = set(), []
    for topic in (ACCOUNT_PAUSED, ACCOUNT_UNPAUSED):
        p = get_logs(tkn, [topic], LOGS_FROM_BLOCK, rpc.run_block, http, key)
        walked.append(p.record())
        cand |= {"0x" + row.data[-40:].lower() for row in p.rows}
    uniq = sorted(cand)
    res = rpc.read([Call(tkn, "accountPaused(address)", ("bool",), (_cs(a),)) for a in uniq])
    return [a for a, r in zip(uniq, res, strict=True) if r.require() and r.one()], len(uniq), walked


def assemble(cfg, rpc, repo, token: str, http_get=None):
    res = build(cfg, rpc, repo, http_get=http_get or catalog_get)
    return res["bundle"], res


def build(cfg, rpc, repo, http_get=catalog_get, pointer=None) -> dict:
    t0 = time.perf_counter()
    rb = rpc.run_block
    tkn = cfg.root("rlusd_token").address
    ntt = cfg.root("ntt_manager").address
    http = pointer or default_transport(repo)
    key = env(repo, "ETHERSCAN_API_KEY")
    exam = cfg.sheet["examination"]
    roles = rp.profile("RLUSD")["roles"]
    R: dict[str, SyntheticRead] = {}
    reg = {r["tag_id"]: r for r in cfg.sheet.get("first_run_read", [])}

    def put(tag, value, prov):
        R[tag] = SyntheticRead(tag_id=tag, field_path=reg[tag]["bundle_field_path"],
                               value=value, provenance=prov if isinstance(prov, list) else [prov])

    # ---- token and bridge -------------------------------------------------------------
    c = rpc.read([Call(tkn, "totalSupply()", ("uint256",)),
                  Call(tkn, "decimals()", ("uint8",)),
                  Call(tkn, "paused()", ("bool",)),
                  Call(tkn, "balanceOf(address)", ("uint256",), (_cs(ntt),)),
                  Call(ntt, "token()", ("address",)),
                  Call(ntt, "getMode()", ("uint8",))])
    for r in c:
        r.require()
    total, dec = int(c[0].one()), int(c[1].one())
    if dec != 18:
        raise RlusdAdapterStop(f"RLUSD decimals() = {dec}; base units assume 18")
    if c[4].one().lower() != tkn:
        raise RlusdAdapterStop("NttManager token() is not RLUSD")
    mode = int(c[5].one())
    if mode != NTT_MODE_BURNING:
        raise RlusdAdapterStop(f"NttManager getMode() = {mode}; the sheet signs burning (1)")
    paused, escrow = bool(c[2].one()), int(c[3].one())
    put("FR-R01", total, c[0].provenance)

    impl = "0x" + rpc.storage(tkn, SLOT_IMPLEMENTATION)[-40:].lower()
    admin_slot = "0x" + rpc.storage(tkn, SLOT_ADMIN)[-40:].lower()
    if int(admin_slot, 16) != 0:
        raise RlusdAdapterStop(f"admin slot {admin_slot}: the sheet signs a UUPS proxy")
    put("FR-R02", {"implementation": impl, "admin": admin_slot},
        [AbsenceRead(contract=tkn, method="eip1967_slot_read",
                     evidence=f"implementation {impl}, admin {admin_slot} (UUPS)", block=rb)])
    put("FR-R03", {"token": c[4].one().lower(), "mode": mode},
        [c[4].provenance, c[5].provenance])

    # RLUSD's role ids are the token's own constants (`MINTER_ROLE()` ...), not the
    # keccak of their names: each is read from its getter at run_block (P-14.04 rehearsal).
    named = [label for label in roles.values() if label != "DEFAULT_ADMIN"]
    ids = dict(zip(named, (r.require()[0] for r in rpc.read(
        [Call(tkn, f"{label}()", ("bytes32",)) for label in named])), strict=True))
    holders: dict[str, list[str]] = {}
    for name, label in roles.items():
        rid = b"\x00" * 32 if label == "DEFAULT_ADMIN" else ids[label]
        held, _ptrs, _n = role_holders(tkn, rid, rpc, http, key, LOGS_FROM_BLOCK)
        holders[name] = sorted(h.lower() for h in held)
    role_prov = {k: _cr(tkn, "hasRole(bytes32,address)", rb, [v]) for k, v in roles.items()}
    put("FR-R04", holders, list(role_prov.values()))
    put("FR-R05", paused, c[2].provenance)
    frozen, candidates, walked = frozen_accounts(tkn, rpc, http, key)
    put("FR-R06", {"frozen": len(frozen), "candidates": candidates, "pointer": walked},
        _cr(tkn, "accountPaused(address)", rb))
    every = sorted({h for hs in holders.values() for h in hs})
    kinds = {h: ripple_holder_kind(rpc, h) for h in every}
    put("FR-R07", {h: {"kind": kinds[h][0], **(kinds[h][2] or {})} for h in every},
        [AbsenceRead(contract=h, method="selector_absence_scan",
                     evidence=f"holder kind {kinds[h][0]} from eth_getCode and probes",
                     block=rb) for h in every])
    put("FR-R08", escrow, c[3].provenance)

    # ---- reference feed: a market price, never backing --------------------------------
    feed = cfg.market_feed["address"].lower()
    f = rpc.read([Call(feed, "latestRoundData()",
                       ("uint80", "int256", "uint256", "uint256", "uint80")),
                  Call(feed, "decimals()", ("uint8",)),
                  Call(feed, "description()", ("string",))])
    if f[2].one() != cfg.market_feed["description"]:
        raise RlusdAdapterStop(f"reference feed describes itself as {f[2].one()!r}")
    put("FR-R09", {"feed": feed, "answer": int(f[0].require()[1]),
                   "decimals": int(f[1].one()), "updated_at": int(f[0].require()[3])},
        [f[0].provenance, f[1].provenance])

    # ---- the as-of read (A-64; RLUSD: the later report date, D-2) ------------------------
    second = int(_dt.datetime.fromisoformat(exam["as_of"].replace("Z", "+00:00")).timestamp())
    blk, ts, nts = as_of_block(rpc, second)
    asof_read = rpc.read_as_of(Call(tkn, "totalSupply()", ("uint256",)), blk)
    asof_supply = int(asof_read.one())
    asof = AsOfRead(as_of_second=second, block=blk, block_timestamp=ts,
                    next_block_timestamp=nts, total_supply=asof_supply,
                    reads={"total_supply": asof_read.provenance})
    put("FR-R10", {"block": blk, "block_timestamp": ts, "next_block_timestamp": nts,
                   "total_supply": asof_supply}, asof_read.provenance)

    # ---- row 1's reference point --------------------------------------------------------
    start = rb - FALL_SPAN_BLOCKS
    events, walked = [], []
    for sign, topics in ((1, [TRANSFER_TOPIC, ZERO_TOPIC]),
                         (-1, [TRANSFER_TOPIC, None, ZERO_TOPIC])):
        p = get_logs(tkn, topics, start + 1, rb, http, key)
        walked.append(p.record())
        events += [(row.block, sign * int(row.data, 16)) for row in p.rows]
    fall = largest_fall(events, total, start, rb)
    put("FR-R11", {**fall, "window_blocks": FALL_WINDOW_BLOCKS, "span_blocks": FALL_SPAN_BLOCKS,
                   "pointer": walked}, _cr(tkn, "totalSupply()", rb))

    # ---- pools --------------------------------------------------------------------------
    floor = int(cfg.pool_set["floor_usd"])
    fs = fs_hash = None
    detectors = PoolDetectors(baseline_source="freeze_set_file",
                              baseline_note="no frozen set yet: the first freeze is owed")
    pool_rows, below = [], 0
    try:
        if cfg.frozen_set_path.exists():
            fs = json.loads(cfg.frozen_set_path.read_text(encoding="utf-8"))
            fs_hash = hashlib.sha256(cfg.frozen_set_path.read_bytes()).hexdigest()[:8]
            prior = load_prior(_BUNDLES, cfg.token, rb)
            prior_pools = ({q.address: {"tvl_at_par": q.tvl_at_par} for q in prior.pools}
                           if prior else {})
            pool_rows, below, detectors = build_pool_rows(rpc, cfg, fs, http_get, tkn, set(),
                                                          prior_pools, rb)
            found = pool_rows
        else:
            cands = fetch_candidates(http_get, ["factory-stable-ng"])
            found = value_candidates(rpc, cands, tkn, set(cfg.paired) | {tkn})
    except AssemblyStopFromDiscovery as exc:
        raise RlusdAdapterStop(str(exc)) from exc
    above = sorted(((q.address, q.tvl_at_par, list(q.paired_assets)) for q in found
                    if q.tvl_at_par >= floor), key=lambda x: -x[1])
    put("FR-R12", {"registry_classes": ["factory-stable-ng"], "discovered": len(found),
                   "above_floor": [{"pool": a, "tvl_at_par": t, "paired": q}
                                   for a, t, q in above],
                   "frozen_set": ({"pools": [x["address"] for x in fs["pools"]],
                                   "freeze_block": fs["freeze_block"],
                                   "freeze_coverage": fs["freeze_coverage"],
                                   "set_file_hash": fs_hash} if fs else None)},
        [_cr(a, "balances(uint256)", rb) for a, _, _ in above] or [_cr(tkn, "totalSupply()", rb)])
    off = read_share(tkn)
    put("FR-R13", str(off.x) if off.x is not None else off.literal,
        AnalystSupplied(source=off.source, date=off.date))

    # ---- held at Ethena's addresses (USDtb's FR-T15 line, the same code; RL4) ---------------
    addrs = ethena_addresses(repo)
    res = rpc.read([Call(tkn, "balanceOf(address)", ("uint256",), (_cs(a),)) for a in addrs])
    held = {a: int(r.one()) for a, r in zip(addrs, res, strict=True)}
    put("FR-R14", {"balances": held, "total": sum(held.values()),
                   "source": "intake-sheet-usde.md: Reserve Fund, EthenaMinting V2, "
                             "Ethereum attestation wallets"},
        [r.provenance for r in res])

    # ---- admin surface (memo #3 §13) ---------------------------------------------------------
    code = rpc.code(impl)

    def held_row(power, holder, prov):
        kind, delay, ms = kinds[holder]
        # REVIEWER DECISION (P-14.04; overrulable by Amin): Ripple's MultiSign is weighted,
        # so DET-68's m-of-n is in weight units - threshold = quorum(), count = the
        # signers' weight sum (equal to the signer count where every weight is 1).
        # Identity: no issuer document names the signers (P-14.01, R§7), so `undisclosed`.
        signers = (Signers(threshold=ms["quorum"], count=ms["weight_sum"], identity="undisclosed")
                   if kind == "multisig" and ms else None)
        return AdminRow(power=power, holder_address=holder, holder_type=kind,
                        delay_seconds=delay or 0, delay_bucket="none",
                        upgradeability="proxy_upgradeable", scope=[tkn], provenance=prov,
                        signers=signers)

    def none_row(power, sigs):
        hits = [s for s in sigs if _has_selector(code, s)]
        if hits:
            raise RlusdAdapterStop(f"{power}: the implementation carries {hits}; the sheet "
                                   "signs no holder for this power")
        return AdminRow(power=power, holder_address=None, holder_type="none",
                        delay_seconds=0, delay_bucket="none",
                        upgradeability="proxy_upgradeable", scope=[],
                        provenance=AbsenceRead(contract=impl, method="selector_absence_scan",
                                               evidence="absent: " + ", ".join(sigs), block=rb))

    def one(name):
        """The row's holder: the signed comparand's MultiSign when it holds the role (P-12.04's
        reviewer decision); the full set stays in the bundle and DET-93 compares it."""
        got = holders[name]
        if not got:
            raise RlusdAdapterStop(f"role {name} has no holder")
        want = cfg.sheet["comparands"][name]
        want = [w for w in (want if isinstance(want, list) else [want]) if w != ntt]
        return next((w for w in want if w in got), got[0])

    admin = [held_row("mint", one("minter"), role_prov["minter"]),
             held_row("seize", one("clawbacker"), role_prov["clawbacker"]),
             held_row("upgrade", one("upgrader"), role_prov["upgrader"]),
             held_row("set_parameters", one("default_admin"), role_prov["default_admin"]),
             held_row("pause", one("pauser"), role_prov["pauser"]),
             held_row("blacklist_address", one("pauser"), role_prov["pauser"]),
             none_row("set_ceiling", CEILING_SETTERS),
             none_row("set_oracle", ORACLE_SETTERS),
             none_row("freeze_asset", ASSET_FREEZERS)]

    # ---- the CDP-shaped fields -------------------------------------------------------------
    raw = json.dumps({k: v.value for k, v in sorted(R.items())}, sort_keys=True,
                     separators=(",", ":"), default=str)
    bridge = Bridge(bridge_address=ntt, amount=escrow, bridge_type="burn_and_mint",
                    reads={"amount": c[3].provenance,
                           "bridge_type": AnalystSupplied(source=cfg.bridges[0]["source"],
                                                          date=cfg.bridges[0]["date"])})
    supply = Supply(
        total_supply=total, supply_ruled=total, bridge_state="populated",
        bridge_disclosure=(f"one burn_and_mint bridge, the Wormhole NTT manager (burning mode), "
                           f"holds {escrow} RLUSD; RLUSD leaving Ethereum is burned here; the XRP "
                           "Ledger and the other networks are not read"),
        bridges=[bridge], origination_sum=total, residual=0, residual_unexplained=0,
        stabilizer_over_supply=0,
        reads={"total_supply": c[0].provenance, "decimals": c[1].provenance})
    redemption = RedemptionPath(
        r1_path="issuer_offchain", r2_who="whitelisted", r3_received="US dollars",
        r4_rate="face_value", r5_minimum="none",
        r6_gates=[{"kind": "pausable", "param": None}], r7_capacity="unbounded",
        r8="discretionary", r9_legal_claim="disclaimed",
        r10_provenance=AnalystSupplied(
            source="intake-sheet-rlusd.md, Redemption-rights: RLUSD User Terms, last updated "
                   "2026-11-16", date=_dt.date(2026, 12, 22)))
    from factory.run import static_metadata_of
    first_run = is_first_run(_BUNDLES, "RLUSD")
    bundle = Bundle(
        header=Header(token="RLUSD", run_block=rb, block_timestamp=rpc.block_timestamp,
                      run_start_time=rpc.run_start_time, first_run=first_run,
                      pipeline_version="0.1.0", sheet_hash=cfg.sheet["sheet_hash"],
                      frozen_set_hash=fs_hash, freeze_date=fs["freeze_date"] if fs else None,
                      raw_positions_hash=hashlib.sha256(raw.encode()).hexdigest()),
        markets=[], stabilizer=StabilizerBlock(operations=[], ceiling_aggregate=0,
                                               ceiling_aggregate_lineage=[]),
        supply=supply, nodes=[], oracle_rows=[], redemption_paths=[redemption],
        admin_surface=admin, lend_markets=[], pools=pool_rows, pool_detectors=detectors,
        offvenue_share=off, static_metadata=static_metadata_of(cfg),
        counts=Counts(mint_market_count=0, lend_market_count=cfg.lend.market_count_field,
                      below_floor_pool_count=below,
                      lend_market_count_note="no lend markets in this archetype",
                      facilitator_count="n/a", gsm_count=0),
        attribution_method=cfg.sheet["attribution_method"],
        first_run_literals=FirstRunLiterals() if first_run else None,
        reserve=ReserveBlock(reads=dict(sorted(R.items())), lines=rp.lines(exam),
                             chains=list(cfg.sheet["networks"]), implementation=impl,
                             role_holders=holders, as_of=asof))
    return {"bundle": bundle, "raw": raw, "kinds": kinds, "fall": fall, "frozen": frozen,
            "seconds": time.perf_counter() - t0}
