# Archetype Memo #3 — Reserve-Backed, Attestation-Verified Stablecoins (signed 2026-11-29 (gate 10))

**Status:** signed 2026-11-29 (gate 10, answered by Amin: all as recommended except questions 7 and 15; P-12.02); RLUSD deltas signed 2026-12-22 (gate 13, answered by Amin: all as recommended except question 4's addition; P-14.02).
**Applies to:** USDtb, RLUSD. **Conventions:** memo #1's markers plus `[AGENT-SUPPLIED …]` (A-58). Every generic rule
is memo #1's or memo #2's, cited and never restated (Q39). Section numbers follow memo #1; §3, §7.2 and §10
carry no archetype-#3 content. Bracketed Qn marks the gate 10 question that fixed a clause; "gate 13, question n" marks an RLUSD delta.

## §1. Definition and scope
A reserve-backed, attestation-verified stablecoin is one whose supply is **created by an issuer-controlled
on-chain role, with no collateral argument**, against reserve assets the issuer holds off the token contract;
their value is verified **only by a periodic independent accountant's examination**; there is no on-chain
liquidation path and no hedged basis book; the holder's claim is legal. **Fit test (intake) [Q1]:** (i) every
mint and burn authority is nameable from the deployed token's roles; (ii) the reserve composition and the
redeemable supply are published on a stated cadence with an independent examination; (iii) no on-chain
liquidation path and no derivative hedge book. **Boundaries:** against #1, supply has no third-party
collateral with a liquidation path (memo #1 §1 fit test); against #2, there is no minting contract into which
counterparties deposit backing, no custody-plus-derivatives book and no on-chain buffer (memo #2 §1 definition and fiat
boundary); an on-chain-readable buffer of material weight routes the token to the intake gate.

## §2. Backing and headline
**Backing** = total reserve assets of the latest examination, at examined values, all chains pooled [Q2].
It enters as signed-sheet values, each with an `[AGENT-SUPPLIED …]` marker (A-58); nothing is re-valued. No
project dashboard that disclaims issuer authority is a source. **Internal identities** on the keyed values
(asset lines sum to total reserves; chain lines sum to redeemable tokens; reserves − tokens = surplus): any
failure is Level 3 [Q9].
**Headline** = reserves ÷ redeemable tokens, **both from the same examination at the same instant**, printed
with the as-of second. The attested reserve is never divided by a live or single-chain supply [Q3].
**`supply_ruled`** = mainnet `totalSupply()` at `run_block` and is every "% of supply" denominator; native
issuance on another chain is not bridged supply and is printed at its examined figure as "not read by this
pipeline (other chain)" (memo #2 §2, D17). DET-15(b) takes memo #2's synthetic form (A-29).
**As-of supply check [Q4, Q8; a ruling on the block-pinning hard gate].** `totalSupply()` is read at the **as-of block** (the last block whose
timestamp is at or before the examination's as-of second, proven by that block's and the next block's
timestamps) and compared with the examined Ethereum figure. It is a second declared pin, used by this read
only and recorded in the bundle: a scoped exception to R-13 (rubric §0.5) and to DET-83's freshness bound,
made by a rubric amendment-log entry; brief §10, memo #1 §9 and CLAUDE.md are unchanged. A failed read or a
failed timestamp proof is Level 3 (R-13 class). The page states: the Ethereum supply side is reproduced
on-chain; **no reserve asset is**. A gap above the bound fires Level 1 with the gap printed, never a silent
pick.

**RLUSD delta (gate 13, question 1).** The
examination prints one figure for outstanding units across all its networks and none for Ethereum alone. The
as-of read is kept as stated above (same pin, same proof, same Level 3 on a failed read or proof) and its
comparison becomes a bound: Ethereum `totalSupply()` at the as-of block must not exceed the examined
outstanding units. A breach fires T-32 at Level 1 with the excess printed. The page prints Ethereum's share
of the examined units and the sentence (for RLUSD, in place of §2's 'the Ethereum supply side is
reproduced on-chain'; 'no reserve asset is' stays): the examination prints no per-chain figure, so the Ethereum supply is
bounded by it, not reproduced. Supply on other networks is not read and no third-party figure stands in for
it. Of the examination's two report dates the later is the as-of instant; the earlier is printed and not
checked.

**RLUSD delta (gate 13, question 2).** The keyed identity is: the
printed asset lines, with any printed accrual or timing line, sum to total reserves (zero tolerance, Level 3,
T-33). The examination prints no chain lines and no surplus line, so neither of the other two identities is
keyed; the page prints reserves − outstanding units as computed from the two printed figures, labelled
computed.

**RLUSD delta (gate 13, question 3).** The headline's denominator is
the examination's outstanding units as printed, frozen units included; where the examination prints a frozen
figure, it is printed beside the headline and never subtracted.

## §4. Look-through
Memo #1 §4.1-§4.3 and §4.6 apply. **Nodes** are the examination's reserve asset lines, keyed by category plus
the report reference (the exception memo #2 §2 makes for sleeves with no address). Valuation: examined value,
DET-55 `attested` rows (memo #2 §4, Q10). Staleness: the examination's as-of date, cadence monthly
(memo #1 §4.6(iii); overdue: A-28's 2× cadence, as A-57 extends it, T-29, owner DET-18).
The Chainlink `USDtb / USD` feed is a reference read: the token's market price, printed, never credited to
backing and never a stress input. A new asset line is an unlisted node (memo #1 §8.2).

### 4.5 Look-through table (archetype #3) [Q5]
| Node | Label | Recurses into | `node_class` | Staleness |
|---|---|---|---|---|
| Cash (demand deposits) | `recurses` | the examination; deposit banks unnamed | stable | examination as-of, monthly |
| Tokenized fund shares (BUIDL) | `recurses_truncated` (memo #1 §4.5 fund row) | the fund's off-chain holdings, not analyzed | stable | examination as-of, monthly |
| U.S. Treasury bills (held directly) | `recurses` | the examination; custodian not named by it | stable | examination as-of, monthly |
| Government money market funds | `recurses_truncated` (memo #1 §4.5 fund row) | the funds' holdings, not analyzed; funds unnamed | stable | examination as-of, monthly |
| Unlisted asset line | quarantine (memo #1 §8.2) | - | - | - |

Share balances that the examination places on other chains are not read; that does not make a node
`terminal_other_layer`, because the share's value is the fund's off-chain NAV. Expected headline 0 / 0 / 100,
printed as the archetype's finding.

## §5. Exit liquidity
Memo #1 §5 applies whole; `member2_target` = None and the set file records "no Member 2 in this family" (memo
#2 §5 delta 2) [Q6]. The paired-asset concentration (§5.3) and the number of modeled pools are printed.

## §6. Stress family: reserve-backed [Q12]
Memo #1 §6.3's design rule applies: mechanism-behaviour uncertainty is a counterfactual line, never a cell.
Not comparable with archetypes #1 or #2 (brief §11.7).

| Row | Scenario → mechanism | Cells | Headline cell | Counterfactual line |
|---|---|---|---|---|
| 1 Redemption closed | Only the issuer's clients can redeem and the issuer may suspend, so holders' own exit is the secondary market. Exit X of mainnet free float (`totalSupply` − bridge escrow) in 7 days with issuer capacity at zero; metric = X × free float ÷ exit depth at s = 2% | X ∈ {25%, 50%} × LP flight {0, 30, 60}% (memo #1 §6.1.4) = 6 | X = 25%, flight 0 | the issuer redeems at par throughout; capacity unpublished, unquantified |
| 2 Bank loss | The cash line sits in bank deposits mostly above insurance; a failed bank is that line's loss. Uninsured cash lost in full; post-loss ratio = (reserves − uninsured cash) ÷ redeemable tokens | 1 | that cell | insured and uninsured deposits both recovered (resolution), ratio unchanged |
| 3 Fund NAV loss | Almost all reserves are one money market fund's shares, so a fall in its NAV passes one for one. Post-loss ratio = (reserves − h × fund line) ÷ redeemable tokens | h ∈ {0.5%, 1%, 3%} = 3 | h = 1% | - |

Row 3 also prints the **break-even haircut** = surplus ÷ fund line, which has no assumed parameter. Rows 2
and 3 are computed on examined figures at the as-of second; row 1 on chain reads at `run_block`. 10 cells.
Row 1 keeps memo #1 §6.1.4's LP-flight axis, which memo #2 §6 drops for its redemption row: here the
exit pools are the only capacity the model counts and one pool holds nearly all of it.
Reference point beside X: the largest 7-day (50,400-block) fall of mainnet `totalSupply()` in the
trailing 365 days,
computed from Mint and Burn events [FIRST-RUN READ: per run]; context, never an input (memo #1 §6.2.1).

**Bias table.**
| Mechanism | Row | Direction | Reason |
|---|---|---|---|
| Issuer redemption set to zero | 1 | overstates | on-chain burns show the issuer has processed large redemptions |
| Whole exit assumed to hit mainnet Curve | 1 | overstates | lending markets, other venues and over-the-counter exits are not modeled |
| Supply on other chains left out of the exit | 1 | understates | its holders draw on the same reserve and issuer |
| Bank loss | 2 | n/a | a balance-sheet write-down |
| Fund NAV loss | 3 | n/a | a balance-sheet write-down |

**RLUSD delta (gate 13, question 4).** RLUSD's reserve is three
lines. Row 1 is unchanged (free float = `totalSupply` − bridge escrow; a burning-mode bridge holds none). Row 2
takes the whole cash line as lost, the examination printing no insured share: post-loss ratio = (reserves −
cash) ÷ outstanding units; 1 cell; row 2 also prints its break-even = (reserves − outstanding units) ÷ cash line,
as row 3 does, with no new cell (gate 13, question 4). Row 3 reads 'Fund and bill value loss': a fall h in the value of the
non-cash lines (Treasury bills and money market funds together), post-loss ratio = (reserves − h × non-cash
lines) ÷ outstanding units, h ∈ {0.5%, 1%, 3%}, headline h = 1%, 3 cells; the break-even haircut = (reserves −
outstanding units) ÷ non-cash lines. 10 cells, as USDtb. Bias rows (for RLUSD, in place of the 'Bank loss'
and 'Fund NAV loss' rows): 'Whole cash line lost' row 2 overstates
(part of it is insured; the examination does not say how much); 'Bills and funds haircut together' row 3
overstates for bills of three months or less held to maturity.

## §7. Timing, observation, scope-outs
Memo #1 §7.1 by reference. Observation: memo #2 §7's attested-value rule, as of the examination's as-of
second. Scope-outs: memo #2 §7.3, plus the fund's own holdings and liquidity (truncated, §4).

## §8. Quarantine bounds [Q7-Q11]
Memo #1 §8.1-§8.2 apply. Instances: (a) share shift > 10pp or top-3 change (memo #1 §8.1.4(a)); (b) mainnet
supply jump > 25%, two-branch (§8.1.4(b), legs as memo #2 §8 (b)); (c) chains in the examination's supply
schedule, addition or removal [Q10]; (d) near bound: reserve ratio below 100.10% [Q7]; (e) as-of supply gap
above 1 token [Q8]; (f) keyed-value identity failure, zero tolerance [Q9]; (g) the proxy's implementation
differs from the signed sheet's [Q11]; (h) a holder of the admin, mint-burn, blocklist or pause role changes
[Q11]. Outage or shape change on a per-run source: DET-85 / T-25.

| Trigger | T | Defined at | Level |
|---|---|---|---|
| Unlisted asset line < 5% / ≥ 5% | T-01 / T-09 | memo #1 §8.2 | 1 / 2 |
| Off-venue share > 25% | T-02 | memo #1 §5.1 | 1 |
| Share shift > 10pp or top-3 change | T-04 | §8 (a) | 1 |
| Supply jump > 25%, cross-validation confirms / disagrees | T-05 / T-14 | §8 (b) | 1 / 3 |
| Examined chain added / removed | T-06 / T-12 | §8 (c) | 1 / 2 |
| Near bound | T-07 | §8 (d) | 1 |
| Pool-set change ≥ 10% of coverage | T-10 | memo #1 §5.6 | 2 |
| Three-way discovery mismatch > 5% | T-13 | memo #1 §5.5 | 3 |
| Per-run source outage or shape change | T-25 | memo #2 §8 | 2 |
| Disclosure overdue | T-29 | §4 (A-28, A-57) | 1 |
| As-of supply gap > 1 token | T-32 | §8 (e) | 1 |
| Keyed-value identity failure | T-33 | §8 (f) | 3 |
| Implementation differs from the signed sheet | T-34 | §8 (g) | 2 |
| Control-role holder change | T-35 | §8 (h) | 1 |

A failed as-of read or timestamp proof carries no row of its own: it is the R-13 class, Level 3, and a halted
run logs T-31.
RLUSD's instances live on its sheet; T-32's RLUSD instance reads as §2's RLUSD delta (gate 13, question 1) words
it: a bound in place of the 1-token gap. The RLUSD clauses of DET-91 and DET-92 are the rubric's (amendment log).

## §9. Hard gates
Memo #1 §9 where the object exists, plus: the **address-gate exception**: reserve lines are keyed by category
plus the examination reference (memo #2 §2 Q2, §9); the **two-pin rule** of §2 (R-13 and DET-83 hold for every
other read; the as-of block serves one read); every examined figure on the page carries its report, as-of
second and sha256; the verify page says the reserve figures are re-checkable only against the examination
document.

## §11. Open points
1. No Chainlink Proof of Reserve found; if one appears on mainnet it is an intake change, not a silent source.
2. The deposit banks and the fund's holdings are not disclosed by the examination.
3. USDe's USDtb label row links to USDtb's tree after its first publication (Q37's pattern).
4. USDe's RLUSD label row links to RLUSD's tree after its first publication (Q37's pattern).

## §12. Redemption rights [Q14]
Memo #1 §12 unchanged. One path: R1 `issuer_offchain` · R2 `whitelisted` · R3 US dollars (**delta:** memo #1 §12 types R3 as asset addresses; where R1 =
`issuer_offchain`, R3 names an off-chain currency) · R4 `face_value`
(par net of fees; no fee charged) · R5 `none` ("no minimum in the published terms; the account agreement is
not public") · R6 `pausable` (the terms let the issuer refuse, suspend or limit any request) · R7 `unbounded`,
printed "no capacity figure published" · R8 computed (`discretionary`, regardless of R6, memo #1 §12) · R9 `disclaimed` · R10 the terms
document and date. R2 beside R8 with one wording sentence (memo #2 §12, D7). A retired minting contract and
any third-party swap module are disclosure lines, not paths (Q45).

## §13. Admin-power surface [Q13]
Memo #1 §13 unchanged (nine values). Delta: `set_parameters` qualifies where its scope grants the mint-burn
role (memo #2 §13's Q12 form). Off-chain discretion is no power row: one banner sentence (memo #2 §13, Q13).
A holder with no contract code is `eoa`, printed "address with no contract code; key custody not disclosed".
The source of the deployed implementation is the model's authority (P-11.08).

## §14. Audit and counterparties [Q15]
Memo #1 §14 form. Where no audit of the deployed implementation is located, the field prints "no audit of the
deployed implementation located as of <date>" with the pages checked (the dated-absence form of Q41, memo #2 §4.5),
never "unaudited". Counterparties: those the examination names, each with its examined amount; names that
appear only outside issuer or examiner documents are not entered; unnamed banks are printed as unnamed.
