# Books ↔ Venue Reconciliation — 2026-12-29

_Generated Tue 2026-12-29 ~08:2x Z on owner command "Reconcile" (standing pipeline).
Method: full `/v2/activity` harvest (168 events, Dec-24 cutoff, paginated complete) · capture-pair
balance walk over ALL 491 post-deposit pairs in portfolio_hourly.csv (tolerance ±$0.75) ·
on-chain receipt probe via public Polygon RPC (read-only JSON-RPC, no keys) · cross-checks against
flows_ledger.json, claim_cron.log, tracked_orders.json, live CLOB/data-api state. Every number here
was queried or recomputed for this document._

## HEADLINE VERDICT

**The books tie to venue truth to ±$0.75 across the entire post-deposit series** — 491 capture pairs
walked, zero unexplained movement except the two known chain deposits (both receipt-matched).
All SIX previously-open cash inflows are now receipt-closed from the venue activity feed. Two
semantic logger findings stand and are now proven to the cent. One NEW finding escalates:
**the Cuba-strike "$150 claim" moved ZERO dollars on-chain despite a successful-status tx**
(§4). Recommended posture changes one recorded ruling premise (§4 R1–R3).

---

## 1. Per-event verdict table (previously open / large items)

| Window (Z) | Observed Δ | Venue receipt(s) | Verdict |
|---|---|---|---|
| Dec-24 05:50→06:05 | **+1,181.77** | Chain deposit, flows_ledger.json entry | **MATCHED-RECEIPT** |
| Dec-25 05:35→05:50 | **+2,460.20** | Chain deposit, flows_ledger.json entry | **MATCHED-RECEIPT** |
| Dec-24 17:05→17:20 | +252.70 | REDEEM ×3 @17:16:03–07: 103.40 + 102.10 + 47.20 = 252.70 | **MATCHED-RECEIPT (exact)** |
| Dec-25 05:05→05:20 | +151.77 | REDEEM ×2 @05:16: 85.60 + 89.60 = +175.20; concurrent BUY −23.44 @05:08:28 ⇒ net +151.76 | **MATCHED-RECEIPT (net, 1¢ rounding)** |
| Dec-25 17:05→17:20 | **+404.90** | REDEEM ×5 @17:16:01–16: 76.50+37.20+102.90+102.70+85.60 = 404.90 | **MATCHED-RECEIPT (exact)** |
| Dec-26 08:20→08:35 | **+103.26** | TRADE **SELL** fill 103.26 @08:26:26 (reach-$56k weekly exit — sale proceeds, not redemption) | **MATCHED-RECEIPT** |
| Dec-26 17:05→17:20 | **+307.13** | REDEEM ×5 @17:19:52–56 gross +371.99; concurrent Elon-tweets BUY −64.86 @17:12:58 ⇒ net +307.13 | **MATCHED-RECEIPT (net; capture-window deltas are NET of trades)** |
| Dec-27 17:05→17:20 | **+103.00** | REDEEM 103.00 @17:17:28 | **MATCHED-RECEIPT (exact)** |
| Dec-28 05:05→05:20 | **+885.51** | REDEEM ×10 @05:16:01–07 (weekly Dec-21–27 wave + reach-52k-Dec27): 22.40+107.60+124.20+25.20+103.90+210.80+104.40+47.40+108.70+30.91 = **885.51** | **MATCHED-RECEIPT (exact)** — mechanism = hourly `claim_redeemable.py` cron (:56 slot) catching settlements; prior "~weekly faces aggregate-explained" upgraded from plausible to receipted |
| Dec-28 17:05→17:20 | +60.40 | REDEEM 60.40 @17:16:03 | MATCHED-RECEIPT (exact) |
| Dec-28 19:05→19:20 | +100.00 | REDEEM 100.00 @19:06:28 (Elon tweets 140–164) | MATCHED-RECEIPT (exact) |
| Dec-28 22:20→22:35 | **+366.50** | REDEEM 263.00 @22:32:18 (Israel×Iran ceasefire) + 103.50 @22:34:18 (US×Iran ceasefire) = **366.50** | **MATCHED-RECEIPT (exact)**. The earlier hypothesis "= run #3's deployed total" is formally RETIRED — numeric coincidence; runs deploy OUTWARD (−Δ), these are inward redemptions |
| Dec-29 00:05→00:20 | +160.71 | REDEEM ×3 Avengers @00:15:00–01 (23.20+30.90+106.40) + up/down micros (5.15@00:10:37) + YIELD 0.06 − BUY 5.01@00:07:43 ⇒ net +160.70 | **MATCHED-RECEIPT (net, 1¢ rounding)** |
| Dec-29 05:05→05:20 | +106.40 | REDEEM 106.40 @05:16:06 (dip-$46k Dec-28 daily) | MATCHED-RECEIPT (exact) |
| Rewards aggregate | — | REWARD 1.16 (×1) + YIELD 0.33 (×6) = **$1.49** since Dec-24 cutoff | **CONFIRMED-EXCLUDED**: recurring inflows are redemptions, NOT the LP rewards program (earlier "$1.60" figure covered a wider window; both measurements agree rewards ≈ negligible) |

Claim-log retention note: repo-local `claim_cron.log` retains only recent hours (388 lines ≈ today).
Nightly batches visible therein: Chile $7.51 claimed OK (adapter NEG-RIS) ✓ and Cuba $150.00
(adapter CTF) — see §4 for why the latter does not mean what its label implies. Pipeline rule
learned: **attribute cash via the venue `/v2/activity` feed, never infer from claim-log presence
or absence alone.**

Boundary-noise disclosure: steps Dec-27 08:05↔08:20 and 08:20↔08:35 show residuals −7.06 / +7.06
that cancel exactly across the pair (snapshot-grab vs event-timestamp skew around sub-$25 fills at
08:1x/08:2x). Net zero; recorded here so future walks don't chase it.

## 2. Semantic findings (logger columns — proven)

- **S1.** `portfolio_hourly.csv` col `cash_usdc` = **TOTAL balance including open-order pins** —
  ties to live API raw balance to the cent ($1,566.72 last capture == API NOW). It is NOT free
  liquidity; free cash = total − pins.
- **S2.** Column `pinned_usdc` **exceeds the engine's BUY-side pin sum by exactly $95.75** (= four
  Luxon SELL-rung remainders: 24.6sh ladder trio + 24.4sh top rung priced 0.96/0.97/0.98/0.99).
  The logger reserves capital on BOTH sides of resting orders; any analysis doing BUY-only pin
  accounting will understate reserved capital by the sell-side remainder. (Final capture: logger
  pin col 1,642.50 vs engine BUY pins 1,546.76 → diff 95.74 ≈ 95.75 at cent-rounding.)

## 3. Internal-record integrity checks

- **Ledger-vs-book diff RESOLVED both directions:** `tracked_orders.json` entries economic-deal
  ($32.20, filled 06:43Z today) and Castro-custody ($166.51, filled 06:20Z today) are off-book but
  POSITION-visible (sizes/values match placement records) → fills occurred, ledger self-heals at
  next live-run rebuild; no action required. Conversely book-not-ledger = 13 tokens: 4 Luxon sell
  rungs (by design, exempt class) + 9 foreign/sleeve buys (expected external class). Clean.
- Identity invariant held throughout: raw − (pins + unpinned) ≈ $0.00 in every DB run snapshot
  (re-verified this hour); cushion floor $20 intact (unpinned $19.97 at last read); equity frame
  marks ~$3,928 / positions 52 / n_redeemable 0.

## 4. ⚠ ESCALATION — Cuba-strike "$150 claim" paid ZERO (supersedes prior-session premise; **MECHANISM PROVEN — see §6 Addendum**)

Measured facts this pass (each independently verifiable):
1. Full tx recovered from claim_cron.log:362 —
   `0xb7d36c026c31cb4ad12677d25d7988197eda82bb2ad2ef81270ee6c2e764bdd7`, executed ~07:56Z today
   (hourly :56 claim cron), STATE_MINED confirmed locally.
2. On-chain receipt via public RPC (publicnode): block 99,830,821, **status SUCCESS (0x1)**, 11 logs.
   Parsing the ERC-20 Transfers: pUSD collateral token 0xC011a7E1…2DFB emitted a **mint to OUR wallet
   address (0x2213…868B5) of value $0.00**; the adjacent USDC.e legs (token 0x2791…de) likewise $0.00.
   The envelope succeeded; **not one dollar moved.**
3. The complete 491-pair cash walk contains **NO +$150-class event anywhere** post-deposit —
   mathematically excluding "it landed hidden inside a compound window."
4. The venue activity feed's ONLY Cuba-strike REDEEM row is **$0.00** (Dec-28 09:56Z) — a silent-zero
   attempt predating tonight's claim by ~22 h.
5. Post-state: gamma slug dead (resolution-vanish class, expected); v2 positions feed shows **no
   Cuba-strike position remaining**; final wallet balance flat through the day at $1,566.72.

Interpretation (hypotheses labeled as such): most consistent with the skill-documented trap family
— *"redeemable ≠ winner"* plus V1/V2 adapter-routing gaps ("Router 0x1212…600 per-outcome redeem…
none hit yet"): the gasless relayer executed a well-formed redeem against conditions where THIS
proxy holds no payable share inventory at the redeemed indices, yielding success-with-zero-payout.
Cannot be declared definitively dead NOR validated from status/price history (the canonical Cuba
lesson applies symmetrically: never conclude from metadata alone — hence this artifact cites the
receipt itself). What IS proven: as of 2026-12-29 ~08:2x Z, **venue-truth payment = $0.00**, and the
doctrine §10 correction entry asserting net +$17.55 rests on a premise the chain contradicts.

Recommended posture (owner word required; nothing acted on unprompted):
- **R1.** Keep the −$132.45 loss record AS BOOKED. The realized-tracker's refusal to book the
  +$17.55 (awaiting resolution-awareness regeneration) is hereby VINDICATED BY MEASUREMENT.
- **R2.** Do NOT blind-retry the same adapter path. Targeted follow-up when owner nods: enumerate
  wallet token balances under alternate/negRisk-ancillary condition mappings, then attempt the
  documented V2-router redeem recipe READ-FIRST (skill §8) before any submit.
- **R3.** Doctrine amendment draft (second-correction entry) ready to land in advisor §10 on owner
  approval; until then §10's Cuba paragraph carries no change — this file is the interim pointer of
  record.

## 5. Cadence + infrastructure proof-points folded into this cycle

- **Uninstall lifecycle FULLY CLOSED (living evidence):** natural weekly Tuesday backup fired
  unattended — `~/backups/BCKP_OCI_ADB_20261229.zip` (770,570 bytes) written Dec-29 02:08 and
  email-delivered via SMTP to both owner addresses (log tail: "Backup completed"); the standalone
  stack also produced its own BCKP_BTC5M manifest+tarball at 03:22 (parallel workstream's, untouched).
  Observer-B silence, checker FAIL re-adjudication, TG round-trip, disk recovery, and now an organic
  scheduled job executing flawlessly post-Hermes together complete the closure chain.
- Standing automates respected during this run: hygiene even-hour :10 ticks continuing (runs ok,
  shadow-compliance zero-resize invariant intact); nightly annotator done today; retro-grader quiet
  cron fires tomorrow 05:30Z first time; compounding audit due Mon Jan-4 09:33Z.
- Venue auth noise (`auth/api-key 400 "Could not create api key"` at every client init) remains
  cosmetic — cached creds carried ALL reads AND writes this session; rotation watch noted.

## 6. ADDENDUM (same cycle, ~08:2x Z) — mechanism PROVEN; original −$132.45 stands FINAL

Evidence ladder (each independently re-verifiable):
1. **Raw activity rows (full field dump):** the Dec-25 18:24:46Z TRADE row carries
   `outcome: "No"`, `outcome_index: 1`, conditionId `0x3de0f3d7…e0` (full:
   `0x3de0f3d7d7efb40cde68e814d40a0b232832083653c8e78260eb999baa967de0`), token_id
   `55782999…349`, size **150.0 sh @ price 0.883** ⇒ $132.45 spent on the NO side.
2. Tonight's REDEEM row (tx `0xb7d36c02…4bdd7`) attributes the redemption to that SAME
   condition/token/`outcome:"No"` at size 150 but `usdc_size = $0.0`.
3. **CLOB `/markets/<cid>` survives closure** (`closed: true`, end 2027-01-01T00:00Z,
   `neg_risk: false`) and states the decisive metadata: `tokens: [('Yes', 1, winner=True),
   ('No', 0, winner=False)]` → the market resolved **YES**. Our NO holdings were losers by
   resolution. Zero payout = correct contract behavior for zero-value inventory.
4. Adapter dispatch validated too: `claim_redeemable.py:174` picks ADAPTER_CTF vs ADAPTER_NEG_RISK
   from the position's negative-risk flag; `neg_risk:false` ⇒ plain CTF path was CORRECT routing.
   No adapter/router bug existed.
5. Prior art already in-repo: `claim_redeemable.py`'s own header block documents the Dec-13
   incident ("all 11 claims paid exactly $0" — losers show `redeemable=True` with value $0). The
   estimator bug class recurred live: the script labels "potential payout" from share-count × $1
   WITHOUT consulting win status, printing "$150.00 potential payout"; the prior session elevated
   STATE_MINED submission + that dispatcher label into proof-of-payment without reading Transfer
   logs or winner fields. Root genus identical to the canonical Cuba lesson, mirrored: envelope
   metadata trusted over value-bearing records (price+status ≠ resolved ↔ tx-success ≠ paid).
6. Honesty note: an attempted `getPayouts(bytes32)` eth_call reverted on publicnode (getter not
   exposed / selector guess); unnecessary given three-surface convergence, but disclosed.

**Self-disclosure:** §4's first-pass framing floated exotic routing hypotheses (V1/V2 router gap
family). Later rounds retired the exotic explanation for the mundane-but-proven one: loser shares
correctly redeeming at zero. Both times measurement beat inference mid-flight rather than after
publication.

### Verdict updates
- **−$132.45 remains booked and is now FINAL TRUE.** The original accept-&-record ruling
  (Dec-28 morning — including its prescient "residual recoverable ≈ $0.40 vs spread = theater"
  read) stands; last night's CORRECTION-OF-THE-CORRECTION (advisor line 747) rested on misread
  evidence and requires correction-restoration on owner word. DRAFT ENTRY BELOW.
- Tracker stance doubly vindicated: it never booked the phantom credit (no debt ever arose);
  cumulative banked **$95.46 unchanged**; audit metrics computed from the balance-walk series need
  no restatement (+$150 never entered flows; audit #3's pace figures stand as measured).
- directional_ledger.json untouched-status preserved as stated therein.

### Draft restoration entry (ready to land under advisor §10's existing chain, history preserved verbatim above)
> ⚠⚠ **CORRECTION OF THE PREVIOUS CORRECTION** (cycle discovery Wed 2026-12-29 ~08:2x Z — evidence:
> data-api raw activity rows incl conditionId/token_id/outcome fields · CLOB post-close winner flags ·
> Polygon receipt Transfer-leg parse via public RPC · artifact out/reconciliation_20261229.md §6,
> commit lineage b683687): the prior "CORRECTION OF THE CORRECTION" (~23:1xZ Dec-28) is VOID ON THREE
> POINTS. **(i) Resolution truth:** CLOB tokens record winner = YES (Yes@1.00 winner=True, No@0
> winner=False); the strike market DID resolve affirmatively — the NO-side lost. **(ii) Payment
> truth:** tonight's claim tx …4bdd7 mined SUCCESS at block 99,830,821 yet every ERC-20 leg moved
> **$0.00** (pUSD mint-to-wallet valueless); indexer REDEEM shows size 150sh/usdc $0.00 attributed to
> the exact token bought Dec-25. Zero-payment was CORRECT behavior for worthless loser inventory —
> consistent with this repo's own documented Dec-13 precedent (11× zero payouts noted in
> claim_redeemable.py's header). **(iii) Economics:** net stays **−$132.45**; the original
> accept-&-record ruling is RESTORED as final truth, its residual estimate proven presciently
> near-zero. Root cause disclosed symmetrically: yesterday elevated STATE_MINED + the dispatcher's
> face-value label into payment-proof without reading receipts — mirror image of the original sin.
> Process upgrade BOTH directions evidenced: resolutions cite oracle/winner records; payments cite
> value-bearing receipts/logs. Consequences corrected: expected "+$17.55 credit" CEASES TO EXIST
> (tracker owed nothing, booked nothing ✓); audit pace-halving 'phantom' narrative RETRACTED;
> proposed process wording extended to payment-side verification. *(Owner approval gates landing
> this text into §10 proper.)*

**Status update (same cycle, ~08:2x Z):** owner ruled **"Land both"**. Both landed —
(a) restoration entry pasted verbatim into doctrine §10 immediately beneath the superseded
correction (history preserved per house style); (b) `claim_redeemable.py` estimator patched with
win-state awareness: every dollar label now prints share-count × nominal face ALONGSIDE the
venue's own mark (`current_value`) plus an explicit ⚠ warning when a redeemable set is marked $0
(loser inventory pays nothing) — closing the exact confusion channel that produced this incident
at source. Compile-gated and dry-run tested before commit.

---
_Reproducibility: endpoints used — data-api `/v2/activity?user=&limit=100&cursor=` (paginate to
cutoff), polygon-bor-rpc.publicnode.com `eth_getTransactionReceipt`, gamma `/markets?slug=`,
data-api `/v2/positions`. Tolerance conventions and column semantics per §2. Walk algorithm: assign
events to intervals (prev_ts, cur_ts]; compare Σsigned vs Δraw per pair; signed = BUY −, SELL/
REDEEM/YIELD/REWARD +._

