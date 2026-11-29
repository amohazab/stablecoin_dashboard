"""`uv run python tools/freeze_pools.py <TOKEN> --classes a,b [--write]` - a token's first
pool freeze (memo §5.6), through `factory.freeze`'s own functions (Step 11, P-11.10).

Three legs for DET-09: the Curve catalog's own `usdTotal`, DefiLlama's `curve-dex` rows
holding the token, and the chain's par value from `balances(i)` at the pinned block.
Eligibility is the token plus its signed `[[paired_asset]]` rows (P-3.27); §5.4's
volatile-circular exclusions are the token's volatile node addresses and native ETH.
The Member-2 target is DET-50's: the `recurses` candidate with the largest depth share at
s = 2% on K-subset(0.90), analyzed-set pairs excluded. Without `--write` nothing is saved.
Prints the `[[frozen_pool_index]]` rows the roots file needs (DET-10(d)-ii)."""
import argparse
import datetime
import hashlib
import json
import pathlib
import sys
from decimal import Decimal

import requests

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from factory.config import load  # noqa: E402
from factory.depth import exit_index, pool_depth  # noqa: E402
from factory.discovery import catalog_get, fetch_candidates, value_candidates  # noqa: E402
from factory.eventlog import FreezeEvent, append  # noqa: E402
from factory.freeze import (  # noqa: E402
    ScopeDeclaration,
    SourceTotal,
    classify_exclusions,
    discover_and_freeze,
    serialise_set_file,
)
from factory.logs_pointer import env  # noqa: E402
from factory.rpc import Call, RpcClient  # noqa: E402
from factory.run import _token_address  # noqa: E402
from factory.stress import (  # noqa: E402,E501
    S_DEN,
    k_subsets,
    member2_candidates,
    read_pool_states,
    select_member2,
)
from factory.tree import analyzed_set  # noqa: E402

ETH = "0xeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee"
LLAMA = "https://yields.llama.fi/pools"
FACTORY_ROOTS = ("pool_factory_stable_ng", "pool_factory_old", "pool_registry_main")


class Row:                      # the three attributes `k_subsets` and the candidates read
    def __init__(self, p):
        self.address, self.paired_assets = p.address, list(p.paired_assets)
        self.tvl_at_par = p.tvl_at_par


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("token")
    ap.add_argument("--classes", required=True, help="Curve registry classes in scope")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--source", help="the freeze event's source line (required with --write)")
    # P-13.04: a token whose exit set is another root's pools (USDS: one exit set for both
    # tokens, memo #4 §5 (1); the pools hold DAI) names that root as the numeraire
    ap.add_argument("--numeraire-roots",
                    help="comma-separated root ids of the numeraire tokens (one exit set)")
    ap.add_argument("--self-referential-keys", default="",
                    help="chainlog keys of the token's own wrappers (memo #4 §5 (3))")
    ap.add_argument("--self-referential-roots", default="",
                    help="root ids of the token's own wrappers")
    a = ap.parse_args()
    token, classes = a.token, a.classes.split(",")
    cfg = load(REPO / "config", token)
    nums = ([cfg.root(r).address.lower() for r in a.numeraire_roots.split(",")]
            if a.numeraire_roots else [_token_address(cfg, token).lower()])
    numeraire = nums[0]
    rpc = RpcClient(env(REPO, "ETH_RPC_URL"))
    cands = fetch_candidates(catalog_get, classes)
    eligible = set(nums) | set(cfg.paired)
    discovered = list({p.address: p for num in nums
                       for p in value_candidates(rpc, cands, num, eligible)}.values())
    volatile = {r.address for r in cfg.labels.values() if r.node_class == "volatile"} | {ETH}
    selfref = {cfg.root(r).address.lower() for r in a.self_referential_roots.split(",") if r}
    if a.self_referential_keys:
        cl = cfg.root("chainlog").address
        for k in a.self_referential_keys.split(","):
            got = rpc.read([Call(cl, "getAddress(bytes32)", ("address",),
                                 (k.encode().ljust(32, b"\0"),))])[0]
            selfref.add(got.one().lower())
    print("self-referential", sorted(selfref))
    excluded = classify_exclusions(discovered, volatile, selfref)
    for e in excluded:
        print("  excluded", e.address, e.exclusion_reason)
    gone = {e.address for e in excluded}
    in_scope = {p.address for p in discovered} - gone

    api_total = 0
    for registry in classes:
        for row in catalog_get(f"https://api.curve.finance/api/getPools/ethereum/{registry}"
                               )["data"]["poolData"]:
            if row["address"].lower() in in_scope:
                api_total += int(float(row.get("usdTotal") or 0))
    llama = requests.get(LLAMA, timeout=120).json()["data"]
    llama_rows = [p for p in llama if p.get("chain") == "Ethereum"
                  and p.get("project") == "curve-dex"
                  and set(nums) & {str(x).lower() for x in (p.get("underlyingTokens") or [])}
                  and p.get("pool", "") != ""]
    legs = [SourceTotal("curve_api_usdTotal", api_total),
            SourceTotal("defillama_curve_dex", int(sum(p["tvlUsd"] for p in llama_rows))),
            SourceTotal("chain_par_at_run_block",
                        sum(p.tvl_at_par for p in discovered if p.address in in_scope))]
    print("block", rpc.run_block, "| candidates", len(discovered), "| excluded", len(excluded))
    for leg in legs:
        print("  leg", leg.source_id, leg.total)
    scope = ScopeDeclaration(
        description=(f"{token} pools in the Curve registry classes that held {token} pools at "
                     "inventory, post-5.4 exclusion, valued under the paired_asset-class "
                     "par-eligibility rule"),
        classes=tuple(classes))
    today = datetime.datetime.now(datetime.UTC).date().isoformat()
    m, fs = discover_and_freeze(legs, discovered, excluded, today, rpc.run_block, scope)
    print("DET-09 M =", m, "| coverage", fs.freeze_coverage)
    for p in fs.pools:
        print("  frozen", p.address, p.tvl_at_par, list(p.paired_assets),
              "zeroed", [(z.address, z.units) for z in p.zeroed_sides])

    pins = []
    for p in fs.pools:
        for root_id in FACTORY_ROOTS:
            if root_id not in cfg.roots:
                continue
            fac = cfg.root(root_id).address
            n = int(rpc.read([Call(fac, "pool_count()", ("uint256",))])[0].one())
            got = rpc.read([Call(fac, "pool_list(uint256)", ("address",), (i,))
                            for i in range(n)])
            hits = [i for i, r in enumerate(got) if r.ok and r.one().lower() == p.address]
            if hits:
                assert len(hits) == 1
                pins.append((p.address, root_id, hits[0], n, [p.address, numeraire]))
                break
        else:
            raise SystemExit(f"{p.address}: not listed by any signed factory root")
    for pool, root_id, idx, n, _ in pins:
        print(f"  pin {pool} {root_id} index {idx} (pool_count {n})")

    # P-13.05: the shape read below needs each frozen pool's pin (3pool's kind is its
    # registry's); the pins are found first and handed to it, then printed for the roots file
    if pins and not cfg.frozen_pool_index:
        object.__setattr__(cfg, "frozen_pool_index",
                           [{"pool": q[0], "factory_root": q[1], "index": q[2]} for q in pins])

    rows = [Row(p) for p in fs.pools]
    k90 = k_subsets(rows)["90"]
    states = read_pool_states(rpc, cfg, k90, numeraire, {}, {}, {}, {})   # DAI: 3pool
    s_num = int((Decimal(1) - Decimal("0.02")) * S_DEN)
    per_pool = {}
    for addr in k90:
        i = states[addr].coins.index(next(c for c in nums if c in states[addr].coins))
        per_pool[addr] = pool_depth(states[addr], i, exit_index(states[addr], i), s_num, S_DEN)
    names = analyzed_set(REPO)
    tree_labels = {x: "linked" for x in names if x.lower() != numeraire}
    cands2 = member2_candidates(None, rows, per_pool, [], cfg, {}, {}, [], tree_labels)
    for c in cands2:
        print("  member2 candidate", c.asset, c.depth_at_2pct, round(float(c.share), 4), c.label)
    target = select_member2(cands2)
    if cfg.pool_set.get("member2_target") == "none":    # a family with no Member 2
        target = None
    print("member2_target", target)

    if a.write:
        from dataclasses import replace
        fs = replace(fs, member2_target=target)
        path = cfg.frozen_set_path
        assert a.source, "--source is required with --write"
        assert not path.exists(), "a set file exists: a refreeze is its own ruled event"
        path.write_text(serialise_set_file(fs), encoding="utf-8", newline="")
        h = hashlib.sha256(path.read_bytes()).hexdigest()[:8]
        append(REPO / f"out/logs/events_{token.lower()}.jsonl", FreezeEvent(
            date=today, token=token, freeze_block=rpc.run_block, set_file_hash=h,
            set_file_path=f"config/{path.name}",
            source=f"{a.source}, tools/freeze_pools.py, M = {m}"))
        print("written", path.name, h, "pins:", json.dumps(
            [{"pool": q[0], "factory_root": q[1], "index": q[2], "block": rpc.run_block}
             for q in pins]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
