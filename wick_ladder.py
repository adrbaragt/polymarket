#!/usr/bin/env python3
"""wick_ladder.py — crash-wick GTC ladder sleeve (owner-approved 2026-12-12).

Objective: park idle cash productively. Rest DEEP post-only buys (0.86-0.92)
under near-certain (fav-side bid >= 0.965), short-dated (6h-12d) markets. They
fill only on panic/news wicks; a filled wick on a >=97%-likely leg is ~8-14%
in hours. Untouched otherwise — strictly better than plain idle. Maker-only,
zero fees, GTC.

Governance (skill 5.7):
  * total footprint <= $125 across <= 5 legs, clip $25;
  * markets: dated 6h-12d, fav-side bid >= 0.965, volume >= $2k, non-sports,
    quiet-list clean (same blacklist as pilot; geopolitics/elections/charts/
    phrasemarkets all excluded), no crypto/GPU/box-office, one leg per event;
  * NO overlap with our book: every condition we hold a position in, every
    market with any resting order of ours, and every pilot-market slug is
    skipped — the ladder must add scenarios, never stack onto ones we hold;
  * cash guard: every run ensures raw - (foreign BUY reserves) - (ours) >= $50
    residual (covers the $30 floor + carry/pilot headroom); if short, cancel
    our largest wick until covered — carry outranks the ladder for cash;
  * fills are HELD TO RESOLUTION (no stop); realized tracked from positions-v2
    once settled; kill rule: sleeve realized < -$25 -> cancel all + freeze;
  * Telegram on place / fill / kill only (event-driven, no daily report);
  * secrets never printed. Tick size read per market before quoting (skill 6).

State: wick_state.json. Cron: 22 */6 * * * (de-collided with pilot :08/:38,
BO :13/:43, order_watch :41).
"""
import datetime as dt
import json
import math
import os
import re
import sys
import time
import urllib.parse
import urllib.request

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "wick_state.json")
GAMMA = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"
DATA = "https://data-api.polymarket.com"
TOTAL_CAP = 250.0   # ×2 owner 2026-12-25
CLIP = 50.0      # ×2 owner 2026-12-25
MAX_LEGS = 5
LIKELY_BID = 0.965          # fav-side best bid => >=97%-likely
WICK_LO, WICK_HI = 0.86, 0.92
RESIDUAL_BUFFER = 100.0  # ×2 owner 2026-12-25      # raw - all reserves after ours
KILL_REALIZED = -25.0
MIN_HRS, MAX_HRS = 6, 12 * 24
MIN_VOL = 2000.0
QUIET_BLACKLIST = re.compile(
    r"trump|biden|xi |hug|kiss|testif|congress|impeach|resign|elect|mayor|senat|"
    r"house seat|governor|earnings|beat|quarterly|oracle|nba|nfl|mlb|nhl|vs\.?|"
    r"say|says|tweet|post|phrase|word|eizenkot|israel|gaza|iran|ukraine|ceasefire|"
    r"tariff|sanction|nomina|confirm|candidate|democrat|republican|party|"
    r"district|runoff|primary|poll|favorab|approval|"
    r"netflix|spotify|billboard|chart|nielsen|streaming|box office|gross|"
    r"leaderboard|arena|best ai|ai model|gpt|gemini|claude|openrouter|market share|"
    r"marathon|peak viewers|viewership|twitch|subathon|mrbeast|streamer|"
    r"hormuz|google trends|trends|certif|speaker|attend|summit|delay|delayed|"   # permanent skip
    # R13 amendment (owner-ruled 2026-12-16): central-bank/rate DECISION and milestone
    # markets are event risk — the only scenario where a 0.92 wick bid fills is the
    # surprise that zeroes the favourite (fill-into-disaster). Chile Dec-2026 proved it.
    r"central bank|reserve bank|bank of|interest rate|rate cut|rate hike|rate decision|"
    r"monetary polic|fed\b|fomc|fdv\b|first to hit",
    re.I)                                # + news-wick vectors (a wick there = information)
CRYPTO_RX = re.compile(r"bitcoin|ethereum|btc|eth |solana|crypto|ornn|gpu|h200|b200|b300|h100", re.I)
BOXOFFICE_RX = re.compile(r"box office|opening weekend|domestic (release|debut)", re.I)
S = requests.Session()
S.headers.update({"User-Agent": "wick-ladder/1.0"})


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
    he = os.path.expanduser("~/.config/opencode-telegram-bot/.env")  # Adrbarocbot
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
    sys.path.insert(0, "/home/hermes/.local/lib/python3.12/site-packages")
    from py_clob_client_v2.client import ClobClient
    from py_clob_client_v2.clob_types import BalanceAllowanceParams, AssetType
    pk = env(os.path.join(HERE, ".env"), "POLY_PK")
    funder = env(os.path.join(HERE, ".env"), "POLY_FUNDER")
    last = None
    for attempt in range(4):
        try:
            c = ClobClient(CLOB, chain_id=137, key=pk, signature_type=3, funder=funder)
            c.set_api_creds(c.create_or_derive_api_key())
            raw = int(c.get_balance_allowance(BalanceAllowanceParams(asset_type=AssetType.COLLATERAL))["balance"]) / 1e6
            return c, funder, raw
        except Exception as e:
            last = e
            time.sleep(25 * (attempt + 1))   # concurrent same-minute key derivation gets 400
    raise last


def is_sports(event):
    tags = {str(t.get("slug", "")).lower() for t in (event.get("tags") or [])}
    return bool(tags & {"soccer", "football", "nhl", "nfl", "mlb", "nba", "tennis", "mma", "ufc",
                        "boxing", "cricket", "rugby", "golf", "esports", "basketball", "hockey",
                        "baseball", "uefa", "fifa", "epl", "f1", "nascar", "olympics", "mls"})


def load_state():
    try:
        st = json.load(open(STATE))
    except Exception:
        st = {}
    st.setdefault("legs", [])          # {cond, slug, q, token, fav, px, size, order_id, placed, status}
    st.setdefault("realized", 0.0)
    st.setdefault("filled_hist", [])
    st.setdefault("frozen", False)
    st.setdefault("frozen_reason", "")
    return st


def save_state(st):
    json.dump(st, open(STATE, "w"), indent=1)


def candidates(st, skip_conds):
    """dated 6h-12d events, fav side >=97%-likely, quiet, with liquid enough books."""
    now = dt.datetime.now(dt.UTC)
    evs, seen = [], set()
    for d in range(1, 13):
        lo = now.replace(hour=0, minute=0, second=0, microsecond=0) + dt.timedelta(days=d)
        hi = lo + dt.timedelta(days=1)
        page = S.get(f"{GAMMA}/events", params={"active": "true", "closed": "false", "limit": 100,
                  "end_date_min": lo.strftime("%Y-%m-%dT%H:%M:%SZ"),
                  "end_date_max": hi.strftime("%Y-%m-%dT%H:%M:%SZ"),
                  "order": "endDate", "ascending": "true"}, timeout=40).json()
        for e in (page if isinstance(page, list) else []):
            if e.get("id") not in seen:
                seen.add(e.get("id"))
                evs.append(e)
    out, used_ev = [], set()
    for e in evs:
        title = str(e.get("title") or "")
        if is_sports(e) or QUIET_BLACKLIST.search(title) or CRYPTO_RX.search(title) \
           or BOXOFFICE_RX.search(title) or e.get("id") in used_ev:
            continue
        for m in (e.get("markets") or []):
            if not m.get("acceptingOrders"):
                continue
            q = str(m.get("question") or "")
            if QUIET_BLACKLIST.search(q) or CRYPTO_RX.search(q) or BOXOFFICE_RX.search(q):
                continue
            cid = m.get("conditionId") or m.get("condition_id")
            if not cid or cid in skip_conds:
                continue
            try:
                end = dt.datetime.fromisoformat(m["endDate"].replace("Z", "+00:00"))
                bid, ask = float(m.get("bestBid") or 0), float(m.get("bestAsk") or 1)
                vol = float(m.get("volume") or 0)
                outs = json.loads(m.get("outcomes") or '["Yes","No"]')
                toks = json.loads(m.get("clobTokenIds") or "[]")
            except Exception:
                continue
            hrs = (end - now).total_seconds() / 3600
            if not (MIN_HRS <= hrs <= MAX_HRS) or vol < MIN_VOL or not toks:
                continue
            mid = (bid + ask) / 2
            if mid >= 0.5:                          # YES is the favourite
                fav_tok, fav_bid, fav = toks[outs.index("Yes")] if "Yes" in outs else None, bid, "YES"
            else:                                   # NO is the favourite
                if "No" not in outs:
                    continue
                fav_tok, fav_bid, fav = toks[outs.index("No")], 1 - ask, "NO"
            if not fav_tok or fav_bid < LIKELY_BID:
                continue
            out.append({"cond": cid, "slug": m.get("slug"), "q": q[:70], "event": title[:50],
                        "event_id": str(e.get("id")),
                        "token": str(fav_tok), "fav": fav, "fav_bid": round(fav_bid, 3),
                        "hrs": round(hrs, 1), "vol": int(vol)})
            used_ev.add(e.get("id"))
            break
    out.sort(key=lambda r: (-r["fav_bid"], -r["vol"]))
    return out


def snap_floor(px, tick):
    # float landmine guard (bug-hunt 2026-12-12): naive int(px/tick) misfloors values like
    # 0.89/0.01 = 88.9999..; epsilon before floor keeps us on the true tick.
    return round(math.floor(px / tick + 1e-9) * tick, 4)


def wick_price(fav_bid, tick):
    px = min(WICK_HI, max(WICK_LO, fav_bid - 0.07))
    return snap_floor(px, tick)


def place(c, tok, px, size):
    from py_clob_client_v2.clob_types import OrderArgsV2, OrderType, PartialCreateOrderOptions
    from py_clob_client_v2.order_builder import BUY
    args = OrderArgsV2(token_id=tok, price=px, size=round(size, 1), side=BUY)
    for _ in range(2):
        try:
            try:
                r = c.create_and_post_order(args, order_type=OrderType.GTC, post_only=True)
            except Exception as e1:
                if "1271" in str(e1) or "signature" in str(e1).lower():
                    r = c.create_and_post_order(args, PartialCreateOrderOptions(version=3),
                                                order_type=OrderType.GTC, post_only=True)
                else:
                    raise
            return r.get("orderID") or r.get("orderId")
        except Exception as e:
            print("place failed:", str(e)[:110])
            return None
    return None


def main(dry=False):
    now = dt.datetime.now(dt.UTC)
    st = load_state()
    c, funder, raw = client()
    open_orders = c.get_open_orders()
    open_ids = {o["id"] for o in open_orders}
    ours = {l["order_id"] for l in st["legs"] if l.get("order_id")}
    foreign_res = sum(float(o.get("original_size") or 0) * float(o["price"])
                      for o in open_orders if o["side"] == "BUY" and o["id"] not in ours)
    # settled-leg bookkeeping: positions-v2 realized once markets resolve
    try:
        pos = S.get(f"{DATA}/v2/positions", params={"user": funder, "limit": 100}, timeout=30).json()
        pos = pos.get("data") or []
    except Exception:
        pos = []
    cond2pos = {p.get("condition_id"): p for p in pos}
    settled = []
    for l in st["legs"]:
        p = cond2pos.get(l["cond"])
        if l["status"] == "resting" and l["order_id"] not in open_ids:
            filled = float(p.get("current_size") or 0) if p else 0.0
            if filled >= l["size"] * 0.5:
                l["status"] = "filled_held"
                st["filled_hist"].append({"q": l["q"], "px": l["px"], "size": l["size"],
                                          "ts": now.isoformat()})
                msg = (f"\u26a1 WICK FILLED: {l['q'][:50]} | {l['fav']} {l['size']:.0f} sh @ "
                       f"{l['px']} (${l['px']*l['size']:.2f}) \u2192 held to resolution")
                print(msg); telegram(msg) if not dry else None
            else:
                l["status"] = "gone"                # cancelled (ours or exchange) without real fill
                rest_sh = float(p.get("current_size") or 0) if p else 0.0
                if rest_sh > 0.5:                   # partial-fill-then-cancel: shares exist but
                    telegram(f"⚠️ WICK leg left the book with {rest_sh:.1f} untracked sh held: "
                             f"{l['q'][:44]} — redeem at resolution as normal")
        if l["status"] == "filled_held" and p and str(p.get("status", "")).upper() == "REDEEMABLE":
            rp = float(p.get("realized_pnl") or p.get("total_pnl") or 0)   # realized can lag; total_pnl settles at resolution
            l["status"] = "settled"
            l["realized_delta"] = rp
            st["realized"] += rp
            telegram(f"\u2611\ufe0f WICK settled: {l['q'][:50]} | realized ${rp:+.2f} | "
                     f"sleeve realized ${st['realized']:+.2f}")
        if l["status"] in ("gone", "settled"):
            settled.append(l)
    for l in settled:
        st["legs"].remove(l)

    # kill rule
    if not st["frozen"] and st["realized"] < KILL_REALIZED:
        for l in st["legs"]:
            if l["status"] == "resting" and l["order_id"] in open_ids:
                try:
                    c.cancel_orders([l["order_id"]])
                except Exception:
                    pass
        st["frozen"] = True
        st["frozen_reason"] = f"realized ${st['realized']:+.2f} < {KILL_REALIZED}"
        telegram(f"\U0001f6d1 WICK LADDER FROZEN: {st['frozen_reason']} — all ladders cancelled, "
                 "filled legs held to resolution")
        save_state(st)
        return

    # cash guard: carry/pilot/BO outrank the ladder
    mine_res = sum(l["px"] * l["size"] for l in st["legs"]
                   if l["status"] == "resting" and l["order_id"] in open_ids)
    while raw - foreign_res - mine_res < RESIDUAL_BUFFER:
        rest = sorted([l for l in st["legs"] if l["status"] == "resting" and l["order_id"] in open_ids],
                      key=lambda l: -l["px"] * l["size"])
        if not rest:
            break
        l = rest[0]
        try:
            c.cancel_orders([l["order_id"]])
            l["status"] = "cash_guard"
            st["legs"].remove(l)
            mine_res -= l["px"] * l["size"]
            telegram(f"\U0001f4b0 Wick ladder trimmed for cash headroom: {l['q'][:44]}")
        except Exception:
            break

    # deploy
    deployed = mine_res
    slots = [l for l in st["legs"] if l["status"] == "resting"]
    if not st["frozen"]:
        skip_conds = {l["cond"] for l in st["legs"]} | set(cond2pos) | \
                     {o.get("market") for o in open_orders}
        try:
            pstate = json.load(open(os.path.join(HERE, "rewards_pilot_state.json")))
            pilot_slugs = {m.get("slug") for m in pstate.get("markets", [])}
        except Exception:
            pilot_slugs = set()
        pilot_ev = set()
        for mslug in pilot_slugs:      # whole EVENT is off-limits: sibling bands (e.g. Chile
            try:                       # "decrease") are the same scenario, not a diversifier
                det = S.get(f"{GAMMA}/markets", params={"slug": mslug}, timeout=25).json()
                d0 = det[0] if det else {}
                if d0.get("slug") != mslug:     # skill 6: wrong-slug lookups silently return junk
                    continue
                for evx in (d0.get("events") or []):
                    pilot_ev.add(str(evx.get("id")))
            except Exception:
                pass
        cands = [x for x in candidates(st, skip_conds)
                 if x["slug"] not in pilot_slugs and x["event_id"] not in pilot_ev]
        for cand in cands:
            if len([l for l in st["legs"] if l["status"] == "resting"]) >= MAX_LEGS \
               or deployed >= TOTAL_CAP - CLIP * 0.4:
                break
            tick = 0.01
            try:
                det = S.get(f"{GAMMA}/markets", params={"slug": cand["slug"]}, timeout=25).json()
                tick = float((det[0] if det else {}).get("orderPriceMinTickSize") or 0.01)
            except Exception:
                pass
            px = wick_price(cand["fav_bid"], tick)
            if px < WICK_LO - 1e-9:
                continue
            size = round(CLIP / px, 1)
            cost = px * size
            if deployed + cost > TOTAL_CAP:
                continue
            # bug-hunt fix 2026-12-12: never re-post ladders back into cash the guard just
            # yielded for carry/pilot (guard-cancel -> redeploy oscillation)
            if raw - foreign_res - deployed - cost < RESIDUAL_BUFFER:
                continue
            if dry:
                print(f"  DRY {cand['fav']} {size} @ {px} (${cost:.2f}) {cand['hrs']}h "
                      f"favbid {cand['fav_bid']} vol ${cand['vol']} | {cand['q'][:52]}")
                deployed += cost
                continue
            oid = place(c, cand["token"], px, size)
            if oid:
                st["legs"].append({"cond": cand["cond"], "slug": cand["slug"], "q": cand["q"],
                                   "token": cand["token"], "fav": cand["fav"], "px": px,
                                   "size": size, "order_id": oid, "placed": now.isoformat(),
                                   "status": "resting"})
                deployed += cost
                msg = (f"\U0001fa98 WICK placed: {cand['q'][:48]} | {cand['fav']} {size} sh @ {px} "
                       f"(${cost:.2f}), resolves in {cand['hrs']:.0f}h, fav bid {cand['fav_bid']}")
                print(msg); telegram(msg)
    save_state(st)
    print(f"wick: raw ${raw:.2f} foreign ${foreign_res:.2f} ours ${mine_res:.2f} | "
          f"legs {len([l for l in st['legs'] if l['status']=='resting'])} deployed ${deployed:.2f} "
          f"realized ${st['realized']:+.2f} frozen {st['frozen']}")


if __name__ == "__main__":
    main(dry="--dry-run" in sys.argv)
