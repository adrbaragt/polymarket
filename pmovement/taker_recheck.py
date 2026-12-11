#!/usr/bin/env python3
"""Taker re-check of every strategy the maker grade killed (TRAJECTORIES study).

Hypothesis (user, 2026-12-11): maker deaths were caused by fill-selection, not by
absence of edge. Taker model: at the signal bar CROSS THE BOOK — YES at best_ask,
NO at (1 - best_bid). Every signal executes (no adverse selection), but every signal
pays the spread. Hold to resolution (par payoff, no exit spread). Clips 100 shares.

Fees: Polymarket currently charges no taker fee -> fee=0 is the base case; every
result is also reported at 50bp of entry notional as a regime-sensitivity.
Execution realism: hourly snapshots, so entry at the signal bar's ask is mildly
OPTIMISTIC for momentum strategies (real fills happen minutes later at worse prices
when the move is real). Signals requiring ask-bid > 5c are dropped as un-crossable
for 100-share size (executable pct reported).

Reads /tmp/opencode/traj_cache.pkl; writes out/taker_results.json.
"""
import json
import os

import pmv_lib as L
import trajectory_lab as T

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")
MAX_SP = 0.05
FEES = (0.0, 0.005)


def at(ser, t):
    lo, hi, best = 0, len(ser) - 1, None
    while lo <= hi:
        m = (lo + hi) // 2
        if ser[m][0] <= t:
            best = ser[m]
            lo = m + 1
        else:
            hi = m - 1
    return best


def grade(rows, et_of=lambda r: r["et"]):
    """rows: list of (t0, cost_per_share, win 0/1, et, spread, dying). Reports the
    full population and ex_dying (book died >2d before election day)."""
    n = len(rows)
    out = {"n": n}
    if not n:
        return out
    out["hit"] = round(sum(r[2] for r in rows) / n, 3)
    out["avg_entry"] = round(sum(r[1] for r in rows) / n, 3)
    out["avg_spread"] = round(sum(r[4] for r in rows) / n, 3)
    for fee in FEES:
        usd = sum(((r[2] - r[1] * (1 + fee))) * 100 for r in rows)
        capd = sum(max(0.25, (r[3] - r[0]) / 86400) * r[1] * 100 for r in rows)
        tag = "fee0" if fee == 0 else "fee50bp"
        out[f"usd_{tag}"] = round(usd, 1)
        out[f"usd_per_tr_{tag}"] = round(usd / n, 2)
        out[f"vel_pct_day_{tag}"] = round(usd / capd * 100, 2) if capd else None
    ex = [r for r in rows if not r[5]]
    if ex and len(ex) < n:
        usd = sum((r[2] - r[1]) * 100 for r in ex)
        capd = sum(max(0.25, (r[3] - r[0]) / 86400) * r[1] * 100 for r in ex)
        out["ex_dying"] = {"n": len(ex),
                           "usd_per_tr_fee0": round(usd / len(ex), 2),
                           "vel_pct_day_fee0": round(usd / capd * 100, 2) if capd else None}
    return out


def dying(m):
    return 1 if m["s"][-1][0] < m["et"] - 2 * 86400 else 0


def main():
    mkts = pickle_load()
    res = {"generated_ts": L.now_ts(), "markets": len(mkts), "max_spread": MAX_SP,
           "strategies": {}}

    # A) calibration buys at fixed T-points (S1/T1): buy YES at ask, hold to truth
    for tag, lead in (("calib_T7d", 7 * 86400), ("calib_T3d", 3 * 86400), ("calib_T24h", 86400)):
        agg = {}
        for m in mkts.values():
            t = m["et"] - lead
            bar = at(m["s"], t)
            if bar is None or t < m["s"][0][0] or t > m["s"][-1][0]:
                continue
            t0, b, a = bar
            if b <= 0.001 or b >= 0.999:
                continue
            band = T.bands(b)
            if band == "97+":
                continue
            if a - b > MAX_SP or a > 0.98:
                continue
            agg.setdefault(band, []).append((t0, a, m["truth"], m["et"], a - b, dying(m)))
        res["strategies"][tag] = {k: grade(v) for k, v in sorted(agg.items())}

    # B/C) jump trades (T2b): dedup 1 per market/24h, taker at signal bar
    run, spir = [], []
    for mid, m in mkts.items():
        last = 0
        for i, d in T.jump_events(m):
            t0 = m["s"][i][0]
            if t0 <= last + 86400 or t0 > m["et"]:
                continue
            last = t0
            t, b, a = m["s"][i]
            if a - b > MAX_SP:
                continue
            if d < 0:
                c = 1 - b                      # NO ask
                if c < 0.98:
                    spir.append((t, c, 1 - m["truth"], m["et"], a - b, dying(m)))
            else:
                if a < 0.98:
                    run.append((t, a, m["truth"], m["et"], a - b, dying(m)))
    res["strategies"]["runner_up_taker"] = grade(run)
    res["strategies"]["spiral_dn_taker"] = grade(spir)

    # D) level breaks (T34): taker at confirmation bar
    brk = {}
    for mid, m in mkts.items():
        for lv in (0.50, 0.75, 0.90, 0.25, 0.10):
            for direction in (1, -1):
                for i in T.breaks(m, lv, direction):
                    t, b, a = m["s"][i]
                    if t > m["et"] or a - b > MAX_SP:
                        continue
                    key = f"{'UP' if direction > 0 else 'DN'}>{lv:.2f}"
                    if direction > 0:
                        if a < 0.98:
                            brk.setdefault(key, []).append((t, a, m["truth"], m["et"], a - b, dying(m)))
                    else:
                        c = 1 - b
                        if c < 0.98:
                            brk.setdefault(key, []).append((t, c, 1 - m["truth"], m["et"], a - b, dying(m)))
    res["strategies"]["breaks_taker"] = {k: grade(v) for k, v in sorted(brk.items())}

    # E) field propagation (T5): fade siblings, taker
    prop = []
    by_ev = {}
    for mid, m in mkts.items():
        if m["slug"]:
            by_ev.setdefault(m["slug"], []).append(mid)
    for ev, mids in by_ev.items():
        if len(mids) < 3:
            continue
        for a_id in mids:
            A = mkts[a_id]
            for i, d in T.jump_events(A):
                t0 = A["s"][i][0]
                for b_id in mids:
                    if b_id == a_id:
                        continue
                    B = mkts[b_id]
                    bar = at(B["s"], t0)
                    if bar is None:
                        continue
                    t, b, a = bar
                    if b <= 0.02 or b >= 0.98 or a - b > MAX_SP:
                        continue
                    if d > 0:
                        prop.append((t, 1 - b, 1 - B["truth"], B["et"], a - b, dying(B)))   # NO taker
                    else:
                        prop.append((t, a, B["truth"], B["et"], a - b, dying(B)))           # YES taker
    res["strategies"]["propagation_taker"] = grade(prop)

    # F/G) last-mile at T-2d, p .80-.95 (S3): ride YES vs fade NO, taker
    ride, fade = [], []
    for m in mkts.values():
        t2 = m["et"] - 2 * 86400
        bar = at(m["s"], t2)
        if bar is None or t2 < m["s"][0][0] or t2 > m["s"][-1][0]:
            continue
        t, b, a = bar
        if not (0.80 <= b <= 0.95) or a - b > MAX_SP:
            continue
        ride.append((t, a, m["truth"], m["et"], a - b, dying(m)))
        fade.append((t, 1 - b, 1 - m["truth"], m["et"], a - b, dying(m)))
    res["strategies"]["lastmile_ride_taker"] = grade(ride)
    res["strategies"]["lastmile_fade_taker"] = grade(fade)

    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "taker_results.json"), "w") as f:
        json.dump(res, f, indent=1)
    print(json.dumps(res, indent=1))


def pickle_load():
    import pickle
    return pickle.load(open(T.CACHE, "rb"))


if __name__ == "__main__":
    main()
