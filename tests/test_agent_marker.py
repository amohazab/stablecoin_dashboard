"""Step 11 (R3; rubric A-58): the `[AGENT-SUPPLIED <date>: value; URL; as-of; sha256]` marker.
No network."""

from __future__ import annotations

import pathlib
import tomllib

import pytest

from factory import disclosure, mirror
from factory.report import render
from factory.tags import AGENT_TAG, agent_tag_problems

REPO = pathlib.Path(__file__).resolve().parents[1]
SHA = "e5ad2915ed6979962088bee2f7f18b300b82c4b78371b5bb118c8935644c188d"
TAG = (f"[AGENT-SUPPLIED 2026-11-28: boldToken = 0x6440f144; https://example.org/a.json; "
       f"as-of 2025-05-19; sha256 {SHA}]")
NOT_STATED = TAG.replace("as-of 2025-05-19", "as-of NOT-STATED")


def test_a_complete_tag_parses_and_an_incomplete_one_is_named():
    m = AGENT_TAG.search(f"x {TAG} y")
    assert (m["date"], m["value"], m["asof"], m["sha"]) == (
        "2026-11-28", "boldToken = 0x6440f144", "2025-05-19", SHA)
    assert agent_tag_problems(f"a {TAG} b {NOT_STATED}") == []          # NOT-STATED is a form
    for bad in (TAG.replace("; https://example.org/a.json", ""),        # no URL
                TAG.replace("as-of 2025-05-19; ", ""),                  # no as-of
                TAG.replace(SHA, SHA[:-1]),                              # short sha256
                "[AGENT-SUPPLIED 2026-11-28: only a value]"):
        assert len(agent_tag_problems(bad)) == 1, bad


def test_the_marker_is_a_det79_literal_in_the_harness_and_the_manifest():
    from factory.validate import harness
    mf = tomllib.loads((REPO / "templates/manifest.toml").read_text(encoding="utf-8"))
    assert "[AGENT-SUPPLIED" in harness.RUBRIC_LEAKS
    assert "[AGENT-SUPPLIED" in mf["substitution_list"]["literals"]


def test_the_dated_tag_reader_and_the_page_render_take_the_agent_form():
    assert disclosure._tag_date("AGENT-SUPPLIED 2026-11-28 foo") == "2026-11-28"
    assert disclosure._tag_date("ANALYST-SUPPLIED 2026-09-13 foo") == "2026-09-13"
    with pytest.raises(disclosure.DisclosureStop):
        disclosure._tag_date("VERIFIED 2026-09-13")
    w = tomllib.loads((REPO / "templates/wording.toml").read_text(encoding="utf-8"))
    out = render.provenance_form(f"Audit: {TAG}.", w)
    assert out == ("Audit: boldToken = 0x6440f144 (agent-supplied 2026-11-28; "
                   "https://example.org/a.json; as of 2025-05-19).")
    assert "[AGENT" not in out
    assert render.provenance_form("v [ANALYST-SUPPLIED 2026-09-13: n]", w) == \
        "v n (analyst-supplied 2026-09-13)"


def test_the_sheet_mirror_strips_the_agent_tag_and_records_its_source(tmp_path):
    sheet = tmp_path / "s.md"
    sheet.write_text(
        "## T\n| WBTC | row | 0xabc | `disclosure_cadence` = monthly; `last_disclosure_date` = "
        f"2026-08-31 {TAG} |\n", encoding="utf-8")
    rows = mirror.parse_disclosures(sheet, "T")
    assert rows[0]["source"].startswith("AGENT-SUPPLIED 2026-11-28: boldToken")
    assert mirror._TAG.sub("", f"x {TAG}") == "x"


def test_the_class_d_readers_take_the_agent_form(tmp_path):
    sheet = tmp_path / "s.md"
    bounty = TAG.replace("boldToken = 0x6440f144", "bounty")
    note = NOT_STATED.replace("boldToken = 0x6440f144", "Sky reserves, note only")
    sheet.write_text(
        "## T\n"
        f"- `bug_bounty` = {{platform: Cantina}} {bounty}\n"
        f"| aDAI / aUSDS → DAI | row | {note} |\n", encoding="utf-8")
    assert mirror.parse_audit_tag_dates(sheet, "T") == {"bug_bounty": "2026-11-28"}
    notes = mirror.parse_node_notes(sheet, "T")
    assert notes[0]["date"] == "2026-11-28" and notes[0]["note"] == "Sky reserves, note only"
    assert notes[0]["applies_to"] == ["DAI", "USDS"]
