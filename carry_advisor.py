#!/usr/bin/env python3
"""carry_advisor.py — free-funds carry advisor with LLM risk review.

On each run it:
  1. evaluates current free funds (raw USDC, reserved by resting orders, spendable);
  2. scans Polymarket for markets resolving within the next 2-3 days whose
     near-certain side prices a 2-3% return over that window (liquidity, spread
     and book-depth guards included, dispute-magnet markets excluded);
  3. sends the candidate set + a compact portfolio summary to the OpenRouter
     model qwen/qwen4-35b-a3b for risk review (likelihood the gain realises,
     resolution/dispute risk, concentration risk added to the existing book);
  4. Telegrams the conclusion + proposed plan (advisory only — places nothing).

Usage: python3 carry_advisor.py [--days 3] [--lo 0.018] [--hi 0.032]
"""
import datetime as dt
import json
import math
import os
import re
import sys
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
POLY_ENV = os.path.join(HERE, ".env")
STD_ENV = os.path.expanduser("~/.config/scheduled-jobs/env")  # uninstall D9 repoint 2026-12-25 (was ~/.hermes/.env)
TG_ENV = os.path.expanduser("~/.config/opencode-telegram-bot/.env")  # Adrbarocbot (migrated 2026-12-11; telegram only — STD_ENV covers OpenRouternRouter)
GAMMA = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"
DATA = "https://data-api.polymarket.com/v2"
UA = {"User-Agent": "carry-advisor/1.0"}
MODEL = os.environ.get("CARRY_ADVISOR_MODEL", "qwen/qwen4-35b-a3b")

# --- LLM spend accounting (owner ruling 2026-12-28 ~22:3xZ: end-of-run messages also carry an
# estimate of consumed tokens, rounded up to the K, and of cost in cents). Every chat/completions
# attempt BILLS tokens even when the completion comes back empty ("thinking models can spend the
# budget on reasoning" — see the retry comment in llm_review), so usage accumulates across BOTH
# attempts and failures alike. Cost source order: explicit usage cost when the response provides
# one, else the pricing-fallback estimate below. Pricing probed live 2026-12-28 via openrouter
# /api/v1/models: qwen/qwen4-35b-a3b prompt $0.00000002/tok, completion $0.00000015/tok.
# Rounding is conservative-up (ceil to K tokens, ceil to whole cents); the segment says "est." —
# owner asked for estimates, not invoices. Unmeasured responses are counted and disclosed, never
# silently dropped (house rule).
LLM_PRICES = {"qwen/qwen4-35b-a3b": (0.00000002, 0.00000015)}   # USD per token, probed 2026-12-28
LLM_USAGE = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0,
             "explicit_cost_usd": 0.0, "unmeasured": 0}


def _acc_llm_usage(j):
    """Fold one chat/completions response's usage into the run accumulator."""
    u = LLM_USAGE
    u["calls"] += 1
    usage = j.get("usage") if isinstance(j, dict) else None
    if isinstance(usage, dict):
        u["prompt_tokens"] += int(usage.get("prompt_tokens") or 0)
        u["completion_tokens"] += int(usage.get("completion_tokens") or 0)
        ec = usage.get("cost")
        if not isinstance(ec, (int, float)) or ec <= 0:
            ec = j.get("cost")
        if isinstance(ec, (int, float)) and ec > 0:
            u["explicit_cost_usd"] += float(ec)
    else:
        u["unmeasured"] += 1


def fmt_llm_spend():
    """End-of-run spend segment ('' when nothing was called). Tokens ceil to K, cents ceil to
    whole cents (conservative), 'est.' labelled. Unknown model pricing -> tokens-only disclosure."""
    u = LLM_USAGE
    tot = u["prompt_tokens"] + u["completion_tokens"]
    if u["calls"] == 0 and tot == 0:
        return ""
    if tot == 0 and u["explicit_cost_usd"] <= 0:
        return f"{u['calls']} call(s), usage unreported"   # nothing measurable reported — say so plainly
    parts = []
    if tot > 0:
        parts.append(f"≈{int(math.ceil(round(tot / 1000.0, 9)))}K tok")
    if u["explicit_cost_usd"] > 0:
        parts.append(f"≈{int(math.ceil(round(u['explicit_cost_usd'] * 100.0, 6)))}¢ est.")
    elif tot > 0:
        p = LLM_PRICES.get(MODEL)
        if p:
            usd = u["prompt_tokens"] * p[0] + u["completion_tokens"] * p[1]
            parts.append(f"≈{int(math.ceil(round(usd * 100.0, 6)))}¢ est.")
        else:
            parts.append("cents n/a (model pricing unknown)")
    if u["unmeasured"]:
        parts.append(f"+{u['unmeasured']} unmeasured call(s)")
    return " · ".join(parts) if parts else f"{u['calls']} call(s), usage unreported"
EXCLUDE = re.compile(r"tweet|truth social|\bposts?\b|say\b|says\b|keynote|interview|word|phrase", re.I)
# sports exclusion: too volatile for the carry book. The generic "sports" tag is applied
# to non-sports events too, so only SPECIFIC league/sport tags count, plus a regex
# backstop for untagged fixtures ("Exact Score: X 2-3 Y", "… vs …", "win on 2026-12-12").
SPORT_TAGS = {"soccer", "football", "nhl", "nfl", "mlb", "nba", "nascar", "f1", "tennis",
              "mma", "ufc", "boxing", "cricket", "rugby", "golf", "esports", "basketball",
              "hockey", "baseball", "uefa", "fifa", "epl", "bundesliga", "la-liga",
              "serie-a", "ligue-1", "champions-league", "europa-league", "conference-league",
              "world-cup", "olympics", "fifa-club-world-cup", "mls"}
SPORT_RX = re.compile(
    r"exact score|\bvs\.?\b|end in a draw|series score|win on \d{4}-\d{2}-\d{2}|"
    r"moneyline|\bspread\b|over/under|\bmatch\b|\bfixture\b|home team|away team", re.I)


def is_sports(event, question):
    tags = {str(t.get("slug", "")).lower() for t in (event.get("tags") or [])}
    return bool(tags & SPORT_TAGS) or bool(SPORT_RX.search(question)) \
        or bool(SPORT_RX.search(event.get("title") or ""))


BO_TAG = "box-office"
# box-office sleeve (Dec-2026 calibration study, n=271 resolved legs): the market MIDDLE
# (0.10-0.90) is efficient - never forecast. The tails are not: YES legs priced 0.02-0.10
# won 0/149 (z=-3.08) while >=0.90 favourites went 185/185 -> the only harvestable piece
# is the favourite-side carry, maker-only. These books are wide (median spread ~5c vs the
# 2c guard elsewhere) and shallow, so they get their own guards: spread<=6c, depth>=100sh,
# cost>=0.95 favourite side only (the generic floor already bans any longshot leg), and a
# $75/film size cap enforced via the LLM brief below.
BO_MAX_SPREAD = 0.06
BO_MIN_DEPTH = 100


def is_boxoffice(event):
    return BO_TAG in {str(t.get("slug", "")).lower() for t in (event.get("tags") or [])}


def env(path, key, default=""):
    try:
        for line in open(path):
            line = line.strip()
            if line.startswith(key + "=") and not line.startswith("#"):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return os.environ.get(key, default)


def get(url, params=None, tries=3):
    if params:
        qs = "&".join(f"{k}={urllib.parse.quote(str(v))}" for k, v in params.items())
        url = url + ("&" if "?" in url else "?") + qs
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            return json.load(urllib.request.urlopen(req, timeout=45))
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(1.5 * (i + 1))


# ---------------------------------------------------------------- funds ----
def funds():
    """raw USDC, reserved by resting BUYs, truly spendable."""
    try:
        sys.path.insert(0, "/home/hermes/.local/lib/python3.12/site-packages")
        from py_clob_client_v2.client import ClobClient
        from py_clob_client_v2.clob_types import BalanceAllowanceParams, AssetType
        pk = env(POLY_ENV, "POLY_PK"); funder = env(POLY_ENV, "POLY_FUNDER")
        c = ClobClient("https://clob.polymarket.com", chain_id=137, key=pk,
                       signature_type=int(env(POLY_ENV, "POLY_SIG_TYPE", "3")), funder=funder)
        c.set_api_creds(c.create_or_derive_api_key())
        raw = int(c.get_balance_allowance(BalanceAllowanceParams(asset_type=AssetType.COLLATERAL))["balance"]) / 1e6
        oo = c.get_open_orders()
        reserved = sum(float(x["original_size"]) * float(x["price"]) for x in oo if x.get("side") == "BUY")
        return raw, reserved, raw - reserved, len(oo), env(POLY_ENV, "POLY_FUNDER")
    except Exception as e:
        print("funds lookup failed:", str(e)[:120])
        return None, None, None, 0, env(POLY_ENV, "POLY_FUNDER")


# ----------------------------------------------------------------- scan ----
def fetch_events(days, back=False):
    # back=True: also fetch events whose (possibly stale) endDate is in the past but
    # that are still open/accepting — the date-filtered query otherwise hides them
    now = dt.datetime.now(dt.UTC)
    lo = (now - dt.timedelta(days=365) if back else now).strftime("%Y-%m-%dT%H:%M:%SZ")
    hi = (now - dt.timedelta(hours=1) if back else now + dt.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    out, off = [], 0
    while off <= 2500:
        try:
            j = get(f"{GAMMA}/events", {"active": "true", "closed": "false", "limit": 50,
                                        "offset": off, "end_date_min": lo, "end_date_max": hi})
        except Exception:
            break
        if not isinstance(j, list) or not j:
            break
        out += j
        if len(j) < 50:
            break
        off += 50
        time.sleep(0.35)
    return out


def book_depth(token_id, want):
    try:
        b = get(f"{CLOB}/book", {"token_id": token_id})
        return sum(float(x["size"]) for x in b.get("asks", []) if float(x["price"]) <= want + 1e-9)
    except Exception:
        return float("nan")


def scan(days, lo_ret, hi_ret, min_depth=40):
    now = dt.datetime.now(dt.UTC)
    evs, seen = [], set()
    for back in (False, True):
        for e in fetch_events(days, back=back):
            if e.get("id") not in seen:
                seen.add(e.get("id"))
                evs.append(e)
    dated, undated, near_miss = [], [], []
    for e in evs:
        etitle = e.get("title") or ""
        bo = is_boxoffice(e)
        for m in e.get("markets", []):
            q = m.get("question") or ""
            if EXCLUDE.search(q) or not m.get("acceptingOrders", True):
                continue
            if is_sports(e, q):
                continue
            end = None
            try:
                end = dt.datetime.fromisoformat(m["endDate"].replace("Z", "+00:00"))
            except Exception:
                pass
            # dated window: resolving inside the next 2-3 days.
            # undated bucket: still accepting but gamma endDate stale/missing (e.g. the
            # Israel-PM market, endDate frozen at Oct 28 while resolution is Thursday) —
            # flagged so the LLM must verify timing from the question itself.
            if end is None or end < now - dt.timedelta(hours=24):
                hrs = None
            else:
                hrs = (end - now).total_seconds() / 3600
                if hrs <= 1 or hrs > days * 24:
                    continue
            try:
                bid, ask = float(m.get("bestBid") or 0), float(m.get("bestAsk") or 1)
            except (TypeError, ValueError):
                continue
            if float(m.get("volume") or 0) < 3000 or ask - bid > (BO_MAX_SPREAD if bo else 0.02):
                continue
            toks = json.loads(m.get("clobTokenIds") or "[]")
            outs = json.loads(m.get("outcomes") or '["Yes","No"]')
            for side, cost in (("YES", ask), ("NO", round(1 - bid, 4))):
                gross = (1 - cost) / cost
                in_band = lo_ret <= gross <= hi_ret          # the user's 2-3% band
                near = (0.004 <= gross < lo_ret) or (hi_ret < gross <= 0.10)
                if cost < 0.90 or not (in_band or near):   # cost floor aligned to amended band 0.93→0.90 (owner 2026-12-25, §4/§10); advisory context only
                    continue
                label = "Yes" if side == "YES" else "No"   # outcomes are title-case
                idx = outs.index(label) if label in outs else None
                if idx is None or idx >= len(toks):
                    continue
                if not in_band:                              # context only, no depth RPC yet
                    near_miss.append({
                        "question": q[:90], "side": side, "cost": cost,
                        "gross_ret_pct": round(100 * gross, 2),
                        "band_gap_pct": round(100 * (lo_ret - gross if gross < lo_ret
                                                      else gross - hi_ret), 2),
                        "hours_to_end": round(hrs, 1) if hrs is not None else None,
                        "token": toks[idx], "context_only": True,
                    })
                    continue
                depth = book_depth(toks[idx], cost)
                need_depth = max(min_depth, BO_MIN_DEPTH) if bo else min_depth
                if not (depth == depth) or depth < need_depth:
                    continue
                row = {
                    "slug": m.get("slug"),
                    "question": q[:90], "event": etitle[:60], "side": side, "cost": cost,
                    "bid": bid, "ask": ask, "gross_ret_pct": round(100 * gross, 2),
                    "per_day_pct": round(100 * gross / max((hrs or 48) / 24, 0.25), 2),
                    "hours_to_end": round(hrs, 1) if hrs is not None else None,
                    "volume_usd": round(float(m.get("volume") or 0)),
                    "depth_sh": round(depth), "neg_risk": bool(m.get("negRisk")), "token": toks[idx],
                }
                if bo:
                    row["sleeve"] = "box-office"
                if hrs is None:
                    row["timing"] = "gamma endDate stale/missing - verify <72h from question text"
                    undated.append(row)
                else:
                    dated.append(row)
    dated.sort(key=lambda c: -c["gross_ret_pct"])
    undated.sort(key=lambda c: -c["gross_ret_pct"])
    near_miss.sort(key=lambda c: c["band_gap_pct"])   # nearest misses on both sides
    kept = []
    for c in near_miss[:8]:   # context rows are informational: report depth, don't gate on it
        depth = book_depth(c["token"], c["cost"])
        c["depth_sh"] = round(depth) if depth == depth else None
        kept.append(c)
    return dated[:8] + undated[:4], kept, len(evs)


# ------------------------------------------------------------ portfolio ----
def portfolio(funder):
    try:
        poss = get(f"{DATA}/positions", {"user": funder, "limit": 500}).get("data") or []
        open_pos = [p for p in poss if str(p.get("status", "")).upper() == "OPEN"
                    and float(p.get("current_value") or 0) > 0.5]
        open_pos.sort(key=lambda p: -float(p.get("current_value") or 0))
        return [{"market": (p.get("title") or "")[:70], "side": p.get("outcome"),
                 "value": round(float(p.get("current_value") or 0), 2),
                 "avg": round(float(p.get("avg_price") or 0), 3),
                 "mark": round(float(p.get("current_price") or 0), 3)} for p in open_pos[:14]], \
               round(sum(float(p.get("current_value") or 0) for p in open_pos), 2)
    except Exception as e:
        print("portfolio lookup failed:", str(e)[:120])
        return [], None


# ------------------------------------------------------------------ llm ----
SYSTEM = """You are a senior prediction-market risk analyst for a small ($1.5k) live Polymarket book.
Rules of the book: maker/post-only orders only (zero fees); a moved price may be
chased ONLY if it still passes every gate at the live quote (return band, cost ceiling,
spread, depth, horizon) and the move looks mechanical (decay/queue) rather than informed
(news/estimates) — informed repricings are stood down even if nominally in band,
keep >= $30 uncommitted cash reserve, no single binary may exceed ~20% of equity,
prefer short-dated carry over directional bets.
Review each candidate market for: (a) probability the near-certain gain actually
realises (resolution-source clarity, dispute/UMA risk, news risk inside the window),
(b) the compounded risk it adds to the stated existing portfolio (concentration,
correlated events, liquidity to exit), (c) a verdict ENTER (with USD size within
spendable cash) or SKIP, with a one-line reason. Then give a short overall plan.
Candidates with hours_to_end=null carry a stale gamma endDate: ENTER them only if
the question text itself implies resolution within 72 hours; otherwise SKIP.
near_miss_context entries are OUTSIDE the return band (context only): never ENTER
them; you may mention them once as "what the window actually offers".
Box-office sleeve (candidates tagged "sleeve":"box-office") — measured rules from a
271-market calibration study, treat as hard constraints: buy ONLY the >=0.95 favourite
side (longshot YES legs are statistically overpriced: 0 wins in 149 at 2-10c); these
books are wide (~5c spread) so ENTER only with a maker bid at or below the displayed
bid, never at ask; cap $75 per film across all its legs; prefer legs whose bracket
boundary is not the one the current trade price sits nearest to (estimate-vs-final
revision is the paid risk); resolution source is Box Office Mojo (low dispute risk).
Be concise and concrete; use plain markdown, no preamble."""


def llm_review(payload):
    key = env(STD_ENV, "OPENROUTER_API_KEY") or os.environ.get("OPENROUTER_API_KEY")
    if not key:
        return None, "no OpenRouter key"
    body = json.dumps({"model": MODEL, "temperature": 0.2, "max_tokens": 8000,
                       "messages": [{"role": "system", "content": SYSTEM},
                                    {"role": "user", "content": payload}]}).encode()
    for attempt in range(2):  # thinking models can spend the budget on reasoning
        req = urllib.request.Request("https://openrouter.ai/api/v1/chat/completions", data=body,
                                     headers={"Authorization": f"Bearer {key}",
                                              "Content-Type": "application/json",
                                              "HTTP-Referer": "https://polymarket.local",
                                              "X-Title": "carry-advisor"})
        try:
            j = json.load(urllib.request.urlopen(req, timeout=180))
            _acc_llm_usage(j)   # owner ruling 2026-12-28: bill every attempt, success or empty
            content = (j["choices"][0]["message"] or {}).get("content")
            if content and content.strip():
                return content, None
            err = "empty completion (reasoning budget?)"
        except Exception as e:
            try:
                err = str(e)[:200]
                if hasattr(e, "read"):
                    err = e.read().decode()[:300]
            except Exception:
                err = str(e)[:200]
    return None, err


def telegram(text):
    token = env(TG_ENV, "TELEGRAM_BOT_TOKEN")
    chat = env(TG_ENV, "TELEGRAM_ALLOWED_USER_ID") or env(TG_ENV, "TELEGRAM_HOME_CHANNEL") or env(TG_ENV, "TELEGRAM_ALLOWED_USERS").split(",")[0]
    data = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=data)
    try:
        return bool(json.load(urllib.request.urlopen(req, timeout=30)).get("ok"))
    except Exception as e:
        print("telegram error:", str(e)[:150])
        return False


def main():
    days = 3.0
    if "--days" in sys.argv:
        days = float(sys.argv[sys.argv.index("--days") + 1])
    lo, hi = 0.018, 0.032
    if "--lo" in sys.argv:
        lo = float(sys.argv[sys.argv.index("--lo") + 1])
    if "--hi" in sys.argv:
        hi = float(sys.argv[sys.argv.index("--hi") + 1])
    now = dt.datetime.now(dt.UTC)

    raw, reserved, spendable, n_orders, funder = funds()
    cands, nm, n_events = scan(days, lo, hi)
    pos, pos_value = portfolio(funder)
    print(f"scan @ {now:%Y-%m-%d %H:%M} UTC | events={n_events} | window<={days:g}d | "
          f"return band {lo:.1%}-{hi:.1%} | candidates={len(cands)} | near-miss context={len(nm)}")
    for c in cands:
        h = f"{c['hours_to_end']:5.1f}h" if c["hours_to_end"] is not None else "  n/a "
        tag = " [BO]" if c.get("sleeve") == "box-office" else ""
        print(f"  {c['gross_ret_pct']:5.2f}% ({c['per_day_pct']:5.2f}%/d) {c['side']:3s} "
              f"@ {c['cost']:.3f} in {h} depth {c['depth_sh']:>5} sh{tag} | {c['question'][:60]}")
    for c in nm:
        print(f"  [near-miss] {c['gross_ret_pct']:5.2f}% {c['side']:3s} @ {c['cost']:.3f} | {c['question'][:60]}")
    print(f"funds: raw ${raw if raw is not None else float('nan'):,.2f} | reserved "
          f"${reserved if reserved is not None else float('nan'):,.2f} ({n_orders} orders) | "
          f"spendable ${spendable if spendable is not None else float('nan'):,.2f} | "
          f"positions ${pos_value if pos_value is not None else float('nan'):,.2f}")

    payload = json.dumps({
        "now_utc": now.strftime("%Y-%m-%d %H:%M"),
        "funds": {"raw_usdc": raw, "reserved_by_resting_buys": reserved,
                  "spendable_usdc": round(spendable, 2) if spendable is not None else None,
                  "reserve_rule": "keep >= $30 uncommitted"},
        "open_positions_value_usd": pos_value,
        "open_positions_top": pos[:10],
        "candidates": cands[:8],
        "near_miss_context": nm[:5],
    }, indent=1)
    review, err = llm_review(payload)
    if review is None:
        print("LLM review failed:", err)
        review = (f"_LLM evaluation unavailable ({err}). Rule-based fallback: only enter candidates "
                  f"with depth>=40sh, spread<=2c, hours_to_end>=12 and per_day>=1.2%; size <= spendable-$30 "
                  f"split evenly; everything else skip._")

    # bug-hunt fix 2026-12-12: funds()/portfolio() return None on API failure — the old
    # f-strings formatted None with :,.2f and crashed the whole 08:00 advisory run.
    def _usd(v):
        return f"${v:,.2f}" if v is not None else "n/a"
    _spend_seg = fmt_llm_spend()
    head = (f"💼 Carry advisor {now:%m-%d %H:%M} UTC\n"
            f"Funds: {_usd(raw)} raw / {_usd(reserved)} reserved / {_usd(spendable)} spendable; "
            f"open positions {_usd(pos_value)}\n"
            f"Scan: {len(cands)} in-band markets in <={days:g}d ({lo:.0%}-{hi:.0%}), "
            f"{len(nm)} near-miss for context\n"
            + (f"LLM spend: {_spend_seg}\n" if _spend_seg else "")
            + "\n")
    msg = (head + review)[:3900]
    ok = telegram(msg)
    print(f"\ntelegram sent: {ok}")
    print("\n--- message sent ---\n" + msg)


if __name__ == "__main__":
    main()
