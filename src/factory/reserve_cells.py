"""Step 12: archetype #3's three stress rows, 10 cells (memo #3 §6).

Row 1, redemption closed: X of mainnet free float (`totalSupply` less the bridge escrow)
exits in 7 days with issuer capacity at zero; metric = X x free float / exit depth at
s = 2%, X in {25%, 50%} x LP flight {0, 30, 60}% (memo #1 §6.1.4's single-sided
withdrawal of the paired asset). Headline X = 25%, flight 0.
Row 2, bank loss: the uninsured cash is lost in full;
ratio = (reserves - uninsured cash) / redeemable tokens.
Row 3, fund NAV loss: ratio = (reserves - h x fund line) / redeemable tokens,
h in {0.5%, 1%, 3%}, headline 1%; break-even h = surplus / fund line.
Rows 2 and 3 are on the examined figures at the as-of second; row 1 on reads at run_block.
"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal

from factory import reserve_profile as rp

XS = (Decimal("0.25"), Decimal("0.50"))
LP_FLIGHTS = (Decimal("0"), Decimal("0.30"), Decimal("0.60"))
HAIRCUTS = (("S3-h050", Decimal("0.005")), ("S3-h100", Decimal("0.01")),
            ("S3-h300", Decimal("0.03")))
WAD = Decimal(10) ** 18
ISSUER_LITERAL = ("the issuer redeems at par throughout; capacity unpublished, "
                  "unquantified")
BANK_LITERAL = "insured and uninsured deposits both recovered (resolution), ratio unchanged"
HEADLINES = {"row1": "S1-x25-f0", "row2": "S2-bank", "row3": "S3-h100"}


def row1_cell_id(x: Decimal, lp: Decimal) -> str:
    return f"S1-x{int(x * 100)}-f{int(lp * 100)}"


def balance_sheet(examination: dict, token: str = "USDtb") -> dict:
    """Rows 2 and 3 and the break-even, from the keyed examination alone; the keys each row
    reads are the token's profile (A-68 for USDtb, A-80 for RLUSD)."""
    st = rp.profile(token)["stress"]
    n = {k: Decimal(v) for k, v in examination.items()
         if k not in ("as_of", "as_of_earlier", "signed")}
    reserves, tokens = n["reserves_total"], Decimal(rp.tokens(examination, token))
    surplus = n[st["surplus"]] if st["surplus"] else reserves - tokens
    base = sum(n[k] for k in st["row3_base"])
    cells = []
    loss = sum(n[k] for k in st["row2_loss"])
    cells.append({"id": "S2-bank", "row": 2, "loss": str(loss),
                  "post_loss_backing": str(reserves - loss),
                  "post_loss_ratio": str((reserves - loss) / tokens),
                  "counterfactual_lines": [{"id": "cf.deposits_recovered",
                                            "value_counterfactual": str(reserves / tokens),
                                            "literal": BANK_LITERAL}]})
    for cid, h in HAIRCUTS:
        loss = h * base
        cells.append({"id": cid, "row": 3, "haircut": str(h), "loss": str(loss),
                      "post_loss_backing": str(reserves - loss),
                      "post_loss_ratio": str((reserves - loss) / tokens),
                      "counterfactual_lines": []})
    out = {"cells": cells, "ratio": str(reserves / tokens),
           "break_even_haircut": str(surplus / base)}
    if st["row2_break_even"]:               # gate 13, question 4: printed, no cell
        out["break_even_cash"] = str(surplus / sum(n[k] for k in st["row2_loss"]))
        out["surplus_computed"] = str(surplus)
    return out


def redemption_cells(free_float: Decimal, depth_of: Callable[[Decimal], Decimal]) -> list[dict]:
    """Row 1: `depth_of(lp)` is the exit depth at s = 2% after that LP flight, in tokens."""
    cells = []
    for x in XS:
        for lp in LP_FLIGHTS:
            depth = depth_of(lp)
            demand = x * free_float
            cells.append({
                "id": row1_cell_id(x, lp), "row": 1, "X": str(x), "lp_flight": str(lp),
                "exit_demand": str(demand), "exit_depth_2pct": str(depth),
                "depeg_pressure_ratio": str(demand / depth) if depth > 0 else None,
                "counterfactual_lines": [{"id": "cf.issuer_redeems_at_par",
                                          "value_counterfactual": None,
                                          "literal": ISSUER_LITERAL}]})
    return cells


def build(b, cfg, exit_depth, depth_of_base: Callable[[Decimal], int]) -> dict:
    """The reserve stress block. `depth_of_base(lp)` returns base units (DET-41's
    `exit_depth_cell` computation on K-subset(0.90))."""
    escrow = sum(br.amount for br in b.supply.bridges)
    free = Decimal(b.supply.total_supply - escrow) / WAD
    row1 = redemption_cells(free, lambda lp: Decimal(depth_of_base(lp)) / WAD)
    head = next(p for p in exit_depth.depth_curve if p.s == Decimal("0.02"))
    base = next(c for c in row1 if c["id"] == HEADLINES["row1"])
    if Decimal(base["exit_depth_2pct"]) != Decimal(head.total) / WAD:
        raise ValueError("row 1 at flight 0 differs from the depth curve's s = 2% point")
    k_rows = [{"k": r.k, "depth_at_2pct": str(Decimal(r.depth_at_2pct) / WAD),
               "ratio": (str(Decimal(base["exit_demand"]) / (Decimal(r.depth_at_2pct) / WAD))
                         if r.depth_at_2pct > 0 else None)}
              for r in exit_depth.sensitivity_rows]
    base["k_rows"] = k_rows
    token = b.header.token
    sheet = balance_sheet(cfg.sheet["examination"], token)
    ref = b.reserve.reads[rp.tag(token, "supply_fall")].value
    st = rp.profile(token)["stress"]
    extra = ({"break_even_cash": sheet["break_even_cash"],
              "surplus_computed": sheet["surplus_computed"]} if st["row2_break_even"] else {})
    return {
        "cells": [*row1, *sheet["cells"]],
        "headlines": dict(HEADLINES),
        "inputs": {"free_float": str(free), "bridge_escrow": str(Decimal(escrow) / WAD),
                   "total_supply": str(Decimal(b.supply.total_supply) / WAD),
                   "reserve_ratio": sheet["ratio"],
                   "break_even_haircut": sheet["break_even_haircut"], **extra,
                   "examination": dict(cfg.sheet["examination"]),
                   "reference_point": {"fall": str(ref["fall"]),
                                       "from_block": ref["from_block"],
                                       "to_block": ref["to_block"],
                                       "from_supply": ref["from_supply"],
                                       "to_supply": ref["to_supply"]}},
        "assumptions": {
            "stock_only": "memo #1 §7.1; per-row direction in the bias table",
            "observation": "attested value as of the examination's as-of second (memo #3 §7)",
            "par_numeraire": "paired assets counted at 1.00 for depth",
            "redemption_fraction": "X of mainnet free float in 7 days, X in {25%, 50%}, "
                                   "issuer capacity zero",
            "lp_grid": "LP flight 0% / 30% / 60%, assumed scenario modifier, not "
                       "data-derived",
            "bank_loss": st["bank_loss"],
            "fund_haircut": st["fund_haircut"],
            "freeze_reference": "the frozen set at its freeze block"},
    }
