#!/usr/bin/env python3
"""Polymarket resting-order watcher -> Telegram notifications.

Runs hourly. Tracks all open (resting) orders for the account in POLY_FUNDER;
notifies on: new fills (partial or complete) and orders that disappear
(filled-matched or cancelled). First run only seeds state (no spam).
Reads POLY_PK/POLY_FUNDER from polymarket/.env and Telegram credentials from
~/.config/opencode-telegram-bot/.env (Adrbarocbot). Secrets are never printed.
"""
import datetime as dt
import json
import os
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "order_watch_state.json")
POLY_ENV = os.path.join(HERE, ".env")
TG_ENV = os.path.expanduser("~/.config/opencode-telegram-bot/.env")  # Adrbarocbot (migrated 2026-12-11)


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
    if not token or not chat:
        print("no telegram credentials; notification not sent")
        return False
    data = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=data)
    try:
        return bool(json.load(urllib.request.urlopen(req, timeout=30)).get("ok"))
    except Exception as e:
        print("telegram error:", str(e)[:120])
        return False


_title_cache = {}


def order_label(o):
    """Short human label for an order: prefer the market question."""
    cid = o.get("market") or ""
    if cid and cid not in _title_cache:
        try:
            r = urllib.request.Request(
                "https://gamma-api.polymarket.com/markets?condition_ids=" + cid,
                headers={"User-Agent": "order-watch/1.0"})
            j = json.load(urllib.request.urlopen(r, timeout=20))
            q = j[0].get("question") if j else ""
            _title_cache[cid] = q or f"token ...{str(o.get('asset_id'))[-6:]}"
        except Exception:
            _title_cache[cid] = f"token ...{str(o.get('asset_id'))[-6:]}"
    name = _title_cache.get(cid, f"token ...{str(o.get('asset_id'))[-6:]}")
    return f"{name[:60]} ({o.get('side')} {o.get('original_size')} @ {o.get('price')})"


def fetch_open_orders():
    pk = env(POLY_ENV, "POLY_PK")
    funder = env(POLY_ENV, "POLY_FUNDER")
    sig = int(env(POLY_ENV, "POLY_SIG_TYPE", "3"))
    from py_clob_client_v2.client import ClobClient
    client = ClobClient("https://clob.polymarket.com", chain_id=137, key=pk,
                        signature_type=sig, funder=funder)
    client.set_api_creds(client.create_or_derive_api_key())
    out = {}
    for o in client.get_open_orders():
        out[o["id"]] = {
            "id": o["id"], "side": o.get("side"), "price": o.get("price"),
            "original_size": float(o.get("original_size") or 0),
            "size_matched": float(o.get("size_matched") or 0),
            "asset_id": o.get("asset_id"), "market": o.get("market"),
        }
    return client, out


def main(test=False):
    now = dt.datetime.now(dt.UTC).strftime("%Y-%m-%d %H:%M UTC")
    client, cur = fetch_open_orders()
    first_run = not os.path.exists(STATE)
    prev = {}
    if not first_run:
        try:
            prev = json.load(open(STATE))
        except Exception:
            first_run = True

    if first_run:
        json.dump(cur, open(STATE, "w"))
        print(f"{now}: seeded state with {len(cur)} resting orders; no notifications")
        if test:
            lines = "\n".join(f"• {order_label(o)} — {o['size_matched']:.0f}/{o['original_size']:.0f} filled"
                              for o in cur.values()) or "• (none resting)"
            telegram(f"✅ Order watcher armed. Currently resting:\n{lines}")
            print("test notice sent")
        return

    events = []
    for oid, p in prev.items():
        c = cur.get(oid)
        label = order_label(p)
        if c:  # still resting
            if c["size_matched"] > p["size_matched"] + 1e-9:
                got = c["size_matched"] - p["size_matched"]
                if c["size_matched"] + 1e-9 >= c["original_size"]:
                    events.append(f"✅ FULLY FILLED: {label} — {c['original_size']:.0f} shares done.")
                else:
                    events.append(f"⏳ Partial fill: {label} — {got:.2f} sh just filled "
                                  f"({c['size_matched']:.2f}/{c['original_size']:.2f} total).")
        else:  # vanished from open orders -> classify
            status = "gone"
            try:
                st = client.get_order(oid)
                status = (st or {}).get("status", "gone")
            except Exception:
                pass
            status = str(status).lower()
            rest = p["original_size"] - p["size_matched"]
            if status in ("matched", "filled"):
                events.append(f"✅ FULLY FILLED: {label} — final {rest:.2f} sh done "
                              f"({p['original_size']:.2f} total)." if rest > 1e-9
                              else f"✅ FULLY FILLED: {label}.")
            elif status in ("canceled", "cancelled"):
                events.append(f"🗑 Cancelled: {label} — {rest:.2f} "
                              f"sh had not filled.")
            elif rest <= 1e-9:
                events.append(f"✅ FULLY FILLED: {label} (status={status}).")
            else:
                # get_order returned no state: cannot tell fill from cancel
                events.append(f"❓ Order left the book unfilled ({rest:.2f} sh): {label} — "
                              f"status={status}; check activity (filled vs cancelled).")
    # new orders (placed by the user in the UI, or by us): track silently
    for oid in cur:
        if oid not in prev:
            print(f"new resting order tracked: {order_label(cur[oid])}")

    json.dump(cur, open(STATE, "w"))
    if events:
        msg = f"Polymarket orders — {now}\n" + "\n".join(events)
        print(msg)
        ok = telegram(msg)
        print("notifications sent:", ok)
    else:
        print(f"{now}: {len(cur)} resting orders, no changes")


if __name__ == "__main__":
    import sys
    main(test="--test" in sys.argv)
