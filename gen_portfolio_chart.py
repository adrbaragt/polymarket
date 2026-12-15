#!/usr/bin/env python3
"""Render the standard 4-panel portfolio chart from portfolio_hourly.csv.

Panels top->bottom:
  1. Portfolio total (cash + positions at mark) — dark line + indigo fill.
  2. Book valued with high-prob positions at $1/sh (total_adjusted_usdc).
  3. Cash-out value = total minus air — what you would REALISE selling everything
     at the best bid right now. The shaded gap between the mark total and the
     cash-out line is the "air": the liquidity discount, largest when you are on
     the wrong side of a wide-spread / gapped book. air is logged only since
     2026-12-14 06:10 UTC, so this panel plots where air is real and stays blank
     before that (no fabricated history).
  4. Cash view — green free cash stacked under orange pinned-in-orders.

Output: out/portfolio_4panel.png  (overwrite). Run any time; safe/idempotent.
    python3 gen_portfolio_chart.py [--out PATH]
"""
import argparse
import csv
import datetime as dt
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
CSV = os.path.join(HERE, "portfolio_hourly.csv")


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

    fig, (a1, a2, a3, a4) = plt.subplots(4, 1, figsize=(10, 11.0), sharex=True,
                                         gridspec_kw={"height_ratios": [3, 2, 2, 2]})
    fig.suptitle("Polymarket portfolio — 15-min captures (UTC)",
                 fontsize=13, fontweight="bold")

    # 1) headline: total value
    a1.plot(ts, tot, color="#263238", lw=1.8)
    a1.fill_between(ts, float(min(tot)) * 0.997, tot, alpha=0.18, color="#5c6bc0")
    a1.set_ylabel("Total USD")
    a1.set_title("Portfolio total — cash + positions at mark", fontsize=10, loc="left")
    a1.grid(alpha=0.25)
    a1.annotate(f"${tot[-1]:,.0f}", (ts[-1], tot[-1]), textcoords="offset points",
                xytext=(6, 4), fontsize=9, fontweight="bold")

    # 2) high-prob positions counted at $1/share (book adjusted to redemption value)
    a2.plot(ts, adj, color="#00897b", lw=1.8)
    a2.fill_between(ts, min(adj) * 0.997, adj, alpha=0.15, color="#00897b")
    a2.set_ylabel("USD")
    a2.set_title("Book valued with high-prob positions at $1/sh (near-certain > 0.97; "
                 f"+${upl[-1]:.2f} uplift today)", fontsize=10, loc="left")
    a2.grid(alpha=0.25)
    a2.annotate(f"${adj[-1]:,.0f}", (ts[-1], adj[-1]), textcoords="offset points",
                xytext=(6, 4), fontsize=9, fontweight="bold", color="#00897b")

    # 3) CASH-OUT value = total - air. air = mark above cashable-at-best-bid; it is the
    #    liquidity discount you pay to get out NOW (worst on the wrong side of a wide or
    #    gapped book). Plotted only where air is real (logged since 2026-12-14 06:10 UTC);
    #    blank before that rather than fabricating history.
    cash_out = tot - air                        # NaN wherever air is NaN
    vidx = np.where(~np.isnan(cash_out))[0]
    a3.set_ylabel("USD")
    a3.set_title("Cash-out value — total minus air (realisable selling everything at best "
                 "bid now; shaded gap = liquidity discount)", fontsize=10, loc="left")
    a3.grid(alpha=0.25)
    if len(vidx):
        ts_v = [ts[int(i)] for i in vidx]
        a3.plot(ts_v, cash_out[vidx], color="#8e24aa", lw=1.8,
                label="Cash-out value (sell all at best bid)")
        a3.fill_between(ts_v, cash_out[vidx], tot[vidx], color="#8e24aa", alpha=0.16,
                        label="air — mark above cash-out (liquidity discount)")
        li = int(vidx[-1])
        a3.annotate(f"${cash_out[li]:,.0f}", (ts[li], cash_out[li]),
                    textcoords="offset points", xytext=(6, -9),
                    fontsize=9, fontweight="bold", color="#8e24aa")
        a3.annotate(f"air ${air[li]:.2f}", (ts[li], tot[li]),
                    textcoords="offset points", xytext=(6, 4),
                    fontsize=8, color="#8e24aa")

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
        a4.annotate(f"pinned ${pnp[-1]:,.0f} > cash ${cs[-1]:,.0f} → free ≈ $0",
                    xy=(ts[-1], cs[-1]), textcoords="offset points", xytext=(-6, 8),
                    ha="right", fontsize=7.5, color="#e65100")
    a4.set_title("Cash view", fontsize=10, loc="left")
    a4.grid(alpha=0.25)
    a4.xaxis.set_major_formatter(mdates.DateFormatter("%b %d\n%H:%M"))
    a4.xaxis.set_major_locator(mdates.HourLocator(interval=3))

    # Single consolidated legend for the two BOTTOM panels (Cash-out + Cash view), placed
    # at the figure's top-right (owner request). Per-panel legends removed above.
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    leg = [Line2D([0], [0], color="#8e24aa", lw=2,
                  label="Cash-out value (sell all at best bid)"),
           Patch(facecolor="#8e24aa", alpha=0.35,
                 label="air — mark above cash-out (liquidity discount)"),
           Patch(facecolor="#4caf50", alpha=0.85, label="Free cash (spendable)"),
           Patch(facecolor="#ff9800", alpha=0.85, label="Pinned in resting orders")]
    fig.legend(handles=leg, loc="upper right", bbox_to_anchor=(1.0, 1.0),
               borderaxespad=0.2, frameon=True, framealpha=0.93,
               facecolor="white", edgecolor="#cccccc", fontsize=8)

    for sp in ("top", "right"):
        for ax in (a1, a2, a3, a4):
            ax.spines[sp].set_visible(False)
    fig.text(0.99, 0.005, f"last: {ts[-1]:%Y-%m-%d %H:%M} UTC | n={len(rows)} rows",
             ha="right", fontsize=7, color="#777777")
    plt.tight_layout()
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    plt.savefig(out_path, dpi=150, bbox_inches="tight")
    return len(rows), tot[-1], adj[-1]


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(HERE, "out", "portfolio_4panel.png"))
    a = ap.parse_args()
    n, t, ad = build(a.out)
    print(f"wrote {a.out} | n={n} rows | total ${t:,.0f} | adj ${ad:,.0f}")
