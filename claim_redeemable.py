#!/usr/bin/env python3
"""Claim (redeem) all resolved Polymarket positions — gasless via Polymarket
relayer-v2 PROXY flow (OZ-defender style relay for the Poly proxy wallet).

Reads redeemable positions from the data API, builds CTF.redeemPositions(0x0,
conditionId, [1,2]) calls batched ONE condition per relay tx, signs the
"rlx:"-prefixed struct hash with the EOA key and submits to the relayer.
No order placement anywhere: this only redeems already-resolved collateral.

    python3 claim_redeemable.py            # claim everything redeemable
    python3 claim_redeemable.py --dry-run  # build+verify payloads, submit nothing

Safe to re-run: already-claimed conditions stop appearing as redeemable.
"""
import argparse
import json
import os
import time
import urllib.parse
import urllib.request

from eth_abi import encode as abi_encode
from eth_account import Account
from eth_account.messages import SignableMessage, encode_defunct
from eth_hash.auto import keccak

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = "https://data-api.polymarket.com"
RELAYER = "https://relayer-v2.polymarket.com"
CTF = "0x4D97DCd97eC945f40cF65F87097ACe5EA0476045"          # ConditionalTokens (Polygon)
USDC_E = "0x2791Bca1f2de4661ED88A30C99A7a9449Aa84174"        # collateral
PROXY_FACTORY = "0xaB45c5A4B0c941a2F231C04C3f49182e1A254052"  # Poly proxy factory
RELAY_HUB = "0xD216153c06E857cD7f72665E0aF1d7D82172F494"      # relay hub
GAS_LIMIT = 1_000_000


def env(path, key):
    for line in open(path):
        s = line.strip()
        if s.startswith(key + "=") and not s.startswith("#"):
            return s.split("=", 1)[1].strip().strip('"').strip("'")
    raise KeyError(key)


def sel(sig):
    return keccak(sig.encode())[:4]


def u256(x):
    return int(x).to_bytes(32, "big")


def addr_bytes(a):
    return bytes.fromhex(a[2:].lower())


UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) polymarket-tooling"}


def get(url, params=None):
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers=UA)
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
        return e.code, json.loads(e.read().decode() or "{}")


def redeem_calldata(condition_id):
    """CTF.redeemPositions(IERC20 collateral, bytes32 parent, bytes32 conditionId,
    uint256[] indexSets). indexSets [1,2] redeems YES and NO legs at once."""
    data = sel("redeemPositions(address,bytes32,bytes32,uint256[])") + abi_encode(
        ["address", "bytes32", "bytes32", "uint256[]"],
        [USDC_E, b"\x00" * 32, bytes.fromhex(condition_id[2:]), [1, 2]])
    return "0x" + data.hex()


def factory_calldata(inner_calls):
    """ProxyFactory.proxy((uint8 typeCode, address to, uint256 value, bytes data)[])
    NOTE: ABI component order is (typeCode, to, value, data); typeCode 1 = call."""
    rows = [(1, c["to"], 0, bytes.fromhex(c["data"][2:])) for c in inner_calls]
    data = sel("proxy((uint8,address,uint256,bytes)[])") + abi_encode(
        ["((uint8,address,uint256,bytes)[])"], [(rows,)])
    return "0x" + data.hex()


def struct_hash(frm, to, data_hex, gas_limit, nonce, relay):
    return keccak(b"rlx:" + addr_bytes(frm) + addr_bytes(to)
                  + bytes.fromhex(data_hex[2:])
                  + u256(0) + u256(0) + u256(gas_limit) + u256(nonce)
                  + addr_bytes(RELAY_HUB) + addr_bytes(relay))


def sign_hash(pk, h):
    sm = SignableMessage(
        version=b"E", header=b"\x19Ethereum Signed Message:\n32", body=h)
    return "0x" + Account.sign_message(sm, pk).signature.hex()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    pk = env(os.path.join(HERE, ".env"), "POLY_PK")
    funder = env(os.path.join(HERE, ".env"), "POLY_FUNDER")
    acct = Account.from_key(pk)
    # /submit auth: relayer API key (polymarket.com -> sign in -> create relayer
    # API key for this address). Falls back to unauthenticated attempt.
    auth = {}
    try:
        auth = {"RELAYER_API_KEY": env(os.path.join(HERE, ".env"), "RELAYER_API_KEY"),
                "RELAYER_API_KEY_ADDRESS": env(os.path.join(HERE, ".env"),
                                               "RELAYER_API_KEY_ADDRESS")}
    except KeyError:
        print("note: RELAYER_API_KEY not in .env — submit will 401 until created "
              "in the Polymarket web UI (Settings -> API / Relayer keys)")

    pos = [p for p in get(f"{DATA}/v2/positions", {"user": funder, "limit": 500})["data"]
           if p.get("redeemable") and float(p.get("current_size") or 0) > 0]
    conds = {}
    for p in pos:
        c = p["condition_id"]
        conds.setdefault(c, {"val": 0.0, "q": []})
        conds[c]["val"] += float(p.get("current_size") or 0) * 1.0  # $1/sh if wins
        conds[c]["q"].append((p.get("title") or "")[:44])
    total = sum(v["val"] for v in conds.values())
    print(f"redeemable: {len(pos)} positions / {len(conds)} conditions, ${total:,.2f}")
    if not conds:
        return

    for i, (cid, info) in enumerate(sorted(conds.items())):
        inner = redeem_calldata(cid)
        data = factory_calldata([{"to": CTF, "data": inner}])
        rp = get(f"{RELAYER}/relay-payload", {"address": acct.address, "type": "PROXY"})
        nonce, relay = str(rp["nonce"]), rp["address"]
        h = struct_hash(acct.address, PROXY_FACTORY, data, GAS_LIMIT, nonce, relay)
        signature = sign_hash(pk, h)
        payload = {
            "type": "PROXY", "from": acct.address, "to": PROXY_FACTORY,
            "proxyWallet": funder, "data": data, "nonce": nonce,
            "signature": signature,
            "signatureParams": {"gasPrice": "0", "gasLimit": str(GAS_LIMIT),
                                "relayerFee": "0", "relayHub": RELAY_HUB,
                                "relay": relay},
            "metadata": "claim resolved positions",
        }
        print(f"\n[{i+1}/{len(conds)}] {info['q'][0]} | ${info['val']:.2f} | {cid[:18]}…")
        if args.dry_run:
            print(f"   factory calldata {data[:34]}… len={len(data)//2-1} bytes, "
                  f"nonce={nonce}, relay={relay} (dry)")
            continue
        st, resp = post(f"{RELAYER}/submit", payload, auth)
        print(f"   submit -> {st} {json.dumps(resp)[:160]}")
        txid = resp.get("transactionID") or resp.get("id")
        if not txid:
            print("   no txid, skipping poll")
        else:
            for _ in range(30):
                time.sleep(4)
                txs = get(f"{RELAYER}/transaction", {"id": txid})
                state = (txs[0].get("state") if txs else "?")
                if state in ("STATE_MINED", "STATE_CONFIRMED", "STATE_FAILED",
                             "STATE_INVALID"):
                    txh = txs[0].get("transactionHash")
                    print(f"   {state} tx={txh}")
                    break
        time.sleep(2)   # be polite: avoid 429 on rapid submits

    if not args.dry_run:
        time.sleep(8)
        left = [p for p in get(f"{DATA}/v2/positions", {"user": funder, "limit": 500})["data"]
                if p.get("redeemable")]
        print(f"\nredeemable left: {len(left)}")


if __name__ == "__main__":
    main()
