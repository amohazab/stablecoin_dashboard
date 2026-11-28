"""Step 11 round C-2 (A-57): T-29 "disclosure overdue" extended to archetype #1 from the
bundle's `recurses` nodes. No network."""

from __future__ import annotations

import pathlib
import types

from factory.schema import Bundle
from factory.validate import harness

REPO = pathlib.Path(__file__).resolve().parents[1]


def latest(token: str) -> Bundle:
    files = sorted((REPO / "out/bundles" / token).glob("*.json"),
                   key=lambda p: int(p.stem) if p.stem.isdigit() else 0)
    return Bundle.model_validate_json(files[-1].read_text(encoding="utf-8"))


def gho_recorded() -> Bundle:
    """The GHO block C-2 was written against, before P-11.08 refreshed the USDC date (a later
    run is not overdue, as it should not be)."""
    return Bundle.model_validate_json(
        (REPO / "out/bundles/GHO/26285165.json").read_text(encoding="utf-8"))


def test_gho_fires_on_its_two_monthly_usdc_nodes_and_the_others_do_not():
    assert sorted(harness.t29_overdue_cdp(gho_recorded())) == ["USDC", "waEthUSDC"]
    assert harness.t29_overdue_cdp(latest("crvUSD")) == []      # continuous PoR feeds
    assert harness.t29_overdue_cdp(latest("LUSD")) == []        # no recurses node


def test_a_quarterly_node_at_119_days_is_not_overdue_and_det18_names_the_trigger(monkeypatch):
    b = gho_recorded()
    usdt = next(n for n in b.nodes if n.symbol == "USDT")
    assert "quarterly" in usdt.disclosure_cadence and usdt.symbol not in harness.t29_overdue_cdp(b)
    monkeypatch.setattr(harness, "_det_18_pair", lambda *a: "pair ok")
    scope = harness.det_18(b, types.SimpleNamespace(synthetic=None), None, {})
    assert scope == "T-29 (L1): disclosure overdue on USDC, waEthUSDC; pair ok"
    assert harness.det_18(latest("LUSD"), types.SimpleNamespace(synthetic=None), None, {}) == \
        "pair ok"
