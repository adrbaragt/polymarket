#!/usr/bin/env python3
"""order_hygiene_cron.py — 2-hourly order-hygiene + redeploy cron (owner-ruled 2026-12-21; frequency raised to 2h 2026-12-26).

Runs at :10 past every second hour (cron `10 */2 * * *` -> 00:10/02:10/.../22:10 UTC; owner ruling 2026-12-26 raised frequency from 3-hourly).

Pipeline per run:
 1. CANCEL TEST (WALLET-WIDE per owner ruling 2026-12-26 — full-wallet ownership; labels
    fall back to the market question): cancel an open BUY order iff
      gap >= 2c below best bid  AND  zero sells at-or-below our price in last 20 trades
      AND  (<=24h to resolution OR best bid >= 0.99).
    SELL-side orders are scanned and reported but never auto-cancelled (trim
    ladders keep their optionality; a sell-side test needs its own convergence logic).
 2. Rebuild tracked set to resting-only.
  3. NORMAL hunt: full gates (owner rulings 2026-12-25: cost band 0.90-0.98, tot 1.5-11%,
     depth, spr<=2c, vol) AND velocity >= VEL_NORMAL, 12-96h window, R5/R6/weather/churn +
     CB-R13 exclusions, crypto legs exclude BTC/ETH assets (owner ruling 2026-12-25: alts
     only), no stacking on held markets, scenario tail cap 20% (spike-side 10% per R15),
     clip <= 40% of visible book notional (codified 2026-12-26).
     Deploy down to the CUSHION reserve (MIN_CLIP -> $0 per owner 2nd ruling).
  4. If nothing qualifies AND unpinned > RELAX_RESERVE: RELAXED tier — same gates but
     velocity floor VEL_RELAXED and horizon window 72-96h (owner ruling 2026-12-26);
     deploy only the excess above RELAX_RESERVE.
     (Owner 2026-12-25 chat ruling: both floors lowered to 0.5%/day — idle-capital
     mandate; tiers converged, machinery kept for future splits.)
 5. Else: explicit idle notice (R11 — idle is a position).
 6. Telegram discipline (owner ruling 2026-12-26): cancels + deploys always notify; idle
     notices throttled (first after activity, then <=1 per 12h, state in hygiene_state.json);
     every message carries the post-run cash state (pinned · unpinned · raw).
     Restart carry monitor so tracked changes propagate.
Cancel authority covers the whole wallet (owner-ruled 2026-12-26); every cancel names its
actor in the Telegram so cross-session attribution stays visible.
"""
import json, sys, os, re, time, datetime, urllib.request, urllib.parse
sys.path.insert(0, "/home/hermes/.local/lib/python3.12/site-packages")
import importlib.util
HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("rp", os.path.join(HERE, "rewards_pilot.py"))
rp = importlib.util.module_from_spec(spec); spec.loader.exec_module(rp)
from py_clob_client_v2.clob_types import BalanceAllowanceParams, AssetType

UA = {"User-Agent": "Mozilla/5.0"}
G = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"
TRACKED = "/tmp/opencode/tracked_orders.json"
# OWNER RULING 2026-12-26 (wick exemption): sleeve-owned resting bids are protected from the
# composite cancel test — deep-and-dead parking IS the §5.7 design. Token-attributed via
# wick_state.json (covers re-placements: same token, fresh order id). Load failures degrade
# to an empty protection set (test then behaves exactly as before — fail-safe toward status quo).
WICK_STATE = os.path.join(HERE, "wick_state.json")
try:
    WICK_TOKENS = {str(_l.get("token")) for _l in json.load(open(WICK_STATE)).get("legs", []) if _l.get("token")}
except Exception:
    WICK_TOKENS = set()

# [REMOVED 2026-12-27 ~14:5xZ on owner order ("Remove now"), post-resolution: this slot held
# FAMILY_HOLD_RX — the Avengers-Doomsday ENTRY freeze (owner package-A ruling 2026-12-26
# ~23:1xZ, commit 5ca0611) guarding slug-blind sibling bands while the family rode to its
# Sun 2026-12-27 12:00Z resolution. Markets have exited the universe; do NOT re-add without
# a fresh owner ruling. NOTE: the HOLD exception itself is untouched — it governed our held
# instruments through claim/settlement and never constrained anything else.]
NOW = datetime.datetime.now(datetime.timezone.utc)
DRY = "--dry-run" in sys.argv
CUSHION = 20.0             # ×2 owner 2026-12-25 (×3 moderated: no deposit)
RELAX_RESERVE = 200.0      # ×2 owner 2026-12-25
MIN_CLIP = 0.0             # owner 2026-12-25 (2nd ruling): floor -> $0, parameter kept as fee-introduction buffer knob (§9); raise to ~$10-20 if venue fees ever appear
# Owner ruling 2026-12-25 (chat): idle-capital mandate — deploy even at ~0.5%/day expected
# return ("a lot of unpinned funds ... try to deploy some of it"). Both tier floors lowered
# 1.0/0.6 -> 0.5; tiers converge, machinery kept.
# OWNER RULING 2026-12-27 (~08:1xZ): crypto RE-ENTRY leash — the 2026-12-25 BTC/ETH entry
# exclusion is LIFTED; replacement = "no more than 5% of the total portfolio value ... in
# any crypto market" (owner's words). Enforcement basis: per-MARKET (slug-attributed) —
# existing marked position value + resting-order cost + incoming clip <= 5% of TV. Stacks
# with (never replaces) the generic 20% / R15 10%-spike scenario-tail caps; stricter binds.
# Regex false-positive-tested 13/13 (bare sol/dot/ton/hype dropped as collision-prone;
# full names kept). Manual/off-engine crypto placements must honor this cap too.
CRYPTO_MARKET_CAP = 0.05
CRYPTO_MARKET_RX = re.compile(r"\b(bitcoin|btc|ethereum|eth|ether|solana|ripple|xrp|dogecoin|doge|shiba|shib|pepe|cardano|ada|avalanche|avax|tron|trx|bnb|binance|litecoin|ltc|chainlink|link|polkadot|uniswap|uni|aptos|apt|sui)\b", re.I)
VEL_NORMAL = 0.5
VEL_RELAXED = 0.5

# ================= S1 late-window carry program (owner-approved 2026-12-27; doctrine §11) ====
# Ground-truth calibration over the ladder store (1,652 graded legs, analysis pass 2026-12-27):
# zero-loss cells decay outward with horizon distance -> horizon-aware entry floors (A1);
# measured per-band edges drive candidate ranking (A2); calibrate.py's circuit-breaker alert
# tightens every floor while live (C1, fail-safe direction); successful placements append an
# entry-cell attribution row for realized %/day-per-cell reporting (C2).
CAL_ALERT = "/tmp/opencode/calibration_alert.json"
ENTRY_CELLS = os.path.join(HERE, "out", "entry_cells.jsonl")   # AUDIT 2026-12-27: was HERE/".."/out (ladder-subdir pattern) — from repo ROOT that resolved outside the repo; open() failed silently and attribution rows were being dropped

def _load_cal_alert():
    try:
        a = json.load(open(CAL_ALERT))
        if time.time() - float(a.get("ts", 0)) < float(a.get("ttl_s", 7 * 86400)):
            return a
    except Exception:
        pass
    return None

CAL_ALERT_ACTIVE = _load_cal_alert()
CAL_TIGHTEN = float(CAL_ALERT_ACTIVE.get("tighten", 0.02)) if CAL_ALERT_ACTIVE else 0.0

def band_name(x):
    if x is None: return ""
    if x < 0.50: return "<0.50"
    if x < 0.80: return "0.50-0.80"
    if x < 0.90: return "0.80-0.90"
    if x < 0.95: return "0.90-0.95"
    if x < 0.97: return "0.95-0.97"
    if x < 0.99: return "0.97-0.99"
    return ">=0.99"

def horizon_floor(hrs):
    """A1 floors from the calibrated danger gradient: <=24h -> 0.90 (zero-loss cell n=211);
    24-48h -> 0.95 (loss onset observed at 0.80-0.90 by T-48h); >48h -> 0.97; unknown -> 0.95.
    A live calibration alert adds CAL_TIGHTEN (tighter-only; capped at the 0.98 ceiling)."""
    if hrs is None:
        base = 0.95
    elif hrs <= 24:
        base = 0.90
    elif hrs <= 48:
        base = 0.95
    else:
        base = 0.97
    return round(min(base + CAL_TIGHTEN, 0.98), 4)

def _ledger_cell_edges():
    """A2 prior: measured edge (win% - mean bid) per band from the rolling ledger (n>=5)."""
    try:
        import csv as _csv
        with open(os.path.join(HERE, "out", "calibration_ledger.csv")) as f:   # AUDIT 2026-12-27: path fix — see ENTRY_CELLS; stale path made this return {} and A2 ranking inert
            rows = list(_csv.DictReader(f))
    except Exception:
        return {}
    agg = {}
    for r in rows:
        for bk, vk in (("t24_band", "t24_bid"), ("t48_band", "t48_bid")):
            b = (r.get(bk) or "").strip()
            if not b:
                continue
            try:
                bidv = float(r.get(vk) or 0.0)
            except Exception:
                bidv = 0.0
            a = agg.setdefault(b, [0, 0, 0.0])
            a[0] += 1; a[1] += int(str(r.get("win")) == "1"); a[2] += bidv
    return {b: (w / n - s / n) for b, (n, w, s) in agg.items() if n >= 5}

CELL_EDGES = _ledger_cell_edges()

def cell_edge(r):
    return CELL_EDGES.get(band_name(r.get("bb")), 0.0)

def jget(u, p=None):
    url = u + ("?" + urllib.parse.urlencode(p) if p else "")
    try:
        r = urllib.request.Request(url, headers=UA)
        return json.load(urllib.request.urlopen(r, timeout=40))
    except Exception:
        return None

def tail_of(q, out=""):
    """Driver x direction. Crypto legs split crash-side (lose on a dip/floor break)
    from spike-side (lose on a reach/ceiling break) — they do not lose together, so
    the 20% scenario cap applies per side (owner doctrine, consistent with manual
    tail reporting: 'BTC crash ~16%', 'BTC spike ~10%')."""
    ql = q.lower()
    driver = None
    if "bitcoin" in ql or "btc" in ql: driver = "BTC"
    elif "ethereum" in ql or " eth " in ql: driver = "ETH"
    elif "ceasefire" in ql or "israel" in ql or "iran" in ql or "ukraine" in ql: return "GEO"
    elif "ewy" in ql or "etf" in ql or "spx" in ql or "nasdaq" in ql: return "EQUITY"
    elif "box office" in ql or "opening weekend" in ql or "gross" in ql or "rotten" in ql: return "BO"
    elif "ornn" in ql or "rental" in ql or "gpu" in ql: return "GPU"
    else: return "OTHER"
    ol = str(out).lower()
    if "dip to" in ql and ol == "no": d = "crash"
    elif "above $" in ql and ol == "yes": d = "crash"
    elif "reach $" in ql and ol == "no": d = "spike"
    elif "above $" in ql and ol == "no": d = "spike"
    elif "between" in ql: d = "band"
    else: d = "base"
    return f"{driver}-{d}"

# OWNER DIRECTIVE 2026-12-28 (~08:0xZ): "Breakdown in your suggested families and remove
# the overall OTHER cap." — the residual OTHER drawer is SUBDIVIDED into scenario families
# (keyword-routed, first match wins, conservative fallback RESIDUAL). Named-driver buckets
# (BTC*/ETH*/GEO/EQUITY/BO/GPU) are NEVER rerouted: family logic fires only when tail_of()
# returns exactly "OTHER". Per the directive there is NO aggregate OTHER ceiling anymore;
# each family carries the STANDARD 20%-of-TV scenario cap uniformly (no day-one tuning —
# §4 spec discipline: fixes judged on post-ship data only). RESIDUAL keeps the standard
# family cap under this reading; a literally-uncapped residual is a one-line change await-
# ing a further owner word. Migration map probed pre-patch and reconciling to the penny:
# out/family_breakdown_20261228.md ($2,276.69 across 10 families, max member-share 12.8%).
FAMILY_RULES = [
    ("MATHAI",   r"ai lab announces|conjecture|collatz|riemann|yang[ -]?mills|p vs np|ramsey|hadamard|hodge|twin[ -]?prime|odd[ -]?perfect|solution to the|proof of"),
    ("AIRACE",   r"best ai model|chatbot arena|lmarena|artificial analysis|leaderboard|best .{0,20}ai model"),
    ("CONFLICT", r"military action|military clash|invade|invasion|strike on|attack on|missile|blockade|troops|escalat|war with"),
    ("POLPER",   r"custody|arrested|out as |resignation|removal|secretary[- ]gen|disarm|leadership change|leave the|dictator|maduro|putin|xi jinping|netanyahu"),
    ("CRYPTALT", r"\bxrp\b|ripple|solana|\bsol\b|dogecoin|\bdoge\b|shiba|pepe|cardano|\bada\b|avalanche|\bavax\b|\btron\b|\bbnb\b|litecoin|chainlink|polkadot|\bsui\b|aptos"),
    ("NOVELTY",  r"tweets? |post \d|twitter|x post|pregnant|billboard|hot 100|netflix|ariana|taylor swift|drake|kanye|\bsong\b|album"),
    ("TRADECON", r"tariff|trade (deal|agreement|war)|diplomatic agreement|\bfed\b|federal reserve|interest rate|upper bound|recession|\bgdp\b|\bcpi\b|inflation|nonfarm|jobs report"),
    ("ELECTIONS",r"election|turnout|referendum|prime minist|presidenti|parliament|senate|\bmayor\b|electoral|ballot"),
    ("HEALTHST", r"measles|cases in the|death toll|outbreak|epidemic|hottest year|warmest|record high temperature|snowfall"),
]
_FAMILY_COMPILED = [(n, re.compile(rx, re.I)) for n, rx in FAMILY_RULES]

def family_of(question):
    for name, rx in _FAMILY_COMPILED:
        if rx.search(str(question)):
            return name
    return "RESIDUAL"

def tail_fam(question, outcome):
    """Family-aware bucket label (owner directive 2026-12-28): named drivers pass through
    untouched; ONLY a bare OTHER result routes to a scenario family."""
    t = tail_of(question, outcome)
    return family_of(question) if t == "OTHER" else t

SPORTS = re.compile(r"\bvs\.?\b|moneyline|over/under|exact score|scoreline|series score|corner|penalty kick|win the match|to win the|match result|win on \d{4}-|: anytime|spread:|handicap|\bnba\b|\bnfl\b|\bmlb\b|\bnhl\b|premier league|champions league|uefa|fifa|serie a|la liga|bundesliga|world cup|olympic|super bowl|\bfc\b|\bsc\b|\bafc\b|\bcf\b|grand prix|motogp|cricket|draw\?|win\?", re.I)
R6 = re.compile(r"tweet|mention|phrase|character|instagram|tiktok|youtube|twitch|streamer|subscriber|viewership|netflix|chart|leaderboard|openrouter|market share|speaker|attend|summit|certif|trends|top \d+|no-confidence|ballot|vote count|polling|poll shows|approval|exit poll|earnings|revenue|eps\b|ipo\b|guidance|times during|\d+\+ times|hug\b|truth social|earthquake", re.I)
WEATHER = re.compile(r"temperature|rainfall|snow|degree|fahrenheit|celsius|forecast|inches of|snowfall|wind speed|hurricane|tornado", re.I)
CHURN = re.compile(r"up or down|down or up|up or flat|5 ?minute|15 ?minute|one hour|1 hour|next hour|next 5|next 15|next 60|in the next|hourly|daily close", re.I)
CB = re.compile(r"central bank|reserve bank|bank of|interest rate|rate cut|rate hike|rate decision|monetary polic|fed\b|fomc|fdv\b|first to hit", re.I)
# Owner ruling 2026-12-25 (chat): when hunting crypto, pick OTHER cryptos than BTC or ETH —
# those families are excluded from candidates outright (held exposure already ample there);
# alt assets (SOL/XRP/DOGE/...) and all non-crypto tails remain fully eligible.
BTC_ETH_RX = re.compile(r"bitcoin|\bbtc\b|ethereum|\beth\b|\bether\b")
def excl(q):
    return bool(SPORTS.search(q) or R6.search(q) or WEATHER.search(q) or CHURN.search(q) or CB.search(q))

c, funder = rp.client()

# --- owner ruling 2026-12-26: cash state in every Telegram + idle-notice throttle ---
STATE = "/tmp/opencode/hygiene_state.json"

# C1 breaker notice (S1 program): one Telegram per distinct live alert, state-guarded.
if CAL_ALERT_ACTIVE:
    try:
        _stc = json.load(open(STATE))
    except Exception:
        _stc = {}
    _ats = CAL_ALERT_ACTIVE.get("ts", "")
    if _stc.get("cal_alert_notified") != _ats:
        try:
            rp.telegram(f"⚠️ CALIBRATION BREAKER ACTIVE (S1 program): calibrate.py found "
                        f"{CAL_ALERT_ACTIVE.get('loss_count', '?')} loss(es) in historically clean cells — "
                        f"entry floors tightened +{CAL_TIGHTEN*100:.0f}c until alert expiry/TTL review. "
                        f"See /tmp/opencode/calibration_alert.json.")
        except Exception:
            pass
        _stc["cal_alert_notified"] = _ats
        try:
            json.dump(_stc, open(STATE, "w"))
        except Exception:
            pass
def load_state():
    try:
        return json.load(open(STATE))
    except Exception:
        return {}
def save_state(st):
    try:
        json.dump(st, open(STATE, "w"))
    except Exception:
        pass
def cash_line():
    """Post-message cash state: pinned + unpinned (raw) for Telegram noise ruling."""
    try:
        r2 = int(c.get_balance_allowance(BalanceAllowanceParams(asset_type=AssetType.COLLATERAL))["balance"]) / 1e6
        oo3 = c.get_open_orders()
        p3 = sum((float(o["original_size"]) - float(o.get("size_matched") or 0)) * float(o["price"])
                 for o in oo3 if o.get("side") == "BUY")
        return f"cash after run: pinned ${p3:,.2f} · unpinned ${r2 - p3:,.2f} (raw ${r2:,.2f})"
    except Exception:
        return ""

log = []
def note(msg):
    log.append(msg); print(msg, flush=True)

# ---------------------------------------------------------------- 1. cancel test
oo = c.get_open_orders()
tracked = json.load(open(TRACKED)) if os.path.exists(TRACKED) else {}
open_by_tok = {}
for o in oo:
    if o.get("side") == "BUY":
        open_by_tok[str(o.get("asset_id"))] = o
cancels = []
# OWNER RULING 2026-12-26 (full-wallet ownership): the cancel test scans EVERY open
# order — whoever placed it — not only the tracked registry. Labels fall back to the
# market question. SELL-side orders are scanned and reported but NOT auto-cancelled
# (§7: stuck trim ladders keep their optionality; a sell-side test needs its own
# convergence logic before being armed).
for o in oo:
    side = o.get("side")
    if side not in ("BUY", "SELL"):
        continue
    tok = str(o.get("asset_id"))
    meta = tracked.get(tok) or {}
    px = float(o["price"]); rem = float(o["original_size"]) - float(o.get("size_matched") or 0)
    cid = str(o.get("market") or "")
    d = jget(f"{G}/markets", {"condition_ids": cid}); d = d[0] if isinstance(d, list) and d else {}
    label = meta.get("label") or str(d.get("question") or tok)[:40]
    b = jget(f"{CLOB}/book", {"token_id": tok}) or {}
    bids = sorted(((float(x["price"]), float(x["size"])) for x in b.get("bids", []) or []), reverse=True)
    bb = bids[0][0] if bids else None
    if bb is None:
        continue
    hrs = None
    try:
        hrs = (datetime.datetime.fromisoformat(str(d.get("endDate")).replace("Z", "+00:00")) - NOW).total_seconds() / 3600
    except Exception:
        pass
    tr = jget("https://data-api.polymarket.com/v2/trades", {"condition": str(d.get("conditionId") or ""), "limit": 20})
    rows = tr.get("data") if isinstance(tr, dict) else tr
    flow = 0
    if isinstance(rows, list):
        flow = sum(1 for t in rows if t.get("side") == "SELL" and float(t.get("price") or 0) <= px + 0.002)
    if side == "SELL":
        note(f"[order-sell] {label[:40]:40s} px {px} bid {bb} flow {flow}/20 hrs {hrs if hrs is not None else '?'} (wallet-owned, scan-only)")
        continue
    if tok in WICK_TOKENS:
        # trigger incident: 19:25Z tick cancelled the SpaceX-IPO wick clip ($49.96) on a
        # converged zero-flow book — mechanical test cannot distinguish dead carry from a
        # deliberately parked panic bid. Owner ruling: exempt. Panic fills generate flow,
        # which independently protects live wick orders from this test anyway.
        note(f"[wick-exempt] {label[:44]:44s} px {px} bid {bb} gap {(bb - px) * 100:.1f}c — sleeve-parked bid, exempt from cancel test (owner ruling 2026-12-26)")
        continue
    gap = bb - px
    converged = bb >= 0.99
    short = hrs is not None and hrs <= 24
    note(f"[order] {label[:44]:44s} px {px} bid {bb} gap {gap*100:.1f}c flow {flow}/20 hrs {hrs if hrs is not None else '?'}")
    if gap >= 0.02 and flow == 0 and (short or converged):
        note(f"  -> CANCEL TEST TRIGGERED (gap>=2c, no flow, {'short' if short else 'converged'})")
        cancels.append((o["id"], tok, label, rem * px))
if cancels and not DRY:
    c.cancel_orders([x[0] for x in cancels]); time.sleep(2)
    rp.telegram("🧹 Order-hygiene cron: cancelled " + "; ".join(f"{l[:34]} (${v:.2f})" for _, _, l, v in cancels)
                + f" — fill probability too low (gap>=2c, zero flow, short/converged). Redeploying the pool. {cash_line()}")
elif cancels:
    note(f"[dry-run] would cancel {len(cancels)} order(s): " + "; ".join(l[:34] for _, _, l, _ in cancels))
# rebuild tracked to resting-only
if not DRY:
    rest = {str(o.get("asset_id")) for o in c.get_open_orders()}
    tracked = {k: v for k, v in tracked.items() if k in rest}
    json.dump(tracked, open(TRACKED, "w"), indent=1)

# ---------------------------------------------------------------- 2. cash state
raw = int(c.get_balance_allowance(BalanceAllowanceParams(asset_type=AssetType.COLLATERAL))["balance"]) / 1e6
oo2 = c.get_open_orders()
pin = sum((float(o["original_size"]) - float(o.get("size_matched") or 0)) * float(o["price"]) for o in oo2 if o.get("side") == "BUY")
unpinned = raw - pin
note(f"[cash] raw {raw:,.2f} pinned {pin:,.2f} unpinned {unpinned:,.2f}")

# ---------------------------------------------------------------- 3. scenario tails + held markets
pos = (jget("https://data-api.polymarket.com/v2/positions", {"user": "0x2213498A03fdff66450fBBD190c01834798868B5", "limit": 200}) or {}).get("data") or []
tail_cost = {}
total_val = raw
held_slugs = set()
spend_by_slug = {}   # slug -> exposure (marked positions + resting cost) for the crypto-cap gate
for x in pos:
    sz = float(x.get("current_size") or 0)
    if sz <= 0.5:
        continue
    t = tail_fam(str(x.get("title") or ""), str(x.get("outcome") or ""))
    tail_cost[t] = tail_cost.get(t, 0.0) + float(x.get("entry_cost_usdc") or 0)
    total_val += float(x.get("current_value") or 0)
    if x.get("slug"):
        held_slugs.add(str(x.get("slug")))
        spend_by_slug[str(x.get("slug"))] = spend_by_slug.get(str(x.get("slug")), 0.0) + float(x.get("current_value") or 0)
for tok, meta in tracked.items():
    o = open_by_tok.get(tok)
    if not o:
        continue
    cid = str(o.get("market") or "")
    d = jget(f"{G}/markets", {"condition_ids": cid}); d = d[0] if isinstance(d, list) and d else {}
    _out = ""
    try:
        _o = json.loads(d.get("outcomes") or "[]"); _t = json.loads(d.get("clobTokenIds") or "[]")
        if tok in _t: _out = _o[_t.index(tok)]
    except Exception:
        pass
    t = tail_fam(str(d.get("question") or ""), _out)
    tail_cost[t] = tail_cost.get(t, 0.0) + (float(o["original_size"]) - float(o.get("size_matched") or 0)) * float(o["price"])
    if d.get("slug"):
        held_slugs.add(str(d.get("slug")))

# Attribution block (owner ruling 2026-12-27; EXTENDED same day via "go for the plan").
# Resting BUY orders feed TWO ledgers:
#   (a) spend_by_slug — per-market exposure for the crypto 5%-of-TV cap gate;
#   (b) tail_cost — driver x direction scenario buckets, now WALLET-WIDE (every resting order,
#       not just engine-tracked). Closes the phantom-headroom blind spot found 2026-12-27:
#       another session's $701 of GPU clips were invisible to the 20% bucket governor while
#       the engine believed it had $772 of room (truth: ~$71). Unmappable orders are counted
#       and disclosed, never silently dropped. Tracked tokens skip here (§3's own loop already
#       attributed them — no double counting). SELL-side orders remain out of scope (none exist).
_spent_cid_cache = {}
_attr_unmapped = 0; _attr_tracked_skip = 0; _attr_added = 0.0
for _o in oo2:
    if _o.get("side") != "BUY":
        continue
    if str(_o.get("asset_id")) in tracked:
        _attr_tracked_skip += 1
        continue
    _cid = str(_o.get("market") or "")
    if _cid not in _spent_cid_cache:
        _g = jget(f"{G}/markets", {"condition_ids": _cid})
        _m = (_g[0] if isinstance(_g, list) and _g else {}) or {}
        try:
            _outs = json.loads(_m.get("outcomes") or "[]"); _toks = json.loads(_m.get("clobTokenIds") or "[]")
        except Exception:
            _outs, _toks = [], []
        _spent_cid_cache[_cid] = (str(_m.get("slug") or ""), str(_m.get("question") or ""), dict(zip(_toks, _outs)))
        time.sleep(0.1)
    _sl, _q_m, _t2o = _spent_cid_cache[_cid]
    _rem_px = (float(_o["original_size"]) - float(_o.get("size_matched") or 0)) * float(_o["price"])
    if _sl:
        spend_by_slug[_sl] = spend_by_slug.get(_sl, 0.0) + _rem_px
    _outcome = _t2o.get(str(_o.get("asset_id")))
    if _outcome is None or not _q_m:
        _attr_unmapped += 1
        continue
    _t = tail_fam(_q_m, _outcome)
    tail_cost[_t] = tail_cost.get(_t, 0.0) + _rem_px
    _attr_added += _rem_px
note(f"[tails] wallet-wide attribution: +${_attr_added:,.2f} across {len(oo2) - _attr_tracked_skip - _attr_unmapped} resting orders"
     f" (tracked-skipped {_attr_tracked_skip}, unmappable {_attr_unmapped})")

# ---------------------------------------------------------------- 4. hunt
def hunt(vel_floor, hrs_lo=12.0, hrs_hi=96.0):
    rows = []
    for off in range(0, 900, 100):
        pg = jget(f"{G}/markets", {"active": "true", "closed": "false", "limit": 100, "offset": off,
            "order": "volume24hr", "ascending": "false",
            "end_date_min": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "end_date_max": (NOW + datetime.timedelta(days=4)).strftime("%Y-%m-%dT%H:%M:%SZ")})
        if not pg:
            break
        for m in pg:
            q = str(m.get("question") or "")
            if excl(q):
                continue
            if m.get("slug") in held_slugs:
                continue
            try:
                end = datetime.datetime.fromisoformat(str(m.get("endDate")).replace("Z", "+00:00"))
                outs = json.loads(m.get("outcomes") or "[]"); toks = json.loads(m.get("clobTokenIds") or "[]")
            except Exception:
                continue
            hrs = (end - NOW).total_seconds() / 3600
            if hrs < hrs_lo or hrs > hrs_hi:
                continue
            vol = float(m.get("volume24hr") or 0)
            ql = q.lower()
            crypto = bool(re.search(r"bitcoin|ethereum|solana|ripple|dogecoin|xrp|btc|eth\b|sol\b", ql))
            crypto_asset = bool(CRYPTO_MARKET_RX.search(ql)) or any(CRYPTO_MARKET_RX.search(str(x).lower()) for x in outs)
            for out, tok in zip(outs, toks):
                # OWNER RULING 2026-12-27: former BTC/ETH exclusion REMOVED here — leash moved
                # to deploy() as the per-market 5%-of-TV crypto cap (see CRYPTO_MARKET_* above).
                b = jget(f"{CLOB}/book", {"token_id": tok}) or {}
                bids = sorted(((float(x["price"]), float(x["size"])) for x in b.get("bids", []) or []), reverse=True)
                asks = sorted(((float(x["price"]), float(x["size"])) for x in b.get("asks", []) or []))
                if not bids or not asks:
                    continue
                bb, bd = bids[0]; ba = asks[0][0]
                if not (horizon_floor(hrs) <= bb <= 0.98):   # S1/A1 horizon-aware floors (was flat 0.90; lineage: 2026-12-25 band floor, 2026-12-27 calibrated floors, doctrine §11)
                    continue
                tot = (1 - bb) / bb * 100; vel = tot / (hrs / 24); spr = ba - bb
                if vel < vel_floor:
                    continue
                # 2026-12-25 one-shot waiver run (owner ruling 'admit all three'): vol gate
                # briefly 2.5k/1.5k admitted the XRP/SOL/Saičić legs; thresholds restored same day.
                if not (1.5 <= tot <= 11.0 and bd >= (40 if crypto else 100) and spr <= 0.02 and vol >= (20000 if crypto else 3000)):
                    # tot cap 5.0→11.0 raised in tandem with the 0.90 floor (owner 2026-12-25):
                    # the return at the 0.90 entry IS ~11.1%; without the tandem raise the widened
                    # floor would be a no-op (tot<=5 binds cost >= 0.952 regardless). §4 gate 2.
                    continue
                rows.append(dict(q=q[:56], slug=m.get("slug"), out=out, tok=tok, bb=bb, bd=bd,
                                 tot=round(tot, 2), hrs=round(hrs, 1), vel=round(vel, 2), tail=tail_fam(q, out),
                                 crypto=crypto_asset))
        time.sleep(0.1)
    rows.sort(key=lambda r: -r["vel"])
    return rows

def deploy(rows, budget, tag):
    placed = []
    # Owner ruling 2026-12-25 (levers a+b, §5.1/§5.3/§10): diversification re-ordering.
    # GPU-tail (Ornn) legs queue FIRST, then remaining non-crypto by velocity, then
    # crypto by velocity — giving non-crypto first claim on each cycle's budget
    # (target >=30% per cycle where gated candidates exist). R11 still binds: the
    # re-ordering never forces a sub-band trade; thin/absent nc candidates simply
    # let crypto fill the remainder.
    def _nc(r): return not str(r["tail"]).startswith(("BTC", "ETH"))
    # S1/A2: within each family block, prefer measured-edge cells (ledger) over pure velocity
    _sk = lambda r: (-cell_edge(r), -r["vel"])
    rows = (sorted([r for r in rows if r["tail"] == "GPU"], key=_sk)
            + sorted([r for r in rows if _nc(r) and r["tail"] != "GPU"], key=_sk)
            + sorted([r for r in rows if not _nc(r)], key=_sk))
    for r in rows:
        if budget < MIN_CLIP:
            break
        clip = min(200.0, budget)  # nominal ×2; fat-tail zone capped below at R2
        t = r["tail"]
        room = 0.20 * total_val - tail_cost.get(t, 0.0)
        # R15 (owner 2026-12-25): spike-scenario cap — exposure invalidated by one upward
        # spike of the same underlying stays under ~10% of total portfolio value, stricter
        # than the generic 20% tail cap. Crash-side/other tails keep the 20% cap.
        if str(t).endswith("-spike"):
            room = min(room, 0.10 * total_val - tail_cost.get(t, 0.0))
        # OWNER RULING 2026-12-27: per-market crypto cap — 5% of TV maximum in any single
        # crypto market (marked + resting + this clip, slug-attributed). Clip shrinks into
        # partial room exactly like the tail-cap path; skips when room < MIN_CLIP.
        if r.get("crypto"):
            _spent = spend_by_slug.get(str(r.get("slug") or ""), 0.0)
            _ccap = CRYPTO_MARKET_CAP * total_val
            if _ccap - _spent < MIN_CLIP:
                note(f"[skip {tag}] {r['q'][:44]} — crypto 5% market cap (spent ${_spent:,.0f} of ${_ccap:,.0f} cap)")
                continue
            room = min(room, _ccap - _spent)
        if room < MIN_CLIP:
            note(f"[skip {tag}] {r['q'][:44]} — tail cap ({t} at {tail_cost.get(t,0.0):.0f}, room {room:.0f})")
            continue
        clip = min(clip, room)  # shrink clip to fit under the scenario cap rather than skipping
        # R2 re-verification at place time
        b = jget(f"{CLOB}/book", {"token_id": r["tok"]}) or {}
        bids = sorted(((float(x["price"]), float(x["size"])) for x in b.get("bids", []) or []), reverse=True)
        asks = sorted(((float(x["price"]), float(x["size"])) for x in b.get("asks", []) or []))
        if not bids or not asks:
            continue
        bb, bd = bids[0]; ba = asks[0][0]
        tot = (1 - bb) / bb * 100; spr = ba - bb
        hrs = r["hrs"]
        vel = tot / (hrs / 24)
        # R2 re-verification at place time (band floor 0.93→0.90 + tot cap 5→11 tandem, owner
        # 2026-12-25 §4/§10). OWNER 2026-12-27 "go for the plan": enumerate WHICH dimension
        # degraded — the reach-$52k gate-flicker incident exposed that bare "R2 degraded" hides
        # band vs spread vs depth vs velocity, costing diagnostics every time it fires.
        _fails = []
        _hf = horizon_floor(r.get("hrs"))
        if not (_hf <= bb <= 0.98): _fails.append(f"band bb={bb:.3f} <floor {_hf:.3f}@{r.get('hrs')}h")
        if not (1.5 <= tot <= 11.0): _fails.append(f"tot={tot:.2f}%")
        if not (spr <= 0.02): _fails.append(f"spr={spr * 100:.1f}c")
        # AUDIT 2026-12-27: R2 must re-verify §4 gate 4 with hunt()'s crypto-aware thresholds
        # (>=100 generic / >=40 crypto); the uniform 40 let thin non-crypto books through place time.
        _dfloor = 40 if r.get("crypto") else 100
        if not (bd >= _dfloor): _fails.append(f"depth={bd:.0f}<{_dfloor}")
        if not (vel >= (VEL_NORMAL if tag == "normal" else VEL_RELAXED)): _fails.append(f"vel={vel:.2f}<floor")
        if _fails:
            note(f"[skip {tag}] {r['q'][:44]} — R2 degraded: " + ", ".join(_fails))
            continue
        if any(str(o.get("asset_id")) == str(r["tok"]) for o in c.get_open_orders()):
            note(f"[skip {tag}] {r['q'][:44]} — already resting")
            continue
        # owner 2026-12-25: fat-tail zone (0.90–0.95) half-size phase-in — nominal $100
        # vs core $200 until ~10 resolved legs in the zone graduate it (§5.1/§10).
        clip = min(clip, 200.0 if bb >= 0.95 else 100.0)
        # clip discipline (doctrine + manual practice, codified 2026-12-26): a clip never
        # exceeds 40% of visible book notional at our price — thin books get thin clips.
        clip = min(clip, 0.40 * bd * bb)
        shares = round(clip / bb, 1)
        if shares <= 0:   # AUDIT 2026-12-27 guard: MIN_CLIP=$0 era — never place a zero-size clip
            note(f"[skip {tag}] {r['q'][:44]} — zero-size clip (${clip:.4f})")
            continue
        if DRY:
            note(f"[dry-run {tag}] would place {r['q'][:48]} {shares} sh @ {bb} (${clip:.2f}, {vel:.2f}%/d)")
            placed.append((r["q"], shares, bb, vel, clip)); budget -= clip
            continue
        oid = rp.place(c, r["tok"], "BUY", bb, shares)
        if oid:
            t2 = json.load(open(TRACKED))
            t2[str(r["tok"])] = {"label": f"{r['q'][:38]} (${clip:.0f})", "placed_px": bb}
            json.dump(t2, open(TRACKED, "w"), indent=1)
            note(f"[{tag}] PLACED {r['q'][:48]} {shares} sh @ {bb} (${clip:.2f}, {vel:.2f}%/d)")
            # OWNER 2026-12-27 "go for the plan": confirm-then-log (Sat 09:10Z lesson — a logged
            # PLACED amid auth noise was later proven a FILLED order; rp.place's hidden POLY_1271→
            # version-3 retry means success/failure signals alone can mislead. Cheap truth probe:
            # is the token on the book 2s later? NOT-ON-BOOK ≠ rejection (could be instant fill);
            # reconciliation authority remains the next tick's venue scan + positions endpoint.)
            time.sleep(2)
            try:
                _live = {str(_x.get("asset_id")) for _x in c.get_open_orders()}
                _verdict = "RESTING-CONFIRMED" if str(r["tok"]) in _live else "NOT-ON-BOOK (instant fill or rejection — reconcile via positions/next tick)"
            except Exception as _ve:
                _verdict = f"VERIFY-ERROR ({str(_ve)[:40]})"
            note(f"[{tag}] CONFIRM oid={str(oid)[:18]}... -> {_verdict}")
            # C2 (S1 program): entry-cell attribution row for realized %/day-per-cell reporting
            try:
                with open(ENTRY_CELLS, "a") as ef:
                    ef.write(json.dumps({"ts": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"), "tier": tag,
                        "tok": str(r["tok"]), "q": r["q"][:56], "px": bb, "shares": shares,
                        "usd": round(shares * bb, 2), "hrs_at_entry": r.get("hrs"),
                        "band": band_name(bb), "tail": r["tail"], "verdict": _verdict.split(" ")[0]}) + "\n")
            except Exception:
                pass
            placed.append((r["q"], shares, bb, vel, clip))
            budget -= clip
        time.sleep(0.5)
    return placed

budget_normal = unpinned - CUSHION
placed_normal = []
if budget_normal >= MIN_CLIP:
    rows = hunt(VEL_NORMAL)
    n_normal_cands = len(rows)
    note(f"[hunt normal] {len(rows)} candidates >= {VEL_NORMAL}%/d")
    placed_normal = deploy(rows, budget_normal, "normal")
    # refresh held-set from the live book so the relaxed hunt can't re-target a market
    # the normal tier just placed this run (owner-run 2026-12-21: silent-skip bug)
    held_slugs = set()
    for x in pos:
        if float(x.get("current_size") or 0) > 0.5 and x.get("slug"):
            held_slugs.add(str(x.get("slug")))
    for o in c.get_open_orders():
        if o.get("side") == "BUY":
            d = jget(f"{G}/markets", {"condition_ids": str(o.get("market") or "")})
            d = d[0] if isinstance(d, list) and d else {}
            if d.get("slug"):
                held_slugs.add(str(d.get("slug")))
    if placed_normal and not DRY:
        rp.telegram(f"🟢 Order-hygiene cron DEPLOY (normal tier >={VEL_NORMAL}%/day): " +
                    "; ".join(f"{q[:34]} {s} sh @ {p} ({v:.2f}%/d)" for q, s, p, v, _ in placed_normal) + f". Maker post-only. {cash_line()}")
# recompute free cash after normal-tier placements for the relaxed tier
pin2 = sum((float(o["original_size"]) - float(o.get("size_matched") or 0)) * float(o["price"])
           for o in c.get_open_orders() if o.get("side") == "BUY")
unpinned2 = raw - pin2
budget = (unpinned2 - RELAX_RESERVE) if unpinned2 > RELAX_RESERVE else 0.0
# AUDIT 2026-12-27: MIN_CLIP=$0 made `budget >= MIN_CLIP` vacuous — the relaxed tier hunted
# (and claimed "free > reserve") with ZERO excess over the reserve. Require actual excess.
if unpinned2 > RELAX_RESERVE and budget >= MIN_CLIP:
    rows = hunt(VEL_RELAXED, 72.0, 96.0)   # owner ruling 2026-12-26: relaxed tier targets the 72-96h horizon (slow legs for idle capital); normal tier keeps 12-96h
    n_relaxed_cands = len(rows)
    note(f"[hunt relaxed] {len(rows)} candidates >= {VEL_RELAXED}%/d (free {unpinned2:,.2f} > {RELAX_RESERVE})")
    placed2 = deploy(rows, budget, "relaxed")
    if placed2 and not DRY:
        rp.telegram(f"🟡 Order-hygiene cron DEPLOY (RELAXED tier >={VEL_RELAXED}%/day, excess above ${RELAX_RESERVE:.0f}): " +
                    "; ".join(f"{q[:34]} {s} sh @ {p} ({v:.2f}%/d)" for q, s, p, v, _ in placed2) + f". Maker post-only. {cash_line()}")
n_placed = len(placed_normal) + (len(placed2) if "placed2" in dir() else 0)
# owner ruling 2026-12-26 (noise reduction): idle notices throttled — the first idle after
# activity always notifies; consecutive idles at most 1 per 12h. State in hygiene_state.json.
st = load_state()
_now = time.time()
if cancels or n_placed > 0:
    st["last_activity"] = _now
if not DRY and n_placed == 0 and not cancels and (budget_normal >= MIN_CLIP or budget >= MIN_CLIP):
    _last_idle = float(st.get("last_idle_notice", 0))
    if _now - _last_idle >= 12 * 3600 or _last_idle < float(st.get("last_activity", 0)):
        # R11: deployable cash existed but nothing qualified — say so explicitly and park
        rp.telegram(f"ℹ️ Order-hygiene cron: nothing qualifies to deploy "
                    f"(normal hunt {globals().get('n_normal_cands', 0)} cands, relaxed {globals().get('n_relaxed_cands', 0)} cands — "
                    f"gates/tail-caps/R2 blocked). Parked; idle is a position (R11). {cash_line()}")
        st["last_idle_notice"] = _now
    else:
        note(f"[idle — telegram suppressed: last notice {_now - _last_idle:.0f}s ago; "
             f"next eligible in {12 * 3600 - (_now - _last_idle):.0f}s]")
if not DRY:
    save_state(st)

# ---------------------------------------------------------------- 5. monitor sync
if not DRY:
    os.system('pkill -f "[m]onitor_carry.py"')
    time.sleep(1)
    os.system(f'cd /tmp/opencode && : > monitor_carry.log && setsid nohup python3 monitor_carry.py > monitor_carry.log 2>&1 < /dev/null &')
note(f"[done] {'DRY-RUN ' if DRY else ''}{NOW.strftime('%Y-%m-%d %H:%M UTC')}")
