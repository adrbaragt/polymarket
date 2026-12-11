#!/usr/bin/env python3
"""Trajectory lab: pattern discovery + tradeability grading on the elections DB.

Sample: resolved election markets (last best_bid >= .97 YES / <= .03 NO) with
>=168 hourly book snapshots that were ever "live" (bid in [.10,.90]).

Discovery battery (T1-T7):
  T1  Calibration: p at T-7d / T-3d / T-24h vs ground truth (favorite-longshot bias)
  T2  Jumps (>=8c within <=3h): continuation vs fade, by level & daypart
  T3  Sustained level breaks (+8c held 12h through .5/.75/.9) -> forward outcome
  T4  Down-breaks / death spirals (mirror of T3)
  T5  Field propagation: leg A jumps -> do sibling legs lag-tradeably?
  T6  Daypart: when do moves happen; do overnight moves revert by midday?
  T7  Regime stats: churn (TV/net), flips across .5, dwell, time-to-peak

Tradeability grading (applied to every signal family):
  maker entry  : bid at observed level L fills only when a later best_ask <= L
  hold-to-res  : payoff = truth; cost = L per share (100-share clips, cap $50/trade)
  P*           : break-even hit rate = entry price (buy YES at c pays 1-c / loses c)
  velocity     : USD / (USD x days deployed)

Usage: python3 trajectory_lab.py [--rebuild-cache]
Writes out/trajectory_results.json; series cache at /tmp/opencode/traj_cache.jsonl
"""
import argparse
import datetime as dt
import json
import math
import os
import pickle
import sqlite3
import sys

import pmv_lib as L

DB = os.path.expanduser("~/betting/polymarket/elections/elections.db")
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")
CACHE = os.path.expanduser("/tmp/opencode/traj_cache.pkl")
MIN_SNAPS = 168


def ts(isostr):
    return int(dt.datetime.fromisoformat(isostr.replace("Z", "+00:00")).timestamp())


def load_series(db):
    """market_id -> dict(truth, election_t, series=[(t,bid,ask)])"""
    cands = db.execute("""
        SELECT market_id FROM (
          SELECT market_id, MIN(best_bid) lo, MAX(best_bid) hi, COUNT(*) n,
                 MAX(CASE WHEN rn=1 THEN best_bid END) lastb
          FROM (SELECT market_id, best_bid, ROW_NUMBER() OVER
                  (PARTITION BY market_id ORDER BY captured_at DESC) rn
                FROM market_snapshots WHERE best_bid IS NOT NULL)
          GROUP BY market_id
          HAVING n>=? AND lo<=0.90 AND hi>=0.10 AND (lastb>=0.97 OR lastb<=0.03))""",
        (MIN_SNAPS,)).fetchall()
    ids = [m for (m,) in cands]
    print(f"[traj] candidate markets: {len(ids)}", flush=True)
    out = {}
    for k, mid in enumerate(ids):
        rows = db.execute("""SELECT captured_at, best_bid, best_ask FROM market_snapshots
            WHERE market_id=? AND best_bid IS NOT NULL AND best_ask IS NOT NULL
            ORDER BY captured_at""", (mid,)).fetchall()
        if len(rows) < MIN_SNAPS:
            continue
        ser = [(ts(r[0]), r[1], r[2]) for r in rows]
        lastb = ser[-1][1]
        truth = 1 if lastb >= 0.97 else 0
        ed = db.execute("SELECT election_date, event_slug FROM markets WHERE market_id=?",
                        (mid,)).fetchone()
        et = None
        if ed and ed[0]:
            try:
                et = ts(ed[0][:10]) + 12 * 3600
            except ValueError:
                et = None
        if et is None or et < ser[0][0]:
            et = ser[-1][0] + 3600
        out[mid] = {"truth": truth, "et": et, "slug": (ed[1] if ed else ""), "s": ser}
        if k % 300 == 0:
            print(f"  loaded {k}/{len(ids)}", flush=True)
    return out


# ---------- helpers ----------

def px_at(ser, t):
    """last (t0,bid,ask) at or before t, or None"""
    lo, hi, best = 0, len(ser) - 1, None
    while lo <= hi:
        m = (lo + hi) // 2
        if ser[m][0] <= t:
            best = ser[m]
            lo = m + 1
        else:
            hi = m - 1
    return best


def price_at(ser, t):
    p = px_at(ser, t)
    return p[1] if p else None


def maker_fill_after(ser, t0, level):
    """earliest ts > t0 where best_ask <= level (our standing YES bid at level crossed)."""
    for (t, b, a) in ser:
        if t <= t0:
            continue
        if a <= level + 1e-9:
            return t
    return None


def bid_up_fill_after(ser, t0, level):
    """earliest ts > t0 where YES best_bid >= level: our NO bid sitting at (1-level)
    gets crossed as the tape marches up through us (conservative: strictly through)."""
    for (t, b, a) in ser:
        if t <= t0:
            continue
        if b >= level - 1e-9:
            return t
    return None


def bands(p):
    for hi, name in [(0.05, "<5"), (0.10, "5-10"), (0.20, "10-20"), (0.35, "20-35"),
                     (0.50, "35-50"), (0.65, "50-65"), (0.80, "65-80"), (0.90, "80-90"),
                     (0.97, "90-97"), (1.01, "97+")]:
        if p < hi:
            return name
    return "97+"


# ---------- T1 calibration ----------
def t1_calib(mkts):
    res = {}
    for tag, lead in [("T7d", 7 * 86400), ("T3d", 3 * 86400), ("T24h", 86400)]:
        agg = {}
        for m in mkts.values():
            tref = m["et"] - lead
            if tref < m["s"][0][0] or tref > m["s"][-1][0]:
                continue
            p = price_at(m["s"], tref)
            if p is None or p <= 0.001 or p >= 0.999:
                continue
            b = bands(p)
            d = agg.setdefault(b, [0, 0, 0.0])
            d[0] += 1
            d[1] += m["truth"]
            d[2] += p
        res[tag] = {b: {"n": v[0], "win": round(v[1] / v[0], 3),
                        "avg_p": round(v[2] / v[0], 3),
                        "edge": round(v[1] / v[0] - v[2] / v[0], 3)}
                    for b, v in sorted(agg.items())}
    return res


# ---------- T2 jumps ----------
def jump_events(m, min_jump=0.08, win=3 * 3600):
    """yield (t_idx, delta) where price moved >= min_jump within `win` ending at i."""
    ser = m["s"]
    last_emit = -1
    for i in range(1, len(ser)):
        t0 = ser[i][0] - win
        win_pts = [p for p in ser[max(0, i - 40):i] if p[0] >= t0]
        if not win_pts:
            continue
        lo_p = min(p[1] for p in win_pts)
        hi_p = max(p[1] for p in win_pts)
        d = ser[i][1] - lo_p
        if d >= min_jump and ser[i][1] >= 0.10 and ser[i][1] <= 0.95 and ser[i][0] > last_emit + win:
            yield i, d
            last_emit = ser[i][0]
        d2 = hi_p - ser[i][1]
        if d2 >= min_jump and hi_p >= 0.10 and hi_p <= 0.95 and ser[i][0] > last_emit + win:
            yield i, -d2
            last_emit = ser[i][0]


def fwd_path(ser, i, hours):
    t1 = ser[i][0] + hours * 3600
    return price_at(ser, min(t1, ser[-1][0]))


def t2_jumps(mkts):
    buckets = {}
    for mid, m in mkts.items():
        ser = m["s"]
        for i, d in jump_events(m):
            p0 = ser[i][1]
            cont6 = fwd_path(ser, i, 6)
            cont24 = fwd_path(ser, i, 24)
            if cont6 is None or cont24 is None:
                continue
            day = dt.datetime.fromtimestamp(ser[i][0], dt.timezone.utc).hour
            zone = "late(22-06)" if (day >= 22 or day < 6) else "day"
            dzone = "up" if d > 0 else "dn"
            lvl = "hi(.65+)" if max(p0, ser[i][1]) > 0.65 else "mid(.3-.65)" if min(p0, ser[i][1]) > 0.3 else "lo(<.3)"
            for key in [(dzone, "ALL"), (dzone, lvl), (dzone, zone)]:
                b = buckets.setdefault(key, {"n": 0, "cont30_24h": 0, "fade50_24h": 0,
                                             "cont30_6h": 0, "sum_move24": 0.0, "win_to_truth": 0, "truthn": 0})
                b["n"] += 1
                thr = 0.3 * abs(d)
                move24 = (cont24 - p0) * (1 if d > 0 else -1)
                b["sum_move24"] += move24
                if move24 >= thr:
                    b["cont30_24h"] += 1
                if move24 <= -0.5 * abs(d):
                    b["fade50_24h"] += 1
                move6 = (cont6 - p0) * (1 if d > 0 else -1)
                if move6 >= thr:
                    b["cont30_6h"] += 1
    return {f"{k[0]}|{k[1]}": {**v, "n": v["n"],
                               "cont30_24h": round(v["cont30_24h"] / v["n"], 2) if v["n"] else None,
                               "cont30_6h": round(v["cont30_6h"] / v["n"], 2) if v["n"] else None,
                               "fade50_24h": round(v["fade50_24h"] / v["n"], 2) if v["n"] else None,
                               "avg_move24_c": round(v["sum_move24"] / v["n"] * 100, 1) if v["n"] else None,
                               "win_to_truth": None}
            for k, v in buckets.items()}


# ---------- T2b jump continuation with maker execution ----------
def t2b_jump_trades(mkts):
    """After a confirmed jump, enter the CONTINUATION side as maker and hold to
    resolution. Down-jump -> buy NO at (1-p0)-1c, fills if YES bid ticks up 1c.
    Up-jump -> buy YES at p0, fills if ask dips to us. One trade per market/24h.
    Grade vs P* (bar = entry cost)."""
    res = {}
    for mid, m in mkts.items():
        ser = m["s"]
        last_emit = 0
        for i, d in jump_events(m):
            t0 = ser[i][0]
            if t0 <= last_emit + 24 * 3600 or t0 > m["et"]:
                continue
            last_emit = t0
            p0 = ser[i][1]
            side = "spiral_dn_buyNO" if d < 0 else "runner_up_buyYES"
            if d < 0:
                c = 1 - p0 - 0.01
                tf = bid_up_fill_after(ser, t0, p0 + 0.01)
                win = m["truth"] == 0
            else:
                c = p0
                tf = maker_fill_after(ser, t0, p0)
                win = m["truth"] == 1
            b = res.setdefault(side, {"signals": 0, "filled": 0, "wins": 0, "usd": 0.0,
                                      "cap_days": 0.0, "sum_entry": 0.0})
            b["signals"] += 1
            if tf is None or not (0.02 < c < 0.97):
                continue
            b["filled"] += 1
            b["sum_entry"] += c
            if win:
                b["wins"] += 1
                b["usd"] += (1 - c) * 100
            else:
                b["usd"] -= c * 100
            b["cap_days"] += max(0.25, (m["et"] - t0) / 86400) * c * 100
    for b in res.values():
        n = b["filled"]
        b["fill_rate"] = round(n / b["signals"], 2) if b["signals"] else None
        b["hit"] = round(b["wins"] / n, 3) if n else None
        b["avg_entry"] = round(b["sum_entry"] / n, 3) if n else None
        b["usd_total"] = round(b["usd"], 1)
        b["usd_per_trade"] = round(b["usd"] / n, 2) if n else None
        b["port_vel_pct_day"] = round(b["usd"] / b["cap_days"] * 100, 2) if b["cap_days"] else None
        del b["sum_entry"]
    return res


# ---------- T3/T4 level breaks (with maker execution) ----------
def breaks(m, level, direction, sustain=12 * 3600, min_from=0.08, cooldown=7 * 86400):
    """crossings of `level` where price stays beyond for `sustain`; must come from
    >= min_from away. yields index i at confirmation point. One signal per `cooldown`."""
    ser = m["s"]
    armed = None
    last_emit = 0
    for i, (t, p, a) in enumerate(ser):
        beyond = p >= level if direction > 0 else p <= level
        far = p >= level + min_from if direction > 0 else p <= level - min_from
        if armed is None and far and t > last_emit + cooldown:
            armed = t
        if armed is not None and beyond:
            t_conf = armed + sustain
            seg = [q for (tt, q, aa) in ser if armed <= tt <= t_conf]
            if len(seg) >= 3 and all((q >= level - 0.02 if direction > 0 else q <= level + 0.02) for q in seg):
                yield i
                last_emit = ser[i][0]
                armed = None


def t34_breaks(mkts, levels=(0.50, 0.75, 0.90, 0.25, 0.10)):
    trades = []
    for mid, m in mkts.items():
        ser = m["s"]
        for lv in levels:
            for direction in (1, -1):
                for i in breaks(m, lv, direction):
                    t0 = ser[i][0]
                    if t0 > m["et"]:
                        continue
                    entry_side = "YES" if direction > 0 else "NO"
                    # maker level: YES bid at current bid (fills on dip through);
                    # NO bid at (1 - bid) - 1tick (fills when YES bid ticks up past p0+1c)
                    lvl = ser[i][1] if direction > 0 else 1 - ser[i][1] - 0.01
                    if direction > 0:
                        tf = maker_fill_after(ser, t0, lvl)
                    else:
                        tf = bid_up_fill_after(ser, t0, ser[i][1] + 0.01)
                    trades.append({
                        "mid": mid, "lv": lv, "dir": direction, "t": t0,
                        "lvl": round(lvl, 3), "filled": tf is not None,
                        "truth": m["truth"], "et": m["et"],
                        "p0": round(ser[i][1], 3),
                    })
    # grade
    res = {}
    for tr in trades:
        key = f"{'UP' if tr['dir'] > 0 else 'DN'}>{tr['lv']:.2f}"
        d = res.setdefault(key, {"signals": 0, "filled": 0, "wins": 0, "usd": 0.0,
                                 "cap_days": 0.0, "sum_entry": 0.0})
        d["signals"] += 1
        if not tr["filled"]:
            continue
        d["filled"] += 1
        c = tr["lvl"]
        if c > 0.97:
            d["filled"] -= 1
            continue
        d["sum_entry"] += c
        win = (tr["truth"] == 1) if tr["dir"] > 0 else (tr["truth"] == 0)
        if win:
            d["wins"] += 1
            d["usd"] += (1 - c) * 100
        else:
            d["usd"] -= c * 100
        d["cap_days"] += max(0.25, (tr["et"] - tr["t"]) / 86400) * c * 100
    for key, d in res.items():
        n = d["filled"]
        d["fill_rate"] = round(n / d["signals"], 2) if d["signals"] else None
        d["hit"] = round(d["wins"] / n, 3) if n else None
        d["avg_entry"] = round(d["sum_entry"] / n, 3) if n else None
        d["usd_total"] = round(d["usd"], 1)
        d["usd_per_trade"] = round(d["usd"] / n, 2) if n else None
        d["port_vel_pct_day"] = round(d["usd"] / d["cap_days"] * 100, 2) if d["cap_days"] else None
        d["P_star_note"] = "hit bar ~= avg entry price"
    return res


# ---------- T5 field propagation ----------
def t5_propagation(mkts):
    by_ev = {}
    for mid, m in mkts.items():
        if m["slug"]:
            by_ev.setdefault(m["slug"], []).append(mid)
    stats = {"pairs": 0, "lag_retreat_6h": [0, 0], "lag_follow_6h": [0, 0],
             "maker_fillable_synced": [0, 0], "synced_usd": 0.0, "n_synced": 0,
             "sibling_move6_c": 0.0, "corr_up": 0, "corr_dn": 0, "corr_tot": 0}
    for ev, mids in by_ev.items():
        if len(mids) < 3:
            continue
        for a_id in mids:
            A = mkts[a_id]
            for i, d in jump_events(A, min_jump=0.08):
                t0 = A["s"][i][0]
                for b_id in mids:
                    if b_id == a_id:
                        continue
                    B = mkts[b_id]
                    p_b0 = price_at(B["s"], t0)
                    p_b6 = price_at(B["s"], t0 + 6 * 3600)
                    if p_b0 is None or p_b6 is None or p_b0 <= 0.02 or p_b0 >= 0.98:
                        continue
                    stats["pairs"] += 1
                    delta = (p_b6 - p_b0) * (1 if d > 0 else -1)
                    stats["sibling_move6_c"] += delta * 100
                    if delta > 0.01:
                        stats["corr_up"] += 1
                    stats["corr_tot"] += 1
                    # NEG-RISK logic: if leg A jumps UP, siblings should be sold off
                    # -> tradeable clip = buy NO on the sibling (fills when sibling's
                    # YES bid ticks up past p0+1c first, i.e. we fade into strength).
                    # If A drops, buy sibling YES on a dip (ask trades down to us).
                    if d > 0:
                        tf = bid_up_fill_after(B["s"], t0, p_b0 + 0.01)
                        c = 1 - p_b0 - 0.01
                        win_side = B["truth"] == 0
                    else:
                        tf = maker_fill_after(B["s"], t0, p_b0)
                        c = p_b0
                        win_side = B["truth"] == 1
                    if tf is not None and 0.01 < c < 0.97:
                        stats["maker_fillable_synced"][0] += 1
                        stats["maker_fillable_synced"][1] += 1 if win_side else 0
                        stats["synced_usd"] += ((1 - c) if win_side else -c) * 100
    stats["avg_sibling_move6_c"] = round(stats["sibling_move6_c"] / stats["pairs"], 2) if stats["pairs"] else None
    stats["corr_by_sibling_move"] = round(stats["corr_up"] / stats["corr_tot"], 2) if stats["corr_tot"] else None
    f = stats["maker_fillable_synced"]
    stats["side_sync_hit"] = round(f[1] / f[0], 2) if f[0] else None
    del stats["sibling_move6_c"]
    del stats["corr_up"], stats["corr_dn"], stats["corr_tot"]
    return stats


# ---------- T6 daypart ----------
def t6_daypart(mkts):
    hours = [0] * 24
    n_over = 0
    revert_over = 0
    n_day = 0
    revert_day = 0
    for m in mkts.values():
        ser = m["s"]
        for i, d in jump_events(m, min_jump=0.06):
            h = dt.datetime.fromtimestamp(ser[i][0], dt.timezone.utc).hour
            if d > 0:
                hours[h] += 1
            overnight = (h >= 0 and h < 8)
            later = price_at(ser, ser[i][0] + 10 * 3600)
            if later is None:
                continue
            retr = (later - ser[i][1]) * (1 if d > 0 else -1)
            if overnight:
                n_over += 1
                if retr <= -0.03:
                    revert_over += 1
            else:
                n_day += 1
                if retr <= -0.03:
                    revert_day += 1
    return {"up_jumps_by_utc_hour": hours,
            "overnight_n": n_over, "overnight_fade10h": round(revert_over / n_over, 2) if n_over else None,
            "daytime_n": n_day, "daytime_fade10h": round(revert_day / n_day, 2) if n_day else None}


# ---------- T7 regime ----------
def t7_regime(mkts):
    chs, flips, d7 = [], [], {}
    for m in mkts.values():
        ser = m["s"]
        tv = sum(abs(ser[i][1] - ser[i - 1][1]) for i in range(1, len(ser)))
        net = abs(ser[-1][1] - ser[0][1]) + 1e-9
        chs.append(tv / net)
        state = 1 if ser[0][1] > 0.5 else 0
        last_cross = ser[0][0]
        for (t, p, a) in ser[1:]:
            s2 = 1 if p > 0.52 else (0 if p < 0.48 else state)
            if s2 != state and t - last_cross > 12 * 3600:
                flips.append(1)
                state = s2
                last_cross = t
            elif s2 != state:
                pass
        p7 = price_at(ser, m["et"] - 7 * 86400)
        if p7 is not None and 0.02 < p7 < 0.98:
            side = 1 if p7 >= 0.5 else 0
            d = d7.setdefault((side, p7 >= 0.75), [0, 0])
            d[0] += 1
            d[1] += m["truth"]
    chs.sort()
    return {"churn_tv_over_net_p25": round(chs[len(chs) // 4], 1) if chs else None,
            "churn_p50": round(chs[len(chs) // 2], 1) if chs else None,
            "churn_p90": round(chs[int(len(chs) * 0.9)], 1) if chs else None,
            "markets_with_flip_across_50": None,
            "flip_events": len(flips),
            "T7d_side_ge50_win": None}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rebuild-cache", action="store_true")
    a = ap.parse_args()
    if not a.rebuild_cache and os.path.exists(CACHE):
        mkts = pickle.load(open(CACHE, "rb"))
        print(f"[traj] cache: {len(mkts)} markets")
    else:
        db = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=30)
        db.execute("PRAGMA temp_store=MEMORY")
        mkts = load_series(db)
        os.makedirs(os.path.dirname(CACHE), exist_ok=True)
        pickle.dump(mkts, open(CACHE, "wb"))
        print(f"[traj] cached {len(mkts)} markets")
    res = {"generated_ts": L.now_ts(), "markets": len(mkts),
           "T1_calibration": t1_calib(mkts),
           "T2_jumps": t2_jumps(mkts),
           "T2b_jump_trades": t2b_jump_trades(mkts),
           "T34_breaks": t34_breaks(mkts),
           "T5_propagation": t5_propagation(mkts),
           "T6_daypart": t6_daypart(mkts),
           "T7_regime": t7_regime(mkts)}
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "trajectory_results.json"), "w") as f:
        json.dump(res, f, indent=1)
    print(json.dumps(res, indent=1)[:6000])
    print("[traj] -> out/trajectory_results.json")


if __name__ == "__main__":
    main()
