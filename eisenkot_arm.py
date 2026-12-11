#!/usr/bin/env python3
"""One-shot armed order: once the December Fed decision market has RESOLVED
(cash recycling back to collateral), rest a maker bid on the Eisenkot
"next PM of Israel" YES at 0.976 x153 (~$149), expecting the Thursday Dec 10
swearing-in to pay $1.00.

Guards:
  - aborts (Telegram) after ABORT_AT with nothing placed (vote may be underway);
  - refuses to bid if the live ask has already run past 0.980 (no edge left);
  - requires >= MIN_SPENDABLE truly-uncommitted USDC (raw minus resting bids);
  - refuses to place twice (state file + open-order scan).

Idempotent; marks done in eisenkot_arm_state.json; Telegram on place/abort.
"""
import json
import os
import urllib.parse
import urllib.request
import datetime as dt

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "eisenkot_arm_state.json")
POLY_ENV = os.path.join(HERE, ".env")
TG_ENV = os.path.expanduser("~/.config/opencode-telegram-bot/.env")  # Adrbarocbot (migrated 2026-12-11; script currently DISABLED in cron)

FED_SLUG = "will-the-fed-increase-interest-rates-by-25-bps-after-the-december-2026-meeting-20260729232808636"
EIS_SLUG = "will-gadi-eizenkot-be-the-next-prime-minister-of-israel"
PX, SIZE = 0.976, 153.0
MIN_SPENDABLE = PX * SIZE + 1.0   # notional + $1 buffer
MAX_ASK_OK = 0.980                # only bid while edge (>= ~2%) remains
ABORT_AT = dt.datetime(2026, 12, 10, 10, 0, tzinfo=dt.UTC)  # before the Knesset vote window


def env(path, key, default=""):
    for line in open(path):
        line = line.strip()
        if line.startswith(key + "=") and not line.startswith("#"):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return default


def telegram(text):
    token = env(TG_ENV, "TELEGRAM_BOT_TOKEN")
    chat = env(TG_ENV, "TELEGRAM_ALLOWED_USER_ID") or env(TG_ENV, "TELEGRAM_HOME_CHANNEL") or env(TG_ENV, "TELEGRAM_ALLOWED_USERS").split(",")[0]
    data = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=data)
    try:
        return bool(json.load(urllib.request.urlopen(req, timeout=30)).get("ok"))
    except Exception as e:
        print("telegram error:", str(e)[:120])
        return False


def gamma(slug):
    req = urllib.request.Request(
        "https://gamma-api.polymarket.com/markets?slug=" + slug,
        headers={"User-Agent": "eis/1.0"})
    j = json.load(urllib.request.urlopen(req, timeout=30))
    return j[0] if j else None


def finish(done, note):
    json.dump({"done": done, "note": note,
               "at": dt.datetime.now(dt.UTC).isoformat()}, open(STATE, "w"))


def main():
    if os.path.exists(STATE):
        try:
            if json.load(open(STATE)).get("done"):
                return
        except Exception:
            pass
    now = dt.datetime.now(dt.UTC)

    fed = gamma(FED_SLUG)
    # gamma drops closed markets from the slug endpoint entirely: an empty lookup
    # (or closed / not-accepting flags) all mean the Fed decision is done
    fed_resolved = (fed is None) or bool(fed.get("closed")) or (not fed.get("acceptingOrders", True))
    print(f"{now:%m-%d %H:%M} UTC fed resolved: {fed_resolved}"
          + (f" (bid/ask {fed.get('bestBid')}/{fed.get('bestAsk')},uma {fed.get('umaResolutionStatus')})" if fed else ""))
    if not fed_resolved:
        if now >= ABORT_AT:
            telegram("⛔ Eisenkot armed order aborted: Fed market still unresolved at "
                     f"{now:%m-%d %H:%M} UTC (Knesset vote may already be underway). Nothing placed.")
            finish(True, "aborted: fed unresolved past deadline")
        return

    eis = gamma(EIS_SLUG)
    if not eis or not eis.get("acceptingOrders", False) or eis.get("closed"):
        telegram("⛔ Eisenkot armed order aborted: market no longer accepting orders. Nothing placed.")
        finish(True, "aborted: eis market closed")
        return
    ask = float(eis.get("bestAsk") or 1.0)
    print(f"eis bid/ask: {eis.get('bestBid')}/{ask}")
    # bid under the live ask so post-only never crosses; cap at the approved 0.976,
    # and stand down entirely if the price has moved enough to kill the carry edge
    px = min(PX, round(ask - 0.001, 3))
    if px < 0.95:
        telegram(f"⛔ Eisenkot armed order skipped: ask {ask:.3f} moved (bid would be {px:.3f}) "
                 "— edge gone / market repriced. Nothing placed; held position unaffected.")
        finish(True, f"skipped: price moved {ask}")
        return
    if ask > MAX_ASK_OK:
        telegram(f"⛔ Eisenkot armed order skipped: ask already {ask:.3f} — the >=2% edge is gone. "
                 "Nothing placed (your 100 held shares unaffected).")
        finish(True, f"skipped: ask {ask} > {MAX_ASK_OK}")
        return

    import sys
    sys.path.insert(0, "/home/hermes/.local/lib/python3.12/site-packages")
    from py_clob_client_v2.client import ClobClient
    from py_clob_client_v2.clob_types import (BalanceAllowanceParams, AssetType, OrderArgsV2,
                                              OrderType, PartialCreateOrderOptions)
    from py_clob_client_v2.order_builder import BUY

    pk = env(POLY_ENV, "POLY_PK"); funder = env(POLY_ENV, "POLY_FUNDER")
    sig = int(env(POLY_ENV, "POLY_SIG_TYPE", "3"))
    c = ClobClient("https://clob.polymarket.com", chain_id=137, key=pk, signature_type=sig, funder=funder)
    c.set_api_creds(c.create_or_derive_api_key())

    outs = json.loads(eis["outcomes"]); toks = json.loads(eis["clobTokenIds"])
    tok = toks[outs.index("Yes")]

    oo = c.get_open_orders()
    if any(str(x.get("asset_id")) == str(tok) and x.get("side") == "BUY" for x in oo):
        finish(True, "already resting a bid on this token")
        print("bid already resting — done")
        return
    reserved = sum(float(x["original_size"]) * float(x["price"]) for x in oo if x.get("side") == "BUY")
    bal = c.get_balance_allowance(BalanceAllowanceParams(asset_type=AssetType.COLLATERAL))
    spendable = int(bal["balance"]) / 1e6 - reserved
    print(f"spendable (raw minus {reserved:.2f} reserved): {spendable:.2f} (need {MIN_SPENDABLE:.2f})")
    if spendable < MIN_SPENDABLE:
        return  # cash still on its way back (other baskets resolving); retry next cycle

    order_args = OrderArgsV2(token_id=tok, price=px, size=SIZE, side=BUY)
    try:
        try:
            r = c.create_and_post_order(order_args, order_type=OrderType.GTC, post_only=True)
        except Exception as e1:
            if "1271" in str(e1) or "signature" in str(e1).lower():
                r = c.create_and_post_order(order_args, PartialCreateOrderOptions(version=3),
                                            order_type=OrderType.GTC, post_only=True)
            else:
                raise
    except Exception as e:
        print("place FAILED:", str(e)[:200])
        if "signature" in str(e).lower() or "1271" in str(e):
            telegram("⚠️ Eisenkot armed order failed to sign (unexpected). Will retry next cycle; "
                     "manual placement is fine too: BUY 153 YES @ 0.976.")
        return

    if r.get("status") in ("live", "matched", "delayed"):
        telegram(f"🇮🇱 Eisenkot order placed: BUY {SIZE:.0f} YES @ {px} "
                 f"(${px*SIZE:.2f}) — status {r.get('status')}. Fed resolved, cash recycled. "
                 "Pays $153 if sworn-in by Friday; watcher will ping on fill.")
        finish(True, f"placed {r.get('status')} {r.get('orderID','')}")
    else:
        print("unexpected response:", r)


if __name__ == "__main__":
    main()
