"""Step 12: the flat table for archetype #3 (memo #3; A-69).

The same row shape and rule as `table.build_rows`: every value is RESOLVED from its
`source_path` in the bundle, tree, stress report, mirror or wording - never computed
here. A reserve node is keyed by its category's slug, as archetype #2's are (A-44).
"""

from __future__ import annotations

from factory import reserve_profile as rprof
from factory.report.synthetic_table import slug
from factory.report.table import TableBuilder

SR = "stress/reserve"
READS = "bundle/reserve/reads"
# the sheet's keyed examination values and the unit each prints in
EXAMINATION = (("as_of", "utc_second"), ("signed", "plain_date"), ("reserves_total", "usd"),
               ("tokens_total", "tokens"), ("tokens_ethereum", "tokens"),
               ("tokens_solana", "tokens"),
               ("line_cash", "usd"), ("cash_uninsured", "usd"), ("line_buidl", "usd"),
               ("surplus", "usd"), ("buidl_solana", "usd"), ("buidl_bsc", "usd"),
               ("buidl_avalanche", "usd"), ("buidl_aptos", "usd"))


def build_rows(bundle: dict, tree: dict, stress: dict, mirror: dict,
               wording: dict | None = None, gate: dict | None = None) -> list[dict]:
    t = TableBuilder({"bundle": bundle, "tree": tree, "stress": stress, "mirror": mirror,
                      "wording": wording or {}, "gate": gate or {}})
    syn, reads = stress["reserve"], bundle["reserve"]["reads"]
    token = bundle["header"]["token"]
    prof = rprof.profile(token)
    tb = prof["table"]

    # ---- header ------------------------------------------------------------------------
    for k, u, own in (("token", "literal", "DET-83"), ("run_block", "block", "DET-83"),
                      ("block_timestamp", "unix_s", "DET-83"), ("sheet_hash", "hash", "DET-77"),
                      ("bundle_hash", "hash", "DET-13"), ("pipeline_version", "literal", "DET-87"),
                      ("freeze_date", "date", "DET-29")):
        t.add(f"header.{k}", k.replace("_", " "), f"bundle/header/{k}", u, "header", own)
    t.add("header.tree_hash", "tree hash", "tree/tree_hash", "hash", "header", "DET-84")
    t.add("header.stress_hash", "stress hash", "stress/header/stress_hash", "hash", "header",
          "DET-84")
    t.add("header.archetype", "archetype", "wording/reserve/archetype_name", "literal",
          "header", "DET-83")

    # ---- the examination (memo #3 §2): the backing, as keyed from the signed sheet -------
    for k, u in tb["exam"]:
        t.add(f"exam.{k}", f"examination {k.replace('_', ' ')}", f"mirror/examination/{k}", u,
              "verifiability", "DET-74")
    t.add("exam.reserve_ratio", "reserves / redeemable tokens, same examination",
          f"{SR}/inputs/reserve_ratio", "ratio", "mechanism state", "DET-61",
          "redeemable_tokens")
    t.add("exam.full_cover", "reserves equal to redeemable tokens",
          "wording/reserve/full_cover", "ratio", "stress", "DET-39", "redeemable_tokens")
    t.add("exam.near_bound_floor", "reserve ratio notice floor (T-07 below it)",
          "gate/DET-61/reserve_ratio_bound", "ratio", "mechanism state", "DET-61",
          "redeemable_tokens")

    # ---- the as-of supply check (A-64) ----------------------------------------------
    a = "bundle/reserve/as_of"
    for k, u in (("block", "block"), ("block_timestamp", "utc_second"),
                 ("next_block_timestamp", "utc_second"),
                 ("as_of_second", "utc_second")):
        t.add(f"asof.{k}", f"as-of {k.replace('_', ' ')}", f"{a}/{k}", u, "supply", "DET-92")
    t.add("asof.total_supply", "totalSupply() at the as-of block", f"{a}/total_supply",
          "tokens_base", "supply", "DET-92")
    if prof["as_of_check"] == "bound":                   # A-80 (memo #3 §2, D-2)
        t.add("asof.units", "examined outstanding units, all networks", "tree/reserve/as_of_units",
              "tokens", "supply", "DET-92")
        t.add("asof.share_of_units", "Ethereum supply at the as-of block / examined units",
              "tree/reserve/as_of_share_of_units", "ratio", "supply", "DET-92", "examined_units")
        t.add("asof.excess_tokens", "Ethereum supply above the examined units (T-32 if above 0)",
              "tree/reserve/as_of_excess_tokens", "tokens", "supply", "DET-92")
        for i in range(len(mirror.get("networks", []))):
            t.add(f"exam.network.{i}", "network in the examination", f"mirror/networks/{i}",
                  "literal", "verifiability", "DET-63")
    else:
        t.add("asof.gap_tokens", "as-of supply less examined Ethereum tokens",
              "tree/reserve/as_of_gap_tokens", "tokens", "supply", "DET-92")

    # ---- verifiability: 0 / 0 / 100 over the two reserve lines -------------------------
    for i, bar in enumerate(tree["bars"]):
        t.add(f"verif.bar.{bar['name']}", f"bar {i + 1}: {bar['name']}",
              f"tree/bars/[name={bar['name']}]/share", "ratio", "verifiability", "DET-17",
              "backing_value")
    t.add("verif.truncated_share", "depth-truncated share of bar 3", "tree/truncated_share",
          "ratio", "verifiability", "DET-17", "backing_value")
    for n in tree["truncated_nodes"]:
        s, base = slug(n["category"]), f"tree/truncated_nodes/[category={n['category']}]"
        t.add(f"verif.truncated.{s}.share", f"truncated: {n['symbol']}", f"{base}/share",
              "ratio", "verifiability", "DET-17", "backing_value")
        t.add(f"verif.truncated.{s}.reason", f"truncated reason: {n['symbol']}",
              f"{base}/reason", "literal", "verifiability", "DET-17")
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
        s, base = slug(n["category"]), f"tree/staleness/D/[category={n['category']}]"
        for k, u, d in (("last_disclosure_date", "date", None), ("staleness_days", "days", None),
                        ("share", "ratio", "backing_value")):
            t.add(f"verif.staleness.{s}.{k}", f"{n['symbol']} {k.replace('_', ' ')}",
                  f"{base}/{k}", u, "verifiability", "DET-18", d)
    for i in range(len(tree["reserve"]["t29"])):
        for k, u in (("category", "literal"), ("cadence", "literal"), ("age_days", "days"),
                     ("overdue", "boolean")):
            t.add(f"verif.t29.{i}.{k}", f"disclosure cadence {k.replace('_', ' ')}",
                  f"tree/reserve/t29/{i}/{k}", u, "verifiability", "DET-18")
    t.add("verif.banner", "admin qualifier banner", "tree/banner", "literal", "verifiability",
          "DET-70")
    for n in tree["nodes"]:
        s, base = slug(n["category"]), f"tree/nodes/[category={n['category']}]"
        line = tree["reserve"]["line_of"][n["category"]]
        t.add(f"tree.node.{s}.symbol", "reserve asset line", f"{base}/symbol", "literal",
              "verifiability", "DET-17")
        t.add(f"tree.node.{s}.label", "node label", f"{base}/label", "literal",
              "verifiability", "DET-17")
        t.add(f"tree.node.{s}.bar", "backing class of the node",
              f"wording/tree/node_bar/{n['label']}", "literal", "verifiability", "DET-17")
        t.add(f"tree.node.{s}.share", f"{n['symbol']} share of backing", f"{base}/share",
              "ratio", "verifiability", "DET-17", "backing_value")
        t.add(f"tree.node.{s}.usd", f"{n['symbol']} examined value",
              f"bundle/reserve/lines/{line}", "usd", "verifiability", "DET-17")
    for k in sorted(tree["denominators"]):
        t.add(f"denominator.{k}", f"denominator of {k}", f"tree/denominators/{k}", "denominator",
              "verifiability", "DET-19")

    # ---- supply (DET-15 / 16 / 33) ------------------------------------------------------
    for k in ("total_supply", "supply_ruled", "origination_sum", "residual",
              "residual_unexplained"):
        t.add(f"supply.{k}", k.replace("_", " "), f"bundle/supply/{k}", "tokens_base",
              "supply", "DET-15")
    t.add("supply.stabilizer_over_supply", "stabilizer debt / supply_ruled",
          "bundle/supply/stabilizer_over_supply", "ratio", "supply", "DET-16", "supply_ruled")
    t.add("supply.bridge_escrow", "bridge adapter escrow", "bundle/supply/bridges/0/amount",
          "tokens_base", "supply", "DET-33")
    t.add("supply.bridge_disclosure", "bridge line", "bundle/supply/bridge_disclosure",
          "literal", "supply", "DET-33")
    for k, u in (("backing_value", "usd"), ("value_scale", "count"),
                 ("backed_supply", "base_units"), ("perimeter", "literal")):
        t.add(f"tree.root.{k}", k.replace("_", " "), f"tree/root/{k}", u, "supply", "DET-15")
    t.add("stabilizer.slice.debt", "protocol stabilizer debt", "tree/stabilizer_slice/debt",
          "base_units", "supply", "DET-22")
    t.add("stabilizer.slice.ceiling_aggregate", "stabilizer ceiling aggregate",
          "tree/stabilizer_slice/ceiling_aggregate", "base_units", "supply", "DET-22")
    t.add("stabilizer.slice.ceiling_share", "stabilizer ceiling aggregate / supply_ruled",
          "tree/stabilizer_slice/ceiling_share_of_supply_ruled", "ratio", "supply", "DET-22",
          "supply_ruled")
    t.add("holdings.ethena.total", "held at Ethena's listed addresses",
          f"{READS}/{rprof.tag(token, 'ethena')}/value/total", "tokens_base", "supply", "DET-15")
    t.add("holdings.ethena.share", "held at Ethena's addresses / supply",
          "tree/reserve/ethena_share", "ratio", "supply", "DET-15", "supply_ruled")
    t.add("holdings.ethena.count", "Ethena addresses read", "tree/reserve/ethena_address_count",
          "count", "supply", "DET-15")
    btag, bkeys = tb["blocked"]
    for k in bkeys:
        t.add(f"admin.blocked.{k}", f"blocklist {k}", f"{READS}/{btag}/value/{k}", "count",
              "admin surface", "DET-68")
    t.add("admin.paused", "token paused()", f"{READS}/{tb['paused']}/value", "boolean",
          "admin surface", "DET-68")
    if tb["old_minting"]:
        t.add("disclosure.old_minting_has_role", "retired minting contract holds the mint role",
              f"{READS}/{tb['old_minting']}/value", "boolean", "admin surface", "DET-68")

    # ---- stress: memo #3 §6's ten cells -----------------------------------------------
    for k, u in (("free_float", "tokens"), ("bridge_escrow", "tokens"),
                 ("total_supply", "tokens"),
                 ("reserve_ratio", None), ("break_even_haircut", "ratio")):
        if u:
            t.add(f"stress.input.{k}", f"stress input {k.replace('_', ' ')}",
                  f"{SR}/inputs/{k}", u, "stress", "DET-57",
                  tb["haircut_den"] if k == "break_even_haircut" else None)
    if prof["stress"]["row2_break_even"]:               # gate 13, question 4: printed, no cell
        t.add("stress.input.break_even_cash", "stress input break even cash",
              f"{SR}/inputs/break_even_cash", "ratio", "stress", "DET-57", "line_cash")
        t.add("stress.input.surplus_computed", "reserves less outstanding units (computed)",
              f"{SR}/inputs/surplus_computed", "usd", "stress", "DET-57")
    ref = f"{SR}/inputs/reference_point"
    for k, u in (("fall", "ratio"), ("from_block", "block"), ("to_block", "block"),
                 ("from_supply", "tokens_base"), ("to_supply", "tokens_base")):
        t.add(f"stress.refpoint.{k}", f"largest 7-day supply fall {k.replace('_', ' ')}",
              f"{ref}/{k}", u, "stress", "DET-48",
              "supply_at_window_start" if k == "fall" else None)
    for k in ("row1", "row2", "row3"):
        t.add(f"stress.headline.{k}", f"headline cell, {k}", f"{SR}/headlines/{k}", "literal",
              "stress", "DET-38")
    units = {"X": "ratio", "lp_flight": "ratio", "exit_demand": "tokens",
             "exit_depth_2pct": "tokens",
             "depeg_pressure_ratio": "ratio", "haircut": "ratio", "loss": "usd",
             "post_loss_backing": "usd", "post_loss_ratio": "ratio"}
    dens = {"X": "free_float", "lp_flight": "lp_supply", "haircut": tb["haircut_den"],
            "post_loss_ratio": "redeemable_tokens"}
    for c in syn["cells"]:
        base = f"{SR}/cells/[id={c['id']}]"
        for k in (k for k in units if k in c):
            unit = "null" if c[k] is None else units[k]
            t.add(f"cell.{c['id']}.{k}", f"{c['id']} {k.replace('_', ' ')}", f"{base}/{k}",
                  unit, "stress", "DET-41" if c["row"] == 1 else "DET-39", dens.get(k))
        for ln in c["counterfactual_lines"]:
            lb = f"{base}/counterfactual_lines/[id={ln['id']}]"
            t.add(f"cell.{c['id']}.cf.{ln['id']}.literal", f"{c['id']} counterfactual",
                  f"{lb}/literal", "literal", "stress", "DET-44")
            v = ln["value_counterfactual"]
            t.add(f"cell.{c['id']}.cf.{ln['id']}.value_counterfactual",
                  f"{c['id']} counterfactual value", f"{lb}/value_counterfactual",
                  "null" if v is None else "ratio", "stress", "DET-44",
                  None if v is None else "redeemable_tokens")
        for r in c.get("k_rows", []):
            kb = f"{base}/k_rows/[k={r['k']}]"
            t.add(f"cell.{c['id']}.K{r['k']}.depth_at_2pct", f"K-subset {r['k']}% depth",
                  f"{kb}/depth_at_2pct", "usd", "stress", "DET-30")
            t.add(f"cell.{c['id']}.K{r['k']}.ratio", f"K-subset {r['k']}% depeg-pressure ratio",
                  f"{kb}/ratio", "null" if r["ratio"] is None else "ratio", "stress", "DET-30")
    for k in sorted(syn["assumptions"]):
        t.add(f"assumption.{k}", f"assumption: {k}", f"{SR}/assumptions/{k}", "literal",
              "assumptions", "DET-57")

    # ---- exit liquidity -----------------------------------------------------------------
    ed = "stress/exit_depth"
    for r in stress["exit_depth"]["sensitivity_rows"]:
        t.add(f"exit.sensitivity.K{r['k']}.depth", f"K-subset {r['k']}% depth at s = 2%",
              f"{ed}/sensitivity_rows/[k={r['k']}]/depth_at_2pct", "base_units",
              "exit liquidity", "DET-30")
        t.add(f"exit.sensitivity.K{r['k']}.share_of_F", f"K-subset {r['k']}% share of F",
              f"{ed}/sensitivity_rows/[k={r['k']}]/share_of_F", "ratio", "exit liquidity",
              "DET-30", "frozen_set_tvl")
    for p in stress["exit_depth"]["depth_curve"]:
        t.add(f"exit.curve.s{p['s']}.s", f"depth curve price impact {p['s']}",
              f"{ed}/depth_curve/[s={p['s']}]/s", "ratio", "exit liquidity", "DET-31",
              "price_impact")
        t.add(f"exit.curve.s{p['s']}.total", f"depth curve s = {p['s']} total",
              f"{ed}/depth_curve/[s={p['s']}]/total", "tokens_base", "exit liquidity",
              "DET-31")
    t.add("exit.freeze_coverage", "frozen set's coverage at freeze",
          f"{READS}/{tb['pools']}/value/frozen_set/freeze_coverage", "ratio", "exit liquidity",
          "DET-29", "discovered_on_curve")
    t.add("exit.lp_flight_literal", "LP-flight assumption line", f"{ed}/lp_flight_literal",
          "literal", "exit liquidity", "DET-36")
    if stress["exit_depth"]["concentration"]:
        for k, u, d in (("largest_paired_asset", "address", None),
                        ("share_of_exit_depth", "ratio", "exit_depth"), ("label", "literal", None)):
            t.add(f"exit.concentration.{k}", f"concentration {k.replace('_', ' ')}",
                  f"{ed}/concentration/{k}", u, "exit liquidity", "DET-11", d)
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

    # ---- bias, redemption, oracle, admin, audit ----------------------------------------
    for i in range(len(mirror.get("bias_table", []))):
        for k, u in (("direction", "literal"), ("mechanism", "literal"), ("tokens", "list"),
                     ("reason", "literal")):
            t.add(f"bias.{i}.{k}", f"bias {k}", f"mirror/bias_table/{i}/{k}", u, "stress",
                  "DET-53")
    rp = "bundle/redemption_paths/0"
    for k in ("r1_path", "r2_who", "r3_received", "r4_rate", "r5_minimum", "r7_capacity",
              "r8", "r9_legal_claim"):
        t.add(f"redemption.{k}", f"redemption {k[:2].upper()}", f"{rp}/{k}", "literal",
              "redemption", "DET-66")
    for i in range(len(bundle["redemption_paths"][0]["r6_gates"])):
        t.add(f"redemption.r6.{i}", "redemption R6 gate", f"{rp}/r6_gates/{i}/kind",
              "literal", "redemption", "DET-66")
    for cat in sorted(tree["reserve"]["attested_rows"]):
        s, base = slug(cat), f"tree/reserve/attested_rows/{cat}"
        for k in sorted(tree["reserve"]["attested_rows"][cat]):
            t.add(f"oracle.attested.{s}.{k}", f"{cat} oracle row {k.replace('_', ' ')}",
                  f"{base}/{k}", None, "oracle table", "DET-55")
    feed = f"{READS}/{rprof.tag(token, 'feed')}/value"
    for k, u in (("feed", "address"), ("answer", "decimal8"), ("updated_at", "unix_s")):
        t.add(f"oracle.feed.{token}.{k}", f"market reference feed {k.replace('_', ' ')}",
              f"{feed}/{k}", u, "oracle table", "DET-54")
    assert reads[rprof.tag(token, "feed")]["value"]["feed"]
    for r in bundle["admin_surface"]:
        sel = f"bundle/admin_surface/[power={r['power']}]"
        rid = f"admin.{r['power']}.{r['holder_address']}"
        for k, a_, u in (("holder_address", "A2 holder", "address"),
                         ("holder_type", "A2 type", "literal"),
                         ("delay_seconds", "A4 delay", "seconds"),
                         ("delay_bucket", "A4 bucket", "literal"),
                         ("veto_address", "A5 veto", "address"),
                         ("upgradeability", "A6", "literal"), ("scope", "A7 scope", "list")):
            t.add(f"{rid}.{k}", f"{r['power']} {a_}", f"{sel}/{k}",
                  u if r[k] is not None else "null", "admin surface", "DET-68")
        t.add(f"{rid}.A8", f"{r['power']} A8 provenance", f"{sel}/provenance/kind", "literal",
              "admin surface", "DET-68")
        if r.get("signers"):                    # DET-68 A3 (P-14.04: weighted, one unit)
            for k in ("threshold", "count", "identity"):
                t.add(f"{rid}.A3.{k}", f"{r['power']} A3 {k}", f"{sel}/signers/{k}",
                      "literal" if k == "identity" else "count", "admin surface", "DET-68")
        if r["provenance"].get("function"):
            t.add(f"{rid}.A8.function", f"{r['power']} A8 function",
                  f"{sel}/provenance/function", "literal", "admin surface", "DET-68")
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
    for k in sorted(mirror.get("audit_tag_date", {})):
        t.add(f"audit.tag_date.{k}", f"{k} analyst-supplied date",
              f"mirror/audit_tag_date/{k}", "date", "audit", "DET-74")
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
