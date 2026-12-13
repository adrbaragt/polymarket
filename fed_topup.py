#!/usr/bin/env python3
"""fed_topup.py — guarded one-shot top-up of the Fed 3.75% paired-bid ladder.

Owner directive 2026-12-13 (~20:40 UTC): "When tomorrow redemption block arrives,
top it up. Suggest the amount." Recommendation given: +$180 (ladder to Indiana
dollar-parity: 284 pairs, ~$278.60 total). This script fires ONCE, only when:
  * it has not fired before (fed_topup_state.json),
  * effective headroom allows it: balance - resting buy notional >= TOPUP_USD + BUFFER,
  * the pair arb still exists (best bids sum <= 0.99) and quotes stay rewards-band-legal.
Deploys min(TOPUP_USD, headroom - BUFFER) as 20+ sh post-only GTC clips per side,
appends the orders to the deploy file AND the pilot's state block, Telegram one-liner.

    python3 fed_topup.py            # armed check (cron hourly :26)
    python3 fed_topup.py --dry-run  # report what it WOULD do, place nothing
"""
import argparse
import json
import os
import time

import stash_carry as S

HERE = os.path.dirname(os.path.abspath(__file__))
DEPLOY = os.path.join(HERE, "fed_375_pair_deploy.json")
STATE = os.path.join(HERE, "fed_topup_state.json")
TOPUP_USD = 180.0     # recommended amount (owner-delegated sizing)
BUFFER = 80.0         # never go below this uncommitted headroom after firing
MIN_CLIP = 20         # rewards min_size
MAX_CLIPS_PER_SIDE = 8


def headroom():
    c, funder, raw = S.client()
    oo = c.get_open_orders()
    pinned = 0.0
    for o in oo:
        rem = max(float(o.get("original_size") or 0) - float(o.get("size_matched") or 0), 0.0)
        pinned += rem * float(o["price"])
    return c, funder, raw, pinned, raw - pinned


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if os.path.exists(STATE) and not args.dry_run:
        st = json.load(open(STATE))
        print(f"top-up already fired {st.get('fired_at')} — nothing to do")
        return
    dep = json.load(open(DEPLOY))
    cid = dep["cid"]

    c, funder, raw, pinned, unh = headroom()
    budget = min(TOPUP_USD, unh - BUFFER)
    print(f"balance ${raw:,.2f} | resting pinned ${pinned:,.2f} | uncommitted ${unh:,.2f} "
          f"| top-up budget ${budget:,.2f} (cap ${TOPUP_USD:.0f}, buffer ${BUFFER:.0f})")
    if budget < 2 * MIN_CLIP * 0.98 * 2:      # < ~$78: two 20sh clips/side not affordable
        print("headroom insufficient — waiting for the redemption block (recheck hourly)")
        return

    # live books + pair check
    r = S.S.get(f"{S.GAMMA}/markets", params={"condition_ids": cid}, timeout=25).json()[0]
    outs = json.loads(r["outcomes"]); toks = json.loads(r["clobTokenIds"])
    books = {}
    for i, name in enumerate(outs):
        bk = S.S.get(f"{S.CLOB}/book", params={"token_id": str(toks[i])}, timeout=20).json()
        bids = sorted(((float(x["price"]), float(x["size"])) for x in bk.get("bids", [])), reverse=True)
        asks = sorted(((float(x["price"]), float(x["size"])) for x in bk.get("asks", [])))
        books[name] = {"tok": str(toks[i]), "bb": bids[0][0] if bids else None,
                       "ba": asks[0][0] if asks else None}
    py = min(books["Yes"]["bb"], books["Yes"]["ba"] - 0.01)
    pn = min(books["No"]["bb"], books["No"]["ba"] - 0.01)
    pair = py + pn
    print(f"YES {books['Yes']['bb']}/{books['Yes']['ba']} -> clip {py} | "
          f"NO {books['No']['bb']}/{books['No']['ba']} -> clip {pn} | pair {pair:.3f}")
    if pair > 0.99:
        print("pair arb gone (>=0.99) — NOT firing; recheck later")
        return

    # sizing: share-symmetric clips >= MIN_CLIP
    per_side = int(budget // pair)
    n_clips = MAX_CLIPS_PER_SIDE
    clip = max(MIN_CLIP, per_side // n_clips)
    while clip * n_clips * pair > budget and n_clips > 1:
        n_clips -= 1
        clip = max(MIN_CLIP, per_side // n_clips)
    if clip < MIN_CLIP:
        print(f"sizing degenerate (clip {clip}) — waiting")
        return
    cost = clip * n_clips * pair
    print(f"plan: {n_clips} clips/side x {clip} sh @ {py}/{pn} = ${cost:,.2f} "
          f"({clip * n_clips} added pairs/side)")
    if args.dry_run:
        print("DRY RUN — nothing placed")
        return

    from py_clob_client_v2.clob_types import OrderArgsV2, OrderType, PartialCreateOrderOptions
    from py_clob_client_v2.order_builder import BUY
    placed, failed = [], []
    for side_name, px in (("Yes", py), ("No", pn)):
        for k in range(n_clips):
            a = OrderArgsV2(token_id=books[side_name]["tok"], price=px,
                            size=float(clip), side=BUY)
            try:
                try:
                    res = c.create_and_post_order(a, order_type=OrderType.GTC, post_only=True)
                except Exception as e1:
                    if "1271" in str(e1) or "signature" in str(e1).lower():
                        res = c.create_and_post_order(a, PartialCreateOrderOptions(version=3),
                                                      order_type=OrderType.GTC, post_only=True)
                    else:
                        raise
                st_ = res.get("status"); oid = res.get("orderID") or res.get("orderId")
                ok = st_ in ("matched", "live", "delayed") and not res.get("errorMsg")
                rec = {"side": side_name, "sh": clip, "px": px, "id": oid,
                       "status": st_, "err": res.get("errorMsg", "")}
                (placed if ok else failed).append(rec)
                print(f"{side_name} clip{k+1}: {st_} {clip}sh @ {px} err={res.get('errorMsg','')!r}")
            except Exception as e:
                failed.append({"side": side_name, "clip": k + 1, "err": str(e)[:140]})
                print(f"{side_name} clip{k+1}: FAILED {str(e)[:120]}")
            time.sleep(3)
    if not placed:
        print("nothing placed — state untouched, will recheck hourly")
        return

    # persist: deploy file + pilot block orders + fired state
    dep["orders"].extend(placed)
    dep["topup"] = {"posted": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "clips": len(placed), "clip_sh": clip, "px": {"Yes": py, "No": pn},
                    "cost_usd": round(sum(p["sh"] * p["px"] for p in placed), 2)}
    json.dump(dep, open(DEPLOY, "w"), indent=1)
    # pair_watch.py owns the ladder state now (and merges order ids from the deploy
    # file each cycle as a backstop); keep its state in sync for immediacy.
    try:
        wpath = os.path.join(HERE, "pair_watch_state.json")
        wst = json.load(open(wpath))
        for b in wst.get("blocks", []):
            if b.get("cid") == cid:
                have = {o.get("id") for o in b.get("orders", [])}
                for o in placed:
                    if o.get("id") and o["id"] not in have:
                        b.setdefault("orders", []).append(o)
                b["imbalance_sh"] = 100.0   # scale with the bigger ladder (~2 clips+)
        json.dump(wst, open(wpath, "w"), indent=1)
        print("pair_watch state updated with new order ids")
    except Exception as e:  # noqa: BLE001
        print("pair_watch state update skipped (deploy file + watcher merge backstop):",
              str(e)[:120])
    json.dump({"fired_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
               "placed": len(placed), "failed": len(failed), "cost_usd": dep["topup"]["cost_usd"]},
              open(STATE, "w"), indent=1)
    S.telegram(f"🏛 Fed 3.75% ladder topped up: +{len(placed)} clips ({clip}sh/side @ "
               f"{py}/{pn}), ${dep['topup']['cost_usd']:,.2f} — ladder now "
               f"{sum(o['sh'] for o in dep['orders'] if o['side']=='Yes')} pairs-capable")


if __name__ == "__main__":
    main()
