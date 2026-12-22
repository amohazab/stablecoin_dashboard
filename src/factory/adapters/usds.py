"""Step 13: the USDS / DAI adapter - archetype #4 (protocol balance sheet).

It reads the signed sheet's registry (intake-sheet-usds.md, FR-U01..FR-U22), every read
at `run_block`. The four roots are the chainlog, DAI, USDS and the dated sDAI root;
every other contract comes from the chainlog by key or key pattern, every ilk from
`ILK_REGISTRY.list()` (memo #4 §9). Allocator spenders and the lockstake urns are found
by POINTER (Etherscan logs) and confirmed by VERDICT (state reads at `run_block`). The
CDP-shaped bundle fields carry ruled empties; the reads sit in `bundle.balance_sheet`.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import pathlib
import time

from eth_utils import keccak

from factory.adapters.usde import _cr, _cs, _has_selector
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
    BalanceSheetBlock,
    Bridge,
    Bundle,
    Counts,
    FirstRunLiterals,
    Header,
    LedgerIlk,
    PoolDetectors,
    RedemptionPath,
    ResidualCause,
    StabilizerBlock,
    Supply,
    SyntheticRead,
)

_BUNDLES = pathlib.Path("out/bundles")
WAD, RAY, RAD = 10 ** 18, 10 ** 27, 10 ** 45
SLOT_IMPLEMENTATION = "0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc"
APPROVAL = "0x" + keccak(text="Approval(address,address,uint256)").hex().removeprefix("0x")
KISS = "0x" + keccak(text="Kiss(address)").hex().removeprefix("0x")
DISS = "0x" + keccak(text="Diss(address)").hex().removeprefix("0x")
OPEN = "0x" + keccak(text="Open(address,uint256,address)").hex().removeprefix("0x")
# NAMED IMPLEMENTER DEFAULTS: the log walks start before the allocator system's and the
# lockstake engine v2's deployment (2024-2025); the core-contract set whose wards are read
# is the sheet's "each core contract" (P-13.01's inventory set); the rate setters are the
# chainlog keys ending in `BEAM` or `_RATE_SETTER`.
LOGS_FROM_BLOCK = 20_000_000
CORE_KEYS = ("MCD_VAT", "USDS", "MCD_DAI", "MCD_DOG", "MCD_SPOT", "MCD_JUG", "MCD_POT",
             "SUSDS", "MCD_LITE_PSM_USDC_A", "MCD_VOW", "MCD_END", "MCD_ESM", "ILK_REGISTRY",
             "CHANGELOG")
DAI_WARD_CANDIDATES = ("MCD_JOIN_DAI", "USDS_JOIN", "DAI_USDS", "MCD_LITE_PSM_USDC_A",
                       "MCD_PAUSE_PROXY")
WRAPPERS = ("SUSDS", "STUSDS")                            # chainlog keys; sDAI is a root
LIQUIDATING_CLASSES = (1, 7)                              # DET-95 (A-72)
# selector scans behind the two `none` powers, over DAI's code and USDS's implementation
BLOCKLISTERS = ("blacklist(address)", "addBlackList(address)", "blockAddress(address)",
                "freeze(address)")
ASSET_FREEZERS = ("freezeAsset(address)", "setSupportedAsset(address,bool)",
                  "disableAsset(address)")


class UsdsAdapterStop(Exception):
    """A read the sheet requires failed."""


def _b32(s: str) -> bytes:
    return s.encode().ljust(32, b"\0")


def _s32(b: bytes) -> str:
    return b.rstrip(b"\0").decode(errors="replace")


def _topic(a: str) -> str:
    return "0x" + "0" * 24 + a.removeprefix("0x").lower()


def _req(results):
    for r in results:
        r.require()
    return results


def assemble(cfg, rpc, repo, token: str, http_get=None):
    res = build(cfg, rpc, repo, http_get=http_get or catalog_get)
    return res["bundle"], res


def build(cfg, rpc, repo, http_get=catalog_get, pointer=None) -> dict:
    t0 = time.perf_counter()
    rb = rpc.run_block
    http = pointer or default_transport(repo)
    key = env(repo, "ETHERSCAN_API_KEY")
    R: dict[str, SyntheticRead] = {}
    reg = {r["tag_id"]: r for r in cfg.sheet.get("first_run_read", [])}

    def put(tag, value, prov):
        R[tag] = SyntheticRead(tag_id=tag, field_path=reg[tag]["bundle_field_path"],
                               value=value, provenance=prov if isinstance(prov, list) else [prov])

    # ---- FR-U01: the chainlog -----------------------------------------------------
    cl = cfg.root("chainlog").address
    n = int(_req(rpc.read([Call(cl, "count()", ("uint256",))]))[0].one())
    got = _req(rpc.read([Call(cl, "get(uint256)", ("bytes32", "address"), (i,))
                         for i in range(n)]))
    E = {_s32(r.value[0]): r.value[1].lower() for r in got}
    if len(E) != n:
        raise UsdsAdapterStop(f"chainlog: {n} entries, {len(E)} distinct keys")
    for k, root in (("MCD_DAI", "dai_token"), ("USDS", "usds_token")):
        if E.get(k) != cfg.root(root).address:
            raise UsdsAdapterStop(f"chainlog {k} {E.get(k)} != root {root}")
    put("FR-U01", {"count": n, "entries": dict(sorted(E.items()))},
        _cr(cl, "count()", rb))
    dai, usds, sdai = cfg.root("dai_token").address, cfg.root("usds_token").address, \
        cfg.root("sdai").address
    VAT, DOG, SPOT, REG = E["MCD_VAT"], E["MCD_DOG"], E["MCD_SPOT"], E["ILK_REGISTRY"]

    # ---- FR-U02 / FR-U03: the sleeves --------------------------------------------------
    lst = _req(rpc.read([Call(REG, "list()", ("bytes32[]",))]))[0]
    names = [_s32(x) for x in lst.one()]
    info = _req(rpc.read([Call(REG, "info(bytes32)", ("string", "string", "uint256", "uint256",
                                                       "address", "address", "address",
                                                       "address"), (_b32(i),))
                          for i in names]))
    reg_rows = {i: {"class": int(r.value[2]), "gem": r.value[4].lower(),
                    "join": r.value[6].lower()} for i, r in zip(names, info, strict=True)}
    put("FR-U02", {"ilks": reg_rows}, lst.provenance)
    vat = _req(rpc.read([Call(VAT, "ilks(bytes32)", ("uint256",) * 5, (_b32(i),)) for i in names]))
    dog = _req(rpc.read([Call(DOG, "ilks(bytes32)", ("address", "uint256", "uint256", "uint256"),
                              (_b32(i),)) for i in names]))
    spot = _req(rpc.read([Call(SPOT, "ilks(bytes32)", ("address", "uint256"), (_b32(i),))
                          for i in names]))
    clips = {i: d.value[0].lower() for i, d in zip(names, dog, strict=True)}
    live = [c for c in dict.fromkeys(clips.values()) if int(c, 16)]
    st = rpc.read([Call(c, "stopped()", ("uint256",)) for c in live])
    stopped = {c: int(r.one()) for c, r in zip(live, st, strict=True) if r.ok}
    state, ilks = {}, []
    for i, v, s in zip(names, vat, spot, strict=True):
        art, rate, spt, line, dust = (int(x) for x in v.value)
        c = clips[i]
        state[i] = {"art": art, "rate": rate, "spot": spt, "line": line, "dust": dust,
                    "clip": c, "pip": s.value[0].lower(), "mat": int(s.value[1]),
                    "clip_stopped": stopped.get(c)}
        ilks.append(LedgerIlk(ilk=i, registry_class=reg_rows[i]["class"], in_registry=True,
                              debt=art * rate, clip_stopped=stopped.get(c) if int(c, 16) else None))
    put("FR-U03", state, [vat[0].provenance, dog[0].provenance, spot[0].provenance])

    # ---- FR-U04 / FR-U05: the identity and the buffer ---------------------------------
    vow, kick, flop = E["MCD_VOW"], E["MCD_KICK"], E["MCD_FLOP"]
    c = _req(rpc.read([Call(VAT, "debt()", ("uint256",)), Call(VAT, "vice()", ("uint256",)),
                       Call(VAT, "dai(address)", ("uint256",), (_cs(vow),)),
                       Call(VAT, "sin(address)", ("uint256",), (_cs(vow),)),
                       Call(kick, "khump()", ("int256",)), Call(vow, "sump()", ("uint256",)),
                       Call(vow, "hump()", ("uint256",)), Call(flop, "gem()", ("address",))]))
    vat_debt, vice, vow_dai, vow_sin = (int(x.one()) for x in c[:4])
    sum_ilk = sum(x.debt for x in ilks)
    put("FR-U04", {"vat_debt": vat_debt, "vice": vice, "sum_ilk_debt": sum_ilk,
                   "residual": vat_debt - sum_ilk - vice}, [c[0].provenance, c[1].provenance])
    put("FR-U05", {"vow_dai": vow_dai, "vow_sin": vow_sin, "buffer": vow_dai - vow_sin,
                   "khump": int(c[4].one()), "sump": int(c[5].one()), "hump": int(c[6].one()),
                   "flop_gem": c[7].one().lower()}, [x.provenance for x in c[2:]])

    # ---- FR-U06: supplies -------------------------------------------------------------
    pot = E["MCD_POT"]
    s = _req(rpc.read([Call(dai, "totalSupply()", ("uint256",)),
                       Call(usds, "totalSupply()", ("uint256",)),
                       Call(pot, "Pie()", ("uint256",)), Call(pot, "chi()", ("uint256",)),
                       Call(dai, "decimals()", ("uint8",)), Call(usds, "decimals()", ("uint8",)),
                       Call(sdai, "pot()", ("address",)), Call(sdai, "dai()", ("address",))]))
    if int(s[4].one()) != 18 or int(s[5].one()) != 18:
        raise UsdsAdapterStop("DAI or USDS decimals() is not 18")
    if s[6].one().lower() != pot or s[7].one().lower() != dai:
        raise UsdsAdapterStop("the sDAI root's pot() or dai() moved")
    dai_ts, usds_ts = int(s[0].one()), int(s[1].one())
    pot_dai = int(s[2].one()) * int(s[3].one())                       # rad
    claims = vat_debt - vow_dai                                       # rad (gate 12 Q4 A)
    put("FR-U06", {"dai": dai_ts, "usds": usds_ts, "pot_rad": pot_dai, "claims_rad": claims,
                   "other_rad": claims - (dai_ts + usds_ts) * RAY - pot_dai},
        [x.provenance for x in s[:4]])

    # ---- FR-U07: the swap module --------------------------------------------------------
    psm = E["MCD_LITE_PSM_USDC_A"]
    p = _req(rpc.read([Call(psm, "tin()", ("uint256",)), Call(psm, "tout()", ("uint256",)),
                       Call(psm, "buf()", ("uint256",)), Call(psm, "pocket()", ("address",)),
                       Call(psm, "gem()", ("address",)), Call(psm, "ilk()", ("bytes32",)),
                       Call(dai, "balanceOf(address)", ("uint256",), (_cs(psm),))]))
    pocket, gem = p[3].one().lower(), p[4].one().lower()
    pb = _req(rpc.read([Call(gem, "balanceOf(address)", ("uint256",), (_cs(pocket),)),
                        Call(gem, "decimals()", ("uint8",))]))
    tin, tout = int(p[0].one()), int(p[1].one())
    psm_ilk, psm_dai = _s32(p[5].one()), int(p[6].one())
    put("FR-U07", {"tin": tin, "tout": tout, "buf": int(p[2].one()), "pocket": pocket,
                   "gem": gem, "ilk": psm_ilk, "pocket_gem": int(pb[0].one()),
                   "gem_decimals": int(pb[1].one()), "module_dai": psm_dai},
        [x.provenance for x in p] + [pb[0].provenance])

    # ---- FR-U08: auto-line ---------------------------------------------------------------
    al = E["MCD_IAM_AUTO_LINE"]
    with_debt = [i for i in names if state[i]["art"] or state[i]["line"]]
    a = _req(rpc.read([Call(al, "ilks(bytes32)", ("uint256",) * 5, (_b32(i),))
                       for i in with_debt]))
    put("FR-U08", {i: {"line": int(r.value[0]), "gap": int(r.value[1]), "ttl": int(r.value[2])}
                   for i, r in zip(with_debt, a, strict=True)}, a[0].provenance)

    # ---- FR-U09: own-held units -------------------------------------------------------------
    roles = E["ALLOCATOR_ROLES"]
    own, seen = {}, set()
    vaults = sorted(k for k in E if k.startswith("ALLOCATOR_") and k.endswith("_VAULT"))
    tokens = {"usds": usds, "dai": dai, "susds": E["SUSDS"], "stusds": E["STUSDS"],
              "sdai": sdai}
    for vk in vaults:
        v = E[vk]
        vi = _req(rpc.read([Call(v, "ilk()", ("bytes32",)), Call(v, "buffer()", ("address",))]))
        ilk, buf = _s32(vi[0].one()), vi[1].one().lower()
        admin = _req(rpc.read([Call(roles, "ilkAdmins(bytes32)", ("address",), (_b32(ilk),))]))
        sub = admin[0].one().lower()
        ptr = get_logs(usds, [APPROVAL, _topic(buf)], LOGS_FROM_BLOCK, rb, http, key)
        spenders = sorted({"0x" + r.topics[2][-40:] for r in ptr.rows if len(r.topics) > 2})
        addrs = list(dict.fromkeys([v.lower(), buf, *spenders, sub]))
        rows = {}
        for adr in addrs:
            bal = _req(rpc.read([Call(t, "balanceOf(address)", ("uint256",), (_cs(adr),))
                                 for t in tokens.values()]))
            b = dict(zip(tokens, (int(x.one()) for x in bal), strict=True))
            for w in ("susds", "stusds", "sdai"):
                if b[w]:
                    b[w + "_assets"] = int(_req(rpc.read([Call(tokens[w],
                                                               "convertToAssets(uint256)",
                                                               ("uint256",), (b[w],))]))[0].one())
                else:
                    b[w + "_assets"] = 0
            b["counted"] = adr not in seen
            seen.add(adr)
            rows[adr] = b
        own[vk] = {"ilk": ilk, "vault": v.lower(), "buffer": buf, "subproxy": sub,
                   "spenders": spenders, "addresses": rows, "pointer": ptr.record()}
    put("FR-U09", {"vaults": own, "module_dai": psm_dai},
        _cr(roles, "ilkAdmins(bytes32)", rb))

    # ---- FR-U10: stUSDS ---------------------------------------------------------------------
    stu = E["STUSDS"]
    x = _req(rpc.read([Call(stu, "line()", ("uint256",)), Call(stu, "cap()", ("uint256",)),
                       Call(stu, "totalAssets()", ("uint256",)), Call(stu, "ilk()", ("bytes32",)),
                       Call(usds, "balanceOf(address)", ("uint256",), (_cs(stu),))]))
    put("FR-U10", {"line_rad": int(x[0].one()), "cap": int(x[1].one()),
                   "total_assets": int(x[2].one()), "ilk": _s32(x[3].one()),
                   "usds_balance": int(x[4].one())}, [y.provenance for y in x])

    # ---- the ceilings memo #4 §8 (c)/(d) read (P-15.03, A-82) --------------------------------
    # Each registry ilk's ceiling: the larger of its vat `line` and its auto-line maximum, and
    # for lockstake (stUSDS's `ilk()`) `stUSDS.line()`. An ilk counts in DET-63 when its debt
    # or its ceiling is non-zero.
    rest = [i for i in names if i not in with_debt]
    ar = _req(rpc.read([Call(al, "ilks(bytes32)", ("uint256",) * 5, (_b32(i),)) for i in rest])) \
        if rest else []
    al_max = {i: int(r.value[0]) for i, r in zip(with_debt, a, strict=True)} \
        | {i: int(r.value[0]) for i, r in zip(rest, ar, strict=True)}
    lockstake = _s32(x[3].one())
    ceilings = {i: (int(x[0].one()) if i == lockstake else max(state[i]["line"], al_max[i]))
                for i in names}

    # ---- FR-U11: escrows ---------------------------------------------------------------------
    esc_keys = sorted(k for k in E if k.endswith("_ESCROW")) + ["USDS_OFT"]
    esc = {}
    for k in esc_keys:
        b = _req(rpc.read([Call(t, "balanceOf(address)", ("uint256",), (_cs(E[k]),))
                           for t in (dai, usds, E["SUSDS"])]))
        esc[k] = {"address": E[k], "dai": int(b[0].one()), "usds": int(b[1].one()),
                  "susds_shares": int(b[2].one()), "provenance": b}
    put("FR-U11", {k: {kk: vv for kk, vv in v.items() if kk != "provenance"}
                   for k, v in esc.items()},
        [esc[esc_keys[0]]["provenance"][0].provenance])

    # ---- FR-U12: lockstake collateral, the ledger's own figure (gate 12 reviewer decision) ---
    eng = E["LOCKSTAKE_ENGINE"]
    lilk = _s32(_req(rpc.read([Call(eng, "ilk()", ("bytes32",))]))[0].one())
    try:
        op = get_logs(eng, [OPEN], LOGS_FROM_BLOCK, rb, http, key)
        urns = sorted({"0x" + row.data[-40:].lower() for row in op.rows})
        ink = _req(rpc.read([Call(VAT, "urns(bytes32,address)", ("uint256", "uint256"),
                                  (_b32(lilk), _cs(u))) for u in urns])) if urns else []
        top = max(range(len(urns)), key=lambda k: int(ink[k].value[0])) if urns else None
        cmp_ = _req(rpc.read([Call(E["LOCKSTAKE_SKY"], "totalSupply()", ("uint256",)),
                              Call(E["SKY"], "balanceOf(address)", ("uint256",), (_cs(eng),))]))
        lsk = {"ilk": lilk, "urns": len(urns), "ink": sum(int(r.value[0]) for r in ink),
               "art": sum(int(r.value[1]) for r in ink), "pointer": op.record(),
               "largest_urn": urns[top] if urns else None,
               "largest_urn_ink": int(ink[top].value[0]) if urns else None,
               # comparands only (review call 1, S5): the ledger's figure decides
               "lssky_total_supply": int(cmp_[0].one()),
               "sky_held_by_engine": int(cmp_[1].one())}
    except Exception as exc:                       # row 3 waits; the read is recorded absent
        lsk = {"ilk": lilk, "urns": None, "ink": None, "error": type(exc).__name__}
    put("FR-U12", lsk, _cr(VAT, "urns(bytes32,address)", rb))

    # ---- FR-U13 .. FR-U16, FR-U20, FR-U21: admin -----------------------------------------
    pause = E["MCD_PAUSE"]
    pz = _req(rpc.read([Call(pause, "delay()", ("uint256",)),
                        Call(pause, "authority()", ("address",)),
                        Call(pause, "proxy()", ("address",))]))
    delay, authority, proxy = int(pz[0].one()), pz[1].one().lower(), pz[2].one().lower()
    put("FR-U13", {"delay": delay, "authority": authority, "proxy": proxy},
        [y.provenance for y in pz])
    impl = "0x" + rpc.storage(usds, SLOT_IMPLEMENTATION)[-40:].lower()
    put("FR-U14", impl, [AbsenceRead(contract=usds, method="eip1967_slot_read",
                                     evidence=f"implementation {impl}", block=rb)])
    mom_keys = sorted(k for k in E if k.endswith("_MOM"))
    mm = _req(rpc.read([Call(E[k], f, ("address",)) for k in mom_keys
                        for f in ("authority()", "owner()")]))
    moms = {k: {"authority": mm[2 * j].one().lower(), "owner": mm[2 * j + 1].one().lower()}
            for j, k in enumerate(mom_keys)}
    put("FR-U15", moms, [mm[0].provenance])
    setters = sorted(k for k in E if k.endswith("BEAM") or k.endswith("_RATE_SETTER"))
    rs = {}
    for k in setters:
        tau = int(_req(rpc.read([Call(E[k], "tau()", ("uint256",))]))[0].one())
        cand = set()
        for sig in (KISS, DISS):
            for row in get_logs(E[k], [sig], LOGS_FROM_BLOCK, rb, http, key).rows:
                cand.add("0x" + (row.topics[1][-40:] if len(row.topics) > 1 else row.data[-40:]))
        buds = sorted(cand)
        bv = rpc.read([Call(E[k], "buds(address)", ("uint256",), (_cs(b),)) for b in buds])
        rs[k] = {"tau": tau, "buds": {b: {"bud": int(r.one()) if r.ok else None,
                                          "code_bytes": len(rpc.code(b)) // 2 - 1
                                          if rpc.code(b) not in ("0x", "") else 0}
                                      for b, r in zip(buds, bv, strict=True)}}
    put("FR-U16", rs, _cr(E[setters[0]], "tau()", rb) if setters else _cr(cl, "count()", rb))
    wk = [k for k in CORE_KEYS if k in E]
    ww = rpc.read([Call(E[k], "wards(address)", ("uint256",), (_cs(proxy),)) for k in wk])
    wards = {k: (int(r.one()) if r.ok else None) for k, r in zip(wk, ww, strict=True)}
    dk = [k for k in DAI_WARD_CANDIDATES if k in E]
    dw = _req(rpc.read([Call(dai, "wards(address)", ("uint256",), (_cs(E[k]),)) for k in dk]))
    dai_wards = sorted(k for k, r in zip(dk, dw, strict=True) if int(r.one()))
    put("FR-U20", {"pause_proxy_wards": wards, "dai_wards": dai_wards},
        [r.provenance for r in dw])
    esm, end = E["MCD_ESM"], E["MCD_END"]
    sd = _req(rpc.read([Call(esm, "min()", ("uint256",)), Call(esm, "Sum()", ("uint256",)),
                        Call(end, "live()", ("uint256",))]))
    put("FR-U21", {"esm_min": int(sd[0].one()), "esm_sum": int(sd[1].one()),
                   "end_live": int(sd[2].one())}, [y.provenance for y in sd])

    # ---- FR-U23: collateral held per join (memo #4 §2's cap) -----------------------------
    coll = {}
    for i in names:
        rr = reg_rows[i]
        if rr["class"] != 1 or not state[i]["art"]:
            continue
        g = _req(rpc.read([Call(rr["gem"], "balanceOf(address)", ("uint256",), (_cs(rr["join"]),)),
                           Call(rr["gem"], "decimals()", ("uint8",))]))
        coll[i] = {"gem": rr["gem"], "join": rr["join"], "held": int(g[0].one()),
                   "decimals": int(g[1].one()),
                   "price_ray": state[i]["spot"] * state[i]["mat"] // RAY,   # USD per gem, ray
                   "debt_rad": state[i]["art"] * state[i]["rate"]}
    put("FR-U23", coll, [_cr(v["gem"], "balanceOf(address)", rb, [v["join"]])
                         for v in coll.values()] or _cr(cl, "count()", rb))

    # ---- FR-U24: allocator holdings one layer down (memo #4 §4) --------------------------
    look, look_prov = {}, []
    for vk, v in own.items():
        addrs = sorted({*v["spenders"], v["subproxy"]} - {v["vault"], v["buffer"]})
        held = {}
        for t in cfg.lookthrough:
            bal = _req(rpc.read([Call(t["address"], "balanceOf(address)", ("uint256",),
                                      (_cs(a_),)) for a_ in addrs]))      # fail closed
            per = {a_: int(x.one()) for a_, x in zip(addrs, bal, strict=True)}
            units = sum(per.values())
            if not units:
                continue
            look_prov += [_cr(t["address"], "balanceOf(address)", rb, [a_])
                          for a_, u in per.items() if u]
            assets = units
            if t["valuation"] == "erc4626":
                assets = int(_req(rpc.read([Call(t["address"], "convertToAssets(uint256)",
                                                 ("uint256",), (units,))]))[0].one())
                look_prov.append(_cr(t["address"], "convertToAssets(uint256)", rb, [units]))
            udec = (int(_req(rpc.read([Call(t["underlying"], "decimals()", ("uint8",))]))[0].one())
                    if t["underlying"] != "none" else None)
            held[t["symbol"]] = {"token": t["address"], "units": units, "assets": assets,
                                 "underlying_decimals": udec, "valuation": t["valuation"]}
        look[vk] = {"addresses": addrs, "held": held}
    put("FR-U24", look, look_prov or _cr(cl, "count()", rb))

    # ---- FR-U17 / FR-U22: feeds ---------------------------------------------------------------
    feeds = {}
    for f in cfg.usds_reference_feeds:
        r = _req(rpc.read([Call(f["address"], "latestRoundData()",
                                ("uint80", "int256", "uint256", "uint256", "uint80")),
                           Call(f["address"], "description()", ("string",))]))
        if r[1].one() != f["description"]:
            raise UsdsAdapterStop(f"reference feed describes itself as {r[1].one()!r}")
        feeds[f["token"]] = {"feed": f["address"], "answer": int(r[0].value[1]),
                             "updated_at": int(r[0].value[3])}
    put("FR-U17", feeds, [_cr(f["address"], "latestRoundData()", rb)
                          for f in cfg.usds_reference_feeds])
    por = {}
    for f in cfg.usds_por_feeds:
        r = _req(rpc.read([Call(f["address"], "latestRoundData()",
                                ("uint80", "int256", "uint256", "uint256", "uint80"))]))
        por[f["symbol"]] = {"feed": f["address"], "updated_at": int(r[0].value[3])}
    put("FR-U22", por, [_cr(f["address"], "latestRoundData()", rb) for f in cfg.usds_por_feeds])

    # ---- FR-U18 / FR-U19: pools and the off-venue share --------------------------------------
    floor = int(cfg.pool_set["floor_usd"])
    fs = fs_hash = None
    detectors = PoolDetectors(baseline_source="freeze_set_file",
                              baseline_note="no frozen set yet: the first freeze is owed")
    pool_rows, below = [], 0
    classes = list(cfg.pool_set.get("classes", ["main", "factory-stable-ng"]))
    try:
        if cfg.frozen_set_path.exists():
            fs = json.loads(cfg.frozen_set_path.read_text(encoding="utf-8"))
            fs_hash = hashlib.sha256(cfg.frozen_set_path.read_bytes()).hexdigest()[:8]
            prior = load_prior(_BUNDLES, cfg.token, rb)
            prior_pools = ({q.address: {"tvl_at_par": q.tvl_at_par} for q in prior.pools}
                           if prior else {})
            pool_rows, below, detectors = build_pool_rows(rpc, cfg, fs, http_get, (dai, usds),
                                                          set(), prior_pools, rb)
            found = pool_rows
        else:
            cands = fetch_candidates(http_get, classes)
            elig = set(cfg.paired) | {dai, usds}
            found = list({q.address: q for num in (dai, usds)
                          for q in value_candidates(rpc, cands, num, elig)}.values())
    except AssemblyStopFromDiscovery as exc:
        raise UsdsAdapterStop(str(exc)) from exc
    above = sorted(((q.address, q.tvl_at_par, list(q.paired_assets)) for q in found
                    if q.tvl_at_par >= floor), key=lambda z: -z[1])
    put("FR-U18", {"registry_classes": classes, "discovered": len(found),
                   "above_floor": [{"pool": a_, "tvl_at_par": t, "paired": q}
                                   for a_, t, q in above],
                   "frozen_set": ({"pools": [z["address"] for z in fs["pools"]],
                                   "freeze_block": fs["freeze_block"],
                                   "freeze_coverage": fs["freeze_coverage"],   # DET-29(c)
                                   "set_file_hash": fs_hash} if fs else None)},
        [_cr(a_, "balances(uint256)", rb) for a_, _, _ in above] or [_cr(dai, "totalSupply()", rb)])
    off_dai, off_usds = read_share(dai), read_share(usds)
    off = pooled_share(off_dai, off_usds)
    put("FR-U19", {"DAI": str(off_dai.x) if off_dai.x is not None else off_dai.literal,
                   "USDS": str(off_usds.x) if off_usds.x is not None else off_usds.literal,
                   "pooled": str(off.x) if off.x is not None else off.literal},
        AnalystSupplied(source=off_dai.source, date=off_dai.date))

    # ---- admin surface (memo #4 §13) ---------------------------------------------------------
    dly = {"delay_seconds": delay, "delay_bucket": _bucket(delay)}
    pause_prov = pz[0].provenance

    def row(power, holder, htype, prov, scope=(), d=None, upg=None):
        d = d or {"delay_seconds": 0, "delay_bucket": "none"}
        return AdminRow(power=power, holder_address=holder, holder_type=htype,
                        upgradeability=upg, scope=list(scope), provenance=prov, **d)

    codes = {dai: rpc.code(dai), impl: rpc.code(impl)}

    def none_row(power, sigs):
        hits = [(a_, g) for a_, cd in codes.items() for g in sigs if _has_selector(cd, g)]
        if hits:
            raise UsdsAdapterStop(f"{power}: {hits}; the sheet signs no holder for this power")
        return AdminRow(power=power, holder_address=None, holder_type="none",
                        delay_seconds=0, delay_bucket="none", scope=[],
                        provenance=AbsenceRead(contract=impl, method="selector_absence_scan",
                                               evidence="absent from DAI and the USDS "
                                                        "implementation: " + ", ".join(sigs),
                                               block=rb))

    # the sheet's second `mint` row (memo #4 §13): each allocator's draw within its ceiling,
    # held through its SubProxy (ALLOCATOR_ROLES.ilkAdmins), delay none; one row per SubProxy
    # over every allocator vault (registry class 5), whatever its debt or ceiling today.
    # IMPLEMENTER DEFAULT: holder_type `dao_governance` - each Star's own governance holds its
    # SubProxy (the nearest closed value); the role holders (sheet A3) are not read
    by_sub: dict[str, list[str]] = {}
    for _vk, v in sorted(own.items()):
        by_sub.setdefault(v["subproxy"], []).append(v["vault"])
    allocator_mint = [row("mint", sp, "dao_governance", R["FR-U09"].provenance[0], tuple(vs))
                      for sp, vs in sorted(by_sub.items())]
    admin = [
        row("mint", proxy, "dao_governance", pause_prov, (VAT,), dly, "proxy_upgradeable"),
        row("upgrade", proxy, "dao_governance", pause_prov, (usds,), dly, "proxy_upgradeable"),
        *allocator_mint,
        row("set_oracle", E["OSM_MOM"], "dao_governance", mm[0].provenance, (E["OSM_MOM"],)),
        row("set_oracle", proxy, "dao_governance", pause_prov, (E["MCD_SPOT"],), dly),
        row("seize", proxy, "dao_governance", pause_prov, (VAT,), dly),
        row("pause", E["LITE_PSM_MOM"], "dao_governance", mm[0].provenance, (psm,)),
        row("set_ceiling", E["LINE_MOM"], "dao_governance", mm[0].provenance, (VAT,)),
        row("set_parameters", E[setters[0]] if setters else None, "contract_automated",
            _cr(E[setters[0]], "tau()", rb) if setters else _cr(cl, "count()", rb),
            [E[k] for k in setters]),
        none_row("blacklist_address", BLOCKLISTERS),
        none_row("freeze_asset", ASSET_FREEZERS),
    ]

    # ---- the CDP-shaped fields ------------------------------------------------------------------
    raw = json.dumps({k: v.value for k, v in sorted(R.items())}, sort_keys=True,
                     separators=(",", ":"), default=str)
    supply_ruled = claims // RAY                                        # wad
    origination = sum_ilk // RAY
    residual = supply_ruled - origination
    explained = (vow_sin - vow_dai) // RAY
    bridges = [Bridge(bridge_address=v["address"], amount=v["dai"] + v["usds"],
                      bridge_type="lock_and_mint",
                      reads={"amount": v["provenance"][0].provenance,
                             "bridge_type": AnalystSupplied(
                                 source="intake-sheet-usds.md, Bridged supply: every "
                                        "*_ESCROW and USDS_OFT is lock-and-mint",
                                 date=_dt.date(2026, 11, 29))})
               for v in esc.values()]
    supply = Supply(
        total_supply=dai_ts + usds_ts, supply_ruled=supply_ruled, bridge_state="populated",
        bridge_disclosure=(f"{len(bridges)} lock-and-mint escrows (every chainlog *_ESCROW and "
                           "USDS_OFT) hold DAI and USDS inside totalSupply; sUSDS shares in "
                           "the escrows are printed, not added"),
        bridges=bridges, origination_sum=origination, residual=residual,
        residual_causes=[ResidualCause(family="negative surplus buffer", address=vow,
                                       amount=explained,
                                       reads={"vow_dai": c[2].provenance,
                                              "vow_sin": c[3].provenance})],
        residual_unexplained=residual - explained, stabilizer_over_supply=0,
        reads={"total_supply": s[0].provenance, "dai_total_supply": s[0].provenance,
               "usds_total_supply": s[1].provenance,
               "decimals": s[4].provenance, "usds_decimals": s[5].provenance,   # DET-89 (ii)
               "pot": s[2].provenance, "vat_debt": c[0].provenance,
               "vow_dai": c[2].provenance})
    redemption = RedemptionPath(
        r1_path="module_on_chain", r2_who="anyone", r3_received=[gem], r4_rate="face_value",
        r5_minimum="none",
        r6_gates=[{"kind": "pausable", "param": E["LITE_PSM_MOM"]},
                  {"kind": "capacity_limited", "param": "the pocket's gem balance"}],
        r7_capacity="balance_sheet.psm_pocket_gem", r8="enforceable_unless_paused (see R7)",
        r9_legal_claim="no_pure_protocol",
        r10_provenance=p[0].provenance)
    comparands = {"usds_implementation": impl, "pause_delay": str(delay),
                  "pause_authority": authority, "pause_proxy": proxy, "dai_wards": dai_wards,
                  "mom_authority": _one(v["authority"] for v in moms.values()),
                  "mom_owner": _one(v["owner"] for v in moms.values())}
    from factory.run import static_metadata_of
    first_run = is_first_run(_BUNDLES, "USDS")
    # A-82 (P-15.03): the ilks wound down since the prior run, recorded for the page; DET-63
    # recomputes the same comparison and fires on it
    wound = []
    if not first_run:
        from factory import ledger
        pr = load_prior(_BUNDLES, "USDS", rb)
        if pr is not None and pr.balance_sheet is not None:
            pc = ledger.prior_ceilings(pr.balance_sheet, pr.header.run_block, cfg.ledger_baseline)
            if pc is not None:
                wound = ledger.compare(pr.balance_sheet.ilks, pc, ilks, ceilings)["wound_down"]
    bundle = Bundle(
        header=Header(token="USDS", run_block=rb, block_timestamp=rpc.block_timestamp,
                      run_start_time=rpc.run_start_time, first_run=first_run,
                      pipeline_version="0.1.0", sheet_hash=cfg.sheet["sheet_hash"],
                      frozen_set_hash=fs_hash, freeze_date=fs["freeze_date"] if fs else None,
                      raw_positions_hash=hashlib.sha256(raw.encode()).hexdigest()),
        markets=[], stabilizer=StabilizerBlock(operations=[], ceiling_aggregate=0,
                                               ceiling_aggregate_lineage=[]),
        supply=supply, nodes=[], oracle_rows=[], redemption_paths=[redemption],
        admin_surface=admin, lend_markets=[], pools=pool_rows, pool_detectors=detectors,
        offvenue_share=off, static_metadata=static_metadata_of(cfg),
        counts=Counts(mint_market_count=len([i for i in ilks if i.debt or ceilings[i.ilk]]),
                      lend_market_count=cfg.lend.market_count_field,
                      below_floor_pool_count=below,
                      lend_market_count_note="no lend markets in this archetype",
                      facilitator_count="n/a", gsm_count=0),
        attribution_method=cfg.sheet["attribution_method"],
        first_run_literals=FirstRunLiterals() if first_run else None,
        balance_sheet=BalanceSheetBlock(reads=dict(sorted(R.items())), vat_debt=vat_debt,
                                        vice=vice, ilks=ilks, psm_tin=tin, psm_tout=tout,
                                        psm_pocket_gem=int(pb[0].one()),
                                        comparands=comparands, ceilings=ceilings,
                                        wound_down=wound))
    return {"bundle": bundle, "raw": raw, "seconds": time.perf_counter() - t0}


def _one(values) -> str:
    """A comparand that must be one value across every row: the value, or the sorted set
    joined, which DET-97 then reads as a difference."""
    got = sorted(set(values))
    return got[0] if len(got) == 1 else ",".join(got)


def _bucket(seconds: int) -> str:
    if seconds == 0:
        return "none"
    if seconds < 86_400:
        return "<24h"
    return "1–7d" if seconds <= 7 * 86_400 else ">7d"


def pooled_share(a, b):
    """The sheet's FR-U19 (gate 12 question 13): DET-32's share pooled over both tokens -
    components summed, x = 1 - Σcurve / Σtotal, the literal from DET-32's own formatter;
    the not-computed form when either token's share is not computed (NAMED DEFAULT:
    source, date and lineage are DAI's fetch, the same endpoint)."""
    from decimal import Decimal

    from factory.offvenue import NOT_COMPUTED, _literal_x
    from factory.schema import OffvenueShare
    if a.x is None or b.x is None:
        return OffvenueShare(dex_liquidity_total_discovered=None, curve_mainnet_liquidity=None,
                             x=None, literal=NOT_COMPUTED, source=a.source, date=a.date,
                             fetched_at=a.fetched_at, lineage=a.lineage)
    tot = a.dex_liquidity_total_discovered + b.dex_liquidity_total_discovered
    cur = a.curve_mainnet_liquidity + b.curve_mainnet_liquidity
    x = Decimal(1) - Decimal(cur) / Decimal(tot)
    return OffvenueShare(dex_liquidity_total_discovered=tot, curve_mainnet_liquidity=cur, x=x,
                         literal=_literal_x(x), source=a.source, date=a.date,
                         fetched_at=a.fetched_at, lineage=a.lineage)
