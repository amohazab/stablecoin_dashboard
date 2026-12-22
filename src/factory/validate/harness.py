"""B-6: the S0/S1 deterministic harness — one function per DET id.

Stage order S0 -> S1 (rubric §0.2); a stage's failure stops at that stage's
consequence. **Fail-closed (DET-85, Step-3 scope): a missing result or an
exception is `error`, never `pass` and never `not_applicable`**, and any Level 3
makes bundle promotion unreachable — enforced structurally in `run_harness`,
which raises rather than returning a flag a caller could walk past (the B-3b
lesson, P-3.27).
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import re
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from factory import reserve_profile as rp
from factory.provenance import AbsenceRead, AnalystSupplied, ContractRead, DisclosureSnapshot
from factory.rubric import ARCHETYPES, base_id
from factory.schema import Bundle, GateResult, StressReport, VerifiabilityTree

# Trigger table, mirrored from rubric §3. DET-12 compares this to the printed
# table row-for-row at S0; a mismatch means the pipeline does not start.
TRIGGER_TABLE: dict[str, int] = {
    "T-01": 1, "T-02": 1, "T-03": 1, "T-04": 1, "T-05": 1, "T-06": 1, "T-07": 1,
    "T-08": 1, "T-09": 2, "T-10": 2, "T-11": 2, "T-12": 2, "T-13": 3, "T-14": 3,
    "T-15": 3, "T-16": 1, "T-17": 1, "T-18": 2, "T-19": 1, "T-20": 1, "T-21": 1,
    "T-22": 1, "T-23": 2, "T-24": 2, "T-25": 2, "T-26": 1, "T-27": 1,
    "T-28": 2,                       # A-17, C3+ (P-7.04): gate failure, report stage
    "T-29": 1, "T-30": 1,           # A-28 (P-10.02): disclosure overdue; buffer reconciliation
    "T-31": 3,                      # A-63 (P-11.15): a run halted before its report stage
    "T-32": 1, "T-33": 3, "T-34": 2, "T-35": 1,   # A-66 (gate 10): archetype #3
    "T-36": 1, "T-37": 1, "T-38": 3, "T-39": 1,   # A-72 (gate 12): archetype #4
    "T-40": 1,                      # A-82 (gate 15): a ledger class wound down
}

# The printed table's `section` column (where a flag renders), mirrored for DET-12 S0
# and DET-58 (B-12). "—" = a Level 2/3 row with no flag.
TRIGGER_SECTION: dict[str, str] = {
    "T-01": "verifiability", "T-02": "exit liquidity", "T-03": "verifiability",
    "T-04": "verifiability", "T-05": "supply", "T-06": "verifiability",
    "T-07": "mechanism state", "T-08": "stress (Member 2)", "T-09": "—", "T-10": "—",
    "T-11": "—", "T-12": "—", "T-13": "—", "T-14": "—", "T-15": "—", "T-16": "header",
    "T-17": "exit liquidity", "T-18": "exit liquidity", "T-19": "supply",
    "T-20": "exit liquidity", "T-21": "exit liquidity", "T-22": "exit liquidity",
    "T-23": "—", "T-24": "—", "T-25": "—", "T-26": "oracle table", "T-27": "supply",
    "T-28": "—", "T-29": "verifiability", "T-30": "verifiability", "T-31": "—",
    "T-32": "supply", "T-33": "—", "T-34": "—", "T-35": "header",
    "T-36": "mechanism state", "T-37": "exit liquidity", "T-38": "—", "T-39": "header",
    "T-40": "verifiability",
}

STALENESS_LIMIT_DAYS = 92  # R-1
DET83_FRESHNESS_LIMIT_S = 3600


class NotEvaluated(Exception):
    """A-24 (P-8.05): a registered row that is not evaluated in this configuration - the
    judge withdrawn. Recorded as `not_evaluated` with the reason as its scope; never
    `error`, so DET-85 and T-25 do not fire on it."""


class Level3(Exception):
    """A Level-3 condition. Nothing downstream computes; no promotion. `fired` names the
    triggers that halted the run, where the halting check has its own rows (A-63)."""

    def __init__(self, *args, fired=()):
        super().__init__(*args)
        self.fired = list(fired)


class NotYetImplemented(Exception):
    """A ruled check whose token-specific limb is not built yet (P-3.44).

    Fail-loud, house style: `run_harness` records any non-`Level3` exception
    as `error` and re-raises it as a Level 3 (DET-85), so an unbuilt limb
    stops the run instead of passing silently. Never caught in this module.
    """


@dataclass
class Check:
    entry_id: str
    stage: str            # "S0" | "S1" | "S2" — the rubric's stage map, closed
    level_on_fail: int
    fn: Callable
    # NAMED IMPLEMENTER DEFAULT (ruled 2026-09-12, P-6.01 R2). The STAGE stays
    # the rubric's; `consumer` says which module runs the row, because two
    # modules own S2 entries with different arities: `factory.tree` calls
    # `fn(bundle, tree)` and `factory.stress` calls `fn(bundle, tree, report)`.
    # Defaulting to "tree" leaves the four existing S2 rows untouched, and
    # `run_harness`'s ("S0", "S1") filter keeps `factory.run` unreachable from
    # either consumer.
    consumer: str = "tree"
    # A-33 / E4 (P-10.04): the archetypes the row runs on, equal to its §1 marker
    # (A-48, checked by DET-12); a token whose archetype is outside the set lists the
    # row under the record's `not_applicable[]` instead of running it.
    archetypes: frozenset = ARCHETYPES


def _page_token(b, page: dict) -> str:
    """The token a report-stage row runs for: the bundle's, else the page table's
    (unit calls pass no bundle); "" reads as archetype #1."""
    return b.header.token if b is not None else (page.get("table") or {}).get("token", "")


def applies(chk: Check, token: str) -> bool:
    """E4: the row runs on this token (`mirror.archetype`, cdp unless listed)."""
    from factory.mirror import archetype
    return archetype(token) in chk.archetypes


@dataclass
class HarnessOutcome:
    results: list[GateResult]
    triggers: list[tuple[str, int]]      # (trigger_id, level) fired this run

    @property
    def worst_level(self) -> int:
        return max((lvl for _, lvl in self.triggers), default=0)

    @property
    def all_pass(self) -> bool:
        return all(r.result == "pass" for r in self.results)


# --------------------------------------------------------------- S0 --------


def det_02(b: Bundle, ctx) -> None:
    """Label config address-keyed; node classification fields (R-21)."""
    seen = set()
    for row in ctx["labels"].values():
        if row.address in seen:
            raise Level3(f"DET-02: duplicate config address {row.address}")
        seen.add(row.address)
        if row.lst_discount_applies and row.node_class != "volatile":
            raise Level3(f"DET-02(i): {row.symbol}")
    for n in b.nodes:
        if n.label_source_address != n.address:
            raise Level3(f"DET-02: label_source_address mismatch on {n.symbol}")


def det_12(b: Bundle, ctx) -> None:
    """Declare-your-level, S0: the runtime table equals rubric §3 as printed - IDs,
    levels and `section` - where `printed_trigger_table` is `factory.rubric`'s parse of
    `docs/context/rubic_v1.md` (B-12; it was a copy of the runtime table, finding 8).
    A split-level row compares its first printed level."""
    printed = ctx["printed_trigger_table"]
    runtime = {k: (TRIGGER_TABLE[k], TRIGGER_SECTION.get(k)) for k in TRIGGER_TABLE}
    got = {k: (v["levels"][0], v["section"]) for k, v in printed.items()}
    if runtime != got:
        diff = set(runtime.items()) ^ set(got.items())
        raise Level3(f"DET-12: trigger table mismatch {sorted(diff)[:4]}")
    # A-48 (P-10.04): §1's `[archetypes: …]` markers equal the registry's sets.
    markers = ctx["archetype_markers"]
    off = sorted(c.entry_id for c in CHECKS
                 if markers.get(base_id(c.entry_id), ARCHETYPES) != c.archetypes)
    if off:
        raise Level3(f"DET-12: archetype markers differ from the registry on {off[:6]}")


DET90_THRESHOLD = __import__("decimal").Decimal("0.05")


def det90_figures(b: Bundle, ctx) -> dict:
    """DET-90 under J1 (P-10.07): Σ of the label-row assets (buffer rows with an
    Ethereum address) held at the group (i)-(iii) addresses, each address once, at par,
    against the route's Liquid Stables entries with `chainSlug == ethereum`. DeFi
    Lending and RWA Ethereum entries are printed beside the gap, not reconciled
    (receipt tokens)."""
    from decimal import Decimal
    r = b.synthetic.reads
    assets = {row.address for row in ctx["label_rows"].values()
              if row.address != "none" and "buffer" in row.roles}
    dec = r["FR-U24"].value["decimals"]
    held: dict[str, dict] = {}
    for h, row in r["FR-U23"].value.items():
        held[h] = row
    for h, row in r["FR-U24"].value["balances"].items():
        held[h] = row
    held[r["FR-U02"].value] = r["FR-U33"].value
    onchain = sum((Decimal(v) / Decimal(10) ** dec[a] for row in held.values()
                   for a, v in row.items() if a in assets), Decimal(0))
    eth = r["FR-U36"].value["ethereum_by_strategy"]
    disclosed = Decimal(eth.get("Liquid Stables", "0"))
    backing = Decimal(r["FR-U21"].value["backing_usd"])
    gap = abs(onchain - disclosed)
    nr = {k: Decimal(eth.get(k, "0")) for k in ("DeFi Lending", "RWA")}
    return {"buffer_onchain": onchain, "disclosure_onchain": disclosed, "gap": gap,
            "backing": backing, "gap_share": gap / backing, "not_reconciled": nr,
            "buffer_share": onchain / backing,                         # P-10.10 r7
            "not_reconciled_total": sum(nr.values(), Decimal(0)),       # A-50's total
            "fires": gap > DET90_THRESHOLD * backing}


def det_90(b: Bundle, ctx) -> tuple[str, int] | None:
    """DET-90 (A-28, J1): buffer reconciliation gap, archetype #2, S1. A gap above 5%
    of backing fires T-30 at Level 1. The figures are `det90_figures`' (the report's);
    an S0/S1 check returns a trigger tuple or None (P-10.09)."""
    return ("T-30", 1) if det90_figures(b, ctx)["fires"] else None


def _reserve_block(b: Bundle, entry: str):
    """DET-91..93 need the archetype-#3 block; its absence is Level 3 (fail closed)."""
    if getattr(b, "reserve", None) is None:
        raise Level3(f"{entry}: the bundle carries no reserve block")
    return b.reserve


def det_91(b: Bundle, ctx) -> None:
    """DET-91 (A-66; memo #3 §8 (f)): the keyed examination identities, zero tolerance,
    and the bundle's asset lines against the sheet's. A failure is T-33, Level 3."""
    reserve = _reserve_block(b, "DET-91")
    x = ctx["sheet"]["examination"]
    # the line and chain names are the sheet's own keys, never a list kept here
    keyed = rp.profile(b.header.token)["identities"]        # A-66 (USDtb), A-80 (RLUSD)
    lines = rp.lines(x)
    total, tokens = int(x["reserves_total"]), rp.tokens(x, b.header.token)
    checks = [("asset lines != total reserves",
               sum(lines.values()) + sum(rp.adjustments(x).values()) == total)]
    if "chains" in keyed:
        chains = [int(v) for k, v in x.items()
                  if k.startswith("tokens_") and k != "tokens_total"]
        checks.append(("chain lines != redeemable tokens", sum(chains) == tokens))
    if "surplus" in keyed:
        checks.append(("reserves - tokens != surplus", total - tokens == int(x["surplus"])))
    checks.append(("bundle lines != sheet lines", reserve.lines == lines))
    bad = [name for name, ok in checks if not ok]
    if bad:
        raise Level3(f"DET-91: {'; '.join(bad)}", fired=[("T-33", 3)])


DET92_TOLERANCE_TOKENS = 1                                          # gate 10, question 8
# NAMED IMPLEMENTER DEFAULT: the token has 18 decimals. Verified source of the sheet's
# implementation (saved under out/research/USDtb/src-AnchorageTokenUSDtb-0x9d6d77a2/):
# AnchorageTokenUSDtb inherits ERC20PermitUpgradeable / ERC20Upgradeable and does not
# override `decimals`; ERC20Upgradeable's reads `function decimals() public view virtual
# override returns (uint8) { return 18; }`.
DET92_DECIMALS = 18


def det_92(b: Bundle, ctx) -> tuple[str, int] | None:
    """DET-92 (A-64, A-66; memo #3 §2, §8 (e)): the as-of block is proven by timestamps
    (else Level 3, R-13 class), then the supply there is compared with the examined
    Ethereum figure; a gap above 1 token is T-32, Level 1."""
    a = getattr(_reserve_block(b, "DET-92"), "as_of", None)
    if a is None:
        raise Level3("DET-92: the bundle carries no as-of read")
    want = int(_dt.datetime.fromisoformat(
        ctx["sheet"]["examination"]["as_of"].replace("Z", "+00:00")).timestamp())
    if a.as_of_second != want or not a.block_timestamp <= want < a.next_block_timestamp:
        raise Level3(f"DET-92: as-of block {a.block} is not proven for second {want}")
    supply = Decimal(a.total_supply) / Decimal(10) ** DET92_DECIMALS
    x = ctx["sheet"]["examination"]
    if rp.profile(b.header.token)["as_of_check"] == "bound":    # A-80 (memo #3 §2, D-2)
        return ("T-32", 1) if supply > rp.tokens(x, b.header.token) else None
    gap = abs(supply - Decimal(x["tokens_ethereum"]))
    return ("T-32", 1) if gap > DET92_TOLERANCE_TOKENS else None


def det_93(b: Bundle, ctx) -> tuple[str, int] | None:
    """DET-93 (A-66; memo #3 §8 (g), (h)): the implementation and the four control-role
    holder sets against the sheet's signed comparands. T-34 (L2) outranks T-35 (L1)."""
    reserve = _reserve_block(b, "DET-93")
    c = ctx["sheet"]["comparands"]
    if reserve.implementation.lower() != c["implementation"]:
        return ("T-34", 2)
    def signed(role):                       # one signed holder, or a signed set (A-80)
        v = c[role]
        return sorted(h.lower() for h in (v if isinstance(v, list) else [v]))
    moved = [role for role in rp.profile(b.header.token)["roles"]
             if sorted(h.lower() for h in reserve.role_holders.get(role, [])) != signed(role)]
    return ("T-35", 1) if moved else None


def _balance_block(b: Bundle, entry: str):
    """DET-94..97 need the archetype-#4 block; its absence is Level 3 (fail closed)."""
    if getattr(b, "balance_sheet", None) is None:
        raise Level3(f"{entry}: the bundle carries no balance_sheet block")
    return b.balance_sheet


RAD = 10 ** 45
DET94_TOLERANCE_TOKENS = 1                                      # gate 12, question 3


def det_94(b: Bundle, ctx) -> None:
    """DET-94 (A-72; memo #4 §2, §8 (g)): vat.debt = Σ registry ilk debt + vice within 1
    token, and no ilk with debt outside the registry. A failure is T-38, Level 3."""
    bs = _balance_block(b, "DET-94")
    outside = [i.ilk for i in bs.ilks if i.debt and not i.in_registry]
    resid = abs(bs.vat_debt - sum(i.debt for i in bs.ilks if i.in_registry) - bs.vice)
    if outside or resid > DET94_TOLERANCE_TOKENS * RAD:
        raise Level3(f"DET-94: residual {Decimal(resid) / RAD} tokens; ilks outside the "
                     f"registry {outside[:4]}", fired=[("T-38", 3)])


def det_95(b: Bundle, ctx) -> tuple[str, int] | None:
    """DET-95 (A-72; memo #4 §8 (e)): a collateral or lockstake ilk with debt whose clipper
    reads stopped() > 0 fires T-36, Level 1."""
    bs = _balance_block(b, "DET-95")
    liq = [i for i in bs.ilks if i.registry_class in DET95_CLASSES and i.debt]
    unread = [i.ilk for i in liq if i.clip_stopped is None]
    if unread:
        raise Level3(f"DET-95: no clipper read for {unread[:4]}")
    return ("T-36", 1) if any(i.clip_stopped > 0 for i in liq) else None


DET95_CLASSES = frozenset({1, 7})       # ILK_REGISTRY class: collateral vaults, lockstake
DET96_HALT_FEE_WAD = 2 * 10 ** 16                               # 2% (memo #1 §5.10)


def det_96(b: Bundle, ctx) -> tuple[str, int] | None:
    """DET-96 (A-72; memo #4 §8 (f)): a swap-module fee at or above 2% fires T-37."""
    bs = _balance_block(b, "DET-96")
    return ("T-37", 1) if max(bs.psm_tin, bs.psm_tout) >= DET96_HALT_FEE_WAD else None


def det_97(b: Bundle, ctx) -> tuple[str, int] | None:
    """DET-97 (A-72; memo #4 §13): the read comparands against the sheet's signed ones;
    any difference fires T-39, Level 1. Keys are the sheet's own (`parse_comparands`)."""
    bs = _balance_block(b, "DET-97")
    signed = ctx["sheet"]["comparands"]
    unread = [k for k in signed if bs.comparands.get(k) is None]
    if unread:
        raise Level3(f"DET-97: no read for signed comparands {unread[:4]}")

    def norm(v):
        return sorted(x.lower() for x in v) if isinstance(v, list) else str(v).lower()

    moved = [k for k in signed if norm(bs.comparands.get(k)) != norm(signed[k])]
    return ("T-39", 1) if moved else None


def det_77(b: Bundle, ctx) -> None:
    """Sheet fields present, typed, dated; sheet version stamped (R-47).

    Two limbs. The mirror equality was always here. The SECOND limb — the
    entry's letter, "sheet version at the last logged `intake_trigger`" — is
    new (P-3.43 ruling 1) and is why the event log exists: the mirror check
    compares the bundle to a file this run loaded, which cannot detect that
    file being edited. The log is the chain that can.

    Consequence, stated because it changes the (d)-machinery: a sheet edit
    without a logged `intake_trigger` fails HERE at Level 3. That is the
    intended gate; the fix is to append the event dated when the edit happened
    (`eventlog.append_intake_trigger`), which is now the last step of the
    (d)-machinery.
    """
    if b.header.sheet_hash != ctx["sheet"]["sheet_hash"]:
        raise Level3("DET-77: bundle sheet_hash != mirrored sheet version")
    for field in ("near_bound_threshold", "counterparties", "attribution_method"):
        if field not in ctx["sheet"]:
            raise Level3(f"DET-77: sheet field absent: {field}")

    ev = ctx["last_event"](ctx["event_log"], ("intake_trigger",), b.header.token)
    if ev is None:
        raise Level3("DET-77: no logged intake_trigger for this token - the "
                     "sheet version is unchained")
    if ev.sheet_hash != b.header.sheet_hash:
        raise Level3(f"DET-77: bundle sheet_hash {b.header.sheet_hash} != last "
                     f"logged intake_trigger {ev.sheet_hash} ({ev.date})")


# --------------------------------------------------------------- S1 --------


def det_83(b: Bundle, ctx) -> None:
    """Pinned block freshness (G-4 — untraceable pointer, A2/P-3.01)."""
    if b.header.det83_delta_s > DET83_FRESHNESS_LIMIT_S:
        raise Level3(f"DET-83: freshness {b.header.det83_delta_s}s > {DET83_FRESHNESS_LIMIT_S}")


def det_86(b: Bundle, ctx) -> None:
    """First-run gating under the NAMED Step-3 convention (P-3.14).

    `first_run = true` iff no prior successfully-validated bundle. Monotone in
    the fail-closed direction; retires at Step 7.
    """
    if b.header.first_run != ctx["is_first_run"]:
        raise Level3("DET-86: first_run disagrees with the bundle store")
    if not b.header.first_run and ctx.get("prior_bundle") is None:
        raise Level3("DET-86: not first run but no retrievable prior bundle")


def det_01(b: Bundle, ctx) -> None:
    """Address-keyed entities; no duplicate address within a table."""
    for table, rows in (("markets", b.markets), ("nodes", b.nodes)):
        addrs = [r.address for r in rows]
        if len(addrs) != len(set(addrs)):
            raise Level3(f"DET-01: duplicate address in {table}")
        for a in addrs:
            if a != a.lower():
                raise Level3(f"DET-01: non-lowercase address in {table}")


def det_03(b: Bundle, ctx) -> None:
    """Principal / interest separation (anti-tautology, C-2/C-3).

    Dispatched on token the way DET-66 is (P-3.44): crvUSD's origination unit
    is a mint market, GHO's is a direct-minter facilitator (P-4.04 R1), and the
    same condition is checked on whichever table the token actually carries.
    """
    for m in b.markets:
        if m.gross_debt_sum != m.principal_sum + m.accrued_interest_sum:
            raise Level3(f"DET-03: identity broken on {m.symbol}")
        if m.principal_sum < 0 or m.accrued_interest_sum < 0:
            raise Level3(f"DET-03: negative component on {m.symbol}")
    for f in b.facilitators:
        if f.gross_debt_sum is None:
            continue                                   # not an origination row
        if f.gross_debt_sum != (f.principal_sum or 0) + (f.accrued_interest_sum or 0):
            raise Level3(f"DET-03: identity broken on facilitator {f.address}")
        if (f.principal_sum or 0) < 0 or (f.accrued_interest_sum or 0) < 0:
            raise Level3(f"DET-03: negative component on {f.address}")
        # C-3's anti-tautology, GHO shape: principal comes from the event
        # ledger (R7) and gross from a pinned `balanceOf` — two sources, and
        # the reads map must show two distinct signatures rather than one read
        # plus arithmetic.
        sigs = {(r.source_contract, r.function) for k, r in f.reads.items()
                if k in ("principal", "gross_debt") and isinstance(r, ContractRead)}
        if len(sigs) < 2:
            raise Level3(f"DET-03 anti-tautology: {f.address} needs two reads")


def det_04(b: Bundle, ctx) -> tuple[str, int] | None:
    """Enumeration provenance; analyst source older than 92 d -> T-16."""
    stale = []
    for root in ctx["roots"].values():
        if root.stale_days(ctx["today"]) > STALENESS_LIMIT_DAYS:
            stale.append(root.id)
    for m in b.markets:
        if "total_debt" not in m.reads:
            raise Level3(f"DET-04: no provenance on {m.symbol}")
    return ("T-16", 1) if stale else None


def det_07(b: Bundle, ctx) -> None:
    """Supply origination: class assigned from the factory address.

    3.1b adds the STRUCTURAL half of DET-07's letter. `lend_markets[]` is a
    disclosure, never an input, and that is asserted rather than asserted-in-
    prose: no lend-market address may appear in any table that feeds backing,
    supply or stress. Saying "referenced by no computation" is not a check;
    this is.
    """
    for m in b.markets:
        if m.origination_class not in ("mint", "lend"):
            raise Level3(f"DET-07: bad origination_class on {m.symbol}")
    if any(m.origination_class == "lend" for m in b.markets):
        raise Level3("DET-07: lend rows must not carry backing inputs in Step 3")

    lend = {r.address for r in b.lend_markets}
    if len(lend) != len(b.lend_markets):
        raise Level3("DET-07: duplicate address in lend_markets")
    bearing = {
        "markets": {m.address for m in b.markets}
        | {m.amm_address for m in b.markets}
        | {m.collateral_address for m in b.markets},
        "nodes": {n.address for n in b.nodes},
        "stabilizer": {o.operation_address for o in b.stabilizer.operations}
        | {o.paired_pool_address for o in b.stabilizer.operations},
        "bridges": {br.bridge_address for br in b.supply.bridges},
    }
    for table, addrs in bearing.items():
        overlap = lend & addrs
        if overlap:
            raise Level3(f"DET-07: lend market(s) {sorted(overlap)} also in "
                         f"{table} - a lend row is feeding backing/supply")


def det_20(b: Bundle, ctx) -> None:
    """Stabilizer rows complete; ceilings per-run reads (C-2 key set).

    `is_killed` joins the set at B-3a (R8): DET-45 requires the Provide and
    Withdraw flags WITH provenance, and until B-3a they were hardcoded `False`
    on every keeper. The provenance is the regulator's, not the keeper's - one
    global flag, per the verified source quoted in `run.py`.
    """
    required = {"current_debt", "balance", "debt_ceiling", "is_killed"}
    for op in b.stabilizer.operations:
        missing = required - set(op.reads)
        if missing:
            raise Level3(f"DET-20: {op.operation_address} missing {sorted(missing)}")


def det_21(b: Bundle, ctx) -> None:
    """Utilization replay, with the ceiling-zero edge (R-11)."""
    for op in b.stabilizer.operations:
        if op.debt_ceiling == 0:
            continue
        want = Decimal(op.current_debt) / Decimal(op.debt_ceiling)
        if abs(want - op.utilization) > Decimal("1e-6"):
            raise Level3(f"DET-21: utilization replay failed on {op.operation_address}")


# A-67 (memo #3 §8(d); gate 10, question 7): archetype #3's DET-61 instance.
RESERVE_RATIO_MIN = Decimal("1.001")


def reserve_ratio(examination: dict, token: str = "USDtb") -> Decimal:
    """Memo #3 §2's headline: total reserves over redeemable tokens, one examination
    (RLUSD: outstanding units as printed, A-80)."""
    return Decimal(examination["reserves_total"]) / Decimal(rp.tokens(examination, token))


# A-37 (memo #2 §8(d)): archetype #2's two DET-61 instances and their bounds.
A37_BACKING_RATIO_MIN = Decimal("1.01")
A37_RESERVE_FUND_MIN = Decimal("0.005")


def det61_figures(b: Bundle) -> dict:
    """A-37's two archetype-#2 instances against `supply_ruled`, both from the status read
    (FR-U21, Q3). P-10.10 NAMED IMPLEMENTER DEFAULT: the page's DET-61 row replays these
    figures (`gate/DET-61/...`), so T-07's explanation cites what fired it."""
    st = b.synthetic.reads["FR-U21"].value
    supply = Decimal(b.supply.supply_ruled) / Decimal(10) ** 18
    br = Decimal(st["backing_usd"]) / supply
    rr = Decimal(st["reserve_fund_usd"]) / supply
    return {"backing_ratio": br, "backing_ratio_bound": A37_BACKING_RATIO_MIN,
            "reserve_fund_ratio": rr, "reserve_fund_ratio_bound": A37_RESERVE_FUND_MIN,
            "fires": br < A37_BACKING_RATIO_MIN or rr < A37_RESERVE_FUND_MIN}


def det_61(b: Bundle, ctx) -> tuple[str, int] | None:
    """Mechanism near bound -> T-07 at the sheet threshold (default 0.80)."""
    if getattr(b, "reserve", None) is not None:                       # A-67 (memo #3 §8(d))
        return ("T-07", 1) if reserve_ratio(ctx["sheet"]["examination"], b.header.token) \
            < RESERVE_RATIO_MIN else None
    if b.synthetic is not None:                                       # A-37 (P-10.09)
        # `near_bound_threshold` does not apply to archetype #2's two instances
        return ("T-07", 1) if det61_figures(b)["fires"] else None
    if getattr(b, "balance_sheet", None) is not None:                 # A-74 (memo #4 §8(d))
        thr = Decimal(str(ctx["sheet"].get("near_bound_threshold", 0.80)))
        near = any(u >= thr for u in balance_sheet_near_bound(b).values())
        return ("T-07", 1) if near or balance_sheet_zero_ceilings(b) else None
    thr = Decimal(str(ctx["sheet"].get("near_bound_threshold", 0.80)))
    for op in b.stabilizer.operations:
        if op.utilization is not None and op.utilization >= thr:
            return ("T-07", 1)
    if any(u >= thr for _, u in near_bound_ratios(b)):
        return ("T-07", 1)
    return None


def balance_sheet_near_bound(b: Bundle) -> dict[str, Decimal]:
    """A-74 (memo #4 §8 (d); gate 12 question 15): the four instances, u = value / bound -
    the swap module's and each allocator's debt over its auto-line `line`, lockstake debt
    over `stUSDS.line()`, and the surplus buffer over `khump` (both negative). An instance
    whose bound reads zero is not divided: with debt outstanding it is in
    `balance_sheet_zero_ceilings` (A-82), else it is not computed."""
    r = {k: v.value for k, v in b.balance_sheet.reads.items()}
    by = {i.ilk: i for i in b.balance_sheet.ilks}
    out: dict[str, Decimal] = {}
    for ilk, row in r["FR-U08"].items():
        cls = by[ilk].registry_class if ilk in by else None
        if cls in (5, 6) and row["line"]:
            out[f"auto_line_{ilk}"] = Decimal(by[ilk].debt) / Decimal(row["line"])
    st = r["FR-U10"]
    if st["line_rad"] and st["ilk"] in by:
        out["stusds_line"] = Decimal(by[st["ilk"]].debt) / Decimal(st["line_rad"])
    buf = r["FR-U05"]
    if buf["khump"] < 0 and buf["buffer"] < 0:
        out["surplus_buffer"] = Decimal(buf["buffer"]) / Decimal(buf["khump"])
    return out


def balance_sheet_zero_ceilings(b: Bundle) -> dict[str, int]:
    """A-82 (memo #4 §8 (d) as amended at gate 15): the instances whose bound reads zero while
    their debt is outstanding, `{name: debt in rad}`. Not divided and no error: each counts as
    over the bound (T-07, Level 1), printed "ceiling zero, <debt> outstanding"."""
    r = {k: v.value for k, v in b.balance_sheet.reads.items()}
    by = {i.ilk: i for i in b.balance_sheet.ilks}
    out: dict[str, int] = {}
    for ilk, row in r["FR-U08"].items():
        cls = by[ilk].registry_class if ilk in by else None
        if cls in (5, 6) and not row["line"] and by[ilk].debt:
            out[f"auto_line_{ilk}"] = by[ilk].debt
    st = r["FR-U10"]
    if not st["line_rad"] and st["ilk"] in by and by[st["ilk"]].debt:
        out["stusds_line"] = by[st["ilk"]].debt
    return out


def balance_sheet_det61_gate(b: Bundle) -> dict[str, str]:
    """The page's DET-61 values (A-77, A-82): each ratio, and `zero_<name>` = the debt (rad)
    of an instance whose ceiling reads zero."""
    return ({k: str(x) for k, x in balance_sheet_near_bound(b).items()}
            | {f"zero_{k}": str(d) for k, d in balance_sheet_zero_ceilings(b).items()})


def near_bound_figures(b: Bundle, thr: Decimal = Decimal("0.80")) -> dict:
    """The branches' DET-61 instances at or above the bound, as `{name: {tcr, bound, u}}`
    strings - the page's rows for what fired T-07 (P-11.12; USDe's P-10.10 form)."""
    if b.branched is None:
        return {}
    out = {}
    for name, u in near_bound_ratios(b):
        if u >= thr:
            kind, sym = name.split("_", 1)
            br = next(x for x in b.branched.branches if x.symbol == sym)
            bound = Decimal(br.ccr if kind == "ccr" else br.scr) / 10 ** 18
            out[name] = {"tcr": str(br.tcr), "bound": str(bound), "u": str(u),
                         # u >= 1: the branch is already past the line, not merely near it
                         "state": ("already below the line" if u >= 1
                                   else "still above the line")}
    return out


def near_bound_ratios(b: Bundle) -> list[tuple[str, Decimal]]:
    """DET-61's lower-bound instances, u = bound / TCR: LUSD `recovery_mode`
    (1.50 / TCR) and, A-59, BOLD's `ccr_<collateral>` and `scr_<collateral>` per branch
    with the branch's own contract ratios."""
    out = []
    if b.header.token == "LUSD" and b.system_tcr:
        out.append(("recovery_mode", Decimal("1.50") / b.system_tcr))
    if b.branched is not None:
        for br in b.branched.branches:
            if br.tcr:
                out += [(f"ccr_{br.symbol}", Decimal(br.ccr) / 10 ** 18 / br.tcr),
                        (f"scr_{br.symbol}", Decimal(br.scr) / 10 ** 18 / br.tcr)]
    return out


def det_63(b: Bundle, ctx) -> tuple[str, int] | None:
    """Market-count change; first run -> no trigger, disclosed."""
    if b.header.first_run:
        if b.first_run_literals is None:
            raise Level3("DET-63: first run without its literal")
        return None
    # 3.1b: lend counts are LOGGED, NEVER TRIGGERED (DET-63's letter). The
    # bundle's `lend_market_count_note` carries the one-time "no delta
    # computable" disclosure when the prior held the three-state string; it is
    # NOT gated here. Ruled P-3.45 section 2(b): a raise would have been an
    # implementer-invented consequence at a level the rubric does not assign
    # (DET-63's nearest is "wrong route = Level 2"), gating our own emitted
    # field, and retiring after exactly one run.
    if getattr(b, "reserve", None) is not None:
        # A-67 (memo #3 §8(c)): the chains of the examination's supply schedule
        seen = ctx["prior_bundle"].reserve
        if seen is None:
            raise Level3("DET-63: the prior bundle carries no chain list")
        if set(seen.chains) - set(b.reserve.chains):
            return ("T-12", 2)
        return ("T-06", 1) if set(b.reserve.chains) - set(seen.chains) else None
    if b.header.token == "BOLD":
        # A-59: BOLD counts `contract_set_count`; any delta ⇒ T-15 (immutable protocol)
        seen = ctx["prior_bundle"].branched
        if seen is None:
            raise Level3("DET-63: the prior BOLD bundle carries no contract set")
        if len(b.branched.contract_set) != len(seen.contract_set):
            return ("T-15", 3)
        return None
    if getattr(b, "balance_sheet", None) is not None:
        return det63_ledger(b, ctx)
    prior = ctx["prior_bundle"].counts.mint_market_count
    now = b.counts.mint_market_count
    if now > prior:
        return ("T-06", 1)
    if now < prior:
        return ("T-12", 2)
    return None



def det63_ledger(b: Bundle, ctx) -> tuple[str, int] | None:
    """A-82 (memo #4 §8 (c), gate 15 B): USDS's ilk sets by name (`factory.ledger`). A counted
    name now absent whose ceiling was zero at the prior run and whose debt is now zero -> T-40
    (Level 1, wound down); any other absence -> T-12 (Level 2); a new name -> T-06.
    REVIEWER DECISION (P-15.03 (c), overrulable by Amin): one trigger per run, T-12 before T-06
    before T-40: an addition is flagged only by its trigger, while a wind-down is also printed
    from the bundle's `wound_down`, so T-06 goes first and both stay visible."""
    from factory import ledger
    prior = ctx["prior_bundle"]
    if prior.balance_sheet is None:
        raise Level3("DET-63: the prior bundle carries no balance sheet")
    pc = ledger.prior_ceilings(prior.balance_sheet, prior.header.run_block,
                               ctx.get("ledger_baseline", ()))
    if pc is None:
        raise Level3(f"DET-63: no ceilings for the prior run at block {prior.header.run_block} "
                     "(no bundle field, no [[ledger_baseline]] row)")
    d = ledger.compare(prior.balance_sheet.ilks, pc, b.balance_sheet.ilks,
                       b.balance_sheet.ceilings or {})
    if d["wound_down"] != (b.balance_sheet.wound_down or []):
        raise Level3(f"DET-63: the bundle's wound_down {b.balance_sheet.wound_down} is not "
                     f"the comparison's {d['wound_down']}")
    if d["removed"]:
        return ("T-12", 2)
    if d["added"]:
        return ("T-06", 1)
    return ("T-40", 1) if d["wound_down"] else None


# --- DET-62 confirmation legs (P-3.19 / P-3.39) ------------------------------
# Named implementer default: the endpoints are read through `ctx["http_get"]`,
# a callable injected by the caller, so the harness stays free of transport and
# the branch is testable with stubs. `execute()` supplies the real one.
#
# ENDPOINT VERSION, established by live probe 2026-09-07, not from recall:
# Etherscan's v1 base (`api.etherscan.io/api`) is DEPRECATED and answers
# `{"status":"0","message":"NOTOK","result":"You are using a deprecated V1
# endpoint, switch to Etherscan API V2 ..."}` with or without a key. The v2
# form below answers `{"status":"1","result":"<wei>"}`. Both legs return raw
# wei, directly comparable to `supply.total_supply`, which is also raw wei.
SUPPLY_CONFIRMATION_LEGS = {
    # leg 1 - substitutes Dune (P-3.19). Keyed: P-3.19 rules it read with the
    # ETHERSCAN_API_KEY already in `.env`. The key is used to build the URL and
    # is never stored - not in a bundle, a log, or a spot-check sheet
    # (P-3.39 binding 1); a failed leg records `None`, never the URL.
    "etherscan": ("https://api.etherscan.io/v2/api?chainid=1"
                  "&module=stats&action=tokensupply"
                  "&contractaddress={token}&apikey={key}"),
    # leg 2 - substitutes DefiLlama (P-3.39). Keyless as ruled.
    "blockscout": "https://eth.blockscout.com/api/v2/tokens/{token}",
}


def fetch_supply_confirmations(ctx) -> dict[str, int | None]:
    """Read both legs. A leg that cannot be read is `None`, which DET-62 then
    treats as a missing confirmation (T-14, Level 3) - never as agreement."""
    get = ctx.get("http_get")
    # R8 (ruled P-4.13). `run.py` used to hand this the crvUSD constant
    # UNCONDITIONALLY, so GHO's confirmation legs would have checked crvUSD's
    # supply. Latent, never reached: the legs open only inside DET-62's > 0.25
    # jump branch. The token's own address is now passed per run, and an EMPTY
    # value is a missing confirmation (T-14) rather than a request for
    # whatever token address the empty string resolves to (P-4.16).
    token = ctx.get("token_address") or ""
    key = ctx.get("etherscan_api_key", "")
    out: dict[str, int | None] = {}
    if not token:
        return dict.fromkeys(SUPPLY_CONFIRMATION_LEGS, None)
    for leg, url in SUPPLY_CONFIRMATION_LEGS.items():
        if get is None:
            out[leg] = None
            continue
        try:
            payload = get(url.format(token=token, key=key))
            raw = (payload.get("result") if leg == "etherscan"
                   else payload.get("total_supply"))
            out[leg] = int(raw)
        except Exception:                 # unreadable leg; never a zero, and
            out[leg] = None               # never the URL, which carries a key
    return out


def det_62(b: Bundle, ctx) -> tuple[str, int] | None:
    """Supply jump, two-branch; first run -> literal, no trigger."""
    if b.header.first_run:
        return None
    prior = ctx["prior_bundle"].supply.total_supply
    if prior == 0:
        raise Level3("DET-62: prior supply is zero")
    jump = abs(Decimal(b.supply.total_supply - prior)) / Decimal(prior)
    if jump <= Decimal("0.25"):
        return None
    # Confirmation legs, BOTH named substitutions, read only now that the
    # branch has opened (the rubric's letter: confirmation is a consequence of
    # the jump, not a per-run cost):
    #   leg 1 `etherscan`   - substitutes the rubric's Dune leg (P-3.19; Dune's
    #                         free plan goes view-only 2026-09-24);
    #   leg 2 `blockscout`  - substitutes the rubric's DefiLlama leg (P-3.39;
    #                         DefiLlama reports a circulating convention that
    #                         excludes protocol-held inventory, which for
    #                         crvUSD is most of supply - not comparable to
    #                         `totalSupply()`. It survives as spot-check item
    #                         10, informational).
    # Both read a token-supply endpoint, NEVER an `eth_call` proxy - that was
    # the rev-1 defect class (a checker re-deriving our own number).
    sources = ctx.get("supply_confirmations")
    if sources is None:
        sources = fetch_supply_confirmations(ctx)
    if len(sources) < 2 or any(v is None for v in sources.values()):
        return ("T-14", 3)
    ok = all(abs(Decimal(v - b.supply.total_supply)) / Decimal(b.supply.total_supply)
             <= Decimal("0.05") for v in sources.values())
    return ("T-05", 1) if ok else ("T-14", 3)


def det_65(b: Bundle, ctx) -> tuple[str, int] | None:
    """Composition shift; first run -> literal."""
    if b.header.first_run:
        return None
    if getattr(b, "reserve", None) is not None:                       # A-67 (memo #3 §8(a))
        then = ctx["prior_bundle"].reserve.lines
        now = b.reserve.lines
        for k in set(then) | set(now):
            a = Decimal(then.get(k, 0)) / Decimal(sum(then.values()))
            z = Decimal(now.get(k, 0)) / Decimal(sum(now.values()))
            if abs(z - a) > Decimal("0.10"):
                return ("T-04", 1)

        def top3(lines):                             # memo #1 §8.1.4(a): in or out of it
            return set(sorted((k for k, v in lines.items() if v > 0),
                              key=lambda k: -lines[k])[:3])
        return ("T-04", 1) if top3(then) != top3(now) else None
    prior = {n.address: n.share_of_backing for n in ctx["prior_bundle"].nodes}
    for n in b.nodes:
        if n.address in prior and abs(n.share_of_backing - prior[n.address]) > Decimal("0.10"):
            return ("T-04", 1)
    return None


def det_68(b: Bundle, ctx) -> None:
    """A1-A8 complete, enum closed; absence rows carry F4 provenance."""
    if len({r.power for r in b.admin_surface}) != 9:
        raise Level3("DET-68: nine A1 powers required")
    for r in b.admin_surface:
        if r.holder_type == "none" and isinstance(r.provenance, ContractRead):
            raise Level3(f"DET-68: none-holder row {r.power} needs absence provenance")
        if r.signers is not None and (r.holder_type != "multisig"
                                      or not 0 < r.signers.threshold <= r.signers.count):
            raise Level3(f"DET-68: {r.power} signers on a {r.holder_type} holder, "
                         f"{r.signers.threshold}-of-{r.signers.count}")
        if r.holder_type == "multisig" and r.signers is None:      # every token (P-11.18 (b))
            raise Level3(f"DET-68: multisig holder of {r.power} without A3")


def det_71(b: Bundle, ctx) -> None:
    """LUSD empty-surface control (R-41), S1, Level 3 (B-9, P-7.03 ruling 3).

    Nine rows, A2 = none, A6 = `immutable` on every row, A8 an absence read, and
    each row's `reads` evidencing no owner: `owner()` read at `run_block` (a zero
    answer) or its selector absent, on every contract. Not applicable to a token
    that is not the control."""
    if b.header.token not in ("LUSD", "BOLD"):          # A-59: BOLD too
        return None
    rows = b.admin_surface
    if len(rows) != 9 or len({r.power for r in rows}) != 9:
        raise Level3(f"DET-71: nine rows required, got {len(rows)}")
    for r in rows:
        if r.holder_type != "none" or r.holder_address is not None:
            raise Level3(f"DET-71: {r.power} holder {r.holder_type}")
        if r.upgradeability != "immutable":
            raise Level3(f"DET-71: {r.power} A6 {r.upgradeability!r}, not immutable")
        if not isinstance(r.provenance, AbsenceRead):
            raise Level3(f"DET-71: {r.power} A8 is not an absence read")
        owners = {k: v for k, v in r.reads.items() if k.startswith("owner:")}
        if not owners:
            raise Level3(f"DET-71: {r.power} carries no owner() evidence")
        for k, v in owners.items():
            ok = ((isinstance(v, ContractRead) and v.function == "owner()"
                   and v.block == b.header.run_block)
                  or (isinstance(v, AbsenceRead) and v.method == "selector_absence_scan"))
            if not ok:
                raise Level3(f"DET-71: {r.power} {k} is neither owner() at run_block nor "
                             "a selector absence")
    return None


def det_76e(b: Bundle, ctx) -> None:
    """DET-76(e), S1, Level 3 (B-9, P-7.01 R7): every `recurses` node has
    `disclosure_cadence` and `last_disclosure_date` with provenance - a contract
    read at `run_block` (PoR `latestRoundData`, cbETH's `exchangeRate`) or a
    dated analyst row. Limbs (a)-(d) are not this row (A-16's list)."""
    for n in b.nodes:
        if n.label != "recurses":
            continue
        if not n.disclosure_cadence:
            raise Level3(f"DET-76(e): {n.symbol} has no disclosure_cadence")
        try:
            _dt.date.fromisoformat(n.last_disclosure_date or "")
        except ValueError:
            raise Level3(f"DET-76(e): {n.symbol} last_disclosure_date "
                         f"{n.last_disclosure_date!r} (staleness uncomputable)") from None
        prov = n.reads.get("last_disclosure_date")
        if isinstance(prov, ContractRead):
            if prov.block != b.header.run_block:
                raise Level3(f"DET-76(e): {n.symbol} disclosure read off run_block")
        elif isinstance(prov, DisclosureSnapshot):              # Q27 (P-10.03)
            if prov.as_of_date.isoformat() != str(n.last_disclosure_date):
                raise Level3(f"DET-76(e): {n.symbol} disclosure date != snapshot as_of_date")
        elif not isinstance(prov, AnalystSupplied):
            raise Level3(f"DET-76(e): {n.symbol} disclosure date without provenance")
    return None


def det_08(b: Bundle, ctx) -> tuple[str, int] | None:
    """Unlisted node routing: U >= 5% -> T-09 (L2); 0 < U < 5% -> T-01 (L1)."""
    u = sum((n.share_of_backing for n in b.nodes if n.label == "unlisted"), Decimal(0))
    if getattr(b, "reserve", None) is not None:          # A-67: an unlisted asset line
        listed = {n.line for n in ctx["category_nodes"].values()}
        u = (Decimal(sum(v for k, v in b.reserve.lines.items() if k not in listed))
             / Decimal(sum(b.reserve.lines.values())))
    if u == 0:
        return None
    return ("T-09", 2) if u >= Decimal("0.05") else ("T-01", 1)


def det_82(b: Bundle, ctx) -> None:
    """Position-set completeness, 1e-9 (G-3 — untraceable pointer).

    Same condition on GHO's origination rows: the live positions must sum to
    the instance debt token's own `totalSupply()`, which is what makes an
    event-derived borrower set checkable against the chain (P-4.04 R3).
    """
    for m in b.markets:
        if not m.position_completeness.ok:
            raise Level3(f"DET-82: {m.symbol} rel_diff "
                         f"{m.position_completeness.relative_diff}")
    for f in b.facilitators:
        if f.position_completeness is not None and not f.position_completeness.ok:
            raise Level3(f"DET-82: facilitator {f.address} rel_diff "
                         f"{f.position_completeness.relative_diff}")


def det_33(b: Bundle, ctx) -> tuple[str, int] | None:
    """Bridged supply: amounts only; type never inferred (C-1). T-19 on unresolved."""
    if b.supply.bridge_state != "populated":
        # three-state: absent config is a fact about the config (P-3.29)
        if "no bridge" not in b.supply.bridge_disclosure.lower():
            raise Level3("DET-33: bridge state must be disclosed")
        return None
    for br in b.supply.bridges:
        if "bridge_type" not in br.reads:
            raise Level3(f"DET-33: {br.bridge_address} bridge_type without provenance")
        if not isinstance(br.reads["bridge_type"], (ContractRead, AnalystSupplied)):
            raise Level3("DET-33: bridge_type provenance must be read or analyst-supplied")
    if any(br.bridge_type == "unresolved" for br in b.supply.bridges):
        return ("T-19", 1)
    return None


# DET-55's letter: `EMA_lag` on every crvUSD row, `Tellor_fallback` on every LUSD
# row; GHO's §7 line is "instant observation, nearly exact" with no oracle
# counterfactual (B-9, set from each sheet's §7 assumption line).
DET55_ENUMS = {"crvUSD": ("instant_optimistic_counterfactual", "EMA_lag"),
               "GHO": ("instant", None),
               "LUSD": ("instant_with_fallback_counterfactual", "Tellor_fallback"),
               "BOLD": ("instant", None)}                                       # A-59


def det_55(b: Bundle, ctx) -> None:
    """Oracle-dependency table: a row per priced node, ema_window typed."""
    if getattr(b, "reserve", None) is not None:                       # A-67
        return _det_55_reserve(b, ctx)
    if getattr(b, "balance_sheet", None) is not None:                 # A-74
        return _det_55_balance_sheet(b, ctx)
    if b.synthetic is not None:                                       # A-35 (P-10.07)
        return _det_55_synthetic(b, ctx)
    priced = {n.address for n in b.nodes if n.value > 0}
    covered = {r.node_address for r in b.oracle_rows}
    if priced - covered:
        raise Level3(f"DET-55: no oracle row for priced node(s) {sorted(priced - covered)}")
    for r in b.oracle_rows:
        # DET-55's enum has TWO update-condition types (P-3.07 flag (v)). crvUSD
        # is all `ema_window`; GHO's Chainlink sources are `deviation_heartbeat`,
        # whose T-26 field is `heartbeat_s`. The check is dispatched on the type
        # rather than on one member's field, and a heartbeat that is not yet
        # SIGNED is present-and-empty, not zero: T-26 evaluates only where the
        # value exists, and the row names its adapter class so the absence says
        # which kind it is (P-4.08).
        uc = r.update_condition
        if uc.type == "ema_window":
            if uc.ema_window_s <= 0:
                raise Level3(f"DET-55: non-positive ema_window_s on {r.node_address}")
        else:
            # B-9: `heartbeat_s = {form, value, provenance}`, neither form = fail;
            # a `deviation_heartbeat` row carries `deviation` with its class-I
            # `analyst_supplied`; a `nav_schedule` row carries none (A-19).
            if uc.heartbeat_s is None or uc.heartbeat_s.value <= 0:
                raise Level3(f"DET-55: {r.node_address} heartbeat_s absent or non-positive")
            if uc.type == "deviation_heartbeat" and uc.deviation is None:
                raise Level3(f"DET-55: {r.node_address} deviation absent")
    want = DET55_ENUMS.get(b.header.token)
    if want is None:
        raise NotYetImplemented(f"DET-55: no assumption/counterfactual pair for "
                                f"{b.header.token}")
    bad = [r.node_address for r in b.oracle_rows
           if (r.assumption_applied, r.counterfactual_ref) != want]
    if bad:
        raise Level3(f"DET-55: {len(bad)} row(s) off {b.header.token}'s "
                     f"(assumption_applied, counterfactual_ref) {want}: {bad[:3]}")


A35_ATTESTED = {"update_condition_type": "attested",
                "staleness_check": "not_applicable_attested",
                "assumption_applied": "attested_value", "counterfactual_ref": None}


def _det_55_balance_sheet(b: Bundle, ctx) -> None:
    """A-73 / A-74 (memo #4 §7): every collateral and lockstake ilk with debt is priced by
    its Spot `pip` (the OSM); the allocator and RWA sleeves carry the `debt_value` row
    through their class nodes; the reference feeds are read at `run_block`."""
    st = b.balance_sheet.reads["FR-U03"].value
    unpriced = [i.ilk for i in b.balance_sheet.ilks
                if i.debt and i.registry_class in DET95_CLASSES and not int(st[i.ilk]["pip"], 16)]
    classes = {i.registry_class for i in b.balance_sheet.ilks if i.debt}
    missing = sorted(c for c in classes & {3, 5} if c not in ctx["class_nodes"])
    if unpriced or missing:
        raise Level3(f"DET-55: no pip on {unpriced}; no debt_value class row for {missing}")
    feed = b.balance_sheet.reads.get("FR-U17")
    if feed is None or any(p.block != b.header.run_block for p in feed.provenance):
        raise Level3("DET-55: the reference feed reads are absent or off run_block")


def _det_55_reserve(b: Bundle, ctx) -> None:
    """A-67 (memo #3 §4): every category node carries A-35's `attested` row; no node is
    priced by an oracle; the one market feed is read at `run_block` as a reference."""
    rows, cats = ctx["attested_rows"], set(ctx["category_nodes"])
    off = sorted(c for c in cats
                 if any(rows.get(c, {}).get(k) != v for k, v in A35_ATTESTED.items()))
    if off or b.oracle_rows:
        raise Level3(f"DET-55: attested rows off on {off}; oracle rows {len(b.oracle_rows)}")
    feed = b.reserve.reads.get(rp.tag(b.header.token, "feed"))
    if feed is None or any(p.block != b.header.run_block for p in feed.provenance):
        raise Level3("DET-55: the reference feed read is absent or off run_block")


def _det_55_synthetic(b: Bundle, ctx) -> None:
    """A-35: every disclosure-category node carries one `attested` row with the ruled
    fields; every buffer label row with an Ethereum address has its Chainlink
    reference feed read at `run_block` (the R-49 gap column at par, R-16)."""
    cats = set(b.synthetic.reads["FR-U20"].value)
    rows = ctx["attested_rows"]
    if cats - set(rows):
        raise Level3(f"DET-55: no attested row for categories {sorted(cats - set(rows))}")
    off = [c for c in cats if any(rows[c].get(k) != v for k, v in A35_ATTESTED.items())]
    if off:
        raise Level3(f"DET-55: attested rows off A-35's fields: {off}")
    feeds = set(b.synthetic.reads["FR-U28"].value)
    want = {s for s, r in ctx["label_rows"].items()
            if r.address != "none" and "buffer" in r.roles}
    if want - feeds:
        raise Level3(f"DET-55: no reference feed read for {sorted(want - feeds)}")


# --- DET-66 vocabularies and helpers (rubric line 102) -----------------------
R6_KINDS = frozenset({"none", "pausable", "capacity_limited",
                      "state_conditional", "notice_period"})
# Named implementer default: the `R1 = none` implication reads "R3-R7 n/a", but
# `r6_gates` is typed `list[dict]` on RedemptionPath, so the string "n/a" is not
# representable for R6. Its n/a IS the rubric's own exclusive `none` gate, which
# is the form P-3.40 read the emitted crvUSD block as satisfying.
R6_NA = [{"kind": "none", "param": None}]


def _resolves_on_bundle(b: Bundle, ref: str) -> bool:
    """Named implementer default for the rubric's "`C` references a bundle
    field" (R6) and "resolvable field ref" (R7): a dotted attribute path from
    the bundle root, e.g. `supply.total_supply`. No indexing, no calls."""
    cur: object = b
    for part in ref.split("."):
        if not part or not hasattr(cur, part):
            return False
        cur = getattr(cur, part)
    return True


def _resolves_by_identity(b: Bundle, path) -> bool:
    """R7 by IDENTITY, not index (ruled 2026-09-08).

    A per-instance capacity — GHO's R7 is one GSM's boxed balance — cannot be
    named by a dotted path from the bundle root, and admitting `[n]` would put
    a positional index in a ruled field where a renumbering silently changes
    the meaning. So `gsms.available_liquidity` names the TABLE and the field,
    and the row is the one whose identity the path already carries: the GSM
    whose `underlying_asset` is this path's R3. That is the same match DET-66
    performs three lines above, so no new correspondence is invented.
    """
    if "." not in path.r7_capacity:
        return False
    table, field = path.r7_capacity.split(".", 1)
    rows = getattr(b, table, None)
    if not isinstance(rows, list) or not isinstance(path.r3_received, list):
        return False
    want = set(path.r3_received)
    return any(getattr(r, "underlying_asset", None) in want and hasattr(r, field)
               for r in rows)


def _synthetic_terms(ref: str) -> list[str]:
    """NAMED IMPLEMENTER DEFAULT (P-10.09): an archetype-#2 R7 is
    `min(synthetic.reads.<FR>, synthetic.reads.<FR>)` - F1's capacity_redeem names
    two reads keyed by FR tag, which no dotted attribute path reaches."""
    if not (ref.startswith("min(") and ref.endswith(")")):
        return []
    terms = [t.strip() for t in ref[4:-1].split(",")]
    if not all(t.startswith("synthetic.reads.") for t in terms):
        return []
    return sorted(t.removeprefix("synthetic.reads.") for t in terms)


def _resolves_synthetic(b: Bundle, ref: str) -> bool:
    tags = _synthetic_terms(ref)
    return bool(tags) and b.synthetic is not None and all(
        t in b.synthetic.reads for t in tags)


def _is_figure(s: str) -> bool:
    """Named implementer default for R5's "figure or `none`": a plain decimal
    literal. Units belong to the sheet, not to this field."""
    try:
        Decimal(s)
    except Exception:
        return False
    return True


def det_66(b: Bundle, ctx) -> None:
    """R-blocks complete per path (rubric line 102; S1).

    Consequence as the rubric assigns it: **Level 3** for a missing block,
    **Level 2** for a malformed field. Both surface as a `Level3` raise - the
    harness convention, with `Check.level_on_fail` carrying the ruled level
    (DET-33 is the precedent for a two-level entry registered at 3).

    R1/R2/R9 are Pydantic `Literal`s on `RedemptionPath`, so their enum limbs
    are structurally guaranteed; they are asserted here anyway because the gate
    record is the artifact, not the type system (brief section 1).
    """
    paths = b.redemption_paths
    if not paths:
        raise Level3("DET-66: paths[] missing (empty) - Level 3, missing block")

    # --- token-level path count ---------------------------------------------
    token = b.header.token
    if token == "crvUSD":
        if len(paths) != 1 or paths[0].r1_path != "none":
            raise Level3(
                "DET-66: crvUSD requires exactly one path with R1 = none; got "
                f"{len(paths)} path(s) with R1 = {[p.r1_path for p in paths]}")
    elif token == "GHO":
        # P-4.08 replaces P-3.44's stub. The sheet rules "holder paths: 1 + N
        # GSMs" - one `module_on_chain` path per LIVE GSM plus the Aave
        # facilitator's `none`. Live-GSM identity is the DET-28 probe's, and
        # the count comes from `gsms[]`, which the registry enumerated - never
        # a configured number.
        modules = [p for p in paths if p.r1_path == "module_on_chain"]
        if len(modules) != len(b.gsms):
            raise Level3(
                f"DET-66: GHO requires one module_on_chain path per live GSM; "
                f"got {len(modules)} path(s) against {len(b.gsms)} GSM(s)")
        if not any(p.r1_path == "none" for p in paths):
            raise Level3("DET-66: GHO requires the Aave-facilitator path at R1 = none")
        boxed = {g.underlying_asset for g in b.gsms}
        for m in modules:
            if not isinstance(m.r3_received, list) or not set(m.r3_received) <= boxed:
                raise Level3(f"DET-66: GHO module path R3 must be a boxed asset; "
                             f"got {m.r3_received!r}")
    elif token == "LUSD":
        # P-4.16 replaces the last P-3.44 stub. The sheet rules "holder paths:
        # 1 — the reference profile": ONE `direct_on_chain` path, open to
        # anyone, paying native ETH. A trove owner repaying is the borrower
        # closing their own position, not a holder redemption, and is NOT a
        # second path (P-4.16).
        if len(paths) != 1 or paths[0].r1_path != "direct_on_chain":
            raise Level3(
                "DET-66: LUSD requires exactly one direct_on_chain path; got "
                f"{len(paths)} path(s) with R1 = {[p.r1_path for p in paths]}")
        if paths[0].r2_who != "anyone":
            raise Level3("DET-66: LUSD's path is open to anyone (sheet R2); got "
                         f"{paths[0].r2_who!r}")
    elif token == "BOLD":
        # A-59 (BOLD sheet, holder paths: 2): redemption and urgent redemption, both
        # `direct_on_chain`, open to anyone, each state_conditional + capacity_limited.
        if [p.r1_path for p in paths] != ["direct_on_chain"] * 2:
            raise Level3("DET-66: BOLD requires two direct_on_chain paths; got "
                         f"{[p.r1_path for p in paths]}")
        for p, param in zip(paths, ("branched.redeemable_branch_count",
                                    "branched.shut_down_branch_count"), strict=True):
            if p.r2_who != "anyone":
                raise Level3(f"DET-66: BOLD's paths are open to anyone; got {p.r2_who!r}")
            if [(g.get("kind"), g.get("param")) for g in p.r6_gates] != [
                    ("state_conditional", param), ("capacity_limited", None)]:
                raise Level3(f"DET-66: BOLD R6 = {{state_conditional({param}), "
                             f"capacity_limited}}; got {p.r6_gates}")
    elif token in rp.PROFILE:
        # A-67 (memo #3 §12): archetype #3's one issuer path off-chain, whitelisted, US
        # dollars at face value, pausable, no capacity figure, disclaimed (USDtb; RLUSD's
        # sheet signs the same values, P-14.02).
        if len(paths) != 1 or paths[0].r1_path != "issuer_offchain":
            raise Level3(f"DET-66: {token} requires exactly one issuer_offchain path; got "
                         f"{[p.r1_path for p in paths]}")
        p0 = paths[0]
        got = (p0.r2_who, p0.r3_received, p0.r4_rate, p0.r5_minimum,
               [g.get("kind") for g in p0.r6_gates], p0.r7_capacity, p0.r9_legal_claim)
        want = ("whitelisted", "US dollars", "face_value", "none", ["pausable"],
                "unbounded", "disclaimed")
        if got != want:
            raise Level3(f"DET-66: {token}'s path {got} differs from the sheet's {want}")
    elif token == "USDS":
        # A-74 (memo #4 §12; gate 12 question 18): one swap-module path, open to anyone,
        # paying the module's boxed gem at face value, pausable and capacity-limited, R9
        # no_pure_protocol.
        if len(paths) != 1 or paths[0].r1_path != "module_on_chain":
            raise Level3("DET-66: USDS requires exactly one module_on_chain path; got "
                         f"{[p.r1_path for p in paths]}")
        p0 = paths[0]
        gem = b.balance_sheet.reads["FR-U07"].value["gem"] if b.balance_sheet else None
        got = (p0.r2_who, p0.r3_received, p0.r4_rate, p0.r5_minimum,
               [g.get("kind") for g in p0.r6_gates], p0.r9_legal_claim)
        want = ("anyone", [gem], "face_value", "none", ["pausable", "capacity_limited"],
                "no_pure_protocol")
        if got != want:
            raise Level3(f"DET-66: USDS's path {got} differs from the sheet's {want}")
    elif token == "USDe":
        # A-39 (P-10.09): one `module_on_chain` path (EthenaMinting V2), R2 =
        # whitelisted, R6 = {capacity_limited, pausable}, R7 = globalMaxRedeemPerBlock
        # and the stablecoin-collateral sum (FR-U09, FR-U35), R9 = disclaimed. "R2
        # printed beside R8" is the report row's (commit 7), not this check's.
        if len(paths) != 1 or paths[0].r1_path != "module_on_chain":
            raise Level3(
                "DET-66: USDe requires exactly one module_on_chain path; got "
                f"{len(paths)} path(s) with R1 = {[p.r1_path for p in paths]}")
        p0 = paths[0]
        if p0.r2_who != "whitelisted":
            raise Level3(f"DET-66: USDe's path R2 = whitelisted (A-39); got {p0.r2_who!r}")
        if sorted(g.get("kind") for g in p0.r6_gates) != ["capacity_limited", "pausable"]:
            raise Level3(f"DET-66: USDe's R6 = {{capacity_limited, pausable}} (A-39); got "
                         f"{[g.get('kind') for g in p0.r6_gates]}")
        if _synthetic_terms(p0.r7_capacity) != ["FR-U09", "FR-U35"]:
            raise Level3("DET-66: USDe's R7 names globalMaxRedeemPerBlock (FR-U09) and "
                         f"the stablecoin-collateral sum (FR-U35); got {p0.r7_capacity!r}")
        if p0.r9_legal_claim != "disclaimed":
            raise Level3(f"DET-66: USDe's R9 = disclaimed (A-39); got {p0.r9_legal_claim!r}")
    else:
        raise NotYetImplemented(
            f"DET-66: the path-count clause for {token} is not implemented. "
            "No pilot token is unimplemented; a new token needs its clause "
            "ruled before it runs (P-4.16).")

    # --- per-path field rules, token-agnostic --------------------------------
    for i, p in enumerate(paths):
        at = f"DET-66[path {i}]"
        if p.r1_path not in ("direct_on_chain", "module_on_chain",
                             "issuer_offchain", "none"):
            raise Level3(f"{at}: R1 outside enum: {p.r1_path!r}")
        if p.r2_who not in ("anyone", "whitelisted", "borrowers_only", "no_one"):
            raise Level3(f"{at}: R2 outside enum: {p.r2_who!r}")
        if p.r9_legal_claim not in ("yes", "no_pure_protocol", "disclaimed"):
            raise Level3(f"{at}: R9 absent or outside enum: {p.r9_legal_claim!r}")

        na = p.r1_path == "none"

        # R3 - address list or `n/a`, and `n/a` iff R1 = none
        if (p.r3_received == "n/a") != na:
            raise Level3(f"{at}: R3 is `n/a` iff R1 = none "
                         f"(R1={p.r1_path!r}, R3={p.r3_received!r})")

        if na:
            # the implication: R2 = no_one, R3-R7 n/a, R9 present (checked above)
            if p.r2_who != "no_one":
                raise Level3(f"{at}: R1 = none requires R2 = no_one, "
                             f"got {p.r2_who!r}")
            for name, val in (("R4", p.r4_rate), ("R5", p.r5_minimum),
                              ("R7", p.r7_capacity)):
                if val != "n/a":
                    raise Level3(f"{at}: R1 = none requires {name} = 'n/a', "
                                 f"got {val!r}")
            if p.r6_gates != R6_NA:
                raise Level3(f"{at}: R1 = none requires R6 = the exclusive "
                             f"`none` gate {R6_NA}, got {p.r6_gates}")
        else:
            if not (p.r4_rate in ("face_value", "market")
                    or (p.r4_rate.startswith("face_minus_fee(")
                        and p.r4_rate.endswith(")"))):
                raise Level3(f"{at}: R4 outside "
                             "{face_value, face_minus_fee(range), market}: "
                             f"{p.r4_rate!r}")
            if p.r5_minimum != "none" and not _is_figure(p.r5_minimum):
                raise Level3(f"{at}: R5 must be a figure or `none`: "
                             f"{p.r5_minimum!r}")
            if (p.r7_capacity != "unbounded"
                    and not _resolves_on_bundle(b, p.r7_capacity)
                    and not _resolves_by_identity(b, p)
                    and not _resolves_synthetic(b, p.r7_capacity)):
                raise Level3(f"{at}: R7 must be a resolvable bundle field ref "
                             f"or `unbounded`: {p.r7_capacity!r}")

        # R6 - subset of the closed kind set, `none` exclusive, `C` resolves
        if not p.r6_gates:
            raise Level3(f"{at}: R6 empty; the empty form is the `none` gate")
        kinds = [g.get("kind") for g in p.r6_gates]
        outside = sorted(k for k in set(kinds) if k not in R6_KINDS)
        if outside:
            raise Level3(f"{at}: R6 kinds outside the closed set: {outside}")
        if "none" in kinds and len(kinds) != 1:
            raise Level3(f"{at}: R6 `none` is exclusive, got {kinds}")
        for g in p.r6_gates:
            if g.get("kind") == "state_conditional":
                c = g.get("param")
                if not isinstance(c, str) or not _resolves_on_bundle(b, c):
                    raise Level3(f"{at}: R6 state_conditional(C) must reference "
                                 f"a bundle field; got {c!r}")

        # R10 - {contract, function} + provenance, or {document, date}
        prov = p.r10_provenance
        if isinstance(prov, ContractRead):
            if not prov.source_contract or not prov.function:
                raise Level3(f"{at}: R10 contract read missing contract/function")
        elif isinstance(prov, AbsenceRead):
            # The absence form of {contract, function}: `function` is None by
            # construction and `method` + `evidence` carry the provenance. This
            # is the reading P-3.40 recorded for the emitted crvUSD block.
            if not prov.contract or not prov.method or not prov.evidence:
                raise Level3(f"{at}: R10 absence read missing "
                             "contract/method/evidence")
        elif isinstance(prov, AnalystSupplied):
            if not prov.source or prov.date is None:
                raise Level3(f"{at}: R10 document/date form incomplete")
        else:
            raise Level3(f"{at}: R10 provenance of unknown shape: {prov.kind}")


# --- DET-10 named implementer defaults (all P-3.43 unless stated) ------------
# The 10% denominator is the SET FILE's `freeze_discovery_total`, held fixed
# between refreshes so the threshold does not move as pool TVLs do. It is
# already baked into every row's `ratio_to_frozen_coverage`, so this constant is
# the threshold only.
DET10_SHARE_THRESHOLD = Decimal("0.10")
DET10_FREEZE_MAX_AGE_DAYS = 100          # R-a2; (f) via T-17
# (d)-i's scope: freeze-time reasons that are SIZE cuts, so a pool excluded
# only for being small can re-enter the test by growing. Structural reasons
# are excluded - see `det_10`.
DET10_SIZE_BASED_REASONS = frozenset({"added_since_freeze",
                                      "tail_beyond_freeze_coverage"})

DET29A_FIELDS = ("freeze_date", "freeze_block", "freeze_discovery_total", "freeze_coverage")
DET29A_WAIVER_PREFIX = "coverage unreachable at"


def det_29a(b: Bundle, ctx) -> tuple[str, int] | None:
    """Frozen set file properties (R-16, R-20; S1, Level 3; T-20 Level 1).

    RECORDED READINGS (Amin, P-7.03), not amendments: the set file's per-pool
    `tvl_at_par` IS DET-29(a)'s `freeze_tvl` (`PoolRow.freeze_tvl` is already
    copied from it); a waiver whose `reason` opens "coverage unreachable at …"
    is the rubric's record with its elaboration. The set file is parsed by
    `run.execute` into `ctx["frozen_set"]` — the harness does no file I/O.
    """
    from factory.freeze import DUST_FLOOR_USD, FREEZE_COVERAGE_TARGET
    fs = ctx["frozen_set"]
    missing = [k for k in DET29A_FIELDS if fs.get(k) is None]
    if missing or fs.get("chain_id") != 1:
        raise Level3(f"DET-29(a): set file fields missing {missing} or chain_id "
                     f"{fs.get('chain_id')!r} != 1")
    if not fs.get("scope", {}).get("par_eligibility"):
        raise Level3("DET-29(a): no declared par-at-balances valuation scope")
    for p in fs.get("pools", []):
        if p.get("tvl_at_par") is None:
            raise Level3(f"DET-29(a): pool {p.get('address')} has no freeze_tvl (tvl_at_par)")
        if not p.get("stabilizer") and p["tvl_at_par"] < DUST_FLOOR_USD:
            raise Level3(f"DET-29(a): non-stabilizer pool {p['address']} freeze_tvl "
                         f"{p['tvl_at_par']} < {DUST_FLOOR_USD}")
    coverage = Decimal(str(fs["freeze_coverage"]))
    if coverage >= FREEZE_COVERAGE_TARGET:
        return None
    w = fs.get("r20_waiver")
    if not w or not w.get("date") or not str(w.get("reason", "")).startswith(
            DET29A_WAIVER_PREFIX) or w.get("achieved_coverage") is None:
        raise Level3(f"DET-29(a): freeze_coverage {coverage} < {FREEZE_COVERAGE_TARGET} "
                     "without a waiver record {date, reason, achieved_coverage}")
    if Decimal(str(w["achieved_coverage"])) != coverage:
        raise Level3(f"DET-29(a): waiver achieved_coverage {w['achieved_coverage']} "
                     f"!= freeze_coverage {coverage}")
    return ("T-20", 1)


def det_10(b: Bundle, ctx) -> tuple[str, int] | None:
    """Frozen set integrity (rubric line 81; S1).

    Clause consequences EXACTLY as the rubric assigns them - (a) Level 3;
    (b)(d)(e) Level 2; (f) Level 1 via T-17 - and **no consequence for (c),
    because the rubric assigns none**. (c) is satisfied STRUCTURALLY: the three
    detector fields are required on `PoolDetectors`, which is required on
    `Bundle`, so a bundle without them cannot be constructed - Pydantic raises
    before any gate runs, and there is no runtime failure path here to attach a
    level to. Inventing one is what P-3.45's withdrawn `det_63` raise did; the
    missing level is on the rubric-amendment queue instead.
    """
    h = b.header

    # -- (a) Level 3: header stamps, and the chain to the event log ----------
    if not h.freeze_date or not h.frozen_set_hash:
        raise Level3("DET-10(a): header missing freeze_date / frozen_set_hash")
    ev = ctx["last_event"](ctx["event_log"], ("freeze", "intake_trigger"), h.token)
    if ev is None:
        raise Level3("DET-10(a): no logged freeze / intake_trigger event - the "
                     "set file is unchained")
    logged = getattr(ev, "set_file_hash", None)
    if logged is None:
        # Backfilled entry 1's shape: a sheet edit logged before any freeze
        # existed. FAIL CLOSED - no chain is not a passing chain.
        raise Level3(f"DET-10(a): last {ev.type} event ({ev.date}) carries a "
                     "null set_file_hash - no chain is not a passing chain")
    if logged != h.frozen_set_hash:
        raise Level3(f"DET-10(a): frozen_set_hash {h.frozen_set_hash} != last "
                     f"logged {ev.type} {logged} ({ev.date})")

    # -- (b) Level 2: every modeled pool is in the frozen set ---------------
    # A frozen pool that failed the disappearance read KEEPS its row (P-3.46
    # R5), so this exact-equality membership still holds and (d)-ii evaluates
    # from that row rather than from its absence.
    modeled = {r.address for r in b.pools if r.in_frozen_set}
    frozen = set(ctx["frozen_set_members"])
    if modeled != frozen:
        raise Level3(f"DET-10(b): modeled-vs-frozen mismatch; extra "
                     f"{sorted(modeled - frozen)}, missing {sorted(frozen - modeled)}")

    # -- (e) Level 2: every detection disclosed as a pool-table annotation ---
    d = b.pool_detectors
    by_addr = {r.address: r for r in b.pools}
    for field, needle in (("new_pool_above_floor", "new pool above the dust floor"),
                          ("frozen_pool_below_floor", "frozen pool below the dust floor"),
                          ("frozen_pool_tvl_change_gt_50pct", "TVL change > 50%")):
        for addr in getattr(d, field):
            row = by_addr.get(addr)
            if row is None:
                raise Level3(f"DET-10(e): {field} names {addr}, absent from pools[]")
            if not any(needle in a for a in row.annotations):
                raise Level3(f"DET-10(e): undisclosed detection - {addr} in "
                             f"{field} carries no matching annotation")

    # -- (d) Level 2 via T-10: exactly two events ---------------------------
    # (i) an above-floor non-F pool >= 10% of frozen-set coverage.
    #
    # The TEST is wider than the DETECTOR LIST, deliberately (review refinement
    # to P-3.46 R2). `new_pool_above_floor` holds `added_since_freeze` rows
    # only, because a pool the freeze already knew and listed must not re-flag
    # every run. But memo 5.6(i) reads "a new pool above the dust floor NOT IN
    # THE FROZEN SET", and `tail_beyond_freeze_coverage` is a SIZE cut - the
    # coverage rule's own - not a structural exclusion. A tail pool that grew
    # to >= 10% of coverage would otherwise never reach this test at all.
    #
    # Structural reasons stay OUT: `self_referential_wrapper` and
    # `volatile_collateral_circular` are section 5.4 judgments about what a
    # pool IS, and no amount of growth makes such a pool exit liquidity.
    for r in b.pools:
        if r.in_frozen_set:
            continue
        if r.exclusion_reason not in DET10_SIZE_BASED_REASONS:
            continue
        if r.ratio_to_frozen_coverage >= DET10_SHARE_THRESHOLD:
            return ("T-10", 2)
    # (ii) a frozen pool that has DISAPPEARED whose LAST-RUN share >= 10%.
    # Named default: last-run share comes from the prior bundle's pools[],
    # falling back to the set file's freeze_tvl ratios when the prior carries
    # none - true exactly once and disclosed via `baseline_source`.
    for r in b.pools:
        if not r.in_frozen_set:
            continue
        if not any("disappeared" in a for a in r.annotations):
            continue
        last = ctx["last_run_ratio"].get(r.address)
        if last is not None and last >= DET10_SHARE_THRESHOLD:
            return ("T-10", 2)

    # -- (f) Level 1 via T-17: freeze overdue -------------------------------
    # Evaluated against `header.run_date` (derived from the pinned
    # `block_timestamp`), NOT a wall clock, so re-running a stored bundle
    # through the harness gives the same answer.
    freeze_day = _dt.date.fromisoformat(h.freeze_date)
    if (h.run_date - freeze_day).days > DET10_FREEZE_MAX_AGE_DAYS:
        return ("T-17", 1)
    return None


# --------------------------------------------------------------- S2 --------
# The tree's four entries (P-5.01 R6). Each takes `(bundle, tree)` and is run
# by `factory.tree` through `run_tree_checks`, never by `run_harness`, so an
# ordinary run is unchanged. DET-17/DET-18 are S3 - Step 7.

TREE_TOL = Decimal("1e-6")
DET11_LABELS = {"terminal", "terminal_other_layer", "recurses", "recurses_truncated",
                "composite", "linked", "unlabeled"}
TREE_LABELS = ("terminal", "terminal_other_layer", "recurses", "recurses_truncated",
               "unlisted")


def _share_sum(s) -> Decimal:
    return sum((getattr(s, k) for k in TREE_LABELS), Decimal(0))


def _reserve_values(b: Bundle, t: VerifiabilityTree) -> list[tuple[str, int]]:
    """Archetype #3 (A-68): the (label, value) of each reserve-line node - the value from
    the bundle's examined lines through the tree's own line map."""
    label = {n.category: n.label for n in t.nodes}
    line_of = t.reserve["line_of"]
    if sorted(line_of.values()) != sorted(b.reserve.lines):
        raise Level3("DET-14(a): the tree's lines are not the bundle's examined lines")
    return [(label.get(c, "unlisted"), b.reserve.lines[line]) for c, line in line_of.items()]


def _balance_values(b: Bundle, t: VerifiabilityTree) -> list[tuple[str, int]]:
    """Archetype #4 (A-75): the (label, value) of each node, replayed from the bundle's
    reads by `balance_tree.node_values` with the rules the tree carries; the tree's node
    names must be the replay's."""
    from factory.balance_tree import node_values
    rows = node_values(b, t.balance_sheet["rules"])
    if sorted(n["name"] for n in rows) != sorted(n["name"] for n in t.balance_sheet["nodes"]):
        raise Level3("DET-14(a): the tree's nodes are not the bundle's replay")
    label = {n.category: n.label for n in t.nodes}
    return [(label.get(n["name"], "unlisted"), n["value"]) for n in rows]


def _category_values(b: Bundle, t: VerifiabilityTree) -> list[tuple[str, int]]:
    """Archetype #2 (P-10.07): the (label, value) of each disclosure-category node -
    the value from the bundle's FR-U20 read, the label from the tree's own row."""
    label = {n.category: n.label for n in t.nodes}
    return [(label.get(c, "unlisted"), v) for c, v in b.synthetic.reads["FR-U20"].value.items()]


def det_14(b: Bundle, t: VerifiabilityTree) -> None:
    """Backed-branch composition sums: (a) the sum of node values IS
    `backing_value`, exact; (b) classified shares + U = 1, each label replaying
    from the node values and from the bundle's own `share_of_backing`, 1e-6.
    Archetype #2: the node values are the six category amounts (FR-U20, D1)."""
    if (b.synthetic is not None or b.reserve is not None
            or getattr(b, "balance_sheet", None) is not None):
        rows = (_category_values if b.synthetic is not None else _reserve_values
                if b.reserve is not None else _balance_values)(b, t)
        backing = sum(v for _, v in rows)
        if t.root.backing_value != backing:
            raise Level3(f"DET-14(a): backing_value {t.root.backing_value} != sum of "
                         f"category values {backing}")
        if abs(_share_sum(t.shares) - 1) > TREE_TOL:
            raise Level3(f"DET-14(b): shares sum to {_share_sum(t.shares)}")
        for label in TREE_LABELS:
            by_value = Decimal(sum(v for lb, v in rows if lb == label)) / Decimal(backing)
            if abs(getattr(t.shares, label) - by_value) > TREE_TOL:
                raise Level3(f"DET-14(b): {label} replays as {by_value}")
        return None
    backing = sum(n.value for n in b.nodes)
    if t.root.backing_value != backing:
        raise Level3(f"DET-14(a): backing_value {t.root.backing_value} != sum of node "
                     f"values {backing}")
    if abs(_share_sum(t.shares) - 1) > TREE_TOL:
        raise Level3(f"DET-14(b): shares sum to {_share_sum(t.shares)}")
    for label in TREE_LABELS:
        by_value = Decimal(sum(n.value for n in b.nodes if n.label == label)) / Decimal(backing)
        by_share = sum((n.share_of_backing for n in b.nodes if n.label == label), Decimal(0))
        got = getattr(t.shares, label)
        if abs(got - by_value) > TREE_TOL or abs(got - by_share) > TREE_TOL:
            raise Level3(f"DET-14(b): {label} {got} replays as {by_value} / {by_share}")


def det_19(b: Bundle, t: VerifiabilityTree) -> None:
    """Denominator discipline: every share and bar is over `backing_value` and
    replays against it; nothing is over `supply_ruled`; the stabilizer line is
    an amount (P-6.01 R1 retired the pending literal)."""
    rows = (_category_values(b, t) if b.synthetic is not None
            else _reserve_values(b, t) if b.reserve is not None            # A-68
            else _balance_values(b, t) if getattr(b, "balance_sheet", None) is not None
            else [(n.label, n.value) for n in b.nodes])                    # P-10.07
    backing = Decimal(sum(v for _, v in rows))
    want = {"terminal": ("terminal",), "terminal_other_layer": ("terminal_other_layer",),
            "disclosure_dependent": ("recurses", "recurses_truncated")}
    if [x.name for x in t.bars] != list(want):
        raise Level3(f"DET-19: bars {[x.name for x in t.bars]} not in DET-17 order")
    for bar in t.bars:
        if bar.denominator != "backing_value":
            raise Level3(f"DET-19: bar {bar.name} over {bar.denominator}")
        v = Decimal(sum(val for lb, val in rows if lb in want[bar.name])) / backing
        if abs(bar.share - v) > TREE_TOL:
            raise Level3(f"DET-19: bar {bar.name} {bar.share} replays as {v}")
    for key in ("shares", "bars", "truncated_share", "truncated_nodes.share",
                "staleness.D.share"):
        if t.denominators.get(key) != "backing_value":
            raise Level3(f"DET-19: {key} declares {t.denominators.get(key)!r}")
    over_supply = {k for k, v in t.denominators.items() if v == "supply_ruled"}
    # P-5.01 R1 forbids a tree figure over `supply_ruled`; two carve-outs, each of
    # which replays: the off-mainnet facilitator line (P-5.01-A1, P-7.05) and the
    # stabilizer ceiling aggregate's share (P-5.01-A2, B-11d, DET-22).
    om_key, ceil_key = ("off_mainnet_line.share_of_supply_ruled",
                        "stabilizer_slice.ceiling_share_of_supply_ruled")
    if over_supply - {om_key, ceil_key}:
        raise Level3(f"DET-19: figure(s) declared over supply_ruled {sorted(over_supply)} "
                     "(R1 forbids it)")
    sl = t.stabilizer_slice
    if (sl is None) != (ceil_key not in over_supply):
        raise Level3("DET-19: the stabilizer ceiling share and its denominator declared apart")
    if sl is not None and abs(sl.ceiling_share_of_supply_ruled - Decimal(
            b.stabilizer.ceiling_aggregate) / Decimal(b.supply.supply_ruled)) > TREE_TOL:
        raise Level3("DET-19: the stabilizer ceiling share does not replay over supply_ruled")
    om = t.off_mainnet_line
    if (om is None) != (om_key not in over_supply):
        raise Level3("DET-19: off-mainnet line and its denominator declared apart")
    if om is not None:
        want = sum(f.bucket_level for f in b.facilitators if f.facilitator_class == "off_mainnet")
        if om.amount != want or abs(om.share_of_supply_ruled
                                    - Decimal(want) / Decimal(b.supply.supply_ruled)) > TREE_TOL:
            raise Level3("DET-19: off-mainnet line does not replay from facilitators[]")
    if t.denominators.get("root.stabilizer_debt") != "amount":
        raise Level3("DET-19: the stabilizer line is an amount")


def det_70(b: Bundle, t: VerifiabilityTree) -> None:
    """Token-level qualifier: `qualifier[]` and the banner replay exactly from
    `admin_surface`; a qualifying row needs a bucket; the shares are identical
    with the qualifier block removed."""
    from factory.tree import QUALIFYING, fold_shares, qualifier_of
    if getattr(b, "balance_sheet", None) is not None:                 # A-75
        rows, banner = qualifier_of(b)
        if any(r.delay_bucket is None for r in rows):
            raise Level3("DET-70: a qualifying row has no delay_bucket")
        if t.qualifier != rows:
            raise Level3("DET-70: qualifier[] does not replay from admin_surface")
        if t.banner != banner:
            raise Level3(f"DET-70: banner {t.banner!r} != replay {banner!r}")
        det_14(b, t)                    # the shares replay from the ledger reads alone
        return None
    if b.reserve is not None:                                         # A-68
        from factory.reserve_tree import qualifier_reserve
        rows, banner = qualifier_reserve(b)
        if any(r.delay_bucket is None for r in rows):
            raise Level3("DET-70: a qualifying row has no delay_bucket")
        if t.qualifier != rows:
            raise Level3("DET-70: qualifier[] does not replay from admin_surface")
        if t.banner != banner:
            raise Level3(f"DET-70: banner {t.banner!r} != replay {banner!r}")
        return None
    if b.synthetic is not None:                                       # A-51 (P-10.08)
        from factory.synthetic_tree import qualifier_synthetic
        rows, banner = qualifier_synthetic(b)
        if any(q.delay_bucket is None for q in rows):
            raise Level3("DET-70: a qualifying row has no delay_bucket")
        if t.qualifier != rows:
            raise Level3("DET-70: qualifier[] does not replay from admin_surface")
        if t.banner != banner:
            raise Level3(f"DET-70: banner {t.banner!r} != replay {banner!r}")
        det_14(b, t)                    # the shares replay from the category values alone
        return None
    rows, banner = qualifier_of(b)
    for q in rows:
        if q.delay_bucket is None:
            raise Level3(f"DET-70: qualifying row {q.power} has no delay_bucket")
    if t.qualifier != rows:
        raise Level3("DET-70: qualifier[] does not replay from admin_surface")
    if t.banner != banner:
        raise Level3(f"DET-70: banner {t.banner!r} != replay {banner!r}")
    neutral = b.model_copy(update={"admin_surface": [
        r.model_copy(update={"holder_type": "none", "holder_address": None})
        if r.power in QUALIFYING else r for r in b.admin_surface]})
    if fold_shares(neutral)[1] != t.shares:
        raise Level3("DET-70: shares move when the qualifier block is removed")


def det_11(b: Bundle, t: VerifiabilityTree) -> str | None:
    """Paired-asset labeling, row form. A `composite` row with no constituents
    skips the sum clause under a RECORDED scope condition (R6), returned."""
    frozen = {(p.address, a) for p in b.pools if p.in_frozen_set for a in p.paired_assets}
    if {(r.pool, r.address) for r in t.paired_assets} != frozen:
        raise Level3("DET-11: paired rows do not cover the frozen pools' paired assets")
    scope = None
    for r in t.paired_assets:
        if r.label not in DET11_LABELS:
            raise Level3(f"DET-11: {r.address} label {r.label!r} outside the DET-11 set")
        if r.label == "unlabeled":
            # DET-11 assigns this branch its level BY q (>= 5% Level 2, < 5%
            # Level 1, the row disclosed and the pool still modeled). q is
            # Step 6's, so no level is chosen here - recorded, never raised.
            scope = ("unlabeled paired asset: q owed at s = 2% on K-subset(0.90) — "
                     "T-18, Step 6; consequence per DET-11 branch, undetermined")
        if r.label == "composite":
            if r.constituents is None:
                scope = "composite constituent sum skipped: constituents owed (F4, C4)"
            elif abs(sum(Decimal(str(c["weight"])) for c in r.constituents) - 1) > TREE_TOL:
                raise Level3(f"DET-11: {r.address} constituent weights do not sum to 1")
        if r.label == "linked":
            if not r.source_tree or "@" not in r.source_tree or r.linked_shares is None:
                raise Level3(f"DET-11: {r.address} linked without source_tree or shares")
            if abs(_share_sum(r.linked_shares) - 1) > TREE_TOL:
                raise Level3(f"DET-11: {r.address} linked shares do not sum to 1")
    if t.paired_assets and (t.concentration is None or not t.concentration.label):
        raise Level3("DET-11: concentration line missing")
    return scope


# --- B-8 (P-7.01 R1): buckets (a)+(b) at S2 — pure over the bundle and tree ---
# Each registers at its rubric stage and level with `consumer = "tree"`, the
# module that already runs `fn(bundle, tree)`. A row that fails on today's data
# registers failing (P-6.08's DET-69 precedent); its scope or message names why.


def _token_address(b: Bundle) -> str:
    """The token's own address, from the provenance of its `totalSupply()` read
    — every adapter makes that read on the token itself."""
    p = b.supply.reads["total_supply"]
    if isinstance(p, ContractRead):
        return p.source_contract
    if isinstance(p, AbsenceRead):
        return p.contract
    raise Level3(f"unexpected provenance shape on total_supply: {p.kind}")  # P-10.03


def det_06(b: Bundle, t: VerifiabilityTree) -> str | None:
    """Position netting (R-2). (a) the token's own address is no node; (b) per
    market, Σ net_debt − Σ surplus = Σ gross_debt − Σ stablecoin_in_position
    exactly — the aggregate form of `net = max(gross − s, 0)`, `surplus =
    max(s − gross, 0)` (per-position rows live in the raw dump, P-3.05); (d) both
    disclosure sums present. (c)'s base-CR replay has no field yet."""
    token = _token_address(b)
    if any(n.address == token for n in b.nodes):
        raise Level3(f"DET-06(a): the token's own address {token} is a node")
    if not b.markets:
        return ("no markets[] rows: GHO originates on facilitators[], which carry no "
                "in-position stablecoin field; (c)'s base-CR replay has no field yet (B-10)")
    for m in b.markets:
        if min(m.net_debt_sum, m.surplus_sum, m.stablecoin_in_position_sum) < 0:
            raise Level3(f"DET-06(b): {m.symbol} negative netting sum")
        lhs = m.net_debt_sum - m.surplus_sum
        rhs = m.gross_debt_sum - m.stablecoin_in_position_sum
        if lhs != rhs:
            raise Level3(f"DET-06(b): {m.symbol} net − surplus {lhs} != gross − "
                         f"stablecoin_in_position {rhs} (surplus_sum {m.surplus_sum}, "
                         f"stablecoin_in_position_sum {m.stablecoin_in_position_sum})")
    return "(c)'s base-state CR replay is dormant: no printed base-CR field until B-10's table"


def det_16(b: Bundle, t: VerifiabilityTree) -> None:
    """Stabilizer-over-supply line (R-9): `X = Σ stabilizer debt / supply_ruled`
    (1e-6), present on every token, 0 where no stabilizer class exists. The
    rendered "0% — no stabilizer mechanism" literal is the S3 half."""
    debt = sum(o.current_debt for o in b.stabilizer.operations)
    x = Decimal(debt) / Decimal(b.supply.supply_ruled)
    if b.supply.stabilizer_over_supply is None:
        raise Level3("DET-16: stabilizer_over_supply absent")
    if abs(b.supply.stabilizer_over_supply - x) > TREE_TOL:
        raise Level3(f"DET-16: stabilizer_over_supply {b.supply.stabilizer_over_supply} "
                     f"replays as {x}")
    if not b.stabilizer.operations and b.supply.stabilizer_over_supply != 0:
        raise Level3("DET-16: no stabilizer class but a non-zero line")


def det_22(b: Bundle, t: VerifiabilityTree) -> str:
    """Stabilizer slice, S2 half (R-12): the slice value = Σ `current_debt`
    (the tree's `root.stabilizer_debt`), `ceiling_aggregate` = Σ `debt_ceiling`,
    both exact; every operation row carries its ceiling and utilization field.
    Labels, captions and the par/pro-cyclical line are the S3 half; the net
    position value itself is DET-05(c)'s field."""
    ops = b.stabilizer.operations
    debt, ceil = sum(o.current_debt for o in ops), sum(o.debt_ceiling for o in ops)
    if t.root.stabilizer_debt != debt:
        raise Level3(f"DET-22: root.stabilizer_debt {t.root.stabilizer_debt} "
                     f"!= Σ current_debt {debt}")
    if b.stabilizer.ceiling_aggregate != ceil:
        raise Level3(f"DET-22: ceiling_aggregate {b.stabilizer.ceiling_aggregate} "
                     f"!= Σ debt_ceiling {ceil}")
    if b.supply.supply_ruled <= 0:
        raise Level3("DET-22: supply_ruled must be positive for the % of supply")
    sl = t.stabilizer_slice
    if sl is None or (sl.debt, sl.ceiling_aggregate, sl.operation_count) != (debt, ceil, len(ops)):
        raise Level3("DET-22: the tree's stabilizer slice does not replay from the bundle")
    return (f"{len(ops)} operation rows; slice {debt}, ceiling {ceil}" if ops
            else "no stabilizer operations: slice 0, ceiling 0 (R-9)")


def _det_28_balance_sheet(b: Bundle, t: VerifiabilityTree) -> str:
    """A-75 (memo #4 §5; memo #1 §3): the swap module, found by registry class 6, is one
    backed-branch node - its boxed gem at the pocket's balance, up to its debt net of the
    module's pre-minted DAI, which is never backing - with the gem's §4 label."""
    p = b.balance_sheet.reads["FR-U07"].value
    mods = [i for i in b.balance_sheet.ilks if i.registry_class == 6 and i.debt]
    if [i.ilk for i in mods] != [p["ilk"]]:
        raise Level3(f"DET-28: class-6 ilks with debt {[i.ilk for i in mods]} != the module's")
    want = min(p["pocket_gem"] * 10 ** (18 - p["gem_decimals"]),
               max(0, mods[0].debt // 10 ** 27 - p["module_dai"]))
    hit = [n for n in t.balance_sheet["nodes"] if n["kind"] == "swap_module"]
    if len(hit) != 1 or hit[0]["value"] != want:
        raise Level3(f"DET-28: the module node {hit} != {want}")
    if hit[0]["label"] not in TREE_LABELS[:4]:
        raise Level3(f"DET-28: boxed node label {hit[0]['label']}")
    return (f"one swap-module node {hit[0]['name']}, value {want}; "
            f"module DAI {p['module_dai']} excluded")


def det_28(b: Bundle, t: VerifiabilityTree) -> str:
    """Asset-in-a-box (R-14b), over the assembly's existing enforcement
    (`gho._class_of`, `boxed_asset_walk`, `_boxed`). No GSM in the stabilizer
    table; `gsm_count` = live GSM rows; each boxed asset a backed-branch node
    with its §4 label, a balance read and a price read at `run_block`, and the
    feed address on the node row (DET-55 row required); probe provenance on the
    GSM row. GSM-minted supply inside `backed_supply` is DET-15's."""
    gsm_addrs = {g.address for g in b.gsms}
    for o in b.stabilizer.operations:
        if {o.operation_address, o.paired_pool_address} & gsm_addrs:
            raise Level3(f"DET-28: GSM {o.operation_address} in the stabilizer table")
    if b.counts.gsm_count != len(b.gsms):
        raise Level3(f"DET-28: gsm_count {b.counts.gsm_count} != {len(b.gsms)} GSM rows")
    if getattr(b, "balance_sheet", None) is not None:                 # A-75
        return _det_28_balance_sheet(b, t)
    if not b.gsms:
        return "gsm_count = 0 explicit; no GSM class on this token"
    nodes = {n.address: n for n in b.nodes}
    missing = []
    for g in b.gsms:
        if not {"getExposureCap()", "getAvailableLiquidity()"} <= set(g.reads):
            raise Level3(f"DET-28: GSM {g.address} has no probe provenance")
        n = nodes.get(g.underlying_asset)
        if n is None:
            raise Level3(f"DET-28: GSM {g.address} boxed asset {g.underlying_asset} is no node")
        if n.label not in TREE_LABELS[:4]:
            raise Level3(f"DET-28: boxed node {n.symbol} label {n.label}")
        price = [k for k, p in n.reads.items()
                 if isinstance(p, ContractRead) and p.block == b.header.run_block
                 and ("price" in k.lower() or "latestrounddata" in p.function.lower())]
        if not price:
            missing.append(f"{n.symbol}: no price read on the node row")
        if not getattr(n, "feed_address", None):
            missing.append(f"{n.symbol}: no feed address on the node row")
    if missing:
        raise Level3("DET-28: " + "; ".join(missing))
    return f"{len(b.gsms)} live GSMs, boxed nodes present"


# DET-34's closed reasons plus the one ruled extension (P-3.24 R-4: carried in
# DET-34's validity rules citing that entry).
DET34_REASONS = frozenset({"non_market_contract", "volatile_collateral_circular",
                           "tail_beyond_freeze_coverage", "added_since_freeze",
                           "self_referential_wrapper"})


def det_34(b: Bundle, t: VerifiabilityTree) -> str:
    """§5.4 exclusion reasons (over `freeze.classify_exclusions`, its existing
    enforcement): every above-floor non-F pool row carries exactly one reason
    from the closed set; `volatile_collateral_circular` only where a paired
    asset is a volatile node of the token; no F row carries a reason. The
    at-freeze `below_dust_floor` record is the set file's, written by
    `freeze.build_freeze` / `serialise_set_file`."""
    from factory.freeze import DUST_FLOOR_USD
    volatile = {n.address for n in b.nodes if n.node_class == "volatile"}
    listed = 0
    for p in b.pools:
        if p.in_frozen_set:
            if p.exclusion_reason is not None:
                raise Level3(f"DET-34: frozen pool {p.address} carries {p.exclusion_reason}")
            continue
        listed += 1
        if p.exclusion_reason not in DET34_REASONS:
            raise Level3(f"DET-34: {p.address} reason {p.exclusion_reason!r} outside the set")
        if p.tvl_at_par < DUST_FLOOR_USD and p.exclusion_reason != "added_since_freeze":
            raise Level3(f"DET-34: below-floor pool {p.address} listed, not counted")
        if p.exclusion_reason == "volatile_collateral_circular" and \
                not set(p.paired_assets) & volatile:
            raise Level3(f"DET-34: {p.address} circular without a volatile paired node")
    return (f"{listed} above-floor non-F rows reasoned; below_dust_floor at freeze is "
            "the set file's (freeze.build_freeze)")


# NAMED IMPLEMENTER DEFAULT (B-8): how `state_conditional(C)`'s C renders inside
# R8. The bundle's C is a FIELD REF (P-4.16 R3); the rubric's verified string
# renders the condition, `enforceable_unless_TCR<MCR (see R7)`, and the sheet's
# R6 cell names it `state_conditional(TCR < MCR)`. An unmapped ref is an error.
R8_CONDITION_TEXT = {"system_tcr": "TCR<MCR",
                     # A-59: BOLD's two state gates, named by their bundle fields
                     "branched.redeemable_branch_count": "no redeemable branch",
                     "branched.shut_down_branch_count": "branch not shut down"}


def _derive_r8(p) -> str:
    """DET-67's derivation (I-2, R-43), in its canonical order."""
    if p.r1_path == "none":
        return "n/a"
    if p.r1_path == "issuer_offchain":
        kinds = {g["kind"] for g in p.r6_gates}
        return ("enforceable_offchain" if p.r9_legal_claim == "yes" and kinds == {"none"}
                else "discretionary")
    kinds = [g["kind"] for g in p.r6_gates]
    unless = []
    if "pausable" in kinds:
        unless.append("paused")
    for g in p.r6_gates:
        if g["kind"] == "state_conditional":
            unless.append(R8_CONDITION_TEXT[g["param"]])
    s = "enforceable" + ("_unless_" + "_or_".join(unless) if unless else "")
    if "capacity_limited" in kinds:
        s += " (see R7)"
    for g in p.r6_gates:
        if g["kind"] == "notice_period":
            s += f" ({g['param']}-day notice)"
    return s


def det_67(b: Bundle, t: VerifiabilityTree) -> str:
    """R8 computed, never hand-keyed: `r8_source = computed` and `r8` equals
    the derivation from R1/R6/R9, string-exact, on every path."""
    bad = []
    for i, p in enumerate(b.redemption_paths):
        if p.r8_source != "computed":
            bad.append(f"path {i}: r8_source {p.r8_source}")
        want = _derive_r8(p)
        if p.r8 != want:
            bad.append(f"path {i} ({p.r1_path}): r8 {p.r8!r} != derived {want!r}")
    if bad:
        raise Level3("DET-67: " + "; ".join(bad))
    return f"{len(b.redemption_paths)} paths derive exactly"


def det_72(b: Bundle, t: VerifiabilityTree) -> str:
    """Non-qualifying powers ↔ R6 gates (R-40): for each on-chain path,
    `pausable ∈ R6` iff some held pause/freeze_asset/blacklist_address row's A7
    scope includes the path's R10 contract or its governing freezer."""
    freezers = {g.address: g.freezer_address for g in b.gsms}
    rows = [r for r in b.admin_surface
            if r.power in ("pause", "freeze_asset", "blacklist_address")
            and r.holder_type != "none"]
    bad, onchain = [], 0
    for i, p in enumerate(b.redemption_paths):
        if p.r1_path in ("none", "issuer_offchain"):       # not an on-chain path
            continue
        onchain += 1
        prov = p.r10_provenance
        if isinstance(prov, ContractRead):
            contract = prov.source_contract
        elif isinstance(prov, AbsenceRead):
            contract = prov.contract
        else:
            raise Level3(f"DET-72: path {i} R10 has unexpected provenance shape {prov.kind}")
        targets = {contract, freezers.get(contract)} - {None}
        matched = [r.power for r in rows if targets & set(r.scope)]
        marked = any(g["kind"] == "pausable" for g in p.r6_gates)
        if marked != bool(matched):
            bad.append(f"path {i} R10 {contract}: pausable {'marked' if marked else 'unmarked'}"
                       f", matching rows {matched or 'none'}")
    if bad:
        raise Level3("DET-72: " + "; ".join(bad))
    return (f"{onchain} on-chain paths consistent" if onchain else
            "no on-chain redemption path (R1 = "
            + ", ".join(sorted({p.r1_path for p in b.redemption_paths})) + ")")


def det_05(b: Bundle, t: VerifiabilityTree) -> str:
    """Stabilizer netting (R-14a), S2 (B-9, P-7.05 S13). (a) no node is the
    token or an operation address; (b) `credited_backing_value == 0`; (c) the
    paired leg attributable to the LP share at par replays; (d) `residual = LP
    position value - debt` replays - both in 18-dp units at par, floor (the
    adapter's named default). (e) is DET-25's."""
    token = _token_address(b)
    ops = b.stabilizer.operations
    bad_nodes = {n.address for n in b.nodes} & ({token} | {o.operation_address for o in ops})
    if bad_nodes:
        raise Level3(f"DET-05(a): backed-branch node(s) {sorted(bad_nodes)}")
    if b.stabilizer.credited_backing_value != 0:
        raise Level3("DET-05(b): credited_backing_value != 0")
    if not ops:
        return "no stabilizer operations: (c)/(d) not applicable"
    for o in ops:
        if None in (o.paired_asset_address, o.lp_balance, o.lp_total_supply,
                    o.net_non_self_referential_value, o.residual, o.protocol_lp_share):
            raise Level3(f"DET-05: {o.operation_address} position fields absent")
        paired = o.paired_asset_address
        dec = o.coin_decimals[paired]
        paired_18 = o.pool_composition[paired] * 10 ** (18 - dec)
        stable = sum(v for a, v in o.pool_composition.items() if a != paired)
        sup = o.lp_total_supply
        net = o.lp_balance * paired_18 // sup if sup else 0
        value = o.lp_balance * (paired_18 + stable) // sup if sup else 0
        if o.net_non_self_referential_value != net:
            raise Level3(f"DET-05(c): {o.operation_address} {o.net_non_self_referential_value} "
                         f"replays as {net}")
        if o.residual != value - o.current_debt:
            raise Level3(f"DET-05(d): {o.operation_address} residual replay")
        share = Decimal(o.lp_balance) / Decimal(sup) if sup else Decimal(0)
        if abs(o.protocol_lp_share - share) > TREE_TOL:
            raise Level3(f"DET-05: {o.operation_address} protocol_lp_share replay")
    return f"{len(ops)} operations net and residual replay at par"


DET15_BOUND = Decimal("0.001")          # (c): unexplained <= 0.1% of supply_ruled


def det_15(b: Bundle, t: VerifiabilityTree) -> str:
    """Supply decomposition (R-8), S2 (B-9, P-7.01 R2). (a) `supply_ruled` =
    `totalSupply` + burn-and-mint bridged amounts, each provenanced; (b) O per
    token - crvUSD Σ mint (`total_debt()` - `admin_fees()`, A-27) + Σ stabilizer debt,
    GHO Σ bucket levels, LUSD Σ trove gross debt; (c) residual = supply_ruled - O with named causes,
    unexplained <= 0.1% of `supply_ruled`, GHO exactly 0; (d) the bundle half -
    the tree's root carries the same `supply_ruled`."""
    sp = b.supply
    if "total_supply" not in sp.reads:
        raise Level3("DET-15(a): totalSupply read absent")
    burn = sum(x.amount for x in sp.bridges if x.bridge_type == "burn_and_mint")
    if any("amount" not in x.reads for x in sp.bridges):
        raise Level3("DET-15(a): a bridged amount without provenance")
    bs = getattr(b, "balance_sheet", None)
    if bs is not None:                                     # A-75: gate 12 question 4 A
        buf = bs.reads["FR-U05"].value
        if sp.supply_ruled != (bs.vat_debt - buf["vow_dai"]) // 10 ** 27:
            raise Level3("DET-15(a): supply_ruled != vat.debt - vat.dai(vow)")
    elif sp.supply_ruled != sp.total_supply + burn:
        raise Level3(f"DET-15(a): supply_ruled {sp.supply_ruled} != totalSupply + burn")
    token = b.header.token
    if token == "crvUSD":
        mint = [m for m in b.markets if m.origination_class == "mint"]
        if any(m.position_completeness.controller_admin_fees is None
               or "admin_fees" not in m.reads for m in mint):
            raise Level3("DET-15(b): admin_fees() read absent (A-27)")
        o = (sum(m.position_completeness.controller_total_debt
                 - m.position_completeness.controller_admin_fees for m in mint)  # A-27
             + sum(x.current_debt for x in b.stabilizer.operations))
    elif token == "GHO":
        o = sum(f.bucket_level for f in b.facilitators)
    elif token == "LUSD":
        o = sum(m.gross_debt_sum for m in b.markets)
    elif token == "BOLD":
        # A-59: recorded debt per branch; interest and batch fee not yet minted are in
        # no term, so the identity closes on minted supply with no named cause.
        o = sum(br.agg_recorded_debt + br.default_pool_debt for br in b.branched.branches)
    elif getattr(b, "balance_sheet", None) is not None:
        # A-75 (memo #4 §2; gate 12 question 4 A): O = Σ registry ilk debt; the residual is
        # named by the negative surplus buffer
        o = sum(i.debt for i in b.balance_sheet.ilks if i.in_registry) // 10 ** 27
    elif b.reserve is not None:
        # A-68 (memo #3 §2): A-29's form - O = mainnet totalSupply(); the evidence of the
        # only mint path is the mint-burn role's holder set read at run_block.
        if not all(b.reserve.role_holders.get(r)
                   for r in rp.profile(b.header.token)["mint_roles"]):
            raise Level3("DET-15(b): the mint role has no holder read (A-68, A-80)")
        o = sp.total_supply
        if sum(br.amount for br in sp.bridges) > o:
            raise Level3(f"DET-15(b): the bridge escrow exceeds O {o}")
    elif b.synthetic is not None:
        # A-29: O = mainnet totalSupply(), with minter() uniqueness as evidence that no
        # second mint path exists; residual zero by construction; holder classes.
        r = b.synthetic.reads
        if "minter" not in sp.reads or not r["FR-U02"].value:
            raise Level3("DET-15(b): minter() read absent (A-29)")
        o = sp.total_supply
        classes = (r["FR-U06"].value + r["FR-U07"].value["balance"]
                   + r["FR-U08"].value["balance"])
        if classes > o:
            raise Level3(f"DET-15(b): staked + cooling + escrow {classes} > O {o}")
    else:
        raise NotYetImplemented(f"DET-15(b): no O for {token}")
    if sp.origination_sum != o:
        raise Level3(f"DET-15(b): origination_sum {sp.origination_sum} != O {o}")
    if sp.residual != sp.supply_ruled - o:
        raise Level3("DET-15(c): residual != supply_ruled - O")
    named = sum(c.amount for c in sp.residual_causes)
    if any(not c.reads for c in sp.residual_causes):
        raise Level3("DET-15(c): a named cause without provenance")
    if sp.residual_unexplained is None or sp.residual_unexplained != sp.residual - named:
        raise Level3(f"DET-15(c): residual_unexplained {sp.residual_unexplained} != "
                     f"residual - named {sp.residual - named}")
    if token == "GHO" and sp.residual != 0:
        raise Level3(f"DET-15(c): GHO override 0, residual {sp.residual}")
    frac = Decimal(abs(sp.residual_unexplained)) / Decimal(sp.supply_ruled)
    if frac > DET15_BOUND:
        raise Level3(f"DET-15(c): unexplained {frac:.6%} of supply_ruled > 0.1%")
    if t.root.supply_ruled != sp.supply_ruled:
        raise Level3("DET-15(d): tree root supply_ruled differs")
    return (f"residual {sp.residual} = {len(sp.residual_causes)} named causes {named} + "
            f"unexplained {sp.residual_unexplained} ({frac * 100:.6f}% of supply_ruled)")


OFFVENUE_NOT_COMPUTED = "off-venue share: not computed"


def det_32(b: Bundle, t: VerifiabilityTree) -> str:
    """Off-venue share and the 25% trigger (O9), S2 (B-9). The route is carried
    in the scope text - `run_tree_checks` records strings - as DET-35's T-21 is:
    `T-02 (L1)` above 25% unrounded, `T-22 (L1)` when not computed; the dated
    §11.6 open point rides the T-02 text. A missing line, X without components
    or a wrong route fails."""
    o = b.offvenue_share
    if o is None:
        raise Level3("DET-32: offvenue_share line missing")
    if o.lineage != ["offvenue_llama"] or not o.source or not o.date:
        raise Level3("DET-32: source, date or lineage absent")
    comps = (o.dex_liquidity_total_discovered, o.curve_mainnet_liquidity)
    if o.x is None:
        if any(c is not None for c in comps) or o.literal != OFFVENUE_NOT_COMPUTED:
            raise Level3("DET-32: not-computed form carries components or a wrong literal")
        return f"T-22 (L1) off-venue share not computed — source {o.source}, fetched {o.date}"
    if any(c is None for c in comps) or comps[0] <= 0:
        raise Level3("DET-32: X without both components")
    want = Decimal(1) - Decimal(comps[1]) / Decimal(comps[0])
    if abs(o.x - want) > TREE_TOL:
        raise Level3(f"DET-32: X {o.x} replays as {want}")
    if not o.literal.endswith("% of discovered DEX liquidity lies outside modeled venues"):
        raise Level3(f"DET-32: literal {o.literal!r}")
    if o.x > Decimal("0.25"):
        return (f"T-02 (L1) off-venue share > 25%: X {o.x:.6f} ({comps[1]} / {comps[0]}); "
                f"open point memo §11.6, dated {o.date}")
    return f"X {o.x:.6f} ({comps[1]} / {comps[0]}), no trigger; fetched {o.date}"


def run_tree_checks(bundle: Bundle, tree: VerifiabilityTree) -> list[GateResult]:
    """The four S2 entries in DET-85's fail-closed shape: an exception is
    `error`, never `pass`. Every entry yields a result, so a rehearsal tree
    records WHICH failed; `factory.tree` routes on them (R2)."""
    results = []
    for chk in (c for c in CHECKS if c.stage == "S2" and c.consumer == "tree"
                and applies(c, bundle.header.token)):
        try:
            scope = chk.fn(bundle, tree)
            results.append(GateResult(entry_id=chk.entry_id, result="pass",
                                      scope_condition=scope if isinstance(scope, str) else None))
        except Level3:
            results.append(GateResult(entry_id=chk.entry_id, result="fail"))
        except Exception:                                   # DET-85 fail-closed
            results.append(GateResult(entry_id=chk.entry_id, result="error"))
    return results


# --------------------------------------------- S2, consumer "stress" --------
# B-2's five (P-6.04). Each takes `(bundle, tree, report)` and is run by
# `factory.stress` alone; `run_harness`'s ("S0","S1") filter and
# `run_tree_checks`' consumer filter both keep them unreachable elsewhere.

S_EXPECTED = (Decimal("0.005"), Decimal("0.01"), Decimal("0.02"), Decimal("0.05"))
DET31_EPSILON = Decimal("0.0005")                      # R-17's symmetric ε


def _frozen(b: Bundle) -> list[str]:
    return sorted(r.address for r in b.pools if r.in_frozen_set)


def det_24(b: Bundle, t: VerifiabilityTree, r: StressReport) -> str:
    """Stabilizer pools enter exit depth IN FULL (P-4): no LP-share carve-out,
    and no stabilizer pool may be missing from F.

    R-B2.5's IMPLEMENTABLE FORM, ruled 2026-09-12. DET-24's letter compares the
    solver's inputs to `pool_composition_at_block`, and NO SUCH FIELD EXISTS on
    `StabilizerOperation` — `det_20` requires only three read keys. So (a) is
    asserted as PROVENANCE rather than as value equality: every frozen pool's
    per-coin balance carries a `balances(i)` contract read at `run_block`, which
    is the only source the solver has, and no LP-share term appears anywhere in
    `exit_depth`. The rubric's wording is queued to B-3's amendment log; the
    scope condition returned here records the narrowing on the artifact.
    """
    for addr in _frozen(b):
        keys = [k for k in r.exit_depth.reads if k.startswith(f"{addr}.balances(")]
        if not keys:
            raise Level3(f"DET-24: no balances read recorded for frozen pool {addr}")
        for k in keys:
            read = r.exit_depth.reads[k]
            if not isinstance(read, ContractRead) or read.block != b.header.run_block:
                raise Level3(f"DET-24: {k} is not a contract read at run_block")
    frozen = set(_frozen(b))
    for op in b.stabilizer.operations:
        if op.paired_pool_address not in frozen:
            raise Level3(f"DET-24: stabilizer pool {op.paired_pool_address} is not "
                         "in the frozen set; no exclusion reason is permitted")
    for row in b.pools:
        if row.in_frozen_set and row.exclusion_reason is not None:
            raise Level3(f"DET-24: frozen pool {row.address} carries an "
                         f"exclusion_reason {row.exclusion_reason!r}")
    return ("DET-24(a) asserted as provenance, not value equality: "
            "`pool_composition_at_block` does not exist on the bundle (R-B2.5)")


def det_29bc(b: Bundle, t: VerifiabilityTree, r: StressReport) -> None:
    """K-subset selection replay. `"95"` is F by construction (R5); `"80"` and
    `"90"` are the shortest prefix by `tvl_at_par` at `run_block`, ties broken
    on ascending address."""
    from factory.stress import k_subsets
    frozen = [row for row in b.pools if row.in_frozen_set]
    want = k_subsets(frozen)
    got = r.exit_depth.k_subsets
    if set(got) != {"80", "90", "95"}:
        raise Level3(f"DET-29(b): k_subsets keys {sorted(got)}")
    if sorted(got["95"]) != _frozen(b):
        raise Level3("DET-29(b): the 95 subset is not F")
    for k in ("80", "90"):
        if sorted(got[k]) != sorted(want[k]):
            raise Level3(f"DET-29(b): subset {k} does not replay: {sorted(got[k])} "
                         f"vs {sorted(want[k])}")
        if not set(got[k]) <= set(got["95"]):
            raise Level3(f"DET-29(b): subset {k} is not a subset of F")
    head = next((p for p in r.exit_depth.depth_curve if p.s == Decimal("0.02")), None)
    if head is None or sorted(head.per_pool) != sorted(got["90"]):
        raise Level3("DET-29(b): the headline modeled set is not K-subset(0.90)")


def det_30(b: Bundle, t: VerifiabilityTree, r: StressReport) -> None:
    """Sensitivity table: exactly three rows, headline cell only."""
    rows = r.exit_depth.sensitivity_rows
    if [x.k for x in rows] != ["80", "90", "95"]:
        raise Level3(f"DET-30: rows {[x.k for x in rows]} not in 80/90/95 order")
    frozen = set(_frozen(b))
    for x in rows:
        if not set(x.pools) <= frozen:
            raise Level3(f"DET-30: row {x.k} names a pool outside F")
    if sorted(rows[2].pools) != sorted(frozen):
        raise Level3("DET-30: row 95 is not F")
    if not rows[0].depth_at_2pct <= rows[1].depth_at_2pct <= rows[2].depth_at_2pct:
        raise Level3(f"DET-30: depth not non-decreasing across K: "
                     f"{[x.depth_at_2pct for x in rows]}")
    head = next((p for p in r.exit_depth.depth_curve if p.s == Decimal("0.02")), None)
    if head is None or rows[1].depth_at_2pct != head.pool_depth:
        raise Level3("DET-30: row 90 does not equal the headline pool depth")


def det_31(b: Bundle, t: VerifiabilityTree, r: StressReport) -> None:
    """Depth curve: four points, s = 2% the headline, and the `get_dy` ground
    truth within ε = 0.05% on EVERY F pool (R-17)."""
    curve = r.exit_depth.depth_curve
    if [p.s for p in curve] != list(S_EXPECTED):
        raise Level3(f"DET-31: points {[str(p.s) for p in curve]} != the four ruled")
    for a, c in zip(curve, curve[1:], strict=False):   # offset slice: 4 vs 3
        if c.total < a.total or c.pool_depth < a.pool_depth:
            raise Level3(f"DET-31: depth decreases from s={a.s} to s={c.s}")
    for p in curve:
        if sum(p.per_pool.values()) != p.pool_depth:
            raise Level3(f"DET-31: per-pool depths do not sum at s={p.s}")
        if p.total != p.pool_depth + p.gsm_contribution:
            raise Level3(f"DET-31: total != pool_depth + gsm at s={p.s}")
    modeled = set(r.exit_depth.k_subsets.get("90", []))
    seen = {g.pool for g in r.exit_depth.ground_truth}
    if seen != modeled:
        raise Level3(f"DET-31: ground truth missing for {sorted(modeled - seen)}")
    for g in r.exit_depth.ground_truth:
        lo, hi = Decimal("0.98") - DET31_EPSILON, Decimal("0.98") + DET31_EPSILON
        if not (lo <= g.implied_price <= hi) or not g.within_epsilon:
            raise Level3(f"DET-31: {g.pool} implied marginal price "
                         f"{g.implied_price} outside [{lo}, {hi}]")


# ------------------------------------------------------- B-4b: the cells ----


def _cells(r: StressReport, member: str | None = None) -> list:
    return [c for c in r.cells if member is None or c.member == member]


def _axis_pairs(by: dict) -> list[tuple[str, str]]:
    """Adjacent Member-1 cells along each axis, the other two held fixed."""
    out = []
    shocks, lsts, lps = (20, 35, 50, 70), (0, 5, 10), (0, 30, 60)
    for d in lsts:
        for lp in lps:
            for x, y in zip(shocks, shocks[1:], strict=False):
                out.append((f"M1-s{x}-d{d}-lp{lp}", f"M1-s{y}-d{d}-lp{lp}"))
    for s in shocks:
        for lp in lps:
            for x, y in zip(lsts, lsts[1:], strict=False):
                out.append((f"M1-s{s}-d{x}-lp{lp}", f"M1-s{s}-d{y}-lp{lp}"))
    for s in shocks:
        for d in lsts:
            for x, y in zip(lps, lps[1:], strict=False):
                out.append((f"M1-s{s}-d{d}-lp{x}", f"M1-s{s}-d{d}-lp{y}"))
    return [(a, b) for a, b in out if a in by and b in by]


def det_37(b: Bundle, t: VerifiabilityTree, r: StressReport) -> str | None:
    """Cell set exact (47 / 23) — counts and IDs, never the scheme's word."""
    if not r.cells:
        return "no cells: a rehearsal on an empty cell set"
    ids = [c.id for c in r.cells]
    if len(ids) != len(set(ids)):
        raise Level3("DET-37: duplicate cell IDs")
    lst_live = any(n.lst_discount_applies and n.share_of_backing > 0 for n in b.nodes)
    want_m1 = 36 if lst_live else 12
    got = {m: len(_cells(r, m)) for m in ("M1", "M2", "M2_COMPOUND", "JOINT")}
    if got != {"M1": want_m1, "M2": 9, "M2_COMPOUND": 1, "JOINT": 1}:
        raise Level3(f"DET-37: counts {got}, expected M1 {want_m1} / 9 / 1 / 1")
    return f"{len(r.cells)} cells; LST axis {'live' if lst_live else 'collapsed'}"


def det_38(b: Bundle, t: VerifiabilityTree, r: StressReport) -> str | None:
    """Four metrics per cell; `m4` = the sheet's key set exactly, no composite."""
    if not r.cells:
        return "no cells"
    want = set(_m4_keys(b))
    for c in r.cells:
        if set(c.m4) != want:
            raise Level3(f"DET-38: {c.id} m4 key set differs: "
                         f"{sorted(set(c.m4) ^ want)}")
        for bad in ("hours_to_depeg", "composite", "score"):
            if bad in c.m4:
                raise Level3(f"DET-38: {c.id} carries a composite field {bad}")
    return f"m4 key set exact on {len(r.cells)} cells ({len(want)} keys)"


def _code_m4_keys(b: Bundle) -> tuple:
    """The cell builder's emission order for this bundle's shape — a GSM set is
    GHO's builder, a live stabilizer crvUSD's, neither LUSD's."""
    if b.branched is not None:                                     # BOLD (A-59)
        from factory.bold_cells import M4_KEYS as BOLD_KEYS
        return BOLD_KEYS
    if b.gsms:
        from factory.gho_cells import M4_KEYS as GHO_KEYS
        return GHO_KEYS
    if not b.stabilizer.operations:
        from factory.lusd_cells import M4_KEYS as LUSD_KEYS
        return LUSD_KEYS
    from factory.stress import M4_KEYS
    return M4_KEYS


# C5 (P-7.01 R8): DET-38's letter is "the sheet's `m4_fields[]`", and the mirror
# now carries it. The mirror's list reaches the pure check through this context
# variable, set by `run_stress_checks` for the duration of one run — NAMED
# IMPLEMENTER DEFAULT: the stress arity stays `fn(bundle, tree, report)` and the
# harness still does no file I/O of its own (P-3.43 ruling 1).
_M4_FIELDS: ContextVar[tuple[str, ...] | None] = ContextVar("m4_fields", default=None)
# DET-50's set file, the same way: the stress stage reads the bytes, the check
# verifies them against the bundle's `frozen_set_hash` (P-11.19).
_SET_FILE: ContextVar[bytes | None] = ContextVar("set_file", default=None)


def _m4_keys(b: Bundle) -> tuple:
    """The token's own `m4_fields[]`, from the mirror. The builder's constant
    must equal it in order; a difference is a DET-38 failure, because the cells
    were built to a key set the sheet does not carry. No mirror list = fail
    closed (DET-85: an exception is `error`, never `pass`)."""
    sheet_keys = _M4_FIELDS.get()
    if not sheet_keys:
        raise RuntimeError("DET-38: no m4_fields[] supplied from the mirror")
    code_keys = _code_m4_keys(b)
    if tuple(sheet_keys) != tuple(code_keys):
        raise Level3(f"DET-38: mirror m4_fields {list(sheet_keys)} != the cell "
                     f"builder's M4_KEYS {list(code_keys)}")
    return tuple(sheet_keys)


def det_39(b: Bundle, t: VerifiabilityTree, r: StressReport) -> str | None:
    """Metric 1: two readings, post headline, gap visible."""
    if not r.cells:
        return "no cells"
    for c in r.cells:
        if c.m1.gap != c.m1.post.ratio - c.m1.pre.ratio:
            raise Level3(f"DET-39: {c.id} gap != post - pre")
        for reading in (c.m1.pre, c.m1.post):
            if not (0 <= reading.share_below_100 <= 1):
                raise Level3(f"DET-39: {c.id} share_below_100 out of range")
    return "gap = post - pre on every cell; both readings present"


def det_40(b: Bundle, t: VerifiabilityTree, r: StressReport) -> str | None:
    """Metric 2: bad debt, and R-29's monotonicity along all three axes."""
    if not r.cells:
        return "no cells"
    for c in r.cells:
        if c.m2.bad_debt < 0:
            raise Level3(f"DET-40: {c.id} bad_debt < 0")
        want = (Decimal(c.m2.bad_debt) / Decimal(b.supply.supply_ruled)
                if b.supply.supply_ruled else Decimal(0))
        if abs(c.m2.pct_supply - want) > Decimal("1e-6"):
            raise Level3(f"DET-40: {c.id} pct_supply != bad_debt / supply_ruled")
    by = {c.id: c for c in _cells(r, "M1")}
    for a, z in _axis_pairs(by):
        if by[z].m2.bad_debt < by[a].m2.bad_debt:
            raise Level3(f"DET-40: bad_debt falls {a} -> {z} (R-29)")
    return "bad_debt >= 0, pct_supply replays, monotone on shock / LST / LP"


def det_41(b: Bundle, t: VerifiabilityTree, r: StressReport) -> str | None:
    """Metric 3, the LP-0 identity, and R-29 with R-B4.14's infinity.

    An UNDEFINED ratio is +infinity along the LP axis: the exit is exhausted,
    which is the most pressure there can be, not the least.
    """
    if not r.cells:
        return "no cells"
    # The identity is against the exit depth a holder actually faces at s = 2%
    # — pool depth PLUS the §5.10 venue term where one exists. DET-35 keeps the
    # GSM contribution on its own line; DET-41's "equals DET-31 depth(0.02)"
    # means the same quantity, which for a token with no GSM is the pool line
    # and for GHO is the total.
    _pt = next((p for p in r.exit_depth.depth_curve
                if p.s == Decimal("0.02")), None)
    d31 = None if _pt is None else (_pt.total if r.exit_depth.gsm_venues
                                    else _pt.pool_depth)
    for c in _cells(r, "M1"):
        if c.lp == 0 and d31 is not None and c.m3.exit_depth != d31:
            raise Level3(f"DET-41: {c.id} LP-0 exit_depth {c.m3.exit_depth} != "
                         f"DET-31 depth(0.02) {d31}")
        if c.m3.exit_depth == 0 and c.m3.forced_sell_volume > 0 \
                and c.m3.ratio is not None:
            raise Level3(f"DET-41: {c.id} zero depth with a defined ratio")
    by = {c.id: c for c in _cells(r, "M1")}
    inf = Decimal("1e30")
    for a, z in _axis_pairs(by):
        if a.rsplit("-lp", 1)[0] != z.rsplit("-lp", 1)[0]:
            continue                                   # the LP axis only
        x, y = by[a].m3.ratio, by[z].m3.ratio
        if (inf if y is None else y) < (inf if x is None else x):
            raise Level3(f"DET-41: m3.ratio falls {a} -> {z} (R-29)")
    undef = [c.id for c in r.cells if c.m3.ratio is None]
    return (f"LP-0 identity holds; {len(undef)} undefined ratio(s) treated as "
            "+infinity (R-B4.14)")


def _insulated(b: Bundle) -> bool:
    return not any(n.node_class == "stable" for n in b.nodes) and not b.gsms


def det_42(b: Bundle, t: VerifiabilityTree, r: StressReport) -> str | None:
    """A2 numerator rules. crvUSD: 0 with `reason = structurally_insulated`."""
    if not r.cells:
        return "no cells"
    ins = _insulated(b)
    for c in _cells(r, "M2") + _cells(r, "M2_COMPOUND"):
        if ins and c.m3.forced_sell_volume != 0:
            raise Level3(f"DET-42: {c.id} forced_sell != 0 on an insulated token")
    j = _cells(r, "JOINT")
    if j:
        m2 = next((c.m3.forced_sell_volume for c in _cells(r, "M2")), 0)
        want = j[0].m2.bad_debt + (0 if ins else m2)
        if j[0].m3.forced_sell_volume != want:
            raise Level3(f"DET-42: joint forced_sell {j[0].m3.forced_sell_volume} "
                         f"!= bad_debt_joint + m2_slice {want}")
    return ("structurally_insulated: every Member-2 numerator is 0 by "
            "construction" if ins else "numerators per token")


def det_43(b: Bundle, t: VerifiabilityTree, r: StressReport) -> str | None:
    """Structural-insulation presentation (R-22)."""
    if not r.cells:
        return "no cells"
    if not _insulated(b):
        return "not structurally insulated: the entry does not apply"
    for c in _cells(r, "M2") + _cells(r, "M2_COMPOUND"):
        if c.m3.ratio != Decimal(0):
            raise Level3(f"DET-43: {c.id} m3.ratio {c.m3.ratio} is not exactly 0")
    lit = r.assumptions.get("structural_insulation", "")
    if "structurally insulated; exposed through exit venues only" not in lit:
        raise Level3("DET-43: the structural-insulation literal is absent")
    # B-7: three FOUR-point curves, twelve values, on DET-31's own s grid.
    curves = r.assumptions.get("m2_curves")
    want_t = {"0.97", "0.93", "0.88"}
    want_s = {str(p.s) for p in r.exit_depth.depth_curve}
    if not isinstance(curves, dict) or set(curves) != want_t:
        raise Level3(f"DET-43: m2_curves must carry {sorted(want_t)}, got "
                     f"{sorted(curves) if isinstance(curves, dict) else type(curves).__name__}")
    n = 0
    for tgt, row in sorted(curves.items()):
        if not isinstance(row, dict) or set(row) != want_s:
            raise Level3(f"DET-43: curve {tgt} is not four-point on DET-31's "
                         f"grid {sorted(want_s)}")
        pts = [row[s] for s in sorted(row, key=Decimal)]
        if any(b < a for a, b in zip(pts, pts[1:], strict=False)):
            raise Level3(f"DET-43: curve {tgt} is not monotone in s")
        n += len(row)
    if n != 12:
        raise Level3(f"DET-43: {n} curve values, the entry requires twelve")
    # R-B7.1: each curve's s = 2% point replays against the corresponding LP-0
    # Member-2 cell — the entry's own clause, and the LP-0 qualifier is why the
    # haircut cells are not compared. The JOINT cell replays against the joint
    # target's value on the same grid.
    replays = 0
    for c in _cells(r, "M2") + _cells(r, "M2_COMPOUND") + _cells(r, "JOINT"):
        if c.lp != 0 or c.target is None:
            continue
        want = curves.get(str(c.target), {}).get("0.02")
        if want is None:
            raise Level3(f"DET-43: {c.id} target {c.target} has no curve")
        if c.m3.exit_depth != want:
            raise Level3(f"DET-43: {c.id} exit_depth {c.m3.exit_depth} != "
                         f"curve[{c.target}][0.02] {want}")
        replays += 1
    return (f"ten exact zeros, the literal, twelve curve values on DET-31's "
            f"grid with s = 2% marked, and {replays} LP-0 cell replays")


def det_44(b: Bundle, t: VerifiabilityTree, r: StressReport) -> str | None:
    """Counterfactual lines: present, under metric 4, never cells."""
    if getattr(r, "balance_sheet", None) is not None:                  # A-76
        from factory.balance_cells import CELL_COUNT, HEADLINES, HS, LP_FLIGHTS, PRICES, SHOCKS, XS
        want = ([c for c, _ in HS] + ["S1-max"]
                + [f"S2-p{int(p * 100)}-f{int(f * 100)}" for p in PRICES for f in LP_FLIGHTS]
                + [f"S3-d{int(d * 100)}" for d in SHOCKS] + [f"S4-x{int(x * 100)}" for x in XS])
        cells = r.balance_sheet["cells"]
        ids = [c["id"] for c in cells]
        if ids != want or len(ids) != CELL_COUNT:
            raise Level3(f"DET-44: cells {ids} != memo #4 §6's {CELL_COUNT}")
        need = {2: "cf.module_halted", 3: "cf.clippers_clear", 4: "cf.module_halted"}
        for c in cells:
            got = {ln["id"] for ln in c["counterfactual_lines"]}
            if c["row"] in need and need[c["row"]] not in got:
                raise Level3(f"DET-44: {c['id']} missing {need[c['row']]}")
            if got & set(ids):
                raise Level3(f"DET-44: {c['id']} uses a counterfactual ID as a cell")
        if r.balance_sheet["headlines"] != HEADLINES:
            raise Level3("DET-44: headlines differ from memo #4 §6")
        return f"{CELL_COUNT} cells, headline {HEADLINES['row1']}"
    if r.reserve is not None:                                          # A-68
        cells = r.reserve["cells"]
        ids = {c["id"] for c in cells}
        for c in cells:
            got = {ln["id"] for ln in c["counterfactual_lines"]}
            need = ({"cf.issuer_redeems_at_par"} if c["row"] == 1 else
                    {"cf.deposits_recovered"} if c["row"] == 2 else set())
            if not need <= got:
                raise Level3(f"DET-44: {c['id']} missing {sorted(need - got)}")
            if got & ids:
                raise Level3(f"DET-44: {c['id']} uses a counterfactual ID as a cell")
            if c["row"] == 1 and ((c["depeg_pressure_ratio"] is None)
                                  != (Decimal(c["exit_depth_2pct"]) == 0)):    # A-15
                raise Level3(f"DET-44: {c['id']} ratio is null off A-15's zero-depth case")
        want = [row1 for row1 in ("S1-x25-f0", "S1-x25-f30", "S1-x25-f60", "S1-x50-f0",
                                  "S1-x50-f30", "S1-x50-f60")]
        want += ["S2-bank", "S3-h050", "S3-h100", "S3-h300"]
        if [c["id"] for c in cells] != want:
            raise Level3(f"DET-44: cell set {[c['id'] for c in cells]} is not memo #3 §6's")
        return f"{len(cells)} cells; row 1 and row 2 lines present (A-68)"
    if r.synthetic is not None:                                       # A-45 (P-10.09)
        cells = r.synthetic["cells"]
        ids = {c["id"] for c in cells}
        for c in cells:
            got = {ln["id"] for ln in c["counterfactual_lines"]}
            need = ({"cf.basis_unwind_day0"} if c["row"] == 1 else
                    {"cf.cooldown_branch"} if c["row"] == 3 else set())
            if not need <= got:
                raise Level3(f"DET-44: {c['id']} missing {sorted(need - got)}")
            if got & ids:
                raise Level3(f"DET-44: {c['id']} uses a counterfactual ID as a cell")
        return f"{len(cells)} cells; row 1 and row 3 lines present (A-45)"
    if not r.cells:
        return "no cells"
    # The entry names a DIFFERENT required set per token: crvUSD `H1_kill`,
    # `H1_v1_contagion` and `EMA_lag`; GHO `H2_freezer` on Member 2, compound
    # and joint, with no H1 line and no EMA_lag — GHO has no LLAMMA, and §7's
    # instant-observation assumption is carried as a literal instead (R13).
    # LUSD's required ID is `Tellor_fallback` on every member — the entry's own
    # "rendered once per member" — with no H1 line, no H2 line and no EMA_lag.
    if b.gsms:
        need = {"M1": set(), "JOINT": {"H2_freezer"},
                "M2": {"H2_freezer"}, "M2_COMPOUND": {"H2_freezer"}}
    elif b.branched is not None:         # A-59: no required ID for BOLD
        need = {m: set() for m in ("M1", "M2", "M2_COMPOUND", "JOINT")}
    elif not b.stabilizer.operations:
        need = {m: {"Tellor_fallback"}
                for m in ("M1", "M2", "M2_COMPOUND", "JOINT")}
    else:
        need = {"M1": {"H1_kill", "EMA_lag"},
                "JOINT": {"H1_kill", "EMA_lag", "H1_v1_contagion"},
                "M2": {"H1_v1_contagion"}, "M2_COMPOUND": {"H1_v1_contagion"}}
    for c in r.cells:
        ids = {ln.id for ln in c.counterfactual_lines}
        if not need[c.member] <= ids:
            raise Level3(f"DET-44: {c.id} missing {sorted(need[c.member] - ids)}")
        if c.id in ids:
            raise Level3(f"DET-44: {c.id} uses a counterfactual ID as an axis")
    ema = [ln for c in r.cells for ln in c.counterfactual_lines
           if ln.id == "EMA_lag"]
    if any(not ln.approximation_flag for ln in ema):
        raise Level3("DET-44: EMA_lag without approximation_flag")
    if not ema and not r.assumptions.get("oracle_assumption"):
        raise Level3("DET-44: a token with no EMA_lag line must state §7's "
                     "oracle assumption as a literal instead (R13)")
    tel = [ln for c in r.cells for ln in c.counterfactual_lines
           if ln.id == "Tellor_fallback"]
    # R-23: the line carries verified constants and a scope statement, never a
    # computed value, and `metric_affected = none` is the entry's own.
    for ln in tel:
        if ln.value_primary is not None or ln.value_counterfactual is not None:
            raise Level3("DET-44: Tellor_fallback carries a computed value "
                         "(R-23 allows constants and a scope statement only)")
        if ln.metric_affected != "none":
            raise Level3("DET-44: Tellor_fallback metric_affected must be none")
        if TELLOR_SCOPE not in ln.assumption_text:
            raise Level3("DET-44: Tellor_fallback is missing R-23's scope literal")
    # The message stays byte-stable for a token with no Tellor line: adding a
    # clause unconditionally would move crvUSD's and GHO's promoted artifacts,
    # which B-6 is not allowed to do beyond the DET-51 row.
    return (f"required IDs on every cell; {len(ema)} EMA_lag lines flagged"
            + (f"; {len(tel)} Tellor_fallback lines" if tel else ""))


def det_48(b: Bundle, t: VerifiabilityTree, r: StressReport) -> str | None:
    """Shock grid exact; reference points context-only (R14's literal)."""
    if not r.cells:
        return "no cells"
    got = {c.shock for c in _cells(r, "M1")}
    want = {Decimal("-0.20"), Decimal("-0.35"), Decimal("-0.50"), Decimal("-0.70")}
    if got != want:
        raise Level3(f"DET-48: shock grid {sorted(got)} != {sorted(want)}")
    vol = {n.address for n in b.nodes if n.node_class == "volatile"}
    rows = {row.get("node") for row in r.reference_points}
    if not vol <= rows:
        raise Level3(f"DET-48: no reference row for {sorted(vol - rows)}")
    for row in r.reference_points:
        if row.get("literal") != "reference point unavailable" and not row.get("source"):
            raise Level3(f"DET-48: {row.get('node')} row without literal or source")
    return f"grid exact; {len(rows)} reference rows carrying R14's literal"


def det_49(b: Bundle, t: VerifiabilityTree, r: StressReport) -> str | None:
    """LST-discount axis as modifier; the headline is d = 0."""
    if not r.cells:
        return "no cells"
    got = {c.lst for c in _cells(r, "M1")}
    # The entry's own LUSD clause: "axis absent, no `d` field rendered". Where
    # no node carries `lst_discount_applies`, there is nothing for the modifier
    # to modify, and the axis must be ABSENT rather than present-and-inert —
    # which is what DET-37 already counts as the collapsed 12.
    live = any(n.lst_discount_applies and n.share_of_backing > 0 for n in b.nodes)
    if not live:
        if got != {Decimal("0")}:
            raise Level3(f"DET-49: no node carries lst_discount_applies, so the "
                         f"axis must be absent; found {sorted(got)}")
        return "no LST node: the axis is absent, every Member-1 cell at d = 0"
    if got != {Decimal("0"), Decimal("0.05"), Decimal("0.10")}:
        raise Level3(f"DET-49: LST axis {sorted(got)}")
    head = [c for c in r.cells if c.id == "M1-s50-d0-lp0"]
    if not head or head[0].lst != 0:
        raise Level3("DET-49: the headline cell must be d = 0")
    return "axis {0, 0.05, 0.10}; headline M1-s50-d0-lp0 at d = 0"


def det_23c(b: Bundle, t: VerifiabilityTree, r: StressReport) -> str | None:
    """Zero-credit clause (c): the metric lineages carry no `stabilizer_*`."""
    if not r.cells:
        return "no cells"
    allowed = {"collateral_read", "debt_read", "price_read", "attribution",
               "liquidation_model", "depth_model", "gsm_read",
               "supply_attribution", "gsm_supply"}
    for c in r.cells:
        if not c.lineage:
            raise Level3(f"DET-23(c): {c.id} carries no lineage")
        bad = [x for x in c.lineage if str(x).startswith("stabilizer_")]
        if bad:
            raise Level3(f"DET-23(c): {c.id} lineage contains {bad}")
        outside = [x for x in c.lineage if x not in allowed]
        if outside:
            raise Level3(f"DET-23(c): {c.id} lineage outside the set: {outside}")
    return f"no stabilizer_* in any of {len(r.cells)} cell lineages"


def det_32_lineage(b: Bundle, t: VerifiabilityTree, r: StressReport) -> str:
    """DET-32's last clause, S2/stress (B-9): `exit_depth` lineage contains no
    `offvenue_*` - no cell lineage and no exit-depth read draws on the off-venue
    fetch."""
    bad = [c.id for c in r.cells if any(str(x).startswith("offvenue_") for x in c.lineage)]
    if bad:
        raise Level3(f"DET-32: offvenue_* in cell lineage {bad[:3]}")
    keys = [k for k in r.exit_depth.reads if "offvenue" in k or "llama.fi" in k]
    if keys:
        raise Level3(f"DET-32: exit_depth reads draw on the off-venue fetch {keys[:3]}")
    return f"no offvenue_* in {len(r.cells)} cell lineages or exit_depth reads"


def det_25(b: Bundle, t: VerifiabilityTree, r: StressReport) -> str | None:
    """Stabilizer debt excluded from forced-sell volume, every cell."""
    if not r.cells:
        return "no cells"
    for c in _cells(r, "M1"):
        if c.m3.forced_sell_volume != c.m2.bad_debt:
            raise Level3(f"DET-25: {c.id} Member-1 forced_sell != bad_debt")
    for c in r.cells:
        if any(str(x).startswith("stabilizer_") for x in c.lineage):
            raise Level3(f"DET-25: {c.id} forced-sell lineage has stabilizer_*")
    return "Member-1 forced_sell == bad_debt on every cell; no stabilizer source"


def det_52(b: Bundle, ctx) -> str | None:
    """Collateral-sell-side bound as a disclosed assumption (R-26), S1.

    "every `node_class = volatile` node of crvUSD and GHO has
    `sell_side_capacity {value, source, date}` … a volatile node without a
    parameter = Level 3". LUSD's one volatile node carries the entry's literal
    instead of a number, which is why the check tests PRESENCE and the three
    keys rather than numeracy — the exempt row is a complete parameter.

    THE STALE-DATE BRANCH HAS NO TRIGGER. The entry says "`date ≥ freeze_date`
    else Level 2", but §3's table is closed (DET-12) and carries no row for a
    sell-side parameter dated before the freeze. `det_10`'s (c) clause set the
    precedent for exactly this gap: no consequence is invented at runtime, the
    condition is recorded in the scope line, and the missing row goes on the
    rubric-amendment queue. All 19 values are dated 2026-09-12, at or after
    every `freeze_date`, so the branch does not fire today.
    """
    missing, stale = [], []
    for n in b.nodes:
        if n.node_class != "volatile":
            continue
        p = n.sell_side_capacity
        if not p or not all(p.get(k) for k in ("value", "source", "date")):
            missing.append(n.symbol)
        elif b.header.freeze_date and p["date"] < b.header.freeze_date:
            stale.append(f"{n.symbol} {p['date']}")
    if missing:
        raise Level3(f"DET-52: volatile node(s) without a sell-side parameter "
                     f"{sorted(missing)} — the bound is a disclosed assumption, "
                     "never a default")
    if stale:
        return (f"sell-side parameter(s) dated before freeze_date "
                f"{b.header.freeze_date}: {sorted(stale)} — the entry assigns "
                "Level 2 but §3's closed table has no trigger for it; queued to "
                "the rubric-amendment log, no level invented here")
    return None


def det_45(b: Bundle, t: VerifiabilityTree, r: StressReport) -> str | None:
    """H1 effective vs. naive headroom (O12/A-5), S2.

    The replay is the DEPLOYED regulator's, not the rubric's printed form: the
    ratio carries the source's `+1` wei denominator guard (R-B4.2, A-13 queued)
    and the root is `isqrt` on 1e18 (R-B4.3). Killed-Provide keepers contribute
    0; `effective <= naive` is exact.

    DORMANT until the cells exist: "every Member 1 cell's crash-path capacity
    term = `effective` (1e-6)" is B-4b's, named here rather than left silent —
    the DET-50 precedent. A zero-cell report cannot exercise it.
    """
    from factory.llamma import Keeper, headroom

    m = r.mechanism
    if m.effective_headroom is None:
        if b.stabilizer.operations:
            raise Level3("DET-45: the token has keepers but no headroom was folded")
        return "no stabilizer: H1 does not apply to this token"
    st = (m.llamma.keeper_state if m.llamma else {})
    if set(st) != {o.operation_address for o in b.stabilizer.operations}:
        raise Level3("DET-45: recorded keeper set != the bundle's")
    for o in b.stabilizer.operations:
        row = st[o.operation_address]
        if (row["debt"], row["balance"], row["ceiling"]) != (
                o.current_debt, o.balance, o.debt_ceiling):
            raise Level3(f"DET-45: {o.operation_address} state disagrees with the bundle")
    keepers = [Keeper(address=o.operation_address, debt=o.current_debt,
                      balance=o.balance, ceiling=o.debt_ceiling,
                      killed_provide=o.is_killed_provide,
                      killed_withdraw=o.is_killed_withdraw)
               for o in b.stabilizer.operations]
    eff, naive, per = headroom(keepers, *_alpha_beta(b))
    if (eff, naive) != (m.effective_headroom, m.naive_headroom):
        raise Level3(f"DET-45: replay {eff}/{naive} != recorded "
                     f"{m.effective_headroom}/{m.naive_headroom}")
    if eff > naive:
        raise Level3(f"DET-45: effective {eff} > naive {naive}")
    for a, row in per.items():
        if row["allowed"] != st[a]["allowed"]:
            raise Level3(f"DET-45: {a} allowed replay {row['allowed']} != "
                         f"recorded {st[a]['allowed']}")
    killed = sorted(a for a, row in st.items() if row["killed_provide"])
    return (f"effective {eff} <= naive {naive}; killed-Provide {killed or 'none'}; "
            "the per-cell capacity-term limb is dormant until B-4b")


def _alpha_beta(b: Bundle) -> tuple[int, int]:
    """α and β from the bundle's stabilizer block — the run's own reads, put
    through the ONE scaling site so the check cannot drift from the fold."""
    from factory.llamma import scale_alpha_beta
    return scale_alpha_beta(b.stabilizer.alpha, b.stabilizer.beta)


def det_26(b: Bundle, t: VerifiabilityTree, r: StressReport) -> str | None:
    """Crash-path trajectory (Member 1), S2 — BASE INPUTS ONLY at B-4a.

    The entry is entirely per-cell: `m4.stabilizer_debt_post_cell`,
    `ceiling_aggregate`, `utilization_post_cell` (replay 1e-6) and
    `stabilizer_debt_post_cell >= current_debt`. With no cells there is nothing
    to replay, so what is asserted here is that the base input the per-cell
    arithmetic starts from is present and equals the bundle's. The per-cell
    limb activates at B-4b.
    """
    m = r.mechanism
    if not b.stabilizer.operations:
        return "no stabilizer: Member 1's trajectory has no crvUSD-shaped term"
    if m.ceiling_aggregate != b.stabilizer.ceiling_aggregate:
        raise Level3(f"DET-26: ceiling_aggregate {m.ceiling_aggregate} != the "
                     f"bundle's {b.stabilizer.ceiling_aggregate}")
    if not r.cells:
        return ("base inputs present; stabilizer_debt_post_cell / "
                "utilization_post_cell dormant until the cells exist")
    # THE PER-CELL LIMB, activated at B-4b (R-B4.13).
    cur = sum(o.current_debt for o in b.stabilizer.operations)
    # SCOPE, from the entry itself: "every Member 1 cell AND THE JOINT CELL".
    # Member-2 and compound cells carry the key as R-B3.10 requires - 0 with a
    # reason naming the member - and DET-26 does not assert over them.
    for c in [x for x in r.cells if x.member in ("M1", "JOINT")]:
        post = c.m4.get("stabilizer_debt_post_cell")
        post = post.get("value") if isinstance(post, dict) else post
        if not isinstance(post, int):
            raise Level3(f"DET-26: {c.id} stabilizer_debt_post_cell is not an int")
        if post < cur:
            raise Level3(f"DET-26: {c.id} stabilizer_debt_post_cell {post} < "
                         f"current_debt {cur}")
        util = c.m4.get("utilization_post_cell")
        util = util.get("value") if isinstance(util, dict) else util
        if util is None:
            raise Level3(f"DET-26: {c.id} utilization_post_cell absent")
    return (f"ceiling_aggregate matches; per-cell trajectory asserted on "
            f"{len(r.cells)} cells")


def det_27(b: Bundle, t: VerifiabilityTree, r: StressReport) -> str | None:
    """Confidence-crisis burn capacity (Member 2) (R-12), S2.

    "`m4.burn_capacity == current_debt` at `run_block` (exact integer); any
    derivation from `debt_ceiling` = fail" — asserted now, against the bundle's
    own debt sum, because it is base state and not per-cell. The
    `withdraw_allowed` state reads must be present. The quantities-only
    rendering limb is B-4b's.
    """
    m = r.mechanism
    if not b.stabilizer.operations:
        return "no stabilizer: no burn capacity term"
    want = sum(o.current_debt for o in b.stabilizer.operations)
    if m.burn_capacity != want:
        raise Level3(f"DET-27: burn_capacity {m.burn_capacity} != Σ current_debt {want}")
    if set(m.withdraw_allowed) != {o.operation_address for o in b.stabilizer.operations}:
        raise Level3("DET-27: withdraw_allowed state reads missing")
    return ("burn_capacity == Σ current_debt exact; withdraw_allowed present; "
            "the quantities-only rendering limb is dormant until B-4b")


def det_69(b: Bundle, t: VerifiabilityTree, r: StressReport) -> str | None:
    """Live-model-input rows marked, lineage-consistent (R-15), S2.

    Either direction: a row marked `live_model_input` must be consumed, and a
    field consumed by this run's capacity lineage must be marked. B-4a is the
    block that finally CONSUMES α, β and the kill flag, so the check can fail
    here in a way it could not before.
    """
    marked = {row.power for row in b.admin_surface if row.live_model_input}
    consumed: set[str] = set()
    if r.synthetic is not None:                                       # A-47 (P-10.09)
        # row 3 reads cooldownDuration() (set_parameters) for its branch and
        # globalMaxRedeemPerBlock (set_ceiling) for capacity_redeem
        consumed |= {"set_parameters", "set_ceiling"}
    if r.mechanism.effective_headroom is not None:
        # α and β enter `_get_max_ratio`; the kill flag gates each keeper's term
        consumed |= {"set_parameters", "pause"}
    if r.mechanism.h2_routing:
        # B-5: DET-46's routing is now computed, so GHO's EMERGENCY_ADMIN row
        # finally has the consumer R18's mark promised it.
        consumed |= {"pause"}
    if marked != consumed:
        raise Level3(f"DET-69: marked {sorted(marked)} != consumed {sorted(consumed)}")
    for row in b.admin_surface:
        if row.live_model_input and not row.consumed_by:
            raise Level3(f"DET-69: {row.power} marked live but carries no consumed_by")
    return f"marked == consumed == {sorted(marked) or 'none'}"


TELLOR_SCOPE = ("modeled outcome unchanged under primary; fallback engaged "
                "does not alter stock-only capacity")


def det_51(b: Bundle, t: VerifiabilityTree, r: StressReport) -> str | None:
    """LUSD H3 / H4 specifics (§6.3 H3, H4; §12 `state_conditional`), S2.

    Scope is LUSD's shape — a trove book with a Stability Pool and no
    stabilizer, no GSM. On the other two tokens the entry does not apply and
    the check says so rather than passing vacuously.

    Five conditions, each the entry's own: `sp_effective_cell` replays
    `sp_balance × (1 − LP_cell)`; `redistributed_positions_below_100` IS
    `m2.bad_debt`; `recovery_mode_flag` IS `tcr_post < CCR`; H4's
    `redemption_capacity` is absent from Member 1 with the entry's reason and
    present elsewhere; and the TCR gate zeroes it EXACTLY below MCR.
    """
    if b.gsms or b.stabilizer.operations:
        return "not a trove book: DET-51's H3/H4 specifics do not apply"
    if not r.cells:
        return "no cells"
    if b.branched is not None:
        return _det_51_branched(b, r)
    sp = b.supply.stability_pool_deposits
    if not sp:
        raise Level3("DET-51: the capacity lineage needs `sp_balance_read` and "
                     "the bundle carries no Stability Pool balance")
    ccr, mcr = Decimal("1.50"), Decimal("1.10")
    checked = 0
    for c in r.cells:
        want_sp = int(Decimal(sp) * (Decimal(1) - c.lp))
        got_sp = c.m4.get("sp_effective_cell")
        if c.member == "M1" and abs(Decimal(got_sp) - Decimal(want_sp)) > 1:
            raise Level3(f"DET-51: {c.id} sp_effective_cell {got_sp} != "
                         f"sp_balance x (1 - {c.lp}) = {want_sp}")
        if c.m4.get("redistributed_positions_below_100") != c.m2.bad_debt:
            raise Level3(f"DET-51: {c.id} redistributed_positions_below_100 "
                         f"!= m2.bad_debt")
        tcr = Decimal(str(c.m4.get("tcr_post")))
        if c.m4.get("recovery_mode_flag") is not (tcr < ccr):
            raise Level3(f"DET-51: {c.id} recovery_mode_flag != (tcr_post < 1.50)")
        cap = c.m4.get("redemption_capacity") or {}
        if c.member == "M1":
            if cap.get("value") != 0 or cap.get("reason") != "crash path excluded":
                raise Level3(f"DET-51: {c.id} Member-1 redemption_capacity must "
                             "be 0 with reason 'crash path excluded'")
        elif tcr < mcr:
            if cap.get("value") != 0 or cap.get("reason") != "TCR < MCR":
                raise Level3(f"DET-51: {c.id} TCR {tcr} < MCR and "
                             "redemption_capacity is not the gated zero")
        elif not cap.get("value"):
            raise Level3(f"DET-51: {c.id} carries no redemption_capacity")
        checked += 1
    if not r.assumptions.get("absorption"):
        raise Level3("DET-51: the Stability-Pool absorption literal is absent")
    return (f"sp_effective_cell, the bad-debt identity, recovery_mode_flag and "
            f"H4's gate asserted on {checked} cells")


def _det_51_branched(b: Bundle, r: StressReport) -> str:
    """DET-51 for BOLD (A-59): per-branch capacity summed, the flags replayed from
    `branch_detail` against each branch's contract CCR and SCR, H4's gate on
    redeemable branches."""
    brs = {x.symbol: x for x in b.branched.branches}
    checked = 0
    for c in r.cells:
        detail = c.m4.get("branch_detail") or {}
        if set(detail) != set(brs):
            raise Level3(f"DET-51: {c.id} branch_detail covers {sorted(detail)}")
        want_sp = sum(int(Decimal(x.sp_deposits) * (Decimal(1) - c.lp))
                      for x in brs.values())
        if c.m4.get("sp_effective_cell") != want_sp:
            raise Level3(f"DET-51: {c.id} sp_effective_cell != Σ deposits × (1 − LP)")
        if c.m4.get("redistributed_positions_below_100") != c.m2.bad_debt or \
                sum(d["redistributed_positions_below_100"] for d in detail.values()) \
                != c.m2.bad_debt:
            raise Level3(f"DET-51: {c.id} bad-debt identity")
        flags = {}
        redeemable = 0
        for sym, d in detail.items():
            x = brs[sym]
            tcr = None if d["tcr_post"] == "no debt left" else Decimal(d["tcr_post"])
            below = {k: tcr is not None and tcr < Decimal(v) / 10 ** 18
                     for k, v in (("safety_mode_flag", x.ccr), ("shutdown_flag", x.scr))}
            for k, v in below.items():
                if d[k] is not v:
                    raise Level3(f"DET-51: {c.id} {sym} {k} != its replay")
                flags[k] = flags.get(k, False) or v
            redeemable += x.shutdown_time == 0 and not below["shutdown_flag"]
        for k, v in flags.items():
            if c.m4.get(k) is not v:
                raise Level3(f"DET-51: {c.id} {k} != any(branch)")
        cap = c.m4.get("redemption_capacity") or {}
        if c.member == "M1":
            if cap.get("value") != 0 or cap.get("reason") != "crash path excluded":
                raise Level3(f"DET-51: {c.id} Member-1 redemption_capacity must be 0, "
                             "reason 'crash path excluded'")
        elif redeemable == 0:
            if cap.get("value") != 0 or cap.get("reason") != "no redeemable branch":
                raise Level3(f"DET-51: {c.id} no redeemable branch and the capacity is "
                             "not the gated zero")
        elif cap.get("value") is None or cap.get("reason") in (None, "crash path excluded"):
            raise Level3(f"DET-51: {c.id} carries no redemption_capacity")
        checked += 1
    if not r.assumptions.get("absorption"):
        raise Level3("DET-51: the Stability-Pool absorption literal is absent")
    return f"per-branch capacity, flags, bad-debt identity and H4's gate on {checked} cells"


def det_46(b: Bundle, t: VerifiabilityTree, r: StressReport) -> str | None:
    """H2 state-conditional routing (PQ-4, R-25), S2.

    `check_pass = automated_freezer_present ∧ freeze_lower_bound >= 0.88`, and
    the routing follows it. A failing check is Level 1 T-08 with the entry's
    literal — reported as a trigger, not raised, because the entry assigns
    Level 1 and the report still publishes.
    """
    if not b.gsms:
        return "no GSM: H2 routing does not apply to this token"
    routing = r.mechanism.h2_routing
    if set(routing) != {g.address for g in b.gsms}:
        raise Level3(f"DET-46: routing rows {sorted(routing)} != live GSMs")
    failed = [a for a, route in routing.items() if route != "freezer_effective"]
    if failed:
        return ("T-08", 1)
    return (f"freezer_effective on {len(routing)} GSM(s); depth removal owned "
            "by DET-35")


def det_47(b: Bundle, t: VerifiabilityTree, r: StressReport) -> str | None:
    """H5 which side binds (PQ-5, D-4), S2.

    SCOPE IS THE ENTRY'S: "per Member 1 and joint cell". Member-2 cells carry
    both sides' values without a verdict, which is why `binding_side` is not
    asserted over them.
    """
    if not b.gsms:
        return "no GSM: H5's two-sided capacity does not apply to this token"
    checked = 0
    for c in _cells(r, "M1") + _cells(r, "JOINT"):
        src = _m4v(c, "gho_sourceable")
        sell = _m4v(c, "collateral_sellable")
        side = _m4v(c, "binding_side")
        if not isinstance(src, int) or not isinstance(sell, int):
            raise Level3(f"DET-47: {c.id} carries no two-sided capacity")
        want = "collateral_sellable" if sell <= src else "gho_sourceable"
        if side != want:
            raise Level3(f"DET-47: {c.id} binding_side {side} != argmin {want} "
                         f"(sourceable {src}, sellable {sell})")
        checked += 1
    return (f"argmin asserted on {checked} Member-1 and joint cells; ties to "
            "`collateral_sellable` (named default); Member-2 cells carry both "
            "sides without a verdict, the entry's own scope")


def _m4v(c, key):
    v = c.m4.get(key)
    return v.get("value") if isinstance(v, dict) else v


def det_50(b: Bundle, t: VerifiabilityTree, r: StressReport) -> str | None:
    """Target stable, compound tail, joint cell — the TARGET limb only (B-3a).

    DET-50 fixes the target AT FREEZE, "not re-selected per run (identity with
    set file)"; memo §6.2.5 refreshes it quarterly with the set, so the scenario
    does not flicker. The run's check is that identity: the report's
    `member2_target` equals the one in the set file whose hash the bundle
    carries. "The largest `recurses` share at freeze" is verified in the freeze
    round and recorded there (P-6.07's form). This run's depth leader goes into
    the scope condition and is never compared (P-11.19; before it, a new leader
    between freezes failed the run). One clause stays from P-6.06: a set file
    still carrying null fails once Member-2 cells exist and a candidate is
    eligible. The compound-tail and joint-cell limbs are not asserted here.
    """
    from factory.stress import select_member2

    raw = _SET_FILE.get()
    if raw is None:                                  # fail-closed: `error`
        raise ValueError("DET-50: no set file was passed to the stress checks")
    stamp = hashlib.sha256(raw).hexdigest()[:8]
    if stamp != b.header.frozen_set_hash:
        raise Level3(f"DET-50: the set file read ({stamp}) is not the one the bundle "
                     f"carries ({b.header.frozen_set_hash})")
    target = json.loads(raw).get("member2_target") or None
    if r.member2_target != target:
        raise Level3(f"DET-50: {b.header.token} member2_target {r.member2_target} is not "
                     f"the set file's {target}")
    cands = r.exit_depth.member2_candidates
    want = select_member2(cands) if cands else None
    unasserted = "; compound-tail and joint-cell limbs not asserted"   # every pass says so
    if target is None:
        if r.cells and want is not None:
            raise Level3("DET-50: cells exist with no member2_target; the fill "
                         "event was never logged")
        return f"target owed: the set file carries null; this run's leader is {want}{unasserted}"
    lead = next((c for c in cands if c.asset == want), None)
    return (f"target {target}: identity with set file {stamp}, frozen "
            f"{b.header.freeze_date}; this run's largest `recurses` share: "
            + (f"{want} at {lead.share} via {lead.basis}" if lead else "none") + unasserted)


def _det_35_balance_sheet(b: Bundle, r: StressReport, venues: dict) -> str | None:
    """A-76 (memo #4 §5 (2); memo #1 §5.10): one venue, the swap module's pocket, at its
    boxed gem; it enters iff both fees are below 2%; at each curve point its contribution
    is the pocket's balance iff `tout < s` (R-19's strict test), never inside pool depth."""
    p = b.balance_sheet.reads["FR-U07"].value
    if list(venues) != [p["pocket"]]:
        raise Level3(f"DET-35: venue rows {sorted(venues)} != the module's pocket")
    v = venues[p["pocket"]]
    halted = max(p["tin"], p["tout"]) >= 2 * 10 ** 16
    if v.boxed_asset != p["gem"] or v.enters == halted:
        raise Level3("DET-35: the module venue's asset or inclusion contradicts its reads")
    if v.balance != p["pocket_gem"] * 10 ** (18 - p["gem_decimals"]):
        raise Level3("DET-35: the module venue's balance is not the pocket's")
    for pt in r.exit_depth.depth_curve:
        want = v.balance if (v.enters and v.fee_exit < pt.s) else 0
        if pt.gsm_contribution != want:
            raise Level3(f"DET-35: module contribution at s={pt.s} is "
                         f"{pt.gsm_contribution}, R-19 gives {want}")
    return "swap module halted — venue closed in every cell" if halted else None


def det_35(b: Bundle, t: VerifiabilityTree, r: StressReport) -> str | None:
    """§5.10's deterministic venue. One row per live GSM; R-19's STRICT
    inclusion test; the contribution never inside the pool-depth line."""
    venues = {v.gsm: v for v in r.exit_depth.gsm_venues}
    if getattr(b, "balance_sheet", None) is not None:                 # A-76
        return _det_35_balance_sheet(b, r, venues)
    if set(venues) != {g.address for g in b.gsms}:
        raise Level3(f"DET-35: venue rows {sorted(venues)} != live GSMs "
                     f"{sorted(g.address for g in b.gsms)}")
    for g in b.gsms:
        v = venues[g.address]
        if v.boxed_asset != g.underlying_asset:
            raise Level3(f"DET-35: {g.address} boxed asset mismatch")
        if v.enters == (g.is_frozen or g.is_seized):
            raise Level3(f"DET-35: {g.address} inclusion contradicts frozen/seized")
    for p in r.exit_depth.depth_curve:
        want = sum(v.balance for v in r.exit_depth.gsm_venues
                   if v.enters and v.fee_exit < p.s)
        if p.gsm_contribution != want:
            raise Level3(f"DET-35: gsm contribution at s={p.s} is "
                         f"{p.gsm_contribution}, R-19 gives {want}")
    frozen_now = [g.address for g in b.gsms if g.is_frozen or g.is_seized]
    if frozen_now:
        return f"T-21 GSM frozen/seized at base: {sorted(frozen_now)}"
    return None


def run_stress_checks(bundle: Bundle, tree: VerifiabilityTree,
                      report: StressReport,
                      m4_fields: tuple[str, ...] | None = None,
                      set_file: bytes | None = None) -> list[GateResult]:
    """The stress entries, same fail-closed shape as `run_tree_checks`: an
    exception is `error`, never `pass`, and every entry yields a result so a
    rehearsal artifact records WHICH failed. `m4_fields` is the mirror's
    DET-38 key set (C5); without it DET-38 errors on any report with cells.
    `set_file` is DET-50's; without it DET-50 errors."""
    results = []
    token = _M4_FIELDS.set(tuple(m4_fields) if m4_fields else None)
    set_token = _SET_FILE.set(set_file)
    try:
        for chk in (c for c in CHECKS if c.stage == "S2" and c.consumer == "stress"
                    and applies(c, bundle.header.token)):
            try:
                scope = chk.fn(bundle, tree, report)
                results.append(GateResult(entry_id=chk.entry_id, result="pass",
                                          scope_condition=scope if isinstance(scope, str)
                                          else None))
            except Level3:
                results.append(GateResult(entry_id=chk.entry_id, result="fail"))
            except Exception:                               # DET-85 fail-closed
                results.append(GateResult(entry_id=chk.entry_id, result="error"))
    finally:
        _M4_FIELDS.reset(token)
        _SET_FILE.reset(set_token)
    return results


# ------------------------------------------- S2, consumer "report" (B-10) ----


def det_84(b: Bundle, t: VerifiabilityTree, r: StressReport, page: dict) -> str:
    """Flat table replays from its owners (D-9), S2 (B-10). Every row's
    `source_path` resolves in the bundle / tree / stress report / mirror and
    equals the row's `value` (1e-6 numerics, equality otherwise); every row has
    an owner entry; field ids are unique; `table_hash` recomputes; every DET-57
    `data_ref` names a row. "A component of `bundle_hash`" reads as the report
    manifest's `report_hash` (P-7.01 R3); the page-draws-only-from-the-table
    clause is S3's (B-11)."""
    import json as _json

    from factory.report.paths import PathError, resolve, same
    from factory.report.table import table_hash
    from factory.schema import serialise, serialise_stress, serialise_tree
    doc = page["table"]
    sources = {"bundle": {**_json.loads(serialise(b)),
                          "header": {**_json.loads(serialise(b))["header"],
                                     "bundle_hash": b.header.bundle_hash}},
               "tree": _json.loads(serialise_tree(t)), "stress": _json.loads(serialise_stress(r)),
               "mirror": page["mirror"], "wording": page.get("wording", {})}
    if b.branched is not None:           # P-11.12: BOLD's DET-61 figures, replayed
        sources["gate"] = {"DET-61": near_bound_figures(b)}
    if b.reserve is not None:            # A-69: DET-61's bound, from its owner
        sources["gate"] = {"DET-61": {"reserve_ratio_bound": str(RESERVE_RATIO_MIN)}}
    if b.balance_sheet is not None:      # A-77: DET-61's four instances, from their owner
        sources["gate"] = {"DET-61": balance_sheet_det61_gate(b)}
    if b.synthetic is not None:          # P-10.10: DET-90's figures, replayed by their owner
        sources["gate"] = _json.loads(_json.dumps(
            {"DET-90": det90_figures(b, {"label_rows": page["label_rows"]}),
             "DET-61": det61_figures(b)}, default=str))
    ids = [row["field_id"] for row in doc["rows"]]
    if len(set(ids)) != len(ids):
        raise Level3("DET-84: duplicate field_id")
    bad = []
    for row in doc["rows"]:
        if not row.get("owner_entry"):
            bad.append(f"{row['field_id']}: no owner")
            continue
        try:
            got = resolve(sources, row["source_path"])
        except PathError as exc:
            bad.append(f"{row['field_id']}: {exc}")
            continue
        if not same(got, row["value"]):
            bad.append(f"{row['field_id']}: {row['value']!r} != owner {got!r}")
    if bad:
        raise Level3(f"DET-84: {len(bad)} row(s) do not replay: {bad[:3]}")
    grid = page["grid"]
    for c in grid["cells"]:
        try:
            owner = resolve(sources, c["source_path"])
        except PathError as exc:
            bad.append(f"grid {c['id']}: {exc}")
            continue
        if any(owner[k] != c[k] for k in ("member", "shock", "lst", "lp", "target", "m1", "m2",
                                          "m3", "m4")):
            bad.append(f"grid {c['id']}: differs from its owner cell")
    if len(grid["cells"]) != len(sources["stress"]["cells"]):
        bad.append("grid: cell count differs from the stress report")
    if bad:
        raise Level3(f"DET-84: grid does not replay: {bad[:3]}")
    if table_hash(doc, grid) != doc["table_hash"]:
        raise Level3("DET-84: table_hash does not recompute")
    refs = {f for a in doc["assumptions"] for f in (a["data_ref"] or [])}
    if refs - set(ids):
        raise Level3(f"DET-84: assumption data_ref(s) with no row {sorted(refs - set(ids))[:3]}")
    return f"{len(ids)} rows replay from their owners; table_hash {doc['table_hash'][:8]}"


def run_report_checks(bundle: Bundle, tree: VerifiabilityTree, report: StressReport,
                      page: dict, stage: str = "S2") -> list[GateResult]:
    """The report-stage rows of one stage, fail-closed (DET-85's shape): S2 over
    the table (DET-84), S3 over the rendered pages (B-11b). A Level 3 row's
    trigger text, when it passes with one, is its scope."""
    results = []
    page["_s3_results"] = []            # DET-13 reads the record as it stands (B-12)
    consumers = ("report", "judge") if stage == "S3" else ("report",)
    for chk in (c for c in CHECKS if c.consumer in consumers and c.stage == stage
                and applies(c, bundle.header.token)):
        try:
            scope = chk.fn(bundle, tree, report, page)
            results.append(GateResult(entry_id=chk.entry_id, result="pass",
                                      scope_condition=scope if isinstance(scope, str) else None))
        except Level3 as exc:
            results.append(GateResult(entry_id=chk.entry_id, result="fail",
                                      scope_condition=str(exc)[:500]))
        except NotEvaluated as exc:                                   # A-24
            results.append(GateResult(entry_id=chk.entry_id, result="not_evaluated",
                                      scope_condition=str(exc)[:500]))
        except Exception as exc:
            results.append(GateResult(entry_id=chk.entry_id, result="error",
                                      scope_condition=f"{type(exc).__name__}: {exc}"[:500]))
        page["_s3_results"].append({"entry_id": chk.entry_id, "result": results[-1].result,
                                    "scope_condition": results[-1].scope_condition})
    return results


# ---------------------------------------------- S3, consumer "report" (B-11b) ----
#
# The fifteen B-11 rows (A-16's enumeration), `fn(bundle, tree, report, page)`.
# `page` carries the table and grid, the rendered pages (`html`: index, appendix,
# verify), and the template-side inputs the caller read for the harness, which
# does no file I/O of its own (P-3.43 R1): `wording`, `manifest`,
# `template_strings`, `sheet_text` / `sheet_hash` and `memo_text`.
#
# NAMED DEFAULTS (B-11b). A page is read as TEXT: tags removed, entities
# unescaped, whitespace collapsed; SVG `<text>` is text. "The report" is the
# token's index and appendix pages (both render the one table); verify.html is
# the reproduction recipe and enters DET-79 and DET-88 only, its sheet block
# (`<pre class="sheet">`, B-11a's stated verbatim default) outside DET-89. A
# clause that locates a literal "in a line" or "in a row" is read over one
# rendered element (p, li, tr, td, span, figcaption, caption, summary, h1-h4,
# svg text) - never over the page as one string.

S3_REPORT = ("index", "appendix")
_ELEMENT_TAGS = {"p", "li", "tr", "td", "th", "span", "figcaption", "caption", "summary",
                 "h1", "h2", "h3", "h4", "text", "title"}
_VOID = {"br", "img", "meta", "link", "input", "hr", "wbr", "col", "source"}
RUBRIC_LEAKS = ("{{", "}}", "{%", "[TODO", "TBD", "lorem", "XXX", "<placeholder",
                "[FIRST-RUN READ", "[ANALYST-SUPPLIED", "[AGENT-SUPPLIED", "[VERIFIED",
                "[RE-SCOPED", "[VERIFY]", "[addr]", "[date]", "[freeze date]")
RUBRIC_LEAK_PATTERNS = (r"\[[A-Z][A-Z -]+:", r"block N\b", r"\bN%")


def _page_text(html: str) -> str:
    import html as _html
    h = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.S | re.I)
    h = re.sub(r"<[^>]+>", " ", h)
    return re.sub(r"\s+", " ", _html.unescape(h)).strip()


def _elements(html: str) -> list[str]:
    """The text of every rendered element in `_ELEMENT_TAGS`, nested text included."""
    from html.parser import HTMLParser

    class _P(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.stack: list[list] = []
            self.done: list[str] = []

        def handle_starttag(self, tag, attrs):
            if tag not in _VOID:
                self.stack.append([tag, []])

        def handle_endtag(self, tag):
            for i in range(len(self.stack) - 1, -1, -1):
                if self.stack[i][0] == tag:
                    for t_, buf in self.stack[i:][::-1]:
                        if t_ in _ELEMENT_TAGS:
                            self.done.append(re.sub(r"\s+", " ", " ".join(buf)).strip())
                    del self.stack[i:]
                    return

        def handle_data(self, data):
            for _, buf in self.stack:
                buf.append(data)

    p = _P()
    p.feed(html)
    return p.done


def _s3(page: dict) -> dict:
    """Parsed once per page dict: texts, elements, rows, the formatter."""
    if "_s3" not in page:
        from factory.report.render import Formatter
        rows = {r["field_id"]: r for r in page["table"]["rows"]}
        mf = page["manifest"]
        page["_s3"] = {
            "rows": rows,
            "text": {k: _page_text(v) for k, v in page["html"].items()},
            "el": {k: _elements(v) for k, v in page["html"].items()},
            "fmt": Formatter(mf["display_rule"], mf["compact"],
                             int(rows["tree.root.value_scale"]["value"])),
        }
    return page["_s3"]


def _report_text(page: dict) -> str:
    return " ".join(_s3(page)["text"][k] for k in S3_REPORT)


def _report_elements(page: dict) -> list[str]:
    return [e for k in S3_REPORT for e in _s3(page)["el"][k]]


def _figures(page: dict, fid: str) -> set[str]:
    """Both forms of a table value (R-B11.6), as `fmt` prints them."""
    s = _s3(page)
    r = s["rows"][fid]
    return {s["fmt"](r["value"], r["unit"], r["denominator"]),
            s["fmt"](r["value"], r["unit"], r["denominator"], compact=True)}


def _pct1(share) -> Decimal:
    return (Decimal(str(share)) * 100).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def _printed_equals(printed: str, value: Decimal) -> bool:
    """A printed number equals `value` rounded half-up to the printed decimals."""
    p = Decimal(printed.replace(",", ""))
    exp = p.as_tuple().exponent
    return p == Decimal(value).quantize(Decimal(1).scaleb(exp), rounding=ROUND_HALF_UP)


def det_14cd(b: Bundle, t: VerifiabilityTree, r: StressReport, page: dict) -> str:
    """DET-14 (c)(d), S3: printed segment sum within n x 0.05 of 100, n = the
    rendered segments (three bars + U iff U > 0); each printed value =
    round_half_up(share, 1)."""
    s = _s3(page)
    labels = page["wording"]["tree"]["bars"]
    idx = s["text"]["index"]
    printed, bad = [], []
    segs = [(k, labels[k], s["rows"][f"verif.bar.{k}"]["value"])
            for k in ("terminal", "terminal_other_layer", "disclosure_dependent")]
    if Decimal(str(s["rows"]["verif.unlisted_share"]["value"])) > 0:
        segs.append(("unlisted", "unclassified — pending intake",
                     s["rows"]["verif.unlisted_share"]["value"]))
    for _key, label, share in segs:
        m = re.search(re.escape(label) + r" — (< )?(\d+(?:\.\d+)?)", idx)
        if m is None:
            raise Level3(f"DET-14(c): segment '{label}' not printed")
        if m.group(1) or Decimal(m.group(2)) != _pct1(share):
            bad.append(f"{label} printed {m.group(0)[len(label) + 3:]!r}, "
                       f"round_half_up = {_pct1(share)}")
        printed.append(Decimal(m.group(2)))
    if bad:
        raise Level3(f"DET-14(d): {bad}")
    n = len(segs)
    if abs(sum(printed) - 100) > n * Decimal("0.05"):
        raise Level3(f"DET-14(c): printed sum {sum(printed)} outside {n} x 0.05 of 100")
    return f"{n} segments printed, sum {sum(printed)}"


def det_17(b: Bundle, t: VerifiabilityTree, r: StressReport, page: dict) -> str:
    """Three-bar headline, S3: bars in order terminal, terminal_other_layer,
    recurses + recurses_truncated; values replay from DET-14's shares (1e-6);
    bar 3's truncated share with a reason string per truncated node; a 0% bar
    present; the U segment iff U > 0."""
    s = _s3(page)
    labels = page["wording"]["tree"]["bars"]
    idx = s["text"]["index"]
    want = {"terminal": t.shares.terminal, "terminal_other_layer": t.shares.terminal_other_layer,
            "disclosure_dependent": t.shares.recurses + t.shares.recurses_truncated}
    pos = []
    for key in ("terminal", "terminal_other_layer", "disclosure_dependent"):
        if abs(Decimal(str(s["rows"][f"verif.bar.{key}"]["value"])) - want[key]) > Decimal("1e-6"):
            raise Level3(f"DET-17: bar {key} does not replay from DET-14's shares")
        i = idx.find(labels[key] + " — ")
        if i < 0:
            raise Level3(f"DET-17: bar '{labels[key]}' absent")
        pos.append(i)
    if pos != sorted(pos):
        raise Level3("DET-17: bars out of order")
    u_seg = "unclassified — pending intake" in idx
    if u_seg != (t.shares.unlisted > 0):
        raise Level3(f"DET-17: U segment present={u_seg}, U={t.shares.unlisted}")
    if t.truncated_share > 0:
        txt = _report_text(page)
        if not _figures(page, "verif.truncated_share") & set(re.findall(r"\S+%", txt)):
            raise Level3("DET-17: truncated share not printed as bar 3's sub-annotation")
        missing = [n.symbol for n in t.truncated_nodes if n.reason not in txt]
        if missing:
            raise Level3(f"DET-17: reason string absent for truncated {missing}")
    return f"three bars in order; {len(t.truncated_nodes)} truncated reason(s)"


def t29_overdue_cdp(b: Bundle) -> list[str]:
    """A-57 (extends A-28 to archetype #1): the symbols of the bundle's `recurses` nodes whose
    `last_disclosure_date` is older than 2x their `disclosure_cadence` at the run date
    (P-10.07's named default, `synthetic_tree.cadence_days`: quarterly 92 d, monthly 30 d,
    weekly 7 d; anything else, and a node with no date, is not assessed)."""
    from factory.synthetic_tree import _days, cadence_days
    out = []
    for n in b.nodes:
        if n.label != "recurses" or not n.last_disclosure_date or not n.disclosure_cadence:
            continue
        cad = cadence_days(n.disclosure_cadence)
        if cad is not None and _days(b, str(n.last_disclosure_date)) > 2 * cad:
            out.append(n.symbol)
    return out


def det_18(b: Bundle, t: VerifiabilityTree, r: StressReport, page: dict) -> str:
    """The staleness pair, plus A-28's T-29 limb: a `recurses` node older than 2x its cadence
    fires T-29 at Level 1, named in the scope - on an archetype-#2 tree from its category
    nodes (A-28), on an archetype-#1 bundle from its nodes (A-57)."""
    scope = _det_18_pair(b, t, r, page)
    keyed = (t.synthetic if t.synthetic is not None
             else getattr(t, "reserve", None) or getattr(t, "balance_sheet", None))  # A-77
    overdue = ([x["category"] for x in (keyed.get("t29") or []) if x["overdue"]]
               if keyed is not None else t29_overdue_cdp(b))
    if overdue:
        return f"T-29 (L1): disclosure overdue on {', '.join(overdue)}; {scope}"
    return scope


def _det_18_pair(b: Bundle, t: VerifiabilityTree, r: StressReport, page: dict) -> str:
    """Staleness pair, S3: printed format carries weighted days, worst node
    name, worst days and worst weight; a per-node column for every node in D;
    D empty => "no disclosure-dependent nodes"; the companion line iff the
    truncated share > 0. Read in one element."""
    s = _s3(page)
    st = t.staleness
    if (t.synthetic is not None or t.reserve is not None          # category nodes (A-44,
            or t.balance_sheet is not None):                        # A-69, A-77)
        from factory.report.synthetic_table import slug
        D = {slug(n.category) for n in t.nodes if n.label == "recurses"}
        rows_d = {f.split(".")[2] for f in s["rows"]
                  if re.match(r"verif\.staleness\.[a-z0-9_]+\.last_disclosure_date$", f)}
    else:
        D = {n.address for n in t.nodes if n.label == "recurses"}
        rows_d = {f.split(".")[2] for f in s["rows"] if re.match(r"verif\.staleness\.0x", f)}
    if rows_d != D:
        raise Level3(f"DET-18: staleness rows {sorted(rows_d ^ D)} differ from D")
    idx_txt = s["text"]["index"]
    if not D:
        if "no disclosure-dependent nodes" not in idx_txt:
            raise Level3('DET-18: D empty and "no disclosure-dependent nodes" not printed')
    else:
        if t.balance_sheet is not None:            # gate (d) B item 6: the printed name
            from factory.report.balance_table import reader_name

            def shown(sym: str) -> str:
                return reader_name(sym, page["wording"]["balance_sheet"])
        else:
            def shown(sym: str) -> str:
                return sym
        missing = [n.symbol for n in st.D
                   if not any(shown(n.symbol) in e and str(n.last_disclosure_date) in e
                              for e in s["el"]["index"])]
        if missing:
            raise Level3(f"DET-18: per-node staleness column lacks {missing}")
        w = st.worst

        def carries(e: str) -> bool:
            days = re.findall(r"(\d+(?:\.\d+)?) ?(?:d|days?)\b", e)
            pcts = re.findall(r"(\d+(?:\.\d+)?)%", e)
            return (shown(w.symbol) in e
                    and any(_printed_equals(x, st.weighted_days) for x in days)
                    and any(_printed_equals(x, Decimal(w.days)) for x in days)
                    and any(_printed_equals(x, w.share * 100) for x in pcts))
        if not any(carries(e) for e in s["el"]["index"]):
            raise Level3(f"DET-18: no printed element carries weighted days, worst node "
                         f"{w.symbol}, worst days {w.days} and worst weight together")
    comp = "of backing depth-truncated — staleness not assessed"
    if t.truncated_share > 0:
        lit = f"{_pct1(t.truncated_share)}% {comp}"
        if lit not in idx_txt:
            raise Level3(f"DET-18: companion line {lit!r} not printed")
    elif comp in idx_txt:
        raise Level3("DET-18: companion line printed with truncated share 0")
    return f"D = {len(D)} node(s)"


def det_22_s3(b: Bundle, t: VerifiabilityTree, r: StressReport, page: dict) -> str:
    """Stabilizer slice, S3 half (R-12): the row labeled exactly "protocol
    stabilizer debt" with Σ current_debt and its % of supply; ceiling_aggregate
    as figure and % of supply_ruled, captioned as the slice's upper bound;
    per-operation rows with ceiling and utilization; the net position line
    carrying "pro-cyclical, non-credited" and "valued at par"."""
    els = _report_elements(page)
    s = _s3(page)
    ops = b.stabilizer.operations
    slice_rows = [e for e in els if "protocol stabilizer debt" in e]
    if not slice_rows:
        raise Level3('DET-22: no row labeled "protocol stabilizer debt"')
    fmt = s["fmt"]
    debt = sum(o.current_debt for o in ops)
    sup = Decimal(b.supply.supply_ruled)
    forms = {fmt(debt, "base_units"), fmt(debt, "base_units", compact=True)}
    pct = {fmt(Decimal(debt) / sup, "ratio", "supply_ruled"),
           fmt(Decimal(debt) / sup, "ratio", "supply_ruled", compact=True)}
    if not any(any(f in e for f in forms) and any(p in e for p in pct) for e in slice_rows):
        raise Level3("DET-22: the slice row lacks Σ current_debt or its % of supply")
    ceil = b.stabilizer.ceiling_aggregate
    cforms = {fmt(ceil, "base_units"), fmt(ceil, "base_units", compact=True)}
    cpct = {fmt(Decimal(ceil) / sup, "ratio", "supply_ruled"),
            fmt(Decimal(ceil) / sup, "ratio", "supply_ruled", compact=True)}
    if not any(any(f in e for f in cforms) and any(p in e for p in cpct) and "upper bound" in e
               for e in els):
        raise Level3("DET-22: ceiling_aggregate not printed with its % of supply_ruled "
                     "captioned as the upper bound")
    for o in ops:
        oc = {fmt(o.debt_ceiling, "base_units"), fmt(o.debt_ceiling, "base_units", compact=True)}
        ou = ({fmt(o.utilization, "ratio"), fmt(o.utilization, "ratio", "debt_ceiling")}
              if o.utilization is not None else {"—", "n/a"})
        short = fmt(o.operation_address, "address")
        if not any(short in e and any(c in e for c in oc) and any(u in e for u in ou)
                   for e in els):
            raise Level3(f"DET-22: operation {short} row lacks ceiling or utilization")
    if ops and not any("pro-cyclical, non-credited" in e and "valued at par" in e for e in els):
        raise Level3('DET-22: net position line lacks "pro-cyclical, non-credited" / '
                     '"valued at par"')
    return f"slice row, ceiling bound, {len(ops)} operation row(s)"


def det_29c(b: Bundle, t: VerifiabilityTree, r: StressReport, page: dict) -> str:
    """DET-29(c), S3: printed K-subset share >= 90% (1e-6) and memo §5.7's
    exit-depth one-liner with [freeze date] = freeze_date, text exact."""
    s = _s3(page)
    k90 = Decimal(str(s["rows"]["exit.sensitivity.K90.share_of_F"]["value"]))
    if k90 < Decimal("0.9") - Decimal("1e-6"):
        raise Level3(f"DET-29(c): K-subset share {k90} < 90%")
    txt = _report_text(page)
    shares = _figures(page, "exit.sensitivity.K90.share_of_F")
    if not any("frozen set" in e and any(f in e for f in shares) for e in _report_elements(page)):
        raise Level3("DET-29(c): the K-subset share is not printed with the frozen set it covers")
    line = ("modeled pools: the largest pools covering 90% of the frozen set, which itself "
            "covered 95% of discovered on-Curve liquidity at freeze time "
            f"({s['rows']['header.freeze_date']['value']}).")
    if line not in txt:
        raise Level3("DET-29(c): the §5.7 one-liner with the freeze date is not printed")
    return f"K90 share {k90}; one-liner printed"


def det_36(b: Bundle, t: VerifiabilityTree, r: StressReport, page: dict) -> str:
    """LP-flight assumption line, S3: the headline exit-depth line carries "LP
    capital assumed sticky"; the grid printed 0% / 30% / 60% with "assumed
    scenario modifier, not data-derived"; "single-sided withdrawal of the paired
    asset" once."""
    els = _report_elements(page)
    depth = _figures(page, "exit.curve.s0.02.total"                  # A-69, A-77
                     if t.reserve is not None or t.balance_sheet is not None
                     else "headline.m3.exit_depth")
    if not any("LP capital assumed sticky" in e and any(f in e for f in depth) for e in els):
        raise Level3('DET-36: the headline exit-depth line lacks "LP capital assumed sticky"')
    if not any("0% / 30% / 60%" in e and "assumed scenario modifier, not data-derived" in e
               for e in els):
        raise Level3('DET-36: grid not printed "0% / 30% / 60%" with "assumed scenario '
                     'modifier, not data-derived"')
    n = _report_text(page).count("single-sided withdrawal of the paired asset")
    if n != 1:
        raise Level3(f'DET-36: "single-sided withdrawal of the paired asset" printed {n} times')
    return "LP-flight lines printed"


BIAS_LITERALS = (("sell-side bound", "overstates"), ("gsm cap headroom", "overstates"),
                 ("liquidator recycling (h5)", "understates"),
                 ("stability pool refills (h3)", "understates"))


def det_53(b: Bundle, t: VerifiabilityTree, r: StressReport, page: dict) -> str:
    """Bias note per mechanism (R-31), S3: `bias_table[]` rendered under the
    heading "stock-only capacity — direction of error per mechanism"; enum
    {overstates, understates, both}; the four memo-derived rows as literals.
    Coverage: every `capacity` lineage entry has a row - no lineage entry of
    that name exists in the stress artifact, so the check reads C5's nine rows."""
    s = _s3(page)
    els = _report_elements(page)
    if "stock-only capacity — direction of error per mechanism" not in els:
        raise Level3("DET-53: heading absent")
    bias = sorted({f.split(".")[1] for f in s["rows"] if f.startswith("bias.")}, key=int)
    if not bias:
        raise Level3("DET-53: no bias rows")
    got = []
    synthetic = (t.synthetic is not None or t.reserve is not None    # A-32, A-69, A-73:
                 or t.balance_sheet is not None)                     # no ★ rows
    enum = ("overstates", "understates", "both", *(("n/a",) if synthetic else ()))
    for i in bias:
        mech = s["rows"][f"bias.{i}.mechanism"]["value"]
        d = s["rows"][f"bias.{i}.direction"]["value"]
        if d not in enum:
            raise Level3(f"DET-53: direction {d!r} outside the enum")
        why = s["rows"][f"bias.{i}.reason"]["value"]
        if d == "n/a" and not (why and any(mech in e and why in e for e in els)):
            raise Level3(f"DET-53: n/a row {mech!r} printed without its reason")
        if not any(mech in e and d in e for e in els):
            raise Level3(f"DET-53: row {mech!r} not rendered with its direction")
        got.append((mech.lower(), d))
    for lit, d in () if synthetic else BIAS_LITERALS:
        if not any(lit in m and dd == d for m, dd in got):
            raise Level3(f"DET-53: mandatory row {lit!r} -> {d} absent")
    cap = [x for c in r.cells for x in c.lineage if "capacity" in x]
    return (f"{len(bias)} rows rendered; four literals present; "
            f"capacity lineage entries: {len(cap)}")


def det_54(b: Bundle, t: VerifiabilityTree, r: StressReport, page: dict) -> str:
    """Observation assumption per token (R-30), S3. GHO/LUSD: X = max deviation
    across the DET-55 `deviation_heartbeat` rows; X <= 1% => "instant
    observation — nearly exact: Chainlink deviation triggers ≤ X%", else the
    "weaker for" literal. crvUSD: the "knowingly optimistic" literal with the
    per-market EMA windows listed."""
    s = _s3(page)
    txt = _report_text(page)
    rows = s["rows"]
    if t.balance_sheet is not None:                                   # A-77
        if A77_OBSERVATION not in txt:
            raise Level3(f"DET-54: archetype-#4 literal not printed: {A77_OBSERVATION!r}")
        return "OSM for vaults; debt value for allocator and RWA nodes"
    if t.reserve is not None:                                         # A-69
        if A69_ATTESTED not in txt:
            raise Level3(f"DET-54: archetype-#3 literal not printed: {A69_ATTESTED!r}")
        return "examined value"
    if t.synthetic is not None:                                       # A-46 (P-10.10)
        for lit in (A46_ATTESTED, "instant observation at par"):
            if lit not in txt:
                raise Level3(f"DET-54: archetype-#2 literal not printed: {lit!r}")
        return "attested value; buffer label rows at par"
    if page["table"]["token"] == "crvUSD":
        lit = ("instant observation — knowingly optimistic: LLAMMA prices off an EMA oracle; "
               "see counterfactual line EMA_lag")
        if lit not in txt:
            raise Level3("DET-54: crvUSD's knowingly-optimistic literal not printed")
        wins = [f for f in rows if f.endswith(".ema_window_s")]
        from collections import Counter
        need = Counter(s["fmt"](rows[f]["value"], rows[f]["unit"]) for f in wins)
        short = [v for v, n in need.items() if txt.count(v) < n]
        if short:
            raise Level3(f"DET-54: EMA windows not listed per market: {short}")
        return f"knowingly optimistic; {len(wins)} EMA windows listed"
    dev = [Decimal(str(rows[f[:-5] + ".deviation_bps"]["value"])) for f in rows
           if re.match(r"oracle\.0x.*\.type$", f) and rows[f]["value"] == "deviation_heartbeat"
           and f[:-5] + ".deviation_bps" in rows]
    if not dev:
        raise Level3("DET-54: no deviation_heartbeat rows for X")
    x = max(dev)
    if Decimal(str(rows["oracle.max_deviation.value_bps"]["value"])) != x:
        raise Level3(f"DET-54: tree X {rows['oracle.max_deviation.value_bps']['value']} != {x}")
    if x <= 100:
        m = re.search(r"instant observation — nearly exact: Chainlink deviation triggers ≤ "
                      r"(\d+(?:\.\d+)?)%", txt)
        if m is None or Decimal(m.group(1)) != x / 100:
            raise Level3(f"DET-54: nearly-exact literal with X = {x / 100}% not printed")
    else:
        m = re.search(r"instant observation — weaker for .+?: deviation (\d+(?:\.\d+)?)%; "
                      r"shock cells at ≥ 20% still trigger immediately; residual error ≤ "
                      r"(\d+(?:\.\d+)?)%", txt)
        if m is None or not Decimal(m.group(1)) == Decimal(m.group(2)) == x / 100:
            raise Level3(f"DET-54: weaker-for literal with X = {x / 100}% not printed")
    return f"X = {x} bps"


def det_56(b: Bundle, t: VerifiabilityTree, r: StressReport, page: dict) -> str:
    """Failure-mode scope-out sentences, S3."""
    s = _s3(page)
    txt = _report_text(page)
    if t.balance_sheet is not None:                                   # A-77
        missing = [x for x in A77_SENTENCES if x not in txt]
        if missing:
            raise Level3(f"DET-56: not printed: {missing}")
        return "archetype-#4 scope-out sentences printed"
    if t.reserve is not None:                                         # A-69, A-81
        fund = rp.profile(t.token)["scope_fund_line"]
        missing = [fund if x == A69_SENTENCES[1] else x for x in A69_SENTENCES]
        missing = [x for x in missing if x not in txt]
        if missing:
            raise Level3(f"DET-56: not printed: {missing}")
        return "archetype-#3 scope-out sentences printed"
    if t.synthetic is not None:                                       # A-49 (P-10.10)
        missing = [x for x in A49_SENTENCES if x not in txt]
        if missing:
            raise Level3(f"DET-56: not printed: {missing}")
        return "archetype-#2 scope-out sentences printed"
    need = ["oracle manipulation out of scope — feed control reported under the "
            "admin-power surface", "sequencer/infra risk n/a — mainnet only"]
    lusd = page["table"]["token"] == "LUSD"
    if not lusd:
        need.append("oracle failure/staleness out of scope")
    missing = [x for x in need if x not in txt]
    if lusd and "Tellor_fallback" not in txt and "Tellor fallback" not in txt:
        missing.append("reference to the Tellor_fallback line")
    if not any(f.startswith("admin.set_oracle.") for f in s["rows"]) or \
            page["wording"]["powers"]["set_oracle"] not in txt.lower():
        missing.append("the set_oracle rows the manipulation sentence cross-references")
    if missing:
        raise Level3(f"DET-56: not printed: {missing}")
    return "scope-out sentences printed"


# A-46 / A-49 (P-10.04): archetype #2's printed literals, verbatim
A46_ATTESTED = ("attested value — disclosure-category nodes are held at their attested value "
                "until the next disclosure; their age is printed (memo #2 §7)")
A49_SENTENCES = ("oracle manipulation out of scope — no oracle prices backing; attested values "
                 "(memo #2 §7)", "sUSDe yield out of scope (Q7)",
                 "other-chain positions disclosed, not read (D17)",
                 "sequencer/infra risk n/a — mainnet only")

# A-69: archetype #3's printed literals (memo #3 §7), verbatim
A69_ATTESTED = ("attested value — reserve-line nodes are held at their examined value until "
                "the next examination; their age is printed (memo #3 §7)")
A69_SENTENCES = ("oracle manipulation out of scope — no oracle prices backing; attested "
                 "values (memo #3 §7)",
                 "the fund's own holdings and liquidity are not analyzed (memo #3 §7)",
                 "other-chain issuance and reserve shares are printed at examined figures, "
                 "not read (memo #3 §7)",
                 "sequencer/infra risk n/a — mainnet only")

# A-77: archetype #4's printed literals, composed on memo #4 §7 and memo #2 §7.3 (A-69's form)
A77_OBSERVATION = ("OSM observation — vault nodes are priced through the OSM, one hour behind "
                   "the market; allocator and RWA nodes are held at debt value (memo #4 §7)")
A77_SENTENCES = ("oracle manipulation out of scope — feed control reported under the "
                 "admin-power surface",
                 "each allocator's own sub-protocol risk beyond one layer is not analyzed "
                 "(memo #4 §7)",
                 "allocator and RWA nodes are held at debt value; no on-chain price source "
                 "(memo #4 §7)",
                 "oracle failure/staleness out of scope — vault prices through the OSM "
                 "(memo #1 §7.2)",
                 "sequencer/infra risk n/a — mainnet only")

DET57_REQUIRED = ("stock_only", "observation", "lp_sticky", "lp_grid", "sell_side_bound",
                  "par_numeraire", "shock_grid_fixed", "member2_target", "freeze_reference")


def det_57(b: Bundle, t: VerifiabilityTree, r: StressReport, page: dict) -> str:
    """Assumptions block complete per token, S3: the required IDs, each with a
    `data_ref` or `rule_ref`; `sell_side_bound` per volatile node (LUSD's exempt
    literal); `par_numeraire` carrying "paired assets counted at 1.00 for
    depth"; every required ID printed."""
    s = _s3(page)
    doc = page["table"]
    token = doc["token"]
    if (t.synthetic is not None or t.reserve is not None             # A-36, A-69, A-77
            or t.balance_sheet is not None):
        from factory.report.assumptions import (
            REQUIRED_BALANCE,
            REQUIRED_RESERVE,
            REQUIRED_SYNTHETIC,
        )
        if t.reserve is not None:
            REQUIRED_SYNTHETIC = REQUIRED_RESERVE
        if t.balance_sheet is not None:
            REQUIRED_SYNTHETIC = REQUIRED_BALANCE
        got = {a["id"]: a for a in doc["assumptions"]}
        missing = [x for x in REQUIRED_SYNTHETIC if x not in got]
        empty = [x for x in REQUIRED_SYNTHETIC if x in got
                 and not (got[x]["data_ref"] or got[x]["rule_ref"])]
        unprinted = [x for x in REQUIRED_SYNTHETIC if x not in s["el"]["index"]
                     and x not in s["text"]["index"]]
        if missing or empty or unprinted:
            raise Level3(f"DET-57: absent {missing}, no ref {empty}, not printed {unprinted}")
        if "paired assets counted at 1.00 for depth" not in _report_text(page):
            raise Level3('DET-57: par_numeraire literal "paired assets counted at 1.00 for '
                         'depth" not printed')
        return f"{len(REQUIRED_SYNTHETIC)} required IDs (A-36)"
    want = list(DET57_REQUIRED)
    if token == "GHO":
        want += ["h5_slippage_bound", "gsm_fee_exit"]
    if token in ("crvUSD", "GHO"):
        want.append("lst_discount_grid")
    got = {a["id"]: a for a in doc["assumptions"]}
    missing = [x for x in want if x not in got]
    if missing:
        raise Level3(f"DET-57: required ID(s) absent {missing}")
    empty = [x for x in want if not (got[x]["data_ref"] or got[x]["rule_ref"])]
    if empty:
        raise Level3(f"DET-57: neither data_ref nor rule_ref on {empty}")
    nodes = {f for f in s["rows"] if re.match(r"node\.0x[0-9a-f]{40}\.sell_side$", f)}
    refs = set(got["sell_side_bound"]["data_ref"] or [])
    if not nodes or nodes - refs:
        raise Level3(f"DET-57: sell_side_bound misses node(s) {sorted(nodes - refs)[:3]}")
    if token == "LUSD" and not any(
            "exempt" in str(s["rows"][f]["value"]) for f in nodes):
        raise Level3("DET-57: LUSD's exempt literal absent")
    idx = s["el"]["index"]
    unprinted = [x for x in want if x not in idx]
    if unprinted:
        raise Level3(f"DET-57: required ID(s) not printed {unprinted}")
    if "paired assets counted at 1.00 for depth" not in _report_text(page):
        raise Level3('DET-57: par_numeraire literal "paired assets counted at 1.00 for depth" '
                     "not printed")
    return f"{len(want)} required IDs"


COUNTERPARTY_LITERAL = "n/a — archetype #1 holds no off-chain counterparties"


def det_73(b: Bundle, t: VerifiabilityTree, r: StressReport, page: dict) -> str:
    """§14 audit line and counterparty field (R-42), S3: audits {firm, date,
    scope} (>= 1 or none), bug_bounty {platform, max} or none,
    last_material_change_audited in {yes, no}, staleness_date printed; no
    audit_* in any lineage; the counterparties literal with the WBTC note."""
    s = _s3(page)
    rows = s["rows"]
    els = _report_elements(page)
    firms = sorted({f.split(".")[1] for f in rows if re.match(r"audit\.\d+\.firm$", f)}, key=int)
    for i in firms:
        f, d, sc = (rows[f"audit.{i}.{k}"]["value"] for k in ("firm", "date", "scope"))
        if not any(f in e and d in e and sc in e for e in els):
            raise Level3(f"DET-73: audit {f} {d} not printed with firm, date and scope")
    if not firms and not any("none" in e and "audit" in e.lower() for e in els):
        raise Level3("DET-73: no audits and no 'none'")
    plat, mx = rows["audit.bug_bounty.platform"]["value"], rows["audit.bug_bounty.max"]["value"]
    if not any(plat in e and mx in e for e in els):
        raise Level3("DET-73: bug_bounty platform and max not printed together")
    lmc = rows["audit.last_material_change_audited"]["value"]
    if lmc not in ("yes", "no"):
        raise Level3(f"DET-73: last_material_change_audited {lmc!r}")
    sd = rows["audit.staleness_date"]["value"]
    if not any(sd in e and "audit" in e.lower() for e in els):
        raise Level3(f"DET-73: staleness_date {sd} not printed on the audit line")
    lin = [x for c in r.cells for x in c.lineage if str(x).startswith("audit")]
    if lin:
        raise Level3(f"DET-73: audit_* in lineage {lin[:3]}")
    cp = rows["audit.counterparties"]["value"]
    if (t.synthetic is not None or t.reserve is not None             # A-30, A-69, A-73
            or t.balance_sheet is not None):
        sheet = page["mirror"].get("counterparties")
        if not cp or cp != sheet:
            raise Level3("DET-73: archetype-#2 counterparty enumeration absent or not "
                         "verbatim from the sheet")
        from factory.report.render import provenance_form
        shown = provenance_form(cp, page["wording"])       # ruling 1 (P-10.10): no marker
        if " ".join(shown.split()) not in " ".join(_report_text(page).split()):
            raise Level3("DET-73: counterparty enumeration not printed in the analyst-supplied "
                         "provenance form")
        return f"{len(firms)} audits; bounty; lmc {lmc}; staleness_date {sd}; enumeration"
    if not (cp.startswith(COUNTERPARTY_LITERAL) and "WBTC" in cp):
        raise Level3("DET-73: counterparties literal or WBTC note absent from the sheet row")
    if cp not in _report_text(page):
        raise Level3("DET-73: counterparties literal not printed")
    notes = _conflict_notes(page)
    return (f"{len(firms)} audits; bounty; lmc {lmc}; staleness_date {sd}"
            + (f"; {notes} source-conflict notes with both citations" if notes else ""))


def _conflict_notes(page: dict) -> int:
    """A-59's DET-73 limb (P-11.08's standing rule): every source-conflict row of the
    sheet is printed with both texts and both citations. Backticks are the sheet's
    markdown and are not printed."""
    shown = " ".join(_report_text(page).split())
    rows = page["mirror"].get("source_conflict", [])
    for c in rows:
        for k in ("docs", "docs_url", "source", "source_url"):
            want = " ".join(c[k].replace("`", "").split())
            if want not in shown:
                raise Level3(f"DET-73: source conflict {c['id']} {k} not printed")
    return len(rows)


# DET-74's eighteen tags carry no M/S numbering in the documents; NAMED DEFAULT
# (B-11b): each is identified by a fragment of its own tag text, in the document
# and token section it lives in. Class F is DET-52's (registered), class N the
# rubric Appendix's; neither is re-checked here.
DET74_CLASS_S = {"M1": ("memo", None, "frxUSD not in pilot"),
                 "S1": ("sheet", "crvUSD", "USDC ceiling not web-resolvable"),
                 "S2": ("sheet", "crvUSD", "USDT $135M (Curve News July 2026)")}
# M2 lives in the sheet since B-11d's signed edit D (the memo keeps its copy).
DET74_CLASS_D_NOTE = {"M2": ("GHO", "Sky reserves", "Sky")}


def _analyst_supplied(obj, path="") -> list[tuple[str, dict]]:
    out = []
    if isinstance(obj, dict):
        if obj.get("kind") == "analyst_supplied":
            out.append((path, obj))
        for k, v in obj.items():
            out += _analyst_supplied(v, f"{path}/{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out += _analyst_supplied(v, f"{path}[{i}]")
    return out


def _sheet_section(sheet: str, token: str) -> str:
    m = re.search(rf"^## {re.escape(token)}\n(.*?)(?=^## |\Z)", sheet, re.M | re.S)
    return m.group(1) if m else ""


def det_74(b: Bundle, t: VerifiabilityTree, r: StressReport, page: dict) -> str | None:
    """Analyst-supplied tags by class (R-44), S3. Class I: every consumed
    `analyst_supplied` value carries {source, date} (Level 3 without), > 92 d
    => T-16 Level 1. Class D: the tag's date printed. Class S: the tag absent
    from the consumed sheet version (M1 lives in the memo: the clause's object is
    the sheet, so M1 reads absent from it - recorded in the scope)."""
    import json as _json

    from factory.schema import serialise
    token = page["table"]["token"]
    if page["sheet_hash"] != b.header.sheet_hash:
        raise Level3(f"DET-74: sheet on disk {page['sheet_hash']} is not the consumed "
                     f"version {b.header.sheet_hash}")
    run_date = _dt.datetime.fromtimestamp(b.header.block_timestamp, _dt.UTC).date()
    tags = _analyst_supplied(_json.loads(serialise(b)))
    stale = []
    for path, a in tags:
        if not a.get("source") or not a.get("date"):
            raise Level3(f"DET-74: consumed value without provenance at {path}")
        if (run_date - _dt.date.fromisoformat(str(a["date"]))).days > STALENESS_LIMIT_DAYS:
            stale.append(path)
    els = _report_elements(page)
    section = _sheet_section(page["sheet_text"], token)
    problems = []
    from factory.tags import SUPPLIED, agent_tag_problems  # A-58: the agent marker
    bad_agent = agent_tag_problems(section)
    if bad_agent:
        raise Level3(f"DET-74: [AGENT-SUPPLIED] tag without full provenance at {bad_agent[:3]}")
    undated = []
    for key in ("bug_bounty", "audits[]", "last_material_change_audited"):
        m = re.search(rf"^- `{re.escape(key)}`.*?\[{SUPPLIED} (\d{{4}}-\d{{2}}-\d{{2}})",
                      section, re.M)
        if m and not any(m.group(1) in e and ("audit" in e.lower() or "bounty" in e.lower())
                         for e in els):
            undated.append(f"{key} {m.group(1)}")
    for tag, (tok, frag, word) in DET74_CLASS_D_NOTE.items():
        m = re.search(rf"\[{SUPPLIED} (\d{{4}}-\d{{2}}-\d{{2}}): {re.escape(frag)}",
                      section)
        if tok == token and m and not any(word in e and m.group(1) in e for e in els):
            undated.append(f"{tag} {m.group(1)}")
    if undated:
        problems.append(f"class D tag date(s) not printed {undated}")
    for a in page["mirror"].get("agent_source", []):     # A-59: BOLD's class-D agent tags
        if not any(a["date"] in e and a["url"] in e for e in els):
            undated.append(f"{a['id']} {a['date']}")
    consumed = [tag for tag, (doc, tok, frag) in DET74_CLASS_S.items()
                if doc == "sheet" and tok == token and frag in section]
    if consumed:
        problems.append(f"class S tag(s) still in the consumed sheet version {consumed}")
    if problems:
        raise Level3(f"DET-74: {'; '.join(problems)}" + (f"; T-16 would fire on {stale[:3]}"
                                                         if stale else ""))
    if stale:
        return f"T-16 (L1) enumeration source stale: {stale[:3]}"
    return (f"class I {len(tags)} value(s) dated; class D dates printed; class S absent "
            "(M1 is a memo tag)")


def det_79(b: Bundle, t: VerifiabilityTree, r: StressReport, page: dict) -> str:
    """Template-artifact string leak, S3: zero matches over the pages for the
    rubric's fixed list, the tag shape and the ruled placeholders, and the
    substitution list emitted with the template (R19's patterns included). Items in
    the manifest's `index_only` read index.html only (Amin's ruling, B-11b stop)."""
    sub = page["manifest"]["substitution_list"]
    lits = list(dict.fromkeys([*RUBRIC_LEAKS, *sub["literals"]]))
    pats = list(dict.fromkeys([*RUBRIC_LEAK_PATTERNS, *sub["patterns"]]))
    index_only = set(sub.get("index_only", []))
    hits = []
    for name, html in page["html"].items():
        txt = _s3(page)["text"][name]
        for lit in lits:
            if lit in index_only and name != "index":
                continue
            n = (html if lit.startswith("<") else txt).count(lit)
            if n:
                hits.append(f"{name} {lit!r} x{n}")
        for pat in pats:
            if pat in index_only and name != "index":
                continue
            n = len(re.findall(pat, txt))
            if n:
                hits.append(f"{name} /{pat}/ x{n}")
    if hits:
        raise Level3(f"DET-79: {len(hits)} leak(s): {'; '.join(hits)}")
    return f"{len(lits)} literals, {len(pats)} patterns, 0 matches"


VERDICT_WORDS = ("grade", "score", "letter", "verdict", "rating")


def det_88(b: Bundle, t: VerifiabilityTree, r: StressReport, page: dict) -> str:
    """No grade, score, letter or verdict field (R-52): no key or field id of
    that name in bundle, tree, stress report, table or grid; no such field on
    the pages (an attribute naming one, or a "Grade:"-style label)."""
    import json as _json

    from factory.schema import serialise, serialise_stress, serialise_tree
    word = re.compile(r"(?:^|[._\-\s])(" + "|".join(VERDICT_WORDS) + r")(?:$|[._\-\s])", re.I)
    found = []

    def keys(obj, where):
        if isinstance(obj, dict):
            for k, v in obj.items():
                if word.search(str(k)):
                    found.append(f"{where}:{k}")
                keys(v, where)
        elif isinstance(obj, list):
            for v in obj:
                keys(v, where)

    for where, obj in (("bundle", _json.loads(serialise(b))), ("tree", _json.loads(
            serialise_tree(t))), ("stress", _json.loads(serialise_stress(r))),
            ("grid", page["grid"])):
        keys(obj, where)
    found += [f"table:{x['field_id']}" for x in page["table"]["rows"]
              if word.search(x["field_id"]) or word.search(x["label"])]
    for name, html in page["html"].items():
        if re.search(r'(?:class|id|name|data-[\w-]+)="[^"]*\b(?:' + "|".join(VERDICT_WORDS)
                     + r')\b', html, re.I):
            found.append(f"{name}: attribute")
        if re.search(r"\b(?:" + "|".join(VERDICT_WORDS) + r")\s*[:=]", _s3(page)["text"][name],
                     re.I):
            found.append(f"{name}: label")
    if found:
        raise Level3(f"DET-88: grade/score/verdict field(s) {found[:5]}")
    return "no grade, score, letter or verdict field"


_DATE = re.compile(r"\d{4}-\d{2}(?:-\d{2})?(?: \d{2}:\d{2} UTC)?")
_HEX = re.compile(r"0x[0-9a-fA-F]+(?:…[0-9a-fA-F]+)?|…[0-9a-fA-F]{4}\b")
# P-8.04 (Amin, finding 1): a leading minus - ASCII "-" or U+2212 - is part of the figure;
# a hyphen after a word character ("Member-1") still starts no figure.
_NUM = re.compile(r"(?<![\w§.\-\u2212/#$])[-\u2212]?\$?\d[\d,]*(?:\.\d+)?"
                  r"(?:%|[kMB](?!\w)| days?(?!\w))?(?!\w)")


def _num_tokens(s: str) -> list[str]:
    """Numeric figures in the display rule's sense (B-11b NAMED DEFAULT): a
    number carrying a decimal point, a thousands separator, a percent, a
    currency prefix, a magnitude suffix or a unit, or a bare integer of four or
    more digits. Dates, addresses and their shortened forms are not figures;
    bare integers below 1,000 (counts, names such as "Member 2") are not read, signed or
    not. A leading minus (ASCII or U+2212) belongs to the figure (P-8.04)."""
    out = []
    for x in _NUM.findall(_HEX.sub(" ", _DATE.sub(" ", s))):
        x = x.rstrip(",")
        if re.fullmatch(r"[-\u2212]?\d{1,3}", x):
            continue
        out.append(re.sub(r" day$", " days", x))   # Amin, 2026-09-14: "N day" is "N days"
    return out


# P-8.06 (Amin): generate.md rule 4 as code - a snake_case or camelCase token in prose is a
# field name or a code identifier, never reader English. camelCase means a lowercase run
# followed by capitalised words to the end of the token ("fetchPrice"); token symbols end in
# a ticker run ("crvUSD", "wstETH", "sUSDe", "waEthUSDC") and names such as "PegKeepers"
# start with a capital, so neither is an identifier.
_SNAKE = re.compile(r"(?<![\w/.])[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+(?![\w/])")
_CAMEL = re.compile(r"(?<![\w/.])[a-z]+(?:[A-Z][a-z0-9]+)+(?![\w])")


def _identifiers(s: str) -> list[str]:
    """Code identifiers in prose (one owner; the generation guard reads it)."""
    s = _HEX.sub(" ", s)
    return [*_SNAKE.findall(s), *_CAMEL.findall(s)]


def _figure_allowed(tok: str, allowed: set[str]) -> bool:
    """P-10.14b: DET-89 ignores a leading currency sign when matching a page figure to the
    formatter's strings, exactly as the generation guard does since P-10.10 r5
    (`llm.number_tokens`): "$0.88" matches a printed "0.88"; "$0.89" does not."""
    return tok in allowed or (tok.startswith("$") and tok[1:] in allowed)


def det_89(b: Bundle, t: VerifiabilityTree, r: StressReport, page: dict) -> str:
    """Rendered-figure formatting and units (D-9), S3. (i) The display rule is
    emitted with the template (thousands ","; 2 decimals >= 1k; 4 below 1).
    (ii) The token's decimals come from a `decimals()` read with provenance.
    (iii) Every numeric figure on index and appendix, and on verify outside its
    sheet block, is a figure `fmt` prints for a table or grid value, or a
    number in the template's own text. NAMED DEFAULT: dates are not numeric
    figures; a figure matches by string, not by position. RECORDED READING (Amin,
    B-12 stop, ruling (a)): rubric §3's trigger literals are printed text, read as
    template text is - a threshold in a flag's literal is a ruled constant, not a
    rendered figure."""
    from factory.report.render import infer_unit
    s = _s3(page)
    fmt = s["fmt"]
    rule = page["manifest"]["display_rule"]
    if (rule.get("thousands_separator"), rule.get("usd_ge_1k_decimals"),
            rule.get("token_amount_lt_1_decimals")) != (",", 2, 4):
        raise Level3(f"DET-89: display rule emitted with the template differs: {rule}")
    token = _token_address(b)
    import json as _json

    from factory.schema import serialise
    reads = []

    def walk(o):
        if isinstance(o, dict):
            if o.get("function") == "decimals()" and o.get("source_contract") == token:
                reads.append(o)
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(_json.loads(serialise(b)))
    problems = []
    if not reads:
        problems.append(f"no decimals() read with provenance on the token {token}")
    allowed: set[str] = set()
    for row in page["table"]["rows"]:
        for compact in (False, True):
            allowed.update(_num_tokens(fmt(row["value"], row["unit"], row["denominator"],
                                           compact=compact)))

    def leaves(o):
        if isinstance(o, dict):
            for v in o.values():
                yield from leaves(v)
        elif isinstance(o, list):
            for v in o:
                yield from leaves(v)
        else:
            yield o
    for cell in page["grid"]["cells"]:
        for x in leaves({k: v for k, v in cell.items() if k not in ("id", "source_path")}):
            if isinstance(x, bool) or x is None:
                continue
            u = infer_unit(x)
            forms = [fmt(x, u)]
            if u in ("ratio", "base_units"):
                forms += [fmt(x, u, "d"), fmt(x, u, compact=True), fmt(x, u, "d", compact=True)]
            for f in forms:
                allowed.update(_num_tokens(f))
    for text in page["template_strings"]:
        allowed.update(_num_tokens(text))
    for row in page.get("trigger_table", {}).values():        # ruling (a), B-12
        allowed.update(_num_tokens(row["name"]))
    stray: dict[str, int] = {}
    for name in ("index", "appendix", "verify"):
        html = page["html"][name]
        if name == "verify":
            html = re.sub(r'<pre class="sheet">.*?</pre>', " ", html, flags=re.S)
        # Amin, run 8 ruling 2: figures inside <code> elements (hashes, fingerprints) are
        # not figures
        html = re.sub(r"<code\b[^>]*>.*?</code>", " ", html, flags=re.S)
        for tok in _num_tokens(_page_text(html)):
            if not _figure_allowed(tok, allowed):
                stray[f"{name}:{tok}"] = stray.get(f"{name}:{tok}", 0) + 1
    if stray:
        problems.append(f"{len(stray)} figure string(s) not printed by fmt: "
                        f"{sorted(stray)[:12]}")
    if problems:
        raise Level3(f"DET-89: {'; '.join(problems)}")
    return "display rule emitted; decimals() read; every figure a fmt output"


# ------------------------------------------- S3, consumer "report" (B-12) ----------
#
# The log, the flags, the banner and gate integrity (P-7.01 R13-R16; rubric A-17;
# inventory H). `page` additionally carries, from the report stage:
#   `trigger_table`   rubric §3, parsed (factory.rubric)
#   `log_entries`     the token's event log AFTER this run's planned lines (models)
#   `log_raw`         the same lines as raw JSON objects (DET-60's closed schema)
#   `log_date`        this run's date (UTC date of the block timestamp)
#   `record_triggers` this run's `{trigger, level, source_entry}` - check-fired
#                     triggers plus the report stage's T-28 / T-23 gate lines
#   `prior_results`   the S0-S2 results as `{entry_id, stage, result, scope_condition}`
#   `report_manifest` the report manifest; `run_hashes` `{date: {hash fields}}` from
#                     the gate records (DET-87); `site_report_hash` the report_hash of
#                     a page already under `out/site/<T>/`, or None.

QUARANTINE_FIELDS = {"type", "date", "token", "trigger", "level", "resolution_type",
                     "resolution_date"}
EVIDENCE = {"template_change": "template_hash", "intake_change": "sheet_hash",
            "config_change": "frozen_set_hash", "rubric_change": "rubric_hash",
            "code_fix": "pipeline_version", "data_correction": "bundle_hash"}


def _open(page: dict) -> list:
    from factory.eventlog import open_entries
    return open_entries(page["log_entries"], page["table"]["token"])


def det_12_s3(b: Bundle, t: VerifiabilityTree, r: StressReport, page: dict) -> str:
    """DET-12, S3: every log entry's trigger is in rubric §3 at its printed level;
    the page's flags line names every trigger the record carries, and only those."""
    from factory.eventlog import quarantine_lines
    table = page["trigger_table"]
    token = page["table"]["token"]
    bad = [f"{e.trigger}/L{e.level}" for _, e in quarantine_lines(page["log_entries"], token)
           if e.trigger not in table or e.level not in table[e.trigger]["levels"]]
    if bad:
        raise Level3(f"DET-12: log entries off the printed table {bad[:4]}")
    fired = list(dict.fromkeys(x["trigger"] for x in page["record_triggers"]))
    from factory.rubric import T28_WITHHELD_TITLE, t28_withheld_only
    if t28_withheld_only(page["record_triggers"]):                        # A-79
        table = {**table, "T-28": {**table["T-28"], "name": T28_WITHHELD_TITLE}}
    pills = [e for e in _s3(page)["el"]["index"] if re.fullmatch(r"\d+ notice\(s\): .+", e)]
    if not fired:
        if pills or page["wording"]["pills"]["flags_none"] not in _s3(page)["el"]["index"]:
            raise Level3("DET-12: no trigger this run, but the flags line does not say so")
        return "no triggers; flags line empty"
    if len(pills) != 1:
        raise Level3(f"DET-12: {len(pills)} flags lines for {len(fired)} trigger(s)")
    n = int(pills[0].split(" ", 1)[0])
    tp = page["wording"].get("trigger_pill", {})
    missing = [x for x in fired if (tp[x].split("{")[0].strip() if x in tp
                                    else table[x]["name"]) not in pills[0]]
    if n != len(fired) or missing:
        raise Level3(f"DET-12: flags line {pills[0]!r} against record triggers {fired}")
    return f"{len(fired)} trigger(s) on the flags line; log entries on the printed table"


def det_58(b: Bundle, t: VerifiabilityTree, r: StressReport, page: dict) -> str:
    """Flags where triggers fired: every open Level-1 entry has a flag element in its
    trigger's section with the trigger's literal text, the entry id and the original
    fire date; a flag with no open entry fails. NAMED DEFAULT: a flag is
    `<p class="flag" data-section=... data-entry=...>`; the section is the attribute."""
    import html as _html
    table = page["trigger_table"]
    from factory.rubric import T28_WITHHELD_TITLE, t28_withheld_only
    if t28_withheld_only(page.get("record_triggers", [])):                # A-79
        table = {**table, "T-28": {**table["T-28"], "name": T28_WITHHELD_TITLE}}
    want = {eid: e for eid, e in _open(page) if e.level == 1}
    flags = re.findall(r'<p class="flag" data-section="([^"]*)" data-entry="([^"]*)">(.*?)</p>',
                       page["html"]["index"], flags=re.S)
    seen = {}
    for section, eid, body in flags:
        text = _html.unescape(re.sub(r"<[^>]+>", " ", body))
        if eid not in want:
            raise Level3(f"DET-58: flag {eid} has no open Level-1 entry")
        e = want[eid]
        row = table[e.trigger]
        a79 = e.trigger == "T-28" and row["name"] == T28_WITHHELD_TITLE     # A-79 only
        named = (row["name"].lower() in text.lower()) if a79 else (row["name"] in text)
        if (_html.unescape(section) != row["section"] or not named
                or eid not in text or e.date not in text):
            raise Level3(f"DET-58: flag {eid} lacks its section, literal, id or fire date")
        seen[eid] = True
    unflagged = sorted(set(want) - set(seen))
    if unflagged:
        raise Level3(f"DET-58: open Level-1 entr(ies) with no flag {unflagged}")
    return f"{len(want)} open Level-1 entr(ies) flagged"


def det_59(b: Bundle, t: VerifiabilityTree, r: StressReport, page: dict) -> str:
    """Stale-page banner and cap (R-33): an open Level 2/3 entry puts the banner
    literals on the page ("Last successful run: [date]", "Current run: quarantined —
    [trigger category]"); >= 4 consecutive quarantined runs replace the body with
    "Under review — last successful run [date]"; no open Level 2/3 entry, no banner;
    (b) the "behavioral tier: pending" literal on the rendered report. A-20 (P-8.01):
    (b) reads per page - on the site page, once a snapshot exists under
    `out/behavioral/<T>/`, the behavioral block replaces the literal (never both, never
    neither); `factory.site` evaluates that half at site build. NAMED DEFAULT (R16): with no
    published report the date reads "none yet"; the body the banner stands over is
    the rehearsal page, which never reaches `out/site/` (DET-13(d))."""
    from factory.eventlog import consecutive_quarantined_runs, last_published
    w = page["wording"]["banner"]
    token = page["table"]["token"]
    txt = _s3(page)["text"]["index"]
    table = page["trigger_table"]
    heavy = [e for _, e in _open(page) if e.level in (2, 3)]
    last = last_published(page["log_entries"], token)
    date = last.date if last else w["none"]
    runs = consecutive_quarantined_runs(page["log_entries"], token)
    lits = [w["last"].format(date=date)]
    if heavy:
        cat = ", ".join(sorted({table[e.trigger]["name"] for e in heavy}))
        lits.append(w["current"].format(category=cat))
    review = w["review"].format(date=date)
    if "behavioral tier: pending" not in txt:
        raise Level3('DET-59(b): the "behavioral tier: pending" literal is absent')
    if not heavy:
        if w["current"].split("{")[0] in txt:
            raise Level3("DET-59: quarantine banner on a run with no open Level 2/3 entry")
        return "no open Level 2/3 entry; no banner"
    missing = [x for x in lits if x not in txt]
    if missing:
        raise Level3(f"DET-59: banner literal(s) absent {missing}")
    if runs >= 4 and (review not in txt or 'class="finding"' in page["html"]["index"]):
        raise Level3(f"DET-59: {runs} consecutive quarantined runs but the page is not "
                     "'Under review' without a body")
    if runs < 4 and review in txt:
        raise Level3(f"DET-59: 'Under review' at {runs} consecutive quarantined run(s)")
    return f"banner: {lits[-1]}; consecutive quarantined runs {runs}"


def det_60(b: Bundle, t: VerifiabilityTree, r: StressReport, page: dict) -> str:
    """Log entries complete: every trigger fired this run has exactly one entry
    (Level 1: its open entry, lifecycle (ii); Level 2/3: its fire line dated this
    run); closed schema; level per DET-12; resolution fields set together.
    The methodology-page row-count clause is evaluated by `factory.site`, which refuses
    to write the site when the page's rendered log rows differ from the quarantine lines
    across the three logs (P-9.01 D1): the page is site-level, the harness per token."""
    from factory.eventlog import open_entries, quarantine_lines
    token = page["table"]["token"]
    table = page["trigger_table"]
    for raw in page["log_raw"]:
        if raw.get("type") == "quarantine" and set(raw) != QUARANTINE_FIELDS:
            raise Level3(f"DET-60: quarantine line fields {sorted(set(raw) ^ QUARANTINE_FIELDS)}")
    lines = quarantine_lines(page["log_entries"], token)
    for _, e in lines:
        if (e.resolution_type is None) != (e.resolution_date is None):
            raise Level3("DET-60: resolution_type and resolution_date set apart")
        if e.trigger not in table or e.level not in table[e.trigger]["levels"]:
            raise Level3(f"DET-60: {e.trigger} at level {e.level} is off DET-12's table")
    opened = open_entries(page["log_entries"], token)
    for trig, lvl in sorted({(x["trigger"], x["level"]) for x in page["record_triggers"]}):
        if lvl == 1:
            n = sum(1 for _, e in opened if (e.trigger, e.level) == (trig, 1))
        else:
            n = sum(1 for _, e in lines if (e.trigger, e.level, e.date) == (trig, lvl,
                    page["log_date"]) and e.resolution_date is None)
        if n != 1:
            raise Level3(f"DET-60: {trig} (L{lvl}) fired this run with {n} entries")
    return f"{len(lines)} quarantine line(s); every fired trigger has one entry"


def det_87(b: Bundle, t: VerifiabilityTree, r: StressReport, page: dict) -> str:
    """Resolution evidence (R-51): `template_hash` and `pipeline_version` present on
    the manifest; every resolved log entry has an evidence record whose type's hash
    differs between the fire run and the resolution run. NAMED DEFAULTS (B-13, runs
    keyed by run block, Amin 2026-09-14): the evidence is captured when the resolution
    is planned - the fire run found through the gate records by the log's date, before
    this run rewrites its own - and kept in `out/evaluation/<T>/resolutions.jsonl`;
    `config_change` reads `frozen_set_hash`, `data_correction` `bundle_hash` (the re-read
    differs), `rubric_change` the record's `rubric_hash`."""
    from factory.eventlog import quarantine_lines
    man = page["report_manifest"]
    if not (man.get("template_hash") and man.get("pipeline_version")):
        raise Level3("DET-87: template_hash or pipeline_version absent from the manifest")
    evidence = page.get("resolution_evidence", [])
    resolved = [e for _, e in quarantine_lines(page["log_entries"], page["table"]["token"])
                if e.resolution_date is not None]
    for e in resolved:
        key = (e.date, e.trigger, e.level, e.resolution_type, e.resolution_date)
        match = [x for x in evidence if (x["date"], x["trigger"], x["level"],
                                         x["resolution_type"], x["resolution_date"]) == key]
        if not match:
            raise Level3(f"DET-87: {e.trigger} resolved by {e.resolution_type} with no evidence")
        x = match[-1]
        if x["field"] != EVIDENCE.get(e.resolution_type) or not x["fire_value"] \
                or not x["resolution_value"]:
            raise Level3(f"DET-87: {e.trigger} evidence reads {x['field']} for "
                         f"{e.resolution_type}")
        if x["fire_value"] == x["resolution_value"]:
            raise Level3(f"DET-87: {e.trigger} resolved by {e.resolution_type} but {x['field']} "
                         "did not change")
    return f"manifest hashes present; {len(resolved)} resolution(s) evidenced"


def det_13(b: Bundle, t: VerifiabilityTree, r: StressReport, page: dict) -> str:
    """Gate integrity, run last over the record as it stands. (a) the manifest embeds
    this bundle's hash, its report_hash recomputes, and the page prints it; (b)
    revision_count in {0, 1}; (c) every registered entry has exactly one result in
    the closed set, `not_applicable` only with a scope; (d) no page for this run under
    `out/site/` while a Level 2/3 entry is open; (e) resolution types closed; (f) a
    Level-3 condition unquarantined - vacuous while DET-09 is unregistered (A-16); (g)
    `revision_count = 1` cites only LLM IDs with the bundle unchanged."""
    from factory.eventlog import RESOLUTION_TYPES, quarantine_lines
    from factory.report.manifest import ORDER, report_hash
    man = page["report_manifest"]
    if man["bundle_hash"] != b.header.bundle_hash:
        raise Level3("DET-13(a): the manifest's bundle_hash is not this bundle's")
    if report_hash({k: man[k] for k in ORDER}) != man["report_hash"]:
        raise Level3("DET-13(a): report_hash does not recompute")
    if man["report_hash"][:16] not in _s3(page)["text"]["index"]:
        raise Level3("DET-13(a): the page does not print its report fingerprint")
    rev = page.get("revision_count", 0)
    if rev not in (0, 1):
        raise Level3(f"DET-13(b): revision_count {rev}")
    results = [*page["prior_results"], *page.get("_s3_results", [])]
    ids = [x["entry_id"] for x in results]
    want = [c.entry_id for c in CHECKS if c.entry_id != "DET-13"
            and applies(c, _page_token(b, page))]                           # A-33
    if sorted(ids) != sorted(want):
        raise Level3(f"DET-13(c): record entries differ {sorted(set(ids) ^ set(want))[:4]}")
    for x in results:
        if x["result"] not in ("pass", "fail", "not_applicable", "error", "not_evaluated"):
            raise Level3(f"DET-13(c): {x['entry_id']} result {x['result']!r}")
        if x["result"] in ("not_applicable", "not_evaluated") and not x.get("scope_condition"):
            raise Level3(f"DET-13(c): {x['entry_id']} {x['result']} without a scope")
        if x["result"] == "not_evaluated" and not x["entry_id"].startswith("LLM-"):
            raise Level3(f"DET-13(c): {x['entry_id']} not_evaluated outside LLM-01-06 (A-24)")
    token = page["table"]["token"]
    heavy = [e for _, e in _open(page) if e.level in (2, 3)]
    if heavy and page.get("site_report_hash") == man["report_hash"]:
        raise Level3("DET-13(d): a page for this run is published with a Level 2/3 entry open")
    for _, e in quarantine_lines(page["log_entries"], token):
        if e.resolution_type is not None and e.resolution_type not in RESOLUTION_TYPES:
            raise Level3(f"DET-13(e): resolution_type {e.resolution_type!r}")
    if rev == 1 and not all(c.startswith("LLM-") for c in page.get("revision_cause", [])):
        raise Level3("DET-13(g): a revision against a non-prose failure")
    f_scope = ("(f) vacuous: DET-09 unregistered (A-16)"
               if not any(c.entry_id == "DET-09" for c in CHECKS) else "(f) checked")
    return f"(a)-(e), (g) hold over {len(results)} results; {f_scope}"


# ------------------------------------ S3, consumers "report" and "judge" (B-13) ----------
#
# `page` additionally carries, from the report stage: `prose` {slot: text} (absent when no
# generation ran), `judge_envelope` (the post-checked envelope as JSON, or None) with
# `judge_error`, and `remediation_unaddressed` (pass-2 defects answered "no").

PROSE_BLOCK = re.compile(r'<div class="prose-slot" data-slot="([^"]+)">(.*?)</div>', re.S)


def det_80(b: Bundle, t: VerifiabilityTree, r: StressReport, page: dict) -> str:
    """Required prose slots present, non-empty, bounded: every `prose_slots[]` id renders a
    non-empty `prose-slot` block on the index, and no slot paragraph appears outside its
    block (no LLM text inside a template-rendered element). NAMED DEFAULT: a paragraph
    of 40+ characters counts; its first 60 characters are searched."""
    from factory.mirror import archetype
    from factory.report.llm import declared_slots
    html = page["html"]["index"]
    blocks = dict(PROSE_BLOCK.findall(html))
    tok = b.header.token if b is not None else (page.get("table") or {}).get("token", "")
    want = declared_slots(page["manifest"], archetype(tok))                       # A-31
    empty = [x for x in want if not _page_text(blocks.get(x, "")).strip()]
    if empty:
        raise Level3(f"DET-80: slot(s) absent or empty {empty}")
    outside = _page_text(PROSE_BLOCK.sub(" ", html))
    leaks = [slot for slot, body in blocks.items()
             for para in re.findall(r"<p>(.*?)</p>", body, re.S)
             if len(_page_text(para)) >= 40 and _page_text(para)[:60] in outside]
    if leaks:
        raise Level3(f"DET-80: slot text outside its block {sorted(set(leaks))}")
    return f"{len(want)} slots present and bounded"


def _llm_row(cid: str):
    def fn(b: Bundle, t: VerifiabilityTree, r: StressReport, page: dict) -> str:
        if page.get("judge_withdrawn"):                              # A-24 (P-8.05)
            raise NotEvaluated(page["judge_withdrawn"])
        env = page.get("judge_envelope")
        if env is None:
            raise RuntimeError(page.get("judge_error") or "no judge envelope")   # -> error
        crit = [c for c in env["criteria"] if c["id"] == cid]
        if len(crit) != 1:
            raise RuntimeError(f"{cid}: {len(crit)} criteria in the envelope")
        if cid in page.get("judge_item_errors", {}):             # ruling (A) a1
            raise RuntimeError(f"{cid}: invalid item - {page['judge_item_errors'][cid]}")
        defects = crit[0]["defects"]
        open_ = [x for x in page.get("remediation_unaddressed", []) if x["criterion"] == cid]
        if defects or open_:
            kinds = sorted({(d["kind"], d["location"]["section_id"]) for d in defects})
            raise Level3(f"{cid}: {len(defects)} surviving defect(s) {kinds[:4]}; "
                         f"{len(open_)} pass-1 defect(s) not addressed")
        return f"{cid}: no surviving defect ({len(crit[0]['items'])} item(s))"
    fn.__name__ = f"llm_{cid[-2:]}"
    fn.__doc__ = (f"{cid}, a pure reader of the stored, post-checked judge envelope (rubric "
                  "2.1): fail on a surviving defect or an unaddressed pass-1 defect (R-48a); "
                  "error when no envelope exists.")
    return fn


llm_01, llm_02, llm_03, llm_04, llm_05, llm_06 = (_llm_row(f"LLM-0{i}") for i in range(1, 7))


def det_85(b: Bundle, t: VerifiabilityTree, r: StressReport, page: dict) -> str:
    """Fail-closed harness: the record holds a result for every registered DET and LLM
    entry (A-16's scope; DET-13 follows), and no result is `error` - an error blocks
    publication (T-25)."""
    results = [*page["prior_results"], *page.get("_s3_results", [])]
    want = sorted(c.entry_id for c in CHECKS if c.entry_id not in ("DET-85", "DET-13")
                  and applies(c, _page_token(b, page)))                     # A-33
    ids = sorted(x["entry_id"] for x in results)
    if ids != want:
        raise Level3(f"DET-85: record entries differ {sorted(set(ids) ^ set(want))[:4]}")
    errors = [x["entry_id"] for x in results if x["result"] == "error"]
    if errors:
        raise Level3(f"DET-85: error on {errors[:8]}")
    return f"{len(results)} results, no error"


CHECKS: list[Check] = [
    Check("DET-02", "S0", 3, det_02), Check("DET-12", "S0", 3, det_12),
    Check("DET-77", "S0", 3, det_77),
    Check("DET-83", "S1", 3, det_83), Check("DET-86", "S1", 3, det_86),
    Check("DET-01", "S1", 3, det_01), Check("DET-03", "S1", 3, det_03),
    Check("DET-04", "S1", 3, det_04), Check("DET-07", "S1", 2, det_07),
    Check("DET-20", "S1", 3, det_20), Check("DET-21", "S1", 2, det_21),
    Check("DET-33", "S1", 3, det_33), Check("DET-55", "S1", 3, det_55),
    Check("DET-61", "S1", 1, det_61), Check("DET-62", "S1", 3, det_62),
    Check("DET-63", "S1", 2, det_63), Check("DET-65", "S1", 2, det_65),
    Check("DET-66", "S1", 3, det_66),
    Check("DET-68", "S1", 3, det_68), Check("DET-08", "S1", 2, det_08),
    Check("DET-10", "S1", 3, det_10),
    Check("DET-29a", "S1", 3, det_29a),                # B-8, P-7.03's recorded readings
    Check("DET-71", "S1", 3, det_71),                  # B-9, P-7.03 ruling 3
    Check("DET-76e", "S1", 3, det_76e),                # B-9, P-7.01 R7
    Check("DET-82", "S1", 3, det_82),
    Check("DET-90", "S1", 1, det_90, archetypes=frozenset({"synthetic"})),   # P-10.07
    Check("DET-91", "S1", 3, det_91, archetypes=frozenset({"reserve"})),     # A-66
    Check("DET-92", "S1", 1, det_92, archetypes=frozenset({"reserve"})),     # A-66
    Check("DET-93", "S1", 2, det_93, archetypes=frozenset({"reserve"})),     # A-66
    Check("DET-94", "S1", 3, det_94, archetypes=frozenset({"balance_sheet"})),   # A-72
    Check("DET-95", "S1", 1, det_95, archetypes=frozenset({"balance_sheet"})),   # A-72
    Check("DET-96", "S1", 1, det_96, archetypes=frozenset({"balance_sheet"})),   # A-72
    Check("DET-97", "S1", 1, det_97, archetypes=frozenset({"balance_sheet"})),   # A-72
    Check("DET-52", "S1", 3, det_52),
    # S2 - the tree (P-5.01 R6); Level 2 = the report is not published.
    Check("DET-14", "S2", 2, det_14), Check("DET-19", "S2", 2, det_19),
    Check("DET-70", "S2", 2, det_70), Check("DET-11", "S2", 2, det_11),
    # B-8 (P-7.01 R1): buckets (a)+(b) at S2, consumer "tree", bundle + tree only.
    Check("DET-06", "S2", 2, det_06), Check("DET-16", "S2", 2, det_16),
    Check("DET-22", "S2", 2, det_22), Check("DET-28", "S2", 2, det_28),
    Check("DET-34", "S2", 2, det_34), Check("DET-67", "S2", 2, det_67),
    Check("DET-72", "S2", 2, det_72),
    Check("DET-05", "S2", 2, det_05), Check("DET-15", "S2", 2, det_15),   # B-9
    Check("DET-32", "S2", 2, det_32),                                     # B-9
    # S2 - the stress module (P-6.04, B-2). Same stage, different consumer.
    Check("DET-24", "S2", 2, det_24, "stress"),
    Check("DET-29bc", "S2", 2, det_29bc, "stress"),
    Check("DET-30", "S2", 2, det_30, "stress"),
    Check("DET-31", "S2", 2, det_31, "stress"),
    Check("DET-35", "S2", 2, det_35, "stress"),
    Check("DET-50", "S2", 2, det_50, "stress"),
    Check("DET-45", "S2", 2, det_45, "stress"),
    Check("DET-26", "S2", 2, det_26, "stress"),
    Check("DET-27", "S2", 2, det_27, "stress"),
    Check("DET-69", "S2", 2, det_69, "stress"),
    Check("DET-23c", "S2", 2, det_23c, "stress"),
    Check("DET-32-lineage", "S2", 2, det_32_lineage, "stress"),          # B-9
    Check("DET-84", "S2", 2, det_84, "report"),                           # B-10
    Check("DET-25", "S2", 2, det_25, "stress"),
    Check("DET-37", "S2", 2, det_37, "stress"),
    Check("DET-38", "S2", 2, det_38, "stress"),
    Check("DET-39", "S2", 2, det_39, "stress"),
    Check("DET-40", "S2", 2, det_40, "stress"),
    Check("DET-41", "S2", 2, det_41, "stress"),
    Check("DET-42", "S2", 2, det_42, "stress"),
    Check("DET-43", "S2", 2, det_43, "stress"),
    Check("DET-44", "S2", 2, det_44, "stress"),
    Check("DET-48", "S2", 2, det_48, "stress"),
    Check("DET-49", "S2", 2, det_49, "stress"),
    Check("DET-46", "S2", 2, det_46, "stress"),
    Check("DET-47", "S2", 2, det_47, "stress"),
    Check("DET-51", "S2", 2, det_51, "stress"),
    # S3 - the rendered page and table.json (B-11b, P-7.01 R9); Level 2 = the
    # pages route to out/rehearsal/ and `out/site/` receives nothing.
    Check("DET-14cd", "S3", 2, det_14cd, "report"),
    Check("DET-22-S3", "S3", 2, det_22_s3, "report"),
    Check("DET-29c", "S3", 2, det_29c, "report"),
    Check("DET-17", "S3", 2, det_17, "report"),
    Check("DET-18", "S3", 2, det_18, "report"),
    Check("DET-36", "S3", 2, det_36, "report"),
    Check("DET-53", "S3", 2, det_53, "report"),
    Check("DET-54", "S3", 2, det_54, "report"),
    Check("DET-56", "S3", 2, det_56, "report"),
    Check("DET-57", "S3", 2, det_57, "report"),
    Check("DET-73", "S3", 2, det_73, "report"),
    Check("DET-74", "S3", 3, det_74, "report"),
    Check("DET-79", "S3", 2, det_79, "report"),
    Check("DET-88", "S3", 2, det_88, "report"),
    Check("DET-89", "S3", 2, det_89, "report"),
    # B-12 (P-7.01 R13-R16, A-17): the log, flags, banner and gate integrity; DET-13 last.
    Check("DET-12-S3", "S3", 2, det_12_s3, "report"),
    Check("DET-58", "S3", 2, det_58, "report"),
    Check("DET-59", "S3", 2, det_59, "report"),
    Check("DET-60", "S3", 2, det_60, "report"),
    Check("DET-87", "S3", 2, det_87, "report"),
    # B-13 (R12; rubric 2.1/2.2): the prose slots, the judge's six criteria, fail-closed.
    Check("DET-80", "S3", 2, det_80, "report"),
    Check("LLM-01", "S3", 2, llm_01, "judge"), Check("LLM-02", "S3", 2, llm_02, "judge"),
    Check("LLM-03", "S3", 2, llm_03, "judge"), Check("LLM-04", "S3", 2, llm_04, "judge"),
    Check("LLM-05", "S3", 2, llm_05, "judge"), Check("LLM-06", "S3", 2, llm_06, "judge"),
    Check("DET-85", "S3", 2, det_85, "report"),
    Check("DET-13", "S3", 2, det_13, "report"),
]


# A-33 (P-10.04): the 29 rows marked `[archetypes: cdp]` in §1, by the object they lack
# on archetype #2 (debt, positions, stabilizer, GSM, trove / LUSD control, cell grid,
# LP-flight grid). Set on the registry here; DET-12 (A-48) holds it equal to the markers.
CDP_ONLY = frozenset({
    "DET-03", "DET-07", "DET-06", "DET-82", "DET-05", "DET-20", "DET-21", "DET-23",
    "DET-25", "DET-26", "DET-27", "DET-45", "DET-28", "DET-35", "DET-46", "DET-47",
    "DET-51", "DET-71", "DET-37", "DET-38", "DET-39", "DET-40", "DET-41", "DET-42",
    "DET-43", "DET-48", "DET-49", "DET-50", "DET-36"})
for _c in CHECKS:
    if base_id(_c.entry_id) in CDP_ONLY:
        _c.archetypes = frozenset({"cdp"})
    if base_id(_c.entry_id) == "DET-36":            # A-65 (memo #3 §6, row 1); A-71
        _c.archetypes = frozenset({"cdp", "reserve", "balance_sheet"})
    if base_id(_c.entry_id) in ("DET-28", "DET-35"):        # A-71: the LitePSM
        _c.archetypes = frozenset({"cdp", "balance_sheet"})
    if base_id(_c.entry_id) == "DET-22":                    # A-71: no §3 stabilizer on #4
        _c.archetypes = frozenset({"cdp", "synthetic", "reserve"})

def evaluate_harness(bundle: Bundle, ctx: dict) -> HarnessOutcome:
    """S0 then S1 for the gate-evaluation record (B-10): the same checks as
    `run_harness`, fail-closed per result, but never raising - the record must
    hold every registered entry's result, including a failing one."""
    results: list[GateResult] = []
    triggers: list[tuple[str, int]] = []
    for stage in ("S0", "S1"):
        for chk in (c for c in CHECKS if c.stage == stage and applies(c, bundle.header.token)):
            try:
                fired = chk.fn(bundle, ctx)
                scope = (f"{fired[0]} (L{fired[1]})" if isinstance(fired, tuple)
                         else fired if isinstance(fired, str) else None)
                results.append(GateResult(entry_id=chk.entry_id, result="pass",
                                          scope_condition=scope))
                if isinstance(fired, tuple):
                    triggers.append(fired)
            except Level3 as exc:
                results.append(GateResult(entry_id=chk.entry_id, result="fail",
                                          scope_condition=str(exc)[:500]))
            except Exception as exc:                       # DET-85 fail-closed
                results.append(GateResult(entry_id=chk.entry_id, result="error",
                                          scope_condition=f"{type(exc).__name__}: {exc}"[:500]))
    return HarnessOutcome(results, triggers)


def run_harness(bundle: Bundle, ctx: dict) -> HarnessOutcome:
    """Run S0 then S1, fail-closed. A Level 3 RAISES — promotion unreachable.

    DET-85's Step-3 scope: every check yields a result; an exception is
    recorded as `error`, never `pass` and never `not_applicable`.
    """
    results: list[GateResult] = []
    triggers: list[tuple[str, int]] = []
    for stage in ("S0", "S1"):
        for chk in (c for c in CHECKS if c.stage == stage and applies(c, bundle.header.token)):
            try:
                fired = chk.fn(bundle, ctx)
                results.append(GateResult(entry_id=chk.entry_id, result="pass"))
                if fired:
                    triggers.append(fired)
            except Level3 as exc:
                results.append(GateResult(entry_id=chk.entry_id, result="fail"))
                raise Level3(f"{chk.entry_id}: {exc}", fired=exc.fired) from exc
            except Exception as exc:                       # DET-85 fail-closed
                results.append(GateResult(entry_id=chk.entry_id, result="error"))
                raise Level3(f"{chk.entry_id} harness error (T-25): {exc}",
                             fired=[("T-25", 2)]) from exc
    if any(lvl >= 2 for _, lvl in triggers):
        heavy = [(t, lvl) for t, lvl in triggers if lvl >= 2]
        raise Level3(f"Level 2 trigger(s): {[t for t, _ in heavy]}", fired=heavy)
    return HarnessOutcome(results, triggers)


def today() -> _dt.date:
    return _dt.date.today()
