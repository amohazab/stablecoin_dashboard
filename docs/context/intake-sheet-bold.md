# Token Intake Sheet — Archetype #1 (CDP / On-Chain-Backed): BOLD (signed 2026-11-28 (P-11.09))

**Status:** signed 2026-11-28 (P-11.09) — decided by the design reviewer under Amin's standing ruling (P-11.05 ruling 3), overrulable by Amin; perimeter and rulings P-11.06.
**Conventions:** memo #1's markers, unchanged, and the agent-supplied marker (rubric A-58: date, value, URL, as-of, sha256). This sheet instantiates memo #1 rulings; it never restates or overrides them. Source over docs (P-11.08): where issuer docs contradict the verified deployed source, the model follows the source and the page prints the conflict citing both. Addresses below were confirmed by reads at block 26512409 (`out/reports/step11-bold-first-contact-2.md`) unless stated.

---

## BOLD

**Archetype assignment:** #1, CDP / on-chain-backed. Fit test (memo §1): supply originates from troves minting against WETH, wstETH and rETH, with an on-chain liquidation path (Stability Pool offset, then redistribution) — passes. One token, one report; the three branches are instances of §2–§6, not a new memo section (P-11.06 ruling 1 and decision (a)). The legacy deployment (token 0xb01dd87b…, registry 0xd99de73b…) is unreachable from the anchor and is not this token.

**Contracts to read** [FIRST-RUN READ: the contract set closed from the signed roots]. No factory: the set is reached by contract closure from one analyst anchor, BoldToken, plus one AddressesRegistry per branch (P-11.06-A1: `TroveManager` and `BorrowerOperations` expose no `priceFeed()`, `collToken()`, `collSurplusPool()` or `addressesRegistry()` getter, so `PriceFeed`, `GasPool` and `CollSurplusPool` are reached only through the AddressesRegistry).
1. Anchor `BoldToken` 0x6440f144b7e50d6a8439336510312d2f54beb01d → `collateralRegistryAddress()` → CollateralRegistry, closed by `CollateralRegistry.boldToken()` = the anchor.
2. `totalCollaterals()`, then `getToken(i)` and `getTroveManager(i)` per branch.
3. Per branch: `TroveManager.{stabilityPool, activePool, borrowerOperations, sortedTroves, troveNFT}()` and `ActivePool.{defaultPoolAddress, interestRouter}()`.
4. Per branch, the signed AddressesRegistry root, matched to its branch by `troveManager()` = `getTroveManager(i)` and closed by its own getters: `collToken()` = `getToken(i)`, `stabilityPool()`, `activePool()`, `borrowerOperations()`, `sortedTroves()`, `troveNFT()`, `defaultPool()`, `interestRouter()` equal to step 3's reads, `boldToken()` = the anchor, `collateralRegistry()` = step 1's registry; `priceFeed()`, `gasPoolAddress()`, `collSurplusPool()` are taken from it, `collSurplusPool` also closed in reverse by `CollSurplusPool.troveManagerAddress()`.
Any mismatch, or a branch with no matching root, stops the run. Roots:

| Root | Address | Source |
|---|---|---|
| BoldToken (anchor) | 0x6440f144b7e50d6a8439336510312d2f54beb01d | [AGENT-SUPPLIED 2026-11-28: boldToken 0x6440f144b7e50d6a8439336510312d2f54beb01d; https://raw.githubusercontent.com/liquity/bold/main/contracts/addresses/1.json; as-of NOT-STATED; sha256 e5ad2915ed6979962088bee2f7f18b300b82c4b78371b5bb118c8935644c188d] |
| AddressesRegistry, WETH branch | 0x20f7c9ad66983f6523a0881d0f82406541417526 | [AGENT-SUPPLIED 2026-11-28: WETH addressesRegistry 0x20f7c9ad66983f6523a0881d0f82406541417526; https://raw.githubusercontent.com/liquity/bold/main/contracts/addresses/1.json; as-of NOT-STATED; sha256 e5ad2915ed6979962088bee2f7f18b300b82c4b78371b5bb118c8935644c188d] |
| AddressesRegistry, wstETH branch | 0x8d733f7ea7c23cbea7c613b6ebd845d46d3aac54 | [AGENT-SUPPLIED 2026-11-28: wstETH addressesRegistry 0x8d733f7ea7c23cbea7c613b6ebd845d46d3aac54; https://raw.githubusercontent.com/liquity/bold/main/contracts/addresses/1.json; as-of NOT-STATED; sha256 e5ad2915ed6979962088bee2f7f18b300b82c4b78371b5bb118c8935644c188d] |
| AddressesRegistry, rETH branch | 0x6106046f031a22713697e04c08b330ddaf3e8789 | [AGENT-SUPPLIED 2026-11-28: rETH addressesRegistry 0x6106046f031a22713697e04c08b330ddaf3e8789; https://raw.githubusercontent.com/liquity/bold/main/contracts/addresses/1.json; as-of NOT-STATED; sha256 e5ad2915ed6979962088bee2f7f18b300b82c4b78371b5bb118c8935644c188d] |

**Debt reads (memo §2; DET-03, DET-82):** per branch, troves enumerated by `getTroveIdsCount()` + `getTroveFromTroveIdsArray(i)` (active and zombie troves; closed ones leave the array). Gross debt per trove = `getLatestTroveData(id).entireDebt` [FIRST-RUN READ: per-branch debt and collateral]. Principal = the trove's recorded debt plus pending redistributed debt, from an independent read: `Troves(id).debt` for an individual trove; for a batched trove (debt held as batch shares) `getLatestBatchData(manager).recordedDebt × Troves(id).batchDebtShares / totalDebtShares`. Accrued interest = accrued interest plus accrued batch-management fee. Market-level completeness (DET-82): Σ trove gross debt against `ActivePool.getBoldDebt()` + `DefaultPool.getBoldDebt()`.

**Supply (memo §0.6 via rubric; DET-15):** `supply_ruled` = BOLD `totalSupply()`. The deployed `BoldToken` lets only protocol contracts mint (`BorrowerOperations`, `ActivePool`) and has no external minter, so a burn-and-mint bridge cannot exist on mainnet: the burn-and-mint component is zero by construction.

**Bridged supply (DET-33)** [FIRST-RUN READ: CCIP lock-release pool balance]:

| Bridge | Address | Type | Source |
|---|---|---|---|
| Chainlink CCIP LockReleaseTokenPool 1.5.1 (Ethereum side) | 0xf05a207442f14e446b0e32b12d2043bfc68cb1c9 | `lock_and_mint` | [AGENT-SUPPLIED 2026-11-28: tokenPoolType lockRelease, tokenPoolAddress 0xf05a207442f14E446b0e32b12D2043bfc68Cb1C9; https://docs.chain.link/ccip/directory/mainnet/token/BOLD; as-of NOT-STATED; sha256 144f8a7ca6fef51a5f92f59a88134b31c2bf6b82f2542b345ba84e25349ce076] |

The issuer's docs token table also lists a BOLD token on Swell and names no bridge for it; a mainnet-side bridge can only lock (no external minter), so `supply_ruled` is unaffected and no row is signed for it [AGENT-SUPPLIED 2026-11-28: BOLD Swell 0x1a17b22d762c8cf2ca0f07e2b3c32e7481bb0d8c; https://docs.liquity.org/v2-documentation/technical-docs-and-audits.md; as-of NOT-STATED; sha256 5dd9e9757f8a74a09317479c2a84e6687b4b111029caabb0372acd389b8c6df9].

**Collateral nodes** [FIRST-RUN READ: per-branch collateral balances]:

| Node | Memo §4.5 row | Label |
|---|---|---|
| WETH 0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2 | WETH (transparent → ETH) | `terminal` |
| wstETH 0x7f39c581f595b53c5cb19bd0b3f8da6c935e2ca0 | wstETH / rETH / sfrxETH | `terminal_other_layer` |
| rETH 0xae78736cd615f374d3085123a210448e74fc6393 | wstETH / rETH / sfrxETH | `terminal_other_layer` |

Backing per branch = `ActivePool.getCollBalance()` + `DefaultPool.getCollBalance()` of its collateral. `CollSurplusPool` balances (owed to former borrowers) and the `GasPool` are recorded, never backing; Stability Pool deposits are liquidation capacity, never backing and never exit liquidity. Expected verifiability result: no disclosure-dependent node. Any fourth node → memo §8.2.

**Token-specific mechanisms:**
- *User-set interest rates and batch delegation* — each trove owner sets an annual rate between 0.5% and 250% or joins a batch whose manager sets it and charges a fee of at most 10% [AGENT-SUPPLIED 2026-11-28: MIN_ANNUAL_INTEREST_RATE 0.5%, MAX_ANNUAL_INTEREST_RATE 250%, MAX_ANNUAL_BATCH_MANAGEMENT_FEE 10%; https://raw.githubusercontent.com/liquity/bold/main/contracts/src/Dependencies/Constants.sol; as-of NOT-STATED; sha256 7c83831f63c06866ab9f5bdecb4197beb24b516879676a7145e87849584aeba3]. Interest is minted in aggregate: 75% to the branch's Stability Pool, 25% to the `interestRouter`, which is the `Governance` contract [FIRST-RUN READ: interest router per branch].
- *Redemptions* — any holder redeems BOLD through the CollateralRegistry; the amount is split across redeemable branches in proportion to each branch's unbacked debt (branch debt less its Stability Pool deposits), and within a branch troves are redeemed from the lowest interest rate. Fee rate = 0.5% floor + decayed base rate + redeemed share of supply, capped at 100% (deployed `CollateralRegistry`).
- *Stability Pool, per branch* — liquidations offset against the branch's own Stability Pool first; the remainder is redistributed to the branch's troves. Nothing crosses branches. Penalties and ratios per branch [FIRST-RUN READ: per-branch CCR, MCR, SCR, BCR and liquidation penalties].
- *Safety restrictions and shutdown* — below CCR a branch restricts borrowing; below SCR anyone may shut it down, and an oracle failure shuts it down. After shutdown, closing troves, liquidations and Stability Pool deposits and withdrawals remain possible; opening, adjusting and rate changes do not; interest stops; holders may redeem that branch's collateral with no fee and a 2% collateral bonus, choosing the troves (see the source conflicts below) [FIRST-RUN READ: shutdown state per branch].
- *No admin* — no owner after deployment, no proxy, no pause.

**Source conflicts, printed on the page as disclosure notes (P-11.08):**

| ID | Issuer docs say | Deployed source says | Model follows |
|---|---|---|---|
| C1 | After shutdown "the only actions allowed are" closing a loan, claiming surplus collateral and shutdown redemptions. [AGENT-SUPPLIED 2026-11-28: docs FAQ, "What is Shutdown Mode?"; https://docs.liquity.org/v2-faq/borrowing-and-liquidations.md; as-of NOT-STATED; sha256 b1fc7424994f1f99479c33a5a77d1a75c4ce240b1006a6bbd2de7258308c63b9] | Liquidations and Stability Pool deposits and withdrawals carry no shutdown guard (deployed TroveManager, StabilityPool and BorrowerOperations, identical on all three branches). [AGENT-SUPPLIED 2026-11-28: Sourcify exact_match, TroveManager 0x7bcb64b2c9206a5b699ed43363f6f98d4776cf5a; https://sourcify.dev/server/v2/contract/1/0x7bcb64b2c9206a5b699ed43363f6f98d4776cf5a?fields=sources; as-of NOT-STATED; sha256 bd9e3ff8a9250c849af13b645a4a1cf9f7042a7818b7c2740985e18acd4bb6fd] | the deployed source |
| C2 | When the Stability Pool is empty a liquidator may choose a "just-in-time liquidation" paying 105% of the debt's value. [AGENT-SUPPLIED 2026-11-28: docs FAQ, "What mechanisms are in place if the Stability Pool is empty?"; https://docs.liquity.org/v2-faq/borrowing-and-liquidations.md; as-of NOT-STATED; sha256 b1fc7424994f1f99479c33a5a77d1a75c4ce240b1006a6bbd2de7258308c63b9] | The deployed contracts hold no just-in-time liquidation function and no 105% figure: the remainder after the Stability Pool offset is redistributed. [AGENT-SUPPLIED 2026-11-28: Sourcify exact_match, TroveManager 0x7bcb64b2c9206a5b699ed43363f6f98d4776cf5a; https://sourcify.dev/server/v2/contract/1/0x7bcb64b2c9206a5b699ed43363f6f98d4776cf5a?fields=sources; as-of NOT-STATED; sha256 bd9e3ff8a9250c849af13b645a4a1cf9f7042a7818b7c2740985e18acd4bb6fd] | the deployed source |
| C3 | An urgent redemption pays "$1.01 worth" of collateral per BOLD (repository README, function list; the same README's shutdown section says $1.02). [AGENT-SUPPLIED 2026-11-28: README "TroveManager" function list, urgentRedemption; https://raw.githubusercontent.com/liquity/bold/main/README.md; as-of NOT-STATED; sha256 3b44bc0d870b5a1d4172c77586917a1f9ef2de9b022e567cd59b9a5cc623e864] | `URGENT_REDEMPTION_BONUS = 2e16` (2%) in the deployed TroveManager's constants. [AGENT-SUPPLIED 2026-11-28: Sourcify exact_match, TroveManager 0x7bcb64b2c9206a5b699ed43363f6f98d4776cf5a; https://sourcify.dev/server/v2/contract/1/0x7bcb64b2c9206a5b699ed43363f6f98d4776cf5a?fields=sources; as-of NOT-STATED; sha256 bd9e3ff8a9250c849af13b645a4a1cf9f7042a7818b7c2740985e18acd4bb6fd] | the deployed source |

**Pool set (exit liquidity):** Rule: memo §5. Frozen set established at first run by discovery; §5.4 exclusions apply (Stability Pools excluded — liquidation capacity, not markets; pools pairing BOLD with WETH, wstETH, rETH or ETH excluded as circular). Expected pools [FIRST-RUN READ: discovery]: BOLD/USDC and BOLD/LUSD on Curve above the floor [AGENT-SUPPLIED 2026-11-28: curveUsdcBoldPool 0xefc6516323fbd28e80b85a497b65a86243a54b3e, curveLusdBoldPool 0x7ed17e037b7d88a8270c89b3afa9c38e5218f12b; https://docs.liquity.org/v2-documentation/technical-docs-and-audits.md; as-of NOT-STATED; sha256 5dd9e9757f8a74a09317479c2a84e6687b4b111029caabb0372acd389b8c6df9]. LUSD is an analyzed-set token: as a paired asset it takes memo §4.1's linking rule and is not shocked in Member 2. USDC → `recurses` (Circle). Off-venue share disclosed per §5.1 [FIRST-RUN READ: off-venue share].

**Stress hooks (memo §6.3):**
- H3 per branch: capacity = that branch's Stability Pool deposits only; no capacity is shared across branches; the unabsorbed remainder is redistributed within the branch and reported under metric 4; bad debt = redistributed positions below 100% CR. The headline figures sum the branches.
- Stability Pool depositor flight tied to the LP-flight axis: a cell's haircut applies to pool LPs and to every branch's Stability Pool depositors at once.
- Volatile nodes: WETH, wstETH, rETH. One shock grid, uniform across branches; the LST-discount axis applies to wstETH and rETH. 47 cells (36 + 9 + 1 + 1), per-branch figures as metric-4 detail (P-11.06 ruling 6).
- Per branch, regime flags under metric 4: safety restrictions (post-shock TCR below the branch's CCR) and shutdown (below its SCR). Parameters read per run, never stored [FIRST-RUN READ: per-branch parameters used by the cells].
- H4 redemption arbitrage — Member 2 and the joint cell only: capacity = min(BOLD redeemable before the fee rate exceeds 2% from the base-rate schedule, the redeemable branches' unbacked debt) [FIRST-RUN READ: base rate and redemption rate]; schedule: floor 0.5%, REDEMPTION_BETA 1, 6-hour half-life [AGENT-SUPPLIED 2026-11-28: REDEMPTION_FEE_FLOOR 0.5%, REDEMPTION_BETA 1, REDEMPTION_MINUTE_DECAY_FACTOR 998076443575628800; https://raw.githubusercontent.com/liquity/bold/main/contracts/src/Dependencies/Constants.sol; as-of NOT-STATED; sha256 7c83831f63c06866ab9f5bdecb4197beb24b516879676a7145e87849584aeba3]; if every redeemable branch's unbacked debt is zero, the cap is the redeemable branches' debt (deployed CollateralRegistry). State gate per cell: a branch below SCR or shut down is not redeemable; capacity is zero when no branch is redeemable. Crash-path effect excluded (as LUSD). Urgent redemption on a shut-down branch is not counted in this capacity (it is the §12 path below).
- Member 2 — no boxed asset, no stable collateral, no stabilizer: only the §5 pool set's paired stables are affected; structural-insulation finding (memo §6.2.5).

**Metric-4 field set (DET-38; `m4_fields[]`)** — the per-token union: every cell carries every key, and a key not applicable to a cell's member carries `0` with a `reason` literal naming it.

BOLD (10): sp_effective_cell, redistributed_debt, redistributed_positions_below_100, tcr_post, safety_mode_flag, shutdown_flag, redemption_capacity, exit_depth_cell, lp_flight_share, branch_detail.

NAMED DEFAULTS (implementer, not rubric): the six quantity keys are summed over branches; `tcr_post` is system-wide; `safety_mode_flag` and `shutdown_flag` are true when any branch is below its CCR or SCR; `branch_detail` carries each branch's effective Stability Pool, redistributed debt, positions below 100%, post-shock TCR and both flags.

**stock-only capacity — direction of error per mechanism** (DET-53; `bias_table[]`)

| Mechanism | Token | Direction | Reason |
|---|---|---|---|
| Collateral-sell-side bound ★ | crvUSD, GHO | overstates | full bound treated as immediately absorbable |
| GSM cap headroom (H2.i) ★ | GHO | overstates | full cap headroom treated as instantly mintable |
| Liquidator recycling (H5) ★ | GHO | understates | no multi-round capital recycling |
| Stability Pool refills (H3) ★ | LUSD, BOLD | understates | no SP deposits between liquidation waves |
| H4 redemption capacity | BOLD | overstates | full schedule capacity treated as immediately available; base-rate decay (6h half-life) omitted |
| Urgent redemption on a shut-down branch | BOLD | understates | not counted in H4 capacity |
| Pool exit depth — no LP inflow | all | understates | no LP inflow modeled |
| Pool exit depth — LP sticky at flight-0 | all | overstates | static composition; spread disclosed by the LP-flight grid |

★ = mandatory literal (DET-53).

**Collateral-sell-side capacity (memo §6.3; DET-52)** — exempt: the Stability Pool mechanism of H3.

| Tag | Address | Value | Source | Date |
|---|---|---|---|---|
| SS-WETH | 0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2 | exempt — Stability Pool depositors receive collateral; no forced sale | memo §6.3 sell-side bound; DET-52 | 2026-11-28 |
| SS-wstETH | 0x7f39c581f595b53c5cb19bd0b3f8da6c935e2ca0 | exempt — Stability Pool depositors receive collateral; no forced sale | memo §6.3 sell-side bound; DET-52 | 2026-11-28 |
| SS-rETH | 0xae78736cd615f374d3085123a210448e74fc6393 | exempt — Stability Pool depositors receive collateral; no forced sale | memo §6.3 sell-side bound; DET-52 | 2026-11-28 |

- Member 2 target stable: set at first freeze (memo §6.2.5), computed, never assumed [FIRST-RUN READ: Member 2 target from the frozen set].

**Quarantine instances (memo §8.1):**
- (c) Market-count: immutable protocol; any change in `totalCollaterals()` or in the closed contract set → Level 3 (T-15).
- (d) Mechanism near bound → Level 1 (T-07), DET-61's lower-bound form per branch: u = CCR/TCR (instance `ccr_<collateral>`) and u = SCR/TCR (instance `scr_<collateral>`), firing at u ≥ `near_bound_threshold`; ratios read per run. Mirrored in the monitoring brief. At block 26512409 the WETH branch's collateral value over its debt stood below its CCR.
- (a): composition shift can fire (three nodes); (b) supply jump: archetype default, two-branch.

**Oracle sources (memo §7):** each branch's PriceFeed [FIRST-RUN READ: per-branch oracle reads]. WETH: Chainlink ETH/USD. wstETH: Chainlink STETH/USD × `wstETH.stEthPerToken()`; for redemptions the higher of STETH/USD and ETH/USD when within 1%. rETH: ETH/USD × the lower of the Chainlink RETH/ETH rate and `rETH.getExchangeRate()`; for redemptions the higher when within 2%. A failed or stale Chainlink answer shuts the branch down; the price then falls to ETH/USD × the canonical rate (capped at the last good price) or to the last good price. The protocol's own price is a `fetchPrice()` eth_call simulation at `run_block`; staleness thresholds are read from the contract. §7 assumption: instant observation; oracle failure/staleness out of scope (memo §7.3, as crvUSD and GHO — the failure response is the branch shutdown above).

**Oracle feed table (DET-54 / DET-55 / DET-81)** — `type` read from the bundle's `update_condition.type`; for wstETH and rETH the row carries the composition's market feed with the widest deviation threshold.

| node | symbol | feed_or_source | class · description() | update_condition.type | deviation | heartbeat_s (form documented unless stated) | source | date |
|---|---|---|---|---|---|---|---|---|
| 0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2 | WETH (BOLD) | 0x5f4ec3df9cbd43714fe2740f5e3616155c5b8419 | raw (Liquity v2 WETHPriceFeed) · ETH / USD | `deviation_heartbeat` | 0.5% | 3600 | [AGENT-SUPPLIED 2026-11-28: threshold 0.5, heartbeat 3600; https://reference-data-directory.vercel.app/feeds-mainnet.json; as-of NOT-STATED; sha256 00566b28c0be010b5f9d7e1d87f3ee83a343075ecda332e280405cb74aa7a93c] | 2026-11-28 |
| 0x7f39c581f595b53c5cb19bd0b3f8da6c935e2ca0 | wstETH (BOLD) | 0xcfe54b5cd566ab89272946f602d76ea879cab4a8 | composite (Liquity v2 WSTETHPriceFeed) · STETH / USD | `deviation_heartbeat` | 1% | 3600 | [AGENT-SUPPLIED 2026-11-28: threshold 1, heartbeat 3600; https://reference-data-directory.vercel.app/feeds-mainnet.json; as-of NOT-STATED; sha256 00566b28c0be010b5f9d7e1d87f3ee83a343075ecda332e280405cb74aa7a93c] | 2026-11-28 |
| 0xae78736cd615f374d3085123a210448e74fc6393 | rETH (BOLD) | 0x536218f9e9eb48863970252233c8f271f554c2d0 | composite (Liquity v2 RETHPriceFeed) · RETH / ETH | `deviation_heartbeat` | 2% | 86400 | [AGENT-SUPPLIED 2026-11-28: threshold 2, heartbeat 86400; https://reference-data-directory.vercel.app/feeds-mainnet.json; as-of NOT-STATED; sha256 00566b28c0be010b5f9d7e1d87f3ee83a343075ecda332e280405cb74aa7a93c] | 2026-11-28 |

Reference feeds (DET-55 gap column): WETH `no_reference_feed` (the protocol oracle is the Chainlink ETH/USD aggregator itself, as LUSD); wstETH the Chainlink "wstETH / USD Calculated" row already signed in `config/labels.toml`; rETH `no_reference_feed` [AGENT-SUPPLIED 2026-11-28: no rETH / USD or Calculated rETH feed in the Chainlink feed directory; https://reference-data-directory.vercel.app/feeds-mainnet.json; as-of NOT-STATED; sha256 00566b28c0be010b5f9d7e1d87f3ee83a343075ecda332e280405cb74aa7a93c].

**Redemption-rights (memo §12) — holder paths: 2**

| Field | Path 1 — redemption | Path 2 — urgent redemption of a shut-down branch |
|---|---|---|
| R1 path | `direct_on_chain` | `direct_on_chain` |
| R2 who | `anyone` | `anyone` |
| R3 received | WETH, wstETH, rETH, split by unbacked debt | the shut-down branch's collateral |
| R4 rate | `face_minus_fee(0.5% floor + base rate, at most 100%)` | `face_value`, plus a 2% collateral bonus and no fee |
| R5 minimum | `none` | `none` |
| R6 gates | `state_conditional(no redeemable branch: every branch below SCR or shut down)`, `capacity_limited` | `state_conditional(branch not shut down)`, `capacity_limited` |
| R7 capacity | redeemable branches' collateral at the protocol oracle price | shut-down branches' collateral at the protocol oracle price (zero while none is shut down) |
| R8 (computed) | per DET-67 | per DET-67 |
| R9 legal claim | `no_pure_protocol` | `no_pure_protocol` |
| R10 provenance | CollateralRegistry `redeemCollateral` | TroveManager `urgentRedemption` per branch |

**Admin-power surface (memo §13) — expected EMPTY**, evidenced per branch in absence form: `owner()` returns the zero address (BoldToken, the three AddressesRegistry contracts, Governance) or the selector is absent from the bytecode (every other contract of the set), EIP-1967 implementation and admin slots zero on every contract, and the nine powers' setter selectors absent [FIRST-RUN READ: admin surface across the contract set]:

| A1 power | A2 holder | A3 | A4 | A5 | A6 | A7 | A8 |
|---|---|---|---|---|---|---|---|
| `mint` | `none` | — | — | — | `immutable` | — | absence reads |
| `set_ceiling` | `none` | — | — | — | `immutable` | — | absence reads |
| `upgrade` | `none` | — | — | — | `immutable` | — | absence reads |
| `pause` | `none` | — | — | — | `immutable` | — | absence reads |
| `freeze_asset` | `none` | — | — | — | `immutable` | — | absence reads |
| `blacklist_address` | `none` | — | — | — | `immutable` | — | absence reads |
| `set_oracle` | `none` | — | — | — | `immutable` | — | absence reads |
| `set_parameters` | `none` | — | — | — | `immutable` | — | absence reads |
| `seize` | `none` | — | — | — | `immutable` | — | absence reads |

**Qualifier block (memo §13):** *"No admin power can alter backing — immutable."* Governance receives 25% of interest and holds no power over backing; the permissionless shutdown is a §12 state gate, not a `pause` power; borrower-appointed trove delegates act on their own trove only.

**Audit status (memo §14)** — structured (DET-73):
- `audits[]` [AGENT-SUPPLIED 2026-11-28: audit list; https://docs.liquity.org/v2-documentation/technical-docs-and-audits.md; as-of NOT-STATED; sha256 5dd9e9757f8a74a09317479c2a84e6687b4b111029caabb0372acd389b8c6df9]: ChainSecurity 2025-05, Code Assessment of the Bold smart contracts, several audits between Aug 2024 and May 2025 · Dedaub 2024-08, Core Protocol Audit Report I · Dedaub 2024-11, Core Protocol Audit Report II · Certora 2024-12, Formal Verification · Coinspect 2024-12, Bold Core Smart Contract Audit · Coinspect 2025-01, Bold Governance Audit · ChainSecurity 2025-01, Governance Smart Contract Audit · Dedaub 2024-08, Governance Audit 1 · Dedaub 2024-11, Governance Audit 2 · Dedaub 2025-01, Governance Audit 3 · Recon 2024-10, Liquity Security Review · Dedaub 2025-05, Cantina fixes review · Cantina 2025-04, Competition, March-April 2025 · Coinspect 2025-10, Redemption Helper
- `bug_bounty` = {platform: Cantina, max: 125,000 BOLD} [AGENT-SUPPLIED 2026-11-28: "Maximum reward 125,000 BOLD", status Live; https://cantina.xyz/bounties/7aa23a2b-7e8b-4b88-a9bb-713dc102a11a; as-of NOT-STATED; sha256 ffa2987ff87f5897385833d2d4b6577778cf522ac792e73cf57f5d6e1f5555b0]
- `last_material_change_audited` = yes: the deployment is immutable; the Cantina-fixes review dated 2025-05-13 precedes the 2025-05-19 launch [FIRST-RUN READ: immutability evidence]
- `staleness_date` = 2026-11-28. Never scored.

**Counterparty enumeration (memo §14):** n/a — archetype #1 holds no off-chain counterparties; no WBTC custodian exposure — no WBTC node in the BOLD tree.

**`first_run_reads[]` (DET-75)** — every FIRST-RUN READ tag in this section, resolved to a concrete read; all reads at `run_block`. Shorthand: **REG** = CollateralRegistry; **TM / AP / DP / SP / BO / PF / CSP** per branch from the closure above.

| tag_id | sheet_location | bundle_field_path | read_spec | status |
|---|---|---|---|---|
| FR-B01 | BOLD § Contracts to read | `markets[].address` plus `config/bold_roots.toml` | the closure of steps 1–4; `totalCollaterals()`, `getToken(i)`, `getTroveManager(i)` | open |
| FR-B02 | BOLD § Debt reads | `markets[]` debt and position fields | `getTroveIdsCount`, `getTroveFromTroveIdsArray`, `getLatestTroveData`, `Troves`, `getLatestBatchData`; `AP.aggRecordedDebt()`, `AP.getBoldDebt()`, `DP.getBoldDebt()` | open |
| FR-B03 | BOLD § Bridged supply | `supply.bridges[]` | `BOLD.balanceOf(pool)` per signed bridge row; `bridge_type` from the signed row | open |
| FR-B04 | BOLD § Collateral nodes | `nodes[]` | `AP.getCollBalance()` + `DP.getCollBalance()` per branch | open |
| FR-B05 | BOLD § Token-specific mechanisms — interest router | `branches[].interest_router` | `AP.interestRouter()` | open |
| FR-B06 | BOLD § Token-specific mechanisms — parameters | `branches[]` parameters | `BO.{CCR, MCR, SCR, BCR}()`; AddressesRegistry liquidation penalties | open |
| FR-B07 | BOLD § Token-specific mechanisms — shutdown state | `branches[].shutdown_time` | `TM.shutdownTime()`, `BO.hasBeenShutDown()` | open |
| FR-B08 | BOLD § Pool set | `pools[]`, `frozen_set` | pool discovery as for LUSD (memo §5) | open |
| FR-B09 | BOLD § Pool set — off-venue | `offvenue_share` | DET-32 over the disclosed Ethereum DEX venue set | open |
| FR-B10 | BOLD § Stress hooks — parameters | `branches[]` parameters and Stability Pool deposits | `SP.getTotalBoldDeposits()`; the FR-B06 reads | open |
| FR-B11 | BOLD § Stress hooks — H4 | `redemption_rate` | `REG.baseRate()`, `REG.getRedemptionRateWithDecay()` | open |
| FR-B12 | BOLD § Collateral-sell-side — Member 2 target | `frozen_set` | the frozen set's `member2_target` | open |
| FR-B13 | BOLD § Oracle sources | `oracle_rows[]` | `PF.fetchPrice()` simulation, `PF.lastGoodPrice()`, `PF.priceSource()`, the oracle structs, each aggregator's `latestRoundData()`, the canonical rate | open |
| FR-B14 | BOLD § Admin surface | `admin_surface[]` | `owner()` or selector absence, EIP-1967 slots and the setter-selector scan over the contract set | open |
| FR-B15 | BOLD § Audit status | `static_metadata.last_material_change_audited` | FR-B14's zero slots and absent owners | open |
