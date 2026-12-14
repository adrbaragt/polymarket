# Indiana Dec-2028 Paired-Bid Ladder — pilot doc

Folded into the rewards pilot 2026-12-13 (owner-approved, full unpinned cash $278.32).

> **2026-12-13 update:** the pair machinery was generalized to `st["pairs"]` (a list of
> independent blocks) and a sibling ladder — **Fed upper bound ≤3.75% in 2027** — was
> added per owner request; see `REWARDS_PILOT_FED.md`. This block's rules below are
> unchanged; its imbalance threshold moved into the block (`imbalance_sh: 142`).

> **2026-12-14 redeploy (owner):** the clips above were removed by the owner (separate
> session) and the ladder redeployed **share-symmetric at ~$200**: 4×51 sh YES @ 0.31 +
> 4×51 sh NO @ 0.67 (204 sh/side, $199.92, pair 0.98). Equal *shares* per side so
> completed pairs lock the spread with no naked directional side — the owner chose this
> over literal $100/side, which at 0.31/0.67 would have left ~173 net naked YES. Lives
> in `pair_watch_state.json`, tracked by `pair_watch.py`, which since 2026-12-14 also
> runs an hourly order-liveness reconcile (marks clips that left the book + one Telegram
> per block) — closing the blind spot that let the removals go unremarked. Tool:
> `ladder_redeploy.py`.

## What it is
Market: "Will Indiana enact a data center moratorium by December 31, 2028?"
(event `indiana-enacts-data-center-moratorium-by-20260929`, cid `0x22f8fd30...3535d`).
One of the event's three rewards-eligible legs (`rate_per_day $1.50`, min_size 20 sh,
max_spread 4.5¢; the Dec-2026 leg is NOT rewards-eligible).

Structure: **8 resting BUY clips (4×71 sh YES @ 0.31, 4×71 sh NO @ 0.67)** — bid-only,
both sides of the same binary. Pair cost **$0.98 < $1.00**, so every completed
YES+NO pair locks +$0.02 against a $1.00 payout *before* any rewards accrual.
This is not a hedge of a directional view — it is two stacked positive-EV trades
(sub-par pair + reward subsidy) with fill-risk as the only exposure.

## Why it lives inside rewards_pilot.py as its own block
`st["pair"]` (now `st["pairs"]`, and since 2026-12-13 ~21:20 UTC owned by
`pair_watch.py`'s 5-min auth-free cron against `pair_watch_state.json` — the pilot
only reads it for report lines; see REWARDS_PILOT_FED.md for the full rationale), but:
- it does **NOT** feed structural `trading_pnl` — the pilot's $0 kill barrier stays clean;
- it has its **own kill line**: pair MTM < −$20 → cancel remaining clips, freeze block,
  Telegram, inventory held to resolution;
- **imbalance alarm** (one-shot): ≥142 sh net on one side → Telegram (clips filling
  unevenly = temporary naked exposure; hedge completion is manual for now);
- it appears as its own line in the daily ~21:00 UTC report.
Ground truth for fills = positions v2 sizes per condition (same reconcile discipline as
the structural legs); state seeded once from `indiana_dec28_hedge.json`.

## Success / failure criteria (pre-registered, day-7 alongside the pilot verdict)
- **Works:** ≥1 completed pair locked (+$0.02) AND wallet rewards accrual attributable
  upward over the window with MTM ≥ −$20. Scale decision follows measured accrual rate.
- **Fails:** MTM < −$20 (kill fires) OR zero fills after 7 days (quotes invisible /
  band wrong) OR imbalance never self-completes and exit costs exceed locked arb.
- Attribution caveat (known, documented in code): the rewards API is wallet-wide —
  Indiana's share cannot be isolated; verdict uses fills + MTM + total accrual trend.

## Known frictions
- **Merge-back blocked:** CTF `mergePositions` (pairs → $1 collateral instantly) is an
  on-chain op behind the relayer-key wall (see `claim_redeemable.py`). Unwind = sell
  pairs to the book; NO bid depth is thin (526 sh at deploy), so large exits walk it.
- Horizon: resolves end-2028; this is a carry-and-accrue position, not a flip.
- Adverse selection on fills: a moratorium-headline candle fills the YES clips into a
  falling knife — mitigated only by clip size (71 sh) and the fact the NO clips buy
  the other side cheaply in the same move.
