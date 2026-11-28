"""Step 11 (R3, P-11.01; rubric A-58): the `[AGENT-SUPPLIED <date>: value; URL; as-of; sha256]`
marker - one shape, one validator, shared by the sheet mirror, DET-74 and the page render.

`<date>` is the day an agent fetched the document; `as-of` is the date the document states,
or the literal `NOT-STATED` when it states none (the tag's own date then dates the value);
`sha256` is of the saved document's bytes. The marker replaces `[ANALYST-SUPPLIED ...]` for
every value an agent fetches from a public source; existing analyst tags stay until their
next refresh."""

from __future__ import annotations

import re

SUPPLIED = r"(?:ANALYST|AGENT)-SUPPLIED"
AGENT_TAG = re.compile(
    r"\[AGENT-SUPPLIED (?P<date>\d{4}-\d{2}-\d{2}): (?P<value>.+?); (?P<url>https?://[^;\]\s]+); "
    r"as-of (?P<asof>\d{4}-\d{2}-\d{2}|NOT-STATED); sha256 (?P<sha>[0-9a-f]{64})\]", re.S)


def agent_tag_problems(text: str) -> list[str]:
    """Every `[AGENT-SUPPLIED` in `text` must open a complete tag; the offenders, by position."""
    good = {m.start() for m in AGENT_TAG.finditer(text)}
    return [f"offset {m.start()}: {text[m.start():m.start() + 60]!r}"
            for m in re.finditer(r"\[AGENT-SUPPLIED", text) if m.start() not in good]
