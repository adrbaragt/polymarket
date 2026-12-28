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

Value-weighted rebalancer (owner ruling 2026-12-28, PHASE-gated, doctrine §12): every resting BUY
order and every hunt candidate is scored P(fill-before-resolution) x DF x forward-edge %/day
(ORDINAL ranking score — owner's choice, no dollar semantics). DF = min(family-bucket
concentration vs its scenario cap, crypto-beta overlay vs BETA_CAP=25% of TV), both from
self-excluded wallet-wide exposure. Low-score resting orders shrink (cancel+repost, churn-guarded:
1.25x hysteresis, <=25% step/run, 24h cooldown, <=6 resizes/run, venue-min floor) to feed
higher-score candidates IN THE SAME TICK; phase "full" additionally scales high-score restings up
with leftover idle capital. PHASE: shadow (score+log only) -> divest -> full; accelerate = flip the
one-line PHASE constant on owner word. Scores+components+actions journal to out/order_scores.jsonl
(calibration dataset for the fill model, S1 pattern). Eligibility gates, deploy-order doctrine,
R2, tail/crypto caps and TG discipline are UNCHANGED — the rebalancer layers onto ruled doctrine.

hygiene_runs.db telemetry (owner ruling 2026-12-28 ~22:5xZ; doctrine §12): every run persists its
full decision-time record — lifecycle row (stale 'running' = crash detector), per-order evaluations
with the complete score decomposition, passed candidates PLUS a bounded near-miss sample (velocity-
ranked, cap 200/tier/run) with named kill dimensions, resize actions including guard-skips,
idle-opportunity events, verbatim notes, API counters and phase timings. Nightly annotator
(grade_hygiene_runs.py) attaches outcomes afterward. Telemetry is fail-safe: any DB error
discloses in-log and the money path continues; DB writes never gate trading.
Cancel authority covers the whole wallet (owner-ruled 2026-12-26); every cancel names its
actor in the Telegram so cross-session attribution stays visible.
"""
import json, sys, os, re, time, math, datetime, urllib.request, urllib.parse
sys.path.insert(0, "/home/hermes/.local/lib/python3.12/site-packages")
import importlib.util
HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("rp", os.path.join(HERE, "rewards_pilot.py"))
rp = importlib.util.module_from_spec(spec); spec.loader.exec_module(rp)
from py_clob_client_v2.clob_types import BalanceAllowanceParams, AssetType

UA = {"User-Agent": "Mozilla/5.0"}
G = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"

# ---- hygiene_runs.db telemetry infrastructure (owner ruling 2026-12-28 ~22:5xZ; doctrine §12) ----
# Defined at the very top so every call site can reference them regardless of definition order;
# the DB bootstrap itself lives after note() (where failures can be disclosed in-log).
# A stale status='running' row in hygiene_runs.db IS the crash detector.
T_START = time.monotonic()
MARKS = {}


def mark(name):
    MARKS[name] = int((time.monotonic() - T_START) * 1000)


CTR = {"gamma_calls": 0, "book_probes": 0, "trade_probes": 0, "other_http": 0,
       "http_errors": 0, "place_attempts": 0, "place_failures": 0, "cancel_batches": 0}
NEAR_MISS_CAP = 200     # owner ruling 2026-12-28: bounded near-miss sample per tier per run
HDB = None              # hygiene_db module (None = telemetry OFF this run — fail-safe degraded mode)
DB_CONN = None
RUN_ID = None
TOK_EVAL_ROW = {}       # tok -> order_evaluations.rowid (cancel-test insert, §3b enrich, resize update)
CAND_ROWS = {}          # (tier, tok) -> candidate_evaluations.rowid (score/outcome enrichment)
_HUNT_REJECTS = []      # gate-rejected markets collected by hunt(); velocity-ranked, capped at insert
PLACED_USD = [0.0]      # deployed-dollar accumulator (live placements only) for the run summary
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

# ================= Value-weighted rebalancer (owner ruling 2026-12-28 ~22:0xZ; question-tool spec session) ====
# Ordinal allocation score per resting BUY order AND per hunt candidate:
#   score = P(fill-before-resolution) x DF x forward-edge %/day     (ranking-only; no $ semantics)
# Divest-to-feed: a resting order scoring HYST x below a candidate shrinks (cancel+repost smaller,
# same px) so the candidate deploys in the SAME tick; phase "full" also scales high-score restings
# UP with leftover idle capital above RELAX_RESERVE. No amend endpoint exists in py_clob_client_v2
# (verified 2026-12-28: create/post/cancel only) — every resize burns queue position, hence guards:
# STEP per run, per-order cooldown, MAX_RESIZES per run, venue orderMinSize floor, non-crossing repost.
# DF = min(DF_family, DF_beta): family = self-excluded wallet-wide exposure of this leg's driver x
# direction bucket vs its scenario cap (20% generic / 10% spike-side — deploy()'s own caps reused as
# the correlation yardstick); crypto-beta overlay pools ALL crypto legs into one shared factor vs
# BETA_CAP x TV (owner-ruled 25%; stacks under, never replaces, the per-market 5% crypto cap).
# P(fill) = transparent heuristic v1 (top-of-book decay, flow tiers, time factor), logged per run
# WITH outcomes for later calibration — measure first, tune second (S1 pattern; §4 pre-registration).
PHASE = "shadow"          # "shadow" = score+log only | "divest" = + shrink-to-feed | "full" = + merit scale-ups.
                          # ACCELERATE path (owner reserved 2026-12-28): flip this ONE line on owner
                          # word, dated comment here — no redesign needed. Do not flip unilaterally.
BETA_CAP = 0.25           # crypto-wide aggregate exposure ceiling (fraction of total value) for DF_beta
HYST = 1.25               # act only when score_target >= HYST x score_source (relative hysteresis)
STEP = 0.25               # max fraction of remaining size moved per resize (up or down)
RESIZE_COOLDOWN_S = 24 * 3600
MAX_RESIZES = 6           # total resizes (shrinks + scale-ups) per run
SCORES_FILE = os.path.join(HERE, "out", "order_scores.jsonl")   # repo-root-relative (ENTRY_CELLS audit pattern)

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
    try:   # API-effort counters for the run-telemetry DB (classification is best-effort by URL)
        _host = urllib.parse.urlparse(url).hostname or ""
        if "/book" in url:
            CTR["book_probes"] += 1
        elif "data-api.polymarket.com" in _host:
            CTR["trade_probes"] += 1
        elif "gamma-api.polymarket.com" in _host:
            CTR["gamma_calls"] += 1
        else:
            CTR["other_http"] += 1
    except Exception:
        pass
    try:
        r = urllib.request.Request(url, headers=UA)
        return json.load(urllib.request.urlopen(r, timeout=40))
    except Exception:
        CTR["http_errors"] += 1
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

# ---- value-weighted rebalancer pure cores (hermetic unit suite: tests/test_value_weighted_rebalancer.py) ----
def _is_crypto_q(q, t=""):
    """Crypto membership for the DF_beta overlay: asset regex on the question, or a BTC*/ETH*
    driver tail, or the CRYPTALT scenario family. Used for positions, orders and candidates alike."""
    return bool(CRYPTO_MARKET_RX.search(str(q))) or str(t).startswith(("BTC", "ETH")) or t == "CRYPTALT"


def fill_prob(gap_c, flow_n, hrs, at_top=False):
    """P(full fill before resolution) — heuristic v1 (owner ruling 2026-12-28: 'heuristic now +
    log for calibration'). gap_c = (best_bid - our_px) in cents; <=0 means we ARE the touch.
    Returns (p, components) — components ride to out/order_scores.jsonl for calibration."""
    top = 1.0 if (at_top or gap_c <= 0.0) else max(0.05, math.exp(-gap_c / 1.5))
    flw = 0.35 if flow_n <= 0 else (0.7 if flow_n == 1 else 1.0)
    tm = 1.0 if hrs is None else min(1.0, max(0.4, hrs / 48.0))
    return round(min(0.99, max(0.01, top * flw * tm)), 4), {"top": round(top, 3), "flow": flw, "time": round(tm, 3)}


def bucket_cap(bucket, total_val):
    """Scenario-cap denominator for DF_family: spike-side buckets 10% of TV (R15), everything else
    the generic 20% — deploy()'s own enforced caps, reused as the correlation yardstick."""
    return (0.10 if str(bucket).endswith("-spike") else 0.20) * total_val


def df_from_others(others_cost, cap_usd):
    """Clamped [0,1] diversifying factor from SELF-EXCLUDED exposure vs cap: 1 = independent fate,
    0 = exposure saturated the cap. Scales with portfolio exposure to the event by construction."""
    if cap_usd <= 0:
        return 0.0
    return round(min(1.0, max(0.0, 1.0 - others_cost / cap_usd)), 4)


def score_of(p, df, edge_pct_day):
    return round(p * df * max(0.0, edge_pct_day), 4)


def pick_divest_source(rest_scores, cand_score, exclude=frozenset(), cooldown_ok=None, now=None):
    """Lowest-score eligible resting order fundable for a candidate under the HYST relative
    margin. Pure selection core (guards injectable for tests); returns token id or None."""
    pairs = []
    for tok, v in rest_scores.items():
        if tok in exclude or not v.get("eligible"):
            continue
        if cooldown_ok is not None and not cooldown_ok(tok, now):
            continue
        if v["score"] * HYST <= cand_score:
            pairs.append((v["score"], tok))
    return min(pairs)[1] if pairs else None


def deploy_order(rows):
    """Candidate placement order — deploy()'s doctrine ordering EXTRACTED VERBATIM (owner ruling
    2026-12-25 levers a+b: GPU-tail first, then non-crypto, then crypto; within blocks measured
    cell edge desc, then velocity desc) so divest-to-feed funds candidates in exactly the order
    deploy() will place them. The rebalancer layers onto ruled doctrine, never replaces it."""
    def _nc(r): return not str(r["tail"]).startswith(("BTC", "ETH"))
    _sk = lambda r: (-cell_edge(r), -r["vel"])
    return (sorted([r for r in rows if r["tail"] == "GPU"], key=_sk)
            + sorted([r for r in rows if _nc(r) and r["tail"] != "GPU"], key=_sk)
            + sorted([r for r in rows if not _nc(r)], key=_sk))


_CID_CACHE = {}
def cid_meta(cid):
    """Gamma market metadata cache per condition id (slug/question/token->outcome/min-size/
    conditionId/endDate). One fetch per cid across attribution, scoring and resizes."""
    if cid in _CID_CACHE:
        return _CID_CACHE[cid]
    g = jget(f"{G}/markets", {"condition_ids": cid})
    m = (g[0] if isinstance(g, list) and g else {}) or {}
    try:
        outs = json.loads(m.get("outcomes") or "[]"); toks = json.loads(m.get("clobTokenIds") or "[]")
    except Exception:
        outs, toks = [], []
    rec = {"slug": str(m.get("slug") or ""), "q": str(m.get("question") or ""),
           "t2o": {str(k): str(v) for k, v in zip(toks, outs)},
           "omin": float(m.get("orderMinSize") or 5),
           "cond": str(m.get("conditionId") or cid), "end": str(m.get("endDate") or "")}
    _CID_CACHE[cid] = rec
    time.sleep(0.1)
    return rec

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
NOTE_TS = []


def note(msg):
    log.append(msg)
    NOTE_TS.append(datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    print(msg, flush=True)


# ---- hygiene_runs.db bootstrap (owner ruling 2026-12-28 ~22:5xZ; doctrine §12 "Telemetry & efficiency DB") ----
# Purpose: measure hygiene-run EFFICIENCY (capital drag, queue-burn ROI, cancel precision, gate
# yield, placement quality by cohort, ops health, idle opportunity cost) and improve it. Rules
# encoded in hygiene_db.py: telemetry NEVER imperils execution (writers fail-safe, call sites
# guard on RUN_ID); decision-time snapshots are the source of truth (history APIs are capped/
# coarsened/pinned — see skill §3/§5); stale status='running' rows detect crashed ticks.
try:
    _hdb_spec = importlib.util.spec_from_file_location("hdb", os.path.join(HERE, "hygiene_db.py"))
    HDB = importlib.util.module_from_spec(_hdb_spec)
    _hdb_spec.loader.exec_module(HDB)
    DB_CONN = HDB.connect()
    if DB_CONN:
        RUN_ID = HDB.run_begin(DB_CONN, started_at=NOW.strftime("%Y-%m-%dT%H:%M:%SZ"), phase=PHASE,
                               dry_run=DRY, argv=sys.argv[1:],
                               guards={"PHASE": PHASE, "HYST": HYST, "STEP": STEP,
                                       "RESIZE_COOLDOWN_S": RESIZE_COOLDOWN_S, "MAX_RESIZES": MAX_RESIZES,
                                       "BETA_CAP": BETA_CAP, "CUSHION": CUSHION, "RELAX_RESERVE": RELAX_RESERVE,
                                       "MIN_CLIP": MIN_CLIP, "VEL_NORMAL": VEL_NORMAL, "VEL_RELAXED": VEL_RELAXED,
                                       "CRYPTO_MARKET_CAP": CRYPTO_MARKET_CAP, "NEAR_MISS_CAP": NEAR_MISS_CAP})
except Exception as _dbe:
    HDB = None; DB_CONN = None; RUN_ID = None
    try:
        note(f"[db] bootstrap failed — telemetry off this run: {str(_dbe)[:90]}")
    except Exception:
        pass
mark("bootstrap_done")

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
    # hygiene_runs.db: record EVERY evaluated order as a decision-time snapshot (the source of
    # truth — price history can't reconstruct it later). Score fields stay NULL here; §3b enriches
    # surviving rows, cancel/resize actions update them afterwards. Disclosure: dark-book orders
    # (no bids) were skipped above BEFORE this point and are invisible here — they are not
    # tradeable quotes anyway (skill §4: one-sided books fail closed).
    if RUN_ID and HDB:
        try:
            _ba_c = min((float(x["price"]) for x in b.get("asks", []) or []), default=None)
            TOK_EVAL_ROW[tok] = HDB.add_order_eval(DB_CONN, RUN_ID, {
                "captured_at": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"), "tok": tok, "condition_id": cid,
                "market_slug": str(d.get("slug") or "") or None,
                "question": str(d.get("question") or label)[:90], "side": side, "px": px,
                "rem_shares": round(rem, 1), "remaining_cost_usdc": round(rem * px, 2),
                "best_bid": bb, "best_ask": _ba_c, "gap_cents": round((bb - px) * 100, 1),
                "flow_20": flow, "hours_to_res": round(hrs, 1) if hrs is not None else None,
                "book_dark": 0, "venue_min_size": float(d.get("orderMinSize") or 5),
                "action": "sell_scan_only" if side == "SELL" else None})
        except Exception as _dbe2:
            note(f"[db] order-eval record failed ({tok[:12]}): {str(_dbe2)[:60]}")
    if side == "SELL":
        note(f"[order-sell] {label[:40]:40s} px {px} bid {bb} flow {flow}/20 hrs {hrs if hrs is not None else '?'} (wallet-owned, scan-only)")
        continue
    if tok in WICK_TOKENS:
        # trigger incident: 19:25Z tick cancelled the SpaceX-IPO wick clip ($49.96) on a
        # converged zero-flow book — mechanical test cannot distinguish dead carry from a
        # deliberately parked panic bid. Owner ruling: exempt. Panic fills generate flow,
        # which independently protects live wick orders from this test anyway.
        note(f"[wick-exempt] {label[:44]:44s} px {px} bid {bb} gap {(bb - px) * 100:.1f}c — sleeve-parked bid, exempt from cancel test (owner ruling 2026-12-26)")
        if RUN_ID and HDB and tok in TOK_EVAL_ROW:
            HDB.update_order_eval(DB_CONN, TOK_EVAL_ROW[tok], {"action": "wick_exempt"})
        continue
    gap = bb - px
    converged = bb >= 0.99
    short = hrs is not None and hrs <= 24
    note(f"[order] {label[:44]:44s} px {px} bid {bb} gap {gap*100:.1f}c flow {flow}/20 hrs {hrs if hrs is not None else '?'}")
    if gap >= 0.02 and flow == 0 and (short or converged):
        note(f"  -> CANCEL TEST TRIGGERED (gap>=2c, no flow, {'short' if short else 'converged'})")
        cancels.append((o["id"], tok, label, rem * px))
if cancels and not DRY:
    CTR["cancel_batches"] += 1
    c.cancel_orders([x[0] for x in cancels]); time.sleep(2)
    rp.telegram("🧹 Order-hygiene cron: cancelled " + "; ".join(f"{l[:34]} (${v:.2f})" for _, _, l, v in cancels)
                + f" — fill probability too low (gap>=2c, zero flow, short/converged). Redeploying the pool. {cash_line()}")
elif cancels:
    note(f"[dry-run] would cancel {len(cancels)} order(s): " + "; ".join(l[:34] for _, _, l, _ in cancels))
if cancels and RUN_ID and HDB:   # hygiene_runs.db: close the loop on every cancelled/would-cancel row
    for _cx, _ctok, _clab, _cval in cancels:
        if _ctok in TOK_EVAL_ROW:
            HDB.update_order_eval(DB_CONN, TOK_EVAL_ROW[_ctok], {
                "action": "would_cancel_dry_run" if DRY else "cancelled_by_cancel_test",
                "action_detail": f"${_cval:,.2f} released"})
# rebuild tracked to resting-only
if not DRY:
    rest = {str(o.get("asset_id")) for o in c.get_open_orders()}
    tracked = {k: v for k, v in tracked.items() if k in rest}
    json.dump(tracked, open(TRACKED, "w"), indent=1)
mark("cancel_phase_done")

# ---------------------------------------------------------------- 2. cash state
raw = int(c.get_balance_allowance(BalanceAllowanceParams(asset_type=AssetType.COLLATERAL))["balance"]) / 1e6
oo2 = c.get_open_orders()
pin = sum((float(o["original_size"]) - float(o.get("size_matched") or 0)) * float(o["price"]) for o in oo2 if o.get("side") == "BUY")
unpinned = raw - pin
note(f"[cash] raw {raw:,.2f} pinned {pin:,.2f} unpinned {unpinned:,.2f}")
mark("cash_done")

# ---------------------------------------------------------------- 3. scenario tails + held markets
pos = (jget("https://data-api.polymarket.com/v2/positions", {"user": "0x2213498A03fdff66450fBBD190c01834798868B5", "limit": 200}) or {}).get("data") or []
tail_cost = {}
order_bucket = {}   # tok -> driver x direction bucket (recorded for the rebalancer's self-excluded DF)
order_cost = {}     # tok -> resting cost contribution to its bucket
order_crypto = {}   # tok -> True when the leg counts toward the crypto-beta overlay
beta_total = 0.0    # crypto-wide aggregate exposure (DF_beta numerator base; owner ruling 2026-12-28)
total_val = raw
held_slugs = set()
spend_by_slug = {}   # slug -> exposure (marked positions + resting cost) for the crypto-cap gate
for x in pos:
    sz = float(x.get("current_size") or 0)
    if sz <= 0.5:
        continue
    t = tail_fam(str(x.get("title") or ""), str(x.get("outcome") or ""))
    _cost_x = float(x.get("entry_cost_usdc") or 0)
    tail_cost[t] = tail_cost.get(t, 0.0) + _cost_x
    if _is_crypto_q(str(x.get("title") or ""), t):
        beta_total += _cost_x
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
    _oc = (float(o["original_size"]) - float(o.get("size_matched") or 0)) * float(o["price"])
    tail_cost[t] = tail_cost.get(t, 0.0) + _oc
    order_bucket[str(tok)] = t
    order_cost[str(tok)] = _oc
    if _is_crypto_q(str(d.get("question") or ""), t):
        order_crypto[str(tok)] = True
        beta_total += _oc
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
_attr_unmapped = 0; _attr_tracked_skip = 0; _attr_added = 0.0
for _o in oo2:
    if _o.get("side") != "BUY":
        continue
    _tok_s = str(_o.get("asset_id"))
    if _tok_s in tracked:
        _attr_tracked_skip += 1
        continue
    _cm = cid_meta(str(_o.get("market") or ""))
    _sl, _q_m, _t2o = _cm["slug"], _cm["q"], _cm["t2o"]
    _rem_px = (float(_o["original_size"]) - float(_o.get("size_matched") or 0)) * float(_o["price"])
    if _sl:
        spend_by_slug[_sl] = spend_by_slug.get(_sl, 0.0) + _rem_px
    _outcome = _t2o.get(_tok_s)
    if _outcome is None or not _q_m:
        _attr_unmapped += 1
        continue
    _t = tail_fam(_q_m, _outcome)
    tail_cost[_t] = tail_cost.get(_t, 0.0) + _rem_px
    order_bucket[_tok_s] = _t
    order_cost[_tok_s] = _rem_px
    if _is_crypto_q(_q_m, _t):
        order_crypto[_tok_s] = True
        beta_total += _rem_px
    _attr_added += _rem_px
note(f"[tails] wallet-wide attribution: +${_attr_added:,.2f} across {len(oo2) - _attr_tracked_skip - _attr_unmapped} resting orders"
     f" (tracked-skipped {_attr_tracked_skip}, unmappable {_attr_unmapped})")
note(f"[beta] crypto-beta overlay exposure ${beta_total:,.2f} vs cap ${BETA_CAP * total_val:,.2f}")
mark("attribution_done")

# ---------------------------------------------------------------- 3b. value-weighted scoring (resting orders)
# Owner ruling 2026-12-28 (doctrine §12): score EVERY resting BUY order — wallet-wide like the
# cancel test; wick-sleeve tokens stay exempt (the owner exemption extends to resizing), SELL side
# remains scan-only. Scores feed divest-to-feed and merit scale-ups under the PHASE gate. Per-order
# cooldowns persist in hygiene_state.json.resize_cd (crash-safe save after each executed resize).
rst = load_state()
resize_cd = dict(rst.get("resize_cd", {}))
resizes_run = [0]
resize_actions = []
resize_journal = []
score_rows = []
rest_scores = {}
_wick_skipped = 0
for o in oo2:
    if o.get("side") != "BUY":
        continue
    tok = str(o.get("asset_id"))
    if tok in WICK_TOKENS:
        _wick_skipped += 1
        continue
    px = float(o["price"]); rem = float(o["original_size"]) - float(o.get("size_matched") or 0)
    if rem <= 0.05:
        continue
    cm = cid_meta(str(o.get("market") or ""))
    b = jget(f"{CLOB}/book", {"token_id": tok}) or {}
    bids = sorted(((float(x["price"]), float(x["size"])) for x in b.get("bids", []) or []), reverse=True)
    asks = sorted(((float(x["price"]), float(x["size"])) for x in b.get("asks", []) or []))
    bb = bids[0][0] if bids else None
    ba = asks[0][0] if asks else None
    bd = bids[0][1] if bids else 0.0
    tr = jget("https://data-api.polymarket.com/v2/trades", {"condition": cm["cond"], "limit": 20})
    rows_t = tr.get("data") if isinstance(tr, dict) else tr
    flow_n = 0
    if isinstance(rows_t, list):
        flow_n = sum(1 for t in rows_t if t.get("side") == "SELL" and float(t.get("price") or 0) <= px + 0.002)
    hrs = None
    try:
        hrs = (datetime.datetime.fromisoformat(cm["end"].replace("Z", "+00:00")) - NOW).total_seconds() / 3600
    except Exception:
        pass
    own_cost = order_cost.get(tok)
    bucket = order_bucket.get(tok) or tail_fam(cm["q"], cm["t2o"].get(tok, ""))
    if own_cost is None:
        own_cost = rem * px
    cry = order_crypto.get(tok, _is_crypto_q(cm["q"], bucket))
    p, comps = fill_prob((bb - px) * 100 if bb is not None else 999.0, flow_n, hrs)
    df_f = df_from_others(max(0.0, tail_cost.get(bucket, 0.0) - own_cost), bucket_cap(bucket, total_val))
    df_b = df_from_others(max(0.0, beta_total - (own_cost if cry else 0.0)), BETA_CAP * total_val) if cry else 1.0
    df = min(df_f, df_b)
    edge = ((1 - px) / px * 100) / (hrs / 24) if (hrs is not None and hrs > 0) else None
    sc = score_of(p, df, edge) if edge is not None else None
    cool_ok = resize_cd.get(tok, 0) + RESIZE_COOLDOWN_S <= time.time()
    label = (tracked.get(tok) or {}).get("label") or cm["q"][:40]
    rest_scores[tok] = {"oid": str(o.get("id") or o.get("orderId") or ""), "px": px, "rem": round(rem, 1),
                        "own_cost": own_cost, "bucket": bucket, "crypto": cry, "slug": cm["slug"],
                        "omin": cm["omin"], "label": label, "q": cm["q"][:56], "bb": bb, "ba": ba, "bd": bd,
                        "hrs": hrs, "p": p, "df": df, "df_f": df_f, "df_b": df_b, "edge": edge, "score": sc,
                        "eligible": bool(sc is not None and cool_ok)}
    if RUN_ID and HDB and tok in TOK_EVAL_ROW:   # enrich the cancel-test snapshot with the full decomposition
        HDB.update_order_eval(DB_CONN, TOK_EVAL_ROW[tok], {
            "p_fill": p, "top_factor": comps["top"], "flow_factor": comps["flow"], "time_factor": comps["time"],
            "df_family": df_f, "df_beta": df_b, "df": df,
            "edge_per_day": round(edge, 3) if edge is not None else None, "score": sc,
            "eligible": 1 if (sc is not None and cool_ok) else 0, "cooldown_blocked": 0 if cool_ok else 1,
            "tail_bucket": bucket, "crypto": 1 if cry else 0, "action": "none"})
    score_rows.append({"ts": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"), "kind": "order", "tok": tok,
                       "q": cm["q"][:56], "px": px, "rem": round(rem, 1), "p": p,
                       "top": comps["top"], "flow": comps["flow"], "time": comps["time"],
                       "df_family": df_f, "df_beta": df_b, "df": df,
                       "edge_per_day": round(edge, 3) if edge is not None else None, "score": sc,
                       "bucket": bucket, "crypto": cry, "hrs": round(hrs, 1) if hrs is not None else None,
                       "action": "none"})
    note(f"[score:order] {label[:38]:38s} p={p:.2f} df={df:.2f} (fam {df_f:.2f}/beta {df_b:.2f}) "
         f"edge={'n/a' if edge is None else format(edge, '.2f') + '%/d'}"
         f" score={'n/a' if sc is None else format(sc, '.3f')}" + ("" if cool_ok else " [cooldown]"))
if _wick_skipped:
    note(f"[scores] {_wick_skipped} wick-sleeve order(s) exempt from scoring/resizing (owner exemption)")
note(f"[scores] {len(rest_scores)} resting order(s) scored; PHASE={PHASE}"
     + (" — SHADOW: scoring+logging only, no resize actions" if PHASE == "shadow" else ""))
mark("scoring_done")

# ---------------------------------------------------------------- 4. hunt
def hunt(vel_floor, hrs_lo=12.0, hrs_hi=96.0):
    rows = []
    _HUNT_REJECTS.clear()   # telemetry: fresh reject collection per hunt call (owner ruling 2026-12-28)

    def _rej(d):            # soft memory cap; insert-time velocity ranking + cap live in hygiene_db.add_near_misses
        if len(_HUNT_REJECTS) < 5000:
            _HUNT_REJECTS.append(d)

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
                _rej({"q": q[:56], "slug": m.get("slug"), "cond": str(m.get("conditionId") or ""),
                      "hrs": round(hrs, 1), "dims": ["horizon_window"]})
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
                    _rej({"q": q[:56], "slug": m.get("slug"), "out": out, "tok": tok,
                          "cond": str(m.get("conditionId") or ""), "hrs": round(hrs, 1), "vol_24h": vol,
                          "bb": bids[0][0] if bids else None, "dims": ["one_sided_book"]})
                    continue
                bb, bd = bids[0]; ba = asks[0][0]
                _hf_h = horizon_floor(hrs)
                if not (_hf_h <= bb <= 0.98):   # S1/A1 horizon-aware floors (was flat 0.90; lineage: 2026-12-25 band floor, 2026-12-27 calibrated floors, doctrine §11)
                    _tot_r = (1 - bb) / bb * 100
                    _rej({"q": q[:56], "slug": m.get("slug"), "out": out, "tok": tok,
                          "cond": str(m.get("conditionId") or ""), "bb": bb, "bd": bd, "ba": ba,
                          "spr": round(ba - bb, 4), "tot_pct": round(_tot_r, 2),
                          "vel_per_day": round(_tot_r / (hrs / 24), 2) if hrs > 0 else None,
                          "hrs": round(hrs, 1), "vol_24h": vol,
                          "dims": ["band_floor" if bb < _hf_h else "band_ceiling"]})
                    continue
                tot = (1 - bb) / bb * 100; vel = tot / (hrs / 24); spr = ba - bb
                if vel < vel_floor:
                    _rej({"q": q[:56], "slug": m.get("slug"), "out": out, "tok": tok,
                          "cond": str(m.get("conditionId") or ""), "bb": bb, "bd": bd, "ba": ba,
                          "spr": round(spr, 4), "tot_pct": round(tot, 2), "vel_per_day": round(vel, 2),
                          "hrs": round(hrs, 1), "vol_24h": vol, "dims": ["vel_floor"]})
                    continue
                # 2026-12-25 one-shot waiver run (owner ruling 'admit all three'): vol gate
                # briefly 2.5k/1.5k admitted the XRP/SOL/Saičić legs; thresholds restored same day.
                # tot cap 5.0→11.0 raised in tandem with the 0.90 floor (owner 2026-12-25):
                # the return at the 0.90 entry IS ~11.1%; without the tandem raise the widened
                # floor would be a no-op (tot<=5 binds cost >= 0.952 regardless). §4 gate 2.
                _bdim = []
                if not (1.5 <= tot <= 11.0): _bdim.append("tot_range")
                if not (bd >= (40 if crypto else 100)): _bdim.append("depth")
                if not (spr <= 0.02): _bdim.append("spread")
                if not (vol >= (20000 if crypto else 3000)): _bdim.append("vol24h")
                if _bdim:
                    _rej({"q": q[:56], "slug": m.get("slug"), "out": out, "tok": tok,
                          "cond": str(m.get("conditionId") or ""), "bb": bb, "bd": bd, "ba": ba,
                          "spr": round(spr, 4), "tot_pct": round(tot, 2), "vel_per_day": round(vel, 2),
                          "hrs": round(hrs, 1), "vol_24h": vol, "dims": _bdim})
                    continue
                rows.append(dict(q=q[:56], slug=m.get("slug"), out=out, tok=tok, bb=bb, bd=bd,
                                 tot=round(tot, 2), hrs=round(hrs, 1), vel=round(vel, 2), tail=tail_fam(q, out),
                                 crypto=crypto_asset, cond=str(m.get("conditionId") or "")))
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
    # S1/A2 + owner ruling 2026-12-28: ordering extracted VERBATIM to deploy_order() so
    # divest-to-feed funds candidates in exactly the order deploy() places them.
    rows = deploy_order(rows)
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
                _cand_outcome(tag, r, "cap_room_crypto5pct")
                continue
            room = min(room, _ccap - _spent)
        if room < MIN_CLIP:
            note(f"[skip {tag}] {r['q'][:44]} — tail cap ({t} at {tail_cost.get(t,0.0):.0f}, room {room:.0f})")
            _cand_outcome(tag, r, "cap_room_tail")
            continue
        clip = min(clip, room)  # shrink clip to fit under the scenario cap rather than skipping
        # R2 re-verification at place time
        b = jget(f"{CLOB}/book", {"token_id": r["tok"]}) or {}
        bids = sorted(((float(x["price"]), float(x["size"])) for x in b.get("bids", []) or []), reverse=True)
        asks = sorted(((float(x["price"]), float(x["size"])) for x in b.get("asks", []) or []))
        if not bids or not asks:
            _cand_outcome(tag, r, "r2_one_sided_book")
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
            _cand_outcome(tag, r, "r2_degraded:" + ",".join(_fails)[:160])
            continue
        if any(str(o.get("asset_id")) == str(r["tok"]) for o in c.get_open_orders()):
            note(f"[skip {tag}] {r['q'][:44]} — already resting")
            _cand_outcome(tag, r, "already_resting")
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
            _cand_outcome(tag, r, "zero_size_clip")
            continue
        if DRY:
            note(f"[dry-run {tag}] would place {r['q'][:48]} {shares} sh @ {bb} (${clip:.2f}, {vel:.2f}%/d)")
            placed.append((r["q"], shares, bb, vel, clip)); budget -= clip
            _cand_outcome(tag, r, "dry_would_place", {"shares": shares, "px": bb, "clip_usd": round(clip, 2)})
            continue
        CTR["place_attempts"] += 1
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
            PLACED_USD[0] += clip
            _cand_outcome(tag, r, "placed", {"oid": str(oid)[:24], "shares": shares, "px": bb,
                                             "clip_usd": round(clip, 2), "verdict": _verdict.split(" ")[0]})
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
        else:
            CTR["place_failures"] += 1
            _cand_outcome(tag, r, "place_failed_no_oid")
            note(f"[skip {tag}] {r['q'][:44]} — venue returned no order id (rp.place printed the error)")
        time.sleep(0.5)
    return placed

# ---------------------------------------------------------------- value-weighted rebalancer actions
def score_candidates(rows, tag):
    """Attach P(fill)/DF/score to hunt candidates (owner ruling 2026-12-28). A candidate is a
    hypothetical maker post AT the current bid -> top-of-book factor = 1; flow probed live from
    the last 20 prints; DF uses FULL bucket/beta exposure (none of this leg is held yet)."""
    for r in rows:
        tok = str(r["tok"])
        b = jget(f"{CLOB}/book", {"token_id": tok}) or {}
        bids = sorted(((float(x["price"]), float(x["size"])) for x in b.get("bids", []) or []), reverse=True)
        bb = bids[0][0] if bids else r.get("bb")
        tr = jget("https://data-api.polymarket.com/v2/trades", {"condition": r.get("cond", ""), "limit": 20})
        rows_t = tr.get("data") if isinstance(tr, dict) else tr
        flow_n = 0
        if isinstance(rows_t, list):
            flow_n = sum(1 for t in rows_t if t.get("side") == "SELL" and float(t.get("price") or 0) <= (bb or 0) + 0.002)
        p, comps = fill_prob(0.0, flow_n, r.get("hrs"), at_top=True)
        bucket = r["tail"]
        df_f = df_from_others(tail_cost.get(bucket, 0.0), bucket_cap(bucket, total_val))
        cry = bool(r.get("crypto")) or _is_crypto_q(r["q"], bucket)
        df_b = df_from_others(beta_total, BETA_CAP * total_val) if cry else 1.0
        df = min(df_f, df_b)
        r["p"], r["df"], r["df_f"], r["df_b"] = p, df, df_f, df_b
        r["score"] = score_of(p, df, r["vel"])
        _cr = CAND_ROWS.get((tag, tok))
        if _cr and RUN_ID and HDB:   # hygiene_runs.db enrichment
            HDB.update_candidate_eval(DB_CONN, _cr, {"p_fill": p, "df_family": df_f, "df_beta": df_b,
                                                     "df": df, "score": r["score"]})
        score_rows.append({"ts": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"), "kind": "candidate", "tier": tag,
                           "tok": tok, "q": r["q"], "px": bb, "p": p, "top": comps["top"],
                           "flow": comps["flow"], "time": comps["time"], "df_family": df_f,
                           "df_beta": df_b, "df": df, "edge_per_day": r["vel"], "score": r["score"],
                           "bucket": bucket, "crypto": cry, "hrs": r.get("hrs"), "action": "hunt"})
        time.sleep(0.1)
    return rows


def execute_resize(tok, new_rem, action, cand_q=""):
    """Cancel+repost ONE resting order at the SAME price with a new remaining size (no amend
    API exists — verified 2026-12-28; queue position is burned, guards limit frequency).
    Bookkeeping updates tail_cost / beta_total / spend_by_slug by the delta so later DF math
    and deploy()'s cap checks see post-resize reality. Returns (ok, released_usd_signed):
    positive = cash freed (shrink / order gone), negative = cash consumed (scale-up).
    FAIL-SAFE DISCLOSURE: if the cancel lands but the repost fails, the order is GONE and its
    full cost counts as released — noted loudly here and journaled for manual review."""
    global beta_total
    v = rest_scores[tok]
    old_rem = v["rem"]
    old_cost = v["own_cost"]
    new_rem = max(0.0, round(float(new_rem), 1))
    new_cost = new_rem * v["px"]
    try:
        c.cancel_orders([v["oid"]])
    except Exception as e:
        note(f"[resize-FAIL] cancel errored tok {tok[:16]} ({v['label'][:30]}): {str(e)[:70]}")
        if RUN_ID and HDB:
            HDB.add_resize(DB_CONN, RUN_ID, {"ts": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"), "tok": tok,
                                             "label": v["label"], "action": action, "old_rem": old_rem,
                                             "px": v["px"], "released_usdc": 0.0, "cand_q": cand_q[:56],
                                             "verdict": "CANCEL-ERROR"})
        return False, 0.0
    time.sleep(1.0)
    oid2 = rp.place(c, tok, "BUY", v["px"], new_rem)
    released = old_cost - new_cost
    if oid2:
        v["rem"] = new_rem; v["own_cost"] = new_cost; v["oid"] = str(oid2)
        tail_cost[v["bucket"]] = max(0.0, tail_cost.get(v["bucket"], 0.0) - released)
        if v["crypto"]:
            beta_total -= released
        if v["slug"]:
            spend_by_slug[v["slug"]] = max(0.0, spend_by_slug.get(v["slug"], 0.0) - released)
        resize_cd[tok] = time.time()
        rst["resize_cd"] = resize_cd
        save_state(rst)                       # crash-safe persistence (house pattern)
        resizes_run[0] += 1
        resize_journal.append({"ts": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"), "kind": "resize", "action": action,
                               "tok": tok, "label": v["label"], "px": v["px"], "old_rem": old_rem,
                               "new_rem": new_rem, "released": round(released, 2), "cand": cand_q[:56],
                               "verdict": "REPOSTED"})
        if RUN_ID and HDB:
            HDB.add_resize(DB_CONN, RUN_ID, {"ts": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"), "tok": tok,
                                             "label": v["label"], "action": action, "old_rem": old_rem,
                                             "new_rem": new_rem, "px": v["px"],
                                             "released_usdc": round(released, 2), "cand_q": cand_q[:56],
                                             "verdict": "REPOSTED"})
            if tok in TOK_EVAL_ROW:
                HDB.update_order_eval(DB_CONN, TOK_EVAL_ROW[tok], {
                    "action": "shrunk" if action == "shrink" else "scaled",
                    "rem_shares": new_rem, "remaining_cost_usdc": round(new_cost, 2),
                    "action_detail": (f"fed '{cand_q[:30]}'" if cand_q else "")})
        return True, released
    note(f"[resize-FAIL] {v['label'][:38]} CANCELLED but repost FAILED (crossing/rejected/stale) — "
         f"order gone, ${released:,.2f} released to cash; reconcile via next tick's venue scan")
    v["rem"] = 0.0; v["own_cost"] = 0.0; v["eligible"] = False
    tail_cost[v["bucket"]] = max(0.0, tail_cost.get(v["bucket"], 0.0) - old_cost)
    if v["crypto"]:
        beta_total -= old_cost
    if v["slug"]:
        spend_by_slug[v["slug"]] = max(0.0, spend_by_slug.get(v["slug"], 0.0) - old_cost)
    resize_cd[tok] = time.time()
    rst["resize_cd"] = resize_cd
    save_state(rst)
    resizes_run[0] += 1
    resize_journal.append({"ts": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"), "kind": "resize", "action": action,
                           "tok": tok, "label": v["label"], "px": v["px"], "old_rem": old_rem,
                           "new_rem": new_rem, "released": round(old_cost, 2), "cand": cand_q[:56],
                           "verdict": "GONE-REPOST-FAILED"})
    if RUN_ID and HDB:
        HDB.add_resize(DB_CONN, RUN_ID, {"ts": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"), "tok": tok,
                                         "label": v["label"], "action": action, "old_rem": old_rem,
                                         "px": v["px"], "released_usdc": round(old_cost, 2),
                                         "cand_q": cand_q[:56], "verdict": "GONE-REPOST-FAILED"})
        if tok in TOK_EVAL_ROW:
            HDB.update_order_eval(DB_CONN, TOK_EVAL_ROW[tok],
                                  {"action": "gone_repost_failed", "rem_shares": 0.0, "remaining_cost_usdc": 0.0})
    return True, old_cost                     # money IS free despite the failed post — disclose, don't hide


def divest_to_feed(rows):
    """Shrink the lowest-score eligible resting orders to fund higher-score candidates THIS tick
    (owner ruling 2026-12-28). Candidates are consumed in deploy_order() — exactly the order
    deploy() places them. Per-candidate need approximates deploy()'s PRE-ROOM clip (zone nominal
    capped by 40%-of-book-notional); deploy() re-verifies everything at place time, so the
    approximation only affects how much cash is freed, never what may deploy. Terminates: every
    iteration either increments resizes_run (bounded by MAX_RESIZES) or marks one source
    ineligible (bounded by len(rest_scores)). Returns USD freed."""
    freed_total = 0.0
    acted = set()
    for cand in deploy_order(rows):
        cs = cand.get("score")
        if cs is None or resizes_run[0] >= MAX_RESIZES:
            continue
        nominal = 200.0 if (cand.get("bb") or 0) >= 0.95 else 100.0
        need = min(nominal, 0.40 * (cand.get("bd") or 0) * (cand.get("bb") or 0))
        got = 0.0
        while got < need and resizes_run[0] < MAX_RESIZES:
            src_tok = pick_divest_source(rest_scores, cs, exclude=acted,
                                         cooldown_ok=lambda tk, nw: resize_cd.get(tk, 0) + RESIZE_COOLDOWN_S <= nw,
                                         now=time.time())
            if not src_tok:
                break
            v = rest_scores[src_tok]
            src_score = v.get("score")
            step_sh = round(v["rem"] * STEP, 1)
            tgt = round(v["rem"] - step_sh, 1)
            if step_sh < 0.1 or tgt < v["omin"]:
                v["eligible"] = False     # cannot shrink validly — leave untouched (fail-safe to status quo)
                note(f"[resize-skip] {v['label'][:38]} — {STEP:.0%} step would breach venue min_order_size ({v['omin']} sh)")
                if RUN_ID and HDB:
                    HDB.add_resize(DB_CONN, RUN_ID, {"ts": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"), "tok": src_tok,
                                                     "label": v["label"], "action": "skip_min_size",
                                                     "old_rem": v["rem"], "px": v["px"], "released_usdc": 0.0,
                                                     "cand_q": cand["q"][:56], "verdict": "SKIPPED-LEFT-UNTOUCHED",
                                                     "detail": f"step target {tgt} < venue min {v['omin']} sh"})
                continue
            if v.get("ba") is not None and v["px"] >= v["ba"]:
                v["eligible"] = False     # crossed book — a repost would cross; defer to next tick
                note(f"[resize-skip] {v['label'][:38]} — px at/above ask; repost deferred (would cross)")
                if RUN_ID and HDB:
                    HDB.add_resize(DB_CONN, RUN_ID, {"ts": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"), "tok": src_tok,
                                                     "label": v["label"], "action": "skip_crossed_book",
                                                     "old_rem": v["rem"], "px": v["px"], "released_usdc": 0.0,
                                                     "cand_q": cand["q"][:56], "verdict": "SKIPPED-DEFERRED",
                                                     "detail": f"px {v['px']} >= ask {v.get('ba')}"})
                continue
            if DRY:
                sim = step_sh * v["px"]
                freed_total += sim; got += sim
                acted.add(src_tok)
                resizes_run[0] += 1
                resize_journal.append({"ts": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"), "kind": "resize", "action": "shrink",
                                       "tok": src_tok, "label": v["label"], "px": v["px"], "old_rem": v["rem"],
                                       "new_rem": tgt, "released": round(sim, 2), "cand": cand["q"][:56],
                                       "verdict": "DRY-RUN-SIMULATED"})
                if RUN_ID and HDB:
                    HDB.add_resize(DB_CONN, RUN_ID, {"ts": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"), "tok": src_tok,
                                                     "label": v["label"], "action": "shrink", "old_rem": v["rem"],
                                                     "new_rem": tgt, "px": v["px"], "released_usdc": round(sim, 2),
                                                     "cand_q": cand["q"][:56], "verdict": "DRY-RUN-SIMULATED"})
                note(f"[dry-run] would shrink {v['label'][:34]} {v['rem']:.1f}->{tgt:.1f} sh (${sim:,.2f}) "
                     f"feeding '{cand['q'][:30]}' (cand {cs:.3f} vs src {src_score:.3f})")
                continue
            ok, released = execute_resize(src_tok, tgt, "shrink", cand_q=cand["q"])
            acted.add(src_tok)
            if ok and released > 0:
                freed_total += released
                got += released
                resize_actions.append(f"{v['label'][:26]} shrunk -${released:,.2f} feeding '{cand['q'][:30]}'")
                note(f"[resize:shrink] {v['label'][:38]} -> {tgt:.1f} sh (${released:,.2f} freed) "
                     f"feeding '{cand['q'][:34]}' (cand {cs:.3f} vs src {src_score:.3f}, margin {HYST}x)")
            elif not ok:
                note(f"[resize-skip] {v['label'][:38]} — cancel errored; untouched")
    return freed_total

def _persist_candidates(rows, tag):
    """hygiene_runs.db: persist passed-gate candidates (rowids enable score/outcome enrichment)
    + the bounded near-miss sample (owner ruling 2026-12-28: velocity-ranked, cap per tier/run).
    Fail-safe: any DB error discloses in-log; the money path never gates on telemetry."""
    mark(f"hunt_{tag}_done")
    if not (RUN_ID and HDB):
        return
    try:
        _ts = NOW.strftime("%Y-%m-%dT%H:%M:%SZ")
        for r in rows:
            _rc = HDB.add_candidate_eval(DB_CONN, RUN_ID, {
                "tier": tag, "captured_at": _ts, "status": "passed_gates",
                "question": r["q"], "market_slug": r.get("slug"), "tok": str(r["tok"]),
                "outcome": r.get("out"), "condition_id": r.get("cond"), "best_bid": r.get("bb"),
                "depth_at_bid": r.get("bd"), "tot_pct": r.get("tot"), "vel_per_day": r.get("vel"),
                "hours_to_res": r.get("hrs")})
            if _rc:
                CAND_ROWS[(tag, str(r["tok"]))] = _rc
        HDB.add_near_misses(DB_CONN, RUN_ID, tag, list(_HUNT_REJECTS), NEAR_MISS_CAP, captured_at=_ts)
        _HUNT_REJECTS.clear()
    except Exception as _de:
        note(f"[db] candidate persist failed ({tag}): {str(_de)[:70]}")


def _cand_outcome(tag, r, outcome, placement=None):
    """Record one candidate's deploy-path outcome (named dimension, house style) into its
    candidate_evaluations row. placement dict rides as JSON for placed/dry_would_place rows."""
    _cr = CAND_ROWS.get((tag, str(r["tok"])))
    if _cr and RUN_ID and HDB:
        try:
            fields = {"deploy_outcome": str(outcome)[:200]}
            if placement:
                fields["placement_json"] = json.dumps(placement, ensure_ascii=False, sort_keys=True)
            HDB.update_candidate_eval(DB_CONN, _cr, fields)
        except Exception as _de:
            note(f"[db] candidate outcome failed ({tag}/{str(r['tok'])[:10]}): {str(_de)[:60]}")

budget_normal = unpinned - CUSHION
placed_normal = []
if budget_normal >= MIN_CLIP:
    rows = hunt(VEL_NORMAL)
    n_normal_cands = len(rows)
    note(f"[hunt normal] {len(rows)} candidates >= {VEL_NORMAL}%/d")
    _persist_candidates(rows, "normal")       # owner ruling 2026-12-28: hygiene_runs.db (+ near-miss sample)
    score_candidates(rows, "normal")          # owner ruling 2026-12-28: ordinal scores on candidates
    if PHASE in ("divest", "full"):
        freed_n = divest_to_feed(rows)
        if freed_n > 0 and not DRY:
            raw_n = int(c.get_balance_allowance(BalanceAllowanceParams(asset_type=AssetType.COLLATERAL))["balance"]) / 1e6
            oo_n = c.get_open_orders()
            pin_n = sum((float(o["original_size"]) - float(o.get("size_matched") or 0)) * float(o["price"])
                        for o in oo_n if o.get("side") == "BUY")
            unpinned = raw_n - pin_n
            budget_normal = unpinned - CUSHION
            note(f"[rebalance normal] freed ${freed_n:,.2f} via resizes -> budget_normal ${budget_normal:,.2f}")
    placed_normal = deploy(rows, budget_normal, "normal")
    mark("deploy_normal_done")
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
    _persist_candidates(rows, "relaxed")      # owner ruling 2026-12-28: hygiene_runs.db (+ near-miss sample)
    score_candidates(rows, "relaxed")      # owner ruling 2026-12-28
    if PHASE in ("divest", "full"):
        freed_r = divest_to_feed(rows)
        if freed_r > 0 and not DRY:
            raw_r = int(c.get_balance_allowance(BalanceAllowanceParams(asset_type=AssetType.COLLATERAL))["balance"]) / 1e6
            oo_r = c.get_open_orders()
            pin_r = sum((float(o["original_size"]) - float(o.get("size_matched") or 0)) * float(o["price"])
                        for o in oo_r if o.get("side") == "BUY")
            unpinned2 = raw_r - pin_r
            budget = (unpinned2 - RELAX_RESERVE) if unpinned2 > RELAX_RESERVE else 0.0
            note(f"[rebalance relaxed] freed ${freed_r:,.2f} via resizes -> budget ${budget:,.2f}")
    placed2 = deploy(rows, budget, "relaxed")
    mark("deploy_relaxed_done")
    if placed2 and not DRY:
        rp.telegram(f"🟡 Order-hygiene cron DEPLOY (RELAXED tier >={VEL_RELAXED}%/day, excess above ${RELAX_RESERVE:.0f}): " +
                    "; ".join(f"{q[:34]} {s} sh @ {p} ({v:.2f}%/d)" for q, s, p, v, _ in placed2) + f". Maker post-only. {cash_line()}")

# ---- merit scale-ups (owner ruling 2026-12-28; PHASE=="full" ONLY) ----
# Leftover idle capital ABOVE RELAX_RESERVE that neither tier could place flows to the
# highest-scoring resting orders, +<=STEP per run, under the FULL existing cap stack (zone
# nominals, 40%-of-book-notional at the LIVE book, scenario-tail room, crypto-per-market room)
# and every churn guard. Resizing never changes raw balance (collateral only moves pinned<->free),
# so §2's `raw` stays valid for the reserve arithmetic; cooldowns set by execute_resize make
# double-resizes of one order within a run impossible.
if PHASE == "full" and not DRY:
    oo_s = c.get_open_orders()
    pin_s = sum((float(o["original_size"]) - float(o.get("size_matched") or 0)) * float(o["price"])
                for o in oo_s if o.get("side") == "BUY")
    scale_budget = max(0.0, (raw - pin_s) - RELAX_RESERVE)
    if scale_budget > 10.0:
        note(f"[scale] leftover above ${RELAX_RESERVE:.0f} reserve: ${scale_budget:,.2f} — ranking restings by score")
        ranked = sorted(((v.get("score") or 0.0), tok) for tok, v in rest_scores.items() if v.get("eligible"))
        ranked.reverse()
        for _scx, tok in ranked:
            if resizes_run[0] >= MAX_RESIZES or scale_budget < 10.0:
                break
            v = rest_scores[tok]
            if resize_cd.get(tok, 0) + RESIZE_COOLDOWN_S > time.time():
                continue
            b = jget(f"{CLOB}/book", {"token_id": tok}) or {}
            bids = sorted(((float(x["price"]), float(x["size"])) for x in b.get("bids", []) or []), reverse=True)
            asks = sorted(((float(x["price"]), float(x["size"])) for x in b.get("asks", []) or []))
            if not bids or not asks:
                continue
            bb_l, bd_l = bids[0]; ba_l = asks[0][0]
            if v["px"] >= ba_l:
                continue                                    # crossing repost — defer to next tick
            cur_cost = v["rem"] * v["px"]
            nominal = 200.0 if bb_l >= 0.95 else 100.0
            tgt_cost = min(cur_cost * (1 + STEP), nominal, 0.40 * bd_l * bb_l)
            tgt_cost = min(tgt_cost, cur_cost + max(0.0, bucket_cap(v["bucket"], total_val) - tail_cost.get(v["bucket"], 0.0)))
            if v["crypto"] and v["slug"]:
                tgt_cost = min(tgt_cost, cur_cost + max(0.0, CRYPTO_MARKET_CAP * total_val - spend_by_slug.get(v["slug"], 0.0)))
            tgt_sh = round(tgt_cost / v["px"], 1)
            delta = tgt_cost - cur_cost
            if tgt_sh - v["rem"] < 0.5 or delta < 5.0:
                continue
            ok, released = execute_resize(tok, tgt_sh, "scale")
            if ok and released < 0:                         # negative release = cash consumed
                scale_budget += released
                resize_actions.append(f"{v['label'][:26]} scaled up +${-released:,.2f} (score {_scx:.3f})")
                note(f"[resize:scale] {v['label'][:38]} -> {tgt_sh:.1f} sh (+${delta:,.2f}, score {_scx:.3f}, budget left ${scale_budget:,.2f})")
            elif not ok:
                note(f"[resize-skip] {v['label'][:38]} — cancel errored; untouched")

mark("scale_phase_done")
if resize_actions and not DRY:
    rp.telegram("🔄 Value-weighted rebalance (PHASE=" + PHASE + "): " + " | ".join(resize_actions[:MAX_RESIZES])
                + f". Guards: hysteresis {HYST}x, step <= {STEP:.0%}/run, cooldown {RESIZE_COOLDOWN_S // 3600}h/order,"
                  f" max {MAX_RESIZES}/run. {cash_line()}")
    mark("tg_batch_done")
n_placed = len(placed_normal) + (len(placed2) if "placed2" in dir() else 0)
# owner ruling 2026-12-26 (noise reduction): idle notices throttled — the first idle after
# activity always notifies; consecutive idles at most 1 per 12h. State in hygiene_state.json.
st = load_state()
_now = time.time()
if cancels or n_placed > 0 or resizes_run[0] > 0:
    st["last_activity"] = _now
if not DRY and n_placed == 0 and not cancels and resizes_run[0] == 0 and (budget_normal >= MIN_CLIP or budget >= MIN_CLIP):
    _last_idle = float(st.get("last_idle_notice", 0))
    if _now - _last_idle >= 12 * 3600 or _last_idle < float(st.get("last_activity", 0)):
        # R11: deployable cash existed but nothing qualified — say so explicitly and park
        rp.telegram(f"ℹ️ Order-hygiene cron: nothing qualifies to deploy "
                    f"(normal hunt {globals().get('n_normal_cands', 0)} cands, relaxed {globals().get('n_relaxed_cands', 0)} cands — "
                    f"gates/tail-caps/R2 blocked). Parked; idle is a position (R11). {cash_line()}")
        st["last_idle_notice"] = _now
        if RUN_ID and HDB:   # hygiene_runs.db: the opportunity-cost ledger (doctrine §12 query catalog #7)
            HDB.add_idle_event(DB_CONN, RUN_ID, {
                "unpinned_usdc": round(unpinned2, 2), "reserve_usdc": RELAX_RESERVE,
                "excess_usdc": round(max(0.0, unpinned2 - RELAX_RESERVE), 2),
                "n_cand_normal": globals().get('n_normal_cands', 0),
                "n_cand_relaxed": globals().get('n_relaxed_cands', 0),
                "notice_sent": 1, "throttle_suppressed": 0})
    else:
        note(f"[idle — telegram suppressed: last notice {_now - _last_idle:.0f}s ago; "
             f"next eligible in {12 * 3600 - (_now - _last_idle):.0f}s]")
        if RUN_ID and HDB:
            HDB.add_idle_event(DB_CONN, RUN_ID, {
                "unpinned_usdc": round(unpinned2, 2), "reserve_usdc": RELAX_RESERVE,
                "excess_usdc": round(max(0.0, unpinned2 - RELAX_RESERVE), 2),
                "n_cand_normal": globals().get('n_normal_cands', 0),
                "n_cand_relaxed": globals().get('n_relaxed_cands', 0),
                "notice_sent": 0, "throttle_suppressed": 1})
if not DRY:
    save_state(st)

# ---------------------------------------------------------------- 5. monitor sync
if not DRY:
    os.system('pkill -f "[m]onitor_carry.py"')
    time.sleep(1)
    os.system(f'cd /tmp/opencode && : > monitor_carry.log && setsid nohup python3 monitor_carry.py > monitor_carry.log 2>&1 < /dev/null &')
# score/resize journal flush (calibration dataset for the fill model + resize audit trail)
if not DRY and (score_rows or resize_journal):
    try:
        with open(SCORES_FILE, "a") as sf:
            for _row in score_rows + resize_journal:
                sf.write(json.dumps(_row) + "\n")
        note(f"[scores] wrote {len(score_rows)} score row(s) + {len(resize_journal)} resize row(s) -> out/order_scores.jsonl")
    except Exception as _se:
        note(f"[scores] JOURNAL WRITE FAILED: {str(_se)[:80]}")

# ---- hygiene_runs.db run persistence (owner ruling 2026-12-28 ~22:5xZ; doctrine §12) ----
# Dry runs persist too, flagged dry_run=1 (analysts filter). Fail-safe: on ANY error the run row
# stays OPEN ('running') — which doubles as the forensic marker for this exact tick.
mark("persist_start")
if RUN_ID and HDB:
    try:
        _n_notes = HDB.add_notes(DB_CONN, RUN_ID, list(zip(NOTE_TS, log)))
        try:   # fresh end-state cash; fallback to last-known locals on any venue hiccup
            _raw_f = int(c.get_balance_allowance(BalanceAllowanceParams(asset_type=AssetType.COLLATERAL))["balance"]) / 1e6
            _oo_f = c.get_open_orders()
            _pin_f = sum((float(o["original_size"]) - float(o.get("size_matched") or 0)) * float(o["price"])
                         for o in _oo_f if o.get("side") == "BUY")
        except Exception:
            _raw_f, _pin_f = raw, pin2
        _state = {"cal_alert_active": bool(CAL_ALERT_ACTIVE), "cal_tighten": CAL_TIGHTEN,
                  "beta_total_usd": round(beta_total, 2), "total_val_usd": round(total_val, 2),
                  "wick_exempt_orders": _wick_skipped, "phase": PHASE, "dry_run": bool(DRY),
                  "cell_edges_bands": sorted(CELL_EDGES.keys()) if CELL_EDGES else []}
        _q = lambda sql: int(DB_CONN.execute(sql, (RUN_ID,)).fetchone()[0])
        _no_evals = _q("SELECT COUNT(*) FROM order_evaluations WHERE run_id=?")
        _no_cands = _q("SELECT COUNT(*) FROM candidate_evaluations WHERE run_id=?")
        HDB.run_finish(DB_CONN, RUN_ID,
                       status="dry_ok" if DRY else "ok",
                       cash_raw_usdc=round(_raw_f, 2), cash_pinned_usdc=round(_pin_f, 2),
                       cash_unpinned_usdc=round(_raw_f - _pin_f, 2),
                       n_orders_scored=_q("SELECT COUNT(*) FROM order_evaluations WHERE run_id=? AND p_fill IS NOT NULL"),
                       n_cand_normal=_q("SELECT COUNT(*) FROM candidate_evaluations WHERE run_id=? AND tier='normal' AND status='passed_gates'"),
                       n_cand_relaxed=_q("SELECT COUNT(*) FROM candidate_evaluations WHERE run_id=? AND tier='relaxed' AND status='passed_gates'"),
                       n_placed=_q("SELECT COUNT(*) FROM candidate_evaluations WHERE run_id=? AND deploy_outcome LIKE 'placed%'"),
                       n_cancelled=_q("SELECT COUNT(*) FROM order_evaluations WHERE run_id=? AND action='cancelled_by_cancel_test'"),
                       n_resize_shrink=sum(1 for z in resize_journal if z.get("action") == "shrink" and z.get("verdict") != "DRY-RUN-SIMULATED"),
                       n_resize_scale=sum(1 for z in resize_journal if z.get("action") == "scale" and z.get("verdict") != "DRY-RUN-SIMULATED"),
                       n_resize_skip=sum(1 for z in resize_journal if str(z.get("action", "")).startswith("skip")),
                       freed_usdc=round(sum(z.get("released", 0) for z in resize_journal
                                            if z.get("verdict") != "DRY-RUN-SIMULATED" and z.get("released", 0) > 0), 2),
                       deployed_usdc=round(PLACED_USD[0], 2), n_notes=_n_notes,
                       state_json=json.dumps(_state, ensure_ascii=False, sort_keys=True),
                       api_json=json.dumps(CTR, sort_keys=True),
                       timing_json=json.dumps(MARKS, sort_keys=True))
        try:
            DB_CONN.close()
        except Exception:
            pass
        note(f"[db] run #{RUN_ID} persisted ({'dry-run flagged, ' if DRY else ''}{_no_evals} order evals, "
             f"{_no_cands} candidate rows, {_n_notes} notes)")
    except Exception as _de:
        note(f"[db] persist failed — run row stays open ('running') for forensics: {str(_de)[:90]}")
else:
    mark("persist_skipped_nodb")
note(f"[done] {'DRY-RUN ' if DRY else ''}{NOW.strftime('%Y-%m-%d %H:%M UTC')}")
