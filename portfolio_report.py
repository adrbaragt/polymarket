#!/usr/bin/env python3
"""portfolio_report.py — since-inception analysis of a live Polymarket account.

Rebuilds every position ever taken from the data-api activity feed, marks open
positions at current prices, and prints a per-position table:

    position | side | paid | sold | redeemed | mark | gained | P/L | % | status

Then draws the cumulative P/L curve since inception (data-api v2/user-pnl,
hourly, net of fees) and saves a PNG with a vertical downward arrow at every
moment cash was brought into the account (deposits / external transfers in),
labelled with the USD amount above the arrow.

Cash-in detection is done on-chain: pUSD collateral transfers INTO the account
are classified against the activity feed (redemptions and yield dust are
excluded by tx hash; sell proceeds are excluded by exchange-contract sender),
whatever remains is genuine external cash-in. Chain results are cached in
pusd_chain_cache.json and scanned incrementally on later runs.

Usage:  python3 portfolio_report.py [--png out.png] [--refresh-chain]
"""
import datetime as dt
import json
import os
import sys
import time

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
ENV = os.path.join(HERE, ".env")
CACHE = os.path.join(HERE, "pusd_chain_cache.json")
DATA = "https://data-api.polymarket.com"
RPC = "https://polygon.gateway.tenderly.co"
START_BLOCK = 91_000_000          # ~ just before account inception
COLLATERAL = "0xC011a7E12a19f7B1f670d46F03B03f3342E82DFB"   # Polymarket USD (pUSD), 6 dp
# exchange / adapter contracts: collateral arriving from these = sell proceeds (internal)
EXCHANGES = {
    "0x4bf b41d5b3570defd03c39a9a4d8de6bd8b8982e".replace(" ", ""),
    "0xc5d563a36ae78145c45a50134d48a1215220f80a",
    "0xd91e80cf2e7be2e162c6513ced06f1dd0da35296",
    "0xe111180000d2663c0091e4f400237545b87b996b",
    "0xe2222d279d744050d28e00520010520000310f59",
    "0xe3333700ca9d93003f00f0f71f8515005f6c00aa",
}
TRANSFER_TOPIC = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"

S = requests.Session()
S.headers.update({"User-Agent": "portfolio-report/1.0"})


def env(key, default=""):
    for line in open(ENV):
        line = line.strip()
        if line.startswith(key + "="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return default


def get(path, params, tries=4):
    for i in range(tries):
        try:
            r = S.get(DATA + path, params=params, timeout=60)
            r.raise_for_status()
            return r.json()
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(2 * (i + 1))


# ---------------------------------------------------------------- data-api ---

def fetch_activity(user):
    # cursor-only pagination (offset is rejected by the API)
    rows, cursor = [], ""
    for _ in range(40):
        p = {"user": user, "limit": 500}
        if cursor:
            p["cursor"] = cursor
        j = get("/v2/activity", p)
        d = j.get("data") or []
        rows += d
        cursor = (j.get("pagination") or {}).get("next_cursor") or ""
        if not d or not cursor:
            break
    return rows


def fetch_positions(user):
    out = {}
    cursor = ""
    for _ in range(10):
        p = {"user": user, "limit": 500}
        if cursor:
            p["cursor"] = cursor
        j = get("/v2/positions", p)
        d = j.get("data") or []
        for pos in d:
            if str(pos.get("status", "")).upper() == "OPEN" and float(pos.get("current_size") or 0) > 1e-9:
                out[str(pos.get("token_id"))] = pos
        cursor = (j.get("pagination") or {}).get("next_cursor") or ""
        if not d or not cursor:
            break
    return out


def fetch_pnl_curve(user):
    j = get("/v2/user-pnl", {"user": user, "interval": "all"})
    pts = j.get("data", {}).get("points") or []
    return [(p["timestamp"], p.get("economic_pnl") or 0.0) for p in pts]


# ------------------------------------------------------------------- chain ---

def rpc(method, params):
    for i in range(5):
        try:
            r = S.post(RPC, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
                       timeout=60).json()
            if "result" in r:
                return r["result"]
        except Exception:
            pass
        time.sleep(1.5 * (i + 1))
    raise RuntimeError(f"rpc failed: {method}")


def chain_scan(user, refresh=False):
    """All pUSD Transfer events INTO the account, cached + incremental."""
    head = int(rpc("eth_blockNumber", []), 16)
    ev, cached_head = [], START_BLOCK
    if os.path.exists(CACHE) and not refresh:
        try:
            c = json.load(open(CACHE))
            ev, cached_head = c.get("events", []), c.get("head", START_BLOCK - 1)
        except Exception:
            ev, cached_head = [], START_BLOCK - 1
    t2 = "0x" + user[2:].lower().rjust(64, "0")
    frm = max(START_BLOCK, cached_head + 1)
    if frm <= head:
        print(f"  chain scan blocks {frm:,}..{head:,} ...", end="", flush=True)
        while frm <= head:
            to = min(frm + 99_999, head)
            for e in rpc("eth_getLogs", [{"fromBlock": hex(frm), "toBlock": hex(to),
                                          "address": COLLATERAL, "topics": [TRANSFER_TOPIC, None, t2]}]):
                ev.append({"blk": int(e["blockNumber"], 16), "tx": e["transactionHash"].lower(),
                           "amt": int(e["data"], 16) / 1e6, "src": e["topics"][1][-40:].lower()})
            frm = to + 1
            print(".", end="", flush=True)
            time.sleep(0.1)
        print()
        json.dump({"head": head, "events": ev}, open(CACHE, "w"))
    else:
        print(f"  chain cache fresh (head {cached_head:,} >= {head:,})")
    return ev


def block_ts(blk):
    b = rpc("eth_getBlockByNumber", [hex(blk), False])
    return int(b["timestamp"], 16)


# a tx that touches exchange or CTF contracts is an order fill / settlement,
# not an external deposit — v2 fills pay sellers from the counterparty's vault,
# so the pUSD sender is NOT the exchange contract in those cases
CTF_POLYGON = "0x4d97dcd97ec945f40cf65f87097ace5ea0476045"
TXCLASS = os.path.join(HERE, "pusd_txclass.json")
_txclass = {}
if os.path.exists(TXCLASS):
    try:
        _txclass = json.load(open(TXCLASS))
    except Exception:
        _txclass = {}


def tx_is_trade(tx):
    if tx in _txclass:
        return _txclass[tx]
    rc = rpc("eth_getTransactionReceipt", [tx]) or {}
    v = any(lg["address"].lower() in EXCHANGES or lg["address"].lower() == CTF_POLYGON
            for lg in rc.get("logs", []))
    _txclass[tx] = v
    json.dump(_txclass, open(TXCLASS, "w"))
    return v


# ---------------------------------------------------------------- analysis ---

def main():
    user = env("POLY_FUNDER").lower()
    png = os.path.join(HERE, "portfolio_report.png")
    if "--png" in sys.argv:
        png = sys.argv[sys.argv.index("--png") + 1]

    print("fetching activity ...")
    acts = fetch_activity(user)
    print(f"  {len(acts)} rows")
    print("fetching open positions ...")
    poss = fetch_positions(user)
    print(f"  {len(poss)} open")
    print("fetching P/L curve ...")
    curve = fetch_pnl_curve(user)
    print(f"  {len(curve)} points")
    print("chain:")
    events = chain_scan(user, refresh="--refresh-chain" in sys.argv)

    # --- classify cash-in events -------------------------------------------
    redeem_txs = {a["transaction_hash"].lower() for a in acts if a.get("type") == "REDEEM"}
    yield_txs = {a["transaction_hash"].lower() for a in acts if a.get("type") == "YIELD"}
    deposits = []
    for e in events:
        if e["amt"] < 0.05:                                   # yield dust
            continue
        if e["tx"] in redeem_txs or e["tx"] in yield_txs:     # internal payouts
            continue
        if "0x" + e["src"] in EXCHANGES or e["src"] in EXCHANGES:
            continue                                          # sell proceeds (escrow-routed)
        # v2 fills pay sellers straight from the counterparty's vault contract, so the
        # sender is NOT the exchange there — check the whole tx for trade machinery
        if tx_is_trade(e["tx"]):
            continue
        deposits.append(e)
    for e in deposits:
        e["ts"] = block_ts(e["blk"])
    deposits.sort(key=lambda e: e["ts"])

    # --- per-position ledger ------------------------------------------------
    tx_mint_total = {}
    for e in events:
        if e["tx"] in redeem_txs:
            tx_mint_total[e["tx"]] = tx_mint_total.get(e["tx"], 0.0) + e["amt"]
    redeem_sizes_by_tx = {}
    for a in acts:
        if a.get("type") == "REDEEM" and a.get("transaction_hash"):
            redeem_sizes_by_tx.setdefault(a["transaction_hash"].lower(), []).append(a)

    led = {}
    for a in acts:
        t = str(a.get("type", "")).upper()
        if t == "TRADE" and a.get("token_id"):
            k = str(a["token_id"])
            p = led.setdefault(k, {"title": a.get("title") or "", "outcome": a.get("outcome") or "",
                                   "cid": str(a.get("condition_id") or ""),
                                   "paid": 0.0, "sold": 0.0, "redeemed": 0.0, "shares": 0.0,
                                   "n": 0, "first": a["timestamp"], "last": a["timestamp"]})
            p["n"] += 1
            p["first"] = min(p["first"], a["timestamp"]); p["last"] = max(p["last"], a["timestamp"])
            size, px = float(a.get("size") or 0), float(a.get("price") or 0)
            notional = float(a.get("usdc_size") or 0) or size * px
            if str(a.get("side", "")).upper() == "BUY":
                p["paid"] += notional; p["shares"] += size
            else:
                p["sold"] += notional; p["shares"] -= size

    # attach REDEEM rows to ledger entries via condition_id (every trade row carries it)
    cid_to_tok = {p["cid"]: tok for tok, p in led.items() if p.get("cid")}
    unmatched_redeems = 0.0
    for a in acts:
        if str(a.get("type", "")).upper() != "REDEEM":
            continue
        size = float(a.get("size") or 0)
        usdc = float(a.get("usdc_size") or 0)
        tx = str(a.get("transaction_hash") or "").lower()
        if usdc <= 0:  # some rows report 0; scale by the chain mint total for that tx
            tot = tx_mint_total.get(tx, 0.0)
            sz = sum(float(x.get("size") or 0) for x in redeem_sizes_by_tx.get(tx, []))
            usdc = size * tot / sz if sz > 0 else size
        # prefer the redeem's own token_id (Up/Down tokens share a condition_id)
        tok = str(a.get("token_id") or "")
        if tok not in led:
            tok = cid_to_tok.get(str(a.get("condition_id") or ""))
        if tok and tok in led:
            led[tok]["redeemed"] += usdc
            led[tok]["shares"] -= size
        else:
            unmatched_redeems += usdc
    if unmatched_redeems > 0.01:
        print(f"  note: ${unmatched_redeems:,.2f} of redemptions could not be tied to a traded "
              f"position (added to TOTAL row only)")

    # marks
    for tok, p in poss.items():
        if tok in led:
            led[tok]["mark"] = float(p.get("current_value") or 0)
            led[tok]["status"] = "OPEN"
        else:
            led[tok] = {"title": p.get("title") or "", "outcome": p.get("outcome") or "",
                        "paid": float(p.get("entry_cost_usdc") or 0), "sold": 0.0, "redeemed": 0.0,
                        "mark": float(p.get("current_value") or 0), "status": "OPEN",
                        "n": 0, "first": 0, "last": 0}
    for p in led.values():
        p.setdefault("mark", 0.0)
        if "status" not in p:
            # not in the open-positions feed: flat = closed via sells/redemptions;
            # shares still held with no mark = resolved worthless / expired unredeemed
            p["status"] = "CLOSED" if abs(p["shares"]) <= 0.01 else "RESOLVED-0"

    # --- table ----------------------------------------------------------------
    rows = sorted(led.values(), key=lambda p: -p["paid"])
    hdr = (f"{'Position':52s} {'Side':4s} {'Paid':>9s} {'Sold':>8s} {'Redeem':>8s} "
           f"{'Mark':>8s} {'Gained':>9s} {'P/L':>9s} {'%':>8s}  Status")
    print("\n" + "=" * len(hdr))
    print(hdr)
    print("-" * len(hdr))
    tot = {"paid": 0.0, "sold": 0.0, "redeemed": 0.0, "mark": 0.0}
    for p in rows:
        if p["paid"] <= 0 and p["mark"] <= 0:
            continue
        gained = p["sold"] + p["redeemed"] + p["mark"]
        pl = gained - p["paid"]
        pct = f"{100 * pl / p['paid']:+.1f}%" if p["paid"] > 0.005 else "n/a"
        title = (p["title"][:49] + "...") if len(p["title"]) > 52 else p["title"]
        print(f"{title:52s} {p['outcome'][:4]:4s} {p['paid']:9.2f} {p['sold']:8.2f} "
              f"{p['redeemed']:8.2f} {p['mark']:8.2f} {gained:9.2f} {pl:+9.2f} {pct:>8s}  {p['status']}")
        for k in tot:
            tot[k] += p[k]
    print("-" * len(hdr))
    tg = tot["sold"] + tot["redeemed"] + tot["mark"]
    print(f"{'TOTAL':52s} {'':4s} {tot['paid']:9.2f} {tot['sold']:8.2f} {tot['redeemed']:8.2f} "
          f"{tot['mark']:8.2f} {tg:9.2f} {tg - tot['paid']:+9.2f}")

    dep_total = sum(e["amt"] for e in deposits)
    print(f"\ncash brought in (on-chain, {len(deposits)} events): ${dep_total:,.2f}")
    for e in deposits:
        print(f"   {dt.datetime.fromtimestamp(e['ts'], dt.UTC):%Y-%m-%d %H:%M}  ${e['amt']:,.2f}")
    if curve:
        print(f"cumulative P/L (API, net of fees, incl. open marks): {curve[-1][1]:+.2f} USD "
              f"as of {dt.datetime.fromtimestamp(curve[-1][0], dt.UTC):%Y-%m-%d %H:%M} UTC")

    # --- chart ------------------------------------------------------------------
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.dates as mdates
    import matplotlib.pyplot as plt

    xs = [dt.datetime.fromtimestamp(t, dt.UTC) for t, _ in curve]
    ys = [v for _, v in curve]
    fig, ax = plt.subplots(figsize=(13.5, 6.8), dpi=150)
    ax.plot(xs, ys, color="#1f77b4", lw=1.6, label="cumulative P/L (net of fees)")
    ax.fill_between(xs, ys, 0, where=[y >= 0 for y in ys], color="#1f77b4", alpha=0.10)
    ax.fill_between(xs, ys, 0, where=[y < 0 for y in ys], color="#d62728", alpha=0.10)
    ax.axhline(0, color="#888", lw=0.8)

    import bisect
    ymin, ymax = min(ys), max(ys)
    span = max(ymax - ymin, 1.0)
    ytop = ymax + 0.10 * span
    ax.set_ylim(ymin - 0.08 * span, ytop + 0.10 * span)  # room for arrow labels
    ts_list = [t for t, _ in curve]
    for i, e in enumerate(deposits):
        d = dt.datetime.fromtimestamp(e["ts"], dt.UTC)
        y0 = curve[min(bisect.bisect_left(ts_list, e["ts"]), len(curve) - 1)][1]
        jit = dt.timedelta(days=1.5 if i % 2 else -1.5)  # small stagger, not full-range
        ax.annotate("", xy=(d, y0), xytext=(d + jit, ytop),
                    arrowprops=dict(arrowstyle="-|>", color="#c0392b", lw=1.6,
                                    shrinkA=0, shrinkB=2))
        lbl = f"${e['amt']:,.0f}" if e["amt"] >= 100 else f"${e['amt']:,.2f}"
        tier = 0.012 if i % 2 == 0 else 0.055   # two heights so close deposits don't overlap
        ax.text(d + jit, ytop + tier * span, f"↓ {lbl}",
                color="#c0392b", ha="center", va="bottom", fontsize=9, fontweight="bold")
    ax.annotate(f"{ys[-1]:+.2f}", xy=(xs[-1], ys[-1]), xytext=(8, 0),
                textcoords="offset points", va="center", fontsize=10, fontweight="bold",
                color="#1f77b4")
    ax.set_title("Polymarket portfolio — cumulative P/L since inception "
                 "(arrows = cash brought in)", fontsize=13)
    ax.set_ylabel("USD")
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %d"))
    ax.grid(alpha=0.25)
    ax.legend(loc="lower right")
    fig.savefig(png, bbox_inches="tight")
    print(f"\nchart saved -> {png}")


if __name__ == "__main__":
    main()
