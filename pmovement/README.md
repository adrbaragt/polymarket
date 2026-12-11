# pmovement — high-velocity movement (drift) paper sleeve

Standalone implementation of `/home/hermes/polymarket/pmkt_high_vel_movement_advisor.md`
(governance) — a sister system to the carry advisor that harvests dated, mechanically-caused
price moves anywhere on the book. Lives at `polymarket/pmovement/`.
Imports nothing from the older polymarket scripts. **Paper-only: places zero orders and
never reads wallet keys — the Polymarket signing secrets are not used by this directory at
all.** Runtime-parsed credentials, never stored or echoed: `~/.hermes/config.yaml` (SMTP),
`~/.hermes/.env` (OpenRouter, E1 decided-gate only).

## What it does

| Engine | Thesis | Retro | Forward |
|---|---|---|---|
| E1 settlement grind | decided favourite <0.97 → sell into grind | rules-only proxy | + LLM DECIDED gate |
| E2 quote-lag | reference moved, stale book catches up | Binance 5m klines replay | 10-min watcher |
| E3 pre-catalyst run-up | longshot inflates into dated event, exit T−12h | ✓ | ✓ |
| E4 hazard decay | constant-rate events grind the rising side | ✓ | ✓ |
| E5 wick snap-back | forced-flow sweeps revert to stable anchor | ✓ | ✓ + intraday via snapshots |
| E6 Dutch book / term structure | arb convergence flows | E6b only (E6a needs past books) | ✓ |
| E7a leader accumulation | shrinking neg-risk fields re-weight the leader (awards, nominations) | ✓ (field view) | ✓ |
| E7b certainty hold | 0.84–0.945 favourites weeks out grind toward the 0.95 zone | ✓ | ✓ |
| E8 break-continuation | sustained break into .78+ from ≤.68 keeps winning to resolution (TRAJECTORIES study: hit .979 vs .881 bar) | election-DB study | ✓ (v2.2+, decides forward) |
| E9 taker favourite-band | .80–.93 favourites ≤72h out win above the posted ask (venue FLB, +$5..13/100sh taker); entry-only marketable under doctrine Amendment 1, exits maker | election-DB study | ✓ (v2.3+, decides forward) |

## Files

- `pmv_lib.py` — API clients (gamma/clob/data-api/binance), ledger JSONL, SMTP, LLM, math
- `engines.py` — the engine detectors (E1–E7) + live gates (spread, edge/spread, velocity)
- `simulator.py` — the single judge; **conservative fills** (bid fills only when the tape
  prints through it) are the primary grade; touch-fill mode reported as sensitivity
- `retro_sim.py` — 30-day replay → `out/retro_results.json` (the E4/E5 evaluation + priors)
- `election_backtest.py` — exact-maker-book grading on the elections collector DB (weekly cron, Sun 05:10 UTC)
- `e6a_basket_sim.py` — full Dutch-book basket sim (all-leg maker fills, completion accounting, winner-in/out decomposition) → `out/e6a_results.json`
- `trajectory_lab.py` / `trajectory_stage2.py` — trajectory pattern mining + maker-execution grading (see `TRAJECTORIES_2026-12.md`)
- `scan_daily.py` — forward scanner: opens brackets under live books, evaluates open ones
- `quote_watch.py` — 10-min loop: crypto book snapshots, E2/E5-intraday opens, close checks
- `report.py` — morning/evening HTML digest via SMTP (owner chose email-only)

## Data

- `brackets.jsonl` — append-only ledger: one line per event (open / mark / close);
  `source` ∈ {retro, forward}; last record per `id` wins.
- `snapshots.jsonl` — top-of-book + spot samples (builds the E2 evidence).
- `rejects.jsonl`, `last_run.json`, `out/`.

## Ops

Installed crontab (UTC; Paris = UTC+1 in winter; backup + re-point on the 2026-12-11 move):
```
*/10 * * * *  python3 quote_watch.py     # crypto book + spot snapshots, fast closes
20 6,17 * * * python3 scan_daily.py      # open+evaluate under live books
45 6 * * *    python3 report.py --slot morning
45 18 * * *   python3 report.py --slot evening
```
Rerun the replay any time: `python3 retro_sim.py` (new run-tag rows; results land in
`out/retro_results.json`, which the digest reads). Kill switch: comment the four cron
lines. Nothing to unwind anywhere — the whole system is advisory paper.
Runtime artifacts (`brackets.jsonl`, `snapshots.jsonl`, `out/`, logs) are gitignored by
design: the repo keeps code + docs; the ledger on disk keeps the audit trail.

## Honest caveats (read before trusting a number)

- **API quirk baked into `history()`:** `data-api/v2/prices-history` silently coarsens
  >7-day spans and returns *empty* for >=20-day spans. All fetches go through 6-day
  chunks merged at true 5-min resolution — trust point counts, not request params.
- Retro E1 skipped the LLM DECIDED gate → its hit rate is an upper bound.
- Retro prices are 5-min marks, not books: queue luck is modeled by the fill haircut,
  not measured; forward fill-rates will be the real verdict on E5 especially.
- data-api history is pinned after resolution (0/1) — series are truncated at the pin;
  markets that resolved mid-window contribute less data, by design.
- E2's 30-min lookback comes from 10-min snapshots; first-day detection is weaker
  until a snapshot tail exists.
- This whole sleeve is the *hypothesis*; the scoreboard in the daily email is the
  verdict. Engines die when their evidence dies (M10).
