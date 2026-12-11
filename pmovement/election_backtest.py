#!/usr/bin/env python3
"""Election-dataset backtest (source: betting/polymarket/elections/elections.db,
opened READ-ONLY; ~10.6M hourly book snapshots, Nov 7 -> now, with real bid/ask
and in-window resolutions).

What this upgrades over the 5-min-bar replay:
  - EXACT maker fills: a buy limit E fills only when best_ask <= E (the tape
    genuinely crossed); a target sell T fills only when best_bid >= T.
  - REAL spreads at every as-of point -> the §5 spread/edge gates apply in retro.
  - GROUND TRUTH: each leg's terminal mid labels RESOLVED_YES / RESOLVED_NO.

Cohorts:
  E7a  leader accumulation on real neg-risk election fields resolving in-window
  E1   settlement grind (6-96h pre-resolution, favourite band) with ground truth
  E7b  certainty hold (5-45d horizon)
  E6a  Dutch-book overround frequency on election fields (book-level, not brackets)

Usage: python3 election_backtest.py [--fields 60] [--legs 400]
Writes: out/election_results.json + ledger rows (source="election")."""
import argparse
import bisect
import datetime as dt
import json
import os
import sys

import engines
import pmv_lib as L
from simulator import stats

engines.HIST_FACTOR = 0.5  # hourly-book cadence: 5 days = ~120 points is a fair
                           # window; the 5-min bar replay uses the module default 1.0

HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.expanduser("~/betting/polymarket/elections/elections.db")
OUT = os.path.join(HERE, "out")


def ts(iso):
    return int(dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp())


def load_market(db, mid):
    """[(t, bid, ask, mid)] ascending; two-sided rows only."""
    out = []
    for r in db.execute(
            "SELECT captured_at, best_bid, best_ask, midpoint FROM market_snapshots "
            "WHERE market_id=? AND best_bid IS NOT NULL AND best_ask IS NOT NULL "
            "ORDER BY captured_at", (mid,)):
        out.append((ts(r[0]), r[1], r[2], r[3]))
    return out


def view(mrow, series):
    return {"slug": mrow[1], "question": mrow[2], "event": mrow[0], "tokens": {"yes": mrow[0]},
            "tick": mrow[5] or 0.01, "end_ts": ts(mrow[4]), "end_raw": mrow[4][:16],
            "vol24": 10000, "tags": ["election"], "strike": None, "neg_risk": bool(mrow[3]),
            "_series": series}


def ground_truth(series):
    if not series:
        return None, None
    fin = series[-1][3]
    return ("RESOLVED_YES" if fin >= 0.97 else "RESOLVED_NO" if fin <= 0.03 else "UNKNOWN"), fin


def sim_book(cand, series):
    """Exact maker semantics on the real book."""
    fill = None
    for t, bid, ask, mid in series:
        if t < cand["open_ts"]:
            continue
        if fill is None:
            if ask <= cand["entry"] + 1e-12:      # our bid was hit — we bought
                fill = t
            continue
        if bid >= cand["target"] - 1e-12:         # our target sell was hit
            return dict(outcome="TARGET", fill_ts=fill, close_ts=t, close_px=cand["target"])
        if bid <= cand["kill"] + 1e-12:           # stop ladder level breached (fill at kill,
            return dict(outcome="KILLED", fill_ts=fill, close_ts=t, close_px=cand["kill"],
                        gap_note=(mid < cand["kill"]))
        if t > cand["kill_ts"]:
            return dict(outcome="EXPIRED", fill_ts=fill, close_ts=t, close_px=mid)
    if fill is not None:
        return dict(outcome="ALIVE", fill_ts=fill, close_px=series[-1][3])
    return {"outcome": "NO_FILL"}


def mids(series):
    return [(t, m) for t, _, _, m in series]


def px_at(series, t):
    i = bisect.bisect_right([s[0] for s in series], t) - 1
    return series[i][3] if i >= 0 else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fields", type=int, default=60)
    ap.add_argument("--legs", type=int, default=400)
    a = ap.parse_args()
    import sqlite3
    db = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=20)
    db.execute("PRAGMA temp_store=MEMORY")
    now = L.now_ts()
    win_end = now - 2 * 3600

    # ---------- cohort A: fields (E7a + E6a frequency) ----------
    flds = db.execute(
        """SELECT event_slug, MIN(election_date) FROM markets
           WHERE neg_risk=1 AND election_date BETWEEN '2026-11-07' AND '2026-12-05'
           GROUP BY event_slug
           HAVING COUNT(*) BETWEEN 4 AND 14
           ORDER BY COUNT(*) DESC LIMIT ?""", (a.fields,)).fetchall()
    print(f"[elec] fields cohort: {len(flds)}")

    brackets = []
    rejects = {}
    overround_events = 0

    def run_cand(cd, series, m, engine):
        res = sim_book(cd, series)
        if res["outcome"] in ("TARGET", "KILLED", "EXPIRED"):
            pct = (res["close_px"] / cd["entry"] - 1) * 100
            hours = max(0.5, (res["close_ts"] - res["fill_ts"]) / 3600)
            res = dict(res, pct=round(pct, 2), pct_day=round(pct / hours * 24, 2),
                       hours=round(hours, 1))
        elif res["outcome"] == "ALIVE":
            px = res["close_px"]
            hours = max(1.0, (win_end - res["fill_ts"]) / 3600)
            pct = (px / cd["entry"] - 1) * 100
            res = dict(res, outcome="EXPIRED", close_ts=win_end, pct=round(pct, 2),
                       pct_day=round(pct / hours * 24, 2), hours=round(hours, 1))
        gt, fin = ground_truth(series)
        usd = L.cfg()["sizing"]["cheap_leg_usd"] if cd["entry"] < 0.1 else L.cfg()["sizing"]["per_leg_usd"]
        row = dict(cd, source="election", engine=engine,
                   status="OPEN" if res["outcome"] == "NO_FILL" else "CLOSED",
                   usd_size=usd,
                   **{k: res.get(k) for k in ("outcome", "pct", "pct_day", "close_ts",
                                              "close_px", "fill_ts", "hours", "gap_note")},
                   usd_pnl=round(usd * res.get("pct", 0) / 100, 2) if res["outcome"] != "NO_FILL" else 0,
                   truth=gt, final=fin)
        brackets.append(row)
        return res

    for ev_slug, edate in flds:
        legs = db.execute(
            "SELECT event_slug, market_slug, question, neg_risk, election_date, price_tick_size, market_id "
            "FROM markets WHERE event_slug=?", (ev_slug,)).fetchall()
        series = {}
        for lr in legs:
            s = load_market(db, lr[6])
            if len(s) >= 60:
                series[lr[6]] = (lr, s)
        if len(series) < 4:
            rejects["E7a:thin-field"] = rejects.get("E7a:thin-field", 0) + 1
            continue
        mviews = {mid: view(x[0], x[1]) for mid, x in series.items()}

        # E6a census: SIMULTANEOUS dutch book (all legs captured same run), not
        # last-known-per-leg which fabricates phantom overround from stale books.
        try:
            keysets = [{p[0] for p in x[1]} for x in series.values()]
            common_t = sorted(set.intersection(*keysets))
            sv = list(series.values())
            over_best = -9.0
            for ct in common_t:
                if ct + 86400 > ts(edate):
                    continue
                sb = 0.0
                for _, srs in sv:
                    row = [p for p in srs if p[0] == ct]
                    if not row:
                        sb = -9; break
                    sb += row[0][1]      # YES best_bid (Σbid-1 = the Dutch book)
                over_best = max(over_best, sb - 1.0)
            if over_best >= 0.015:
                overround_events += 1
            res_over = over_best
        except Exception:  # noqa: BLE001
            res_over = None

        # E7a sweep every 12h over field's life
        open_until = {}
        t = max(s[0][0] for _, s in series.values()) + 3 * 86400
        tend = min(ts(edate) - 2 * 3600, win_end - 6 * 3600)
        while t <= tend:
            live = {mid: px_at(x[1], t) for mid, x in series.items()}
            live = {k: v for k, v in live.items() if v is not None}
            if len(live) >= 4:
                ordered = sorted(live.items(), key=lambda kv: -kv[1])
                lmid, lpx = ordered[0]
                second = ordered[1][1]
                l_leg, l_ser = series[lmid]
                hv = [(tt, mm) for tt, _, _, mm in l_ser if t - 14 * 86400 <= tt <= t]
                drop7 = 0.0
                p7 = {mid: px_at(x[1], t - 7 * 86400) for mid, x in series.items() if mid != lmid}
                if all(v is not None for v in p7.values()):
                    drop7 = sum(p7.values()) - sum(v for k, v in live.items() if k != lmid)
                cd, rj = engines.detect_E7a(mviews[lmid], hv, t, {}, second_px=second,
                                            rival_drop=max(0.0, drop7))
                if cd is None:
                    rejects[f"E7a:{(rj or '?').split()[0]}"] = rejects.get(f"E7a:{(rj or '?').split()[0]}", 0) + 1
                elif "E7a" not in open_until or t >= open_until["E7a"]:
                    r = run_cand(cd, [x for x in series[lmid][1] if x[0] >= t], mviews[lmid], "E7a")
                    open_until["E7a"] = (r.get("close_ts") or cd["kill_ts"]) if r["outcome"] != "NO_FILL" else cd["kill_ts"]
            t += 12 * 3600

    # ---------- cohort B: single-market engines (E1, E7b) ----------
    mrows = db.execute(
        """SELECT event_slug, market_slug, question, neg_risk, election_date, price_tick_size, market_id
           FROM markets WHERE election_date BETWEEN '2026-11-07' AND '2026-12-10'
             AND question NOT LIKE '%Party A%' AND question NOT LIKE '%Party B%'
           ORDER BY market_id LIMIT 4000""").fetchall()
    seen = 0
    for lr in mrows:
        if seen >= a.legs:
            break
        s = load_market(db, lr[6])
        if len(s) < 150:
            continue
        mv = view(lr, s)
        seen += 1
        # sweep 12h grid BEFORE resolution (collector keeps snapshotting through
        # settlement, so a single as-of point would always see a decided 0.99)
        t0, t1 = s[0][0] + 3 * 86400, min(mv["end_ts"] - 2 * 3600, win_end - 6 * 3600)
        open_until = {}
        t = t0
        while t <= t1:
            hist = [(tt, mm) for tt, _, _, mm in s if t - 14 * 86400 <= tt <= t]
            if len(hist) >= 60:
                for eng in ("E1", "E7b"):
                    if eng in open_until and t < open_until[eng]:
                        continue
                    cd, rj = getattr(engines, f"detect_{eng}")(mv, hist, t, {})
                    if cd is None:
                        rejects[f"{eng}:{(rj or '?').split()[0]}"] = rejects.get(
                            f"{eng}:{(rj or '?').split()[0]}", 0) + 1
                    else:
                        r = run_cand(cd, [x for x in s if x[0] >= t], mv, eng)
                        open_until[eng] = (r.get("close_ts") or cd["kill_ts"]) \
                            if r["outcome"] != "NO_FILL" else cd["kill_ts"]
            t += 12 * 3600
    print(f"[elec] single-market legs graded: {seen}")

    # ---------- report ----------
    filled = [b for b in brackets if b["status"] == "CLOSED"]
    res = {"generated_ts": now, "fields": len(flds), "legs": seen,
           "overround_events_pre_week": overround_events,
           "rejects": dict(sorted(rejects.items(), key=lambda x: -x[1])[:20]), "engines": {}}
    for e in ("E1", "E7a", "E7b"):
        rows = [b for b in filled if b["engine"] == e]
        st = stats(rows).get(e, {})
        n = len(rows)
        res["engines"][e] = {
            "n": n,
            "hit_rate": st.get("hit_rate"), "avg_pct": st.get("avg_pct"),
            "avg_p_star": st.get("avg_pstar"),
            "port_vel_day": st.get("port_vel_day"), "usd": st.get("usd"),
            "targets": st.get("target"), "kills": st.get("killed"), "exp": st.get("expired"),
            "resolved_yes_of_filled": round(sum(1 for b in rows if b["truth"] == "RESOLVED_YES") / n, 2) if n else None,
            "gap_kills": sum(1 for b in rows if b["outcome"] == "KILLED" and b.get("final", 1) < b["kill"] - 0.05),
        }
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "election_results.json"), "w") as f:
        json.dump(res, f, indent=1)
    run_tag = f"e{now}"
    for b in brackets:
        b["id"] = f"{run_tag}-{b['engine']}-{b['slug'][:24]}-{b['open_ts']}"
        L.ledger_append(b)
    print(json.dumps(res["engines"], indent=1))
    print("[elec] rejects:", res["rejects"])
    print(f"[elec] overround fields (sum>1.015 one week out): {overround_events}/{len(flds)}")
    print("[elec] -> out/election_results.json; ledger appended (source=election)")


if __name__ == "__main__":
    main()
