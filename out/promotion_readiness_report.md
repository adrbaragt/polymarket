# Promotion-readiness report — §12 Value-Weighted Rebalancer (shadow → divest → full)

_Generated 2026-12-29 ~07:5x Z on owner request ("Give me that promotion readiness report").
Evidence base: hygiene_runs.db (fresh queries this hour), nightly annotator output (last batch Mon 05:05Z),
retro-grade backtest artifacts (rerun 07:44Z), doctrine §12 charter verbatim. Every number below was
queried or recomputed for this document — nothing carried over from memory._

## VERDICT (headline)

**NOT READY — remain in SHADOW.** Not because the machinery looks unhealthy (it does not; see §4),
but because **the evidence base currently contains almost no negative outcomes anywhere**, and a
forecaster that has never met a loss cannot be certified on a sample where "always predict win"
would score perfectly. The charter's own rule governs: *"Do not flip unilaterally; judge on
post-ship data only (§4)."* Post-ship data now exists but is win-saturated by cohort composition,
not by scorer excellence. The January settlement wave plus daily annotator/retro compounding should
produce a decision-grade sample within roughly a week — concrete gates in §5.

## 1. Charter recap (what promotion would switch on)

PHASE ladder per §12.6: **shadow** (score+log only; shipped 2026-12-28) → **divest** (shrink
low-value resting orders in-tick to fund hunt candidates; freed cash deploys same run) → **full**
(+ merit scale-ups within the unchanged ceiling stack). Flip mechanics are reserved to the owner
(one-line dated-comment edit); a hermetic test locks `PHASE=="shadow"` pre-acceleration, so no
accidental promotion exists. Divest economics if promoted: queue-position burn on every resize
(cancel+repost only — no amend endpoint), guarded by HYST 1.25×, STEP ≤±25%, 24 h per-order
cooldown, MAX_RESIZES 6/run, venue min-size floor, wick tokens exempt, SELL side scan-only,
GONE-REPOST-FAILED disclosed loudly.

## 2. Evidence inventory (as queried this hour)

| Source | Volume | Decidable | Wins | Losses | Note |
|---|---|---|---|---|---|
| Live annotator (`annotated_outcomes`, order-side) | 89 rows | 73 resolved | **73** | **0** | 16 still open; convergence-strict grading; today's 05:05Z batch added nothing new (settle windows not yet matured) |
| Retro backtest (candidate-side, venue-derived) | 1,627 rows / 134 markets | **4 unique (market×side) pairs** | 2 | **2** | Both losses are SCREENING-level (`deploy_outcome=None` — no capital at risk): ETH-disproof NO-side & dip-to-$49k-Dec29 NO-side evaluated against resolved-YES markets |
| Retro curated addendum | 1 | 1 | 0 | **1** | Chile −100 % literature receipt (doctrine §10) — tagged, reported separately from venue rates |
| Side-unrecorded blocker | 95 candidate rows | — | — | — | Writer-side telemetry gap: `outcome` empty on Dec-28-daily-era rows → **permanently ungradeable post-hoc**; the single biggest constraint on sample growth |
| Open candidate rows | 1,528 | pending Jan 1–4 settlements | — | — | The automatic sample engine: year-end cluster + dailies resolve into the grading window over the next days |

Score-journal accumulation (promotion fuel, growing daily): 98 ORDER rows + 20 CANDIDATE rows in
`out/order_scores.jsonl`; 125 `order_evaluations` with 79 annotated; components (p_fill, top/flow/time
factors, df_family, df_beta, edge, score) persist per §13 design so the P(fill) heuristic can be
refitted later without re-probing.

## 3. Why the win-saturation is structural, not suspicious

The live cohort is converged year-end carry (NO-side legs at 0.94–0.99 pricing ≈ venue-implied
~3 % loss odds per leg). Expecting ~2 losses in 73 resolved such legs is consistent with those
base rates — observing ZERO is normal sampling, not scorer magic, and equally unable to reveal
scorer failure. Discrimination power requires cohorts with genuine variance: short-fuse dailies,
strike-count markets, announcement-rush families, fat-tail-zone (0.90–0.95) entries, and the
candidate-side mirror pairs the retro grader harvests. All of those are arriving through the
Jan 1–4 wave and the daily pipelines; none requires new betting to obtain.

## 4. What CAN honestly be said about the machinery today (health ≠ readiness)

- **Pipeline integrity:** 7/7 runs persisted; live runs all `ok`; durations stable-to-improving
  (133→119 s; the 15 s outlier was the legitimate below-cushion fast-path); guards snapshot frozen
  across runs (constants audit-clean); stale-running crash detector armed; WAL/disk-hardened DB.
- **Shadow compliance:** ZERO resize actions ever recorded (`n_resize_*` sums to 0 across all runs;
  actions column shows only `none`/`sell_scan_only`); the invariant tests lock the phase constant.
- **Overlay sanity at first light (charter-recorded) and now:** crypto-beta exposure tracks its cap
  correctly ($634.74 exposed vs $1,370.81 BETA_CAP at 25 %-of-TV ⇒ unsaturated ⇒ DF_beta≈1 typical);
  saturated-bucket legs correctly sink to divest-candidate scores (GPU trio 0.007–0.011 observed).
- **Honesty architecture:** annotator grades RESOLVED only on genuine convergence, vocabulary
  distinguishes evidence from absence-of-evidence, non-zero exit on >25 % batch errors, silent by
  design; retro grader inherits the same commandments plus loud-fail guards and a publication
  invariant that aborted twice rather than ship misleading rollups (both incidents disclosed in
  commits 0aa7881/4ad095c lineage).
- **Coverage:** every resting order scored every tick (15→17 as book grew); near-miss candidate
  capture bounded at zero extra API cost per §13.

## 5. Proposed quantitative readiness gates (to codify on owner word)

Promotion shadow → **divest** requires ALL of:
1. **Loss representation:** ≥100 order-side resolved annotations containing ≥5 genuine losses
   (venue-confirmed), OR the deduped candidate-side decidable set reaching ≥100 pairs with ≥5
   losses including ≥1 deployed-class loss. (Mirrors the house S1 precedent: n≥100 minimum-evidence.)
2. **Monotonicity:** score-bucketed outcome rates ordered (higher predicted value ⇒ higher realized
   win rate) at that sample size — quintile check, reported with counts, no curve-fitting.
3. **Gap closure:** the `side-unrecorded` writer defect fixed at source so new windows grade
   naturally (95 dead rows prove the cost of ignoring it).
Then **divest → full** additionally requires the §13(2) queue-burn ROI question answered from
`resize_actions`: shrunk orders' forgone premium vs fed candidates' earned return, net positive
over ≥30 days of divest-phase operation.

**Forecast:** with the Jan 1–4 settlement wave converting hundreds of open rows, plus daily
annotator (05:05Z) and retro (05:30Z) compounding, gate 1 plausibly lands ~Jan 5–7 IF losses
materialize at base rates; if the calm regime persists past ~Jan 10 with <5 losses, the honest
move is extending shadow (the metric stays uninformative, not green) — and the alternative
evidence route is retrospective seeding (grading the wallet's documented historical losers beyond
Chile into the addendum mechanism), available on owner word.

## 6. Recommendation

Hold SHADOW. It costs nothing (zero actions, verified) while the sample matures under two automated
graders. Re-assess at the earlier of: gate-1 threshold met, or 2027-01-10. When it's time, the
flip is a one-line dated edit with the owner's word — exactly the acceleration path §12.6 reserved.

_Artifacts referenced: out/retro_summary.md · out/retro_candidate_annotations.jsonl · out/order_scores.jsonl · hygiene_runs.db tables runs/order_evaluations/candidate_evaluations/annotated_outcomes · doctrine §12/§13._
