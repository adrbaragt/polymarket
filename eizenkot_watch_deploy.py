#!/usr/bin/env python3
"""eizenkot_watch_deploy.py — watches the Israel-PM (Eizenkot) settlement and,
once the freed cash lands in the prediction wallet, scans for short-dated
near-certain carries and stakes up to (spendable - $30) into them maker-only.

Watch part: Telegrams once when the Eizenkot market closes/resolves and once
when the redemption actually lifts uncommitted cash by >= $100.
Deploy part (one-shot): >= $150 uncommitted triggers a scan via carry_advisor:
  * window 12-96h to resolution, return 1.5-4.5%, depth >= 100sh, volume >= $20k
  * excludes sports (automatic), crypto, the held political-succession themes
    (Spain/NZ/Israel-Iran/TW races/Hualien/LA-05) and the GPU index
  * top-2 distinct legs by %/day, <= $100 each, post-only bids one tick under
    the correct-side ask (YES book -> ask-tick; NO side -> (1-yes_bid)-tick),
    v3 signing fallback, cross-retry then stand-down (never chase)
If nothing qualifies: information Telegram, stays armed, re-checked hourly.
State: eizenkot_watch_state.json. Never prints secrets.
"""
import datetime as dt
import importlib.util
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "eizenkot_watch_state.json")
MIN_FIRE = 150.0          # uncommitted needed to deploy
RESERVE = 30.0            # always keep this uncommitted
MAX_LEGS = 2
PER_LEG_CAP = 100.0
CUTOFF = dt.datetime(2026, 12, 12, 12, 0, tzinfo=dt.UTC)

EXCL = ("bitcoin", "ethereum", "btc ", "eth ", "crypto", "solana", "feij", "luxon",
        "eizenkot", "netanyahu", "israel", "iran", "ceasefire", "ornn", "hualien",
        "la-05", "new zealand", "spanish", "spain")


def load_state():
    if os.path.exists(STATE):
        try:
            return json.load(open(STATE))
        except Exception:
            pass
    return {}


def save_state(st):
    json.dump(st, open(STATE, "w"))


def ca_module():
    spec = importlib.util.spec_from_file_location("ca_mod", os.path.join(HERE, "carry_advisor.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def gamma_market(ca, slug):
    j = ca.get(f"{ca.GAMMA}/markets", {"slug": slug})
    return j[0] if j else None


def wallet(c):
    from py_clob_client_v2.clob_types import BalanceAllowanceParams, AssetType
    b = c.get_balance_allowance(BalanceAllowanceParams(asset_type=AssetType.COLLATERAL))
    raw = int(b["balance"])/1e6
    oo = c.get_open_orders()
    res = sum(float(x["original_size"]) * float(x["price"]) for x in oo if x.get("side") == "BUY")
    return raw, raw - res, oo


def pick(cands):
    ok = []
    for c in cands:
        q = c["question"].lower()
        if any(t in q for t in EXCL):
            continue
        if c["hours_to_end"] is None or not (12 <= c["hours_to_end"] <= 96):
            continue
        if c["depth_sh"] < 100 or c["volume_usd"] < 20000:
            continue
        if not (0.015 <= c["gross_ret_pct"]/100 <= 0.045):
            continue
        ok.append(c)
    ok.sort(key=lambda c: (-c["per_day_pct"], -c["depth_sh"]))
    out, seen = [], set()
    for c in ok:
        key = c.get("slug") or c["question"]
        if key in seen:
            continue
        seen.add(key)
        out.append(c)
        if len(out) == MAX_LEGS:
            break
    return out


def main():
    st = load_state()
    if st.get("deploy_done"):
        return
    ca = ca_module()
    sys.path.insert(0, "/home/hermes/.local/lib/python3.12/site-packages")
    from py_clob_client_v2.client import ClobClient
    from py_clob_client_v2.clob_types import OrderArgsV2, OrderType, PartialCreateOrderOptions
    from py_clob_client_v2.order_builder import BUY

    def env(k):
        for line in open(os.path.join(HERE, ".env")):
            s = line.strip()
            if s.startswith(k+"="):
                return s.split("=", 1)[1].strip().strip('"').strip("'")
    pk, funder = env("POLY_PK"), env("POLY_FUNDER")
    c = ClobClient("https://clob.polymarket.com", chain_id=137, key=pk, signature_type=3, funder=funder)
    c.set_api_creds(c.create_or_derive_api_key())
    raw, spendable, oo = wallet(c)
    now = dt.datetime.now(dt.UTC)
    print(f"{now:%m-%d %H:%M} UTC raw ${raw:,.2f} uncommitted ${spendable:,.2f}")

    # --- watch: Eizenkot settlement -----------------------------------------
    eis = gamma_market(ca, "will-gadi-eizenkot-be-the-next-prime-minister-of-israel")
    if eis and not st.get("eizenkot_notified"):
        closed = bool(eis.get("closed")) or (not eis.get("acceptingOrders", True))
        if closed:
            ca.telegram(f"🇮 Eizenkot market resolved/closed (bid/ask {eis.get('bestBid')}/{eis.get('bestAsk')}). "
                        f"Redemption should follow within hours; deployer will act when the cash lands.")
            st["eizenkot_notified"] = True
            save_state(st)
    if spendable - st.get("last_spendable", 0) >= 100 and st.get("last_spendable", 0) > 0:
        ca.telegram(f"💰 Freed cash detected: uncommitted ${st.get('last_spendable'):,.2f} -> ${spendable:,.2f}. "
                    "Scanning and stashing now.")
    st["last_spendable"] = round(spendable, 2)
    save_state(st)

    # --- deploy --------------------------------------------------------------
    if spendable < MIN_FIRE:
        if now >= CUTOFF:
            ca.telegram("⚠️ Eizenkot funds never reached the wallet (or below $150) before cutoff — nothing stashed.")
            st["deploy_done"] = True
            save_state(st)
        return  # quiet waiting cycles until the cash lands
    if now >= CUTOFF:
        ca.telegram("⚠️ Deploy cutoff passed — nothing stashed.")
        st["deploy_done"] = True
        save_state(st)
        return

    cands, nm, n_ev = ca.scan(4.0, 0.012, 0.048)
    legs = pick(cands)
    if not legs:
        msg = (f"🔍 Post-Eizenkot scan ({now:%m-%d %H:%M} UTC): {len(cands)} in-band markets <=4d but none passes the "
               "filters (dated 12-96h, depth>=100, vol>=$20k, non-crypto, non-held-theme). Cash held idle — "
               "idle is a position. Will re-check at the 08:00/16:00 advisor runs.")
        ca.telegram(msg)
        st["empty_scan_at"] = now.isoformat()
        st["deploy_done"] = True   # one report per landing; manual/advisor takes over
        save_state(st)
        return

    budget = min(spendable - RESERVE, MAX_LEGS * PER_LEG_CAP)
    placed = []
    resting_tokens = {str(x.get("asset_id")) for x in oo if x.get("side") == "BUY"}
    for i, leg in enumerate(legs):
        slug = leg.get("slug") or ""
        m = gamma_market(ca, slug) if slug else None
        if not m or not m.get("acceptingOrders", False):
            placed.append(f"(skip {slug}: unavailable)")
            continue
        outs = json.loads(m["outcomes"]); toks = json.loads(m["clobTokenIds"])
        side = leg["side"]
        tok = toks[outs.index(side)]
        if str(tok) in resting_tokens:
            placed.append(f"(skip {slug[:40]}: bid already resting)")
            continue
        usd = min(budget / len(legs), PER_LEG_CAP)
        for attempt in range(3):
            if side == "Yes":
                px = round(float(m.get("bestAsk") or 1) - 0.001, 3)
            else:
                px = round((1 - float(m.get("bestBid") or 0)) - 0.001, 3)
            ret = (1 - px) / px
            if not (0.015 <= ret <= 0.045) or px > 0.985:
                placed.append(f"(skip {slug[:40]}: repriced ask-implied {px}, ret {ret:.2%})")
                break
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
                placed.append(f"• {leg['question'][:56]} — BUY {size} {side} @ {px} (${px*size:.2f}, {ret:.2%})")
                break
            except Exception as e:
                if "crosses" in str(e):
                    time.sleep(2)
                    continue
                placed.append(f"(fail {slug[:40]}: {str(e)[:70]})")
                break
    msg = f"🏦 Freed-funds deploy ({now:%m-%d %H:%M} UTC, budget ${budget:,.2f}):\n" + "\n".join(placed)
    print(msg)
    ca.telegram(msg)
    st["deploy_done"] = bool(placed and not placed[0].startswith("("))
    st["note"] = "; ".join(p for p in placed if p.startswith("("))
    save_state(st)


if __name__ == "__main__":
    main()
