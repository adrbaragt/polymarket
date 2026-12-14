#!/usr/bin/env python3
"""ladder_redeploy.py — one-time redeploy of both paired-bid ladders (owner, 2026-12-14).

Context: the owner removed the resting ladder clips earlier the same day (separate
session), which left pair_watch's order-liveness check about to report them "gone".
This redeploys both ladders at the owner-confirmed sizing:

    SHARE-SYMMETRIC, ~$400 total (~$200 per ladder).

Equal YES/NO *shares* per ladder (not equal dollars) so completed pairs lock the
sub-$1 spread with NO naked directional side. Clips respect the venue rewards
min_size. Bids are post-only GTC makers at min(best_bid, best_ask - 1 tick).

It also resets the pair_watch blocks (fresh fill counters — the removed clips never
filled) and rewrites the deploy files so load_blocks' merge backstop stays consistent
(old order ids must not be re-merged).

    python3 ladder_redeploy.py --dry-run   # print the plan, place nothing
    python3 ladder_redeploy.py             # place + update deploy files/state
"""
import json
import os
import sys
import time

import stash_carry as S

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "pair_watch_state.json")
TARGET_PER_LADDER = 200.0     # ~$400 total across two ladders (owner-confirmed)
CLIPS_PER_SIDE = 4
DEPLOY_FILES = {"Indiana Dec-2028": "indiana_dec28_hedge.json",
                "Fed 3.75% 2027": "fed_375_pair_deploy.json"}


def books_for(cid):
    """Live top-of-book per outcome + rewards min_size."""
    m = S.S.get(f"{S.GAMMA}/markets", params={"condition_ids": cid}, timeout=25).json()[0]
    outs = json.loads(m["outcomes"])
    toks = [str(t) for t in json.loads(m["clobTokenIds"])]
    minsz = int(m.get("rewardsMinSize") or 20)
    bk = {}
    for o, t in zip(outs, toks):
        b = S.S.get(f"{S.CLOB}/book", params={"token_id": t}, timeout=20).json()
        bb = max((float(x["price"]) for x in b.get("bids", [])), default=0.0)
        ba = min((float(x["price"]) for x in b.get("asks", [])), default=1.0)
        bk[o] = {"tok": t, "bb": bb, "ba": ba}
    return bk, minsz


def plan_for(label, cid):
    bk, minsz = books_for(cid)
    # maker price: best bid, but never within a tick of the ask (post-only safety)
    py = min(bk["Yes"]["bb"], bk["Yes"]["ba"] - 0.01)
    pn = min(bk["No"]["bb"], bk["No"]["ba"] - 0.01)
    pair = round(py + pn, 3)
    clip = max(minsz, int(TARGET_PER_LADDER / pair / CLIPS_PER_SIDE + 0.5))
    cost = round(clip * CLIPS_PER_SIDE * pair, 2)
    return {"label": label, "cid": cid, "py": py, "pn": pn, "pair": pair,
            "clip": clip, "n": CLIPS_PER_SIDE, "cost": cost, "minsz": minsz,
            "tok_yes": bk["Yes"]["tok"], "tok_no": bk["No"]["tok"],
            "sh_per_side": clip * CLIPS_PER_SIDE}


def place(c, p):
    """Post-only GTC maker bids for one ladder; returns list of order records."""
    from py_clob_client_v2.clob_types import (OrderArgsV2, OrderType,
                                              PartialCreateOrderOptions)
    from py_clob_client_v2.order_builder import BUY
    out = []
    for side, px, tok in (("Yes", p["py"], p["tok_yes"]), ("No", p["pn"], p["tok_no"])):
        for k in range(p["n"]):
            a = OrderArgsV2(token_id=tok, price=px, size=float(p["clip"]), side=BUY)
            try:
                try:
                    res = c.create_and_post_order(a, order_type=OrderType.GTC,
                                                  post_only=True)
                except Exception as e1:                      # POLY_1271 v3 fallback
                    if "1271" in str(e1) or "signature" in str(e1).lower():
                        res = c.create_and_post_order(
                            a, PartialCreateOrderOptions(version=3),
                            order_type=OrderType.GTC, post_only=True)
                    else:
                        raise
                oid = res.get("orderID") or res.get("orderId")
                ok = res.get("status") in ("live", "delayed", "matched") \
                    and not res.get("errorMsg")
                out.append({"side": side, "sh": p["clip"], "px": px, "id": oid,
                            "status": res.get("status"),
                            "err": res.get("errorMsg", "")})
                print(f"  {p['label']} {side} clip{k+1}: {res.get('status')} "
                      f"{p['clip']}sh @ {px} err={res.get('errorMsg','')!r}")
            except Exception as e:                            # noqa: BLE001
                out.append({"side": side, "clip": k + 1, "err": str(e)[:140]})
                print(f"  {p['label']} {side} clip{k+1}: FAILED {str(e)[:90]}")
            time.sleep(2)
    return out


def reset_block(b, placed, now_iso):
    """Fresh counters for a redeployed ladder (removed clips never filled)."""
    b["orders"] = placed
    b["posted"] = now_iso
    for k in ("completed_pairs", "mtm", "last_Yes", "last_No",
              "inv_Yes", "inv_No", "cost_Yes", "cost_No"):
        b[k] = 0
    for k in ("killed", "kill_notified", "imb_alarmed"):
        b.pop(k, None)
    b["killed"] = False
    b["redeployed"] = now_iso


def update_deploy(label, placed, p, now_iso):
    fname = DEPLOY_FILES[label]
    path = os.path.join(HERE, fname)
    d = json.load(open(path))
    d["orders"] = placed
    d["clip_sh"] = p["clip"]
    d["pinned_usd"] = p["cost"]
    d["posted"] = now_iso
    d["failed"] = []
    if "n_clips" in d:
        d["n_clips"] = p["n"]
    if "pair_cost" in d:
        d["pair_cost"] = p["pair"]
    d.pop("topup", None)                       # stale one-shot marker from fed_topup
    d["redeployed"] = now_iso
    tmp = path + ".tmp"
    json.dump(d, open(tmp, "w"), indent=1)
    os.replace(tmp, path)


def main():
    dry = "--dry-run" in sys.argv
    st = json.load(open(STATE))
    now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    plans, blocked = [], []
    for b in st["blocks"]:
        label = b.get("label")
        if not b.get("enabled") or b.get("killed"):
            print(f"skip {label} (not active)")
            continue
        p = plan_for(label, b["cid"])
        ok = p["pair"] < 1.0
        print(f"{label}: YES {p['py']} / NO {p['pn']}  pair {p['pair']} "
              f"{'OK<1' if ok else 'BROKEN>=1'}  |  {p['n']}x{p['clip']}sh per side "
              f"= {p['sh_per_side']}sh/side, ${p['cost']}")
        (plans if ok else blocked).append((b, p))
    if blocked:
        print(f"ABORT: {len(blocked)} ladder(s) have pair >= $1.00 (no locked edge) "
              f"— nothing placed")
        return
    total = round(sum(p["cost"] for _, p in plans), 2)
    print(f"TOTAL planned: ${total} across {len(plans)} ladders")
    if dry:
        print("DRY RUN — nothing placed")
        return

    c, funder, cash = S.client()
    print(f"placing from cash ${cash:,.2f} …")
    for b, p in plans:
        placed = place(c, p)
        ok = [o for o in placed if o.get("id")]
        bad = [o for o in placed if not o.get("id")]
        print(f"  {p['label']}: {len(ok)} placed, {len(bad)} failed")
        reset_block(b, ok, now_iso)
        update_deploy(p["label"], ok, p, now_iso)

    tmp = STATE + ".tmp"
    json.dump(st, open(tmp, "w"), indent=1)
    os.replace(tmp, STATE)
    print(f"state + deploy files updated; {sum(1 for _, p in plans for _ in [0])} ladders live")


if __name__ == "__main__":
    main()
