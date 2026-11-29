"""Step 13: the archetype-#4 tree fold (memo #4 §2, §4).

Every node is a sleeve's backing counted up to that sleeve's debt net of own-held units
(gate 12 question 5, Amin's perimeter): the swap module's boxed USDC up to its net debt;
each collateral gem summed over its ilks, each ilk capped at its own debt; lockstake's SKY
up to its debt; each allocator vault at debt value net of own-held units (netted per Star,
split pro rata to debt), followed one layer down through the label config's look-through
tokens, the unread remainder `recurses_truncated`; each RWA vault at its debt. All values
are USD in wad (1e18). `node_values` is pure over the bundle and the rules the tree
carries, so DET-14 and DET-19 replay it from the bundle alone.
"""

from __future__ import annotations

from decimal import Decimal

from factory.config import Config
from factory.schema import (
    Bundle,
    StabilizerSlice,
    StalenessNode,
    StalenessWorst,
    TreeBar,
    TreeNode,
    TreeRoot,
    TreeShares,
    TreeStaleness,
    TruncatedNode,
    VerifiabilityTree,
)
from factory.synthetic_tree import LABELS, _days, _pct1, cadence_days

WAD, RAY, RAD = 10 ** 18, 10 ** 27, 10 ** 45
VALUE_SCALE = WAD
PERIMETER = ("DAI and USDS are the Vat's one ledger; backing is each sleeve's assets counted "
             "up to that sleeve's debt net of own-held units (memo #4 §2)")
LEDGER_SENTENCE = ("allocator and RWA positions are counted at the debt they owe, not at the "
                   "value of what they hold; vault collateral counts only up to its own debt.")
STAR_OF = {"BLOOM": "Grove", "GROVE": "Grove"}       # Grove's two vaults share one SubProxy


def rules_of(cfg: Config) -> dict:
    """What the fold needs from config, carried in the tree so the replay needs no config."""
    return {"gem_symbol": {a: r.symbol for a, r in cfg.labels.items()},
            "gem_label": {a: r.label for a, r in cfg.labels.items()},
            "class_nodes": {str(k): {"name": v["name"], "label": v["label"],
                                     "reason": v["reason"]} for k, v in cfg.class_nodes.items()},
            "lookthrough": {t["symbol"]: {"label": t["label"], "reason": t.get("reason"),
                                          "pass_through": t.get("pass_through"),
                                          "valuation": t["valuation"]}
                            for t in cfg.lookthrough}}


def _star(vault_key: str) -> str:
    name = vault_key.removeprefix("ALLOCATOR_").removesuffix("_VAULT").removesuffix("_A")
    return STAR_OF.get(name, name)


def node_values(b: Bundle, rules: dict) -> list[dict]:
    """`[{name, label, value, reason, kind, parent}]` - pure over the bundle's reads."""
    r = {k: v.value for k, v in b.balance_sheet.reads.items()}
    by = {i.ilk: i for i in b.balance_sheet.ilks}
    out: list[dict] = []
    # the swap module (registry class 6): boxed gem up to its debt net of pre-minted DAI
    p = r["FR-U07"]
    psm = by[p["ilk"]]
    net = max(0, psm.debt // RAY - p["module_dai"])
    pocket = p["pocket_gem"] * 10 ** (18 - p["gem_decimals"])
    out.append({"name": f"{rules['gem_symbol'].get(p['gem'], 'gem')} (swap module)",
                "label": rules["gem_label"].get(p["gem"], "unlisted"), "value": min(pocket, net),
                "kind": "swap_module", "parent": None, "reason": None})
    # collateral vaults (class 1), per gem, each ilk capped at its own debt
    gems: dict[str, int] = {}
    for c in r["FR-U23"].values():
        held = c["held"] * 10 ** (18 - c["decimals"])
        gems[c["gem"]] = gems.get(c["gem"], 0) + min(held * c["price_ray"] // RAY,
                                                      c["debt_rad"] // RAY)
    for gem, v in sorted(gems.items()):
        out.append({"name": rules["gem_symbol"].get(gem, f"unlisted:{gem}"),
                    "label": rules["gem_label"].get(gem, "unlisted"), "value": v,
                    "kind": "collateral", "parent": None, "reason": None})
    # lockstake (class 7): the ledger's ink at the ilk's OSM price, up to its debt
    ls = r["FR-U12"]
    st = r["FR-U03"][ls["ilk"]]
    sky_gem = r["FR-U02"]["ilks"][ls["ilk"]]["gem"]
    lsk_val = ls["ink"] * (st["spot"] * st["mat"] // RAY) // RAY
    out.append({"name": f"{rules['gem_symbol'].get(sky_gem, 'SKY')} (lockstake)",
                "label": rules["gem_label"].get(sky_gem, "terminal"),
                "value": min(lsk_val, by[ls["ilk"]].debt // RAY), "kind": "lockstake",
                "parent": None, "reason": None})
    # allocators (class 5): per Star net of own-held units, split pro rata to vault debt
    own = r["FR-U09"]["vaults"]
    star_debt: dict[str, int] = {}
    star_own: dict[str, int] = {}
    for vk, v in own.items():
        s = _star(vk)
        star_debt[s] = star_debt.get(s, 0) + by[v["ilk"]].debt // RAY
        star_own[s] = star_own.get(s, 0) + sum(
            a["usds"] + a["dai"] + a["susds_assets"] + a["stusds_assets"] + a["sdai_assets"]
            for a in v["addresses"].values() if a["counted"])
    cls5 = rules["class_nodes"]["5"]
    for vk, v in sorted(own.items()):
        d = by[v["ilk"]].debt // RAY
        if not d:
            continue
        s = _star(vk)
        node = max(0, star_debt[s] - star_own[s]) * d // star_debt[s]
        kids = []
        for sym, h in sorted(r["FR-U24"][vk]["held"].items()):
            rule = rules["lookthrough"].get(sym)
            if rule is None or rule["valuation"] == "nav_not_read":
                continue
            kids.append((sym, rule, h["assets"] * 10 ** (18 - h["underlying_decimals"])))
        readable = sum(k[2] for k in kids)
        scale = (Decimal(node) / Decimal(readable)) if readable > node else Decimal(1)
        used = 0
        for sym, rule, val in kids:
            v2 = int(Decimal(val) * scale)
            used += v2
            out.append({"name": f"{sym} ({vk})", "label": rule["label"], "value": v2,
                        "kind": "lookthrough", "parent": vk, "reason": rule["reason"],
                        "pass_through": rule.get("pass_through")})
        out.append({"name": f"{vk} remainder", "label": cls5["label"], "value": node - used,
                    "kind": "allocator_remainder", "parent": vk, "reason": cls5["reason"],
                    "readable_excess": max(0, readable - node)})
    # RWA vaults (class 3) at their debt
    cls3 = rules["class_nodes"]["3"]
    for i in b.balance_sheet.ilks:
        if i.registry_class == 3 and i.debt:
            out.append({"name": i.ilk, "label": cls3["label"], "value": i.debt // RAY,
                        "kind": "rwa", "parent": None, "reason": cls3["reason"]})
    return [n for n in out if n["value"] > 0 or n.get("readable_excess")]


def net_supply(b: Bundle) -> dict:
    """Gate 12 question 5: gross supply less the module's DAI and each Star's own-held units
    up to its debt; units above a Star's debt stay in net supply as a line."""
    r = {k: v.value for k, v in b.balance_sheet.reads.items()}
    by = {i.ilk: i for i in b.balance_sheet.ilks}
    own = r["FR-U09"]["vaults"]
    debt: dict[str, int] = {}
    held: dict[str, int] = {}
    for vk, v in own.items():
        s = _star(vk)
        debt[s] = debt.get(s, 0) + by[v["ilk"]].debt // RAY
        held[s] = held.get(s, 0) + sum(
            a["usds"] + a["dai"] + a["susds_assets"] + a["stusds_assets"] + a["sdai_assets"]
            for a in v["addresses"].values() if a["counted"])
    out_ = sum(min(held[s], debt[s]) for s in held)
    above = sum(max(0, held[s] - debt[s]) for s in held)
    module = r["FR-U07"]["module_dai"]
    gross = b.supply.supply_ruled
    return {"gross": gross, "module_dai": module, "own_by_star": dict(sorted(held.items())),
            "own_out": out_, "own_above_debt": above, "net": gross - module - out_}


def fold_balance_sheet(b: Bundle, cfg: Config) -> VerifiabilityTree:
    from factory.tree import _paired, qualifier_of
    rules = rules_of(cfg)
    nodes = node_values(b, rules)
    backing = sum(n["value"] for n in nodes)
    if backing <= 0:
        raise ValueError("backing_value 0 - nothing to fold")
    by = dict.fromkeys(LABELS, 0)
    for n in nodes:
        by[n["label"] if n["label"] in by else "unlisted"] += n["value"]
    shares = TreeShares(**{k: Decimal(v) / Decimal(backing) for k, v in by.items()})
    share = {n["name"]: Decimal(n["value"]) / Decimal(backing) for n in nodes}

    disc = {d["row_key"]: d for d in cfg.sheet.get("disclosure", [])}

    def row_for(n):
        key = n.get("pass_through") or n["name"].split(" (")[0]
        return next((d for k, d in disc.items() if k.split(" (")[0] == key), None)

    D, texts, limits = [], {}, {}
    for n in nodes:
        if n["label"] != "recurses":
            continue
        d = row_for(n)
        texts[n["name"]] = d["disclosure_cadence"] if d else None
        limits[n["name"]] = cadence_days(texts[n["name"]]) if d else None
        last = str(d["last_disclosure_date"]) if d else None
        if last and last.startswith("per-run read"):
            ts = b.balance_sheet.reads["FR-U22"].value.get(n["name"], {}).get("updated_at")
            import datetime as _dt
            last = (_dt.datetime.fromtimestamp(ts, _dt.UTC).date().isoformat() if ts else None)
        D.append(StalenessNode(category=n["name"], symbol=n["name"], share=share[n["name"]],
                               last_disclosure_date=last,
                               staleness_days=_days(b, last) if last else None))
    trunc = shares.recurses_truncated
    companion = (f"{_pct1(trunc)}% of backing depth-truncated — staleness not assessed"
                 if trunc > 0 else None)
    if not D:
        st = TreeStaleness(D=[], weighted_days=None, worst=None, companion=companion,
                           status="no disclosure-dependent nodes")
    elif any(x.staleness_days is None for x in D):
        st = TreeStaleness(D=D, weighted_days=None, worst=None, companion=companion,
                           status="inputs_owed — DET-76(e)")
    else:
        tot = sum(x.share for x in D)
        w = max(D, key=lambda x: (x.staleness_days, x.share))
        st = TreeStaleness(D=D, weighted_days=sum(x.share * x.staleness_days for x in D) / tot,
                           worst=StalenessWorst(symbol=w.symbol, days=w.staleness_days,
                                                share=w.share),
                           companion=companion, status=None)
    qualifier, banner = qualifier_of(b)
    paired, concentration, pflags = _paired(b, cfg, {}, {})
    ns = net_supply(b)
    buf = b.balance_sheet.reads["FR-U05"].value["buffer"]
    gap = ns["net"] - backing
    balance = {
        "rules": rules,
        "nodes": nodes,
        "net_supply": {k: (str(v) if not isinstance(v, dict) else {a: str(x) for a, x in v.items()})
                       for k, v in ns.items()},
        "ledger_coverage": str(Decimal(backing) / Decimal(ns["net"])),
        "ledger_sentence": LEDGER_SENTENCE,
        # gate (d) B item 8: each scaled vault's readable excess as a figure (wad), beside
        # its flag line, so the page prints it in DAI
        "readable_excess": {n["parent"]: str(n["readable_excess"]) for n in nodes
                            if n.get("readable_excess")},
        "reconciliation": {"gap": str(gap), "buffer_wad": str(buf // RAY),
                           "difference": str(gap + buf // RAY)},
        "t29": [{"category": x.symbol, "last_disclosure_date": x.last_disclosure_date,
                 "age_days": x.staleness_days, "cadence": texts[x.symbol],
                 "cadence_days": limits[x.symbol],
                 "overdue": (x.staleness_days is not None and limits[x.symbol] is not None
                             and x.staleness_days > 2 * limits[x.symbol])} for x in D],
    }
    flags = [f"unlisted node {n['name']} (memo #1 §8.2)" for n in nodes if n["label"] == "unlisted"]
    flags += [f"{n['parent']}: readable holdings exceed the node by {n['readable_excess']} "
              "(scaled pro rata; reviewer decision, gate 12 Q8)"
              for n in nodes if n.get("readable_excess")]
    return VerifiabilityTree(
        token=b.header.token, run_block=b.header.run_block,
        source_bundle_hash=b.header.bundle_hash,
        root=TreeRoot(backing_value=backing, value_scale=VALUE_SCALE,
                      backed_supply=b.supply.origination_sum, supply_ruled=b.supply.supply_ruled,
                      residual=b.supply.residual, perimeter=PERIMETER, stabilizer_debt=0),
        shares=shares,
        bars=[TreeBar(name="terminal", share=shares.terminal),
              TreeBar(name="terminal_other_layer", share=shares.terminal_other_layer),
              TreeBar(name="disclosure_dependent",
                      share=shares.recurses + shares.recurses_truncated)],
        truncated_share=trunc,
        truncated_nodes=[TruncatedNode(category=n["name"], symbol=n["name"],
                                       share=share[n["name"]],
                                       reason=n["reason"] or f"depth truncated at {n['name']}")
                         for n in nodes if n["label"] == "recurses_truncated"],
        unclassified_literal=(f"{_pct1(shares.unlisted)}% of backing unclassified — "
                              "pending intake" if shares.unlisted > 0 else None),
        staleness=st, qualifier=qualifier, banner=banner,
        denominators={"shares": "backing_value", "bars": "backing_value",
                      "truncated_share": "backing_value",
                      "truncated_nodes.share": "backing_value",
                      "staleness.D.share": "backing_value",
                      "concentration.share_of_exit_depth": "frozen_set_freeze_tvl",
                      "root.backing_value": "amount", "root.backed_supply": "amount",
                      "root.supply_ruled": "amount", "root.residual": "amount",
                      "root.stabilizer_debt": "amount",
                      "stabilizer_slice.debt": "amount",
                      "stabilizer_slice.ceiling_aggregate": "amount",
                      "stabilizer_slice.ceiling_share_of_supply_ruled": "supply_ruled"},
        paired_assets=paired, concentration=concentration,
        nodes=sorted((TreeNode(category=n["name"], symbol=n["name"], label=n["label"],
                               share=share[n["name"]]) for n in nodes),
                     key=lambda x: (-x.share, x.symbol)),
        stabilizer_slice=StabilizerSlice(debt=0, ceiling_aggregate=0, operation_count=0,
                                         ceiling_share_of_supply_ruled=Decimal(0)),
        flags=flags + pflags,
        balance_sheet=balance)
