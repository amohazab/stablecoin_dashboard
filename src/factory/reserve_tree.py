"""Step 12: the archetype-#3 tree fold (memo #3 §2, §4).

Tree weight comes from the latest examination's reserve asset lines, at examined values
(the bundle's `reserve.lines`, copied from the signed sheet). Each line is a node keyed
by its category; a line with no category node in the label config is `unlisted` (memo #1
§8.2). Expected headline 0 / 0 / 100.
"""

from __future__ import annotations

from decimal import Decimal

from factory import reserve_profile as rp
from factory.config import Config
from factory.schema import (
    Bundle,
    QualifierRow,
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

VALUE_SCALE = 1                       # the examination states whole US dollars
# memo #3 §13: memo #1 §13's qualifying set, plus `set_parameters` where its scope grants
# the mint-burn role (the sheet's qualifier block)
QUALIFYING = ("mint", "upgrade", "set_oracle", "seize", "set_parameters")
# A-70 (gate 11): the sheet's sentence, from the first run after block 26519713
BANNER_TAIL = ("Backing held by the issuer outside Ethereum; no reserve asset is readable on "
               "Ethereum; on-chain keys shown below.")
# PERIMETER: the token's sentence lives in `reserve_profile` (USDtb's unchanged; A-80).


def node_name(line: str, cfg: Config) -> str:
    """The category a sheet line belongs to, else the line itself, marked."""
    hit = [c for c, n in cfg.category_nodes.items() if n.line == line]
    return hit[0] if hit else f"line:{line}"


def qualifier_reserve(b: Bundle) -> tuple[list[QualifierRow], str]:
    """A-68 (DET-70, archetype #3): the qualifying rows verbatim, and the banner ends with
    memo #3 §13's off-chain sentence."""
    rows = [QualifierRow(power=a.power, holder_type=a.holder_type, signer_disclosure="n/a",
                         delay_bucket=a.delay_bucket, veto=a.veto_address)
            for a in b.admin_surface if a.power in QUALIFYING and a.holder_type != "none"]
    head = ("Verifiability conditional on: " + "; ".join(
        f"{q.power} — {q.holder_type} + {q.delay_bucket}" for q in rows) + "."
            if rows else "No admin power can alter backing — immutable.")
    return rows, f"{head} {BANNER_TAIL}"


def fold_reserve(b: Bundle, cfg: Config) -> VerifiabilityTree:
    from factory.tree import _paired
    lines = {node_name(k, cfg): v for k, v in b.reserve.lines.items()}
    line_of = {node_name(k, cfg): k for k in b.reserve.lines}
    backing = sum(lines.values())
    if backing <= 0:
        raise ValueError("backing_value 0 - nothing to fold")
    nodes = cfg.category_nodes
    label = {c: (nodes[c].label if c in nodes else "unlisted") for c in lines}
    by = dict.fromkeys(LABELS, 0)
    for c, v in lines.items():
        by[label[c]] += v
    shares = TreeShares(**{k: Decimal(v) / Decimal(backing) for k, v in by.items()})
    share = {c: Decimal(v) / Decimal(backing) for c, v in lines.items()}

    # staleness: the `recurses` nodes, dated by the examination (memo #3 §4)
    D, limits, texts = [], {}, {}
    for c in lines:
        if label[c] != "recurses":
            continue
        d = cfg.disclosures.get(c)
        texts[c] = d["disclosure_cadence"] if d else None
        limits[c] = cadence_days(texts[c]) if d else None
        last = str(d["last_disclosure_date"]) if d else None
        D.append(StalenessNode(category=c, symbol=c, share=share[c], last_disclosure_date=last,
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

    qualifier, banner = qualifier_reserve(b)
    paired, concentration, pflags = _paired(b, cfg, {}, {})
    exam = cfg.sheet["examination"]
    # the two figures the page derives from the bundle (the table computes none)
    as_of_tokens = Decimal(b.reserve.as_of.total_supply) / Decimal(10) ** 18
    token = b.header.token
    ethena = b.reserve.reads[rp.tag(token, "ethena")].value
    if rp.profile(token)["as_of_check"] == "bound":        # A-80 (memo #3 §2, D-2)
        units = Decimal(rp.tokens(exam, token))
        as_of = {"as_of_units": str(units),
                 "as_of_share_of_units": str(as_of_tokens / units),
                 "as_of_excess_tokens": str(max(as_of_tokens - units, Decimal(0)))}
    else:
        as_of = {"as_of_gap_tokens": str(as_of_tokens - Decimal(exam["tokens_ethereum"]))}
    reserve = {
        "line_of": line_of,
        "as_of_supply_tokens": str(as_of_tokens),
        **as_of,
        "ethena_held": str(ethena["total"]),
        "ethena_share": str(Decimal(ethena["total"]) / Decimal(b.supply.total_supply)),
        "ethena_address_count": len(ethena["balances"]),
        "examination": dict(exam),
        "attested_rows": {c: {k: v for k, v in row.items() if k != "key"}
                          for c, row in cfg.attested_rows.items()},
        "t29": [{"category": x.symbol, "last_disclosure_date": x.last_disclosure_date,
                 "age_days": x.staleness_days, "cadence": texts[x.symbol],
                 "cadence_days": limits[x.symbol],
                 "overdue": (x.staleness_days is not None and limits[x.symbol] is not None
                             and x.staleness_days > 2 * limits[x.symbol])}
                for x in D],
        "unlisted_lines": sorted(k for k, c in zip(b.reserve.lines,
                                                   map(lambda k: node_name(k, cfg),
                                                       b.reserve.lines), strict=True)
                                 if c not in nodes),
    }
    return VerifiabilityTree(
        token=b.header.token, run_block=b.header.run_block,
        source_bundle_hash=b.header.bundle_hash,
        root=TreeRoot(backing_value=backing, value_scale=VALUE_SCALE,
                      backed_supply=b.supply.origination_sum, supply_ruled=b.supply.supply_ruled,
                      residual=b.supply.residual, perimeter=rp.profile(token)["perimeter"],
                      stabilizer_debt=0),
        shares=shares,
        bars=[TreeBar(name="terminal", share=shares.terminal),
              TreeBar(name="terminal_other_layer", share=shares.terminal_other_layer),
              TreeBar(name="disclosure_dependent",
                      share=shares.recurses + shares.recurses_truncated)],
        truncated_share=trunc,
        truncated_nodes=[TruncatedNode(category=c, symbol=c, share=share[c],
                                       reason=nodes[c].reason or f"depth truncated at {c}")
                         for c in lines if label[c] == "recurses_truncated"],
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
        nodes=sorted((TreeNode(category=c, symbol=c, label=label[c], share=share[c])
                      for c in lines), key=lambda x: (-x.share, x.symbol)),
        stabilizer_slice=StabilizerSlice(debt=0, ceiling_aggregate=0, operation_count=0,
                                         ceiling_share_of_supply_ruled=Decimal(0)),
        flags=[f"unlisted reserve line {c} (memo #1 §8.2)" for c in lines if c not in nodes]
        + pflags,
        reserve=reserve)
