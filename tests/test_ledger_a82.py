"""A-82 (gate 15 B; P-15.03): USDS's ledger classes by name, the wind-down notice (T-40),
and the near-bound instance whose ceiling reads zero (T-07, no ratio). No network."""

from __future__ import annotations

import types

import pytest

from factory import ledger
from factory.validate import harness

RAD = 10 ** 45


def ilk(name, debt, cls=1):
    return types.SimpleNamespace(ilk=name, debt=debt, registry_class=cls)


def bs(ilks, ceilings=None, wound=None, reads=None):
    return types.SimpleNamespace(ilks=ilks, ceilings=ceilings, wound_down=wound, reads=reads or {})


def bundle(sheet, block=2):
    return types.SimpleNamespace(balance_sheet=sheet, header=types.SimpleNamespace(run_block=block))


BASE = ({"ilk": "LINE-ONLY", "block": 1, "ceiling_rad": str(10 * RAD)},
        {"ilk": "WBTC-B", "block": 1, "ceiling_rad": "0"})


def test_a_zero_ceiling_ilk_reaching_zero_debt_is_wound_down_not_removed():
    prior = [ilk("ETH-A", 5 * RAD), ilk("WBTC-B", RAD), ilk("LINE-ONLY", 0)]
    pc = ledger.prior_ceilings(bs(prior), 1, BASE)
    now = [ilk("ETH-A", 5 * RAD), ilk("WBTC-B", 0), ilk("LINE-ONLY", 0)]
    got = ledger.compare(prior, pc, now, {"ETH-A": 0, "WBTC-B": 0, "LINE-ONLY": 10 * RAD})
    assert got == {"removed": [], "wound_down": ["WBTC-B"], "added": []}
    # a ceiling that was live at the prior run makes the same absence a removal
    got = ledger.compare(prior, {**pc, "WBTC-B": RAD}, now, {"LINE-ONLY": 10 * RAD})
    assert got["removed"] == ["WBTC-B"] and got["wound_down"] == []
    # the line-only ilk counts at the prior run, so losing its line is a removal too
    got = ledger.compare(prior, pc, now, {"WBTC-B": 0})
    assert got["removed"] == ["LINE-ONLY"]


def test_det63_fires_t40_then_t12_and_stops_without_prior_ceilings():
    prior = bundle(bs([ilk("ETH-A", RAD), ilk("WBTC-B", RAD)]), block=1)
    now = bundle(bs([ilk("ETH-A", RAD), ilk("WBTC-B", 0)], {"ETH-A": 0, "WBTC-B": 0}, ["WBTC-B"]))
    ctx = {"prior_bundle": prior, "ledger_baseline": BASE}
    assert harness.det63_ledger(now, ctx) == ("T-40", 1)
    gone = bundle(bs([ilk("ETH-A", 0), ilk("WBTC-B", 0)], {"ETH-A": 0, "WBTC-B": 0}, ["WBTC-B"]))
    assert harness.det63_ledger(gone, ctx) == ("T-12", 2)
    with pytest.raises(harness.Level3, match="no ceilings for the prior run"):
        harness.det63_ledger(now, {"prior_bundle": prior, "ledger_baseline": ()})
    with pytest.raises(harness.Level3, match="wound_down"):
        harness.det63_ledger(bundle(bs(now.balance_sheet.ilks, {"ETH-A": 0}, [])), ctx)


def read(v):
    return types.SimpleNamespace(value=v)


def test_a_zero_ceiling_with_debt_is_over_the_bound_with_no_ratio():
    reads = {"FR-U08": read({"LSE": {"line": 0}}), "FR-U05": read({"khump": 0, "buffer": 0}),
             "FR-U10": read({"line_rad": 0, "ilk": "LSE"})}
    b = types.SimpleNamespace(balance_sheet=bs([ilk("LSE", 7 * RAD, cls=7)], reads=reads))
    assert harness.balance_sheet_near_bound(b) == {}
    assert harness.balance_sheet_zero_ceilings(b) == {"stusds_line": 7 * RAD}
    assert harness.balance_sheet_det61_gate(b) == {"zero_stusds_line": str(7 * RAD)}
    ctx = {"sheet": {"near_bound_threshold": 0.80}}
    b.reserve = b.synthetic = None
    assert harness.det_61(b, ctx) == ("T-07", 1)
    # bound and debt both zero: not computed, no notice
    b.balance_sheet.ilks = [ilk("LSE", 0, cls=7)]
    assert harness.balance_sheet_zero_ceilings(b) == {} and harness.det_61(b, ctx) is None


def test_a_baseline_zero_ceiling_ilk_reaching_zero_debt_gives_t40():
    base = BASE + ({"ilk": "WSTETH-B", "block": 1, "ceiling_rad": "0"},)
    prior = bundle(bs([ilk("ETH-A", RAD), ilk("WSTETH-B", 2 * RAD)]), block=1)
    now = bundle(bs([ilk("ETH-A", RAD), ilk("WSTETH-B", 0)], {"ETH-A": 0, "WSTETH-B": 0},
                    ["WSTETH-B"]))
    ctx = {"prior_bundle": prior, "ledger_baseline": base}
    assert harness.det63_ledger(now, ctx) == ("T-40", 1)
    # without its row the same absence is a removal (no prior ceiling to show it was zero)
    now.balance_sheet.wound_down = []
    ctx = {"prior_bundle": prior, "ledger_baseline": BASE}
    assert harness.det63_ledger(now, ctx) == ("T-12", 2)


def test_a_wind_down_with_a_new_name_fires_t06_and_the_bundle_keeps_wound_down():
    prior = bundle(bs([ilk("ETH-A", RAD), ilk("WBTC-B", RAD)]), block=1)
    now = bundle(bs([ilk("ETH-A", RAD), ilk("WBTC-B", 0), ilk("NEW-A", RAD)],
                    {"ETH-A": 0, "WBTC-B": 0, "NEW-A": RAD}, ["WBTC-B"]))
    ctx = {"prior_bundle": prior, "ledger_baseline": BASE}
    assert harness.det63_ledger(now, ctx) == ("T-06", 1)
    assert now.balance_sheet.wound_down == ["WBTC-B"]
