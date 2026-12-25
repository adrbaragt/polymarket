#!/usr/bin/env python3
"""stash_carry.py — longer-horizon venue carry STASH (owner-approved 2026-12-13).

Objective: put idle cash to work at the best rate we can actually execute:
buy NEAR-CERTAIN fav-side shares at 0.955-0.985 on markets resolving 4-13
weeks out, maker-only, hold to resolution. ~1.5-4.5% absolute per leg (annualized
roughly 6-15%) with zero fees — beats every external safe venue (Coinbase 3.9%
only with paid membership, Kraken not CH-eligible, Aave Base 3.2%) without any
new custody or signing path. Governance decision on 2026-12-13 after measuring
all of them.

Rules (v1, sized by owner: stash $150 of the free cash, keep ~$150 working):
  * budget <= $150 total across <= 3 legs, clip $50, one leg per event;
  * horizon: 28d <= hours-to-market-end <= 91d; total market volume >= $5k;
  * favourite side bid >= 0.955 and ask <= 0.985 (pay <= 1 tick under ask);
  * spread <= 0.03 (thick enough to quote, thin enough that the ask is real);
  * quiet-list: same blacklist as the wick ladder (news/elections/geopolitics/
    charts/box-office) — a stash leg must be boring and mechanical. Crypto
    ALLOWED here (long-dated dip-below strikes are mechanical; the carry sleeve
    has resolved several profitably); sports excluded;
  * no overlap: skip every condition we already hold, every event of any
    resting order (wick/pilot/BO/stash) and any pilot event;
  * cash guard: never let raw cash minus (foreign reserves + wick reserves +
    ours) drop under $80 — the working sleeves outrank the stash; if short,
    cancel our largest resting stash leg;
  * re-quote discipline: while resting, if the fav bid falls < 0.945 the story
    moved -> cancel the leg (terminal, don't re-chase this condition);
  * fills HELD TO RESOLUTION (no stops; doctrine: 16.5% of late winners dip,
    a dip means nothing to a held-to-resolution carry);
  * kill rule: sleeve realized < -$60 -> cancel remaining resting legs + freeze;
  * Telegram on place / fill / resolve / kill (event-driven, no report).
State: stash_state.json. Cron: 52 */6 (de-collided: wick :22, pilot :08/:38,
BO :13/:43, order_watch :41). Secrets never printed.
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
STATE = os.path.join(HERE, "stash_state.json")
WICK_STATE = os.path.join(HERE, "wick_state.json")
PILOT_STATE = os.path.join(HERE, "rewards_pilot_state.json")
GAMMA = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"
DATA = "https://data-api.polymarket.com"

TOTAL_CAP = 300.0   # ×2 owner 2026-12-25
CLIP = 100.0     # ×2 owner 2026-12-25
MAX_LEGS = 3
MIN_HRS, MAX_HRS = 28 * 24, 91 * 24
FAV_BID_MIN = 0.955          # fav-side best bid floor (certainty floor)
ASK_MAX = 0.985              # never pay more (min 1.5% gross to $1)
SPREAD_MAX = 0.03
MIN_VOL = 5000.0
REQUOTE_BID = 0.945          # resting leg: fav bid below -> cancel (story moved)
RESIDUAL_BUFFER = 160.0  # ×2 owner 2026-12-25       # cash left after all reserves, working sleeves rank first
KILL_REALIZED = -60.0

QUIET_BLACKLIST = re.compile(
    r"trump|biden|xi |hug|kiss|testif|congress|impeach|resign|elect|mayor|senat|"
    r"house seat|governor|earnings|beat|quarterly|say|says|tweet|post|phrase|word|"
    r"israel|gaza|iran|ukraine|ceasefire|tariff|sanction|nomina|confirm|candidate|"
    r"democrat|republican|party|district|runoff|primary|poll|favorab|approval|"
    r"netflix|spotify|billboard|chart|nielsen|streaming|box office|gross|"
    r"leaderboard|arena|best ai|ai model|gpt|gemini|claude|openrouter|market share|"
    r"marathon|peak viewers|viewership|twitch|subathon|mrbeast|streamer|"
    r"hormuz|google trends|trends|certif|speaker|attend|summit|delay|delayed|"
    r"eizenkot", re.I)
CRYPTO_RX = re.compile(r"bitcoin|ethereum|btc|eth |solana|crypto", re.I)   # allowed
BOXOFFICE_RX = re.compile(r"box office|opening weekend|domestic (release|debut)", re.I)
S = requests.Session()
S.headers.update({"User-Agent": "stash-carry/1.0"})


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
    chat = (env(he, "TELEGRAM_ALLOWED_USER_ID") or env(he, "TELEGRAM_HOME_CHANNEL")
            or env(he, "TELEGRAM_ALLOWED_USERS").split(",")[0])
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
            raw = int(c.get_balance_allowance(
                BalanceAllowanceParams(asset_type=AssetType.COLLATERAL))["balance"]) / 1e6
            return c, funder, raw
        except Exception as e:
            last = e
            time.sleep(25 * (attempt + 1))   # api-key derive race de-collision
    raise last


def is_sports(event):
    tags = {str(t.get("slug", "")).lower() for t in (event.get("tags") or [])}
    return bool(tags & {"soccer", "football", "nhl", "nfl", "mlb", "nba", "tennis",
                        "mma", "ufc", "boxing", "cricket", "rugby", "golf", "esports",
                        "basketball", "hockey", "baseball", "uefa", "fifa", "epl",
                        "f1", "nascar", "olympics", "mls"})


def load_state():
    try:
        st = json.load(open(STATE))
    except Exception:
        st = {}
    st.setdefault("legs", [])          # cond,slug,q,token,fav,px,size,order_id,placed,status
    st.setdefault("dead_conds", [])    # cancelled-for-story / settled: never re-enter
    st.setdefault("realized", 0.0)
    st.setdefault("frozen", False)
    st.setdefault("frozen_reason", "")
    return st


def save_state(st):
    json.dump(st, open(STATE, "w"), indent=1)


def candidates(now, skip_conds):
    """4-13 week dated markets, fav 0.955+/ask <=0.985, quiet, liquid."""
    lo = now + dt.timedelta(days=28)
    hi = now + dt.timedelta(days=91)
    evs, seen = [], set()
    for offset in range(0, 300, 100):
        page = S.get(f"{GAMMA}/events", params={
            "active": "true", "closed": "false", "limit": 100, "offset": offset,
            "end_date_min": lo.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "end_date_max": hi.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "order": "volume24hr", "ascending": "false"}, timeout=40).json()
        got = page if isinstance(page, list) else []
        for e in got:
            if e.get("id") not in seen:
                seen.add(e.get("id"))
                evs.append(e)
        if len(got) < 100:
            break
    out, used_ev = [], set()
    for e in evs:
        title = str(e.get("title") or "")
        if is_sports(e) or QUIET_BLACKLIST.search(title) or BOXOFFICE_RX.search(title) \
           or e.get("id") in used_ev:
            continue
        for m in (e.get("markets") or []):
            if not m.get("acceptingOrders"):
                continue
            q = str(m.get("question") or "")
            if QUIET_BLACKLIST.search(q) or BOXOFFICE_RX.search(q):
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
            if mid >= 0.5:
                idx = outs.index("Yes") if "Yes" in outs else None
                fav, fav_bid, fav_ask = "YES", bid, ask
            else:
                idx = outs.index("No") if "No" in outs else None
                fav, fav_bid, fav_ask = "NO", round(1 - ask, 3), round(1 - bid, 3)
            if idx is None:
                continue
            if not (FAV_BID_MIN <= fav_bid and fav_ask <= ASK_MAX
                    and fav_ask - fav_bid <= SPREAD_MAX):
                continue
            out.append({"cond": cid, "slug": m.get("slug"), "q": q[:70],
                        "event": title[:50], "event_id": str(e.get("id")),
                        "token": str(toks[idx]), "fav": fav,
                        "fav_bid": round(fav_bid, 3), "fav_ask": round(fav_ask, 3),
                        "hrs": round(hrs, 1), "vol": int(vol)})
            used_ev.add(e.get("id"))
            break
    # prefer most-certain, then most liquid
    out.sort(key=lambda r: (-r["fav_bid"], -r["vol"]))
    return out


def snap_floor(px, tick):
    return round(math.floor(px / tick + 1e-9) * tick, 4)


def place(c, tok, px, size):
    from py_clob_client_v2.clob_types import OrderArgsV2, OrderType, PartialCreateOrderOptions
    from py_clob_client_v2.order_builder import BUY
    args = OrderArgsV2(token_id=tok, price=px, size=round(size, 1), side=BUY)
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


def main(dry=False):
    now = dt.datetime.now(dt.UTC)
    st = load_state()
    c, funder, raw = client()
    open_orders = c.get_open_orders()
    open_ids = {o["id"] for o in open_orders}
    ours = {l["order_id"] for l in st["legs"] if l.get("order_id")}
    try:
        wst = json.load(open(WICK_STATE))
        wick_ids = {l["order_id"] for l in wst.get("legs", []) if l.get("order_id")}
    except Exception:
        wick_ids = set()
    foreign_res = sum(float(o.get("original_size") or 0) * float(o["price"])
                      for o in open_orders
                      if o["side"] == "BUY" and o["id"] not in ours | wick_ids)
    wick_res = sum(float(o.get("original_size") or 0) * float(o["price"])
                   for o in open_orders if o["id"] in wick_ids)

    # ---- position bookkeeping (fill detection + settlement), wick-proven pattern
    try:
        pos = S.get(f"{DATA}/v2/positions", params={"user": funder, "limit": 200},
                    timeout=30).json()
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
                msg = (f"\u26a1 STASH FILLED: {l['q'][:50]} | {l['fav']} {l['size']:.0f} sh "
                       f"@ {l['px']} (${l['px']*l['size']:.2f}) \u2192 held to resolution")
                print(msg); telegram(msg) if not dry else None
            else:
                l["status"] = "gone"
                st["dead_conds"].append(l["cond"])
        if l["status"] == "filled_held" and p and str(p.get("status", "")).upper() == "REDEEMABLE":
            rp = float(p.get("realized_pnl") or p.get("total_pnl") or 0)
            l["status"] = "settled"
            l["realized_delta"] = rp
            st["realized"] += rp
            st["dead_conds"].append(l["cond"])
            telegram(f"\u2611\ufe0f STASH settled: {l['q'][:50]} | realized ${rp:+.2f} | "
                     f"sleeve realized ${st['realized']:+.2f}")
        if l["status"] in ("gone", "settled"):
            settled.append(l)
    for l in settled:
        st["legs"].remove(l)

    # ---- kill rule
    if not st["frozen"] and st["realized"] < KILL_REALIZED:
        for l in st["legs"]:
            if l["status"] == "resting" and l["order_id"] in open_ids:
                try:
                    c.cancel_orders([l["order_id"]])
                except Exception:
                    pass
        st["frozen"] = True
        st["frozen_reason"] = f"realized ${st['realized']:+.2f} < {KILL_REALIZED}"
        telegram(f"\U0001f6d1 STASH FROZEN: {st['frozen_reason']} — resting legs cancelled, "
                 "filled legs held to resolution")
        save_state(st)
        return

    # ---- re-quote discipline: resting leg whose story moved gets cancelled
    for l in [x for x in st["legs"] if x["status"] == "resting"]:
        try:
            det = S.get(f"{GAMMA}/markets", params={"slug": l["slug"]}, timeout=25).json()
            d0 = det[0] if det else {}
            if d0.get("slug") != l["slug"]:        # skill 6: wrong-slug junk guard
                continue
            bid, ask = float(d0.get("bestBid") or 0), float(d0.get("bestAsk") or 1)
            fav_bid = bid if l["fav"] == "YES" else round(1 - ask, 3)
        except Exception:
            continue
        if fav_bid < REQUOTE_BID and l["order_id"] in open_ids:
            try:
                c.cancel_orders([l["order_id"]])
                l["status"] = "gone"
                st["dead_conds"].append(l["cond"])
                telegram(f"\U0001f6d1 STASH leg cancelled, story moved "
                         f"(fav bid {fav_bid:.3f} < {REQUOTE_BID}): {l['q'][:44]}")
            except Exception:
                pass
    st["legs"] = [l for l in st["legs"] if l["status"] != "gone"]

    # ---- cash guard: working sleeves outrank the stash; trim OUR legs only
    mine_res = sum(l["px"] * l["size"] for l in st["legs"]
                   if l["status"] == "resting" and l["order_id"] in open_ids)
    while raw - foreign_res - wick_res - mine_res < RESIDUAL_BUFFER:
        rest = sorted([l for l in st["legs"] if l["status"] == "resting"
                       and l["order_id"] in open_ids], key=lambda l: -l["px"] * l["size"])
        if not rest:
            break
        l = rest[0]
        try:
            c.cancel_orders([l["order_id"]])
            l["status"] = "cash_guard"
            st["dead_conds"].append(l["cond"])
            st["legs"].remove(l)
            mine_res -= l["px"] * l["size"]
            telegram(f"\U0001f4b0 STASH trimmed for cash headroom: {l['q'][:44]}")
        except Exception:
            break

    # ---- deploy
    deployed = mine_res
    if not st["frozen"]:
        skip = set(st["dead_conds"]) | {l["cond"] for l in st["legs"]} | set(cond2pos) \
            | {o.get("market") for o in open_orders}
        pilot_ev = set()
        try:
            pstate = json.load(open(PILOT_STATE))
            for m in pstate.get("markets", []):
                slug = m.get("slug")
                if not slug:
                    continue
                det = S.get(f"{GAMMA}/markets", params={"slug": slug}, timeout=25).json()
                d0 = det[0] if det else {}
                if d0.get("slug") != slug:
                    continue
                for evx in (d0.get("events") or []):
                    pilot_ev.add(str(evx.get("id")))
        except Exception:
            pass
        cands = [x for x in candidates(now, skip) if x["event_id"] not in pilot_ev]
        for cand in cands:
            n_rest = len([l for l in st["legs"] if l["status"] == "resting"])
            if n_rest >= MAX_LEGS or deployed >= TOTAL_CAP - CLIP * 0.4:
                break
            tick = 0.01
            try:
                det = S.get(f"{GAMMA}/markets", params={"slug": cand["slug"]}, timeout=25).json()
                tick = float((det[0] if det else {}).get("orderPriceMinTickSize") or 0.01)
            except Exception:
                pass
            px = snap_floor(cand["fav_ask"] - tick, tick)
            if px > ASK_MAX or px < FAV_BID_MIN:
                continue
            size = round(CLIP / px, 1)
            cost = px * size
            if deployed + cost > TOTAL_CAP:
                continue
            if raw - foreign_res - wick_res - deployed - cost < RESIDUAL_BUFFER:
                continue
            if dry:
                print(f"  DRY {cand['fav']} {size} @ {px} (${cost:.2f}) resolves "
                      f"{cand['hrs']/24:.0f}d fav_bid {cand['fav_bid']} vol ${cand['vol']} "
                      f"| {cand['q'][:52]}")
                deployed += cost
                continue
            oid = place(c, cand["token"], px, size)
            if oid:
                st["legs"].append({"cond": cand["cond"], "slug": cand["slug"], "q": cand["q"],
                                   "token": cand["token"], "fav": cand["fav"], "px": px,
                                   "size": size, "order_id": oid, "placed": now.isoformat(),
                                   "status": "resting"})
                deployed += cost
                msg = (f"\U0001f4e6 STASH placed: {cand['q'][:48]} | {cand['fav']} {size} sh "
                       f"@ {px} (${cost:.2f}), resolves in {cand['hrs']/24:.0f}d, "
                       f"gross {100*(1/px-1):.2f}%")
                print(msg); telegram(msg)
    save_state(st)
    n = len([l for l in st["legs"] if l["status"] == "resting"])
    held = len([l for l in st["legs"] if l["status"] == "filled_held"])
    print(f"stash: raw ${raw:.2f} foreign ${foreign_res:.2f} wick ${wick_res:.2f} ours "
          f"${mine_res:.2f} | resting {n} (${deployed:.2f}) held {held} realized "
          f"${st['realized']:+.2f} frozen {st['frozen']}")


if __name__ == "__main__":
    main(dry="--dry-run" in sys.argv)
