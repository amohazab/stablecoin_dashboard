"""Step 12: the USDtb adapter - archetype #3 (reserve-backed, attestation-verified).

It reads the signed sheet's registry (intake-sheet-usdtb.md, FR-T01..FR-T15). The
backing is the sheet's keyed examination values (memo #3 §2): nothing here re-values or
re-reads a reserve asset. On chain, every read carries `run_block` except one: the
as-of supply read at the second declared pin (A-64; memo #3 §2). Role holders are found
by POINTER (Etherscan logs) and confirmed by VERDICT (`hasRole` at `run_block`). The
CDP-shaped bundle fields carry ruled empties; the reads sit in `bundle.reserve`.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import pathlib
import re
import time

from eth_utils import keccak

from factory.adapters.gho import role_holders
from factory.adapters.usde import _cr, _cs, _has_selector, holder_kind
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
    StabilizerBlock,
    Supply,
    SyntheticRead,
)

_BUNDLES = pathlib.Path("out/bundles")
ZERO_TOPIC = "0x" + "00" * 32
TRANSFER_TOPIC = "0x" + keccak(text="Transfer(address,address,uint256)").hex().removeprefix("0x")
# EIP-1967 slots
SLOT_IMPLEMENTATION = "0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc"
SLOT_ADMIN = "0xb53127684a568b3173ae13b9f8a6016e243e63b6e8ee1178d6a717850b5d6103"
# NAMED IMPLEMENTER DEFAULT: the role-log walks start before USDtb's deployment (2024).
LOGS_FROM_BLOCK = 20_000_000
# Memo #3 §6: the reference point's window and span
FALL_WINDOW_BLOCKS = 50_400
FALL_SPAN_BLOCKS = 2_628_000
ROLES = {"default_admin": None, "minter_burner": "MINTER_BURNER_ROLE",
         "blocklister": "BLOCKLISTER_ROLE", "pauser": "PAUSER_ROLE"}
BLOCKED_ROLE = "BLACKLISTED_ROLE"
# selector scans behind the three `none` powers (absence evidence over the implementation)
CEILING_SETTERS = ("setMintLimit(uint256)", "setMaxMintPerBlock(uint256)",
                   "setSupplyCap(uint256)")
ORACLE_SETTERS = ("setOracle(address)", "setPriceOracle(address)", "setPriceFeed(address)")
ASSET_FREEZERS = ("setSupportedAsset(address,bool)", "disableAsset(address)",
                  "removeSupportedAsset(address)")


class UsdtbAdapterStop(Exception):
    """A read the sheet requires failed."""


def ethena_addresses(repo: pathlib.Path) -> list[str]:
    """The sheet's cross-reference (P-12.02): the signed USDe sheet's Reserve Fund and
    EthenaMinting V2 contract rows and the Ethereum row of its dated wallet table."""
    lines = (repo / "docs/context/intake-sheet-usde.md").read_text(encoding="utf-8").split("\n")
    out = []
    for name in ("| Reserve Fund (Safe) |", "| EthenaMinting V2 |"):
        rows = [ln for ln in lines if ln.startswith(name)]
        if len(rows) != 1:
            raise UsdtbAdapterStop(f"USDe sheet: {len(rows)} rows for {name}")
        out.append(rows[0].split("|")[2].strip().lower())
    start = next((i for i, ln in enumerate(lines)
                  if ln.startswith("| Wallet | Chain | Read |")), None)
    if start is None:
        raise UsdtbAdapterStop("USDe sheet: the dated wallet table is absent")
    eth = [c for ln in lines[start + 2:start + 8] if ln.startswith("| 0x")
           for c in re.findall(r"0x[0-9a-fA-F]{40}", ln.split("|")[1])]
    if not eth:
        raise UsdtbAdapterStop("USDe sheet: no Ethereum wallet row")
    return list(dict.fromkeys([*out, *(a.lower() for a in eth)]))


def largest_fall(events: list[tuple[int, int]], end_supply: int, start_block: int,
                 end_block: int, window: int = FALL_WINDOW_BLOCKS) -> dict:
    """The largest fall of supply over any `window` blocks inside [start, end], from
    mint (+) and burn (-) events `(block, delta)`. Supply at a block is after that
    block's events; the starting supply is replayed backwards from `end_supply`."""
    events = sorted((b, d) for b, d in events if start_block < b <= end_block)
    supply = end_supply - sum(d for _, d in events)
    points, steps = [start_block], [supply]
    for block, delta in events:
        supply += delta
        if points[-1] == block:
            steps[-1] = supply
        else:
            points.append(block)
            steps.append(supply)
    from bisect import bisect_right

    def at(block: int) -> int:
        return steps[bisect_right(points, block) - 1]

    best = {"fall": 0.0, "from_block": None, "to_block": None, "from_supply": None,
            "to_supply": None}
    starts = {start_block, *points, *(p - window for p in points)}
    for a in sorted(starts):
        if a < start_block or a + window > end_block:
            continue
        hi, lo = at(a), at(a + window)
        if hi > 0 and (hi - lo) / hi > best["fall"]:
            best = {"fall": (hi - lo) / hi, "from_block": a, "to_block": a + window,
                    "from_supply": hi, "to_supply": lo}
    return {**best, "events": len(events), "start_supply": steps[0]}


def as_of_block(rpc, second: int) -> tuple[int, int, int]:
    """A-64: `(block, its timestamp, the next block's)` for the last block at or before
    `second`, by bisection on block timestamps at or below `run_block`."""
    if rpc.block_timestamp <= second:
        raise UsdtbAdapterStop("run_block is not after the examination's as-of second")
    lo, hi = max(rpc.run_block - 20_000_000, 1), rpc.run_block
    if rpc.timestamp_of(lo) > second:
        raise UsdtbAdapterStop("the as-of second is older than the search window")
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if rpc.timestamp_of(mid) <= second:
            lo = mid
        else:
            hi = mid
    return lo, rpc.timestamp_of(lo), rpc.timestamp_of(lo + 1)


def assemble(cfg, rpc, repo, token: str, http_get=None):
    res = build(cfg, rpc, repo, http_get=http_get or catalog_get)
    return res["bundle"], res


def build(cfg, rpc, repo, http_get=catalog_get, pointer=None) -> dict:
    t0 = time.perf_counter()
    rb = rpc.run_block
    tkn = cfg.root("usdtb_token").address
    oft = cfg.root("oft_adapter").address
    old = cfg.root("old_minting").address
    http = pointer or default_transport(repo)
    key = env(repo, "ETHERSCAN_API_KEY")
    exam = cfg.sheet["examination"]
    R: dict[str, SyntheticRead] = {}
    reg = {r["tag_id"]: r for r in cfg.sheet.get("first_run_read", [])}

    def put(tag, value, prov):
        R[tag] = SyntheticRead(tag_id=tag, field_path=reg[tag]["bundle_field_path"],
                               value=value, provenance=prov if isinstance(prov, list) else [prov])

    # ---- token ------------------------------------------------------------------
    role = {k: (b"\x00" * 32 if v is None else keccak(text=v)) for k, v in ROLES.items()}
    c = rpc.read([Call(tkn, "totalSupply()", ("uint256",)),
                  Call(tkn, "decimals()", ("uint8",)),
                  Call(tkn, "owner()", ("address",)),
                  Call(tkn, "paused()", ("bool",)),
                  Call(tkn, "balanceOf(address)", ("uint256",), (_cs(oft),)),
                  Call(oft, "token()", ("address",)),
                  Call(tkn, "hasRole(bytes32,address)", ("bool",),
                       (role["minter_burner"], _cs(old)))])
    for r in c:
        r.require()
    total, dec = int(c[0].one()), int(c[1].one())
    if dec != 18:
        raise UsdtbAdapterStop(f"USDtb decimals() = {dec}; base units assume 18")
    if c[5].one().lower() != tkn:
        raise UsdtbAdapterStop("OFT adapter token() is not USDtb")
    owner, paused, escrow = c[2].one().lower(), bool(c[3].one()), int(c[4].one())
    old_has_role = bool(c[6].one())
    put("FR-T01", total, c[0].provenance)

    impl = "0x" + rpc.storage(tkn, SLOT_IMPLEMENTATION)[-40:].lower()
    proxy_admin = "0x" + rpc.storage(tkn, SLOT_ADMIN)[-40:].lower()
    put("FR-T02", {"implementation": impl, "admin": proxy_admin},
        [AbsenceRead(contract=tkn, method="eip1967_slot_read",
                     evidence=f"implementation {impl}, admin {proxy_admin}", block=rb)])
    pa = rpc.read([Call(proxy_admin, "owner()", ("address",))])[0]
    upgrader = pa.one().lower()
    put("FR-T03", {"proxy_admin_owner": upgrader, "token_owner": owner},
        [pa.provenance, c[2].provenance])

    holders: dict[str, list[str]] = {}
    for name, rid in role.items():
        held, _ptrs, _n = role_holders(tkn, rid, rpc, http, key, LOGS_FROM_BLOCK)
        holders[name] = sorted(h.lower() for h in held)
    role_prov = [_cr(tkn, "hasRole(bytes32,address)", rb, [k.upper()]) for k in ROLES]
    put("FR-T04", holders, role_prov)
    put("FR-T05", paused, c[3].provenance)
    blocked, _ptrs, candidates = role_holders(tkn, keccak(text=BLOCKED_ROLE), rpc, http, key,
                                              LOGS_FROM_BLOCK)
    put("FR-T06", {"blocked": len(blocked), "candidates": candidates},
        _cr(tkn, "hasRole(bytes32,address)", rb, [BLOCKED_ROLE]))
    every = sorted({h for hs in holders.values() for h in hs} | {upgrader})
    kinds = {h: holder_kind(rpc, h) for h in every}
    put("FR-T07", {h: kinds[h][0] for h in every},
        [AbsenceRead(contract=h, method="selector_absence_scan",
                     evidence=f"holder kind {kinds[h][0]} from eth_getCode and probes",
                     block=rb) for h in every])
    put("FR-T08", old_has_role, c[6].provenance)
    put("FR-T09", escrow, c[4].provenance)

    # ---- reference feed: a market price, never backing --------------------------
    feed = cfg.market_feed["address"].lower()
    f = rpc.read([Call(feed, "latestRoundData()",
                       ("uint80", "int256", "uint256", "uint256", "uint80")),
                  Call(feed, "decimals()", ("uint8",)),
                  Call(feed, "description()", ("string",))])
    if f[2].one() != cfg.market_feed["description"]:
        raise UsdtbAdapterStop(f"reference feed describes itself as {f[2].one()!r}")
    put("FR-T10", {"feed": feed, "answer": int(f[0].require()[1]),
                   "decimals": int(f[1].one()), "updated_at": int(f[0].require()[3])},
        [f[0].provenance, f[1].provenance])

    # ---- the as-of read (A-64): the one read off run_block -----------------------
    second = int(_dt.datetime.fromisoformat(exam["as_of"].replace("Z", "+00:00")).timestamp())
    blk, ts, nts = as_of_block(rpc, second)
    asof_read = rpc.read_as_of(Call(tkn, "totalSupply()", ("uint256",)), blk)
    asof_supply = int(asof_read.one())
    asof = AsOfRead(as_of_second=second, block=blk, block_timestamp=ts,
                    next_block_timestamp=nts, total_supply=asof_supply,
                    reads={"total_supply": asof_read.provenance})
    put("FR-T11", {"block": blk, "block_timestamp": ts, "next_block_timestamp": nts,
                   "total_supply": asof_supply}, asof_read.provenance)

    # ---- row 1's reference point -------------------------------------------------
    start = rb - FALL_SPAN_BLOCKS
    events, walked = [], []
    for sign, topics in ((1, [TRANSFER_TOPIC, ZERO_TOPIC]),
                         (-1, [TRANSFER_TOPIC, None, ZERO_TOPIC])):
        p = get_logs(tkn, topics, start + 1, rb, http, key)
        walked.append(p.record())
        events += [(row.block, sign * int(row.data, 16)) for row in p.rows]
    fall = largest_fall(events, total, start, rb)
    put("FR-T12", {**fall, "window_blocks": FALL_WINDOW_BLOCKS, "span_blocks": FALL_SPAN_BLOCKS,
                   "pointer": walked},
        _cr(tkn, "totalSupply()", rb))

    # ---- pools -----------------------------------------------------------------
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
        raise UsdtbAdapterStop(str(exc)) from exc
    above = sorted(((q.address, q.tvl_at_par, list(q.paired_assets)) for q in found
                    if q.tvl_at_par >= floor), key=lambda x: -x[1])
    put("FR-T13", {"registry_classes": ["factory-stable-ng"], "discovered": len(found),
                   "above_floor": [{"pool": a, "tvl_at_par": t, "paired": q}
                                   for a, t, q in above],
                   "frozen_set": ({"pools": [x["address"] for x in fs["pools"]],
                                   "freeze_block": fs["freeze_block"],
                                   "freeze_coverage": fs["freeze_coverage"],
                                   "set_file_hash": fs_hash} if fs else None)},
        [_cr(a, "balances(uint256)", rb) for a, _, _ in above] or
        [_cr(tkn, "totalSupply()", rb)])
    off = read_share(tkn)
    put("FR-T14", str(off.x) if off.x is not None else off.literal,
        AnalystSupplied(source=off.source, date=off.date))

    # ---- held at Ethena's addresses (gate 10 addition; no stress input) ------------
    addrs = ethena_addresses(repo)
    res = rpc.read([Call(tkn, "balanceOf(address)", ("uint256",), (_cs(a),)) for a in addrs])
    held = {a: int(r.one()) for a, r in zip(addrs, res, strict=True)}
    put("FR-T15", {"balances": held, "total": sum(held.values()),
                   "source": "intake-sheet-usde.md: Reserve Fund, EthenaMinting V2, "
                             "Ethereum attestation wallets"},
        [r.provenance for r in res])

    # ---- admin surface (memo #3 §13) -----------------------------------------------
    code = rpc.code(impl)

    def held_row(power, holder, prov, scope=(tkn,)):
        kind, delay = kinds[holder] if holder else ("none", None)
        return AdminRow(power=power, holder_address=holder, holder_type=kind,
                        delay_seconds=delay or 0, delay_bucket="none",
                        upgradeability="proxy_upgradeable", scope=list(scope), provenance=prov)

    def none_row(power, sigs):
        hits = [s for s in sigs if _has_selector(code, s)]
        if hits:
            raise UsdtbAdapterStop(f"{power}: the implementation carries {hits}; the sheet "
                                   "signs no holder for this power")
        return AdminRow(power=power, holder_address=None, holder_type="none",
                        delay_seconds=0, delay_bucket="none",
                        upgradeability="proxy_upgradeable", scope=[],
                        provenance=AbsenceRead(contract=impl, method="selector_absence_scan",
                                               evidence="absent: " + ", ".join(sigs),
                                               block=rb))

    def one(name):
        got = holders[name]
        if not got:
            raise UsdtbAdapterStop(f"role {name} has no holder")
        want = cfg.sheet["comparands"][name]
        return want if want in got else got[0]

    admin = [held_row("mint", one("minter_burner"), role_prov[1]),
             held_row("seize", one("minter_burner"), role_prov[1]),
             held_row("upgrade", upgrader, pa.provenance),
             held_row("set_parameters", one("default_admin"), role_prov[0]),
             held_row("pause", one("pauser"), role_prov[3]),
             held_row("blacklist_address", one("blocklister"), role_prov[2]),
             none_row("set_ceiling", CEILING_SETTERS),
             none_row("set_oracle", ORACLE_SETTERS),
             none_row("freeze_asset", ASSET_FREEZERS)]

    # ---- the CDP-shaped fields -------------------------------------------------------
    raw = json.dumps({k: v.value for k, v in sorted(R.items())}, sort_keys=True,
                     separators=(",", ":"), default=str)
    bridge = Bridge(bridge_address=oft, amount=escrow, bridge_type="lock_and_mint",
                    reads={"amount": c[4].provenance,
                           "bridge_type": AnalystSupplied(source=cfg.bridges[0]["source"],
                                                          date=cfg.bridges[0]["date"])})
    supply = Supply(
        total_supply=total, supply_ruled=total, bridge_state="populated",
        bridge_disclosure=(f"one lock_and_mint escrow, the LayerZero adapter, holds {escrow} "
                           "USDtb inside totalSupply; issuance on Solana is native, not "
                           "bridged, and is not read"),
        bridges=[bridge], origination_sum=total, residual=0, residual_unexplained=0,
        stabilizer_over_supply=0,
        reads={"total_supply": c[0].provenance, "decimals": c[1].provenance})
    redemption = RedemptionPath(
        r1_path="issuer_offchain", r2_who="whitelisted", r3_received="US dollars",
        r4_rate="face_value", r5_minimum="none",
        r6_gates=[{"kind": "pausable", "param": None}], r7_capacity="unbounded",
        r8="discretionary", r9_legal_claim="disclaimed",
        r10_provenance=AnalystSupplied(
            source="intake-sheet-usdtb.md, Redemption-rights: Anchorage Digital Bank "
                   "covered-stablecoin terms, effective 2025-10-13",
            date=_dt.date(2026, 11, 28)))
    from factory.run import static_metadata_of
    first_run = is_first_run(_BUNDLES, "USDtb")
    lines = {k.removeprefix("line_"): int(v) for k, v in exam.items() if k.startswith("line_")}
    chains = sorted(k.removeprefix("tokens_") for k in exam
                    if k.startswith("tokens_") and k != "tokens_total")
    bundle = Bundle(
        header=Header(token="USDtb", run_block=rb, block_timestamp=rpc.block_timestamp,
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
        reserve=ReserveBlock(reads=dict(sorted(R.items())), lines=lines, chains=chains,
                             implementation=impl, role_holders=holders, as_of=asof))
    return {"bundle": bundle, "raw": raw, "kinds": kinds, "fall": fall,
            "seconds": time.perf_counter() - t0}
