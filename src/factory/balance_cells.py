"""Step 13: archetype #4's four stress rows, 19 cells (memo #4 §6; gate 12 question 14).

Every row reports post-loss ledger coverage on the tree's own perimeter (memo #4 §2):
(capped backing − loss) ÷ net supply; bad debt is the uncovered loss, as a figure and as a
share of net supply. The surplus buffer absorbs nothing (memo #4 §3).
Row 1, allocator loss: h ∈ {1%, 5%, 10%} of net allocator exposure, plus the largest
Star's net exposure lost in full. Headline S1-h05, the page's headline.
Row 2, boxed-asset depeg: p ∈ {0.97, 0.93, 0.88} × LP flight {0, 30, 60}%; loss =
(1 − p) × (pocket + inflow up to the module's ceiling headroom), the inflow entering both
sides of coverage; depeg-pressure ratio = module-backed supply ÷ pool exit depth at s = 2%
after the flight, the module out. Counterfactual: governance halts the module at t = 0.
Row 3, vault collateral crash: {−20, −35, −50, −70}% on each collateral ilk and on
lockstake, each ilk covered only by its own collateral, liquidation capacity zero, stUSDS
absorbing lockstake losses first. Counterfactual: clippers clear at the shocked price.
Row 4, exit run: X ∈ {25%, 50%} of free float (net supply less escrowed units) in 7 days,
capacity the pocket; ratio = max(0, X × FF − pocket) ÷ pool exit depth at s = 2%; post-run
coverage with the redeemed units out of both sides. Counterfactual: the module halted.
All amounts are USD in wad (1e18), carried as decimal strings.
"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal

from factory.balance_tree import RAY, _star

HS = (("S1-h01", Decimal("0.01")), ("S1-h05", Decimal("0.05")), ("S1-h10", Decimal("0.10")))
PRICES = (Decimal("0.97"), Decimal("0.93"), Decimal("0.88"))
LP_FLIGHTS = (Decimal("0"), Decimal("0.30"), Decimal("0.60"))
SHOCKS = (Decimal("0.20"), Decimal("0.35"), Decimal("0.50"), Decimal("0.70"))
XS = (Decimal("0.25"), Decimal("0.50"))
HEADLINES = {"row1": "S1-h05", "row2": "S2-p93-f0", "row3": "S3-d50", "row4": "S4-x25"}
CELL_COUNT = 19                                         # A-73: DET-44's archetype-#4 instance
HALT_LITERAL = "governance halts the module at t = 0: no inflow"
CLIP_LITERAL = "clippers live and clear at the shocked price: bad debt 0 above 100% ilk coverage"
RUN_HALT_LITERAL = "governance halts the module: capacity 0"


def _cov(backing: Decimal, net: Decimal) -> str:
    return str(backing / net) if net > 0 else None


def row1(nodes: list[dict], backing: Decimal, net: Decimal) -> tuple[list[dict], dict]:
    by_star: dict[str, Decimal] = {}
    for n in nodes:
        if n["kind"] in ("lookthrough", "allocator_remainder"):
            s = _star(n["parent"])
            by_star[s] = by_star.get(s, Decimal(0)) + Decimal(n["value"])
    exposure = sum(by_star.values())
    cells = []
    for cid, h in HS:
        loss = h * exposure
        cells.append({"id": cid, "row": 1, "h": str(h), "loss": str(loss), "bad_debt": str(loss),
                      "bad_debt_share_of_net_supply": str(loss / net),
                      "post_loss_coverage": _cov(backing - loss, net), "counterfactual_lines": []})
    top = max(sorted(by_star), key=lambda s: by_star[s])
    loss = by_star[top]
    cells.append({"id": "S1-max", "row": 1, "star": top, "loss": str(loss), "bad_debt": str(loss),
                  "bad_debt_share_of_net_supply": str(loss / net),
                  "post_loss_coverage": _cov(backing - loss, net), "counterfactual_lines": []})
    return cells, {"net_allocator_exposure": str(exposure),
                   "by_star": {k: str(v) for k, v in sorted(by_star.items())}}


def row2(pocket: Decimal, headroom: Decimal, backing: Decimal, net: Decimal,
         pool_depth: Callable[[Decimal], Decimal]) -> list[dict]:
    cells = []
    for p in PRICES:
        for f in LP_FLIGHTS:
            loss = (1 - p) * (pocket + headroom)
            forced = pocket + headroom
            depth = pool_depth(f)
            halted = (1 - p) * pocket
            cells.append({
                "id": f"S2-p{int(p * 100)}-f{int(f * 100)}", "row": 2, "price": str(p),
                "lp_flight": str(f), "inflow": str(headroom), "loss": str(loss),
                "bad_debt": str(loss), "bad_debt_share_of_net_supply": str(loss / (net + headroom)),
                "post_loss_coverage": _cov(backing + headroom - loss, net + headroom),
                "forced_sell": str(forced), "exit_depth_2pct_without_module": str(depth),
                "depeg_pressure_ratio": str(forced / depth) if depth > 0 else None,
                "counterfactual_lines": [{
                    "id": "cf.module_halted", "literal": HALT_LITERAL,
                    "post_loss_coverage": _cov(backing - halted, net),
                    "depeg_pressure_ratio": str(pocket / depth) if depth > 0 else None}]})
    return cells


def row3(collateral: list[dict], lockstake: dict, stusds: Decimal, backing: Decimal,
         net: Decimal) -> list[dict]:
    cells = []
    for d in SHOCKS:
        per, bad = {}, Decimal(0)
        for c in collateral:
            b = max(Decimal(0), c["debt"] - c["collateral"] * (1 - d))
            per[c["ilk"]] = str(b)
            bad += b
        raw = max(Decimal(0), lockstake["debt"] - lockstake["collateral"] * (1 - d))
        absorbed = min(raw, stusds)
        per[lockstake["ilk"]] = str(raw - absorbed)
        bad += raw - absorbed
        cells.append({"id": f"S3-d{int(d * 100)}", "row": 3, "shock": str(-d),
                      "bad_debt_by_ilk": per, "stusds_absorbed": str(absorbed),
                      "loss": str(bad), "bad_debt": str(bad),
                      "bad_debt_share_of_net_supply": str(bad / net),
                      "post_loss_coverage": _cov(backing - bad, net),
                      "counterfactual_lines": [{"id": "cf.clippers_clear", "literal": CLIP_LITERAL,
                                                "bad_debt": str(bad)}]})
    return cells


def row4(free_float: Decimal, pocket: Decimal, backing: Decimal, net: Decimal,
         depth: Decimal) -> list[dict]:
    cells = []
    for x in XS:
        demand = x * free_float
        redeemed = min(demand, pocket)
        cells.append({
            "id": f"S4-x{int(x * 100)}", "row": 4, "X": str(x), "exit_demand": str(demand),
            "module_capacity": str(pocket), "redeemed_at_module": str(redeemed),
            "exit_depth_2pct_without_module": str(depth),
            "depeg_pressure_ratio": (str(max(Decimal(0), demand - pocket) / depth)
                                     if depth > 0 else None),
            "post_loss_coverage": _cov(backing - redeemed, net - redeemed),
            "loss": "0", "bad_debt": "0", "bad_debt_share_of_net_supply": "0",
            "counterfactual_lines": [{"id": "cf.module_halted", "literal": RUN_HALT_LITERAL,
                                      "depeg_pressure_ratio": (str(demand / depth)
                                                               if depth > 0 else None)}]})
    return cells


def build(b, t, pool_depth_wad: Callable[[Decimal], int]) -> dict:
    """The archetype-#4 stress block from the bundle, its tree and `pool_depth_wad(lp)`,
    the frozen pools' exit depth at s = 2% after the flight, in wad (the module out)."""
    bs = t.balance_sheet
    r = {k: v.value for k, v in b.balance_sheet.reads.items()}
    by = {i.ilk: i for i in b.balance_sheet.ilks}
    backing = Decimal(t.root.backing_value)
    net = Decimal(bs["net_supply"]["net"])
    p = r["FR-U07"]
    pocket = Decimal(p["pocket_gem"] * 10 ** (18 - p["gem_decimals"]))
    st = r["FR-U03"][p["ilk"]]
    headroom = Decimal(max(0, st["line"] - by[p["ilk"]].debt) // RAY)
    collateral = [{"ilk": ilk, "debt": Decimal(c["debt_rad"] // RAY),
                   "collateral": Decimal(c["held"] * 10 ** (18 - c["decimals"])
                                         * c["price_ray"] // RAY)}
                  for ilk, c in sorted(r["FR-U23"].items())]
    ls = r["FR-U12"]
    lst = r["FR-U03"][ls["ilk"]]
    lockstake = {"ilk": ls["ilk"], "debt": Decimal(by[ls["ilk"]].debt // RAY),
                 "collateral": Decimal(ls["ink"] * (lst["spot"] * lst["mat"] // RAY) // RAY)}
    stusds = Decimal(r["FR-U10"]["total_assets"])
    escrow = Decimal(sum(x.amount for x in b.supply.bridges))
    free = net - escrow

    def depth(f):
        return Decimal(pool_depth_wad(f))

    c1, r1 = row1(bs["nodes"], backing, net)
    cells = [*c1, *row2(pocket, headroom, backing, net, depth),
             *row3(collateral, lockstake, stusds, backing, net),
             *row4(free, pocket, backing, net, depth(Decimal(0)))]
    if len(cells) != CELL_COUNT:
        raise ValueError(f"{len(cells)} cells, memo #4 §6 rules {CELL_COUNT}")
    return {
        "cells": cells, "headlines": dict(HEADLINES),
        "inputs": {"backing": str(backing), "net_supply": str(net),
                   "baseline_coverage": bs["ledger_coverage"], "pocket": str(pocket),
                   "module_headroom": str(headroom), "stusds_total_assets": str(stusds),
                   "escrowed": str(escrow), "free_float": str(free), **r1,
                   "lockstake": {k: str(v) for k, v in lockstake.items()},
                   "collateral": [{k: str(v) for k, v in c.items()} for c in collateral]},
        "assumptions": {
            "perimeter": "post-loss ledger coverage on the tree's perimeter (memo #4 §2)",
            "buffer": "the surplus buffer absorbs nothing (memo #4 §3)",
            "stock_only": "memo #1 §7.1; per-row direction in the bias table",
            "lp_grid": "LP flight 0% / 30% / 60%, assumed scenario modifier, not data-derived",
            "liquidation": "capacity zero on every vault ilk; stUSDS absorbs lockstake first",
            "exit_run": "X of free float in 7 days, capacity the module's pocket"},
    }
