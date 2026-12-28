#!/usr/bin/env python3
"""Daily digest reporter for the movement (drift) paper sleeve.

  python3 report.py --slot morning     # ~06:45 UTC cron (07:45 Paris)
  python3 report.py --slot evening     # ~18:45 UTC cron (19:45 Paris)
  python3 report.py --slot now --no-send   # print only

Aggregates: retro priors, forward paper P&L, open brackets, engine unlock
verdicts, reject tallies, pipeline health. Email-only channel by owner choice."""
import json
import os
import sys
import time

import pmv_lib as L
from simulator import stats

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")
RETRO = os.path.join(OUT, "retro_results.json")

PEDAGOGY = {
    "E1": "Settlement grind: buying a decided favourite below 0.97 and selling into the "
          "grind — we never wait for redemption, so capital lands a day earlier.",
    "E2": "Quote-lag: the reference asset already moved; the stale book must catch up. "
          "We predict the tape, not the market.",
    "E3": "Pre-catalyst run-up: attention inflates longshots into dated events; we ride "
          "the inflation and sell BEFORE the catalyst, never through it.",
    "E4": "Hazard decay: constant-rate events bleed probability mechanically as the clock "
          "burns; the rising side grinds without needing any news.",
    "E5": "Wick snap-back: forced sellers sweep thin books; we buy after the sweep prints "
          "and get paid by the reversion to the stable anchor.",
    "E6": "Structural convergence: Dutch-book overrounds and barrier term-structure "
          "inversions are closed by arbitrage bots — we ride alongside them.",
    "E7a": "Leader accumulation: in shrinking multi-candidate fields (awards, nominations), "
           "every rival's collapse re-weights probability toward the leader; we sell the "
           "grind mid-path, never the finish.",
    "E7b": "Certainty hold: favourites in the 0.84-0.945 zone weeks from resolution tend to "
           "grind up (favourites are on average underpriced); statistical edge, so the "
           "kill-ladder discipline matters more than usual.",
    "P*": "Break-even hit-rate: a bracket gaining G% and dying at L% needs "
          "P* = L/(G+L) winners just to break even. Margin over P* is the whole edge.",
    "fill": "Touching a resting bid on paper does not mean it filled — queues need the "
            "price to print THROUGH the level. Conservative fills are our primary grade.",
}


def fmt_pct(x, d=2):
    return "—" if x is None else f"{x:+.{d}f}%"


def build(slot):
    st = L.ledger_latest_state()
    rows = list(st.values())
    fwd_open = [r for r in rows if r.get("status") == "OPEN" and r.get("source") == "forward"]
    lookback = 16 * 3600 if slot == "morning" else 12 * 3600
    since = L.now_ts() - lookback
    fwd_closed_recent = [r for r in rows if r.get("source") == "forward"
                         and r.get("status") == "CLOSED" and r.get("close_ts", 0) >= since]
    fwd_closed_all = [r for r in rows if r.get("source") == "forward"
                      and r.get("status") == "CLOSED"]
    retro = json.load(open(RETRO)) if os.path.exists(RETRO) else {}

    # rejects last 24h
    rej = {}
    rejf = L.REJECTS
    if os.path.exists(rejf):
        for ln in open(rejf):
            try:
                r = json.loads(ln)
            except Exception:  # noqa: BLE001
                continue
            if r.get("ts", 0) >= L.now_ts() - 86400:
                key = f"{r['engine']}: {r['gate']}"
                rej[key] = rej.get(key, 0) + 1

    fs = stats([dict(r, engine=r["engine"].split("mark")[0]) for r in fwd_closed_all])
    open_st = stats([{**r, "outcome": "OPEN"} for r in fwd_open])

    def verdict(eng):
        # E1/E2 retro are PROXIES only (rules-only gate / bar-resolution lag): they may
        # warn but never kill — the forward ledger holds the verdict.
        proxy = eng in ("E1", "E2")
        rf = retro.get(eng, {})
        n = (rf.get("n_filled") or 0) + (fs.get(eng, {}).get("filled") or 0)
        nf = fs.get(eng, {}).get("filled") or 0
        filled_fwd = fs.get(eng, {})
        hit = (filled_fwd.get("hit_rate") or 0) if nf else (rf.get("hit_target") or 0) / max(1, rf.get("n_filled") or 1)
        pstar = (filled_fwd.get("avg_pstar") or rf.get("avg_p_star") or 0.5)
        vpd = filled_fwd.get("port_vel_day") or rf.get("port_vel_day") or 0
        if nf >= 30 and hit >= pstar + 0.10 and vpd >= 1.0:
            return "READY — unlock $300 live cap"
        if nf >= 30 and hit < pstar:
            return "DEAD on forward evidence"
        if n >= 30 and hit < pstar and not proxy:
            return "DEAD (retro evidence)"
        if proxy and n >= 30 and hit < pstar:
            return f"retro warns; forward decides (fwd n={nf}/30)"
        return f"gathering data (n={n}/30)"

    eng_keys = ["E1", "E2", "E3", "E4", "E5", "E6", "E6b", "E7a", "E7b"]
    lines = []

    # ---- headline
    tot_usd = sum(r.get("usd_pnl", 0) for r in fwd_closed_all)
    rec = retro.get("E4", {}).get("usd", 0)
    # Amendment 2 §2 guard: >25% stale placeholders among closed -> grading paused
    _staled = sum(1 for r in fwd_closed_all
                  if str(r.get("outcome", "")).startswith("STALE-DIED"))
    _gnote = (f" ⚠ GRADING PAUSED (§2): {_staled}/{len(fwd_closed_all)} stale placeholders"
              if fwd_closed_all and _staled / len(fwd_closed_all) > 0.25 else "")
    head = (f"forward paper: {len(fwd_closed_all)} closed, {len(fwd_open)} open, "
            f"cum {tot_usd:+.2f} USD{_gnote}")

    # ---- engine table
    def trow(cells, hdr=False):
        tag = "th" if hdr else "td"
        return "<tr>" + "".join(f"<{tag}>{c}</{tag}>" for c in cells) + "</tr>"

    tbl = [trow(["Engine", "retro n / fill / hit / P* / %d", "fwd n / hit / %/day / $",
                 "verdict"], True)]
    plain_tbl = ["engine | retro(n,fill,hit,P*,%d) | fwd(n,hit,%/d,$) | verdict"]
    for e in eng_keys:
        rf = retro.get(e, {})
        ff = fs.get(e, {})
        rt = ("—" if not rf else
              f"{rf.get('n_filled', 0)}/{rf.get('fill_rate') or 0}/"
              f"{(rf.get('hit_target', 0) or 0)/(rf.get('n_filled') or 1):.0%}/"
              f"{rf.get('avg_p_star') or 0:.2f}/{fmt_pct(rf.get('port_vel_day'), 1)}")
        ft = ("—" if not ff else
              f"{ff.get('filled', 0)}/{ff.get('hit_rate') or 0:.0%}/"
              f"{fmt_pct(ff.get('port_vel_day'), 1)}/{ff.get('usd', 0):+.0f}$")
        vd = verdict(e)
        tbl.append(trow([e, rt, ft, vd]))
        plain_tbl.append(f"{e} | {rt} | {ft} | {vd}")

    # ---- recent closures
    closes_html = [trow(["engine", "market", "outcome", "pct", "%/day"], True)]
    closes_plain = ["engine | market | outcome | pct | %/day"]
    for r in sorted(fwd_closed_recent, key=lambda x: -x.get("close_ts", 0))[:14]:
        closes_html.append(trow([r["engine"], r["slug"][:44], r["outcome"],
                                 fmt_pct(r.get("pct")), fmt_pct(r.get("pct_day"), 1)]))
        closes_plain.append(f"{r['engine']} | {r['slug'][:44]} | {r['outcome']} | "
                            f"{fmt_pct(r.get('pct'))} | {fmt_pct(r.get('pct_day'), 1)}")

    # ---- open book
    open_html = [trow(["engine", "market", "side", "entry→tgt", "kill", "mark", "since"], True)]
    open_plain = ["engine | market | entry→tgt | kill | mark | age_h"]
    for r in sorted(fwd_open, key=lambda x: x["engine"]):
        age_h = (L.now_ts() - r["open_ts"]) / 3600
        mk = r.get("mark_px")
        open_html.append(trow([r["engine"], r["slug"][:40], r["side"],
                               f"{r['entry']:.3f}→{r['target']:.3f}", f"{r['kill']:.3f}",
                               f"{mk:.3f}" if mk else "—", f"{age_h:.0f}h"]))
        open_plain.append(f"{r['engine']} | {r['slug'][:40]} | {r['entry']:.3f}→"
                          f"{r['target']:.3f} | {r['kill']:.3f} | {mk or '—'} | {age_h:.0f}h")

    # ---- rejects
    rej_lines = sorted(rej.items(), key=lambda x: -x[1])[:10]
    rej_plain = [f"{k}: {v}" for k, v in rej_lines]
    rej_html = "".join(f"<li>{k} — {v}×</li>" for k, v in rej_lines)

    # ---- health
    lr = {}
    if os.path.exists(os.path.join(HERE, "last_run.json")):
        lr = json.load(open(os.path.join(HERE, "last_run.json")))
    snap_n = 0
    if os.path.exists(L.SNAPS):
        snap_n = sum(1 for _ in open(L.SNAPS))
    health = (f"last scan: {L.iso(lr.get('scan', 0))} | last watch: "
              f"{L.iso(lr.get('watch', 0))} | snapshot rows: {snap_n} | "
              f"ledger rows: {len(rows)}")

    lesson_key = list(PEDAGOGY)[(L.now_ts() // 86400) % len(PEDAGOGY)]
    lesson = f"{lesson_key}: {PEDAGOGY[lesson_key]}"

    subject = f"{L.cfg()['email']['subject_prefix']} {slot} — {head}"

    html = f"""<html><body style="font-family:Helvetica,Arial,sans-serif;font-size:13px;color:#222">
<h2 style="margin-bottom:2px">⚡ Polymarket movement sleeve — {slot} digest</h2>
<p style="color:#555">{head}<br>{L.iso(L.now_ts())} (UTC)</p>
<h3>Engine scoreboard <span style="font-weight:normal;color:#777">(retro = 30d replay,
conservative fills; fwd = live paper)</span></h3>
<table border="1" cellpadding="5" cellspacing="0" style="border-collapse:collapse;font-size:12px">
{''.join(tbl)}</table>
<h3>Closures since last digest ({len(fwd_closed_recent)})</h3>
<table border="1" cellpadding="5" cellspacing="0" style="border-collapse:collapse;font-size:12px">
{''.join(closes_html) if len(closes_html) > 1 else '<tr><td>none</td></tr>'}</table>
<h3>Open paper brackets ({len(fwd_open)})</h3>
<table border="1" cellpadding="5" cellspacing="0" style="border-collapse:collapse;font-size:12px">
{''.join(open_html) if len(open_html) > 1 else '<tr><td>none</td></tr>'}</table>
<h3>Top rejects (24h)</h3><ul>{rej_html or '<li>none</li>'}</ul>
<h3>Method corner</h3><p style="background:#f6f8fa;padding:8px;border-radius:6px">{lesson}</p>
<p style="color:#999;font-size:11px">{health}<br>
Paper-only engine: no orders are ever placed. Unlock rule: an engine earns live size
only at n≥30 filled brackets with hit-rate ≥ P*+10pts and ≥1%/day net.</p>
</body></html>"""

    plain_lines = [
        f"POLYMARKET MOVEMENT SLEEVE — {slot.upper()} DIGEST",
        L.iso(L.now_ts()) + " UTC", head, "",
        "ENGINE SCOREBOARD (retro | fwd | verdict)", *plain_tbl, "",
        f"CLOSURES SINCE LAST ({len(fwd_closed_recent)})", *closes_plain[1:], "",
        f"OPEN BRACKETS ({len(fwd_open)})", *open_plain[1:], "",
        "TOP REJECTS 24H", *(rej_plain or ["none"]), "",
        "METHOD CORNER", lesson, "", health,
    ]
    # owner ruling 2026-12-28: end-of-run outputs carry the LLM spend estimate (tokens rounded up
    # to the K, cost in cents, 'est.' labelled); omitted entirely when the run made no billable
    # calls. Surfaces on the digest email body (this sleeve reports by email — no TG digest exists).
    _sp = L.fmt_llm_spend()
    if _sp:
        plain_lines.extend([f"LLM SPEND (this run): {_sp}", ""])
    plain_lines.append("Paper-only: no real orders. Unlock: n>=30, hit >= P*+10pts, >=1%/day.")
    plain = "\n".join(plain_lines)
    return subject, html, plain


if __name__ == "__main__":
    slot = "morning"
    if "--slot" in sys.argv:
        slot = sys.argv[sys.argv.index("--slot") + 1]
    subject, html, plain = build(slot)
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "latest_digest.html"), "w") as f:
        f.write(html)
    print(plain)
    if "--no-send" not in sys.argv:
        ok = L.send_email(subject, html, plain)
        print("\nemail:", "sent" if ok else "FAILED (saved to out/)")
