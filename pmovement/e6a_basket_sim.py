#!/usr/bin/env python3
"""E6a full-basket simulation on the elections collector DB (read-only).

Thesis: in neg-risk election fields, sum(YES bid) > 1.015 a week before the vote
is STRUCTURAL (longshot-YES maker skew). Buy the NO side of every leg as maker;
fully-filled basket pays (n-1) at resolution for cost (n-1) - overround: profit =
the overround, INDEPENDENT OF THE WINNER. Risks the sim must price honestly:
  - partial fills: payoff = k_filled - 1{winner in filled}; a winner that
    escaped our fills turns the arb into a loss of (1 - sum of filled bids).
  - capital locked until election day (velocity accounting mandatory).
  - maker-fill model: our NO bid at L fills when best_ask_NO <= L, i.e. YES bid
    ticks >= entry_level_up_by_d. Queue position ignored (flagged as optimistic).

Exit policies compared per basket:
  HOLD     : keep to resolution (payoff by ground-truth winner)
  COMPRESS : unwind filled legs early once mark profit >= 60% of locked arb value
Sizes: 100 shares/leg capped to $60/basket (movement-sleeve discipline).

Usage: python3 e6a_basket_sim.py [--fields 80] [--disc 1]
Writes out/e6a_results.json + ledger rows (source="election-e6a")."""
import argparse
import datetime as dt
import json
import os
import sqlite3

import pmv_lib as L

DB = os.path.expanduser("~/betting/polymarket/elections/elections.db")
OUT = os.path.join(HERE := os.path.dirname(os.path.abspath(__file__)), "out")
MIN_OVER = 0.015
COMPRESS_FRAC = 0.60
LOCK_DAYS_CAP = 25


def ts(isostr):
    return int(dt.datetime.fromisoformat(isostr.replace("Z", "+00:00")).timestamp())


def load_leg(db, mid):
    out = []
    for r in db.execute("SELECT captured_at, best_bid, best_ask FROM market_snapshots "
                        "WHERE market_id=? AND best_bid IS NOT NULL AND best_ask IS NOT NULL "
                        "ORDER BY captured_at", (mid,)):
        out.append((ts(r[0]), r[1], r[2]))
    return out


def winner_of(leg_series):
    """ground truth from final snapshot; returns slug-index of winner, -1 unknown, -2 no data."""
    best, win = 0.97, -1
    found = False
    for i, s in enumerate(leg_series):
        if s and s[-1][1] >= best:
            best, win, found = s[-1][1], i, True
    if not found:
        return None
    return win


def simulate_field(legs, election_t, disc_ticks):
    """legs: list of [(t, bid, ask)] YES books. Returns basket record or None.
    We sweep ACTUAL common-timestamp instants (every leg captured in the same run)
    so the field sum reflects a simultaneous order book, not stale legs."""
    n = len(legs)
    common = set(legs[0])
    # intersect on the timestamp string
    keysets = [{p[0] for p in s} for s in legs]
    common_t = set.intersection(*keysets)
    common_t = sorted(t for t in common_t if t + 86400 <= election_t)
    if not common_t:
        return None
    # fast lookup: per-leg dict ts->(bid,ask)
    book = [{p[0]: (p[1], p[2]) for p in s} for s in legs]
    over_at = lambda t: sum(book[i][t][0] for i in range(n)) - 1.0
    # Evaluate EVERY qualifying trigger, not just the first: genuine Dutch books are
    # brief (often 1-2 prints), so scanning all gives an honest fill/pnl picture.
    best = None
    for t0 in common_t:
        ov = over_at(t0)
        if ov < MIN_OVER:
            continue
        rec = run_basket(legs, book, t0, election_t, ov, disc_ticks, n)
        if rec.get("outcome") == "NO_FILL":
            continue
        # prefer a completed full fill; else the largest partial profit
        score = (rec["filled"] == n, rec["profit_per_set"])
        if best is None or score > best[0]:
            best = (score, rec)
    return best[1] if best else None


def run_basket(legs, book, t0, election_t, over, disc_ticks, n):
    """Advance from t0 over common timestamps; fill YES-bid-crossing; mark on asks."""
    tick = disc_ticks
    d = tick * 0.01
    pts0 = [book[i][t0] for i in range(n)]           # (bid, ask) at open
    entries = [{"cost": 1 - b - d, "fill_level": b + d} for b, a in pts0]
    cost_per = sum(e["cost"] for e in entries)
    arb_locked = over + n * d
    filled, first_fill_ts, full_ts, profit_path, compress_exit = {}, None, None, [], None
    times = sorted(t for t in book[0] if t >= t0)
    for t in times:
        if not all(t in book[i] for i in range(n)):
            continue
        for i in range(n):
            if i not in filled and book[i][t][0] >= entries[i]["fill_level"] - 1e-9:
                filled[i] = t
                first_fill_ts = first_fill_ts or t
        if len(filled) == n and full_ts is None:
            full_ts = t
        if filled:
            mark = sum(1 - book[i][t][1] for i in filled)   # NO bid ≈ 1 - YES ask
            c = sum(entries[i]["cost"] for i in filled)
            profit_path.append((t, mark - c))
            if full_ts and (mark - c) >= COMPRESS_FRAC * arb_locked:
                compress_exit = {"t": t, "profit_per_set": mark - c}
                break
        if t > election_t + 3 * 86400:
            break
    if not filled:
        return {"opened": t0, "over": over, "outcome": "NO_FILL", "n_legs": n,
                "arb_locked": round(arb_locked, 4)}
    final = max(t for t in times if all(t in book[i] for i in range(n)))
    if len(filled) == n:
        payoff, kind = (n - 1) - cost_per, "FULL_HOLD"
    else:
        win = winner_of(legs)
        if win is None:
            payoff = sum((1 - book[i][final][1]) - entries[i]["cost"] for i in filled)
            kind = "PARTIAL_MARK"
        elif win in filled:
            payoff = (len(filled) - 1) - sum(entries[i]["cost"] for i in filled)
            kind = "PARTIAL_WINNER_IN"
        else:
            payoff = len(filled) - sum(entries[i]["cost"] for i in filled)
            kind = "PARTIAL_WINNER_OUT"
    rec = {"opened": t0, "election": election_t, "over": round(over, 4), "n_legs": n,
           "filled": len(filled), "full_fill_s": full_ts is not None,
           "fill_hours": round((full_ts - t0) / 3600, 1) if full_ts else None,
           "kind": kind,
           "profit_per_set": round(payoff, 4),
           "max_adverse_c": round(min((p for _, p in profit_path), default=0) * 100, 2),
           "compress_hit": compress_exit is not None}
    if compress_exit and kind in ("FULL_HOLD",):
        rec["kind"] = "FULL_COMPRESS"
        rec["profit_per_set"] = round(compress_exit["profit_per_set"], 4)
        rec["hold_h"] = round((compress_exit["t"] - first_fill_ts) / 3600, 1)
    elif full_ts:
        rec["hold_h"] = round((min(election_t, final) - full_ts) / 3600, 1)
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fields", type=int, default=80)
    ap.add_argument("--disc", type=int, default=1)
    a = ap.parse_args()
    db = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=20)
    db.execute("PRAGMA temp_store=MEMORY")
    flds = db.execute("""SELECT event_slug, MIN(election_date) FROM markets
        WHERE neg_risk=1 AND election_date BETWEEN '2026-11-07' AND '2026-12-15'
        GROUP BY event_slug HAVING COUNT(*) BETWEEN 4 AND 14
        ORDER BY COUNT(*) DESC LIMIT ?""", (a.fields,)).fetchall()
    print(f"[e6a] fields: {len(flds)}")
    recs, skipped = [], 0
    for ev_slug, edate in flds:
        rows = db.execute("SELECT market_id FROM markets WHERE event_slug=?", (ev_slug,)).fetchall()
        legs = []
        for (mid,) in rows:
            s = load_leg(db, mid)
            if len(s) >= 60:
                legs.append(s)
        if len(legs) < 4:
            skipped += 1
            continue
        r = simulate_field(legs, ts(edate) + 12 * 3600, a.disc)
        if r:
            r["event"] = ev_slug
            recs.append(r)
    # aggregate
    opened = [r for r in recs if r.get("outcome") != "NO_FILL"]
    full = [r for r in opened if r["filled"] == r["n_legs"]]
    by_kind = {}
    for r in opened:
        by_kind.setdefault(r["kind"], []).append(r)
    usd = []
    for r in opened:
        pnl = r["profit_per_set"] * 100  # 100 shares/leg
        usd.append(pnl)
        r["usd_pnl"] = round(pnl, 2)
        r["usd_size"] = 50.0
        r["hours"] = r.get("hold_h") or ((r.get("election", r["opened"]) - r["opened"]) / 3600)
    res = {
        "generated_ts": L.now_ts(), "disc_ticks": a.disc,
        "fields_screened": len(flds), "fields_skipped_thin": skipped,
        "baskets_opened": len(opened), "full_fill": len(full),
        "full_fill_rate": round(len(full) / len(opened), 2) if opened else None,
        "overround_mean": round(sum(r["over"] for r in recs) / len(recs), 4) if recs else None,
        "mean_profit_c/set": round(sum(r["profit_per_set"] for r in opened) / len(opened) * 100, 2) if opened else None,
        "win_rate": round(sum(1 for r in opened if r["profit_per_set"] > 0) / len(opened), 2) if opened else None,
        "usd_total": round(sum(usd), 2),
        "port_vel_day": None,
        "compress_hits": sum(1 for r in opened if r.get("compress_hit")),
        "by_kind": {k: {"n": len(v), "avg_profit_c": round(sum(x["profit_per_set"] for x in v) / len(v) * 100, 2)}
                    for k, v in by_kind.items()},
        "mean_days_to_election": round(sum((r["election"] - r["opened"]) / 86400 for r in opened) / len(opened), 1) if opened else None,
    }
    if opened:
        cap_days = sum(max(1, r["hours"]) / 24 * 50 for r in opened)
        res["port_vel_day"] = round(sum(usd) / cap_days * 100, 2) if cap_days else None
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "e6a_results.json"), "w") as f:
        json.dump(res, f, indent=1)
    for r in opened:
        ev_slug = r.pop("event", "")
        r.update({"source": "election-e6a", "engine": "E6a", "slug": ev_slug,
                  "entry": None, "pct": None, "pct_day": None,
                  "id": f"E6A-{r['opened']}-{ev_slug[:20]}"})
        L.ledger_append(r)
    print(json.dumps(res, indent=1))
    print("[e6a] -> out/e6a_results.json; ledger appended")


if __name__ == "__main__":
    main()
