#!/usr/bin/env python3
"""safe_carry_scan.py — on-demand scanner for near-certain short-dated Polymarket bets.

Find markets that are:
  * ending within N days (default 5)
  * near-certain (winning side priced <= max cost, default 0.995)
  * liquid: minimum volume, minimum book depth
  * tight enough spread (+ est. taker fee) that a MARKET-order entry still nets
    a target daily return (default >= 1.5%/day; 'a couple percent' bar)

Usage:
  python3 safe_carry_scan.py [--days 5] [--min-daily 0.015] [--min-vol 3000]
                             [--min-depth 40] [--max-cost 0.995] [--no-depth]

The 'daily' column is net of spread (buying the ask) and an estimated taker fee
(0.10 * min(p, 1-p) per share, Polymarket's base-rate formula). Resting maker
orders instead would capture roughly spread/2 more.
"""
import argparse
import datetime as dt
import json
import re
import sys
import urllib.parse
import urllib.request

GAMMA = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"
UA = {"User-Agent": "safe-carry-scan/1.0"}

# resolution-source traps identified in research (machine-unreadable counts, phrase markets)
EXCLUDE = re.compile(
    r"tweet|truth social|\bposts?\b|say\b|says\b|keynote|interview|word|phrase", re.I)
# keep 'post' out of false hits like "postmaster": EXCLUDE is deliberately broad,
# near-certain political-count markets are the ones it is meant to catch.


def get(url, params=None):
    if params:
        qs = "&".join(f"{k}={urllib.parse.quote(str(v))}" for k, v in params.items())
        url = url + ("&" if "?" in url else "?") + qs
    req = urllib.request.Request(url, headers=UA)
    return json.load(urllib.request.urlopen(req, timeout=40))


def fetch_events(days):
    import time
    now = dt.datetime.now(dt.UTC)
    lo = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    hi = (now + dt.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    out, off = [], 0
    while off <= 2500:
        try:
            j = get(f"{GAMMA}/events", {"active": "true", "closed": "false",
                                        "limit": 50, "offset": off,
                                        "end_date_min": lo, "end_date_max": hi})
        except Exception:
            break
        if not isinstance(j, list) or not j:
            break
        out += j
        if len(j) < 50:
            break
        off += 50
        time.sleep(0.35)  # stay under the throttle
    return out


def book_depth(token_id, want_buy_at, need_shares):
    """how many shares can be bought at <= want_buy_at from the live ask side"""
    try:
        b = get(f"{CLOB}/book", {"token_id": token_id})
        return sum(float(x["size"]) for x in b.get("asks", []) if float(x["price"]) <= want_buy_at + 1e-9)
    except Exception:
        return float("nan")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=5)
    ap.add_argument("--min-daily", type=float, default=0.015)
    ap.add_argument("--min-vol", type=float, default=3000)
    ap.add_argument("--min-depth", type=float, default=40)
    ap.add_argument("--max-cost", type=float, default=0.995)
    ap.add_argument("--min-cost", type=float, default=0.93)
    ap.add_argument("--max-spread", type=float, default=0.015)
    ap.add_argument("--no-depth", action="store_true")
    a = ap.parse_args()

    now = dt.datetime.now(dt.UTC)
    evs = fetch_events(a.days)
    rows = []
    for e in evs:
        for m in e.get("markets", []):
            q = m.get("question") or ""
            if EXCLUDE.search(q) or not m.get("acceptingOrders", True):
                continue
            try:
                end = dt.datetime.fromisoformat(m["endDate"].replace("Z", "+00:00"))
            except Exception:
                continue
            hrs = (end - now).total_seconds() / 3600
            if hrs <= 0.5 or hrs > a.days * 24:
                continue
            try:
                bid, ask = float(m.get("bestBid") or 0), float(m.get("bestAsk") or 1)
            except (TypeError, ValueError):
                continue
            vol = float(m.get("volume") or 0)
            if vol < a.min_vol or ask - bid > a.max_spread:
                continue
            toks = json.loads(m.get("clobTokenIds") or "[]")
            outs = json.loads(m.get("outcomes") or '["Yes","No"]')
            cands = []
            if 0.5 <= ask <= a.max_cost and "Yes" in outs:
                cands.append(("YES", ask, toks[outs.index("Yes")]))
            if 0.5 <= (1 - bid) <= a.max_cost and "No" in outs:  # NO token cost = 1-YESbid
                cands.append(("NO", round(1 - bid, 4), toks[outs.index("No")]))
            for side, cost, tok in cands:
                if cost < a.min_cost:
                    continue
                fee = 0.10 * min(cost, 1 - cost) * (1 if side else 1)  # taker fee/share
                gross = (1 - cost) / cost
                net = (1 - (cost + fee)) / (cost + fee)
                daily = net / max(hrs / 24, 0.25)
                if daily < a.min_daily:
                    continue
                depth = 1e9 if a.no_depth else book_depth(tok, cost, a.min_depth)
                if not a.no_depth and not (depth >= a.min_depth):
                    continue
                rows.append((daily, gross, q, side, cost, ask, bid, hrs / 24, vol, depth, tok))

    rows.sort(reverse=True)
    print(f"scan @ {now:%Y-%m-%d %H:%M} UTC | events={len(evs)} | "
          f"filters: ends<={a.days:g}d, cost<={a.max_cost}, spread<={a.max_spread}, "
          f"vol>=${a.min_vol:,.0f}, depth>={a.min_depth:g}sh, net daily>={a.min_daily:.1%}")
    print(f"\n{'daily':>6s} {'total':>6s} {'cost':>6s} {'side':>4s} {'days':>5s} {'vol':>10s} {'depth':>6s} | market")
    for daily, gross, q, side, cost, bid, ask, d, vol, depth, tok in rows:
        print(f"{daily:6.2%} {gross:6.2%} {cost:6.3f} {side:>4s} {d:5.1f} ${vol:9,.0f} {depth:6.0f} | {q[:64]}")
    print(f"\nhits: {len(rows)}   (daily = net of spread+est. taker fee; maker entry adds ~spread/2)")
    if not a.no_depth and any(r[9] != 1e9 for r in rows):
        pass


if __name__ == "__main__":
    main()
