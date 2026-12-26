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
python3 crypto_ladder_collector.py --families   # extended-family pass (hourly :12 cron)
python3 crypto_ladder_collector.py --db PATH    # alternate DB (testing)
```

## Extended families (--families, added 2026-12-26)
Non-crypto observable-series ladders from `polymarket_ladder_scan.md` Tier 1:
**temps** (city daily-high), **straits** (PortWatch transits — the S5 venue),
**treasury** (yield-extreme touch ladders — the S6 venue), **lakes**, **quakes**,
**tweets** (Musk/Truth-Social counts), **volcanoes**, **stocks** (weekly equity
ladders — the S2 venue, tag-route discovery via `tag_slug=equities`). Same books
+ resolution machinery. Text-query families use looser research thresholds
(≥3 legs; volume gate applies only where `volume24hr` is published — freshly
listed ladders carry None venue-side and were being thinned out on unpublished
volume until fixed 2026-12-26), hourly cadence, per-family fetch cap 30
(stocks overrides `cap_per`: 50 — see starvation fix below) + global 170,
cursor rotation on BOTH routes (`data/family_cache.json`, search TTL 6 h).
Stocks uses the tag route instead: keyset walk (≤4 pages) → title pre-screen →
bounded per-slug refetch for the authoritative thin gate (keyset nested markets
can be sparse/stale venue-side). Events land in the same tables with
`events.family` set (crypto backfilled); cross-family research queries join
`snapshots→markets→events`. Each family's book phase stamps its own run-start
timestamp (identical within a family = exact simultaneity).
First full pass (run 3818): **992 snapshots / 8 families** — stocks 26 events
(322 legs), temps 286, tweets 180, treasury 89, straits 78, quakes 29,
lakes+volcanoes 4 each; 73% two-sided books. Hourly cron at :12 (~3.5 min;
the shared lock may skip ~1 crypto 5-min run per hour — accepted trade).
Starvation fix (2026-12-26, verified live via dry-run + run 3846): the tag
route originally had NO rotation while keyset walk order is stable — the
first cap_per(30) candidates won every hourly run and 15 of 45 active stock
weeklies (idx≥30: 11 of 20 "hit Week of Dec 28" ladders + 4 Jan-1 ladders)
were never fetched: silent template/ticker-biased sample loss for the S2/T2
grading dataset. Fix: cursor rotation on the tag route (same discipline as
the query route), stocks `cap_per: 50`, global cap 140→170 (measured
pre-stocks consumption ~103/run). Post-fix: stocks 37 qual / 465 legs / 465
snaps per run (1,169 total, 230 s, fetched 148≤170); formerly-starved events
confirmed on the books (rklb-hit 14 snaps 93% two-sided, mu-above 13 @100%,
spcx-above 13 @54%, open-above 8 one-sided-only). Remaining 7 of 45
discovered actives are thin-volume rejects (six "hit" ladders at $7–$127/day
vs the $300 floor + one Nov zombie with 1 open leg), re-gated hourly — they
self-admit if volume recovers. Watch item: if they stay dead through Friday,
T2 grading under-represents the hit template.
Tag-exclusion evidence (tested against live members, skill 7.6): strait events
carry `geopolitics`, tweet AND treasury events carry `politics` — neither may
be tag-excluded; the per-family include regexes are the real gate. Exclusions
kept: crypto/sports/elections tags + title net (GPU/box-office/Fed/Tier-2
prints/crypto-tickers). The old ticker+week-of clause was retired when stocks
became a family here. Include nets verified against all 45 live 'week of'
equities titles (3 templates: "hit Week of X?", "finish week of X above___?",
"closes week of X at ___?"); sibling single-date variant "{SYM} closes above
$X on {date}?" NOT yet included (future extension). Stock-weekly history for
backtests IS discoverable: closed+equities keyset pagination surfaced 36
resolved weekly events (Nov-2025 onward) with token ids → `/prices-history`
bootstrap viable (≤6-day chunks; resolution pinning caveats apply).
Strike parsing (`markets.strike`) is dollar-oriented: temp/quake bin labels
often land NULL — recover bins from `question` text when researching.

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
