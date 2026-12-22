"""P-14.06: RLUSD's report table and page wording - the profile's rows, gate 13's page
inputs, and the per-token wording overlay."""

import json
import pathlib
import tomllib

from factory.report.__main__ import serialise, serialise_stress, serialise_tree
from factory.report.reserve_table import build_rows
from factory.schema import StressReport
from factory.stress import load_inputs
from factory.validate.harness import RESERVE_RATIO_MIN

REPO = pathlib.Path(__file__).resolve().parents[1]


def _rows():
    inp = load_inputs(REPO, "RLUSD")
    b, t, cfg = inp["bundle"], inp["tree"], inp["cfg"]
    f = sorted((p for p in (REPO / "out/stress/RLUSD").glob("*.json") if p.stem.isdigit()),
               key=lambda p: int(p.stem))[-1]
    s = StressReport.model_validate_json(f.read_text(encoding="utf-8"))
    bj = json.loads(serialise(b))
    bj["header"] = {**bj["header"], "bundle_hash": b.header.bundle_hash}
    w = tomllib.loads((REPO / "templates/wording.toml").read_text(encoding="utf-8"))
    return {r["field_id"]: r for r in build_rows(
        bj, json.loads(serialise_tree(t)), json.loads(serialise_stress(s)),
        json.loads(json.dumps(cfg.sheet, default=str)), w,
        {"DET-61": {"reserve_ratio_bound": str(RESERVE_RATIO_MIN)}})}


def test_rlusd_rows_carry_the_bound_the_networks_and_both_break_evens():
    rows = _rows()
    for fid in ("asof.units", "asof.share_of_units", "asof.excess_tokens", "exam.units_total",
                "exam.frozen_units", "exam.adj_timing", "exam.network.0",
                "stress.input.break_even_cash", "stress.input.surplus_computed",
                "admin.blocked.frozen", "oracle.feed.RLUSD.answer"):
        assert fid in rows, fid
    assert not [f for f in rows if f in ("asof.gap_tokens", "exam.tokens_ethereum",
                                          "disclosure.old_minting_has_role")]
    assert any(f.endswith(".A3.threshold") for f in rows)          # the weighted MultiSign


def test_the_wording_overlay_names_rlusds_rows_and_leaves_rubric_literals_shared():
    w = tomllib.loads((REPO / "templates/wording.toml").read_text(encoding="utf-8"))
    over = w["reserve_RLUSD"]
    assert "observation_literal" not in over                                   # DET-54 shared
    from factory import reserve_profile as rp
    from factory.validate.harness import A69_SENTENCES
    want = [rp.profile("RLUSD")["scope_fund_line"] if x == A69_SENTENCES[1] else x
            for x in A69_SENTENCES]
    assert over["scope_lines"] == want                                         # A-81 (DET-56)
    assert "{share}" in over["asof_line"] and "{excess}" in over["asof_line"]
    assert (REPO / "templates/index_reserve_rlusd.html.j2").exists()
