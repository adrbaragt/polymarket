#!/usr/bin/env python3
"""fill_study.py — B4: retrospective maker-fill study for the S1 carry program.

Question: when the engine places a post-only buy at/near the touch on a candidate leg inside
the doctrine band (0.90–0.98) at 12–48h-to-resolution, how often does the book actually come
to us — and do LOSERS fill more than winners (adverse selection, measured)?

Method: for every resolved crypto-family leg, take the FIRST eligible snapshot (two-sided,
best_bid in [0.90,0.98], 12<=hrs_before_resolution<=48) as a virtual entry at three price
variants (touch, −1¢, −2¢). A "fill" = any subsequent pre-resolution snapshot whose best_ask
<= the virtual bid (sellers crossed our level — an UPPER bound on maker fill probability,
since queue position ahead of us is unobservable from top-of-book-only data). Outputs:
out/fill_study_20261227.csv + console table. Read-only on ladders.db.
"""
import sqlite3, os, csv, datetime as dt

HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(HERE, "data", "ladders.db")
OUT = os.path.join(HERE, "..", "out", "fill_study_20261227.csv")
VARIANTS = [(0.00, "touch"), (0.01, "-1c"), (0.02, "-2c")]


def parse_iso(s):
    try:
        d = dt.datetime.fromisoformat(str(s))
        return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)
    except Exception:
        return None


def main():
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=120)
    con.execute("PRAGMA temp_store=MEMORY")
    c = con.cursor()
    res = c.execute("""SELECT m.market_id, m.question, m.resolved_at,
        CAST(json_extract(m.resolved_prices,'$[0]') AS REAL)
        FROM markets m JOIN events e ON e.event_slug=m.event_slug
        WHERE m.status='closed' AND m.resolved_prices IS NOT NULL AND m.resolved_at IS NOT NULL
          AND e.family='crypto'""").fetchall()
    stats = {}   # (band, variant) -> dict
    for market_id, question, resolved_at, win_raw in res:
        t_res = parse_iso(resolved_at)
        if not t_res:
            continue
        snaps = c.execute("""SELECT best_bid, best_ask, two_sided, captured_at FROM snapshots
            WHERE market_id=? ORDER BY captured_at""", (market_id,)).fetchall()
        if len(snaps) < 6:
            continue
        win = int(win_raw >= 0.5)
        # first eligible entry snapshot
        entry = None
        for bid, ask, ts_two, cap in snaps:
            t_cap = parse_iso(cap)
            if not t_cap or bid is None:
                continue
            h = (t_res - t_cap).total_seconds() / 3600.0
            if 12 <= h <= 48 and 0.90 <= bid <= 0.98:
                entry = (bid, cap, h)
                break
        if not entry:
            continue
        band = ("0.90-0.95" if entry[0] < 0.95 else "0.95-0.98")
        idx0 = next(i for i, s in enumerate(snaps) if s[3] == entry[1])
        for off, vname in VARIANTS:
            key = (band, vname)
            st = stats.setdefault(key, {"n": 0, "fills": 0, "w_n": 0, "w_f": 0, "l_n": 0, "l_f": 0, "htf": []})
            st["n"] += 1
            price = entry[0] - off
            filled_at_h = None
            for bid2, ask2, _, cap2 in snaps[idx0 + 1:]:
                t2 = parse_iso(cap2)
                if not t2 or t2 > t_res:
                    continue
                if ask2 is not None and ask2 <= price:
                    filled_at_h = (t_res - t2).total_seconds() / 3600.0
                    break
            f = filled_at_h is not None
            if f:
                st["fills"] += 1
                st["htf"].append(round((t_res - parse_iso(snaps[idx0][3])).total_seconds()/3600.0 - filled_at_h, 2))
            if win:
                st["w_n"] += 1; st["w_f"] += f
            else:
                st["l_n"] += 1; st["l_f"] += f
    con.close()
    rows = []
    print(f"{'band':10s} {'var':6s} {'entries':>7s} {'fill%':>6s} | {'winners fill%':>13s} {'losers fill%':>12s} | {'med h-to-fill':>13s}")
    for (band, vname), st in sorted(stats.items()):
        wr = 100 * st["w_f"] / st["w_n"] if st["w_n"] else float("nan")
        lr = 100 * st["l_f"] / st["l_n"] if st["l_n"] else float("nan")
        med = sorted(st["htf"])[len(st["htf"]) // 2] if st["htf"] else None
        fr = 100 * st["fills"] / st["n"] if st["n"] else 0
        print(f"{band:10s} {vname:6s} {st['n']:7d} {fr:6.1f} | {wr:13.1f} {lr:12.1f} | {str(med):>13s}")
        rows.append([band, vname, st["n"], round(fr, 1), st["w_n"], round(wr, 1) if st["w_n"] else "",
                     st["l_n"], round(lr, 1) if st["l_n"] else "", med if med is not None else ""])
    with open(OUT, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["entry_band", "variant", "entries", "fill_pct", "winner_legs", "winner_fill_pct",
                    "loser_legs", "loser_fill_pct", "median_hours_to_fill"])
        w.writerows(rows)
    print(f"\nwrote {os.path.relpath(OUT, HERE)}")
    print("NOTE: 'fill' = ask crossed our virtual bid (UPPER bound; queue position unobservable).")


if __name__ == "__main__":
    main()
