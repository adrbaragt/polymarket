#!/usr/bin/env python3
"""Claim (redeem) resolved Polymarket positions — gasless via relayer-v2.

Wallet type: DEPOSIT WALLET (CLOB signature_type=3). Flow per docs.polymarket.com
(/trading/wallets-auth + /trading/positions/manage, probed 2026-12-13):
  1. GET /nonce?address=<signer>&type=WALLET
  2. Build EIP-712 Batch typed-data (domain DepositWallet v1 chainId 137
     verifyingContract=<wallet>), sign with the EOA key.
  3. POST /submit {type: WALLET, to: <factory>, depositWalletParams:{depositWallet,
     deadline, calls[]}} with RELAYER_API_KEY(+_ADDRESS) headers.
  4. Poll GET /transaction?id=... until STATE_CONFIRMED/FAILED.

Redemption routing (per market's position system):
  * CTF standard      -> CtfCollateralAdapter.redeemPositions(pUSD, 0x0, cid, [1,2])
  * CTF negative-risk -> NegRiskCtfCollateralAdapter (same signature)
  * Polymarket V2     -> Router.redeem(bytes31 cid, outcomeIndex, amount) per outcome
Approval preflight (CTF.setApprovalForAll(adapter,true)) can be prepended if a
bare redeem reverts on allowance (--with-approval).

    python3 claim_redeemable.py                 # claim everything redeemable
    python3 claim_redeemable.py --only <substr> # restrict to titles containing substr
    python3 claim_redeemable.py --dry-run       # build+print payloads, submit nothing

No order placement anywhere: redeems already-resolved collateral only.
Re-runnable: claimed conditions stop appearing as redeemable.
"""
import argparse
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

from eth_abi import encode as abi_encode
from eth_account import Account
from eth_account.messages import encode_typed_data
from eth_hash.auto import keccak

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = "https://data-api.polymarket.com"
GAMMA = "https://gamma-api.polymarket.com"
RELAYER = "https://relayer-v2.polymarket.com"
CTF = "0x4D97DCd97eC945f40cF65F87097ACe5EA0476045"
PUSD = "0xC011a7E12a19f7B1f670d46F03B03f3342E82DFB"
FACTORY_TO = "0x00000000000Fb5C9ADea0298D729A0CB3823Cc07"
ADAPTER_CTF = "0xAdA100Db00Ca00073811820692005400218FcE1f"
ADAPTER_NEG_RISK = "0xadA2005600Dec949baf300f4C6120000bDB6eAab"
ROUTER_V2 = "0x12121212006e4CD160D18e3f00711DA5c3372600"
DEADLINE_S = 3600
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) polymarket-tooling"}


def env(path, key):
    for line in open(path):
        s = line.strip()
        if s.startswith(key + "=") and not s.startswith("#"):
            return s.split("=", 1)[1].strip().strip('"').strip("'")
    raise KeyError(key)


def sel(sig):
    return keccak(sig.encode())[:4]


def get(url, params=None, hdrs=None):
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={**UA, **(hdrs or {})})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def post(url, payload, hdrs=None):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json", **UA,
                                          **(hdrs or {})})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode() or "{}")
        except Exception:  # noqa: BLE001
            return e.code, {"error": "unparseable"}


# ------------------------------------------------------------------- calldata ---
def redeem_ctf_calldata(condition_id):
    """CTF.redeemPositions(pUSD collateral, parent=0, conditionId, indexSets=[1,2])."""
    return "0x" + (sel("redeemPositions(address,bytes32,bytes32,uint256[])")
                   + abi_encode(["address", "bytes32", "bytes32", "uint256[]"],
                                [PUSD, b"\x00" * 32, bytes.fromhex(condition_id[2:]),
                                 [1, 2]])).hex()


def approval_calldata(operator):
    """CTF.setApprovalForAll(operator, true) — preflight for adapters."""
    return "0x" + (sel("setApprovalForAll(address,bool)")
                   + abi_encode(["address", "bool"], [operator, True])).hex()


# -------------------------------------------------------------------- signing ---
def wallet_batch_signature(pk, wallet, nonce, deadline, calls):
    types = {
        "Call": [{"name": "target", "type": "address"},
                 {"name": "value", "type": "uint256"},
                 {"name": "data", "type": "bytes"}],
        "Batch": [{"name": "wallet", "type": "address"},
                  {"name": "nonce", "type": "uint256"},
                  {"name": "deadline", "type": "uint256"},
                  {"name": "calls", "type": "Call[]"}],
    }
    msg = {"wallet": wallet, "nonce": int(nonce), "deadline": int(deadline),
           "calls": [{"target": c["target"], "value": 0, "data": c["data"]}
                     for c in calls]}
    signable = encode_typed_data(full_message={
        "types": types, "primaryType": "Batch",
        "domain": {"name": "DepositWallet", "version": "1", "chainId": 137,
                   "verifyingContract": wallet},
        "message": msg})
    return "0x" + Account.sign_message(signable, pk).signature.hex()


def market_for_condition(slug, cid):
    """Reliable lookup: /events?slug= (condition_ids param is unreliable on closed
    markets). Returns the market dict matching cid, else None."""
    evs = get(f"{GAMMA}/events", params={"slug": slug}, timeout=30)
    for e in (evs if isinstance(evs, list) else []):
        for m in (e.get("markets") or []):
            if (m.get("conditionId") or m.get("condition_id")) == cid:
                return m
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--only", default=None, help="title substring filter")
    ap.add_argument("--with-approval", action="store_true",
                    help="prepend setApprovalForAll(adapter,true) to each batch")
    args = ap.parse_args()

    pk = env(os.path.join(HERE, ".env"), "POLY_PK")
    funder = env(os.path.join(HERE, ".env"), "POLY_FUNDER")
    auth = {"RELAYER_API_KEY": env(os.path.join(HERE, ".env"), "RELAYER_API_KEY"),
            "RELAYER_API_KEY_ADDRESS": env(os.path.join(HERE, ".env"),
                                           "RELAYER_API_KEY_ADDRESS")}
    acct = Account.from_key(pk)

    pos = [p for p in get(f"{DATA}/v2/positions", {"user": funder, "limit": 500})["data"]
           if p.get("redeemable") and float(p.get("current_size") or 0) > 0]
    conds = {}
    for p in pos:
        if args.only and args.only.lower() not in (p.get("title") or "").lower():
            continue
        c = p["condition_id"]
        conds.setdefault(c, {"val": 0.0, "q": [], "slug": p.get("event_slug"),
                             "neg": False})
        conds[c]["val"] += float(p.get("current_size") or 0)
        # WIN-STATE AWARENESS (landed 2026-12-29 per owner ruling "Land both"): share-count × $1
        # face-value labels were misread as payment-proof while the venue marked the inventory
        # worthless — losers show redeemable=True paying exactly $0 (Dec-13 precedent ×11 AND the
        # Cuba-strike incident of Dec-28/29, doctrine §10 restoration entry on record).
        # current_value carries the venue's own mark; surface it beside every dollar label.
        conds[c]["usd"] += float(p.get("current_value") or 0)
        conds[c]["q"].append((p.get("title") or "")[:44])
        conds[c]["neg"] = conds[c]["neg"] or bool(p.get("negative_risk"))
    total = sum(v["val"] for v in conds.values())
    total_usd = sum(v.get("usd", 0.0) for v in conds.values())
    print(f"redeemable: {len(conds)} conditions, {total:,.0f} sh "
          f"(nominal ${total:,.2f} @ $1/sh · venue-marked ${total_usd:,.2f})")
    if not conds:
        return
    # winners carry current_value > 0; resolved LOSERS also show redeemable=True but
    # value $0 (learned 2026-12-13: all 11 claims paid exactly $0 — see skill file).
    value_total = sum(float(p.get("current_value") or 0) for p in pos
                      if p["condition_id"] in conds)

    done = fail = 0
    for i, (cid, info) in enumerate(sorted(conds.items())):
        adapter = ADAPTER_NEG_RISK if info["neg"] else ADAPTER_CTF
        calls = []
        if args.with_approval:
            calls.append({"target": CTF, "data": approval_calldata(adapter)})
        calls.append({"target": adapter, "data": redeem_ctf_calldata(cid)})
        _mark = info.get("usd", 0.0)
        _warn = ("  ⚠ venue marks this set $0 — loser inventory pays NOTHING"
                 if abs(_mark) < 0.005 else "")
        print(f"\n[{i+1}/{len(conds)}] {info['q'][0]} | {info['val']:.0f} sh nominal "
              f"${info['val']:.2f} · marked ${_mark:.2f}{_warn} | "
              f"adapter={'NEG-RISK' if info['neg'] else 'CTF'}")
        if args.dry_run:
            print(f"   built {len(calls)} call(s), calldata lens "
                  f"{[len(x['data'])//2-1 for x in calls]} (dry)")
            continue
        rp = get(f"{RELAYER}/nonce", {"address": acct.address, "type": "WALLET"}, auth)
        nonce = str(rp["nonce"])
        deadline = int(time.time()) + DEADLINE_S
        sig = wallet_batch_signature(pk, funder, nonce, deadline, calls)
        payload = {"type": "WALLET", "from": acct.address, "to": FACTORY_TO,
                   "nonce": nonce, "signature": sig,
                   "metadata": "claim resolved positions",
                   "depositWalletParams": {"depositWallet": funder,
                                           "deadline": str(deadline),
                                           "calls": [{"target": x["target"],
                                                      "value": "0", "data": x["data"]}
                                                     for x in calls]}}
        st_, resp = post(f"{RELAYER}/submit", payload, auth)
        print(f"   submit -> {st_} {json.dumps(resp)[:160]}")
        txid = resp.get("transactionID")
        if st_ != 200 or not txid:
            fail += 1
            time.sleep(2)
            continue
        ok = False
        for _ in range(40):
            time.sleep(4)
            try:
                txs = get(f"{RELAYER}/transaction", {"id": txid}, auth)
            except Exception:  # noqa: BLE001
                continue
            s = txs[0].get("state") if txs else "?"
            if s in ("STATE_MINED", "STATE_CONFIRMED"):
                print(f"   {s} tx={txs[0].get('transactionHash')}")
                ok = True
                break
            if s in ("STATE_FAILED", "STATE_INVALID"):
                print(f"   {s} tx={txs[0].get('transactionHash')}")
                break
        done += ok
        fail += (not ok)
        time.sleep(2)   # politeness / rate-limit headroom

    print(f"\nclaimed OK: {done} | failed: {fail}")
    if not args.dry_run and done and value_total >= 1.0:
        try:
            import stash_carry
            stash_carry.telegram(f"💰 Claimed {done} resolved position(s), "
                                 f"${value_total:,.2f} value redeemed to cash")
        except Exception:  # noqa: BLE001
            pass
    if not args.dry_run and (done or fail):
        time.sleep(8)
        left = [p for p in get(f"{DATA}/v2/positions", {"user": funder, "limit": 500})["data"]
                if p.get("redeemable")]
        print(f"redeemable left: {len(left)}")


if __name__ == "__main__":
    main()
