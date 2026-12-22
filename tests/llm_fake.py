"""B-13, through Step 8's seam (P-8.04): a fake Ollama client for the report stage's calls - no
network.

`client.chat(body)` answers a `/api/chat` body from a recorded fixture directory
(`tests/fixtures/llm/<case>/`, Claude-era history, P-8.04 Q6) as a response whose
`message.content` is the recorded JSON. The call kind is the requested `format` schema's
title: `SlotProse` per slot from `generation.json` (`generation_first.json`, when present,
answers a slot's first call - the re-ask fixtures); `SlotRevision` from `revision.json` or an
identity replacement; `Remediation` from `remediation.json`; `OutLLM0x` (A-22, one call per
criterion) from that criterion's slice of `env1.json` / `env2.json`, one judgment per LLM-03
call (the judge's first call). Within a judgment a criterion's items go on its first call, and
each defect on the first call whose page holds its span - or on the first call when none does;
a recorded `paragraph_index = -1` is placed at the page paragraph holding the span, and a span
on no paragraph keeps -1, which the post-check discards (`judge_span_not_found`). Items
recorded as JSON strings are sent as objects (Q4). `judge_mode.txt` = `malformed` (content
fails the schema), `refusal` (empty content) or `max_tokens` (`done_reason` "length")
applies to every criterion call."""

from __future__ import annotations

import json
import pathlib
import re

FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures" / "llm"
RECORDED = {"crvUSD": 25974925, "GHO": 25974932, "LUSD": 25974949}   # the Claude-era runs
RECORDED_DATE = "2026-09-14"          # the three recorded blocks' date (block timestamps)


def pin_today(monkeypatch) -> None:
    """P-14.02: the harness's wall-clock date pinned to RECORDED_DATE, the date the recorded
    expectations hold for; without it DET-04's 92-day T-16 bound fires as the calendar passes."""
    import datetime

    from factory.validate import harness
    monkeypatch.setattr(harness, "today", lambda: datetime.date.fromisoformat(RECORDED_DATE))


def recorded_lines(text: str) -> str:
    """A log or resolutions file as it stood at the recorded runs: every line dated after
    RECORDED_DATE (the scheduled runs of September and October) is dropped."""
    import json as _json
    keep = []
    for ln in text.splitlines():
        if not ln.strip():
            continue
        d = _json.loads(ln)
        # P-10.14c: an intake_trigger is the sheet's own history, kept with the re-stamp
        last = max(d.get("date") or "", d.get("resolution_date") or "")
        if last <= RECORDED_DATE or d.get("type") == "intake_trigger":
            keep.append(ln)
    return "\n".join(keep) + ("\n" if keep else "")


def recorded_log(path: pathlib.Path) -> list:
    """`eventlog.read` over the recorded state of one token's log."""
    import tempfile

    from factory import eventlog
    with tempfile.TemporaryDirectory() as d:
        p = pathlib.Path(d) / path.name
        p.write_text(recorded_lines(path.read_text(encoding="utf-8")), encoding="utf-8")
        return eventlog.read(p)


# A-62 narrowed archetype #1 to two slots; the recorded envelopes cover the seven declared
# when they were recorded, and the loop they exercise is manifest-driven
RECORDED_CDP_SLOTS = ("verifiability_narrative", "member1_opening", "member2_opening",
                      "flag_explanations", "counterfactual_explanations",
                      "admin_surface_narrative", "structural_summary")


def recorded_slots(root: pathlib.Path) -> None:
    """Rewrite a tmp copy's manifest to the seven archetype-#1 slots."""
    p = root / "templates/manifest.toml"
    if not p.exists():
        return
    lines = p.read_text(encoding="utf-8").splitlines()
    start = lines.index("[[prose_slots]]")
    end = next(i for i in range(start, len(lines)) if lines[i] == 'archetype = "synthetic"') - 2
    assert [x for x in lines[start:end] if x.startswith("id = ")] == \
        ['id = "flag_explanations"', 'id = "structural_summary"'], "the cdp slot block moved"
    seven = [y for x in RECORDED_CDP_SLOTS for y in ("[[prose_slots]]", f'id = "{x}"')]
    lines[start:end] = [*seven, ""]
    p.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="")


def pin_to_recorded(root: pathlib.Path) -> pathlib.Path:
    """P-8.06: the recorded fixtures and assertions belong to each token's Claude-era block
    (P-7.10/P-7.11); a later local-model run (LUSD 26052560) is removed from the tmp copy so
    `latest_bundle` reads the recorded block - the tests read the recorded state."""
    import shutil
    for tok, blk in RECORDED.items():
        for sub in ("out/bundles", "out/trees", "out/stress", "out/evaluation"):
            for f in (root / sub / tok).glob("*.json"):
                if f.stem.isdigit() and int(f.stem) > blk:
                    f.unlink()
        for d in (root / "out/report" / tok).glob("*"):
            if d.name.isdigit() and int(d.name) > blk:
                shutil.rmtree(d)
        # the logs as they stood at the recorded runs (the October runs added lines)
        for f in [root / f"out/logs/events_{tok.lower()}.jsonl",
                  root / "out/evaluation" / tok / "resolutions.jsonl"]:
            if f.exists():
                f.write_text(recorded_lines(f.read_text(encoding="utf-8")), encoding="utf-8",
                             newline="")
    recorded_slots(root)
    return restamp(root)


def restamp_bundle(bundle, cfg):
    """P-10.14c: an in-memory recorded bundle, re-stamped to the current mirror's sheet."""
    head = bundle.header.model_copy(update={"sheet_hash": cfg.sheet["sheet_hash"]})
    return bundle.model_copy(update={"header": head})


def restamp(root: pathlib.Path) -> pathlib.Path:
    """P-10.14c: the recorded bundles carry the sheet stamp of their day (29682310); the
    sheet moved to 45614b2b at P-10.14a (Q37). In the tmp copy only, each recorded bundle's
    `header.sheet_hash` is re-stamped to the current mirror's, so the report stage folds
    the recorded state against the current sheet; the committed bundles are untouched."""
    import json
    import tomllib
    for tok, blk in RECORDED.items():
        mirror = tomllib.loads((root / f"config/{tok.lower()}_sheet.toml")
                               .read_text(encoding="utf-8"))["sheet_hash"]
        p = root / "out/bundles" / tok / f"{blk}.json"
        if p.exists():
            raw = p.read_text(encoding="utf-8")
            old = json.loads(raw)["header"]["sheet_hash"]
            if old != mirror:
                p.write_text(raw.replace(f'"sheet_hash":"{old}"', f'"sheet_hash":"{mirror}"', 1),
                             encoding="utf-8", newline="")
    return root


def _sections(page: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for block in page.split("## section_id: ")[1:]:
        sid, _, body = block.partition("\n")
        out[sid.strip()] = [re.sub(r"^\[\d+\] ", "", ln) for ln in body.splitlines()
                            if re.match(r"^\[\d+\] ", ln)]
    return out


def _locate(d: dict, secs: dict[str, list[str]]) -> dict:
    loc = dict(d["location"])
    if loc["paragraph_index"] == -1:
        paras = secs.get(loc["section_id"], [])
        hit = [i for i, p in enumerate(paras) if loc["quoted_span"] in p]
        loc["paragraph_index"] = hit[0] if hit else -1
    return {**d, "location": loc}


class FakeClient:
    version = "fake"
    digest = "sha256:fake"

    def __init__(self, case: str):
        self.dir = FIXTURES / case
        self.judgments = 0
        self.calls: list[str] = []
        self.slot_calls: dict[str, int] = {}
        self.requests: list[dict] = []
        self._full: dict[str, list[str]] = {}
        self._sent: set = set()

    def _load(self, name: str):
        p = self.dir / name
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None

    def _criterion(self, cid: str, page: str) -> dict:
        env = self._load(f"env{self.judgments}.json") or self._load("env1.json") or {}
        crit = next((c for c in env.get("criteria", []) if c["id"] == cid),
                    {"items": [], "defects": []})
        secs = _sections(page)
        items = []
        if (cid, "items") not in self._sent:
            self._sent.add((cid, "items"))
            items = [json.loads(i) if isinstance(i, str) else i for i in crit["items"]]
        defects = []
        for n, d in enumerate(crit["defects"]):
            if (cid, n) in self._sent:
                continue
            span, sid = d["location"]["quoted_span"], d["location"]["section_id"]
            here = any(span in p for p in secs.get(sid, []))
            anywhere = any(span in p for p in self._full.get(sid, []))
            if here or not anywhere:
                self._sent.add((cid, n))
                defects.append(_locate(d, self._full))
        return {"items": items, "defects": defects}

    def chat(self, body: dict) -> dict:
        kind = body["format"].get("title")
        user = json.loads(body["messages"][1]["content"])
        self.calls.append(kind)
        self.requests.append({"kind": kind, "model": body["model"], "think": body["think"],
                              "options": body["options"], "user_keys": sorted(user),
                              "slot": user.get("slot"),
                              "pass1_defects": len(user.get("pass1_defects", []))})
        done, text = "stop", None
        if kind == "SlotProse":
            slot = user["slot"]
            self.slot_calls[slot] = self.slot_calls.get(slot, 0) + 1
            first = self._load("generation_first.json") or {}
            obj = (first[slot] if slot in first and self.slot_calls[slot] == 1
                   else self._load("generation.json")[slot])
        elif kind == "SlotRevision":
            rec = (self._load("revision.json") or {}).get(user["slot"])
            obj = rec or {"references_field_ids": [], "replacements": [
                {"quoted_span": d["location"]["quoted_span"],
                 "replacement": d["location"]["quoted_span"]}
                for d in user["pass1_defects"]
                if d["location"]["quoted_span"] in user["pass1_text"]]}
        elif kind and kind.startswith("OutLLM"):
            cid = f"LLM-{kind[-2:]}"
            if cid == "LLM-03":                      # the first call of every judgment
                self.judgments += 1
                self._full = _sections(user["page"])
                self._sent = set()
            mode = self.dir / "judge_mode.txt"
            mode = mode.read_text(encoding="utf-8").strip() if mode.exists() else ""
            obj = self._criterion(cid, user["page"])
            if mode == "malformed":
                text = '{"items": "not a list"}'
            elif mode == "refusal":
                text = ""
            elif mode == "max_tokens":
                done, text = "length", '{"items": [{"quoted_span": "'
        else:
            obj = self._load("remediation.json") or {"items": [
                {"defect_index": d["index"], "addressed": "yes", "reason": "recorded"}
                for d in user["pass1_defects"]]}
        if text is None:
            text = json.dumps(obj, ensure_ascii=False)
        n = len(body["messages"][0]["content"]) + len(body["messages"][1]["content"])
        return {"model": body["model"], "message": {"role": "assistant", "content": text},
                "done": True, "done_reason": done, "prompt_eval_count": n // 3,
                "eval_count": len(text) // 3, "prompt_eval_duration": 1, "eval_duration": 1,
                "total_duration": 2}
