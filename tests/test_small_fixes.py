"""P-11.22: the depeg-leader line, the multisig's threshold on the page, BOLD's near-limit
label without a figure, and no division sign in the writer's input. Built from each token's
latest stored bundle, tree and stress; no network, no model."""

from __future__ import annotations

import json
import pathlib
import tomllib

import jinja2
import pytest

from factory.config import load
from factory.report import llm, render, table
from factory.report.paths import resolve
from factory.schema import serialise, serialise_stress, serialise_tree
from factory.tree import latest_bundle, latest_tree
from factory.validate.harness import near_bound_figures

REPO = pathlib.Path(__file__).resolve().parents[1]
W = tomllib.loads((REPO / "templates/wording.toml").read_text(encoding="utf-8"))
PYUSD = "0x6c3ea9036406852006290770bedfcaba0e23a0e8"


def _built(token: str, block: int | None = None) -> tuple[dict, dict]:
    """`(rows by field_id, DET-84's source documents)`."""
    from factory.schema import StressReport
    b, t = latest_bundle(REPO, token), latest_tree(REPO, token)
    s = StressReport.model_validate_json(
        (REPO / f"out/stress/{token}/{b.header.run_block}.json").read_text(encoding="utf-8"))
    cfg = load(REPO / "config", token)
    bundle_j = json.loads(serialise(b))
    bundle_j["header"] = {**bundle_j["header"], "bundle_hash": b.header.bundle_hash}
    tree_j, stress_j = json.loads(serialise_tree(t)), json.loads(serialise_stress(s))
    mirror_j = json.loads(json.dumps(cfg.sheet, default=str))
    gate = near_bound_figures(b)
    rows = table.build_rows(bundle_j, tree_j, stress_j, mirror_j, W,
                            {"DET-61": gate} if gate else None)
    sources = {"bundle": bundle_j, "tree": tree_j, "stress": stress_j, "mirror": mirror_j,
               "wording": W}
    return {r["field_id"]: r for r in rows}, sources


@pytest.fixture(scope="module")
def crvusd():
    return _built("crvUSD")


def test_the_leader_rows_appear_only_when_the_leader_is_not_the_frozen_target(crvusd):
    rows, sources = crvusd
    lead = [f for f in rows if f.startswith("exit.depth_leader")]
    assert sorted(lead) == ["exit.depth_leader_address", "exit.depth_leader_share",
                            "exit.depth_leader_symbol"]
    assert rows["exit.depth_leader_address"]["value"] == PYUSD
    assert rows["exit.depth_leader_symbol"]["value"] == "PYUSD"
    assert rows["exit.member2_target_symbol"]["value"] == "USDT"
    for f in lead[:2]:                                   # DET-84: each replays from its path
        assert str(resolve(sources, rows[f]["source_path"])) == str(rows[f]["value"])
    gho, _ = _built("GHO")                               # its leader is the target
    assert not [f for f in gho if f.startswith("exit.depth_leader")]


def _line(marker: str) -> str:
    src = (REPO / "templates/index.html.j2").read_text(encoding="utf-8")
    return next(x for x in src.splitlines() if marker in x)


def test_the_page_prints_the_leader_line_from_table_rows_alone():
    line = _line('data-line="depth-leader"') + "{% endif %}"
    shown = {"exit.depth_leader_symbol": "PYUSD", "exit.depth_leader_share": "54.8%",
             "exit.member2_target_symbol": "USDT", "header.freeze_date": "2026-09-04",
             "header.run_block": "26515813", "exit.member2_target": "0xdac1…1ec7"}
    out = jinja2.Template(line).render(rows=shown, v=lambda f: shown[f], w=W)
    assert "PYUSD leads the paired stablecoins in exit liquidity (54.8% of it)" in out
    assert "still shocks USDT" in out and "frozen on 2026-09-04" in out
    assert jinja2.Template(line).render(rows={}, v=lambda f: f, w=W) == ""
    assert not any(ch.isdigit() for ch in
                   W["depth_leader_line"].replace("{block}", "").replace("{share}", ""))


def test_a_multisig_row_prints_its_threshold_and_identity(crvusd):
    rows, _ = crvusd
    multisig = [a for a in render.admin_rows(rows) if a["holder_type"] == "multisig"]
    assert len(multisig) == 4
    said = render.power_sentences(rows, llm.token_wording(W, "crvUSD"))
    assert sum("a multisig (5 of 9 signers)" in s for s in said) == 4
    assert W["signer_identity"] == {
        "disclosed": "members publicly identified",
        "partial": "some members publicly identified",
        "undisclosed": "members not publicly identified"}
    p = multisig[0]["prefix"]
    cell = _line("<td>{{ w.holders[raw(f)]")
    start = cell.index("<td>{{ w.holders")
    cell = cell[start:cell.index("</td>", start) + 5]
    out = jinja2.Template(cell).render(
        w=W, rows=rows, p=p, f=p + ".holder_type", raw=lambda x: rows[x]["value"],
        v=lambda x: str(rows[x]["value"]))
    assert "a multisig: 5 of 9 signers, members publicly identified" in out


def test_bolds_near_limit_labels_carry_no_figure():
    rows, _ = _built("BOLD")
    near = [r for f, r in rows.items() if f.startswith("near_bound.")]
    assert near
    for r in near:
        assert not any(ch.isdigit() for ch in r["label"]), r["label"]


def test_the_writer_never_sees_a_division_sign(crvusd):
    rows, _ = crvusd
    slots = llm.prompts(REPO)["slots"]
    for name, spec in slots.items():
        assert "÷" not in spec["obligations"], name
    assert 'never write a division sign' in slots["structural_summary"]["obligations"]
    doc = {"token": "crvUSD", "rows": list(rows.values()), "assumptions": []}
    body = json.loads(llm.slot_input("structural_summary", slots["structural_summary"], doc,
                                     {}, [], llm.token_wording(W, "crvUSD")))
    labels = [r["label"] for r in body["rows"]]
    assert labels and not any("÷" in x for x in labels)
    assert any("divided by" in x for x in labels)


@pytest.mark.parametrize("token, given", [("crvUSD", False), ("GHO", False),
                                          ("LUSD", True), ("BOLD", True)])
def test_the_summary_writer_gets_the_backing_amount_only_where_it_backs_the_supply(token, given):
    rows, _ = _built(token)
    spec = llm.prompts(REPO)["slots"]["structural_summary"]
    doc = {"token": token, "rows": list(rows.values()), "assumptions": []}
    body = json.loads(llm.slot_input("structural_summary", spec, doc, {}, [],
                                     llm.token_wording(W, token)))
    got = {r["field_id"] for r in body["rows"]}
    assert ("tree.root.backing_value" in got) is given
    assert ("tree.root.backed_supply" in got) is (token != "GHO")
    assert "verif.bar.terminal" in got and "headline.m3.forced_sell_volume" in got

