#!/usr/bin/env python3
"""10-minute quote watcher (cron). Tracks fast crypto books + Binance spot,
detects E2 quote-lag brackets and intraday E5 wicks, and closes any open
forward bracket whose level the tape printed. Paper-only.

  python3 quote_watch.py
"""
import json
import os
import sys
import time

import engines
import pmv_lib as L
from simulator import simulate

HERE = os.path.dirname(os.path.abspath(__file__))
LASTRUN = os.path.join(HERE, "last_run.json")
TAIL = 18  # snapshots kept per token (~3h)


def load_tail():
    """token -> [(ts, mid, bid, ask)] from snapshots file tail."""
    out = {}
    if not os.path.exists(L.SNAPS):
        return out
    with open(L.SNAPS) as f:
        lines = f.readlines()[-4000:]
    for ln in lines:
        try:
            r = json.loads(ln)
        except Exception:  # noqa: BLE001
            continue
        for tk, row in r.get("b", {}).items():
            out.setdefault(tk, []).append((r["ts"], row[0], row[1], row[2]))
    for tk in out:
        out[tk] = out[tk][-TAIL:]
    return out


def main():
    now = L.now_ts()
    w = L.cfg()["watch"]
    ms = [m for m in L.universe(max_markets=200)
          if m["end_ts"] and 0 < m["end_ts"] - now < w["end_h_max"] * 3600
          and m["vol24"] >= w["min_volume24hr"]
          and (m.get("strike") or any(t in ("bitcoin", "crypto", "ethereum", "solana", "xrp")
                                      for t in m["tags"]))]
    ms.sort(key=lambda x: -x["vol24"])
    ms = ms[: w["track_top"]]
    spots = {sym: L.spot(sym) for sym in set(L.cfg()["retro"]["crypto_symbols"].values())}
    spots_prev = {}
    if os.path.exists(os.path.join(HERE, "spot_prev.json")):
        spots_prev = json.load(open(os.path.join(HERE, "spot_prev.json")))

    tail = load_tail()
    books = {}
    snap_b = {}
    for m in ms:
        bk = L.book(m["tokens"]["yes"])
        if bk and bk.get("bid") is not None:
            mid = (bk["bid"] + bk["ask"]) / 2
            books[m["slug"]] = {"yes": bk, "mid": mid}
            snap_b[m["tokens"]["yes"]] = [round(mid, 4), round(bk["bid"], 4), round(bk["ask"], 4)]
        time.sleep(0.06)
    if snap_b:
        L.snaps_append({"ts": now, "b": snap_b, "s": spots})

    opened = closed = 0
    st = L.ledger_latest_state()
    open_rows = [r for r in st.values() if r.get("status") == "OPEN"
                 and r.get("source") == "forward"]

    # ---- E2 / E5-intraday opens (need both a fresh tail and a spot move) ----
    s = L.cfg()["sizing"]
    deployed = sum(r.get("usd_size", 0) for r in open_rows)
    for m in ms:
        tk = m["tokens"]["yes"]
        hist = tail.get(tk)
        if not hist or len(hist) < 4:
            continue
        series = [(t, mid) for t, mid, _, _ in hist]
        sym = engines._sym_of(m, L.cfg()["engines"]["E2"])
        if sym and spots.get(sym) and spots_prev.get(sym):
            cd, _ = engines.detect_E2(m, series, now, {}, spots[sym], spots_prev[sym])
            if cd and deployed <= s["sleeve_usd"]:
                cd.update({"source": "forward", "status": "OPEN",
                           "usd_size": s["cheap_leg_usd"] if cd["entry"] < 0.1 else s["per_leg_usd"],
                           "id": L.bid_id("E2", cd["slug"], now)})
                bk = L.book(cd["token"])
                if not engines.gates_live(cd, bk):
                    L.ledger_append(cd)
                    opened += 1
                    print(f"  OPEN E2 {cd['slug'][:44]} {cd['entry']:.3f}->{cd['target']:.3f}")
        # intraday wick via snapshot tail vs 8h anchor
        if len(series) >= 10 and not any(r["slug"] == m["slug"] and r["engine"] == "E5"
                                         for r in open_rows):
            anchor = sorted(mid for _, mid, _, _ in hist)[-len(hist) // 2]
            lo = min(p for p in (x[1] for x in hist[-3:]))
            tick = m["tick"]
            mid_now = hist[-1][1]
            if anchor - lo >= max(L.cfg()["engines"]["E5"]["wick_ticks_min"] * tick, 0.01) \
                    and m["end_ts"] - now > 48 * 3600 and deployed <= s["sleeve_usd"] \
                    and lo + 0.5 * tick <= mid_now <= lo + 3 * tick:  # v2: confirmation print
                cd, _ = engines._cand("E5", m, "yes", tick, now, lo + tick, anchor,
                                      lo - 2 * tick, now + 48 * 3600,
                                      "intraday forced-flow wick, entered only after the "
                                      "first higher print, vs session anchor", 24)
                if cd:
                    bk = L.book(cd["token"])
                    if not engines.gates_live(cd, bk):
                        cd.update({"source": "forward", "status": "OPEN",
                                   "usd_size": s["cheap_leg_usd"],
                                   "id": L.bid_id("E5", cd["slug"], now)})
                        L.ledger_append(cd)
                        opened += 1
                        print(f"  OPEN E5 {cd['slug'][:44]} wick {lo:.3f}/{anchor:.3f}")

    # ---- close pass on every open forward bracket via snapshot marks ----
    for r in open_rows:
        hist = tail.get(r["token"]) or []
        px = hist[-1][1] if hist else None
        bid = hist[-1][2] if hist else None
        if px is None:
            if now > r["kill_ts"]:
                # Amendment 2 §2: never close a stale bracket at $0 silently.
                # Try live book, then gamma last-trade/bid; only if everything
                # is dark, fall back to the last confirmed mark (or entry) and
                # flag the row UNPRICED so grading can exclude it.
                mark, outcome = None, "STALE-DIED"
                try:
                    bk = L.book(r.get("token"))
                    if bk:
                        b, a = bk.get("bid"), bk.get("ask")
                        if b and a:
                            mark = (b + a) / 2
                        elif b:
                            mark = b
                        elif a:
                            mark = a
                except Exception:  # noqa: BLE001
                    pass
                if mark is None:
                    try:
                        mm = L.http_json(f"{L.GAMMA}/markets", {"slug": r.get("slug")})
                        m0 = (mm[0] if isinstance(mm, list) and mm else mm) or {}
                        for k in ("lastTradePrice", "bestBid", "bestAsk"):
                            v = m0.get(k)
                            if v:
                                mark = float(v)
                                break
                    except Exception:  # noqa: BLE001
                        pass
                if mark is None:
                    mark = r.get("mark_px") or r.get("entry")
                    outcome = "STALE-DIED-UNPRICED"
                r.update({"status": "CLOSED", "outcome": outcome, "close_ts": now,
                          "close_px": mark,
                          "pct": round((mark / r["entry"] - 1) * 100, 2),
                          "usd_pnl": round(r.get("usd_size", 50) * (mark / r["entry"] - 1), 2)})
                L.ledger_append(r)
                closed += 1
            continue
        if px >= r["target"]:
            r.update({"status": "CLOSED", "outcome": "TARGET", "close_ts": now,
                      "close_px": r["target"],
                      "pct": round((r["target"] / r["entry"] - 1) * 100, 2),
                      "usd_pnl": round(r.get("usd_size", 50) * (r["target"] / r["entry"] - 1), 2)})
            L.ledger_append(r)
            closed += 1
            print(f"  CLOSE {r['engine']} TARGET {r['slug'][:40]}")
        elif (bid is not None and bid <= r["kill"]) or px <= r["kill"]:
            r.update({"status": "CLOSED", "outcome": "KILLED", "close_ts": now,
                      "close_px": r["kill"],
                      "pct": round((r["kill"] / r["entry"] - 1) * 100, 2),
                      "usd_pnl": round(r.get("usd_size", 50) * (r["kill"] / r["entry"] - 1), 2)})
            L.ledger_append(r)
            closed += 1
            print(f"  CLOSE {r['engine']} KILLED {r['slug'][:40]}")
        elif now > r["kill_ts"]:
            r.update({"status": "CLOSED", "outcome": "EXPIRED", "close_ts": now,
                      "close_px": px,
                      "pct": round((px / r["entry"] - 1) * 100, 2),
                      "usd_pnl": round(r.get("usd_size", 50) * (px / r["entry"] - 1), 2)})
            L.ledger_append(r)
            closed += 1
            print(f"  CLOSE {r['engine']} EXPIRED {r['slug'][:40]} {r['pct']:+.2f}%")

    with open(os.path.join(HERE, "spot_prev.json"), "w") as f:
        json.dump(spots, f)
    d = {}
    if os.path.exists(LASTRUN):
        try:
            d = json.load(open(LASTRUN))
        except Exception:  # noqa: BLE001
            d = {}
    d["watch"] = now
    with open(LASTRUN, "w") as f:
        json.dump(d, f)
    print(f"[watch] tracked {len(ms)} legs, +{opened} open, -{closed} close")


if __name__ == "__main__":
    main()
