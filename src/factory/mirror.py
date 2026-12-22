"""B-5: the sheet-mirror generator.

P-3.15's rule: **the generator's output must reproduce the hand-derived
`config/crvusd_sheet.toml`; any diff is a finding** — chased to the
hand-derivation or the generator, never patched over.

The mirror is derived, never authoritative (P-3.04 binding). The stamped sheet
in `docs/context/` is the source of truth; DET-77's `sheet_hash` binds them.
"""

from __future__ import annotations

import hashlib
import json
import pathlib
import re
import types

from factory.tags import AGENT_TAG, SUPPLIED


def sheet_hash(sheet_path: pathlib.Path) -> str:
    """SHA-256 first-8 over LF-normalised bytes — the declared algorithm."""
    raw = sheet_path.read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(raw).hexdigest()[:8]


def _section(sheet_path: pathlib.Path, token: str) -> list[str]:
    """The lines of one token's section: `## <token>` up to the next `## `.

    P-4.05: this bound existed only in `count_first_run_tags`. The row parser
    scanned the whole file, which was correct only while crvUSD's was the
    sheet's only registry; the GHO registry made regeneration emit 80 rows
    into the crvUSD mirror. Both functions now take the token and share this.
    """
    lines = sheet_path.read_text(encoding="utf-8").split("\n")
    start = next(i for i, ln in enumerate(lines) if ln.startswith(f"## {token}"))
    end = next((i for i, ln in enumerate(lines) if i > start and ln.startswith("## ")),
               len(lines))
    return lines[start:end]


def parse_first_run_reads(sheet_path: pathlib.Path, token: str) -> list[dict[str, str]]:
    """Read the registry table out of the stamped sheet's `<token>` section."""
    rows = []
    for line in _section(sheet_path, token):
        if line.startswith("| FR-") and line.rstrip().endswith("| open |"):
            parts = [c.strip() for c in line.strip().strip("|").split(" | ")]
            if len(parts) != 5:
                raise ValueError(f"malformed registry row: {line[:60]}")
            rows.append({
                "tag_id": parts[0], "sheet_location": parts[1],
                "bundle_field_path": parts[2], "read_spec": parts[3],
                "status": parts[4],
            })
    return rows


def parse_sell_side(sheet_path: pathlib.Path, token: str) -> list[dict[str, str]]:
    """DET-52's per-volatile-node parameter rows out of the stamped sheet.

    Shape, one row per node in the token's section:

        | SS-<symbol> | <address> | <value> | <source> | <date> |

    A row whose value cell is empty is NOT emitted — P-4.15's rule that an
    analyst input without its source and date is left owed rather than minted,
    which is also what keeps DET-52 inert until every row is real. Returns []
    until the B-3b signed edit lands the table, so the mirror is byte-identical
    in the meantime.
    """
    rows = []
    for line in _section(sheet_path, token):
        if not line.startswith("| SS-"):
            continue
        parts = [c.strip() for c in line.strip().strip("|").split(" | ")]
        if len(parts) != 5:
            raise ValueError(f"malformed sell-side row: {line[:60]}")
        _tag, address, value, source, date = parts
        if not (value and source and date):
            continue
        rows.append({"address": address.strip("`").lower(), "value": value,
                     "source": source, "date": date})
    return rows


# P-10.02 (Q28, Q40): the token's archetype, the key every per-archetype rule below
# reads; a token not listed is archetype #1. The sheet file each token's section
# lives in (Q28: one sheet file per archetype-#2 token).
ARCHETYPE = {"USDe": "synthetic", "USDtb": "reserve",          # reserve: A-65
             "USDS": "balance_sheet",                         # A-71 (P-13.04)
             "RLUSD": "reserve"}                              # A-80 (P-14.04)
ARCHETYPE_NUMBER = {"cdp": "archetype #1", "synthetic": "archetype #2",
                    "reserve": "archetype #3", "balance_sheet": "archetype #4"}
SHEET_FILE = {"USDe": "intake-sheet-usde.md", "BOLD": "intake-sheet-bold.md",
              "USDtb": "intake-sheet-usdtb.md", "USDS": "intake-sheet-usds.md",
              "RLUSD": "intake-sheet-rlusd.md"}


def archetype(token: str) -> str:
    return ARCHETYPE.get(token, "cdp")


# DET-53, no `neutral`. A-32 (Q19): an archetype-#2 row may carry `n/a` for a
# scenario row whose loss is not a stock-only capacity.
BIAS_DIRECTIONS = {"cdp": frozenset({"overstates", "understates", "both"}),
                   "synthetic": frozenset({"overstates", "understates", "both", "n/a"}),
                   "reserve": frozenset({"overstates", "understates", "both", "n/a"}),
                   "balance_sheet": frozenset({"overstates", "understates", "both", "n/a"})}

# DET-53's four memo-derived rows, mandatory as literals: (mechanism, direction).
# The sheet marks them ★; the parse asserts the mark AND the direction, so a
# sheet edit that drops a ★ or flips one of these fails regeneration. A-32: the
# four are archetype #1's; an archetype-#2 sheet carries no ★ row.
BIAS_MANDATORY = {
    "cdp": {
        "Collateral-sell-side bound": "overstates",
        "GSM cap headroom (H2.i)": "overstates",
        "Liquidator recycling (H5)": "understates",
        "Stability Pool refills (H3)": "understates",
    },
    "synthetic": {},
    "reserve": {},
    "balance_sheet": {},                                     # A-73: A-32's form
}

# NAMED IMPLEMENTER DEFAULT (P-7.01 R8): DET-53 reads "`bias_table[]` (sheet
# field, analyst-keyed, dated)" and the sheet's table has no date column. The
# date is the P-6.07 signed edit's, which landed the table (sheet `ad7c35c2`,
# intake_trigger 2026-09-13). A later sheet edit that changes the table owes a
# new date here, by ruling.
BIAS_TABLE_DATE = "2026-09-14"                # B-11d signed edit C changed a reason
# NAMED IMPLEMENTER DEFAULT (P-10.02): USDe's table lands at the round-4 signed edit.
BIAS_TABLE_DATE_BY_TOKEN = {"USDe": "2026-10-25", "USDtb": "2026-11-29", "USDS": "2026-11-29",
                           "RLUSD": "2026-12-22"}

BIAS_HEADING = "stock-only capacity — direction of error per mechanism"


def parse_bias_table(sheet_path: pathlib.Path, token: str) -> list[dict]:
    """DET-53's rows out of the `<token>` section: the table under the bias
    heading, `| Mechanism | Token | Direction | Reason |`. A ★ at the end of the
    mechanism cell is `mandatory = true`; the ★ never enters `mechanism`."""
    lines = _section(sheet_path, token)
    start = next((i for i, ln in enumerate(lines) if BIAS_HEADING in ln), None)
    if start is None:
        raise ValueError(f"{token}: bias-table heading absent from the sheet section")
    rows = []
    for ln in lines[start + 1:]:
        if not ln.startswith("|"):
            if rows:
                break
            continue
        if re.fullmatch(r"\|[-| ]+\|", ln.strip()):          # the separator row
            continue
        parts = [c.strip() for c in ln.strip().strip("|").split(" | ")]
        if parts[0] == "Mechanism":                          # the header row
            continue
        if len(parts) != 4:
            raise ValueError(f"malformed bias row: {ln[:60]}")
        mech, tokens, direction, reason = parts
        mandatory = mech.endswith("★")
        mech = mech.removesuffix("★").strip()
        if direction not in BIAS_DIRECTIONS[archetype(token)]:
            raise ValueError(f"DET-53: {mech} direction {direction!r} outside the enum")
        rows.append({"mechanism": mech, "tokens": [t.strip() for t in tokens.split(",")],
                     "direction": direction, "reason": reason, "mandatory": mandatory})
    marked = {r["mechanism"]: r["direction"] for r in rows if r["mandatory"]}
    want = BIAS_MANDATORY[archetype(token)]
    if marked != want:
        raise ValueError(f"DET-53: {token} mandatory rows {marked} != {want}")
    return rows


def parse_m4_fields(sheet_path: pathlib.Path, token: str) -> list[str]:
    """DET-38's per-token `m4` key set: the `<token> (N): k1, k2, ….` line under
    the "Metric-4 field set" passage; N is asserted against the list."""
    lines = _section(sheet_path, token)
    start = next((i for i, ln in enumerate(lines) if ln.startswith("**Metric-4 field set")),
                 None)
    if start is None:
        raise ValueError(f"{token}: Metric-4 field set passage absent from the sheet section")
    m = next((re.match(rf"^{re.escape(token)} \((\d+)\): (.+)\.$", ln.strip())
              for ln in lines[start + 1:] if ln.startswith(f"{token} (")), None)
    if m is None:
        raise ValueError(f"{token}: m4_fields line absent")
    keys = [k.strip() for k in m.group(2).split(",")]
    if len(keys) != int(m.group(1)) or len(set(keys)) != len(keys):
        raise ValueError(f"{token}: m4_fields count {m.group(1)} vs {len(keys)} keys")
    return keys


def count_first_run_tags(sheet_path: pathlib.Path, token: str) -> int:
    """DET-75's identity counts literal tags in the `<token>` section only."""
    return sum(ln.count("[FIRST-RUN READ:") for ln in _section(sheet_path, token))


def _q(v: str) -> str:
    """A TOML basic string. JSON's escapes are TOML's."""
    return json.dumps(v, ensure_ascii=False)


_TAG = re.compile(r"\s*\[(?:VERIFIED|ANALYST-SUPPLIED|AGENT-SUPPLIED|FIRST-RUN READ)[^\]]*\]")


def parse_disclosures(sheet_path: pathlib.Path, token: str) -> list[dict[str, str]]:
    """DET-76(e)'s disclosure rows, generalised from C0's cbBTC-only extraction
    (P-7.02's deferral): every node-table row carrying `disclosure_cadence`.

    The row is keyed by its first two cells verbatim; `config.load` joins them
    to `[[node]]` ADDRESSES with uniqueness asserted, so the symbol text only
    locates the sheet row (named default, P-7.05)."""
    rows = []
    for line in _section(sheet_path, token):
        if not line.startswith("| ") or "`disclosure_cadence` = " not in line:
            continue
        cells = [c.strip() for c in line.strip().strip("|").split(" | ")]
        cad = re.search(r"`disclosure_cadence` = ([^;]+);", line)
        last = re.search(r"`last_disclosure_date` = ([^\[]+?)\s*\[", line)
        src = re.search(r"\[((?:ANALYST|AGENT)-SUPPLIED) ([^\]]+)\]", line)
        if not (cad and last and src):
            raise ValueError(f"{token}: malformed disclosure row: {line[:60]}")
        rows.append({"row_key": cells[0], "memo_row": cells[1],
                     "disclosure_cadence": cad.group(1).strip(),
                     "last_disclosure_date": last.group(1).strip(),
                     "source": f"{src.group(1)} " + src.group(2).strip()})
    return rows


def parse_disclosure_inheritance(sheet_path: pathlib.Path, token: str) -> list[dict[str, str]]:
    """The sheet's pass-through sentence, "Disclosure: waEthUSDC inherits the
    USDC row's, waEthUSDT the USDT row's" (memo §4.3), as `{symbol, from}`."""
    out = []
    for line in _section(sheet_path, token):
        m = re.search(r"Disclosure: (.+?) \(memo §4\.3 pass-through\)", line)
        if not m:
            continue
        for part in m.group(1).split(", "):
            pm = re.fullmatch(r"(\S+) (?:inherits )?the (\S+) row's\.?", part.strip())
            if pm is None:
                raise ValueError(f"{token}: malformed inheritance clause {part!r}")
            out.append({"symbol": pm.group(1), "from": pm.group(2)})
    return out


CONFLICT_HEADING = "**Source conflicts, printed on the page"
PER_RUN_SOURCE_TOKENS = frozenset({"RLUSD"})
# A-59 DET-74 (BOLD): every class-D agent tag not already printed by the audit line or the
# conflict notes is listed on the page with its date and source.
AGENT_SOURCE_TOKENS = frozenset({"BOLD", "USDtb", "USDS", "RLUSD"})


def parse_agent_sources(sheet_path: pathlib.Path, token: str) -> list[dict]:
    """`{id, value, url, asof, date, sha256}` per distinct agent tag of the section, the
    audit lines and the conflict rows excepted; empty for a token not listed above, so
    its mirror does not move."""
    if token not in AGENT_SOURCE_TOKENS:
        return []
    out, seen = [], set()
    for line in _section(sheet_path, token):
        if line.startswith("- `") or re.match(r"^\| C\d+ \|", line):
            continue
        for m in AGENT_TAG.finditer(line):
            key = (m["value"], m["url"])
            if key in seen:
                continue
            seen.add(key)
            out.append({"id": f"S{len(out) + 1:02d}", "value": m["value"], "url": m["url"],
                        "asof": m["asof"], "date": m["date"], "sha256": m["sha"]})
    return out


def parse_audit_tag_agents(sheet_path: pathlib.Path, token: str) -> dict[str, str]:
    """The section 14 audit lines whose tag is an agent's (A-58), `{field: date}`."""
    out = {}
    for ln in _section(sheet_path, token):
        m = re.match(r"^- `([a-z_\[\]]+)`.*?\[AGENT-SUPPLIED (\d{4}-\d{2}-\d{2})", ln)
        if m and m.group(1) in AUDIT_TAG_KEYS:
            out[AUDIT_TAG_KEYS[m.group(1)]] = m.group(2)
    return out


def parse_source_conflicts(sheet_path: pathlib.Path, token: str) -> list[dict]:
    """P-11.08's standing rule (source over docs; A-59, DET-73): the sheet's conflict
    table, one row per conflict - `| ID | docs say [tag] | source says [tag] | follows |` -
    as `{id, docs, docs_url, docs_sha256, source, source_url, source_sha256, follows}`.
    Each side's text is the cell without its agent tag; the tag gives URL and hash.
    Empty for a sheet section without the heading, so other mirrors do not move."""
    lines = _section(sheet_path, token)
    start = next((i for i, ln in enumerate(lines) if ln.startswith(CONFLICT_HEADING)), None)
    if start is None:
        return []
    rows = []
    for ln in lines[start + 1:]:
        if not ln.startswith("|"):
            if rows:
                break
            continue
        if re.fullmatch(r"\|[-| ]+\|", ln.strip()):          # the separator row
            continue
        cells = [c.strip() for c in ln.strip().strip("|").split(" | ")]
        if cells[0] == "ID":
            continue
        if len(cells) != 4:
            raise ValueError(f"{token}: malformed source-conflict row {ln[:60]}")
        row = {"id": cells[0]}
        for key, cell in (("docs", cells[1]), ("source", cells[2])):
            tags = list(AGENT_TAG.finditer(cell))
            # P-13.04 (S3 reviewer decision): on archetype #4 the chain side is a per-run
            # read, never a dated copy, so it carries no agent tag
            # P-14.04 (reviewer decision): RLUSD's C1 chain side is the same per-run read
            if key == "source" and not tags and (archetype(token) == "balance_sheet"
                                                 or token in PER_RUN_SOURCE_TOKENS):
                row[key], row[f"{key}_url"], row[f"{key}_sha256"] = cell, "per-run read", ""
                continue
            if len(tags) != 1:
                raise ValueError(f"{token}: conflict {cells[0]} {key} side needs one agent tag")
            row[key] = (cell[:tags[0].start()] + cell[tags[0].end():]).strip()
            row[f"{key}_url"], row[f"{key}_sha256"] = tags[0]["url"], tags[0]["sha"]
        row["follows"] = cells[3]
        rows.append(row)
    return rows


def parse_counterparties(sheet_path: pathlib.Path, token: str) -> str:
    """DET-73's counterparty line, verbatim from the sheet (B-9; the mirror
    carried a hardcoded ASCII literal until then)."""
    head = "**Counterparty enumeration (memo §14):** "
    got = [ln[len(head):].strip() for ln in _section(sheet_path, token) if ln.startswith(head)]
    if len(got) != 1:
        raise ValueError(f"{token}: {len(got)} counterparty lines")
    return got[0]


def parse_audit_status(sheet_path: pathlib.Path, token: str) -> dict:
    """DET-73's structured block (P-7.04): `audits[]` as `{firm, date, scope}`,
    `bug_bounty {platform, max}`, `last_material_change_audited`,
    `staleness_date` - values as signed, marker tags stripped."""
    lines = _section(sheet_path, token)
    i = next((k for k, ln in enumerate(lines) if ln.startswith("**Audit status (memo §14)**")),
             None)
    if i is None:
        raise ValueError(f"{token}: audit status block absent")
    block = {}
    for ln in lines[i + 1:i + 5]:
        m = re.match(r"^- `([a-z_\[\]]+)`(.*)$", ln)
        if not m:
            raise ValueError(f"{token}: malformed audit line {ln[:60]}")
        block[m.group(1)] = _TAG.sub("", m.group(2)).strip()
    audits = []
    for item in block["audits[]"].lstrip(":").strip().split(" · "):
        am = re.match(r"^(.+?) (\d{4}-\d{2}(?:-\d{2})?), (.+)$", item.strip())
        if am is None:
            raise ValueError(f"{token}: malformed audit item {item[:60]}")
        audits.append({"firm": am.group(1), "date": am.group(2), "scope": am.group(3)})
    bm = re.match(r"^= \{platform: (.+), max: (.+)\}$", block["bug_bounty"])
    lm = re.match(r"^= (yes|no)\b", block["last_material_change_audited"])
    sm = re.match(r"^= (\d{4}-\d{2}-\d{2})\.", block["staleness_date"])
    if not (bm and lm and sm):
        raise ValueError(f"{token}: audit block fields unparsed {block}")
    return {"audits": audits,
            "bug_bounty": {"platform": bm.group(1), "max": bm.group(2)},
            "last_material_change_audited": lm.group(1),
            "staleness_date": sm.group(1)}


def parse_node_notes(sheet_path: pathlib.Path, token: str) -> list[dict]:
    """B-11d (DET-74 class D, M2): a node-table row whose tag is a "note only"
    analyst note, as `{row_key, applies_to, date, note}`. NAMED DEFAULT:
    `applies_to` is the row's aTokens before the arrow with the leading "a"
    dropped (aDAI / aUSDS / asDAI -> DAI, USDS, sDAI) - the tree node symbols
    the note renders on."""
    out = []
    for line in _section(sheet_path, token):
        if not line.startswith("| "):
            continue
        m = re.search(r"\[ANALYST-SUPPLIED (\d{4}-\d{2}-\d{2}): ([^\]]*note only[^\]]*)\]", line)
        if not m:                    # A-58: an agent tag's note is its value
            a = next((x for x in AGENT_TAG.finditer(line) if "note only" in x["value"]), None)
            if a is None:
                continue
            m = types.SimpleNamespace(group=lambda i, a=a: (a["date"], a["value"])[i - 1])
        key = line.strip().strip("|").split(" | ")[0].strip()
        tokens = [t.strip() for t in key.split("→")[0].split("/")]
        out.append({"row_key": key, "applies_to": [t[1:] if t.startswith("a") else t
                                                    for t in tokens],
                    "date": m.group(1), "note": m.group(2).strip()})
    return out


AUDIT_TAG_KEYS = {"bug_bounty": "bug_bounty", "audits[]": "audits",
                  "last_material_change_audited": "last_material_change_audited"}


def parse_audit_tag_dates(sheet_path: pathlib.Path, token: str) -> dict[str, str]:
    """B-11c′ (DET-74 class D): the `[ANALYST-SUPPLIED <date>` of each §14 audit line
    that carries one, keyed by field. Kept apart from `[audit_status]`, whose
    values enter `static_metadata` - the dates are page data, not bundle leaves."""
    out = {}
    for ln in _section(sheet_path, token):
        m = re.match(rf"^- `([a-z_\[\]]+)`.*?\[{SUPPLIED} (\d{{4}}-\d{{2}}-\d{{2}})", ln)
        if m and m.group(1) in AUDIT_TAG_KEYS:
            out[AUDIT_TAG_KEYS[m.group(1)]] = m.group(2)
    return out


def parse_oracle_feeds(sheet_path: pathlib.Path, token: str) -> list[dict]:
    """DET-54/55's signed per-feed table (P-7.01 R21, P-7.04). Empty for a
    token whose section has none (crvUSD: EMA oracles, read per run)."""
    lines = _section(sheet_path, token)
    i = next((k for k, ln in enumerate(lines) if ln.startswith("**Oracle feed table")), None)
    if i is None:
        return []
    rows = []
    for ln in lines[i + 1:]:
        if rows and not ln.startswith("|"):
            break
        if not ln.startswith("| 0x"):
            continue
        c = [x.strip() for x in ln.strip().strip("|").split(" | ")]
        if len(c) != 9:
            raise ValueError(f"{token}: malformed feed row {ln[:60]}")
        node, symbol, feed, _cls, typ, dev, hb, source, date = c
        tm = re.match(r"^`([a-z_]+)`", typ)
        dm = re.match(r"^(\d+(?:\.\d+)?)%", dev)
        hm = re.match(r"^(\d+)", hb)
        row = {"node_address": node.lower(), "symbol": symbol, "feed": feed.lower(),
               "type": tm.group(1),
               "heartbeat_form": "observed_max" if "observed_max" in hb else "documented",
               "source": source, "date": date[:10]}
        if dm:
            row["deviation_bps"] = int(round(float(dm.group(1)) * 100))
        if hm:
            row["heartbeat_s"] = int(hm.group(1))
        rows.append(row)
    return rows


# DET-12 compares the bundle's `attribution_method` to the mirror's, so the
# mirror must carry the token's ruled method. NAMED IMPLEMENTER DEFAULT
# (P-4.06): crvUSD is `direct` as it has always been; GHO is `per_position`,
# which is P-4.04 R2's Route A, and the sheet's own "Primary: pro-rata per
# position". Nothing else in the header varies by token.
# LUSD is `direct` for a different reason than crvUSD's: not one method per
# market, but ONE COLLATERAL. Every trove's collateral is ETH, so the whole of
# backing attributes to the single §4.5 ETH node with nothing to apportion -
# the pro-rata denominator GHO needs (P-4.04 R2) does not exist here. Added at
# P-4.15 because `generate(sheet, "LUSD")` cannot render without it.
# USDe (P-10.02, NAMED IMPLEMENTER DEFAULT): `direct` - each disclosure category is
# one node at its disclosed amount (Q8), nothing to apportion.
# BOLD (P-11.09): `direct` - each branch's collateral attributes to its own node.
ATTRIBUTION_METHOD = {"crvUSD": "direct", "GHO": "per_position", "LUSD": "direct",
                      "USDe": "direct", "BOLD": "direct", "USDtb": "direct",
                      # P-13.04: each sleeve's debt attributes to its own ilk on the ledger
                      "USDS": "direct", "RLUSD": "direct"}


def parse_examination(sheet_path: pathlib.Path, token: str) -> dict[str, str]:
    """Memo #3 §2 (archetype #3): the latest examination's keyed values, the table under
    "**Latest examination" - `| Key | Value | Source |`, one agent tag per row."""
    lines = _section(sheet_path, token)
    start = next((i for i, ln in enumerate(lines) if ln.startswith("**Latest examination")), None)
    if start is None:
        raise ValueError(f"{token}: latest-examination table absent")
    out: dict[str, str] = {}
    for ln in lines[start + 1:]:
        if not ln.startswith("|"):
            if out:
                break
            continue
        if re.fullmatch(r"\|[-| ]+\|", ln.strip()) or ln.startswith("| Key "):
            continue
        cells = [c.strip() for c in ln.strip().strip("|").split(" | ")]
        if len(cells) != 3 or len(list(AGENT_TAG.finditer(cells[2]))) != 1 or cells[0] in out:
            raise ValueError(f"{token}: malformed examination row {ln[:60]}")
        out[cells[0]] = cells[1]
    return out


COMPARAND_KEYS = {"implementation": "implementation", "DEFAULT_ADMIN": "default_admin",
                  "MINTER_BURNER": "minter_burner", "BLOCKLISTER": "blocklister",
                  "PAUSER": "pauser"}


def parse_comparands_balance_sheet(line: str, token: str) -> dict:
    """Archetype #4 (P-13.04, the S3 reviewer decision: comparands keyed per archetype):
    the USDS sheet's signed line, as DET-97's keys."""
    pats = {"usds_implementation": r"USDS implementation (0x[0-9a-f]{40})",
            "pause_delay": r"pause delay ([\d,]+) s",
            "pause_authority": r"pause authority \(the Chief\) (0x[0-9a-f]{40})",
            "pause_proxy": r"pause proxy (0x[0-9a-f]{40})"}
    out: dict = {}
    for key, pat in pats.items():
        m = re.search(pat, line)
        if m is None:
            raise ValueError(f"{token}: signed comparand {key} absent")
        out[key] = m.group(1).replace(",", "")
    m = re.search(r"DAI's ward set among those read = \{([^}]*)\}", line)
    mom = "every Mom contract's authority = the Chief and owner = the pause proxy"
    if m is None or mom not in line:
        raise ValueError(f"{token}: signed comparand dai_wards or Mom authority absent")
    out["dai_wards"] = sorted(re.findall(r"`([A-Z_]+)`", m.group(1)))
    out["mom_authority"], out["mom_owner"] = out["pause_authority"], out["pause_proxy"]
    return out


# A-80: RLUSD's six roles; MINTER and BURNER sign several holders (a set, "0x…, 0x…").
COMPARAND_KEYS_SETS = {"implementation": "implementation", "DEFAULT_ADMIN": "default_admin",
                       "UPGRADER": "upgrader", "MINTER": "minter", "BURNER": "burner",
                       "PAUSER": "pauser", "CLAWBACKER": "clawbacker"}
COMPARAND_SETS_TOKENS = frozenset({"RLUSD"})


def parse_networks(sheet_path: pathlib.Path, token: str) -> list[str]:
    """Memo #3 §8 (c), RLUSD (A-80): the examination's network list, the line
    "**Networks in the examination ...:** A, B, ... (N, ...)"."""
    got = [ln for ln in _section(sheet_path, token)
           if ln.startswith("**Networks in the examination")]
    if len(got) != 1:
        raise ValueError(f"{token}: {len(got)} network-list lines")
    names = got[0].split(":**", 1)[1].split(" (", 1)[0]
    return [n.strip() for n in names.split(",") if n.strip()]


def parse_comparands(sheet_path: pathlib.Path, token: str) -> dict:
    """Memo #3 §8 (g), (h): the sheet's signed implementation and control-role holders."""
    got = [ln for ln in _section(sheet_path, token) if ln.startswith("**Signed comparands**")]
    if len(got) != 1:
        raise ValueError(f"{token}: {len(got)} signed-comparand lines")
    if archetype(token) == "balance_sheet":
        return parse_comparands_balance_sheet(got[0], token)
    if token in COMPARAND_SETS_TOKENS:
        out = {}
        for name, key in COMPARAND_KEYS_SETS.items():
            m = re.search(rf"\b{name} ((?:0x[0-9a-f]{{40}}(?:, )?)+)", got[0])
            if m is None:
                raise ValueError(f"{token}: signed comparand {name} absent")
            addrs = re.findall(r"0x[0-9a-f]{40}", m.group(1))
            out[key] = addrs[0] if key == "implementation" else sorted(addrs)
        return out
    out = {}
    for name, key in COMPARAND_KEYS.items():
        m = re.search(rf"\b{name} (0x[0-9a-f]{{40}})", got[0])
        if m is None:
            raise ValueError(f"{token}: signed comparand {name} absent")
        out[key] = m.group(1)
    return out


def generate(sheet_path: pathlib.Path, token: str) -> str:
    """Render one token's mirror TOML from the stamped sheet."""
    h = sheet_hash(sheet_path)
    rows = parse_first_run_reads(sheet_path, token)
    disc = parse_disclosures(sheet_path, token)
    inherit = parse_disclosure_inheritance(sheet_path, token)
    audit = parse_audit_status(sheet_path, token)
    feeds = parse_oracle_feeds(sheet_path, token)
    # Q19, Q28: the m4 line is archetype #1's; an archetype-#2 sheet has none.
    m4 = parse_m4_fields(sheet_path, token) if archetype(token) == "cdp" else None
    bias = parse_bias_table(sheet_path, token)

    out = [
        "# DERIVED MIRROR - NOT AUTHORITATIVE (P-3.04 binding).",
        f"# Source of truth: docs/context/{SHEET_FILE.get(token, 'intake-sheets-cdp.md')}, "
        f"{token} section.",
        f"# Derived from sheet version sha256_first8 = {h}.",
        "# DET-77's sheet_hash check binds this mirror to that source; drift is caught",
        "# mechanically, never trusted away. Regenerated, never hand-patched.",
        "schema_version = 1",
        f'sheet_hash = "{h}"',
        "",
        "near_bound_threshold = 0.80",
        f"counterparties = {_q(parse_counterparties(sheet_path, token))}",
        f'attribution_method = "{ATTRIBUTION_METHOD[token]}"',
        # P-7.01 R8 retires the `member2_target = ""` line (R-B3.6): DET-50's
        # one owner is the set file, which `factory.stress` reads directly.
        "# member2_target - not mirrored: DET-50's owner is the set file (R-B3.6, P-7.01 R8).",
        "",
        *([f"# m4_fields[] - DET-38's exact per-cell m4 key set, {len(m4)} keys, "
           "mirrored from the stamped sheet.",
           "m4_fields = [" + ", ".join(f'"{k}"' for k in m4) + "]"] if m4 is not None else
          ["# m4_fields[] - not applicable to archetype #2 (Q19, Q28)."]),
        "# bias_table[] date - the P-6.07 signed edit's; the sheet table has no date "
        "column (P-7.01 R8).",
        f"bias_table_date = {BIAS_TABLE_DATE_BY_TOKEN.get(token, BIAS_TABLE_DATE)}",
    ]
    if token in COMPARAND_SETS_TOKENS:      # a top-level key, before the first table
        out += ["# networks - memo #3 §8 (c): the examination's network list (A-80).",
                "networks = [" + ", ".join(_q(n) for n in parse_networks(sheet_path, token)) + "]"]
    out += [
        "",
        f"# disclosure[] - DET-76(e), {len(disc)} node-table rows; owner: the sheet (C-8).",
    ]
    for d in disc:
        out += ["", "[[disclosure]]", *[f"{k} = {_q(v)}" for k, v in d.items()]]
    for d in inherit:
        out += ["", "[[disclosure_inherit]]", f"symbol = {_q(d['symbol'])}",
                f"from = {_q(d['from'])}"]
    out += ["", f"# oracle_feed[] - DET-54/55, {len(feeds)} signed rows (P-7.01 R21)."]
    for f in feeds:
        out += ["", "[[oracle_feed]]"]
        out += [f"{k} = {v}" if isinstance(v, int) else f"{k} = {_q(v)}" for k, v in f.items()]
    out += [
        "",
        "# audit_status - DET-73's structured block, values as signed (P-7.04).",
        "[audit_status]",
        f"last_material_change_audited = {_q(audit['last_material_change_audited'])}",
        f"staleness_date = {_q(audit['staleness_date'])}",
        "bug_bounty = { platform = " + _q(audit["bug_bounty"]["platform"])
        + ", max = " + _q(audit["bug_bounty"]["max"]) + " }",
        "audits = [",
        *[f"  {{ firm = {_q(a['firm'])}, date = {_q(a['date'])}, scope = {_q(a['scope'])} }},"
          for a in audit["audits"]],
        "]",
        "",
        "# audit_tag_date - DET-74 class D: each §14 line's ANALYST-SUPPLIED date (B-11c′).",
        "[audit_tag_date]",
        *[f"{k} = {_q(v)}" for k, v in parse_audit_tag_dates(sheet_path, token).items()],
        "",
        "# node_note[] - DET-74 class D: node-table analyst notes, rendered on their rows (B-11d).",
    ]
    for n in parse_node_notes(sheet_path, token):
        out += ["[[node_note]]", f"row_key = {_q(n['row_key'])}",
                "applies_to = [" + ", ".join(_q(a) for a in n["applies_to"]) + "]",
                f"date = {_q(n['date'])}", f"note = {_q(n['note'])}", ""]
    agents = parse_audit_tag_agents(sheet_path, token) if token in AGENT_SOURCE_TOKENS else {}
    if agents:
        out += ["", "# audit_tag_agent - the audit lines an agent supplied (A-58, A-59).",
                "[audit_tag_agent]", *[f"{k} = {_q(v)}" for k, v in agents.items()], ""]
    for a in parse_agent_sources(sheet_path, token):
        out += ["[[agent_source]]", *[f"{k} = {_q(v)}" for k, v in a.items()], ""]
    if archetype(token) == "reserve":
        out += ["# examination - memo #3 §2's keyed values, from the signed sheet.",
                "[examination]",
                *[f"{k} = {_q(v)}" for k, v in parse_examination(sheet_path, token).items()],
                "", "# comparands - memo #3 §8 (g), (h), signed.", "[comparands]",
                *[f"{k} = " + ("[" + ", ".join(_q(x) for x in v) + "]" if isinstance(v, list)
                               else _q(v))
                  for k, v in parse_comparands(sheet_path, token).items()],
                ""]

    if archetype(token) == "balance_sheet":
        out += ["# comparands - DET-97's keys, from the USDS sheet's signed line (A-72).",
                "[comparands]",
                *[f"{k} = " + ("[" + ", ".join(_q(x) for x in v) + "]" if isinstance(v, list)
                               else _q(v))
                  for k, v in parse_comparands(sheet_path, token).items()], ""]
    conflicts = parse_source_conflicts(sheet_path, token)
    if conflicts:                                   # only a sheet that has them
        out += ["# source_conflict[] - P-11.08's standing rule, printed on the page (DET-73)."]
        for c in conflicts:
            out += ["[[source_conflict]]", *[f"{k} = {_q(v)}" for k, v in c.items()], ""]
    out += [
        "",
        f"# first_run_reads[] - {len(rows)} rows mirrored from the stamped sheet.",
        '# status stays "open" until a stamped sheet edit retires the prose tag (P-3.14).',
    ]
    for r in rows:
        out += [
            "", "[[first_run_read]]",
            f'tag_id = "{r["tag_id"]}"',
            f'sheet_location = "{r["sheet_location"]}"',
            f'bundle_field_path = "{r["bundle_field_path"]}"',
            f'read_spec = "{r["read_spec"]}"',
            f'status = "{r["status"]}"',
        ]
    out += [
        "",
        f"# bias_table[] - DET-53, {len(bias)} rows mirrored from the stamped sheet; "
        + ("the four mandatory rows are the memo-derived literals." if archetype(token) == "cdp"
           else "no mandatory rows on an archetype-#2 sheet (A-32)."),
        "",
    ]
    for r in bias:
        out += [
            "[[bias_table]]",
            f'mechanism = "{r["mechanism"]}"',
            "tokens = [" + ", ".join(f'"{t}"' for t in r["tokens"]) + "]",
            f'direction = "{r["direction"]}"',
            f'reason = "{r["reason"]}"',
            f"mandatory = {'true' if r['mandatory'] else 'false'}",
            "",
        ]
    out += [
        "# sell_side_capacity - DET-52, per volatile node, signed at P-6.07.",
        "",
    ]
    for r in parse_sell_side(sheet_path, token):
        out += [
            "[[sell_side_capacity]]",
            f'address = "{r["address"]}"',
            f'value = "{r["value"]}"',
            f'source = "{r["source"]}"',
            f'date = {r["date"]}',
            "",
        ]
    return "\n".join(out)
