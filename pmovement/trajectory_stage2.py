#!/usr/bin/env python3
"""Stage-2 trajectory analysis: blow-up risk for the 75-85c entry thesis,
trajectory shape clustering, and last-mile convergence economics.

Reads /tmp/opencode/traj_cache.pkl from trajectory_lab.py.
Writes out/trajectory_stage2.json"""
import datetime as dt
import json
import os
import pickle

import pmv_lib as L

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")
CACHE = os.path.expanduser("/tmp/opencode/traj_cache.pkl")


def price_at(ser, t):
    lo, hi, best = 0, len(ser) - 1, None
    while lo <= hi:
        m = (lo + hi) // 2
        if ser[m][0] <= t:
            best = ser[m][1]
            lo = m + 1
        else:
            hi = m - 1
    return best


def maker_fill_after(ser, t0, level):
    for (t, b, a) in ser:
        if t > t0 and a <= level + 1e-9:
            return t
    return None


def s1_blowup(mkts):
    """Markets observed in a band at T-7d: distribution of outcome + max adverse
    excursion along the way (how often does a .75-.85 market trade under .50
    before resolving? -> the stop-out risk the owner's thesis must survive)."""
    bands = {"<0.20": lambda p: p < 0.20, "0.20-0.50": lambda p: 0.20 <= p < 0.50,
             "0.50-0.75": lambda p: 0.50 <= p < 0.75, "0.75-0.90": lambda p: 0.75 <= p < 0.90,
             "0.90-0.97": lambda p: 0.90 <= p < 0.97}
    res = {}
    for name, pred in bands.items():
        n = win = blow = blow_time = usd = filled = capd = 0.0
        for m in mkts.values():
            t7 = m["et"] - 7 * 86400
            p7 = price_at(m["s"], t7)
            if p7 is None or not pred(p7):
                continue
            if m["s"][0][0] > t7 or m["s"][-1][0] < t7:
                continue
            n += 1
            win += m["truth"]
            # future path from t7: min YES bid (for YES holder, adverse = dip)
            fut = [b for (t, b, a) in m["s"] if t >= t7]
            if fut and min(fut) < 0.50 and m["truth"] == 1:
                blow += 1          # WINNER dipped under .50 after T-7d -> stop would kill it
            # maker entry at T-7d: bid = p7, fills on dip through; hold to resolution
            tf = maker_fill_after(m["s"], t7, p7)
            if tf is not None and 0.02 < p7 < 0.98:
                filled += 1
                if m["truth"] == 1:
                    usd += (1 - p7) * 100
                else:
                    usd -= p7 * 100
                capd += max(0.25, (m["et"] - t7) / 86400) * p7 * 100
        res[name] = {"n": n, "win_rate": round(win / n, 3) if n else None,
                     "winner_dips_under_50_pct": round(blow / max(1, win), 3) if win else None,
                     "maker_filled": int(filled),
                     "usd_per_100sh_avg": round(usd / filled, 2) if filled else None,
                     "port_vel_pct_day": round(usd / capd * 100, 2) if capd else None}
    return res


def s2_shapes(mkts):
    """Coarse shape taxonomy on the T-axis: classify each market's normalized path
    (sampled at fixed fractions of elapsed life) into a small motif vocabulary."""
    motifs = {
        "steady_grind_up": 0, "steady_grind_dn": 0, "one_way_up": 0, "one_way_dn": 0,
        "round_trip_up": 0, "round_trip_dn": 0, "late_breakout": 0, "late_collapse": 0,
        "flat_churn": 0, "other": 0}
    motif_truth = {k: [0, 0] for k in motifs}
    for m in mkts.values():
        ser = m["s"]
        t0, t1 = ser[0][0], ser[-1][0]
        if t1 - t0 < 3 * 86400:
            continue
        grid = []
        for f in (0.0, 0.125, 0.25, 0.375, 0.5, 0.625, 0.75, 0.875, 1.0):
            p = price_at(ser, int(t0 + f * (t1 - t0)))
            if p is None:
                break
            grid.append(p)
        if len(grid) < 9:
            continue
        first, last = grid[0], grid[-1]
        rng = max(grid) - min(grid)
        net = last - first
        early_half = max(grid[:5]) - min(grid[:5])
        late_move = last - grid[4]
        if rng < 0.10:
            k = "flat_churn"
        elif net >= 0.25 and min(grid[1:]) >= first - 0.05:
            k = "one_way_up"
        elif net <= -0.25 and max(grid[1:]) <= first + 0.05:
            k = "one_way_dn"
        elif late_move >= 0.25 and grid[4] - first <= 0.10:
            k = "late_breakout"
        elif late_move <= -0.25 and first - grid[4] <= 0.10:
            k = "late_collapse"
        elif net >= 0.15 and early_half >= 0.15 and (max(grid) - last) >= 0.15:
            k = "round_trip_dn"     # rose then gave it back yet still net up? label by path
        elif net >= 0.25:
            k = "steady_grind_up"
        elif net <= -0.25:
            k = "steady_grind_dn"
        else:
            k = "other"
        motifs[k] += 1
        motif_truth[k][0] += 1
        motif_truth[k][1] += m["truth"]
    total = sum(motifs.values())
    return {"total": total,
            "share": {k: round(v / total, 3) for k, v in motifs.items() if v},
            "truth_yes_rate_by_motif": {k: round(v[1] / v[0], 2) for k, v in motif_truth.items() if v[0]}}


def s3_lastmile(mkts):
    """Convergence economics: market at p in [.80,.95] with >=2d to election.
    Buy NO (fade the favorite) vs buy YES (ride it), maker fills only."""
    buyyes = [0, 0, 0.0, 0.0]   # n, wins, usd, cap_days
    buyno = [0, 0, 0.0, 0.0]
    for m in mkts.values():
        t2 = m["et"] - 2 * 86400
        p2 = price_at(m["s"], t2)
        if p2 is None or not (0.80 <= p2 <= 0.95):
            continue
        days = max(0.25, (m["et"] - t2) / 86400)
        tf = maker_fill_after(m["s"], t2, p2)          # YES bid at p2, fill on dip
        if tf is not None:
            buyyes[0] += 1
            if m["truth"] == 1:
                buyyes[1] += 1
                buyyes[2] += (1 - p2) * 100
            else:
                buyyes[2] -= p2 * 100
            buyyes[3] += days * p2 * 100
        # maker NO bid at (1-p2)-1c: fills when YES bid ticks up past p2+1c
        tf2 = None
        lvl = p2 + 0.01
        for (t, b, a) in m["s"]:
            if t > t2 and b >= lvl - 1e-9:
                tf2 = t
                break
        if tf2 is not None:
            c = 1 - p2 - 0.01
            buyno[0] += 1
            if m["truth"] == 0:
                buyno[1] += 1
                buyno[2] += (1 - c) * 100
            else:
                buyno[2] -= c * 100
            buyno[3] += days * c * 100
    def fin(x):
        return {"n": x[0], "hit": round(x[1] / x[0], 3) if x[0] else None,
                "usd_total": round(x[2], 1),
                "usd_per_trade": round(x[2] / x[0], 2) if x[0] else None,
                "port_vel_pct_day": round(x[2] / x[3] * 100, 2) if x[3] else None}
    return {"at_T2d_p_80_95": {"buy_YES_ride": fin(buyyes), "buy_NO_fade": fin(buyno)}}


def main():
    mkts = pickle.load(open(CACHE, "rb"))
    res = {"generated_ts": L.now_ts(), "markets": len(mkts),
           "S1_blowup_bands_T7d": s1_blowup(mkts),
           "S2_shapes": s2_shapes(mkts),
           "S3_lastmile": s3_lastmile(mkts)}
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "trajectory_stage2.json"), "w") as f:
        json.dump(res, f, indent=1)
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
