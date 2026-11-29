"""P-12.05: the archetype-#3 tree fold and the ten stress cells, on the first promoted
artifacts, and A-68's instances."""

import json
import pathlib
from decimal import Decimal

from factory.config import load
from factory.reserve_cells import balance_sheet, redemption_cells
from factory.schema import Bundle, StressReport, VerifiabilityTree, serialise_tree
from factory.tree import fold
from factory.validate.harness import det_44, run_tree_checks

REPO = pathlib.Path(__file__).resolve().parents[1]
BLOCK = 26519713


def _load(kind, model):
    return model.model_validate_json(
        (REPO / f"out/{kind}/USDtb/{BLOCK}.json").read_text(encoding="utf-8"))


def test_the_promoted_tree_replays_and_every_tree_check_passes():
    b, cfg = _load("bundles", Bundle), load(REPO / "config", "USDtb")
    t = fold(b, cfg, {}, {})
    assert t.shares.recurses + t.shares.recurses_truncated == pytest_approx_one()
    assert [n.label for n in t.nodes] == ["recurses_truncated", "recurses"]
    assert all(r.result == "pass" for r in run_tree_checks(b, t))
    stored = _load("trees", VerifiabilityTree)
    # the stored tree was folded before A-70: only the banner's tail differs
    assert stored.banner != t.banner and stored.banner.endswith("on-chain keys shown below.")
    assert t.banner.endswith("Backing held by the issuer outside Ethereum; no reserve asset is "
                             "readable on Ethereum; on-chain keys shown below.")
    assert serialise_tree(t) == serialise_tree(stored.model_copy(
        update={"checks": [], "tree_hash": "", "banner": t.banner}))


def pytest_approx_one():
    import pytest
    return pytest.approx(Decimal(1), abs=Decimal("1e-20"))


def test_rows_2_and_3_and_the_break_even_come_from_the_examination():
    x = json.loads((REPO / f"out/stress/USDtb/{BLOCK}.json").read_text())["reserve"]
    sheet = balance_sheet(x["inputs"]["examination"])
    got = {c["id"]: round(Decimal(c["post_loss_ratio"]), 5) for c in sheet["cells"]}
    assert got == {"S2-bank": Decimal("0.99155"), "S3-h050": Decimal("0.99675"),
                   "S3-h100": Decimal("0.99179"), "S3-h300": Decimal("0.97197")}
    assert round(Decimal(sheet["break_even_haircut"]), 5) == Decimal("0.00172")
    assert round(Decimal(sheet["ratio"]), 5) == Decimal("1.00170")


def test_row_1_has_six_cells_and_no_ratio_where_no_depth_remains():
    cells = redemption_cells(Decimal(1000), lambda lp: Decimal(100) if lp == 0 else Decimal(0))
    assert [c["id"] for c in cells] == ["S1-x25-f0", "S1-x25-f30", "S1-x25-f60",
                                        "S1-x50-f0", "S1-x50-f30", "S1-x50-f60"]
    assert Decimal(cells[0]["depeg_pressure_ratio"]) == Decimal("2.5")
    assert cells[1]["depeg_pressure_ratio"] is None


def test_the_promoted_stress_carries_ten_cells_and_det_44_holds_the_set():
    r = _load("stress", StressReport)
    assert len(r.reserve["cells"]) == 10 and not r.cells
    assert r.reserve["headlines"] == {"row1": "S1-x25-f0", "row2": "S2-bank",
                                      "row3": "S3-h100"}
    assert "10 cells" in det_44(None, None, r)
    assert all(c.result == "pass" for c in r.checks)


def test_a15_a_row_1_ratio_is_null_exactly_at_zero_depth():
    import pytest

    from factory.validate.harness import Level3
    r = _load("stress", StressReport)
    cells = [dict(c) for c in r.reserve["cells"]]
    cells[0]["depeg_pressure_ratio"] = None                    # depth is not zero here
    bad = r.model_copy(update={"reserve": {**r.reserve, "cells": cells}})
    with pytest.raises(Level3, match="zero-depth"):
        det_44(None, None, bad)
