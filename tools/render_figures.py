"""`uv run python tools/render_figures.py FIGURES.json TEMPLATE OUT [--crlf] [--wrap N]` (P-13.01).

Renders a draft from a template whose figures are `{{key}}` placeholders, each value taken
from FIGURES.json (written by the round's figures script, which owns the one rounding rule:
full-precision inputs, rounded once, half-up, at the printed precision).

Fails closed on an unknown key, and on any figure left typed in the template text:
  - a number with a unit (M, B, %, pp, k, bn), a thousands separator or a decimal point;
  - any bare integer, single digits included (review call 5);
  - a count word, one to twenty (case-insensitive).
Exempt by rule (identifiers, not figures; removed before the scan): dates YYYY-MM-DD and
times HH:MM:SSZ; versions v1.2; `0x…` addresses; hex runs of 7+ with a letter (hashes, commits);
`line N`; `Step N`; `gate N`; entry, rubric and question ids (P-12.01, A-65, T-07, DET-32,
R§B1, Q39, G14); section marks (§4.5, #1); list numbers at a line start; ERC-20; model ids
(claude-opus-5-5); file names (step13-…, *-26520893.json); `1:1`; ordinal references (call 4,
items 2 and 5, row 3, question 5, Level 1, Member 2, metric 2, delta 1, section 0); list
enumerators (1)…(9); a digit joined to a name (3pool, L2s, top-3, Level-1).
Anything else needs a phrase in TEMPLATE.allow (one `phrase<TAB>reason` per line); each
listed phrase is removed before the scan, so a phrase allows only the occurrences it spells.
Prints the keys used, every allow phrase found with its reason, and the output's sha256."""
import hashlib
import json
import pathlib
import re
import sys
import textwrap

KEY = re.compile(r"\{\{([A-Za-z0-9_]+)\}\}")
EXEMPT = [
    r"\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}:\d{2}Z)?", r"\d{2}:\d{2}:\d{2}Z", r"\bv\d+(\.\d+)+",
    r"0x[0-9A-Fa-f]*…?[0-9A-Fa-f]*", r"\b(?=[0-9a-f]*[a-f])[0-9a-f]{7,}\b", r"\bline \d+",
    r"\blines \d+[–-]\d+", r"\b(P|A|T|DET|Q|G|R)-?\d+(\.\d+)?([–-]\d+)?\b", r"R§[A-Z]\d*",
    r"§\d+(\.\d+)*[a-z]?(\([a-z0-9]+\))*", r"\bSteps? \d+", r"\b[Gg]ate \d+", r"#\d+",
    r"(?m)^\*\*\d+\.", r"(?m)^\d+\. ", r"\bERC-\d+", r"claude-[a-z]+-\d+-\d+",
    r"[\w./-]*\d[\w./-]*\.(json|jsonl|md|py)\b", r"\bstep\d+-[\w-]+", r"\b1:1\b",
    r"\b([Cc]alls?|[Ii]tems?|[Rr]ows?|[Qq]uestions?|[Ll]evels?) \d+([–-]\d+)?( and \d+)?\b",
    r"\b(Member|metric|delta|section) \d+\b", r"\(\d\)",
]
FIGURE = re.compile(
    r"(?<![\w.])(?<!\w-)(?<!\w−)[−-]?\$?\d[\d,]*(?:\.\d+)?(?:[MBk%]|pp|bn)?(?![\w.]?\d)(?![A-Za-z_])")
WORDS = ("one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
         "sixteen seventeen eighteen nineteen twenty").split()
COUNT = re.compile(r"\b(" + "|".join(WORDS) + r")\b", re.IGNORECASE)


def strays(text: str, allow: dict) -> list:
    for phrase in sorted(allow, key=len, reverse=True):
        text = text.replace(phrase, " ")
    for pat in EXEMPT:
        text = re.sub(pat, " ", text)
    hits = [m.group(0) for m in FIGURE.finditer(text)
            if re.search(r"[MBk%]$|pp$|bn$|,\d|\.\d", m.group(0))
            or re.search(r"\d", m.group(0))]
    return sorted(set(hits + [m.group(0) for m in COUNT.finditer(text)]))


def reflow(text: str, width: int) -> str:
    out, para = [], []

    def flush():
        if para:
            out.extend(textwrap.wrap(" ".join(para), width, initial_indent="  ",
                                     subsequent_indent="  ", break_long_words=False,
                                     break_on_hyphens=False))
            para.clear()

    for ln in text.split("\n"):
        if ln.startswith("  ") and not ln.startswith("   "):
            if ln.startswith("  **"):
                flush()
            para.append(ln.strip())
        else:
            flush()
            out.append(ln)
    flush()
    return "\n".join(out)


def main(argv: list[str]) -> int:
    raw = pathlib.Path(argv[1]).read_bytes()
    figs = json.loads(raw.decode("utf-8"))
    figs["figures_sha16"] = hashlib.sha256(raw).hexdigest()[:16]
    tpl_path, out_path = pathlib.Path(argv[2]), pathlib.Path(argv[3])
    tpl = tpl_path.read_text(encoding="utf-8").replace("\r\n", "\n")
    allow_path = tpl_path.with_name(tpl_path.name + ".allow")
    allow = {}
    if allow_path.exists():
        for ln in allow_path.read_text(encoding="utf-8").splitlines():
            if ln.strip():
                phrase, _, why = ln.partition("\t")
                allow[phrase] = why
    missing = sorted({k for k in KEY.findall(tpl) if k not in figs})
    bare = KEY.sub(" ", tpl)
    stray = strays(bare, allow)
    if missing or stray:
        print("unknown keys:", missing)
        print("figures typed outside a placeholder:", stray)
        return 1
    used = sorted(set(KEY.findall(tpl)))
    text = KEY.sub(lambda m: figs[m.group(1)], tpl)
    if "--wrap" in argv:  # reflow two-space-indented paragraphs (a PROGRESS entry's Content block)
        text = reflow(text, int(argv[argv.index("--wrap") + 1]))
    if "--crlf" in argv:
        text = text.replace("\n", "\r\n")
    out_path.write_bytes(text.encode("utf-8"))
    print(f"{out_path.name}: {len(used)} keys, {len(KEY.findall(tpl))} placeholders")
    for phrase in sorted(allow):
        if phrase in bare:
            print(f"  allowed {phrase!r}: {allow[phrase]}")
    unused = [p for p in allow if p not in bare]
    if unused:
        print("  allow phrases not found (stale):", unused)
    print("sha256:", hashlib.sha256(text.encode("utf-8")).hexdigest())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
