# Trajectory study — election DB patterns and their tradeability (2026-12-11)

Instrument: `trajectory_lab.py` (T1–T7) + `trajectory_stage2.py` (S1–S3) over the
elections collector DB. Sample: **1,430 resolved election markets** (last bid ≥.97/≤.03)
with ≥168 hourly book snapshots that traded through the 10–90 zone at some point.
All trade grades use the standing doctrine: **conservative maker fills** (our bid fills
only when the tape prints through our level), hold-to-resolution, 100-share clips,
break-even bar P* = entry price.

## The one pattern that survives grading: favorite-break continuation

Sustained break **UP through 0.75** (≥8c move, held 12h), then maker YES bid at the
break price, fill on any dip back, hold to resolution:

| cut | n filled | avg entry | hit | z vs bar | $/100sh | $/trade |
|---|---|---|---|---|---|---|
| all | 146 | 0.881 | **0.979** | +3.7 | +1,430 | +9.75 |
| ex dying books | 111 | 0.889 | **0.973** | +2.8 | +935 | +8.4 |
| ≥2d to election | 138 | 0.882 | 0.978 | +3.5 | +1,332 | +9.65 |

146 fills spread over **100 distinct events** (top-3 events = 10% of fills) — the edge
is broad market structure, not one election. Capital-weighted velocity ≈ **+0.6%/day**
on deployed capital (mean lock ~15d) — below the 1%/day M10 unlock bar on its own, but
the first positive maker-conservative result found anywhere in this program.

UP>0.50 is directionally similar (hit .845 vs entry .77) but collapses to z=+1.1 when
markets whose books died pre-election are excluded → **watch-only, no engine**.
UP-through-0.90 breaks never maker-fill (the tape never comes back to you).

## Why the other patterns die: the maker's curse

The market's unconditional edge is a mirage that only survives maker execution in ONE
direction (into strength). Everywhere else, *filling is the poison*:

| pattern | unconditional signal | maker-executed verdict |
|---|---|---|
| Calibration T-7d/3d | favorites underpriced +6..+28pts every band ≥.35 (e.g. .50-.65 → wins 86%) | dip-entry fills are adverse: filled trades LOSE −1.6 to −3.4$/tr |
| Buy longshots <.20 at T-7d | "+20pt edge" | **sample artifact** (hi≥.10 selection); at T-24h the ≤10c bands are fairly/over-priced (5-10c wins 4%) |
| Momentum chase (up-jump ≥8c, n=4,437) | 24h avg move ≈ −0.7c; only 27% continue | runner+pullback entry: hit .268 vs entry .338 → −7$/tr |
| Death spiral (dn-jump, n=4,013) | 24h avg move **−12c** (fat tails to 0) | NO entry fills on the modal reversion: hit .357 vs bar .732 → **−37.5$/tr** |
| Down-breaks through .50/.25/.10 | — | all deeply negative (−17 to −29$/tr) |
| Fade favorites .80-.95 @T-2d | fills easily (n=163) | hit **1.2%** vs bar ~9% → −$1,447. Strictly toxic. |
| Field propagation (A jumps → sibling, 10,025 pairs) | sibling 6h move −0.17c ≈ zero | fade-sibling: hit .40, −62.6k$/−7.8$ per trade. Dead. |
| Overnight overreaction | 45% fade either daypart | no asymmetry. Dead. |

**Doctrine-level reading.** The venue is a favorite-longshot-biased book: crowds pay up
for lottery tickets and panic-sell on scary prints, so *eventual winners are cheap at
3–7-day horizons and cheap exactly when a dip lets you fill as maker*. Every pattern
that wants to fade strength or chase weakness is the crowd's pattern, and the data says
the crowd loses at −$8 to −$37 per 100 shares. Fills-on-dips-into-confirmed-strength is
the only place adverse selection works FOR you.

## Risk geometry for the thesis (S1)
Among eventual winners priced .75–.90 at T-7d, **16.5% dipped under .50 afterward**
(33.8% for .50–.75 winners). Any tight stop inside the position is guaranteed to be
killed by ordinary volatility; the position must be sized to survive to resolution
(which the M-risk rules already enforce) — this is the quantitative case for
stop-free, size-capped favorite entries and against E1/E7-style grind-and-flip kills
in the high band.

## Engine E8 "break-continuation favorite" — SHIPPED to paper trading (spec v2.2, 2026-12-11)
Trigger (stateless on 8d tape): first YES print ≥0.78 within 96h, every print since ≥0.73,
origin ≤0.68 within the 72h before the break, DTE 2–30d, entry band .78–.94.
Entry: maker YES bid at the live ask−tick, GTC until fill or T-6h. Exit: resolution
(target 0.97; kill at catastrophe-depth 0.02 only — no stop: the S1 dip statistics make
any tight stop provably harmful at these levels; risk is carried by size, ≤$50 clips,
max 2 concurrent). Grade vs P* (full-loss bar ≈ entry); M10 bars apply (n≥30 filled
before any live capital). The retro evidence above is v0 data; **E8's forward paper
ledger alone decides its fate.** Differences from the retro geometry, recorded
pre-forward: retro armed at ≥.83 and entered at the confirmation print without an
origin-below requirement; E8 implements the pre-registered spec above (arm .78, origin
≤.68) and caps DTE at 30d (retro clean-sample mean was ~15d).

## Files
- `trajectory_lab.py`, `trajectory_stage2.py` (cache: /tmp/opencode/traj_cache.pkl)
- `out/trajectory_results.json`, `out/trajectory_stage2.json`
- `taker_recheck.py` → `out/taker_results.json` (taker re-grade, 2026-12-11)

## Honest caveats
1. 34-day window (Nov 7–Dec 11), mostly small/mid election markets; E8 must re-prove
   itself forward and on larger fields.
2. Markets ending UNDECIDED (last bid .03–.97, 1,843 of them) are excluded — any upward
   breaks that fizzled into ambiguity are missing from the numerator. The ex-dying-books
   cut (z=+2.8) is the best available defense; magnitude of the bias is not fully known.
3. Maker-fill model ignores queue position (slightly optimistic).
4. Low-band calibration numbers (<0.20 at T-7d) are sample-selection artifacts and must
   not be quoted as evidence for longshot buying.

## Taker re-grade (2026-12-11): which maker deaths were execution, not edge
User hypothesis: maker deaths came from fill-selection (bids fill only into adverse
moves). Test: re-enter every dead strategy as TAKER (buy YES at the posted ask, NO at
1−bid; 100% of signals execute; no taker fee exists on Polymarket today, 50bp reported
as sensitivity; hold to resolution pays par so only one spread is paid). Verdict splits
the dead cleanly:

**Execution deaths — real unconditional edge, only maker-executable was toxic:**
- Favourite bands, buy-at-ask, hold to resolution: .80–.90 wins .92/.95/1.00 vs ask
  bars .86/.86/.87 at T-7d/T-3d/T-24h → **+$5.8/+8.8/+13.4 per 100sh**; .90–.97 positive
  at all three horizons (ex-dying-books holds). The venue's favourite-longshot bias
  pays the full ask. Mirror image: taker LONGSHOT buying is thoroughly negative
  (10–20¢ band −$9.5/tr) — maker longshot "fills" were being paid the spread to catch
  knives, which is why they looked alive and lost.
- Confirmed DOWN-breaks flip mildly positive taker at every level (DN>0.25 +$4.4,
  hit .958 vs .914) — the death-spiral maker loss was pure fill-on-bounce selection;
  but velocity ≈ +0.04%/d: EV exists, economics do not. No engine.
- Last-mile ride (.80–.95 @T-2d): taker +$3.5/tr, 67 fills vs maker's 22 — slightly
  better than maker. Folded into E9's band, not a separate engine.

**Genuine zero-edge (taker cannot save):** momentum chasing (−$1.9/tr, hit .478 vs
.497), raw unconfirmed crash chasing (−$8.5), field propagation (hit .504 at .523 —
siblings simply do not lag). The maker grade was *hiding* how negative these were,
not distorting them.

**E8 needs no taker:** break-continuation @.75 works both ways (maker +$9.75/tr/146
fills vs taker +$7.94/167); maker is better per trade because dip-fills on *confirmed*
strength are not adverse, unlike dips on unconfirmed prices. E8 stays maker (R1).

**→ Engine E9 "taker favourite-band" shipped as paper (spec v2.3)** under doctrine
Amendment 1 (entry-only marketable exception, maker exits, ≤$50 clips, ≤4 concurrent,
spread ≤2¢, entry ≤.945 incl. 1-tick slippage booked). Retro is prior only; the
forward ledger decides per M10. Caveats carried into its grading: small n per band-
horizon (~90 correlated trades), decided-book survivorship, hourly-bar entry timing
optimistic on fast tapes.
