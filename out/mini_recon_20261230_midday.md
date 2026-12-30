# Mini-reconciliation — 2026-12-30 midday window (08:57 → 12:10 Z)

_Generated 2026-12-30 ~12:2x Z on owner command "Do the mini-reconciliation", following the
disclosed watch-item raised during the hunt-and-deploy tick. Instrument: run-triple snapshots
(hygiene_runs.db), capture series (portfolio_hourly.csv col1/col11), venue activity feed
(/v2/activity), all cross-checked. Every figure below measured for this document._

## VERDICT

**Window fully attributed to the cent. Zero unexplained movement.** The suspected anomaly was an
operator misattribution (instant fills read as placement commits), not ledger leakage.

## Attribution chain

| Step | Δ | Driver (venue receipt / capture confirmation) | Running raw |
|---|---|---|---|
| live probe ~08:57 Z | — | post-deposit-night state | 3,400.73 |
| → 08:58 Z | −48.88 | Abdusattorov **instant fill** 09:01:00Z (feed TRADE/BUY 48.88) | 3,351.85 = run #21 snapshot |
| → 10:10 Z | −253.89 | fills 53.87 (09:20:06Z, EU-missile leg) + 200.02 (09:35:54Z, US-invade-Cuba leg); capture step 09:35→09:50 Z prints −200.02 | 3,097.96 = run #22 snapshot |
| → 12:05 Z | −133.22 | fills 55.22 (10:54:33Z, BTC-52.5k) + 78.00 (11:37:33Z, BTC-52k-Dec30); capture steps −55.21 / −78.00 | 2,964.74/75 = run #23/#24 snapshots (1¢ rounding) |

Residual across the entire chain: **≤ $0.01** (rounding). No redeems, deposits, withdrawals,
cancels or harvests in-window (`freed_usdc`=0, `n_cancelled`=0 on every run; feed shows only the
five TRADE/BUY fills above).

## Structural findings (semantics, now proven from three independent surfaces)

1. **Logger col1 `cash_usdc` = collateral TOTAL (free + locked-for-unfilled-orders)**; col11
   `pinned_usdc` = remaining lock value K; free = col1 − col11, invariant under fills and
   cancellations respectively. Run-table triples satisfy raw = pin + unpinned to ±$0.01 at #21–#24.
2. **Placements move K, never raw** (capture 10:20 Z: pin +93.62 with col1 flat = run #22's deploy).
3. **Fills are the sole collateral reducer**: locked USDC converts to position shares and leaves the
   collateral bucket; hence raw steps match fill sums to the cent. Cancels would restore raw
   (none occurred in-window).
4. Consequence: the earlier-night statement attributing the −48.88 dip to a "placement commit" was
   WRONG — it was the Abdusattorov order's instant fill printing one minute after submission.
   Disclosed here as the correction of record; no numeric surface ever depended on it.

## CORRECTION OF RECORD (same day ~13:2xZ, second-resolution walk commissioned by owner: "the jump ... break it down in its components")

The first-pass attribution above ("terminal kink = mark-to-market drift") was WRONG at capture-step
resolution. The finer algebra splits the visible 08:50→09:05 Z kink (+39.39 on the PnL line) as:

| Component | Amount | PnL effect |
|---|---|---|
| Deposit leg-2 (ledger-subtracted) | +1,741.00 cash | 0.00 (excluded by design) |
| Abdusattorov instant fill: cash out / shares in at px | −48.88 cash, +48.88 mark | ~0.00 (buy-at-touch neutrality) |
| Revaluation of PRE-EXISTING holdings in-step | −1.02 | −1.02 |
| **Unresolved external credit, provenance open** | **+40.42 cash, persistent across captures** | **+40.42** |
| Net kink | | **+39.39** |

Supporting measurements: cash column 1,619.31 (08:50 Z) → 3,351.85 (09:05 Z) = +1,732.54, versus
leg-2 minus fill = +1,692.12 expected ⇒ +40.42 residual; marks 4,023.05 → 4,070.91 = +47.86 of which
≈ +48.88 is the new share lot ⇒ existing-holdings drift −1.02. The credit is ABSENT from the venue
activity feed AND from all three collateral-contract chain scans (pUSD / USDC.e / native-USDC,
zero-error chunked probes) yet persists unaltered at 09:20 Z ⇒ internal-bookkeeping class, same
evidence tier as the deposits themselves (owner-stated/measured, verification-pending).

Ripple consequence disclosed: today's green daily bar (+43..+45) is majority that same +40.42 credit,
so the bar OVERSTATES realized performance by roughly that amount until the credit is classified.
Proposal awaiting owner word: extend the flows_ledger kind taxonomy with an `unidentified_credit`
class (panel-3 excludes it from performance automatically, same mechanism as deposits) rather than
leaving performance inflated silently; provenance hunt continues (exchange/bridge rebate inquiry
to owner included). Cadence-idempotency footnote below stands unchanged.

## DEPOSIT AUDIT SINCE YESTERDAY + TWO-BRANCH RESOLUTION OF THE +40.42 (owner directive: "trace them to the cent ... keep investigating until you find it")

Credits received since 2026-12-29 00:00 Z, audited one by one:

| Credit | Measured | Traced to the cent? | Source evidence tier |
|---|---|---|---|
| Leg-1 $100.00 (~08:4x Z Dec-30) | capture 1,519.31 → 1,619.31 | **YES, exact** | owner-stated split; capture-confirmed; chain-invisible class (see below) |
| Leg-2 (stated $1,741.00) | see branch analysis | **PENDING one datum** | owner-stated split; capture-implied variants below |
| Claim/redeem batches | none nonzero since Dec-29 (claim_cron.log retention; zero-batch lines since) | cleared | repo log |
| LP rewards / yield | none new (yield ledger last Dec-25 $1.16; pilot accruals $0) | cleared | ledger + state file |
| Overnight settles (Dec-29 wave) | feed-matched to the cent in the morning reconciliation | cleared | activity feed |

**Chain-path finding applying to TODAY'S ENTIRE DEPOSIT BATCH:** unlike Dec-24/25 deposits (which
carried `mint(bridge)` on-chain receipts), neither leg-1 nor leg-2 produces any public Transfer or
mint event to the wallet on pUSD / USDC.e / native-USDC (zero-error chunked scans over the covering
blocks). Today's capital therefore arrived through the same internal/consolidated path class the
+40.42 belongs to — which means chain probes CANNOT discriminate between the two surviving
explanations for the kink. They differ ONLY in which party's number is authoritative:

- **BRANCH A — owner's split exact ($100 + $1,741 = $1,841):** then a genuine **+40.42 third credit**
  exists (platform/internal, provenance open). Consequence: flows_ledger gains an `unidentified_credit`
  class entry; today's green bar overstates performance by ~$40.42 until classified; hunt continues
  (escalation available: full-block log sweep of 08:50–08:57 Z).
- **BRANCH B — capture math exact, memory approximate (leg-2 actually $1,781.42; batch total $1,881.42):**
  then **NO ghost exists at all**: observed cash step +1,732.54 = 1,781.42 − 48.88 fill EXACTLY, probe
  3,400.73 = 1,619.31 + 1,781.42 EXACTLY. The "+40.42" was never magic money — it was the ledger
  entry carrying the owner-recalled rounded figure instead of the measured one, under-subtracting by
  $40.42 and thereby inflating today's bar. Fix = amend leg-2 to the measured $1,781.42 (and batch
  total to $1,881.42), restoring cent-traceability with zero unexplained residuals anywhere.
  ← **CONFIRMED** by owner ~13:5xZ ("I can confirm that the second leg was 1781.42").

**RESOLVED (~13:5xZ):** owner confirmed leg-2 = **$1,781.42**; Branch B holds and the requested
discriminating datum became moot — no external or unidentified credit ever existed. The apparent
+$40.42 was this ledger carrying the recalled rounded figure instead of the measured one,
under-subtracting the PnL basis by exactly that amount. Ledger amended to the measured figure same
cycle (verification-pending flags retired on owner confirmation); batch total for 2026-12-30 =
**$1,881.42**, superseding the verbally-stated $1,841. Final cent-trace: 1,519.31 →(+100.00)→
1,619.31 →(+1,781.42)→ 3,400.73 →(fill −48.88)→ 3,351.85 = run #21 snapshot; later fills tie
capture steps to the cent. On-screen consequences: the 08:50→09:05 kink recomputes to a pure
≈−$1.02 revaluation drag and today's daily bar shrinks from +45 to ~+$3 — the inflated
"performance" reading was entirely the rounding slip. Money did not appear magically; in the end,
none had.

Both branches agree on everything already reported: deposits labeled-excluded on panel 3, fills
neutral, placements raw-inert, walk identities intact. The only contested quantity is who owns the
number 1,741-vs-1,781.42 — and money indeed does not appear magically; in one branch it never left
the account unexplained at all.

## Cadence safety note

The 12:10 Z automatic tick ran immediately after the manually commanded 12:05 tick and changed
**nothing** (placed 0, cancelled 0, identical triple) — engine state-scanning makes back-to-back
ticks idempotent in practice; the adjacency caused no duplicate deployment.
