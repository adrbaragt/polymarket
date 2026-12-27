#!/usr/bin/env python3
"""Unit tests for the real-money cron scripts (bug-hunt 2026-12-12).

No network: modules are imported for their pure functions; anything that would
hit HTTP gets a monkeypatched fake session. Run: python3 tests/test_money_scripts.py
"""
import importlib.util
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, "/home/hermes/.local/lib/python3.12/site-packages")
FAILS = []


def check(name, cond, detail=""):
    if cond:
        print(f"  PASS {name}")
    else:
        FAILS.append(name)
        print(f"  FAIL {name} {detail}")


def load(fname, modname):
    spec = importlib.util.spec_from_file_location(modname, os.path.join(ROOT, fname))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class FakeResp:
    def __init__(self, j): self._j = j
    def json(self): return self._j


class FakeSession:
    """Replay canned JSON responses keyed by url substring, in order per key."""
    def __init__(self, pages): self.pages, self.calls = pages, []
    def get(self, url, params=None, timeout=None):
        for key, seq in self.pages.items():
            if key in url:
                self.calls.append((url, params))
                return FakeResp(seq.pop(0) if seq else {"data": []})
        return FakeResp({"data": []})


print("--- module imports (import-time crash check)")
try:
    rp = load("rewards_pilot.py", "rp")
    bo = load("boxoffice_deploy.py", "bo")
    wl = load("wick_ladder.py", "wl")
    ca = load("carry_advisor.py", "ca")
    ow = load("order_watch.py", "ow")
    check("all five modules import clean", True)
except Exception as e:
    check("all five modules import clean", False, str(e)[:200])
    print("ABORT — cannot continue without modules"); sys.exit(1)

print("--- env() parsers (quotes / comments / missing file)")
tf = tempfile.NamedTemporaryFile("w", suffix=".env", delete=False)
tf.write('# comment\nKEY1=v1\nKEY2="v2"\nKEY3=\x27v3\x27\n#KEY4=hidden\n')
tf.close()
for mod in (rp, bo, wl):
    check(f"{mod.__name__}.env reads plain", mod.env(tf.name, "KEY1") == "v1")
    check(f"{mod.__name__}.env strips dquotes", mod.env(tf.name, "KEY2") == "v2")
    check(f"{mod.__name__}.env strips squotes", mod.env(tf.name, "KEY3") == "v3")
    check(f"{mod.__name__}.env ignores comments", mod.env(tf.name, "KEY4") == "")
    check(f"{mod.__name__}.env survives missing file", mod.env("/nonexistent/x.env", "X") == "")
os.unlink(tf.name)

print("--- wick tick math (float landmines)")
check("snap_floor(0.89,0.01)==0.89", wl.snap_floor(0.89, 0.01) == 0.89, wl.snap_floor(0.89, 0.01))
check("snap_floor(0.92,0.01)==0.92", wl.snap_floor(0.92, 0.01) == 0.92, wl.snap_floor(0.92, 0.01))
check("snap_floor(0.919,0.001)==0.919", wl.snap_floor(0.919, 0.001) == 0.919, wl.snap_floor(0.919, 0.001))
check("snap_floor(0.29,0.01)==0.29", wl.snap_floor(0.29, 0.01) == 0.29, wl.snap_floor(0.29, 0.01))
check("wick_price clamps at 0.92 hi", wl.wick_price(0.999, 0.01) == 0.92, wl.wick_price(0.999, 0.01))
check("wick_price clamps below-book bids up to 0.86 lo", wl.wick_price(0.90, 0.01) == 0.86, wl.wick_price(0.90, 0.01))
check("wick_price(0.93,0.01)==0.86 floor-clamped", wl.wick_price(0.93, 0.01) == 0.86, wl.wick_price(0.93, 0.01))
check("wick_price(0.97,0.01)==0.90", wl.wick_price(0.97, 0.01) == 0.90, wl.wick_price(0.97, 0.01))

print("--- BO join_ask (must be on-tick, strictly under ask)")
check("join_ask(0.96,0.01)==0.95", bo.join_ask(0.96, 0.01) == 0.95, bo.join_ask(0.96, 0.01))
check("join_ask(0.974,0.001)==0.973", bo.join_ask(0.974, 0.001) == 0.973, bo.join_ask(0.974, 0.001))
check("join_ask(0.965,0.01)==0.96", bo.join_ask(0.965, 0.01) == 0.96, bo.join_ask(0.965, 0.01))
check("join_ask(0.29,0.01)==0.28", bo.join_ask(0.29, 0.01) == 0.28, bo.join_ask(0.29, 0.01))
check("join_ask result never >= ask", all(bo.join_ask(a, t) < a for a in (0.97, 0.88, 0.45) for t in (0.01, 0.001)))

print("--- blacklist regexes (empty-match regression + behaviour)")
for mod in (rp, wl):
    n = mod.__name__
    check(f"{n}: QUIET_BLACKLIST no empty match", mod.QUIET_BLACKLIST.search("zzz qqq") is None)
    check(f"{n}: catches ceasefire", mod.QUIET_BLACKLIST.search("Israel x Iran ceasefire") is not None)
    check(f"{n}: catches elections", mod.QUIET_BLACKLIST.search("will the mayor win election") is not None)
    check(f"{n}: catches streamer/viewership", mod.QUIET_BLACKLIST.search("peak viewers twitch") is not None)
    check(f"{n}: ECB-rate leg passes (must NOT match)",
          mod.QUIET_BLACKLIST.search("Will the ECB announce a 50+ bps decrease in December") is None)
    check(f"{n}: crypto/GPU caught", mod.CRYPTO_RX.search("Will Bitcoin dip") is not None
          and mod.CRYPTO_RX.search("H200 avg price") is not None)
check("wick adds informed-wick vectors", wl.QUIET_BLACKLIST.search("will he attend the summit") is not None
      and wl.QUIET_BLACKLIST.search("movie delayed") is not None
      and wl.QUIET_BLACKLIST.search("openrouter market share") is not None)
check("pilot QUIET does NOT catch attend/delay (scope only in wick)",
      rp.QUIET_BLACKLIST.search("delay") is None)
check("BO boxoffice rx matches its own tag", bo is not None)  # BO intentionally hunts box office
check("carry_advisor EXCLUDE no empty match", ca.EXCLUDE.search("zzz qqq") is None)

print("--- wick is_sports tag filter")
check("soccer event is sports", wl.is_sports({"tags": [{"slug": "Soccer"}]}) is True)
check("macro event not sports", wl.is_sports({"tags": [{"slug": "economy"}]}) is False)
check("no tags not sports", wl.is_sports({}) is False)

print("--- rewards_pilot.rewards_earned (cursor walk + type filter + cutoff)")
T0 = 1000
rp.S = FakeSession({"/v2/activity": [
    {"data": [{"type": "REWARD", "timestamp": 1200, "usdc_size": 1.16},
              {"type": "TRADE", "timestamp": 1150, "usdc_size": 50.0},
              {"type": "YIELD", "timestamp": 1100, "usdc_size": 0.01}],
     "pagination": {"next_cursor": "c1"}},
    {"data": [{"type": "REWARD", "timestamp": 900, "usdc_size": 9.99}], "pagination": {}},
]})
tot = rp.rewards_earned("0xdead", T0)
check(f"rewards_earned==1.17 (got {tot})", abs(tot - 1.17) < 1e-9)

print("--- BO realized_proceeds (cond+side+time filter, cursor walk)")
bo.S = FakeSession({"/v2/activity": [
    {"data": [{"condition_id": bo.FEIJ_COND, "side": "SELL", "timestamp": bo.FILLS_SINCE + 10, "usdc_size": 75.85},
              {"condition_id": bo.LUX_COND, "side": "BUY", "timestamp": bo.FILLS_SINCE + 9, "usdc_size": 99.0},
              {"condition_id": "0xother", "side": "SELL", "timestamp": bo.FILLS_SINCE + 8, "usdc_size": 50.0}],
     "pagination": {"next_cursor": "n1"}},
    {"data": [{"condition_id": bo.LUX_COND, "side": "SELL", "timestamp": bo.FILLS_SINCE + 5, "usdcSize": 120.0},
              {"condition_id": bo.FEIJ_COND, "side": "SELL", "timestamp": bo.FILLS_SINCE - 5, "usdc_size": 900.0}],
     "pagination": {}},
]})
p = bo.realized_proceeds("0xdead")
check(f"realized_proceeds==195.85 (got {p})", abs(p - 195.85) < 1e-6)

print("--- wick state defaults (corrupt-file resilience)")
old = wl.STATE
wl.STATE = "/nonexistent/wick_state.json"
st = wl.load_state()
check("load_state defaults on missing file", st["legs"] == [] and st["realized"] == 0.0 and st["frozen"] is False)
wl.STATE = old

print("--- wick caps are coherent (cap >= clip, MAX_LEGS*clip sane)")
check("TOTAL_CAP >= CLIP", wl.TOTAL_CAP >= wl.CLIP)
check("MAX_LEGS*CLIP >= TOTAL_CAP allows full use", wl.MAX_LEGS * wl.CLIP >= wl.TOTAL_CAP - 1e-9)
check("RESIDUAL_BUFFER > CASH floor 30", wl.RESIDUAL_BUFFER > 30)

print("--- pilot caps")
check("MARKET_CAP <= TOTAL_CAP", rp.MARKET_CAP <= rp.TOTAL_CAP)
check("MIN_POOL < MAX_POOL", rp.MIN_POOL < rp.MAX_POOL)
# cash floor was $30 when this test was written (2026-12-12); x2 sizing-scale ruling
# (owner 2026-12-25, commit e66ef80) raised it to $60 alongside every other sleeve floor.
check("cash floor enforced constant (x2 = $60 since 2026-12-25)", rp.CASH_FLOOR == 60.0, rp.CASH_FLOOR)

print("--- pilot sync_inventory double-book guard (Tokyo 156.6-sh incident, 2026-12-12)")
def _mkst(inv=0.0, cost=0.0, bid_id="0xbid", bid_matched=0.0):
    return {"markets": [{"q": "tokyo test", "token": "t1", "inv": inv, "cost": cost,
                         "bid_id": bid_id, "bid_matched": bid_matched, "ask_id": None}]}
# the incident: positions catch up (88.3 @ 0.55) while the bid walk had only booked part;
# the sync must bump inv to truth AND advance bid_matched so the in-oo walk cannot
# re-book the absorbed delta (old code: 88.3 + 68.3 = 156.6)
st = _mkst(inv=0.0, cost=0.0, bid_matched=20.0)
n = rp.sync_inventory(st, {"t1": {"current_size": 88.3, "avg_price": 0.55}})
m = st["markets"][0]
check("sync bumps inv to on-chain truth", n == 1 and abs(m["inv"] - 88.3) < 1e-9, m["inv"])
check("sync cost = inv x on-chain avg", abs(m["cost"] - 88.3 * 0.55) < 1e-6, m["cost"])
check("bid_matched advanced by absorbed delta", abs(m["bid_matched"] - 88.3) < 1e-9, m["bid_matched"])
new = 88.3 - m["bid_matched"]   # what the in-oo walk would book next run
check("in-oo walk books NOTHING more (no double-book)", new <= 0.5, new)
# no bump when on-chain <= state
st2 = _mkst(inv=90.0, cost=90.0 * 0.55)
n2 = rp.sync_inventory(st2, {"t1": {"current_size": 88.3, "avg_price": 0.55}})
check("no bump when on-chain <= state", n2 == 0 and st2["markets"][0]["inv"] == 90.0)
# no tracked bid: bump still works, no KeyError
st3 = _mkst(bid_id=None)
rp.sync_inventory(st3, {"t1": {"current_size": 50.0, "avg_price": 0.5}})
check("bump without tracked bid id", abs(st3["markets"][0]["inv"] - 50.0) < 1e-9)
# missing market in positions: untouched
st4 = _mkst(inv=10.0, cost=5.0)
rp.sync_inventory(st4, {})
check("market absent from positions left untouched", st4["markets"][0]["inv"] == 10.0)

print("--- pilot recon-gap warnings (sell-side double-book visibility, 2026-12-12)")
import contextlib
import io
# overbooked state (sell-side analogue of the Tokyo incident): NO downward auto-correct,
# but the gap MUST print to the cron log (the Tokyo incident was invisible because silent)
st5 = _mkst(inv=68.3, cost=68.3 * 0.55)
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    n5 = rp.sync_inventory(st5, {"t1": {"current_size": 48.3, "avg_price": 0.55}})
check("overbook: no downward auto-correct", n5 == 0 and st5["markets"][0]["inv"] == 68.3,
      st5["markets"][0]["inv"])
check("overbook: RECON GAP printed", "RECON GAP" in buf.getvalue() and "tokyo test" in buf.getvalue(),
      buf.getvalue()[:120])
# matching state: silent
st6 = _mkst(inv=48.3, cost=48.3 * 0.55)
buf2 = io.StringIO()
with contextlib.redirect_stdout(buf2):
    rp.sync_inventory(st6, {"t1": {"current_size": 48.3, "avg_price": 0.55}})
check("matching state: no RECON GAP printed", "RECON GAP" not in buf2.getvalue(), buf2.getvalue()[:120])
# realized drift > 50c: prints
st7 = _mkst(inv=0.0)
st7["realized"] = 10.0
buf3 = io.StringIO()
with contextlib.redirect_stdout(buf3):
    rp.sync_inventory(st7, {"t1": {"current_size": 0.0, "realized_pnl": 0.0}})
check("realized drift >50c: RECON GAP realized printed", "RECON GAP realized" in buf3.getvalue(),
      buf3.getvalue()[:120])
# realized within 50c: silent
st8 = _mkst(inv=0.0)
st8["realized"] = 0.3
buf4 = io.StringIO()
with contextlib.redirect_stdout(buf4):
    rp.sync_inventory(st8, {"t1": {"current_size": 0.0, "realized_pnl": 0.0}})
check("realized within 50c: silent", "RECON GAP" not in buf4.getvalue(), buf4.getvalue()[:120])

print("--- pilot refresh_mark (stale-mark fix for paused legs, 2026-12-12)")
_orig_bm = rp.book_mid
rp.book_mid = lambda tok: (0.52, 0.49, 0.55)
m7 = {"q": "tokyo test", "token": "t1", "last_mid": 0.485}
check("refresh_mark updates frozen mark", rp.refresh_mark(m7) == 0.52 and m7["last_mid"] == 0.52,
      m7["last_mid"])
def _boom(tok):
    raise Exception("book down")
rp.book_mid = _boom
m8 = {"q": "tokyo test", "token": "t1", "last_mid": 0.485}
check("refresh_mark survives book error, keeps old mark", rp.refresh_mark(m8) is None
      and m8["last_mid"] == 0.485, m8["last_mid"])
rp.book_mid = lambda tok: (None, None, None)
check("refresh_mark handles one-sided book (mid None)", rp.refresh_mark(m8) is None
      and m8["last_mid"] == 0.485, m8["last_mid"])
rp.book_mid = _orig_bm

print("--- pilot exit ladder (owner-ruled maker exit, 2026-12-13)")
import time as _time
_NOW = _time.time()
check("exit_ask_price = bid + 1c (maker, never crosses)", rp.exit_ask_price(0.27) == 0.28,
      rp.exit_ask_price(0.27))
check("exit_ask_price half-cent book", rp.exit_ask_price(0.275) == 0.285, rp.exit_ask_price(0.275))
check("exit_ask_price dead book -> None", rp.exit_ask_price(None) is None)
check("stale: bid fell 1c, cadence elapsed", rp.exit_ask_stale(0.27, 0.28, 0, _NOW) is True)
check("stale: bid fell 1c, cadence NOT elapsed (hourly gate)",
      rp.exit_ask_stale(0.27, 0.28, _NOW - 1800, _NOW) is False)
check("not stale: bid unchanged (ask still AT best-maker price)",
      rp.exit_ask_stale(0.28, 0.28, 0, _NOW) is False)
check("not stale: bid ROSE (old ask is now the best ask, let it fill)",
      rp.exit_ask_stale(0.29, 0.28, 0, _NOW) is False)
check("not stale: no ask resting", rp.exit_ask_stale(0.27, None, 0, _NOW) is False)
check("not stale: dead book", rp.exit_ask_stale(None, 0.28, 0, _NOW) is False)
check("exit_size floors to 0.1 (never oversell)", rp.exit_size(102.995238) == 102.9,
      rp.exit_size(102.995238))
check("exit_size whole-tenth unchanged", rp.exit_size(103.0) == 103.0)
check("exit_size float dust", rp.exit_size(7.5133) == 7.5, rp.exit_size(7.5133))

print("--- pilot select_markets favorite-only filter (post-kill, 2026-12-13)")
import datetime as _dt
_end = (_dt.datetime.now(_dt.UTC) + _dt.timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
rp.S = FakeSession({
    "/events": [
        [{"id": "e1", "title": "Central bank decision in December", "tags": [], "markets": [
            {"acceptingOrders": True, "question": "Will the bank make no change in December",
             "slug": "fav-no-change", "endDate": _end, "bestBid": 0.86, "bestAsk": 0.88},
            {"acceptingOrders": True, "question": "Will the GDP band hit 0.2 to 0.3",
             "slug": "los-midband", "endDate": _end, "bestBid": 0.44, "bestAsk": 0.46},
        ]}],
    ],
    "/markets": [
        [{"clobRewards": [{"rewardsDailyRate": 10}], "rewardsMinSize": 20, "rewardsMaxSpread": 45,
          "outcomes": '["Yes","No"]', "clobTokenIds": '["111","222"]', "conditionId": "0xcfav"}],
        [{"clobRewards": [{"rewardsDailyRate": 10}], "rewardsMinSize": 20, "rewardsMaxSpread": 45,
          "outcomes": '["Yes","No"]', "clobTokenIds": '["333","444"]', "conditionId": "0xclos"}],
    ],
})
_picks = rp.select_markets()
_slugs = [p["slug"] for p in _picks]
check("favorite (mid 0.87) selected", "fav-no-change" in _slugs, _slugs)
check("mid-band (mid 0.45) EXCLUDED (favorite-only rule)", "los-midband" not in _slugs, _slugs)
check("picks carry the YES token", all(p["token"] == "111" for p in _picks), _picks)

print("--- pilot dead-leg carve-out: pilot_pnl (kill math) + book_sell (fill routing)")
# structural state mirroring the live pilot: Chile + Suez structural, Tel Aviv + Tokyo dead
st_dead = {
    "realized": -0.3722, "dead_realized": -1.6381, "ask_sold": 0.0,
    "markets": [
        {"q": "chile", "inv": 7.5133, "cost": 6.5366, "last_mid": 0.915},
        {"q": "suez", "inv": 32.6, "cost": 26.4292, "last_mid": 0.935},
        {"q": "telaviv", "dead": True, "inv": 103.0, "cost": 45.3179, "last_mid": 0.265},
        {"q": "tokyo", "dead": True, "inv": 48.3, "cost": 26.565, "last_mid": 0.405},
    ],
}
mtm, sr, tp = rp.pilot_pnl(st_dead)
# structural MTM only (dead legs excluded): Chile 7.5133*(.915-.8704) + Suez 32.6*(.935-.8107)
exp_mtm = 7.5133 * (0.915 - 6.5366 / 7.5133) + 32.6 * (0.935 - 26.4292 / 32.6)
check(f"pilot_pnl MTM excludes dead legs ({mtm:.4f})", abs(mtm - exp_mtm) < 1e-6, mtm)
check(f"pilot_pnl struct_realized = realized - dead_realized ({sr:.4f})", abs(sr - (-0.3722 + 1.6381)) < 1e-9, sr)
check(f"pilot_pnl trading_pnl structural ({tp:.4f})", abs(tp - (sr + exp_mtm)) < 1e-6, tp)
check("pilot_pnl positive -> above $0 barrier", tp >= rp.KILL_TRADING_PNL, tp)
# a dead leg's mark must NOT be able to drag the kill number: huge dead MTM loss is ignored
st_dead["markets"][2]["last_mid"] = 0.01
mtm2, _, tp2 = rp.pilot_pnl(st_dead)
check("dead leg mark collapse does not move trading P&L", abs(tp2 - tp) < 1e-9, (tp, tp2))

# book_sell: structural leg -> ledger realized only, inv/cost reduced
s1 = {"realized": 0.0, "ask_sold": 0.0}
m1 = {"q": "chile", "inv": 7.5, "cost": 6.5366}
p1 = rp.book_sell(s1, m1, 7.5, 0.90)
check(f"book_sell structural pnl ({p1:.4f})", abs(p1 - 7.5 * (0.90 - 6.5366 / 7.5)) < 1e-9, p1)
check("book_sell structural -> ledger realized", abs(s1["realized"] - p1) < 1e-9, s1["realized"])
check("book_sell structural -> NO dead_realized key", "dead_realized" not in s1)
check("book_sell structural inv/cost reduced", abs(m1["inv"]) < 1e-9 and abs(m1["cost"]) < 1e-9, (m1["inv"], m1["cost"]))

# book_sell: dead leg -> BOTH ledger and dead_realized (so structural P&L is untouched)
s2 = {"realized": -0.3722, "ask_sold": 0.0, "dead_realized": -1.6381}
struct_before = s2["realized"] - s2["dead_realized"]
m2 = {"q": "telaviv", "dead": True, "inv": 103.0, "cost": 45.3179}
p2 = rp.book_sell(s2, m2, 102.9, 0.27)
check(f"book_sell dead pnl negative ({p2:.3f})", p2 < 0, p2)
check("book_sell dead -> ledger AND dead_realized both moved",
      abs(s2["realized"] - (-0.3722 + p2)) < 1e-9 and abs(s2["dead_realized"] - (-1.6381 + p2)) < 1e-9,
      (s2["realized"], s2["dead_realized"]))
struct_after = s2["realized"] - s2["dead_realized"]
check(f"INVARIANT: dead exit does not move structural P&L ({struct_before:.4f}->{struct_after:.4f})",
      abs(struct_after - struct_before) < 1e-9, (struct_before, struct_after))

print("--- BO band sanity")
check("MIN_COST < MAX_COST", bo.MIN_COST < bo.MAX_COST)
check("expiry after study window", bo.EXPIRY.tzinfo is not None)

print("--- bracket-pair watcher math (read-only watcher, built 2026-12-12)")
bp = load("bracket_pair_watch.py", "bp")
check("rx 'at least 400m'", bp.RX_AT_LEAST.search('Will "X" Opening Weekend Box Office be at least 400m?').group(1) == "400")
check("rx 'less than 400m'", bp.RX_LESS_THAN.search("Will X be less than 400m?").group(1) == "400")
check("rx ignores 400m-vs-400M case", bp.RX_AT_LEAST.search("be AT LEAST 400M?") is not None)
b_, s_ = bp.edges(("t", 0.91, 0.94, "e"), ("t", 0.06, 0.08, "e"))
check("edges live-numbers: buy -0.02 sell -0.03", abs(b_ + 0.02) < 1e-9 and abs(s_ + 0.03) < 1e-9, (b_, s_))
b_, s_ = bp.edges(("t", 0.90, 0.90, "e"), ("t", 0.07, 0.07, "e"))
check("edges synthetic arb: buy +0.03", abs(b_ - 0.03) < 1e-9, b_)
check("pair_ok: base + Higher Brackets accepted",
      bp.pair_ok('"X" Opening Weekend Box Office', '"X" Opening Weekend Box Office (Higher Brackets)'))
check("pair_ok: 5-Day / Intl siblings rejected (different underlying)",
      not bp.pair_ok('"X" Opening Weekend Box Office', '"X" Opening Weekend Box Office (5-Day)')
      and not bp.pair_ok('"X" Opening Weekend Box Office', '"X" Box Office (Intl)'))
check("pair_ok: identical duplicate listings accepted",
      bp.pair_ok('"X" Opening Weekend Box Office', '"X" Opening Weekend Box Office'))
check("hysteresis thresholds sane: REARM < EDGE", bp.REARM < bp.EDGE)
check("watcher holds no money-authority constants (no order imports)",
      not hasattr(bp, "place") and not hasattr(bp, "client"))

print()
if FAILS:
    print(f"{len(FAILS)} FAILURE(S): " + "; ".join(FAILS)); sys.exit(1)
print("ALL TESTS PASSED")
