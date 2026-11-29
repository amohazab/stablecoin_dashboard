"""P-12.06: the archetype-#3 report stage on the held artifacts - the table replays its
sources, the assumptions block, the two declared slots and DET-18's T-29 limb (A-69)."""

import json
import pathlib
import tomllib
from types import SimpleNamespace as NS

from factory.report import assumptions, llm
from factory.report.paths import resolve
from factory.validate.harness import det_18

REPO = pathlib.Path(__file__).resolve().parents[1]
HELD = REPO / "out/report/USDtb/26519713"


def _doc():
    return json.loads((HELD / "table.json").read_text(encoding="utf-8"))


def test_every_row_has_an_owner_and_the_headline_figures_are_the_sheets():
    rows = {r["field_id"]: r for r in _doc()["rows"]}
    assert all(r["owner_entry"] for r in rows.values())
    assert rows["exam.reserves_total"]["value"] == "538401872"
    assert round(float(rows["exam.reserve_ratio"]["value"]), 5) == 1.0017
    assert rows["cell.S1-x25-f60.depeg_pressure_ratio"]["unit"] == "null"
    sheet = tomllib.loads((REPO / "config/usdtb_sheet.toml").read_text(encoding="utf-8"))
    assert resolve({"mirror": sheet}, "mirror/examination/surplus") == "914104"


def test_the_assumptions_block_carries_a69s_eight_ids():
    got = [a["id"] for a in assumptions.build("USDtb", _doc()["rows"]) if a["required"]]
    assert sorted(got) == sorted(assumptions.REQUIRED_RESERVE)


def test_archetype_3_declares_two_prose_slots_with_its_own_prompt_file():
    mf = tomllib.loads((REPO / "templates/manifest.toml").read_text(encoding="utf-8"))
    assert llm.declared_slots(mf, "reserve") == ["structural_summary", "flag_explanations"]
    assert sorted(llm.prompts(REPO, "reserve")["slots"]) == ["flag_explanations",
                                                             "structural_summary"]


def test_det_18_fires_t29_from_the_reserve_trees_rows(monkeypatch):
    import factory.validate.harness as h
    monkeypatch.setattr(h, "_det_18_pair", lambda *a: "D = 1 node(s)")
    row = {"category": "Cash (demand deposits)", "overdue": True}
    tree = NS(synthetic=None, reserve={"t29": [row]})
    assert det_18(NS(), tree, None, {}).startswith("T-29 (L1): disclosure overdue on Cash")
    row["overdue"] = False
    assert det_18(NS(), tree, None, {}) == "D = 1 node(s)"


def test_a_level_1_resolution_on_unchanged_data_names_what_did_change():
    from factory import eventlog
    from factory.report.__main__ import level1_cause
    line = eventlog.QuarantineEvent(date="2026-11-29", token="USDtb", trigger="T-28", level=1,
                                    resolution_type="data_correction",
                                    resolution_date="2026-11-29")
    fire = {7: {"date": "2026-11-29", "bundle_hash": "b", "template_hash": "t1"}}
    same_data = {"bundle_hash": "b", "template_hash": "t2"}
    assert level1_cause([line], fire, same_data)[0].resolution_type == "template_change"
    moved = {"bundle_hash": "c", "template_hash": "t2"}
    assert level1_cause([line], fire, moved)[0].resolution_type == "data_correction"
    nothing = {"bundle_hash": "b", "template_hash": "t1"}
    assert level1_cause([line], fire, nothing)[0].resolution_type == "data_correction"


def test_a_replayed_record_keeps_the_model_that_wrote_its_text():
    """P-12.08: `--from-record` must not name the local default for text a hosted model wrote."""
    from factory.report import llm
    from factory.report.__main__ import ReplayClient
    head = {"backend": "hosted", "version": "v", "model": "m-hosted", "digest": "d"}
    assert llm.llm_header(ReplayClient({"llm": head})) == head

