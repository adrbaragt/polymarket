#!/usr/bin/env python3
"""rewards_pilot.py — liquidity-rewards market-making pilot (7-day, capped, ledgered).

Objective: measure whether Polymarket's LP rewards program (clobRewards.
rewardsDailyRate per market, paid to makers quoting within rewardsMaxSpread of
the mid) yields more than it costs in adverse selection. It is a PILOT, not a
book: hard caps, quiet markets only, daily Telegram report, day-7 verdict.

Governance (skill 55.5):
  * total pilot footprint <= $150 (inventory + resting quote notional);
    per-market slice <= $50; the $30 uncommitted-cash floor is enforced every run;
  * markets: quiet + dated (24h-14d), non-sports, non-negRisk, no crypto/GPU,
    no news-event legs (elections, testimony, earnings, tweet/phrasemarkets),
    reward pool $3-60/day (cap = quiet-market proxy), reward minSize fits the
    slice, mid in [0.70, 0.90] — pilot token must be the FAVORITE (owner-ruled
    2026-12-13 post-kill: the Tel Aviv kill was a mid-band 0.44 pin; FLB measured
    mid-band hold-to-resolution pins -9..-20/100sh at 3-7d vs +4..+9/100sh for
    favorite bid >= 0.80);
  * quoting: maker-only (post-only, v3 fee fallback), re-centered on the live
    mid every run (cron ~30 min); bids first (inventory forms from fills), asks
    added once inventory >= minSize (you can only sell what you hold);
  * kill rules: (a) trading PnL (realized+MTM) < -$20 -> liquidate quotes, freeze;
    (b) day-3 cumulative rewards == $0 -> flag (eligibility mismatch) and freeze;
    (c) day-7: verdict (rewards vs adverse selection) and wind-down to quotes-off,
    inventory held to redemption;
  * every action logged; Telegram once daily (~21:00 UTC) + on kill/verdict.
  * secrets never printed.

State: rewards_pilot_state.json. Report data: REWARD/YIELD + REDEEM activity.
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
STATE = os.path.join(HERE, "rewards_pilot_state.json")
GAMMA = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"
DATA = "https://data-api.polymarket.com"
PILOT_DAYS = 7
TOTAL_CAP = 250.0           # owner-raised 150 -> 250 on 2026-12-12 for the weather-leg expansion
MARKET_CAP = 50.0
CASH_FLOOR = 30.0
KILL_TRADING_PNL = 0.0            # owner reset 2026-12-13 (was -20): the structural pilot
                                  # must be SELF-FUNDING — any trading loss freezes it. The
                                  # dead weather legs are carved out (pilot_pnl), so this
                                  # measures only the non-weather reward-scheme test.
# Owner-ruled exit ladder (2026-12-13, Tel Aviv 18C): maker SELL of full inventory at
# best_bid + EXIT_CENT, re-posted to track a FALLING bid at most once per hour.
EXIT_CENT = 0.01
EXIT_REARM_SECONDS = 3600.0
MIN_POOL = 3.0
MAX_POOL = 80.0           # pool size was a heat proxy, but weather pools are big because MANY
                          # makers quote exogenous underlyings (no news adverse-selection) — owner
                          # raised cap 2026-12-12 to admit the Dec-14 Tokyo/Tel-Aviv temp markets
REPORT_HOUR = 21          # UTC
QUIET_BLACKLIST = re.compile(
    r"trump|biden|xi |hug|kiss|testif|congress|impeach|resign|elect|mayor|senat|"
    r"house seat|governor|earnings|beat|quarterly|oracle|nba|nfl|mlb|nhl|vs\.?|"
    r"say|says|tweet|post|phrase|word|eizenkot|israel|gaza|iran|ukraine|ceasefire|"
    r"tariff|sanction|nomina|confirm|candidate|democrat|republican|party|"
    r"district|runoff|primary|poll|favorab|approval|"
    r"netflix|spotify|billboard|chart|nielsen|streaming|box office|gross|"
    r"leaderboard|arena|best ai|ai model|gpt|gemini|claude|"
    r"marathon|peak viewers|viewership|twitch|subathon|mrbeast|streamer", re.I)
CRYPTO_RX = re.compile(r"bitcoin|ethereum|btc|eth |solana|crypto|ornn|gpu|h200|b200|b300|h100", re.I)
S = requests.Session()
S.headers.update({"User-Agent": "rewards-pilot/1.0"})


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
    sys.path.insert(0, "/home/hermes/.local/lib/python3.12/site-packages")
    from py_clob_client_v2.client import ClobClient
    pk = env(os.path.join(HERE, ".env"), "POLY_PK")
    funder = env(os.path.join(HERE, ".env"), "POLY_FUNDER")
    last = None
    for attempt in range(4):
        try:
            c = ClobClient(CLOB, chain_id=137, key=pk, signature_type=3, funder=funder)
            c.set_api_creds(c.create_or_derive_api_key())
            return c, funder
        except Exception as e:
            last = e   # observed: concurrent */30 jobs deriving keys get 400 "Could not create
            time.sleep(25 * (attempt + 1))   # api key"; retry staggered, cron also de-collided
    raise last


def book_mid(tok):
    b = S.get(f"{CLOB}/book", params={"token_id": tok}, timeout=25).json()
    bids = sorted((float(x["price"]) for x in b.get("bids", [])), reverse=True)
    asks = sorted(float(x["price"]) for x in b.get("asks", []))
    if not bids or not asks:
        return None, None, None
    return round((bids[0] + asks[0]) / 2, 3), bids[0], asks[0]


def select_markets(limit=3):
    """quiet dated rewarding markets; returns up to `limit` dicts (default 3 = the
    pilot's standing pick size; owner-directed scans pass a larger limit).

    Scan is sliced into per-date windows (36h-14d out) instead of one deep
    offset-paginated query: ordered by endDate ascending, the first ~350 events
    are an ocean of 15-minute crypto binaries that starve the offset window
    before the dated candidates (ships/weather/G20 class) are ever reached.
    """
    now = dt.datetime.now(dt.UTC)
    evs, seen = [], set()
    for d in range(2, 15):                      # day-2 .. day-14 horizons
        lo = (now.replace(hour=0, minute=0, second=0, microsecond=0) + dt.timedelta(days=d))
        hi = lo + dt.timedelta(days=1)
        page = S.get(f"{GAMMA}/events", params={"active": "true", "closed": "false", "limit": 100,
                  "end_date_min": lo.strftime("%Y-%m-%dT%H:%M:%SZ"),
                  "end_date_max": hi.strftime("%Y-%m-%dT%H:%M:%SZ"),
                  "order": "endDate", "ascending": "true"}, timeout=40).json()
        for e in (page if isinstance(page, list) else []):
            if e.get("id") not in seen:
                seen.add(e.get("id"))
                evs.append(e)
    out = []
    for e in evs if isinstance(evs, list) else []:
        if ca_is_sports(e):     # negRisk is fine here: we MM one YES leg, no basket exposure
            continue
        title = str(e.get("title") or "")
        if QUIET_BLACKLIST.search(title) or CRYPTO_RX.search(title):
            continue
        for mm in (e.get("markets") or [])[:3]:
            if not mm.get("acceptingOrders"):
                continue
            q = str(mm.get("question") or "")
            if QUIET_BLACKLIST.search(q) or CRYPTO_RX.search(q):
                continue
            try:
                end = dt.datetime.fromisoformat(mm["endDate"].replace("Z", "+00:00"))
                bid, ask = float(mm.get("bestBid") or 0), float(mm.get("bestAsk") or 1)
            except Exception:
                continue
            hrs = (end - now).total_seconds() / 3600
            if not (24 <= hrs <= 14 * 24):
                continue
            mid = (bid + ask) / 2
            # FAVORITE-ONLY (owner-ruled 2026-12-13, post-kill): the pilot quotes the
            # YES token, so this mid IS the pilot token's mid — require the pilot token
            # to be the favorite. The kill (Tel Aviv 18C, mid-band 0.44 pin, -22.4 on
            # the leg) was exactly the excluded class; FLB measured mid-band pins
            # -9..-20/100sh at 3-7d vs +4..+9/100sh for favorite bid >= 0.80.
            if not (0.70 <= mid <= 0.90) or not (0.002 <= ask - bid <= 0.06):
                continue
            slug = mm.get("slug")
            if not slug:
                continue
            det = (S.get(f"{GAMMA}/markets", params={"slug": slug}, timeout=25).json() or [{}])
            det = det[0] if det else {}
            try:
                rw = (det.get("clobRewards") or [{}])[0]
                rate = float(rw.get("rewardsDailyRate") or det.get("rewardsDailyRate") or 0)
                msz = float(det.get("rewardsMinSize") or mm.get("rewardsMinSize") or 20)
                mxspr = float(det.get("rewardsMaxSpread") or mm.get("rewardsMaxSpread") or 3) / 100.0
            except Exception:
                continue
            if not (MIN_POOL <= rate <= MAX_POOL) or msz * mid > MARKET_CAP:    # pool + minSize must fit slice
                continue
            outs = json.loads(det.get("outcomes") or mm.get("outcomes") or '["Yes","No"]')
            toks = json.loads(det.get("clobTokenIds") or mm.get("clobTokenIds") or "[]")
            if "Yes" not in outs or not toks:
                continue
            out.append({"slug": slug, "q": q[:70], "token": str(toks[outs.index("Yes")]),
                        "cond": det.get("conditionId") or mm.get("condition_id"),
                        "end": end.isoformat(), "rate": rate,
                        "min_size": msz, "max_spread": mxspr, "mid": round(mid, 3)})
            break
        if len(out) >= 10:
            break
    out.sort(key=lambda r: -r["rate"])
    return out[:limit]


def ca_is_sports(e):
    tags = {str(t.get("slug", "")).lower() for t in (e.get("tags") or [])}
    return bool(tags & {"soccer", "football", "nhl", "nfl", "mlb", "nba", "tennis", "mma", "ufc",
                        "boxing", "cricket", "rugby", "golf", "esports", "basketball", "hockey",
                        "baseball", "uefa", "fifa", "epl", "f1", "nascar", "olympics", "mls"})


def place(c, tok, side, px, size):
    from py_clob_client_v2.clob_types import OrderArgsV2, OrderType, PartialCreateOrderOptions
    from py_clob_client_v2.order_builder import BUY, SELL
    args = OrderArgsV2(token_id=tok, price=round(px, 3), size=round(size, 1),
                       side=BUY if side == "BUY" else SELL)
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
            if "crosses" in str(e):
                continue            # caller re-centered already; give up this tick
            print(f"order failed {side}@{px}: {str(e)[:90]}")
            return None
    return None


def rewards_earned(funder, since_ts):
    """USDC credited by the rewards program (REWARD/YIELD activity rows since start)."""
    total, cursor, pages = 0.0, None, 0
    while pages < 10:
        params = {"user": funder, "limit": 100}
        if cursor:
            params["cursor"] = cursor
        try:
            j = S.get(f"{DATA}/v2/activity", params=params, timeout=40).json()
        except Exception:
            break
        rows = j.get("data") or []
        for a in rows:
            if str(a.get("type", "")).upper() in ("REWARD", "YIELD") and int(a.get("timestamp", 0)) >= since_ts:
                total += float(a.get("usdc_size") or a.get("usdcSize") or 0)
            if int(a.get("timestamp", 0)) < since_ts:
                return total
        cursor = (j.get("pagination") or {}).get("next_cursor")
        pages += 1
        if not cursor or not rows:
            break
    return total


def sync_inventory(st, pos):
    """Reconcile per-market inv/cost vs positions v2 (ground truth, bump UP only;
    downward moves stay owned by the ask-fill walk because positions can lag).

    DOUBLE-BOOK GUARD (bug fixed 2026-12-12, Tokyo 156.6-sh incident): the bump
    absorbs `add` shares of fills the bid walk never booked, but if it left
    bid_matched untouched the in-oo walk later re-books that same delta on the
    still-listed order (inv = 88.3 + 68.3 = 156.6, ~$7 of false loss). After a bump
    we set bid_matched = max(bid_matched, true_inv): everything up to on-chain size is
    treated as already booked. If `add` actually came from a vanished earlier order,
    a genuine fresh fill on the new order may wait one cycle for the next sync bump —
    self-healing, and the walk can never double-book. Returns the number of markets
    bumped.
    """
    n = 0
    for m in st["markets"]:
        p = pos.get(str(m.get("token"))) or {}
        true_inv = float(p.get("current_size") or 0)
        if true_inv > m["inv"] + 1.0:
            true_avg = float(p.get("avg_price") or 0) or (m["cost"] / m["inv"] if m["inv"] else 0.0)
            add = true_inv - m["inv"]
            m["inv"], m["cost"] = true_inv, m["cost"] + add * true_avg
            # Invariant after a sync: everything up to on-chain size is treated as
            # already booked, so the in-oo walk (new = matched - bid_matched) cannot
            # re-book the absorbed delta. max() (not +=) keeps bid_matched honest when
            # positions v2 lags on the buy side: then the sync sees no growth, leaves
            # bid_matched alone, and the walk books the genuine late fill exactly once.
            if m.get("bid_id"):
                m["bid_matched"] = max(m.get("bid_matched", 0.0), true_inv)
            print(f"synced {m['q'][:40]}: inv +{add:.1f} sh -> {true_inv:.1f} @ avg {true_avg:.3f}")
            n += 1
        elif true_inv < m["inv"] - 1.0:
            # RECON GAP (sell-side analogue of the Tokyo double-book, found 2026-12-12 while
            # auditing the day-2 explainer): state claims more shares than the chain shows.
            # No auto-correct DOWNWARD (positions v2 can lag on the buy side), but a gap is a
            # bug signal and must be LOUD in the cron log — the Tokyo incident and the
            # realized drift (state 0.3263 vs chain -0.3722) were both invisible because
            # nothing printed.
            print(f"RECON GAP {m['q'][:40]}: state {m['inv']:.1f} sh vs on-chain {true_inv:.1f} "
                  f"({true_inv - m['inv']:+.1f}) — check ask-walk / gone-branch booking")
    # realized cross-check: positions v2 realized_pnl is the chain's own ledger. State drift
    # > 50c is a bug signal (same silence problem). No auto-correct: a fully redeemed token
    # may drop out of the positions page and make the chain sum understate legitimately.
    rp_sum, have = 0.0, False
    for m in st["markets"]:
        p = pos.get(str(m.get("token"))) or {}
        if p:
            rp_sum += float(p.get("realized_pnl") or 0)
            have = True
    if have and abs(float(st.get("realized", 0.0)) - rp_sum) > 0.5:
        print(f"RECON GAP realized: state {float(st.get('realized', 0.0)):+.2f} vs on-chain "
              f"{rp_sum:+.2f} — check sell booking")
    return n


def refresh_mark(m):
    """Read-only mid refresh for legs that no longer re-center (paused). Keeps MTM, the
    kill rule and the daily report marking inventory at the LIVE price, not the
    pause-time mid (bug fixed 2026-12-12: Tokyo froze at 0.485 while live mid was 0.52;
    Tel Aviv froze at 0.36 vs 0.33). Places NO quotes. Returns the new mid or None."""
    try:
        mid, _, _ = book_mid(m["token"])
    except Exception:
        return None
    if mid is not None:
        old = m.get("last_mid")
        m["last_mid"] = mid
        if old is not None and abs(mid - old) > 0.001:
            print(f"paused-mark {m['q'][:36]}: last_mid {old} -> {mid}")
        return mid
    return None


def exit_ask_price(bb):
    """Best maker exit ask: one cent above the best bid. Post-only (never crosses the
    spread, so zero fees) and the cheapest price at which we can exit as a maker.
    None on a dead book (no bid side to anchor to)."""
    if bb is None:
        return None
    return round(bb + EXIT_CENT, 3)


def exit_ask_stale(want_exit, ask_px, last_ts, now):
    """True when the resting exit ask should be cancelled and re-posted: the bid fell
    far enough that the ask is now unreachable (best-maker price dropped >= half a cent
    under it) AND the owner-ruled hourly re-arm cadence has elapsed since the last
    (re)post. A RISING bid is never stale — the old ask is then the best ask and fills."""
    if want_exit is None or ask_px is None:
        return False
    if not (want_exit < float(ask_px) - 0.005):
        return False
    return now - float(last_ts or 0) >= EXIT_REARM_SECONDS


def exit_size(inv):
    """Full remaining inventory, floored to 0.1 sh — never oversell the on-chain size
    (a round UP would reject the order: cannot sell more than you hold)."""
    return math.floor(inv * 10 + 1e-9) / 10.0


def pilot_pnl(st):
    """STRUCTURAL trading P&L for the kill rule — dead (weather) legs are carved out.

    Owner-ruled 2026-12-13: the weather legs (Tel Aviv, Tokyo) are a dead test — they
    carry too much risk (forecast-revision prints land between re-centerings) and their
    losses must not define the structural pilot's fate. Two carve-outs:
      * MTM: legs flagged `dead` are skipped (held/exited inventory is not live risk).
      * realized: the total ledger `realized` MINUS `dead_realized` (the dead legs' own
        realized, maintained by book_sell) leaves the structural realized.
    Returns (mtm, struct_realized, trading_pnl). trading_pnl is what the kill rule tests.
    """
    mtm = 0.0
    for m in st.get("markets", []):
        if m.get("dead") or m.get("inv", 0.0) <= 0:
            continue
        avg = m["cost"] / m["inv"]
        mark = m.get("last_mid") or avg
        mtm += m["inv"] * (mark - avg)
    dead_realized = float(st.get("dead_realized", 0.0))
    struct_realized = float(st.get("realized", 0.0)) - dead_realized
    return mtm, struct_realized, struct_realized + mtm


def book_sell(st, m, sold, px):
    """Book a SELL fill of `sold` shares at `px` against leg `m`.

    Dead legs route the P&L to BOTH the total ledger `realized` AND `dead_realized`, so
    the structural kill P&L (realized − dead_realized) is unaffected by dead-leg exits —
    a Tel Aviv exit loss lands entirely in the dead bucket. Structural legs hit only the
    ledger. Returns the realized P&L of this fill. Shared by the in-open-orders ask walk
    and the gone-order late-fill branch so both book identically.
    """
    avg = m["cost"] / m["inv"] if m.get("inv") else 0.0
    pnl = sold * (px - avg)
    st["realized"] = float(st.get("realized", 0.0)) + pnl
    if m.get("dead"):
        st["dead_realized"] = float(st.get("dead_realized", 0.0)) + pnl
    st["ask_sold"] = float(st.get("ask_sold", 0.0)) + sold * px
    m["inv"] = max(0.0, m.get("inv", 0.0) - sold)
    m["cost"] = max(0.0, m.get("cost", 0.0) - sold * avg)
    return pnl


# --- Paired-bid reward ladders (owner-folded into the pilot 2026-12-13) ----------------
# Generalized 2026-12-13: st["pairs"] is a LIST of independent risk blocks, each with
# its own cid/orders/tokens, imbalance threshold, kill line and report line. The legacy
# single st["pair"] (Indiana) migrates into the list on first run.
PAIR_SEEDS = [  # (deploy-file, label, imbalance-shares threshold)
    ("indiana_dec28_hedge.json", "Indiana Dec-2028", 142.0),
    ("fed_375_pair_deploy.json", "Fed 3.75% 2027", 50.0),
]
PAIR_KILL_MTM = -20.0        # per-block kill: cancel remaining bids, hold inventory


def pair_seed_from_deploy(st):
    """Migrate legacy block; seed any ladder whose deploy file has no block yet."""
    if "pairs" not in st:
        st["pairs"] = []
        if st.get("pair"):
            legacy = st.pop("pair")
            legacy.setdefault("label", "Indiana Dec-2028")
            legacy.setdefault("imbalance_sh", 142.0)
            st["pairs"].append(legacy)
    have = {b.get("cid") for b in st["pairs"]}
    for fname, label, imb in PAIR_SEEDS:
        path = os.path.join(HERE, fname)
        if not os.path.exists(path):
            continue
        src = json.load(open(path))
        if src.get("cid") in have:
            continue
        r = S.get(f"{GAMMA}/markets", params={"condition_ids": src["cid"]}, timeout=25).json()[0]
        outs = json.loads(r["outcomes"]); toks = json.loads(r["clobTokenIds"])
        st["pairs"].append({"enabled": True, "label": label, "cid": src["cid"],
                            "q": src.get("leg") or src.get("question") or label,
                            "posted": src.get("posted"), "orders": src["orders"],
                            "tokens": {o: str(t) for o, t in zip(outs, toks)},
                            "funder": env(os.path.join(HERE, ".env"), "POLY_FUNDER"),
                            "kill_usd": PAIR_KILL_MTM, "imbalance_sh": imb,
                            "killed": False})
        print(f"pair[{label}]: seeded ({len(src['orders'])} orders, "
              f"${src.get('pinned_usd', 0):.2f} pinned)")


def pair_follow(st, c):
    """Track every paired-bid ladder as its OWN risk block. Deliberately does NOT feed
    structural trading_pnl (the pilot's $0 kill barrier stays clean); each block has its
    own kill line, imbalance alarm and daily-report line. Ground truth = positions v2
    sizes per token; fills booked at our clip price (all clips per side share one price).
    Returns {label: summary} or None."""
    blocks = [b for b in st.get("pairs", [])
              if b.get("enabled") and not b.get("killed")]
    if not blocks:
        return None
    try:
        j = S.get(f"{DATA}/v2/positions",
                  params={"user": env(os.path.join(HERE, ".env"), "POLY_FUNDER"),
                          "limit": 500}, timeout=30).json()
        allpos = j.get("data") or []
    except Exception as e:  # noqa: BLE001
        print("pair: positions read failed:", str(e)[:100])
        return None
    summaries = {}
    for pr in blocks:
        label = pr.get("label", "pair")
        pos = {p.get("outcome"): p for p in allpos
               if p.get("condition_id") == pr["cid"]}
        for side in ("Yes", "No"):
            true_inv = float((pos.get(side) or {}).get("current_size") or 0)
            last = float(pr.get(f"last_{side}", 0.0))
            if true_inv > last + 0.5:
                delta = true_inv - last
                px = next((o["px"] for o in pr["orders"] if o["side"] == side), 0.0)
                pr[f"cost_{side}"] = float(pr.get(f"cost_{side}", 0.0)) + delta * px
                pr[f"inv_{side}"] = float(pr.get(f"inv_{side}", 0.0)) + delta
                print(f"pair[{label}] fill {side}: +{delta:.0f} sh @ ~{px} (${delta * px:.2f})")
            elif abs(true_inv - last) > 0.5:
                print(f"pair[{label}] RECON {side}: state {last:.1f} vs chain "
                      f"{true_inv:.1f} — trusting chain")
            pr[f"last_{side}"] = true_inv
        iy, ino = float(pr.get("inv_Yes", 0.0)), float(pr.get("inv_No", 0.0))
        mtm = 0.0
        for side in ("Yes", "No"):
            inv, cost = float(pr.get(f"inv_{side}", 0.0)), float(pr.get(f"cost_{side}", 0.0))
            if inv <= 0 or cost <= 0:
                continue
            try:
                mid, _, _ = book_mid(pr["tokens"][side])
            except Exception:  # noqa: BLE001
                mid = None
            if mid is not None:
                mtm += inv * (mid - cost / inv)
        pr["mtm"], pr["completed_pairs"] = round(mtm, 2), min(iy, ino)
        if abs(iy - ino) >= float(pr.get("imbalance_sh", 142.0)) and not pr.get("imb_alarmed"):
            pr["imb_alarmed"] = True
            telegram(f"⚖️ {label} pair imbalance: {iy:.0f} Yes vs {ino:.0f} No "
                     f"(net {iy - ino:+.0f} sh one-sided) — clips filling unevenly; "
                     f"hedge completion is manual for now")
        if mtm < float(pr.get("kill_usd", PAIR_KILL_MTM)):
            ids = [o["id"] for o in pr["orders"] if not o.get("done")]
            try:
                c.cancel_orders(ids)
            except Exception:  # noqa: BLE001
                pass
            pr["killed"] = True
            pr["kill_reason"] = f"pair MTM {mtm:+.2f} < {pr.get('kill_usd', PAIR_KILL_MTM)}"
            telegram(f"🛑 {label} pair FROZEN: {pr['kill_reason']} — remaining bids "
                     f"cancelled; {min(iy, ino):.0f} completed pairs + naked inventory "
                     f"held to resolution")
        summaries[label] = {"yes": iy, "no": ino, "pairs": pr["completed_pairs"],
                            "mtm": pr["mtm"], "killed": pr.get("killed", False)}
    return summaries


def main():
    st = json.load(open(STATE)) if os.path.exists(STATE) else {}
    now = dt.datetime.now(dt.UTC)
    # --- Paired-bid reward ladders (owner-folded 2026-12-13): follow INDEPENDENTLY of
    # the structural pilot's frozen state; their errors can never break the pilot cycle.
    if st.get("pairs") is not None or any(os.path.exists(os.path.join(HERE, f))
                                          for f, _, _ in PAIR_SEEDS):
        try:
            pair_seed_from_deploy(st)
            if any(b.get("enabled") and not b.get("killed") for b in st.get("pairs", [])):
                cp, _ = client()
                st["pair_summary"] = pair_follow(st, cp)
                json.dump(st, open(STATE, "w"))
        except Exception as e:  # noqa: BLE001
            print("pair cycle error:", type(e).__name__, str(e)[:140])
    # frozen = no NEW structural risk — BUT owner-directed dead-leg exits (Tel Aviv maker
    # exit) must keep re-arming even while frozen (owner-ruled 2026-12-13). If a dead
    # exit leg still has inventory to sell, fall through to a restricted run; otherwise stop.
    if st.get("frozen") and not any(m.get("dead") and m.get("exit_ladder")
                                    and m.get("inv", 0) >= 5 for m in st.get("markets", [])):
        return
    frozen = bool(st.get("frozen"))
    if not st:
        st = {"start": now.isoformat(), "start_ts": int(now.timestamp()), "markets": [],
              "realized": 0.0, "ask_sold": 0.0, "reports": [], "frozen": False, "phase": "arming"}
    start = dt.datetime.fromisoformat(st["start"])
    day = (now - start).days + 1

    c, funder = client()
    from py_clob_client_v2.clob_types import BalanceAllowanceParams, AssetType
    raw = int(c.get_balance_allowance(BalanceAllowanceParams(asset_type=AssetType.COLLATERAL))["balance"]) / 1e6
    oo = {o["id"]: o for o in c.get_open_orders()}

    # --- pick markets on first run (retry every run until we have >=1)
    if not st["markets"]:
        picks = select_markets()
        if picks:
            for p in picks:
                p.update({"bid_id": None, "ask_id": None, "bid_px": None, "ask_px": None,
                          "inv": 0.0, "cost": 0.0, "bid_matched": 0.0, "ask_matched": 0.0})
            st["markets"] = picks
        json.dump(st, open(STATE, "w"))

    # --- footprint & floor
    inv_cost = sum(m["cost"] for m in st["markets"])
    placed_this_run = [0.0]          # BUY notional posted earlier in THIS run (not yet in `oo`)
    # Only THIS pilot's own resting BUYs count against its $150 cap. (Bug fixed 2026-12-11:
    # summing ALL book BUYs let an unrelated carry leg — e.g. BTC dip-40k — consume pilot
    # headroom and silently freeze pilot quotes.)
    pilot_ids = set()
    for m in st["markets"]:
        if m.get("cond"):
            pilot_ids.add(m["cond"])
        if m.get("token"):
            pilot_ids.add(str(m["token"]))
    def open_notional():
        return sum(float(o["original_size"]) * float(o["price"]) for o in oo.values()
                   if o.get("side") == "BUY" and (o.get("market") in pilot_ids
                                                  or str(o.get("asset_id")) in pilot_ids))
    def headroom():
        return min(TOTAL_CAP, raw - CASH_FLOOR) - inv_cost - open_notional() - placed_this_run[0]

    # --- inventory sync vs positions (recon-gap fix 2026-12-12): a bid that fills FULLY
    # drops out of get_open_orders() before the next run and the "gone" branch below forgot
    # the shares (cost the ledger the Suez 60.6-sh fill). Positions are ground truth: bump
    # inv/cost up to them; downward moves stay owned by the ask-fill walk (positions can lag).
    try:
        _pos = S.get(f"{DATA}/v2/positions", params={"user": funder, "limit": 100}, timeout=30).json()
        _pos = {str(p.get("token_id")): p for p in (_pos.get("data") or [])}
    except Exception:
        _pos = {}
    sync_inventory(st, _pos)
    json.dump(st, open(STATE, "w"))

    # --- reconcile fills on existing orders, then re-quote
    for m in st["markets"]:
        paused = bool(m.get("paused"))
        # fills on bid
        if m["bid_id"] and m["bid_id"] in oo:
            o = oo[m["bid_id"]]
            matched = float(o.get("size_matched") or 0)
            new = matched - m.get("bid_matched", 0.0)
            if new > 0.5:
                m["inv"] += new
                m["cost"] += new * float(o["price"])
                m["bid_matched"] = matched
                json.dump(st, open(STATE, "w"))
        if m["ask_id"] and m["ask_id"] in oo:
            o = oo[m["ask_id"]]
            matched = float(o.get("size_matched") or 0)
            new = matched - m.get("ask_matched", 0.0)
            if new > 0.5:
                # bug fix 2026-12-11: was m[...] (KeyError crashed every run since the
                # first ask fill). book_sell also routes dead-leg P&L to dead_realized.
                book_sell(st, m, new, float(o["price"]))
                m["ask_matched"] = matched
                json.dump(st, open(STATE, "w"))
        # stale/gone orders -> bank anything that filled AFTER the last walk, then forget ids.
        # (fix 2026-12-12: a FULLY filled order leaves get_open_orders() and the old code
        # silently dropped its shares/PnL — cost us the Chile ask 17.32 sh @ 0.90. get_order
        # still reports final size_matched for matched/cancelled orders.)
        if m["bid_id"] and m["bid_id"] not in oo:
            fin = 0.0
            try:
                fin = float((c.get_order(m["bid_id"]) or {}).get("size_matched") or 0)
            except Exception:
                pass
            if fin > m.get("bid_matched", 0.0) + 0.5:
                add = fin - m.get("bid_matched", 0.0)
                m["inv"] += add
                m["cost"] += add * float(m.get("bid_px") or 0.0)
                print(f"banked late bid fill {m['q'][:36]} +{add:.1f} sh")
            m["bid_id"], m["bid_px"], m["bid_matched"] = None, None, 0
        if m["ask_id"] and m["ask_id"] not in oo:
            fin = 0.0
            try:
                fin = float((c.get_order(m["ask_id"]) or {}).get("size_matched") or 0)
            except Exception:
                pass
            if fin > m.get("ask_matched", 0.0) + 0.5:
                sold = fin - m.get("ask_matched", 0.0)
                avg = m["cost"] / m["inv"] if m["inv"] else 0.0
                px = float(m.get("ask_px") or m.get("last_mid") or avg)
                book_sell(st, m, sold, px)
                print(f"banked late ask fill {m['q'][:36]} -{sold:.1f} sh @ {px}")
            m["ask_id"], m["ask_px"], m["ask_matched"] = None, None, 0
        if paused:
            # pause (owner-ruled 2026-12-12, weather legs): fills banked above; cancel any
            # resting quote once, then no re-center / no new quotes. Inventory held to resolution.
            for k in ("bid_id", "ask_id"):
                if m.get(k) and m[k] in oo:
                    try:
                        c.cancel_orders([m[k]])
                    except Exception:
                        pass
                m[k] = None
                m["bid_px" if k == "bid_id" else "ask_px"] = None
            # STALE-MARK FIX (bug found 2026-12-12 while drafting the day-2 explainer):
            # paused legs skip re-centering below, so last_mid froze at the pause-time mid
            # and the kill rule / MTM / daily report marked inventory at a stale price.
            # Refresh the mark READ-ONLY — still no quotes.
            refresh_mark(m)
            json.dump(st, open(STATE, "w"))
            continue
        if m.get("exit_ladder"):
            # OWNER-RULED EXIT (2026-12-13, Tel Aviv 18C): sell the FULL remaining
            # inventory as a MAKER — one cent above the best bid (best maker price,
            # post-only, zero fees). Re-posted to track a FALLING bid, at most once
            # per hour (owner-ruled cadence). No bid is ever placed in exit mode
            # (no re-entry into the market we are exiting). Fills are booked by the
            # ask walk / gone-branch above, which runs before this branch.
            mid, bb, ba = book_mid(m["token"])
            if mid is not None:
                m["last_mid"] = mid
            want_exit = exit_ask_price(bb)
            if exit_ask_stale(want_exit, m.get("ask_px"), m.get("last_exit_ts"), time.time()):
                if m["ask_id"] and m["ask_id"] in oo:
                    try:
                        c.cancel_orders([m["ask_id"]])
                        oo.pop(m["ask_id"], None)
                    except Exception:
                        pass
                m["ask_id"], m["ask_px"], m["ask_matched"] = None, None, 0
            if m["ask_id"] is None and want_exit is not None and m["inv"] >= 5:
                size = exit_size(m["inv"])
                if size >= 5:
                    oid = place(c, m["token"], "SELL", want_exit, size)
                    if oid:
                        m["ask_id"], m["ask_px"], m["ask_matched"] = oid, want_exit, 0.0
                        m["last_exit_ts"] = time.time()
                        print(f"exit-ladder {m['q'][:36]}: SELL {size} sh @ {want_exit}")
            json.dump(st, open(STATE, "w"))
            continue
        if frozen and not (m.get("dead") and m.get("exit_ladder")):
            continue    # frozen: structural legs do not re-quote; only dead-leg exits run
        # re-center
        mid, bb, ba = book_mid(m["token"])
        if mid is None:
            continue
        m["last_mid"] = mid
        half = min(m["max_spread"] / 2, 0.02)          # quote within program max spread, cap 2c
        want_bid = round(mid - half, 3)
        want_ask = round(mid + half, 3)
        # cancel drifted quotes
        for side_key, px_key, drift in (("bid_id", "bid_px", 0.015), ("ask_id", "ask_px", 0.015)):
            oid = m.get(side_key)
            if oid and oid in oo and abs(float(oo[oid]["price"]) - (want_bid if side_key == "bid_id" else want_ask)) > drift:
                try:
                    c.cancel_orders([oid])
                    oo.pop(oid, None)
                except Exception:
                    pass
                m[side_key], m[px_key] = None, None
        slice_left = max(0.0, MARKET_CAP - m["cost"])
        # bid quote
        if m["bid_id"] is None and headroom() > 10 and slice_left > 10:
            budget = min(slice_left, headroom() * 0.9)
            size = min(200.0, budget / want_bid)
            if size >= max(m["min_size"], 10):
                oid = place(c, m["token"], "BUY", want_bid, size)
                if oid:
                    m["bid_id"], m["bid_px"], m["bid_matched"] = oid, want_bid, 0.0
                    placed_this_run[0] += size * want_bid
        # ask quote (needs inventory)
        if m["ask_id"] is None and m["inv"] >= max(m["min_size"], 5):
            size = min(m["inv"], max(m["min_size"], 5))
            if size >= 5:
                oid = place(c, m["token"], "SELL", want_ask, size)
                if oid:
                    m["ask_id"], m["ask_px"], m["ask_matched"] = oid, want_ask, 0.0
        json.dump(st, open(STATE, "w"))

    # --- MTM & kill rules (dead weather legs carved out — see pilot_pnl / book_sell)
    mtm, struct_realized, trading_pnl = pilot_pnl(st)
    rw = rewards_earned(funder, st["start_ts"])

    if trading_pnl < KILL_TRADING_PNL and not st.get("frozen"):
        # surgical freeze: cancel STRUCTURAL-leg orders, but PRESERVE owner-directed
        # dead-leg exits (the Tel Aviv maker exit is risk REDUCTION — a freeze must not
        # cancel the order that exists to unwind the dead weather leg).
        ids = [m[k] for m in st["markets"] for k in ("bid_id", "ask_id")
               if m.get(k) and not m.get("dead")]
        if ids:
            try:
                c.cancel_orders(ids)
            except Exception:
                pass
        st["frozen"] = True
        st["freeze_reason"] = (f"kill-rule: structural trading PnL ${trading_pnl:.2f} "
                               f"< {KILL_TRADING_PNL} (dead weather legs carved out)")
        json.dump(st, open(STATE, "w"))
        telegram("🛑 REWARDS PILOT FROZEN (kill rule)\n" + st["freeze_reason"] +
                 f"\nStructural realized {struct_realized:+.2f} + MTM {mtm:+.2f}. "
                 f"Rewards so far ${rw:.2f}. Structural quotes cancelled; dead-leg exits "
                 f"continue; inventory held to resolution.")
        return
    if day >= 3 and not st["markets"]:
        st["frozen"] = True
        st["freeze_reason"] = "no qualifying markets found by day 3"
        json.dump(st, open(STATE, "w"))
        telegram("🏦 Rewards pilot frozen: no qualifying quiet markets by day 3. "
                 "Quotes never armed; nothing to unwind.")
        return
    if day >= 3 and st["markets"] and rw == 0 and not st.get("rw_flagged"):
        # quoted for >=3 days but zero REWARD activity rows -> eligibility mismatch
        st["rw_flagged"] = True
        st["frozen"] = True
        st["freeze_reason"] = "day-3 kill rule: quoted but $0 rewards credited (eligibility mismatch)"
        json.dump(st, open(STATE, "w"))
        ids = [m[k] for m in st["markets"] for k in ("bid_id", "ask_id")
               if m.get(k) and not m.get("dead")]   # surgical: preserve dead-leg exits
        if ids:
            try:
                c.cancel_orders(ids)
            except Exception:
                pass
        telegram("🛑 REWARDS PILOT FROZEN (kill rule b)\nQuoting since day 1 but the rewards "
                 "program credited $0 — eligibility mismatch (minSize/quote-share rules). "
                 "Quotes cancelled; inventory held to redemption.")
        return

    # --- daily report ~21:00 UTC and day-7 verdict
    today = now.strftime("%Y-%m-%d")
    if now.hour >= REPORT_HOUR and today not in st["reports"]:
        lines = [f"🏦 Rewards pilot — day {day}/{PILOT_DAYS} ({today})"]
        for m in st["markets"]:
            q_state = (f"bid {m['bid_px']}" if m["bid_id"] else "no bid") + " / " + \
                      (f"ask {m['ask_px']}" if m["ask_id"] else ("no ask (no inv)" if m["inv"] < 5 else "no ask"))
            lines.append(f"  {m['q'][:44]:44s} ${m['rate']:.0f}/d  {q_state}  inv {m['inv']:.0f} @ {m['cost']:.0f}$")
        dead_note = (f" | weather legs dead (carved out, realized {float(st.get('dead_realized', 0)):+.2f})"
                     if st.get("dead_realized") else "")
        lines.append(f"  rewards earned ${rw:.2f} (wallet-wide — the activity API gives no "
                     f"per-market attribution, so this includes other sleeves' share) | "
                     f"structural trading PnL ${trading_pnl:.2f} "
                     f"(realized {struct_realized:+.2f}, MTM {mtm:+.2f}) | inv cost ${inv_cost:.0f}{dead_note}")
        for pr in st.get("pairs", []):
            if not pr.get("enabled"):
                continue
            lines.append(f"  {str(pr.get('label', 'pair'))[:26]:26} ladder: "
                         f"{float(pr.get('inv_Yes', 0)):.0f}sh Yes / "
                         f"{float(pr.get('inv_No', 0)):.0f}sh No "
                         f"({pr.get('completed_pairs', 0):.0f} pairs locked @ $1) "
                         f"MTM ${float(pr.get('mtm', 0)):+.2f}"
                         + ("  [FROZEN — " + str(pr.get("kill_reason", "")) + "]"
                            if pr.get("killed") else ""))
        verdict = ""
        if day >= PILOT_DAYS:
            net = rw + trading_pnl
            verdict = (f"\nVERDICT (day {day}): net ${net:+.2f} (rewards line is wallet-wide, "
                       f"not pilot-only — API limitation, see daily report caveat) — "
                       + ("rewards > adverse selection: KEEP as a capped sleeve (re-arm next cycle)."
                          if net > 0 and rw > 0 else
                          "adverse selection >= rewards: RETIRE the family, exclusion stands."))
            st["frozen"] = True
            st["freeze_reason"] = "day-7 verdict"
            ids = [m[k] for m in st["markets"] for k in ("bid_id", "ask_id")
                   if m.get(k) and not m.get("dead")]   # surgical: preserve dead-leg exits
            if ids:
                try:
                    c.cancel_orders(ids)          # quotes-off wind-down (pilot quotes only)
                except Exception:
                    pass
        telegram("\n".join(lines) + verdict)
        st["reports"].append(today)
    json.dump(st, open(STATE, "w"))


if __name__ == "__main__":
    main()
