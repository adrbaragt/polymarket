# PILOT_TEACHINGS.md — teaching points of the rewards pilot (Dec 11–14, 2026)

Companion to `REWARDS_PILOT_INDIANA.md` / `REWARDS_PILOT_FED.md` and the Amendment-2
doctrine (`pmkt_high_vel_movement_advisor.md`). Every point below is grounded in an event
that actually happened in the pilot's log/state/git record; figures are as booked at
2026-12-14 06:30 UTC. Written for the owner on request ("teaching points of this pilot");
keep appending as new events earn new lessons — a lesson without an incident is not a
teaching point.

Pilot total P&L at time of writing: **−$39.43** = realized −$39.30 (structural −$22.23,
dominated by the Suez −$23.50 liquidation; dead-weather carved −$17.07) + open inventory
at bid −$0.13 (Chile +$0.38, Tokyo −$0.48, Tel Aviv −$0.02). Pair ladders: $0.00 P&L,
zero fills. Rewards deliberately excluded (wallet-wide, unattributable per market —
activity API gives REWARD rows no token_id/condition_id).

---

## A. Risk governance

**1. A kill barrier is only as good as the population it measures.**
Kill #1 (2026-12-13 00:08, −$23.47 < −$20) fired on a *weather* leg (Tel Aviv marked
0.36 → 0.225) contaminating a *structural* verdict. The repair was not a looser number —
it was carve-out (`cf0e6a9`): separate ledgers (`realized` vs `dead_realized`), separate
populations, one barrier per question. General rule: before tuning a trigger, audit
whether the thing it measures is the thing you meant to measure. Symmetric discipline:
carve-outs may never be used to *hide* the measured population's losses.

**2. Tight beats loose — cheap, early, reversible stopping.**
Both kills fired small (−$20, then −$4) and cost little to obey. A loose barrier lets an
experiment bleed before anyone notices; a tight one converts "the machine kept trading"
into "the machine stopped and told me." The barrier freezes *new* risk — it never forces
liquidation into a bad tape (inventory decisions stay human: see the Suez exit, decision
#9 below).

**3. An unfreeze must ship a new rule, not just flip a flag.**
Every unfreeze in the log came with a permanent mechanism: favorite-only selection
(mid ≥ 0.70, `1f036eb`), maker exit ladders (bid+1¢, ≤1/hour re-post, never re-entry),
dead carve-out, the $0 self-funding barrier (`cf0e6a9`). An unfreeze without a rule
change re-runs the same experiment into the same wall.

**4. Freeze ≠ silence.**
The frozen-silence fix (`132fea1`) exists because "is anything still running?" is the
worst question to have during an incident. An observable frozen state (daily report
marked FROZEN, with reason) turns the pause into data instead of a dark period. First
live run: 2026-12-14 21:00 UTC report.

## B. Resolution mechanics — where money actually died

**5. The data lag is the risk.**
Suez resolved on IMF PortWatch: ~8-day publication lag, preliminary counts restated
upward as late AIS arrives, ~50% of the container fleet transits dark (AIS off). For
most of its life the market traded on a number that did not exist yet (verified against
the ArcGIS feed: newest published Suez day was Dec 6 while the window ran Dec 7–13). The
book gapped 0.81 → 0.09 overnight — no graceful exit existed, only a 90%-of-cost one.
Doctrine: **never hold inventory through a data-lag resolution; quote neighbors, never
sit on the threshold the whole distribution resolves onto.**

**6. Knife-edge thresholds convert continuous risk into binary risk.**
The sibling ladder (290+ @ 96¢, 300+ @ 9¢, 310+ @ 1¢) showed ~87% of probability mass
inside a 9-ship band — one threshold market absorbed the entire outcome while its
neighbors kept sane books. 300 ships = 42.9/day against a prior week of 46.3/day: a line
drawn inside the week-to-week noise band is not a forecast, it's a coin flip with "300"
printed on it.

**7. Adverse selection is real and it has a price tag.**
Mid-band weather legs measured −9..−20 per 100 sh at 3–7d horizons (FLB calibration,
2,451 resolved election markets, `11cf1e6`) — the favorite-only rule exists because that
measurement, not vibes, is what killed Tel Aviv.

## C. Marks vs money

**8. Marks are opinions; bids are money; air is the difference.**
Suez carried a $16.30 "mark" — a gap artifact, the mean of 0.09 bids and stale 0.91 asks
— against $2.93 of real bids. Portfolio-wide air (mark − cashable-at-best-bid) is now
logged hourly (`portfolio_hourly.py`, `mark_air_usdc` + per-leg `air_usdc`, R3 in
`common_requests.md`). Reading rule: stable air = healthy; **air widening while the mark
is flat = the book is gapping ahead of the mark** — the Suez early-warning signature,
visible as a time series.

**9. Spread anatomy: a gap is a vacuum, not an opportunity.**
The 82¢ Suez spread existed because quoting the middle was pure adverse selection (blind
input, $56 book depth, no rewards subsidy) — and best bid + best ask summed to exactly
$1.00, so completing a pair there nets zero. Contrast the Indiana/Fed ladders whose bids
sum to 0.98: *that* 2¢ gap plus the rewards subsidy is what pays someone to stand in the
middle. Stand in the middle only where the subsidy covers it.

## D. System design

**10. Speed belongs where latency binds.**
Pair-ladder shock response (fixed resting bids lifted one-sided in a repricing) moved to
the 5-min auth-free `pair_watch.py`; bookkeeping (structural pilot) stayed at 30-min.
Shorten cadence only where money can move *between* cycles — and pay for it only where
the steady state needs no auth (public positions/books; L2 creds only on kill). Same
principle as de-collided cron minutes and staggered api-key derives.

**11. Single-owner state, backstopped by deploy files.**
The ladder-tracking split (`132fea1`): the watcher owns `pair_watch_state.json`; deploy
files merge order ids in as a backstop (fed_topup clips propagate even if a state edit
misses). Two writers to one state file = two sources of wrong; duplicate alarms/kills are
a design bug, not a nuisance.

**12. Attribution is infrastructure, not luck.**
Three incidents forced this: the unattributable $15.03 Zero A.D. buy (21:51 Dec 13, not
in any sleeve's state), the venue-side-vanished Indiana YES clip (zero fills, `get_order`
null, no position ever), and the 1537→1508 portfolio question that could only be
half-decomposed (−$13.39 Suez booking vs −$15.5 mark drift). Hence per-position captures
(R3), RECON-GAP warnings, and the standing rule that fills are booked from on-chain
truth, never from order-lifecycle assumptions (Tokyo double-book, `9968614`).

## E. The honest meta-point

**The experiment hasn't been tested yet.** Everything above is scar tissue from the
*plumbing* — kills, carves, gaps, attribution. The actual hypothesis (rewards subsidy +
locked-pair spread > adverse selection on resting bids) had **zero fills** three days in:
no clip on either ladder had lifted (Indiana 8 clips @ 0.31/0.67; Fed 24 clips @
0.15/0.83, $449 pinned). The day-7 verdict (2026-12-18) will be the first data point the
experiment itself has produced — and if fills stay at zero, the correct verdict is
"untestable: redeploy or shrink," not "no edge." A market-making thesis cannot be graded
from resting orders.

---

## Open decisions at time of writing (owner's, not the engine's)

1. Unfreeze barrier: structural P&L ≈ −$21.8 after the Suez booking re-kills instantly
   at the −$0 barrier; needs a carve-out for the owner-directed liquidation (weather-leg
   precedent) or an explicit reset absorbing −$23.50 as sunk.
2. Orphan 36 sh @ 0.96 resting order (never tracked in state) — cleanup candidate.
3. Catalyst-day fast mode for scheduled events (BoE Dec 17) — proposed, deferred by owner
   ("leave it at this for the time being").
4. Chile leg resolves at the Dec-15 ~21:00 UTC statement (7.5 sh @ 0.870, marked 0.92).
