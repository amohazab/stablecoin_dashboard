"""Step 11: BOLD's 47 cells. LUSD's mechanism three times, one per branch (BOLD sheet; A-59).

Each branch absorbs liquidations with its own Stability Pool first and redistributes the
rest within the branch; nothing crosses branches. The liquidation split follows the
DEPLOYED rule (`TroveManager._getOffsetAndRedistributionVals`, P-11.08 source over docs):
a trove is offset as far as the pool can cover it and the remainder is redistributed;
seized collateral is capped at debt x (1 + penalty) and the rest leaves backing as
surplus (owed to the former borrower); collateral gas compensation (0.5%, at most 2 units)
comes out of the offset part; the pool keeps 1 BOLD. One shock grid, uniform across
branches, the LST discount on wstETH and rETH (P-11.06 ruling 6). No sale happens on the
absorption path, so the collateral-sell-side bound is exempt (DET-52).

NAMED IMPLEMENTER DEFAULTS:
  * liquidation order is ascending ICR, as LUSD's cells;
  * a branch cannot close its last trove (the deployed rule requires more than one), so if
    every trove of a branch is below MCR the highest-ICR one stays, takes the
    redistribution, and its own shortfall below 100% counts in bad debt;
  * every price is the bundle's own `fetchPrice()` simulation at `run_block`, shocked.
"""

from __future__ import annotations

import json
from decimal import Decimal

from factory.lusd_cells import Trove, redistribute

ONE_E18 = 10 ** 18
SHOCKS = (Decimal("-0.20"), Decimal("-0.35"), Decimal("-0.50"), Decimal("-0.70"))
LSTS = (Decimal("0"), Decimal("0.05"), Decimal("0.10"))
LPS = (Decimal("0"), Decimal("0.30"), Decimal("0.60"))
TARGETS = (Decimal("0.97"), Decimal("0.93"), Decimal("0.88"))
GAS_COMP_DIVISOR = 200                       # Constants.COLL_GAS_COMPENSATION_DIVISOR
GAS_COMP_CAP = 2 * ONE_E18                   # Constants.COLL_GAS_COMPENSATION_CAP
MIN_BOLD_IN_SP = ONE_E18                     # Constants.MIN_BOLD_IN_SP
REDEMPTION_FEE_CEILING = Decimal("0.02")     # H4: the fee rate may not pass 2%

# DET-38 for BOLD (the sheet's `m4_fields[]`, in order)
M4_KEYS = ("sp_effective_cell", "redistributed_debt",
           "redistributed_positions_below_100", "tcr_post", "safety_mode_flag",
           "shutdown_flag", "redemption_capacity", "exit_depth_cell", "lp_flight_share",
           "branch_detail")

ABSORPTION_LITERAL = (
    "absorption is each branch's own Stability Pool, not a sale: a trove below the branch "
    "MCR is offset against that pool as far as it covers the debt (debt burned, collateral "
    "up to debt plus the pool penalty paid to depositors) and the remainder is "
    "REDISTRIBUTED pro rata by collateral onto the branch's other troves; no capacity "
    "crosses branches. BOLD is therefore exempt from the sell-side bound (DET-52), and the "
    "LP axis haircuts every branch's pool deposits (DET-51 per branch)."
)
BAD_DEBT_LITERAL = (
    "bad_debt = the redistributed parts' own shortfall below 100% CR, summed over "
    "branches (DET-51's identity), plus the shortfall of a branch's last trove where "
    "every trove of the branch is below MCR (it cannot be closed)"
)
ORACLE_LITERAL = (
    "instant observation: each branch's price at run_block is its PriceFeed "
    "fetchPrice() simulation, shocked; an oracle failure shuts the branch down on chain "
    "and is out of scope here (memo §7.3)"
)
INSULATION_LITERAL = "structurally insulated; exposed through exit venues only"
NA = "not applicable - {member}"


class BoldError(Exception):
    """A model identity the cells cannot proceed without."""


def _ratio(n, d) -> Decimal:
    return Decimal(n) / Decimal(d) if d else Decimal(0)


def icr(t: Trove, price: int) -> Decimal:
    """Collateral value over debt. A zombie trove redeemed to zero debt has no ratio to
    breach: it is never liquidatable, keeps its collateral and shares redistribution."""
    if t.debt == 0:
        return Decimal("Infinity")
    return _ratio(t.coll * price, t.debt * ONE_E18)


def cell_id(member: str, **kw) -> str:
    if member == "M1":
        return (f"M1-s{int(abs(kw['shock']) * 100)}-d{int(kw['d'] * 100)}"
                f"-lp{int(kw['lp'] * 100)}")
    if member == "M2":
        return f"M2-t{kw['target']}-lp{int(kw['lp'] * 100)}"
    return "M2-compound" if member == "M2_COMPOUND" else "JOINT"


def liquidate_branch(troves: list[Trove], price: int, mcr: int, sp_deposits: int,
                     penalty_sp: int, penalty_redistribution: int) -> dict:
    """One branch, one cell: the deployed split, trove by trove."""
    bound = Decimal(mcr) / ONE_E18
    rows = sorted(troves, key=lambda t: icr(t, price))
    eligible = [t for t in rows if icr(t, price) < bound]
    survivors = [t for t in rows if icr(t, price) >= bound]
    stuck = None
    if not survivors and eligible:           # the last trove cannot be closed
        stuck = eligible.pop()
        survivors = [stuck]
    left = sp_deposits - min(MIN_BOLD_IN_SP, sp_deposits)
    r_debt = r_coll = bad = offset_debt = surplus_out = gas_out = 0
    redistributed = 0
    for t in eligible:
        d_off = min(t.debt, left)
        c_sp_part = surplus = 0
        if d_off > 0:
            c_sp_part = t.coll * d_off // t.debt
            gas = min(c_sp_part // GAS_COMP_DIVISOR, GAS_COMP_CAP)
            c_off = c_sp_part - gas
            gas_out += gas
            cap = d_off * (ONE_E18 + penalty_sp) // price
            surplus = max(c_off - cap, 0)
        d_red = t.debt - d_off
        if d_red > 0:
            c_red_part = t.coll - c_sp_part
            to_red = 0
            if c_red_part > 0:
                avail = c_red_part + surplus
                cap = d_red * (ONE_E18 + penalty_redistribution) // price
                to_red = min(avail, cap)
                surplus = avail - to_red
            r_debt += d_red
            r_coll += to_red
            redistributed += 1
            if icr(t, price) < 1:
                bad += max(d_red * ONE_E18 - to_red * price, 0) // ONE_E18
        surplus_out += surplus
        offset_debt += d_off
        left -= d_off
    if stuck is not None and icr(stuck, price) < 1:
        bad += max(stuck.debt * ONE_E18 - stuck.coll * price, 0) // ONE_E18
    after = survivors
    if r_debt or r_coll:
        after, _, _ = redistribute([Trove("redistributed", r_debt, r_coll)], survivors)
    pre_debt = sum(t.debt for t in rows)
    post_debt = sum(t.debt for t in after)
    if post_debt != sum(t.debt for t in survivors) + r_debt or \
            post_debt != pre_debt - offset_debt:
        raise BoldError("liquidation did not conserve debt exactly")
    post_coll = sum(t.coll for t in after)
    return {
        "eligible": len(eligible), "redistributed_count": redistributed,
        "offset_debt": offset_debt, "redistributed_debt": r_debt,
        "bad_debt": bad, "post_debt": post_debt, "post_coll": post_coll,
        "pre_under": sum(t.debt for t in rows if icr(t, price) < 1),
        "post_under": sum(t.debt for t in after if icr(t, price) < 1),
        "pre_debt": pre_debt, "surplus_coll": surplus_out, "gas_comp_coll": gas_out,
        "price": price,
        "tcr_post": _ratio(post_coll * price, post_debt * ONE_E18) if post_debt else None,
    }


def redemption_capacity(redemption_rate: int, total_supply: int,
                        branches: list[dict]) -> dict:
    """H4 on the CollateralRegistry schedule (BETA = 1): BOLD redeemable before the rate
    (floor + decayed base rate + redeemed/supply) passes 2%, capped by the redeemable
    branches' unbacked debt (their debt when all unbacked is zero). A branch is
    redeemable while its TCR is at least its SCR and it has not shut down."""
    live = [x for x in branches if x["redeemable"]]
    if not live:
        return {"value": 0, "reason": "no redeemable branch"}
    rate = Decimal(redemption_rate) / ONE_E18
    headroom = REDEMPTION_FEE_CEILING - rate
    schedule = int(headroom * Decimal(total_supply)) if headroom > 0 else 0
    unbacked = sum(max(x["debt"] - x["sp"], 0) for x in live)
    cap = unbacked if unbacked else sum(x["debt"] for x in live)
    binding = "fee schedule" if schedule <= cap else "unbacked debt of redeemable branches"
    return {"value": min(schedule, cap),
            "reason": f"redeemable before the redemption rate passes "
                      f"{REDEMPTION_FEE_CEILING} from {rate:.18f}; binding: {binding}; "
                      f"{len(live)} redeemable branch(es)"}


def build(b, cfg, rpc, raw_bytes, mech, states, numeraire, venues, reads, _cr,
          depth_after_flight, shocked_depth, k90) -> tuple[list, list, dict, dict]:
    """The 47 cells. Every mechanism parameter is the bundle's own branch row at
    run_block (R-B4.5's reuse rule); this builder makes no read of its own."""
    from factory.schema import Cell, MetricOne, MetricReading, MetricThree, MetricTwo
    from factory.stress import S_POINTS, m3_ratio

    rows = json.loads(raw_bytes.decode("utf-8"))
    branches = b.branched.branches
    troves = {br.symbol: [Trove(owner=r["id"], debt=r["debt"], coll=r["coll"])
                          for r in rows if r["branch"] == br.symbol] for br in branches}
    node = {n.address: n for n in b.nodes}
    supply_ruled = b.supply.supply_ruled
    net_debt = sum(m.net_debt_sum for m in b.markets)

    def factor(br, shock: Decimal, d: Decimal) -> Decimal:
        disc = d if node[br.collateral_address].lst_discount_applies else Decimal(0)
        return (Decimal(1) + shock) * (Decimal(1) - disc)

    def state(shock: Decimal, d: Decimal, lp: Decimal) -> dict:
        out, redeem_rows, sp_eff_total = {}, [], 0
        for br in branches:
            price = int(Decimal(br.price) * factor(br, shock, d))
            sp_eff = int(Decimal(br.sp_deposits) * (Decimal(1) - lp))
            res = liquidate_branch(troves[br.symbol], price, br.mcr, sp_eff,
                                   br.penalty_sp, br.penalty_redistribution)
            sp_after = sp_eff - res["offset_debt"]
            tcr = res["tcr_post"]
            below = lambda bound, t=tcr: t is not None and t < Decimal(bound) / ONE_E18  # noqa: E731,E501
            res.update(sp_effective=sp_eff, safety=below(br.ccr), shutdown=below(br.scr))
            redeem_rows.append({"redeemable": br.shutdown_time == 0 and not res["shutdown"],
                                "debt": res["post_debt"], "sp": max(sp_after, 0)})
            sp_eff_total += sp_eff
            out[br.symbol] = res
        pre_value = sum(Decimal(node[br.collateral_address].value) * factor(br, shock, d)
                        for br in branches)
        post_value = sum(r["post_coll"] * r["price"] for r in out.values())
        post_debt = sum(r["post_debt"] for r in out.values())
        return {
            "branches": out, "redeem_rows": redeem_rows, "sp_effective": sp_eff_total,
            "pre_ratio": pre_value / Decimal(net_debt),
            "post_ratio": _ratio(post_value, post_debt * ONE_E18),
            "pre_share": _ratio(sum(r["pre_under"] for r in out.values()),
                                sum(r["pre_debt"] for r in out.values())),
            "post_share": _ratio(sum(r["post_under"] for r in out.values()), post_debt),
            "redistributed_debt": sum(r["redistributed_debt"] for r in out.values()),
            "bad_debt": sum(r["bad_debt"] for r in out.values()),
            "safety": any(r["safety"] for r in out.values()),
            "shutdown": any(r["shutdown"] for r in out.values()),
        }

    def detail(st: dict) -> dict:
        return {s: {"sp_effective": r["sp_effective"], "offset_debt": r["offset_debt"],
                    "redistributed_debt": r["redistributed_debt"],
                    "redistributed_positions_below_100": r["bad_debt"],
                    "tcr_post": (str(r["tcr_post"]) if r["tcr_post"] is not None
                                 else "no debt left"),
                    "safety_mode_flag": r["safety"], "shutdown_flag": r["shutdown"],
                    "troves_liquidated": r["eligible"]}
                for s, r in st["branches"].items()}

    def m4(st: dict, member: str, depth: int, lp: Decimal) -> dict:
        h4 = ({"value": 0, "reason": "crash path excluded"} if member == "M1" else
              redemption_capacity(b.branched.redemption_rate, b.supply.total_supply,
                                  st["redeem_rows"]))
        got = {"sp_effective_cell": st["sp_effective"],
               "redistributed_debt": st["redistributed_debt"],
               "redistributed_positions_below_100": st["bad_debt"],
               "tcr_post": str(st["post_ratio"]), "safety_mode_flag": st["safety"],
               "shutdown_flag": st["shutdown"], "redemption_capacity": h4,
               "exit_depth_cell": depth, "lp_flight_share": str(lp),
               "branch_detail": detail(st)}
        return {k: got.get(k, {"value": 0, "reason": NA.format(member=member)})
                for k in M4_KEYS}

    def one(cid, member, st, *, shock, d, lp, target, depth, bad, forced, lineage):
        return Cell(
            id=cid, member=member, shock=shock, lst=d, lp=lp, target=target,
            m1=MetricOne(
                pre=MetricReading(ratio=st["pre_ratio"], share_below_100=st["pre_share"]),
                post=MetricReading(ratio=st["post_ratio"],
                                   share_below_100=st["post_share"]),
                gap=st["post_ratio"] - st["pre_ratio"]),
            m2=MetricTwo(bad_debt=bad, pct_supply=_ratio(bad, supply_ruled)),
            m3=MetricThree(ratio=(m3_ratio(forced, depth) if forced else Decimal(0)),
                           forced_sell_volume=forced, exit_depth=depth),
            m4=m4(st, member, depth, lp), counterfactual_lines=[], lineage=lineage)

    crash_lineage = ["liquidation_model", "depth_model", "price_read", "collateral_read",
                     "debt_read"]
    cells, notes = [], {"eligible": {}}
    for shock in SHOCKS:
        for d in LSTS:
            for lp in LPS:
                st = state(shock, d, lp)
                depth = depth_after_flight(states, numeraire, k90, lp, Decimal("0.02"))
                cid = cell_id("M1", shock=shock, d=d, lp=lp)
                cells.append(one(cid, "M1", st, shock=shock, d=d, lp=lp, target=None,
                                 depth=depth, bad=st["bad_debt"], forced=st["bad_debt"],
                                 lineage=crash_lineage))
                notes["eligible"][cid] = {s: r["eligible"]
                                          for s, r in st["branches"].items()}
    curves = {str(t): {str(s): shocked_depth(states, numeraire, k90, t, Decimal(0), s)
                       for s in S_POINTS} for t in TARGETS}

    def insulated(cid, member, target, lp):
        st = state(Decimal(0), Decimal(0), lp)
        depth = shocked_depth(states, numeraire, k90, target, lp, Decimal("0.02"))
        # DET-43: a paired-stable depeg moves no BOLD backing - zero by construction
        return one(cid, member, st, shock=None, d=None, lp=lp, target=target, depth=depth,
                   bad=0, forced=0, lineage=["depth_model", "supply_attribution"])

    for target in TARGETS:
        for lp in LPS:
            cells.append(insulated(cell_id("M2", target=target, lp=lp), "M2", target, lp))
    cells.append(insulated("M2-compound", "M2_COMPOUND", Decimal("0.93"), Decimal(0)))
    shock, target = Decimal("-0.50"), Decimal("0.93")
    st = state(shock, Decimal(0), Decimal(0))
    cells.append(one("JOINT", "JOINT", st, shock=shock, d=Decimal(0), lp=Decimal(0),
                     target=target, depth=curves[str(target)]["0.02"], bad=st["bad_debt"],
                     forced=st["bad_debt"], lineage=crash_lineage + ["supply_attribution"]))

    engagement = _thresholds(branches, troves)
    notes["curves"] = curves
    notes["engagement"] = engagement
    notes["base"] = {br.symbol: {"tcr": str(br.tcr), "price": br.price,
                                 "troves": len(troves[br.symbol])} for br in branches}
    refs = [{"node": n.address, "symbol": n.symbol,
             "literal": "reference point unavailable"}
            for n in b.nodes if n.node_class == "volatile"]
    return cells, refs, notes, {
        "absorption": ABSORPTION_LITERAL, "bad_debt_definition": BAD_DEBT_LITERAL,
        "oracle_assumption": ORACLE_LITERAL, "engagement_thresholds": engagement,
        "structural_insulation": INSULATION_LITERAL, "m2_curves": curves,
    }


def _thresholds(branches, troves: dict) -> str:
    """The measured distance to each branch's first liquidation, safety restrictions and
    shutdown, as a collateral-price shock from run_block."""
    out = []
    for br in branches:
        price, tcr = br.price, br.tcr
        lo = min(icr(t, price) for t in troves[br.symbol] if t.debt)

        def at(now, bound):
            move = (Decimal(1) - (Decimal(bound) / ONE_E18) / now) * 100
            return "already below" if move <= 0 else f"-{move:.2f}%"
        out.append(f"{br.symbol}: first liquidation {at(lo, br.mcr)} (min ICR {lo:.4f}), "
                   f"safety restrictions {at(tcr, br.ccr)} (TCR {tcr:.4f}), shutdown "
                   f"{at(tcr, br.scr)}")
    return "collateral-price shocks that first engage each branch - " + "; ".join(out)
