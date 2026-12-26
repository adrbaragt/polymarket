#!/usr/bin/env python3
"""Crypto ladder collector — hourly-grade book snapshots + ground-truth resolution
for Polymarket's price-ladder events ("What price will Bitcoin hit in 2026?",
"BTC above $95k on December 13", FDV launches, ...).

Why this exists: the elections collector proved that EXACT simultaneous books +
mechanical ground truth is the best strategy-grading instrument we have. Crypto
ladders are the same instrument for the venue's highest-volume, 24/7 market:
cross-sectional structure (strike ladders / term windows inside one event),
free exact labels (oracle resolution), and an external reference feed (Binance)
to study latency against.

Screens (measured 2026-12-12: 27 qualifying events, 366 open legs, ~$2.6M/day):
  event is crypto-tagged, has >= MIN_LEGS open markets, and >= MIN_EVENT_VOL
  summed 24h volume. Every open leg of a qualifying event is captured (dead
  legs are structure, not noise).

Per run (default, what cron does):
  1. disk guard: skip capture below DISK_GUARD_MB free (log skipped_disk run)
  2. keyset-walk active crypto events (tag_slug IS honoured on /events)
  3. screen -> upsert events + markets (strike parsed from question)
  4. CLOB /book per YES token -> one snapshot row (one-sided books recorded,
     two_sided flag; never fabricated quotes)
  5. resolution sweep: DB events not seen active for >= RESO_AFTER_H get one
     /events?slug= lookup per run (cap RESO_LOOKUPS_PER_RUN) -> legs get
     status=closed + resolved_prices=outcomePrices (the ground truth)
  6. poll_runs audit row

Retention (--downsample, weekly cron):
  snapshots older than DOWNSAMPLE_DAYS are thinned to the FIRST row per
  (market, UTC hour); 5-min trajectory detail is dropped, hourly skeleton
  kept forever. VACUUM only when free space allows (> 2.5x DB size).

Gotchas encoded (see ../polymarket_skill.md):
  - /markets?slug= and condition_ids are SILENTLY IGNORED / return empty:
    all lookups go through /events?slug= (verified 2026-12-12).
  - Gamma limit>50 -> 406: keyset pages of 50.
  - CLOB books: string prices, unordered, one-sided normal.
  - read-only: no orders, no keys, ever.

Usage:
  python3 crypto_ladder_collector.py               # one capture run (cron)
  python3 crypto_ladder_collector.py --dry-run     # screen only, no writes
  python3 crypto_ladder_collector.py --limit-events 4   # test runs
  python3 crypto_ladder_collector.py --downsample  # retention pass
  python3 crypto_ladder_collector.py --status      # DB report
  python3 crypto_ladder_collector.py --db PATH     # alternate DB (testing)
"""
import argparse
import json
import os
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB = os.path.join(HERE, "data", "ladders.db")
LOCK = os.path.join(HERE, "data", "collector.lock")
GAMMA = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"
UA = {"User-Agent": "ladder-collector/1.0 (read-only)"}

MIN_LEGS = 6              # open markets per event
MIN_EVENT_VOL = 5000.0    # summed volume24hr per event ($)
MAX_PAGES = 15            # keyset pages per run (50 events each)
RESO_AFTER_H = 6          # sweep events unseen-active this long
RESO_LOOKUPS_PER_RUN = 20
DISK_GUARD_MB = 600       # capture mode only; downsample always runs
DOWNSAMPLE_DAYS = 45      # thin 5-min detail older than this to hourly
VACUUM_MULT = 2.5         # VACUUM only if free > 2.5 x DB size

STRIKE_RE = re.compile(
    r"(?:above|hit|reach|exceed|touch|between|over|under|below|dip to|dips to|"
    r"fall to|falls to|drop to|drops to|break|passes)\s+\$?"
    r"([\d,]+(?:\.\d+)?)\s*([kmb])?\b", re.I)
ASSETS = (("bitcoin", "BTC"), ("btc", "BTC"), ("ethereum", "ETH"), ("eth", "ETH"),
          ("solana", "SOL"), ("sol", "SOL"), ("xrp", "XRP"), ("dogecoin", "DOGE"),
          ("doge", "DOGE"), ("bnb", "BNB"), ("hyperliquid", "HYPE"), ("hype", "HYPE"))

# ---- extended families (--families mode, 2026-12-26) -----------------------
# Non-crypto observable-series ladders from polymarket_ladder_scan.md Tier 1.
# Research capture: looser thresholds than the crypto trade screen, hourly
# cadence, bounded fetches. Ground truth comes from the same resolution sweep.
FAMILY_MIN_LEGS = 3         # open markets per event — research capture is looser
                            # than the trade screen: touched-ladders retire legs as
                            # levels resolve, so structural thinness is expected
FAMILY_MIN_VOL = 300.0      # summed volume24hr ($) — dead books are structure too
FAMILY_FETCH_CAP = 170      # max /events?slug= fetches per families run (global).
                            # 140->170 (2026-12-26): measured pre-stocks consumption
                            # ~103/run + stocks cap_per 50 = 153, leaves headroom
FAMILY_FETCH_CAP_PER = 30   # per-family sub-cap so big families can't starve others
                            # (per-spec override: spec["cap_per"] — 'stocks' uses 50)
FAMILY_CACHE = os.path.join(HERE, "data", "family_cache.json")
FAMILY_SEARCH_TTL_H = 6     # re-run public-search per family at most this often

# Structural exclusion: classes that own other pipelines or are out of scope.
# Tag-based first (gamma tags), title/slug regex backstop. Every pattern here
# must be tested against known members of the class it excludes (skill 7.6).
# Deliberately NOT excluded (verified 2026-12-26 against live events):
#  - 'geopolitics': all Hormuz/Bab-el-Mandeb strait events carry it (target family)
#  - 'politics': Elon/Trump tweet-count AND treasury-yield events carry it
# The per-family include regexes are the real gate; the tag net only stops
# cross-family search leakage (e.g. election tallies leaking into count queries).
TAG_EXCLUDE = {"crypto", "sports", "elections"}
EXCLUDE_RE = re.compile(
    r"(\bbitcoin\b|\bethereum\b|\bsolana\b|\bripple\b|\bdogecoin\b|\bcardano\b|"
    r"\bbtc\b|\beth\b|\bsol\b|\bxrp\b|\bdoge\b|\bbnb\b|"
    # stock weeklies: OWNED by the 'stocks' family below (added 2026-12-26) —
    # the old ticker+week-of exclusion clause is retired; class coverage now
    # rests on the equities tag route + per-family include net (self-tested)
    # owned by gpu_markets pipeline
    r"rental price|\bocpi\b|\bb200\b|\bh200\b|\bh100\b|\bb300\b|gpu |nvidia grid|"
    # owned by the boxoffice sleeve; weekly re-launch family
    r"box office|opening weekend|domestic gross|"
    # Fed policy / Tier-2 print-date families (consensus-vs-ladder, not path)
    r"fed funds|rate cut|cut rates|rates? cut|fomc|interest rate|\bcpi\b|inflation|"
    r"gdp|unemployment|payroll|"
    # weather beyond city daily-high temps
    r"hurricane|named storm|snowfall|first freeze|"
    # sports backstop (team/match patterns per skill 7.6; tags are the primary net)
    r"win the match|exact score|\b(nba|nfl|mlb|nhl|premier league|ucl)\b)", re.I)

FAMILY_SPECS = (
    {"name": "temps",
     "queries": ("highest temperature", "temperature today"),
     "include": re.compile(r"highest[- ]temp", re.I)},
    {"name": "straits",
     "queries": ("ship-traffic-through-the", "peak-daily-ship-traffic",
                 "7-day-average-ship-traffic", "avgpt-of-ships-transiting"),
     "include": re.compile(r"ships? (through|transiting)|strait of|"
                           r"hormuz|suez|panama canal|malacca|bab-el-mandeb", re.I)},
    {"name": "treasury",
     "queries": ("treasury yield", "how high will yield"),
     "include": re.compile(r"treasury[- ]yield|yield go (before|above|below)|"
                           r"how (high|low) will (the )?\d+-year", re.I)},
    {"name": "lakes",
     "queries": ("lake mead", "lake powell"),
     "include": re.compile(r"lake[- ](mead|powell)", re.I)},
    {"name": "quakes",
     "queries": ("earthquake", "magnitude earthquake"),
     "include": re.compile(r"earthquake|\bm\d(\.\d)?\+", re.I)},
    {"name": "tweets",
     "queries": ("musk tweets", "truth social posts"),
     "include": re.compile(r"\btweets?\b|truth social", re.I)},
    {"name": "volcanoes",
     "queries": ("volcanic eruption", "eruption vei"),
     "include": re.compile(r"volcan|\beruption|\bvei\b", re.I)},
    # tag-route family: keyset walk of one gamma tag (full events, markets nested;
    # no slug cache / per-slug fetch). Stock weeklies live under 'equities' among
    # milestone markets — the include net isolates the weekly ladder template.
    # Templates observed live 2026-12-26: "What will {Name} ({SYM}) hit Week of
    # {date}?", "Will {Name} ({SYM}) finish week of {date} above___?" and
    # "{SYM} closes week of {date} at ___?" (all 45 live 'week of' equities
    # events pass this net — verified; keyword group has NO trailing \b so
    # closes/hits/targets match). Non-weekly equities (market caps, earnings)
    # fail both alternatives; crypto/sports/election look-alikes are caught by
    # TAG_EXCLUDE (verified: 'Best performing coin: week of …' carries crypto tags).
    {"name": "stocks",
     "tag": "equities",
     "queries": (),
     # 45 active weeklies measured 2026-12-26; the cap must cover the whole
     # candidate list or the tail starves forever (walk order is stable) —
     # pre-fix cap 30 left idx>=30 unfetched: 15 of 45, template-biased.
     "cap_per": 50,
     "include": re.compile(r"\b(finish|hit|close|target)[^?]{0,60}\bweek of\b|"
                           r"\bweek of\b[^?]{0,40}\b(above|below|end)\b", re.I)},
)



def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())


def http_json(url, params=None, tries=2, timeout=25):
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
            time.sleep(0.5 * (i + 1))
    raise RuntimeError(f"http fail {url[:90]}: {last}")


def free_mb():
    st = os.statvfs("/")
    return st.f_bavail * st.f_frsize // (1 << 20)


def parse_strike(question):
    m = STRIKE_RE.search(question or "")
    if not m:
        return None
    v = float(m.group(1).replace(",", ""))
    suf = (m.group(2) or "").lower()
    return v * {"k": 1_000, "m": 1_000_000, "b": 1_000_000_000}.get(suf, 1)


def parse_asset(text):
    low = (text or "").lower()
    for kw, sym in ASSETS:
        if re.search(rf"\b{kw}\b", low):
            return sym
    return None


def parse_end_ts(raw):
    try:
        return int(time.mktime(time.strptime(raw[:19], "%Y-%m-%dT%H:%M:%S")))
    except Exception:  # noqa: BLE001
        return None


SCHEMA = """
CREATE TABLE IF NOT EXISTS events(
  event_slug TEXT PRIMARY KEY, event_id TEXT, title TEXT, asset TEXT,
  first_seen_at TEXT, last_seen_at TEXT,
  status TEXT DEFAULT 'active',          -- active/closed/gone
  check_misses INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS markets(
  market_id TEXT PRIMARY KEY, event_slug TEXT, question TEXT, market_slug TEXT,
  strike REAL, window_end_ts INTEGER, condition_id TEXT, clob_token_ids TEXT,
  outcomes TEXT, price_tick_size REAL, min_order_size REAL, neg_risk INTEGER,
  volume24_at_entry REAL, first_seen_at TEXT, last_seen_at TEXT,
  status TEXT DEFAULT 'open',            -- open/closed
  resolved_prices TEXT, resolved_at TEXT);
CREATE TABLE IF NOT EXISTS snapshots(
  snapshot_id INTEGER PRIMARY KEY, market_id TEXT, run_id INTEGER,
  captured_at TEXT, best_bid REAL, best_ask REAL, spread REAL, midpoint REAL,
  last_trade_price REAL, volume_24h REAL, two_sided INTEGER);
CREATE TABLE IF NOT EXISTS poll_runs(
  run_id INTEGER PRIMARY KEY, started_at TEXT, finished_at TEXT,
  events_scanned INTEGER, markets_seen INTEGER, snapshots_written INTEGER,
  status TEXT, error TEXT);
CREATE INDEX IF NOT EXISTS idx_snap_market ON snapshots(market_id, captured_at);
CREATE INDEX IF NOT EXISTS idx_snap_time ON snapshots(captured_at);
CREATE INDEX IF NOT EXISTS idx_mkt_event ON markets(event_slug);
"""


def connect(db_path):
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    db = sqlite3.connect(db_path, timeout=30)
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript(SCHEMA)
    # migration: family tagging (additive, safe on the 400MB+ production db)
    cols = {r[1] for r in db.execute("PRAGMA table_info(events)")}
    if "family" not in cols:
        db.execute("ALTER TABLE events ADD COLUMN family TEXT")
        db.execute("UPDATE events SET family='crypto' WHERE family IS NULL")
        db.commit()
    return db


def walk_active_events():
    """[(event dict)] via keyset (limit 50; >50 -> 406)."""
    out, cursor = [], None
    for _ in range(MAX_PAGES):
        p = {"limit": 50, "closed": "false", "active": "true", "tag_slug": "crypto"}
        if cursor:
            p["after_cursor"] = cursor
        j = http_json(GAMMA + "/events/keyset", p)
        evs = j.get("events", []) if isinstance(j, dict) else (j or [])
        out += [e for e in evs if isinstance(e, dict)]
        cursor = j.get("next_cursor") if isinstance(j, dict) else None
        if not cursor or not evs:
            break
    return out


def screen(events):
    """qualifying ladders: >= MIN_LEGS open markets, >= MIN_EVENT_VOL vol."""
    qual = []
    for e in events:
        mkts = [m for m in (e.get("markets") or []) if isinstance(m, dict)
                and not m.get("closed")]
        vol = sum(float(m.get("volume24hr") or 0) for m in mkts)
        if len(mkts) >= MIN_LEGS and vol >= MIN_EVENT_VOL:
            qual.append((e, mkts))
    return qual


def jload(s, default):
    try:
        return json.loads(s) if isinstance(s, str) else s
    except Exception:  # noqa: BLE001
        return default


def upsert(db, qual, dry, family=None):
    now = now_iso()
    n_e = n_m = 0
    legs = []                                     # (market_id, yes_token) to snapshot
    for e, mkts in qual:
        slug = e.get("slug") or ""
        if not slug:
            continue
        n_e += 1
        if not dry:
            db.execute("""INSERT INTO events(event_slug, event_id, title, asset,
                    first_seen_at, last_seen_at, status, family)
                VALUES(?,?,?,?,?,?,'active',?)
                ON CONFLICT(event_slug) DO UPDATE SET
                    last_seen_at=excluded.last_seen_at,
                    title=excluded.title, status='active', check_misses=0,
                    family=COALESCE(excluded.family, events.family)""",
                (slug, e.get("id"), e.get("title"), parse_asset(e.get("title")),
                 now, now, family))
        for m in mkts:
            mid = m.get("conditionId") or m.get("id")
            if not mid:
                continue
            n_m += 1
            toks = jload(m.get("clobTokenIds"), [])
            outs = [str(o).lower() for o in (jload(m.get("outcomes"), []) or [])]
            yes_tok = toks[0] if toks and len(toks) == len(outs) else None
            q = m.get("question") or ""
            closed = bool(m.get("closed"))
            if not dry:
                db.execute("""INSERT INTO markets(market_id, event_slug, question,
                        market_slug, strike, window_end_ts, condition_id,
                        clob_token_ids, outcomes, price_tick_size, min_order_size,
                        neg_risk, volume24_at_entry, first_seen_at, last_seen_at,
                        status, resolved_prices, resolved_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,
                        CASE WHEN ? THEN 'closed' ELSE 'open' END,
                        CASE WHEN ? THEN ? END, CASE WHEN ? THEN ? END)
                    ON CONFLICT(market_id) DO UPDATE SET
                        last_seen_at=excluded.last_seen_at,
                        volume24_at_entry=excluded.volume24_at_entry,
                        strike=COALESCE(excluded.strike, markets.strike),
                        status=CASE WHEN excluded.status='closed' THEN 'closed'
                                    ELSE markets.status END,
                        resolved_prices=COALESCE(markets.resolved_prices,
                                                 excluded.resolved_prices),
                        resolved_at=COALESCE(markets.resolved_at, excluded.resolved_at)""",
                    (mid, slug, q, m.get("slug"), parse_strike(q),
                     parse_end_ts(m.get("endDate") or e.get("endDate") or ""),
                     mid, m.get("clobTokenIds"), json.dumps(outs),
                     float(m.get("orderPriceMinTickSize") or 0.01),
                     float(m.get("minOrderSize") or 0),
                     1 if (e.get("negRisk") or m.get("enableNegRisk")) else 0,
                     float(m.get("volume24hr") or 0), now, now,
                     closed, closed, json.dumps(jload(m.get("outcomePrices"), [])),
                     closed, now))
            if yes_tok and not closed:
                legs.append((mid, yes_tok, float(m.get("volume24hr") or 0)))
    return n_e, n_m, legs


def capture_books(db, legs, run_id, dry):
    now = now_iso()
    n = 0
    for mid, tok, _vol in legs:
        try:
            bk = http_json(CLOB + "/book", {"token_id": tok}, tries=1, timeout=15)
        except Exception:  # noqa: BLE001
            continue
        bids = [(float(x["price"]), float(x["size"])) for x in bk.get("bids", [])]
        asks = [(float(x["price"]), float(x["size"])) for x in bk.get("asks", [])]
        bid = max(p for p, _ in bids) if bids else None
        ask = min(p for p, _ in asks) if asks else None
        two = 1 if (bid is not None and ask is not None) else 0
        spread = round(ask - bid, 6) if two else None
        mid_px = round((ask + bid) / 2, 6) if two else None
        if not dry:
            db.execute("""INSERT INTO snapshots(market_id, run_id, captured_at,
                    best_bid, best_ask, spread, midpoint, two_sided)
                VALUES(?,?,?,?,?,?,?,?)""",
                (mid, run_id, now, bid, ask, spread, mid_px, two))
            n += 1
        time.sleep(0.03)
    return n


def resolution_sweep(db, active_slugs, dry):
    """One lookup per unseen-active event (cap), mark closed legs + ground truth."""
    rows = db.execute("""SELECT event_slug FROM events
        WHERE status='active' AND last_seen_at < ?
        ORDER BY last_seen_at LIMIT ?""",
        (time.strftime("%Y-%m-%dT%H:%M:%S+00:00",
                       time.gmtime(time.time() - RESO_AFTER_H * 3600)),
         RESO_LOOKUPS_PER_RUN)).fetchall()
    looked = closed_legs = 0
    now = now_iso()
    for (slug,) in rows:
        if slug in active_slugs:
            continue
        looked += 1
        try:
            j = http_json(GAMMA + "/events", {"slug": slug}, tries=1, timeout=20)
        except Exception:  # noqa: BLE001
            continue
        evs = j if isinstance(j, list) else []
        if not evs:
            if not dry:
                db.execute("""UPDATE events SET check_misses=check_misses+1,
                    status=CASE WHEN check_misses+1>=10 THEN 'gone' ELSE status END
                    WHERE event_slug=?""", (slug,))
            continue
        e = evs[0]
        live_legs = 0
        for m in (e.get("markets") or []):
            mid = m.get("conditionId") or m.get("id")
            if not mid:
                continue
            if not m.get("closed"):
                live_legs += 1
                continue
            if not dry:
                cur = db.execute("""UPDATE markets SET status='closed',
                    resolved_prices=?, resolved_at=? WHERE market_id=?
                    AND resolved_prices IS NULL""",
                    (json.dumps(jload(m.get("outcomePrices"), [])), now, mid))
                closed_legs += cur.rowcount if cur.rowcount > 0 else 0
        if not dry:
            # only close the event when no leg is live; a transient miss from the
            # active walk must not retire an event that is still trading.
            db.execute("""UPDATE events SET status=CASE WHEN ? THEN 'closed'
                    ELSE 'active' END, check_misses=0 WHERE event_slug=?""",
                    (1 if live_legs == 0 else 0, slug))
    return looked, closed_legs


def _search_slugs(q, cap=60):
    """public-search -> non-closed event slugs (same route pw_tsy's discover uses)."""
    try:
        j = http_json(GAMMA + "/public-search",
                      {"q": q, "limit_per_type": 50, "events_status": "active"},
                      tries=2, timeout=25)
    except Exception:  # noqa: BLE001
        return []
    out = []
    for e in (j.get("events") or []):
        s = e.get("slug") or ""
        if s and not e.get("closed"):
            out.append(s)
    return out[:cap]


def fetch_event(slug):
    j = http_json(GAMMA + "/events", {"slug": slug}, tries=1, timeout=20)
    evs = j if isinstance(j, list) else []
    return evs[0] if evs and isinstance(evs[0], dict) else None


def ev_tags(e):
    out = []
    for x in (e.get("tags") or []):
        if isinstance(x, dict):
            out.append(str(x.get("slug") or x.get("label") or "").lower())
        elif x:
            out.append(str(x).lower())
    return out


def walk_tag_events(tag, pages=4):
    """Full ACTIVE events (markets nested) for one gamma tag via keyset (≤50/pg)."""
    out, cursor = [], None
    for _ in range(pages):
        p = {"limit": 50, "closed": "false", "active": "true", "tag_slug": tag}
        if cursor:
            p["after_cursor"] = cursor
        try:
            j = http_json(GAMMA + "/events/keyset", p)
        except Exception:  # noqa: BLE001
            break
        evs = j.get("events", []) if isinstance(j, dict) else (j or [])
        out += [e for e in evs if isinstance(e, dict)]
        cursor = j.get("next_cursor") if isinstance(j, dict) else None
        if not cursor or not evs:
            break
        time.sleep(0.2)
    return out


def title_screen(spec, e):
    """Title-level nets only (no market-data dependency): include -> tags ->
    exclude-re. Returns (ok, reason). Used as a cheap pre-filter before spending
    fetch budget on candidates."""
    blob = f"{e.get('title') or ''} {e.get('slug') or ''}"
    if not spec["include"].search(blob):
        return False, "include"
    bad_tags = TAG_EXCLUDE & set(ev_tags(e))
    if bad_tags:
        return False, f"tags:{','.join(sorted(bad_tags))}"
    if EXCLUDE_RE.search(blob):
        return False, "exclude-re"
    return True, None


def family_screen(spec, e):
    """Full gate: title_screen + thin/volume check on the event's open markets.
    Returns (ok, open_markets, reason). Callers needing authoritative market
    data should fetch_event() first (keyset walks can carry sparse nested
    markets venue-side)."""
    ok, reason = title_screen(spec, e)
    if not ok:
        return False, [], reason
    mkts = [m for m in (e.get("markets") or []) if isinstance(m, dict)
            and not m.get("closed")]
    vols = [m.get("volume24hr") for m in mkts]
    vol = sum(float(v or 0) for v in vols)
    # freshly-listed ladders often carry volume24hr=None venue-side; gate on
    # volume only where the data exists, legs always (fix 2026-12-26: the whole
    # Dec-28 stock week was being thinned out on unpublished volume)
    vol_known = any(v not in (None, "") for v in vols)
    if len(mkts) < FAMILY_MIN_LEGS or (vol_known and vol < FAMILY_MIN_VOL):
        return False, [], (f"thin({len(mkts)}legs,${vol:.0f})" if vol_known
                           else f"thin({len(mkts)}legs,vol-unpub)")
    return True, mkts, None


def run_families(db, dry=False, limit_events=0):
    """Extended-family capture pass (--families): observable-series ladders outside
    crypto. Slower cadence, bounded fetches, loose thresholds, same book/resolution
    machinery as the crypto run."""
    started = now_iso()
    t0 = time.time()
    if not dry and free_mb() < DISK_GUARD_MB:
        db.execute("""INSERT INTO poll_runs(started_at, finished_at, events_scanned,
                markets_seen, snapshots_written, status, error)
            VALUES(?,?,0,0,0,'skipped_disk',?)""",
            (started, now_iso(), f"free < {DISK_GUARD_MB} MB"))
        db.commit()
        print("[ladder:fam] disk guard: capture skipped")
        return
    run_id = int(db.execute("SELECT COALESCE(MAX(run_id),0)+1 FROM poll_runs")
                 .fetchone()[0])
    try:
        cache = json.load(open(FAMILY_CACHE))
    except Exception:  # noqa: BLE001
        cache = {}
    fetched = n_snap = 0
    seen_slugs = set()     # cross-family dedupe: never fetch a slug twice per run
    summary = []

    def _finish(name, qual, missed, info):
        nonlocal n_snap
        if limit_events:
            qual = qual[:limit_events]
        n_e, n_m, legs = upsert(db, qual, dry, name)
        n_s = 0 if dry else capture_books(db, legs, run_id, dry)
        n_snap += n_s
        summary.append(f"{name}: {info}, {n_e} qual ({n_m} legs, {n_s} snaps)")
        if missed:
            buckets = {}
            for w, s in missed:
                buckets.setdefault(w.split("(")[0].split(":")[0], []).append(s)
            summary.append("   near-miss: " + "; ".join(
                f"{k}x{len(v)} eg {v[0]}" for k, v in list(buckets.items())[:4]))

    for spec in FAMILY_SPECS:
        if spec.get("tag"):
            # tag-route: keyset walk surfaces candidates (nested markets can be
            # sparse/stale venue-side), title nets pre-filter cheaply, then each
            # candidate is re-fetched by slug for the authoritative thin gate —
            # bounded by the per-family/global fetch caps.
            evs = walk_tag_events(spec["tag"])
            qual, missed, cands = [], [], []
            for e in evs:
                ok, reason = title_screen(spec, e)
                if ok:
                    cands.append(e)
                elif reason:
                    missed.append((reason, (e.get("slug") or "")[:52]))
            # Rotate through candidates across runs so the fetch caps cannot
            # permanently starve the tail — same cursor discipline as the query
            # route below. Without rotation the same first cap_per candidates
            # win every run (measured 2026-12-26: 15 of 45 stock weeklies
            # starved at idx>=30, template/ticker-biased).
            ent = cache.setdefault(spec["name"], {})
            cap_per = spec.get("cap_per", FAMILY_FETCH_CAP_PER)
            start = int(ent.get("cursor") or 0) % max(1, len(cands))
            order = cands[start:] + cands[:start]
            n_tag = consumed = 0
            for idx, e in enumerate(order):
                if fetched >= FAMILY_FETCH_CAP or n_tag >= cap_per:
                    break
                consumed = idx + 1
                slug = e.get("slug") or ""
                if slug in seen_slugs:
                    continue
                seen_slugs.add(slug)
                try:
                    full = fetch_event(slug) or e
                except Exception:  # noqa: BLE001
                    full = e
                fetched += 1
                n_tag += 1
                time.sleep(0.15)
                ok, mkts, reason = family_screen(spec, full)
                if ok:
                    qual.append((full, mkts))
                elif reason:
                    missed.append((reason, slug[:52]))
            ent["cursor"] = (start + consumed) % max(1, len(cands))
            _finish(spec["name"], qual, missed,
                    f"{len(evs)} tag-walked/{len(cands)} cand rot@{start}")
            continue
        ent = cache.get(spec["name"]) or {}
        age_h = (time.time() - float(ent.get("ts") or 0)) / 3600
        if not ent.get("slugs") or age_h >= FAMILY_SEARCH_TTL_H:
            slugs, seen = [], set()
            for q in spec["queries"]:
                for s in _search_slugs(q):
                    if s not in seen:
                        seen.add(s)
                        slugs.append(s)
            ent = {"ts": time.time(), "slugs": slugs[:90]}
            cache[spec["name"]] = ent
        qual, missed = [], []
        n_fam = 0
        consumed = 0
        slugs_all = ent["slugs"]
        # rotate through the cached list so late slugs aren't starved by the caps
        start = int(ent.get("cursor") or 0) % max(1, len(slugs_all)) if slugs_all else 0
        order = slugs_all[start:] + slugs_all[:start]
        for idx, slug in enumerate(order):
            if fetched >= FAMILY_FETCH_CAP or n_fam >= FAMILY_FETCH_CAP_PER:
                break
            consumed = idx + 1
            if slug in seen_slugs:
                continue
            seen_slugs.add(slug)
            if not dry:
                st = db.execute("SELECT status FROM events WHERE event_slug=?",
                                (slug,)).fetchone()
                if st and st[0] in ("closed", "gone"):
                    continue
            try:
                e = fetch_event(slug)
            except Exception:  # noqa: BLE001
                e = None
            fetched += 1
            n_fam += 1
            time.sleep(0.15)
            if not e:
                missed.append(("fetchfail", slug[:52]))
                continue
            ok, mkts, reason = family_screen(spec, e)
            if ok:
                qual.append((e, mkts))
            elif reason:
                missed.append((reason, slug[:52]))
        ent["cursor"] = (start + consumed) % max(1, len(slugs_all))
        _finish(spec["name"], qual, missed, f"{len(ent['slugs'])} cached")
    try:
        os.makedirs(os.path.dirname(FAMILY_CACHE), exist_ok=True)
        json.dump(cache, open(FAMILY_CACHE, "w"))
    except OSError:
        pass
    looked, closed = resolution_sweep(db, set(), dry)
    if not dry:
        db.execute("""INSERT INTO poll_runs(run_id, started_at, finished_at,
                events_scanned, markets_seen, snapshots_written, status, error)
            VALUES(?,?,?,?,?,?,?,?)""",
            (run_id, started, now_iso(), fetched, 0, n_snap, "ok:families", None))
        db.commit()
    print("[ladder:fam] " + " | ".join(summary))
    print(f"[ladder:fam] fetched {fetched}, snapshots {n_snap}, reso lookups "
          f"{looked} -> closed legs {closed}, {time.time()-t0:.0f}s"
          + (" [DRY]" if dry else ""))


def run_capture(db, limit_events=0, dry=False):
    started = now_iso()
    t0 = time.time()
    if not dry and free_mb() < DISK_GUARD_MB:
        db.execute("""INSERT INTO poll_runs(started_at, finished_at, events_scanned,
                markets_seen, snapshots_written, status, error)
            VALUES(?,?,0,0,0,'skipped_disk',?)""",
            (started, now_iso(), f"free < {DISK_GUARD_MB} MB"))
        db.commit()
        print(f"[ladder] disk guard: free < {DISK_GUARD_MB} MB, capture skipped")
        return
    run_id = int(db.execute("SELECT COALESCE(MAX(run_id),0)+1 FROM poll_runs")
                 .fetchone()[0])
    events = walk_active_events()
    qual = screen(events)
    if limit_events:
        qual = qual[:limit_events]
    n_e, n_m, legs = upsert(db, qual, dry, "crypto")
    n_snap = 0 if dry else capture_books(db, legs, run_id, dry)
    looked, closed = resolution_sweep(db, {e.get("slug") for e in events}, dry)
    if not dry:
        db.execute("""INSERT INTO poll_runs(run_id, started_at, finished_at,
                events_scanned, markets_seen, snapshots_written, status, error)
            VALUES(?,?,?,?,?,?,?,?)""",
            (run_id, started, now_iso(), len(events), n_m, n_snap, "ok", None))
        db.commit()
    print(f"[ladder] events scanned {len(events)}, qualifying {len(qual)} "
          f"(legs upserted {n_m}), snapshots {n_snap}, reso lookups {looked} "
          f"-> closed legs {closed}, {time.time()-t0:.0f}s"
          + (" [DRY]" if dry else ""))


def run_downsample(db_path):
    cutoff = time.strftime("%Y-%m-%dT%H:%M:%S+00:00",
                           time.gmtime(time.time() - DOWNSAMPLE_DAYS * 86400))
    db = sqlite3.connect(db_path, timeout=60)
    db.execute("PRAGMA journal_mode=WAL")
    before = db.execute("SELECT COUNT(*) FROM snapshots").fetchone()[0]
    db.execute("""CREATE TEMP TABLE keep AS
        SELECT market_id, MIN(snapshot_id) AS sid FROM snapshots
        WHERE captured_at < ? GROUP BY market_id, substr(captured_at,1,13)""",
        (cutoff,))
    db.execute("""DELETE FROM snapshots WHERE captured_at < ?
        AND snapshot_id NOT IN (SELECT sid FROM keep)""", (cutoff,))
    after = db.execute("SELECT COUNT(*) FROM snapshots").fetchone()[0]
    db.commit()
    size_mb = os.path.getsize(db_path) / 1e6
    vacuumed = False
    if size_mb > 300 and free_mb() > VACUUM_MULT * size_mb:
        db.execute("VACUUM")
        vacuumed = True
    db.close()
    print(f"[ladder] downsample: cutoff {cutoff[:10]}, rows {before} -> {after} "
          f"(-{before-after}), db {size_mb:.0f} MB, vacuum={vacuumed}")


def run_status(db_path):
    db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)

    def q(sql, *args):
        return db.execute(sql, args).fetchone()[0]

    n_ev = q("SELECT COUNT(*) FROM events")
    n_act = q("SELECT COUNT(*) FROM events WHERE status='active'")
    n_mkt = q("SELECT COUNT(*) FROM markets")
    n_open = q("SELECT COUNT(*) FROM markets WHERE status='open'")
    n_res = q("SELECT COUNT(*) FROM markets WHERE resolved_prices IS NOT NULL")
    print(f"db {db_path} ({os.path.getsize(db_path)/1e6:.1f} MB)")
    print(f"  events: {n_ev} (active {n_act})")
    print(f"  markets: {n_mkt} (open {n_open}, resolved {n_res})")
    print(f"  snapshots: {q('SELECT COUNT(*) FROM snapshots')} "
          f"span {q('SELECT MIN(captured_at) FROM snapshots')} .. "
          f"{q('SELECT MAX(captured_at) FROM snapshots')}")
    for r in db.execute("SELECT run_id, started_at, events_scanned, markets_seen, "
                        "snapshots_written, status FROM poll_runs ORDER BY run_id DESC LIMIT 5"):
        print("  run", r)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--limit-events", type=int, default=0)
    ap.add_argument("--downsample", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--families", action="store_true",
                    help="extended-family capture pass (non-crypto ladders)")
    a = ap.parse_args()
    if a.status:
        return run_status(a.db)
    if a.downsample:
        return run_downsample(a.db)
    # capture: lock against overlap (5-min cron vs ~3-min run)
    os.makedirs(os.path.dirname(LOCK), exist_ok=True)
    try:
        age = time.time() - os.path.getmtime(LOCK)
        if age < 900 and os.path.exists(LOCK):
            print(f"[ladder] lock fresh ({age:.0f}s), skipping run")
            return
    except OSError:
        pass
    with open(LOCK, "w") as f:
        f.write(str(os.getpid()))
    try:
        db = connect(a.db)
        if a.families:
            run_families(db, a.dry_run, a.limit_events)
        else:
            run_capture(db, a.limit_events, a.dry_run)
        db.close()
    finally:
        try:
            os.remove(LOCK)
        except OSError:
            pass


if __name__ == "__main__":
    main()
