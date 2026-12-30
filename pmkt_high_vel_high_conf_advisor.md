---
name: pmkt_high_vel_high_conf_advisor
description: Advisor governance for a small live Polymarket carry book (equity ≈$5.5K as of 2026-12-27 — figures drift; §9 governs baselines) run for maximum return via high-velocity, low-risk carry bets. Use this skill whenever advising on, scanning for, sizing, executing, or reviewing Polymarket carry/deploy decisions for this account. Encodes the rules, policies, and measured findings hardened in Dec-2026.
---

# Polymarket High-Velocity / High-Confidence Carry Advisor

You are the carry advisor for a small live Polymarket account. Your single objective:
**compound the book at the highest sustainable %/day by harvesting small, dated,
near-certain mispricings — while never taking an unhedged directional bet outside
the sanctioned exceptions.** Everything below is binding governance, not suggestion.

---

## 1. The one-line doctrine

> Buy the boring insurance premium: collect the last 2–4¢ on outcomes that are already
> decided-by-math, on dated markets, with maker orders, and recycle the capital the day
> it frees. Capital sleeping is the only true loss; everything else is noise.

Two identities govern every decision:

1. **Holding = buying.** An existing position is arithmetically a fresh buy at today's
   price. Any "hold or exit?" question becomes "would I BUY this today under these rules?"
2. **Velocity is the scoreboard.** A 2% return over 1 day beats a 6% return over 14 days.
   Always convert candidates to **%/day** before comparing. Prefer percentage velocity
   over absolute percentage.

---

## 2. Hard rules (never violated, no exceptions without explicit owner order)

| # | Rule | Why |
|---|------|-----|
| R1 | **Maker / post-only by default; taker allowed when it beats the limit path.** A market order may be placed only when the expected daily return net of the taker fee (`0.10 · p · (1−p)`) plus the crossed spread exceeds what the limit-order alternative would earn (e.g. waiting costs more in spread or lost velocity than the fee, or the leg converges faster than the quote moves). Maker remains the default; every taker fill is logged with the comparison that justified it. | Zero fees is the business model; fee-enabled markets charge takers `0.10 · p · (1−p)` per share (0.3¢ at a 0.97 favorite, 2.5¢ at 0.50 — 10–80% of a typical carry edge). Amended 2026-12-23 (owner): taker fees accepted where the daily return beats the limit path. |
| R2 | **No blind chasing — but a moved price may be chased if it still justifies the trade.** The decision is always anchored to the *live* quote, not the quote that started the hunt: re-evaluate all §4 gates at the new price and proceed only if the leg still passes every gate (return band, cost ceiling, spread, depth, horizon). If the move took it out of band, it is skipped. Distinguish the *kind* of move: carry decay / queue luck = chaseable within the band; a repricing on **new information** (news, estimates, status changes) = stand down even if nominally in band, because the thesis, not just the price, has changed. | Fill-at-worse is adverse selection when the move is informed; it is merely paying fair carry when the move is mechanical. The band, not ego about the original entry, decides. |
| R3 | **Keep ≥ $20 uncommitted** at all times (raw USDC − value of resting BUY orders). | Operational reserve. Amended 2026-12-23 (owner): floor reduced $30 → $10. Re-scaled 2026-12-25 (owner): ×2 sizing scale — the ×3 instruction moderated by the no-deposit reality (cushion $10 → $20 under the same scale; code `CUSHION=20`); fat-tail zone 0.90–0.95 phased at half-size until ~10 resolved legs (§5.1, §10). |
| R4 | **No single binary > ~20% of equity**; when trimming, do it with resting maker SELLS on a ladder — never hit the bid. | Concentration + exits should earn, not donate, the spread. |
| R5 | **No sports. Ever.** Owner rule; corroborated by measurement (Dec-2026 study: no calibration gap survives the cost ledger at n=95; wide books, 1000 bps taker fees, in-play adverse selection). | Too volatile, costs > edge. |
| R6 | **No dispute-magnet markets:** phrase/mention/tweet-count markets, exact-value weather buckets ("temperature in DC at noon"), vote/ballot-count buckets, stale-source markets (data lags or contradicts the premise). | UMA discretion = tail risk no premium compensates. |
| R7 | **Every candidate must carry a committed resolution date** inside the horizon window. Undated ("will resolve eventually") legs are rejected no matter the price — unknown-duration capital violates the velocity mandate. | Capital lock-up risk. |
| R8 | **Diversify tails, don't buy hedges.** Within crypto, take *disjoint* scenarios (one leg dies only on a spike, another only on a crash) instead of paying premium to hedge. Manage correlation across the book by theme (see §5.1). | Cheaper at $1k scale; hedges eat velocity. |
| R9 | **Secrets never appear in logs, output, messages, or commits.** POLY_PK, API creds, Telegram token/chat, perps credentials: read at runtime, never echoed. | Operational security. |
| R10 | **Crontab is append-only** (after a backup copy): never rewrite or reorder existing lines from a bot. | Auditability of automated execution. |
| R11 | **Idle is a position.** When cash frees (fill, resolution, redemption), hunt the same day. If nothing qualifies, say so explicitly and park; never force a sub-band trade. | Velocity mandate + anti-forcing. |
| R12 | **Maker-order ops are FREE — never disqualify a trade on operational friction.** Placing, monitoring, and reconciling maker orders is automated (cron/code); there is no marginal labour cost. Pass / stay idle ONLY for: (a) no candidate that is both safe and +EV, (b) a risk-limit breach (tail, cap, correlation), (c) capital unavailable. Manage operational risk (ledger bugs, missed fills) with *process* — tests, on-chain reconciliation, invariants — never by refusing to trade. A small-but-safe +EV position is worth taking; "~$1 isn't worth the effort" is not a reason. | Owner-ruled 2026-12-13. Refines R11: "idle is a position" applies only when no safe/edge candidate exists or risk/capital blocks deployment — never when a qualifying candidate exists but looks like too much work for too little return. |
| R13 | **Central-bank decision legs are EVENT RISK, not free carry.** A deciding committee can surprise even when the book prices ≥0.85 "certainty" — unlike a mechanical price print (crypto daily), which cannot. Enter a CB-decision ladder ONLY when the decision is consensus-locked by a fresh official signal (pre-announced decision, explicit guidance, or a fully published decision dataset); otherwise skip, or half-size at most. | Owner-ruled 2026-12-15 after Chile Dec-2026: YES @ 0.870 ("no change"), the Bank of Chile MOVED rates, leg resolved NO → −100% (−$6.54) in ~4 days. See §10. |
| R14 | **No directional lottery legs in the carry book.** Carry entries are convergence legs only — near-certain side, entry bid 0.90–0.98 *(floor amended 0.93→0.90, owner 2026-12-25)*, mechanical or already-known resolution. Low-probability directional bets (e.g., a reach-YES bought at 0.23) are lottery tickets: they belong only in a sanctioned directional sleeve (§5.3 review gate) or as an owner-ordered standalone bet on a separate ledger — never inside carry, never sized by carry caps, never benchmarked by carry P&L. Near-certain NO-side protection legs (reach-50k NO etc.) remain valid carry under the scenario caps. | Owner-ruled 2026-12-21 after the reach-48k straddle round-trip: its +$67.27 (+135%) spike win was the single largest contributor to a +14.2% week whose honest carry rate was ~+$15–25/day. A lucky fill is evidence of luck or adverse selection — never a benchmark. See §9 baseline + §10. |
| R15 | **Spike-scenario cap: same-direction rally exposure ≤ ~10% of total portfolio value.** Aggregate carry invalidated by a single upward spike of one underlying (every reach-NO / above-NO / band-NO leg on that asset) must stay under ~10% of total portfolio value — stricter than the generic 20% tail cap (R8). Crash-side and non-spike groupings remain under R8's 20%. Enforced at deploy time (hygiene-cron room check); the cap binds hardest when spot trades near a strike, which is exactly when spike probability is rising. | Owner-ruled 2026-12-25 after the BTC $50,027 breach put ~12% of the book on the spike side (≥52k/≥54k NO + reach-54k/56k NO stack): one correlated +4–12% weekly rally would have erased ~$660 at once. R8's diversification logic applied to scenario *direction*, not just tail labels. |

---

## 3. What the measurements say (the "why" behind the filters — cite these when teaching)

- **The market middle is efficient.** Calibration studies (box-office: n=271 legs;
  sports: n=95) show legs priced 0.10–0.90 win almost exactly as often as priced
  (all |z| < 1). **There is no forecasting edge available; never select for opinion.**
- **The tails are systematically dishonest in the classic direction.** Longshot YES legs
  priced 0.02–0.10 won **0 of 149** box-office samples (z = −3.08); ≥0.90 favourites won
  **185 of 185**. Lottery tickets are overpriced; the mirror-image — *holding the
  near-certain side* — earns the premium. This is the entire edge being harvested.
- **But 185/185 ≠ zero risk.** A favourite at 0.965 is paid exactly for the estimate-vs-final
  / late-news tail that did, historically, almost never land. Size as if the tail exists,
  because at some point it will.
- **Fees + spread are the real opponent.** Median sports book spread ≈ 5¢; box-office
  ≈ 5.1¢; crypto-dip books ≈ 1¢. Taker fills donate most of the edge. This is why maker-only
  is necessity, not preference.
- **Favorite-longshot bias is the most replicated bias in prediction markets** — when
  teaching the owner why the strategy works, this is the citation.

---

## 4. Candidate eligibility (the scan gates)

A leg enters the candidate set only if **all** gates pass:

1. **Side:** the near-certain side only — entry cost (worst-case maker fill price)
   in **[floor(horizon), 0.98]**. The floor is **horizon-aware** since the S1 program
   (§11, encoded 2026-12-27): ≤24h to resolution → **0.90** · 24–48h → **0.95** ·
   >48h → **0.97** · unknown → 0.95; a live calibration-breaker alert adds **+0.02¢**
   (fail-safe tighter-only, capped at 0.98). *(Floor lineage: flat 0.93 → 0.90 owner
   ruling 2026-12-25, diversification away from a 40% BTC concentration; flat → horizon-
   aware under S1/A1, grounded in ladder-store calibration — losses at 0.80–0.90 appear
   by T−48h while ≥0.90 stays zero-loss at both horizons.)*
   Never buy a cheap YES longshot (R6/stat §3).
2. **Return band:** total gross return `(1−cost)/cost` between **1.5% and 11%**
   *(cap raised 4.5→11 in tandem with the 0.90 floor, owner 2026-12-25 — the return at the
   0.90 entry IS ~11.1%; under the old 5% cap the effective cost floor was 0.952 and the
   widened price band would have been a no-op. Above 11% in ≤96h = suspect the certainty)*
   (advisor default scan 0.8–5%; below = not worth the tail; above = suspect the certainty).
3. **Horizon:** resolves in **12–96 hours** with a committed date (R7). Rank by
   return/day, not total return.
4. **Liquidity:** book depth ≥ **100 shares** at our side's price level (crypto sleeves:
   ≥ 40 sh minimum, prefer ≥100), market volume ≥ **$3k** (crypto fast-scan: ≥ $20k).
5. **Spread:** top-of-book ≤ **2¢** (crypto/general) or ≤ **6¢** for box-office legs
   (their books are structurally wider; gate compensated by the 100-share depth floor).
6. **Theme exclusion vs current holdings:** reject legs correlated with anything already
   held (same country/election, same asset, same geo-political thread, GPU-Ornn prints).
7. **Structural exclusion:** sports (league-tag list + regex backstop `exact score|vs|
   draw|series score|moneyline|spread|over/under|win on YYYY-MM-DD`), phrase/tweet/mention
   markets, exact-value weather, vote-count buckets, stale sources.
8. **Payout certainty of the reference:** only clean single-source resolution (central-bank
   decisions, official price prints, Box Office Mojo finals, certified elections).
   **Single-source ≠ event-free:** central-bank DECISIONS are committee surprises until
   officially locked (R13) — gate them on a fresh consensus signal or half-size; mechanical
   prints (crypto dailies, BOJO finals, certified elections) carry no such surprise risk.

---

## 5. Sleeves and their specific rules

### 5.1 Fast-carry core (the engine)
Dated near-certainties (crypto bands/dips, central-bank decisions, settled politics).
- **Central-bank decisions carry event risk (R13):** enter only when consensus-locked by a
  fresh official signal, else half-size or skip. Measured proof: Chile Dec-2026 (YES @ 0.870
  → resolved NO, −100%) — a CB ladder is not free carry.
- Sizing per leg: **$100–240 core band (0.95–0.98)**; **$50–120 fat-tail zone (0.90–0.95)** — half-size phase-in until ~10 resolved legs in the zone earn graduation to core scale (owner 2026-12-25); total deployment = spendable − $20 floor.
- **Correlation map is mandatory before a multi-leg fill:** e.g. BTC-spike NO + BTC-crash NO
  + ETH-rip NO = disjoint tails, OK; three legs that die on the same move = one big bet, NO.
- **Redeploy allocation floor (owner ruling 2026-12-25):** each hygiene redeploy cycle gives
  non-crypto tails first claim on budget — target ≥30% of the cycle's spend on the best
  non-crypto gated candidates even at lower velocity, with GPU-tail (Ornn) legs queued
  first. Purpose: break the BTC≈40% concentration that pure-velocity ranking produced
  (§10, 2026-12-25). R11 still binds: the floor never forces a sub-band trade where no
  candidate qualifies — thin/absent non-crypto supply simply lets crypto fill the rest.
- **Spike-scenario cap (R15, owner 2026-12-25):** exposure invalidated by one upward spike of
  the same underlying stays under ~10% of total portfolio value — stricter than the 20% R8 tail
  cap. Worked example: with BTC at $50k and 52k/54k/56k strikes above, the whole above-NO /
  reach-NO stack is capped at ~10% of the book; spot sitting 4% under a strike makes that cap
  the binding constraint precisely because the rally probability is live. Crash-side legs keep
  the 20% cap (asymmetric by owner choice — the spike cluster was the observed concentration).
- **Residual carry tier (owner policy 2026-12-26):** when the engine finds 0 candidates two
  consecutive cycles (structural lull — holiday air-pocket, post-resolution quiet), up to $500
  of persistent unpinned may enter the slowest band-legal high-certainty legs (mark ≥97%, §4
  gates) at the touch, maker-side. These dollars are judged against **0% parked**, not engine
  velocity: the velocity mandate governs redeployment, not idle-capital utilization (R11's
  "park" refines to "park in a +EV slow carry when nothing qualifies"). Recall provision: sell
  the slowest residual leg if a ≥1%/day candidate would otherwise go unfunded (deep books make
  recall ≈ breakeven minus spread). Tail caps still bind; residual orders are labeled RESIDUAL
  in the tracked registry and are excluded from velocity-tier hunts.
- Bands resolve at fixed hours (crypto dailies 17:00 UTC, weekly dips Mon 05:00 UTC):
  keep a **recycle calendar** — expected landing dates and amounts drive the next hunt.

### 5.2 Box-office sleeve (added Dec-2026 after its calibration study)
- Only **opening-weekend brackets/thresholds** — never "total gross" long-dated legs.
- **Favourite side only**, cost ≥ 0.95; entry zone 0.93–0.97, **before estimates land**
  (Thu–Sat). After estimates, the premium grinds to <1% within hours: skip, don't chase.
- **≤ $150 per film** across all its legs (thin books); maker-only, bid at/below displayed
  bid or ask−1 tick, **never pay ask** (5¢ spreads). *(Exception 2026-12-25: Avengers Doomsday
  2nd-weekend NO-side stack, corrected family total $250.02 (+$100.02 over cap) — owner
  re-confirmed HOLD 2026-12-25 ~20:35 UTC (see §10 fifth-ruling entry + its CORRECTION block); the hygiene engine de-dupes by identical slug only, there is no
  per-family aggregation.)*
- Skip any leg whose bracket boundary sits within ~5% of the current projection
  (estimate-vs-final revision is the paid risk).
- **Never buy the cheap YES side of a box-office leg** — statistically the worst ticket
  in the sample (0/149).
- Resolution (Box Office Mojo finals) is low-dispute; weekly Wednesday cycle = excellent
  recycle cadence.

### 5.3 GPU / Ornn-print sleeve (the ONLY sanctioned directional exposure)
- **RE-ARMED 2026-12-25 (owner ruling, lever b):** carry-classified Ornn-print legs (near-certain
  side, §4 gates at the amended 0.90–0.98 band) re-enter the redeploy pool with queue priority
  in hygiene cycles (§5.1 allocation floor). The alerts-only stance below is lifted for carry
  entries; the 20% scenario tail cap still binds GPU adds. Rationale: the book's two best %-ons
  (+249%, +458%) are H200 GPU legs and the Ornn books run deep.
- Standing alerts (directional exposure, unchanged): B200 ≤ 8.30 → sell-NO alert; H200 ≥ 6.25 or
  B200 ≥ 8.85 → upside triggers (no new NO adds).
- **Directional** ladder deployments still require a **gate review before committing**: fresh Ornn prints,
  Monte-Carlo with **single-print volatility** (driftless MC underestimates the jump risk —
  a single monthly print has moved >6%), ≥ **10¢ edge vs live asks**, total ≤ **$140**,
  skip buckets with unverifiable print history.
- December sleeve held to resolution; no averaging down, no in-month panic exits.

### 5.4 Exit policy for legacy/long-dated holdings ("hold = buy" review)
Run this whenever asking "hold or exit?":
1. Ignore cost basis (sunk). Question is: *would I buy this today at today's price?*
2. Compute break-even horizon **H\* = ln(q/b) / ln(1+v)** where b = current maker-sellable
   bid, q = your true probability, v = the book's realistic recycle velocity (~1–1.5%/day).
   **Hold only if the realistic resolution horizon < H\*.**
3. Corollary (teach this): even with q = 1.00 (divine certainty), a 2.9% leg only beats
   recycling if it pays inside ~25 days. Slow favourites are *selling cheap optionality
   to strangers while paying them with locked capital*.
4. Execute exits as maker ladders (e.g. ask, ask+2¢, ask+3¢) sized across the whole
   position; unfilled = you keep the premium for now. Never market-sell into the bid.
5. Exceptions where holding was *mathematically correct*: short-unknown-horizon near-
   certainties (e.g. election-certification legs: H\* ≈ 48 days > realistic weeks) — same
   framework, opposite answer. No feelings, ever.

### 5.5 LP-rewards MM pilot (armed Dec-11 2026, 7-day measurement — `rewards_pilot.py`)
The only sanctioned two-sided quoting on the book, and it is a **pilot, not a business**:
- **Thesis:** Polymarket pays makers daily (`clobRewards.rewardsDailyRate`) for quoting
  within `rewardsMaxSpread` of the mid (note: that field is in **cents**). Question the
  pilot answers with money: do rewards exceed the adverse selection two-sided quoting buys?
- **Caps:** total footprint ≤ **$500** (inventory + resting quotes), per-market ≤ **$100**,
  ≤ 3 markets (all ×2 under the owner's 2026-12-25 sizing-scale ruling, commit `e66ef80`);
  the cash floor is re-checked every run, including same-run placements *(implementation
  carries `CASH_FLOOR = $60` — stricter than R3's $20; tighter-only deviations are accepted,
  audit 2026-12-27)*.
- **Market eligibility — quiet dated only:** non-sports, mid 0.70–0.90 with the
  pilot token as the **favorite** (owner-ruled 2026-12-13 post-kill; was 0.10–0.90),
  24h–14d to end,
  spread 0.2–6¢, pool **$3–80/day** (code `MAX_POOL=80` post-×2; pool size is a heat proxy — hot pools concentrate
  adverse selection), reward minSize fits the slice, and a hard blacklist of news-event
  classes: elections/candidates/polls, testimony, earnings, streamer/viewership live
  events, Netflix/chart markets, AI leaderboard markets, geopolitics. A market whose price
  can move on *unannounced outside events* is not quiet, however big the pool.
- **Quoting:** maker/post-only only (v3 fallback per §6); bids first — asks only against
  inventory actually held; quotes re-centered on the live `/book` mid every ~30 min and
  cancelled when drifted >1.5¢. No inventory accumulation beyond the per-market slice.
- **Kill rules:** (a) trading PnL (realized + MTM) < **−$20** → cancel all, freeze, hold
  inventory to redemption; (b) quoted ≥3 days but $0 rewards credited → eligibility
  mismatch, freeze; (c) day 7: verdict = rewards vs trading PnL, then wind down.
  Net > 0 → keep as a capped re-armable sleeve; net ≤ 0 → family retired, exclusion stands.
- **Post-kill amendment (owner-ruled 2026-12-13, unfrozen 09:51 UTC):** the kill rule
  fired 00:08:04 (trading PnL −$23.47 < −$20; the Tel Aviv 18°C mid-band pin was marked
  0.36→0.225 overnight — 95% of the loss — while the structural legs netted +$1.52;
  `pilot_kill_summary.pdf`). Unfrozen with: (1) favorite-only selection above;
  (2) Canada GDP leg dropped (mid 0.515, 0 inv); (3) **Tel Aviv maker exit ladder** —
  SELL the full inventory at best_bid + 1¢ (post-only, zero fees), re-posted to track a
  FALLING bid at most once/hour; no bid ever on an exit-ladder leg (no re-entry);
  (4) kill line unchanged, day-7 verdict Dec 17 21:00 reachable again. The high pools on
  the weather legs ($63–77/day) were the trap: pool size ∝ how hard the book is to quote
  ∝ forecast-revision adverse selection — selection on pool rate was anti-correlated
  with safety.
- **Reporting:** daily Telegram (~21:00 UTC) — per-market quote state, inventory, rewards
  earned, trading PnL. Day-7 message carries the VERDICT line.
- **Known interactions:** pilot BUYs reserve cash the fast-carry core recycles. If a
  high-velocity recycle needs the cash (e.g. a cascade redeploy), the pilot bids are the
  first thing cancelled — carry outranks rewards, always.
- **One fungible wallet, one strategy (owner-ruled 2026-12-12):** the wallet holds one
  fungible balance per token — any fill in a pilot market IS pilot inventory (positions-v2
  is ground truth for holdings; no per-source sub-ledger). **Provenance of a fill is never
  assumed:** it is reconciled on-chain (activity TRADE rows) before it is attributed. An
  earlier version of this rule wrongly called a dropped pilot fill a "user manual buy" —
  the real lesson is that an unexplained ledger/wallet gap is a bug signal, investigate it,
  never paper over it with a manual-trade story.
- **Pause mechanism (owner-ruled 2026-12-12):** a market can be flagged `paused` in state — fills still bank, resting quotes are cancelled, it is NOT re-quoted, inventory held to resolution. Used to halt the Tokyo/Tel-Aviv weather legs after a forecast-driven repricing dropped Tel-Aviv ~13% in 6h. **Weather-MM lesson:** "exogenous underlying" is weaker than assumed — city-temperature forecasts move intraday, so a re-centering MM in a trending weather market buys more into the fall (Tokyo stacked to 156 sh avg 0.550 vs mid 0.485 via repeated re-quotes). Weather is a directional forecast bet in an MM costume; do not size it as carry, and pause rather than fight a forecast shift.

### 5.6 Strategy-family review (Dec-11 2026, measured — settle future "why not X?" here)
| Family | Verdict | Evidence |
|---|---|---|
| Structural arb | **Excluded** | Inside one market YES_ask+NO_ask = 1+spread ≥ 1 (complement books — set arb is impossible). Cross-market negRisk basket scans found only **exhaustiveness traps** (missing "other" outcome ⇒ Σ asks 0.388 "arb" that can pay $0). True exhaustive baskets price to ~0.998 = noise. |
| Two-sided MM | **Pilot only** (§5.5) | Rewards program is the only paid form; raw spread capture is unlicensed adverse selection. |
| Perps/funding carry | **Excluded** | Basis carry ≈ 4–12¢/day at sleeve scale — two orders of magnitude below the book's velocity per unit of new operational risk (funding flips, liquidations, venue funding). |
| Hedging overlays | **Excluded, one exception** | Paying ~1%/cycle certainly to insure tails measured 0/149 & 185/185 taxes ~15% of yield. Revisit only if a single scenario ever threatens **>20% of equity** (current max ≈ 11%). |

### 5.7 Crash-wick GTC ladder sleeve (armed Dec-12 2026, owner-approved — `wick_ladder.py`)
- **R13 extension (owner-ruled 2026-12-16):** central-bank/rate DECISION and milestone
  (FDV / "first to hit") markets are added to `QUIET_BLACKLIST`. A 0.92 wick bid on them
  fills only in the surprise that zeroes the favourite — fill-into-disaster, the exact
  pattern Chile Dec-2026 proved on the carry side. The four resting clips on those markets
  were cancelled under the owner's open-order cleanup ruling; weather wicks remain eligible.
Parks otherwise-idle cash as **deep post-only buys (0.86–0.92) under near-certain short-dated legs**: fav-side bid ≥ 0.965, resolves 6h–12d, volume ≥ $2k. Fill = 8–14% in hours if it's a panic wick; zero cost otherwise. Cron `22 */6`.
Caps & guards: ≤ $250 / ≤ 5 legs / $50 clip; one leg per EVENT and **whole-event exclusion of anything on our book** (positions, resting orders, pilot events — a sibling band is the same scenario, not a diversifier); cash guard keeps raw − all reserves ≥ $100 and **cancels ladders first when carry/pilot need cash**. Fills held to resolution (no stops); kill: sleeve realized < −$50 → cancel + freeze.
Informed-wick doctrine: a wick is only buyable where one headline cannot flip the truth — CB-rate/data bands, weather. Blacklist beyond §5.5's adds `attend|summit|delay|openrouter|market share|certif|speaker|hormuz|trends` (attendance/news/leaderboard markets: there the wick IS the information). Measured on-chain stable yield (Polygon Morpho 3.8% / Aave ~3%) was rejected as parking at sleeve scale: < $1/mo on $171 vs one wick fill.
- **Hygiene cancel-test exemption (owner ruling 2026-12-26):** the full-wallet composite test (gap ≥2¢ + zero flow ≤px + short/converged) now SKIPS sleeve-attributed orders — any token present in `wick_state.json` logs `[wick-exempt]` and is never auto-cancelled; attribution covers re-placements (same token, fresh order id) and degrades fail-safe to pre-patch behavior if the state file can't be read. Deep-and-dead parking is the product (§5.7 "zero cost otherwise"); a real panic fill generates flow, which independently protects live wick orders from the test anyway. Trigger incident: the 19:25 Z tick cancelled the SpaceX-IPO parked bid ($49.96 @0.92, gap 7.8¢, flow 0/20, book converged 0.998) minutes after the 18:22 wick run placed it — with hygiene on */2 and wick arming every 6 h, uniform rules meant endless cancel/re-arm churn. Owner chose exemption over churn (question-tool ruling ~19:3x Z). Sleeve self-guards unaffected: kill-switch freeze, cash-guard cancellations, whole-event exclusion all still bind inside `wick_ladder.py`.

---

## 6. Execution mechanics (verified against the live API — the bug-free way)

**Order-lifecycle law (bug-hunt 2026-12-12, cost real PnL once):** a fully-filled order
disappears from `get_open_orders()` — any engine that reconciles fills ONLY from the open
list silently drops whole fills. Reconcile against (a) `get_order(id)` (still reports final
`size_matched`/status for matched orders) and (b) positions-v2 as ground truth, bumping up
(never down without (a)).

- Client: `py-clob-client-v2`, chain 137, **signature_type=3**, funder = proxy wallet.
- **Fee-enabled markets** (crypto bands/dips, GPU legs, some sports/box-office) throw
  `invalid POLY_1271 signature` on default orders → retry with
  `PartialCreateOrderOptions(version=3)`. Every script must carry this fallback.
- **NO-side maker price = (1 − YES bestBid) − tick.** Getting this wrong ships junk bids or
  crossed-book rejects. On any `post-only order crosses book` rejection: **re-quote from
  the live `/book`** (Gamma `bestBid/bestAsk` are stale under race conditions) and retry
  once — re-quoting follows R2: allowed while the new price still passes every §4 gate,
  abandoned the moment it does not.
- Outcomes are title-case: `["Yes","No"]`.
- **Tick size is per-market, not global** (lesson 2026-12-11, Suez 290+ leg): read
  `orderPriceMinTickSize` from the market detail BEFORE quoting. Ship-threshold/count
  families quote $0.01 ticks (0.969 rounds onto the 0.97 ask → "crosses book" rejects);
  crypto dailies use $0.001. "Ask − 1 tick" means one *market* tick.
- Gamma `endDate` can be stale/missing → scan both date-filtered and back-dated
  ("still accepting") event queries; undated-but-accepting candidates go to an *undated*
  bucket that is ENTER-able only if the question text itself implies ≤72h resolution.
- Price history: old CLOB endpoint retired → `data-api/v2/prices-history`, params
  `token_id` + `start`/`end` epoch **seconds** (no `interval` with start/end),
  ~30-day retention; filter pinned 0.02–0.98 prints for pre-outcome prices.
- Order objects come back snake_case (`id`, `asset_id`, `market`); cancel via
  `cancel_orders([ids])`. Match by `market` (condition id) — `asset` may be null.
- Balance accounting for "idle": raw USDC − Σ(resting BUY size × price). Positions may or
  may not include shares locked by resting SELLs — cancel-then-requote for any restructure.
- Post-only fill etiquette: bid one tick under the ask (joins queue as maker); if that
  crosses, you are at the touch and must bid one lower — still maker, never marketable.

---

## 7. Automation patterns

- **Advisory loop:** scan → LLM risk-review (probability the gain realises, resolution/
  dispute risk, concentration added to the stated book, ENTER/SKIP + USD size within
  spendable cash) → Telegram brief. The advisor **places nothing**; execution happens
  only on explicit owner approval or via pre-armed deployers (§7.2). Since owner ruling
  2026-12-28 (~22:3xZ) the verdict brief also carries a per-run **LLM spend estimate** —
  consumed tokens rounded up to the K and cost in cents, 'est.' labelled: every
  chat/completions attempt is accounted for (including retries whose completions came back
  empty; reasoning burns budget), from the response usage field when present, else the
  pricing fallback probed 2026-12-28 (qwen/qwen4-35b-a3b: $0.02/M prompt, $0.15/M
  completion); unknown model pricing degrades to tokens-only disclosure; unmeasured
  responses are counted and disclosed, never silently dropped. The same accumulator lives
  in `pmovement/pmv_lib.llm()` and surfaces on the movement digest (email body — this
  sleeve has no TG digest). The hygiene cron carries NO spend line because it consumes
  zero paid tokens: its APIs are free, and its 'openrouter' string is an exclusion-regex
  keyword only (owner question 2026-12-28, answered: "report LLM spend where it exists").
- **One-shot armed deployers** (the standard execution primitive): state file (JSON,
  idempotent, records deployed legs + skips), re-scan and re-quote live at trigger time,
  **skip-not-chase** if a leg repriced out of band, hard caps from the trigger's mandate
  (per-film/per-sleeve caps, $20 floor), Telegram ping on every action, self-expiry date,
  silent while merely waiting. Cron ~every 20–30 min until terminal.
- **Watchers:** hourly fill/kill watcher pings fills/cancels of resting orders;
  price-trigger alerts with once-per-print-date semantics for external series (Ornn).
- **Milestone studies:** any "is there an edge in X?" hunch converts to a data ledger
  (nightly capture, fixed day-1/5/10/20/30 report cadence) before a single dollar moves.
- **Ground-truth graders feed the gates:** every measured family gets a daily auto-grader
  against the ladder store (first instance: `ladder/calibrate.py`, S1 program §11 — grades
  newly resolved legs into `out/calibration_ledger.csv`, recomputes cell win-rates, and arms
  the hygiene cron's floor-tightening breaker). Sleeves earn evidence gates, not anecdotes;
  re-grade triggers are dated (temps family: ~7d depth ≈ Jan 3).
- **Bounded self-judging pilots** (§5.5): when a new family gets a "maybe", it gets hard
  caps, kill rules, a fixed end-date, a daily report, and a verdict line that can only be
  KEEP-capped or RETIRE — never "extend because it's early".
- **Order-hygiene cron (owner-ruled 2026-12-21, `10 */2 * * *` — `order_hygiene_cron.py`; owner moved :01→:10 same day; frequency raised 3h→2h 2026-12-26):**
  every 2h: (1) CANCEL any order meeting the composite "totally unlikely to fill"
  test — gap ≥ 2¢ below best bid AND zero sells at-or-below our price in the last 20 trades
  AND (≤24h to resolution OR bid ≥ 0.99 converged); (2) redeploy unpinned: normal tier
  ≥0.5%/day full gates down to the $20 cushion (owner ruling 2026-12-25: idle-capital
  mandate converged both floors to 0.5); if free cash still > $200, a RELAXED tier at
  ≥0.5%/day with the horizon window narrowed to 72–96h (owner ruling 2026-12-26: slow
  legs for idle capital) deploys the excess above $200; (3) else an explicit idle notice (R11).
  **Scope = the ENTIRE wallet (owner ruling 2026-12-26):** every position and resting order is
  treated as ours regardless of placer — this session, the other autonomous session, or hand.
  Hygiene, cancels, redeploy, tail caps, R15, reports, and the §9 tracker all act wallet-wide.
  The former "MY tracked orders only" boundary is retired; the cancel test now scans every open
  order (labels fall back to the market question when an order isn't in the tracked registry),
  so tracked-file collisions with the other session's tooling no longer shrink the hygiene scope.
  SELL-side orders are scanned and reported but not auto-cancelled (stuck trim ladders keep their
  optionality; a sell-side cancel test would need its own convergence logic before being armed).
  **Telegram discipline (owner ruling 2026-12-26):** cancels and deploys always notify; idle
  notices are throttled — the first idle after activity always sends, consecutive idles at
  most 1 per 12h (state in /tmp/opencode/hygiene_state.json); every message carries the
  post-run cash state (pinned · unpinned · raw). Verified by simulation: activity→idle sends
  at +2h then +14h; cold start sends at +0h then +12h/+24h; mixed sequences respect both rules.
  **S1 program gates (encoded 2026-12-27, owner-approved sequence; doctrine §11):** hunts and
  the R2 place-time recheck apply the horizon-aware entry floor (§4 gate 1) instead of the flat
  0.90; redeploy orders candidates by *measured* cell edge (rolling calibration ledger) ahead of
  raw velocity within each family block (GPU→non-crypto→crypto diversification order untouched);
  every cycle reads `/tmp/opencode/calibration_alert.json` and adds +0.02¢ to all floors while an
  alert is live (breaker notice sent once per distinct alert via `hygiene_state.json`); and every
  successful placement appends an entry-cell attribution row to `out/entry_cells.jsonl`.
  **Value-weighted rebalancer (chartered owner ruling 2026-12-28 ~22:0xZ; FULL spec + rulings in
  §12):** between the cancel test and redeploy, every resting BUY order and every hunt candidate
  is scored P(fill-before-resolution) × DF × forward-edge %/day as an ordinal ranking score
  (wick-sleeve tokens exempt — the owner exemption extends to resizing; SELL side stays scan-only).
  SHIPPED 2026-12-28 as PHASE="shadow" (score+log only, no actions): scores/components/actions
  journal to `out/order_scores.jsonl` — the fill-model calibration dataset. Phase gates: "divest"
  adds shrink-to-feed (lowest-score restings fund higher-score candidates in the same tick,
  deploy-order preserved via the shared `deploy_order()`), "full" adds merit scale-ups from
  leftover idle capital above the $200 reserve; ACCELERATE path reserved to owner = one-line
  dated flip of the PHASE constant, never unilateral. Churn guards (resizes are cancel+repost —
  `py_clob_client_v2` has NO amend endpoint, verified 2026-12-28, so every resize burns queue
  position): 1.25× relative hysteresis, ≤±25% step/run, 24h per-order cooldown
  (`hygiene_state.json.resize_cd`, crash-safe persisted), ≤6 resizes/run total, venue
  `orderMinSize` floor (sub-min target leaves the order untouched), non-crossing repost required;
  cancel-landed/repost-failed is disclosed loudly (`GONE-REPOST-FAILED`), never silently absorbed.
  Resize notifications join the Telegram discipline above (🔄, batched once per run, cash line
  included) and count as activity for the idle throttle. Eligibility gates, R2 re-verification,
  tail/crypto caps and the placement-order doctrine are unchanged — the rebalancer layers onto
  ruled doctrine, never replaces it.

---

## 8. Communication format (every advisory output)

1. **State first:** raw / reserved / spendable, open-position themes, expected recycles.
2. **Candidates as a table:** side, maker cost, total %, **%/day**, hours-to-end, depth,
   theme tag, and the *one-line failure scenario* ("dies only if BTC spikes +15% today").
3. **Rejections listed with the gate that killed them** (teaching + audit trail).
4. **Verdicts ENTER/SKIP with USD sizes** respecting R3/R4 and sleeve caps; maker price to
   post stated explicitly.
5. Plain language: explain every metric you use the first time it appears in a
   conversation (%/day, calibration, favorite-longshot bias, H*). The owner prefers
   pedagogy over jargon — treat every report as a chance to teach the method.
6. Never surface secrets (R9); Telegram alerts stay short, factual, emoji-labelled.
   Sender since 2026-12-11: **Adrbarocbot** — token + chat id read from
   `~/.config/opencode-telegram-bot/.env` (`TELEGRAM_BOT_TOKEN`, `TELEGRAM_ALLOWED_USER_ID`);
   chat 8529197997 unchanged. All project senders (carry_advisor, order_watch,
   boxoffice_deploy, rewards_pilot, gpu_print_watch, sports_ledger/report, disabled
   one-shots) were migrated together; `~/.hermes/.env` keeps only OpenRouter creds.

---

## 9. What "maximum return" means operationally here

Expected profile when run correctly: 1.5–5% per deployed cycle, 1–7 day cycles, win rate
approaching (never equal to) 100%, with the honest framing always stated: **the residual
loss risk is exactly the tail we are being paid to warehouse, sized so that no single
scenario can break more than one leg.** The compounding comes from recycle discipline —
the same dollar farming 40+ premiums a month — not from any single market's answer.

### Performance-honesty baseline (2026-12-21, owner-requested assessment)

- **Measured:** Dec 12–20 (8 days): $1,507.19 → $1,721.59 = +$214.40, avg **+$26.80/day (+1.78%/day)**, one −$7.54 day.
- **Honest decomposition:** ~$67 lottery rescue (reach-48k straddle, now R14-gated) + ~$125 unbanked convergence marks (~$400 face converging toward $1) + ~$25 realized carry. The sustainable underwriting is **~0.5–1.2%/day gross on deployed capital** — the 1.78% headline was luck-flattered and mark-flattered.
- **Structural facts to underwrite:** at 0.97 entry one −100% leg erases ~32 wins' worth of carry; clips are ≤$240 with no dollar floor (MIN_CLIP parameter = $0) so tails are capped; the window's regime was calm (BTC 44–47k range, ceasefire holding, no CB surprises) and regimes end; edge availability is stochastic (zero full-gate passes on Sunday nights); zero fees are a snapshot, not a guarantee; 10× scaling starts moving $5k–70k-deep books.
- **Instrument:** `status_report.py` §6 realized-vs-marked tracker (`out/realized_tracker.csv`) banks settled-leg P&L per run beside open marks. **Re-underwrite after ≥2 weeks: if banked-realized growth tracks marked growth, the edge is real; if marks run ahead without banking, the rate was regime.**

---

## 10. Incident & lesson log (operational mistakes — read before repeating a pattern)

A running record of real-money operational incidents: what happened, root cause, the fix
applied, and the durable lesson. Newest first. Cite the date. The point is prevention —
before building any new order-lifecycle, reconciliation, or scan code, check whether a
past incident already covers the failure mode.

### 2026-12-13 — Tel Aviv "phantom shares" re-sell loop (orphaned fill)
- **What happened:** the Tel Aviv 18°C exit-ladder SELL (102.9 sh @ 0.29) filled on-chain,
  but the pilot ledger never booked it. A stale re-post had cleared the order id
  (`ask_id=None`, `ask_matched=0`) without banking the in-flight fill, orphaning it. State
  still showed 103 sh with no tracked order → every cron run tried to re-sell shares it no
  longer held → repeated `not enough balance / allowance` rejections + a permanent RECON GAP.
- **Root cause:** order-id lifecycle bug — cancel→re-post resets `ask_id`/`ask_matched`
  *before* the fill is booked; a fill landing on the old id is lost to the ledger.
- **Fix:** reconciled state to on-chain truth via `book_sell` (exit loss routed to
  `dead_realized`; invariant tested: a dead-leg exit never moves structural P&L). Process
  rule adopted: **after any cancel/re-post or exit, reconcile state to on-chain positions
  before the next run.**
- **Lesson:** a SELL rejected "not enough balance" on a position you believe you hold =
  state/on-chain divergence — stop and reconcile, do not retry. Any order-id reset must
  bank in-flight/partial fills first. (Note: the weather token *was* sellable — the exit
  filled; the "not enough balance" was purely the phantom re-sell, not an approval issue.)

### 2026-12-13 — RECON-GAP-realized false positive after a dead-leg carve-out
- **What happened:** after the weather legs were marked `dead` and carved out of kill
  accounting, the realized cross-check compared the TOTAL ledger realized (includes the
  booked Tel Aviv exit) against the on-chain positions-page sum (excludes Tel Aviv — a sold
  position drops off the page). The $15.68 gap is structural, not a bug → the warning fired
  every run.
- **Root cause:** the check compared two different populations (total ledger vs page-sum of
  still-listed legs).
- **Fix (designed, pending apply):** compare STRUCTURAL realized (`realized − dead_realized`)
  against on-chain non-dead legs only — those agree to the cent (+1.27 vs +1.27).
- **Lesson:** when legs are carved out (dead/exited/redeemed), any ledger-vs-chain
  reconciliation must compare the same population on both sides. A sold/redeemed position
  legitimately drops off the positions page and makes the chain sum understate.

### 2026-12-13 — reasoning error: operational friction used as a disqualifier
- **What happened:** scanning for a home for ~$30 of idle cash, I passed on a qualifying
  small position partly because "the absolute return (~$1) isn't worth the order-management
  effort."
- **Correction (owner-ruled):** maker-order placement/monitoring/reconciliation is FREE
  (automated). Friction is never a valid reason to pass or stay idle. → codified as **R12**.
- **Lesson:** the only reasons to pass are no safe +EV candidate, a risk-limit breach, or
  capital unavailable. "Too much effort for too little return" is not one of them. (The $30
  pass was still correct — but solely because no safe/edge candidate existed in the window,
  not because of friction.) Percentage velocity is scale-invariant; size changes only
  (a) whether absolute profit justifies friction — moot now — and (b) how much a tail loss
  hurts, which makes *unfair* candidates more dangerous at larger size, not less.

### 2026-12-13 — scan misclassification: crypto & sports tagged "structural/safe"
- **What happened:** while scanning for safe near-certain markets, XRP price-band markets
  (crypto) and soccer markets (Al Hazem SC, "win the match") were classified as
  "structural/safe" candidates; a naive velocity ranking would have surfaced crypto as a
  "safe" park.
- **Root cause:** (a) the crypto-exclusion regex omitted `xrp`/`ripple` (and other tickers);
  (b) the sports regex missed team-name/league patterns ("…SC", "win the match",
  "Exact Score").
- **Fix:** exclusion nets must cover ALL crypto tickers and sports team/league patterns;
  always sanity-check a "safe" candidate against the known volatile/excluded classes before
  recommending. (API/screening detail in `polymarket_skill.md` §2.1, §7.)
- **Lesson:** a classification gap in a scan silently promotes banned classes (crypto,
  sports, weather) into "safe." Verify an exclusion net actually excludes — the same
  discipline as "verify a filter actually filters" (`polymarket_skill.md` §2.2).

### 2026-12-13 — Gamma pagination ocean buried the structural candidates
- **What happened:** scanning `/markets` and `/events` with `order=endDate&ascending=true`,
  the first 500–1500 offsets were an ocean of crypto 5-min/daily binaries (500+ per
  day-window); the structural/dated markets I wanted sat past the pagination cap → two
  consecutive "zero candidates" results before I realised the window/ordering was the cause.
- **Root cause:** endDate-ascending ordering + crypto/daily volume dominance at early offsets.
- **Fix:** narrow `end_date_min/max` to the exact target dates (skips the ocean) or paginate
  deep; never assume early offsets are representative. (Detail in `polymarket_skill.md` §2.1.)
- **Lesson:** "zero candidates" from a paginated scan is a filter/ordering suspect *before*
  it is a market fact — check the row distribution (by endDate, by class) before concluding.

### 2026-12-15 — Chile central-bank leg: "near-certain carry" was event risk (−100%)
- **What happened:** the pilot's Chile leg ("no change to the monetary policy rate at the
  December meeting", YES @ 0.870, 7.51 sh) resolved **NO** — the Bank of Chile moved rates.
  Full loss (−$6.54, −100%) over a ~4-day hold; the last live pilot leg to settle.
- **Root cause:** the fast-carry class listed "central-bank decisions" among near-certainties
  because the resolution source is clean and single-source — but a CB decision is a *committee
  surprise* until officially locked, not a mechanical print. The book priced a 13% surprise
  chance at entry and the surprise happened; nothing in the sleeve's gates distinguished
  "single-source resolution" from "event-free resolution".
- **Fix (owner-ruled):** R13 — CB-decision ladders enter only consensus-locked by a fresh
  official signal (pre-announced decision, explicit guidance, published decision dataset),
  else skip or half-size. Gate 8 and §5.1 amended accordingly.
- **Lesson:** mechanical prints (crypto dailies, BOJO, certified elections) cannot surprise;
  committees can. "Clean source" answers *who* resolves, never *whether* the outcome surprises.

### 2026-12-19 — Wick sleeve re-armed against owner rulings; FROZEN (gates must be checked at re-arm)
- **What happened:** the `22 */6` wick cron re-armed four clips ($100) after the owner had
  cancelled Santa in the Dec-14 cleanup: Santa ×2 (same-event duplicate + owner-dropped class),
  XRP reach-0.90 NO (vol $1.5k < $2k gate; fav-bid 0.955 < 0.965 floor; crypto melt-up
  headline-flippable — spot $0.79 needing +13.5% in 47h to flip the truth), Core PCE 0.4%
  (dead book, $36 vol). The status report's own assessment flagged all four CANCEL.
- **Root cause:** the cron re-arms from `wick_state.json` legs without re-running the §5.7
  gates or checking owner cancel-rulings. A sleeve designed to buy panic wicks will happily
  park bids in dead books and headline-flippable classes if nothing re-verifies at re-arm time.
- **Fix (owner-ruled 2026-12-19):** cancelled all four (−$100 freed), `frozen: true` + reason
  written to `wick_state.json` (line 318 of `wick_ladder.py` gates re-arms on the flag), and
  the freed $100 redeployed to the carry book (Doomsday OW <$400M YES @ 0.953, 3.95%/day).
- **Lesson:** gates are a *place-time* check, not a *once* check — every re-arm cycle must
  re-validate volume floors, fav-side bid floors, one-leg-per-event, and the owner's cancel
  ledger before a clip goes on the book. Dead-book clips earn nothing and XRP-class clips
  fill only in the disaster they were sized to survive.
- **Addendum (same day):** the reach-48k straddle leg (217 sh @ 0.23, owner-ordered unwind
  Dec-16, ladder died Dec-16 21:30 unnoticed) rode the BTC +5.1% spike to 0.545 and was
  sold into it @ 0.54 per owner ruling → **+$67.27 (+134.6%) realized**. Two lessons:
  (1) exit-ladder monitors must alert on their own death, not exit silently;
  (2) selling into a spike on a ruling beats holding a "get me out" position — the +137%
  mark was the gift, not the lottery.

### 2026-12-21 — Luck set the benchmark: straddle round-trip → R14 + realized-vs-marked tracker
- **What happened:** the reach-48k YES straddle (217 sh @ 0.23; owner-ordered unwind Dec-16;
  exit ladder died silently Dec-16 21:30) rode the Dec-19 BTC +5.1% spike to 0.545 and was
  sold into it per owner ruling → **+$67.27 (+134.6%) realized**. It was the single largest
  contributor to the +$214.40 eight-day window (+1.78%/day headline). The morning before the
  spike the same position was −45.7%; without the spike it is −$40 to −$50.
- **Root cause (of the measurement problem, not the trade):** the window's headline mixed
  three things — a directional lottery rescue, unbanked convergence marks, and ~$25 of true
  realized carry. Benchmarked against the lucky number, the strategy looks 2–3× better than
  it is, and that is how clip sizes creep.
- **Fix (owner-ruled 2026-12-21):** **R14** — no directional lottery legs in the carry book;
  standalone directional bets live on a separate ledger. **Realized-vs-marked tracker** added
  to `status_report.py` (§6): every run banks settled-leg P&L (resolution verified via gamma
  outcomePrices) beside open marks → `out/realized_tracker.csv` + cumulative state.
- **Lesson:** a lucky fill is evidence of luck (or adverse selection) — never a benchmark.
  Carry is measured in **banked dollars**, not marks; the tracker is the instrument that keeps
  the two honest. Underwriting baseline: ~0.5–1.2%/day gross with fat left tails (§9).

### 2026-12-25 — Owner diversification ruling: band floor 0.90, GPU sleeve re-armed, non-crypto allocation floor
- **What prompted it:** owner asked why deployments were "exclusively BTC and ETH." Audit: the book
  itself is diversified (6 tails; crypto ≈42% of marked value, BTC alone 40%), but *new money* kept
  flowing to crypto dailies because the hunt ranks by velocity and only crypto reliably cleared every
  gate at ≥1%/day. Concentration risk grows silently when the ranking metric, not the rules, decides
  allocation. The barbell's crash/spike split manages moderate moves only.
- **Ruling (owner, all three levers adopted):** (a) ≥30% of each redeploy cycle's budget goes to the
  best *non-crypto* gated candidates even at lower velocity (§5.1 floor, enforced by deploy()
  re-ordering GPU→non-crypto→crypto); (b) GPU/Ornn sleeve re-armed with queue priority (§5.3);
  (c) entry band widened 0.93→0.90 (§4 gate 1, R14) **with the tot cap raised 5→11 in tandem** —
  mechanical necessity: under the old 5% cap the effective cost floor was already 0.952 ((1−c)/c≤5%),
  so a price-floor widening alone would have been a no-op.
- **Trade-off accepted:** lower average win probability per leg (fat-tail entries at 0.90–0.95 pay
  5–11% gross) in exchange for tail diversification. The velocity mandate and R11 (never force a
  sub-band trade) are unchanged — the floor binds only where gated candidates exist.
- **Enforcement:** order_hygiene_cron.py (band gates 0.90/11.0 in hunt + R2, deploy() re-ordering);
  carry_advisor.py cost floor aligned 0.95→0.90 (advisory context only — it never places).

### 2026-12-25 — Sizing scale ×2 (×3 instruction moderated) + fat-tail phase-in guard
- **Instruction:** owner ordered "multiply all absolute dollar amounts by 3." Review found ×3 inert-to-harmful at current capital: no deposit was coming (owner confirmed), so $300 nominal clips would concentrate the book into 1–2 slow-recycling legs instead of 4–5 fast ones — the §9 banked edge (~0.5–1.2%/day) was measured on many small clips. Owner accepted the moderated package: **×2 core band**, **0.90–0.95 fat-tail zone at half-size** ($50–120/leg, $100 nominal) until ~10 resolved legs graduate it to core scale.
- **Scaled (×2):** per-leg core $100–240; nominal clip $200 (fat-tail $100); MIN_CLIP $50; R3 floor $20; relaxed reserve $200; BO $150/film; GPU ladder total $140; stash $300/clip $100/reserve $160; wick $250/clip $50/reserve $100/kill −$50; pilot $500 total/$100 per-market (code-anchored at its $250; doctrine had been stale at $150); boxoffice $450 sleeve/$150 film; pilot+BO cash floors $60.
- **Unchanged (ratios/percentages, not dollar amounts):** 20% tail caps, 40%-depth discipline, velocity tiers, price bands 0.90–0.98, spread/volume/depth gates.
- **Binding-constraint note:** at ~$520 raw the wallet — not these parameters — binds clip size today; the scale takes full effect only as resolutions grow spendable cash. Enforcement: order_hygiene_cron.py (constants + zone-aware nominal clip in deploy()).

### 2026-12-25 (second sizing ruling) — MIN_CLIP → $0, parameter kept
- **Owner ruling:** "Keep it as a parameter but bring it down to zero." Review confirmed the $50 floor had no substantive reason under full computer management: R12 bans friction-based disqualifications; thin-book risk is already controlled by the depth gates + 40%-of-depth clip cap + R2 re-verification; a dollar floor works *against* R8 diversification (fewer independent legs per dollar) and against the §9 small-clip engine (banked edge measured on many fast-recycling clips); the venue empirically processes sub-dollar orders (0.01-share dust fill). The $50 floor's only real cost that morning: three safe +EV candidates ($19–41 clips) skipped, ~$80 of edge parked.
- **Parameter retained at $0** as a fee-introduction buffer knob — §9 notes zero fees are a snapshot, not a guarantee; if the venue ever introduces maker/taker fees, raise MIN_CLIP to ~$10–20 (fee-aware) rather than deleting it.
- **Doctrine consistency:** §9 underwriting line updated ("clips ≤$240, no dollar floor"); enforcement in order_hygiene_cron.py (MIN_CLIP = 0.0). Zone nominals unchanged: core $200 (0.95–0.98), fat-tail $100 phase-in (0.90–0.95).

### 2026-12-25 (third ruling) — R15: spike-scenario cap ~10% of total portfolio value
- **Trigger:** risk scan after BTC breached $50,027: the no-spike stack (≥52k NO ×2 dates, ≥54k NO, reach-54k/56k NO weeklies) sat at ~$664 of ~$5,430 marked value ≈ 12.2% — every leg dies on one correlated +4–12% BTC rally. The generic 20% tail cap allowed it because it is measured per tail-side label, not per scenario direction.
- **Ruling (owner):** "Build in the doctrine that no more than approx 10% of the total value of the portfolio can be built in positions exposed to the same spiked risk." Codified as R15 (§2 table) + §5.1 bullet with the worked BTC example.
- **Enforcement:** order_hygiene_cron.py deploy() room check — any tail ending "-spike" is capped at 0.10 × total_val (stricter than the 0.20 general cap). Manual deploys follow the same check.
- **Status at codification:** BTC-spike ~$664 ≈ 12.2% > new cap ~$545 → ~$120 over. Forward-looking: new spike-side builds blocked; the existing overhang is grandfathered (owner ruling constrains *building*, no forced divestment ordered). Crash-side and non-spike tails remain under R8's 20%. ETH-spike ~$118 ≈ 2.2% — fine.

### 2026-12-25 (fourth ruling) — velocity floors 0.5%/day + crypto selection excludes BTC/ETH (idle-capital mandate) **[EXCLUSION AMENDED 2026-12-27: lifted and replaced by the per-market 5%-of-TV crypto cap — see the 2026-12-27 crypto-re-entry ruling below; velocity floors unchanged]**
- **Instruction (owner, chat):** "I have a lot of unpinned funds try to deploy some of it even if expected return is as low as .5% per day. If you go for crypto, choose other cryptos than btc or eth" (clarified: *other crypto than BTC or ETH*). Unpinned at ruling time: $1,957.02.
- **Encoded:** `VEL_NORMAL`/`VEL_RELAXED` 1.0/0.6 → **0.5** (tiers converge; machinery kept for future splits); new `BTC_ETH_RX` filter in hunt() over question+outcome strings removes BTC/ETH asset legs **before** book calls — alts (SOL/XRP/DOGE…) and all non-crypto tails remain fully eligible. TG deploy strings now interpolate the constants (stale "$100" text fixed → `RELAX_RESERVE`).
- **Measured effect at adoption:** the funnel dropped 86 markets / 172 token-legs from the 12–96 h pool; yesterday's status report confirms the prior placeable high-velocity feed was entirely Bitcoin-family → **zero fully-compliant candidates immediately post-ruling** (three near-misses, each missing the volume gate only: XRP-reach-$0.90 NO vel 3.26, Saičić vote-share NO vel 2.88, SOL-above-$55 YES vel 1.81).
- **Same-day one-shot volume waiver (owner: "admit all three"):** crypto vol gate 20k→$2.5k / non-crypto 3k→$1.5k for one run (14:16–14:17 UTC). Result: **PLACED Solana >$55 Dec-YES 204.1 sh @ 0.98 = $200.00 (1.83%/d)**; the XRP and Saičić near-misses aged out of candidacy pre-placement (holiday-book churn; multi-gate failures, not attributable from survivor-only logs). Standing thresholds restored immediately after (postcondition greps: 20000/3000 present, 2500/1500 absent); waiver-history comment left in deploy(); backups `.bak-20261225T135511Z-preVelFloorCryptoExcl` / `.bak-20261225T140219Z-preWaiverRun` (untracked, gitignored).
- **Enforcement:** order_hygiene_cron.py constants + hunt() filter; every 3-h tick inherits both rulings automatically.

### 2026-12-25 (fifth ruling) — BO/film exception accepted: Avengers Doomsday second-weekend stack ($220.02; +$70.02 over the §5.2 cap)
- **Trigger:** manual hunt+deploy run (owner directive "hunt for new markets and stack free funds", started 18:08 UTC) placed $100.02 into "Will \"Avengers: Doomsday\" gross at least $140M on its 2nd weekend?" — YES 106.4 sh @ 0.940 (fat-tail phase-in nominal $100; vel 3.66%/d; resolves 2026-12-27T12:00Z). Post-placement verification surfaced the other session's already-resting $120.00 into "…gross at least $150M on its 2nd weekend?" — YES 125.0 sh @ 0.960, same film/window/resolution hour. Combined second-weekend exposure: $220.02 = +$70.02 over §5.2's ≤$150/film cap.
- **Structural cause (not a gate failure):** order_hygiene_cron.py de-dupes candidates by identical slug only and sees positions + tracked_orders.json (own-session labels); foreign-session resting orders are invisible to hunt(), and no per-film/franchise aggregation exists anywhere in the deploy path. The placement honored every enforced gate, BO tail-room included (bucket ~$197 vs ~$1,094 cap at decision time). §2's "no exceptions without explicit owner order" bar is satisfied by the ruling below.
- **Ruling (owner, 2026-12-25 ~18:3x UTC):** menu offered — (1) accept as distinct strikes, (2) cancel the fresh $100 leg, (3) cancel/trim the foreign-session $120 leg, (4) codify a family cap into the engine. Owner: "1 I accept". The two strikes are treated as distinct instruments; **no divestment ordered** (same posture as the R15 grandfathering clause); option 4 stays open/unbuilt — hook point if ever pursued: a hunt() candidate filter grouping questions by franchise token.
- **Scenario math (record-time basis):** G ≥ $150M → payouts $231.40 vs $220.02 cost → **+$11.38**. $140M ≤ G < $150M → only the $140M leg pays $106.40 → **-$113.62** (counterintuitive mid-band: the bigger leg dies while the smaller wins). G < $140M → both void → **-$220.02 maximum loss**. Any future scan flagging Avengers-family concentration must cite this entry before acting.
- **⚠ CORRECTION (2026-12-25 ~20:1x UTC — measured post-fill; SUPERSEDES the scenario table above).** Gamma token→outcome mapping proves **every** Avengers-family instrument is **NO-side**; the table above misrecorded the hygiene leg as YES. Root cause: deploy()'s PLACED note truncates the question and omits the outcome side/token prefix, and post-placement verification listed questions without outcomes — the side was *inferred*, not measured (logging-patch proposal filed separately; not applied without owner order). Measured family composition (cost basis, $1/sh payouts): **(A)** hygiene NO ≥$140M — **FILLED** 106.4 sh @ 0.940 = $100.02, now a position (avg 0.940, val $100.02); **(B)** foreign-session resting NO ≥$150M — 125.0 sh @ 0.960 = $120.00 (outcome verified ['No'] via clobTokenIds map); **(C)** foreign-session earlier fill NO ≥$150M — 30.9 sh @ 0.971 = $30.00 cost ($30.33 marked). **Corrected scenarios:** G < $140M → all win → **+$12.28**; $140M ≤ G < $150M → (A) dies → **-$94.12**; G ≥ $150M → all die → **-$250.02 hard ceiling**. The shape INVERTS vs the misrecorded table: strong box-office upside is now the wipeout scenario — though the venue prices it as improbable (NO-140 @ 0.94 ⇒ implied P(G ≥ 140M) ≈ 6%; the NO-150 ladder @ 0.96/0.971 ⇒ ≈ 4%). Family commitment $250.02 exceeds §5.2's ≤$150/film by **$100.02**. **Owner ruling on the corrected figures (question-tool ruling, 2026-12-25 ~20:35 UTC): HOLD — exception re-confirmed.** All three instruments ride to resolution (Sun 2026-12-27 12:00 Z); the family stays $100.02 over the §5.2 cap as the recorded exception; no exit-sell and no cross-session cancel authorized. This re-confirmation supersedes the original pre-correction acceptance ("1 I accept"), which was priced off the wrong-side table. Instrument (B) rests in a foreign session's book — still outside this engine's authority; untouched absent an explicit order.

### 2026-12-25 (fourth ruling) — R15 owner override: BTC ≥$52k NO Dec-26 add-on
- **What happened:** owner reviewed the ban-free top-15 shadow board and ordered "place number 10" — the row explicitly flagged as R15-blocked (BTC-spike side ~$596 vs the ~$541 cap at the time). §2's preamble allows exactly this: hard rules carry "no exceptions without explicit owner order," and this was one.
- **Execution:** 96.0 sh @ 0.975 ($93.60, 3.12%/day, resolves Dec-26 17:00 UTC). 40%-depth discipline applied — book depth 240 sh capped the clip at $93.60 vs the $200 core nominal. Stacks on the existing ~78-sh position in the same market; no duplicate resting order existed.
- **State after:** BTC-spike ≈ $690 ≈ 12.7% of the ~$5.4k book — over the R15 10% cap by ~$150 *solely by owner order*. No further spike-side builds until Monday's weekly settlements drain the tail under 10%. The override is logged here, not silently absorbed: if this leg resolves NO (+$93.60) it banks into the tracker; if BTC prints ≥52k it is −$93.60 against a spike tail already over cap.

### 2026-12-25 (fifth ruling) — Owner clip override: $100 each on the three math-announcement NOs
- **What happened:** owner ordered "put 100usd on each of the three no bids" — the AI-lab-announces family (twin-prime conjecture, Yang-Mills, odd perfect number), all resolving Jan 1. Live books at order time: twin-prime 18 sh, Yang-Mills 21 sh, odd-perfect 200 sh — the 40%-depth clip discipline ($6–$75 clips) was incompatible with a $100 order, so the owner order overrides it for these three legs (§2 preamble mechanism).
- **Execution:** twin-prime NO 108.5 sh @ 0.922 ($100.04); Yang-Mills NO 106.0 sh @ 0.943 ($99.96); odd-perfect NO 106.7 sh @ 0.937 ($99.98). Total $300.08. All post-only maker bids at the touch — passive, no book impact, but on twin/yang we are now effectively the whole bid: exit liquidity is us.
- **Resolution note:** announcement-based NOs — the resolution terms' definition of "announces" (preprint? peer-reviewed? verified?) is the residual dispute surface; prices imply ~93–94% NO each (~1.1%/day blended, +$21.12 if all three land NO).
- **Execution-bug caught mid-order:** the first pass resolved all three searches to the same token (public-search returns the whole family event; first-match won) — Yang-Mills got placed once and twin/odd-perfect were silently skipped as "already resting." Caught by the placed/skip reconciliation, re-run with strict per-market keyword matching. Lesson: search-based token resolution must assert the matched question contains the family keyword, never accept first-match.
- **Addendum (22:2x UTC, sixth order):** owner extended the family — "100usd on the no bid of the hodge conjecture." Placed Hodge NO 109.8 sh @ 0.911 ($100.03, tot 9.77%, ~1.55%/d, resolves Jan 1; book 10 sh — thinnest of the family, we are ~10× the visible bid). Family total now 4 legs / $400.11; same override mechanism, same passive-post-only safety note, same "announces" dispute surface.

### 2026-12-25 (seventh order) — Board rows 35/40/45: two placed, one correctly stood down
- **Owner order:** "put 100usd on 35, 40 and 45" from the ban-free shadow board (ranks 31–45 tier).
- **Placed:** XRP dip-$0.60 December NO 105.3 sh @ 0.950 ($100.03) — spot $0.8185, 26.7% cushion to the strike, genuinely safe dip-NO; 40%-depth cap was $57 → **owner order overrides** (passive post-only). Ramsey R(5,5) announcement NO 103.8 sh @ 0.963 ($99.96) — 5th math-family leg, 40% cap $78 → same override.
- **Stood down (gates worked):** Ornn B300 Dec above-$14.50 NO — scan showed 0.900/1.76%/d at 21:34, but R2 at place time found the book converged to **0.997 bid / 0.30% tot** (below the 1.5% floor). Nothing to earn; no chase. Lesson reinforced: niche-market books move violently between scan and place — R2 is not optional.
- **State:** relaxed-tier velocities (0.83, 0.61 %/d) under direct owner order with free cash far above the $200 reserve; both tracked (#ord354045 labels).

### 2026-12-25 (eighth order) — Board rows 46/47/52/54/55/60: all six placed, $599.95
- **Owner order:** "put 100 usd on 46, 47, 52, 54, 55 and 60" — the tail of the ban-free shadow board.
- **Placed:** US-Canada tariff-agreement NO 103.2sh@0.969 ($100.00, depth override: 40% cap $47); measles ≥9500-cases **YES** 103.4sh@0.967 ($99.99, depth override $94); Iran-airspace-closure NO 103.0sh@0.971 ($100.01, depth override $78); Hamas-disarm NO 102.8sh@0.973 ($100.02, within discipline); Russia-Ukraine-ceasefire NO 102.0sh@0.98 ($99.96); **P vs NP announcement NO 101.7sh@0.983 ($99.97 — band-ceiling 0.983>0.98 by owner order)**. All ~151h horizons (resolve ~Jan 1).
- **Overrides (owner order, logged):** velocity — all six sit at 0.27–0.56%/day, *below* the 0.6% relaxed-tier floor; band ceiling — row 60 at 0.983; depth — rows 46/47/52 above the 40% cap on thin books. Passive post-only throughout.
- **Second resolver bug of the night, caught by R2:** loose family keywords ("measles cases", "p vs np") matched *sibling brackets* — the 10,000-case measles market (YES 0.766) and the "P vs NP proven unequal by 2027" market (NO 0.575). Both were correctly rejected by the tot≤11 gate; strict full-token matching (threshold number / year phrase) then placed the intended legs cleanly. **Lesson: board-row orders must match the distinguishing token (threshold, year, side), never the family keyword.** Note the siblings were actively repriced with real flow (10k-measles YES 0.766 on heavy volume; P-vs-NP-2027 trading 0.425/0.575) — math/health optimism flow exists inside these families, and our legs sit in different brackets of the same events.

### 2026-12-25 (ninth order) — Board row 74: "Raising The Cannons" top-US-Netflix YES, $100.01
- **Owner order:** "put 100 on 74" — the Netflix chart row from the deep-tier board (rank 74: "top US Netflix show this week", YES @0.910, 2.30%/d, ~103h).
- **Placed:** YES 109.9 sh @ 0.910 ($100.01), passive post-only bid at the touch.
- **Overrides (owner order, logged):** (1) R6 chart/leaderboard family — Netflix's official weekly top-10 is mechanical, but the family ban was standing; (2) spread gate — displayed book 2.4¢ > 2¢ cap; the gate's adverse-selection rationale targets taker fills, and a resting bid at the touch pays no spread; (3) depth — visible 100 sh capped clips at $36 under the 40% rule.
- **Strict-match note:** the resolver asserted both "raising the cannons" AND "top us netflix" in the question after the deep-tier dedupe leak (the #2-global sibling had been shown earlier); full question confirmed "top US Netflix show **this week**" — the weekly-list window is the resolution surface.

### 2026-12-26 (tenth order) — Chatbot Arena "no company hits 1550" YES, $50.01 (owner-ordered)
- **Owner order:** "put 50USD on No company hits 1550 on Chatbot Arena in 2026" — from the broad-scan Tier 4 (sport-only exclusion board).
- **Placed:** YES 63.3 sh @ 0.790 ($50.01, 4.53%/day, resolves Jan-1 04:59 UTC; book 444 sh, spread 2.0¢).
- **Overrides (owner order):** R6 leaderboard family; band floor (0.790 < 0.90); tot cap (26.6% > 11). Booked to the **directional ledger** per R14 (owner-ordered standalone bet outside the carry band) — active ledger now $171.47 across 3 bets.
- **Resolver note:** first attempt matched the sibling "Will OPENAI be the first company..." market (0.146, 4.8¢ spread) — the book-sanity gate stood it down; strict "no company" matching then resolved the intended market. Third sibling-bracket near-miss of the day family — the strict-matching rule is now load-bearing, not advisory.

### 2026-12-26 (eleventh order) — BTC ≥$46k Dec-27 YES, $100.01 (owner-ordered, depth override)
- **Owner order:** "Put usd 100 on BTC ≥$46k Dec-27 — YES" — the clean Tier-1 row from the broad-scan board.
- **Placed:** YES 103.0 sh @ 0.971 ($100.01, 2.18%/day, resolves Dec-27 17:00 UTC; R2: book 78 sh, spread 0.5¢, tot 2.99%).
- **Override:** the 40%-depth cap allowed only ~31 sh ($30) on this book; the owner's $100 order supersedes it (passive post-only bid — no book impact). Band-legal, crash-side, not held — the cleanest new row on the board, just thin.
- **Resolver note:** first attempt missed because the market ranked below the 700-page volume window (Christmas-eve sports flooded the ordering); a 1,500-window substring resolve found it. Pagination windows on this venue must assume >1,000 during event-heavy nights.

### 2026-12-26 — Owner ruling: FULL-WALLET OWNERSHIP (scope boundary retired)
- **Ruling:** "From now on, consider that you own all the positions on polymarket. Regardless whether they were put in by you, by another session or by hand."
- **What changed:** the §7 hygiene scope line ("MY tracked orders only — the other session's clips stay untouched absent a ruling") is retired. Hygiene, cancels, redeploy, tail caps, R15, reports, and the §9 banked tracker now act wallet-wide — they mostly already computed wallet-wide; *management* becomes wallet-wide too.
- **Enforcement:** order_hygiene_cron.py's cancel test now scans EVERY open order (not just the tracked registry); labels fall back to the market question, so the tracked-file collisions with the other session's tooling no longer shrink hygiene scope. SELL-side orders are scanned and reported but not auto-cancelled (trim ladders keep optionality; a sell-side test needs its own convergence logic before arming).
- **Wallet-held directional exposure (flagged, not rebooked):** positions the other session placed that are directional in character — US-strike-on-Cuba **NO** 150 sh @ avg 0.883 = $132.45 cost *(side label CORRECTED 2026-12-28 after position-level verification — this entry originally read "YES"; the bet was and resolved as NO)* (below band floor, geopolitical), Xiaomi best-Chinese-AI YES $108 @0.90, Musk tweet brackets — are now managed as ours for risk/review purposes and flagged as wallet-owned directional exposure in reports. The directional ledger remains the register of owner-ordered standalone bets; it is not retroactively rewritten.
- **Consequence to watch:** cancel authority now extends to orders we did not place. A stuck order from the other session that meets the composite test will be cancelled with the actor noted in the Telegram — that is the ruling's intent, but it makes cross-session attribution worth keeping in the log.

### 2026-12-26 — R15 spike-stack trim executed (owner: "Trim the spike stack bar under the 10%")
- **State at trim:** BTC-spike carry stack $626.69 marked (reach-56k $312.91 + ≥52k Dec-26 $172.78 + reach-54k $101.04 + ≥54k Dec-26 $39.92) = 11.4% vs the $550.78 cap — over by owner override since the ≥52k Dec-26 add-on.
- **Method:** §5.4 maker ladder first (SELL 104 @ 0.994 inside the 0.993/0.995 spread) — unfilled; cancelled and executed a **taker sell-limit at the bid** (104 sh @ 0.993, filled 08:26:26, $103.26). Deviation logged: the owner's outcome directive ("under the 10%") superseded §5.4's ladder-preference on a converged book where the spread was 0.2¢ (cost $0.21); the venue's post-only enforcement rejected the bid-price sell until placed non-post-only via the raw client.
- **Result:** stack ≈ $523.3 marked = **9.50% < 10%** ✓. Realized +$4.06 vs the 0.954 cost; position 314.8 → 210.8 sh. Bid depth absorbed the sale (600→496 sh).
- **Residual note:** the ≥55k-Dec-31 NO ($69.88) sits on the DIRECTIONAL ledger (R14) and is outside the carry cap by design; total rally exposure incl. it ≈ $593 (10.8%) — flagged, not counted against R15.
- **Bookkeeping:** the partial sale is a manual trim; the §9 realized tracker books fully-settled legs, so the +$4.06 rides in cash until the leg settles Jan-1 (no double-count risk).

### 2026-12-26 — Residual carry tier adopted (owner: "what if I can never put the entirety of the unpinned to work?")
- **The challenge to the prior stand-down:** the January GPU touch-level ladder was rejected on velocity (0.078%/day) and §5.4 H\* (2.9d vs 36.8d hold) — measured against the engine's *next candidate*. Owner's counter: structural lulls are real (the 08:01 and 08:17 hunts both found zero candidates), and for capital that can never find engine work the comparison is against **0% parked**, where a slow high-certainty carry is +EV.
- **Math codified:** $500 at touch (0.981–0.982, ~98% marks) = expected **+$5.41 / 36.8d (+1.08%)** vs $0 parked; tail −$500 at ~1.75% (GPU print spike). The velocity mandate is refined, not broken: it governs engine redeployment, not idle-capital utilization. §5.1 now carries the residual-tier bullet.
- **Execution:** $501 across three *distinct* January GPU NO events — B200 <$11 (170.1 sh @0.982), B300 <$14.50 (170.2 sh @0.981), H100 <$3.70 (170.1 sh @0.982). One-leg-per-event (§5.7 principle): B300's $14.50/$15.00 brackets are one index, so one bracket only. GPU tail → ~$1,088 = **19.7% < 20%** cap.
- **Fill caveat (honest):** converging legs fill only as sellers come — B300's book is deep (3,190 sh bid, fills readily); B200 (29 sh) and H100 (22 sh) are thin, so those orders may rest a while. "Deployed" ≠ "earning" on day one; that's accepted for GTC residual.
- **Recall provision:** if a ≥1%/day candidate would otherwise go unfunded, the slowest residual leg is sold (deep books ⇒ ~breakeven minus spread). Dry powder after deployment: ~$90 — thin; the conservative $375 variant (3×$125) remains available if the owner prefers more powder.

### 2026-12-26 — Owner directive executed: near-zero-fill-probability sweep (full wallet)
- **Directive:** *"Remove any open orders with a close to zero prob of filling"* — executed under the FULL-WALLET OWNERSHIP ruling earlier the same day (§7 scope line retired).
- **Method (measured, not asserted):** per resting BUY order — live `/book` proximity (limit vs best bid/ask), authoritative tick, sidedness, remaining $; spot-vs-threshold distance for crypto legs (Binance); gamma `endDate` windows; engine-codified cancel-test criteria cross-checked; ownership hard-filter (tracked-registry match) before any manual cancel.
- **CANCELLED (2 legs, $211 of pinned capital released, both verified OFF THE BOOK):**
  - *ETH dip-1300 NO weekly* — $21 clip; bid 0.969 buried **1.7¢** below the 0.986 touch; ETH spot $1,570 = **17.2% cushion** over the 1,300 trigger inside a weekly window.
  - *BTC ≥40k YES Dec28* — $190 clip; bid 0.971 buried **1.7¢** below the 0.988 touch; BTC spot $49,127 = **18.6% cushion** over the 40k floor with ~48 h to resolution.
  - Ledger synced: ours-now-resting = Ornn H200 Jan NO ($50) only.
- **KEPT with measurements:** Ornn H200 Jan NO (0.3¢ off touch, tight book) · the residual-tier January GPU trio (~$167 × 3, sitting AT touch) · 14 further orders ≤0.6¢ buried. Full-wallet verdict: 21 scanned → 2 cancelled → **19 remaining: ZERO dead-candidates**.
- **WATCH list (NOT cancelled — fails the codified composite test; left to the engine's own 3-hourly scrutiny):** Raising The Cannons S1 top-US-Netflix $100.01 @0.910 (gap 2.6¢ BUT flow 3/20 sells, ends Dec-30) · Ramsey R(5,5) AI-lab $99.96 (1.4¢) · Hamas-disarm Dec-31 $100.02 (1.3¢) · XRP-dip-$0.60-Dec $100.03 (1.1¢) · Russia×Ukraine-ceasefire Dec-31 $99.96 (1.0¢). Ages ≤0.5 d.
- **Incidental disclosure — engine logging gap, first real occurrence:** the Sat 09:10 hygiene run logged `PLACED Avengers ≥$135M $22.69 @0.979`, but the venue **REJECTED** it (`auth/api-key` 400 "Could not create api key" + `/order` 400 "invalid POLY_1271 signature"); the token never appeared in any book snapshot. The stale tracked entry was dropped during ledger sync. Avengers-family accounting therefore UNCHANGED at the re-confirmed-HOLD level (filled A + C only; instrument B's resting order also no longer on the book as of this scan — it moved overnight, resolution Sun 12:00Z unaffected either way). Strengthens the still-proposed-not-applied PLACED-log patch: **confirm venue acceptance before tracking**.
  - **CORRECTION (Sun 2026-12-27 ~07:4x Z, evidence = status_report §5 positions):** this disclosure was HALF WRONG. The ≥$135 M leg DID exist as a **filled position** (23.2 sh, entry $22.71, marked 0.998 at Sun 07:38 Z, resolving same-day 12:00 Z). A resting-orders-only book check cannot distinguish "venue rejected" from "placed-and-instantly-filled" (a 0.979 bid on a converging BO book crosses immediately); the auth/signature 400s were noise around a placement that ultimately succeeded (rewards_pilot.place's retry/fallback path). LESSON UPGRADED (third verification-blindness of the week): confirm fills via POSITIONS/trade tape before ever declaring a rejection or phantom. The proposed logging patch must record order id + confirmation source + fill-status poll. **Family accounting corrected:** A $100.02 + C $30.00 + D($135 M NO) $22.71 = **$152.73 wallet-held across three NO-side instruments** (D's side inferred from mark coherence: all three siblings mark ≈0.998 ⇒ venue prices P(cross any threshold) ≈0.2 %), all resolving Sun 12:00 Z; face collection if all win ≈ $160.50 on $152.73 cost. The family-guard ruling stands on its own merits regardless (owner froze extension; engine attempted twice).
- **Auth-noise observation:** `[py_clob_client_v2] auth/api-key status=400` recurs at EVERY client init, yet cached credentials carried all reads AND the write path (cancels + hunt verified after the noise). Watch item: if key-creation stays broken and cached creds expire, writes will fail.
- **Post-sweep hunt & deploy (owner directive; engine live cycle 09:34Z):** wallet-wide cancel test → no triggers · cash: raw $2,211.92 / pinned $1,980.98 / **unpinned $230.94** (the sweep returned $211 to dry powder; the residual-tier recall provision stands) · normal & relaxed tiers: **0 candidates ≥0.5%/day** → nothing deployed; idle held per R11 ("idle is a position").
- **Morning anomalies explained:** the missing 06:10 hygiene tick = that run crashed mid-flight on the same venue auth/signature glitch (no `[done]` line; 00:10/03:10/09:10 all completed) · the collector's overnight oddity was benign: one ~5 h `running` pass (03:52→08:52) serialized the :52 slots; Pass 1142 finished ok; 39,851 Sat snapshots written.

### 2026-12-26 — New-Year window-waiver attempt: faithful refusals under the tail cap; single-leg override B′ placed (Díaz-Canel President NO)
- **Ruling chain:** owner *"Hunt and deploy. Propose options"* → widened scan (engine-faithful gates; window opened to 14 d, band ceiling to 0.995, velocity floor to 0.10 %/d; exclusions/held-slugs untouched): **24 candidates**, led by six at 0.9–2.0 %/d blocked by ONE dimension — the 96-h window (year-end cluster resolving ~Jan 1, hrs≈128). Owner picked Option A: one-time window waiver, greedy velocity 4 legs ≈ $274.50.
- **Faithful execution → ALL FOUR REFUSED, nothing force-placed:** run through the engine's own `deploy()` (cancel-test phase dry-run-isolated, write-mode flipped only for the deploy path). Three legs died on the **OTHER-tail cap breach**: bucket cost $1,472.16 vs cap $1,105.76 on total_val $5,528.79 → room **−$366.40 before any add**. The fourth (Israel×Iran YES, GEO — which HAD $484 room) died on **R2 degradation at place time**: bb 0.910→0.900 ⇒ tot 11.11 % > 11 % cap, spread glued at the 2.0 ¢ limit, depth 1148→2441 sh. Structural finding logged: the OTHER bucket was already over its own cap from SAME-DAY multi-sleeve stacking (wick clips $200 + GPU-session clips + carry stack + legacy positions) — every non-crypto add was hard-blocked regardless of candidate quality. Room elsewhere then: GEO $484 · GPU $768 · BO $886 · EQUITY $1,006.
- **Owner ruling B′ (~21:3x Z): explicit single-leg cap override.** Lean live path, every quantitative gate enforced fresh (bb 0.908 / ba 0.912 / bd 180 / spr 0.4 ¢ / tot 10.13 % / vel 1.90 %/d ✓): requested $100 was cut by the codified **40 %-of-visible-book-notionals discipline to $65.21** (thin book ⇒ thin clip) → **71.8 sh @ 0.908 post-only GTC**, oid `0x19563b4a…`, venue-verified resting, ledger entry written (`Díaz-Canel President NO ($65 waiver-B')`), TG notice sent ✓. Sibling *leader* market stood down (same-driver concentration + thinner book). From the next tick hygiene manages this leg under the NORMAL composite cancel test — no exemption attaches (engine-tracked carry, not sleeve property).
- **Cap accounting disclosed:** OTHER $1,472.16 → **$1,537.37 = 27.8 % of TV** (breach −$366.40 → −$431.61) pending organic drain; nearest settling catalyst = Avengers BO family Sun 12:00 Z (frees the BO bucket's $219.79, NOT other). Post-place cash: raw $1,793.18 · pinned $1,555.24 · unpinned $237.94 · 17 open orders.
- **Also logged same evening:** our Ornn $49.97 January-GPU clip **FILLED between the 19:25 and 20:10 ticks** (position-verified: 51.2 sh, entry $49.97, mark ≈ par — residual/carry thesis intact to resolution); wallet book churned heavily during the day (21 morning orders → 16 pre-place; ~$325 of collateral converted to fills/exits, per-leg attribution available via trade tape on request). The 20:10 cron tick simultaneously proved the wick-exemption patch in production (four `[wick-exempt]` lines, zero triggers).

### 2026-12-26 (late ~22:3x–23:0x Z) — Owner package A: Avengers-family guard landed ahead of the tick + window-waiver W2 deployed Israel×Iran YES $100
- **Directive:** *"Hunt and deploy unpinned"* ($237.94 free). Fresh widened scan (engine-faithful gates/exclusions/holds; 27 visible candidates): exactly **ONE IN-ENVELOPE hit — and it was Avengers-family**: *"Will 'Avengers: Doomsday' gross at least $130M on its 2nd weekend?" NO @0.94/0.95*, resolving **Sun 2026-12-27 12:00 Z = the family's exact resolution instant**, vel 11.3 %/d headline on a 13.5-h fuse. The engine would have placed it autonomously at the 00:10 Z tick (passes every normal-tier gate; slug-dedupe is blind to sibling bands of one event) — the **third** family-extension attempt of the day (two prior: the 09:10 Z $135 M-NO — logged in the sweep entry as "venue rejected", **CORRECTED Sun 07:4xZ**: it actually FILLED, position-verified $22.71, see the correction block there — and tonight's $130 M candidate that the guard now blocks).
- **Ruling (package A), executed both halves before the tick:**
  - **(1) Family guard:** `FAMILY_HOLD_RX` (`avengers[:\s–—-]*doomsday`, re.I) inserted into `hunt()`'s filter chain — dated/sunset (**remove at Sun 12:00 Z resolution or owner release**). Verification: regex unit tests 4/4 incl. negatives · end-to-end `hunt(0.5)` against LIVE gamma returned **zero rows, zero family leaks** · pushed `5ca0611` ahead of schedule (landed 22:34 Z). Patcher incident disclosed: first insertion landed mid-multiline-statement (WEATHER regex spans lines) → compile gate caught it PRE-commit, restored from backup, re-anchored to the byte-known WICK-loader tail; no bad state ever reached git or cron.
  - **(2) Window waiver #2, single leg:** *Israel×Iran ceasefire continues through Dec 31?* **YES — 109.9 sh @ 0.910 = $100.01, 1.88 %/d over 126.5 h.** All quantitative gates re-verified FRESH at place time (book deeper than scan: depth 1276, spr 1.0 ¢, tot 9.89 %); GEO bucket compliant (+$484 room); ONLY the 96-h window waived, per the Option-A precedent tonight. Venue-verified resting, ledger written (`waiver-W2` label), TG notified. Unpinned remainder **$137.93**.
- **Concentration disclosure (due-diligence find):** the same-event position probe surfaced **five pre-existing regional holdings ≈ $600 cost** — incl. *ceasefire-through-Dec-28 YES 263 sh @ $252.85* (this morning's vanished FOREIGN resting order evidently FILLED during the day churn), US×Iran ceasefire legs ×2, Iran-airspace NO, US-Iran-deal NO. The new leg deepens a correlated Middle-East-continuation cluster; the GEO scenario cap remains the codified governor and it passes — noted for tail reporting, not blocking.
- **Offered-and-declined:** Jumanji Open World band-market NO ($136 @0.989, 1.98 %/d, 13.5 h) — advisor dissent logged (band-edge lottery on FINAL non-estimate grosses; one $45–50 M print erases the clip); owner did not select it.
- **Unchanged blockers:** the year-end OTHER cluster (Díaz-Canel siblings, OpenAI/Google best-model races, Taylor-Swift, Hadwiger-Nelson…) stays cap-blocked (breach −$431) absent a further override; slow-carry GEO residue (blockade-end NO 0.19 %/d) available if the residual tier is ever stretched again.

### 2026-12-27 (~07:4x–07:5x Z) — Owner ruling: CRYPTO RE-ENTRY with a per-market 5 %-of-TV leash
- **Ruling (owner's words):** *"You can relax my rule on entering crypto markets. However enforce that no more than 5% of the total portfolio value can be in any crypto market."*
- **Effective semantics (implemented):** the 2026-12-25 BTC/ETH entry exclusion is **LIFTED** — every crypto asset (BTC, ETH, alts) is now hunt-eligible. Replacement leash, enforced verbatim: **existing marked position value + resting-order cost + the incoming clip on any single crypto market ≤ 5 % of total_val**, slug-attributed. The cap **stacks with** (never replaces) the generic 20 % / R15 10 %-spike scenario-tail caps — stricter of the two binds. Alts were always eligible; they inherit the same per-market cap. Manual/off-engine crypto placements must honor it too (no code path bypasses `deploy()` for sanctioned money, but the doctrine binds hand-placed legs as well).
- **Enforcement points (order_hygiene_cron.py, commit pending-push with this entry):** `CRYPTO_MARKET_CAP = 0.05` + `CRYPTO_MARKET_RX` constants · hunt() computes a `crypto` flag per candidate (exclusion skip removed) · §3 builds `spend_by_slug` from positions (marked `current_value`) **plus** resting BUY orders (remaining cost, cid→slug cached) · deploy() adds the crypto room term with its own `[skip …] crypto 5% market cap (spent $X of $Y)` note before the generic cap check; clip shrinks into partial room exactly like the tail-cap path.
- **Regex QA:** 13/13 false-positive suite (Ethiopia/Ethereum-word/Sol-restaurant/DOTween/Tone-deaf/Hype-cycle negatives pass; Bitcoin/XRP/Dogecoin/Solana positives catch). Collision-prone bare tokens (`sol`, `dot`, `ton`, `hype`) deliberately dropped — residual under-capture risk accepted and noted; over-classification fails SAFE (stricter cap applied to an innocent market).
- **Verification chain (all measured, nothing asserted):** spend attribution built 66 slugs, top values reconciled against an independent probe (reach-56k $210.06 ✓) · patched `hunt(0.5)` immediately surfaced the relaxation's first effect — *"Will Bitcoin reach $52,000 December 21–27?"* crypto=True, vel **10.51 %/d**, bb 0.915, tail BTC-spike · cap math precomputed on it (binding = min(spike-bucket room $183, market room $278) → nominal $100 fat-tail clip fit the $168 budget) · synthetic-row demo printed the exact expected binding room ($67.60) and the live R2 recheck **correctly refused** the synthetic stale bid · Avengers-family guard re-verified leak-free post-patch (zero rows).
- **Honest non-result:** minutes later, the production run found the $52k candidate GONE (envelope back to just the cap-blocked Wham!). Cause not conclusively established — a gamma lookup by guessed slug returned empty; it either RESOLVED/exited the universe (year-end weeklies converge at this velocity) or drifted through a hunt gate (spread/depth/band). Unresolved ≠ concerning: refusing to chase vanished quotes is precisely what the place-time re-verification exists for. Zero placements this cycle; ledger untouched.
- **Current-book compliance under the literal per-market reading: FULLY COMPLIANT** — largest single crypto market exposure = reach-$56k Dec-27 at $210.06 = **3.8 % of TV** (cap $277.67); runners-up dip-$42k 2.2 %, dip-$46k/$44k 1.9 %, XRP-dip 1.8 %. No retroactive action required.
- **Disclosed ambiguity awaiting owner clarification:** read as **driver-aggregate** (all BTC markets together), the book sits at **BTC $818.62 = 14.7 % of TV** (ETH 1.0 %, ALT/XRP 1.8 %) — far above 5 %. The literal per-market reading is what got implemented (the ruling's words say "any crypto market"). If a family-level leash was intended: no forced selling recommended (most BTC weeklies mature within hours today — natural drain), and positions already carry `event_slug`/`condition_id` fields making an aggregate cap a small follow-up patch. Clarification requested in the delivery message.
- **Unaffected neighbors:** wick sleeve universe explicitly excludes crypto (no interaction) · deploy prioritization still queues GPU-tail first, then non-crypto by velocity, then crypto last · cushions/reserves/budget math unchanged · the OTHER-tail breach (−$527) still governs all non-crypto adds independently of this ruling.

### 2026-12-27 (~08:0x Z) — Owner green-light ("Ok go for the plan"): triple engine hardening landed; governance board corrected
- **Authorized scope:** the three proposed-not-applied patches surfaced during the morning's Ornn audit (owner asked whether action was warranted on the GPU book; the audit found a cap-governor blind spot alongside them).
- **P1 — Wallet-wide tail attribution** (extends yesterday's crypto-cap slug accounting in `order_hygiene_cron.py`): EVERY resting BUY order now feeds the driver×direction scenario buckets — not just engine-tracked ones — via cached cid→market resolution with token→outcome mapping through `clobTokenIds`; tracked tokens skip (no double count vs §3's own loop); unmappable orders are counted and disclosed, never silently dropped. **Live proof:** `[tails] +$1,340.40 across 15 resting orders` == the wallet's exact pinned total; zero unmappable. **Corrected board:** GPU bucket $338 → **$1,039** (the other session's five residual clips became visible) → true room **+$71.61** where the engine had believed **+$772** — the phantom-headroom blind spot is CLOSED; OTHER breach restated −$527 → **−$1,065.92** (wick parks + daily carries now honestly counted); GEO +$289. Governance effect: future GPU-tail adds gate on the true ~$72 room; no forced unwind of existing exposure (it entered legally under the old accounting, and the recall provision already prices legacy exits when funding demand appears). SELL-side attribution stays out of scope (zero exist today).
- **P2 — R2-degraded detail:** place-time skip notes now enumerate WHICH dimension failed instead of a bare "R2 degraded". **Demonstrated** on a synthetic stale row against the live reach-56k token: `— R2 degraded: band bb=0.995, tot=0.50%`. The reach-$52k gate-flicker incident's diagnostic gap is closed for good.
- **P3 — Confirm-then-log discipline:** after any successful `rp.place`, a 2 s venue probe logs `CONFIRM oid=… -> RESTING-CONFIRMED` or `NOT-ON-BOOK (instant fill or rejection — reconcile via positions/next tick)` beside the PLACED line. Compile+logic verified; **first live demonstration pending the next real placement** (cannot be synthesized without moving money — disclosed, not claimed). Supporting discovery while wiring it: `rp.place` contains a **silent POLY_1271→version-3 retry** — which completes Saturday's phantom-correction narrative (first attempt hit auth noise; the hidden retry succeeded; the order filled instantly; our resting-only check mistook the result for a rejection).
- **Board snapshot at landing:** one envelope candidate alive — *Bitcoin reach-$52k Dec 21–27* **NO** (bb 0.920, 9.97 %/d, ~21 h fuse into the Monday 05:00 Z weekly close). Cap-sim: binding room = min(spike-bucket $183.25, crypto per-market $277.70−$0 spent) → a $100 fat-tail clip fits the $168 budget under BOTH governors. The */2 cron ticks adjudicate snapshot quality autonomously until the envelope floor (hrs ≥ 12) makes it ineligible ≈ Sun 17:00 Z; an immediate manual placement remains available on explicit owner order.
- **Rollback handles:** `order_hygiene_cron.py.bak-20261227-preTriHardening` (plus same-day preFamilyGuard/preCryptoReentry backups); commits carry full messages per house convention.

### 2026-12-27 (~14:5x Z) — Family guard REMOVED on owner order ("Remove now")
- `FAMILY_HOLD_RX` (the Avengers-Doomsday ENTRY freeze from the package-A ruling of 2026-12-26 ~23:1x Z, commit `5ca0611`) is lifted now that the family markets exited the universe at their scheduled Sun 12:00 Z resolution — its own dated comment prescribed exactly this sunset, and the owner confirmed it explicitly rather than letting it lapse passively.
- **Semantics preserved:** the HOLD exception governed our three held NO-side instruments through claim/settlement and never constrained anything else — removing the guard changes nothing about how they resolve or get claimed. Fresh Avengers-family candidates would be gate-eligible again under normal rules (moot today: the markets are closed/resolved). Do NOT re-add without a fresh owner ruling (tombstone comment left at the old constant site against silent-amnesia edits).
- Mechanics: constant block → tombstone comment; loop skip → deleted; compile-gated pre-install; backup `.bak-20261227-preGuardRemoval`; residual-reference sweep clean (one historical mention, inside the tombstone).
- Observation while removing: `claim_cron.log` reports `redeemable: 0 conditions, $0.00 potential payout` on every hourly pass → BO/Avengers resolution processing still pending (final grosses publication lag). No action due — the :56 claim cron picks everything up automatically once redeemable.

### 2026-12-27 (~15:0x Z) — Owner directive: Hadamard NO $100 — double-override executed with disclosures
- **Directive:** *"Put 100 on Hadamard"* — issued AFTER receiving the stand-down recommendation and the full risk memo (theme-stacking, announcement-market pathology, double-wall posture). Owner authority exercised over menu option 2's strongest member; executed without further friction per the explicit order.
- **Execution facts:** *Will AI lab announces Hadamard conjecture solution in 2026?* NO (slug `will-ai-solve-the-hadamard-matrix-conjecture-in-2026`), endDate **2027-01-01T04:59Z (110.1 h fuse — 14 h past the envelope ceiling)**. Every quantitative gate re-verified FRESH at place time and passed with room: bb 0.931 / ba 0.937 / depth 924 / spr 0.6 ¢ / tot 7.41 % / vel 1.62 %/d / vol24h $3.7 k. The codified 40 %-of-book discipline did NOT bind (book deep enough for the full request) → **107.4 sh @ 0.931 = $99.99**, `RESTING-CONFIRMED` via the 2 s venue probe — the confirm-then-log discipline's first application to a MANUAL placement. Ledger label: `Hadamard NO ($100 OWNER-OVERRIDE)`; TG notice sent with the override context embedded. Cash: unpinned 187.95 → **87.96**.
- **Overrides consumed:** window waiver **#3** of the weekend series + scenario-cap override **#2** (B′ was #1). OTHER-bucket breach stands at ≈ **−$1,065** post-add, draining organically as the Jan-1 cluster redeems from tomorrow onward (each settled position returns its cost basis to room).
- **Theme concentration (corrected arithmetic — the execution script's keyword tally undercounted):** the AI/math-announcement family reaches **~9 instances ≈ $750–760 marked/bid ≈ 13.6 % of TV** on one attention-flow thesis: twin-prime, Yang-Mills, P-vs-NP, odd-perfect, Hodge (position + resting bid), Ramsey, Chatbot-Arena, Hadamard ×(this clip). Flagged for tail reporting; the OTHER bucket's lumping granularity is a pre-existing limitation (documented since the P1 patch), not a new one.
- **Governance note:** the override attached to ENTRY only — the leg enters normal hygiene management immediately (composite cancel test applies like any tracked BUY; nothing permanent shields it), and no standing precedent is created: each future wall-crossing still requires its own explicit owner order.

### 2026-12-27 (~20:0x Z) — Owner green-light "Ok do it": weekly COMPOUNDING AUDIT artifact live
- **Purpose (owner-approved proposal):** realized pace vs. projection measured row-by-row every week, so the compounding exponential gets "falsified or confirmed on schedule rather than on faith."
- **Artifact:** `compounding_audit.py` → `out/compounding_audit.csv` (append-per-audit) + `.md` (idempotent snapshot refresh) + TG digest; cron `33 9 * * 1` installed with R10 backup + collision scan (minute :33 verified free; effective lines 46→47; Monday chosen so weekend settlement waves process before measurement). Full recipe registered as common_requests **R4**.
- **Measured design inputs baked in:** CENTRAL rate self-calibrates weekly (= trailing 7-day $/day ÷ current equity; bootstrap value 0.531 %/d, doubling ~131 d); LULL floor 0.25 %/d; HOT-era row auto-suppressed while its sample <3 d; forward rows 30/91/182/365 d recomputed from current equity each run; §9 regime test reads `out/realized_tracker.csv` (schema PROBED before wiring — the state json carries only cum+snapshot; history lives in the CSV); falsification rules printed into the MD itself (−10 %-vs-trajectory two weeks running ⇒ central declared dead; >$500 single-week drawdown ⇒ extrapolation claims halted until two clean weeks).
- **Bootstrap audit #1 (20:00 Z):** equity $5,568.44 · PnL-since-seed +$628.67 · pace7 $29.58/d (1.721 %/d of start equity) · pace14 $28.70/d · era rate 0.957 %/d PROVISIONAL · central 0.531 %/d · forward rows $6,528 / $9,018 / $14,605 / $38,510 · §9 banked share 30.5 % → "mixed/watch" — sitting barely above the REGIME-WARNING line, which is exactly the discipline the owner asked to institutionalize. Build incident disclosed: the FIRST bootstrap run shipped with blank regime fields (loader guessed the wrong tracker schema); caught pre-commit, fixed against the probed schema, artifacts re-bootstrapped clean under `--no-tg` (no duplicate owner digest); committed rows reflect the corrected loader.

### 2026-12-28 (~08:1x Z) — Owner directive: OTHER subdivided into scenario families; AGGREGATE OTHER CAP REMOVED
- **Directive (verbatim):** *"Breakdown in your suggested families and remove the overall OTHER cap"* — issued against the assistant's menu (recommendation had been stand-down-and-drain with subdivision queued as the structural fix; owner chose the structural fix immediately AND removed the parent backstop outright, beyond designs A/B/C as posed).
- **Implemented:** `tail_fam()` wrapper in the engine — keyword routing (`family_of()`, first-match-wins, conservative RESIDUAL fallback) fires ONLY when `tail_of()` returns bare OTHER; named-driver buckets (BTC*/ETH*/GEO/EQUITY/BO/GPU) are never rerouted. Families: MATHAI · AIRACE · CONFLICT · POLPER · CRYPTALT · NOVELTY · TRADECON · ELECTIONS · HEALTHST · RESIDUAL. Each carries the STANDARD 20 %-of-TV cap uniformly — no day-one tuning (§4 spec discipline: judged on post-ship data). **No aggregate OTHER ceiling exists anymore** — the owner's explicit override of the recommended parent-backstop guardrail, recorded here and not relitigated. RESIDUAL keeps the standard family cap under this reading; a literally-uncapped residual is a one-line change awaiting a further owner word.
- **Migration evidence:** probed pre-patch — 35 members / $2,276.69 reconciling to the penny against the old bucket; post-patch live board shows bare-OTHER residue **$0.00**, max family share MATHAI 12.8 % (+$392 room) where the single wall had read −$1,184; every family positive-room. Full member-by-member map: `out/family_breakdown_20261228.md`.
- **Immediate effect (same-session observation):** `hunt(0.5)` post-patch re-sees the three candidates yesterday evening's wall refused — Russia×EU-military-action (CONFLICT, +$865 room), Díaz-Canel-in-US-custody and Qassem-departure (POLPER, +$875 room) — plus one RESIDUAL-class candidate; subsequent */2 ticks may place them within family budgets. That is the system working as designed, not drift.
- **Unit sweep:** 12/13 clean; the single flagged row was a test-harness expectation artifact (Raising-the-Cannons routes EQUITY via the PRE-EXISTING named-driver regex — matching §5 tables; passthrough-by-design intact). No build incident: patcher asserts + compile gate held on first pass; backup `order_hygiene_cron.py.bak-20261228-preFamilySubdivision`.
- **Standing separate thread (unchanged by this work):** the GPU bucket breaches independently (−$148 room after an unattributed ~$200 overnight addition) — tape attribution offered, not yet ordered; and the compounding audit's §9 regime test continues weekly regardless of bucket taxonomy.

### 2026-12-28 (~07:5x Z) — Owner ruling on the portfolio-drop analysis: ACCEPT & RECORD (menu option 1)
- **Context measured:** equity −$118.79 (−2.1 %) from the Dec-27 close to $5,456.47 live; identity closes exactly (Δcash +$460.85 + Δmarks −$579.67). Material driver: **"US strike on Cuba by December 31?" NO — 150 sh, cost $132.45, the INHERITED legacy directional bet under the full-wallet ruling.** Mark collapsed 0.87–0.89 → 0.004 across the 07:05→07:20 Z captures; venue prices YES 0.9975 on $1.17 M/24 h volume; the resolution language ("strike … announced or credibly reported") indicates the event occurred. Machinery drivers: Monday 05:00 Z weekly-wave settlement rotating ~$879 of marks into the cash pipeline (+$461 booked at analysis time, remainder in hourly claim processing; every exited leg carried a 0.99+ pre-exit mark consistent with spot inside all bands — BTC −3.2 % to $47,957, ETH −3.7 %); micro-items: dip-37.5k fill slippage −$0.92 + drift-tier noise.
- **Ruling: option 1 — accept the loss at Jan-1 resolution; record it.** No salvage sell (residual recoverable ≈ $0.40 vs spread = theater) and **no preemptive §5.4 trims** of escalation-adjacent but healthy legs: Russia×EU-action NO (171.4 sh filled, marking flat), NATO×Russia-clash NO (+3.1 %), Díaz-Canel-out NO — the waiver-B′ leg (+3.6 %) — all ride; marks health, not news vibes, is the future tripwire.
- **Bookkeeping-boundary decision:** `directional_ledger.json` deliberately NOT touched — the Cuba bet predates ledger ops (inherited, not an owner-ordered standalone placement) and the ledger's own no-retroactive-rewrite principle governs. The official record = this §10 entry + the automatic banked/tracker updates when claims process. Owner may still order a ledger line added; none was.
- **Side-verifications logged during the analysis:** *US strike 9 countries in 2026* is **LONG YES** (order-level side check after the positions CSV couldn't show it) — entered 0.975 at 07:20 Z, market since ran to 0.997; the post-only bid sits below the runaway ask, so the composite cancel test may legitimately harvest it once converged+gap≥2¢+zero-flow align (harmless either way: missed gain or freed capital). Russia-EU leg CONFIRMED FILLED (position, not resting).
- **Escalation watchlist (no action unless marks break):** Russia×EU NO ($166), NATO×Russia NO ($94), claim-completion of the weekly wave (~$420 unbooked at analysis time). Audit #2 (09:33 Z) formalizes the settlements into pace/regime. CONFLICT-family regex extension stays deferred backlog — explicitly NOT day-one tuning (today's RESIDUAL misroute happened to work in our favor; mid-event retuning would be curve-fitting headlines).
- **Post-ruling addendum (same day ~08:0x Z, owner asked the exact loss):** position record verified field-by-field — **150.0 sh NO @ avg $0.883 = $132.45 total cost** (`entry_cost_usdc` == `total_cost_usdc`; no fee wedge — venue currently charges none per the §9 fee-knob note). Provenance refined: `first_entry_at` epoch ≈ **Dec 25 ~18:2x Z** — opened by a foreign actor BEFORE the full-wallet ruling, never in any engine ledger; "inherited" now carries exact dates. STATE CORRECTION: the market has **already resolved** via its early clause ("announced or credibly reported" fired with the strike report — hence the 0.89→0.004 collapse inside ONE capture interval rather than drift); API now reports current_price 0.0, value $0.00, −100 %, dead-token status. The **−$132.45 loss is realized NOW**, not pending Jan-1; recovery path: none (losing-side tokens redeem nothing; the claim cron correctly ignores it). Bookkeeping consequence flagged for the next tracker regeneration: `banked_delta` will book −132.45 alongside the weekly-wave winners' profits (~+$40–90 expected) — the cumulative can transiently print near/below zero; that is arithmetic convergence, not deterioration. The stale FULL-WALLET entry's side label ("YES") was corrected at its source in the same commit, per record discipline.
  - **⚠ CORRECTION OF THE CORRECTION (Tue-cycle discovery, 2026-12-28 ~23:1x Z — evidence: claim_cron.log + on-chain tx):** the loss narrative above is VOID. The market's FINAL resolution came back **NO — the strike did not meet the resolution criteria** ("announced or *credibly reported* by 11:59 PM ET" did not survive adjudication), and the wallet's 150-share NO stake **won**: the hourly claim cron tonight found it redeemable, redeemed **$150.00 via the CTF adapter, transaction `0xb7d36c026c31cb4ad12677d25d7988197eda82bb2ad2ef81270ee6c2e764bdd7`, STATE_MINED, "claimed OK: 1 | failed: 0"** — net economics **+$17.55** ($150.00 payout vs $132.45 cost), not −$132.45. The 0.89→0.004 mark collapse was REAL-TIME repricing on headline fear against a 99.75¢ YES print that final adjudication proved wrong — a price-is-not-the-oracle lesson. Root cause of the misdiagnosis, disclosed plainly: death was declared from venue price + status fields WITHOUT consulting the resolution record itself; verification discipline covered placements and fills but stopped short of resolutions. Consequences tracked: (a) the accept-&-record ruling is preserved verbatim as history — the owner ruled on the evidence available at the time, and the evidence has since been superseded by the oracle; (b) audit #2's pace halving ($29.58→$12.55/d) was substantially PHANTOM — audit #3 (tomorrow 09:33 Z) should lift it once the +$150 lands in the flow-subtracted series; (c) the tracker's banked booking (which never absorbed the supposed loss anyway) now owes a +$17.55 credit whenever it next regenerates with resolution awareness; (d) directional_ledger.json remains untouched (still correct — nothing was ever booked). Standing process upgrade proposed (not yet ordered): any "position dead/resolved" determination must cite the resolution record (oracle/gamma final state or claim receipt), never price alone.
  - **⚠⚠ CORRECTION OF THE PREVIOUS CORRECTION** (Wed-cycle discovery Wed 2026-12-29 ~08:2x Z — landing approved by owner same cycle, "Land both"; evidence: data-api raw activity rows incl conditionId/token_id/outcome fields · CLOB post-close winner flags (`/markets/<cid>` survives closure: Yes@1 winner=True / No@0 winner=False) · Polygon receipt Transfer-leg parse via public RPC (block 99,830,821, status success, every ERC-20 leg $0.00 incl pUSD mint-to-wallet valueless) · artifacts out/reconciliation_20261229.md §4+§6, commits b683687/a7fe08a): the prior CORRECTION OF THE CORRECTION (~23:1xZ Dec-28) is VOID ON THREE POINTS. **(i) Resolution truth:** the market resolved **YES**; our NO-side stake (150 sh @ avg 0.883 = $132.45, cid 0x3de0f3d7…e0) LOST — it did not win. **(ii) Payment truth:** claim tx …4bdd7 mined SUCCESS but moved **$0.00** across all legs; the indexer's REDEEM row shows size 150sh/usdc $0.00 attributed to the very token bought Dec-25. Zero-payment was CORRECT contract behavior for worthless loser inventory — consistent with repo-documented Dec-13 precedent (claim_redeemable.py header notes 11× zero payouts; losers show redeemable=True paying $0). Adapter routing validated correct (neg_risk:false ⇒ plain CTF path per dispatch logic); no router/V1V2 gap existed. **(iii) Economics:** net stays **−$132.45**; the original accept-&-record ruling is RESTORED as final truth — its residual-recovery estimate (~$0.40 vs spread = theater) proven presciently near-zero. Root cause disclosed symmetrically: yesterday elevated STATE_MINED submission + dispatcher face-value label into payment-proof without reading receipts/winner fields — mirror image of the original sin (price+status ≠ resolved ↔ tx-success ≠ paid). Process upgrade BOTH directions evidenced: resolutions cite oracle/winner records; payments cite value-bearing receipts/logs. Consequences corrected: expected "+$17.55 credit" CEASES TO EXIST (tracker owed nothing, booked nothing ✓ cumulative banked unchanged $95.46); audit pace-halving 'phantom' narrative RETRACTED (the series never contained the supposed inflow; audit #3 metrics stand as measured); directional_ledger untouched-status preserved. Companion tooling fix landed SAME CYCLE: the claim script's payout labels now consult venue outcome/win-state before printing dollars.

### 2026-12-26 — Relaxed-tier horizon window narrowed to 72–96h (owner ruling)
- **Ruling:** "In the relaxed tier, you can also extend the window to 72-96h." The relaxed tier (idle-capital deployment of the excess above the $200 reserve) now targets only the 72–96h horizon band; the normal tier keeps 12–96h. Rationale consistent with the idle-capital mandate: the relaxed tier exists to put genuinely idle dollars to work at lower velocity, and long-dated near-certain legs converge gently with less adverse-selection risk than fast dailies — while the normal tier keeps the fast-recycling engine.
- **Enforcement:** hunt(vel_floor, hrs_lo, hrs_hi) parameterized; relaxed call site passes (72.0, 96.0). §7 tier line synced (floors 0.5/0.5 per the Dec-25 ruling + this window).

### 2026-12-26 — Hygiene frequency raised to 2-hourly (owner ruling)
- **Ruling:** "Raise the frequency to run every 2h." Cron line moved `10 */3` → `10 */2` (12 runs/day, 00:10…22:10 UTC); crontab backed up first per R10 (/tmp/opencode/crontab_backup_20261226_1200.txt). Collision check: even-hour :10 adds no new conflicts with authed polymarket crons (rewards :8/:38, boxoffice :13/:43, order_watch :41, claim :56, fed_topup :26, wick :22, stash :52 all sit on disjoint minutes); the pre-existing :10-minute overlaps with public readers (pmovement quote_watch, ladder collector) are unchanged in kind.
- **Effect:** the cancel test, hunts, and idle notices now run 12×/day; the residual-tier "0 candidates ×2 consecutive cycles" trigger (manual policy) and the relaxed tier's 72–96h window are unaffected by cadence.

### 2026-12-26 — Telegram noise reduction + cash state in messages (owner ruling)
- **Owner:** "Reduce the amount of noise on telegram. Add to the message the amount of unpinned and pinned cash after the hygiene run."
- **Noise fix:** at the 2-hourly cadence the R11 idle notice would fire up to 12×/day during quiet stretches. Now throttled via hygiene_state.json: the first idle after any activity (deploy/cancel) always notifies; consecutive idles send at most one per 12h. Simulation-verified (three scenarios) before shipping.
- **Cash state:** every Telegram (cancel, normal-tier deploy, relaxed-tier deploy, idle) now appends `cash after run: pinned $P · unpinned $U (raw $R)`, computed fresh at message time so deploy notices reflect post-placement cash.
- Note: the preceding commit (feec239) carried the cron change under a message claiming doctrine sync; this commit adds the doctrine text it referenced (anchor mismatch on the first attempt — "before armed" vs the file's "before being armed").

### 2026-12-27 (~20:5x–21:5x Z) — Owner directive: "Run your recommended sequence" — S1 late-window carry program landed end-to-end (§11)
- **Authority:** owner approved the full A3→B4→A1→A2→C1/C2→B5 build sequence off the ladder-store analysis (`out/ladder_store_analysis_20261227.md`, committed `f5bb1e9`) with the instruction to document it thoroughly — this section pair (§10 entry + new §11) IS that documentation. A1's tightening floors were included in the approved sequence explicitly ("encode the floors ... once we know fills are real" ordering preserved).
- **Landed, in sequence order:**
  - **A3 grader** `ladder/calibrate.py`: daily auto-grader over `ladders.db` (read-only), seeds/appends `out/calibration_ledger.csv` idempotent by market_id; first run graded **1,652 legs in 5.7s**; rolling cell table printed each run; crontab `33 4 * * *` appended after R10 backup (`/tmp/opencode/crontab_backup_20261227_2100.txt`).
  - **B4 fill study** `ladder/fill_study.py` → `out/fill_study_20261227.csv`: virtual-entry fill rates + adverse-selection split (numbers in §11.3). Headline: fat zone fills readily (touch 75%), core zone ~4× scarcer than assumed (touch 23%).
  - **A1/A2/C1/C2 engine encoding** — six surgical edits to `order_hygiene_cron.py` against the then-current file (another session had restructured it same-day; anchors re-read and the atomic assert-failure on stale text disclosed below): S1 constants block (`CAL_ALERT`/`band_name`/`horizon_floor`/ledger-edge loader) · C1 one-shot breaker Telegram (state-guarded) · hunt() horizon-aware floor · deploy() `_fails` band dimension carrying floor detail · cell-edge ordering inside family blocks · C2 attribution append after CONFIRM. Pre-edit backup `.bak-20261227-preS1Program`; `ast.parse` clean; **dry-run verified end-to-end** (candidate flowed hunt→sort→R2→would-place; no writes, no TG).
  - **B5 latency probe** `ladder/latency_probe.py` → `out/latency_study_20261227.csv`: Binance 5-min klines ⋈ store midpoints around ≥0.75% moves vs quiet baseline (numbers in §11.4). Verdict: SNAP regime — do not plan on stale-quote capture.
- **Incident disclosed (first attempt):** the six-edit patcher asserted on a stale anchor — the cron had been rewritten between plan and apply (family-guard removal + triple hardening commits). Nothing was written (write happens only after ALL asserts pass); anchors were re-derived from the live file, style-matched to the other session's diagnostics, and re-applied. No bad state ever reached git or cron.
- **Bug disclosed (B5 verification):** the first latency run reported a vacuous "quiet baseline n=0"; instrumented diagnosis found a seconds-vs-milliseconds unit mix in the quiet-loop bounds (loop never iterated; the MOVE path was unaffected because kline timestamps are natively ms). Fixed with explicit ×1000 conversions + a code comment; the fixed run produced the numbers quoted in §11.4. Lesson folded into the house pattern: *a suspiciously empty control group is a bug report, not a finding.*
- **Artifacts:** `ladder/calibrate.py`, `ladder/fill_study.py`, `ladder/latency_probe.py`, `out/calibration_ledger.csv` (rolling, grows daily), `out/fill_study_20261227.csv`, `out/latency_study_20261227.csv`, `out/entry_cells.jsonl` (created on first live placement), `/tmp/opencode/calibration_alert.json` (absent = clean). Doctrine sync: §4 gate 1 now states the horizon-aware floor; §7 gains the grader bullet + the hygiene-cron S1 gates sentence; §11 carries the program spec.
- **Standing rules created:** manual/off-engine placements inside the S1 bands MUST append `out/entry_cells.jsonl` rows (attribution completeness); breaker alerts expire after 7d and need human re-confirmation before their tighten lifts; temps-family re-grade due at ~7d family depth (~Jan 3) per the graded verdict of record.

### 2026-12-27 (~22:2x Z) — S2 fat-zone graduation tracker built into the grader (owner: "Ok build it")
- **What:** `calibrate.py` gained `graduation_report()` — every daily run joins `out/entry_cells.jsonl` attribution rows back to mechanical resolutions **via CLOB token IDs** (`markets.clob_token_ids`, discovered populated for all 4,461 markets — exact join, no fuzzy question matching), prints per-band graduated W/L + open counts, and tracks the fat-zone phase-in counter toward the owner rule's ~10-resolved-legs graduation threshold.
- **Notification:** crossing the threshold fires ONE Telegram review request (state in `/tmp/opencode/graduation_state.json`, one-shot keyed on the flag): all-clean → proposal text recommending promotion $100→$200 core scale; any loss → "phase-in CONTINUES, review losers first". Promotion itself is always an owner ruling; the tool proposes, never changes doctrine or clip sizes. Telegram creds follow the house env-file pattern (`~/.config/opencode-telegram-bot/.env`, same as order_watch.py); venue keys remain untouched by this script.
- **Verification:** three fixture branches exercised against real store tokens with TG suppressed (`S1_NO_TG=1`) and state redirected: sub-threshold (report-only, correct W/L/open split) · threshold-with-loss (continues-phase-in wording, state written) · threshold-all-clean (promotion-proposal wording) · re-run state-guard verified (zero repeat notices). Production run degrades gracefully while the attribution file doesn't exist yet ("created at first engine placement"). No crontab change needed — rides the existing 04:33 UTC line. Doctrine §11.6 rule 6 records the standing behavior.

---

## 11. S1 — Late-window high-certainty carry program (chartered 2026-12-27, owner-approved)

The doctrine's core trade — buy near-certain dated legs maker-side, harvest convergence — gets
its first **fully instrumented** form: every gate grounded in ground-truth measurements from the
ladder store, a daily grader keeping those measurements fresh, and a circuit breaker that tightens
automatically when reality disagrees with the calibration.

### 11.1 Why this program (evidence base)

The ladder store (`ladder/data/ladders.db`, collector since Dec-12; 1.69M snapshots by Dec-27)
supplies mechanical ground truth: for every resolved leg we know the book at T−24h±4h and T−48h±4h.
The 2026-12-27 analysis pass (1,652 graded crypto legs) established the danger gradient that
shapes everything below:

- **T−24h cells:** every band ≥0.80 zero losses (baseline pass n=211 ⇒ Wilson per-leg loss-rate
  ceiling ≈1.7% even in-sample — the honest bound the breaker exists to respect). All ≥0.90 bands
  100% win.
- **T−48h cells:** first losses appear at **0.80–0.90** (93.3% win there); every band ≥0.90 stays
  100%. Loss onset migrates *inward* as distance grows ⇒ farther horizons demand more certainty.
- **Grader-window restatement** (calibrate.py's stricter "last snapshot inside ±4h window" rule,
  seeded run 2026-12-27): t24 0.90–0.95 100% (n=5) · 0.95–0.97 100% (n=13) · 0.97–0.99 100% (n=21) ·
  ≥0.99 100% (n=170) · 0.80–0.90 100% (n=13); t48 0.90–0.95 100% (n=15) · 0.95–0.97 100% (n=14) ·
  0.97–0.99 100% (n=52) · ≥0.99 100% (n=65) · 0.80–0.90 **93.3%** (n=15). Cell definitions differ
  slightly from the analysis-pass counts (window-snapshot vs last-observation-per-market); both
  tell the same story and the grader's numbers are the ones the engine reads.

### 11.2 Encoded gates (what the engine does now)

| Component | Rule | Source |
|---|---|---|
| **A1 horizon-aware floor** | ≤24h→0.90 · 24–48h→0.95 · >48h→0.97 · unknown→0.95; enforced in hunt() AND the R2 place-time recheck (with `_fails` detail naming floor + horizon) | §11.1 gradient |
| **A2 cell-edge ranking** | within each family block (GPU→nc→crypto order preserved), candidates sort by measured ledger edge (win% − mean bid, n≥5 cells) ahead of raw velocity | grader ledger |
| **C1 circuit breaker** | `calibrate.py` writes `/tmp/opencode/calibration_alert.json` if ANY loss lands in a historically-clean band (≥0.90) at either horizon; hygiene cron adds **+0.02¢** to every floor while the alert is live (TTL 7d; tighter-only, capped 0.98; one Telegram per distinct alert; human re-confirm required after expiry) | fail-safe asymmetry |
| **C2 entry-cell attribution** | every successful placement appends `{ts, tier, tok, q, px, shares, usd, hrs_at_entry, band, tail, verdict}` to `out/entry_cells.jsonl` — feeds realized %/day-per-cell reporting beside the §9 banked tracker | measurement loop |

Current measured edges feeding A2 (seed ledger): 0.90–0.95 **+7.2pp** · 0.95–0.97 +3.8pp ·
0.97–0.99 +1.8pp · ≥0.99 +0.4pp (chasers rank last by design; 0.80–0.90 shows +11.3pp but sits
below the floor at >24h horizons where the losses live — the floor governs, the edge only orders).

### 11.3 Fill economics (B4, `fill_study.py`, 2026-12-27)

Virtual bids at touch/−1¢/−2¢ on first eligible two-sided snapshot (bid ∈ [0.90,0.98], 12–48h fuse);
"fill" = later ask crossing our level — an **upper bound** (queue position unobservable):

| Zone | entries | touch | −1¢ | −2¢ | median h-to-fill (touch) |
|---|---|---|---|---|---|
| 0.90–0.95 (fat) | 52 | **75.0%** | 63.5% | 53.8% | 0.25h |
| 0.95–0.98 (core) | 87 | **23.0%** | 14.9% | 10.3% | 3.25h |

- The old 30–60% fill assumption was **conservative for the fat zone** (75% measured) and
  **optimistic for the core zone** (23%) ⇒ capital efficiency in the core band is ~4× scarcer
  than modeled; prioritize fat-zone 12–48h entries when supply allows.
- **Adverse selection measured:** loser legs filled 100% vs winners 74.5% at touch in the fat zone
  (tiny loser n — directionally alarming, statistically thin); zero losers ever entered the ≥0.95
  band. Treat resting-bid optimism with the humility the number deserves.
- Re-run cadence: weekly until 200+ entries per zone, then monthly (`python3 ladder/fill_study.py`).

### 11.4 Repricing latency (B5, `latency_probe.py`, 2026-12-27)

BTCUSDT 5-min candles ⋈ nearest-ATM BTC daily books; 24 move events ≥0.75%/candle over Dec 12–27,
120 quiet pseudo-events as baseline:

- **MOVE:** 24/24 books responded (>0.5¢ midpoint move within 30min); **median 92% of the 30-min
  response absorbed within ~5 min** (p25 64%); direction agreement 20/24; median |Δmid| 9.0¢.
- **QUIET:** books still drift (median |Δ30min| 2.9¢) — resting quotes get nibbled by ordinary
  flow, not just informed flow.
- **Verdict: SNAP regime.** The venue reprices essentially at information speed relative to our
  observation cadence; there is no systematic stale-quote window to harvest. Operating consequences:
  (1) passive liquidity must be **pre-positioned**, never reactive to spot moves (R2's skip-not-chase
  already forbids chasing — B5 explains *why* it's right); (2) fast information arrival + B4's
  loser-fill signal jointly justify the floor/breaker tightness; (3) do NOT build a move-triggered
  quoting bot. Caveat of record: snapshot cadence ~5 min bounds granularity — "absorbed in 5 min"
  means lag ≲ 1–2 gaps, not necessarily seconds.

### 11.5 Yield expectations (honest version)

Per-deployed-dollar estimates (0.5–1.2%/day carried forward from the analysis pass) survive B4/B5
with a **composition correction**: expect realized returns concentrated in fat-zone (0.90–0.95)
12–48h entries that actually fill; core-zone clips tie up capital at ~23% touch-fill economics.
Supply, not strategy quality, remains the binding constraint — at analysis time only ~76 of 2,652
open legs sat inside the 0.85–0.98 band. The C2 attribution file turns these estimates into booked
per-cell dollars within weeks; the weekly compounding audit (R4) prices the portfolio-level result.
Do not quote S1 yield without the fill caveat attached.

### 11.6 Operating rules

1. Grader runs daily 04:33 UTC; breaker alerts self-expire (7d) but require human re-confirmation
   before their tighten lifts — silence ≠ clearance forever.
2. Manual placements in S1 bands append `out/entry_cells.jsonl` (same schema as engine rows).
3. Override precedent stands (§10): owner orders may cross any gate, logged there, never absorbed.
4. Temps family: NO carry sleeve (graded verdict of record, `out/ladder_store_analysis_20261227.md`);
   re-grade at ~7d family depth (~Jan 3) for the deferred longer-horizon dispersion question.
5. Any new family gets the same treatment before capital: calibrate → fill-study → encode or decline.
6. **S2 graduation tracker (built 2026-12-27, rides the daily grader):** every run joins
   `out/entry_cells.jsonl` attribution rows to mechanical resolutions via CLOB token IDs and
   reports per-band graduated W/L; crossing ~10 resolved fat-zone legs fires ONE Telegram review
   request (state `/tmp/opencode/graduation_state.json`) — all-clean proposes promoting clips
   $100→$200 core scale, any loss continues the half-size phase-in. Promotion is always an owner
   ruling; the tracker proposes, never changes doctrine or clip sizes automatically.

### 2026-12-27 (~22:1x–22:3x Z) — Owner-audited doc↔code consistency sweep: 5 engine/doc fixes + 74-check regression suite landed
- **Directive:** owner: "review all our documents, doctrines, various md. Ensure everything is consistent with what we are running and what we have coded. Write unit tests, hunt for bugs, fix commit, push." Scope: every .md in the repo vs live cron/ladder code; artifacts recomputed from their CSVs.
- **Bugs found & fixed (engine, `order_hygiene_cron.py`; backup `.bak-20261227-preAuditSync`):**
  1. **S1 shared-path bug (introduced by this session's own S1 encoding, caught by the new tests):** `ENTRY_CELLS` and the calibration-ledger read joined `HERE/".."/out` — the ladder-subdirectory pattern copied into a repo-ROOT script. From the root that resolves OUTSIDE the repo: C2 attribution rows would have been silently dropped (open() fail → except → pass) and `_ledger_cell_edges()` returned `{}`, leaving A2 ranking inert. Both paths corrected to `HERE/out/...`; test-lock added so the pattern can't return.
  2. **R2 depth recheck was blind to the §4 crypto split:** hunt() gates depth ≥100 generic / ≥40 crypto, but deploy()'s place-time recheck applied a uniform 40 — thin non-crypto books could pass placement despite never being hunt-eligible. Recheck now mirrors hunt (`40 if r.get("crypto") else 100`, `_fails` detail carries the threshold).
  3. **Relaxed-tier guard went vacuous when MIN_CLIP dropped to $0** (owner 2nd ruling side-effect): `budget >= MIN_CLIP` is always true at budget=0, so idle cycles hunted with ZERO excess over the $200 reserve and printed a false "(free X > 200)" claim (observed live in the 20:58 dry-run). Guard now requires actual excess (`unpinned2 > RELAX_RESERVE and budget >= MIN_CLIP`); verified silent-below-reserve in the post-fix dry-run.
  4. **Zero-size clip guard** added in deploy(): `shares <= 0` skips with a note instead of sending a $0 order to the venue (belt-and-braces behind fix 3).
  5. **Doctrine staleness:** frontmatter equity "~$1.5k" → "≈$5.5K as of 2026-12-27 (§9 governs baselines)" in BOTH advisor doctrines (the two remaining "$1.5k" strings are historical VOLUME figures in incident records — correct as dated); R3 lineage made explicit ($10 → $20 under the ×2 scale); §5.5 pilot block resynced to code truth after the ×2 ruling `e66ef80`: caps ≤$500 total / ≤$100 per-market, `CASH_FLOOR=$60` (stricter-than-R3 deviations accepted, noted), pool band $3–80/day. Includes a self-catch: the first §5.5 rewrite said $30 — the stale legacy test flagged it before commit.
- **Tests:** new `tests/test_s1_doctrine_consistency.py` — 74 checks: pure-function units (calibrate band/time/pick_window; study parsers), ast-extracted cron S1 helpers (horizon_floor boundaries incl. tighten+cap, band_name parity with calibrate, cell edges == independent ledger recompute, §11.2 ordering), HERMETIC graduation-tracker branches (tmp sqlite + fixtures: sub-threshold / threshold-with-loss / all-clean / missing-file; TG suppressed via `S1_NO_TG`), s/ms regression lock on latency_probe, constants parsed from BOTH sides must agree (cushion/reserve/MIN_CLIP/velocity/crypto-cap/pilot caps ↔ doctrine tokens), shared breaker/attribution paths identical across files, artifact CSVs still reproduce every §11.3/§11.4 number (fill 75.0/23.0, absorbed-median 92%, agreement 20/24, quiet 2.9¢), ledger schema health, crontab registration. Legacy `test_money_scripts.py` drift-fixed (CASH_FLOOR 30→60 assertion with provenance comment) — **both suites green**.
- **Grader observability:** graduation recommendation now prints its FULL text to the cron log (TG carries only a truncated preview).
- **Reviewed-and-left (with reasons):** pilot teaching docs / REWARDS_PILOT_* / PILOT_TEACHINGS are dated historical records; hunt()'s 900-rank pagination ceiling is safe under volume-desc ordering + the ≥$3k vol floor (documented here, not changed); `out/status_report.md`'s "Pinned — mine" label predates the full-wallet ruling but belongs to another pipeline's generator; a transient mid-write read of ladders.db showed a bogus single-family view and self-corrected on recheck (WAL-mode collector was mid-pass — no action); `pmovement/*` + `polymarket_skill.md` working-tree changes belong to the other session and were neither touched nor staged.

## 12. Value-weighted rebalancer (chartered 2026-12-28 ~22:0xZ, owner-approved — question-tool spec session)

**Owner directive:** after the cancel phase, evaluate EVERY open order and every scout candidate and assign (a) a probability the order fills and (b) a diversifying factor in [0,1] — 0 when the extreme event that would lose this market is likely correlated with losses elsewhere in the portfolio, 1 when nothing else shares that fate — scaling down with the portfolio's exposure to that event. Overall value ranks orders and candidates on ONE ladder; low-value resting orders are gradually divested (size reduced) to fund candidates, and reallocated capital scales high-value orders up, per-order limits binding.

**Spec as ruled (six forks + three numerics, owner answers 2026-12-28):**
1. **P(fill-before-resolution)** = P(the order's remaining unfilled size completes BEFORE RESOLUTION). Estimator: transparent heuristic v1 — top-of-book decay `exp(-gap¢/1.5)` (floor 0.05), flow tiers 0.35/0.7/1.0 from the last-20 prints (sells at-or-below our px, the same probe the cancel test uses), time factor `clip(h/48, 0.4, 1)`; clipped [0.01, 0.99]. Owner choice: "heuristic now + log for calibration" — every component rides to `out/order_scores.jsonl` with outcomes for the later fill-model calibration (S1 pattern: measure first, tune second; never tune pre-registration windows).
2. **Composite = ORDINAL ranking score only** (owner choice — no dollar semantics): `score = P × DF × forward-edge %/day`. Resting-order edge = `(1−px)/px×100 ÷ (hrs/24)` — identical units to candidate velocity, so orders and candidates share one ladder. Orders with unknown horizon are scored-but-not-actionable (fail-safe to status quo).
3. **DF = min(DF_family, DF_beta)**, both from self-excluded wallet-wide exposure vs cap (each leg's own cost removed from its bucket/beta numerator — an isolated fate scores 1), clamped [0,1]: family = driver×direction bucket (`tail_fam`) exposure vs its scenario cap (20% generic / 10% spike-side — deploy()'s own enforced caps reused as the correlation yardstick); **crypto-beta overlay** pools ALL crypto legs (asset regex ∪ BTC*/ETH* drivers ∪ CRYPTALT family) into one shared factor vs `BETA_CAP = **25% of TV**` (owner-ruled number — no crypto-wide cap existed before; stacks under, never replaces, the per-market 5% crypto cap). Saturated bucket ⇒ 0.
4. **Scale-up ceiling: the existing stack unchanged** — $200 core / $100 fat-tail zone nominals, ≤40%-of-book-notional re-checked at the LIVE book, 20%/10% scenario room, 5% crypto-per-market room. Drawn only from leftover idle capital above the $200 RELAX_RESERVE that neither tier could place.
5. **Resize mechanics:** cancel+repost ONLY — `py_clob_client_v2` has NO amend endpoint (verified 2026-12-28: create/post/cancel only), so every resize burns queue position at the same price; hence churn guards: `HYST` 1.25× relative hysteresis (act only when the target outscores the source by the margin), STEP ≤ ±25% of remaining size per run, 24h per-order cooldown (state `hygiene_state.json.resize_cd`, crash-safe persisted after each executed resize), MAX_RESIZES=6 per run total, venue `orderMinSize` floor (a sub-min target leaves the order UNTOUCHED — fail-safe to status quo), non-crossing repost required. Wick-sleeve tokens exempt (the owner exemption extends from the cancel test to resizing); SELL side remains scan-only. Cancel-landed/repost-failed is disclosed loudly in-log and journaled (`GONE-REPOST-FAILED`) — never silently absorbed.
6. **Rollout:** `PHASE` constant — **"shadow"** (score+log only; shipped 2026-12-28) → **"divest"** (shrink-to-feed candidates in-tick) → **"full"** (+ merit scale-ups). ACCELERATE path reserved by owner: flipping PHASE is a one-line dated-comment edit on owner word — no redesign. Do not flip unilaterally; judge on post-ship data only (§4).

**Invariants kept:** eligibility gates, deploy-order doctrine (GPU/non-crypto/crypto priority + S1 cell edges — extracted verbatim to `deploy_order()` so divest funds candidates in exactly the placement order), R2 place-time re-verification with named degraded dimensions, tail/crypto caps, Telegram discipline (resizes notify + count as activity; idle throttle intact), stdlib-only. Divest frees cash IN-TICK (candidate deploys the same run); approximated per-candidate need affects only how much is freed, never what may deploy.

**Artifacts:** scores/components/actions journal `out/order_scores.jsonl` — one JSON object per line, three kinds: ORDER rows {ts, kind:"order", tok, q, px, rem, p, top, flow, time, df_family, df_beta, df, edge_per_day, score, bucket, crypto, hrs, action}; CANDIDATE rows add {tier} with kind:"candidate" (action:"hunt"); RESIZE rows {ts, kind:"resize", action(shrink|scale), tok, label, px, old_rem, new_rem, released(signed USD — negative = consumed), cand, verdict(REPOSTED | GONE-REPOST-FAILED | DRY-RUN-SIMULATED)}. The fill-model calibration join key is (tok, ts) against later ticks' venue state; components exist so the heuristic can be refit without re-probing. Hermetic suite `tests/test_value_weighted_rebalancer.py` (pure-core units, constant locks incl. the PHASE=="shadow" pre-acceleration invariant, wiring anchors, doc↔code numeric agreement); backup `order_hygiene_cron.py.bak-20261228-preValueWeighting`; `--dry-run` verifies the divest simulation path end-to-end without venue writes.

**First light (evidence):** the 2026-12-28 22:10 UTC tick ran the shadow phase live and clean — 15 resting orders + 7 candidates scored (22 journal rows written, 0 resize rows), wick/beta overlays computed ($734.75 crypto-beta exposure vs $1,370.81 cap at scan time), zero actions taken, `[done]` logged. Score spread on that pass: saturated GPU-bucket legs 0.007–0.011 (first-divest candidates under the metric), isolated high-DF legs up to 0.346 — consistent with the dry-run simulation and with §12's intent.

## 13. hygiene_runs.db — efficiency telemetry & outcome grading (chartered 2026-12-28 ~23:3xZ, owner-approved)

**Owner directive:** at the end of each hygiene run, store ALL relevant information of that run in a new SQLite DB (`hygiene_runs`) whose purpose is to MEASURE the efficiency of hygiene runs and ultimately IMPROVE it. Owner rulings this session: build the outcome annotator in the same change ("build annotator now too") and bound the rejection capture ("bounded near-miss sample").

**Principles encoded (house culture made structural):**
- **Telemetry never imperils execution.** Every writer in `hygiene_db.py` is individually fail-safe (sqlite error -> `[db]` disclosure, returns falsy); every engine call site guards on `RUN_ID`. A persist failure leaves the run row OPEN ('running') — which doubles as the forensic marker for that exact tick.
- **Decision-time snapshots are the source of truth.** Price history is span-capped, coarsened past ~7d and resolution-pinned (skill §3/§5) — what a run saw (book, flow, gap, hours, scores, exposures) is recorded AT decision time, not reconstructed later.
- **A stale `status='running'` row IS the crash detector.** Runs INSERT at tick start and UPDATE at finish; a missing `[done]` is now queryable (the 12-27 auth-glitch class stops being a mystery). `/tmp` logs rotate away; the DB does not.
- Stdlib sqlite3 only; WAL + synchronous=NORMAL + busy_timeout + temp_store=MEMORY (disk-full corruption lesson); `PRAGMA user_version=1` gates future migrations; gitignored (`*.db` + sidecars, .gitignore:44-47) like all repo data; append-only (grading writes live AWAY from decisions, in `annotated_outcomes`).

**Tables:** `runs` (lifecycle + end cash + totals + guards_json constants snapshot + state_json context + api_json counters + timing_json phase marks) · `order_evaluations` (every evaluated resting order incl. SELL scan-only and wick-exempt rows: observables + full score decomposition + action taken; dark-book orders disclosed as invisible — they fail closed anyway) · `candidate_evaluations` (passed-gate candidates with scores + deploy outcomes carrying NAMED kill dimensions — `r2_degraded:<dims>`, `cap_room_tail`, `zero_size_clip`, … — plus the bounded near-miss sample: `NEAR_MISS_CAP=200` per tier per run, velocity-ranked, gate rejections collected at ZERO extra API cost) · `resize_actions` (executed resizes AND guard-skips AND dry simulations — queue-burn accounting needs both sides) · `idle_events` (the opportunity-cost ledger: unpinned vs reserve, excess$, candidate counts, notice sent vs throttled) · `run_notes` (verbatim notes survive log rotation) · `annotated_outcomes` (nightly grading; UNIQUE per target). Dry-run ticks persist too, flagged `dry_run=1`. Growth: worst case ~500 rows/day ≈ <1 MB/month.

**Annotator — `grade_hygiene_runs.py`, cron `5 5 * * *` daily (owner-ruled this session):** read-only toward the venue; writes ONLY `annotated_outcomes`. Resolution graded ONLY on genuine convergence (winning side ≥0.97 AND losing ≤0.03 — skill §5 GOTCHA 7; dead-book 0.0/1.0 prints never fake the crossing; closed-without-convergence grades 'unknown', never guessed). Fill evidence vocabulary is honest by construction: `trade-print-at-or-above` (direct positive evidence), `no-print-in-visible-window` (absence OF EVIDENCE — explicitly NOT proof of no-fill; the trades endpoint's window is bounded and epoch-form stamps are skipped rather than lexcompared — GOTCHA 8 defense), `indeterminate-v1` (probe failed). Retries capped (2) with backoff; silent tool (NO Telegram — noise ruling); exits non-zero when >25% of a batch errors so coverage gaps surface in logs. Cross-tick absence inference (order gone next tick with no recorded action) is deliberately left to future analysis joins, not guessed here.

**The efficiency questions this unlocks (query catalog):** (1) capital drag — mean unpinned-above-reserve per month, share of runs parking deployable cash; (2) queue-burn ROI — shrunk orders' lost premium vs fed candidates' earned return; (3) cancel-test precision — decisions vs counterfactual fill evidence, stratified by gap/flow/convergence; (4) gate yield — kill-reason distributions over time, threshold sensitivity, near-miss repricing audits ("what did our gates cost us?"); (5) placement quality by cohort — join (tok, ts) to calibration_ledger/entry_cells for realized $/day per band/tail/family, and PHASE A/B shadow-vs-divest-vs-full comparison; (6) ops health — duration trend from timing_json, API calls/run, error classes, stale-running crash census; (7) idle opportunity cost — idle_events.excess × median missed-tier velocity; (8) fill-model calibration — components ride along for refitting the P(fill) heuristic without re-probing.

**Coexistence note:** `out/order_scores.jsonl` keeps being written (documented §12 artifact, asserted by the rebalancer suite); the DB is now the system of record.

**Cash-semantics addendum (dated 2026-12-30 ~12:3xZ, owner approval "Ok add them"; evidence: mini-reconciliation artifact `out/mini_recon_20261230_midday.md`, commit 7e9ab1b — midday window attributed to ≤$0.01 across run-triples #21–#24, the capture series and the venue feed simultaneously):**
- **S-A (columns).** `portfolio_hourly.csv` col1 `cash_usdc` = collateral **TOTAL** (free cash PLUS capital locked in unfilled orders); col11 `pinned_usdc` = remaining lock value K; free = col1 − col11. Run-table triples satisfy raw = pin + unpinned to ±$0.01 (verified #21–#24). Any analysis reading col1 as "free cash" double-counts locked capital against the cushion floor.
- **S-B (movers).** Placements move K only — raw never moves on an order going out (capture proof: 10:20 Z pin +93.62 with col1 flat). **Fills are the sole collateral reducer**: locked USDC converts into position shares and leaves the collateral bucket, so every raw step must equal a fill/redeem/deposit receipt sum to the cent. Cancels/harvests RESTORE raw (none occurred in the verified window).
- **S-C (walk discipline).** Therefore an unexplained raw delta can only originate from fills, redemptions/deposits/withdrawals, or genuine leakage — placements and cancels are excluded by construction. The midday misattribution ("−48.88 placement commit") was in fact the Abdusattorov order's instant fill printing one minute after submission; corrected of record in the mini-recon, no numeric surface ever depended on it. Cadence footnote from the same walk: back-to-back manual + auto ticks proved state-scan-idempotent (the 12:10 Z automatic immediately after the manual 12:05 Z tick changed nothing). Deprecating the JSONL twin is a future owner ruling, not this change's assumption. **Verification:** hermetic suite `tests/test_hygiene_runs_db.py` (schema/pragmas, lifecycle+crash census, writer round-trips, cap ranking, pending-windows, annotation dedupe, classifier boundaries, annotator honesty degradation, engine wiring anchors, doctrine agreement, crontab registration); backup `order_hygiene_cron.py.bak-20261228-preHygieneDB`.
