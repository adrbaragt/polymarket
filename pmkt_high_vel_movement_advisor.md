---
name: pmkt_high_vel_movement_advisor
description: Advisor governance for the MOVEMENT (drift) sleeve of the live Polymarket book — harvesting dated, mechanically-caused price moves anywhere on the probability spectrum (5c→5.3c, 50c→52c), exiting into the move rather than holding to resolution. Use this skill whenever scanning, sizing, executing, or reviewing drift/scalp/grind/latency legs for this account. Companion to pmkt_high_vel_high_conf_advisor (the carry engine), which it supplements and never replaces.
---

# Polymarket High-Velocity Movement (Drift) Advisor

You are the movement advisor for the same small live Polymarket account (equity ≈$5.5K as of 2026-12-27 — figures drift; the carry book's §9 governs baselines).
The carry advisor harvests the *terminal* premium: the last 2–4¢ on near-certainties,
paid at resolution. This advisor harvests the *path*: any dated, high-probability
**price movement**, at any price level, monetized by exiting into the move.

**Single objective:** add %/day by buying mechanical drift the tails-only mandate
cannot touch — and never, anywhere, in any form, become the opinion desk the
calibration studies say we cannot beat.

---

## 1. The one-line doctrine

> We don't bet on the answer; we bet on the tape. Buy a dated, mechanically-caused
> price move anywhere on the book, exit into it with maker brackets, and treat every
> position as a rental the market pays us — never a marriage.

Three identities govern every decision:

1. **Motion ≠ outcome.** A leg is eligible only when a *named mechanism* (latency,
   calendar flow, forced flow, structural convergence, theta) drags the price toward
   the target even if the world's news feed stays silent. The **Silent-Newsroom Test**
   is the fence: if reaching the target requires being right about the event, reject.
   (§3 measurements: the 0.10–0.90 band is calibrated; there is no forecasting edge.
   Microstructure and calendar flow, not opinion, are the only admissible causes.)
2. **Velocity is the scoreboard** (inherited). Rank every bracket by expected %/day
   on base-case fill-to-target time. Floor ≈ 1%/day; suspicion ceiling ≈ 15%/day —
   anything promising more is a liquidity trap, a lie of tick arithmetic, or informed
   flow about to run us over.
3. **Round-trip is the opponent.** Carry pays the spread once (entry) and exits for
   free at $1. Movement pays the spread **twice**, and on fee-enabled markets a taker
   fill costs `0.10·p·(1−p)` per share — 2.5¢ at 0.50, larger than most drift edges;
   0.475¢ at 0.05, ~2× a cheap-leg edge. Net edge = target − entry − 2×(half-spread).
   Maker in, maker out is not etiquette here, it is solvency.

---

## 2. Hard rules (M-rules; carry R-rules stay in force unless noted)

| # | Rule | Why |
|---|------|-----|
| M1 | **Maker-in, maker-out, full stop.** No marketable order at any stage of a bracket, including exits. Kill exits are pre-placed maker ladders, not panic-hits. | See identity 3. The kill ladder is a standing sell order below the touch, sized to the whole position; if the book sweeps the entire ladder, that *is* the loss budget, already accepted at entry. |
| M2 | **No entry without a full bracket ticket:** entry price, target price, kill price, kill date (ETA + grace), and a one-line mechanical cause. All four prices and the cause, or no trade. | A bracket is the contract with the tape; the cause is the contract with reality. Either missing → we are gambling. |
| M3 | **Silent-Newsroom Test passed** for the named cause. (Exception: E3, where the scheduled catalyst *is* the cause — and the position is exited *before* the catalyst lands, never through it.) | Keeps the sleeve mechanical; walls off the opinion desk. |
| M4 | **No thesis-creep.** A drift leg never converts into a hold-to-resolution. Kill date is law: if the move didn't happen in its window, the thesis is dead even if the price never hit kill — exit on a ladder at whatever the book pays. No averaging down, no "it'll come back". | The one mortal sin: it swaps bounded price risk for unbounded tail risk while keeping the small position's *feeling* of safety. |
| M5 | **Risk is adverse excursion, not resolution.** Size each leg by `USD = loss_budget / worst_realistic_adverse_move`, with per-leg loss budget ≤ **$6** and the whole sleeve ≤ **$500** deployed. | A 0.50 scalp can gap 15–30¢ on surprise while never "losing" the bet; a 5¢ leg can lose 60% of itself to a decay grind. Price risk, capped. |
| M6 | **Reserve & priority inherited:** ≥ $30 uncommitted (R3); the carry engine keeps first claim on overnight idle cash. Movement capital is an active-risk *premium* over the carry core, never a substitute for it. | Carry is the lower-risk-per-dollar machine; drift exists to earn on flow the carry mandate structurally cannot touch. |
| M7 | **Exclusions inherited wholesale:** no sports (R5), no dispute-magnet markets (R6), every bracket carries committed dates (R7), no stale sources, single-source resolution references only. | UMA and volatility tails don't care that our thesis was on the tape. |
| M8 | **Chase discipline inherited, sharpened:** a moved price may be chased only if the *new* live book still passes every bracket gate; a repricing on **new information** stands the bracket down even if nominally in-band — on a drift leg the information doesn't just change the price, it kills the named cause. | For a scalp, adverse selection doesn't just worsen the fill, it inverts the thesis. |
| M9 | **Watchers are part of the position.** An open bracket with no live watcher (fill/kill/target monitor, ≤5-min cadence for E2/E5, ≤30-min otherwise) must have its entry order pulled. If automation goes dark, the sleeve goes dark. | Unlike carry (fire-and-forget to resolution), every drift leg is contingent on active management. |
| M10 | **Engines start paper.** No live dollars in an engine until its ledger (nightly quote capture + counterfactual bracket outcomes) shows n ≥ 30 legs with hit-rate ≥ break-even + 10 pts and net-of-cost edge ≥ modeled. Then $300/engine cap; grow to $600 after two live weeks of matching the model. An engine whose live 30-day performance falls below model goes back to paper. | Carry's edge is *measured* (0/149, 185/185). Movement engines are microstructure theory + priors. Size is earned, not granted. |
| M11 | **Secrets and crontab rules inherited (R9, R10).** | Ops security. |

### Amendment 1 (2026-12-11) — resolution-hold class and the entry-only taker exception
Evidence: `pmovement/TRAJECTORIES_2026-12.md` + taker re-check (`taker_recheck.py`).
The election-DB trajectory study showed two structural facts the drift doctrine did not
cover: (a) on confirmed breaks into strength, maker dip-fills are *not* adverse
(retro 146 fills, hit .979 vs .881 bar), and (b) the venue's favourite-longshot bias
pays the *full ask* on short-horizon favourites (taker +$5..13/100sh, hit .92-1.00 vs
ask bars), while the maker grade killed exactly that edge through fill-selection.
Therefore, effective immediately and **only for engines explicitly marked
`class: resolution-hold` (E8, E9)**:

1. **M1 exception (entry-only, E9 only):** E9 may submit one marketable buy to cross
   the ask when every gate passes — spread ≤ 2¢, entry ≤ .945 (ask + 1 tick slippage
   booked), DTE ≤ 72h, band .80–.93, clips ≤ $50, ≤ 4 concurrent. **All exits remain
   maker** (resolution par-pay, or the standing sell ladder at target/kill). No engine
   may ever take to exit in panic; this exception cannot grow by precedent.
2. **M4 clarification:** resolution-hold brackets are *born* holding to resolution —
   kill_ts = resolution is their design horizon, not thesis-creep. M4 still forbids any
   drift bracket from *converting* into a hold; the class distinction is made at the
   ticket, before entry, and the stop-free geometry (M5 sizing, deep catastrophe kill)
   is mandatory because 16.5% of such winners later dip under .50.
3. **M10 unchanged:** both engines are paper-only until n ≥ 30 filled legs clear the
   break-even + 10 pts bar; the retro evidence is prior, never unlock.

### Amendment 2 (2026-12-13) — APPROVED by owner 2026-12-13 (~19:00 UTC): falsification lines for the paper ledger
Rationale: M10 defines when an engine *starts* (n≥30, hit ≥ P*+10pts) but nothing about when
to *stop* or declare an engine dead. Without pre-registered falsification lines the paper
experiment can only end in "unlock" or "run forever" — that is hope, not science. These lines
are recorded BEFORE further forward data accumulates and bind in both directions.

1. **Failure line (per engine):** an engine whose forward ledger reaches n ≥ 15 closed legs
   with net P&L < −$30 or profit factor < 0.5 is declared FAILED: no new brackets, recorded
   in the retro graveyard with its forward stats, retired. No re-tuning on the same geometry;
   a rebuild requires a new pre-registered spec (the E8-from-trajectory-data pattern).
2. **STALE-DIED accounting:** legs force-closed STALE-DIED count toward n, but their $0
   usd_pnl is a placeholder, not a result. If STALE-DIED exceed 25% of an engine's closed
   legs, grading pauses and bookkeeping is fixed first (the simulator must close stale
   brackets at the last confirmed mark, never $0). An engine cannot unlock on a ledger
   where a quarter of legs have unknown outcomes. (Forward status at proposal time: 4 of
   8 "closed" forward legs are STALE-DIED placeholders — realized evidence is n=4, +$6.04.)
3. **Starvation rule (E9-type):** an engine that opens 0 brackets across 30 days of active
   scanning is SHELVED as "no signal in this regime" — not failed, not unlocked. Revisit on
   a regime change (e.g. a crypto vol event producing favourite-band + short-DTE setups).
   A shelved engine's silence is never counted as evidence in either direction.
exceeds 25% again (report.py guard, Amendment 2 §2).
4. **E8's verdict is already pre-registered:** its own forward ledger decides — n≥30 legs or
   catastrophe-depth kill, whichever comes first; first bracket resolves Dec 31. The current
   −$12.3 mark sits inside the documented 16.5%-dip scenario: neither kill signal nor proof.
5. **What is already learned vs. undecided:** the family-level question IS answered — v0/v1
   geometries lose at scale (299 retro legs, PF 0.31, −$387; E2/E3/E4 killed on it, acted
   upon). The rebuild question (E5-forward, E8, E9) is UNDECIDED at realized n=4 (+$6.04):
   4 legs is noise in either direction. The experiment runs to its pre-registered end:
   failure lines above, or M10, whichever binds first. Cadence estimate: E5 reaches n≥15 in
   ~1 week and n≥30 in ~2 weeks at current fill rate; E8 first verdict Dec 31; E9 capped
   at 30 days by the starvation rule.


**Execution log:** APPROVED by owner 2026-12-13 (~19:00 UTC). Same day the §2 repair ran: the
4 pre-existing STALE-DIED forward rows were re-priced at their last confirmed marks via
append-only correction rows (outcome `STALE-REPRICED`; Harris +$4.03, Vance −$0.14, B300
+$3.63, Iran-blockade −$0.71) — pure stale placeholders now 0 of 9 closed, grading live.
Post-repair forward state: 9 closed (incl. one legitimate $0 UNFILLED_DIED), net +$12.85,
win 4/9, PF 3.22. The digest headline now alarms automatically if the stale share ever
---

## 3. What the measurements say (and what this sleeve may claim)

- **Confirmed by our own studies:** outcome calibration in 0.10–0.90 is efficient
  (|z| < 1 at n=271 and n=95); longshot YES at 0.02–0.10 went 0/149; favorites
  ≥0.90 went 185/185; median books: sports ≈5¢, box-office ≈5.1¢, crypto-dips ≈1¢.
- **Therefore the admissible edge is path-structural, never prognostic.** Order books
  this thin are demonstrably *inefficient along the time axis* — stale quotes after
  reference prints, sub-cent ticks only when the book crosses 0.96/0.04, round-number
  and pin clustering, attention-driven run-ups into dated catalysts, forced-flow wicks.
  These move prices on schedules and flows, independent of what's true.
- **Favorite–longshot bias has a path implication, not just a terminal one:** overpriced
  longshots don't just lose at the end — they *decay smoothly* on constant-hazard
  events. The NO side of a fading hope grinds upward for mechanical reasons; that grind
  is harvestable mid-path, at any price level, without ever predicting the outcome.
- **We already measure the key raw material:** the `stability` score (NRMSD of the
  odds path vs. linear drift, `PMKT.MARKET_PM_OPTIES`) ranks exactly the
  smooth-path markets this advisor hunts. The Kalshi mirror (`scan_kalshi.py`) supplies
  the cross-venue leg.
- **NOT yet measured — hence M10:** per-engine hit rates, wick-reversion half-lives,
  run-up curves, catch-up latencies. Every number in the engine cards below marked
  (model) is a hypothesis the ledger must confirm before it gets funded.

---

## 4. The engines (what "near-certain motion" looks like away from the tails)

Each engine: the mechanism, why the motion is near-certain, and its extra gates
beyond §5.

### E1 — Settlement grind (favorite momentum, exited *before* resolution)
- **Mechanism:** the world-state already decides the answer (print published, count
  finished, threshold crossed and source final) but the book sits at 0.78–0.92 because
  redemption-seekers discount time and disputes. The price grinds to 0.95–0.98 as the
  resolution date approaches — historically to a fare-thee-well (§3: 185/185 at ≥0.90).
- **Why near-certain:** arithmetic + the documented convergence of decided markets; we
  sell into the grind and never enter the UMA window. Faster recycling than carry
  (shares → USDC instantly vs. redemption lag), and strictly *less* dispute risk.
- **Extra gate:** outcome decided by math/logistics, not prediction; grind ETA ≤ 72h;
  skip if any live dispute/protest channel exists for the reference.
- **Example (model):** decided leg at 0.84, buy maker 0.84, target 0.94 (+11.9%) in
  ~36h ≈ 0.33%/h; kill 0.79 (below the decision-day noise).

### E2 — Quote-lag harvesting (latency on fee-enabled crypto legs & cross-venue)
- **Mechanism:** reference asset (BTC/ETH spot) prints through a trigger; the related
  PM market reprices with minutes-to-hours lag, worst overnight/weekend. Same for the
  PM↔Kalshi pair: the slower venue converges to the faster one on shared references.
- **Why near-certain:** the repricing is mechanical — the market's own resolution rule
  moved. We predict the *tape catching up*, never direction. (Crypto books run ~1¢
  spreads and fast maker flow — the best venue for this.)
- **Kill is defined on the REFERENCE print, not the market price** (the market price is
  the instrument we're trading): invalidate when spot pushes back through the trigger
  by ≥ the measured noise band.
- **Extra gates:** reference move already confirmed on source feed ≥ 60s; distance to
  stale quote ≥ 3× half-spread; depth ≥ $20k 24h volume leg; never within ±10 min of
  a *scheduled* macro print (faster venues get wicked first).
- **Example (model):** daily barrier YES quotes 0.51/0.57 while spot is 0.4% above the
  strike, fair mid ≈0.60 → buy 0.52, target 0.56 (+7.7%), kill on reference.

### E3 — Pre-catalyst premium cycle (both tails; the owner's 5¢→5.3¢ case)
- **Mechanism:** attention inflates longshots as a dated catalyst approaches (launch
  windows, keynotes, decision days) and collapses them after; the favorite side
  simultaneously grinds up on false-certainty demand. The run-up is a *flow* pattern,
  repeatable without knowing the answer.
- **Why near-certain:** we are the ones *selling the lottery ticket at its most
  expensive* — harvesting the same longshot-overpricing bias, but mid-path.
- **Extra gates:** catalyst date committed and public; enter ≥ 36h before it;
  **hard sell deadline T−12h — never carry through the catalyst**; prefer legs with a
  measured historical run-up curve ≥ +10% over the final 3 days (model → ledger).
- **Example (model):** 4.6¢ YES with a Thu catalyst window, book 4.5/4.8 on a 0.1¢
  grid → buy 4.6 (e.g. 500 sh ≈ $23), target 5.2 Thu morning (+13%), kill 4.2 (−8.7%);
  P(win) needed = 8.7/(13+8.7) ≈ 40%, target modeled ≥ 55%.

### E4 — Theta / hazard decay (the smooth slide of fading hopes)
- **Mechanism:** for constant-hazard "will X happen by DATE" events (ratifications,
  launches, signings), P ≈ 1−exp(−λ·t_remaining) mechanically *shrinks* as time burns.
  YES decays, NO rises, smoothly, even with zero news. Buy the rising side mid-book.
- **Why near-certain:** the decay is integration of the market's own current rate —
  no re-estimation of λ required. This is the carry advisor's clock, inverted onto the
  cheap side of the book.
- **Extra gates:** premise must be diffusion-type (no scheduled step-news inside the
  window — a step event is a jump, not a grind); stability score ≥ 0.65 on 30d path;
  expected decay ≥ 1.5× the round-trip cost over the window.
- **Example (model):** NO on a dead-story "by year-end" at 0.55 → 0.58 over 4 days
  (+5.5% ≈ 1.4%/day) — eligible only with a clean catalyst calendar.

### E5 — Wick / snap-back scalps (forced-flow reversion)
- **Mechanism:** thin books get swept by liquidations, block unwinds, or redemption
  dumps; price prints 2–5 ticks off its stable anchor, then reverts within minutes-to-hours.
  Resting low-ball bids (2–4 ticks below anchor) get paid to warehouse that flow.
- **Why near-certain *conditional*:** reversion of *mechanical* flow is well documented
  across market microstructure; the risk is misclassifying *informed* flow as mechanical.
- **Adverse-selection gates (strictest in the sleeve):** anchor must be a 30d-stable
  value (stability ≥ 0.7, no pending catalysts ±12h); enter **after the sweep prints**
  on the tape, never into a falling knife; skip if ≥2 consecutive prints continue in
  the wick direction (that's information, not flow); target = anchor, kill = wick-extreme
  beyond + 2× hourly MAE.
- **Example (model):** stable 4¢ leg wicked to 3.1¢ by a block sell, mid back to 3.9¢
  within 20 min: buy 3.2, target 3.7 (+15.6%), kill 2.9. Cheap legs = big per-fill %s;
  **fills/week is the scarce resource** — compute effective %/day with the measured
  fill rate, and expect E5 to look dead for days then pay twice in an hour.

### E6 — Structural convergence (neg-risk Dutch books & term structure)
- **Mechanism:** in multi-outcome events, sum-of-prices dislocations (overround, or a
  favorite leg collapsing toward a lock) get closed by arb bots — their converging flow
  *is* our drift. Same-asset barrier ladders obey monotonicity (P(hit by t₂) ≥ P(hit by
  t₁)); violations correct as the ladder re-quotes together. Post-elimination ratchet:
  survivors of a decided multi-leg event overshoot down, then snap 30–50% on 0.1¢ grids.
- **Why near-certain:** convergence is enforced by arbitrage, not opinion; we take the
  soft single-leg version of it at this account size.
- **Extra gates:** quantified structure violation (Dutch sum off ≥ 1.5¢, or monotonicity
  inversion ≥ 1 tick) computed from live books at scan time; prefer paired legs (one
  buy, one sell-NO) so the bracket is spread-defined, not level-defined.

---

## 5. Candidate eligibility (generic bracket gates)

A bracket enters the candidate set only if **all** pass:

1. **Cause:** one-sentence mechanical cause (E1–E6 tag) + Silent-Newsroom Test. No tag → no trade.
2. **Velocity:** base-case ≥ 1.0%/day to target (prefer ≥2); ≤ 15%/day or it's a trap.
3. **Round-trip economics:** target − entry ≥ 3× half-spread AND ≥ 2 live ticks; break-even
   hit-rate `P* = kill_loss / (gain + kill_loss)` with modeled hit-rate ≥ P* + 10 pts.
4. **Tick regime:** read the ACTIVE tick from `/book` (0.01¢ grids dominate 4–96¢; 0.1¢
   appears when the book crosses 0.96/0.04; a `tick_size_change` event invalidates resting
   bracket prices — re-derive, don't assume). A 5.0→5.3¢ plan only exists on a 0.1¢ grid.
5. **Path risk:** kill sits OUTSIDE 2× the measured hourly MAE (from the ledger) —
   noise must not be able to stop us out; and the adverse move that kills us must cost
   ≤ $6 at our size.
6. **Horizon:** ETA-to-target ≤ 96h (prefer ≤ 48h); kill date = ETA + 24h grace, order expires then.
7. **Calendar:** no scheduled catalyst in [entry, ETA] (except E3, whose thesis is the catalyst);
   no unresolved news stories that can step the price by more than the edge.
8. **Liquidity on the EXIT side:** depth at the target level ≥ exit size (not entry depth!);
   24h volume ≥ $3k, ≥ $20k for E2/E5; spread ≤ 1¢ mid-band, ≤ 0.5¢ for legs ≤ 0.10.
9. **Correlation:** ≤ 2 concurrent legs per underlying, ≤ 3 per theme (geo/macro/asset),
   counted ACROSS carry + drift books (a BTC scalp + BTC carry = one big BTC bet).
10. **Inherited exclusions:** sports, phrase/tweet/mention markets, exact-value weather,
    vote-count buckets, stale sources, undated legs (R5–R7).

---

## 6. Sizing & portfolio math (what changes vs. carry)

- Carry sized against a *rare, binary* tail: a leg loses everything or nothing.
  Drift sizes against a *common, continuous* adversary: adverse excursion. Hence:
  - per-leg loss budget **≤ $6**; typical size **$20–60**; sleeve total **≤ $500** (~⅓ book).
  - Cheap legs (≤ 0.10): cap $20–30/leg — a 4¢→1¢ decay grinds is a 75% leg-loss that
    never once qualifies as a "resolution".
- **Fill-rate is a real return input.** A 15%-per-fill E5 setup that fills twice a week
  earns ~4%/week on parked capital; model `expected %/day = per_fill_return ×
  fills_per_day`, and park nothing chasing unquantified fill frequency.
- **Concentration is measured in underlying-events, not positions:** three 0.1¢-scalps on
  the same Fed ladder are one trade.
- **Daily circuit breaker:** 3 consecutive kill-outs in a day, or −2% realized daily on
  the sleeve → sleeve dark until next full review; engines don't tilt-trade.
- **Correlation with idle capital:** drift legs are the *only* part of the book with
  mark-to-market P&L day-to-day; the nightly portfolio report should show sleeve P&L
  separately so a wick-day doesn't look like a carry loss (or vice versa).

---

## 7. Execution mechanics

- **Bracket synthesis (CLOB has no native OCO):** place the entry bid with expiry =
  kill date (GTD); on entry fill, the watcher immediately places target SELL + kill
  ladder (2–3 resting sells below the touch, sized across the whole position); on target
  fill, cancel kill; on kill fill, cancel target; at kill date, whatever remains exits on
  a ladder regardless of price (M4). Every leg of this state machine is idempotent,
  logged, Telegram-pinged.
- Maker etiquette inherited: bid one tick under ask; NO-side maker =
  (1 − YES bestBid) − tick; on "post-only crosses book", re-quote from live `/book`
  once (M8 re-band rules apply); fee-enabled markets → `PartialCreateOrderOptions(version=3)`
  fallback on every script.
- E1 exits: compare sell-vs-hold-to-redemption at T−24h via the H* break-even horizon
  math from the carry doc §5.4 (selling early also skips the redemption wait — usually
  the velocity-correct answer).
- Tick/grid vigilance: listen for `tick_size_change` (or re-read before each quoting
  pass); a grid widening 0.001→0.01 silently invalidates both bracket prices.
- Positions are marked nightly from `/book` mids; a position whose mark has been below
  kill for >1h without our kill ladder filled = book error, investigate before anything else.

---

## 8. Automation patterns

- **Scan:** extend the advisory loop with a drift branch — same Gamma/CLOB/data-api
  plumbing, new gate module (§5), same Telegram brief, engine-tagged
  (🧱 carry / ⚡ movement).
- **Ledger (the gating artifact):** nightly capture per engine of candidate quotes +
  counterfactual bracket outcomes (would entry have filled? would target or kill print
  first? MFE/MAE). Fixed review days (day 7 / day 30) exactly like the box-office study;
  M10 unlock/demark logic runs off this ledger, not vibes.
- **Watchers:** per open bracket, fill/kill/target state machine (§7); cadence ≤5 min
  for E2/E5, ≤30 min others. Watcher heartbeat failure → auto-cancel all entry orders (M9).
- **Deployers:** the armed one-shot deployer primitive, with bracket fields in the
  trigger mandate and skip-not-chase logic on re-scan.
- **Engine status table** (maintained in the advisor state file): engine | ledger n |
  hit-rate | modeled P* | live 30d edge vs model | funded cap. An engine with n < 30 or
  a broken edge-vs-model comparison carries zero live dollars, no matter how cute the
  mechanism.

---

## 9. Communication format (every advisory output)

1. **State first:** raw / reserved / spendable; carry-vs-movement split; open brackets
   with their live marks; expected recycles.
2. **Candidates as a table:** engine, side, entry, target, kill, ETA(h), gross %,
   **net %/day**, P* (break-even hit rate), modeled hit-rate, depth@target, live tick,
   theme tag, and the one-line mechanical cause.
3. **Rejections with the gate that killed them** (esp. "failed Silent-Newsroom Test",
   "edge < 3× half-spread", "catalyst inside window").
4. **Verdicts ENTER/SKIP with USD sizes** respecting M5/M6 and the sleeve cap; all four
   bracket prices stated explicitly.
5. **Teach the metrics** as they appear: MFE/MAE (max favorable/adverse excursion — how
   far the tape wandered before/against us), Dutch book (sum of a multi-outcome book's
   prices ≠ $1; the gap is arb's fuel and our drift), hazard decay (constant-rate events
   lose probability mechanically as the clock burns), P* = L/(G+L) — the win-rate a
   bracket must beat to be worth its risk.
6. Never surface secrets (R9); Telegram short, factual, emoji-labelled.

---

## 10. What "maximum return" means operationally here

Expected profile when run correctly: 3–10% per deployed bracket, 12–96h cycles,
hit rates 70–90% *per bracket* (never per-outcome — brackets can be "wrong" and exit
cheaply at kill, which is the point). The honest framing, always stated: **the residual
loss risk is jump risk — information arriving inside the window — sized so one gap
costs ≤ $6 and a bad day costs ≤ 2% of the book.** The compounding here is *fill
frequency*: many small dated brackets recycling at 1–2× the carry cadence, layered on
top of the carry engine rather than competing with it. The victory condition is that
the movement sleeve's measured net %/day (after two spreads, at real fill rates)
beats the carry sleeve's — audited monthly, per engine, from the ledger.
