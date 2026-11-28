"""`uv run python tools/session_tokens.py [--since ISO] [--until ISO]` (Step 11, 2026-11-28 ruling):
tokens per model from the local Claude Code session logs of this project, for the read-back's
usage line - no /usage needed. Reads every `*.jsonl` under
`~/.claude/projects/<project slug>/` including `subagents/`, counts each assistant message
once (by message id), within the window. Prints input, output, cache-write and cache-read
tokens per model and the number of messages. It reports what the logs hold: plan percentages
are Amin's `/usage`, not derivable here."""
import argparse
import collections
import datetime as dt
import json
import pathlib

SLUG = "D--projects-stable-dashboard"
ROOT = pathlib.Path.home() / ".claude" / "projects" / SLUG


def parse(ts: str) -> dt.datetime:
    return dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default="1970-01-01T00:00:00Z")
    ap.add_argument("--until", default="2999-01-01T00:00:00Z")
    a = ap.parse_args()
    lo, hi = parse(a.since), parse(a.until)
    seen: set[str] = set()
    tot = collections.defaultdict(lambda: collections.Counter())
    for f in ROOT.rglob("*.jsonl"):
        for ln in f.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                d = json.loads(ln)
            except ValueError:
                continue
            m = d.get("message")
            if d.get("type") != "assistant" or not isinstance(m, dict) or not m.get("usage"):
                continue
            ts = d.get("timestamp")
            if not ts or not lo <= parse(ts) <= hi:
                continue
            key = m.get("id") or d.get("uuid")
            if key in seen:
                continue
            seen.add(key)
            u, c = m["usage"], tot[m.get("model") or "?"]
            c["messages"] += 1
            c["input"] += u.get("input_tokens") or 0
            c["output"] += u.get("output_tokens") or 0
            c["cache_write"] += u.get("cache_creation_input_tokens") or 0
            c["cache_read"] += u.get("cache_read_input_tokens") or 0
    print(f"window {a.since} .. {a.until}")
    for model, c in sorted(tot.items()):
        print(f"{model}: {c['messages']} msgs | input {c['input']:,} | output {c['output']:,} | "
              f"cache write {c['cache_write']:,} | cache read {c['cache_read']:,}")
    if not tot:
        print("no assistant messages in the window")


if __name__ == "__main__":
    main()
