#!/usr/bin/env python3
"""test_status_order_verdicts.py — hermetic suite for order_verdicts.classify_verdict.

Owner-approved spec 2026-12-30 ("OK go ahead"): the at-touch exemption must fire for
zero/near-mid rests in thin tape, while EVERY pre-existing branch outcome stays verbatim
for off-touch geometries (including the pre-existing signed-dist quirks, preserved not
fixed — see PRESERVED QUIRK assertions below). Run: python3 tests/test_status_order_verdicts.py
(pytest-compatible: test_* functions, no fixtures, no network, no I/O.)
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from order_verdicts import classify_verdict as V, OVERRIDE_HISTORY

TOUCH = "KEEP — at/best-bid touch"
LOTTERY = "CANCEL — resting too far from market"
DEAD = "CANCEL — dead book"
COMPET = "KEEP — competitive at/near the bid with real flow"
LAPSE = "LET LAPSE"
PATIENCE = "KEEP — patience order"


def test_touch_exempt_even_thin_tape():
    # THE FIX: B200-January geometry — at mid, day-volume $340 — must NOT be dead-book-cancelled
    v = V("some-slug", 0.5, False, 340, 792)
    assert v.startswith(TOUCH), v
    v = V("some-slug", -0.4, False, 12, 8800)   # sell-side mirror of the same geometry
    assert v.startswith(TOUCH), v
    v = V("some-slug", 0.0, True, 0, 100)       # even 'behind'+low-vol cannot outrank touch when AT mid
    assert v.startswith(TOUCH), v


def test_lottery_still_cancels_first():
    v = V("s", 4.0, False, 90000, 100)
    assert v.startswith(LOTTERY), v
    v = V("s", 12.5, True, 50, 5)               # lottery outranks lapse/deadbook alike
    assert v.startswith(LOTTERY), v


def test_dead_book_unchanged_off_touch():
    # genuinely off-market rest in thin tape keeps its old verdict verbatim
    v = V("s", 2.5, False, 500, 100)
    assert v.startswith(DEAD), v
    v = V("s", None, False, 999, None)          # one-sided book fails closed into dead-book
    assert v.startswith(DEAD), v


def test_competitive_and_lapse_preserved():
    v = V("s", 1.5, False, 6000, 100)           # between touch band and competitive gate? dist 1.5 >1 -> competitive path
    assert v.startswith(COMPET), v
    v = V("s", 3.0, True, 2000, 5)
    assert v.startswith(LAPSE), v


def test_patience_default_preserved():
    v = V("s", 3.0, False, 2000, 100)
    assert v.startswith(PATIENCE), v


def test_preserved_quirk_signed_dist_sell_far_above_mid():
    # Luxon-rung geometry (dist strongly negative, fat vol): PRE-EXISTING ladder matched
    # 'competitive' via dist<=2 accepting negatives. Verbatim-preserved by the refactor —
    # asserted here so any future cleanup MUST be an explicit owner ruling, not a surprise.
    v = V("luxon-rung", -5.5, False, 20000, 8800)
    assert v.startswith(COMPET), v


def test_override_wins_over_everything():
    slug = "bitcoin-above-40k-on-december-17-2026"
    v = V(slug, 0.0, False, 10, 10)             # would be touch-exempt without override
    assert v == OVERRIDE_HISTORY[slug]
    custom = {"my-slug": "OWNER-RULED-TEXT"}
    v = V("my-slug", 9.9, False, 1, 1, overrides=custom)   # override beats lottery too
    assert v == "OWNER-RULED-TEXT"
    v = V("other", 0.2, False, 10, 10, overrides=custom)
    assert v.startswith(TOUCH)


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted((k, v) for k, v in globals().items() if k.startswith("test_")):
        try:
            fn(); print(f"  PASS {name}")
        except AssertionError as e:
            fails += 1; print(f"  FAIL {name}: {e}")
    print("ALL GREEN" if not fails else f"{fails} FAILURE(S)")
    sys.exit(1 if fails else 0)
