# polymarket_skill — Polymarket API reference & gotchas for agents

> **Purpose.** Everything an agent needs to query Polymarket data *correctly* the
> first time. This is a field guide, not a tutorial: every "GOTCHA" below is a trap
> that has actually bitten this project and produced confidently-wrong numbers or
> silent failures. Verify a GOTCHA before trusting it against today's API — some
> limits have changed before — but assume they bite until proven otherwise.
>
> **Last verified:** 2026-12-12, live probes against the production APIs.
> **Companion code:** `pmovement/` (paper advisor, stdlib-only),
> `betting/polymarket/fetch_elections.py` (CSV exporter, its own docstring is
> authoritative for the elections screens), `pmovement/election_backtest.py`.
> **Security rule, always:** read-only data work only. Never place orders, never
> read or echo wallet/private keys. The `pmovement` system is paper-only by design.

---

## 1. The three public APIs (and what each is FOR)

| API | Base URL | Use it for | Never for |
|---|---|---|---|
| **Gamma** | `https://gamma-api.polymarket.com` | Market/event metadata: questions, slugs, token ids, tags, volumes, tick sizes, neg-risk | Live prices (its quotes lag/coarsen), historical series |
| **CLOB** | `https://clob.polymarket.com` | Live top-of-book (`/book?token_id=`) | History |
| **Data-API** | `https://data-api.polymarket.com/v2` | Price history (`/prices-history`), positions | Order books, metadata |

Reference feed used alongside (not Polymarket): Binance public API for crypto
spot/klines when you need an external price reference (`/api/v3/ticker/price`,
`/api/v3/klines`).

---

## 2. Gamma API

Endpoints: `GET /events`, `GET /events/keyset`, `GET /markets`, `GET /markets/keyset`.

### 2.1 Pagination limits (GOTCHA — re-verified 2026-12-12)
- `limit` > **50** on `/events` → **HTTP 406**. The limit is not documented and has
  been observed at different values over time (one exporter docstring says 100).
  Treat 50 as the safe ceiling; probe once per session before assuming.
- `offset` works up to ~**2000**; beyond that → **HTTP 422** ("offset too large").
- Deeper pagination must use `/events/keyset` (or `/markets/keyset`):
  `GET /events/keyset?limit=50&after_cursor=<next_cursor>`.
  Response shape: `{"events": [...], "next_cursor": "..."}` — note the wrapper
  key; `/events/keyset` does NOT return a bare list like `/events` does.
- **GOTCHA — `order=endDate&ascending=true` pagination is flooded by crypto/daily
  binaries at the early offsets (verified 2026-12-13).** A day-window containing 500+
  crypto 5-min/1-hour/daily "up-or-down" and "dip to $X" markets buries the
  structural/dated candidates past offset ~1000–1500, so a scan returns a misleading
  "zero candidates." When hunting structural markets: narrow `end_date_min/max` to the
  exact target dates (this skips the ocean entirely) or paginate deep (≥1500), and check
  the row distribution by endDate/class before trusting a zero. "No candidates" from a
  paginated scan is a filter/ordering suspect before it is a market fact.

### 2.2 Filtering traps
- **GOTCHA — `tag_slug` is SILENTLY IGNORED on `/markets`.** A completely fake tag
  (`tag_slug=definitely-not-a-real-tag-xyz`) returns the *identical* rows as no tag
  at all. It IS honoured on `/events`. **Filter at event level** (read the event's
  nested `markets` array) or filter client-side. Never conclude "this tag has no
  results" from a `/markets` tag filter — verify a filter actually filters before
  believing its row count.
- **GOTCHA — the `elections` tag is incomplete.** Election-shaped events like
  `nevada-us-senate-election-winner` can sit only under `politics`. If you census
  elections, take `elections`-tagged events *plus* politics-tagged events whose
  title matches an election keyword net (see `fetch_elections.py` for the screen
  and its `match_basis` audit column).
- Useful filters that DO work on `/events`: `closed=false`, `active=true`,
  `archived=false`, `order=volume24hr`, `ascending=false`.

### 2.3 Field traps (market objects inside events)
- **`clobTokenIds` and `outcomes` are JSON-ENCODED STRINGS**, not arrays:
  `'["123...","456..."]'`. You must `json.loads` them. Token order corresponds to
  outcomes order (outcomes are typically `["Yes","No"]` — lowercase them).
- **`spread` is ABSOLUTE probability points**, not a percentage and not relative:
  `0.001` = 0.1¢. A "tight book" screen means `bestAsk - bestBid < 0.05`.
- **GOTCHA — Gamma publishes `spread` even when `bestBid` is absent.** ~¼ of rows
  carry a one-sided book where the spread cannot be verified from the quote pair.
  Track a `two_sided_quote` flag; don't treat `spread` as proof of a two-sided book.
- `bestBid`/`bestAsk` may be `null` or strings — coerce, don't assume float.
- `endDate` is naive local-format (`"2026-12-31T18:00:00Z"`-ish); this project
  parses it as UTC-host time with `time.mktime`. Don't silently reinterpret it.
- `orderPriceMinTickSize` is per-market: most are `0.01` but NOT all. Always read
  the tick from the market (or better, from the live CLOB book's `tick_size`)
  instead of hardcoding — bracket geometry on a coarse grid is noise-suicide.
- `negRisk` can appear at BOTH event and market level (`enableNegRisk`); check both.
- Multi-outcome markets exist (not just binary). Require ≥2 outcomes AND ≥2 tokens.
- De-dup multi-share slug families by slug; keep liquidity ordering yourself.

---

## 3. Data-API: `/v2/prices-history`

`GET /v2/prices-history?token_id=<id>&start=<epoch>&end=<epoch>`

Response shape: `{"data": [{"timestamp": <epoch_s>, "price": <float>}, ...],
"pagination": {...}}`. `data` may be empty/None for tokens with no history —
handle that as "no data", not "price 0".

### The GOTCHAs (each has burned this project)
1. **Span cap:** `start`→`end` more than **15 days** → **HTTP 400** with explicit
   message `"'start' to 'end' must span at most 15 days"` (re-verified 2026-12-12).
   Earlier in this project the same class of failure appeared as silently-empty
   responses for ≥20-day spans — the cap has tightened and the error is now loud.
   Either way: **fetch in ≤6-day chunks and merge** (the project's `history()`
   helper chunks at 6d into a `{timestamp: price}` dict; keep the small overlap
   harmless via dict dedup).
2. **Resolution pinning:** after a market resolves, its history series is pinned at
   0/1 and truncated — the tail of the series is NOT tradeable prices. When
   deriving ground truth or simulating fills, use the series only up to the last
   genuine print; treat final bid ≥0.97 / ≤0.03 as resolution markers.
3. **Coarsening:** very old data (beyond ~7 days) is returned at coarser resolution.
   Chunking at ≤6 days keeps cadence honest.
4. Prices are floats in [0,1]; drop out-of-range points defensively.

---

## 4. CLOB API: `/book`

`GET https://clob.polymarket.com/book?token_id=<id>`

Response: `{"bids": [{"price": "0.84", "size": "..."}, ...], "asks": [...],
"tick_size": "0.01", ...}`.

- Prices and sizes are **strings**; sort/order is not guaranteed — compute
  best bid = `max(prices)`, best ask = `min(prices)`.
- **GOTCHA — one-sided books are normal** (empty `bids` OR `asks`). A book with a
  bid but no ask (or vice versa) is NOT a tradeable quote: return `None`/flag it.
  Any gate that assumes two-sided quotes must fail closed.
- `tick_size` here is the authoritative tick for order-level math (brackets,
  maker levels, slippage) — prefer it over Gamma's tick field when they differ.

---

## 5. The elections collector DB (local, the crown jewel)

`/home/hermes/betting/polymarket/elections/elections.db` — hourly book snapshots
of ~10–15k election markets with **exact bid/ask** and ground-truth outcomes.
10M+ rows; grows ~100–350 MB/day. This is the only dataset with true maker-book
fills + verified resolutions, i.e. the grading instrument for the paper engines.

### Schema (verified 2026-12-12)
- `events(event_slug PK, event_id, title, match_basis, event_tags, first_seen_at, last_seen_at)`
- `markets(market_id PK, event_slug, question, market_slug, url, outcomes,
  condition_id, clob_token_ids, neg_risk, min_order_size, price_tick_size,
  created_at, election_date, first_seen_at, last_seen_at)`
- `market_snapshots(snapshot_id PK, market_id, run_id, captured_at, best_bid,
  best_ask, spread, midpoint, last_trade_price, price_change_24h, two_sided_quote,
  outcome_prices, volume_total, volume_24h, volume_1wk, volume_1mo, liquidity,
  liquidity_clob, open_interest, race_closeness, status, accepting_orders,
  order_book_enabled, election_date, change_digest)`
- `poll_runs(run_id PK, started_at, finished_at, source, ..., status, error)`
- `recommendations(...)` — the advisor's own output log; don't confuse with data.

### The GOTCHAs
1. **GOTCHA — there is NO `resolved` column.** Ground truth = last `best_bid`:
   ≥0.97 → RESOLVED_YES, ≤0.03 → RESOLVED_NO, in between → UNKNOWN (undecided).
   A query `WHERE resolved=1` fails with "no such column" (it has happened).
2. **GOTCHA — the simultaneity trap (phantom overround).** Summing each leg's
   *last-known* bid across legs fabricates Dutch books out of stale prices — it
   inflated one census from the true 5/63 to a fake 19/55. For any cross-leg math
   (overround, field sums), require the legs' snapshots at the **exact same
   `captured_at`** (intersect timestamp sets), not per-leg maxes.
3. **GOTCHA — disk-full kills queries, silently corrupting results.** One query
   failed with "database or disk is full" at 98% root usage. Always open
   `mode=ro` + `PRAGMA temp_store=MEMORY`; check `df -h /` first; the `disk_watch`
   tripwire (30-min cron, email+Telegram at <2GB/<750MB) exists because of this.
   `VACUUM` needs ~file-size worth of free space — do it after cleanup, not before.
4. `election_date` can be empty string `''` — guard `ts()` conversions.
5. Coverage caveat when mining trajectories: the collector only started capturing
   2026-11-07; markets that resolved before that have no trajectory. The 1,430
   market study set = last-bid decided + ≥168 hourly snapshots + traded through
   the 10–90¢ band at least once.
6. **Never commit this DB or `betting/polymarket/elections/`** — gitignored by
   contract (see `betting/AGENTS.md` hard rules; that file is binding for the
   betting repo: stdlib-only, csv.DictReader for CSVs, never awk -F, on it,
   `spread` is absolute points, `competitive`→`race_closeness` rename is ours,
   filter never by market-level tag).
7. **GOTCHA — the FINAL print is often a dead book, not a resolution** (verified
   2026-12-12, FLB pin estimate): ~40% of final snapshots of decisively resolved
   markets are the dead-book pattern `bid 0.0 / ask 1.0` (book went dark, e.g.
   5,931 of 15,139). The last-bid rule in GOTCHA 1 therefore over-labels dark books
   as RESOLVED_NO. Prefer Gamma `outcome_prices` at the final snapshot —
   `op[0] >= 0.97` / `<= 0.03` (op order = `outcomes` order; tracked token = first
   outcome) — and when deriving a *resolution timestamp* require a genuine
   convergence print (LOSE side: `bid <= 0.03 AND ask <= 0.05`; a dead book's
   0.0/1.0 would otherwise fake the crossing). `outcomes`/`clob_token_ids` in this
   DB are pipe-joined text (`'Yes | No'`), NOT JSON — the JSON-string gotcha is
   Gamma-API-side only.
8. **GOTCHA — mixing timestamp formats in comparisons** (verified 2026-12-12):
   `captured_at` is ISO with `T` and `+00:00`, but `datetime()`/`strftime()` output
   is space-separated without offset. Comparing raw `captured_at <=
   datetime(expr)` is LEXICOGRAPHICALLY WRONG (`'T'` (0x54) > `' '` (0x20) shifts
   every boundary by up to a day — it silently collapsed four horizons into one in
   the first FLB run). Always normalize BOTH sides:
   `strftime('%Y-%m-%d %H:%M:%S', captured_at) <=
   strftime('%Y-%m-%d %H:%M:%S', datetime(expr))`. Raw-to-raw compares (both
   columns from the table) are fine — same format.

---

## 6. Empirical market facts (what the data itself says — priors, not promises)

From the trajectory study (`pmovement/TRAJECTORIES_2026-12.md`, 1,430 resolved
election markets, Nov–Dec 2026) — these are *measured* regularities on this venue:

1. **Favourite-longshot bias is strong and structural.** Markets priced ≥0.80
   resolve YES far more often than their ask implies (hit .92–1.00 vs ask bars).
   Taker entry at the ask, hold-to-resolution, was +$5–13 per 100 shares in the
   .80–.95 band at 1–7 days out. Buying longshots at the ask is strictly toxic
   (10–20¢ band: −$9.5/trade).
2. **The maker's curse is real.** A resting bid fills *because* price came to you —
   on unconfirmed levels those fills are adverse selection (down-break NO entries
   lost −$17 to −$29/trade maker, yet flipped mildly positive as taker). Maker
   execution is only safe on **confirmed** moves (e.g. sustained break through
   0.78 held 12h: hit .979 vs .881 bar) — the exception proves the rule.
3. **Momentum does not continue; crashes revert.** Up-jumps ≥8¢/3h continue <30%
   of the time; post-crash average 24h move is −12¢ but that's fat tails to zero —
   the modal outcome reverts. Fade-the-strength and chase-the-weakness are the
   crowd's trades and both lose.
4. **Stops inside positions are provably harmful in the favourite band:** 16.5% of
   eventual winners priced .75–.90 later dip below .50. Size for survival instead.
5. **Election books are thin and slow:** genuine simultaneous overrounds exist in
   ~8% of fields, last 1–9 hourly prints, and never fill completely maker-only.
   No Dutch-book arb at maker scale.
6. All of the above were measured on **election** markets at hourly resolution.
   Crypto/macro books behave differently (5-min marks, wider flow). Re-measure
   before porting a threshold.
7. **Pin EV by price band — hold-to-resolution calibration** (measured 2026-12-12,
   `pmovement/flb_pin_estimate.py`, 2,451 sustained-crossing resolved markets,
   entry = two-sided book in the 36h window before T-{1,2,3,7}d, maker bid entry):
   favorite-side pin EV/100sh at bid >= 0.80 is **+$4 to +9 at every horizon**
   (0.80-0.90: 89-94% hit, +4.3..+8.9; 0.90-0.97: 99.3-99.8% hit, +4.7..+5.2,
   n=440-665) — the favourite is underpriced; a pin there is free carry. The
   10-20c LONGSHOT pin (bid ~0.15) wins only 8-15%: EV -6.7/-0.5/-0.9/-4.7 per
   100sh at T-1/2/3/7d (n=36-43) — no edge, fairly-to-overpriced. Mid-band
   "favourites" (0.50-0.80) are ~fair at 1-2d and NEGATIVE at 3-7d (0.70-0.80:
   -9.2 at T-3d n=23; -19.6 at T-7d n=28) — the pin-tolerant edge zone for a
   quiet-market MM pilot is bid >= 0.80. Maker's-curse cut (T-3d, fav 0.70-0.95):
   dip-to-bid fills (n=272) still +4.3/100 — scares revert in the high band,
   unlike the mid-level dip fills in fact 2. Caveats: election crowd flow
   (structural markets may skew further in the favourite's favour); survivor set
   (book must converge through the path — dead-book pins excluded); small n in
   mid bands.

---

## 7. Operating rules for any agent touching this

1. **Read-only.** No order endpoints, no signing, no key material. `pmovement/`
   places no orders; keep it that way.
2. **Polite rate discipline.** No documented rate limits; use retries with
   backoff (0.7s×attempt), keep ≥50ms sleeps between history chunks, one
   `tries=2` cap for book probes inside scans.
3. **Measure, don't assert.** Every claim in this file was probed or computed.
   Re-probe the limits (they move), and when grading anything use the project's
   conservative-fill simulator (`pmovement/simulator.py`) — print-through fills,
   gap-realistic kills — not touch-fill optimism.
4. **Spec discipline.** Pre-registered fixes are judged only on data after their
   ship time; never re-tune on the window that inspired them (M10 unlock bars
   apply to every engine, paper or otherwise).
5. **Timestamps.** Everything epoch-seconds or ISO-8601 UTC. `captured_at` carries
   `+00:00`; Gamma `endDate` is naive — convert explicitly.
6. **Exclusion nets must cover the whole class, not the exemplars (verified 2026-12-13).**
   A "safe/structural" scan whose crypto screen omits `xrp`/`ripple` (and the other
   tickers) and whose sports screen misses team-name/league patterns ("…SC", "win the
   match", "Exact Score") will silently promote banned classes into the candidate set —
   a naive velocity ranking then surfaces crypto as a "safe" park. Test every exclusion
   regex against known members of the class it excludes, exactly as you verify a filter
   actually filters (§2.2). Weather/forecast buckets are a third class that slips through
   a title-only screen — exclude on the underlying, not just the title.

## 8. Deposit Wallet redemption flow + the "redeemable ≠ winner" trap (probed 2026-12-13)

Account facts (verified live): this wallet is signature_type **3 = DEPOSIT WALLET**
(new-polymarket default; `/deployed?type=WALLET` → true, `/nonce?type=WALLET` works).
Legacy PROXY/SAFE relayer flows are rejected (`invalid 'proxyWallet' field`).

Gasless redeem, working recipe (claim_redeemable.py, proved on 11 txs same day):
1. `GET /nonce?address=<signer>&type=WALLET` (relayer-v2; auth headers optional here).
2. Sign EIP-712 `Batch{wallet,nonce,deadline,calls[]}` — domain {name:"DepositWallet",
   version:"1", chainId:137, verifyingContract:<wallet>} — with eth-account's
   `encode_typed_data`; calls = [{target, value:0, data}].
3. `POST /submit {type:"WALLET", to:0x00000000000Fb5C9ADea0298D729A0CB3823Cc07, nonce,
   signature, depositWalletParams:{depositWallet, deadline, calls}}` with
   `RELAYER_API_KEY` + `RELAYER_API_KEY_ADDRESS` headers (key created in web UI
   Settings→API Keys; CLOB L2 creds do NOT authorize the relayer — separate family).
4. Poll `/transaction?id=`; STATE_MINED≈seconds. Redemptions pay **pUSD** into the
   wallet; CLOB balance follows without manual sync when payouts occur.

Routing table: standard CTF market → `CtfCollateralAdapter`
0xAdA100Db00Ca00073811820692005400218FcE1f; neg-risk → `NegRiskCtfCollateralAdapter`
0xadA2005600Dec949baf300f4C6120000bDB6eAab; both take
`redeemPositions(pUSD 0xC011a7E1…, 0x0*32, conditionId, [1,2])`. V2 markets would use
Router 0x1212…600 with per-outcome `redeem(bytes31,outcomeIndex,amount)` — none hit yet.
Same envelope does split/merge/approve (docs: /trading/positions/manage) — merge-back
for paired ladders is now unblocked.

**THE TRAP:** data-api `redeemable=true` means *resolved*, NOT *won*. All 11 positions
claimed on 2026-12-13 were resolved LOSERS: every adapter payout was exactly $0.00
(zero-value ERC20 Transfers in receipts, pUSD balance unchanged), while share counts
summed to a seductive "$561.69". Their `current_value` was already 0.0 and marks 0.000
in every read — the API said it twice. **Before quoting any "claimable cash" figure,
sum `current_value`, never `current_size`.** Winners show current_value ≈ size×$1.
Also: `readPayoutNumerators` eth_calls came back empty via publicnode (archival quirk?) —
tx receipts' Transfer logs are the ground truth for what a redemption actually paid.
Relayer `GET /transactions` (authed) returns every submitted tx incl. `data` — useful
for auditing which conditions were redeemed.



---

*File: `polymarket_skill.md` at repo root (github.com/adrbaragt/polymarket).
Update it whenever a new trap is found — the value of this file is the scar
tissue. Cite the probe date when recording any changed limit.*
