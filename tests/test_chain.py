"""Step 8 phase B (P-8.04 Q9, Q10, Q14): the unattended chain with fake stages, git and model
server - nothing runs, nothing calls a model, nothing pushes."""

from __future__ import annotations

import datetime as dt
import os
import pathlib
import time
import tomllib

import pytest

from factory import chain
from factory.mirror import archetype
from factory.report import llm

REPO = pathlib.Path(__file__).resolve().parents[1]
NOW = dt.datetime(2026, 10, 1, 1, 0, tzinfo=dt.UTC)


@pytest.fixture(autouse=True)
def _alerts_to_tmp(tmp_path, monkeypatch):
    # P-8.11: no test writes to the real Desktop
    monkeypatch.setattr(chain, "desktop", lambda: tmp_path / "Desktop")


class Git:
    def __init__(self, status: str = "", staged: str = "out/site/index.html\n"):
        self.status, self.staged, self.calls = status, staged, []

    def __call__(self, repo, *args):
        self.calls.append(args)
        if args[0] == "status":
            return 0, self.status
        if args[:2] == ("diff", "--cached"):
            return 0, self.staged
        return 0, "ok"


def runner_with(fail: str | None = None, outcome: str = "published"):
    ran = []

    def run(repo, argv):
        ran.append(argv[0])
        if fail and argv[0] == fail:
            return 1, "Traceback: boom"
        return 0, f"outcome {outcome} | revision_count 0" if argv[0] == "factory.report" else "ok"
    return run, ran


def test_the_plan_orders_the_token_stages_before_the_shared_tail():
    assert [n for n, _ in chain.plan("monthly", "GHO")] == [
        "run GHO", "tree GHO", "stress GHO", "report GHO", "behavioral", "site"]
    assert dict(chain.plan("monthly", "GHO"))["report GHO"] == [
        "factory.report", "GHO", "--llm", "--withhold", "flag_explanations"]       # P-11.24
    for token in ("crvUSD", "LUSD", "USDe", "BOLD", "USDtb"):
        assert dict(chain.plan("monthly", token))[f"report {token}"] == [
            "factory.report", token, "--llm"], token
    assert [n for n, _ in chain.plan("weekly", None)] == ["behavioral", "site"]


def test_a_monthly_run_commits_its_outcome_and_pushes_last(tmp_path):
    git, (run, ran) = Git(), runner_with()
    code, log = chain.chain(tmp_path, "monthly", "LUSD", runner=run, git=git,
                            server=lambda: "0.34.4", now=NOW)
    assert code == 0 and ran == ["factory.run", "factory.tree", "factory.stress",
                                 "factory.report", "factory.behavioral", "factory.site"]
    commit = next(c for c in git.calls if c[0] == "commit")
    assert commit[-1] == "chain monthly 20261001T010000Z: LUSD published"
    assert git.calls[-1] == ("push", "origin", "master")
    assert (tmp_path / "out/logs/scheduler/20261001T010000Z-monthly.log").exists()
    assert not (tmp_path / "out/logs/scheduler/chain.lock").exists()           # released


def test_a_failed_stage_stops_the_token_stages_but_the_evidence_is_pushed(tmp_path):
    git, (run, ran) = Git(), runner_with(fail="factory.tree")
    code, log = chain.chain(tmp_path, "monthly", "crvUSD", runner=run, git=git,
                            server=lambda: "0.34.4", now=NOW)
    assert code == 1 and ran == ["factory.run", "factory.tree", "factory.behavioral",
                                 "factory.site"]
    assert any("skip stress crvUSD" in x for x in log)
    commit = next(c for c in git.calls if c[0] == "commit")
    assert commit[-1].endswith("site refresh; failed: tree crvUSD")
    assert git.calls[-1] == ("push", "origin", "master")


def test_a_blocked_report_is_an_outcome_not_a_failure(tmp_path):
    git, (run, _ran) = Git(), runner_with(outcome="blocked_S3")
    code, _log = chain.chain(tmp_path, "monthly", "GHO", runner=run, git=git,
                             server=lambda: "0.34.4", now=NOW)
    assert code == 0
    assert next(c for c in git.calls if c[0] == "commit")[-1].endswith("GHO blocked_S3")


def test_an_unreachable_server_skips_the_token_but_refreshes_the_site(tmp_path):
    def down():
        raise ConnectionError("refused")
    git, (run, ran) = Git(), runner_with()
    code, log = chain.chain(tmp_path, "monthly", "LUSD", runner=run, git=git, server=down,
                            now=NOW)
    assert code == 1 and ran == ["factory.behavioral", "factory.site"]
    assert any("model server unreachable" in x for x in log)


def test_a_dirty_tree_is_refused_before_anything_runs(tmp_path):
    git, (run, ran) = Git(status=" M src/x.py\n"), runner_with()
    code, log = chain.chain(tmp_path, "weekly", None, runner=run, git=git, now=NOW)
    assert code == 1 and ran == [] and "not clean" in log[-1]


def test_a_second_chain_is_busy_and_a_stale_lock_is_taken(tmp_path):
    lock = tmp_path / "out/logs/scheduler/chain.lock"
    lock.parent.mkdir(parents=True)
    lock.write_text("{}")
    os.utime(lock, (NOW.timestamp() - 60, NOW.timestamp() - 60))
    git, (run, ran) = Git(), runner_with()
    code, log = chain.chain(tmp_path, "weekly", None, runner=run, git=git, now=NOW)
    assert code == 1 and ran == [] and log[-1].startswith("FAIL: busy")
    stale = NOW.timestamp() - chain.STALE_LOCK_S - 1
    os.utime(lock, (stale, stale))
    code, _log = chain.chain(tmp_path, "weekly", None, runner=run, git=git, now=NOW)
    assert code == 0 and ran == ["factory.behavioral", "factory.site"]


def test_a_lock_whose_holder_is_dead_is_stale_at_once(tmp_path, monkeypatch):
    # Amin, 4 Oct: a run killed mid-way (0xC000013A) left a lock; its pid is gone
    lock = tmp_path / "out/logs/scheduler/chain.lock"
    lock.parent.mkdir(parents=True)
    lock.write_text('{"pid": 1400, "since": 0}')
    os.utime(lock, (NOW.timestamp() - 60, NOW.timestamp() - 60))
    monkeypatch.setattr(chain, "_pid_alive", lambda pid: False)
    git, (run, ran) = Git(), runner_with()
    code, _log = chain.chain(tmp_path, "weekly", None, runner=run, git=git, now=NOW)
    assert code == 0 and ran == ["factory.behavioral", "factory.site"]
    monkeypatch.setattr(chain, "_pid_alive", lambda pid: True)
    lock.write_text('{"pid": 1400, "since": 0}')
    os.utime(lock, (NOW.timestamp() - 60, NOW.timestamp() - 60))
    code, log = chain.chain(tmp_path, "weekly", None, runner=run, git=git, now=NOW)
    assert code == 1 and log[-1].startswith("FAIL: busy")
    assert chain._pid_alive(os.getpid()) is True


def test_a_key_in_a_staged_file_blocks_the_commit(tmp_path):
    leak = tmp_path / "out/site/leak.html"
    leak.parent.mkdir(parents=True)
    leak.write_text("ETH_RPC_URL=https://node.example/abcdefghijklmnop", encoding="utf-8")
    git, (run, _ran) = Git(staged="out/site/leak.html\n"), runner_with()
    code, log = chain.chain(tmp_path, "weekly", None, runner=run, git=git, now=NOW)
    assert code == 1 and any("key found" in x for x in log)
    assert not [c for c in git.calls if c[0] in ("commit", "push")]
    assert ("reset", "-q") in git.calls


def test_the_dry_run_runs_no_stage_and_pushes_nothing(tmp_path):
    git, (run, ran) = Git(), runner_with()
    seen = []
    code, log = chain.chain(tmp_path, "monthly", "LUSD", dry_run=True, runner=run, git=git,
                            server=lambda: seen.append(1) or "0.34.4", now=NOW)
    assert code == 0 and ran == [] and seen == [1]
    assert [c[0] for c in git.calls] == ["status"]
    assert sum(x.startswith("plan ") for x in log) == 6 and any("not run" in x for x in log)


def test_the_wrappers_and_the_workflow():
    for name, arg in (("run_monthly.cmd", "--monthly --token %1"), ("run_weekly.cmd", "--weekly")):
        text = (REPO / "tools/scheduler" / name).read_bytes().decode("ascii")
        assert "cd /d D:\\projects\\stable_dashboard" in text and "\r\n" in text
        assert f"-m factory.chain {arg} < nul >> out\\logs\\scheduler\\wrapper.log 2>&1" in text
        assert "chcp 65001 >nul" in text and "set PYTHONUTF8=1" in text
        assert text.rstrip().endswith("exit %RC%") and "exit /b" not in text
    wf = (REPO / ".github/workflows/pages.yml").read_text(encoding="utf-8")
    assert 'push: { branches: [master], paths: ["out/site/**"] }' in wf
    assert "continue-on-error: true" in wf and "run: sleep 60" in wf
    assert wf.count("uses: actions/deploy-pages@v4") == 2
    assert "if: steps.deployment.outcome == 'failure'" in wf
    assert "out/logs/scheduler/" in (REPO / ".gitignore").read_text(encoding="utf-8")
    assert len((REPO / "docs/scheduler.md").read_text(encoding="utf-8").splitlines()) <= 80
    assert time.time() > 0


def test_stages_write_utf8_and_the_final_print_cannot_fail(tmp_path, monkeypatch):
    # P-8.09: run 1 pushed, then crashed printing a U+FFFD to a cp1252 console (exit 1)
    import subprocess
    seen = {}

    def fake_run(cmd, **kw):
        seen.update(kw)
        return subprocess.CompletedProcess(cmd, 0, "site built \u00b7 ok", "")
    monkeypatch.setattr(subprocess, "run", fake_run)
    rc, out = chain._run(tmp_path, ["factory.site"])
    assert rc == 0 and "\u00b7" in out
    assert seen["env"]["PYTHONUTF8"] == "1" and seen["env"]["PYTHONIOENCODING"] == "utf-8"
    src = (REPO / "src/factory/chain.py").read_text(encoding="utf-8")
    assert 'sys.stdout.reconfigure(encoding="utf-8", errors="replace")' in src


def test_a_failed_behavioral_stage_alone_is_a_partial_run(tmp_path):
    # Amin, 4 Oct: exit 2 (0x2) when only the behavioral stage failed; its reason is logged
    st = tmp_path / "out/behavioral/status.json"
    st.parent.mkdir(parents=True)
    st.write_text('{"ok": false, "reason": "the request returned HTTP 503"}')
    git, (run, _ran) = Git(), runner_with(fail="factory.behavioral")
    code, log = chain.chain(tmp_path, "monthly", "LUSD", runner=run, git=git,
                            server=lambda: "0.34.4", now=NOW)
    assert code == 2 and log[-1] == "exit 2: partial, failed behavioral"
    assert "behavioral not refreshed: the request returned HTTP 503" in log
    git2, (run2, _r) = Git(), runner_with(fail="factory.tree")
    code2, _l = chain.chain(tmp_path, "monthly", "LUSD", runner=run2, git=git2,
                            server=lambda: "0.34.4", now=NOW)
    assert code2 == 1


def alerts(tmp_path):
    return sorted((tmp_path / "Desktop").glob("stablecoin_ALERT_*.txt"))


def test_a_clean_published_run_writes_no_alert(tmp_path):
    git, (run, _ran) = Git(), runner_with()
    code, _log = chain.chain(tmp_path, "monthly", "LUSD", runner=run, git=git,
                             server=lambda: "0.34.4", now=NOW)
    assert code == 0 and alerts(tmp_path) == []


def test_an_outcome_other_than_published_writes_one_alert(tmp_path):
    # P-8.11: exit 0 still alerts when the report did not publish
    def run(repo, argv):
        if argv[0] == "factory.report":
            return 0, "DET-18 fail: no printed element carries weighted days\noutcome blocked_S3"
        return 0, "ok"
    code, log = chain.chain(tmp_path, "monthly", "crvUSD", runner=run, git=Git(),
                            server=lambda: "0.34.4", now=NOW)
    (a,) = alerts(tmp_path)
    assert code == 0 and a.name == "stablecoin_ALERT_20261001T010000Z.txt"
    lines = a.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "stablecoin chain monthly 20261001T010000Z: exit 0"
    assert lines[1] == ("token: crvUSD | stage: report crvUSD | outcome: blocked_S3 | reason: "
                        "DET-18 fail: no printed element carries weighted days")
    assert lines[-1] == r"log: out\logs\scheduler\20261001T010000Z-monthly.log"
    assert log[-1] == "exit 0" and log[-2] == f"alert written: {a.name}"


def test_exit_1_and_exit_2_write_an_alert_with_the_stage_and_reason(tmp_path):
    st = tmp_path / "out/behavioral/status.json"
    st.parent.mkdir(parents=True)
    st.write_text('{"ok": false, "reason": "the request returned HTTP 503"}')
    git, (run, _ran) = Git(), runner_with(fail="factory.behavioral")
    code, _log = chain.chain(tmp_path, "weekly", None, runner=run, git=git, now=NOW)
    (a,) = alerts(tmp_path)
    assert code == 2 and ("token: all | stage: behavioral | outcome: exit 1 | reason: the "
                          "request returned HTTP 503") in a.read_text(encoding="utf-8")
    a.unlink()
    code, log = chain.chain(tmp_path, "weekly", None, runner=run, git=Git(status=" M x\n"),
                            now=NOW)
    (a,) = alerts(tmp_path)
    assert code == 1 and ("stage: start | outcome: not run | reason: FAIL: working tree not "
                          "clean") in a.read_text(encoding="utf-8")
    assert log[-1].startswith("FAIL: working tree not clean")


def test_the_dry_run_names_the_alert_folder_and_writes_nothing(tmp_path):
    code, log = chain.chain(tmp_path, "monthly", "LUSD", dry_run=True, runner=runner_with()[0],
                            git=Git(), server=lambda: "0.34.4", now=NOW)
    assert code == 0 and alerts(tmp_path) == []
    assert f"alerts: {tmp_path / 'Desktop'} (none written in a dry run)" in log
    assert chain.desktop().name == "Desktop"


def test_every_withheld_slot_is_one_the_token_declares():
    """A misspelt name would withhold nothing and publish the section."""
    repo = pathlib.Path(__file__).resolve().parents[1]
    manifest = tomllib.loads((repo / "templates/manifest.toml").read_text(encoding="utf-8"))
    for token, slots in chain.WITHHELD_SLOTS.items():
        assert token in chain.TOKENS
        assert set(slots) <= set(llm.declared_slots(manifest, archetype(token))), token

