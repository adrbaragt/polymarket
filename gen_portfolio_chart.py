#!/usr/bin/env python3
"""Render the standard 4-panel portfolio chart from portfolio_hourly.csv.

Panels top->bottom:
  1. Portfolio total (cash + positions at mark) MERGED WITH cash-out value
     (OWNER SPEC 2026-12-24): dark total line + purple cash-out line on one axis,
     the shaded gap between them is the "air" (liquidity discount), air amount
     annotated at the last point. cash-out = total − air, plotted only where air
     is logged (since 2026-12-14 06:10 UTC; no fabricated history).
  2. Certainty-adjusted book — positions above a threshold valued at $1/sh
     (resolve-to-certainty). OWNER SPEC 2026-12-15: threshold FAMILY (97/95/90/75)
     from portfolio_positions.csv, plotted only where captures exist; the computed
     97% line is consistency-checked against logged total_adjusted_usdc.
  3. PnL since inception (OWNER SPEC 2026-12-24, inception basis):
         PnL(t) = Equity(t) − seed − NetExternalFlows(seed→t)
     Equity(t) = cash + positions at mark (panel-1 total); seed = first on-chain
     deposit (Aug 2, $99.09); flows from flows_ledger.json (deposits, withdrawals,
     perps returns; yield income excluded as it is P&L). Because flows are
     subtracted, deposits no longer step the line. Daily-PnL bar chart (green >=0 /
     red <0, twin right axis) shares this panel — owner spec 2026-12-24 rev 2.
     Zero line at $0; orange dotted
     verticals mark post-anchor flow dates. Replaces the old standalone cash-out
     panel (merged into panel 1).
  4. Cash view — green free cash stacked under orange pinned-in-orders.

LEGEND PLACEMENT (OWNER SPEC 2026-12-15): every panel carries its OWN legend at
its TOP-LEFT (loc="upper left", small frame). No consolidated figure-level legend.

Output: out/portfolio_4panel.png  (overwrite). Run any time; safe/idempotent.
    python3 gen_portfolio_chart.py [--out PATH]
"""
import argparse
import csv
import datetime as dt
import json
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
CSV = os.path.join(HERE, "portfolio_hourly.csv")
POS_CSV = os.path.join(HERE, "portfolio_positions.csv")

# Owner spec 2026-12-15 — certainty-threshold family for panel 2 (θ -> color, linewidth).
THETA_STYLES = {0.97: ("#00897b", 1.8), 0.95: ("#0288d1", 1.4),
                0.90: ("#7cb342", 1.4), 0.75: ("#f9a825", 1.4)}


def threshold_adjusted(hourly_by_ts):
    """Certainty-adjusted book at θ ∈ {97, 95, 90, 75}% from the per-position captures.

    adjusted_θ(t) = cash(t) + Σ[ size if mark_px(t) > θ else mark_val(t) ]
    Returns ({θ: {ts_str: value}}, max|computed97 - logged_adjusted|) — the second
    element is the consistency check that the join reproduces total_adjusted_usdc.
    """
    if not os.path.exists(POS_CSV):
        return {}, None
    per_ts = {}
    seen = set()
    for r in csv.DictReader(open(POS_CSV)):
        try:
            t = r["ts_utc"]
            tok = r.get("token_id") or ""
            if tok:
                if (t, tok) in seen:
                    continue  # duplicate append (observed: 2026-12-14T06:05 capture doubled) — keep first
                seen.add((t, tok))
            per_ts.setdefault(t, []).append(
                (float(r["size"]), float(r["mark_px"]), float(r["mark_val"])))
        except (KeyError, ValueError, TypeError):
            continue
    out = {th: {} for th in THETA_STYLES}
    cons = None
    for t, legs in per_ts.items():
        hr = hourly_by_ts.get(t)
        if hr is None:
            continue
        csh = float(hr["cash_usdc"])
        for th in THETA_STYLES:
            out[th][t] = csh + sum(sz if px > th else mv for sz, px, mv in legs)
        try:
            d = abs(out[0.97][t] - float(hr["total_adjusted_usdc"]))
            cons = d if cons is None else max(cons, d)
        except (KeyError, ValueError):
            pass
    return out, cons


def build(out_path):
    rows = list(csv.DictReader(open(CSV)))
    ts   = [dt.datetime.strptime(r["ts_utc"], "%Y-%m-%dT%H:%M:%SZ") for r in rows]
    tot  = np.array([float(r["total_current_usdc"]) for r in rows])
    adj  = [float(r["total_adjusted_usdc"]) for r in rows]
    cash = [float(r["cash_usdc"]) for r in rows]
    pin  = [float(r["pinned_usdc"]) if r.get("pinned_usdc") else np.nan for r in rows]
    upl  = [float(r["near_certain_uplift_usdc"]) for r in rows]
    air  = np.array([float(r["mark_air_usdc"]) if r.get("mark_air_usdc") else np.nan
                     for r in rows])
    cash_out = tot - air                        # NaN wherever air is NaN

    # OWNER SPEC 2026-12-24 (inception basis): PnL since wallet inception.
    #   PnL_inc(t) = Equity(t) - seed - NetExternalFlows(seed -> t)
    # Equity == panel-1 total; seed = first on-chain deposit (Aug 2, $99.09);
    # flows from flows_ledger.json (deposits/withdrawals/perps-returns; yield
    # income excluded — it is P&L, not a cash movement). Deposits no longer
    # create steps in this basis: they are subtracted, so the line is continuous.
    ledger_path = os.path.join(HERE, "flows_ledger.json")
    seed = 99.09
    flows = []
    if os.path.exists(ledger_path):
        try:
            led = json.load(open(ledger_path))
            dep = led.get("deposits", [])
            seed = float(dep[0]["amount"]) if dep else seed
            def _pt(s):
                for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%MZ"):
                    try:
                        return dt.datetime.strptime(s, fmt)
                    except ValueError:
                        continue
                raise ValueError(s)
            for e in dep[1:]:
                flows.append((_pt(e["ts"]), float(e["amount"])))
            for e in led.get("withdrawals", []):
                flows.append((_pt(e["ts"]), -float(e["amount"])))
        except Exception:
            flows = []
    flows.sort(key=lambda f: f[0])
    flow_dates = [f[0] for f in flows]
    flow_amts = [f[1] for f in flows]
    cumflow = np.zeros(len(ts))
    for d0, amt in flows:
        cumflow += np.where(np.array([t >= d0 for t in ts]), amt, 0.0)
    pnl = tot - seed - cumflow

    fig, (a1, a2, a3, a4) = plt.subplots(4, 1, figsize=(10, 11.0), sharex=True,
                                         gridspec_kw={"height_ratios": [3, 2, 2, 2]})
    fig.suptitle("Polymarket portfolio — 15-min captures (UTC)",
                 fontsize=13, fontweight="bold")

    # 1) headline: total value MERGED WITH cash-out value (owner spec 2026-12-24).
    #    Dark line = total (cash + positions at mark); purple line = cash-out (what
    #    selling everything at best bid realises NOW); shaded gap = air.
    a1.plot(ts, tot, color="#263238", lw=1.8, label="Portfolio total (cash + positions at mark)")
    vidx = np.where(~np.isnan(cash_out))[0]
    if len(vidx):
        ts_v = [ts[int(i)] for i in vidx]
        a1.plot(ts_v, cash_out[vidx], color="#8e24aa", lw=1.6,
                label="Cash-out value (sell all at best bid)")
        a1.fill_between(ts_v, cash_out[vidx], tot[vidx], color="#8e24aa", alpha=0.16,
                        label="air — liquidity discount (mark above cash-out)")
        li = int(vidx[-1])
        a1.annotate(f"total ${tot[-1]:,.0f}  ·  cash-out ${cash_out[li]:,.0f}  ·  air ${air[li]:.2f}",
                    xy=(0.985, 0.965), xycoords="axes fraction", ha="right", va="top",
                    fontsize=8, color="#455a64")
    a1.set_ylabel("USD")
    a1.set_title("Portfolio total + cash-out value — shaded gap = air (liquidity discount)",
                 fontsize=10, loc="left")
    a1.grid(alpha=0.25)
    a1.legend(loc="upper left", fontsize=7.5, framealpha=0.9)

    # 2) certainty-adjusted book — OWNER SPEC 2026-12-15: threshold FAMILY.
    #    The 97% line is the current one (full history, logged total_adjusted_usdc);
    #    95/90/75% siblings come from the per-position captures (portfolio_positions.csv),
    #    plotted only where those exist. Legend top-left per owner spec.
    hourly_by_ts = {r["ts_utc"]: r for r in rows}
    thresh, cons_diff = threshold_adjusted(hourly_by_ts)
    col97, lw97 = THETA_STYLES[0.97]
    a2.plot(ts, adj, color=col97, lw=lw97, label="97% — current line (resolves to certainty)")
    a2.fill_between(ts, min(adj) * 0.997, adj, alpha=0.15, color=col97)
    for th in (0.95, 0.90, 0.75):
        series = thresh.get(th, {})
        if not series:
            continue
        pts = sorted((dt.datetime.strptime(t, "%Y-%m-%dT%H:%M:%SZ"), v)
                     for t, v in series.items())
        col, lw = THETA_STYLES[th]
        a2.plot([p[0] for p in pts], [p[1] for p in pts], color=col, lw=lw,
                label=f">{int(th * 100)}% at $1/sh")
    a2.set_ylabel("USD")
    a2.set_title(f"Certainty-adjusted book — threshold family at $1/sh (97% current: "
                 f"+\\${upl[-1]:.2f} uplift today)", fontsize=10, loc="left")
    a2.grid(alpha=0.25)
    a2.annotate(f"${adj[-1]:,.0f}", (ts[-1], adj[-1]), textcoords="offset points",
                xytext=(6, 4), fontsize=9, fontweight="bold", color=col97)
    a2.legend(loc="upper left", fontsize=7.5, framealpha=0.9)
    if cons_diff is not None:
        print(f"consistency: computed 97% line vs logged adjusted — max |diff| ${cons_diff:.4f}")

    # 3) PnL (OWNER SPEC 2026-12-24, inception basis) + DAILY P&L BARS
    #    (owner spec 2026-12-24 rev 2): same panel carries a daily-PnL bar chart —
    #    green bars = profitable UTC days, red = losing days — on a twin y-axis so
    #    the ±bars stay readable next to the $200-500 cumulative line. Daily Δ =
    #    last captured PnL of the day − last captured PnL of the prior day (first
    #    day measured within itself); because external flows are subtracted from
    #    the cumulative basis by construction, the bars show pure performance.
    a3.plot(ts, pnl, color="#00695c", lw=1.8, label="PnL since inception (external flows excluded)")
    a3.axhline(0, color="#90a4ae", lw=0.8, ls="--")
    a3.fill_between(ts, 0, pnl, where=pnl >= 0, color="#00695c", alpha=0.12)
    a3.fill_between(ts, 0, pnl, where=pnl < 0, color="#c62828", alpha=0.12)
    # DEPOSIT-EXCLUSION LABELS (owner spec 2026-12-30, post PNG review): fresh external
    # flows (last 48 h, |amt| >= 25) get annotated tags so a reader can never mistake a
    # deposit step for performance. Clumped flows (<=6 h apart, e.g. same-deposit multi-leg
    # landings) render ONE combined bracket tag instead of per-leg texts that collide on a
    # compressed ~3-week x-axis (first attempt smeared into illegibility — caught by viewing).
    for d0 in flow_dates:
        if ts[0] <= d0 <= ts[-1]:
            a3.axvline(d0, color="#ff9800", lw=1.0, ls=":", alpha=0.8)
    _recent = [(d, a) for d, a in zip(flow_dates, flow_amts)
               if ts[0] <= d <= ts[-1]
               and (dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) - d).total_seconds() <= 48 * 3600
               and abs(a) >= 25]
    _i = 0
    while _i < len(_recent):
        _grp = [_recent[_i]]
        while (_i + len(_grp) < len(_recent)
               and (_recent[_i + len(_grp)][0] - _grp[-1][0]).total_seconds() <= 6 * 3600):
            _grp.append(_recent[_i + len(_grp)])
        _mid = _grp[len(_grp) // 2][0]
        if len(_grp) == 1:
            _txt = f"{_grp[0][1]:+,.0f} excl."
        else:
            _txt = " + ".join(f"{a:+,.0f}" for _, a in _grp) + " excl. (deposits)"
        a3.annotate(_txt, (_mid, a3.get_ylim()[0]), xytext=(4, 8), textcoords="offset points",
                    fontsize=6.5, color="#e65100", rotation=90, va="bottom")
        _i += len(_grp)
    # daily aggregation
    byday = {}
    for t, p in zip(ts, pnl):
        byday.setdefault(t.date(), []).append(p)
    day_keys = sorted(byday)
    day_center, day_delta = [], []
    prev_last = None
    for d in day_keys:
        vals = byday[d]
        base = vals[0] if prev_last is None else prev_last
        day_center.append(dt.datetime.combine(d, dt.time(12, 0)))
        day_delta.append(vals[-1] - base)
        prev_last = vals[-1]
    b3 = a3.twinx()
    pos_i = [i for i, v in enumerate(day_delta) if v >= 0]
    neg_i = [i for i, v in enumerate(day_delta) if v < 0]
    if pos_i:
        bp = b3.bar([day_center[i] for i in pos_i], [day_delta[i] for i in pos_i],
               width=0.72, color="#2e7d32", alpha=0.75, edgecolor="#1b5e20", linewidth=0.4,
               label="Daily P&L ≥ 0 (right axis)", zorder=1)
        # PER-BAR DOLLAR LABELS (OWNER SPEC 2026-12-29): each bar carries its own rounded-dollar
        # amount at its outer edge (green bars label above, red below via label_type='edge').
        b3.bar_label(bp, fmt="%.0f", padding=2, fontsize=6.5, color="#1b5e20")
    if neg_i:
        bn = b3.bar([day_center[i] for i in neg_i], [day_delta[i] for i in neg_i],
               width=0.72, color="#c62828", alpha=0.75, edgecolor="#8e0000", linewidth=0.4,
               label="Daily P&L < 0 (right axis)", zorder=1)
        b3.bar_label(bn, fmt="%.0f", padding=2, fontsize=6.5, color="#8e0000")
    b3.set_ylabel("daily Δ USD", fontsize=8, color="#455a64")
    b3.tick_params(axis="y", labelsize=7, colors="#455a64")
    a3.set_ylabel("PnL USD")
    n_pos = sum(1 for v in day_delta if v >= 0)
    a3.set_title(f"PnL since inception — seed ${seed:,.2f} (Aug 2), external flows subtracted "
                 f"(ledger: flows_ledger.json); Dec-12 capture starts at +\\${pnl[0]:,.0f}  ·  "
                 f"daily bars right axis ({n_pos}/{len(day_delta)} days green)",
                 fontsize=10, loc="left")
    a3.grid(alpha=0.25)
    a3.annotate(f"${pnl[-1]:+,.0f}", (ts[-1], pnl[-1]), textcoords="offset points",
                xytext=(6, 4), fontsize=9, fontweight="bold", color="#00695c")
    h1, l1 = a3.get_legend_handles_labels()
    h2, l2 = b3.get_legend_handles_labels()
    a3.legend(h1 + h2, l1 + l2, loc="upper left", fontsize=7.5, framealpha=0.9)

    # 4) free cash + pinned committed cash (pinned column exists only since 2026-12-13 17:09)
    pnp = np.array(pin)
    pnp[np.isnan(pnp)] = 0.0   # fill MISSING pinned with 0 so stackplot works; keep real values
    cs = np.array(cash)
    # Cash-view fix (owner: "I have less than $1000 in cash"): cash_usdc IS the total
    # balance; pinned_usdc is a CLAIM against it, not extra money. The old stackplot(cs, pnp)
    # double-counted (~$1,240 drawn when actual cash is $618.50). Correct split so the stack
    # totals to the balance: free = balance - pinned (floor 0); pinned band capped at balance.
    free = np.maximum(cs - pnp, 0.0)
    pinned_band = np.minimum(pnp, cs)
    a4.stackplot(ts, free, pinned_band, labels=["Free cash (spendable)",
                                                "Pinned in resting orders"],
                 colors=["#4caf50", "#ff9800"], alpha=0.8)
    a4.set_ylabel("USD")
    a4.set_ylim(0, max(cs.max(), (free + pinned_band).max()) * 1.15)
    if len(cs) and pnp[-1] > cs[-1]:
        a4.annotate(f"pinned \\${pnp[-1]:,.0f} > cash \\${cs[-1]:,.0f} → free ≈ \\$0",
                    xy=(ts[-1], cs[-1]), textcoords="offset points", xytext=(-6, 8),
                    ha="right", fontsize=7.5, color="#e65100")
    a4.set_title("Cash view", fontsize=10, loc="left")
    a4.grid(alpha=0.25)
    a4.legend(loc="upper left", fontsize=7.5, framealpha=0.9)
    # Owner spec 2026-12-21: bottom-panel x labels VERTICAL + LESS DENSE (12h ticks,
    # single-line format); top three panels hide their x tick labels (sharex convention).
    a4.xaxis.set_major_formatter(mdates.DateFormatter("%b %d %H:%M"))
    a4.xaxis.set_major_locator(mdates.HourLocator(interval=12))
    a4.tick_params(axis="x", rotation=90)
    for ax in (a1, a2, a3):
        ax.tick_params(axis="x", labelbottom=False)

    # Owner spec 2026-12-15: the consolidated top-right figure legend is REMOVED -
    # each panel carries its own legend at its TOP-LEFT (a2/a3/a4 .legend calls above).

    for sp in ("top", "right"):
        for ax in (a1, a2, a3, a4):
            ax.spines[sp].set_visible(False)
    fig.text(0.99, 0.005, f"last: {ts[-1]:%Y-%m-%d %H:%M} UTC | n={len(rows)} rows",
             ha="right", fontsize=7, color="#777777")
    # OWNER REQUEST 2026-12-27 (~18:2xZ): pin the y-floor at 5200 on the TOP TWO panels
    # (panel 1 = equity total, panel 2 = adjusted-at-$1) so the recent era fills the frame
    # instead of autoscaling against the pre-claim low history ($1.7k–$3k era); earlier
    # series clip below the floor BY DESIGN. Panels 3–4 keep their own scales (a4 carries
    # an explicit ylim above; a3 keeps its P&L twin-axis autoscale). Style lives here per
    # the common_requests convention so reruns stay identical.
    # Rev 2 (owner, ~18:2xZ same evening): floor raised 5200 -> 5400 — tighter framing of
    # the recent era per the follow-up request.
    # OWNER SPEC 2026-12-30 ~21:0xZ ("Set the min of the y axis of the first two panels to 7400"):
    # floor raised 5400 -> 7400 so panels 1-2 zoom into the post-deposit regime. Consequence owned:
    # captures below the floor (everything before today's deposit) clip out of frame by instruction.
    Y_FLOOR_TOP2 = 7400.0
    a1.set_ylim(bottom=Y_FLOOR_TOP2)
    a2.set_ylim(bottom=Y_FLOOR_TOP2)

    # OWNER SPEC 2026-12-24: tight_layout + bbox_inches="tight" proved unstable on this
    # figure (tight-bbox explosion -> MemoryError at renderer creation); explicit margins
    # give the right-edge annotations their room deterministically.
    fig.subplots_adjust(left=0.09, right=0.88, top=0.945, bottom=0.135,
                        wspace=0.18, hspace=0.32)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    plt.savefig(out_path, dpi=150)
    return len(rows), tot[-1], adj[-1]


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(HERE, "out", "portfolio_4panel.png"))
    a = ap.parse_args()
    n, t, ad = build(a.out)
    print(f"wrote {a.out} | n={n} rows | total ${t:,.0f} | adj ${ad:,.0f}")
