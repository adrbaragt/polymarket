#!/usr/bin/env python3
"""Retro-simulation: replay ~30 days of 5-minute price history through the exact
same detectors and bracket-simulator the forward paper trader will use.

Usage:  python3 retro_sim.py [--markets 320] [--days 27]
Writes: out/retro_results.json  +  closes into brackets.jsonl (source="retro")

Graded under two fill models per bracket:
  conservative (primary): bid at E fills only if tape prints <= E - tick
  touch      (sensitivity): fills on print <= E
The gap between the two = the queue-luck premium we must not lie to ourselves about.

Notes:
  E1 retro uses RULES ONLY (no LLM DECIDED gate) -> optimistic bias, label it.
  E6a (Dutch overround) needs historical books -> forward-only, skipped here.
  E2 retro approximates with Binance 5m klines as the reference feed."""
import bisect
import json
import os
import sys
import time

import engines
import pmv_lib as L
from simulator import simulate

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")


def clean_hist(hist):
    """drop pinned post-resolution tail (px 0.0/1.0) and pre-listing zeros."""
    cut = len(hist)
    for i in range(len(hist) - 1, max(-1, len(hist) - 30), -1):
        if hist[i][1] <= 0.001 or hist[i][1] >= 0.999:
            cut = i
        else:
            break
    hist = hist[:cut] if cut else hist
    return [(t, p) for t, p in hist if p > 0.0005]


def main():
    sys.argv  # noqa
    days = 27
    cap = 320
    if "--markets" in sys.argv:
        cap = int(sys.argv[sys.argv.index("--markets") + 1])
    if "--days" in sys.argv:
        days = int(sys.argv[sys.argv.index("--days") + 1])

    t_end = L.now_ts() - 2 * 3600
    t_start = t_end - days * 86400
    step = int(L.cfg()["retro"]["sweep_step_h"]) * 3600

    print(f"[retro] universe fetch…")
    ms = L.universe(max_markets=cap * 2)
    ms = [m for m in ms if m["end_ts"] and m["end_ts"] > t_start + 86400][:cap]
    print(f"[retro] {len(ms)} markets, history fetch ({days}d @ 5min)…")

    hists = {}
    for i, m in enumerate(ms):
        h = clean_hist(L.history(m["tokens"]["yes"], days=days + 3, upto=t_end + 7200))
        if len(h) >= 600:
            hists[m["slug"]] = h
        if i % 40 == 0:
            print(f"  hist {i}/{len(ms)}")
            sys.stdout.flush()
        time.sleep(0.1)

    kls = {}
    for sym in L.cfg()["retro"]["crypto_symbols"].values():
        kls[sym] = L.klines(sym, "5m", days=days + 2)
        print(f"  klines {sym}: {len(kls[sym])} pts")

    # market views keyed by slug + index arrays for sweep
    by_slug = {m["slug"]: m for m in ms if m["slug"] in hists}
    slug_lists = {s: ([t for t, _ in h], [p for _, p in h]) for s, (h) in
                  ((s, hists[s]) for s in by_slug)}

    brackets = []   # rows for ledger
    rejects = {}
    open_until = {}  # (slug,engine) -> close_ts to avoid overlapping retro brackets

    def slice_to(slug, t0, t1):
        ts, pxs = slug_lists[slug]
        a = bisect.bisect_left(ts, t0)
        b = bisect.bisect_right(ts, t1)
        return list(zip(ts[a:b], pxs[a:b]))

    def record(cand, hist_after_t, m):
        view_end = min(cand["kill_ts"] + 3600, t_end + 3 * 86400)
        series_c = [(t, (p if cand["side"] == "yes" else 1 - p))
                    for t, p in hist_after_t if t >= cand["open_ts"] - 1]
        res = simulate(cand, series_c, "conservative", cand["tick"])
        if res["outcome"] == "ALIVE":  # data ends before bracket clock: close at final mark
            px_end = res.get("mark_px") or cand["entry"]
            hours = max(0.5, (t_end - res["fill_ts"]) / 3600)
            pct = (px_end / cand["entry"] - 1) * 100
            res = dict(res, outcome="EXPIRED", close_ts=t_end, close_px=px_end,
                       pct=round(pct, 2), pct_day=round(pct / hours * 24, 2),
                       hours=round(hours, 1))
        res_t = simulate(cand, series_c, "touch", cand["tick"]) if res["outcome"] == "NO_FILL" else None
        usd = min(L.cfg()["sizing"]["per_leg_usd"],
                  L.cfg()["sizing"]["cheap_leg_usd"] if cand["entry"] < 0.10 else 50)
        row = dict(cand)
        row.update({"source": "retro", "usd_size": usd,
                    "status": "CLOSED" if res["outcome"] != "NO_FILL" else "NO_FILL",
                    "outcome": res["outcome"],
                    "fill_ts": res.get("fill_ts"), "close_ts": res.get("close_ts"),
                    "pct": res.get("pct"), "pct_day": res.get("pct_day"),
                    "hours": res.get("hours"), "mfe_c": res.get("mfe_c"),
                    "mae_c": res.get("mae_c"), "close_px": res.get("close_px"),
                    "usd_pnl": round(usd * res.get("pct", 0) / 100, 2) if res["outcome"] != "NO_FILL" else 0})
        if res["outcome"] == "NO_FILL" and res_t and res_t.get("pct") is not None:
            row["touch_only"] = {"outcome": res_t["outcome"], "pct": res_t["pct"],
                                 "pct_day": res_t.get("pct_day")}
        brackets.append(row)
        open_until[(cand["slug"], cand["engine"])] = res.get("close_ts") or cand["kill_ts"]

    print(f"[retro] sweep {len(by_slug)} markets x "
          f"{(t_end - t_start) // step:.0f} points…")

    # E7a needs the FIELD view: mutually-exclusive neg-risk events only (threshold
    # ladders are nested, not competitive — dominance math would be meaningless)
    fields = {}
    for slug, m in by_slug.items():
        if m["neg_risk"] and not (set(m["tags"]) & {"bitcoin", "ethereum", "solana", "xrp",
                                                    "crypto", "dogecoin", "solana-price"}):
            fields.setdefault(m["event"], []).append(slug)
    fields = {k: v for k, v in fields.items() if len(v) >= 4}
    print(f"[retro] E7a fields (>=4 listed legs): {len(fields)}")

    def px_at(slug, t0):
        ts, pxs = slug_lists[slug]
        i = bisect.bisect_right(ts, t0) - 1
        return pxs[i] if i >= 0 else None

    t = t_start
    while t <= t_end:
        for slug, m in by_slug.items():
            ts, pxs = slug_lists[slug]
            i = bisect.bisect_right(ts, t) - 1
            if i < 120:
                continue
            hist_view = list(zip(ts[max(0, i - 2016):i + 1], pxs[max(0, i - 2016):i + 1]))
            hist_fut = list(zip(ts[i + 1:], pxs[i + 1:]))
            if not hist_fut:
                continue
            cands = []
            for eng in ("E4", "E5"):
                for side in ("yes", "no"):
                    cd, rj = getattr(engines, f"detect_{eng}")(
                        m, hist_view, t, {}, side=side)
                    if cd is None:
                        rejects[f"{eng}:{rj.split()[0]}"] = rejects.get(f"{eng}:{rj.split()[0]}", 0) + 1
                    else:
                        cands.append(cd)
            for eng in ("E1", "E3", "E7b"):
                cd, rj = getattr(engines, f"detect_{eng}")(m, hist_view, t, {})
                if cd is None:
                    rejects[f"{eng}:{rj.split()[0]}"] = rejects.get(f"{eng}:{rj.split()[0]}", 0) + 1
                else:
                    cands.append(cd)
            # E2 retro via reference klines
            if m.get("strike"):
                sym = engines._sym_of(m, L.cfg()["engines"]["E2"])
                kl = kls.get(sym) or []
                kts = [t0 for t0, _ in kl]
                k = bisect.bisect_right(kts, t) - 1
                if k >= 6:
                    spot_now, spot_prev = kl[k][1], kl[k - 6][1]
                    cd, rj = engines.detect_E2(m, hist_view, t, {},
                                               spot_now, spot_prev)
                    if cd is None:
                        rejects[f"E2:{(rj or '?').split()[0]}"] = rejects.get(f"E2:{(rj or '?').split()[0]}", 0) + 1
                    elif cd:
                        cands.append(cd)
            for cd in cands:
                key = (cd["slug"], cd["engine"])
                if key in open_until and t < open_until[key]:
                    rejects[f"{cd['engine']}:busy"] = rejects.get(f"{cd['engine']}:busy", 0) + 1
                    continue
                record(cd, hist_fut, m)

        # E7a — leader accumulation across mutually-exclusive fields
        for ev, slugs in fields.items():
            px_now = {s: px_at(s, t) for s in slugs}
            live = {s: p for s, p in px_now.items() if p is not None}
            if len(live) < 4:
                continue
            ordered = sorted(live.items(), key=lambda x: -x[1])
            leader_slug, lpx = ordered[0]
            second = ordered[1][1]
            t7 = t - 7 * 86400
            px_7d = {s: px_at(s, t7) for s in live}
            mass_now = sum(live.values())
            mass_7d = sum(p for p in px_7d.values() if p is not None)
            drop = mass_7d - mass_now if len([p for p in px_7d.values() if p]) >= 4 else 0
            m = by_slug[leader_slug]
            ts, pxs = slug_lists[leader_slug]
            i = bisect.bisect_right(ts, t) - 1
            hv = list(zip(ts[max(0, i - 2016):i + 1], pxs[max(0, i - 2016):i + 1]))
            hf = list(zip(ts[i + 1:], pxs[i + 1:]))
            if not hf or len(hv) < 200:
                continue
            cd, rj = engines.detect_E7a(m, hv, t, {},
                                        second_px=second, rival_drop=max(0.0, drop))
            if cd is None:
                rejects[f"E7a:{(rj or '?').split()[0]}"] = rejects.get(f"E7a:{(rj or '?').split()[0]}", 0) + 1
                continue
            key = (cd["slug"], "E7a")
            if key in open_until and t < open_until[key]:
                continue
            record(cd, hf, m)
        t += step
        sys.stdout.write(".")
        sys.stdout.flush()
    print("\n[retro] simulation done:", len(brackets), "brackets")

    # E6b retro: term-structure pairs
    pairs = engines.e6_pairs(list(by_slug.values()))
    n6 = 0
    for m_s, m_l in pairs:
        if m_s["slug"] not in slug_lists or m_l["slug"] not in slug_lists:
            continue
        ts_s, px_s = slug_lists[m_s["slug"]]
        ts_l, px_l = slug_lists[m_l["slug"]]
        tt = [t0 for t0 in range(t_start, t_end, 6 * 3600)]
        for t in tt:
            i1 = bisect.bisect_right(ts_l, t) - 1
            i2 = bisect.bisect_right(ts_s, t) - 1
            if i1 < 60 or i2 < 60:
                continue
            cd, _ = engines.detect_E6b(m_s, m_l, px_s[i2], px_l[i1], t)
            if not cd:
                continue
            key = (cd["slug"], "E6b")
            if key in open_until and t < open_until[key]:
                continue
            fut = list(zip(ts_l[i1 + 1:], px_l[i1 + 1:]))
            if fut:
                record(cd, fut, m_l)
                n6 += 1
    print(f"[retro] E6b pairs: {len(pairs)} found, {n6} brackets")

    # persist
    os.makedirs(OUT, exist_ok=True)
    from simulator import stats
    prim = [b for b in brackets]
    res = {"generated_ts": L.now_ts(), "days": days, "markets": len(by_slug),
           "reject_reasons": rejects}
    for eng in ("E1", "E2", "E3", "E4", "E5", "E6b", "E7a", "E7b"):
        rows = [b for b in prim if b["engine"] == eng]
        filled = [b for b in rows if b["status"] == "CLOSED"]
        touch_only = []
        st = stats(filled)
        by_side = {}
        for side in ("yes", "no"):
            fs = [b for b in filled if b["side"] == side]
            if fs:
                by_side[side] = {
                    "n": len(fs),
                    "hit": round(sum(1 for b in fs if b["outcome"] == "TARGET") / len(fs), 2),
                    "pct_day": round(sum(b["pct_day"] for b in fs) / len(fs), 2)}
        # portfolio velocity: USD profit per dollar-day actually deployed
        # (the honest speedometer; per-bracket averages get hijacked by fast kills)
        cap_days = sum(max(0.2, b.get("hours", 1)) / 24 * b.get("usd_size", 50)
                       for b in filled)
        port = (sum(b.get("usd_pnl", 0) for b in filled) / cap_days * 100) if cap_days else None
        res[eng] = {
            "n_brackets": len(rows), "n_filled": len(filled),
            "fill_rate": round(len(filled) / len(rows), 2) if rows else None,
            "queue_only": len([b for b in rows if b.get("touch_only")]),
            "hit_target": sum(1 for b in filled if b["outcome"] == "TARGET"),
            "hit_kill": sum(1 for b in filled if b["outcome"] == "KILLED"),
            "expired": sum(1 for b in filled if b["outcome"] == "EXPIRED"),
            "avg_pct": round(sum(b["pct"] for b in filled) / len(filled), 2) if filled else None,
            "avg_p_star": round(sum(b["p_star"] for b in filled) / len(filled), 3) if filled else None,
            "usd": round(sum(b["usd_pnl"] for b in filled), 2),
            "port_vel_day": round(port, 2) if port is not None else None,
            "avg_hold_h": round(sum(max(0.2, b.get("hours", 0)) for b in filled) / len(filled), 1) if filled else None,
            "by_side": by_side,
        }
    with open(os.path.join(OUT, "retro_results.json"), "w") as f:
        json.dump(res, f, indent=1)
    # append ledger (skip if already present for idempotent reruns: use run tag)
    run_tag = f"r{L.now_ts()}"
    import zlib
    for b in prim:
        b["id"] = (f"{run_tag}-{b['engine']}-"
                   f"{zlib.crc32(b['slug'].encode()) & 0xffffff:06x}-{b['open_ts']}")
        L.ledger_append(b)
    print(json.dumps({k: v for k, v in res.items() if k.startswith("E")}, indent=1))
    print("[retro] results -> out/retro_results.json; ledger appended.")


if __name__ == "__main__":
    main()
