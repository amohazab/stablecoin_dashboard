"""P-11.11: BOLD's branch liquidation, the deployed split (`_getOffsetAndRedistributionVals`)."""
from decimal import Decimal

from factory.bold_cells import ONE_E18, icr, liquidate_branch
from factory.lusd_cells import Trove

E = ONE_E18
MCR, PEN_SP, PEN_R = 11 * E // 10, 5 * E // 100, 10 * E // 100
PRICE = 1000 * E


def t(name, debt, coll):
    return Trove(owner=name, debt=debt * E, coll=coll)


def test_zero_debt_zombie_is_never_liquidated_and_keeps_its_collateral():
    zombie = Trove(owner="z", debt=0, coll=3 * E)
    healthy = t("h", 1000, 2 * E)
    r = liquidate_branch([zombie, healthy], PRICE, MCR, 10_000 * E, PEN_SP, PEN_R)
    assert icr(zombie, PRICE) == Decimal("Infinity")
    assert r["eligible"] == 0 and r["post_coll"] == 5 * E


def test_partial_offset_leaves_one_bold_and_redistributes_the_rest():
    weak = t("w", 1000, E)                      # ICR 1.0 at 1000
    healthy = t("h", 1000, 3 * E)
    r = liquidate_branch([weak, healthy], PRICE, MCR, 401 * E, PEN_SP, PEN_R)
    assert r["offset_debt"] == 400 * E          # 1 BOLD stays in the pool
    assert r["redistributed_debt"] == 600 * E
    assert r["post_debt"] == 1600 * E and r["bad_debt"] == 0


def test_underwater_redistributed_part_counts_as_bad_debt():
    sunk = t("s", 1000, E // 2)                 # ICR 0.5
    healthy = t("h", 100, E)
    r = liquidate_branch([sunk, healthy], PRICE, MCR, 0, PEN_SP, PEN_R)
    assert r["redistributed_debt"] == 1000 * E
    assert r["bad_debt"] == 500 * E


def test_last_trove_cannot_close_and_its_shortfall_counts():
    a, b = t("a", 1000, E // 2), t("b", 1000, 9 * E // 10)
    r = liquidate_branch([a, b], PRICE, MCR, 0, PEN_SP, PEN_R)
    # a is redistributed onto b (b has the higher ICR and stays); both shortfalls count
    assert r["eligible"] == 1 and r["post_debt"] == 2000 * E
    assert r["bad_debt"] == 500 * E + 100 * E
