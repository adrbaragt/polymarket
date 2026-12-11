#!/usr/bin/env python3
"""One-shot expiry for the 17:35-plan leg: cancel btc_dip40_leg.json order if still
resting unfilled after ~2h ("let it go — no crossing, no chasing"). Idempotent."""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, "/home/hermes/.local/lib/python3.12/site-packages")
from py_clob_client_v2.client import ClobClient  # noqa: E402


def env(key):
    for line in open(os.path.join(HERE, ".env")):
        s = line.strip()
        if s.startswith(key + "="):
            return s.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def main():
    st = json.load(open(os.path.join(HERE, "btc_dip40_leg.json")))
    c = ClobClient("https://clob.polymarket.com", chain_id=137, key=env("POLY_PK"),
                   signature_type=3, funder=env("POLY_FUNDER"))
    c.set_api_creds(c.create_or_derive_api_key())
    oo = {o["id"] for o in c.get_open_orders()}
    if st["order_id"] in oo:
        print("UNFILLED AFTER 2H — let go:", c.cancel_orders([st["order_id"]]))
    else:
        print("order left the book (filled or self-cancelled) — nothing to do")


if __name__ == "__main__":
    main()
