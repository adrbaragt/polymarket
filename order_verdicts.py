#!/usr/bin/env python3
"""order_verdicts.py — PURE verdict ladder for resting-order keep/cancel assessment.

Extracted verbatim-from-behavior out of status_report.py's inline chain on owner approval
(2026-12-30 ~05:1xZ, "OK go ahead" following the B200-January false-alarm analysis) so the
classification logic is hermetically testable without importing the network-bound report
script. Zero dependencies, zero I/O: inputs in, verdict string out.

VERDICT LADDER (order matters; first match wins)
  0. OWNER OVERRIDE by slug (ruled history encoded in the caller's OVERRIDE map)
  1. dist >= 4c            -> CANCEL lottery distance (no benign fill path)
  2. |dist| <= 1c          -> KEEP at-touch  [NEW spec 2026-12-30]
     A limit sitting within 1c of the mid is AT the market on its own terms; thin day-volume
     is a liquidity fact about the tape, NOT a death signal for the order. The pre-fix ladder
     let the vol<$1,000 gate override position quality and narrated healthy carry legs as
     "dead book — cancel" (false alarm incident: Ornn B200-January, out/status_report.md
     row 7 of the 2026-12-28 11:21Z report, while the order sat exactly at the best bid).
     Warnings that fire on healthy orders train us to ignore warnings that matter.
  3. vol < $1,000          -> CANCEL dead book (unchanged for genuinely-off-market rests)
  4. dist <= 2c & vol>=5k  -> KEEP competitive with real flow
  5. behind & hrs < 12     -> LET LAPSE (expiry frees the cash)
  6. otherwise             -> KEEP patience order

Semantics carried over unchanged from the original inline code:
  dist  = (mid - our_px) * 100 in cents, signed; None when no two-sided quote
  behind= our px strictly below best bid - 0.1c (underbid posture)
  vol   = gamma volume24hr USD; hrs = hours to resolution (None allowed)
"""

OVERRIDE_HISTORY = {
    "bitcoin-above-40k-on-december-17-2026":
        "LET LAPSE if unfilled by resolution — exposure already ample on this market; do not chase the bid up",
}


def classify_verdict(slug, dist, behind, vol, hrs, overrides=None):
    """Return the assessment verdict string for one resting order. Pure: no I/O."""
    ov = overrides if overrides is not None else OVERRIDE_HISTORY
    if slug in ov:
        return ov[slug]
    if dist is not None and dist >= 4:
        return "CANCEL — resting too far from market (lottery distance; no benign fill path)"
    if dist is not None and abs(dist) <= 1.0:
        return ("KEEP — at/best-bid touch (≤1c of mid); thin tape is liquidity, not death — "
                "do-not-cancel narrative suppressed (owner spec 2026-12-30)")
    if vol < 1000:
        return "CANCEL — dead book (near-zero flow; fills only on a market-sell)"
    if dist is not None and dist <= 2 and vol >= 5000:
        return "KEEP — competitive at/near the bid with real flow"
    if behind and hrs is not None and hrs < 12:
        return "LET LAPSE — short horizon, behind the bid; expiry frees the cash"
    return "KEEP — patience order; re-assess at next report"
