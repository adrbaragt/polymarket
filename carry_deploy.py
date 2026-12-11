#!/usr/bin/env python3
"""Carry-basket deploy bot: waits for the Chiesa $200 redemption, then rests
four maker orders (fee-free) on Polymarket:

  1. Fed +25bps Dec — YES  ~0.979 x51   (resolves tonight)
  2. BTC dip $34k week — NO ~0.978 x41
  3. ETH dip $900 week — NO ~0.978 x41
  4. LA-05 Republican — YES  0.966 x25

Idempotent: marks itself done in carry_deploy_state.json after placing.
Logs to carry_deploy.log; Telegram ping on placement. Never prints secrets.
"""
import json
import os
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "carry_deploy_state.json")
POLY_ENV = os.path.join(HERE, ".env")
TG_ENV = os.path.expanduser("~/.config/opencode-telegram-bot/.env")  # Adrbarocbot (migrated 2026-12-11; script currently DISABLED in cron)

MIN_FREE = 195.0  # collateral needed for all five baskets

BASKETS = [
    # key, side ("YES"/"NO"), size, slug (used for the acceptingOrders re-check)
    ("fed", "YES", 51.0, "will-the-fed-increase-interest-rates-by-25-bps-after-the-december-2026-meeting-20260729232808636"),
    ("btc34", "NO", 41.0, "will-bitcoin-dip-to-34k-december-7-13-2026"),
    ("eth900", "NO", 41.0, "will-ethereum-dip-to-900-december-7-13-2026"),
    ("la05", "YES", 25.0, "will-the-republican-party-win-the-la-05-house-seat"),
    ("btc52", "NO", 40.0, "bitcoin-above-52k-on-december-10-2026"),
]
# only enter the far-strike BTC52 carry while it is still far (NO cost >= this)
BASKET_MIN_COST = {"btc52": 0.95}
TICK = 0.001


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
        headers={"User-Agent": "carry/1.0"})
    j = json.load(urllib.request.urlopen(req, timeout=30))
    return j[0] if j else None


def main():
    st = {}
    if os.path.exists(STATE):
        try:
            st = json.load(open(STATE))
        except Exception:
            st = {}
    if st.get("done"):
        return
    done_keys = set(st.get("keys_done", []))
    if len(done_keys) >= len(BASKETS):
        st["done"] = True
        json.dump(st, open(STATE, "w"))
        return

    import sys
    sys.path.insert(0, "/home/hermes/.local/lib/python3.12/site-packages")
    from py_clob_client_v2.client import ClobClient
    from py_clob_client_v2.clob_types import (BalanceAllowanceParams, AssetType, OrderArgsV2,
                                              OrderType, PartialCreateOrderOptions)
    from py_clob_client_v2.order_builder import BUY, SELL  # noqa

    pk = env(POLY_ENV, "POLY_PK"); funder = env(POLY_ENV, "POLY_FUNDER")
    sig = int(env(POLY_ENV, "POLY_SIG_TYPE", "3"))
    c = ClobClient("https://clob.polymarket.com", chain_id=137, key=pk, signature_type=sig, funder=funder)
    c.set_api_creds(c.create_or_derive_api_key())
    bal = c.get_balance_allowance(BalanceAllowanceParams(asset_type=AssetType.COLLATERAL))
    free = int(bal["balance"]) / 1e6
    print(f"free USDC: {free:,.2f} (need {MIN_FREE})")
    if free < MIN_FREE:
        print("redemption not yet received; waiting for next run")
        return

    placed, skipped = [], []
    for key, side, size, slug in BASKETS:
        if key in done_keys:
            continue
        m = gamma(slug)
        if not m or not m.get("acceptingOrders", True):
            skipped.append(f"{key}: market not accepting orders")
            done_keys.add(key)  # terminal: it will never accept again
            continue
        bid = float(m.get("bestBid") or 0); ask = float(m.get("bestAsk") or 1)
        tick = float(m.get("orderPriceMinTickSize") or TICK)
        toks = json.loads(m.get("clobTokenIds") or "[]")
        outs = json.loads(m.get("outcomes") or "[]")
        tok = toks[outs.index("Yes")] if side == "YES" else toks[outs.index("No")]
        if side == "YES":
            px = round(ask - tick, 3) if ask - bid > tick else round(bid, 3)
        else:  # NO token: its ask = 1 - YES bid
            no_ask = round(1 - bid, 3); no_bid = round(1 - ask, 3)
            px = round(no_ask - tick, 3) if no_ask - no_bid > tick else no_bid
        floor = BASKET_MIN_COST.get(key)
        if floor is not None and px < floor:
            skipped.append(f"{key}: price moved ({px} < floor {floor}) - skipped")
            done_keys.add(key)  # terminal decision, do not retry next run
            continue
        ok = False
        for _try in range(4):
            try:
                try:  # fee-enabled markets need order version 3 (new exchange contract)
                    r = c.create_and_post_order(OrderArgsV2(token_id=tok, price=px, size=size, side=BUY),
                                                order_type=OrderType.GTC, post_only=True)
                except Exception as e1:
                    if "1271" in str(e1) or "signature" in str(e1).lower():
                        r = c.create_and_post_order(
                            OrderArgsV2(token_id=tok, price=px, size=size, side=BUY),
                            PartialCreateOrderOptions(version=3),
                            order_type=OrderType.GTC, post_only=True)
                    else:
                        raise
                placed.append(f"• {m.get('question', '')[:48]} — BUY {size:.0f} {side} @ {px} (${px*size:.2f})")
                ok = True
                done_keys.add(key)
                break
            except Exception as e:
                msg = str(e).lower()
                if "cross" in msg or "post" in msg:
                    px = round(px - tick, 3)
                    continue
                skipped.append(f"{key}: {str(e)[:80]}"); break
        if not ok:
            print(f"{key}: FAILED after retries")

    if placed or skipped:
        msg = "💸 Carry basket deploy update:\n" + ("\n".join(placed) if placed else "(nothing placed yet)")
        if skipped:
            msg += "\nSkipped:\n" + "\n".join(skipped)
        print(msg)
        telegram(msg)
    else:
        print("no terminal outcomes this run; will retry")
    st["keys_done"] = sorted(done_keys)
    st["done"] = len(done_keys) >= len(BASKETS)
    json.dump(st, open(STATE, "w"))


if __name__ == "__main__":
    main()
