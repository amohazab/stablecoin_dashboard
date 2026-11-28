"""A-63 (P-11.15, Amin at gate 8): a run halted before its report stage logs its trigger, so
the token's kept page shows DET-59's notice.

A stage (`factory.run` / `tree` / `stress`) that refuses to continue prints one
`HALT {json}` line; `factory.chain` records it here: one quarantine line per halting
trigger - the halting check's own row where it has one, else T-31 "run halted" - and
`out/evaluation/<T>/halt/<run stamp>.json` with the hashes DET-87 compares, taken at the
halt (`bundle_hash` = the last published bundle's). The subdirectory keeps halt records
out of the globs that read gate records.

NAMED DEFAULTS: the record's field names; the backfill command, which reads a refusal
from a scheduler log written before this module existed:

    python -m factory.halt --backfill <TOKEN> <scheduler log> --hashes-from <repo copy>
"""

from __future__ import annotations

import hashlib
import json
import pathlib
import re
import sys

PREFIX = "HALT "
GENERIC = ("T-31", 3)


def refusal(exc: BaseException) -> list[tuple[str, int]] | None:
    """The halting triggers of a stage's refusal - `[]` for a refusal with no row of its
    own (T-31) - or None for a failure that is not a refusal (outside A-63). Matched by
    class name: a stage run as a script holds its own copy of the classes it defines."""
    names = {c.__name__ for c in type(exc).__mro__}
    if "AssemblyStop" in names:
        return []
    if "Level3" in names:
        return [(t, lvl) for t, lvl in getattr(exc, "fired", [])]
    return None


def line(stage: str, reason: str, triggers: list) -> str:
    return PREFIX + json.dumps({"stage": stage, "reason": reason[:600],
                                "triggers": [list(t) for t in triggers]}, sort_keys=True)


def parse(output: str) -> dict | None:
    """The last `HALT` line of a stage's output, or None."""
    for text in reversed(output.splitlines()):
        if text.startswith(PREFIX):
            return json.loads(text[len(PREFIX):])
    return None


def hashes(repo: pathlib.Path, token: str) -> dict:
    """DET-87's comparands as they stand in `repo`."""
    from factory import eventlog
    from factory.config import load
    from factory.mirror import SHEET_FILE, sheet_hash
    from factory.report.manifest import template_hash
    from factory.run import PIPELINE_VERSION
    cfg = load(repo / "config", token)
    rubric = (repo / "docs/context/rubic_v1.md").read_bytes().replace(b"\r\n", b"\n")
    published = eventlog.last_published(
        eventlog.read(repo / "out/logs" / f"events_{token.lower()}.jsonl"), token)
    return {"template_hash": template_hash(repo), "pipeline_version": PIPELINE_VERSION,
            "sheet_hash": sheet_hash(repo / "docs/context" /
                                     SHEET_FILE.get(token, "intake-sheets-cdp.md")),
            "rubric_hash": hashlib.sha256(rubric).hexdigest()[:8],
            "frozen_set_hash": hashlib.sha256(
                cfg.frozen_set_path.read_bytes()).hexdigest()[:8],
            "bundle_hash": published.bundle_hash if published else None}


def record(repo: pathlib.Path, token: str, info: dict, run_stamp: str,
           hash_values: dict | None = None) -> list:
    """Write the halt record, then append the quarantine line(s) - one per halting
    trigger and run date (DET-60). The log is written last. Returns the new lines."""
    from factory import eventlog
    date = f"{run_stamp[:4]}-{run_stamp[4:6]}-{run_stamp[6:8]}"
    fired = [tuple(t) for t in info.get("triggers") or []] or [GENERIC]
    log_path = repo / "out/logs" / f"events_{token.lower()}.jsonl"
    have = {(e.trigger, e.level, e.date)
            for _, e in eventlog.quarantine_lines(eventlog.read(log_path), token)}
    new = [eventlog.QuarantineEvent(date=date, token=token, trigger=t, level=lvl)
           for t, lvl in sorted(set(fired)) if (t, lvl, date) not in have]
    out = repo / "out/evaluation" / token / "halt"
    out.mkdir(parents=True, exist_ok=True)
    body = {"token": token, "date": date, "run_stamp": run_stamp, "stage": info["stage"],
            "reason": info["reason"], "triggers": [list(t) for t in sorted(set(fired))],
            **(hash_values or hashes(repo, token))}
    (out / f"{run_stamp}.json").write_text(
        json.dumps(body, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="")
    for entry in new:
        eventlog.append(log_path, entry)
    return new


def from_scheduler_log(text: str, token: str) -> tuple[str, dict]:
    """`(run stamp, halt info)` from a chain log written before `HALT` lines existed.
    Only a printed `AssemblyStop` is read: it is the refusal that needs no harness."""
    head = re.match(rf"chain monthly {re.escape(token)} (\d{{8}}T\d{{6}}Z)", text)
    failed = re.search(rf"^FAIL (run|tree|stress) {re.escape(token)} \(exit \d+\)\n"
                       r"(AssemblyStop: .+)$", text, re.M)
    if not head or not failed:
        raise ValueError(f"no {token} AssemblyStop halt in this log")
    return head[1], {"stage": failed[1], "reason": failed[2], "triggers": []}


if __name__ == "__main__":
    if len(sys.argv) != 6 or sys.argv[1] != "--backfill" or sys.argv[4] != "--hashes-from":
        print("usage: python -m factory.halt --backfill <TOKEN> <log> --hashes-from <repo>")
        sys.exit(2)
    _repo = pathlib.Path(__file__).resolve().parents[2]
    _token = sys.argv[2]
    _stamp, _info = from_scheduler_log(
        pathlib.Path(sys.argv[3]).read_text(encoding="utf-8").replace("\r\n", "\n"), _token)
    _new = record(_repo, _token, _info, _stamp,
                  hashes(pathlib.Path(sys.argv[5]).resolve(), _token))
    print(f"halt {_token} {_stamp} | {_info['stage']} | lines "
          f"{[(e.trigger, e.level, e.date) for e in _new]}")
