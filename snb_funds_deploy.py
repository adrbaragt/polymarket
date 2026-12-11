#!/usr/bin/env python3
"""snb_funds_deploy.py — deploys the imminent SNB redemption (~$40) into fast
maker-only carry the moment it lands in the prediction wallet.

Targets (equal weight), both near-certain BTC floors resolving within 31h:
  A) bitcoin-above-44k-on-december-10-2026   YES @ <=0.983  (resolves 17:00 UTC today)
  B) bitcoin-above-42k-on-december-11-2026   YES @ <=0.979  (resolves 17:00 UTC tomorrow)
At fire time each leg re-checks its live quote: post-only bid one tick under the
ask, only if the return still sits in [min_ret, ...] and cost <= max_cost; a leg
that has repriced out of band is skipped (never chase). Cutoff 15:00 UTC so the
cash never sleeps into resolution with nothing working for it; abort ping after.

Idempotent via snb_funds_state.json; Telegram on placement/abort. No secrets printed.
"""
import datetime as dt
import json
import os
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "snb_funds_state.json")
POLY_ENV = os.path.join(HERE, ".env")
TG_ENV = os.path.expanduser("~/.config/opencode-telegram-bot/.env")  # Adrbarocbot (migrated 2026-12-11; script currently DISABLED in cron)
MIN_FIRE = 25.0                      # spendable needed before deploying
CUTOFF = dt.datetime(2026, 12, 10, 15, 0, tzinfo=dt.UTC)
TARGETS = [
    {"slug": "bitcoin-above-44k-on-december-10-2026", "side": "Yes",
     "w": 0.5, "max_cost": 0.983, "min_ret": 0.015},
    {"slug": "bitcoin-above-42k-on-december-11-2026", "side": "Yes",
     "w": 0.5, "max_cost": 0.979, "min_ret": 0.018},
]


def env(path, key, default=""):
    try:
        for line in open(path):
            line = line.strip()
            if line.startswith(key + "=") and not line.startswith("#"):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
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
    req = urllib.request.Request("https://gamma-api.polymarket.com/markets?slug=" + slug,
                                 headers={"User-Agent": "snb-deploy/1.0"})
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
    now = dt.datetime.now(dt.UTC)
    import sys
    sys.path.insert(0, "/home/hermes/.local/lib/python3.12/site-packages")
    from py_clob_client_v2.client import ClobClient
    from py_clob_client_v2.clob_types import (BalanceAllowanceParams, AssetType, OrderArgsV2,
                                              OrderType, PartialCreateOrderOptions)
    from py_clob_client_v2.order_builder import BUY
    pk = env(POLY_ENV, "POLY_PK"); funder = env(POLY_ENV, "POLY_FUNDER")
    c = ClobClient("https://clob.polymarket.com", chain_id=137, key=pk, signature_type=3, funder=funder)
    c.set_api_creds(c.create_or_derive_api_key())
    b = c.get_balance_allowance(BalanceAllowanceParams(asset_type=AssetType.COLLATERAL))
    raw = int(b["balance"])/1e6
    oo = c.get_open_orders()
    reserved = sum(float(x["original_size"]) * float(x["price"]) for x in oo if x.get("side") == "BUY")
    spendable = raw - reserved
    print(f"{now:%m-%d %H:%M} UTC spendable ${spendable:,.2f} (need {MIN_FIRE})")
    if spendable < MIN_FIRE:
        if now >= CUTOFF:
            telegram("⚠️ SNB funds landed too late (<$25 uncommitted at cutoff) — nothing deployed.")
            json.dump({"done": True, "note": "late/insufficient"}, open(STATE, "w"))
        return
    placed, skipped = [], []
    for t in TARGETS:
        m = gamma(t["slug"])
        if not m or not m.get("acceptingOrders", False):
            skipped.append(f"{t['slug']}: not accepting")
            continue
        toks = json.loads(m["clobTokenIds"]); outs = json.loads(m["outcomes"])
        tok = toks[outs.index(t["side"])]
        if any(str(x.get("asset_id")) == str(tok) and x.get("side") == "BUY" for x in oo):
            skipped.append(f"{t['slug']}: bid already resting")
            continue
        px = round(float(m.get("bestAsk") or 1) - 0.001, 3)
        ret = (1 - px) / px
        if px > t["max_cost"] or ret < t["min_ret"]:
            skipped.append(f"{t['slug']}: repriced out of band (ask {px}, ret {ret:.2%})")
            continue
        usd = spendable * t["w"]
        size = round(usd / px, 2)
        args = OrderArgsV2(token_id=tok, price=px, size=size, side=BUY)
        try:
            try:
                r = c.create_and_post_order(args, order_type=OrderType.GTC, post_only=True)
            except Exception as e1:
                if "1271" in str(e1) or "signature" in str(e1).lower():
                    r = c.create_and_post_order(args, PartialCreateOrderOptions(version=3),
                                                order_type=OrderType.GTC, post_only=True)
                else:
                    raise
            placed.append(f"• {t['slug']} — BUY {size} {t['side']} @ {px} (${px*size:.2f}, {ret:.2%})")
        except Exception as e:
            skipped.append(f"{t['slug']}: {str(e)[:80]}")
    msg = f"🏦 SNB redemption deployed ({now:%m-%d %H:%M} UTC):\n" + "\n".join(placed or ["(nothing placed)"])
    if skipped:
        msg += "\nSkipped:\n" + "\n".join("• " + s for s in skipped)
    print(msg)
    telegram(msg)
    json.dump({"done": bool(placed), "note": "; ".join(skipped),
               "at": now.isoformat()}, open(STATE, "w"))


if __name__ == "__main__":
    main()
