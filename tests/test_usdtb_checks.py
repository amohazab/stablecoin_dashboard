"""A-66 (gate 10): archetype #3's three S1 rows - keyed identities, the as-of supply
check and the control comparands."""

import datetime as dt
import pathlib
from types import SimpleNamespace as NS

import pytest

from factory.logbook import load_prior
from factory.validate import harness
from factory.validate.harness import Level3, det_91, det_92, det_93

ASOF = int(dt.datetime(2026, 9, 30, 23, 59, 59, tzinfo=dt.UTC).timestamp())
SHEET = {
    "examination": {"as_of": "2026-09-30T23:59:59Z", "signed": "2026-10-26",
                    "tokens_ethereum": "496571142", "tokens_solana": "40916626",
                    "tokens_total": "537487768", "line_cash": "5705161",
                    "line_buidl": "532696711", "reserves_total": "538401872",
                    "surplus": "914104"},
    "comparands": {"implementation": "0xaa", "default_admin": "0x01", "minter_burner": "0x02",
                   "blocklister": "0x03", "pauser": "0x04"},
}


def bundle(supply="496571141850000000000000000", impl="0xaa", minter=("0x02",),
           lines=None, block_ts=ASOF - 5, next_ts=ASOF + 7):
    return NS(header=NS(token="USDtb"), reserve=NS(               # A-80: checks read the profile
        lines=lines or {"cash": 5705161, "buidl": 532696711}, implementation=impl,
        role_holders={"default_admin": ["0x01"], "minter_burner": list(minter),
                      "blocklister": ["0x03"], "pauser": ["0x04"]},
        as_of=NS(as_of_second=ASOF, block=26093737, block_timestamp=block_ts,
                 next_block_timestamp=next_ts, total_supply=int(supply))))


def test_identities_hold_and_a_broken_one_is_level_3_t33():
    det_91(bundle(), {"sheet": SHEET})
    bad = {**SHEET, "examination": {**SHEET["examination"], "surplus": "914105"}}
    with pytest.raises(Level3, match="surplus") as exc:
        det_91(bundle(), {"sheet": bad})
    assert exc.value.fired == [("T-33", 3)]
    with pytest.raises(Level3, match="bundle lines"):
        det_91(bundle(lines={"cash": 1, "buidl": 532696711}), {"sheet": SHEET})


def test_as_of_gap_over_one_token_is_t32_and_an_unproven_block_is_level_3():
    ctx = {"sheet": SHEET}
    assert det_92(bundle(), ctx) is None                       # 0.15 token
    assert det_92(bundle(supply="496571140000000000000000000"), ctx) == ("T-32", 1)
    with pytest.raises(Level3, match="not proven"):
        det_92(bundle(next_ts=ASOF), ctx)
    with pytest.raises(Level3, match="not proven"):
        det_92(bundle(block_ts=ASOF + 1), ctx)


def test_control_changes_fire_t34_over_t35():
    ctx = {"sheet": SHEET}
    assert det_93(bundle(), ctx) is None
    assert det_93(bundle(minter=("0x09",)), ctx) == ("T-35", 1)
    assert det_93(bundle(minter=("0x02", "0x09")), ctx) == ("T-35", 1)
    assert det_93(bundle(impl="0xbb", minter=("0x09",)), ctx) == ("T-34", 2)


def test_a_new_sheet_line_whose_sums_hold_is_not_an_identity_failure():
    x = {**SHEET["examination"], "line_cash": "5000000", "line_tbills": "705161"}
    det_91(bundle(lines={"cash": 5000000, "buidl": 532696711, "tbills": 705161}),
           {"sheet": {**SHEET, "examination": x}})


@pytest.mark.parametrize("check", [det_91, det_92, det_93])
def test_a_bundle_without_the_reserve_block_is_level_3(check):
    with pytest.raises(Level3, match="no reserve block"):
        check(NS(reserve=None), {"sheet": SHEET})


def test_the_stored_bundle_serves_the_delta_checks_as_a_prior():
    """P-12.08: a second run reads the first through `load_prior`, which must carry what
    DET-63 and DET-65 compare."""
    repo = pathlib.Path(__file__).resolve().parents[1]
    prior = load_prior(repo / "out/bundles", "USDtb", 10 ** 9)
    assert prior.reserve.chains and prior.reserve.lines
    now = NS(header=NS(first_run=False, token="USDtb"),
             reserve=NS(chains=list(prior.reserve.chains), lines=dict(prior.reserve.lines)))
    ctx = {"prior_bundle": prior}
    assert harness.det_63(now, ctx) is None and harness.det_65(now, ctx) is None
