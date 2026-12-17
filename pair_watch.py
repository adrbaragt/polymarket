#!/usr/bin/env python3
"""pair_watch.py — 5-minute auth-free watcher for the pilot's paired-bid ladders.

Split out of rewards_pilot.py (30-min heartbeat) 2026-12-13 on owner approval:
pair-ladder shock response is latency-bound — fixed resting bids get lifted
one-sided during a narrative repricing, and the imbalance alarm / kill-cancel
can only act when a cycle notices. This watcher:
  * steady-state makes ZERO authenticated calls (positions + books are public);
  * derives CLOB L2 credentials ONLY when a kill fires (cancel_orders) OR once an
    hour for the order-status reconciliation (blind-spot fix 2026-12-14, below);
  * hourly venue-status check: the watcher used to track FILLS (public positions)
    and MTM (public books) but never asked the venue whether the clips were still
    RESTING — venue- or owner-side removals were invisible until order_watch
    noticed (the 2026-12-14 ladder removals went unremarked for hours). The
    reconciliation marks gone any live order absent from the venue open list —
    ONLY on a successful authed call, so an api-key 400 race can never false-mark
    — and Telegrams once per removal event per block. Gone orders are excluded
    from kill-cancel lists and shown as OFF BOOK in the beat line;
  * owns the blocks in pair_watch_state.json (migrated from
    rewards_pilot_state.json on first run; deploy files are the orders
    backstop — any order id present in a deploy file gets merged in, which is
    how fed_topup.py additions propagate even if its state edit misses);
  * rewards_pilot.py READS this state for its daily report lines only;
  * tiered MANUAL breakers (owner-approved 2026-12-15, "D"): per-block YES-mid
    thresholds (BREAKER below) alert above the -20 auto-kill — T1 at 0.07
    (sell half + cancel half the clips), T2 at 0.05 (sell all + cancel all
    clips). Alert-only: exits are owner actions; one-shot per tier; muted once
    the inventory is pair-symmetric. Clips themselves are never touched by tiers.

    python3 pair_watch.py     # one pass (cron 2-59/5 * * * *)
"""
import json
import os
import sys
import time

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "pair_watch_state.json")
PILOT_STATE = os.path.join(HERE, "rewards_pilot_state.json")
ENVF = os.path.join(HERE, ".env")
GAMMA = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"
DATA = "https://data-api.polymarket.com"
SEEDS = [  # (deploy-file, label, default imbalance threshold in shares)
    ("indiana_dec28_hedge.json", "Indiana Dec-2028", 142.0),
    ("fed_375_pair_deploy.json", "Fed 3.75% 2027", 50.0),
]
KILL_USD = -20.0
# Tiered MANUAL breakers (owner-approved 2026-12-15, "D"): bound a ladder's
# naked-side bleed with alerts ABOVE the -20 auto-kill, clips untouched.
# Alert-only: the exit itself is an owner action (real-money approval rule).
# Thresholds on the YES top-of-book mid (same source as the MTM math).
# Recipes keep the ladder share-symmetric: a half exit cancels half the clips,
# a full exit cancels all of them (clips left behind a flat/short YES book
# invert the risk into a naked NO tail if a rally fills them).
BREAKER = {
    "Fed 3.75% 2027": {"half_px": 0.07, "all_px": 0.05},
}
STATUS_INTERVAL = 3600   # seconds between venue order-status reconciliations (hourly)
S = requests.Session()
S.headers.update({"User-Agent": "pair-watch/1.0"})


def env(path, key):
    for line in open(path):
        s = line.strip()
        if s.startswith(key + "=") and not s.startswith("#"):
            return s.split("=", 1)[1].strip().strip('"').strip("'")
    raise KeyError(key)


def telegram(text):
    he = os.path.expanduser("~/.config/opencode-telegram-bot/.env")
    token = env(he, "TELEGRAM_BOT_TOKEN")
    chat = (env(he, "TELEGRAM_ALLOWED_USER_ID") or env(he, "TELEGRAM_HOME_CHANNEL")
            or env(he, "TELEGRAM_ALLOWED_USERS").split(",")[0])
    import urllib.parse
    import urllib.request
    data = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=data)
    try:
        return bool(json.load(urllib.request.urlopen(req, timeout=30)).get("ok"))
    except Exception as e:  # noqa: BLE001
        print("telegram error:", str(e)[:120])
        return False


def book_mid(tok):
    b = S.get(f"{CLOB}/book", params={"token_id": tok}, timeout=25).json()
    bids = sorted((float(x["price"]) for x in b.get("bids", [])), reverse=True)
    asks = sorted(float(x["price"]) for x in b.get("asks", []))
    if not bids or not asks:
        return None
    return round((bids[0] + asks[0]) / 2, 3)


def clob_client():
    """The ONLY authenticated step — used exclusively by the kill path."""
    sys.path.insert(0, "/home/hermes/.local/lib/python3.12/site-packages")
    from py_clob_client_v2.client import ClobClient
    pk, funder = env(ENVF, "POLY_PK"), env(ENVF, "POLY_FUNDER")
    last = None
    for attempt in range(4):
        try:
            c = ClobClient(CLOB, chain_id=137, key=pk, signature_type=3, funder=funder)
            c.set_api_creds(c.create_or_derive_api_key())
            return c
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(25 * (attempt + 1))   # de-collide the api-key derive race
    raise last


def reconcile_order_status(blocks):
    """Hourly venue order-liveness reconciliation (blind-spot fix 2026-12-14).

    The watcher tracked FILLS (public positions) and MTM (public books) but never
    asked the venue whether the clips were still RESTING, so silent removals
    (venue- or owner-side) went unremarked for hours. This does ONE authed
    get_open_orders per hour (gated by STATUS_INTERVAL, off the 5-min cycle): any
    tracked order not currently live is marked gone, and each block with newly-gone
    clips gets one terse Telegram. Filled orders are also absent from the open list,
    so the wording says 'filled or removed' — the positions-based fill logic books
    the good case separately. The gone mark prevents re-alerting the same clips.
    """
    events = []
    try:
        c = clob_client()
        live = {o["id"] for o in (c.get_open_orders() or [])}
    except Exception as e:  # noqa: BLE001
        print("pair_watch: order-status reconcile failed (auth):", str(e)[:100])
        return events
    for b in blocks:
        newly = []
        for o in b.get("orders", []):
            oid = o.get("id")
            if not oid or o.get("done") or o.get("gone"):
                continue
            if oid not in live:
                o["gone"] = True
                o["gone_ts"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                newly.append(o)
        if not newly:
            continue
        resting = sum(1 for o in b.get("orders", [])
                      if o.get("id") and not o.get("done") and not o.get("gone"))
        events.append(f"OFF-BOOK {b.get('label')}: {len(newly)} clip(s) no longer "
                      f"resting (filled or removed); {resting} still live")
        telegram(f"⚠️ {b.get('label')} ladder: {len(newly)} clip(s) no longer resting "
                 f"(filled or venue/owner removal); {resting} still live.")
    return events


def load_blocks():
    blocks = []
    if os.path.exists(STATE):
        try:
            blocks = json.load(open(STATE)).get("blocks", [])
        except Exception:  # noqa: BLE001
            blocks = []
    if not blocks:
        try:
            pst = json.load(open(PILOT_STATE))
            blocks = list(pst.get("pairs") or ([pst["pair"]] if pst.get("pair") else []))
            if blocks:
                print(f"migrated {len(blocks)} block(s) from pilot state "
                      f"(pilot keeps a stale copy; it no longer reads it)")
        except Exception:  # noqa: BLE001
            pass
    # seed missing blocks from deploy files
    have = {b.get("cid") for b in blocks}
    for fname, label, imb in SEEDS:
        path = os.path.join(HERE, fname)
        if not os.path.exists(path):
            continue
        src = json.load(open(path))
        if src.get("retired"):
            continue   # owner-retired ladder: never re-seed from a retired deploy file
        if src.get("cid") in have:
            continue
        toks = src.get("tokens")
        if not toks:
            r = S.get(f"{GAMMA}/markets",
                      params={"condition_ids": src["cid"]}, timeout=25).json()[0]
            outs = json.loads(r["outcomes"])
            toks = {o: str(t) for o, t in zip(outs, json.loads(r["clobTokenIds"]))}
        blocks.append({"enabled": True, "label": label, "cid": src["cid"],
                       "q": src.get("leg") or label, "posted": src.get("posted"),
                       "orders": src.get("orders", []), "tokens": toks,
                       "funder": env(ENVF, "POLY_FUNDER"), "kill_usd": KILL_USD,
                       "imbalance_sh": imb, "killed": False})
        print(f"seeded {label} from {fname}")
    # merge order ids that exist in deploy files but not in a block (fed_topup path)
    for fname, label, _ in SEEDS:
        path = os.path.join(HERE, fname)
        if not os.path.exists(path):
            continue
        src = json.load(open(path))
        if src.get("retired"):
            continue   # retired deploy file: never merge its order ids back in
        for b in blocks:
            if b.get("cid") != src.get("cid"):
                continue
            have_ids = {o.get("id") for o in b.get("orders", [])}
            added = 0
            for o in src.get("orders", []):
                if o.get("id") and o["id"] not in have_ids:
                    b.setdefault("orders", []).append(o)
                    added += 1
            if added:
                print(f"merged {added} order(s) into {label} from {fname}")
    return blocks


def save_blocks(blocks, status_ts=None):
    doc = {"blocks": blocks,
           "updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    if status_ts is not None:
        doc["status_ts"] = status_ts   # epoch of last order-liveness reconcile
    tmp = STATE + ".tmp"
    json.dump(doc, open(tmp, "w"), indent=1)
    os.replace(tmp, STATE)


def read_status_ts():
    try:
        return float(json.load(open(STATE)).get("status_ts") or 0)
    except Exception:  # noqa: BLE001
        return 0.0


def main():
    blocks = load_blocks()
    active = [b for b in blocks if b.get("enabled") and not b.get("killed")]
    if not active:
        print("pair_watch: no active blocks")
        if blocks:
            save_blocks(blocks)
        return
    try:
        allpos = S.get(f"{DATA}/v2/positions",
                       params={"user": env(ENVF, "POLY_FUNDER"), "limit": 500},
                       timeout=30).json().get("data") or []
    except Exception as e:  # noqa: BLE001
        print("pair_watch: positions read failed:", str(e)[:100])
        return
    events, beat = [], []
    # hourly order-liveness reconciliation (blind-spot fix 2026-12-14): the 5-min
    # cycle tracks fills/MTM from public data; this gate adds ONE authed venue
    # check per hour (STATUS_INTERVAL) so clips that left the book — venue-side or
    # owner-side — are marked gone and reported instead of silently vanishing.
    status_ts = read_status_ts()
    if time.time() - status_ts >= STATUS_INTERVAL:
        events.extend(reconcile_order_status(active))
        status_ts = time.time()
    kill_client = None
    for b in active:
        label = b.get("label", "pair")
        pos = {p.get("outcome"): p for p in allpos
               if p.get("condition_id") == b["cid"]}
        for side in ("Yes", "No"):
            true_inv = float((pos.get(side) or {}).get("current_size") or 0)
            last = float(b.get(f"last_{side}", 0.0))
            if true_inv > last + 0.5:
                delta = true_inv - last
                px = next((o["px"] for o in b.get("orders", [])
                           if o.get("side") == side), 0.0)
                b[f"cost_{side}"] = float(b.get(f"cost_{side}", 0.0)) + delta * px
                b[f"inv_{side}"] = float(b.get(f"inv_{side}", 0.0)) + delta
                events.append(f"FILL {label} {side}: +{delta:.0f} sh @ ~{px} "
                              f"(${delta * px:.2f})")
            elif abs(true_inv - last) > 0.5:
                events.append(f"RECON {label} {side}: state {last:.1f} vs chain "
                              f"{true_inv:.1f} — trusting chain")
            b[f"last_{side}"] = true_inv
        iy, ino = float(b.get("inv_Yes", 0.0)), float(b.get("inv_No", 0.0))
        mtm = 0.0
        for side in ("Yes", "No"):
            inv, cost = float(b.get(f"inv_{side}", 0.0)), float(b.get(f"cost_{side}", 0.0))
            if inv <= 0 or cost <= 0:
                continue
            mid = None
            try:
                mid = book_mid(b["tokens"][side])
            except Exception:  # noqa: BLE001
                pass
            if mid is not None:
                mtm += inv * (mid - cost / inv)
                b[f"mid_{side}"] = mid
        b["mtm"], b["completed_pairs"] = round(mtm, 2), min(iy, ino)
        ymid = b.get("mid_Yes")
        beat.append(f"{label}: Y{iy:.0f}/N{ino:.0f} pairs {min(iy, ino):.0f} "
                    f"mtm {mtm:+.2f}" + (f" ymid {ymid:.3f}" if ymid is not None else ""))
        # tiered manual breakers (owner-approved 2026-12-15 "D"): alert-only,
        # one-shot per tier, suppressed once the inventory is pair-symmetric
        # (iy <= ino) — a hedged book has no naked bleed to bound.
        brk = BREAKER.get(label)
        if brk and iy > ino and ymid is not None:
            if ymid <= brk["all_px"] and not b.get("brk_t2"):
                b["brk_t2"] = True
                events.append(f"BREAKER-T2 {label}: YES mid {ymid} <= {brk['all_px']}")
                telegram(f"🔴 {label} breaker T2: YES mid {ymid:.3f} <= {brk['all_px']} "
                         f"(MTM {mtm:+.2f}). Owner: sell all {iy:.0f} YES sh at bid and "
                         f"cancel ALL live NO clips — leaving clips behind a flat YES "
                         f"book inverts the risk into a naked NO tail if a rally fills them.")
            elif ymid <= brk["half_px"] and not b.get("brk_t1"):
                b["brk_t1"] = True
                events.append(f"BREAKER-T1 {label}: YES mid {ymid} <= {brk['half_px']}")
                telegram(f"🟠 {label} breaker T1: YES mid {ymid:.3f} <= {brk['half_px']} "
                         f"(MTM {mtm:+.2f}). Owner: sell {iy / 2:.0f} of {iy:.0f} YES sh "
                         f"at bid and cancel half the live NO clips (stay share-symmetric); "
                         f"hold the rest. Auto-kill at {b.get('kill_usd', KILL_USD)} still armed.")
        if abs(iy - ino) >= float(b.get("imbalance_sh", 142.0)) and not b.get("imb_alarmed"):
            b["imb_alarmed"] = True
            events.append(f"ALARM {label}: imbalance {iy - ino:+.0f} sh")
            telegram(f"⚖️ {label} pair imbalance: {iy:.0f} Yes vs {ino:.0f} No "
                     f"(net {iy - ino:+.0f} sh one-sided) — clips filling unevenly; "
                     f"hedge completion is manual for now")
        if mtm < float(b.get("kill_usd", KILL_USD)) and not b.get("killed"):
            if not b.get("kill_notified"):
                b["kill_notified"] = True
                try:
                    if kill_client is None:
                        kill_client = clob_client()
                    ids = [o["id"] for o in b.get("orders", []) if o.get("id")
                           and not o.get("done") and not o.get("gone")]
                    kill_client.cancel_orders(ids)
                    b["killed"] = True
                    b["kill_reason"] = (f"pair MTM {mtm:+.2f} < "
                                        f"{b.get('kill_usd', KILL_USD)}")
                    events.append(f"KILL {label}: {b['kill_reason']}")
                    telegram(f"🛑 {label} pair FROZEN: {b['kill_reason']} — remaining "
                             f"bids cancelled; {min(iy, ino):.0f} completed pairs + "
                             f"naked inventory held to resolution")
                except Exception as e:  # noqa: BLE001
                    # cancel failed — stay active so the next cycle retries;
                    # kill_notified prevents a second Telegram spam
                    events.append(f"KILL PENDING {label}: cancel failed "
                                  f"({str(e)[:60]}), retrying next cycle")
                    print(f"pair_watch kill-cancel failed for {label}: {str(e)[:120]}")
    save_blocks(blocks, status_ts)
    for e in events:
        print(f"pair_watch EVENT {e}")
    print("pair_watch ok | " + " | ".join(beat))


if __name__ == "__main__":
    main()
