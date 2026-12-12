#!/usr/bin/env python3
"""FLB pin-EV estimate: entry price vs outcome, hold-to-resolution, by price band.

Question (for the rewards pilot): how much pin EV does the favorite side hand a
hold-to-resolution pilot for free, and how toxic is the 10c longshot side — measured
on the elections collector DB (the only local dataset with ground-truth resolutions
+ full hourly books).

Method (maker-conservative, per TRAJECTORIES_2026-12.md doctrine):
  * resolution ground truth: Gamma outcome_prices at the final snapshot —
    op[0] >= 0.97 -> tracked token (first outcome) WINS ($1); op[0] <= 0.03 -> LOSES ($0).
    (Final best_bid is NOT usable as ground truth: ~2/3 of final prints are dead books
    0.0/1.0, verified 2026-12-12.)
  * resolution time: first print after the last off-side print — WIN: bid >= 0.97;
    LOSE: bid <= 0.03 AND ask <= 0.05 (a genuine collapse, not a dark book whose
    0.0/1.0 dead print would fake a crossing).
  * reference ("entry") snapshot: last two-sided, order-accepting snapshot in the 36h
    window ending at (resolution_time - H), H in {1,2,3,7} days (pilot holds 24h-14d).
  * favorite = side with midpoint >= 0.5 at entry; entry prices are the favorite's own
    bid (maker) and ask (taker); the longshot view mirrors the favorite's book.
  * pin EV per 100 shares at entry e = 100 * (win_rate - mean(e))  [hold to $1/$0].

Read-only (mode=ro; temp tables live in the in-memory temp DB only). Single-leg per
market, so the simultaneity trap does not apply. Stdlib only.
"""
import json
import sqlite3
from collections import defaultdict

DB = "file:/home/hermes/betting/polymarket/elections/elections.db?mode=ro"
HOURS = (1, 2, 3, 7)
BANDS = [(0.10, 0.20), (0.20, 0.30), (0.30, 0.40), (0.40, 0.50),
         (0.50, 0.60), (0.60, 0.70), (0.70, 0.80), (0.80, 0.90), (0.90, 0.97)]
LOS_BANDS = [(0.10, 0.20), (0.20, 0.30), (0.30, 0.40), (0.40, 0.50)]

db = sqlite3.connect(DB, uri=True)
db.execute("PRAGMA temp_store=MEMORY")

# ---------- pass 1: final state + resolution verdict per market ----------
print("pass 1: final snapshots...", flush=True)
rows = db.execute("""
    WITH g AS (SELECT market_id, MAX(captured_at) mx, COUNT(*) n
               FROM market_snapshots GROUP BY market_id),
         l AS (SELECT s.market_id, s.best_bid, s.best_ask, s.outcome_prices, g.n
               FROM market_snapshots s
               JOIN g ON s.market_id=g.market_id AND s.captured_at=g.mx)
    SELECT market_id, best_bid, best_ask, outcome_prices, n FROM l
""").fetchall()

res = {}          # market_id -> 'WIN' | 'LOSE'
n_dark = n_converged = 0
for mid, bb, ba, op, n in rows:
    if (n or 0) < 24:
        continue
    try:
        ops = json.loads(op or "[]")
        op0 = float(ops[0]) if ops else None
    except Exception:
        op0 = None
    if op0 is None:
        continue
    if op0 >= 0.97:
        res[mid] = "WIN"
    elif op0 <= 0.03:
        res[mid] = "LOSE"
    else:
        continue
    dead = bb is not None and ba is not None and bb <= 0.001 and ba >= 0.999
    n_dark += dead
    n_converged += (not dead)
print(f"markets with >=24 snaps: {len(rows)}; resolved (decisive op0): {len(res)}; "
      f"final print: dead-book {n_dark} / genuine convergence {n_converged}", flush=True)

win_ids = [m for m, r in res.items() if r == "WIN"]
lose_ids = [m for m, r in res.items() if r == "LOSE"]

# ---------- pass 2: sustained resolution crossing time ----------
def crossing_series(ids, rule_ge):
    onside = (lambda b, a: b is not None and b >= 0.97) if rule_ge \
        else (lambda b, a: b is not None and a is not None
              and b <= 0.03 and a <= 0.05)
    out = {}
    for i in range(0, len(ids), 200):
        batch = ids[i:i + 200]
        ph = ",".join("?" * len(batch))
        srows = db.execute(
            f"SELECT market_id, captured_at, best_bid, best_ask FROM market_snapshots "
            f"WHERE market_id IN ({ph}) ORDER BY market_id, captured_at ASC", batch
        ).fetchall()
        series = defaultdict(list)
        for m, cap, b, a in srows:
            series[m].append((cap, b, a))
        for m in batch:
            s = series.get(m)
            if not s:
                continue
            k = -1
            for idx, (_, b, a) in enumerate(s):
                if not onside(b, a):
                    k = idx
            if k + 1 < len(s):
                out[m] = s[k + 1][0]
    return out

print("pass 2: crossing times...", flush=True)
cross = {}
cross.update(crossing_series(win_ids, True))
cross.update(crossing_series(lose_ids, False))
print(f"sustained crossings: {len(cross)} "
      f"(WIN {sum(1 for m in cross if res[m] == 'WIN')}, "
      f"LOSE {sum(1 for m in cross if res[m] == 'LOSE')})", flush=True)

# ---------- temp table for the resolved set (in-memory only) ----------
db.execute("CREATE TEMP TABLE rc(market_id TEXT PRIMARY KEY, cross_at TEXT, res2 TEXT)")
db.executemany("INSERT INTO rc VALUES (?,?,?)",
               [(m, cross[m], res[m]) for m in cross])
db.execute("CREATE INDEX IF NOT EXISTS rc_i ON rc(market_id)")

# ---------- pass 3: entry snapshot at resolution_time - H ----------
# NOTE: captured_at is ISO with 'T' and '+00:00'; datetime() normalizes to space-form.
# Raw lexicographic compare of the two formats is WRONG ('T' > ' ' shifts every
# boundary a whole day) — normalize BOTH sides through strftime before comparing.
def entry_rows(H):
    q = f"""
        SELECT s.market_id, s.res2, s.best_bid, s.best_ask, s.midpoint, s.spread,
               s.captured_at
        FROM (
            SELECT rc.market_id AS market_id, rc.res2 AS res2,
                   s2.best_bid, s2.best_ask, s2.midpoint, s2.spread, s2.captured_at,
                   ROW_NUMBER() OVER (PARTITION BY s2.market_id
                                      ORDER BY s2.captured_at DESC) AS rn
            FROM market_snapshots s2
            JOIN rc ON rc.market_id = s2.market_id
            WHERE strftime('%Y-%m-%d %H:%M:%S', s2.captured_at)
                  <= strftime('%Y-%m-%d %H:%M:%S', datetime(rc.cross_at, ?))
              AND strftime('%Y-%m-%d %H:%M:%S', s2.captured_at)
                  >= strftime('%Y-%m-%d %H:%M:%S', datetime(rc.cross_at, ?, '-36 hours'))
              AND s2.two_sided_quote = 1 AND s2.accepting_orders = 1
        ) s
        WHERE rn = 1
    """
    return db.execute(q, [f"-{H} days", f"-{H} days"]).fetchall()

def dip_mins(h3_rows):
    """min bid in the 24h AFTER the T-3d entry (maker's-curse cut)."""
    sel = [(m, cap) for (m, r, bb, ba, mp, sp, cap) in h3_rows if bb is not None]
    out = {}
    db.execute("DROP TABLE IF EXISTS e")
    db.execute("CREATE TEMP TABLE e(market_id TEXT PRIMARY KEY, entry_at TEXT)")
    db.executemany("INSERT INTO e VALUES (?,?)", sel)
    for r in db.execute("""
            SELECT e.market_id, MIN(s.best_bid)
            FROM market_snapshots s
            JOIN e ON e.market_id = s.market_id
            WHERE strftime('%Y-%m-%d %H:%M:%S', s.captured_at)
                  > strftime('%Y-%m-%d %H:%M:%S', e.entry_at)
              AND strftime('%Y-%m-%d %H:%M:%S', s.captured_at)
                  <= strftime('%Y-%m-%d %H:%M:%S', datetime(e.entry_at, '+1 day'))
            GROUP BY e.market_id
    """):
        out[r[0]] = r[1]
    return out

# ---------- pass 4: band tables ----------
def band_of(x, bands):
    for lo, hi in bands:
        if lo <= x < hi:
            return lo
    return None

def summarize(rows, H):
    fav, los = {}, {}
    n_skip = 0
    for market_id, res2, bb, ba, mp, sp, cap_at in rows:
        if bb is None or ba is None or mp is None:
            n_skip += 1
            continue
        if not (0.002 <= (ba - bb) <= 0.06):
            n_skip += 1
            continue
        fav_tracked = mp >= 0.5
        fav_bid = bb if fav_tracked else 1.0 - ba
        fav_ask = ba if fav_tracked else 1.0 - bb
        hit = (res2 == "WIN") == fav_tracked
        b = band_of(fav_bid, BANDS)
        if b is None:
            n_skip += 1
            continue
        d = fav.setdefault(b, [0, 0, 0.0, 0.0])
        d[0] += 1
        d[1] += hit
        d[2] += fav_bid
        d[3] += fav_ask
        lq = 1.0 - fav_ask
        lb = band_of(lq, LOS_BANDS)
        if lb is not None:
            d2 = los.setdefault(lb, [0, 0, 0.0])
            d2[0] += 1
            d2[1] += (not hit)
            d2[2] += lq
    print(f"\n=== H = {H}d to resolution  [skipped {n_skip} one-sided/NULL/spread>6c/no-band]")
    print("--- FAVORITE view (band = favorite's bid; pin EV/100sh at maker-bid / taker-ask entry)")
    print(f"{'band':>10} {'n':>6} {'win%':>7} {'bid':>6} {'EV_bid/100':>11} {'ask':>6} {'EV_ask/100':>11}")
    for lo, hi in BANDS:
        if lo not in fav:
            continue
        n, hits, sbb, sba = fav[lo]
        f, p_b, p_a = hits / n, sbb / n, sba / n
        print(f"{lo:.2f}-{hi:.2f} {n:6d} {100*f:6.1f}% {p_b:6.3f} {100*(f-p_b):+11.1f} "
              f"{p_a:6.3f} {100*(f-p_a):+11.1f}")
    print("--- LONGSHOT view (band = longshot's bid; pin EV/100sh at maker-bid entry)")
    print(f"{'band':>10} {'n':>6} {'win%':>7} {'bid':>6} {'EV_bid/100':>11}")
    for lo, hi in LOS_BANDS:
        if lo not in los:
            continue
        n, hits, sq = los[lo]
        f, p = hits / n, sq / n
        print(f"{lo:.2f}-{hi:.2f} {n:6d} {100*f:6.1f}% {p:6.3f} {100*(f-p):+11.1f}")

h3 = None
for H in HOURS:
    print(f"\n################ entry snapshots at T-{H}d ...", flush=True)
    rows = entry_rows(H)
    print(f"entry rows: {len(rows)}", flush=True)
    summarize(rows, H)
    if H == 3:
        h3 = rows
        print("################ maker's-curse cut: favorite bid 0.70-0.95 at T-3d, dip-vs-up in next 24h")
        mins = dip_mins(h3)
        dip, up = [0, 0, 0.0], [0, 0, 0.0]
        for market_id, res2, bb, ba, mp, sp, cap_at in h3:
            if bb is None or ba is None or mp is None or not (0.002 <= (ba - bb) <= 0.06):
                continue
            fav_tracked = mp >= 0.5
            fav_bid = bb if fav_tracked else 1.0 - ba
            if not (0.70 <= fav_bid < 0.95):
                continue
            mn = mins.get(market_id)
            if mn is None:
                continue
            hit = (res2 == "WIN") == fav_tracked
            tgt = dip if mn <= fav_bid else up
            tgt[0] += 1
            tgt[1] += hit
            tgt[2] += fav_bid
        for name, d in (("DIP to/below bid level (our bid FILLS = adverse fill)", dip),
                        ("NO dip to bid level (quote never fills)                ", up)):
            if d[0]:
                f, p = d[1] / d[0], d[2] / d[0]
                print(f"{name}: n={d[0]:5d}  win={100*f:5.1f}%  entry~{p:.3f}  "
                      f"pin EV/100 = {100*(f-p):+.1f}")
print("\ndone")
