"""B-10: DET-57's assumptions block, per token (inventory D).

Each row is `{id, required, data_ref: [field_id, ...], rule_ref}`: `data_ref`
names flat-table rows, `rule_ref` a memo section; at least one is present.
Required IDs per DET-57's letter; `h5_slippage_bound` and `gsm_fee_exit` are
GHO's, `lst_discount_grid` crvUSD's and GHO's, and LUSD's `sell_side_bound` is
the exempt literal. Step 6's own assumption keys follow as additional rows,
each pointing at its `assumption.<key>` row (inventory D's subsumption list is
B-11's rendering choice, not a deletion here).
"""

from __future__ import annotations

REQUIRED_ALL = ("stock_only", "observation", "lp_sticky", "lp_grid", "sell_side_bound",
                "par_numeraire", "shock_grid_fixed", "member2_target", "freeze_reference")
# A-36 (P-10.04): archetype #2's required IDs
REQUIRED_SYNTHETIC = ("stock_only", "observation", "par_numeraire", "funding_reversal_rate",
                      "venue_loss_shock", "redemption_fraction", "blocks_7d", "freeze_reference")


# A-69: archetype #3's required IDs
REQUIRED_RESERVE = ("stock_only", "observation", "par_numeraire", "redemption_fraction",
                    "lp_grid", "bank_loss", "fund_haircut", "freeze_reference")
# A-77: archetype #4's required IDs (memo #4 §2, §3, §6, §7; memo #1 §5.7, §6.2.5)
REQUIRED_BALANCE = ("stock_only", "observation", "par_numeraire", "perimeter", "buffer",
                    "lp_grid", "liquidation", "exit_run", "member2_target", "freeze_reference",
                    "shock_grid_fixed")               # A-78: row 3 printed (P-13.09 decision)


class AssumptionsIncomplete(ValueError):
    """A required DET-57 ID with neither a data_ref nor a rule_ref."""


def _ids(rows: list[dict], prefix: str) -> list[str]:
    return [r["field_id"] for r in rows if r["field_id"].startswith(prefix)]


def build(token: str, rows: list[dict]) -> list[dict]:
    have = {r["field_id"] for r in rows}
    out: list[dict] = []

    def add(aid: str, data_ref: list[str] | None, rule_ref: str | None, required=True):
        refs = [f for f in (data_ref or []) if f in have]
        if data_ref and len(refs) != len(data_ref):
            missing = sorted(set(data_ref) - have)
            raise AssumptionsIncomplete(f"{token} {aid}: data_ref absent from the table {missing}")
        if required and not refs and not rule_ref:
            raise AssumptionsIncomplete(f"{token} {aid}: no data_ref and no rule_ref")
        out.append({"id": aid, "required": required, "data_ref": refs or None,
                    "rule_ref": rule_ref})

    from factory.mirror import archetype
    if archetype(token) == "synthetic":
        return _synthetic(token, rows, add, out)
    if archetype(token) == "reserve":
        return _reserve(token, rows, add, out)
    if archetype(token) == "balance_sheet":
        return _balance(token, rows, add, out)
    add("stock_only", _ids(rows, "bias."), "memo §7.1")
    if token == "crvUSD":
        add("observation", [f for f in _ids(rows, "oracle.") if f.endswith(".ema_window_s")],
            "memo §7.2")
    else:
        add("observation", [f for f in _ids(rows, "oracle.") if f.endswith(".deviation_bps")],
            "memo §7.2")
    add("lp_sticky", ["exit.lp_flight_literal"], "memo §6.1.4")
    add("lp_grid", ["exit.lp_flight_literal"], "memo §6.1.4")
    if token == "LUSD":
        add("sell_side_bound", _ids(rows, "node.") + ["assumption.absorption"], "memo §6.3")
    else:
        add("sell_side_bound", _ids(rows, "node."), "memo §6.3")
    if token == "GHO":
        add("h5_slippage_bound", _ids(rows, "mech.reserve."), "memo §6.3 H5")
        add("gsm_fee_exit", [f for f in _ids(rows, "exit.gsm.") if f.endswith(".fee_exit")],
            "memo §5.10")
    add("par_numeraire", _ids(rows, "exit.base_virtual_price."), "memo §6.1.3")
    add("shock_grid_fixed", None, "memo §6.2.1")
    if token in ("crvUSD", "GHO"):
        add("lst_discount_grid", None, "memo §6.2.2")
    add("member2_target", ["exit.member2_target"], "memo §6.2.5")
    add("freeze_reference", ["header.freeze_date"], "memo §5.7")
    for f in sorted(_ids(rows, "assumption.")):
        out.append({"id": f.split(".", 1)[1], "required": False, "data_ref": [f],
                    "rule_ref": None})
    required = set(REQUIRED_ALL) | ({"h5_slippage_bound", "gsm_fee_exit"} if token == "GHO"
                                    else set()) | ({"lst_discount_grid"}
                                                   if token in ("crvUSD", "GHO") else set())
    got = {a["id"] for a in out if a["required"]}
    if got != required:
        raise AssumptionsIncomplete(f"{token}: required IDs {sorted(required ^ got)}")
    return out


def _synthetic(token: str, rows: list[dict], add, out: list[dict]) -> list[dict]:
    """A-36: the eight archetype-#2 IDs; the stress artifact's own assumption text rows
    are the data_ref of the ID they name, so no ID repeats as an additional row."""
    add("stock_only", _ids(rows, "bias."), "memo #1 §7.1")
    add("observation", [f for f in _ids(rows, "oracle.attested.")
                        if f.endswith(".assumption_applied")], "memo #2 §7")
    add("par_numeraire", ["assumption.par_numeraire"], "memo #1 §6.1.3")
    add("funding_reversal_rate", ["stress.input.F", "assumption.funding_reversal_rate"],
        "memo #2 §6 row 1")
    add("venue_loss_shock", ["assumption.venue_loss_shock"], "memo #2 §6 row 2")
    add("redemption_fraction", ["assumption.redemption_fraction"], "memo #2 §6 row 3")
    add("blocks_7d", ["assumption.blocks_7d"], "memo #2 §6 row 3 (E8)")
    add("freeze_reference", ["header.freeze_date", "assumption.freeze_reference"], "memo #1 §5.7")
    got = {a["id"] for a in out if a["required"]}
    if got != set(REQUIRED_SYNTHETIC):
        diff = sorted(set(REQUIRED_SYNTHETIC) ^ got)
        raise AssumptionsIncomplete(f"{token}: required IDs {diff}")
    return out


def _balance(token: str, rows: list[dict], add, out: list[dict]) -> list[dict]:
    """A-77: the nine archetype-#4 IDs; the stress artifact's own assumption rows are the
    data_ref of the ID they name."""
    add("stock_only", _ids(rows, "bias.") + ["assumption.stock_only"], "memo #1 §7.1")
    add("observation", ["oracle.observation", *_ids(rows, "oracle.pip."),
                        *_ids(rows, "oracle.debt_value.")], "memo #4 §7")
    add("par_numeraire", ["exit.par_literal"], "memo #1 §6.1.3")
    add("perimeter", ["coverage.sentence", "assumption.perimeter"], "memo #4 §2")
    add("buffer", ["ledger.buffer.caveat", "assumption.buffer"], "memo #4 §3")
    add("lp_grid", ["assumption.lp_grid"], "memo #1 §6.1.4")    # DET-36: the line prints once
    add("liquidation", ["assumption.liquidation"], "memo #4 §6 row 3")
    add("shock_grid_fixed", [f"cell.S3-d{d}.shock" for d in (20, 35, 50, 70)],
        "memo #4 §6 row 3; memo #1 §6.2.1")
    add("exit_run", ["assumption.exit_run"], "memo #4 §6 row 4")
    add("member2_target", ["exit.member2_target"], "memo #4 §5 (4)")
    add("freeze_reference", ["header.freeze_date", "exit.freeze_coverage"], "memo #1 §5.7")
    got = {a["id"] for a in out if a["required"]}
    if got != set(REQUIRED_BALANCE):
        raise AssumptionsIncomplete(f"{token}: required IDs "
                                    f"{sorted(set(REQUIRED_BALANCE) ^ got)}")
    return out


def _reserve(token: str, rows: list[dict], add, out: list[dict]) -> list[dict]:
    """A-69: the eight archetype-#3 IDs."""
    add("stock_only", _ids(rows, "bias."), "memo #1 §7.1")
    add("observation", [f for f in _ids(rows, "oracle.attested.")
                        if f.endswith(".assumption_applied")], "memo #3 §7")
    add("par_numeraire", ["assumption.par_numeraire"], "memo #1 §6.1.3")
    add("redemption_fraction", ["assumption.redemption_fraction"], "memo #3 §6 row 1")
    add("lp_grid", ["assumption.lp_grid"], "memo #1 §6.1.4")  # DET-36: the line prints once
    add("bank_loss", ["assumption.bank_loss"], "memo #3 §6 row 2")
    add("fund_haircut", ["assumption.fund_haircut"], "memo #3 §6 row 3")
    add("freeze_reference", ["header.freeze_date", "assumption.freeze_reference"],
        "memo #1 §5.7")
    got = {a["id"] for a in out if a["required"]}
    if got != set(REQUIRED_RESERVE):
        raise AssumptionsIncomplete(f"{token}: required IDs "
                                    f"{sorted(set(REQUIRED_RESERVE) ^ got)}")
    return out
