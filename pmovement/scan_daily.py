#!/usr/bin/env python3
"""Forward paper-trading scan (run ~2x/day): opens brackets under the live book and
evaluates every open bracket against fresh tape. Places NO real orders — this is the
paper engine only.

  python3 scan_daily.py            full pass (open + evaluate)
  python3 scan_daily.py --eval     evaluate open brackets only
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


def _touch_lastrun(name):
    d = {}
    if os.path.exists(LASTRUN):
        try:
            d = json.load(open(LASTRUN))
        except Exception:  # noqa: BLE001
            d = {}
    d[name] = L.now_ts()
    with open(LASTRUN, "w") as f:
        json.dump(d, f)


def open_forward():
    st = L.ledger_latest_state()
    open_rows = [r for r in st.values() if r.get("status") == "OPEN"
                 and r.get("source") == "forward"]
    used_underlying = {}
    for r in open_rows:
        k = r["slug"].split("-")[0]
        used_underlying[r.get("event", r["slug"])] = used_underlying.get(r.get("event", r["slug"]), 0) + 1

    now = L.now_ts()
    ms = L.universe(max_markets=170)
    print(f"[scan] universe: {len(ms)} markets")
    s = L.cfg()["sizing"]
    opened, rejected = 0, 0

    def try_open(cand):
        nonlocal opened
        if not cand:
            return False
        if any(r["slug"] == cand["slug"] and r["engine"] == cand["engine"]
               and r["status"] == "OPEN" for r in open_rows):
            return False
        if cand["engine"] in ("E8", "E9"):
            # hold-to-resolution engines lock capital until the vote: cap concurrents
            mx = L.cfg()["engines"][cand["engine"]]["max_concurrent"]
            if sum(1 for r in open_rows if r["engine"] == cand["engine"]
                   and r["status"] == "OPEN") >= mx:
                L.rejects_append({"ts": now, "engine": cand["engine"], "slug": cand["slug"],
                                  "gate": f"{cand['engine']} concurrency cap"})
                return False
        # exit-side book gate
        bk = L.book(cand["token"])
        why = engines.gates_live(cand, bk)
        if why:
            L.rejects_append({"ts": now, "engine": cand["engine"], "slug": cand["slug"],
                              "gate": why})
            return False
        if used_underlying.get(cand.get("event", ""), 0) >= s["per_underlying_max"]:
            L.rejects_append({"ts": now, "engine": cand["engine"], "slug": cand["slug"],
                              "gate": "concentration cap"})
            return False
        if sum(x.get("tags", [""])[0] == (cand.get("tags") or [""])[0]
               for x in open_rows) >= s["per_theme_max"]:
            L.rejects_append({"ts": now, "engine": cand["engine"], "slug": cand["slug"],
                              "gate": "theme cap"})
            return False
        deployed = sum(r["usd_size"] for r in open_rows if r.get("usd_size"))
        usd = s["cheap_leg_usd"] if cand["entry"] < 0.10 else s["per_leg_usd"]
        if deployed + usd > s["sleeve_usd"]:
            L.rejects_append({"ts": now, "engine": cand["engine"], "slug": cand["slug"],
                              "gate": "sleeve cap"})
            return False
        if cand["engine"] == "E1":
            ok = engines.e1_llm_check(next(m for m in ms if m["slug"] == cand["slug"]),
                                      L.history(cand["token"], days=7, upto=now))
            if not ok:
                L.rejects_append({"ts": now, "engine": "E1", "slug": cand["slug"],
                                  "gate": "LLM: not DECIDED"})
                return False
            cand["llm_note"] = ok
        cand["source"] = "forward"
        cand["status"] = "OPEN"
        cand["usd_size"] = usd
        import zlib
        cand["id"] = f"F-{cand['engine']}-{zlib.crc32(cand['slug'].encode()) & 0xffffff:06x}-{now}"
        L.ledger_append(cand)
        open_rows.append(dict(cand, status="OPEN"))
        used_underlying[cand.get("event", "")] = used_underlying.get(cand.get("event", ""), 0) + 1
        opened += 1
        print(f"  OPEN {cand['engine']} {cand['slug'][:44]} side={cand['side']} "
              f"{cand['entry']:.3f}->{cand['target']:.3f} kill {cand['kill']:.3f}")
        return True

    # E6a needs grouped books first
    ev_groups = {}
    for m in ms:
        if m["neg_risk"]:
            ev_groups.setdefault(m["event"], []).append(m)
    e6a_cands = []
    for ev, legs in ev_groups.items():
        if len(legs) < 3:
            continue
        for l in legs[:6]:
            l["_bk"] = L.book(l["tokens"]["yes"])
            time.sleep(0.08)
        e6a_cands += [c for c, _ in engines.detect_E6a(legs, now)]
    for cand in e6a_cands[:3]:
        try_open(cand)

    # E7a forward: leader accumulation in >=4-leg neg-risk fields (leaderboards only,
    # not crypto price buckets)
    CRYPTO_TAGS = {"bitcoin", "ethereum", "solana", "xrp", "crypto", "dogecoin"}
    t7 = now - 7 * 86400
    for ev, legs in list(ev_groups.items())[:14]:
        if len(legs) < 4 or set(legs[0]["tags"]) & CRYPTO_TAGS:
            continue
        hm = {}
        for l in legs[:8]:
            h = L.history(l["tokens"]["yes"], days=8, upto=now)
            if len(h) >= 200:
                hm[l["slug"]] = (l, h)
        if len(hm) < 4:
            continue
        ordered = sorted(hm.values(), key=lambda x: -x[1][-1][1])
        (lm, lh) = ordered[0]
        second = ordered[1][1][-1][1]
        mass_now = sum(h[-1][1] for _, h in hm.values())
        p7 = [next((p for tt, p in reversed(h) if tt <= t7), None) for _, h in hm.values()]
        mass_7d = sum(p for p in p7 if p is not None) if all(p7) else mass_now
        cd, _ = engines.detect_E7a(lm, lh, now, {}, second, max(0.0, mass_7d - mass_now))
        if cd:
            try_open(cd)

    llm_calls = 0
    for i, m in enumerate(ms):
        hist = L.history(m["tokens"]["yes"], days=8, upto=now)
        if len(hist) < 60:
            continue
        for eng in ("E4", "E5"):
            for side in ("yes", "no"):
                cd, rj = getattr(engines, f"detect_{eng}")(m, hist, now, {}, side=side)
                if cd:
                    try_open(cd)
                elif rj and ("band" in rj or "wick" in rj):
                    rejected += 1
        for eng in ("E3", "E7b", "E8"):
            cd, _ = getattr(engines, f"detect_{eng}")(m, hist, now, {})
            if cd:
                try_open(cd)
        # E9 taker favourite band: tape prefilter first, only then fetch the book
        e9 = L.cfg()["engines"]["E9"]
        if (e9["px_lo"] - 0.02 <= hist[-1][1] <= e9["px_hi"] + 0.02
                and e9["end_h_lo"] * 3600 <= m["end_ts"] - now <= e9["end_h_hi"] * 3600):
            cd, _ = engines.detect_E9(m, hist, now, {"yes": L.book(m["tokens"]["yes"])})
            if cd:
                try_open(cd)
        cd, _ = engines.detect_E1(m, hist, now, {})
        if cd and llm_calls < L.cfg()["llm"]["max_calls"] and L.cfg()["llm"]["enabled"]:
            llm_calls += 1
            try_open(cd)
        elif cd:
            L.rejects_append({"ts": now, "engine": "E1", "slug": m["slug"],
                              "gate": "llm budget"})
        if i % 25 == 0:
            print(f"  cand pass {i}/{len(ms)}")
            sys.stdout.flush()

    # E6b term-structure
    for m_s, m_l in engines.e6_pairs(ms):
        if m_l["slug"] == m_s["slug"]:
            continue
        hl = L.history(m_l["tokens"]["yes"], days=3, upto=now)
        hs = L.history(m_s["tokens"]["yes"], days=3, upto=now)
        if hl and hs:
            cd, _ = engines.detect_E6b(m_s, m_l, hs[-1][1], hl[-1][1], now)
            if cd:
                try_open(cd)
    print(f"[scan] opened {opened} new brackets")


def evaluate_open():
    st = L.ledger_latest_state()
    open_rows = [r for r in st.values() if r.get("status") == "OPEN"
                 and r.get("source") == "forward"]
    now = L.now_ts()
    closed = 0
    for r in open_rows:
        span_d = max(4, (now - r["open_ts"]) / 86400 + 1)
        h = L.history(r["token"], days=span_d, upto=now)
        series = [(t, p) for t, p in h if t >= r["open_ts"]]
        res = simulate(r, series, "conservative", r["tick"])
        mark = series[-1][1] if series else None
        if res["outcome"] == "NO_FILL":
            if now > r["kill_ts"]:
                r.update({"status": "CLOSED", "outcome": "UNFILLED_DIED",
                          "pct": 0, "pct_day": 0, "usd_pnl": 0,
                          "close_ts": now, "close_px": mark})
                L.ledger_append(r)
                closed += 1
            else:
                r["mark_px"] = mark
        elif res["outcome"] == "EXPIRED":
            r.update({"status": "CLOSED", "outcome": "EXPIRED", **{
                k: res[k] for k in ("pct", "pct_day", "close_ts", "close_px", "fill_ts")},
                "usd_pnl": round(r["usd_size"] * res["pct"] / 100, 2)})
            L.ledger_append(r)
            closed += 1
        elif res["outcome"] in ("TARGET", "KILLED"):
            r.update({"status": "CLOSED", **{
                k: res[k] for k in ("outcome", "pct", "pct_day", "close_ts", "close_px",
                                    "fill_ts", "mfe_c", "mae_c", "hours")},
                "usd_pnl": round(r["usd_size"] * res["pct"] / 100, 2)})
            L.ledger_append(r)
            closed += 1
            print(f"  CLOSE {r['engine']} {r['outcome']} {r['pct']:+.2f}% "
                  f"({r['pct_day']:+.1f}%/d) {r['slug'][:40]}")
        else:
            r["mark_px"] = mark
            if res.get("fill_ts"):
                r["fill_ts"] = res["fill_ts"]
        # marks cache for the report even if still open
        if mark is not None and r["status"] == "OPEN":
            r.setdefault("marks", []).append([now, mark])
            r["marks"] = r["marks"][-8:]
            L.ledger_append(dict(r, status="OPEN", event_type="mark"))
    print(f"[eval] closed {closed} of {len(open_rows)} open")
    _touch_lastrun("scan")


if __name__ == "__main__":
    if "--eval" not in sys.argv:
        open_forward()
    evaluate_open()
