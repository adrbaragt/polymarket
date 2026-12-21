#!/usr/bin/env python3
"""status_report.py — one-command portfolio status report (owner spec 2026-12-17).

Sections, in order:
  1. The 4-panel portfolio chart (regenerated fresh, embedded at top of the report)
  2. Cash: raw / pinned (by sleeve) / unpinned + floor check
  3. All open orders ranked by fill likelihood, with keep/cancel assessment
  4. Suggested orders to place: high-velocity, close-resolution hunt (12-96h gates)
  5. All open positions, worst -> best by P&L %

Run:      python3 status_report.py            -> writes out/status_report.md
          python3 status_report.py --telegram  -> also sends a short digest
Re-runnable any time; idempotent (overwrites the md + png). Read-only on the book:
it never places or cancels anything.
"""
import json, sys, os, re, time, datetime, urllib.request, urllib.parse
sys.path.insert(0, "/home/hermes/.local/lib/python3.12/site-packages")
import importlib.util
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")
spec = importlib.util.spec_from_file_location("rp", os.path.join(HERE, "rewards_pilot.py"))
rp = importlib.util.module_from_spec(spec); spec.loader.exec_module(rp)
from py_clob_client_v2.clob_types import BalanceAllowanceParams, AssetType
import gen_portfolio_chart as gpc

UA = {"User-Agent": "Mozilla/5.0"}
FUNDER = "0x2213498A03fdff66450fBBD190c01834798868B5"
NOW = datetime.datetime.now(datetime.timezone.utc)
G = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"
FLOOR = 30.0

def jget(u, p=None, tries=2):
    url = u + ("?" + urllib.parse.urlencode(p) if p else "")
    for t in range(tries):
        try:
            r = urllib.request.Request(url, headers=UA)
            return json.load(urllib.request.urlopen(r, timeout=40))
        except Exception:
            if t == tries - 1: return None
            time.sleep(0.7 * (t + 1))
    return None

def book(tok):
    b = jget(f"{CLOB}/book", {"token_id": tok}) or {}
    bids = sorted(((float(x["price"]), float(x["size"])) for x in b.get("bids", [])), reverse=True)
    asks = sorted(((float(x["price"]), float(x["size"])) for x in b.get("asks", [])))
    return bids, asks

def tail_of(q):
    ql = q.lower()
    if "bitcoin" in ql or "btc" in ql:
        if "no?" in ql or " no" in ql or "reach $" in ql and "no" in ql: pass
        return "BTC"
    if "ethereum" in ql or " eth " in ql: return "ETH"
    if "ceasefire" in ql or "israel" in ql or "iran" in ql or "ukraine" in ql: return "GEO"
    if "ewy" in ql or "etf" in ql or "spx" in ql or "nasdaq" in ql: return "EQUITY"
    if "box office" in ql or "opening weekend" in ql or "gross" in ql: return "BO"
    if "ornn" in ql or "rental" in ql or "gpu" in ql: return "GPU"
    return "OTHER"

# ---------------------------------------------------------------- 1. chart
os.makedirs(OUT, exist_ok=True)
png = os.path.join(OUT, "portfolio_4panel.png")
n_cap, tot_cur, tot_adj = gpc.build(png)

# ---------------------------------------------------------------- 2. cash
c, funder = rp.client()
raw = int(c.get_balance_allowance(BalanceAllowanceParams(asset_type=AssetType.COLLATERAL))["balance"]) / 1e6
oo = c.get_open_orders()
tracked = json.load(open("/tmp/opencode/tracked_orders.json")) if os.path.exists("/tmp/opencode/tracked_orders.json") else {}
wick = {}
try:
    w = json.load(open(os.path.join(HERE, "wick_state.json")))
    for lg in w.get("legs", []): wick[str(lg.get("token"))] = lg.get("q", "")
except Exception:
    pass
pin_by = {"MINE": 0.0, "WICK": 0.0, "other": 0.0}
for o in oo:
    aid = str(o.get("asset_id")); rem = float(o["original_size"]) - float(o.get("size_matched") or 0)
    v = rem * float(o["price"])
    key = "MINE" if aid in tracked else ("WICK" if aid in wick else "other")
    pin_by[key] += v
pinned = sum(pin_by.values())
unpinned = raw - pinned

# ---------------------------------------------------------------- 3. open orders by fill likelihood
SPORTS = re.compile(r"\bvs\.?\b|moneyline|over/under|exact score|scoreline|series score|corner|penalty kick|win the match|to win the|match result|win on \d{4}-|: anytime|spread:|handicap|\bnba\b|\bnfl\b|\bmlb\b|\bnhl\b|premier league|champions league|uefa|fifa|serie a|la liga|bundesliga|world cup|olympic|super bowl|\bfc\b|\bsc\b|\bafc\b|\bcf\b|grand prix|motogp|cricket", re.I)
R6 = re.compile(r"tweet|mention|phrase|character|instagram|tiktok|youtube|twitch|streamer|subscriber|viewership|netflix|chart|leaderboard|openrouter|market share|speaker|attend|summit|certif|trends|top \d+|no-confidence|ballot|vote count|polling|poll shows|approval|exit poll|earnings|revenue|eps\b|ipo\b|guidance|times during|\d+\+ times|hug\b|truth social", re.I)
WEATHER = re.compile(r"temperature|rainfall|snow|degree|fahrenheit|celsius|forecast|inches of|snowfall|wind speed|hurricane|tornado", re.I)
CHURN = re.compile(r"up or down|down or up|up or flat|5 ?minute|15 ?minute|one hour|1 hour|next hour|next 5|next 15|next 60|in the next|hourly|daily close", re.I)
CB = re.compile(r"central bank|reserve bank|bank of|interest rate|rate cut|rate hike|rate decision|monetary polic|fed\b|fomc|fdv\b|first to hit", re.I)
def excl(q):
    if SPORTS.search(q): return "sports"
    if R6.search(q): return "R6"
    if WEATHER.search(q): return "weather"
    if CHURN.search(q): return "churn"
    return None

# manual assessment overrides (slug -> verdict), owner-ruled history encoded here
OVERRIDE = {
    "bitcoin-above-40k-on-december-17-2026": "LET LAPSE if unfilled by resolution — exposure already ample on this market; do not chase the bid up",
}
orders = []
for o in oo:
    aid = str(o.get("asset_id")); px = float(o["price"])
    rem = float(o["original_size"]) - float(o.get("size_matched") or 0)
    bids, asks = book(aid); time.sleep(0.05)
    bb = bids[0][0] if bids else None; ba = asks[0][0] if asks else None
    mid = (bb + ba) / 2 if (bb is not None and ba is not None) else None
    dist = (mid - px) * 100 if mid is not None else None
    behind = bb is not None and px < bb - 0.001
    cid = str(o.get("market") or o.get("condition_id") or "")
    d = jget(f"{G}/markets", {"condition_ids": cid})
    d = d[0] if isinstance(d, list) and d else {}
    q = str(d.get("question") or "")
    try:
        hrs = (datetime.datetime.fromisoformat(str(d.get("endDate")).replace("Z", "+00:00")) - NOW).total_seconds() / 3600
    except Exception:
        hrs = None
    vol = float(d.get("volume24hr") or 0)
    lab = "MINE" if aid in tracked else ("WICK" if aid in wick else "other")
    # fill-likelihood score
    s = 0
    if dist is not None:
        s += 3 if dist <= 0.5 else (2 if dist <= 2 else (1 if dist <= 4 else 0))
    if behind: s -= 1
    s += 2 if vol >= 20000 else (1 if vol >= 5000 else 0)
    if hrs is not None and hrs <= 96: s += 1
    # assessment
    if d.get("slug") in OVERRIDE:
        verdict = OVERRIDE[d["slug"]]
    elif dist is not None and dist >= 4:
        verdict = "CANCEL — resting too far from market (lottery distance; no benign fill path)"
    elif vol < 1000:
        verdict = "CANCEL — dead book (near-zero flow; fills only on a market-sell)"
    elif dist is not None and dist <= 2 and vol >= 5000:
        verdict = "KEEP — competitive at/near the bid with real flow"
    elif behind and hrs is not None and hrs < 12:
        verdict = "LET LAPSE — short horizon, behind the bid; expiry frees the cash"
    else:
        verdict = "KEEP — patience order; re-assess at next report"
    orders.append(dict(s=s, lab=lab, q=q[:52], slug=d.get("slug"), px=px, rem=rem, usd=rem * px,
                       bb=bb, ba=ba, dist=dist, behind=behind, hrs=hrs, vol=vol, verdict=verdict))
orders.sort(key=lambda r: -r["s"])

# ---------------------------------------------------------------- 4. hunt: suggested orders
seen = set(); passes = []; near = []
for off in range(0, 900, 100):
    pg = jget(f"{G}/markets", {"active": "true", "closed": "false", "limit": 100, "offset": off,
        "order": "volume24hr", "ascending": "false",
        "end_date_min": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "end_date_max": (NOW + datetime.timedelta(days=4)).strftime("%Y-%m-%dT%H:%M:%SZ")})
    if not pg: break
    for m in pg:
        sl = m.get("slug")
        if not sl or sl in seen: continue
        seen.add(sl)
        q = str(m.get("question") or "")
        if excl(q): continue
        try:
            end = datetime.datetime.fromisoformat(str(m.get("endDate")).replace("Z", "+00:00"))
            outs = json.loads(m.get("outcomes") or "[]"); toks = json.loads(m.get("clobTokenIds") or "[]")
        except Exception:
            continue
        hrs = (end - NOW).total_seconds() / 3600
        if hrs < 12 or hrs > 96: continue
        vol = float(m.get("volume24hr") or 0)
        crypto = bool(re.search(r"bitcoin|ethereum|solana|ripple|dogecoin|xrp|btc|eth\b", q, re.I))
        for out, tok in zip(outs, toks):
            bids, asks = book(tok); time.sleep(0.05)
            if not bids or not asks: continue
            bb, bd = bids[0]; ba = asks[0][0]
            if not (0.90 <= bb <= 0.985): continue
            tot = (1 - bb) / bb * 100; vel = tot / (hrs / 24); spr = ba - bb
            g = dict(cost=0.93 <= bb <= 0.98, band=1.5 <= tot <= 5.0,
                     depth=bd >= (40 if crypto else 100), spread=spr <= 0.02,
                     vol=vol >= (20000 if crypto else 3000))
            row = dict(q=q[:56], slug=sl, out=out, bb=bb, bd=bd, tot=round(tot, 2), hrs=round(hrs, 1),
                       vel=round(vel, 2), spr=round(spr * 100, 1), vol=vol, cb=bool(CB.search(q)), gates=g)
            if all(g.values()): passes.append(row)
            elif sum(g.values()) == 4: near.append(row)
    time.sleep(0.1)
passes.sort(key=lambda r: -r["vel"]); near.sort(key=lambda r: -r["vel"])

# ---------------------------------------------------------------- 5. positions worst->best
pos = (jget("https://data-api.polymarket.com/v2/positions", {"user": FUNDER, "limit": 200}) or {}).get("data") or []
positions = []
for x in pos:
    sz = float(x.get("current_size") or 0)
    if sz <= 0.5: continue
    ap = float(x.get("avg_price") or 0)
    tok = str(x.get("token_id"))
    bids, asks = book(tok); time.sleep(0.05)
    bb = bids[0][0] if bids else None; ba = asks[0][0] if asks else None
    mark = (bb + ba) / 2 if (bb is not None and ba is not None) else ap
    val = sz * mark
    cost = sz * ap
    pnl = val - cost
    q = str(x.get("title") or "")
    try:
        d = jget(f"{G}/markets", {"slug": x.get("slug")})
        d = d[0] if isinstance(d, list) and d else {}
        hrs = (datetime.datetime.fromisoformat(str(d.get("endDate")).replace("Z", "+00:00")) - NOW).total_seconds() / 3600
    except Exception:
        hrs = None
    positions.append(dict(q=q[:52], sz=sz, ap=ap, mark=mark, cost=cost, val=val, pnl=pnl,
                          pct=(pnl / cost * 100) if cost else 0, hrs=hrs, tail=tail_of(q)))
positions.sort(key=lambda r: r["pct"])

# ---------------------------------------------------------------- 6. realized-vs-marked tracker (sustainability instrument, owner-ruled 2026-12-21)
TRACK_STATE = os.path.join(OUT, "realized_tracker_state.json")
TRACK_HIST = os.path.join(OUT, "realized_tracker.csv")
api = {}
for x in pos:
    if float(x.get("current_size") or 0) > 0.5:
        api[str(x.get("token_id"))] = x
open_realized = sum(float(x.get("realized_pnl") or 0) for x in api.values())
open_unrealized = sum(float(x.get("unrealized_pnl") or 0) for x in api.values())
snapshot = {}
for tok, x in api.items():
    snapshot[tok] = dict(q=str(x.get("title") or "")[:44], outcome=str(x.get("outcome") or ""),
        oi=int(x.get("outcome_index") or 0), sz=float(x.get("current_size") or 0),
        entry_cost=float(x.get("entry_cost_usdc") or 0), realized=float(x.get("realized_pnl") or 0),
        cur_val=float(x.get("current_value") or 0), slug=str(x.get("slug") or ""))
state = None
if os.path.exists(TRACK_STATE):
    try:
        state = json.load(open(TRACK_STATE))
    except Exception:
        state = None
banked_delta = 0.0
resolved_rows = []
if state:
    for tok, s in (state.get("snapshot") or {}).items():
        if tok in api:
            continue
        payout = None
        note = ""
        try:
            d = jget(f"{G}/markets", {"slug": s.get("slug")})
            d = d[0] if isinstance(d, list) and d else {}
            if d.get("closed"):
                prices = [float(p) for p in json.loads(d.get("outcomePrices") or "[]")]
                win = prices.index(max(prices)) if prices else -1
                payout = float(s.get("sz") or 0) * (1.0 if win == s.get("oi") else 0.0)
                note = "resolved"
            else:
                payout = float(s.get("cur_val") or 0)
                note = "sold (mark approx)"
        except Exception:
            payout = float(s.get("cur_val") or 0)
            note = "gone (mark approx)"
        if payout is not None:
            delta = (payout - float(s.get("entry_cost") or 0)) - float(s.get("realized") or 0)
            banked_delta += delta
            resolved_rows.append((s.get("q", "")[:40], note, payout, delta))
cum_prev = float((state or {}).get("cumulative_banked") or 0.0)
cum = cum_prev + banked_delta
seeded = state is not None
new_file = not os.path.exists(TRACK_HIST)
with open(TRACK_HIST, "a") as f:
    if new_file:
        f.write("ts_utc,total_marked,open_realized,open_unrealized,banked_delta,cumulative_banked,n_resolved\n")
    f.write(f"{NOW.strftime('%Y-%m-%dT%H:%M:%SZ')},{tot_cur:.2f},{open_realized:.2f},{open_unrealized:.2f},{banked_delta:.2f},{cum:.2f},{len(resolved_rows)}\n")
json.dump(dict(seeded_at=(state or {}).get("seeded_at") or NOW.isoformat(),
               cumulative_banked=cum, snapshot=snapshot),
          open(TRACK_STATE, "w"), indent=1)

# ---------------------------------------------------------------- write markdown
L = []
L.append(f"# Portfolio Status Report — {NOW.strftime('%Y-%m-%d %H:%M UTC')}")
L.append("")
L.append("## 1. Portfolio (4-panel chart)")
L.append("")
L.append("![4-panel portfolio chart](portfolio_4panel.png)")
L.append("")
L.append("## 2. Cash")
L.append("")
L.append(f"| | USD |")
L.append(f"|---|---|")
L.append(f"| Raw wallet | {raw:,.2f} |")
L.append(f"| Pinned — mine | {pin_by['MINE']:,.2f} |")
L.append(f"| Pinned — wick sleeve | {pin_by['WICK']:,.2f} |")
L.append(f"| Pinned — other session | {pin_by['other']:,.2f} |")
L.append(f"| **Unpinned** | **{unpinned:,.2f}** |")
L.append(f"| Floor ({FLOOR:.0f}) status | {'OK' if unpinned >= FLOOR else 'BELOW FLOOR'} |")
L.append("")
L.append("## 3. Open orders by fill likelihood (high -> low)")
L.append("")
L.append("| # | Slv | Market | Px | $ rem | Dist | Hrs | Vol24h | Fill | Assessment |")
L.append("|---|---|---|---|---|---|---|---|---|---|")
for i, r in enumerate(orders, 1):
    dist = f"{r['dist']:.1f}c" + (" behind" if r["behind"] else "") if r["dist"] is not None else "n/a"
    hrs = f"{r['hrs']:.0f}" if r["hrs"] is not None else "n/a"
    fill = "HIGH" if r["s"] >= 4 else ("MED" if r["s"] >= 2 else "LOW")
    L.append(f"| {i} | {r['lab']} | {r['q']} | {r['px']:.3f} | {r['usd']:.2f} | {dist} | {hrs} | {r['vol']:,.0f} | {fill} | {r['verdict']} |")
L.append("")
L.append("## 4. Suggested orders to place (high velocity, close resolution, 12-96h)")
L.append("")
if passes:
    L.append("| Market | Side | Bid | Tot% | Hrs | %/d | Depth | Spr | Vol24h | Note |")
    L.append("|---|---|---|---|---|---|---|---|---|---|")
    for r in passes[:8]:
        note = "CB-R13 gate" if r["cb"] else ("placeable" if r["vel"] >= 1.0 else "sub-1%/day: owner ruling needed")
        L.append(f"| {r['q']} | {r['out'][:4]} | {r['bb']:.3f} | {r['tot']:.2f} | {r['hrs']:.0f} | {r['vel']:.2f} | {r['bd']:.0f} | {r['spr']:.1f}c | {r['vol']:,.0f} | {note} |")
else:
    L.append("_No candidate passes all gates in the window._")
L.append("")
L.append("Waiver candidates (one gate miss):")
L.append("")
for r in near[:5]:
    fl = [k for k, v in r["gates"].items() if not v]
    L.append(f"- {r['q']} — {r['out'][:4]} @ {r['bb']:.3f}, {r['vel']:.2f}%/d, {r['hrs']:.0f}h — misses: {','.join(fl)}")
L.append("")
L.append("## 5. Positions, worst -> best (P&L %)")
L.append("")
L.append("| Market | Tail | Sh | Cost | Mark | Value | P&L | P&L % | Hrs left |")
L.append("|---|---|---|---|---|---|---|---|---|")
for r in positions:
    hrs = f"{r['hrs']:.0f}" if r["hrs"] is not None else "n/a"
    L.append(f"| {r['q']} | {r['tail']} | {r['sz']:.1f} | {r['cost']:.2f} | {r['mark']:.3f} | {r['val']:.2f} | {r['pnl']:+.2f} | {r['pct']:+.1f}% | {hrs} |")
L.append("")
L.append("## 6. Realized vs marked (sustainability tracker)")
L.append("")
if not seeded:
    L.append(f"_Tracker seeded this run (baseline {NOW.strftime('%Y-%m-%d %H:%M')} UTC). Banked-realized accrues from the next resolved leg._")
else:
    L.append(f"_Banked {banked_delta:+,.2f} this run across {len(resolved_rows)} resolved/sold leg(s); cumulative **{cum:+,.2f}** since seeding._")
L.append("")
L.append("| | USD |")
L.append("|---|---|")
L.append(f"| Open legs — realized (banked in-position) | {open_realized:+,.2f} |")
L.append(f"| Open legs — unrealized marks | {open_unrealized:+,.2f} |")
L.append(f"| Banked this run (resolved/sold legs) | {banked_delta:+,.2f} |")
L.append(f"| **Cumulative banked since seed** | **{cum:+,.2f}** |")
L.append(f"| Context — total marked book | {tot_cur:,.2f} |")
L.append("")
if resolved_rows:
    for q, note, pay, dl in resolved_rows:
        L.append(f"- {q} — {note}: payout {pay:,.2f}, banked {dl:+,.2f}")
    L.append("")
_hist = open(TRACK_HIST).read().strip().split("\n")
if len(_hist) > 1:
    L.append("History (last runs):")
    L.append("")
    L.append("| ts | total | open_real | open_unreal | banked_Δ | cum | n_res |")
    L.append("|---|---|---|---|---|---|---|")
    for hl in _hist[-9:][1:]:
        p = hl.split(",")
        if len(p) >= 7:
            L.append(f"| {p[0][5:16]} | {float(p[1]):,.0f} | {float(p[2]):+.2f} | {float(p[3]):+.2f} | {float(p[4]):+.2f} | {float(p[5]):+.2f} | {p[6]} |")
    L.append("")
L.append("_Wallet-wide (includes other-session positions). Tests the §9 underwriting: banked-realized growth should track marked growth; if marks run ahead of banked dollars, the rate was regime, not edge._")
L.append("")
L.append(f"_Generated by status_report.py at {NOW.strftime('%Y-%m-%d %H:%M UTC')}. Read-only on the book._")
md = os.path.join(OUT, "status_report.md")
open(md, "w").write("\n".join(L) + "\n")
print(f"wrote {md}")
print(f"chart: {png}")
print(f"cash: raw {raw:,.2f} pinned {pinned:,.2f} unpinned {unpinned:,.2f}")
print(f"orders: {len(orders)} | hunt passes: {len(passes)} | positions: {len(positions)}")
print(f"tracker: seeded={seeded} open_realized {open_realized:+.2f} open_unrealized {open_unrealized:+.2f} banked_delta {banked_delta:+.2f} cum {cum:+.2f}")

if "--telegram" in sys.argv:
    digest = (f"📊 Status report {NOW.strftime('%m-%d %H:%M')} UTC: unpinned ${unpinned:,.2f} (pinned ${pinned:,.2f}); "
              f"{len(orders)} resting orders; hunt: {len(passes)} gate-passes; worst position "
              f"{positions[0]['q'][:34] if positions else 'n/a'} {positions[0]['pct']:+.1f}%" if positions else "")
    rp.telegram(digest)
    print("telegram digest sent")
