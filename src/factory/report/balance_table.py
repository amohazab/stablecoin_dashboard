"""Step 13: the flat table for archetype #4 (memo #4; A-77).

The same row shape and rule as `table.build_rows`: every value is RESOLVED from its
`source_path` in the bundle, tree, stress report, mirror or wording - never computed
here. A node is keyed by its tree name's slug.
"""

from __future__ import annotations

import re

from factory.report.synthetic_table import slug
from factory.report.table import TableBuilder

SB = "stress/balance_sheet"
TB = "tree/balance_sheet"
READS = "bundle/balance_sheet/reads"


def star_name(key: str, sw: dict) -> str:
    """The reader name of an allocator from any key carrying `ALLOCATOR_<STAR>_A`."""
    m = re.search(r"ALLOCATOR[_-]([A-Z]+)[_-]A", key)
    return sw["star_names"].get(m.group(1), m.group(1).title()) if m else key


def reader_name(cat: str, sw: dict) -> str:
    """Gate (d) B item 6: the name a node is printed under - the page and DET-18 both read
    it from here, so the check matches exactly what the page prints."""
    if cat.endswith(" remainder"):
        return f"{star_name(cat, sw)}: {sw['remainder_name']}"
    m = re.fullmatch(r"(\S+) \((ALLOCATOR_\w+_VAULT)\)", cat)
    if m:
        return f"{star_name(m.group(2), sw)}: {sw['lookthrough_names'].get(m.group(1), m.group(1))}"
    if cat.startswith("SKY"):
        return f"{cat}: {sw['sky_note']}"
    return cat


def build_rows(bundle: dict, tree: dict, stress: dict, mirror: dict,
               wording: dict | None = None, gate: dict | None = None) -> list[dict]:
    t = TableBuilder({"bundle": bundle, "tree": tree, "stress": stress, "mirror": mirror,
                      "wording": wording or {}, "gate": gate or {}})
    sb = stress["balance_sheet"]

    # ---- header ------------------------------------------------------------------------
    for k, u, own in (("token", "literal", "DET-83"), ("run_block", "block", "DET-83"),
                      ("block_timestamp", "unix_s", "DET-83"), ("sheet_hash", "hash", "DET-77"),
                      ("bundle_hash", "hash", "DET-13"), ("pipeline_version", "literal", "DET-87"),
                      ("freeze_date", "date", "DET-29")):
        t.add(f"header.{k}", k.replace("_", " "), f"bundle/header/{k}", u, "header", own)
    t.add("header.tree_hash", "tree hash", "tree/tree_hash", "hash", "header", "DET-84")
    t.add("header.stress_hash", "stress hash", "stress/header/stress_hash", "hash", "header",
          "DET-84")
    t.add("header.archetype", "archetype", "wording/balance_sheet/archetype_name", "literal",
          "header", "DET-83")

    # ---- the ledger (memo #4 §2) -------------------------------------------------------
    r = f"{READS}/FR-U04/value"
    for k in ("vat_debt", "vice", "sum_ilk_debt", "residual"):
        t.add(f"ledger.{k}", f"ledger {k.replace('_', ' ')}", f"{r}/{k}", "rad", "supply", "DET-94")
    b = f"{READS}/FR-U05/value"
    for k in ("vow_dai", "vow_sin", "buffer", "khump"):
        t.add(f"ledger.buffer.{k}", f"surplus buffer {k.replace('_', ' ')}", f"{b}/{k}", "rad",
              "supply", "DET-15")
    t.add("ledger.buffer.caveat", "buffer caveat line", "wording/balance_sheet/buffer_caveat",
          "literal", "supply", "DET-15")
    s6 = f"{READS}/FR-U06/value"
    for k, u in (("dai", "tokens_base"), ("usds", "tokens_base"), ("pot_rad", "rad"),
                 ("other_rad", "rad")):
        t.add(f"supply.line.{k}", f"supply line {k.replace('_', ' ')}", f"{s6}/{k}", u, "supply",
              "DET-15")
    for k in ("total_supply", "supply_ruled", "origination_sum", "residual",
              "residual_unexplained"):
        t.add(f"supply.{k}", k.replace("_", " "), f"bundle/supply/{k}", "tokens_base",
              "supply", "DET-15")
    for i in range(len(bundle["supply"]["bridges"])):
        t.add(f"supply.bridge.{i}.amount", "bridge escrow (DAI + USDS)",
              f"bundle/supply/bridges/{i}/amount", "tokens_base", "supply", "DET-33")
        t.add(f"supply.bridge.{i}.address", "bridge escrow address",
              f"bundle/supply/bridges/{i}/bridge_address", "address", "supply", "DET-33")
    t.add("supply.bridge_disclosure", "bridge line", "bundle/supply/bridge_disclosure",
          "literal", "supply", "DET-33")
    ns = f"{TB}/net_supply"
    for k in ("gross", "module_dai", "own_out", "own_above_debt", "net"):
        t.add(f"net.{k}", f"net supply {k.replace('_', ' ')}", f"{ns}/{k}",
              "tokens_base_2" if k == "net" else "tokens_base", "supply", "DET-15")
    for s_ in sorted(tree["balance_sheet"]["net_supply"]["own_by_star"]):
        t.add(f"net.own.{slug(s_)}", f"own-held units, {s_}", f"{ns}/own_by_star/{s_}",
              "tokens_base", "supply", "DET-15")
    t.add("coverage.ledger", "ledger coverage", f"{TB}/ledger_coverage", "ratio",
          "verifiability", "DET-14", "net_supply")
    t.add("coverage.sentence", "ledger coverage sentence", f"{TB}/ledger_sentence", "literal",
          "verifiability", "DET-14")
    for k in ("gap", "buffer_wad", "difference"):
        t.add(f"coverage.reconciliation.{k}", f"reconciliation {k.replace('_', ' ')}",
              f"{TB}/reconciliation/{k}", "tokens_base", "verifiability", "DET-14")

    # ---- verifiability ------------------------------------------------------------------
    for i, bar in enumerate(tree["bars"]):
        t.add(f"verif.bar.{bar['name']}", f"bar {i + 1}: {bar['name']}",
              f"tree/bars/[name={bar['name']}]/share", "ratio", "verifiability", "DET-17",
              "backing_value")
    t.add("verif.truncated_share", "depth-truncated share of bar 3", "tree/truncated_share",
          "ratio", "verifiability", "DET-17", "backing_value")
    t.add("verif.share.recurses", "share of backing with a disclosure age",
          "tree/shares/recurses", "ratio", "verifiability", "DET-18", "backing_value")
    for k in sorted(tree["balance_sheet"].get("readable_excess", {})):
        t.add(f"tree.excess.{slug(k)}", f"{k}: readable holdings above the node",
              f"{TB}/readable_excess/{k}", "tokens_base", "verifiability", "DET-14")
    t.add("verif.unlisted_share", "unclassified — pending intake (U)", "tree/shares/unlisted",
          "ratio", "verifiability", "DET-17", "backing_value")
    t.add("verif.unclassified_literal", "unclassified literal", "tree/unclassified_literal",
          None, "verifiability", "DET-17")
    st = tree["staleness"]
    for k, u in (("weighted_days", "days"), ("status", "literal"), ("companion", "literal")):
        t.add(f"verif.staleness.{k}", f"staleness {k.replace('_', ' ')}", f"tree/staleness/{k}",
              u if st[k] is not None else "null", "verifiability", "DET-18")
    if st["worst"]:
        for k, u in (("symbol", "literal"), ("days", "days"), ("share", "ratio")):
            t.add(f"verif.staleness.worst.{k}", f"worst node {k}", f"tree/staleness/worst/{k}",
                  u, "verifiability", "DET-18", "backing_value" if k == "share" else None)
    for n in st["D"]:
        s_, base = slug(n["category"]), f"tree/staleness/D/[category={n['category']}]"
        for k, u, d in (("last_disclosure_date", "date", None), ("staleness_days", "days", None),
                        ("share", "ratio", "backing_value")):
            t.add(f"verif.staleness.{s_}.{k}", f"{n['symbol']} {k.replace('_', ' ')}",
                  f"{base}/{k}", u, "verifiability", "DET-18", d)
    for i in range(len(tree["balance_sheet"]["t29"])):
        for k, u in (("category", "literal"), ("cadence", "literal"), ("age_days", "days"),
                     ("overdue", "boolean")):
            t.add(f"verif.t29.{i}.{k}", f"disclosure cadence {k.replace('_', ' ')}",
                  f"{TB}/t29/{i}/{k}", u, "verifiability", "DET-18")
    t.add("verif.banner", "admin qualifier banner", "tree/banner", "literal", "verifiability",
          "DET-70")
    for n in tree["nodes"]:
        s_, base = slug(n["category"]), f"tree/nodes/[category={n['category']}]"
        nb = f"{TB}/nodes/[name={n['category']}]"
        t.add(f"tree.node.{s_}.symbol", "node", f"{base}/symbol", "literal", "verifiability",
              "DET-17")
        t.add(f"tree.node.{s_}.label", "node label", f"{base}/label", "literal",
              "verifiability", "DET-17")
        t.add(f"tree.node.{s_}.bar", "backing class of the node",
              f"wording/tree/node_bar/{n['label']}", "literal", "verifiability", "DET-17")
        t.add(f"tree.node.{s_}.share", f"{n['symbol']} share of backing", f"{base}/share",
              "ratio", "verifiability", "DET-17", "backing_value")
        t.add(f"tree.node.{s_}.value", f"{n['symbol']} counted value", f"{nb}/value",
              "tokens_base", "verifiability", "DET-14")
        t.add(f"tree.node.{s_}.kind", f"{n['symbol']} sleeve", f"{nb}/kind", "literal",
              "verifiability", "DET-14")
    for n in tree["truncated_nodes"]:
        s_, base = slug(n["category"]), f"tree/truncated_nodes/[category={n['category']}]"
        t.add(f"verif.truncated.{s_}.reason", f"truncated reason: {n['symbol']}",
              f"{base}/reason", "literal", "verifiability", "DET-17")
    for k in sorted(tree["denominators"]):
        t.add(f"denominator.{k}", f"denominator of {k}", f"tree/denominators/{k}", "denominator",
              "verifiability", "DET-19")
    for k, u in (("backing_value", "tokens_base_2"), ("value_scale", "count"),
                 ("backed_supply", "tokens_base"), ("perimeter", "literal")):
        t.add(f"tree.root.{k}", k.replace("_", " "), f"tree/root/{k}", u, "supply", "DET-15")
    for i in range(len(tree["flags"])):
        t.add(f"tree.flag.{i}", "tree flag", f"tree/flags/{i}", "literal", "verifiability",
              "DET-17")

    # ---- mechanism state: the near-bound instances, the clippers, the module ------------
    for k in sorted((gate or {}).get("DET-61", {})):
        if k.startswith("zero_"):                       # A-82: ceiling zero, debt outstanding
            t.add(f"mech.zero.{slug(k[5:])}", f"ceiling zero {k[5:]}", f"gate/DET-61/{k}", "rad",
                  "mechanism state", "DET-61")
            continue
        t.add(f"mech.near.{slug(k)}", f"near bound {k}", f"gate/DET-61/{k}", "ratio",
              "mechanism state", "DET-61")
    if bundle["balance_sheet"].get("wound_down"):       # A-82: ilks wound down since the prior run
        t.add("ledger.wound_down", "ledger classes wound down", "bundle/balance_sheet/wound_down",
              "list", "verifiability", "DET-63")
    t.add("mech.near.threshold", "near-bound threshold", "mirror/near_bound_threshold", "ratio",
          "mechanism state", "DET-61")
    t.add("ledger.buffer.flop_gem", "debt auction's gem", f"{b}/flop_gem", "address", "supply",
          "DET-15")
    for k in ("sump", "hump"):                          # the backstop's state (sheet line 74)
        t.add(f"ledger.buffer.{k}", f"vow {k}()", f"{b}/{k}", "literal", "supply", "DET-15")
    t.add("ledger.buffer.mkr", "MKR in the chainlog", f"{READS}/FR-U01/value/entries/MKR",
          "address", "supply", "DET-15")
    t.add("ledger.buffer.backstop", "backstop line", "wording/balance_sheet/backstop_line",
          "literal", "supply", "DET-15")
    for i in bundle["balance_sheet"]["ilks"]:
        if i["clip_stopped"] and i["debt"] and i["registry_class"] in (1, 7):   # DET-95
            t.add(f"mech.stopped.{slug(i['ilk'])}", f"clipper stopped() on {i['ilk']}",
                  f"bundle/balance_sheet/ilks/[ilk={i['ilk']}]/clip_stopped", "count",
                  "mechanism state", "DET-95")
    for k, u in (("psm_tin", "wad"), ("psm_tout", "wad"), ("psm_pocket_gem", "base_units")):
        t.add(f"mech.{k}", k.replace("_", " "), f"bundle/balance_sheet/{k}", u,
              "mechanism state", "DET-96")
    ls = f"{READS}/FR-U12/value"
    for k, u in (("ink", "tokens_base"), ("urns", "count"), ("lssky_total_supply", "tokens_base"),
                 ("sky_held_by_engine", "tokens_base")):
        t.add(f"mech.lockstake.{k}", f"lockstake {k.replace('_', ' ')}", f"{ls}/{k}", u,
              "mechanism state", "DET-55")
    t.add("mech.row3_condition", "row 3 print condition",
          "wording/balance_sheet/row3_not_run", "literal", "stress", "DET-57")

    # ---- stress: memo #4 §6's 19 cells --------------------------------------------------
    for k, u in (("backing", "tokens_base"), ("net_supply", "tokens_base"),
                 ("baseline_coverage", "ratio"), ("pocket", "tokens_base"),
                 ("module_headroom", "tokens_base"), ("stusds_total_assets", "tokens_base"),
                 ("escrowed", "tokens_base"), ("free_float", "tokens_base"),
                 ("net_allocator_exposure", "tokens_base")):
        t.add(f"stress.input.{k}", f"stress input {k.replace('_', ' ')}", f"{SB}/inputs/{k}",
              u, "stress", "DET-57", "net_supply" if u == "ratio" else None)
    for k in ("row1", "row2", "row3", "row4"):
        t.add(f"stress.headline.{k}", f"headline cell, {k}", f"{SB}/headlines/{k}", "literal",
              "stress", "DET-38")
    units = {"h": "ratio", "price": "ratio", "lp_flight": "ratio", "shock": "ratio",
             "X": "ratio", "loss": "tokens_base", "bad_debt": "tokens_base",
             "bad_debt_share_of_net_supply": "ratio", "post_loss_coverage": "ratio",
             "depeg_pressure_ratio": "ratio", "exit_demand": "tokens_base",
             "redeemed_at_module": "tokens_base", "inflow": "tokens_base",
             "forced_sell": "tokens_base", "exit_depth_2pct_without_module": "tokens_base",
             "stusds_absorbed": "tokens_base", "star": "literal"}
    dens = {"post_loss_coverage": "net_supply", "bad_debt_share_of_net_supply": "net_supply",
            "h": "net_allocator_exposure", "X": "free_float", "lp_flight": "lp_supply",
            "shock": "collateral_price"}
    for c in sb["cells"]:
        base = f"{SB}/cells/[id={c['id']}]"
        for k in (k for k in units if k in c):
            unit = "null" if c[k] is None else units[k]
            t.add(f"cell.{c['id']}.{k}", f"{c['id']} {k.replace('_', ' ')}", f"{base}/{k}",
                  unit, "stress", "DET-39", dens.get(k))
        for ln in c["counterfactual_lines"]:
            lb = f"{base}/counterfactual_lines/[id={ln['id']}]"
            t.add(f"cell.{c['id']}.cf.{ln['id']}.literal", f"{c['id']} counterfactual",
                  f"{lb}/literal", "literal", "stress", "DET-44")
    for k in sorted(sb["assumptions"]):
        t.add(f"assumption.{k}", f"assumption: {k}", f"{SB}/assumptions/{k}", "literal",
              "assumptions", "DET-57")

    # ---- exit liquidity -----------------------------------------------------------------
    ed = "stress/exit_depth"
    for p in stress["exit_depth"]["depth_curve"]:
        t.add(f"exit.curve.s{p['s']}.s", f"depth curve price impact {p['s']}",
              f"{ed}/depth_curve/[s={p['s']}]/s", "ratio", "exit liquidity", "DET-31",
              "price_impact")
        for k in ("pool_depth", "gsm_contribution", "total"):
            t.add(f"exit.curve.s{p['s']}.{k}", f"depth curve s = {p['s']} {k.replace('_', ' ')}",
                  f"{ed}/depth_curve/[s={p['s']}]/{k}", "tokens_base", "exit liquidity",
                  "DET-31")
    for r_ in stress["exit_depth"]["sensitivity_rows"]:
        t.add(f"exit.sensitivity.K{r_['k']}.depth", f"K-subset {r_['k']}% depth at s = 2%",
              f"{ed}/sensitivity_rows/[k={r_['k']}]/depth_at_2pct", "tokens_base",
              "exit liquidity", "DET-30")
        t.add(f"exit.sensitivity.K{r_['k']}.share_of_F", f"K-subset {r_['k']}% share of F",
              f"{ed}/sensitivity_rows/[k={r_['k']}]/share_of_F", "ratio", "exit liquidity",
              "DET-30", "frozen_set_tvl")
    t.add("exit.frozen_pools", "frozen set's pools", f"{READS}/FR-U18/value/frozen_set/pools",
          "list", "exit liquidity", "DET-29")
    t.add("exit.freeze_coverage", "frozen set's coverage at freeze",
          f"{READS}/FR-U18/value/frozen_set/freeze_coverage", "ratio", "exit liquidity",
          "DET-29", "discovered_on_curve")
    t.add("exit.par_literal", "par numeraire line", "wording/balance_sheet/par_literal",
          "literal", "exit liquidity", "DET-57")
    t.add("oracle.observation", "observation line", "wording/balance_sheet/observation_literal",
          "literal", "oracle table", "DET-54")
    t.add("exit.lp_flight_literal", "LP-flight assumption line", f"{ed}/lp_flight_literal",
          "literal", "exit liquidity", "DET-36")
    t.add("exit.member2_target", "Member 2 target", "stress/member2_target", "address",
          "exit liquidity", "DET-50")
    for p in bundle["pools"]:
        if p["in_frozen_set"]:
            t.add(f"exit.pool.{p['address']}.tvl", "frozen pool TVL at par",
                  f"bundle/pools/[address={p['address']}]/tvl_at_par", "usd_whole",
                  "exit liquidity", "DET-10")
    o = "bundle/offvenue_share"
    for k, u in (("dex_liquidity_total_discovered", "usd_whole"),
                 ("curve_mainnet_liquidity", "usd_whole"), ("x", "ratio"),
                 ("literal", "literal"), ("source", "literal"), ("date", "date")):
        t.add(f"exit.offvenue.{k}", f"off-venue {k.replace('_', ' ')}", f"{o}/{k}",
              u if bundle["offvenue_share"][k] is not None else "null", "exit liquidity",
              "DET-32", "dex_liquidity_total_discovered" if k == "x" else None)

    # ---- bias, redemption, oracle, admin, audit -----------------------------------------
    for i in range(len(mirror.get("bias_table", []))):
        for k, u in (("direction", "literal"), ("mechanism", "literal"), ("tokens", "list"),
                     ("reason", "literal")):
            t.add(f"bias.{i}.{k}", f"bias {k}", f"mirror/bias_table/{i}/{k}", u, "stress",
                  "DET-53")
    rp = "bundle/redemption_paths/0"
    for k in ("r1_path", "r2_who", "r3_received", "r4_rate", "r5_minimum", "r7_capacity",
              "r8", "r9_legal_claim"):
        t.add(f"redemption.{k}", f"redemption {k[:2].upper()}", f"{rp}/{k}",
              "list" if k == "r3_received" else "literal", "redemption", "DET-66")
    for i in range(len(bundle["redemption_paths"][0]["r6_gates"])):
        t.add(f"redemption.r6.{i}", "redemption R6 gate", f"{rp}/r6_gates/{i}/kind",
              "literal", "redemption", "DET-66")
    for i in bundle["balance_sheet"]["ilks"]:
        if not i["debt"]:
            continue
        if i["registry_class"] in (1, 7):
            t.add(f"oracle.pip.{slug(i['ilk'])}", f"{i['ilk']} price source (Spot pip, the OSM)",
                  f"{READS}/FR-U03/value/{i['ilk']}/pip", "address", "oracle table", "DET-55")
        elif i["registry_class"] in (3, 5):
            t.add(f"oracle.debt_value.{slug(i['ilk'])}", f"{i['ilk']} price source",
                  "wording/balance_sheet/debt_value_row", "literal", "oracle table", "DET-55")
    fd = f"{READS}/FR-U17/value"
    for tok in sorted(bundle["balance_sheet"]["reads"]["FR-U17"]["value"]):
        for k, u in (("feed", "address"), ("answer", "decimal8"), ("updated_at", "unix_s")):
            t.add(f"oracle.feed.{tok}.{k}", f"{tok} reference feed {k.replace('_', ' ')}",
                  f"{fd}/{tok}/{k}", u, "oracle table", "DET-54")
    for row in bundle["admin_surface"]:
        sel = (f"bundle/admin_surface/[power={row['power']},"
               f"holder_address={row['holder_address']}]")
        rid = f"admin.{row['power']}.{row['holder_address']}"
        for k, a_, u in (("holder_address", "A2 holder", "address"),
                         ("holder_type", "A2 type", "literal"),
                         ("delay_seconds", "A4 delay", "hours"),
                         ("delay_bucket", "A4 bucket", "literal"),
                         ("veto_address", "A5 veto", "address"),
                         ("upgradeability", "A6", "literal"), ("scope", "A7 scope", "list")):
            t.add(f"{rid}.{k}", f"{row['power']} {a_}", f"{sel}/{k}",
                  u if row[k] is not None else "null", "admin surface", "DET-68")
        t.add(f"{rid}.A8", f"{row['power']} A8 provenance", f"{sel}/provenance/kind", "literal",
              "admin surface", "DET-68")
    sm = bundle["static_metadata"]
    for i in range(len(sm["audits"])):
        for k in ("firm", "date", "scope"):
            t.add(f"audit.{i}.{k}", f"audit {k}", f"bundle/static_metadata/audits/{i}/{k}",
                  "date" if k == "date" else "literal", "static metadata", "DET-73")
    for k in ("platform", "max"):
        t.add(f"audit.bug_bounty.{k}", f"bug bounty {k}",
              f"bundle/static_metadata/bug_bounty/{k}", "literal", "static metadata", "DET-73")
    for k, u in (("last_material_change_audited", "literal"), ("staleness_date", "date"),
                 ("counterparties", "literal")):
        t.add(f"audit.{k}", k.replace("_", " "), f"bundle/static_metadata/{k}", u,
              "static metadata", "DET-73")
    for k in sorted(mirror.get("audit_tag_agent", {})):
        t.add(f"audit.tag_agent.{k}", f"{k} agent-supplied date",
              f"mirror/audit_tag_agent/{k}", "date", "audit", "DET-74")
    for i in range(len(mirror.get("source_conflict", []))):
        for k in ("id", "docs", "docs_url", "source", "source_url", "follows"):
            t.add(f"conflict.{i}.{k}", f"source conflict {k.replace('_', ' ')}",
                  f"mirror/source_conflict/{i}/{k}", "literal", "static metadata", "DET-73")
    for i in range(len(mirror.get("agent_source", []))):
        for k, u in (("id", "literal"), ("value", "literal"), ("url", "literal"),
                     ("asof", "literal"), ("date", "date")):
            t.add(f"source.{i}.{k}", f"agent-supplied source {k}",
                  f"mirror/agent_source/{i}/{k}", u, "static metadata", "DET-74")
    return t.rows
