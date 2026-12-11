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

## Pre-registered engine proposal: E8 "break-continuation favorite"
Trigger (stateful): YES bid crosses ≥0.78 from ≤0.68 and holds ≥0.73 for 12h; DTE ≥ 2d.
Entry: maker YES bid at trigger price, GTC until fill or T-2d; one per market; sleeve
size ≤$50. Exit: resolution only (no stop; no early exit — the S1 dip statistics make
any stop provably harmful at these levels).
Grade vs P* = entry; M10 bars apply (n≥30 filled before any live capital).
Retro evidence above is on v0 data; E8's forward paper ledger decides per protocol.

## Files
- `trajectory_lab.py`, `trajectory_stage2.py` (cache: /tmp/opencode/traj_cache.pkl)
- `out/trajectory_results.json`, `out/trajectory_stage2.json`

## Honest caveats
1. 34-day window (Nov 7–Dec 11), mostly small/mid election markets; E8 must re-prove
   itself forward and on larger fields.
2. Markets ending UNDECIDED (last bid .03–.97, 1,843 of them) are excluded — any upward
   breaks that fizzled into ambiguity are missing from the numerator. The ex-dying-books
   cut (z=+2.8) is the best available defense; magnitude of the bias is not fully known.
3. Maker-fill model ignores queue position (slightly optimistic).
4. Low-band calibration numbers (<0.20 at T-7d) are sample-selection artifacts and must
   not be quoted as evidence for longshot buying.
