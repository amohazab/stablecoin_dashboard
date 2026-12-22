# Archetype Memo #4 — Protocol Balance-Sheet Stablecoins (signed 2026-11-29 (gate 12))

**Status:** signed 2026-11-29 (gate 12, answered by Amin: all as recommended except question 5, wording only; P-13.02).
**Applies to:** USDS and DAI (Sky), one report. **Conventions:** memo #1's markers plus `[AGENT-SUPPLIED …]`
(A-58). Every generic rule is memo #1's, #2's or #3's, cited and never restated (Q39). Section numbers follow
memo #1; §10 and §15 carry no archetype-#4 content. Bracketed Gn marks the gate 12 question that fixed a clause.

## §1. Definition and scope [G1]
A protocol balance-sheet stablecoin is one whose supply is the debt of **one on-chain ledger** whose sleeves are
enumerable from a registry, and where **most of that debt sits in sleeves with no working on-chain liquidation
path**: credit lines to sub-protocols that deploy the minted supply (allocators), swap modules holding a boxed
third-party asset, and loans to off-chain borrowers; collateral vaults with on-chain liquidation are a minority
sleeve. The holder has no legal claim. **Fit test (intake):** (i) every sleeve's debt is read from the ledger and the
sleeve set closes the ledger's total; (ii) more than half of the debt has no working on-chain liquidation path at
intake; (iii) every sleeve's backing is labelled under memo #1 §4.2's four states, or is an unlisted node (memo #1
§8.2). **Boundaries:** against #1, the majority sleeve fails memo #1 §1's fit test, so memo #1 §1's hybrid rule
routes the token by that sleeve's weight; against #2, no hedge book and no issuer custody; against #3, no issuer
reserve and no accountant's examination. Two tokens on one ledger with a fixed 1:1, fee-free converter are one
report, each with its own supply line and token-level facts [G2].

## §2. Backing, supply and netting [G3–G5]
**Sleeves** (one per ledger class, read per run from the registry): collateral vaults, lockstake vaults, swap
module(s), allocator vaults, RWA vaults. The ledger identity `vat.debt = Σ ilk debt + vice` closes at every run; a
residual above 1 token is Level 3 (the discovery-completeness class, memo #1 §5.5's form) [G3].
**`supply_ruled`** (gross) = all internal DAI outside the Vow, `vat.debt − vat.dai(vow)`, at `run_block`, printed as
four lines: `DAI.totalSupply()`, `USDS.totalSupply()`, the savings module's `Pot.Pie × chi`, and internal DAI at other
addresses. Units on other chains are inside `totalSupply()` (lock-and-mint escrows) and printed per escrow (memo #1
§5.2) [G4].
**Own-held units**: the swap module's pre-minted units and each allocator's own token, savings-wrapper and
staking-wrapper units (at `convertToAssets`) at its vault, buffer, ALM proxies and SubProxy (the registry's admin for
its ilk), each found by read. They are never backing (memo #1 §2). `supply_ruled` stays gross for the supply line
and §8 (b) (P-5.01 R1; P-11.21) [G5].
**Net supply** = `supply_ruled` − own-held units, each allocator's only up to that allocator's debt (the amount that
also leaves backing). Gross supply, each own-held line, the units held above an allocator's debt (which stay in net
supply) and net supply are printed together [G5].
**Coverage perimeter** [G5]. Both sides of every coverage ratio use the same perimeter. A sleeve's backing counts
only up to that sleeve's debt net of its own-held units: collateral above an ilk's debt belongs to that ilk's
borrowers and covers no loss in another sleeve. An allocator's own holdings net against its debt down to zero;
holdings above its debt stay in net supply and are printed as a line. Allocator and RWA nodes count at debt value
(§7). **Ledger coverage** = capped backing ÷ net supply; it carries that name wherever it is printed. The page
prints baseline ledger coverage before any stress row and each row's post-loss ledger coverage on the same basis
(§6). Beside the baseline it prints one sentence: "allocator and RWA positions are counted at the debt they owe, not
at the value of what they hold; vault collateral counts only up to its own debt." It also prints one reconciliation
sentence: "the gap between net supply and capped backing (X) is the negative surplus buffer", where X is that gap; a
difference between X and the buffer is printed only when it is not zero (a printed line, not a trigger) [G5].
Backing percentages in the tree are over backing value (memo #1 §4.6(i)); "% of supply" lines use net supply.

## §3. The surplus buffer [G6]
`vat.dai(vow) − vat.sin(vow)` is **never credited when positive** (memo #2 §3 class rule). When negative it is
printed as what it is, holder claims above ledger debt (`supply_ruled` − Σ ilk debt), and baseline ledger coverage shows it
(§2). It is printed with its payout floor (`kicker.khump`), the deployed backstop's state and one caveat line: "fees
and savings accrued since each last on-chain update are not in the ledger figures". It absorbs nothing in any
stress row. Savings and
staking wrappers (sUSDS, sDAI, stUSDS) are supply-class lines (memo #2 §2 Q7); stUSDS's first-loss role for the
lockstake sleeve is a mechanism line (§6 row 3), not backing.

## §4. Look-through [G7–G10]
Memo #1 §4.1–4.3 and §4.6 apply. Nodes:
| Sleeve | Node(s), keyed by address | Label | Recurses into / reason | Staleness |
|---|---|---|---|---|
| Collateral vaults | each collateral token (memo #1 §4.5 rows: ETH `terminal`, wstETH `terminal_other_layer`, WBTC `recurses`) | per row | per row | per row |
| Lockstake | SKY | `terminal` (memo #1 §4.5 governance-token row) | — | — |
| Swap module | the boxed asset (USDC) at its pocket balance | `recurses` (memo #1 §4.5 USDC row) | Circle | monthly |
| Allocator vaults | one node per allocator vault, net of own-held units (§2); one layer down where its proxy's holdings are readable on mainnet; readable children above the node's value are scaled pro rata to it, the unread remainder is zero and the excess is printed as one line [G8] | the held asset's own row (memo #1 §4.5 / memo #2 §4.5), through memo #1 §4.3 | per row | per row |
| … own token lent into a lending market (e.g. SparkLend spUSDS, spDAI) [G9] | the market receipt | `recurses_truncated` | "lent to <market>'s borrowers; their collateral not analyzed" | — |
| … the unread remainder of each allocator [G8] | the allocator | `recurses_truncated` | "allocator assets off Ethereum mainnet or at addresses this pipeline does not read; not analyzed" | — |
| RWA vaults | one node per vault | `recurses_truncated` (memo #1 §4.5 tokenized-fund form) | "off-chain loan; the borrower's assets not analyzed" | — |
| Unlisted | — | quarantine (memo #1 §8.2) | — | — |
Analyzed tokens met one layer down (sUSDe → USDe, GHO …) link to their last published tree (memo #1 §4.1) [G10].

## §5. Exit liquidity [G11–G13]
Memo #1 §5 applies whole. Deltas: (1) **one exit set for both tokens** (the converter is 1:1 and fee-free; R§B1);
(2) the swap module is a **deterministic exit venue** (memo #1 §5.10), included while both its fees are < 2%; (3)
pools paired with the token's own savings or staking wrapper are excluded as `self_referential_wrapper` (memo #2 §5
delta 1's class); (4) Member 2's target is the paired stable with the largest share of exit depth at freeze (memo #1
§6.2.5), the swap module's boxed asset counted.

## §6. Stress family: protocol balance sheet [G14]
Memo #1 §6.3's design rule applies (counterfactual lines, never cells). Not comparable with archetypes #1–#3 (brief
§11.7). The surplus buffer absorbs nothing (§3). Baseline ledger coverage is printed first; each row's post-loss
ledger coverage = (capped backing − loss) ÷ net supply (§2); bad debt is printed as a figure and as % of net supply.
| Row | Scenario → mechanism | Cells | Headline cell | Counterfactual line |
|---|---|---|---|---|
| 1 Allocator loss | Most of the debt is credit to allocators that deploy it; a credit loss there passes to the ledger. (a) h of every allocator's net exposure lost; (b) the largest allocator's net exposure lost in full (memo #2 row 2 (a)'s concentration form) | h ∈ {1%, 5%, 10%} + (b) = 4 | (a) h = 5%, post-loss ledger coverage | — |
| 2 Boxed-asset depeg | The swap module holds a third-party stable 1:1; its depeg is the module's loss and its exit closes. Memo #1 §6.2.5 grid on the boxed stable (0.97 / 0.93 / 0.88) × LP flight 0 / 30 / 60; loss = (1 − p) × (pocket + inflow up to the module's current ceiling headroom), the inflow entering both sides of ledger coverage; forced-sell = the module-backed supply (memo #1 §6.2.7 Member 2); exit depth recomputed without the module | 9 | 0.93, flight 0: depeg-pressure ratio | governance halts the module at t = 0: no inflow |
| 3 Vault collateral crash | The minority sleeve with liquidation; memo #1 §6.2.1 grid −20/−35/−50/−70% on its volatile nodes and SKY, ilk-level, each ilk's loss covered only by its own collateral, liquidation capacity zero where the clipper is stopped and taken as zero elsewhere (stock-only, no sell-side parameter); stUSDS absorbs lockstake losses first | 4 | −50%: bad debt and % of net supply | clippers live and clear at the shocked price: bad debt 0 above 100% ilk coverage |
| 4 Exit run | The swap module is the one holder exit at par; a run tests it with the pools. X of free float (net supply − escrowed) in 7 days; capacity = the module's pocket; ratio = max(0, X × FF − pocket) ÷ exit depth at s = 2%; post-run ledger coverage with the redeemed units out of both sides | X ∈ {25%, 50%} = 2 | X = 25% | governance halts the module: capacity 0 |
Cells: 4 + 9 + 4 + 2 = **19**. The page's headline is row 1's headline cell [G14].
Reference points (context only, memo #1 §6.2.1): row 2 USDC's March 2023 low (the grid's end); row 3 each node's worst
7-day fall; row 4 the largest 7-day fall of DAI + USDS supply in 365 days (memo #3 §6's form).
**Bias table.**
| Mechanism | Row | Direction | Reason |
|---|---|---|---|
| Allocator loss on net exposure only | 1 | understates | an allocator's own holdings are netted, not shocked |
| Unborrowed spUSDS and spDAI counted as lent | baseline, 1 | understates | the idle part of the receipt is the token's own units sitting in the market, not a claim on its borrowers; at receipt value it adds backing |
| No allocator capital ahead of the ledger | 1 | overstates | Stars may hold first-loss capital this pipeline does not read |
| Inflow to the ceiling headroom only | 2 | understates | the auto-line raises the ceiling by its gap every ttl |
| Ilk-level coverage | 3 | understates | urns below their ilk's average ratio are not resolved |
| Liquidation capacity zero | 3 | overstates | live clippers recover collateral |
| Pocket treated as instantly available | 4 | overstates | the whole pocket is redeemable in the window |

## §7. Timing, observation, scope-outs
Memo #1 §7.1 by reference. Observation: vault nodes through the OSM (memo #1 §7.2 primary, 1 h lag noted); allocator
and RWA nodes at debt value (no price source; DET-55 `attested`-style rows reading "no on-chain price source; debt
value"). Scope-outs: memo #2 §7.3, plus each allocator's own sub-protocol risk beyond one layer (truncated, §4).

## §8. Quarantine bounds [G15–G17]
Memo #1 §8.1–§8.2 apply. Instances: (a) node share shift > 10pp or top-3 change; (b) `supply_ruled` jump > 25%,
two-branch; (c) ledger classes: an ilk with non-zero debt or ceiling added (Level 1) or removed (Level 2); an ilk whose ceiling as §8 (d) reads it (vat `line` and auto-line maximum; `stUSDS.line()` for lockstake) was already zero at the prior run and whose debt reaches zero is wound down, not removed: Level 1, "<ilk> wound down: ceiling zero, debt repaid or liquidated"; (d) near
bound at memo #1's 80%: swap-module debt ÷ its auto-line maximum; each allocator's debt ÷ its auto-line maximum;
lockstake debt ÷ stUSDS's `line()` (the ceiling stUSDS can set; the ilk's own vat `line` tracked the debt until both were set to zero: at block 26688651 (2026-12-22) `stUSDS.line()` and the vat `line` read zero with 79,261,995 USDS of debt outstanding); the surplus buffer ÷ `khump` [G15]; a near-bound instance whose ceiling reads zero while its debt is outstanding is not divided and raises no error: it counts as over the bound, Level 1 (T-07), printed "ceiling zero, <debt> outstanding", with no ratio (gate 15); (e) a vault clipper whose `stopped()` > 0 —
"liquidations switched off on <ilk>", Level 1 [G16]; (f) the swap module halted (a fee ≥ 2%): Level 1, and the
module leaves exit depth (memo #1 §5.10) [G16]; (g) ledger identity residual > 1 token: Level 3 [G3].
| Trigger | T | Defined at | Level |
|---|---|---|---|
| Unlisted node < 5% / ≥ 5% | T-01 / T-09 | memo #1 §8.2 | 1 / 2 |
| Off-venue share > 25% | T-02 | memo #1 §5.1 | 1 |
| Share shift > 10pp or top-3 change | T-04 | §8 (a) | 1 |
| Supply jump > 25%, confirms / disagrees | T-05 / T-14 | §8 (b) | 1 / 3 |
| Ledger class added / removed | T-06 / T-12 | §8 (c) | 1 / 2 |
| Ledger class wound down | T-40 | §8 (c) | 1 |
| Near bound | T-07 | §8 (d) | 1 |
| Pool-set change ≥ 10% of coverage | T-10 | memo #1 §5.6 | 2 |
| Three-way discovery mismatch > 5% | T-13 | memo #1 §5.5 | 3 |
| Disclosure overdue | T-29 | A-28, A-57 | 1 |
| Liquidations switched off | new | §8 (e) | 1 |
| Swap module halted | new | §8 (f) | 1 |
| Ledger identity residual | new | §8 (g) | 3 |

## §9. Hard gates
Memo #1 §9 where the object exists, plus: the ledger identity of §2 (Level 3); sleeves by registry class and vault
address, never by symbol; own-held units never backing.

## §11. Open points
1. Allocators' first-loss capital and their off-mainnet holdings are not read (§4 truncation; §6 bias row).
2. The deployed backstop (debt auction disabled, MKR as its gem) differs from the Atlas text (conflict printed).
3. GHO's DAI, USDS and sDAI nodes link to this tree after its first publication (memo #1 §4.1; Q37 pattern).

## §12. Redemption rights [G18]
Memo #1 §12 unchanged. One path: the swap module — R1 `module_on_chain` · R2 `anyone` · R3 USDC · R4 `face_value`
(both fees 0 at intake; "fees could change", R§B1) · R5 `none` · R6 `pausable` + `capacity_limited` · R7 the pocket's
USDC balance · R8 computed · R9 `no_pure_protocol` (the interface operator's terms grant and limit nothing; printed as
a disclosure line) · R10 the module and its `buyGem`. The converter, emergency shutdown (governance-triggered) and
the allocators are disclosure lines, not paths (memo #3 §12's last sentence).

## §13. Admin-power surface [G19]
Memo #1 §13 unchanged (nine values). Deltas: governance acts through the pause (delay read per run); the "Mom"
contracts' powers held by the governance hat are rows with delay `none`; each allocator's draw right within its
ceiling is a `mint` row held by that allocator's role holders (admin = its SubProxy), delay `none`; the bounded rate
setters are `set_parameters` rows with their cooldown as A4. Token rows: DAI immutable (its only ward the DAI join);
USDS `proxy_upgradeable` (upgrade by a ward, through the pause).

## §14. Audit and counterparties
Memo #1 §14 form; a module with no audit naming it prints memo #3 §14's dated-absence form. Counterparties: each
allocator by its on-chain name and vault, each open RWA vault by its registry name, and the boxed asset's issuer;
unnamed parties are printed as unnamed.
