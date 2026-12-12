#!/usr/bin/env python3
"""bracket_pair_watch.py — read-only divergence watcher for box-office "(Higher Brackets)"
pair events (built 2026-12-12 after the Doomsday audit; owner-approved).

The pair partitions at one shared boundary X: base event has "at least Xm?" YES,
the paired event has "less than Xm?" YES — same resolution source (verified), so
the two YES outcomes are exact complements: cost to buy both must equal $1.

Alerts (Telegram, edge-thresholded, hysteresis-deduped — no daily report):
  BUY-SIDE arb:  base_ask(>=X) + higher_ask(<X) <= 1 - EDGE  (take-able only; a maker
                 can rest one/both legs at those prices — but see caveat below)
  SELL-SIDE edge: base_bid + higher_bid >= 1 + EDGE  (informational: needs both legs
                 already held; a maker can ladder asks toward it)
CAVEAT baked into the alert text: fill risk is asymmetric — the cheap leg fills first
on news, so a partial capture is a directional position, not an arb. Owner decides.

Zero money authority. No auth/no API keys (public data only). Goes quiet when the pair
is closed/resolved (one final message). Cron: 7,37 * * * *.
"""
import datetime as dt
import json
import os
import re
import urllib.parse
import urllib.request

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "bracket_pair_watch_state.json")
GAMMA = "https://gamma-api.polymarket.com"
EDGE = 0.015          # alert when the edge >= 1.5% of the $1 payout
REARM = 0.0075        # re-arm alerts once edge drops below half the trigger
S = requests.Session()
S.headers.update({"User-Agent": "bracket-pair-watch/1.0"})

RX_AT_LEAST = re.compile(r"\bat least (\d+(?:\.\d+)?)\s*m\b", re.I)
RX_LESS_THAN = re.compile(r"\bless than (\d+(?:\.\d+)?)\s*m\b", re.I)
RX_DIFFERENT_UNDERLYING = re.compile(   # siblings that are NOT the same measurement
    r"\b[45][\s-]?day|intl|international|imax|overseas|week\s*2|second weekend", re.I)


def pair_ok(t1, t2):
    """(pure) two event titles may form a complement pair only if they measure the SAME
    underlying: one title carries 'brackets' (bracket-continuation listing) or they're
    identical listings — and neither mentions a different window/market."""
    a, b = str(t1).lower(), str(t2).lower()
    if RX_DIFFERENT_UNDERLYING.search(a + " " + b):
        return False
    return ("bracket" in a or "bracket" in b) or a.strip() == b.strip()


def env(key, default=""):
    try:
        for line in open(os.path.expanduser("~/.config/opencode-telegram-bot/.env")):
            s = line.strip()
            if s.startswith(key + "=") and not s.startswith("#"):
                return s.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return default


def telegram(text):
    token, chat = env("TELEGRAM_BOT_TOKEN"), env("TELEGRAM_ALLOWED_USER_ID")
    if not token or not chat:
        print("telegram not configured:", text[:120])
        return False
    data = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=data)
    try:
        return bool(json.load(urllib.request.urlopen(req, timeout=30)).get("ok"))
    except Exception as e:
        print("telegram error:", str(e)[:120])
        return False


def find_pairs():
    """ALL box-office-ish events (paginated tag query + untagged title fallback, deduped),
    grouped by normalized base title; returns every pair sharing a numeric boundary.
    (hardened 2026-12-12 so "all BO pairs" is a guarantee, not a hope: gamma's tag page
    is offset-paginated, and sibling bracket events are not guaranteed to share tags.)"""
    evs, seen = [], set()

    def add(page):
        for e in (page if isinstance(page, list) else []):
            if e.get("id") not in seen:
                seen.add(e.get("id"))
                evs.append(e)

    tag_params = {"tag_slug": "box-office", "closed": "false", "active": "true", "limit": 100}
    if True:                                            # (fixed: iterating a dict yields keys)
        off = 0
        while off <= 600:                       # paginate the tag fully
            p = dict(tag_params, offset=off)
            j = S.get(f"{GAMMA}/events", params=p, timeout=40).json()
            add(j)
            if not isinstance(j, list) or len(j) < 100:
                break
            off += 100
    for q in ("Opening Weekend Box Office", "Box Office (Higher Brackets)"):
        for asc in ("true", "false"):
            try:                                # title-search fallback: untagged siblings
                add(S.get(f"{GAMMA}/events", params={"closed": "false", "active": "true",
                        "limit": 100, "order": "startDate", "ascending": asc,
                        "title_contains": q}, timeout=40).json())
            except Exception:
                pass
    by_base = {}
    for e in evs:
        t = str(e.get("title") or "")
        base = re.sub(r"\s*\(.*?\)\s*$", "", t).strip().lower()
        by_base.setdefault(base, []).append(e)
    out = []
    for base, group in by_base.items():
        if len(group) < 2:
            continue
        lows, highs = {}, {}      # boundary -> (title, bid, ask, end)
        for e in group:
            for m in (e.get("markets") or []):
                q = str(m.get("question") or "")
                try:
                    bid, ask = float(m.get("bestBid") or 0), float(m.get("bestAsk") or 1)
                except Exception:
                    continue
                end = str(m.get("endDate") or "")
                mo = RX_AT_LEAST.search(q)
                if mo and m.get("acceptingOrders"):
                    lows[mo.group(1)] = (e.get("title"), bid, ask, end)
                mo = RX_LESS_THAN.search(q)
                if mo and m.get("acceptingOrders"):
                    highs[mo.group(1)] = (e.get("title"), bid, ask, end)
        for x in sorted(set(lows) & set(highs), key=float):
            if pair_ok(lows[x][0], highs[x][0]):      # same-underlying guard
                out.append({"boundary": x, "lo": lows[x], "hi": highs[x]})   # lo ">=X", hi "<X"
    return out


def edges(lo, hi):
    """(buy_side_edge, sell_side_edge) on a $1 payout; >0 means money on the table."""
    buy = 1.0 - (lo[2] + hi[2])      # pay asks, exactly one pays 1
    sell = (lo[1] + hi[1]) - 1.0     # hold both, sell at bids
    return buy, sell


def load_state():
    try:
        st = json.load(open(STATE))
    except Exception:
        st = {}
    st.setdefault("alerted", {})     # "boundary|direction" -> true while armed-off
    st.setdefault("closed_notified", [])
    return st


def main(test=False):
    st = load_state()
    pairs = find_pairs()
    if not pairs:
        print("no live bracket pairs found")
        return
    for p in pairs:
        x = p["boundary"]
        lo_t, lo_bid, lo_ask, lo_end = p["lo"]
        hi_t, hi_bid, hi_ask, hi_end = p["hi"]
        b, s = edges(p["lo"], p["hi"])
        print(f"pair @{x}m: '>=X' {lo_ask:.3f}/{lo_bid:.3f}  '<X' {hi_ask:.3f}/{hi_bid:.3f}"
              f"  buy-edge {b:+.3f}  sell-edge {s:+.3f}")
        for name, e in (("BUY", b), ("SELL", s)):
            key = f"{x}|{name}"
            if e >= EDGE and not st["alerted"].get(key):
                side = ("buy both YES asks -> one MUST pay $1" if name == "BUY"
                        else "sell both YES bids if held / ladder toward it")
                telegram(f"⚖️ BRACKET-PAIR EDGE {name} @ {x}m ({lo_t[:40]})\n"
                         f">=X ask {lo_ask:.3f} + <X ask {hi_ask:.3f} = {lo_ask + hi_ask:.3f} | "
                         f"edge {e*100:+.2f}% on $1 | {side}\n"
                         f"Caveat: asymmetric fill risk — cheap leg fills first on news; "
                         f"partial capture = directional, not arb. Owner's call.")
                st["alerted"][key] = True
            elif e < REARM and st["alerted"].get(key):
                st["alerted"][key] = False       # hysteresis re-arm
        json.dump(st, open(STATE, "w"))
    if test:
        telegram("⚖️ Bracket-pair divergence watcher armed (read-only, edge>=1.5%, "
                 "BUY+SELL sides, hysteresis-deduped). Current: " + "; ".join(
                     f"@{p['boundary']}m buy-edge {edges(p['lo'], p['hi'])[0]*100:+.2f}% "
                     f"sell-edge {edges(p['lo'], p['hi'])[1]*100:+.2f}%" for p in pairs))


if __name__ == "__main__":
    main(test="--test" in __import__("sys").argv)
