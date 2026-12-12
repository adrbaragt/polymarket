# ladder/ — crypto price-ladder collector

`crypto_ladder_collector.py` captures the venue's highest-volume 24/7 market
structure: **price-ladder events** ("What price will Bitcoin hit in 2026?",
"BTC above $95k on December 13", FDV launches) — exact top-of-book snapshots of
every leg plus **mechanical ground truth** at resolution.

Why: the elections collector proved exact simultaneous books + ground truth is
the best strategy-grading instrument. Crypto ladders are the same instrument for
the venue's biggest flow, with cross-sectional structure (strike ladders, term
windows), free oracle labels, and a Binance reference feed already on this host
for latency study.

## What it captures (measured at install, 2026-12-12)
- Screen: crypto-tagged events, ≥6 open legs, ≥$5k summed 24h volume
  → **27 events / 366 legs / ~$2.6M per day** of venue volume.
- Cadence: every 5 minutes (cron), one CLOB `/book` call per YES token per run
  (~64s per pass, lock prevents overlap). One-sided books recorded with a
  `two_sided` flag, never fabricated.
- Resolution: events unseen-active ≥6h get one `/events?slug=` lookup per run
  (cap 20/run); closed legs get `status=closed` + `resolved_prices` (the label).
- Retention: weekly Sunday 04:30 UTC `--downsample` thins snapshots older than
  45 days to the first row per (market, hour); VACUUM only when free space
  allows (>2.5× DB size). Disk guard: capture skips below 600 MB free
  (logged as `skipped_disk`, never a broken run).

## Database
`data/ladders.db` (gitignored) — tables: `events`, `markets`, `snapshots`,
`poll_runs`. Read-only pattern for analysis:
`sqlite3.connect("file:...?mode=ro", uri=True)` + `PRAGMA temp_store=MEMORY`.
Ground truth = `markets.resolved_prices` (JSON outcome pair) where
`status='closed'`; trajectory = `snapshots` per `market_id`.

## Modes
```
python3 crypto_ladder_collector.py              # one capture run (what cron does)
python3 crypto_ladder_collector.py --dry-run    # screen only, no writes
python3 crypto_ladder_collector.py --status     # DB report
python3 crypto_ladder_collector.py --downsample # retention pass (weekly cron)
python3 crypto_ladder_collector.py --db PATH    # alternate DB (testing)
```

## Gotchas encoded here (see ../polymarket_skill.md)
- `/markets?slug=` and `condition_ids` are silently ignored / return empty:
  all lookups go through `/events?slug=` (verified live 2026-12-12).
- Gamma `limit>50` → 406: keyset pages of 50.
- `tag_slug` IS honoured on `/events` (unlike `/markets`).
- Strike parsing needs word-boundary suffixes ("$35,000 **b**y" ≠ 35T; "$1B" = 1e9).
- Read-only by design: no orders, no keys, ever.

## First strategies this enables (not yet built — doctrine applies)
1. Ladder consistency: buy the mispriced side of *persisting* strike/term
   inversions within one event (maker-side, graded vs oracle).
2. E2/E6b historical grading: how often and how fast do books reprice after
   Binance moves, per strike distance and volatility regime.
3. FLB re-measurement on 24/7 markets (the election study's priors, here).
