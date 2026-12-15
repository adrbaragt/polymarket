#!/usr/bin/env python3
"""portfolio_hourly.py — portfolio-value capture (indefinite cron, no end date).

Cadence: 4x/hour (cron 5-59/15) since 2026-12-15, was hourly (:05) 2026-12-12..14.
The sidecar and headline rows are cadence-agnostic; chart x-axes and diff scripts
should assume <=15-min spacing, never exactly 60.

Appends ONE row per capture to portfolio_hourly.csv with two headline numbers on the
same row:
  * total_current_usdc  = raw USDC cash + every position at mark-to-market
                          (size x current_price). Reserved-but-unfilled cash is part
                          of `raw`, filled holdings are the positions — no double count.
  * total_adjusted_usdc = the same book, but every position priced STRICTLY above
                          NEAR_CERTAIN (0.97) is marked at its $1.00 redemption value
                          instead of its mark. Reads: "if the near-certains resolve as
                          the market prices them, what is the book worth?"

Components (cash / positions mark / near-certain leg / counts) are stored alongside
for auditability. Silent logger — no Telegram. Reads POLY_* from polymarket/.env;
secrets never printed. Cash via CLOB balance (needs api key); positions via data-api
v2 (no auth). NEAR_CERTAIN threshold is the only tuning knob.

2026-12-13 addition: two extra trailing columns logged from here on (older rows blank):
  * near_face_usdc  = payout face value ($1/share) of the near-certain legs (>NEAR_CERTAIN)
                      — "what the high-prob book pays if every one holds";
  * pinned_usdc     = USDC locked in resting unfilled orders (sum remaining x price),
                      so free cash and committed cash stay distinguishable.

2026-12-14 addition (owner-requested): each capture ALSO appends one row per position to
portfolio_positions.csv — size, data-api mark, live best bid/ask and the cashable value
(size x best bid). Purpose: any portfolio move becomes exactly attributable after the
fact by diffing two ts_utc groups. Marks on thin books are fiction that drifts with order
churn (the Suez leg carried a $16.30 gap-artifact "mid" against $2.93 of real bids), so
the cashable column is the honest floor. Book reads are public endpoints; a failed read
blanks that leg's columns and never kills the capture.

2026-12-14 addition (second pass): AIR = mark - cashable, logged per leg (air_usdc) and
summed on the headline CSV (mark_air_usdc). It is the portfolio's latent fragility: the
dollars that would evaporate selling every leg at today's best bid, i.e. the wealth
recoverable only by holding to resolution. Near-certains carry ~zero air; air concentrates
in thin/gapped books, and a leg whose air WIDENS while its mark is flat is an early-warning
of a book gapping under an information event (Suez: air 1c -> 82c before the mark moved).
Failed book reads are skipped from the sum, so air is always a floor estimate, never inflated.
"""
import csv
import datetime as dt
import os
import sys
import time

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "portfolio_hourly.csv")
ENVF = os.path.join(HERE, ".env")
DATA = "https://data-api.polymarket.com"
CLOB = "https://clob.polymarket.com"
POS_OUT = os.path.join(HERE, "portfolio_positions.csv")
NEAR_CERTAIN = 0.97     # positions priced strictly above this are marked at $1.00
SIZE_MIN = 0.01         # ignore dust positions
S = requests.Session()
S.headers.update({"User-Agent": "portfolio-hourly/1.0"})
HEADER = ["ts_utc", "cash_usdc", "positions_mark_usdc", "total_current_usdc",
          "total_adjusted_usdc", "near_certain_uplift_usdc", "n_positions",
          "n_near_certain", "n_redeemable", "near_face_usdc", "pinned_usdc",
          "mark_air_usdc"]
POS_HEADER = ["ts_utc", "title", "outcome", "condition_id", "token_id", "size",
              "mark_px", "mark_val", "best_bid", "best_ask", "cashable_val", "air_usdc"]


def env(key, default=""):
    try:
        for line in open(ENVF):
            s = line.strip()
            if s.startswith(key + "=") and not s.startswith("#"):
                return s.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return default


def clob_client():
    sys.path.insert(0, "/home/hermes/.local/lib/python3.12/site-packages")
    from py_clob_client_v2.client import ClobClient
    pk, funder = env("POLY_PK"), env("POLY_FUNDER")
    return ClobClient("https://clob.polymarket.com", chain_id=137, key=pk,
                      signature_type=3, funder=funder)


def cash_usdc():
    from py_clob_client_v2.clob_types import BalanceAllowanceParams, AssetType
    last = None
    for attempt in range(3):                       # de-collide the api-key derive race
        try:
            c = clob_client()
            c.set_api_creds(c.create_or_derive_api_key())
            return int(c.get_balance_allowance(
                BalanceAllowanceParams(asset_type=AssetType.COLLATERAL))["balance"]) / 1e6
        except Exception as e:
            last = e
            time.sleep(12 * (attempt + 1))
    raise last


def pinned_usdc():
    """USDC locked in resting unfilled orders (cash-pinned accounting mirror)."""
    last = None
    for attempt in range(3):
        try:
            c = clob_client()
            c.set_api_creds(c.create_or_derive_api_key())
            tot = 0.0
            for o in (c.get_open_orders() or []):
                rem = float(o.get("original_size") or 0) - float(o.get("size_matched") or 0)
                tot += max(rem, 0.0) * float(o.get("price") or 0)
            return round(tot, 2)
        except Exception as e:
            last = e
            time.sleep(12 * (attempt + 1))
    print(f"pinned: capture failed ({type(last).__name__})", file=sys.stderr)
    return ""


def best_ba(token):
    """Top-of-book (bid, ask) from the public CLOB book; ('','') on failure."""
    try:
        b = S.get(f"{CLOB}/book", params={"token_id": token}, timeout=15).json()
        bb = max((float(x["price"]) for x in b.get("bids", [])), default=0.0)
        ba = min((float(x["price"]) for x in b.get("asks", [])), default=0.0)
        return bb, ba
    except Exception:
        return "", ""


def capture_positions(rows, ts):
    """Append one row per position to portfolio_positions.csv (public endpoints only).
    Returns (marked_sum, cashable_sum, n, n_book_failures); cashable sums only legs whose
    book read succeeded, so `marked - cashable` stays a meaningful mark-vs-floor gap."""
    fresh = not os.path.exists(POS_OUT)
    marked = cashable = 0.0
    n = nfail = 0
    with open(POS_OUT, "a", newline="") as f:
        w = csv.writer(f)
        if fresh:
            w.writerow(POS_HEADER)
        for p in rows:
            size = float(p.get("current_size") or 0)
            if size <= SIZE_MIN:
                continue
            n += 1
            px = float(p.get("current_price") or 0)
            val = size * px
            marked += val
            bb, ba = best_ba(str(p.get("token_id") or ""))
            if bb == "":
                nfail += 1
                cash_val = ""
            else:
                cash_val = round(size * bb, 2)
                cashable += size * bb
            air = "" if cash_val == "" else round(val - float(cash_val), 2)
            w.writerow([ts, p.get("title") or "", p.get("outcome"),
                        p.get("condition_id"), p.get("token_id"), round(size, 2),
                        px, round(val, 2), bb, ba, cash_val, air])
    return marked, cashable, n, nfail


def mark_air_usdc(rows):
    """Total air of the headline capture: sum(mark_val - size*best_bid) over legs whose
    book read succeeded. Air = dollars of mark that would evaporate selling every leg at
    today's best bid. Public endpoints; a failed read contributes nothing to either side
    of the sum (the leg is simply skipped), so air stays a floor-estimate, never inflated."""
    tot = 0.0
    for p in rows:
        size = float(p.get("current_size") or 0)
        if size <= SIZE_MIN:
            continue
        px = float(p.get("current_price") or 0)
        bb, _ = best_ba(str(p.get("token_id") or ""))
        if bb == "":
            continue
        tot += size * (px - bb)
    return tot


def positions(funder):
    j = S.get(f"{DATA}/v2/positions", params={"user": funder, "limit": 500}, timeout=30).json()
    return j.get("data") or []


def main():
    now = dt.datetime.now(dt.UTC)
    funder = env("POLY_FUNDER")
    raw = cash_usdc()
    rows = positions(funder)
    mark = adj = 0.0
    n_pos = n_near = n_redeem = 0
    near_face = 0.0
    for p in rows:
        size = float(p.get("current_size") or 0)
        if size <= SIZE_MIN:
            continue
        price = float(p.get("current_price") or 0)
        n_pos += 1
        if str(p.get("status", "")).upper() == "REDEEMABLE":
            n_redeem += 1
        mark += size * price
        if price > NEAR_CERTAIN:
            adj += size * 1.00
            near_face += size * 1.00
            n_near += 1
        else:
            adj += size * price
    total_now = raw + mark
    total_adj = raw + adj
    # migrate older files: pad historical rows up to the current header width
    head_exists = os.path.exists(OUT)
    if head_exists:
        with open(OUT) as f:
            first = f.readline().strip()
        if first.split(",")[0] != HEADER[0] or len(first.split(",")) < len(HEADER):
            with open(OUT) as f:
                body = f.readlines()
            if body and body[0].startswith("ts_utc"):
                body = body[1:]          # drop the OLD header; we rewrite a fresh one
            with open(OUT, "w", newline="") as f:
                w = csv.writer(f)
                w.writerow(HEADER)
                for ln in body:
                    cells = next(csv.reader([ln]))
                    w.writerow(cells + [""] * (len(HEADER) - len(cells)))
    pinned = pinned_usdc()
    air = mark_air_usdc(rows)
    with open(OUT, "a", newline="") as f:
        w = csv.writer(f)
        if not head_exists:
            w.writerow(HEADER)
        w.writerow([now.strftime("%Y-%m-%dT%H:%M:%SZ"), round(raw, 2), round(mark, 2),
                    round(total_now, 2), round(total_adj, 2), round(total_adj - total_now, 2),
                    n_pos, n_near, n_redeem, round(near_face, 2), pinned, round(air, 2)])
    print(f"{now:%Y-%m-%d %H:%M} UTC | CURRENT ${total_now:,.2f} "
          f"(cash ${raw:,.2f} + positions ${mark:,.2f}) | ADJUSTED ${total_adj:,.2f} "
          f"(+${total_adj-total_now:,.2f} from {n_near}/{n_pos} near-certain @100%)")
    # per-position sidecar (public endpoints; never breaks the hourly capture above)
    # sidecar migration: pad older rows to the current width (air_usdc added 2026-12-14)
    if os.path.exists(POS_OUT):
        with open(POS_OUT) as f:
            pl = f.readline().strip()
        if pl.split(",")[0] != POS_HEADER[0] or len(pl.split(",")) < len(POS_HEADER):
            with open(POS_OUT) as f:
                sbody = f.readlines()
            if sbody and sbody[0].startswith("ts_utc"):
                sbody = sbody[1:]
            with open(POS_OUT, "w", newline="") as f:
                w = csv.writer(f)
                w.writerow(POS_HEADER)
                for ln in sbody:
                    cells = next(csv.reader([ln]))
                    w.writerow(cells + [""] * (len(POS_HEADER) - len(cells)))
    try:
        m2, cash_l, n_legs, nfail = capture_positions(rows, now.strftime("%Y-%m-%dT%H:%M:%SZ"))
        extra = f" | {nfail} leg(s) book-read failed" if nfail else ""
        print(f"POS-CAP n={n_legs} marked ${m2:,.2f} cashable@bid ${cash_l:,.2f} "
              f"air ${air:,.2f}{extra}")
    except Exception as e:
        print(f"pos-cap error: {type(e).__name__} {str(e)[:120]}")


if __name__ == "__main__":
    main()
