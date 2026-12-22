# Token Intake Sheet — Archetype #4 (Protocol Balance Sheet): USDS / DAI (Sky) (signed 2026-11-29 (P-13.02); FR-U23, FR-U24 and the USDT row added 2026-11-29 (P-13.06); the USDT row refreshed to Tether's 2026-09-30 attestation (P-13.08))

**Status:** signed 2026-11-29 (P-13.02) — under gate 12 (memo #4 and its 21 questions, answered by Amin: all as recommended except question 5, wording only); written straight after the gate under the kickoff's order (session log `dc55d062-ae7d-4d89-9cb8-983c023ef7f4.jsonl` line 15: "After my answer, straight through with no stop: the intake sheet (its own file), …"); points the gate did not name are decided by the design reviewer, overrulable by Amin.
**Conventions:** memo #1's markers, unchanged, and the agent-supplied marker (rubric A-58: date, value, URL, as-of, sha256). This sheet instantiates memo #4 rulings; it never restates or overrides them; a bare "memo §" in a heading the mirror parses is memo #4's. Source over docs (P-11.08): where Sky documents contradict deployed state, the model follows the chain and the page prints the conflict citing both. Inventory reads at block 26520893 (P-13.01; `out/reports/step13-S1-readback.md`); the comparands below are those reads. Ethereum mainnet only (kickoff); units on other chains are printed as supply lines, not read.

---

## USDS

**Archetype assignment:** #4, protocol balance sheet. Fit test (memo #4 §1): (i) every sleeve's debt is read from the Vat and the registry's ilks close `vat.debt()` with `vice`; (ii) more than half of Σ ilk debt has no working on-chain liquidation path (P-13.01: 95.14%; 92.25% of the non-PSM debt); (iii) every sleeve's backing is labelled under memo #1 §4.2 or is an unlisted node — passes. It fails memo #1's fit test by the majority sleeve's weight (memo #1 §1, hybrids; gate 12 question 1). **One report, two tokens** (memo #4 §1; gate 12 question 2): the page is titled USDS; DAI is a second token with its own supply line and token-level facts.

**Roots** (the only addresses this sheet fixes; everything else is resolved per run from the chainlog by key, never from a list here):

| Root | Address | Kind | Evidence |
|---|---|---|---|
| ChainLog | 0xda0ab1e0017debcd72be8599041a2aa3ba7e740f | registry of every Sky contract | `version()`, `count()`, `get(i)` |
| DAI | 0x6b175474e89094c44da98b954eedeac495271d0f | token, immutable | equals `CHANGELOG.getAddress("MCD_DAI")` |
| USDS | 0xdc035d45d973e3ec169d2276ddab16f1e407384f | token, UUPS proxy | equals `CHANGELOG.getAddress("USDS")` |
| sDAI | 0x83f20f44975d03b1b09e64809b757c47f942beea | savings wrapper, not in the chainlog: a dated analyst root (P-4.16) [ANALYST-SUPPLIED 2026-11-29: sDAI 0x83f20f44975d03b1b09e64809b757c47f942beea; confirmed by `pot()` = MCD_POT and `dai()` = DAI at block 26520893 (P-13.01); note only] | `pot()`, `dai()` |

**Contracts resolved from the chainlog each run** (key → role; the inventory-block address is printed for the spot-check, and a key that resolves elsewhere is read as found and flagged by the comparand rule below): `MCD_VAT` (the ledger), `ILK_REGISTRY` (sleeves: `list()`, `class`, `gem`, `join`), `MCD_VOW`, `MCD_KICK` (payout floor), `MCD_FLOP`, `MCD_POT`, `SUSDS`, `STUSDS`, `DAI_USDS` (converter), `MCD_JOIN_DAI`, `USDS_JOIN`, `MCD_LITE_PSM_USDC_A` (and its `pocket()`), `MCD_IAM_AUTO_LINE`, `ALLOCATOR_ROLES`, every `ALLOCATOR_*_VAULT` and `ALLOCATOR_*_BUFFER`, `LOCKSTAKE_ENGINE`, `LOCKSTAKE_SKY`, `LOCKSTAKE_CLIP`, `MCD_DOG`, `MCD_SPOT`, `MCD_JUG`, `MCD_PAUSE`, `MCD_PAUSE_PROXY`, `MCD_ADM`, `MCD_ESM`, `MCD_END`, every chainlog key ending `_MOM` (ten at block 26520893), the rate setters (`MCD_SPBEAM`, `STUSDS_RATE_SETTER`, `MCD_SBEBEAM`), every `*_ESCROW`, `USDS_OFT`.

**Reads per run**, all at `run_block`: the chainlog's entries [FIRST-RUN READ: chainlog entries]; `ILK_REGISTRY.list()` and each ilk's `class`, `gem`, `join` [FIRST-RUN READ: ilk registry]; per ilk `vat.ilks()` (Art, rate, spot, line, dust), `dog.ilks()` (clip), `spot.ilks()` (pip, mat) and the clipper's `stopped()` [FIRST-RUN READ: ilk state]; `vat.debt()`, `vat.vice()` and the identity residual [FIRST-RUN READ: ledger identity]; `vat.dai(vow)`, `vat.sin(vow)`, `MCD_KICK.khump()`, `vow.sump()`, `vow.hump()`, `MCD_FLOP.gem()` [FIRST-RUN READ: surplus buffer and backstop]; `DAI.totalSupply()`, `USDS.totalSupply()`, `Pot.Pie()` × `Pot.chi()` [FIRST-RUN READ: token supplies and Pot]; the LitePSM's `tin()`, `tout()`, `buf()`, `pocket()`, the pocket's USDC balance and the module's own DAI balance [FIRST-RUN READ: swap module state]; `MCD_IAM_AUTO_LINE.ilks()` per ilk with debt or ceiling [FIRST-RUN READ: auto-line rows]; `stUSDS.line()`, `cap()`, `totalAssets()`, `ilk()` [FIRST-RUN READ: stUSDS state]; `MCD_PAUSE.delay()`, `authority()`, `proxy()` [FIRST-RUN READ: pause]; the pause proxy's `wards` on each core contract and the DAI and USDS `wards` of the two joins, the converter and the module [FIRST-RUN READ: wards]; USDS's ERC-1967 implementation [FIRST-RUN READ: USDS implementation]; the Mom contracts' `authority()` and `owner()` [FIRST-RUN READ: Mom authorities]; `MCD_ESM.min()`, `Sum()`, `MCD_END.live()` [FIRST-RUN READ: shutdown state]; each rate setter's `tau()` and its buds from `Kiss`/`Diss` logs (POINTER) and `buds()` (VERDICT), with code at each bud [FIRST-RUN READ: rate setters and buds]; for each collateral ilk (registry class 1) with debt, its gem's balance held by its join, valued at the ilk's OSM price (`spot × mat`) for memo #4 §2's cap against the ilk's debt [FIRST-RUN READ: collateral held per join]; for each allocator vault, the label config's look-through tokens (`[[lookthrough]]`, a dated analyst list) held at its ALM proxies and SubProxy — `balanceOf`, and `convertToAssets` for an ERC-4626 — memo #4 §4's one layer down; a token not in that list is not read and stays in the unread remainder [FIRST-RUN READ: allocator holdings one layer down].

**Signed comparands** (memo #4 §8, memo #1 §13): USDS implementation 0x1923dfee706a8e78157416c29cbccfde7cdf4102 (= chainlog `USDS_IMP`); pause delay 172,800 s; pause authority (the Chief) 0x929d9a1435662357f54adcf64dcee4d6b867a6f9; pause proxy 0xbe8e3e3618f7474f8cb1d074a26affef007e98fb; DAI's ward set among those read = {`MCD_JOIN_DAI`}; every Mom contract's authority = the Chief and owner = the pause proxy (reads at block 26520893). A change of any of these is a Level-1 flag printed with both values (memo #1 §8.1 form), not an edit of this line.

**Supply (memo #4 §2):** `supply_ruled` = `vat.debt()` − `vat.dai(vow)` at `run_block` (gate 12 question 4 A), printed as four lines — `DAI.totalSupply()`, `USDS.totalSupply()`, `Pot.Pie × chi`, and internal DAI at other addresses. DAI and USDS each also print their own supply line. sUSDS, sDAI and stUSDS are supply-class lines (`totalSupply()` and `totalAssets()`), never added to `supply_ruled` (memo #2 §2 Q7).

**Own-held units (memo #4 §2)** [FIRST-RUN READ: own-held units]: the LitePSM's DAI balance; and for each allocator vault in the registry, the USDS, DAI, sUSDS, stUSDS and sDAI balances (wrappers at `convertToAssets`) at its vault, its buffer, every spender its buffer approved (`Approval` logs as POINTER; balances as VERDICT), and its SubProxy (`ALLOCATOR_ROLES.ilkAdmins(ilk)`). An address shared by two vaults is counted once: own-held units are netted per Star, a SubProxy shared by two vaults counted once against the Star's combined debt, and the Star's net amount split across its vaults pro rata to debt (implementer default). Net supply = `supply_ruled` − the module's DAI − each Star's own-held units **up to that Star's debt**; units held above a Star's debt stay in net supply and are printed as a line (gate 12, Amin's ruling).

**Bridged supply (DET-33)** [FIRST-RUN READ: escrow balances]: every chainlog `*_ESCROW` key and `USDS_OFT`, each read for DAI, USDS and sUSDS at `run_block`; all are lock-and-mint, so the units are inside `totalSupply()` and are printed per escrow. The OFT adapter's chains are printed from the documents, not read [AGENT-SUPPLIED 2026-11-29: Ethereum adapter 0x1e1D42781FC170EF9da004Fb735f56F0276d01B8 locks USDS and the Solana OFT mints; Avalanche deployed in the April 9, 2026 Executive Vote; https://developers.skyeco.com/guides/skylink/usds-ethereum-solana-bridge/; as-of NOT-STATED; sha256 5fdcdeb3ead9bfffaaba0945570c7c8104411c13e26cfd33bdc7e05c6b1c35f9].

**Sleeves and backing nodes** (memo #4 §4; sleeves by registry class and vault address, never by symbol):

| Sleeve (registry class) | Node | Memo §4 row | Label |
|---|---|---|---|
| Collateral vaults (1) | each collateral token by address (WETH, wstETH at the inventory block) | memo #1 §4.5 rows | ETH `terminal`; wstETH `terminal_other_layer` |
| WBTC | WBTC | `recurses` (custodian PoR); `disclosure_cadence` = continuous — Chainlink WBTC PoR feed (Ethereum) + BitGo transparency dashboard; `last_disclosure_date` = per-run read of the WBTC PoR feed `updatedAt` [ANALYST-SUPPLIED 2026-09-13: data.chain.link/feeds/ethereum/mainnet/wbtc-por; docs.chain.link/data-feeds/proof-of-reserve; feed 0xa81FE04086865e63E12dD3776978E49DEEa2ea4e, `description()` verified at B-9, heartbeat 86400] [FIRST-RUN READ: WBTC PoR updatedAt] |
| Lockstake (7) | SKY | memo #1 §4.5 governance-token row | `terminal`, note "Sky's own governance token" |
| USDC (swap module, class 6) | USDC | `recurses` (Circle; the pocket's balance); `disclosure_cadence` = monthly third-party attestation (Deloitte), Circle transparency page; `last_disclosure_date` = 2026-10-30 [AGENT-SUPPLIED 2026-11-28: October 2026 examination report, report dates 2026-10-23 and 2026-10-30, Deloitte & Touche LLP; https://6778953.fs1.hubspotusercontent-na1.net/hubfs/6778953/USDCAttestationReports/2026/2026%20USDC_Examination%20Report%20October%2026.pdf; as-of 2026-10-30; sha256 b6af59ec5e8b83dff32fd37c3fb273d960bbc61105a1598921030c3776c2c833] |
| Allocator vaults (5) | one node per allocator vault, keyed by vault address (memo #4 §4), at debt value net of own-held units (netted per Star, a shared SubProxy counted once, the Star's net amount split across its vaults pro rata to debt — implementer default); one layer down where its proxies' holdings are readable on mainnet, each under its own row (Maple syrupUSDC and Centrifuge JAAA the fund row; sUSDe linked to USDe's tree); readable children above the node scaled pro rata to it, the excess printed (gate 12 Q8, reviewer decision) | memo #4 §4 | per row; the unread remainder `recurses_truncated` ("allocator assets off Ethereum mainnet or at addresses this pipeline does not read; not analyzed") |
| USDT (via SparkLend spUSDT, one layer down) | USDT | `recurses` (Tether); `disclosure_cadence` = quarterly BDO attestation; `last_disclosure_date` = 2026-09-30 [AGENT-SUPPLIED 2026-11-28: "as at 30 September 2026"; https://assets.ctfassets.net/vyse88cgwfbl/7nQYtcoP9GxIUFSyro2dGK/8d0521470b9e99c8c0831019cabea4ee/ISAE_3000R_-_Opinion_Tether_International_Financial_Figure_30-09-2026.pdf; as-of 2026-09-30; sha256 65078231c56c094b7f6a4addae578f864d0ec6a528fa8507664d8e3caa4c654f] |
| … own token lent into SparkLend (spUSDS, spDAI) | the market receipt | memo #4 §4 | `recurses_truncated` ("lent to SparkLend's borrowers; their collateral not analyzed") |
| RWA vaults (3) | one node per vault with debt | memo #4 §4 | `recurses_truncated` ("off-chain loan; the borrower's assets not analyzed"), no age (DET-18) |
| Any other node | — | — | unlisted → memo #1 §8.2 quarantine rule |

**Ledger coverage (memo #4 §2, §3; gate 12 question 5 as Amin worded it):** each sleeve's backing counted up to its debt net of own-held units; ledger coverage = capped backing ÷ net supply, printed under that name, before any stress row, with the sentence "allocator and RWA positions are counted at the debt they owe, not at the value of what they hold; vault collateral counts only up to its own debt." and the reconciliation sentence "the gap between net supply and capped backing (X) is the negative surplus buffer"; a difference is printed only when it is not zero.

**Lockstake collateral — owed before stress row 3 runs (gate 12, reviewer decision; Amin: "row 3 waits for the lockstake collateral figure")** [FIRST-RUN READ: lockstake collateral]: the inventory found lsSKY `totalSupply()` and SKY held by the engine disagreeing. The figure is the ledger's own: Σ `vat.urns(LSEV2-SKY-A, urn).ink` over the engine's urns (urns from the engine's `Open` logs as POINTER, `vat.urns` as VERDICT). Amin's hint, unverified: SKY missing from the engine may be delegated out through vote-delegate contracts; the ledger's figure decides. Until this read exists and passes its spot-check, row 3 prints "not run: lockstake collateral not yet read from the ledger".

**Reference feeds (reference only, never backing, never a stress input):** Chainlink `USDS / USD` 0xfF30586cD0F29eD462364C7e81375FC0C71219b1, 8 decimals [AGENT-SUPPLIED 2026-11-29: USDS / USD on Ethereum: proxy 0xfF30586cD0F29eD462364C7e81375FC0C71219b1, heartbeat 82800 s, deviation threshold 0.3 %, decimals 8; https://reference-data-directory.vercel.app/feeds-mainnet.json; as-of NOT-STATED; sha256 00566b28c0be010b5f9d7e1d87f3ee83a343075ecda332e280405cb74aa7a93c]; Chainlink `DAI / USD` 0xAed0c38402a5d19df6E4c03F4E2DceD6e29c1ee9, 8 decimals [AGENT-SUPPLIED 2026-11-29: DAI / USD on Ethereum: proxy 0xAed0c38402a5d19df6E4c03F4E2DceD6e29c1ee9, heartbeat 3600 s, deviation threshold 0.25 %, decimals 8; https://reference-data-directory.vercel.app/feeds-mainnet.json; as-of NOT-STATED; sha256 00566b28c0be010b5f9d7e1d87f3ee83a343075ecda332e280405cb74aa7a93c] [FIRST-RUN READ: reference feed answers].

**Pool set (exit liquidity):** memo #4 §5 (memo #1 §5 whole): one exit set for both tokens; frozen set established at first run by discovery [FIRST-RUN READ: pool discovery]; pools paired with the token's own savings or staking wrapper excluded as `self_referential_wrapper`; the LitePSM is the §5.10 deterministic venue while both fees are below 2%; `member2_target` = USDC, fixed at freeze (gate 12 question 12); the off-venue share pooled over both tokens by DET-32's code as built [FIRST-RUN READ: off-venue share]. Expected: 3pool the one Curve pool; T-02 fires at Level 1 on the first run.

**Stress inputs (memo #4 §6; 19 cells; post-loss ledger coverage on the §2 basis).** Row 1, allocator loss: h in {1%, 5%, 10%} of every Star's net exposure, cells `S1-h01`, `S1-h05`, `S1-h10`, and the largest Star's net exposure lost in full, cell `S1-max`; headline `S1-h05`, the page's headline. Row 2, USDC depeg: p in {0.97, 0.93, 0.88} × LP flight {0, 30, 60}%, loss (1 − p) × (pocket + inflow up to the module's ceiling headroom), cells `S2-p97-f0` … `S2-p88-f60`; headline `S2-p93-f0`. Row 3, vault collateral crash: {−20, −35, −50, −70}% at ilk level on volatile nodes and SKY, each ilk covered only by its own collateral, liquidation capacity zero, stUSDS absorbing lockstake losses first, cells `S3-d20`, `S3-d35`, `S3-d50`, `S3-d70`; headline `S3-d50`; not run until the lockstake collateral read above exists. Row 4, exit run: X in {25%, 50%} of free float (net supply − escrowed units) in 7 days, capacity the pocket, ratio over exit depth at s = 2% on the frozen pool set (memo #4 §6 row 4), cells `S4-x25`, `S4-x50`; headline `S4-x25`.

**stock-only capacity — direction of error per mechanism** (DET-53; `bias_table[]`; memo #4 §6; no ★ rows)

| Mechanism | Token | Direction | Reason |
|---|---|---|---|
| Allocator loss on net exposure only | USDS | understates | an allocator's own holdings are netted, not shocked |
| Unborrowed spUSDS and spDAI counted as lent | USDS | understates | the idle part of the receipt is the token's own units sitting in the market, not a claim on its borrowers |
| No allocator capital ahead of the ledger | USDS | overstates | Stars may hold first-loss capital this pipeline does not read |
| Inflow to the ceiling headroom only | USDS | understates | the auto-line raises the ceiling by its gap every ttl |
| USDC-linked assets held by allocators are not shocked | USDS | understates | allocator holdings of USDC and USDC-backed receipts (spUSDC, syrupUSDC) lose value in the same depeg; row 2 shocks only the swap module's pocket and its inflow |
| Ilk-level coverage | USDS | understates | urns below their ilk's average ratio are not resolved |
| Liquidation capacity zero | USDS | overstates | live clippers recover collateral |
| Pocket treated as instantly available | USDS | overstates | the whole pocket is redeemable in the window |

**Quarantine instances (memo #4 §8):** (a) share shift over 10pp or top-3 change — L1 (T-04); (b) `supply_ruled` jump over 25%, two-branch — L1 / L3 (T-05 / T-14); (c) an ilk with non-zero debt or ceiling added — L1 (T-06), removed — L2 (T-12), wound down (ceiling already zero at the prior run, debt now zero) — L1 (T-40), a new allocator vault counting as an addition; (d) near bound at 80% — the swap module's debt ÷ its auto-line `line`, each allocator's debt ÷ its auto-line `line`, lockstake debt ÷ `stUSDS.line()`, the surplus buffer ÷ `khump` — L1 (T-07; fires on the first run on lockstake); (e) a clipper with `stopped()` > 0, "liquidations switched off on <ilk>" — L1 (new; fires on the first run); (f) a LitePSM fee at 2% or more, "swap module halted" — L1 (new); (g) ledger identity residual over 1 token — L3 (new); unlisted node under 5% / at or over 5% — L1 / L2 (T-01 / T-09); off-venue share over 25% — L1 (T-02); pool-set change at or over 10% of coverage — L2 (T-10); three-way discovery mismatch over 5% — L3 (T-13); disclosure overdue — L1 (T-29; memo #2 §4 Q11, A-28). Trigger numbers for (e)–(g) are assigned in the rubric round.

**Disclosure lines, printed on the page** (not redemption paths, not admin powers):
- *Converter:* `DAI_USDS` swaps DAI and USDS 1:1 with no fee; "No fees assessed. Fees cannot be enabled on this route in the future" [AGENT-SUPPLIED 2026-11-29: converter "Converts DAI to USDS at a fixed ratio of 1:1 and vice versa. No fees assessed. Fees cannot be enabled on this route in the future."; https://developers.skyeco.com/quick-start/protocol/token-routes/; as-of NOT-STATED; sha256 9fe1fe77fe0318b1d1a2a1d55cfee81f2e3c31b1ed892e03603b54ee609e4e27].
- *Token-level facts:* DAI is a plain contract whose only ward among those read is its join; USDS is UUPS-upgradeable by a ward, so through the pause.
- *Surplus buffer:* printed with its payout floor, the backstop's deployed state (no debt auction can start; the flop's gem is MKR) and the line "fees and savings accrued since each last on-chain update are not in the ledger figures".
- *stUSDS first loss:* "stUSDS lends USDS against SKY collateral, and you bear the first loss" [AGENT-SUPPLIED 2026-11-29: "stUSDS lends USDS against SKY collateral, and you bear the first loss."; https://docs.sky.money/legal/skybase-international/user-risks.md; as-of 2026-11-19; sha256 ef94b735e6941771ea6e082f89d3eca923dddf0b00f187d3dd8afa2231cbde2c].
- *Emergency shutdown:* possible only by a governance spell through the pause (`end.cage`); the ESM's threshold is unreachable.
- *Allocators:* each Star by its on-chain name and vault, drawing within its ceiling without a vote.
- *Interface operator's terms:* the Skybase International terms grant no redemption right and no claim on reserves [AGENT-SUPPLIED 2026-11-29: "Skybase International Terms of Use", Version 2.0; no redemption right or reserve claim on USDS/DAI is granted; "Skybase International does not control or operate any version of the Sky Protocol"; https://docs.sky.money/legal/skybase-international/terms-of-use.md; as-of 2026-09-01; sha256 8d0e17f965523bebbf8993480635f1d797abe98ad9d4a283eb2f42915c8b1e35].

**Source conflicts, printed on the page as disclosure notes (P-11.08):**

| ID | Documents say | Code or chain says | Model follows |
|---|---|---|---|
| C1 | A governance security delay of 24 hours. [AGENT-SUPPLIED 2026-11-29: spell "governance security delay of 24 hours"; https://developers.skyeco.com/guides/skylink/usds-ethereum-solana-bridge/; as-of NOT-STATED; sha256 5fdcdeb3ead9bfffaaba0945570c7c8104411c13e26cfd33bdc7e05c6b1c35f9] | `MCD_PAUSE.delay()` is 172,800 s, 48 hours (read per run; the Atlas agrees). | the chain |
| C2 | The protocol will automatically generate and sell SKY to recapitalize the system. [AGENT-SUPPLIED 2026-11-29: A.3.6 "If the USDS Stablecoin becomes undercollateralized, the Sky Protocol will automatically generate and sell SKY to recapitalize the system"; https://github.com/sky-ecosystem/next-gen-atlas/blob/9c21ea8841c8e80d082a62f021707ee4117216a4/A.3%20-%20The%20Stability%20Scope.md; as-of 2026-11-27; sha256 af1face18189d759f6f87092b9181e20263aa3fd8866004b4f1a095f01e2d390] | `vow.sump` equals `hump` (unreachable) and the flop's `gem` is MKR: no debt auction can start (read per run). | the chain |
| C3 | The Vow page describes MKR debt auctions. [AGENT-SUPPLIED 2026-11-29: Vow "dump: ... starting amount of MKR offered"; https://developers.skyeco.com/protocol/core/vow/; as-of NOT-STATED; sha256 c45604990e278e4647ba468b93f48da75453d4a15137b53459a71784aafcd3cc] | No debt auction can start (as C2). | the chain |
| C4 | No current active Arrangers. [AGENT-SUPPLIED 2026-11-29: A.3.4.3.2.1 "No current active Arrangers."; https://github.com/sky-ecosystem/next-gen-atlas/blob/9c21ea8841c8e80d082a62f021707ee4117216a4/A.3%20-%20The%20Stability%20Scope.md; as-of 2026-11-27; sha256 af1face18189d759f6f87092b9181e20263aa3fd8866004b4f1a095f01e2d390] | RWA vaults with debt and open ceilings remain in the registry (read per run). | the chain |
| C5 | The Emergency Shutdown Module is deprecated or disabled. [AGENT-SUPPLIED 2026-11-29: "The Emergency Shutdown Module ESM is currently deprecated."; https://developers.skyeco.com/archive/shutdown/emergency-shutdown/; as-of NOT-STATED; sha256 cb394353796f5e3d111b4ec02bee195f6c833d804f00452b40b2bb8da90ba031] | The ESM is still a ward of the Vat, End and Vow, with an unreachable threshold (read per run). | the chain |
| C6 | Control of the LitePSM is being transitioned to Grove. [AGENT-SUPPLIED 2026-11-29: "Control of the Lite PSM is being transitioned to Grove."; https://github.com/sky-ecosystem/next-gen-atlas/blob/9c21ea8841c8e80d082a62f021707ee4117216a4/A.3%20-%20The%20Stability%20Scope.md; as-of 2026-11-27; sha256 af1face18189d759f6f87092b9181e20263aa3fd8866004b4f1a095f01e2d390] | The module's ward is the pause proxy (read per run). | the chain |

**Oracle sources (memo §7):** vault nodes through each ilk's OSM (`spot.ilks(ilk).pip`, the OSM's one-hour delay noted); allocator and RWA nodes at debt value, "no on-chain price source; debt value"; Chainlink feeds are reference only.

**Redemption-rights (memo #4 §12) — holder paths: 1**

| Field | Path 1 — the swap module |
|---|---|
| R1 path | `module_on_chain` |
| R2 who | `anyone` |
| R3 received | USDC |
| R4 rate | `face_value` — both fees read per run; "Fees have not been activated … Fees could change in the future" [AGENT-SUPPLIED 2026-11-29: "Fees have not been activated for DAI -> USDC and USDC -> DAI. Fees could change in the future."; https://developers.skyeco.com/protocol/liquidity/litepsm/; as-of NOT-STATED; sha256 38961e1229cc74eabf8652cf25893c12748ea8bb6ebd2c393e8ed779d6ecdbc1] |
| R5 minimum | `none` |
| R6 gates | `pausable` (governance can halt through `LITE_PSM_MOM`, no delay) + `capacity_limited` |
| R7 capacity | the pocket's USDC balance, read per run |
| R8 (computed) | computed per memo #1 §12 (`enforceable_unless_paused`, with a capacity note) |
| R9 legal claim | `no_pure_protocol` — the interface operator's terms grant and limit nothing (disclosure line above) |
| R10 provenance | the module's `buyGem`, on chain |

**Admin-power surface (memo #4 §13)** — governance acts through the pause (delay read per run); Mom powers are held by the Chief's hat with no delay:

| A1 power | A2 holder | A3 signers | A4 delay | A5 veto | A6 upgradeability | A7 scope | A8 provenance |
|---|---|---|---|---|---|---|---|
| `mint` | DAO (Chief) through the pause proxy, a Vat ward | SKY holders | timelock, 1–7d | none | `proxy_upgradeable` (USDS) / `immutable` (DAI) | any ilk's debt and ceilings | FR-U13 |
| `mint` | each allocator's role holders; admin its SubProxy | not read; named in the adapter round (Follow-ups) | none | none | — | draw within its vault's ceiling | FR-U09 |
| `upgrade` | DAO (Chief) through the pause proxy, a USDS ward | SKY holders | timelock, 1–7d | none | `proxy_upgradeable` | USDS implementation | FR-U14 |
| `set_oracle` | DAO (Chief hat) through `OSM_MOM` (stop) | SKY holders | none | none | — | stop an oracle | FR-U15 |
| `set_oracle` | DAO through the pause, via Spot | SKY holders | timelock, 1–7d | none | — | a new oracle | FR-U13 |
| `seize` | a Vat ward (`grab`), through the pause | SKY holders | timelock, 1–7d | none | — | vault collateral | FR-U13 |
| `pause` | DAO (Chief hat) through `LITE_PSM_MOM` and `CLIPPER_MOM` | SKY holders | none | none | — | halt the swap module; stop liquidations | FR-U15 |
| `set_ceiling` | DAO (Chief hat) through `LINE_MOM`; the auto-line within its bounds | SKY holders | none | none | — | wipe ceilings | FR-U15 |
| `set_parameters` | the rate setters' buds (bounded; cooldown `tau`) | per bud | `tau` | none | — | rates within bounds | FR-U16 |
| `blacklist_address` | `none` | — | — | — | — | — | FR-U13 |
| `freeze_asset` | `none` | — | — | — | — | — | FR-U13 |

**Qualifier block (memo #1 §13; gate 12 question 19):** `mint` (DAO + timelock, 1–7d; allocator role holders, none), `upgrade` (USDS only, DAO + timelock, 1–7d), `set_oracle` (DAO, none; DAO + timelock, 1–7d) and `seize` (DAO + timelock, 1–7d) qualify. Non-qualifying rows: `pause`, `set_ceiling`, `set_parameters`.

**Audit status (memo §14)** — structured (DET-73; memo #4 §14 with memo #3 §14's dated-absence form):
- `audits[]` [AGENT-SUPPLIED 2026-11-29: audit listings from the Sky security-measures index and the sky-ecosystem GitHub audit folders; the converter not named ("USDS Wrappers" ChainSecurity 2024-09-04 the nearest); https://developers.skyeco.com/security/security-measures/overview/; as-of NOT-STATED; sha256 ba671bc8d2d9476d9c0618674c204d897413cc6f488d8f318bb4e4d665596390]: ChainSecurity 2024-09-30, USDS · Cantina 2024-09-26, USDS · ChainSecurity 2024-09-30, sUSDS · Cantina 2024-09-26, sUSDS · ChainSecurity 2024-07-04, LitePSM · Cantina 2024-06-26, LitePSM · ChainSecurity 2024-09-09, Allocator · ChainSecurity 2025-09-26, Lockstake · Cantina 2025-09-29, Lockstake · ChainSecurity 2026-04-10, stUSDS · ChainSecurity 2024-09-04, USDS Wrappers
- `bug_bounty` = {platform: Immunefi, max: USD 10,000,000} [AGENT-SUPPLIED 2026-11-29: Immunefi "Sky Bug Bounty", Maximum Bounty $10,000,000; live since 10 February 2022; https://immunefi.com/bug-bounty/sky/information/; as-of 2026-11-20; sha256 49d7efd9a9d4db273d6f84e302f2467b73d1fe00539c2516f1c0924ac29c06ef]
- `last_material_change_audited` = yes [AGENT-SUPPLIED 2026-11-29: recorded reading — deployed `USDS_IMP` 0x1923dfee706a8e78157416c29cbccfde7cdf4102 created at block 20663729 (2024-09-02); both USDS audits dated after it; byte identity against the audited commit not checked; https://api.etherscan.io/v2/api?chainid=1&module=contract&action=getcontractcreation&contractaddresses=0x1923dfee706a8e78157416c29cbccfde7cdf4102; as-of 2026-11-29; sha256 3e5a1f4c26ecec14462974ef291d893f9f347df2d6e946f7a1bcf6e7200f2cf1]
- `staleness_date` = 2026-11-29. Never scored.

**Audit-absence sentence (memo #4 §14; memo #3 §14's form):** no audit naming the converter located as of 2026-11-29 — pages checked: the Sky security-measures index and the sky-ecosystem GitHub audit folders.

**Counterparty enumeration (memo §14):** memo #4 §14 — each allocator by its on-chain name and vault (Spark; Grove, two vaults; Obex; Prysm; Nova; Pattern; Interval), each RWA vault with debt by its registry name, and Circle (issuer of the swap module's boxed USDC); unnamed parties printed as unnamed.

**`first_run_reads[]` (DET-75 / R-45)** — registry of every FIRST-RUN READ tag on this sheet, resolved to a concrete read. All reads at `run_block`. **CL** = 0xda0ab1e0017debcd72be8599041a2aa3ba7e740f; other contracts by chainlog key.

| tag_id | sheet_location | bundle_field_path | read_spec | status |
|---|---|---|---|---|
| FR-U01 | USDS § Reads per run | balance_sheet.chainlog[] | CL.count(), CL.get(i) for every i | open |
| FR-U02 | USDS § Reads per run | balance_sheet.ilks[] | ILK_REGISTRY.list(), class(), gem(), join() | open |
| FR-U03 | USDS § Reads per run | balance_sheet.ilk_state[] | vat.ilks(), dog.ilks(), spot.ilks(), clip.stopped() per ilk | open |
| FR-U04 | USDS § Reads per run | balance_sheet.identity | vat.debt(), vat.vice(), Σ Art × rate | open |
| FR-U05 | USDS § Reads per run | balance_sheet.buffer | vat.dai(vow), vat.sin(vow), kick.khump(), vow.sump(), vow.hump(), flop.gem() | open |
| FR-U06 | USDS § Reads per run | supply.lines[] | DAI.totalSupply(), USDS.totalSupply(), Pot.Pie() × Pot.chi() | open |
| FR-U07 | USDS § Reads per run | balance_sheet.psm | psm.tin(), tout(), buf(), pocket(), USDC.balanceOf(pocket), DAI.balanceOf(psm) | open |
| FR-U08 | USDS § Reads per run | balance_sheet.auto_line[] | MCD_IAM_AUTO_LINE.ilks(ilk) | open |
| FR-U09 | USDS § Own-held units | balance_sheet.own_held[] | buffer Approval logs (POINTER), balances and convertToAssets (VERDICT), ALLOCATOR_ROLES.ilkAdmins() | open |
| FR-U10 | USDS § Reads per run | balance_sheet.stusds | stUSDS.line(), cap(), totalAssets(), ilk() | open |
| FR-U11 | USDS § Bridged supply | supply.bridges[] | DAI, USDS, sUSDS balanceOf(escrow) per *_ESCROW and USDS_OFT | open |
| FR-U12 | USDS § Lockstake collateral | balance_sheet.lockstake_ink | engine Open logs (POINTER), Σ vat.urns(LSEV2-SKY-A, urn).ink (VERDICT) | open |
| FR-U13 | USDS § Reads per run | admin.pause | MCD_PAUSE.delay(), authority(), proxy() | open |
| FR-U14 | USDS § Reads per run | admin.usds_impl | USDS ERC-1967 implementation slot | open |
| FR-U15 | USDS § Reads per run | admin.moms[] | authority(), owner() per Mom contract | open |
| FR-U16 | USDS § Reads per run | admin.rate_setters[] | tau(); Kiss/Diss logs (POINTER), buds() (VERDICT); eth_getCode per bud | open |
| FR-U17 | USDS § Reference feeds | balance_sheet.reference_feeds[] | latestRoundData() on the two signed feeds | open |
| FR-U18 | USDS § Pool set | pools[] | pool discovery, memo #1 §5 | open |
| FR-U19 | USDS § Pool set — off-venue | offvenue_share | DET-32, both tokens pooled | open |
| FR-U20 | USDS § Reads per run | admin.wards[] | wards(PAUSE_PROXY) per core contract; DAI and USDS wards(join, converter, module) | open |
| FR-U21 | USDS § Reads per run | admin.shutdown | MCD_ESM.min(), Sum(); MCD_END.live() | open |
| FR-U22 | USDS § Sleeves and backing nodes — WBTC | balance_sheet.disclosures[] | latestRoundData().updatedAt on the WBTC PoR feed | open |
| FR-U23 | USDS § Reads per run — collateral | balance_sheet.collateral[] | gem.balanceOf(join) per class-1 ilk with debt; price spot × mat | open |
| FR-U24 | USDS § Reads per run — look-through | balance_sheet.lookthrough[] | balanceOf() of each `[[lookthrough]]` token at each allocator's ALM proxies and SubProxy; convertToAssets() for ERC-4626 | open |
