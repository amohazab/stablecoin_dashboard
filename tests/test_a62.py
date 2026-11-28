"""A-62 (P-11.14, Amin's ruling): archetype #1 declares two prose slots. A slot it no longer
declares is never printed, never listed as missing and never fires T-28 - even when a replayed
record still holds its text."""

from __future__ import annotations

import json
import shutil
import tomllib

from factory.report import llm
from factory.report.__main__ import ReplayClient, build
from tests.test_b13 import REPO, run

DECLARED = ["flag_explanations", "structural_summary"]
DROPPED = ("verifiability_narrative", "member1_opening", "member2_opening",
           "counterfactual_explanations", "admin_surface_narrative")


def test_the_manifest_declares_two_slots_for_archetype_1():
    mf = tomllib.loads((REPO / "templates/manifest.toml").read_text(encoding="utf-8"))
    assert llm.declared_slots(mf, "cdp") == DECLARED


def test_a_replayed_record_prints_only_the_declared_slots(tmp_path):
    # a seven-slot record (the recorded fixtures), replayed under today's manifest
    root, _fake, _r, rec = run(tmp_path, "k8_positive_control", extra_fired=(("T-22", 1),))
    replay = json.loads(json.dumps(rec.model_dump(mode="json")))
    replay["llm"] = {"version": "0.34.4", "digest": "sha256:x"}
    assert {g["slot"] for g in replay["generation"] if g.get("text")} >= set(DROPPED) - {
        "counterfactual_explanations"}
    shutil.copyfile(REPO / "templates/manifest.toml", root / "templates/manifest.toml")
    r = build(root, "LUSD", client=ReplayClient(replay), replay=replay,
              extra_fired=(("T-22", 1),))
    rec2 = r["record"]
    assert rec2.outcome == "published" and rec2.slots_missing == []
    assert "T-28" not in [t["trigger"] for t in rec2.triggers]
    page = (root / "out/site/LUSD/index.html").read_text(encoding="utf-8")
    assert page.count('class="prose-slot"') == len(DECLARED)
    for slot in DROPPED:
        assert f'data-slot="{slot}"' not in page
    assert "[slot:" not in page and "No written summary" not in page
    # the record keeps what it was given; nothing is deleted from the replayed record
    assert {g["slot"] for g in replay["generation"] if g.get("text")} >= {"member1_opening"}
