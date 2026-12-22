"""B-11a′: the page renderer (P-7.01 R5, R6, R11, R17; R-B11.1–R-B11.7).

Two layers on one page (R-B11.1): the reader layer in plain English, then
"Detail for specialists" with every table inside `<details>`. Rubric IDs and
denominator mappings render on `appendix.html` only.

Jinja2 with `StrictUndefined` and autoescape; templates, stylesheet, reader
wording and the manifest live under `templates/` and all enter `template_hash`.
Every figure is a flat-table or grid value passed through `fmt` - the single
owner of DET-89's display rule, full form for tables and compact form for stat
cards and reader sentences (R-B11.6), both defined in `templates/manifest.toml`.
No JavaScript.

Pages are written to a staging directory and published by the report stage
only when every S3 row passes (B-11b).

Verify page (R11): the stress spot-check sheet's text from the same generator,
verbatim - its i/j and raw base-unit figures are the reproduction recipe, so
`fmt` does not touch them (named default, stated on the page).
"""

from __future__ import annotations

import datetime as _dt
import json
import pathlib
import re
import shutil
import tomllib
from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from markupsafe import Markup, escape

from factory.report import svg
from factory.report.table import COUNT_LEAVES

E18 = Decimal(10) ** 18
NUMERIC = {"base_units", "value_scale_units", "token_units", "usd_whole", "ratio", "bps",
           "seconds", "days", "count", "usd", "tokens", "tokens_base", "rad", "wad",
           "hours", "tokens_base_2"}
# P-10.10: `usd` - an attested or derived USD figure as a decimal string (archetype #2)
AMOUNTS = {"base_units", "value_scale_units", "token_units", "usd_whole", "usd"}
# Step 12 (gate 11): a count of tokens never prints a currency sign, in either form -
# `tokens` is whole tokens, `tokens_base` 18-decimal base units. Archetype #3 only.
TOKEN_UNITS = {"tokens": Decimal(1), "tokens_base": E18,
               "rad": Decimal(10) ** 45, "wad": E18,      # rad / wad: archetype #4's Vat units
               "tokens_base_2": E18}                      # gate (d) B item 7: 2 decimals compact
QUALIFYING = ("mint", "upgrade", "set_oracle", "seize")          # DET-70 (tree.QUALIFYING)


class Formatter:
    """DET-89: `format(value, unit, decimals)` - the page's only number formatter,
    in two forms (R-B11.6)."""

    def __init__(self, rule: dict, compact: dict, value_scale: int = 1):
        self.rule, self.c, self.value_scale = rule, compact, value_scale

    @staticmethod
    def _q(v: Decimal, dp: int) -> Decimal:
        return v.quantize(Decimal(1).scaleb(-dp), rounding=ROUND_HALF_UP)

    def __call__(self, value: Any, unit: str, denominator: str | None = None,
                 compact: bool = False) -> str:
        with localcontext() as ctx:          # exact division for 78-digit sentinels
            ctx.prec = 120
            return self._format(value, unit, denominator, compact)

    def _amount_of(self, value: Any, unit: str) -> Decimal:
        if unit == "base_units":
            return Decimal(value) / E18
        if unit == "value_scale_units":
            return Decimal(value) / Decimal(self.value_scale)
        return Decimal(str(value))

    def _full_amount(self, amt: Decimal) -> str:
        a = abs(amt)
        if a >= 1000:
            return f"{self._q(amt, self.rule['usd_ge_1k_decimals']):,}"
        if a < 1:
            return f"{self._q(amt, self.rule['token_amount_lt_1_decimals'])}"
        return f"{self._q(amt, 2)}"

    def _compact_amount(self, amt: Decimal, dp: int | None = None) -> str:
        sign = "-" if amt < 0 else ""
        a = abs(amt)
        pre = self.c["currency_prefix"]
        for base, suf in self.c["suffixes"]:
            if a >= base:
                q = self.c["suffixed_decimals"] if dp is None else dp
                return f"{sign}{pre}{self._q(a / Decimal(base), q)}{suf}"
        dp = self.c["below_1k_decimals"] if a >= 1 else self.c["below_1_decimals"]
        return f"{sign}{pre}{self._q(a, dp)}"

    def _format(self, value: Any, unit: str, denominator: str | None, compact: bool) -> str:
        if value is None or unit == "null":
            return "—"
        if unit in NUMERIC:
            try:
                if Decimal(str(value)) == 0:
                    # ruling 2 on the fifth live run (R-B11.6 refined): an amount's compact
                    # zero carries the currency prefix; other units keep "0"
                    return (self.c["currency_prefix"] + self.rule["zero"]
                            if compact and unit in AMOUNTS else self.rule["zero"])
            except ArithmeticError:
                return str(value)
        if unit in TOKEN_UNITS:
            amt = Decimal(str(value)) / TOKEN_UNITS[unit]
            dp = 2 if unit == "tokens_base_2" else None
            return (self._compact_amount(amt, dp).replace(self.c["currency_prefix"], "", 1)
                    if compact else self._full_amount(amt))
        if unit == "hours":                        # gate (d) B item 3: a delay in hours
            n = int(value)
            return f"{n // 3600} hours" if n % 3600 == 0 else f"{n} seconds"
        if unit in ("utc_second", "plain_date"):   # gate 11 (viii): a time in plain form
            when = (_dt.datetime.fromtimestamp(int(value), _dt.UTC)
                    if str(value).isdigit() else
                    _dt.datetime.fromisoformat(str(value).replace("Z", "+00:00")))
            day = f"{when.day} {when:%B %Y}"
            return day if unit == "plain_date" else f"{day}, {when:%H:%M:%S} UTC"
        if unit in AMOUNTS:
            if unit == "usd_whole" and not compact:
                return f"{int(value):,}"
            try:
                amt = self._amount_of(value, unit)
            except ArithmeticError:
                return str(value)
            return self._compact_amount(amt) if compact else self._full_amount(amt)
        if unit == "ratio":
            v = Decimal(str(value))
            if denominator:
                dp = (self.c["percent_decimals"] if compact
                      else self.rule["ratio_as_percent_decimals"])
                floor = Decimal(1).scaleb(-dp)
                if abs(v * 100) < floor / 2:
                    return f"< {floor}%"
                return f"{self._q(v * 100, dp)}%"
            return f"{self._q(v, 2 if compact else 4)}"
        if unit == "bps":
            return f"{self._q(Decimal(value) / 100, 2)}%"
        if unit == "seconds":                      # B-13 ruling H: durations in words
            n = int(value)
            if n and n % 86400 == 0:
                d = n // 86400
                return f"{d} day" if d == 1 else f"{d} days"
            if n and n % 3600 == 0:
                h = n // 3600
                return f"{h} hour" if h == 1 else f"{h} hours"
            return f"{n:,} s"
        if unit == "decimal8":                     # P-10.10 r7: an 8-dp feed answer
            return f"{Decimal(int(value)) / Decimal(10) ** 8}"
        if unit == "price":                        # B-13 ruling E: a target price, 2 dp
            return f"{self._q(Decimal(str(value)), 2)}"
        if unit == "days":
            return f"{self._q(Decimal(str(value)), 1)} days"   # run 8 ruling 3 (R-B11.6)
        if unit == "count":
            return f"{int(value):,}"
        if unit == "unix_s":
            return _dt.datetime.fromtimestamp(int(value), _dt.UTC).strftime("%Y-%m-%d %H:%M UTC")
        if unit == "block":
            return str(int(value))
        if unit == "hash":
            return str(value)[:8]
        if unit == "address":
            s = str(value)
            return f"{s[:8]}…{s[-4:]}" if re.fullmatch(r"0x[0-9a-f]{40}", s) else s
        if unit == "list":                         # B-13 ruling F: short addresses
            if isinstance(value, list):
                return ", ".join(self._format(x, "address", None, compact)
                                 if isinstance(x, str) and re.fullmatch(r"0x[0-9a-f]{40}", x)
                                 else str(x) for x in value)
            return str(value)
        if unit == "literal" and str(value) in self.rule.get("buckets", {}):
            return self.rule["buckets"][str(value)]    # B-13 ruling H: "1–7 days"
        if unit == "boolean":
            return "yes" if value else "no"
        return str(value)


def infer_unit(v: Any) -> str:
    from factory.report.table import _unit_of
    return _unit_of(v)


def structural_zero(rows: dict) -> tuple[bool, str | None]:
    """R-B11.1(c) / R-B11.4's branch. It keys on a `stress.structural_zero`
    flag and reason row; no artifact carries a Member-1 structural-zero flag
    today (the only structural flag is DET-43's Member-2 insulation), so the flag
    reads unset until a ruling names its source."""
    flag = rows.get("stress.structural_zero.flag")
    reason = rows.get("stress.structural_zero.reason")
    return (bool(flag and flag["value"]), reason["value"] if reason else None)


def join_words(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def admin_rows(rows: dict) -> list[dict]:
    out = []
    for fid, r in rows.items():
        if fid.startswith("admin.") and fid.endswith(".holder_type"):
            p = fid[:-len(".holder_type")]
            out.append({"power": fid.split(".")[1], "prefix": p, "holder_type": r["value"],
                        "bucket": rows[p + ".delay_bucket"]["value"],
                        "veto": rows[p + ".veto_address"]["value"],
                        "scope": rows[p + ".scope"]["value"],
                        "upgradeability": rows[p + ".upgradeability"]["value"]})
    return out


def shared_admin_reads(rows: dict) -> list[str]:
    """Gate 7 B (Amin, P-11.13): when every admin row rests on the same evidence reads, one
    row's read ids, to be printed once below the table; else none."""
    lists: dict[str, list] = {}
    for f, r in rows.items():
        if f.startswith("admin.") and ".reads." in f:
            prefix, key = f.split(".reads.", 1)
            lists.setdefault(prefix, []).append((key, str(r["value"])))
    powers = [a["prefix"] for a in admin_rows(rows)]
    if len(powers) < 2 or set(lists) != set(powers) or \
            len({tuple(sorted(v)) for v in lists.values()}) != 1:
        return []
    return [f for f in rows if f.startswith(powers[0] + ".reads.")]


def governance_sentence(rows: dict, w: dict) -> str:
    """DET-70's banner in words (R-B11.6): the qualifying held powers grouped by
    (holder, delay)."""
    held = [a for a in admin_rows(rows) if a["power"] in QUALIFYING and a["holder_type"] != "none"]
    if not held:
        return w["governance"]["immutable"]
    groups: dict[tuple, list[str]] = {}
    for a in held:
        groups.setdefault((a["holder_type"], a["bucket"]), []).append(w["powers"][a["power"]])
    parts = [f"{w['holders'][h]} can change {join_words(p)} {w['delays'][b or 'none']}"
             for (h, b), p in groups.items()]
    s = "; ".join(parts) + "."
    return s[0].upper() + s[1:]


def power_sentences(rows: dict, w: dict) -> list[str]:
    rs = admin_rows(rows)
    if all(a["holder_type"] == "none" for a in rs):
        return [w["governance"]["all_none"]]
    out = []
    for a in rs:
        gsm = any(k.startswith(a["prefix"] + ".reads.SWAP_FREEZER_ROLE") for k in rows)
        name = w["powers"]["gsm_freeze"] if gsm else w["powers"][a["power"]]
        if a["holder_type"] == "none":
            out.append(f"{name[0].upper()}{name[1:]}: {w['holders']['none']}.")
            continue
        veto = f"; {w['governance']['veto']}" if a["veto"] else ""
        who = w["holders"][a["holder_type"]]
        if f"{a['prefix']}.signers.threshold" in rows:                       # P-11.22
            note = w["signers_note"].format(
                threshold=rows[f"{a['prefix']}.signers.threshold"]["value"],
                count=rows[f"{a['prefix']}.signers.count"]["value"])
            who = f"{who} ({note})"
        out.append(f"{name[0].upper()}{name[1:]}: {who}, "
                   f"{w['delays'][a['bucket'] or 'none']}{veto}.")
    return out


def _days(v: Any) -> str:
    return str(Decimal(str(v)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _days_words(v: Any) -> str:
    d = _days(v)
    return f"{d} day" if d == "1" else f"{d} days"


def pills(rows: dict, rec: dict, tnames: dict, w: dict, v=None) -> list[tuple[str, str]]:
    """(colour, text) for freshness, governance delay and flags (R-B11.1(b)).
    NAMED DEFAULT: freshness green to 30 days, amber to 92 (DET-74's class-I
    staleness limit), red beyond; governance red at under a day, amber otherwise,
    green when immutable; flags amber at Level 1, red at Level 2 or 3."""
    p = w["pills"]
    from factory.rubric import T28_WITHHELD_TITLE, t28_withheld_only
    if t28_withheld_only(rec.get("triggers", [])):                       # A-79
        tnames = {**tnames, "T-28": (T28_WITHHELD_TITLE, tnames["T-28"][1])}
    worst = rows.get("verif.staleness.worst.days")
    avg = rows.get("verif.staleness.weighted_days")
    if avg and avg["value"] is not None and worst:
        d = Decimal(str(worst["value"]))
        colour = "green" if d <= p["fresh_days"] else "amber" if d <= p["stale_days"] else "red"
        # B-11c (DET-18, DET-89): every figure in the pill through `fmt`, and the worst
        # node's weight beside its days.
        # Ruled (i), P-8.10: at zero the formatter prints its bare zero; the pill prints the
        # wording's zero with its unit, "0 days" (DET-18), as template text (DET-89 (iii))
        def days(fid: str) -> str:
            return p["freshness_zero"] if Decimal(str(rows[fid]["value"])) == 0 else v(fid)
        fresh = (colour, p["freshness"].format(
            avg=days("verif.staleness.weighted_days"),
            worst=rows["verif.staleness.worst.symbol"]["value"],
            days=days("verif.staleness.worst.days"), share=v("verif.staleness.worst.share")))
    else:
        fresh = ("green", p["freshness_none"])
    held = [a for a in admin_rows(rows) if a["power"] in QUALIFYING and a["holder_type"] != "none"]
    if not held:
        gov = ("green", p["governance_immutable"])
    else:
        buckets = {a["bucket"] or "none" for a in held}
        shortest = next(b for b in ("none", "<24h", "1–7d", ">7d") if b in buckets)
        gov = ("red" if shortest in ("none", "<24h") else "amber",
               p["governance"].format(delay=w["delay_short"][shortest]))
    # B-12: one entry per trigger on the flags line - T-28 names each failed check in
    # the record, the line names the category once.
    trig = list({t["trigger"]: t for t in rec.get("triggers", [])}.values())
    if not trig:
        flag = ("green", p["flags_none"])
    else:
        lvl = max(t["level"] for t in trig)
        # B-11c (DET-89): a trigger whose rubric name carries a figure reads its own
        # table value through `fmt` instead (`trigger_pill` in wording.toml).
        tp = w.get("trigger_pill", {})
        names = join_words([
            re.sub(r"\{([a-z0-9_.]+)\}", lambda m: v(m.group(1)), tp[t["trigger"]])
            if t["trigger"] in tp else tnames.get(t["trigger"], (t["trigger"], ""))[0]
            for t in trig])
        flag = ("red" if lvl >= 2 else "amber", p["flags"].format(n=len(trig), names=names))
    return [fresh, gov, flag]


ADDR_KEY = re.compile(r"^0x[0-9a-f]{40}$")


def m4_tables(nested: dict, leaf, w: dict) -> dict:
    """R-B11.12: an m4 map renders as a table - one row per map key (a keeper,
    a GSM, a facilitator, a pool), one column per sub-key - never as
    "key · address · subkey" rows. `leaf(x)` formats a leaf and returns
    `(text, title)`. Scalars form their own two-column table."""
    labels = w["labels"]
    maps_w = w.get("m4_maps", {})
    cols_w = w.get("m4_columns", {})
    scalars, maps = [], []
    for k in sorted(nested):
        val = nested[k]
        if not isinstance(val, dict):
            text, title = leaf(val)
            scalars.append((labels.get(k, k.replace("_", " ")), text, title))
            continue
        keys = sorted(val)
        sub = sorted({s for kk in keys if isinstance(val[kk], dict) for s in val[kk]})
        columns = [cols_w.get(c, c.replace("_", " ")) for c in sub] if sub else \
            [labels.get(k, k.replace("_", " "))]
        rows = []
        for kk in keys:
            name = (f"{kk[:8]}…{kk[-4:]}" if ADDR_KEY.match(kk) else kk.replace("_", " "))
            if sub:
                # P-11.12: a count column also hands the formatter its sub-key
                cells = [("—", "") if c not in val[kk] else
                         leaf(val[kk][c], c) if c in COUNT_LEAVES else leaf(val[kk][c])
                         for c in sub]
            else:
                cells = [leaf(val[kk])]
            rows.append((name, kk, cells))
        maps.append({"title": maps_w.get(k, labels.get(k, k.replace("_", " "))),
                     "key_label": ("address" if all(ADDR_KEY.match(kk) for kk in keys)
                                   else "field"), "columns": columns,
                     "rows": rows})
    return {"scalars": scalars, "maps": maps}


def rows_nested(rows: dict, prefix: str) -> dict:
    """The `headline.m4.*` rows back into their map shape, leaves = field ids."""
    out: dict = {}
    for fid in rows:
        if not fid.startswith(prefix):
            continue
        parts = fid[len(prefix):].split(".")
        cur = out
        for part in parts[:-1]:
            cur = cur.setdefault(part, {})
        cur[parts[-1]] = fid
    return out


def environment(tpl: pathlib.Path) -> Environment:
    """The one Jinja2 environment: `StrictUndefined`, autoescape keyed on the real
    extensions (the templates end `.j2`). Shared by the report pages and the site
    pages (`factory.site`, Step 9)."""
    return Environment(loader=FileSystemLoader(str(tpl)),
                       autoescape=select_autoescape(["html", "j2"], default_for_string=True),
                       undefined=StrictUndefined, keep_trailing_newline=True)


def render_token(repo: pathlib.Path, token: str, doc: dict, grid: dict, man: dict, rec: dict,
                 bundle, stress, out: pathlib.Path) -> dict:
    """Render the three pages into `out` (B-11b: a staging directory under
    `out/rehearsal/`; the report stage copies it to `out/site/<token>/` only on a
    green S3). The stylesheet goes beside `out`, where `../style.css` finds it."""
    tpl = repo / "templates"
    mf = tomllib.loads((tpl / "manifest.toml").read_text(encoding="utf-8"))
    from factory.report.llm import token_wording
    w = token_wording(tomllib.loads((tpl / "wording.toml").read_text(encoding="utf-8")), token)
    rows = {r["field_id"]: r for r in doc["rows"]}
    fmt = Formatter(mf["display_rule"], mf["compact"], int(rows["tree.root.value_scale"]["value"]))

    def v(fid: str) -> str:
        r = rows[fid]
        return fmt(r["value"], r["unit"], r["denominator"])

    def c(fid: str) -> str:
        r = rows[fid]
        return fmt(r["value"], r["unit"], r["denominator"], compact=True)

    def raw(fid: str) -> Any:
        return rows[fid]["value"] if fid in rows else None

    def ids(prefix: str) -> list[str]:
        return [f for f in rows if f.startswith(prefix)]

    def label(key: str) -> str:
        return w["labels"].get(key, key.replace("_", " "))

    cells = {x["id"]: x for x in grid["cells"]}
    rubric = (repo / "docs/context/rubic_v1.md").read_bytes().replace(b"\r\n", b"\n").decode()
    from factory.rubric import trigger_table
    tnames = {k: (x["name"], x["section"]) for k, x in trigger_table(rubric).items()}
    log = rec.get("log") or {"flags": {}, "banner": None}
    sz_flag, sz_reason = structural_zero(rows)

    # ---- the tree diagram (R-B11.3) --------------------------------------------------
    n_fam = len([f for f in ids("supply.family.") if f.endswith(".family")])
    root_lines = [f"{label('supply')} {c('supply.supply_ruled')}",
                  f"{label('originated')} {c('supply.origination_sum')} · "
                  f"{label('residual')} {c('supply.residual')}"
                  + (f" — {n_fam} {label('named_causes')}" if n_fam else "")]
    side = None
    if "supply.off_mainnet.share" in rows:
        side = w["tree"]["off_mainnet"].format(share=v("supply.off_mainnet.share"))
    node_bar = w["tree"]["node_bar"]                  # ruling 3: one map, page and table
    bar_ids = [(b, tuple(k for k, v in node_bar.items() if v == b)) for b in w["tree"]["bars"]]
    bars, columns = [], []
    for name, labels in bar_ids:
        bars.append((w["tree"]["bars"][name], Decimal(str(raw(f"verif.bar.{name}"))),
                     v(f"verif.bar.{name}")))
        col = []
        for f in ids("tree.node."):
            if not f.endswith(".label") or raw(f) not in labels:
                continue
            a = f.split(".")[2]
            pill = None
            if raw(f) == "recurses_truncated":
                pill = w["tree"]["truncated_pill"]
            elif f"verif.staleness.{a}.staleness_days" in rows:
                d = f"verif.staleness.{a}.staleness_days"
                pill = (w["tree"]["days_pill_zero"] if Decimal(str(raw(d))) == 0
                        else w["tree"]["days_pill"].format(days=v(d)))
            col.append((raw(f"tree.node.{a}.symbol"), v(f"tree.node.{a}.share"), pill))
        columns.append(col)
    tree_svg = svg.tree_diagram(root_lines, side, bars, columns, w["tree"]["caption"])
    scope = w["scope"].get(token, w["scope"]["default"])

    def tip(key: str) -> Markup:
        """R-B11.10: a keyboard-focusable "?" with a CSS tooltip; text from wording."""
        text = w["tips"][key].format(token=token, block=v("header.run_block"), scope=scope)
        return Markup('<span class="tip" tabindex="0" role="button" aria-label="{}">?'
                      '<span class="tip-text" role="tooltip">{}</span></span>').format(
                          escape(text), escape(text))

    # ---- charts and the exit grid (R-B11.4) --------------------------------------------
    shocks = ["20", "35", "50", "70"]
    chart_a = None
    if not sz_flag:
        top_a = max(shocks, key=lambda s: Decimal(raw(f"panel.M1-s{s}-d0-lp0.m2.bad_debt")))
        chart_a = svg.line_chart(
            [(fmt(cells[f"M1-s{s}-d0-lp0"]["shock"], "ratio", "shock"),
              Decimal(raw(f"panel.M1-s{s}-d0-lp0.m2.bad_debt")),
              c(f"panel.M1-s{s}-d0-lp0.m2.bad_debt")) for s in shocks],
            w["charts"]["a_title"], w["charts"]["a_axis"], w["charts"]["a_y"],
            [(Decimal(0), fmt(0, "base_units", compact=True)),
             (Decimal(raw(f"panel.M1-s{top_a}-d0-lp0.m2.bad_debt")),
              c(f"panel.M1-s{top_a}-d0-lp0.m2.bad_debt"))])
    curve = [(v(f"exit.curve.s{p}.s"), Decimal(raw(f"exit.curve.s{p}.pool_depth")),
              Decimal(raw(f"exit.curve.s{p}.gsm_contribution")), c(f"exit.curve.s{p}.total"))
             for p in ("0.005", "0.01", "0.02", "0.05")]
    chart_b = svg.stacked_columns(curve, w["charts"]["b_title"],
                                  (w["charts"]["b_pool"], w["charts"]["b_gsm"]),
                                  w["charts"]["b_x"], w["charts"]["b_y"],
                                  [(Decimal(0), fmt(0, "base_units", compact=True)),
                                   (Decimal(raw("exit.curve.s0.05.total")),
                                    c("exit.curve.s0.05.total"))])
    collapse = None
    if token == "GHO" and "M2-t0.93-lp0" in cells:
        m2 = cells["M2-t0.93-lp0"]["m3"]["exit_depth"]
        collapse = svg.two_bars(
            (w["charts"]["collapse_a"], Decimal(raw("headline.m3.exit_depth")),
             c("headline.m3.exit_depth")),
            (w["charts"]["collapse_b"], Decimal(m2), fmt(m2, "base_units", compact=True)),
            w["charts"]["collapse_title"])
    grid_rows = []
    for s in shocks:
        line = []
        for lp in ("0", "30", "60"):
            fid = f"panel.M1-s{s}-d0-lp{lp}.m3.ratio"
            val = raw(fid)
            if val is None:
                line.append(("exhausted", w["grid"]["exhausted"], fid))
            else:
                d = Decimal(str(val))
                shade = ("s0" if d == 0 else "s1" if d < Decimal("0.001") else "s2"
                         if d < Decimal("0.1") else "s3" if d < 1 else "s4")
                line.append((shade, v(fid), fid))
        grid_rows.append((fmt(cells[f"M1-s{s}-d0-lp0"]["shock"], "ratio", "shock"), line))

    def reading(shock: str, lp: str) -> str:
        fid = f"panel.M1-s{shock}-d0-lp{lp}.m3.ratio"
        val = raw(fid)
        if val is None:
            return w["grid"]["reading_exhausted"]
        key = "reading_over" if Decimal(str(val)) >= 1 else "reading_within"
        return w["grid"][key].format(ratio=c(fid))

    grid_reading = w["grid"]["reading"].format(r50=reading("50", "0"), r70=reading("70", "0"),
                                               r70lp60=reading("70", "60"))

    # autoescape keyed on the real extensions: the templates end `.j2`, and B-11a's
    # `select_autoescape(["html"])` left escaping OFF (as-counted, B-11a′).
    headline_m4 = m4_tables(rows_nested(rows, "headline.m4."),
                            lambda fid, key=None: (v(fid), fid), w)

    def cell_m4(cell: dict) -> dict:
        return m4_tables(cell["m4"], lambda x, key=None: (
            fmt(x, "count" if key in COUNT_LEAVES else infer_unit(x)), ""), w)

    admin_shared = shared_admin_reads(rows)
    n_refs = len([f for f in ids("refpoint.") if f.endswith(".literal")])
    prose = rec.get("prose") or {}

    from factory.report.llm import declared_slots
    declared = declared_slots(mf, "cdp")

    def slot(name: str) -> Markup:
        """B-13: a generated slot renders as its own `prose-slot` block, paragraph per
        blank-line break (DET-80's boundary); an unfilled slot keeps its placeholder.
        A-62: a slot the archetype does not declare prints nothing."""
        if name not in declared:
            return Markup("")
        text = (prose.get(name) or "").strip()
        if not text and name in (rec.get("slots_missing") or []):        # A-25
            return Markup('<div class="slot-missing" data-slot="{}"><p>{}</p></div>').format(
                name, w["slot_missing"])
        if not text:
            return Markup('<div class="slot">{}</div>').format(f"[slot: {name} — pending B-13]")
        paras = [x.strip() for x in re.split(r"\n\s*\n", text) if x.strip()]
        return Markup('<div class="prose-slot" data-slot="{}">{}</div>').format(
            name, Markup("").join(Markup("<p>{}</p>").format(x) for x in paras))
    env = environment(tpl)
    env.filters["fmt"] = fmt
    ctx = dict(token=token, rows=rows, v=v, c=c, raw=raw, ids=ids, label=label, cells=cells,
               grid=grid, doc=doc, man=man, rec=rec, w=w, tnames=tnames, log=log,
               tree_svg=tree_svg, chart_a=chart_a, chart_b=chart_b, collapse=collapse,
               grid_rows=grid_rows, grid_reading=grid_reading, infer_unit=infer_unit, fmt=fmt,
               sz_flag=sz_flag, sz_reason=sz_reason,
               pills=pills(rows, rec, tnames, w, v), governance=governance_sentence(rows, w),
               power_sentences=power_sentences(rows, w), tip=tip,
               headline_m4=headline_m4, cell_m4=cell_m4, n_refs=n_refs,
               admin_shared=admin_shared, slot=slot)
    (out / "data").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(tpl / "style.css", out.parent / "style.css")
    files = {}
    for name in ("index", "appendix"):
        html = env.get_template(f"{name}.html.j2").render(**ctx)
        (out / f"{name}.html").write_text(html, encoding="utf-8", newline="")
        files[name] = out / f"{name}.html"
    from factory.spotcheck import stress_sheet_text
    ver = tomllib.loads((repo / "config/verifications.toml").read_text(encoding="utf-8"))
    vrow = next((x for x in ver.get("verification", [])
                 if x["artifact_hash"] == stress.header.stress_hash), None)
    html = env.get_template("verify.html.j2").render(
        **ctx, sheet=stress_sheet_text(bundle, stress, repo), vrow=vrow)
    (out / "verify.html").write_text(html, encoding="utf-8", newline="")
    files["verify"] = out / "verify.html"
    blk = doc["run_block"]
    for nm, obj in (("table.json", doc), ("grid.json", grid), ("manifest.json", man),
                    (f"evaluation-{blk}.json", rec)):
        (out / "data" / nm).write_text(json.dumps(obj, sort_keys=True, indent=1,
                                                  ensure_ascii=False) + "\n",
                                       encoding="utf-8", newline="")
    return files



# ---- archetype #2 (P-10.10) ----------------------------------------------------------
QUALIFYING_SYNTHETIC = (*QUALIFYING, "set_parameters")              # A-51 (memo #2 §13)
ANALYST_TAG = re.compile(r"\[ANALYST-SUPPLIED (\d{4}-\d{2}-\d{2}): (.*?)\]", re.S)


def provenance_form(text: str, w: dict) -> str:
    """Ruling 1 (P-10.10, A-30): an `[ANALYST-SUPPLIED <date>: <content>]` tag renders as
    its content followed by the page's analyst-supplied provenance form, "(analyst-supplied
    <date>)"; the content carries its own source. The marker never reaches the page."""
    from factory.tags import AGENT_TAG
    text = AGENT_TAG.sub(                      # A-58: the agent marker, content then its provenance
        lambda m: f"{m['value']} " + w["rubric"]["agent_tag_date"].format(
            date=m["date"], url=m["url"], asof=m["asof"]), text)
    return ANALYST_TAG.sub(
        lambda m: f"{m.group(2)} {w['rubric']['tag_date'].format(date=m.group(1))}", text)


def _governance(rows: dict, w: dict, qualifying: tuple) -> str:
    held = [a for a in admin_rows(rows) if a["power"] in qualifying and a["holder_type"] != "none"]
    if not held:
        return w["governance"]["immutable"]
    groups: dict[tuple, list[str]] = {}
    for a in held:
        groups.setdefault((a["holder_type"], a["bucket"]), []).append(a["power"])
    parts = []
    for (h, b), ps in groups.items():
        change = [w["powers"][p] for p in ps if p != "seize"]
        verbs = ([f"change {join_words(change)}"] if change else []) + \
            ([w["synthetic"]["seize_verb"]] if "seize" in ps else [])
        parts.append(f"{w['holders'][h]} can {join_words(verbs)} {w['delays'][b or 'none']}")
    s = "; ".join(parts) + "."
    return s[0].upper() + s[1:]


def _role_holders(rows: dict, power: str) -> list[dict]:
    """(4): every holder of the role behind `power`, a Safe's threshold beside it."""
    out, i = [], 0
    while f"admin.role.{power}.{i}.holder" in rows:
        p = f"admin.role.{power}.{i}"
        th = rows.get(f"{p}.safe_threshold")
        out.append({"fid": f"{p}.holder", "address": rows[f"{p}.holder"]["value"],
                    "safe": th is not None,
                    "threshold": th["value"] if th else None,
                    "owners": len(rows[f"{p}.safe_owners"]["value"]) if th else None})
        i += 1
    return out


def _power_sentences_synthetic(rows: dict, w: dict) -> list[str]:
    """(4): one bullet per power; a power held through a role names every holder, counted."""
    sw = w["synthetic"]
    out = []
    for a in admin_rows(rows):
        name = w["powers"][a["power"]]
        name = name[0].upper() + name[1:]
        hs = _role_holders(rows, a["power"])
        if a["holder_type"] == "none":
            out.append(f"{name}: {w['holders']['none']}.")
            continue
        if hs:
            keys = sum(1 for h in hs if not h["safe"])
            safes = len(hs) - keys
            who = join_words(([sw["n_keys"].format(n=keys) if keys != 1 else sw["one_key"]]
                              if keys else []) +
                             ([sw["n_safes"].format(n=safes) if safes != 1 else sw["one_safe"]]
                              if safes else []))
        else:
            who = w["holders"][a["holder_type"]]
        out.append(f"{name}: {who}, {w['delays'][a['bucket'] or 'none']}.")
    return out


def render_synthetic(repo: pathlib.Path, token: str, doc: dict, grid: dict, man: dict,
                     rec: dict, bundle, stress, out: pathlib.Path) -> dict:
    """The archetype-#2 page set: the same two layers, the same formatter and the same
    tree diagram as `render_token`; the stress section is memo #2's three rows."""
    tpl = repo / "templates"
    mf = tomllib.loads((tpl / "manifest.toml").read_text(encoding="utf-8"))
    w = tomllib.loads((tpl / "wording.toml").read_text(encoding="utf-8"))
    sw = w["synthetic"]
    w = {**w, "powers": {**w["powers"], **sw["powers"]},         # Q12's power names
         "trigger_pill": {**w.get("trigger_pill", {}), **sw["trigger_pill"]}}
    rows = {r["field_id"]: r for r in doc["rows"]}
    fmt = Formatter(mf["display_rule"], mf["compact"], int(rows["tree.root.value_scale"]["value"]))

    def v(fid: str) -> str:
        r = rows[fid]
        return fmt(r["value"], r["unit"], r["denominator"])

    def c(fid: str) -> str:
        r = rows[fid]
        return fmt(r["value"], r["unit"], r["denominator"], compact=True)

    def raw(fid: str) -> Any:
        return rows[fid]["value"] if fid in rows else None

    def ids(prefix: str) -> list[str]:
        return [f for f in rows if f.startswith(prefix)]

    rubric = (repo / "docs/context/rubic_v1.md").read_bytes().replace(b"\r\n", b"\n").decode()
    from factory.rubric import trigger_table
    tnames = {k: (x["name"], x["section"]) for k, x in trigger_table(rubric).items()}
    log = rec.get("log") or {"flags": {}, "banner": None}

    # ---- the tree diagram: 0 / 0 / 100 over the six categories ------------------------
    # (3): the note wraps inside the 420-px root box
    import textwrap
    root_lines = [f"{w['labels'].get('supply', 'supply')} {c('supply.supply_ruled')}",
                  *textwrap.wrap(sw["backing_pair"].format(
                      status=c("tree.root.status_backing"), root=c("tree.root.backing_value"),
                      diff=c("tree.root.backing_difference")), sw["root_wrap"])]
    node_bar = w["tree"]["node_bar"]
    bars, columns = [], []
    for name in w["tree"]["bars"]:
        labels = tuple(k for k, x in node_bar.items() if x == name)
        bars.append((w["tree"]["bars"][name], Decimal(str(raw(f"verif.bar.{name}"))),
                     v(f"verif.bar.{name}")))
        col = []
        for f in ids("tree.node."):
            if not f.endswith(".label") or raw(f) not in labels:
                continue
            s = f.split(".")[2]
            pill = None
            if raw(f) == "recurses_truncated":
                pill = w["tree"]["truncated_pill"]
            elif f"verif.staleness.{s}.staleness_days" in rows:
                d = f"verif.staleness.{s}.staleness_days"
                pill = (w["tree"]["days_pill_zero"] if Decimal(str(raw(d))) == 0
                        else w["tree"]["days_pill"].format(days=v(d)))
            col.append((raw(f"tree.node.{s}.symbol"), v(f"tree.node.{s}.share"), pill))
        columns.append(col)
    tree_svg = svg.tree_diagram(root_lines, None, bars, columns, w["tree"]["caption"])

    def tip(key: str) -> Markup:
        text = sw["tips"].get(key, w["tips"].get(key, "")).format(
            token=token, block=v("header.run_block"), scope="")
        return Markup('<span class="tip" tabindex="0" role="button" aria-label="{}">?'
                      '<span class="tip-text" role="tooltip">{}</span></span>').format(
                          escape(text), escape(text))

    curve = [(v(f"exit.curve.s{p}.s"), Decimal(raw(f"exit.curve.s{p}.total")), Decimal(0),
              c(f"exit.curve.s{p}.total")) for p in ("0.005", "0.01", "0.02", "0.05")]
    chart_b = svg.stacked_columns(curve, w["charts"]["b_title"],
                                  (w["charts"]["b_pool"], w["charts"]["b_gsm"]),
                                  w["charts"]["b_x"], w["charts"]["b_y"],
                                  [(Decimal(0), fmt(0, "base_units", compact=True)),
                                   (Decimal(raw("exit.curve.s0.05.total")),
                                    c("exit.curve.s0.05.total"))])
    prose = rec.get("prose") or {}

    def slot(name: str) -> Markup:
        text = (prose.get(name) or "").strip()
        if not text and name in (rec.get("slots_missing") or []):        # A-25
            return Markup('<div class="slot-missing" data-slot="{}"><p>{}</p></div>').format(
                name, w["slot_missing"])
        if not text:
            return Markup('<div class="slot">{}</div>').format(f"[slot: {name} — pending B-13]")
        paras = [x.strip() for x in re.split(r"\n\s*\n", text) if x.strip()]
        return Markup('<div class="prose-slot" data-slot="{}">{}</div>').format(
            name, Markup("").join(Markup("<p>{}</p>").format(x) for x in paras))

    cells = [raw(f"stress.headline.{k}") for k in ("row1", "row2", "row2_beside", "row3")]
    env = environment(tpl)
    env.filters["fmt"] = fmt
    held = [a for a in admin_rows(rows) if a["power"] in QUALIFYING_SYNTHETIC
            and a["holder_type"] != "none"]
    shortest = next((b for b in ("none", "<24h", "1–7d", ">7d")
                     if b in {a["bucket"] or "none" for a in held}), None)
    pl = pills(rows, rec, tnames, w, v)
    if shortest:                                   # A-51's qualifying set on the pill
        pl[1] = ("red" if shortest in ("none", "<24h") else "amber",
                 w["pills"]["governance"].format(delay=w["delay_short"][shortest]))
    ctx = dict(token=token, rows=rows, v=v, c=c, raw=raw, ids=ids, cells=cells, grid=grid,
               doc=doc, man=man, rec=rec, w=w, sw=sw, tnames=tnames, log=log,
               tree_svg=tree_svg, chart_b=chart_b, fmt=fmt, pills=pl,
               governance=_governance(rows, w, QUALIFYING_SYNTHETIC),
               power_sentences=_power_sentences_synthetic(rows, w), tip=tip, slot=slot,
               role_holders=lambda p: _role_holders(rows, p),
               provenance=lambda s: provenance_form(s, w))
    (out / "data").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(tpl / "style.css", out.parent / "style.css")
    files = {}
    for name in ("index", "appendix"):
        html = env.get_template(f"{name}_synthetic.html.j2").render(**ctx)
        (out / f"{name}.html").write_text(html, encoding="utf-8", newline="")
        files[name] = out / f"{name}.html"
    from factory.spotcheck import spotcheck_usde_text, stress_sheet_text_synthetic
    ver = tomllib.loads((repo / "config/verifications.toml").read_text(encoding="utf-8"))
    vrow = next((x for x in ver.get("verification", [])
                 if x["artifact_hash"] == stress.header.stress_hash), None)
    html = env.get_template("verify_synthetic.html.j2").render(
        **ctx, sheet=spotcheck_usde_text(bundle),
        stress_sheet=stress_sheet_text_synthetic(bundle, stress), vrow=vrow)
    (out / "verify.html").write_text(html, encoding="utf-8", newline="")
    files["verify"] = out / "verify.html"
    blk = doc["run_block"]
    for nm, obj in (("table.json", doc), ("grid.json", grid), ("manifest.json", man),
                    (f"evaluation-{blk}.json", rec)):
        (out / "data" / nm).write_text(json.dumps(obj, sort_keys=True, indent=1,
                                                  ensure_ascii=False) + "\n",
                                       encoding="utf-8", newline="")
    return files


# ---- archetype #3 (Step 12) ----------------------------------------------------------


def render_reserve(repo: pathlib.Path, token: str, doc: dict, grid: dict, man: dict,
                   rec: dict, bundle, stress, out: pathlib.Path) -> dict:
    """The archetype-#3 page set: the same two layers, the same formatter and the same
    tree diagram; the stress section is memo #3's three rows."""
    tpl = repo / "templates"
    mf = tomllib.loads((tpl / "manifest.toml").read_text(encoding="utf-8"))
    w = tomllib.loads((tpl / "wording.toml").read_text(encoding="utf-8"))
    sw = w["reserve"]
    over = w.get(f"reserve_{token}", {})        # P-14.06: a token's own wording, overlaid
    sw = {k: ({**sw[k], **over[k]} if isinstance(sw.get(k), dict) and isinstance(over.get(k), dict)
              else over.get(k, sw.get(k))) for k in {*sw, *over}}
    w = {**w, "powers": {**w["powers"], **sw["powers"]}}
    from factory import reserve_profile as _rp
    tokens_row = f"exam.{_rp.profile(token)['tokens_key']}"
    own = (tpl / f"index_reserve_{token.lower()}.html.j2").exists()
    suffix = f"_{token.lower()}" if own else ""
    rows = {r["field_id"]: r for r in doc["rows"]}
    fmt = Formatter(mf["display_rule"], mf["compact"],
                    int(rows["tree.root.value_scale"]["value"]))

    def v(fid: str) -> str:
        r = rows[fid]
        return fmt(r["value"], r["unit"], r["denominator"])

    def c(fid: str) -> str:
        r = rows[fid]
        return fmt(r["value"], r["unit"], r["denominator"], compact=True)

    def raw(fid: str) -> Any:
        return rows[fid]["value"] if fid in rows else None

    def ids(prefix: str) -> list[str]:
        return [f for f in rows if f.startswith(prefix)]

    def shown(fid: str) -> str:
        """Gate 11 (ix): one rounding per figure - a ratio prints in the two-decimal form
        everywhere, except the bar and node shares, whose one-decimal form DET-14(d) and
        DET-18 fix."""
        if rows[fid]["unit"] == "ratio" and not fid.startswith(
                ("tree.node.", "verif.bar.", "verif.truncated", "verif.staleness")):
            return c(fid)
        return v(fid)

    def label(fid: str) -> str:
        return sw["row_labels"].get(fid, rows[fid]["label"])

    def ratio1(cid: str) -> str:
        """A-15: a row-1 cell at zero depth is rendered as infinity, with its literal."""
        fid = f"cell.{cid}.depeg_pressure_ratio"
        return sw["row1_infinity"] if raw(fid) is None else c(fid)

    rubric = (repo / "docs/context/rubic_v1.md").read_bytes().replace(b"\r\n", b"\n").decode()
    from factory.rubric import trigger_table
    tnames = {k: (x["name"], x["section"]) for k, x in trigger_table(rubric).items()}
    log = rec.get("log") or {"flags": {}, "banner": None}

    # gate 11 (ii): the box carries the examination's own pair; the live supply is apart
    day = fmt(rows["exam.as_of"]["value"], "plain_date")
    root_lines = [sw["tree_exam_1"].format(reserves=c("tree.root.backing_value")),
                  sw["tree_exam_2"].format(tokens=c(tokens_row)),
                  sw["tree_exam_3"].format(date=day)]
    node_bar = w["tree"]["node_bar"]
    bars, columns = [], []
    for name in w["tree"]["bars"]:
        labels = tuple(k for k, x in node_bar.items() if x == name)
        bars.append((w["tree"]["bars"][name], Decimal(str(raw(f"verif.bar.{name}"))),
                     v(f"verif.bar.{name}")))
        col = []
        for f in ids("tree.node."):
            if not f.endswith(".label") or raw(f) not in labels:
                continue
            s = f.split(".")[2]
            pill = None
            if raw(f) == "recurses_truncated":
                pill = w["tree"]["truncated_pill"]
            elif f"verif.staleness.{s}.staleness_days" in rows:
                d = f"verif.staleness.{s}.staleness_days"
                pill = (w["tree"]["days_pill_zero"] if Decimal(str(raw(d))) == 0
                        else w["tree"]["days_pill"].format(days=v(d)))
            name_ = raw(f"tree.node.{s}.symbol")             # gate 11 (iii)
            col.append((sw["node_display"].get(name_, name_), v(f"tree.node.{s}.share"), pill))
        columns.append(col)
    tree_svg = svg.tree_diagram(root_lines, None, bars, columns, sw["tree_caption"],
                                per_column=max(len(x) for x in columns))   # no empty rows

    def tip(key: str) -> Markup:
        text = sw["tips"].get(key, w["tips"].get(key, "")).format(
            token=token, block=v("header.run_block"), scope="")
        return Markup('<span class="tip" tabindex="0" role="button" aria-label="{}">?'
                      '<span class="tip-text" role="tooltip">{}</span></span>').format(
                          escape(text), escape(text))

    curve = [(c(f"exit.curve.s{p}.s"), Decimal(raw(f"exit.curve.s{p}.total")), Decimal(0),
              c(f"exit.curve.s{p}.total")) for p in ("0.005", "0.01", "0.02", "0.05")]
    chart_b = svg.stacked_columns(curve, w["charts"]["b_title"],
                                  (w["charts"]["b_pool"], w["charts"]["b_gsm"]),
                                  w["charts"]["b_x"], sw["exit_y"],
                                  [(Decimal(0), fmt(0, "tokens_base", compact=True)),
                                   (Decimal(raw("exit.curve.s0.05.total")),
                                    c("exit.curve.s0.05.total"))])
    prose = rec.get("prose") or {}

    def slot(name: str) -> Markup:
        text = (prose.get(name) or "").strip()
        if not text and name in (rec.get("slots_missing") or []):        # A-25
            return Markup('<div class="slot-missing" data-slot="{}"><p>{}</p></div>').format(
                name, w["slot_missing"])
        if not text:
            return Markup('<div class="slot">{}</div>').format(f"[slot: {name} — pending B-13]")
        paras = [x.strip() for x in re.split(r"\n\s*\n", text) if x.strip()]
        return Markup('<div class="prose-slot" data-slot="{}">{}</div>').format(
            name, Markup("").join(Markup("<p>{}</p>").format(x) for x in paras))

    env = environment(tpl)
    env.filters["fmt"] = fmt
    qualifying = (*QUALIFYING, "set_parameters")                     # memo #3 §13
    held = [a for a in admin_rows(rows) if a["power"] in qualifying
            and a["holder_type"] != "none"]
    shortest = next((b for b in ("none", "<24h", "1–7d", ">7d")
                     if b in {a["bucket"] or "none" for a in held}), None)
    pl = pills(rows, rec, tnames, w, v)
    if shortest:                                             # gate 11 (iv), (v)
        pl[1] = ("red" if shortest in ("none", "<24h") else "amber",
                 sw["governance_pill"] if shortest == "none" else
                 w["pills"]["governance"].format(delay=w["delay_short"][shortest]))
    if "verif.staleness.worst.days" in rows:
        pl[0] = (pl[0][0], sw["exam_pill"].format(date=day, age=v("verif.staleness.worst.days")))
    # gate 11 (xii): row 3's line, from the examination's ratio and the three cells
    sens_points = [(Decimal(0), Decimal(raw("exam.reserve_ratio")), fmt(0, "ratio"),
                    c("exam.reserve_ratio"))]
    sens_points += [(Decimal(raw(f"cell.{x}.haircut")), Decimal(raw(f"cell.{x}.post_loss_ratio")),
                     c(f"cell.{x}.haircut"), c(f"cell.{x}.post_loss_ratio"))
                    for x in ("S3-h050", "S3-h100", "S3-h300")]
    # gate (d) B 1 (RLUSD): a break-even beyond the last cell is not drawn; the caption says so
    be = Decimal(raw("stress.input.break_even_haircut"))
    beyond = be > max(p[0] for p in sens_points)
    sens_chart = svg.sensitivity_line(
        sens_points,
        (Decimal(raw("exam.full_cover")),
         sw["sens_ref"].format(level=c("exam.full_cover"))),
        None if beyond else (be, sw["sens_breakeven"].format(
            fall=c("stress.input.break_even_haircut"))),
        sw["sens_title"], sw["sens_x"], sw["sens_y"])
    ctx = dict(token=token, rows=rows, v=v, c=c, d=shown, label=label, day=day,
               breakeven_beyond=beyond,
               sens_chart=sens_chart, raw=raw, ids=ids, ratio1=ratio1, grid=grid,
               doc=doc, man=man, rec=rec, w=w, sw=sw, tnames=tnames, log=log,
               tree_svg=tree_svg, chart_b=chart_b, fmt=fmt, pills=pl,
               admin_list=admin_rows(rows), qualifying=qualifying, tip=tip, slot=slot,
               provenance=lambda s: provenance_form(s, w))
    (out / "data").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(tpl / "style.css", out.parent / "style.css")
    files = {}
    for name in ("index", "appendix"):
        own_name = f"{name}_reserve{suffix}.html.j2"                 # a token's own page
        if not (tpl / own_name).exists():
            own_name = f"{name}_reserve.html.j2"
        html = env.get_template(own_name).render(**ctx)
        (out / f"{name}.html").write_text(html, encoding="utf-8", newline="")
        files[name] = out / f"{name}.html"
    from factory.spotcheck import (
        spotcheck_rlusd_text,
        spotcheck_usdtb_text,
        stress_sheet_text_reserve,
    )
    ver = tomllib.loads((repo / "config/verifications.toml").read_text(encoding="utf-8"))
    vrow = next((x for x in ver.get("verification", [])
                 if x["artifact_hash"] == stress.header.stress_hash), None)
    html = env.get_template("verify_reserve.html.j2").render(
        **ctx, sheet=(spotcheck_rlusd_text if token == "RLUSD" else spotcheck_usdtb_text)(bundle),
        stress_sheet=stress_sheet_text_reserve(bundle, stress), vrow=vrow)
    (out / "verify.html").write_text(html, encoding="utf-8", newline="")
    files["verify"] = out / "verify.html"
    blk = doc["run_block"]
    for nm, obj in (("table.json", doc), ("grid.json", grid), ("manifest.json", man),
                    (f"evaluation-{blk}.json", rec)):
        (out / "data" / nm).write_text(json.dumps(obj, sort_keys=True, indent=1,
                                                  ensure_ascii=False) + "\n",
                                       encoding="utf-8", newline="")
    return files


MAX_UINT = 2 ** 256 - 1


class BackstopStop(Exception):
    """The sheet's backstop state (intake-sheet-usds.md line 74) no longer holds."""


def backstop_holds(rows: dict) -> None:
    """P-13.09 (reviewer decision): the backstop line prints only while the reads give its
    state - no debt auction can start (`sump == hump == 2^256 - 1`) and the debt auction's
    gem is the chainlog's MKR; otherwise the report stage stops before rendering."""
    val = {k: rows[f"ledger.buffer.{k}"]["value"] for k in ("sump", "hump", "flop_gem", "mkr")}
    if not (int(val["sump"]) == int(val["hump"]) == MAX_UINT
            and str(val["flop_gem"]).lower() == str(val["mkr"]).lower()):
        raise BackstopStop(f"the backstop's state moved: {val}")


def render_balance(repo: pathlib.Path, token: str, doc: dict, grid: dict, man: dict,
                   rec: dict, bundle, stress, out: pathlib.Path) -> dict:
    """Step 13: the archetype-#4 page set (memo #4) - the same two layers, the same formatter
    and the same tree diagram; the stress section is memo #4 §6's four rows, each with its
    chart (gate (d) B). Reader names come from the wording tables and the bundle's own
    chainlog keys; every printed figure is a table row through `fmt`."""
    tpl = repo / "templates"
    mf = tomllib.loads((tpl / "manifest.toml").read_text(encoding="utf-8"))
    w = tomllib.loads((tpl / "wording.toml").read_text(encoding="utf-8"))
    sw = w["balance_sheet"]
    rows = {r["field_id"]: r for r in doc["rows"]}
    backstop_holds(rows)
    fmt = Formatter(mf["display_rule"], mf["compact"],
                    int(rows["tree.root.value_scale"]["value"]))

    def v(fid: str) -> str:
        r = rows[fid]
        return fmt(r["value"], r["unit"], r["denominator"])

    def c(fid: str) -> str:
        r = rows[fid]
        return fmt(r["value"], r["unit"], r["denominator"], compact=True)

    def raw(fid: str) -> Any:
        return rows[fid]["value"] if fid in rows else None

    def ids(prefix: str) -> list[str]:
        return [f for f in rows if f.startswith(prefix)]

    def shown(fid: str) -> str:
        """Gate (d) page check: one rounding per figure - a ratio prints in its two-decimal
        form everywhere except the bar and node shares (DET-14(d), DET-18)."""
        if rows[fid]["unit"] == "ratio" and not fid.startswith(
                ("tree.node.", "verif.bar.", "verif.truncated", "verif.staleness",
                 "verif.share.")):
            return c(fid)
        return v(fid)

    # ---- reader names (gate (d) B items 6 and 8) ------------------------------------------
    vaults = bundle.balance_sheet.reads["FR-U09"].value["vaults"]

    from factory.report.balance_table import reader_name, star_name

    def star_of(key: str) -> str:
        return star_name(key, sw)

    def node_name(cat: str) -> str:
        return reader_name(cat, sw)

    def holder_name(addr: str | None) -> str:
        names = [star_of(k) for k, x in sorted(vaults.items())
                 if x["subproxy"] == (addr or "").lower()]
        return " and ".join(dict.fromkeys(names)) if names else ""

    escrow_of = {x["address"].lower(): sw["escrow_names"].get(k, k)
                 for k, x in bundle.balance_sheet.reads["FR-U11"].value.items()}

    def label(fid: str) -> str:
        if fid in sw["row_labels"]:
            return sw["row_labels"][fid]
        if fid.startswith("mech.zero."):                  # A-82: the instance's own label
            return label("mech.near." + fid[len("mech.zero."):])
        if fid.startswith("mech.near."):
            key = fid[len("mech.near."):]
            nn = sw["near_names"]
            if key in nn:
                return nn[key]
            if key.startswith("auto_line_"):
                ilk = key[len("auto_line_"):].upper().replace("_", "-")
                name = (nn["module"] if ilk.startswith("LITE-PSM") else star_of(ilk))
                return nn["auto_line"].format(name=name)
        if fid.startswith("cell.") and fid.endswith(".shock"):
            return f"row 3 price change ({fid.split('.')[1]})"
        if fid.startswith("net.own."):
            return f"own units held, {star_of('ALLOCATOR_' + fid[8:].upper() + '_A')}"
        return rows[fid]["label"]

    def ratio(cid: str) -> str:
        fid = f"cell.{cid}.depeg_pressure_ratio"
        return "∞" if raw(fid) is None else c(fid)

    rubric = (repo / "docs/context/rubic_v1.md").read_bytes().replace(b"\r\n", b"\n").decode()
    from factory.rubric import trigger_table
    tnames = {k: (x["name"], x["section"]) for k, x in trigger_table(rubric).items()}
    log = rec.get("log") or {"flags": {}, "banner": None}
    day = fmt(rows["header.block_timestamp"]["value"], "plain_date")

    # ---- the tree (items 5, 6, 7) ----------------------------------------------------------
    stopped = {f.split(".")[2] for f in ids("mech.stopped.")}
    root_lines = [sw["tree_root_1"].format(backing=c("tree.root.backing_value")),
                  sw["tree_root_2"].format(net=c("net.net")),
                  sw["tree_root_gap"].format(gap=c("coverage.reconciliation.gap"))]
    node_bar = w["tree"]["node_bar"]
    bars, columns = [], []
    for name in w["tree"]["bars"]:
        labels = tuple(k for k, x in node_bar.items() if x == name)
        bars.append((w["tree"]["bars"][name], Decimal(str(raw(f"verif.bar.{name}"))),
                     v(f"verif.bar.{name}")))
        col, small = [], 0
        for f in ids("tree.node."):
            if not f.endswith(".label") or raw(f) not in labels:
                continue
            s = f.split(".")[2]
            if Decimal(str(raw(f"tree.node.{s}.share"))) < Decimal("0.001"):
                small += 1                               # item 6: folded, listed in the table
                continue
            pill = None
            if raw(f) == "recurses_truncated":
                pill = w["tree"]["truncated_pill"]
            elif f"verif.staleness.{s}.staleness_days" in rows:
                d = f"verif.staleness.{s}.staleness_days"
                pill = (w["tree"]["days_pill_zero"] if Decimal(str(raw(d))) == 0
                        else w["tree"]["days_pill"].format(days=v(d)))
            if raw(f"tree.node.{s}.kind") == "lockstake" and "lsev2_sky_a" in stopped:
                pill = sw["sky_stopped"]
            col.append((node_name(raw(f"tree.node.{s}.symbol")), v(f"tree.node.{s}.share"), pill))
        if small:
            col.append((sw["smaller_lines"], sw["smaller_note"], None))
        columns.append(col)
    tree_svg = svg.tree_diagram(root_lines, None, bars, columns, sw["tree_caption"],
                                per_column=max(len(x) for x in columns), two_line=True)

    def tip(key: str) -> Markup:
        text = sw["tips"].get(key, w["tips"].get(key, "")).format(
            token=token, block=v("header.run_block"), scope="")
        return Markup('<span class="tip" tabindex="0" role="button" aria-label="{}">?'
                      '<span class="tip-text" role="tooltip">{}</span></span>').format(
                          escape(text), escape(text))

    # ---- charts (item 9) -------------------------------------------------------------------
    pts = ("0.005", "0.01", "0.02", "0.05")
    zero = fmt(0, "tokens_base", compact=True)

    def panel(key: str, title: str) -> str:
        top = max(Decimal(raw(f"exit.curve.s{p}.{key}")) for p in pts)
        top_fid = next(f"exit.curve.s{p}.{key}" for p in pts
                       if Decimal(raw(f"exit.curve.s{p}.{key}")) == top)
        return svg.stacked_columns(
            [(c(f"exit.curve.s{p}.s"), Decimal(raw(f"exit.curve.s{p}.{key}")), Decimal(0),
              c(f"exit.curve.s{p}.{key}")) for p in pts], title,
            (w["charts"]["b_pool"] if key == "pool_depth" else sw["module_legend"], ""),
            w["charts"]["b_x"], sw["exit_y"], [(Decimal(0), zero), (top, c(top_fid))])
    chart_pool = panel("pool_depth", sw["exit_pool_title"])
    chart_module = panel("gsm_contribution", sw["exit_module_title"])
    base = (Decimal(raw("stress.input.baseline_coverage")),
            sw["baseline_ref"].format(cov=c("stress.input.baseline_coverage")))

    def cov(cid: str) -> Decimal:
        return Decimal(raw(f"cell.{cid}.post_loss_coverage"))

    chart1 = svg.coverage_bars(                 # gate (d), USDS item 1: four bars
        [(shown(f"cell.{x}.h"), cov(x), c(f"cell.{x}.post_loss_coverage"))
         for x in ("S1-h01", "S1-h05", "S1-h10")]
        + [(sw["row1_bar_max"].format(
            star=star_of("ALLOCATOR_" + str(raw("cell.S1-max.star")) + "_A")),
            cov("S1-max"), c("cell.S1-max.post_loss_coverage"))],
        base, sw["row1_chart"], sw["coverage_y"], marked=3)
    chart2 = svg.coverage_points(
        [(1 - Decimal(raw(f"cell.S2-p{p}-f0.price")), cov(f"S2-p{p}-f0"),
          shown(f"cell.S2-p{p}-f0.price"), c(f"cell.S2-p{p}-f0.post_loss_coverage"))
         for p in ("97", "93", "88")], None, base, sw["row2_chart"], sw["row2_chart_x"],
        sw["coverage_y"])
    chart3 = svg.coverage_points(
        [(-Decimal(raw(f"cell.{x}.shock")), cov(x), shown(f"cell.{x}.shock"),
          c(f"cell.{x}.post_loss_coverage")) for x in ("S3-d20", "S3-d35", "S3-d50", "S3-d70")],
        None, base, sw["row3_chart"], sw["row3_chart_x"], sw["coverage_y"])
    chart4 = svg.coverage_points(
        [(Decimal(raw(f"cell.{x}.X")), cov(x), shown(f"cell.{x}.X"),
          c(f"cell.{x}.post_loss_coverage")) for x in ("S4-x25", "S4-x50")],
        None, base, sw["row4_chart"], sw["row4_chart_x"], sw["coverage_y"])
    prose = rec.get("prose") or {}

    def slot(name: str) -> Markup:
        text = (prose.get(name) or "").strip()
        if not text and name in (rec.get("slots_missing") or []):        # A-25
            return Markup('<div class="slot-missing" data-slot="{}"><p>{}</p></div>').format(
                name, w["slot_missing"])
        if not text:
            return Markup('<div class="slot">{}</div>').format(f"[slot: {name} — pending B-13]")
        paras = [x.strip() for x in re.split(r"\n\s*\n", text) if x.strip()]
        return Markup('<div class="prose-slot" data-slot="{}">{}</div>').format(
            name, Markup("").join(Markup("<p>{}</p>").format(x) for x in paras))

    # ---- pills and powers (items 1, 2, 3) --------------------------------------------------
    admin = admin_rows(rows)
    for a in admin:
        a["delay"] = v(a["prefix"] + ".delay_seconds")
        a["name"] = holder_name(raw(a["prefix"] + ".holder_address"))
    dao_mint = next(a for a in admin if a["power"] == "mint" and a["bucket"] != "none")
    pause_oracle = next((a for a in admin if a["power"] == "set_oracle"
                         and a["bucket"] != "none"), dao_mint)

    def does(a: dict) -> str:
        key = f"{a['power']}:{'none' if (a['bucket'] or 'none') == 'none' else 'delay'}"
        text = sw["power_does"].get(key)
        return text.format(delay=a["delay"], name=a["name"], pause=pause_oracle["delay"]) \
            if text else ""
    for a in admin:
        a["does"] = does(a)
    pl = pills(rows, rec, tnames, w, v)
    pl[1] = ("red", sw["governance_pill"].format(delay=dao_mint["delay"]))
    if "verif.staleness.worst.days" in rows:
        pl[0] = (pl[0][0], sw["disclosure_pill"].format(
            aged=v("verif.share.recurses"), avg=v("verif.staleness.weighted_days"),
            worst=node_name(str(raw("verif.staleness.worst.symbol"))),
            days=v("verif.staleness.worst.days"), trunc=v("verif.truncated_share")))

    # memo #4 §2: the difference prints only when it is not zero at the page's precision
    diff = v("coverage.reconciliation.difference")
    diff_line = (sw["difference_line"].format(diff=diff)
                 if Decimal(diff.replace(",", "")) != 0 else None)
    env = environment(tpl)
    env.filters["fmt"] = fmt
    ctx = dict(token=token, rows=rows, v=v, c=c, d=shown, label=label, day=day, raw=raw,
               ids=ids, ratio=ratio, grid=grid, doc=doc, man=man, rec=rec, w=w, sw=sw,
               tnames=tnames, log=log, tree_svg=tree_svg, chart_pool=chart_pool,
               chart_module=chart_module, chart1=chart1, chart2=chart2, chart3=chart3,
               chart4=chart4, fmt=fmt, pills=pl, admin_list=admin, qualifying=QUALIFYING,
               tip=tip, slot=slot, diff_line=diff_line, row3_run=True, node_name=node_name,
               star_of=star_of, escrow_of=escrow_of, stopped=stopped,
               provenance=lambda s: provenance_form(s, w))
    (out / "data").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(tpl / "style.css", out.parent / "style.css")
    files = {}
    for name in ("index", "appendix"):
        html = env.get_template(f"{name}_balance_sheet.html.j2").render(**ctx)
        (out / f"{name}.html").write_text(html, encoding="utf-8", newline="")
        files[name] = out / f"{name}.html"
    from factory.spotcheck import spotcheck_usds_text, stress_sheet_text_balance
    from factory.tree import latest_tree
    ver = tomllib.loads((repo / "config/verifications.toml").read_text(encoding="utf-8"))
    vrow = next((x for x in ver.get("verification", [])
                 if x["artifact_hash"] == stress.header.stress_hash), None)
    html = env.get_template("verify_balance_sheet.html.j2").render(
        **ctx, sheet=spotcheck_usds_text(bundle), vrow=vrow,
        stress_sheet=stress_sheet_text_balance(bundle, latest_tree(repo, token), stress))
    (out / "verify.html").write_text(html, encoding="utf-8", newline="")
    files["verify"] = out / "verify.html"
    blk = doc["run_block"]
    for nm, obj in (("table.json", doc), ("grid.json", grid), ("manifest.json", man),
                    (f"evaluation-{blk}.json", rec)):
        (out / "data" / nm).write_text(json.dumps(obj, sort_keys=True, indent=1,
                                                  ensure_ascii=False) + "\n",
                                       encoding="utf-8", newline="")
    return files
