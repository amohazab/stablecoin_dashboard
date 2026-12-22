"""A-82 (memo #4 §8 (c), gate 15 B; P-15.03): USDS's ledger classes compared by name.

One pure function, shared by the adapter (which records the wound-down names in the bundle
for the page) and DET-63 (which fires on them), so the two cannot disagree. An ilk counts
when its debt or its ceiling (memo #4 §8 (d)) is non-zero."""

from __future__ import annotations


def prior_ceilings(prior_bs, prior_block: int, baseline: tuple) -> dict[str, int] | None:
    """The prior run's ceilings: its bundle's field, else the dated `[[ledger_baseline]]`
    rows of its own block; None when neither exists."""
    if prior_bs.ceilings is not None:
        return dict(prior_bs.ceilings)
    rows = [r for r in baseline if int(r["block"]) == prior_block]
    return {r["ilk"]: int(r["ceiling_rad"]) for r in rows} if rows else None


def compare(prior_ilks, prior_ceil: dict[str, int], ilks, ceilings: dict[str, int]) -> dict:
    """`removed` (Level 2), `wound_down` (Level 1) and `added` names, each sorted."""
    seen = {i.ilk for i in prior_ilks if i.debt or prior_ceil.get(i.ilk)}
    debt = {i.ilk: i.debt for i in ilks}
    now = {i for i in debt if debt[i] or ceilings.get(i)}
    gone = seen - now
    wound = {i for i in gone if prior_ceil.get(i, None) == 0 and not debt.get(i)}
    return {"removed": sorted(gone - wound), "wound_down": sorted(wound),
            "added": sorted(now - seen)}
