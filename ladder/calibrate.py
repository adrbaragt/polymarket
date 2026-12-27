#!/usr/bin/env python3
"""calibrate.py — rolling ground-truth auto-grader for the S1 late-window carry program
(owner-approved 2026-12-27; ladder-store next-step #5 + C1 circuit-breaker detector).

Daily: grades every NEWLY resolved leg in data/ladders.db into ../out/calibration_ledger.csv
(idempotent by market_id), recomputes per-cell win rates, and — if any loss appears in a
historically CLEAN cell (bid bands >= 0.90 at T-24h±4h or T-48h±4h, the calibrated core of
the engine; baseline zero-loss n=211 as of the 2026-12-27 analysis pass) — writes
/tmp/opencode/calibration_alert.json, which order_hygiene_cron.py reads to TIGHTEN entry
floors (fail-safe direction: tighter, never looser). Alerts expire after 7 days and need
human re-confirmation thereafter.

Read-only against ladders.db (mode=ro). No orders, no keys, ever.
Cell definitions mirror out/ladder_store_analysis_20261227.md sections A/B.
"""
import sqlite3, json, csv, os, sys, datetime as dt

HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(HERE, "data", "ladders.db")
LEDGER = os.path.join(HERE, "..", "out", "calibration_ledger.csv")
ALERT = "/tmp/opencode/calibration_alert.json"
ALERT_TTL_S = 7 * 86400
TIGHTEN = 0.02   # floor raise applied by the hygiene cron while an alert is live

# ---- S2 fat-zone graduation tracker (owner-approved 2026-12-27; doctrine §11.6 rule 6) ----
# Joins engine entry-attribution rows (out/entry_cells.jsonl, written by order_hygiene_cron.py)
# back to mechanical resolutions via CLOB token IDs, and reports per-band graduated W/L.
# Fat zone (0.90-0.95) phase-in ends at ~GRAD_N resolved legs -> one-shot Telegram proposal
# for owner ruling (promote clip $100->core scale, or continue phase-in on losses).
ENTRY_CELLS = os.environ.get("S1_ENTRY_CELLS", os.path.join(HERE, "..", "out", "entry_cells.jsonl"))
GRAD_STATE = os.environ.get("S1_GRAD_STATE", "/tmp/opencode/graduation_state.json")
GRAD_N = 10
FAT_BAND = "0.90-0.95"
TG_ENV = os.path.expanduser("~/.config/opencode-telegram-bot/.env")  # same creds as order_watch.py


def _tg_env(key):
    try:
        for line in open(TG_ENV):
            line = line.strip()
            if line.startswith(key + "=") and not line.startswith("#"):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return None


def telegram_note(text):
    """House-style notify (same env-file pattern as order_watch.py). Suppressed by S1_NO_TG=1."""
    import urllib.request, urllib.parse
    if os.environ.get("S1_NO_TG"):
        print("[test-mode] telegram suppressed:", text[:90]); return False
    token = _tg_env("TELEGRAM_BOT_TOKEN")
    chat = (_tg_env("TELEGRAM_ALLOWED_USER_ID") or _tg_env("TELEGRAM_HOME_CHANNEL")
            or (_tg_env("TELEGRAM_ALLOWED_USERS") or ",").split(",")[0])
    if not token or not chat:
        print("no telegram credentials; notification not sent"); return False
    data = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=data)
    try:
        return bool(json.load(urllib.request.urlopen(req, timeout=30)).get("ok"))
    except Exception as e:
        print("telegram error:", str(e)[:120]); return False

COLS = ["graded_at", "market_id", "family", "question", "win", "final_band", "final_bid",
        "t24_band", "t24_bid", "t48_band", "t48_bid", "hrs_final_to_res"]
# monitoring cells that were zero-loss in the baseline pass
CLEAN_BANDS = {"0.90-0.95", "0.95-0.97", "0.97-0.99", ">=0.99"}


def band(x):
    if x is None:
        return None
    if x < 0.50: return "<0.50"
    if x < 0.80: return "0.50-0.80"
    if x < 0.90: return "0.80-0.90"
    if x < 0.95: return "0.90-0.95"
    if x < 0.97: return "0.95-0.97"
    if x < 0.99: return "0.97-0.99"
    return ">=0.99"


def parse_iso(s):
    try:
        d = dt.datetime.fromisoformat(str(s))
        return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)
    except Exception:
        return None


def hrs_before(resolved_at, cap_at):
    a, b = parse_iso(resolved_at), parse_iso(cap_at)
    if not a or not b:
        return None
    return (a - b).total_seconds() / 3600.0


def pick_window(snaps, res_t, lo, hi):
    """Last snapshot whose hours-before-resolution falls in [lo, hi]."""
    best = None
    for bid, mid, cap in snaps:
        h = hrs_before(res_t, cap)
        if h is None or not (lo <= h <= hi):
            continue
        if best is None or cap > best[2]:
            best = (bid, mid, cap)
    return best


def graduation_report():
    """S2 tracker: per-band graduated W/L from entry attribution ⋈ mechanical resolutions."""
    if not os.path.exists(ENTRY_CELLS):
        print("graduation: no entry-cell attribution file yet (created at first engine placement)")
        return
    rows = []
    try:
        with open(ENTRY_CELLS) as f:
            for ln in f:
                ln = ln.strip()
                if ln:
                    try:
                        rows.append(json.loads(ln))
                    except Exception:
                        pass
    except Exception as e:
        print("graduation: cannot read attribution file:", str(e)[:80]); return
    if not rows:
        print("graduation: attribution file empty"); return
    # token -> win map from closed markets (same ground truth the grader uses)
    tok2win = {}
    try:
        con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=60)
        for mkt, toks_raw, win_raw in con.execute("""SELECT market_id, clob_token_ids,
                CAST(json_extract(resolved_prices,'$[0]') AS REAL)
                FROM markets WHERE status='closed' AND resolved_prices IS NOT NULL"""):
            w = int((win_raw or 0) >= 0.5)
            try:
                for t in json.loads(toks_raw or "[]"):
                    tok2win[str(t)] = w
            except Exception:
                pass
        con.close()
    except Exception as e:
        print("graduation: token map unavailable:", str(e)[:80]); return
    stats = {}   # band -> [resolved, open, wins, losses]
    for r in rows:
        b = str(r.get("band") or "?")
        s = stats.setdefault(b, [0, 0, 0, 0])
        hit = tok2win.get(str(r.get("tok")))
        if hit is None:
            s[1] += 1
        else:
            s[0] += 1
            if hit: s[2] += 1
            else: s[3] += 1
    print("graduated placements by entry band (resolved W/L | still open):")
    for b, (nres, nopen, w, l) in sorted(stats.items()):
        print(f"  {b:9s}: {w}W/{l}L resolved (n={nres}) | open {nopen}")
    fs = stats.get(FAT_BAND, [0, 0, 0, 0])
    nres = fs[0]
    print(f"S2 graduation ({FAT_BAND}): {nres}/{GRAD_N} resolved legs — "
          f"{fs[2]}W/{fs[3]}L, {fs[1]} still open (threshold: owner rule ~{GRAD_N})")
    st = {}
    try:
        with open(GRAD_STATE) as f:
            st = json.load(f)
    except Exception:
        st = {}
    if nres >= GRAD_N and not st.get("grad_notified"):
        if fs[3] == 0:
            rec = (f"ALL {nres} CLEAN — recommendation: promote fat-tail clips $100 -> core scale "
                   f"$200 (§5.1 phase-in guard satisfied). OWNER RULING REQUIRED; no automatic change.")
        else:
            rec = (f"{fs[3]} loss(es) present — phase-in CONTINUES at half size; review each loser "
                   f"against §11 cells before any promotion talk.")
        print("graduation recommendation:", rec)   # full text in the cron log; TG carries a truncated preview
        ok = telegram_note(f"📐 S2 GRADUATION REVIEW ({FAT_BAND} fat-tail zone): {nres} resolved "
                           f"attributed legs, {fs[2]}W/{fs[3]}L. {rec} State: {GRAD_STATE}")
        st.update({"grad_notified": True, "count_at_notify": nres,
                   "ts": dt.datetime.now(dt.timezone.utc).isoformat(), "tg_sent": bool(ok)})
        tmp = GRAD_STATE + ".tmp"
        with open(tmp, "w") as f:
            json.dump(st, f)
        os.replace(tmp, GRAD_STATE)
        print(f"graduation threshold crossed — notice {'sent' if ok else 'attempted (see above)'}; "
              f"state recorded in {GRAD_STATE}")


def load_seen():
    if not os.path.exists(LEDGER):
        return set()
    try:
        with open(LEDGER) as f:
            return {row["market_id"] for row in csv.DictReader(f)}
    except Exception:
        return set()


def main():
    if not os.path.exists(DB):
        print("no DB — nothing to grade"); return 0
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=60)
    con.execute("PRAGMA temp_store=MEMORY")
    c = con.cursor()
    res = c.execute("""SELECT m.market_id, COALESCE(e.family,'?'), m.question, m.resolved_at,
        CAST(json_extract(m.resolved_prices,'$[0]') AS REAL)
        FROM markets m LEFT JOIN events e ON e.event_slug=m.event_slug
        WHERE m.status='closed' AND m.resolved_prices IS NOT NULL AND m.resolved_at IS NOT NULL""").fetchall()
    seen = load_seen()
    new_rows = []
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for market_id, fam, question, resolved_at, win_raw in res:
        if market_id in seen:
            continue
        snaps = c.execute("""SELECT best_bid, midpoint, captured_at FROM snapshots
            WHERE market_id=? ORDER BY captured_at""", (market_id,)).fetchall()
        if not snaps:
            continue
        last = snaps[-1]
        t24 = pick_window(snaps, resolved_at, 20, 28)
        t48 = pick_window(snaps, resolved_at, 44, 52)
        hf = hrs_before(resolved_at, last[2])
        new_rows.append([now, market_id, fam, str(question)[:70], int(win_raw >= 0.5),
                         band(last[0]), round(last[0], 3) if last[0] is not None else "",
                         band(t24[0]) if t24 else "", round(t24[0], 3) if t24 and t24[0] is not None else "",
                         band(t48[0]) if t48 else "", round(t48[0], 3) if t48 and t48[0] is not None else "",
                         round(hf, 1) if hf is not None else ""])
    con.close()
    if not new_rows:
        print(f"[{now}] no new resolved legs to grade"); graduation_report(); return 0
    fresh = not os.path.exists(LEDGER)
    with open(LEDGER, "a", newline="") as f:
        w = csv.writer(f)
        if fresh:
            w.writerow(COLS)
        w.writerows(new_rows)
    wins = sum(r[4] for r in new_rows)
    print(f"[{now}] graded {len(new_rows)} new legs ({wins}W/{len(new_rows)-wins}L) -> {os.path.relpath(LEDGER, HERE)}")
    # ---- circuit breaker: losses inside historically-clean cells? ----
    losses = [r for r in new_rows if r[4] == 0 and
              ((r[7] in CLEAN_BANDS) or (r[9] in CLEAN_BANDS))]
    if losses:
        ex = [{"market_id": r[1], "family": r[2], "q": r[3][:50], "win": 0,
               "t24": f"{r[7]}@{r[8]}", "t48": f"{r[9]}@{r[10]}"} for r in losses[:8]]
        alert = {"ts": dt.datetime.now(dt.timezone.utc).isoformat(), "loss_count": len(losses),
                 "tighten": TIGHTEN, "ttl_s": ALERT_TTL_S, "examples": ex,
                 "note": "loss observed in a historically clean calibration cell — hygiene "
                         "cron tightens entry floors until alert expiry (7d) or human review"}
        tmp = ALERT + ".tmp"
        with open(tmp, "w") as f:
            json.dump(alert, f)
        os.replace(tmp, ALERT)
        print(f"BREAKER: {len(losses)} loss(es) in clean cells — alert written ({ALERT})")
    else:
        print("cells clean — no alert")
    # ---- rolling cell table (full ledger) ----
    try:
        with open(LEDGER) as f:
            allrows = list(csv.DictReader(f))
        cells = {}
        for r in allrows:
            for wk, bb_, ww in (("t24", r["t24_band"], r["win"]), ("t48", r["t48_band"], r["win"])):
                if not bb_:
                    continue
                k = (wk, bb_)
                a = cells.setdefault(k, [0, 0])
                a[0] += 1; a[1] += int(ww)
        print("rolling cell table (win% | n):")
        for (wk, bb_), (n, w) in sorted(cells.items()):
            star = " *" if bb_ in CLEAN_BANDS and w < n else ""
            print(f"  {wk:4s} {bb_:9s}: {100*w/n:5.1f}% | n={n}{star}")
    except Exception as e:
        print("cell-table error:", str(e)[:80])
    graduation_report()
    return 0


if __name__ == "__main__":
    sys.exit(main())
