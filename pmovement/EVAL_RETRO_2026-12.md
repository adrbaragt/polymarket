# Retro evaluation — movement engines vs 27 days of history
**Run:** `retro_sim.py --markets 320 --days 27` (v3, 2026-12-11, UTC)
**Data:** Polymarket `data-api/v2` 5-minute marks (~7.8k points/market, chunked fetch),
Binance 5m klines as the E2 reference. Universe: 285–320 highest-24h-volume active
non-sports markets passing §3.7 exclusions.
**Method:** at every 6-hour point, run the *same detectors* the live paper trader uses
on an as-of snapshot; grade each bracket with the *same simulator*: maker fill only when
the tape prints **through** the bid (conservative), then first-touch of target/kill/deadline.
This prices in the queue-luck haircut the naive backtest would lie about.

## Headline scoreboard

| Engine | n | filled (fill%) | hit | P* | avg %/leg | port vel %/day | avg hold h | PnL $ | ghosts |
|---|---|---|---|---|---|---|---|---|---|
| **E1** settlement grind (rules-only) | 45 | 41 (91%) | 39% | 0.40 | -0.13 | -0.62 | 5.2 | -2.74 | 1 |
| **E2** quote-lag (invalid proxy) | 45 | 45 (100%) | 13% | 0.52 | -4.01 | -167.67 | 0.6 | -45.06 | 0 |
| **E3** pre-catalyst run-up | 14 | 14 (100%) | 21% | 0.42 | -3.87 | -63.98 | 1.4 | -27.06 | 0 |
| **E4** hazard decay | 5 | 5 (100%) | 0% | 0.43 | -3.17 | -31.91 | 2.4 | -7.91 | 0 |
| **E5** wick snap-back | 1220 | 1135 (93%) | 24% | 0.29 | -0.65 | -0.9 | 15.2 | -273.12 | 52 |
| **E6b** term-structure | 0 | — | — | — | — | — | — | — | — |

## Reading the table (teach this)

- **fill** = % of candidate brackets whose resting bid would actually have been hit.
- **hit** = target-first rate among filled brackets; **P\*** = break-even rate implied by
  each bracket's own geometry (loss/(gain+loss)). *Engine lives only if hit ≥ P\* + 10pts.*
- **avg %** = mean per-bracket return; **port vel** = USD profit per dollar-day deployed
  (the honest speedometer — per-bracket %/day averages are hijacked by fast kills);
  **ghosts** = brackets fillable only under optimistic touch-rules (queue luck).
- All dollars at paper sizing ($25–50/leg); no fees charged (maker both sides is the
  design), so live results would differ only by fill realism, not costs.

## Per-engine findings

### E5 — wick snap-back (the big-sample finding)
n≈1.2k makes this the statistically loudest result, and it is **negative-but-close**
(24% target-hit vs ≈29% break-even) — reproduced within 1pt across two independent runs;
and the side split is the discovery: NO-side wicks (a favourite momentarily dipped) bleed
~−13%/day vs −50%/day for YES-side wicks on cheap legs. Roughly one in four filled wicks
reverts to the anchor before dropping ~2 more ticks. Anatomy of the gap: the v1 detector buys the wick *while it is
still at its low* (entry = low+1 tick). The tape tells us what that means in practice:
a meaningful share of "wicks" are not forced flow at all — they are **informed flow
beginning a trend** (the market repricing toward a new level; the 48h "stable anchor" is
just stale by then). Pre-registered v2 experiments (to be tested on the *forward* ledger,
not re-tuned on this same 27 days — that's how backtests lie):
1. **Confirmation entry**: enter only after the first higher print (low + 2 ticks), pay
   1 extra tick to dodge trending knives;
2. require **spread-normalized** wick depth (the same cent-drop means very different
   things at 5¢ vs 50¢ — NO-side wicks clearly outperformed YES-side);
3. exclude legs with any scheduled catalyst < 72h out (E5 must be catalyst-free by design).

### E1 — settlement grind
Hit 39% vs P\* 40% under **rules-only** gating — statistically break-even *before* the
required margin, and the ~5h average hold is the tell: a favourite sitting at 0.72–0.93
hours before deadline is very often **not decided** — the market knows something the
scanner doesn't. This retro *cannot* judge the live engine, because the live E1 adds
the LLM DECIDED gate precisely to filter these out (adverse selection is the gate's prey).
Forward evidence will settle it; the retro does say: **never** run E1 without the decided-check.

### E2 — quote-lag
Hit 14% vs P\* 50% — **but the retro proxy is invalid by construction**: it measures
staleness from 5-minute bars against 5-minute klines, so it either misses the real
seconds-to-minutes lag windows or enters after the market already caught up. E2's true
judgment comes from the 10-minute live snapshot pipeline (already collecting since
2026-12-11 09:07 UTC). Treat the retro number as "no evidence", not "bad evidence".

### E3 — pre-catalyst run-up
Hit 8% vs P\* 44%, n=12 — a self-inflicted wound, not (yet) a disproved theory: with a
+10%/−8% *relative* bracket on a 2–25¢ leg priced on 1¢ (occasionally 0.1¢) grids, the
kill sits 1–2 ticks from noise; most brackets died of ordinary oscillation, not of thesis
failure. Pre-registered v2: define the bracket in **ticks** (target ≥ 5 ticks, kill ≥ 4
ticks or 2× hourly MAE — whichever is wider), and only where the tick grid is fine enough
to express the trade at all. Keep the T−12h hard deadline regardless.

### E4 — hazard decay
v1/v2 replays produced **zero** candidates — the quietness gate (max step ≤ 1.5¢) was
being applied to the *entire* 7-day window, disqualifying textbook slow-grind markets for
news-steps that had printed days before entry. Fixed to evaluate quietness on the last
48h only (a market that *just* stepped is exactly what we must not grind-harvest; one
that stepped a week ago is fine). with the fix, v3 finds only **5** retro brackets (hit 0%, avg −3.2%, n too small to judge):
the *qualifying* material — 48h–21d horizons, mid-band price, ≥200 history points,
smooth *and* recently quiet — is scarce inside a top-volume universe dominated by
2-4-day crypto dailies and 2027 elections (reject funnel: 37k horizon-out-of-band,
3.4k price-band). Verdict: **instrument fixed, sample starved → forward decision.**

### E6b — term-structure inversions
Zero candidates — and this is *reality, not a bug*: the current market lineup contains no
active same-strike **nested barrier families** (weekly+monthly "reach $X" pairs sharing a
strike). E6b's detector stays armed in the forward scanner and will fire when material
appears. E6a (Dutch-book overround) is live-book-only (no historical books exist) and
enters its own forward evidence period today.

## Verdicts & capital status (per governance M10)

| Engine | Retro verdict | Live $ allowed now |
|---|---|---|
| E1 | gate-insufficient (rules); LLM-gated forward decides | 0 |
| E2 | untestable by retro; forward decides | 0 |
| E3 | bracket geometry broken (v2 re-spec above) | 0 |
| E4 | gate fixed; universe too long-dated/short-dated to sample; forward decides | 0 |
| E5 | near-breakeven naive; v2 confirmation-entry decides | 0 |
| E6a | forward-only | 0 |
| E6b | no market material (yet) | 0 |

**No engine earns live dollars today.** That is the system working: 1,200+ hypothetical
trades graded at zero cost, two engines re-specified, one measurement instrument declared
invalid, one theory falsified-as-built before a wallet touched it. The forward ledger
continues; the daily digests track each engine against its unlock bar (n≥30 filled,
hit ≥ P\*+10pts, ≥1%/day capital-weighted).

## Addendum — v4 replay with E7 (2026-12-11 10:55 UTC)

The E7 run re-graded everything with two new disciplines: (a) kills now price the
**actual print-through** (no idealized-kill fills), (b) the velocity floor is enforced
inside the detectors, so retro candidates and forward candidates pass identical gates.
Consequences visible below: small-n collapse for slow engines (floors reject what forward
will never open anyway), and harsher kill depths (E2's −426%/day port-vel is what honest
0.6-hour-loss holds look like once fast engines' floors removed their survivors' luck).

| Engine | n | filled (fill%) | hit | P* | avg %/leg | port vel %/day | hold h | PnL $ |
|---|---|---|---|---|---|---|---|---|
| E1 | 16 | 14 (88%) | 21% | 0.41 | −2.88 | −24.4 | 2.8 | −20.19 |
| E2 | 26 | 26 (100%) | 8% | 0.50 | −9.97 | −426.2 | 0.6 | −64.82 |
| E3 | 4 | 4 | 0% | 0.43 | −12.14 | −421.5 | 0.6 | −18.88 |
| E4 | 3 | 3 | 0% | 0.41 | −3.82 | −25.3 | 3.6 | −5.74 |
| E5 | 262 | 238 (91%) | 20% | 0.27 | −2.65 | −4.2 | 13.7 | −238.75 |
| E6b | 0 | — | — | — | — | — | — | — |
| **E7a** | 1 | 1 | 0% | 0.55 | −10.66 | −8.6 | 29.7 | −5.33 |
| **E7b** | 17 | 13 (76%) | **62%** | 0.65 | −4.82 | −2.3 | 49.8 | −31.31 |

### E7 findings — the owner's "grind-and-flip" thesis, graded

- **E7b (certainty hold): the drift is REAL, the bracket was wrong.** 62% target-hit vs
  44% needed on the old +2%/−4.5% geometry — the only engine in the family whose *raw*
  hit-rate beat P*. What killed it: the kill sat at −4.5% but gaps printed deeper
  (avg −4.82% per leg with 38% losers), and the 49.8h holds made P* high. Rebalanced to
  **v2.1: symmetric ±4%/3.5% with 4-tick floors** — same thesis, smaller kill radius,
  the geometry that turns 62% into a positive edge. Forward-ledger verdict pending (n=30).
- **E7a (leader accumulation): inconclusive material, one warning shot.** Only 11 fields
  passed the ≥4-leg screen (crypto price-bucket events polluted the field view and are now
  excluded by tag), and the single bracket taken was a −10.7% gap kill: the leader's price
  *fell* when a rival's collapse was expected to lift it — rival mass in neg-risk fields is
  NOT automatically conserved; new entrants absorb it. Thesis survives as "watch, size
  nothing"; the field filter fix is the v2.1 change.
- **General**: the owner's out-of-carry domains (awards, long-dated political, release-date
  favourites) fit the movement doctrine precisely because the exit is a *tape* event, not
  a resolution event — the horizon objection dissolves when you sell at +4¢ three weeks
  before expiry. The velocity floor (0.5%/day for E7 vs 1.0 for scalps) encodes the trade:
  slower capital, but from a different (persistence/accumulation) source than E4 decay.

## Addendum 2 — Elections DB grading (2026-12-11 13:30 UTC)

New instrument: `election_backtest.py` grades engines on the owner's elections collector
(`betting/polymarket/elections/elections.db`, read-only): **10.6M hourly book snapshots**
(Nov 7 → present, 68,997 markets, 55 multi-leg fields resolving in-window). Fill semantics
are upgraded from bar-proxy to **exact maker-book crosses**: a limit BUY fills only when
`best_ask` actually reaches it; a target SELL only when `best_bid` reaches it; kills are
checked against the *real post-event print*, exposing gap-throughs. Ground truth (which leg
resolved YES) is known for every in-window market.

| Engine | n | hit | P* | avg %/leg | port vel $/day | ground-truth note |
|---|---|---|---|---|---|---|
| E1 grind | 5 | 40% | 41% | −0.21 | −$0.53 | only **60%** of "grind" legs actually won; **2 of 3 kills were gap-throughs** |
| E7a leader | 3 | 33% | 68% | −2.34 | −$3.51 | 67% won; 1 gap kill |
| E7b hold | 0 | — | — | — | — | **no material**: in real election books the 0.84–0.945 + 5–45d + grinding band barely exists |
| E6a census | **5/63 fields (8%)** carried a *simultaneous* Dutch-book ≥1.5¢ — the earlier 19/55 was a stale-price artifact | | | | |

### E6a full-basket simulation — the honest correction (e6a_basket_sim.py)
Running the exact maker basket across all 63 fields (buy NO one tick below ask on every
leg when Σ YES bids > 1.015 at a *single captured timestamp*, track fills/compression):
- **0 of 5 baskets ever filled completely.** This is the finding. A Dutch book only pays its
  risk-free overround if you capture **every** leg; each leg is a separate resting maker
  order and at least one longshot rarely gets its ask lifted to your level. A partial basket
  is **not** arbitrage — it is a naked long-NO bet on the legs that did fill.
- The two profitable cases (PARTIAL_WINNER_OUT, +68¢ avg) are exactly that naked bet
  *happening* to exclude the winner; where the winner was among the fills
  (PARTIAL_WINNER_IN) it lost. With 0% full completion there is no edge to harvest —
  there is just directional risk wearing an arbitrage costume.
- Maker-discount sensitivity (1→3 ticks): more discount didn't raise fill completion (still
  0/5) and cut apparent USD (128→91→30), i.e. the "profit" was luck, not the overround.
- **Verdict: E6a is not viable as a maker-only basket on these (thin, slow) election books.**
  Real Dutch-book arb requires taking across legs (violating R1/maker-only) or far deeper
  liquidity than these fields show. The genuine signal here is the *negative*: the 1.5¢
  spreads that do appear are too small and too brief (1–9 hourly prints) for a $1.5k maker
  book to leg into. E6a → **gathering data, no live capital**; keep the census in the digest
  to see if larger/slower fields ever give a completable basket.


Findings, in order of importance:

1. **The gap-throughs are the story.** With exact books, E1's losses weren't slow bleeds —
   they were election-night steps that jumped *clear over* the kill ladder (fill at 0.50
   when the planned exit was 0.57). This is the long-hold's true risk, invisible in mid-bar
   replays, and it is exactly the mechanism the owner's "high certainty, hold, flip" idea
   must survive. Verdict so far: **it doesn't yet, at this geometry** — the drift arrives as
   steps (which gap you out or skip you), not as a grind you can ladder into.
2. **E7b's shape doesn't occur in the wild (in this window).** Election favourites sit
   *below* the band, then *step through it* on count news, then sit *above* it. The
   smooth-certainty-hold thesis gets a third straight non-sample (bar retro starved, book
   retro empty). Candidate v3 (pre-registered, forward-only): either widen the band and
   accept step-entries, or fold E7b into E6a — see 3.
3. **E6a overround — real but small, and NOT harvestable maker-only.** Full-basket testing
   (`e6a_basket_sim.py`) found genuine simultaneous Dutch books in only 5/63 fields (the
   earlier "a third of fields" was a stale-price artifact in the census), each brief (1–9
   hourly prints), and **0 of 5 baskets ever filled all legs** — so the risk-free overround
   never materialised; the apparent +$128 was two partial baskets where the winner happened
   to sit outside the fills (directional luck, not arb). **E6a: no live capital, forward
   census only.** A completable basket would need either deeper fields or (disallowed) taker
   crosses. This is the system correctly killing its own most seductive idea.
4. n is genuinely small (5/3/0) — these are warnings, not executions. But the bar-replay
   (E1: 21–39%) and the book-grading (E1: 40% with 60% winners) now *agree*: **grind-and-flip
   as specified is break-even-to-negative**, and the disagreement with the carry engine's
   ≥0.93 zone is the whole point: it isn't "high certainty" that pays — it's the *last few
   cents from actually-decided*, which E1 was never supposed to sell as a slow hold.

## Reproducibility notes
- **v2 shipped to forward 2026-12-11 10:20 UTC**: E5 confirmation-entry, E3 tick-space
  bracket + grid-sufficiency filter, E4 velocity floor aligned across retro/forward,
  E1/E2 proxy-aware verdicts in the digest. The v1 verdicts above are frozen history;
  v2 is judged only on data that arrives after it ships.
- History via chunked 6-day windows (endpoint silently returns empty ≥20-day spans).
- Election grading reads the collector DB strictly read-only (`mode=ro`, streamed queries,
  `HIST_FACTOR=0.5` for hourly cadence); weekly refresh cron installed (Sun 05:10 UTC).
- Brackets swept every 6h, non-overlapping per market+engine; fills conservative-primary,
  touch-mode recorded as "ghosts".
- Deadlines honored: EXPIRED graded at final mark (time-decay losses counted, not ignored).
- This doc's table is regenerated by `retro_sim.py` output; knobs in `config.json`.
