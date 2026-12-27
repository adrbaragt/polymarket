# Ladder-collector store — strategy analysis pass (2026-12-27)

Instrument: `ladder/data/ladders.db` (485M) — exact simultaneous top-of-book snapshots of
price-ladder events + extended families, every 5 min (crypto) / hourly (families), since
Dec-12 22:37 UTC; **1.69M snapshots, 4,395 legs, 391 events, 85.3% two-sided; 1,630 closed
legs carry mechanical ground-truth labels** (crypto 1,498, temps 132; other families'
resolutions begin Jan). Read-only analysis; no orders placed for this pass.

## Findings (ground-truth graded, 15 days, calm regime BTC 44–56k)

**A. Calibration at T−24h ±4h (n=636 resolved legs):**

| final-24h bid band | n | mean bid | realized win% | edge vs price |
|---|---|---|---|---|
| <0.50 | 394 | 0.050 | 3.8% | −1.2pp (correctly priced losers) |
| 0.50–0.80 | 31 | 0.622 | 64.5% | +2.3pp |
| 0.80–0.90 | 13 | 0.836 | **100%** | +16.4pp |
| 0.90–0.95 | 5 | 0.934 | **100%** | +6.6pp |
| 0.95–0.97 | 13 | 0.960 | **100%** | +4.0pp |
| 0.97–0.99 | 21 | 0.981 | **100%** | +1.9pp |
| ≥0.99 | 159 | 0.996 | **100%** | +0.4pp |

Zero losses at T−24h in every band ≥0.80 (n=211). Wilson upper bound on the loss rate from
211 zeros ≈ 1.7% — honest floor on per-leg risk even with perfect data.

**B. At T−48h (n=564):** all ≥0.90 bands still 100% (n≈146); **first losses appear at
0.80–0.90 (93.3%, 1/15)**. Loss onset migrates inward as the horizon shortens — the
danger zone is wide-and-far, not late-and-high.

**C. Convergence paths:** winners drift 0.855 (T−48h) → 0.87 (T−24h) → 0.904 (T−6..12h);
losers sit at 0.05–0.08 from T−48h — **losses are identifiable early and cheaply**. Books
effectively stop updating ~6h before resolved_at (no 0–6h segment exists): the observable
late window ends there. Implication: chasing converged ≥0.99 legs pays ~0.4%; the calibrating
edge (+2..+16pp) lives in the 0.90–0.97 zone 12–48h out.

**D. Ladder inversions — INCONCLUSIVE by design failure.** Raw pair-monotonicity tests
(178k pairs prefix-grouped: 8.3%; event-grouped consecutive-run sample: 18.7%, median 6.3¢,
99% persisting 5-min) are dominated by a semantic artifact: mixed-direction "hit $X" events
put crash-targets and spike-targets in one event, where single-direction monotonicity is
invalid. 99% persistence proves structural mis-modeling, not persistent arb. Clean re-measure
requires template classification (per-template direction + term) before any RV claim.

**E. Implementation constraints:** ticks 0.001 (1,629 open legs) / 0.01 (1,202);
`min_order_size` metadata is EMPTY venue-side (real mins unknown — treat conservatively);
neg-risk = 1,544 of 2,831 open legs (bracket-consistency trades possible on those).

**F. Spreads (two-sided, since Dec-20):** crypto **1.09¢** mean over 610k snaps; temps 2.08¢;
tweets 1.40¢; treasury 5.47¢; straits 9.17¢; quakes 8.68¢; stocks **21.43¢**; volcanoes 31.37¢.
Crypto is the liquidity anchor; wide-spread families compensate for adverse-selection risk.

**G. Addressable surface NOW:** 2,652 open legs with fresh two-sided books; only **76** sit
with latest bid in the 0.85–0.98 band. Supply, not strategy quality, is the binding constraint
— consistent with the recurring zero-candidate hygiene cycles.

## Strategies ranked (implementable, doctrine-compatible)

**S1. Late-window high-certainty carry (validated core-engine refinement).** The A/B tables
grade the existing doctrine with ground truth instead of marks: entries 0.90–0.98 inside
12–28h-to-resolution were 100% in-sample. Yield math: enter 0.95–0.97, hold ≤24h ⇒ 3–4%
gross per cycle; with fill-rate discounts (queue economics unmeasurable from top-of-book-only
data — assume 30–60%), adverse selection on late wicks, and idle cycles: **0.5–1.2%/day gross
on deployed capital; 0.2–0.5%/day book-wide** including parked stretches. Matches the §9
baseline — now evidence-backed. Changes needed: none structurally; focus hunt preference on
the 0.90–0.97 × 12–48h cell.

**S2. Entry-timing tilt.** Shift preference from converged ≥0.99 chasers (~0.4%/cycle) toward
0.90–0.97 entries 12–48h out (+2..+16pp measured edge). Estimated uplift **+0.1–0.3%/day on
deployed capital**. The fat-tail phase-in (half-size 0.90–0.95) stays until the zone earns
graduation — n is small (18 legs) but the evidence now points its way.

**S3. Horizon-aware danger gate (negative filter).** Encode B's gradient: horizon >24h ⇒
require bid ≥0.95; horizon >48h ⇒ require ≥0.97 or skip; never enter <0.90 beyond 24h.
Yield-neutral, removes the observed loss-onset zone. Implementable as one hunt-gate line.

**S4. Staged family expansion — temps first.** 132 resolved temp legs exist NOW (mechanical
obs-station resolution, 2.08¢ spreads): grade calibration on them next; if the crypto pattern
replicates, a small temps sleeve adds **~0.1–0.3%/day book-wide**. Stocks/tweets/straits:
labels don't exist yet (began Dec 26); re-grade after 2–4 weeks of resolutions. Stocks' 21¢
spread is compensation, not free money.

**S5. Inversion RV — PARKED.** Not proposed until D's measurement is rebuilt with
template-aware semantics (direction + term per template). Do not act on 8–18% raw rates.

## %/day bottom line

| Component | Estimate | Confidence |
|---|---|---|
| Core carry (S1+S2) | 0.5–1.2%/day deployed; 0.2–0.5%/day book-wide | Medium-high (n=211 zero-loss cell, 1 regime) |
| Danger gate (S3) | tail protection, yield-neutral | Medium |
| Temps sleeve (S4, if graded clean) | +0.1–0.3%/day book-wide | Low-medium (grading pending) |
| Inversions (S5) | unquantified — parked | N/A |

Hard caveats: 15-day calm regime cannot bound tail loss frequency under vol spikes; zero fees
assumed (§9 snapshot caveat); top-of-book-only ⇒ fill rates are assumptions, not measurements;
last ~6h pre-resolution unobservable; 5-min cadence blind to intra-candle repricing (the
host's Binance reference feed enables the planned latency study — future work).

## Next measurement steps (ranked)
1. Grade the 132 resolved temps legs (calibration table like A/B) — decides S4 pilot.
2. Rebuild inversion measurement with template classification — revives or kills S5.
3. Fill-rate study: does the venue expose order-history/trades endpoints deep enough to model
   maker queue position? (If yes, S1's 30–60% fill assumption becomes measurable.)
4. Latency study: Binance-move → book-repricing half-life per strike distance (README's E2/E6b).
5. Extend ground-truth harvesting: auto-grade every newly resolved leg into the A/B tables
   (rolling calibration dashboard) — turns the store from archive into instrument.

---

## Step 1 executed — temps grading (2026-12-27, read-only SQL on ladders.db)

**Inventory:** 132 closed/resolved temps legs (+1,045 open) across 107 city-daily events; ALL
resolutions landed Dec-27 11:15–16:26 UTC (dailies resolve daily ⇒ ~130 fresh ground-truth
labels/day). Family coverage begins Dec-26 08:28 — **the dataset is ~1.5 days old**.

**Findings:**
- **Two-sided book coverage: 51.4%** (vs crypto 85.3%) — half of temp snapshots have no
  two-sided quote; maker programs capped accordingly.
- **Loser anatomy at T−48..24h: all 14 losers ≤0.006 bid.** Winner anatomy: all 12 winners
  ≥0.99 (mean 0.998). **Zero legs observed anywhere in the 0.10–0.90 band at that horizon** —
  forecast-certainty collapses the brackets almost immediately.
- Observable horizon reach for resolved legs: max ~32h before resolution (avg 28.8h, n=26 legs
  with bid data) — T-48h cells are empty purely from data age, not absence of signal.
- T-24h cell (n=12, ≥0.99 band): 100% win, edge +0.2pp ≈ 0.2% gross per cycle — below the
  2.08¢ mean spread. Maker economics dead on arrival.

**VERDICT: do NOT pilot a temps carry sleeve.** The crypto S1 pattern does not replicate — not
because temps are risky, but because **there is no yield zone**: by any observable horizon the
brackets are already pinned at ~0.99/~0.01. Carry needs mispriced uncertainty; temps pricing
removes it faster than we can capture it.

**Open question deferred (data-age bound):** whether bracket dispersion exists further out
(T−48…96h) where forecasts are still uncertain. If it does, the exploitable strategy there is a
*directional forecast-edge* class — NOT convergent carry — requiring an owner ruling, its own
grading framework, and reconciliation with the R6 weather-family stance. Re-grade when family
depth passes ~7 days (~900 fresh labels); the daily cadence makes this cheap.

**Instrument validated:** mechanical ground truth → decisive verdict in minutes. That is what the
collector was built for; the same pipeline should auto-grade every newly resolved leg (next-step
#5) so sleeves get evidence gates instead of anecdotes.
