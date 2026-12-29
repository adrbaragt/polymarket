# Retro-graded candidate outcomes (backtest of the shadow scorer's consideration set)

_Generated 2026-12-29 07:43 UTC by retro_grade_candidates.py · method: convergence rule verbatim from the nightly annotator (win ≥0.97 / lose ≤0.03, else unknown — never guessed) · ISOLATED artifacts (no writes to hygiene_runs.db)._

## Headline counts (rows)
- total candidate rows graded: **1628** (incl. 1 curated addendum)
- resolved: **5** → wins 2 · **LOSSES 3**
- open (venue still trading): 1528 · unknown (closed w/o convergence): 0 · unresolved (no source found): 0 · **side-unrecorded (DB rows missing `outcome`; excluded from rates, flagged as telemetry gap)**: 95
- resolution sources: {'gamma-slug': 1573, 'clob': 54, 'doctrine-§10-record (venue no longer carries the market; incident entry is the authoritative receipt: −$6.54/−100%)': 1}
- realized hit-rate on resolved set: **40.0%** (2/5)
- DEDUP view (unique market×side pairs, latest verdict): **2W / 3L** over 5 pairs → 40.0% win-rate where decidable
- VENUE-DERIVED ONLY (curated literature addendum excluded): **2W / 2L** over 4 rows
- of which DEPLOYED-then-resolved: 0/1 won

## Genuine downside events recovered (the discrimination fuel)
- [resolved_no] Will the Central Bank of Chile make no change to the monetary po — side yes @ entry-bid 0.87 (vel None/d, hrs None, tier pilot, deploy: placed-and-lost, src doctrine-§10-record (venue no longer carries the market; incident entry is the authoritative receipt: −$6.54/−100%))
- [resolved_yes] Exponential Time Hypothesis disproof confirmed by Decemb — side no @ entry-bid None (vel None/d, hrs 74.8, tier normal, deploy: None, src clob)
- [resolved_yes] Will Bitcoin dip to $49,000 on December 29? — side no @ entry-bid None (vel None/d, hrs 22.8, tier normal, deploy: None, src clob)

## Caveats
- Candidate rows are EVALUATIONS, not fills: 'won' here means the engine's considered side would have paid — it does not assert capital was at risk unless deploy_outcome says placed.
- Rows repeat across runs for the same market (time-series of snapshots); hit-rate denominators therefore weight busy markets heavier. Dedup-by-(cid,side) variant available on request.
- Unresolved/unknown buckets are honest gaps, not silent drops; re-running after venues finalize more markets shrinks them.
- SIDE-UNRECORDED rows are a data-quality finding about the candidate_evaluations writer itself (parallel telemetry workstream): evaluations stored without the scored side cannot ever be graded post-hoc — worth fixing at the source so future windows carry verdicts.
- One curated literature-sourced addendum (Chile −100%, tagged by its `method` field) IS counted in the headline totals above; the venue-derived-only breakdown is printed separately so the single non-venue datapoint can never silently drive a rate.
