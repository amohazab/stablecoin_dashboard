"""Archetype #3's per-token instances in one place (A-66..A-69 for USDtb; A-80 for RLUSD).

Memo #3 is one archetype; its tokens differ only where a ruling says so (Q39 deltas).
Each literal below is a rubric instance, named by the amendment that owns it; the harness,
the stress cells and the report read them from here and keep no token branch of their own.
"""

from __future__ import annotations

PROFILE: dict[str, dict] = {
    "USDtb": {                                       # A-66..A-69 (gate 10)
        "tokens_key": "tokens_total",                # memo #3 §2: redeemable tokens
        "identities": ("lines", "chains", "surplus"),  # DET-91: all three keyed
        "as_of_check": "gap",                        # DET-92: |supply - tokens_ethereum| <= 1
        "roles": {"default_admin": "DEFAULT_ADMIN", "minter_burner": "MINTER_BURNER_ROLE",
                  "blocklister": "BLOCKLISTER_ROLE", "pauser": "PAUSER_ROLE"},
        "mint_roles": ("minter_burner",),            # DET-15(b): the only mint path's role
        "tags": {"feed": "FR-T10", "supply_fall": "FR-T12", "ethena": "FR-T15"},
        # memo #3 §6 as signed at gate 10 (A-68)
        "stress": {"row2_loss": ("cash_uninsured",), "row3_base": ("line_buidl",),
                   "surplus": "surplus", "row2_break_even": False,
                   "bank_loss": "the examined uninsured cash is lost in full",
                   "fund_haircut": "fund NAV falls by h in {0.5%, 1%, 3%}"},
        "scope_fund_line": "the fund's own holdings and liquidity are not analyzed (memo #3 §7)",
        # the report table's per-token rows (P-12.06's rows, unchanged)
        "table": {"exam": (("as_of", "utc_second"), ("signed", "plain_date"),
                           ("reserves_total", "usd"), ("tokens_total", "tokens"),
                           ("tokens_ethereum", "tokens"), ("tokens_solana", "tokens"),
                           ("line_cash", "usd"), ("cash_uninsured", "usd"), ("line_buidl", "usd"),
                           ("surplus", "usd"), ("buidl_solana", "usd"), ("buidl_bsc", "usd"),
                           ("buidl_avalanche", "usd"), ("buidl_aptos", "usd")),
                  "blocked": ("FR-T06", ("blocked", "candidates")), "paused": "FR-T05",
                  "old_minting": "FR-T08", "pools": "FR-T13", "haircut_den": "line_buidl"},
        "perimeter": ("USDtb is minted only by the token's mint-burn role; its backing is the "
                      "asset lines of the issuer's latest independent examination, all chains "
                      "pooled (memo #3 §2)"),
    },
    "RLUSD": {                                       # A-80 (gate 13, P-14.02)
        "tokens_key": "units_total",                 # D-4: outstanding units as printed
        "identities": ("lines",),                    # D-3: one keyed identity, adj_* counted
        "as_of_check": "bound",                      # D-2: supply at the as-of block <= units
        "roles": {"default_admin": "DEFAULT_ADMIN", "upgrader": "UPGRADER_ROLE",
                  "minter": "MINTER_ROLE", "burner": "BURNER_ROLE", "pauser": "PAUSER_ROLE",
                  "clawbacker": "CLAWBACKER_ROLE"},
        "mint_roles": ("minter",),
        "tags": {"feed": "FR-R09", "supply_fall": "FR-R11", "ethena": "FR-R14"},
        # memo #3 §6's RLUSD delta (gate 13, question 4; A-80): the whole cash line, its
        # break-even printed; row 3 over bills and funds; reserves - units computed
        "stress": {"row2_loss": ("line_cash",), "row3_base": ("line_tbills", "line_mmf"),
                   "surplus": None, "row2_break_even": True,
                   "bank_loss": "the whole cash line is lost; the examination prints no "
                                "insured share",
                   "fund_haircut": "the bills and funds lines fall together by h in "
                                   "{0.5%, 1%, 3%}"},
        # A-81 (Amin, gate (d) B item 7): the funds are several
        "scope_fund_line": "the funds' own holdings and liquidity are not analyzed (memo #3 §7)",
        "table": {"exam": (("as_of", "utc_second"), ("as_of_earlier", "utc_second"),
                           ("signed", "plain_date"), ("reserves_total", "usd"),
                           ("units_total", "tokens"), ("frozen_units", "tokens"),
                           ("line_tbills", "usd"), ("line_mmf", "usd"), ("line_cash", "usd"),
                           ("adj_timing", "usd")),
                  "blocked": ("FR-R06", ("frozen", "candidates")), "paused": "FR-R05",
                  "old_minting": None, "pools": "FR-R12", "haircut_den": "bills_and_funds"},
        "perimeter": ("RLUSD on Ethereum is minted only by the token's MINTER role (the issuer's "
                      "MultiSign and the Wormhole bridge); its backing is the asset lines of the "
                      "issuer's latest independent examination, all networks pooled (memo #3 §2)"),
    },
}


class ProfileError(Exception):
    """An archetype-#3 token with no profile: no instance has been ruled for it."""


def profile(token: str) -> dict:
    try:
        return PROFILE[token]
    except KeyError:
        raise ProfileError(f"{token}: no archetype-#3 profile (no ruled instances)") from None


def tag(token: str, read: str) -> str:
    """The sheet registry's tag id for one read every archetype-#3 sheet carries."""
    return profile(token)["tags"][read]


def lines(examination: dict) -> dict[str, int]:
    """The reserve asset lines (`line_*`): the tree's nodes (DET-14/19)."""
    return {k.removeprefix("line_"): int(v) for k, v in examination.items()
            if k.startswith("line_")}


def adjustments(examination: dict) -> dict[str, int]:
    """Printed accrual or timing lines (`adj_*`, A-80): in DET-91's sum, never a node."""
    return {k.removeprefix("adj_"): int(v) for k, v in examination.items()
            if k.startswith("adj_")}


def tokens(examination: dict, token: str) -> int:
    """The headline's denominator (memo #3 §2; RLUSD: D-4)."""
    return int(examination[profile(token)["tokens_key"]])
