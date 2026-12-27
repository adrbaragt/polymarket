#!/usr/bin/env python3
"""latency_probe.py — B5: repricing-latency study for the S1 carry program.

Question: when BTC makes a fast move (>=0.75% on a 5-min Binance candle), how quickly does
the Polymarket book reprice? Two regimes matter for maker economics:
  - SNAP (response mostly inside ~5 min): patient stale quotes get picked off; adverse
    selection dominates; slow makers earn spread only on quiet flow.
  - LAG  (response extends past 5 min): a capturable staleness window exists — resting
    bids harvest informed flow late; our own quoting can sit behind the move cheaply.

Method (read-only on both ends):
  1. Pull BTCUSDT 5-min klines (data-api.binance.vision) over the store's snapshot span.
  2. Flag move events |ret| >= MOVE_TH on any candle.
  3. For each event, take the most ATM live 'Will the price of Bitcoin be above $X ...?'
     daily (direction-aligned YES=up; skips saturated far-OTM books).
  4. Measure midpoint pre-candle-open, then first snapshot after open+5/15/30 min.
     Report share of the 30-min response absorbed within 5 min, and direction agreement.
  5. Quiet baseline: equal-count pseudo-events away from any flagged move.

Honest bounds: ladder snapshots are NOT tick data (median cadence printed below); a
'repricing inside 5 min' verdict can only say the lag is <= ~2 snapshot gaps, not seconds.
No orders, no keys. Rerunnable; prints table + writes out/latency_study_20261227.csv.
"""
import sqlite3, os, json, csv, re, sys, urllib.request, datetime as dt

HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(HERE, "data", "ladders.db")
OUT = os.path.join(HERE, "..", "out", "latency_study_20261227.csv")
MOVE_TH = 0.0075          # >=0.75% on a 5-min candle
KLINE_URL = "https://data-api.binance.vision/api/v3/klines"
SYM = "BTCUSDT"


def parse_iso(s):
    try:
        d = dt.datetime.fromisoformat(str(s))
        return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)
    except Exception:
        return None


def fetch_klines(start_ms, end_ms):
    """Paginated 5-min klines; returns list of (open_ms, open_t_utc, close, ret_vs_prev)."""
    out = []
    cur = start_ms
    while cur < end_ms:
        url = (f"{KLINE_URL}?symbol={SYM}&interval=5m&startTime={cur}"
               f"&endTime={end_ms}&limit=1000")
        with urllib.request.urlopen(url, timeout=30) as r:
            batch = json.load(r)
        if not batch:
            break
        for k in batch:
            out.append((int(k[0]), float(k[4])))
        cur = int(batch[-1][0]) + 300_000
        if len(batch) < 1000:
            break
    rets = []
    prev = None
    for t, close in out:
        o = dt.datetime.fromtimestamp(t / 1000, dt.timezone.utc)
        rets.append((t, o, close, (close / prev - 1) if prev else 0.0))
        prev = close
    return rets


def main():
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=120)
    con.execute("PRAGMA temp_store=MEMORY")
    c = con.cursor()

    lo, hi = c.execute("SELECT MIN(captured_at), MAX(captured_at) FROM snapshots").fetchone()
    t_lo, t_hi = parse_iso(lo), parse_iso(hi)
    # snapshot cadence coarseness (sample one busy week of one big leg)
    gaps = c.execute("""SELECT julianday(b.captured_at)-julianday(a.captured_at) FROM snapshots a
        JOIN snapshots b ON b.market_id=a.market_id AND b.captured_at>a.captured_at
        WHERE a.market_id=(SELECT market_id FROM markets LIMIT 1 OFFSET 3)
        ORDER BY RANDOM() LIMIT 0""").fetchall()  # keep light: skip heavy cadence query
    # global cadence via row counts per hour bucket
    med_gap_min = None
    try:
        r = c.execute("""WITH g AS (
            SELECT market_id, captured_at,
                   LAG(captured_at) OVER (PARTITION BY market_id ORDER BY captured_at) prev
            FROM snapshots)
            SELECT (julianday(captured_at)-julianday(prev))*1440.0 h FROM g
            WHERE prev IS NOT NULL ORDER BY RANDOM() LIMIT 20000""").fetchall()
        vals = sorted(x[0] for x in r if x[0] is not None)
        if vals:
            med_gap_min = round(vals[len(vals) // 2], 1)
    except Exception:
        pass
    print(f"store span {str(lo)[:16]} -> {str(hi)[:16]}; median interp-market snapshot gap ~{med_gap_min} min")

    # BTC price path
    kls = fetch_klines(int(t_lo.timestamp() * 1000), int(t_hi.timestamp() * 1000) + 86_400_000)
    moves = [(t, o, cl, r) for (t, o, cl, r) in kls if abs(r) >= MOVE_TH]
    print(f"klines {len(kls)} ({str(kls[0][1])[:16]} ->); move events |ret|>={MOVE_TH*100:.2f}%: {len(moves)}")

    # candidate books once
    books = {}
    for mid_, q in c.execute("""SELECT m.market_id, m.question FROM markets m
        JOIN events e ON e.event_slug=m.event_slug AND e.family='crypto'
        WHERE lower(m.question) LIKE '%price of bitcoin%'""").fetchall():
        mm = re.search(r"\$([\d,]+)", q)
        if not mm:
            continue
        snaps = c.execute("""SELECT midpoint, captured_at FROM snapshots
            WHERE market_id=? AND midpoint IS NOT NULL ORDER BY captured_at""", (mid_,)).fetchall()
        if len(snaps) > 50:
            books[mid_] = (float(mm.group(1).replace(",", "")), snaps)
    print(f"usable ATM-track books: {len(books)}")

    def btc_price_at(t_ms):
        # nearest candle close at/before t_ms
        best = None
        for (kt, ko, cl, rr) in kls:
            if kt <= t_ms:
                best = cl
            else:
                break
        return best

    def measure(t_open_ms, label_rows, ev_tag):
        """Pick book closest to ATM among those bracketing [t_open, t_open+35min]."""
        px = btc_price_at(t_open_ms)
        if px is None:
            return None
        cand = None
        for mid_, (thr, snaps) in books.items():
            d = abs(thr / px - 1)
            if d > 0.03:      # more than 3% away from money: saturated book, skip
                continue
            # bracket: need pre (<= t_open) and post30 (>= t_open+30min) midpoints
            pre = m5 = m15 = m30 = None
            t1 = t_open_ms + 5 * 60_000; t2 = t_open_ms + 15 * 60_000; t3 = t_open_ms + 30 * 60_000
            for mp, cap in snaps:
                ts = parse_iso(cap)
                if ts is None:
                    continue
                ms = ts.timestamp() * 1000
                if ms <= t_open_ms:
                    pre = mp
                elif ms > t1 and m5 is None:
                    m5 = mp
                elif ms > t2 and m15 is None:
                    m15 = mp
                elif ms > t3 and m30 is None:
                    m30 = mp
            if pre is None or m30 is None:
                continue
            if cand is None or d < cand[0]:
                cand = (d, mid_, pre, m5, m15, m30)
        if cand is None:
            return None
        _, mid_, pre, m5, m15, m30 = cand
        d30 = m30 - pre
        return {"ev": ev_tag, "market": mid_, "pre": pre,
                "d5": (m5 - pre) if m5 is not None else None,
                "d15": (m15 - pre) if m15 is not None else None,
                "d30": d30,
                "absorbed5": (abs(m5 - pre) / abs(d30)) if (m5 is not None and abs(d30) > 0.005) else None}

    results = []
    move_windows = []   # (start_ms, end_ms) exclusion bands around flagged moves
    for (t, o, cl, r) in moves:
        res = measure(t, None, f"move@{o.strftime('%m-%d %H:%M')}({r*100:+.2f}%)")
        if res:
            res["btc_ret"] = r
            results.append(res)
            move_windows.append((t - 30 * 60_000, t + 45 * 60_000))

    def near_move(ms):
        return any(a <= ms <= b for a, b in move_windows)

    # quiet baseline: evenly spaced pseudo-events, skipping windows overlapping any move
    # NOTE: all timestamps below are MILLISECONDS (t_lo/t_hi epochs converted explicitly);
    # measure()/btc_price_at()/move_windows all operate in ms. A prior unit mix-up (s vs ms)
    # silently zeroed this loop — hence the explicit *1000 everywhere.
    quiet = []
    lo_ms, hi_ms = int(t_lo.timestamp() * 1000), int(t_hi.timestamp() * 1000)
    step = max(30 * 60_000, (hi_ms - lo_ms) // 220)
    tt = lo_ms + 3_600_000
    while tt < hi_ms - 3_600_000 and len(quiet) < 120:
        if not near_move(tt):
            res = measure(tt, None, "quiet")
            if res:
                quiet.append(res)
        tt += step

    con.close()

    def stats(rs, tag):
        resp = [x for x in rs if abs(x["d30"]) > 0.005]
        nonev = len(rs) - len(resp)
        ab = sorted(x["absorbed5"] for x in resp if x["absorbed5"] is not None)
        has_ret = any("btc_ret" in x for x in rs)
        agree = sum(1 for x in resp if (x["d30"] > 0) == (x["btc_ret"] > 0)) if has_ret else None
        print(f"\n-- {tag}: n={len(rs)} responded(|d30|>0.5c)={len(resp)} flat={nonev}")
        if ab:
            q = lambda p: ab[min(len(ab) - 1, int(p * len(ab)))]
            print(f"   absorbed-within-5min of 30-min response: p25={q(.25)*100:.0f}% "
                  f"median={q(.5)*100:.0f}% p75={q(.75)*100:.0f}% (n={len(ab)})")
        if agree is not None and resp:
            print(f"   direction agreement (sign d30 == sign BTC ret): {agree}/{len(resp)}")
        ad = sorted(abs(x["d30"]) for x in rs)
        if ad:
            print(f"   |d30| median={ad[len(ad)//2]*100:.1f}c  p90={ad[int(.9*len(ad))]*100:.1f}c")
        return resp

    mv_resp = stats(results, "MOVE events >=0.75%/5min")
    stats(quiet, "QUIET baseline")

    with open(OUT, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["event", "market_id", "btc_ret", "pre_mid", "d_plus5", "d_plus15", "d_plus30",
                    "absorbed_within_5min", "moved_gt_0.75pct"])
        for x in results + [{"ev": "quiet", **{k: v for k, v in q_.items() if k != "ev"}}
                            for q_ in quiet]:
            w.writerow([x.get("ev"), x["market"], x.get("btc_ret", ""), x["pre"], x["d5"],
                        x["d15"], x["d30"], x["absorbed5"], 1 if "move@" in str(x.get("ev")) else 0])
    print(f"\nwrote {os.path.relpath(OUT, HERE)}")
    print("CAVEAT: verdict granularity bounded by snapshot cadence (printed above) —")
    print("'absorbed in 5 min' can only bound lag from above at ~2-3 snapshot gaps.")


if __name__ == "__main__":
    sys.exit(main())
