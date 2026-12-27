#!/usr/bin/env python3
"""compounding_audit.py — weekly compounding audit (owner green-light 2026-12-27 ~20:0xZ,
"Ok do it", in response to the proposal: wire a weekly artifact where realized pace vs.
projection rows gets measured row-by-row, so the exponential is falsified or confirmed on
schedule rather than on faith).

WHAT IT DOES (read-only on the book; writes only its own artifacts):
  1. Rebuilds the flow-subtracted PnL-since-inception series EXACTLY as gen_portfolio_chart.py
     does: pnl(t) = Equity(t) - seed - NetExternalFlows(seed->t), flows from flows_ledger.json
     (deposits[1:] + withdrawals; yield income stays P&L — same basis, no second truth).
  2. Measures realized paces: trailing 7-day and 14-day $/day and %/day-of-equity, plus the
     post-largest-deposit era rate (flagged PROVISIONAL while its sample < 3 days).
  3. Runs the §9 regime test off realized_tracker_state.json: banked-cumulative share of
     (banked + open-unrealized) growth. Decision rule printed into the MD:
        >= 60%  -> edge-leaning confirmed (settlements converting marks to cash)
        30-60%  -> mixed / watch
        <  30%  -> REGIME WARNING (marks outrunning banked dollars = unproven edge)
  4. Projects forward rows (30/91/182/365 d) from CURRENT equity at three rate anchors:
       LULL    0.25 %/day   (supply-bound floor: zero-candidate nights like 2026-12-27)
       CENTRAL self-calibrating = (trailing 7-day $/day) / current equity, recomputed weekly
       HOT     era rate (only shown once the era sample >= 3 days)
  5. Falsification signal vs. LAST audit row: predicts what equity should be today under the
     previous audit's central trajectory (S_prev*(1+r_prev)^days) and reports the gap —
     on/under/over track. Week 1 has no predecessor: marks BASELINE ESTABLISHED.
  6. Appends one row to out/compounding_audit.csv and refreshes out/compounding_audit.md
     (methodology + decision rules + latest snapshot). Sends a compact TG digest unless
     --no-tg. Cron: Monday 09:33 UTC (weekly; Monday chosen so the weekend settlement wave
     has processed before measurement).

UNITS CONVENTION (this file is strict about it): rates are FRACTIONS per day internally
(0.00531 = 0.531 %/day); every *_pct_* display/storage field is PER-DAY PERCENT. Mixing them
was the one real bug caught in pre-first-run review — kept documented here so future edits
do not reintroduce it.

House conventions honored: stdlib-only, deterministic, idempotent MD refresh, CSV append keyed
by audit timestamp. No secrets touched; no book mutation; TG failure is non-fatal; missing
tracker state degrades the regime fields to blank rather than crashing the week's row.
"""
import csv, json, os, sys, math, datetime as dt

HERE = os.path.dirname(os.path.abspath(__file__))
CSV_PATH = os.path.join(HERE, "portfolio_hourly.csv")
LEDGER_PATH = os.path.join(HERE, "flows_ledger.json")
TRACKER_PATH = os.path.join(HERE, "out", "realized_tracker_state.json")
TRACKER_CSV = os.path.join(HERE, "out", "realized_tracker.csv")   # history series lives HERE (state json carries only cum+snapshot; schema probed 2026-12-27)
OUT_CSV = os.path.join(HERE, "out", "compounding_audit.csv")
OUT_MD = os.path.join(HERE, "out", "compounding_audit.md")
LULL_RATE_FRAC = 0.0025     # documented supply-bound floor anchor
ERA_MIN_DAYS = 3.0          # hot-era row suppressed until the era sample earns it

def _pt(s):
    for f in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%MZ"):
        try:
            return dt.datetime.strptime(s, f).replace(tzinfo=dt.timezone.utc)
        except ValueError:
            continue
    raise ValueError(f"unparseable timestamp: {s}")

def load_series():
    rows = list(csv.DictReader(open(CSV_PATH)))
    ts = [_pt(r["ts_utc"]) for r in rows]
    tot = [float(r["total_current_usdc"]) for r in rows]
    led = json.load(open(LEDGER_PATH))
    dep = led.get("deposits", [])
    seed = float(dep[0]["amount"]) if dep else 99.09
    flows = [(_pt(e["ts"]), float(e["amount"])) for e in dep[1:]]
    flows += [(_pt(e["ts"]), -float(e["amount"])) for e in led.get("withdrawals", [])]
    flows.sort()
    def pnl(i):
        cf = sum(a for d, a in flows if ts[i] >= d)
        return tot[i] - seed - cf
    return ts, tot, pnl, seed, flows

def window_pace(ts, tot, pnl, last, days):
    tgt = ts[last] - dt.timedelta(days=days)
    idx = [k for k in range(len(ts)) if ts[k] <= tgt]
    if not idx:
        return None
    i = max(idx)
    el = (ts[last] - ts[i]).total_seconds() / 86400.0
    if el <= 0:
        return None
    dpnl = pnl(last) - pnl(i)
    return dict(days=el, d_pnl=dpnl, usd_day=dpnl / el,
                frac_day=(dpnl / el) / tot[i])   # fraction of START-equity per day

def tracker_regime():
    """§9 regime test. History lives in out/realized_tracker.csv (status_report.py maintains
    it every regeneration); the state json holds only cumulative_banked + a snapshot dict."""
    try:
        with open(TRACKER_CSV) as fh:
            hist = list(csv.DictReader(fh))
    except Exception:
        return None
    if not hist:
        return None
    b = hist[-1]
    a = hist[-2] if len(hist) >= 2 else hist[-1]
    cum = float(b["cumulative_banked"])
    unreal = float(b["open_unrealized"])
    bd = float(b["banked_delta"])
    ud = unreal - float(a["open_unrealized"])
    share = cum / (cum + unreal) * 100.0 if (cum + unreal) > 0 else None
    verdict = ("edge-leaning CONFIRMED" if share is not None and share >= 60 else
               "mixed / watch" if share is not None and share >= 30 else
               "REGIME WARNING (marks outrunning banked)")
    return dict(cum=cum, unreal=unreal, banked_delta_period=bd,
                unreal_delta_period=ud, share=share, verdict=verdict, n_hist=len(hist))

def main(no_tg=False):
    now = dt.datetime.now(dt.timezone.utc)
    ts, tot, pnl, seed, flows = load_series()
    last = len(ts) - 1
    eq = tot[last]; pn = pnl(last)
    w7 = window_pace(ts, tot, pnl, last, 7)
    w14 = window_pace(ts, tot, pnl, last, 14)
    if w7 is None:
        print("insufficient history for a 7-day window — audit skipped"); return 1
    central_frac = w7["usd_day"] / eq                 # fraction/day, self-calibrating
    central_pct = central_frac * 100.0                # percent/day for display+storage
    big_dep = max(flows, key=lambda f: f[1]) if flows else (None, 0.0)
    cands = [k for k in range(len(ts)) if big_dep[0] and ts[k] > big_dep[0]]
    era = None
    if cands:
        era_i = min(cands)
        ed = (ts[last] - ts[era_i]).total_seconds() / 86400.0
        if ed > 0:
            avg_eq = sum(tot[era_i:last + 1]) / len(tot[era_i:last + 1])
            era_frac = ((pnl(last) - pnl(era_i)) / ed) / avg_eq
            era = dict(days=ed, usd_day=(pnl(last) - pnl(era_i)) / ed,
                       pct_day=era_frac * 100.0, frac_day=era_frac,
                       provisional=ed < ERA_MIN_DAYS)
    reg = tracker_regime()

    anchors = {"lull 0.25 %/d": LULL_RATE_FRAC, "central": central_frac}
    if era and not era["provisional"]:
        anchors["hot era"] = max(era["frac_day"], central_frac)
    fwd = {name: {d: eq * (1 + r) ** d for d in (30, 91, 182, 365)} for name, r in anchors.items()}
    dbl = math.log(2) / math.log(1 + central_frac) if central_frac > 0 else None

    prev = None
    if os.path.exists(OUT_CSV):
        try:
            with open(OUT_CSV) as fh:
                rows_a = list(csv.DictReader(fh))
            if rows_a:
                prev = rows_a[-1]
        except Exception:
            prev = None
    vs_pred = None
    if prev:
        try:
            s0 = float(prev["equity_usd"]); r0 = float(prev["central_pct_day"]) / 100.0
            dnow = (now - _pt(prev["audit_ts"])).total_seconds() / 86400.0
            pred = s0 * (1 + r0) ** dnow
            vs_pred = (eq - pred) / pred * 100.0 if pred > 0 else None
        except Exception:
            vs_pred = None

    n_audits = (sum(1 for _ in open(OUT_CSV)) - 1) if os.path.exists(OUT_CSV) else 0   # minus header row
    row = {
        "audit_ts": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "audit_n": n_audits + 1,
        "equity_usd": round(eq, 2),
        "pnl_since_seed": round(pn, 2),
        "pace7_usd_day": round(w7["usd_day"], 2),
        "pace7_pct_day": round(w7["frac_day"] * 100.0, 3),
        "pace14_usd_day": round(w14["usd_day"], 2) if w14 else "",
        "era_pct_day": round(era["pct_day"], 3) if era else "",
        "era_provisional": bool(era and era["provisional"]),
        "banked_cum": reg["cum"] if reg else "",
        "banked_share_pct": round(reg["share"], 1) if reg and reg["share"] is not None else "",
        "regime_verdict": reg["verdict"] if reg else "",
        "central_pct_day": round(central_pct, 3),
        "doubling_days": round(dbl, 0) if dbl else "",
        "fwd30_central": round(fwd["central"][30], 0),
        "fwd91_central": round(fwd["central"][91], 0),
        "fwd182_central": round(fwd["central"][182], 0),
        "fwd365_central": round(fwd["central"][365], 0),
        "vs_prev_pred_pct": round(vs_pred, 2) if vs_pred is not None else "",
    }
    os.makedirs(os.path.dirname(OUT_CSV), exist_ok=True)
    new_file = not os.path.exists(OUT_CSV)
    with open(OUT_CSV, "a", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(row.keys()))
        if new_file:
            w.writeheader()
        w.writerow(row)

    L = []
    L.append("# Compounding audit — weekly realized-pace vs projection")
    L.append("")
    L.append(f"_Latest: audit #{row['audit_n']} @ {row['audit_ts']} · generator: compounding_audit.py · cron Mon 09:33 UTC._")
    L.append("")
    L.append("**Method:** pnl basis identical to panel 3 (Equity − seed − net external flows).")
    L.append("Rate anchors: LULL 0.25 %/d fixed floor · CENTRAL self-calibrating = trailing 7-day $/day ÷ current equity ·")
    L.append("HOT = post-largest-deposit era rate (shown only once the era sample ≥ 3 days).")
    L.append("")
    L.append("**Decision rules (the falsification apparatus):**")
    L.append("- vs-prev-track: under −10 % vs the previous audit's central trajectory two weeks running ⇒ central row DEAD; re-anchor down.")
    L.append("- §9 regime test (banked share of banked+unrealized growth): ≥60 % edge-leaning confirmed · 30–60 % mixed · <30 % REGIME WARNING.")
    L.append("- Any single-week drawdown > $500 halts extrapolation claims until two clean weeks post it (tail-interruption rule).")
    L.append("")
    L.append("## Latest snapshot")
    L.append("")
    L.append("| metric | value |")
    L.append("|---|---|")
    L.append(f"| Equity (now) | ${eq:,.2f} |")
    L.append(f"| PnL since inception | ${pn:+,.2f} |")
    L.append(f"| 7-day pace | ${w7['usd_day']:,.2f}/day ({w7['frac_day']*100:.3f} %/d of start equity) |")
    if w14:
        L.append(f"| 14-day pace | ${w14['usd_day']:,.2f}/day |")
    if era:
        tag = " (PROVISIONAL, sample <3 d)" if era["provisional"] else ""
        L.append(f"| Post-deposit era rate | ${era['usd_day']:,.2f}/day = {era['pct_day']:.3f} %/d{tag} |")
    if dbl:
        L.append(f"| Central rate (self-calibrating) | {central_pct:.3f} %/day · doubling ~{dbl:.0f} d |")
    else:
        L.append("| Central rate | n/a |")
    if reg and reg["share"] is not None:
        L.append(f"| §9 regime test | banked ${reg['cum']:,.2f} = {reg['share']:.1f} % of (banked+unrealized) growth → **{reg['verdict']}** |")
    if vs_pred is not None:
        verdict = "OVER track" if vs_pred > 2 else ("ON track" if vs_pred >= -10 else "**UNDER track**")
        L.append(f"| Vs previous audit's central trajectory | {vs_pred:+.2f} % → {verdict} |")
    else:
        L.append("| Vs previous audit | BASELINE ESTABLISHED (first row; comparisons start next week) |")
    L.append("")
    L.append("## Forward projection rows (from current equity)")
    L.append("")
    L.append("| anchor | 30 d | 91 d | 182 d | 365 d |")
    L.append("|---|---|---|---|---|")
    for name, r in fwd.items():
        L.append(f"| {name} | ${r[30]:,.0f} | ${r[91]:,.0f} | ${r[182]:,.0f} | ${r[365]:,.0f} |")
    L.append("")
    L.append("## History")
    L.append("")
    L.append("Full series: `out/compounding_audit.csv` (one row per audit; this MD always mirrors the latest).")
    L.append("")
    L.append("_Read-only on the book. Generated by compounding_audit.py — reruns idempotent._")
    open(OUT_MD, "w").write("\n".join(L) + "\n")

    if not no_tg:
        try:
            sys.path.insert(0, "/home/hermes/.local/lib/python3.12/site-packages")
            import importlib.util
            spec = importlib.util.spec_from_file_location("rp", os.path.join(HERE, "rewards_pilot.py"))
            rp = importlib.util.module_from_spec(spec); spec.loader.exec_module(rp)
            msg = (f"📈 Compounding audit #{row['audit_n']}: equity ${eq:,.0f} · 7d pace ${w7['usd_day']:,.2f}/d "
                   f"({w7['frac_day']*100:.2f}%/d) · central fwd-91d ${fwd['central'][91]:,.0f}"
                   + (f" · §9 regime {reg['share']:.0f}% share: {reg['verdict'].split(' (')[0]}" if reg and reg["share"] is not None else "")
                   + (f" · vs-prev {vs_pred:+.1f}%" if vs_pred is not None else " · baseline row"))
            rp.telegram(msg)
            print("[tg] digest sent")
        except Exception as e:
            print(f"[tg] failed (non-fatal): {str(e)[:100]}")
    print(f"[audit #{row['audit_n']}] equity ${eq:,.2f} | pace7 ${w7['usd_day']:,.2f}/d | "
          f"central {central_pct:.3f}%/d | fwd91 ${fwd['central'][91]:,.0f} | "
          + (f"regime share {reg['share']:.1f}% ({reg['verdict']})" if reg and reg["share"] is not None else "regime n/a"))
    return 0

if __name__ == "__main__":
    raise SystemExit(main(no_tg="--no-tg" in sys.argv))
