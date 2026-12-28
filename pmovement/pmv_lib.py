#!/usr/bin/env python3
"""pmovement core library — STANDALONE: talks only to public Polymarket/Binance
APIs and the owner's existing credential FILES (SMTP, OpenRouter) which it parses
at runtime and never echoes. No order placement anywhere (paper-only by design).

Pieces:
  cfg()            config.json access
  http_json()      GET with retries
  universe()       gamma events -> market views (tags, negRisk, books-lite fields)
  history()        data-api v2 prices-history (5-min points, ~30d)
  book()           clob /book for one token (bid/ask/depth/tick)
  spot()/klines()  binance public reference feed
  llm()            openrouter chat (E1 decided-check)
  send_email()     SMTP digest (creds parsed from the standalone scheduled-jobs gmail-smtp env)
  ledger_*         JSONL append-only bracket ledger
"""
import json
import math
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
GAMMA = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"
DATA = "https://data-api.polymarket.com/v2"
BINANCE = "https://api.binance.com"
# uninstall-plan D9 repoint (owner GO 2026-12-25): standalone credential files replace
# the former Hermes-tree env/config (SMTP extraction values probed identical pre-patch).
STD_ENV = os.path.expanduser("~/.config/scheduled-jobs/env")                  # OpenRouter + shared keys
STD_ENV_FILE = os.path.expanduser("~/.config/scheduled-jobs/gmail-smtp.env")   # MCP_EMAIL_* SMTP creds
LEDGER = os.path.join(HERE, "brackets.jsonl")
REJECTS = os.path.join(HERE, "rejects.jsonl")
SNAPS = os.path.join(HERE, "snapshots.jsonl")
OUT = os.path.join(HERE, "out")
UA = {"User-Agent": "pmovement-advisor/1.0 (paper-only)"}

_CFG = None


def cfg():
    global _CFG
    if _CFG is None:
        with open(os.path.join(HERE, "config.json")) as f:
            _CFG = json.load(f)
    return _CFG


def env(path, key, default=""):
    try:
        for line in open(path):
            s = line.strip()
            if s.startswith(key + "="):
                return s.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return default


def http_json(url, params=None, tries=3, timeout=30):
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(0.7 * (i + 1))
    raise RuntimeError(f"http fail {url[:90]}: {last}")


def now_ts():
    return int(time.time())


def iso(ts):
    return time.strftime("%Y-%m-%d %H:%M", time.gmtime(ts)) + "Z"


# --------------------------------------------------------------- universe ----
SPORT_RE_OK = True  # tag-based exclusion happens in universe()


def _jload(s, default):
    if s is None:
        return default
    try:
        return json.loads(s) if isinstance(s, str) else s
    except Exception:  # noqa: BLE001
        return default


def universe(max_markets=260, include_closed_for=None):
    """Active events (ordered by 24h volume) -> flat list of market views.
    A market view carries: question, slug, end_ts, volume24hr, tokens {YES,NO},
    bestBid/Ask/spread/tick, negRisk, tags, event title, strike (parsed)."""
    c = cfg()["universe"]
    out, seen = [], set()
    for page in range(c["events_pages"]):
        evs = http_json(f"{GAMMA}/events", {
            "closed": "false", "active": "true", "archived": "false",
            "order": "volume24hr", "ascending": "false",
            "limit": c["page_limit"], "offset": page * c["page_limit"]})
        if not evs:
            break
        for e in evs:
            tags = [str(t.get("slug", "")).lower() for t in e.get("tags", [])]
            if include_closed_for is None and any(t in c["exclude_sports_tags"] for t in tags):
                continue
            for m in e.get("markets", []):
                mv = market_view(e, m, tags)
                if mv and mv["slug"] not in seen:
                    seen.add(mv["slug"])
                    out.append(mv)
        if len(out) >= max_markets * 3:
            break
    out = [m for m in out if pass_universe(m)]
    # de-dup multi-shares slugs and keep liquidity ordering
    out.sort(key=lambda x: -x["vol24"])
    return out[:max_markets]


STRIKE_RE = re.compile(r"(?:above|hit|reach|exceed|touch|between)\s+\$?([\d,]+(?:\.\d+)?)", re.I)


def market_view(e, m, tags):
    toks = _jload(m.get("clobTokenIds"), [])
    outs = [str(o) for o in _jload(m.get("outcomes"), [])]
    if len(toks) < 2 or len(outs) < 2:
        return None
    end = m.get("endDate") or ""
    try:
        end_ts = int(time.mktime(time.strptime(end[:19], "%Y-%m-%dT%H:%M:%S")))
    except Exception:  # noqa: BLE001
        end_ts = None
    q = m.get("question", "")
    st = STRIKE_RE.search(q)
    strike = float(st.group(1).replace(",", "")) if st else None
    return {
        "event": e.get("title", ""), "slug": m.get("slug", ""), "question": q,
        "condition": m.get("conditionId", ""), "end_ts": end_ts, "end_raw": end,
        "vol24": float(m.get("volume24hr") or 0), "liq": float(m.get("liquidity") or 0),
        "tokens": dict(zip([o.lower() for o in outs], toks)),
        "bid": m.get("bestBid"), "ask": m.get("bestAsk"), "spread": m.get("spread"),
        "tick": float(m.get("orderPriceMinTickSize") or 0.01),
        "neg_risk": bool(e.get("negRisk")) or bool(m.get("enableNegRisk")),
        "tags": tags, "strike": strike, "last_trade": m.get("lastTradePrice"),
    }


def pass_universe(m):
    c = cfg()["universe"]
    if m["vol24"] < c["min_volume24hr"]:
        return False
    if re.search(c["exclude_regex"], m["question"], re.I):
        return False
    if not m["end_ts"]:
        return False
    if m["end_ts"] - now_ts() < c["min_end_hours"] * 3600:
        return False
    return True


# --------------------------------------------------------------- history -----
_hist_cache = {}


def history(token_id, days=30, upto=None, memo=True):
    """[(ts, px)] ascending at ~5-min resolution. data-api v2 hard-rejects spans
    >= ~20d and silently coarsens > 7d, so we fetch in <= 6-day chunks and merge."""
    upto = upto or now_ts()
    key = (token_id, days, (upto // 3600) if memo else upto)
    if memo and key in _hist_cache:
        return _hist_cache[key]
    start = upto - days * 86400
    chunk = 6 * 86400
    pts = {}
    t = start
    while t < upto:
        end = min(t + chunk, upto)
        try:
            j = http_json(f"{DATA}/prices-history",
                          {"token_id": token_id, "start": t, "end": end}, tries=2, timeout=45)
            raw = j.get("data") if isinstance(j, dict) else j
            for p in raw or []:
                pts[int(p["timestamp"])] = float(p["price"])
        except Exception:  # noqa: BLE001
            pass
        t = end
        if t < upto:
            time.sleep(0.05)
    out = [(ts, p) for ts, p in sorted(pts.items()) if 0.0 <= p <= 1.0]
    if memo:
        _hist_cache[key] = out
    return out


def book(token_id):
    """live top-of-book: bid, ask, depth_bid_usd@bid, tick."""
    try:
        b = http_json(f"{CLOB}/book", {"token_id": token_id}, tries=2, timeout=20)
    except Exception:  # noqa: BLE001
        return None
    bids = [(float(x["price"]), float(x["size"])) for x in b.get("bids", [])]
    asks = [(float(x["price"]), float(x["size"])) for x in b.get("asks", [])]
    if not bids or not asks:
        return {"bid": None, "ask": None, "depth_bid_usd": 0, "tick": float(b.get("tick_size") or 0.01)}
    return {"bid": max(p for p, _ in bids), "ask": min(p for p, _ in asks),
            "depth_bid_usd": sum(p * s for p, s in bids if p >= max(x[0] for x in bids) - 1e-9),
            "tick": float(b.get("tick_size") or 0.01)}


# --------------------------------------------------------------- reference ---
def spot(symbol):
    try:
        return float(http_json(f"{BINANCE}/api/v3/ticker/price", {"symbol": symbol})["price"])
    except Exception:  # noqa: BLE001
        return None


def klines(symbol, interval="5m", days=30):
    out, end = [], now_ts()
    start = end - days * 86400
    while start < end:
        try:
            chunk = http_json(f"{BINANCE}/api/v3/klines",
                              {"symbol": symbol, "interval": interval,
                               "startTime": start * 1000, "limit": 1000}, tries=2)
        except Exception:  # noqa: BLE001
            break
        if not chunk:
            break
        out += [(int(k[0] // 1000), float(k[4])) for k in chunk]
        start = int(chunk[-1][0] // 1000) + 1
        time.sleep(0.15)
        if len(chunk) < 1000:
            break
    return out


# --------------------------------------------------------------- llm ---------
LLM_SYS = (
    "You are a prediction-market audit bot for a strict paper-trading engine. "
    "A leg is DECIDED only if the real-world outcome is already fixed by math/logistics "
    "(count finished / official print published / threshold already crossed and the metric "
    "cannot revert / date passed) and resolution is ministerial paperwork from a clean "
    "single source, with no live dispute, recount, or pending announcement that could flip it. "
    "Answer exactly one line: DECIDED | NOT_DECIDED | UNCERTAIN — reason (max 25 words).")


# --- LLM spend accounting (owner ruling 2026-12-28 ~22:3xZ; same semantics as carry_advisor's
# copy — kept identical so both end-of-run outputs round and disclose the same way). Accumulator
# is process-wide: every llm() call in a script's run folds in here, including failed/empty
# completions (reasoning burns budget). Pricing probed live 2026-12-28 via openrouter
# /api/v1/models for qwen/qwen4-35b-a3b (the configured engine model): prompt $0.00000002/tok,
# completion $0.00000015/tok. Explicit response cost wins when present; unknown model pricing
# degrades to tokens-only disclosure; unmeasured responses counted, never silently dropped.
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
    whole cents (conservative), 'est.' labelled."""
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
        try:
            mdl = (cfg().get("llm") or {}).get("model", "")
        except Exception:
            mdl = ""
        p = LLM_PRICES.get(mdl)
        if p:
            usd = u["prompt_tokens"] * p[0] + u["completion_tokens"] * p[1]
            parts.append(f"≈{int(math.ceil(round(usd * 100.0, 6)))}¢ est.")
        else:
            parts.append("cents n/a (model pricing unknown)")
    if u["unmeasured"]:
        parts.append(f"+{u['unmeasured']} unmeasured call(s)")
    return " · ".join(parts) if parts else f"{u['calls']} call(s), usage unreported"


def llm(prompt):
    key = env(STD_ENV, "OPENROUTER_API_KEY")
    if not key:
        return None
    body = json.dumps({
        "model": cfg()["llm"]["model"], "temperature": 0.1, "max_tokens": 1200,
        "messages": [{"role": "system", "content": LLM_SYS},
                     {"role": "user", "content": prompt}]}).encode()
    req = urllib.request.Request("https://openrouter.ai/api/v1/chat/completions", data=body,
                                 headers={"Authorization": f"Bearer {key}",
                                          "Content-Type": "application/json",
                                          "HTTP-Referer": "https://pmovement.local",
                                          "X-Title": "pmovement-e1"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            j = json.load(r)
        _acc_llm_usage(j)   # owner ruling 2026-12-28: bill every call, success or empty
        return ((j.get("choices") or [{}])[0].get("message") or {}).get("content")
    except Exception:  # noqa: BLE001
        return None


# --------------------------------------------------------------- ledger ------
def ledger_append(row):
    row["ts_write"] = now_ts()
    with open(LEDGER, "a") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def ledger_read():
    rows = []
    if os.path.exists(LEDGER):
        for line in open(LEDGER):
            try:
                rows.append(json.loads(line))
            except Exception:  # noqa: BLE001
                pass
    return rows


def ledger_latest_state():
    """dict id -> last row (append-only log, last record wins)."""
    st = {}
    for r in ledger_read():
        st[r["id"]] = r
    return st


def rejects_append(ts_row):
    with open(REJECTS, "a") as f:
        f.write(json.dumps(ts_row, ensure_ascii=False) + "\n")


def snaps_append(row):
    with open(SNAPS, "a") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


# --------------------------------------------------------------- email -------
def smtp_cfg(key):
    # uninstall-plan D9 repoint (2026-12-25): KEY=VALUE standalone file replaces the
    # former Hermes-tree YAML scan (values verified identical pre-patch).
    try:
        for line in open(STD_ENV_FILE):
            t = line.strip()
            pref = f"MCP_EMAIL_{key}="
            if t.startswith(pref) and not t.startswith("#"):
                return t.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return None


def send_email(subject, html, plain):
    import smtplib
    from email.mime.multipart import MIMEMultipart
    from email.mime.text import MIMEText
    host, port = smtp_cfg("SMTP_HOST"), int(smtp_cfg("SMTP_PORT") or 587)
    user, pw = smtp_cfg("ADDRESS"), smtp_cfg("PASSWORD")
    if not (host and user and pw):
        print("EMAIL: missing smtp config")
        return False
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = user
    msg["To"] = cfg()["email"].get("to") or user
    msg.attach(MIMEText(plain, "plain", "utf-8"))
    msg.attach(MIMEText(html, "html", "utf-8"))
    try:
        with smtplib.SMTP(host, port, timeout=60) as srv:
            srv.starttls()
            srv.login(user, pw)
            srv.send_message(msg)
        return True
    except Exception as e:  # noqa: BLE001
        print("EMAIL fail:", str(e)[:160])
        os.makedirs(OUT, exist_ok=True)
        with open(os.path.join(OUT, f"mail_{now_ts()}.html"), "w") as f:
            f.write(html)
        return False


# --------------------------------------------------------------- math --------
def px_stats(series):
    """series [(ts,px)] -> dict with hourly slope, max 5-min-ish jump, hourly MAE,
    median, stability-ish smoothness R2 of linear fit."""
    if len(series) < 12:
        return None
    n = len(series)
    t0 = series[0][0]
    xs = [(t - t0) / 3600.0 for t, _ in series]
    ys = [p for _, p in series]
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs) or 1e-9
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    slope = sxy / sxx
    ss_tot = sum((y - my) ** 2 for y in ys) or 1e-12
    pred = [my + slope * (x - mx) for x in xs]
    ss_res = sum((y - pr) ** 2 for y, pr in zip(ys, pred))
    r2 = 1 - ss_res / ss_tot
    max_jump = max(abs(b - a) for a, b in zip(ys, ys[1:]))
    mae = sum(abs(b - a) for a, b in zip(ys, ys[1:])) / max(1, n - 1)
    return {"slope_hr": slope, "r2": r2, "max_jump": max_jump, "mae_step": mae,
            "med": sorted(ys)[n // 2], "last": ys[-1], "first": ys[0]}


def side_series(hist_yes, side):
    """price series for the token we would hold (YES = px, NO = 1-px)."""
    if side == "yes":
        return hist_yes
    return [(t, 1.0 - p) for t, p in hist_yes]


def bid_id(engine, slug, now):
    import zlib
    return f"F-{engine}-{zlib.crc32(slug.encode()) & 0xffffff:06x}-{now}"


def round_to_tick(px, tick, up=False):
    steps = px / tick
    import math
    return round((math.ceil(steps - 1e-9) if up else math.floor(steps + 1e-9)) * tick, 6)
