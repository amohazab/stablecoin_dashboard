"""A-80 (gate 13, P-14.02): RLUSD's instances of archetype #3's S1 rows - one keyed identity
with the printed adjustment line, the as-of bound, and the six-role comparand sets."""

import datetime as dt
from types import SimpleNamespace as NS

import pytest

from factory.reserve_profile import ProfileError
from factory.validate.harness import Level3, det_61, det_91, det_92, det_93

ASOF = int(dt.datetime(2026, 10, 30, 21, 0, 0, tzinfo=dt.UTC).timestamp())
EXAM = {"as_of": "2026-10-30T21:00:00Z", "as_of_earlier": "2026-10-13T21:00:00Z",
        "signed": "2026-11-23", "units_total": "2431297558", "frozen_units": "40845373",
        "line_tbills": "1791207637", "line_mmf": "379268055", "line_cash": "393335074",
        "adj_timing": "0", "reserves_total": "2563810766"}
ROLES = {"default_admin": ["0x01"], "upgrader": ["0x02"], "minter": ["0x03", "0x04"],
         "burner": ["0x05", "0x04"], "pauser": ["0x06"], "clawbacker": ["0x06"]}
SHEET = {"examination": EXAM,
         "comparands": {"implementation": "0xaa", **{k: sorted(v) for k, v in ROLES.items()}}}
LINES = {"tbills": 1791207637, "mmf": 379268055, "cash": 393335074}


def bundle(supply=1690238333 * 10**18, impl="0xaa", roles=None, lines=None, token="RLUSD"):
    return NS(header=NS(token=token), reserve=NS(
        lines=lines or dict(LINES), implementation=impl, role_holders=roles or dict(ROLES),
        as_of=NS(as_of_second=ASOF, block=26308122, block_timestamp=ASOF - 3,
                 next_block_timestamp=ASOF + 9, total_supply=int(supply))))


def test_one_identity_counts_the_adjustment_line_and_keys_no_chain_or_surplus():
    det_91(bundle(), {"sheet": SHEET})                   # no tokens_* and no surplus key
    timed = {**EXAM, "adj_timing": "-19000000", "reserves_total": str(2563810766 - 19000000)}
    det_91(bundle(), {"sheet": {**SHEET, "examination": timed}})
    with pytest.raises(Level3, match="asset lines") as exc:
        det_91(bundle(), {"sheet": {**SHEET, "examination": {**EXAM, "adj_timing": "-1"}}})
    assert exc.value.fired == [("T-33", 3)]
    with pytest.raises(Level3, match="bundle lines"):
        det_91(bundle(lines={**LINES, "timing": 0}), {"sheet": SHEET})   # adj_ is no node


def test_the_as_of_check_is_a_bound_on_the_examined_units():
    assert det_92(bundle(), {"sheet": SHEET}) is None
    assert det_92(bundle(supply=2431297558 * 10**18), {"sheet": SHEET}) is None   # equal
    assert det_92(bundle(supply=2431297559 * 10**18), {"sheet": SHEET}) == ("T-32", 1)


def test_six_role_sets_compare_as_sets_and_a_new_burner_is_t35():
    assert det_93(bundle(), {"sheet": SHEET}) is None
    moved = {**ROLES, "burner": ["0x05", "0x04", "0x07"]}
    assert det_93(bundle(roles=moved), {"sheet": SHEET}) == ("T-35", 1)
    assert det_93(bundle(impl="0xbb"), {"sheet": SHEET}) == ("T-34", 2)


def test_near_bound_uses_outstanding_units():
    assert det_61(bundle(), {"sheet": SHEET}) is None            # 105.45%
    low = {**EXAM, "reserves_total": "2431297558"}               # 100.00% < 100.10%
    assert det_61(bundle(), {"sheet": {**SHEET, "examination": low}}) == ("T-07", 1)


def test_a_reserve_token_with_no_profile_stops():
    with pytest.raises(ProfileError):
        det_91(bundle(token="XUSD"), {"sheet": SHEET})


def test_rlusd_rows_2_and_3_read_the_profile_and_print_both_break_evens():
    from decimal import Decimal

    from factory.reserve_cells import balance_sheet
    out = balance_sheet(EXAM, "RLUSD")
    cell = {c["id"]: c for c in out["cells"]}
    res, units = Decimal(2563810766), Decimal(2431297558)
    cash, bills_funds = Decimal(393335074), Decimal(1791207637 + 379268055)
    assert Decimal(cell["S2-bank"]["loss"]) == cash                     # the whole cash line
    assert Decimal(cell["S3-h100"]["loss"]) == Decimal("0.01") * bills_funds
    assert Decimal(out["break_even_haircut"]) == (res - units) / bills_funds
    assert Decimal(out["break_even_cash"]) == (res - units) / cash      # gate 13, question 4
    assert len(out["cells"]) == 4                                        # no new cell
