"""A-63 (P-11.15): a run halted before its report stage logs its trigger, and the site shows
DET-59 on the token's kept page until the entry is resolved."""

from __future__ import annotations

import datetime as dt
import json
import pathlib
import shutil
import types

import pytest

from factory import chain, eventlog, halt, site
from factory.report.__main__ import HALT_KEY_FLOOR, run_hashes
from factory.rubric import read_trigger_table
from factory.run import AssemblyStop
from factory.validate import harness

REPO = pathlib.Path(__file__).resolve().parents[1]
AS_OF = dt.date(2026, 11, 29)
INFO = {"stage": "run", "reason": "AssemblyStop: DET-68 A4: admin holder has no row",
        "triggers": []}


def tmp_repo(tmp_path: pathlib.Path) -> pathlib.Path:
    for sub in ("out/site", "out/evaluation", "out/logs", "out/behavioral", "out/bundles",
                "docs/context", "templates", "config"):
        shutil.copytree(REPO / sub, tmp_path / sub)
    for code in ("src/factory/report/render.py", "src/factory/report/svg.py",
                 "src/factory/report/llm.py"):
        (tmp_path / code).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / code, tmp_path / code)
    return tmp_path


def index(root: pathlib.Path, token: str = "crvUSD") -> str:
    return (root / "out/site" / token / "index.html").read_text(encoding="utf-8")


def heavy(root: pathlib.Path) -> list:
    entries = eventlog.read(root / "out/logs/events_crvusd.jsonl")
    return [e for _, e in eventlog.open_entries(entries, "crvUSD") if e.level in (2, 3)]


def clean_repo(tmp_path: pathlib.Path) -> pathlib.Path:
    """The copy with any open crvUSD quarantine resolved: the tests start unquarantined."""
    root = tmp_repo(tmp_path)
    resolve_all(root)
    return root


def resolve_all(root: pathlib.Path) -> None:
    for e in heavy(root):
        eventlog.append(root / "out/logs/events_crvusd.jsonl", eventlog.QuarantineEvent(
            date=e.date, token="crvUSD", trigger=e.trigger, level=e.level,
            resolution_type="intake_change", resolution_date="2026-11-30"))


def test_the_printed_table_carries_t31_at_level_3_with_35_rows():
    printed = read_trigger_table(REPO)
    assert len(printed) == 35 and printed["T-31"]["levels"] == [3]
    assert printed["T-31"]["name"] == "run halted" and printed["T-31"]["section"] == "—"
    assert harness.TRIGGER_TABLE["T-31"] == 3 and harness.TRIGGER_SECTION["T-31"] == "—"


def test_only_a_refusal_is_a_halt_and_the_halting_rows_own_triggers():
    assert halt.refusal(AssemblyStop("x")) == []
    assert halt.refusal(harness.Level3("x", fired=[("T-14", 3)])) == [("T-14", 3)]
    assert halt.refusal(ConnectionError("rpc down")) is None
    # `python -m factory.run` raises its own copy of the class (found on the real crvUSD run)
    script_copy = type("AssemblyStop", (Exception,), {})
    assert halt.refusal(script_copy("x")) == []
    text = "noise\n" + halt.line("run", "AssemblyStop: x", [("T-15", 3)]) + "\nmore"
    assert halt.parse(text) == {"stage": "run", "reason": "AssemblyStop: x",
                                "triggers": [["T-15", 3]]}
    assert halt.parse("Traceback: boom") is None


@pytest.mark.parametrize("result,fired", [(("T-14", 3), [("T-14", 3)]),
                                          (RuntimeError("bug"), [("T-25", 2)])])
def test_the_harness_names_what_halted_it(monkeypatch, result, fired):
    def fn(_b, _c):
        if isinstance(result, Exception):
            raise result
        return result
    monkeypatch.setattr(harness, "CHECKS", [types.SimpleNamespace(
        entry_id="DET-62", stage="S0", fn=fn, archetypes=frozenset({"cdp"}))])
    with pytest.raises(harness.Level3) as got:
        harness.run_harness(types.SimpleNamespace(
            header=types.SimpleNamespace(token="crvUSD")), {})
    assert got.value.fired == fired


def test_a_halt_writes_one_line_per_run_date_beside_the_gate_records(tmp_path):
    root = clean_repo(tmp_path)
    gate_records = sorted((root / "out/evaluation/crvUSD").glob("*.json"))
    new = halt.record(root, "crvUSD", INFO, "20270101T161854Z")
    assert [(e.trigger, e.level, e.date) for e in new] == [("T-31", 3, "2027-01-01")]
    assert halt.record(root, "crvUSD", INFO, "20270101T181854Z") == []      # same date
    rec = json.loads((root / "out/evaluation/crvUSD/halt/20270101T161854Z.json")
                     .read_text(encoding="utf-8"))
    assert rec["stage"] == "run" and rec["triggers"] == [["T-31", 3]]
    assert all(rec[k] for k in ("template_hash", "pipeline_version", "sheet_hash",
                                "rubric_hash", "frozen_set_hash", "bundle_hash"))
    # readers of gate records do not see the halt directory; run_hashes reads it on purpose
    assert sorted((root / "out/evaluation/crvUSD").glob("*.json")) == gate_records
    keys = run_hashes(root, "crvUSD")
    assert max(keys) >= HALT_KEY_FLOOR and keys[max(keys)]["date"] == "2027-01-01"


def test_the_banner_goes_on_the_kept_page_and_comes_off_when_resolved(tmp_path):
    root = clean_repo(tmp_path)
    site.build(root, AS_OF)
    before = index(root)
    assert not heavy(root) and "quarantine:begin" not in before
    halt.record(root, "crvUSD", INFO, "20270101T161854Z")
    site.build(root, AS_OF)
    shown = index(root)
    assert "Last successful run: " in shown and "Current run: quarantined — run halted" in shown
    assert shown.index('class="banner quarantine"') < shown.index('id="finding"')
    assert site.QUARANTINE.sub("", shown) == before          # the kept body is untouched
    site.build(root, AS_OF)
    assert index(root) == shown                              # a second build is the same
    method = (root / "out/site/methodology.html").read_text(encoding="utf-8")
    assert "latest run was quarantined" in method
    resolve_all(root)
    site.build(root, AS_OF)
    assert index(root) == before


def test_four_quarantined_runs_withdraw_the_report_until_resolved(tmp_path):
    root = clean_repo(tmp_path)
    site.build(root, AS_OF)
    before = index(root)
    for day in ("01", "02", "03"):
        halt.record(root, "crvUSD", INFO, f"202701{day}T010000Z")
    site.build(root, AS_OF)
    assert "Under review" not in index(root) and 'id="finding"' in index(root)
    halt.record(root, "crvUSD", INFO, "20270104T010000Z")
    site.build(root, AS_OF)
    withdrawn = index(root)
    assert "Under review — last successful run " in withdrawn
    assert 'id="finding"' not in withdrawn and "card-value" not in withdrawn
    site.build(root, AS_OF)
    assert index(root) == withdrawn
    resolve_all(root)
    site.build(root, AS_OF)
    assert index(root) == before


def test_the_chain_records_a_refusal_and_nothing_else(tmp_path, monkeypatch):
    monkeypatch.setattr(chain, "desktop", lambda: tmp_path / "Desktop")
    seen = []
    monkeypatch.setattr(halt, "record",
                        lambda repo, token, info, stamp: seen.append((token, info)) or [])

    def git(repo, *args):
        return 0, ""

    def runner(text):
        return lambda repo, argv: (1, text) if argv[0] == "factory.run" else (0, "ok")
    now = dt.datetime(2026, 11, 28, 1, 0, tzinfo=dt.UTC)
    chain.chain(tmp_path, "monthly", "crvUSD", runner=runner(
        "AssemblyStop: x\n" + halt.line("run", "AssemblyStop: x", [])), git=git,
        server=lambda: "hosted", now=now)
    assert seen == [("crvUSD", {"stage": "run", "reason": "AssemblyStop: x", "triggers": []})]
    chain.chain(tmp_path, "monthly", "crvUSD", runner=runner("ConnectionError: down"), git=git,
                server=lambda: "hosted", now=now)
    assert len(seen) == 1


def test_the_backfill_reads_only_a_printed_assembly_stop():
    log = ("chain monthly crvUSD 20261128T161854Z\nollama hosted\nFAIL run crvUSD (exit 1)\n"
           "AssemblyStop: DET-68 A4: admin holder 0xab has no row\nskip tree crvUSD: x\n")
    assert halt.from_scheduler_log(log, "crvUSD") == (
        "20261128T161854Z", {"stage": "run", "triggers": [],
                             "reason": "AssemblyStop: DET-68 A4: admin holder 0xab has no row"})
    with pytest.raises(ValueError):
        halt.from_scheduler_log(log.replace("AssemblyStop", "ConnectionError"), "crvUSD")
