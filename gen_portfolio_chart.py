#!/usr/bin/env python3
"""Render the standard 3-panel portfolio chart from portfolio_hourly.csv.

Panels top->bottom:
  1. Portfolio total (cash + positions at mark) — dark line + indigo fill.
  2. Book valued with high-prob positions at $1/sh (total_adjusted_usdc).
  3. Cash view — green free cash stacked under orange pinned-in-orders.

Output: out/portfolio_3panel.png  (overwrite). Run any time; safe/idempotent.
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
    tot  = [float(r["total_current_usdc"]) for r in rows]
    adj  = [float(r["total_adjusted_usdc"]) for r in rows]
    cash = [float(r["cash_usdc"]) for r in rows]
    pin  = [float(r["pinned_usdc"]) if r.get("pinned_usdc") else np.nan for r in rows]
    upl  = [float(r["near_certain_uplift_usdc"]) for r in rows]

    fig, (a1, a2, a3) = plt.subplots(3, 1, figsize=(10, 8.6), sharex=True,
                                     gridspec_kw={"height_ratios": [3, 2, 2]})
    fig.suptitle("Polymarket portfolio — hourly captures (UTC)",
                 fontsize=13, fontweight="bold")

    # 1) headline: total value
    a1.plot(ts, tot, color="#263238", lw=1.8)
    a1.fill_between(ts, min(tot) * 0.997, tot, alpha=0.18, color="#5c6bc0")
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

    # 3) free cash + pinned committed cash (pinned column exists only since 2026-12-13 17:09 UTC)
    pnp = np.array(pin)
    pnp[np.isnan(pnp)] = 0.0   # fill MISSING pinned (pre-2026-12-13 17:09) with 0 so
                               # stackplot works; real pinned values are kept (was inverted:
                               # ~isnan zeroed the real values and left NaN, hiding the orange)
    cs = np.array(cash)
    a3.stackplot(ts, cs, pnp, labels=["Free cash (spendable)",
                                      "Pinned in resting orders"],
                 colors=["#4caf50", "#ff9800"], alpha=0.8)
    a3.set_ylabel("USD")
    a3.set_ylim(0, max(cs.max(), (cs + pnp).max()) * 1.15)
    a3.legend(loc="upper right", fontsize=8)
    a3.set_title("Cash view", fontsize=10, loc="left")
    a3.grid(alpha=0.25)
    a3.xaxis.set_major_formatter(mdates.DateFormatter("%b %d\n%H:%M"))
    a3.xaxis.set_major_locator(mdates.HourLocator(interval=3))

    for sp in ("top", "right"):
        for ax in (a1, a2, a3):
            ax.spines[sp].set_visible(False)
    fig.text(0.99, 0.005, f"last: {ts[-1]:%Y-%m-%d %H:%M} UTC | n={len(rows)} rows",
             ha="right", fontsize=7, color="#777777")
    plt.tight_layout()
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    plt.savefig(out_path, dpi=150, bbox_inches="tight")
    return len(rows), tot[-1], adj[-1]


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(HERE, "out", "portfolio_3panel.png"))
    a = ap.parse_args()
    n, t, ad = build(a.out)
    print(f"wrote {a.out} | n={n} rows | total ${t:,.0f} | adj ${ad:,.0f}")
