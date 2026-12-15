# Fed 3.75% Paired-Bid Ladder — pilot doc

Folded into the rewards pilot 2026-12-13 ~20:20 UTC (owner: "Add to the pilot the
Fed 3.75% one"). Sibling of the Indiana Dec-2028 ladder; both live as independent
blocks in `st["pairs"]` inside `rewards_pilot_state.json`.

> **2026-12-14 redeploy (owner):** clips removed by the owner (separate session) and
> redeployed **share-symmetric at ~$200**: 4×51 sh YES @ 0.12 + 4×51 sh NO @ 0.87
> (204 sh/side, $201.96, pair 0.99). Equal *shares* per side → completed pairs lock the
> spread with no naked side. Supersedes the 0.15/0.83 $98 + $172-topup structure below.
> Now lives in `pair_watch_state.json`, tracked by `pair_watch.py` (hourly
> order-liveness reconcile added 2026-12-14). Tool: `ladder_redeploy.py`.

## What it is
Market: "Will the Fed's upper bound reach 3.75% or lower in 2027?"
(slug `will-the-feds-upper-bound-reach-3pt75-or-lower-in-2027`,
cid `0x01950315…0000`, resolves 2028-01-01, ~383 days).
Rewards-eligible: `rate_per_day $20`, `min_size 20` sh, `max_spread 6.5¢`,
competitiveness 138 (moderate — Indiana's was 356).

## Structure (deliberately modest)
**8 resting post-only BUY clips (4×25 sh YES @ 0.15, 4×25 sh NO @ 0.83)** — pair
cost **$0.98**, $98.00 pinned. 100 potential completed pairs → +$2.00 locked
(+2.04%) plus a share of the $20/day pool while quotes sit in-band.

Why not Indiana-scale ($278): the capacity audit at deploy time showed resting buy
notional across all sleeves at $501.81 vs a $287.01 balance → **−$214.80 effective
uncommitted**. The venue does not escrow at placement (fills check balance), so this
ladder is the thinnest claim on cash — its clips fill when cash frees up (tomorrow's
~$578 redemption block is the expected top-up moment; re-size then if desired).

## Rules (inherited from the Indiana block, thresholds scaled)
- Per-block kill: MTM < −$20 → cancel remaining clips, freeze block, Telegram;
  inventory held (manual exit decision then — see Indiana doc Gap 1 discussion).
- Imbalance alarm: ≥50 sh net one side (= 2 clips) → one-shot Telegram.
- Own line in the daily ~21:00 UTC report. **Tracking owner (restructured 2026-12-13
  ~21:20 UTC, owner-approved):** `pair_watch.py` — a dedicated 5-min cron (`2-59/5`)
  that is auth-free in steady state (positions + books are public; CLOB L2 creds are
  derived only when a kill fires to cancel orders). It owns `pair_watch_state.json`
  (migrated from the pilot's `st["pairs"]`); `rewards_pilot.py` (:08/:38) now only
  READS that state for its report lines and no longer tracks the ladders itself.
  Rationale: shock response is latency-bound — the 30-min heartbeat left up to 30 min
  of one-sided bleed before a kill could react; 5-min shrinks that window 6× at zero
  auth-cost (no api-key-derive races). The structural pilot keeps its 30-min cadence
  (bookkeeping doesn't benefit from speed), and its frozen-state daily report now
  still fires (marked FROZEN) instead of going silent.
- Fills reconcile off positions v2 (ground truth); booked at clip price.

## Adverse-selection geometry (bounded, but know it)
FOMC surprises are the narrative events (8 scheduled meetings in the window):
- **Dovish surprise** (cuts → "≤3.75%" more likely): YES fair rises; NO dumpers hit
  our 0.83 bid above its new fair → worst single NO clip −$20.75, full-side worst
  −$83 before the kill line interrupts.
- **Hawkish surprise**: mirror on YES (clip worst −$3.75, side worst −$15).
Clip size caps single-event damage; the −$20 kill caps accumulation. This is the
benign cousin of the "default cluster" tails we rejected in the scan.

## Protocol note (matters at redemption/merge time)
This leg's cid carries trailing zeros and consecutive token ids (…0816/…0817) — the
signature of **Polymarket V2 protocol** (PositionManager ledger), unlike Indiana's
legacy CTF market. When it resolves (or for merge-back of completed pairs), redemption
must route through the **V2 Router `0x12121212006e4CD160D18e3f00711DA5c3372600`**
(`redeem(bytes31 conditionId, outcomeIndex, amount)`, one call per outcome) — NOT the
CTF adapters. `claim_redeemable.py` currently assumes CTF/neg-risk adapters; if this
leg ever shows up redeemable and a CTF-adapter claim mines but pays $0 and the position
persists, that's the V2 misroute — fix routing before blaming resolution.

## Success / failure criteria (pre-registered, verdict alongside the pilot's day-7)
- **Works:** ≥20 completed pairs (+$0.40 locked minimum) AND reward accrual trending
  up AND MTM ≥ −$20. Top-up sizing decision follows (capacity permitting).
- **Fails:** kill fires (−$20 MTM) with no completed pairs, OR 7 days with zero fills
  (quotes invisible/band wrong) → cancel all, shelve as "no signal in this regime".
- Attribution caveat (known): the rewards API is wallet-wide; this leg's share cannot
  be isolated — verdict uses fills + MTM + total accrual trend.

## 2026-12-15 — tiered manual breakers (owner: "D")

Owner decision after the 8h-move review: KEEP the 0.87 NO clips untouched (they are
the good side — a fill locks +$2.04/pair; raising them to chase a fill would lock the
pair at a loss), and bound the naked-YES bleed with two ALERT tiers in `pair_watch.py`
(`BREAKER` dict) sitting above the −$20 auto-kill:

- **T1, YES mid ≤ 0.07 (MTM ≈ −$10):** sell half the YES inventory at bid, cancel half
  the live NO clips (stay share-symmetric), hold the rest.
- **T2, YES mid ≤ 0.05 (MTM ≈ −$14):** sell ALL YES at bid, cancel ALL live NO clips —
  clips left behind a flat/short YES book invert the risk into a naked −$177 NO tail
  if a rally fills them.

Mechanics: thresholds on the CLOB top-of-book mid (same source as the MTM math);
one-shot per tier per block (kill_notified pattern); muted once inventory is
pair-symmetric (iy ≤ ino — a hedged book has no naked bleed); T1 suppressed if T2
crosses first (T2's recipe supersedes). Tiers NEVER cancel or rest clips themselves —
execution is an owner action per the real-money approval rule; the Telegram carries the
exact recipe. Auto-kill (−$20, cancel clips + freeze + Telegram) unchanged. Beat line
now carries `ymid` so the tiers are visible in pair_watch.log without decoding state.
