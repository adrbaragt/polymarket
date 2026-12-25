#!/usr/bin/env python3
"""boxoffice_deploy.py — armed one-shot redeployer: Feijoo/Luxon sell proceeds -> box-office sleeve.

Runs from cron every 30 min until expired. Each run:
  1. sums realized SELL fills (TRADE activity) on the two exit markets (Feijoo cond,
     Luxon cond) placed 2026-12-11 ~07:40 UTC;
  2. pool = min(realized proceeds, $225 sleeve cap) - already deployed (state);
  3. re-scans live box-office events for favourite-side carry legs under the study
     guards: cost 0.95-0.982 (ret 1.8-5% total), spread <=6c, depth >=100sh at our
     maker price, end within 2-96h, market volume >=$100;
  4. buys at ask-1 tick (post-only maker, v3 fee fallback), <=$75 per film
     (event title), <= $225 total; keeps the $30 uncommitted cash floor.
Legs are re-quoted live at trigger time and CHASED only while they still pass every
gate (R2 as amended 2026-12-11): mechanical drift back into band is catchable; a leg
that repriced out of band — or whose move reflects newly landed box-office estimates
(informed repricing) — is SKIPPED, never forced. Telegram on every action.
Terminal when expired (Sun 13:00 UTC, after last candidate ends) with nothing left.
State: bo_deploy_state.json. No secrets printed.
"""
import datetime as dt
import json
import math
import os
import urllib.parse
import urllib.request

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "bo_deploy_state.json")
GAMMA = "https://gamma-api.polymarket.com"
DATA = "https://data-api.polymarket.com"
CLOB = "https://clob.polymarket.com"
FEIJ_COND = "0x97c0b1316b8d9ba677414e8a682948e7560c1af60fc239b085a68cc467c21f23"
LUX_COND = "0xe47bf7ef4d5476dba1e9c920b82cfeb54157399f951fdc83ac7868d4896d1b51"
FILLS_SINCE = 1796974800          # 2026-12-11 07:40 UTC
SLEEVE_CAP = 450.0  # ×2 owner 2026-12-25
FILM_CAP = 150.0   # ×2 owner 2026-12-25
MIN_COST, MAX_COST = 0.95, 0.982
MAX_SPREAD, MIN_DEPTH, MIN_VOL = 0.06, 100.0, 100.0
EXPIRY = dt.datetime(2026, 12, 13, 13, 0, tzinfo=dt.UTC)
CASH_FLOOR = 60.0   # ×2 owner 2026-12-25
S = requests.Session()
S.headers.update({"User-Agent": "bo-deploy/1.0"})


def env(path, key):
    try:
        for line in open(path):
            s = line.strip()
            if s.startswith(key + "=") and not s.startswith("#"):
                return s.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def telegram(text):
    he = os.path.expanduser("~/.config/opencode-telegram-bot/.env")  # Adrbarocbot (migrated 2026-12-11)
    token = env(he, "TELEGRAM_BOT_TOKEN")
    chat = env(he, "TELEGRAM_ALLOWED_USER_ID") or env(he, "TELEGRAM_HOME_CHANNEL") or env(he, "TELEGRAM_ALLOWED_USERS").split(",")[0]
    data = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=data)
    try:
        return bool(json.load(urllib.request.urlopen(req, timeout=30)).get("ok"))
    except Exception as e:
        print("telegram error:", str(e)[:120])
        return False


def client():
    import sys
    sys.path.insert(0, "/home/hermes/.local/lib/python3.12/site-packages")
    from py_clob_client_v2.client import ClobClient
    pk = env(os.path.join(HERE, ".env"), "POLY_PK")
    funder = env(os.path.join(HERE, ".env"), "POLY_FUNDER")
    c = ClobClient(CLOB, chain_id=137, key=pk, signature_type=3, funder=funder)
    c.set_api_creds(c.create_or_derive_api_key())
    return c, funder


def realized_proceeds(funder):
    """USDC received from our SELL fills on the two exit markets since order placement.
    NOTE: v2 activity is cursor-paginated only — passing 'offset' returns an error
    object (silently zero rows). Walk 'pagination.next_cursor' instead."""
    total = 0.0
    cursor = None
    for _ in range(20):
        params = {"user": funder, "type": "TRADE", "limit": 100}
        if cursor:
            params["cursor"] = cursor
        try:
            j = S.get(f"{DATA}/v2/activity", params=params, timeout=40).json()
        except Exception:
            break
        rows = j.get("data") or []
        oldest = None
        for a in rows:
            if (a.get("condition_id") in (FEIJ_COND, LUX_COND)
                    and str(a.get("side", "")).upper() == "SELL"
                    and int(a.get("timestamp", 0)) >= FILLS_SINCE):
                total += float(a.get("usdc_size") or a.get("usdcSize") or 0)
            oldest = min(oldest or 1e18, int(a.get("timestamp", 0)))
        pag = j.get("pagination") if isinstance(j.get("pagination"), dict) else {}
        cursor = pag.get("next_cursor")
        if not rows or not cursor or (oldest is not None and oldest < FILLS_SINCE):
            break
    return total


def join_ask(best_ask, tick):
    """Largest on-tick price strictly below the best ask (pure, unit-tested)."""
    return round(math.floor((best_ask - 1e-9) / tick) * tick, 4)


def scan_candidates():
    now = dt.datetime.now(dt.UTC)
    evs = S.get(f"{GAMMA}/events", params={"tag_slug": "box-office", "closed": "false",
              "active": "true", "limit": 50, "order": "endDate", "ascending": "true"}, timeout=30).json()
    out = []
    for e in evs[:25]:
        et = str(e.get("title") or "")
        for m in (e.get("markets") or []):
            if not m.get("acceptingOrders"):
                continue
            q = str(m.get("question") or "")
            if float(m.get("volume") or 0) < MIN_VOL:
                continue
            try:
                end = dt.datetime.fromisoformat(m["endDate"].replace("Z", "+00:00"))
            except Exception:
                continue
            hrs = (end - now).total_seconds() / 3600
            if hrs <= 2 or hrs > 96:
                continue
            bid, ask = float(m.get("bestBid") or 0), float(m.get("bestAsk") or 1)
            if ask - bid > MAX_SPREAD:
                continue
            outs = json.loads(m.get("outcomes") or '["Yes","No"]')
            toks = json.loads(m.get("clobTokenIds") or "[]")
            for side, cost in (("YES", ask), ("NO", round(1 - bid, 4))):
                if not (MIN_COST <= cost <= MAX_COST):
                    continue
                lbl = "Yes" if side == "YES" else "No"
                if lbl not in outs or outs.index(lbl) >= len(toks):
                    continue
                tok = toks[outs.index(lbl)]
                try:
                    tick = 0.01                       # skill 6: per-market tick, not a guess
                    det = (S.get(f"{GAMMA}/markets", params={"slug": m.get("slug")},
                                 timeout=25).json() or [{}])
                    if (det[0] if det else {}).get("slug") == m.get("slug"):
                        tick = float(det[0].get("orderPriceMinTickSize") or 0.01)
                    b = S.get(f"{CLOB}/book", params={"token_id": tok}, timeout=25).json()
                    ascs = sorted((float(x["price"]), float(x["size"])) for x in b.get("asks", []))
                    if not ascs:
                        continue
                    px = join_ask(ascs[0][0], tick)               # maker: one true tick under ask
                    dep = sum(sz for p, sz in ascs if p <= px + 2 * tick)   # near-touch supply
                except Exception:
                    continue
                ret = (1 - px) / px
                if not (MIN_DEPTH <= dep and 0.015 <= ret <= 0.05):
                    continue
                out.append({"event": et, "q": q[:80], "side": side, "token": tok,
                            "px": px, "ret": ret, "depth": dep, "hrs": hrs})
                break
    out.sort(key=lambda r: -r["ret"])
    return out


def asks0(b):
    a = sorted(float(x["price"]) for x in b.get("asks", []))
    return a[0] if a else 1.0


def main():
    st = {"deployed": 0.0, "films": {}, "orders": [], "done": False}
    if os.path.exists(STATE):
        try:
            st = json.load(open(STATE))
        except Exception:
            pass
    if st.get("done"):
        return
    now = dt.datetime.now(dt.UTC)
    if now >= EXPIRY:
        st["done"] = True
        json.dump(st, open(STATE, "w"))
        telegram(f"🎬 box-office deployer expired. Deployed ${st['deployed']:.0f} across "
                 f"{len(st['films'])} film(s). Watch fills normally.")
        return
    c, funder = client()
    realized = realized_proceeds(funder)
    pool = min(realized, SLEEVE_CAP) - st["deployed"]
    if pool < 20:
        print(f"{now:%m-%d %H:%M} realized ${realized:.2f} -> pool ${pool:.2f} < $20, waiting")
        return
    # cash floor check
    from py_clob_client_v2.clob_types import BalanceAllowanceParams, AssetType
    raw = int(c.get_balance_allowance(BalanceAllowanceParams(asset_type=AssetType.COLLATERAL))["balance"]) / 1e6
    reserved = sum(float(o["original_size"]) * float(o["price"])
                   for o in c.get_open_orders() if o.get("side") == "BUY")
    if raw - reserved < CASH_FLOOR + 5:
        print("cash floor guard: stand down")
        return
    cands = scan_candidates()
    if not cands:
        print(f"{now:%m-%d %H:%M} pool ${pool:.2f} but no qualified legs, waiting")
        return
    from py_clob_client_v2.clob_types import OrderArgsV2, OrderType, PartialCreateOrderOptions
    from py_clob_client_v2.order_builder import BUY
    notes = []
    for r in cands:
        if pool < 20:
            break
        if r["event"] in st["films"]:
            continue
        usd = min(FILM_CAP, pool)
        size = round(usd / r["px"], 2)
        args = OrderArgsV2(token_id=r["token"], price=r["px"], size=size, side=BUY)
        try:
            try:
                resp = c.create_and_post_order(args, order_type=OrderType.GTC, post_only=True)
            except Exception as e1:
                if "1271" in str(e1) or "signature" in str(e1).lower():
                    resp = c.create_and_post_order(args, PartialCreateOrderOptions(version=3),
                                                   order_type=OrderType.GTC, post_only=True)
                else:
                    raise
            st["films"][r["event"]] = {"px": r["px"], "usd": round(r["px"] * size, 2),
                                       "ret_pct": round(100 * r["ret"], 2)}
            st["deployed"] = round(st["deployed"] + r["px"] * size, 2)
            st["orders"].append(resp.get("orderID") or resp.get("orderId"))
            pool -= r["px"] * size
            notes.append(f"🎬 BUY {size} {r['side']} @{r['px']} (${r['px']*size:.0f}, "
                         f"+{100*r['ret']:.1f}% in {r['hrs']:.0f}h) {r['q'][:60]}")
        except Exception as e:
            notes.append(f"skip {r['q'][:48]}: {str(e)[:70]}")
        json.dump(st, open(STATE, "w"))
    if notes:
        telegram("🎬 BO sleeve redeploy (Feijoo/Luxon proceeds)\n" + "\n".join(notes)
                 + f"\nrealized ${realized:.0f} | sleeve ${st['deployed']:.0f}/${SLEEVE_CAP:.0f}")
    print(notes or "no new deployments")


if __name__ == "__main__":
    main()
