# Token Intake Sheet — Archetype #3 (Reserve-Backed, Attestation-Verified): USDtb (signed 2026-11-29 (P-12.02))

**Status:** signed 2026-11-29 (P-12.02) — under gate 10 (memo #3 and its 15 questions, answered by Amin); points the gate did not name are decided by the design reviewer, overrulable by Amin.
**Conventions:** memo #1's markers, unchanged, and the agent-supplied marker (rubric A-58: date, value, URL, as-of, sha256). This sheet instantiates memo #3 rulings; it never restates or overrides them; a bare "memo §" in a heading the mirror parses is memo #3's. Source over docs (P-11.08): where issuer documents contradict the verified deployed code, the model follows the code and the page prints the conflict citing both. Addresses below were confirmed by reads at block 26517190 (`out/reports/step12-U1-readback.md`) unless stated.

---

## USDtb

**Archetype assignment:** #3, reserve-backed, attestation-verified. Fit test (memo #3 §1): mint and burn authority is nameable (the deployed token's MINTER_BURNER_ROLE); reserves and redeemable supply are published monthly with an independent examination; no on-chain liquidation path and no derivative hedge book — passes. It fails memo #1's fit test at third-party collateral with a liquidation path and memo #2's at its definition.

**Contracts to read:**

| Contract | Address | Etherscan name | Pointer | Evidence |
|---|---|---|---|---|
| USDtb (proxy) | 0xc139190f447e929f090edeb554d95abb8b18ac1c | `TransparentUpgradeableProxy` | signed USDe sheet; examination Schedule I | `name()`, `symbol()`, `totalSupply()` |
| Implementation | 0x9d6d77a21702b9afcf924983fbfb84aaaae79589 | `AnchorageTokenUSDtb` | EIP-1967 implementation slot | verified source |
| ProxyAdmin | 0x3c405f68d5c6ece868e5646cac926679839acd68 | `ProxyAdmin` | EIP-1967 admin slot | `owner()` |
| USDtbOFTAdapter | 0xc708b6887db46005da033501f8aebee72d191a5d | `USDtbOFTAdapter` | LayerZero metadata; holder list | `token()` = USDtb |
| USDtbMinting (retired) | 0xa3ddbf92077b850e29c4805df0a2459ae048416a | `USDtbMinting` | issuer-era key addresses | `hasRole(MINTER_BURNER_ROLE)` = false |
| PSM (Ethena's venue) | 0x73e35c5c35a274e34ade6eb13cc7f62aee323728 | `PSM` | docs.ethena.fi key addresses | `asset()` = USDtb |

**Reads per run**, all at `run_block`: `totalSupply()` [FIRST-RUN READ: USDtb totalSupply]; EIP-1967 implementation and admin slots [FIRST-RUN READ: implementation and admin slots]; `ProxyAdmin.owner()` and `owner()` [FIRST-RUN READ: upgrade authority and owner]; role holders for DEFAULT_ADMIN, MINTER_BURNER_ROLE, BLOCKLISTER_ROLE, PAUSER_ROLE — `RoleGranted`/`RoleRevoked` as POINTER, `hasRole` as VERDICT [FIRST-RUN READ: role holders]; `paused()` [FIRST-RUN READ: pause state]; blocked addresses as one count [FIRST-RUN READ: blocked-address count]; code at every role holder [FIRST-RUN READ: holder account types]; `hasRole(MINTER_BURNER_ROLE, USDtbMinting)` [FIRST-RUN READ: retired minting contract role].

**Signed comparands** (memo #3 §8 (g), (h)): implementation 0x9d6d77a21702b9afcf924983fbfb84aaaae79589; DEFAULT_ADMIN 0xd93826bb299765c87d13aeba2a7e5d9b27a03956; MINTER_BURNER 0x364366a7164fb518eafaa42af0c86eddab78e6f3; BLOCKLISTER 0x8875b3fc7a66d48cdc1cba611a66b3a5ecd75d23; PAUSER 0xc2a24919afb2328bab581dd7748e94906e480812 (reads at block 26517190). A change of the implementation or of any of these four holders is a quarantine event, not an edit of this line.

**Supply (memo #3 §2):** `supply_ruled` = USDtb `totalSupply()` at `run_block`. Issuance on Solana is native, not bridged, and is printed at its examined figure as not read by this pipeline.

**Bridged supply (DET-33)** [FIRST-RUN READ: adapter balance]:

| Bridge | Address | Type | Source |
|---|---|---|---|
| USDtbOFTAdapter (LayerZero, Ethereum side) | 0xc708b6887db46005da033501f8aebee72d191a5d | `lock_and_mint` | [AGENT-SUPPLIED 2026-11-28: ethereum OFT_ADAPTER 0xc708b6887db46005da033501f8aebee72d191a5d (inner 0xc139190f447e929f090edeb554d95abb8b18ac1c); https://metadata.layerzero-api.com/v1/metadata/experiment/ofts/list?symbols=USDtb; as-of NOT-STATED; sha256 6d354fa4b8ceab57dce19f79992eed5485e65b0cb87561a7baf928429e770212] |

**Latest examination (memo #3 §2)** — the backing. One row per keyed value; each is read from the examination, never re-valued. Examiner Deloitte & Touche LLP, AICPA attestation standards, "2025 Criteria for Stablecoin Reporting" [AGENT-SUPPLIED 2026-11-28: "Deloitte & Touche LLP"; examination under attestation standards established by the AICPA; criteria "2025 Criteria for Stablecoin Reporting: Specific to Asset-Backed Fiat-Pegged Tokens"; https://learn.anchorage.com/09.30.26_USDtb-Stablecoin-Attestation-Report-signed.pdf; as-of 2026-09-30; sha256 11225e1c5994cd6ef65098c721a7aa8b6f564e9f395a5d1bc468b8405b6bb99f].

| Key | Value | Source |
|---|---|---|
| as_of | 2026-09-30T23:59:59Z | [AGENT-SUPPLIED 2026-11-28: "as of September 30, 2026, at 11:59:59 PM Coordinated Universal Time"; https://learn.anchorage.com/09.30.26_USDtb-Stablecoin-Attestation-Report-signed.pdf; as-of 2026-09-30; sha256 11225e1c5994cd6ef65098c721a7aa8b6f564e9f395a5d1bc468b8405b6bb99f] |
| signed | 2026-10-26 | [AGENT-SUPPLIED 2026-11-28: accountant report and CEO, CFO, Head of Accounting signatures dated October 26, 2026; https://learn.anchorage.com/09.30.26_USDtb-Stablecoin-Attestation-Report-signed.pdf; as-of 2026-09-30; sha256 11225e1c5994cd6ef65098c721a7aa8b6f564e9f395a5d1bc468b8405b6bb99f] |
| tokens_ethereum | 496571142 | [AGENT-SUPPLIED 2026-11-28: redeemable tokens outstanding, Ethereum 496,571,142; https://learn.anchorage.com/09.30.26_USDtb-Stablecoin-Attestation-Report-signed.pdf; as-of 2026-09-30; sha256 11225e1c5994cd6ef65098c721a7aa8b6f564e9f395a5d1bc468b8405b6bb99f] |
| tokens_solana | 40916626 | [AGENT-SUPPLIED 2026-11-28: redeemable tokens outstanding, Solana 40,916,626; https://learn.anchorage.com/09.30.26_USDtb-Stablecoin-Attestation-Report-signed.pdf; as-of 2026-09-30; sha256 11225e1c5994cd6ef65098c721a7aa8b6f564e9f395a5d1bc468b8405b6bb99f] |
| tokens_total | 537487768 | [AGENT-SUPPLIED 2026-11-28: redeemable tokens outstanding 537,487,768; nonredeemable "-"; https://learn.anchorage.com/09.30.26_USDtb-Stablecoin-Attestation-Report-signed.pdf; as-of 2026-09-30; sha256 11225e1c5994cd6ef65098c721a7aa8b6f564e9f395a5d1bc468b8405b6bb99f] |
| line_cash | 5705161 | [AGENT-SUPPLIED 2026-11-28: Cash $5,705,161 (demand deposits at FDIC-insured institutions, United States); https://learn.anchorage.com/09.30.26_USDtb-Stablecoin-Attestation-Report-signed.pdf; as-of 2026-09-30; sha256 11225e1c5994cd6ef65098c721a7aa8b6f564e9f395a5d1bc468b8405b6bb99f] |
| cash_uninsured | 5455161 | [AGENT-SUPPLIED 2026-11-28: uninsured $5,455,161; https://learn.anchorage.com/09.30.26_USDtb-Stablecoin-Attestation-Report-signed.pdf; as-of 2026-09-30; sha256 11225e1c5994cd6ef65098c721a7aa8b6f564e9f395a5d1bc468b8405b6bb99f] |
| line_buidl | 532696711 | [AGENT-SUPPLIED 2026-11-28: BUIDL, at fair value $532,696,711; no other asset line; https://learn.anchorage.com/09.30.26_USDtb-Stablecoin-Attestation-Report-signed.pdf; as-of 2026-09-30; sha256 11225e1c5994cd6ef65098c721a7aa8b6f564e9f395a5d1bc468b8405b6bb99f] |
| reserves_total | 538401872 | [AGENT-SUPPLIED 2026-11-28: total reserves $538,401,872; https://learn.anchorage.com/09.30.26_USDtb-Stablecoin-Attestation-Report-signed.pdf; as-of 2026-09-30; sha256 11225e1c5994cd6ef65098c721a7aa8b6f564e9f395a5d1bc468b8405b6bb99f] |
| surplus | 914104 | [AGENT-SUPPLIED 2026-11-28: Surplus (Deficit) $914,104; https://learn.anchorage.com/09.30.26_USDtb-Stablecoin-Attestation-Report-signed.pdf; as-of 2026-09-30; sha256 11225e1c5994cd6ef65098c721a7aa8b6f564e9f395a5d1bc468b8405b6bb99f] |
| buidl_solana | 231923254 | [AGENT-SUPPLIED 2026-11-28: BUIDL on Solana $231,923,254; https://learn.anchorage.com/09.30.26_USDtb-Stablecoin-Attestation-Report-signed.pdf; as-of 2026-09-30; sha256 11225e1c5994cd6ef65098c721a7aa8b6f564e9f395a5d1bc468b8405b6bb99f] |
| buidl_bsc | 111424958 | [AGENT-SUPPLIED 2026-11-28: BUIDL on BSC $111,424,958; https://learn.anchorage.com/09.30.26_USDtb-Stablecoin-Attestation-Report-signed.pdf; as-of 2026-09-30; sha256 11225e1c5994cd6ef65098c721a7aa8b6f564e9f395a5d1bc468b8405b6bb99f] |
| buidl_avalanche | 43837472 | [AGENT-SUPPLIED 2026-11-28: BUIDL on Avalanche $43,837,472; https://learn.anchorage.com/09.30.26_USDtb-Stablecoin-Attestation-Report-signed.pdf; as-of 2026-09-30; sha256 11225e1c5994cd6ef65098c721a7aa8b6f564e9f395a5d1bc468b8405b6bb99f] |
| buidl_aptos | 145511027 | [AGENT-SUPPLIED 2026-11-28: BUIDL on Aptos $145,511,027; no Ethereum BUIDL line; https://learn.anchorage.com/09.30.26_USDtb-Stablecoin-Attestation-Report-signed.pdf; as-of 2026-09-30; sha256 11225e1c5994cd6ef65098c721a7aa8b6f564e9f395a5d1bc468b8405b6bb99f] |

**Backing nodes** (memo #3 §4.5; tree weight from these two alone; keyed by category plus the examination reference):

| Node | Memo §4.5 row | Label |
|---|---|---|
| Cash (demand deposits) | Cash (demand deposits) | `recurses` (to the examination; deposit banks unnamed; node class stable); `disclosure_cadence` = monthly; `last_disclosure_date` = 2026-09-30 [AGENT-SUPPLIED 2026-11-28: examination as of 2026-09-30, signed 2026-10-26; https://learn.anchorage.com/09.30.26_USDtb-Stablecoin-Attestation-Report-signed.pdf; as-of 2026-09-30; sha256 11225e1c5994cd6ef65098c721a7aa8b6f564e9f395a5d1bc468b8405b6bb99f] |
| Tokenized fund shares (BUIDL) | Tokenized fund shares (BUIDL) | `recurses_truncated` ("the fund's off-chain holdings, not analyzed"; node class stable); `disclosure_cadence` = monthly; `last_disclosure_date` = 2026-09-30 [AGENT-SUPPLIED 2026-11-28: "BlackRock USD Institutional Digital Liquidity Fund (BUIDL)", fair value based on the daily fund NAV, redeemable at NAV through Securitize daily; https://learn.anchorage.com/09.30.26_USDtb-Stablecoin-Attestation-Report-signed.pdf; as-of 2026-09-30; sha256 11225e1c5994cd6ef65098c721a7aa8b6f564e9f395a5d1bc468b8405b6bb99f] |
| Any other asset line | — | unlisted → memo #1 §8.2 quarantine rule |

**As-of supply check (memo #3 §2):** the as-of block is the last block whose timestamp is at or before the examination's `as_of` second; `totalSupply()` there is compared with `tokens_ethereum` [FIRST-RUN READ: as-of block and supply].

**Row 1 reference point (memo #3 §6):** the largest 7-day (50,400-block) fall of `totalSupply()` over the 2,628,000 blocks to `run_block`, from mint and burn events [FIRST-RUN READ: trailing 7-day supply fall].

**Reference feed (memo #3 §4; reference only, never backing, never a stress input):** Chainlink `USDtb / USD` 0x66704dad467a7ca508b3be15865d9b9f3e186c90, 8 decimals [AGENT-SUPPLIED 2026-11-28: price feed USDtb / USD, proxy 0x66704DAD467A7cA508B3be15865D9B9F3E186c90; no Proof of Reserve feed matched; https://reference-data-directory.vercel.app/feeds-mainnet.json; as-of NOT-STATED; sha256 00566b28c0be010b5f9d7e1d87f3ee83a343075ecda332e280405cb74aa7a93c] [FIRST-RUN READ: reference feed answer].

**Pool set (exit liquidity):** memo #3 §5 (memo #1 §5 whole). `member2_target` = none: no Member 2 in this family. Frozen set established at first run by discovery [FIRST-RUN READ: pool discovery]; the off-venue share is read per run [FIRST-RUN READ: off-venue share]. Expected: one Curve USDtb/USDC pool above the floor.

**Stress inputs (memo #3 §6; 10 cells).** Row 1, redemption closed: free float = `totalSupply` − adapter balance; X in {25%, 50%} × LP flight {0, 30, 60}%; metric = X × free float ÷ exit depth at s = 2%; headline X = 25%, flight 0; cells `S1-x25-f0`, `S1-x25-f30`, `S1-x25-f60`, `S1-x50-f0`, `S1-x50-f30`, `S1-x50-f60`. Row 2, bank loss: (`reserves_total` − `cash_uninsured`) ÷ `tokens_total`; cell `S2-bank`. Row 3, fund NAV loss: (`reserves_total` − h × `line_buidl`) ÷ `tokens_total`, h in {0.5%, 1%, 3%}, headline h = 1%; cells `S3-h050`, `S3-h100`, `S3-h300`; break-even haircut = `surplus` ÷ `line_buidl`.

**stock-only capacity — direction of error per mechanism** (DET-53; `bias_table[]`; memo #3 §6; no ★ rows)

| Mechanism | Token | Direction | Reason |
|---|---|---|---|
| Issuer redemption set to zero | USDtb | overstates | on-chain burns show the issuer has processed large redemptions |
| Whole exit assumed to hit mainnet Curve | USDtb | overstates | lending markets, other venues and over-the-counter exits are not modeled |
| Supply on other chains left out of the exit | USDtb | understates | its holders draw on the same reserve and issuer |
| Bank loss | USDtb | n/a | a balance-sheet write-down |
| Fund NAV loss | USDtb | n/a | a balance-sheet write-down |

**Quarantine instances (memo #3 §8):** (a) share shift over 10pp or top-3 change — L1 (T-04); (b) supply jump over 25%, two-branch — L1 / L3 (T-05 / T-14); (c) a chain added to the examination's supply schedule — L1 (T-06), removed — L2 (T-12); signed chain list: Ethereum, Solana; (d) near bound, reserve ratio below 100.10% — L1 (T-07); (e) as-of supply gap above 1 token — L1 (T-32); (f) keyed-value identity failure, zero tolerance — L3 (T-33); (g) implementation differs from the signed comparand — L2 (T-34); (h) a control-role holder differs from the signed comparand — L1 (T-35).

**Disclosure lines, printed on the page** (not redemption paths, not admin powers):
- *Retired minting contract:* USDtbMinting 0xa3ddbf92077b850e29c4805df0a2459ae048416a holds no MINTER_BURNER_ROLE and its redeem calls a function the token rejects.
- *Third-party swap module:* PSM 0x73e35c5c35a274e34ade6eb13cc7f62aee323728, a whitelisted-address swap between USDtb and listed collateral, documented by Ethena; not an issuer redemption path.
- *Legacy roles:* the deployed code marks the minter-contract and blacklist-manager roles deprecated; both are still granted and gate no function [AGENT-SUPPLIED 2026-11-28: legacy minter-contract, blacklist-manager, whitelist roles and transfer state marked DEPRECATED; https://eth.blockscout.com/api/v2/smart-contracts/0x9D6d77a21702b9AFcF924983fbFB84AAAAe79589; as-of NOT-STATED; sha256 862f8cdfd93218fd026909a8794e127def15945f6e3d243a0beb4e51cc0ab8aa].
- *Held at Ethena's addresses* (gate 10 addition; no stress input): the share of `totalSupply()` held, summed, at the Ethereum addresses below, each read at `run_block` [FIRST-RUN READ: balances at Ethena addresses].

**Ethena addresses** (a cross-reference, not a list of this sheet's own): the Reserve Fund and EthenaMinting V2 rows of `intake-sheet-usde.md`'s contracts table and the Ethereum row of its dated attestation wallet table, resolved at run time from that sheet; Solana wallets not read.

**Source conflicts, printed on the page as disclosure notes (P-11.08):**

| ID | Documents say | Code, chain or examination says | Model follows |
|---|---|---|---|
| C1 | The project site offers a direct on-chain mint and redeem mechanism available around the clock, managed by Ethena Labs. [AGENT-SUPPLIED 2026-11-28: "Unique direct mint and redeem mechanism that exists onchain & available on-demand for mint and redeem access 24/7"; "Created and managed by the Ethena Labs team"; https://usdtb.money/; as-of NOT-STATED; sha256 95196a6c67063ce0504d7a588a7e5f3ddb6644c723fe4ffaec724778a582444e] | Only a MINTER_BURNER_ROLE holder mints and burns; the old minting contract holds no such role. [AGENT-SUPPLIED 2026-11-28: MINTER_BURNER mints and burns; https://eth.blockscout.com/api/v2/smart-contracts/0x9D6d77a21702b9AFcF924983fbFB84AAAAe79589; as-of NOT-STATED; sha256 862f8cdfd93218fd026909a8794e127def15945f6e3d243a0beb4e51cc0ab8aa] | the code |
| C2 | The older minting documentation describes per-block mint and redeem limits. [AGENT-SUPPLIED 2026-11-28: per-asset and global max mint and redeem per block that the admin can adjust; https://web.archive.org/web/20251007144642id_/https://docs.usdtb.money/usdtb-minting; as-of NOT-STATED; sha256 6e740c467dbcf5de97b39baa89df6cd0b0b22d2f6cec5cd89bf73a92aa712d28] | The deployed token's `mint` has no limit of any kind. [AGENT-SUPPLIED 2026-11-28: mint(to, amount), MINTER_BURNER only, no limit and no collateral argument; https://eth.blockscout.com/api/v2/smart-contracts/0x9D6d77a21702b9AFcF924983fbFB84AAAAe79589; as-of NOT-STATED; sha256 862f8cdfd93218fd026909a8794e127def15945f6e3d243a0beb4e51cc0ab8aa] | the code |
| C3 | The bounty scope lists USDtbMinting.sol as an asset in scope. [AGENT-SUPPLIED 2026-11-28: USDtbMinting.sol 0xa3DDBf92077b850E29C4805Df0a2459Ae048416a; https://immunefi.com/bug-bounty/ethena/scope/; as-of 2026-11-24; sha256 173cfae220dfc1cc4cbce47099ffcba9aec29a75d6d57a6f7131f1a416794335] | That contract does not hold MINTER_BURNER_ROLE. [AGENT-SUPPLIED 2026-11-28: hasRole(MINTER_BURNER_ROLE, 0xa3DDBf92077b850E29C4805Df0a2459Ae048416a) false at block 26517157; https://ethereum-rpc.publicnode.com; as-of 2026-11-28; sha256 7949a3c174a6f1d503a6595bb9b6bde4d2a1667e1e0ba12302dbb53d3f499d1c] | the chain |
| C4 | The terms describe freezing or seizing where legal process requires or the issuer determines a violation. [AGENT-SUPPLIED 2026-11-28: "may freeze, block, seize, or otherwise restrict Covered Stablecoins where required by court orders ... or where ADB determines that a transfer violates, or is likely to violate, applicable law or regulation"; https://www.anchorage.com/anchorage-digital-bank-n-a-covered-stablecoin-terms; as-of 2025-10-13; sha256 e5521e1b372ed358894b3316063a01017c17c34461dc0e4e7c9cfda125ae0a8f] | `burn(from, amount)` carries no condition: the role holder can destroy any address's balance without its approval. [AGENT-SUPPLIED 2026-11-28: burn(from, amount), MINTER_BURNER only, no allowance, allowed from blocked accounts; https://eth.blockscout.com/api/v2/smart-contracts/0x9D6d77a21702b9AFcF924983fbFB84AAAAe79589; as-of NOT-STATED; sha256 862f8cdfd93218fd026909a8794e127def15945f6e3d243a0beb4e51cc0ab8aa] | the code |
| C5 | Bridged versions are not authorised or supported and cannot be redeemed. [AGENT-SUPPLIED 2026-11-28: "Such versions are not issued, authorized, or supported by ADB, cannot be redeemed with ADB"; https://www.anchorage.com/anchorage-digital-bank-n-a-covered-stablecoin-terms; as-of 2025-10-13; sha256 e5521e1b372ed358894b3316063a01017c17c34461dc0e4e7c9cfda125ae0a8f] | A LayerZero adapter on Ethereum is deployed and holds USDtb. [AGENT-SUPPLIED 2026-11-28: block 26517157: the adapter 0xc708b6887db46005da033501f8aebee72d191a5d holds a non-zero USDtb balance; https://ethereum-rpc.publicnode.com; as-of 2026-11-28; sha256 7949a3c174a6f1d503a6595bb9b6bde4d2a1667e1e0ba12302dbb53d3f499d1c] | the chain |
| C6 | The protocol documentation lists a BUIDL custody address on Ethereum and Polygon. [AGENT-SUPPLIED 2026-11-28: BUIDL custody 0x2004F7f7B600d962170d7f28114Cc123c5e98451 (Ethereum, Avalanche, Polygon, BNB); https://web.archive.org/web/20260807153412id_/https://docs.usdtb.money/llms-full.txt; as-of NOT-STATED; sha256 80bd0c7ebd3f5be80d7706450caeadbf9ac11d2b52ad3e123499c699dd45a0dc] | The 30 September examination reports BUIDL on Solana, BSC, Avalanche and Aptos only. [AGENT-SUPPLIED 2026-11-28: BUIDL by chain: Solana, BSC, Avalanche, Aptos; no Ethereum or Polygon line; https://learn.anchorage.com/09.30.26_USDtb-Stablecoin-Attestation-Report-signed.pdf; as-of 2026-09-30; sha256 11225e1c5994cd6ef65098c721a7aa8b6f564e9f395a5d1bc468b8405b6bb99f] | the examination |
| C7 | The protocol documentation says the backing is held alongside a stablecoin reserve. [AGENT-SUPPLIED 2026-11-28: backing is tokenized treasury products "alongside a stablecoin reserve"; https://web.archive.org/web/20260807153412id_/https://docs.usdtb.money/llms-full.txt; as-of NOT-STATED; sha256 80bd0c7ebd3f5be80d7706450caeadbf9ac11d2b52ad3e123499c699dd45a0dc] | The 30 September examination shows cash and BUIDL only. [AGENT-SUPPLIED 2026-11-28: Cash $5,705,161 and BUIDL $532,696,711; no other asset line; https://learn.anchorage.com/09.30.26_USDtb-Stablecoin-Attestation-Report-signed.pdf; as-of 2026-09-30; sha256 11225e1c5994cd6ef65098c721a7aa8b6f564e9f395a5d1bc468b8405b6bb99f] | the examination |
| C8 | LayerZero metadata and the older documentation give one Solana token address. [AGENT-SUPPLIED 2026-11-28: "ethereum" OFT_ADAPTER entry and Solana OFT 39DrizvVVntnUhKkyy7Nu8v1YDySA1y4R1uBnv4U7zYy; https://metadata.layerzero-api.com/v1/metadata/experiment/ofts/list?symbols=USDtb; as-of NOT-STATED; sha256 6d354fa4b8ceab57dce19f79992eed5485e65b0cb87561a7baf928429e770212] | The examination's supply schedule names a different Solana token address. [AGENT-SUPPLIED 2026-11-28: Solana 8yXrtJ54jZtE84xEBzTESKuegjcAkAuDrdAhRd8i8n3T; https://learn.anchorage.com/09.30.26_USDtb-Stablecoin-Attestation-Report-signed.pdf; as-of 2026-09-30; sha256 11225e1c5994cd6ef65098c721a7aa8b6f564e9f395a5d1bc468b8405b6bb99f] | the examination |
| C9 | The documentation cites three private audits and a contest of USDtb's code. [AGENT-SUPPLIED 2026-11-28: "3 full private audits from leading auditors Pashov Audit Group, Quantstamp, and Cyfrin"; an additional Code4rena contest; https://web.archive.org/web/20260807153412id_/https://docs.usdtb.money/llms-full.txt; as-of NOT-STATED; sha256 80bd0c7ebd3f5be80d7706450caeadbf9ac11d2b52ad3e123499c699dd45a0dc] | The deployed implementation is a different contract, AnchorageTokenUSDtb, installed 2025-10-13. [AGENT-SUPPLIED 2026-11-28: verified contract name AnchorageTokenUSDtb; https://eth.blockscout.com/api/v2/smart-contracts/0x9D6d77a21702b9AFcF924983fbFB84AAAAe79589; as-of NOT-STATED; sha256 862f8cdfd93218fd026909a8794e127def15945f6e3d243a0beb4e51cc0ab8aa] | the code |
| C11 | The project site's live feed shows the BUIDL position at one address and no bank cash. [AGENT-SUPPLIED 2026-11-28: supply 340504643.5461826; BUIDL 338770261.96000004 at 0x2004F7f7B600d962170d7f28114Cc123c5e98451; no bank-cash field; https://usdtb.money/api/transparency/backing-and-supply/current; as-of 2026-11-28; sha256 d540356b21a74b4ad0fef2129eb79d29fbda48b8f4eb6237930213c34651a2ab] | The 30 September examination shows bank cash, and BUIDL on four chains. [AGENT-SUPPLIED 2026-11-28: Cash $5,705,161; BUIDL on Solana, BSC, Avalanche and Aptos; https://learn.anchorage.com/09.30.26_USDtb-Stablecoin-Attestation-Report-signed.pdf; as-of 2026-09-30; sha256 11225e1c5994cd6ef65098c721a7aa8b6f564e9f395a5d1bc468b8405b6bb99f] | the examination |

**Oracle sources (memo §7):** none — no protocol price enters backing; examined values are used as examined, as of the examination's `as_of` second.

**Redemption-rights (memo #3 §12) — holder paths: 1**

| Field | Path 1 — issuer redemption |
|---|---|
| R1 path | `issuer_offchain` |
| R2 who | `whitelisted` [AGENT-SUPPLIED 2026-11-28: "ADB redeems Covered Stablecoins exclusively from Clients. ADB does not redeem Covered Stablecoins from Non-Clients."; https://www.anchorage.com/anchorage-digital-bank-n-a-covered-stablecoin-terms; as-of 2025-10-13; sha256 e5521e1b372ed358894b3316063a01017c17c34461dc0e4e7c9cfda125ae0a8f] |
| R3 received | US dollars |
| R4 rate | `face_value` — par, net of any applicable fees; none charged [AGENT-SUPPLIED 2026-11-28: "No Covered Stablecoin Service Fees are charged in connection with USDtb."; https://www.anchorage.com/anchorage-digital-bank-n-a-covered-stablecoin-service-fee-schedule; as-of 2026-08-25; sha256 0d66617f515231ca6407328fbc29fdfb5379c835c550553104be1b57a2b61794] |
| R5 minimum | `none` — no minimum in the published terms; the account agreement is not public |
| R6 gates | `pausable` [AGENT-SUPPLIED 2026-11-28: "ADB may refuse, suspend, or limit any redemption request in its discretion"; https://www.anchorage.com/anchorage-digital-bank-n-a-covered-stablecoin-terms; as-of 2025-10-13; sha256 e5521e1b372ed358894b3316063a01017c17c34461dc0e4e7c9cfda125ae0a8f] |
| R7 capacity | `unbounded` — no capacity figure published |
| R8 (computed) | computed per memo #1 §12 |
| R9 legal claim | `disclaimed` [AGENT-SUPPLIED 2026-11-28: "Non-Clients have no contractual relationship with ADB under these Terms and no enforceable rights against ADB in respect of Covered Stablecoins, except as may arise under applicable law."; https://www.anchorage.com/anchorage-digital-bank-n-a-covered-stablecoin-terms; as-of 2025-10-13; sha256 e5521e1b372ed358894b3316063a01017c17c34461dc0e4e7c9cfda125ae0a8f] |
| R10 provenance | Anchorage Digital Bank covered-stablecoin terms, effective 2025-10-13 [AGENT-SUPPLIED 2026-11-28: terms effective 2025-10-13; https://www.anchorage.com/anchorage-digital-bank-n-a-covered-stablecoin-terms; as-of 2025-10-13; sha256 e5521e1b372ed358894b3316063a01017c17c34461dc0e4e7c9cfda125ae0a8f] |

**Admin-power surface (memo #3 §13)** — holders by address and type; every holder below has no contract code, printed "address with no contract code; key custody not disclosed"; no on-chain delay:

| A1 power | A2 holder | A3 signers | A4 delay | A5 veto | A6 upgradeability | A7 scope | A8 provenance |
|---|---|---|---|---|---|---|---|
| `mint` | MINTER_BURNER holder 0x3643…e6f3 | — | none | none | `upgradeable` | no limit, no collateral argument | FR-T04 |
| `seize` | MINTER_BURNER holder 0x3643…e6f3 (`burn(from, amount)`) | — | none | none | `upgradeable` | any address's balance | FR-T04 |
| `upgrade` | ProxyAdmin owner 0xd938…3956 | — | none | none | `upgradeable` | token implementation | FR-T03 |
| `set_parameters` | DEFAULT_ADMIN 0xd938…3956 (role grants and revokes) | — | none | none | `upgradeable` | can grant the mint role | FR-T04 |
| `pause` | PAUSER 0xc2a2…0812 | — | none | none | `upgradeable` | transfers, mint, burn | FR-T04 |
| `blacklist_address` | BLOCKLISTER 0x8875…5d23 | — | none | none | `upgradeable` | block and unblock addresses | FR-T04 |
| `set_ceiling` | `none` — no mint limit exists | — | — | — | `upgradeable` | — | FR-T04 |
| `set_oracle` | `none` | — | — | — | `upgradeable` | — | FR-T04 |
| `freeze_asset` | `none` | — | — | — | `upgradeable` | — | FR-T04 |

**Qualifier block (memo #3 §13):** `mint`, `seize`, `upgrade` and `set_parameters` qualify; none has an on-chain delay. Banner sentence: "backing held by the issuer outside Ethereum; no reserve asset is readable on Ethereum; on-chain keys shown below".

**Audit status (memo §14)** — structured (DET-73; memo #3 §14):
- `audits[]` [AGENT-SUPPLIED 2026-11-28: four audit reports of the 2024 Ethena UStb code: Pashov, Quantstamp, Cyfrin, Code4rena; https://web.archive.org/web/20260807153412id_/https://docs.usdtb.money/llms-full.txt; as-of NOT-STATED; sha256 80bd0c7ebd3f5be80d7706450caeadbf9ac11d2b52ad3e123499c699dd45a0dc]: Pashov 2024-10-20, 2024 Ethena UStb token and minting code · Quantstamp 2024-10-25, 2024 Ethena UStb token and minting code · Cyfrin 2024-10-31, 2024 Ethena UStb token and minting code · Code4rena 2024-12-02, 2024 Ethena UStb contest (public)
- `bug_bounty` = {platform: Immunefi (Ethena's program, which lists the token), max: USD 3,000,000} [AGENT-SUPPLIED 2026-11-28: Immunefi, Ethena program, "Maximum Bounty $3,000,000", "Live Since 04 April 2024"; https://immunefi.com/bug-bounty/ethena/information/; as-of 2026-11-24; sha256 8f99a51f23dd4d5b119fadb9abe19020f65d4bbe56c7b620b53fb09f97ce01af]
- `last_material_change_audited` = no [AGENT-SUPPLIED 2026-11-28: no audit of the deployed implementation located as of 2026-11-28; pages checked: the Ethena audits page, the archived USDtb documentation, the Anchorage attestation, transparency and terms pages, two web searches; https://docs.ethena.fi/resources/audits.md; as-of NOT-STATED; sha256 8e7c70691a03c53df6d45fd07adc30e2f7dffc4e9a2233d0a26192ab696bed2a]
- `staleness_date` = 2026-11-28. Never scored.

**Audit-absence sentence (gate 10, question 15; printed in this form, never "unaudited"):** no audit of the deployed implementation located as of 2026-11-28 — pages checked: the Ethena audits page, the archived USDtb documentation, Anchorage's attestation, transparency and terms pages, and two web searches.

**Counterparty enumeration (memo §14):** memo #3 §14, amounts from the 2026-09-30 examination — Anchorage Digital Bank N.A. (issuer, trustee of the reserve trust, self-custodian of the BUIDL position, $532,696,711); BlackRock USD Institutional Digital Liquidity Fund (BUIDL, $532,696,711 at fair value); Securitize, LLC (the fund's transfer agent); unnamed FDIC-insured banks (cash $5,705,161, of which uninsured $5,455,161).

**`first_run_reads[]` (DET-75 / R-45)** — registry of every FIRST-RUN READ tag on this sheet, resolved to a concrete read. All reads at `run_block` except FR-T11's as-of read (memo #3 §2). **TKN** = 0xc139190f447e929f090edeb554d95abb8b18ac1c.

| tag_id | sheet_location | bundle_field_path | read_spec | status |
|---|---|---|---|---|
| FR-T01 | USDtb § Reads per run | supply.total_supply | TKN.totalSupply() | open |
| FR-T02 | USDtb § Reads per run | reserve.proxy.slots | EIP-1967 implementation and admin slots of TKN | open |
| FR-T03 | USDtb § Reads per run | reserve.proxy.owner | ProxyAdmin.owner(), TKN.owner() | open |
| FR-T04 | USDtb § Reads per run | reserve.roles[] | RoleGranted / RoleRevoked logs, then hasRole() | open |
| FR-T05 | USDtb § Reads per run | reserve.paused | TKN.paused() | open |
| FR-T06 | USDtb § Reads per run | reserve.blocked_count | BLACKLISTED_ROLE grants less revocations, each confirmed by hasRole() | open |
| FR-T07 | USDtb § Reads per run | reserve.holder_types[] | eth_getCode per role holder | open |
| FR-T08 | USDtb § Reads per run | reserve.old_minting_has_role | TKN.hasRole(MINTER_BURNER_ROLE, USDtbMinting) | open |
| FR-T09 | USDtb § Bridged supply | supply.bridges[] | TKN.balanceOf(adapter) | open |
| FR-T10 | USDtb § Reference feed | reserve.reference_feed | latestRoundData() on the signed feed | open |
| FR-T11 | USDtb § As-of supply check | reserve.as_of | block timestamps at and after the as-of block; TKN.totalSupply() at the as-of block | open |
| FR-T12 | USDtb § Row 1 reference point | reserve.supply_fall_7d | mint and burn Transfer logs over 2,628,000 blocks | open |
| FR-T13 | USDtb § Pool set | pools[] | pool discovery, memo #1 §5 | open |
| FR-T14 | USDtb § Pool set — off-venue | offvenue_share | DET-32 over the disclosed Ethereum DEX venue set | open |
| FR-T15 | USDtb § Disclosure lines — Ethena | reserve.ethena_holdings[] | TKN.balanceOf() per listed address | open |
