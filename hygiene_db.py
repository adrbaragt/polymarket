#!/usr/bin/env python3
"""hygiene_db.py — SQLite persistence layer for the hygiene-run telemetry DB (owner ruling
2026-12-28 ~22:5xZ; doctrine §12 "Telemetry & efficiency DB"). Purpose: measure the EFFICIENCY
of hygiene runs (capital drag, queue-burn ROI, cancel precision, gate yield, placement quality by
cohort, ops health, idle opportunity cost) and ultimately improve it — see doctrine §12 for the
query catalog this schema unlocks.

Design rules (house culture encoded):
  * TELEMETRY NEVER IMPERAILS EXECUTION — every public function is fail-safe: any sqlite error
    prints "[db] ..." and returns None/False. Callers may assume nothing.
  * Decision-time snapshots are the source of truth (price history APIs are span-capped,
    coarsened past ~7d and resolution-pinned — what is not captured at decision time cannot be
    faithfully reconstructed later; polymarket_skill.md §3/§5).
  * Run lifecycle: run_begin inserts status='running'; run_finish closes it. A stale 'running'
    row IS the crash detector (the missing-[done]-tick class becomes queryable).
  * stdlib sqlite3 only. WAL + synchronous=NORMAL + busy_timeout + temp_store=MEMORY (the
    elections.db disk-full-corruption lesson, skill §5 GOTCHA 3).
  * Append-only history: rows are never rewritten except the run's own finish update and the
    annotator's separate annotated_outcomes table (grading writes live AWAY from decisions).
  * PRAGMA user_version=1 — future migrations branch on it, never on shape guesses.

Tables: runs | order_evaluations | candidate_evaluations | resize_actions | idle_events |
        run_notes | annotated_outcomes
The DB file is gitignored (*.db + sidecars, .gitignore:44-47) like all repo data.
Run: imported by order_hygiene_cron.py (spec-load) and grade_hygiene_runs.py (annotator).
"""
import json
import os
import sqlite3
import sys
import time
import calendar as _calendar

HERE = os.path.dirname(os.path.abspath(__file__))
DB_DEFAULT = os.path.join(HERE, "hygiene_runs.db")
SCHEMA_VERSION = 1

# column whitelists — SQL is built only from these keys (no caller-controlled identifiers)
RUNS_COLS = ("started_at", "finished_at", "status", "duration_ms", "phase", "dry_run",
             "invocation_json", "guards_json", "state_json", "api_json", "timing_json",
             "cash_raw_usdc", "cash_pinned_usdc", "cash_unpinned_usdc",
             "n_orders_scored", "n_cand_normal", "n_cand_relaxed", "n_placed", "n_cancelled",
             "n_resize_shrink", "n_resize_scale", "n_resize_skip", "freed_usdc",
             "deployed_usdc", "n_notes")
ORDER_COLS = ("captured_at", "tok", "condition_id", "market_slug", "question", "side", "px",
              "rem_shares", "remaining_cost_usdc", "best_bid", "best_ask", "gap_cents",
              "flow_20", "hours_to_res", "book_dark", "p_fill", "top_factor", "flow_factor",
              "time_factor", "df_family", "df_beta", "df", "edge_per_day", "score", "eligible",
              "cooldown_blocked", "tail_bucket", "crypto", "venue_min_size", "action",
              "action_detail")
CAND_COLS = ("tier", "captured_at", "question", "market_slug", "tok", "outcome", "condition_id",
             "best_bid", "depth_at_bid", "best_ask", "spread", "tot_pct", "vel_per_day",
             "hours_to_res", "vol_24h", "status", "kill_reasons_json", "p_fill", "df_family",
             "df_beta", "df", "score", "deploy_outcome", "placement_json")
RESIZE_COLS = ("ts", "tok", "label", "action", "old_rem", "new_rem", "px", "released_usdc",
               "cand_q", "verdict", "detail")
IDLE_COLS = ("unpinned_usdc", "reserve_usdc", "excess_usdc", "n_cand_normal", "n_cand_relaxed",
             "notice_sent", "throttle_suppressed")
OUTCOME_COLS = ("target_kind", "target_id", "run_id", "annotated_at", "filled_evidence",
                "filled_shares_est", "market_status", "our_side", "won", "mark_bid", "note")

DDL = """
CREATE TABLE IF NOT EXISTS runs (
  run_id INTEGER PRIMARY KEY AUTOINCREMENT,
  started_at TEXT NOT NULL,
  finished_at TEXT,
  status TEXT NOT NULL DEFAULT 'running',
  duration_ms INTEGER,
  phase TEXT,
  dry_run INTEGER NOT NULL DEFAULT 0,
  invocation_json TEXT,
  guards_json TEXT,
  state_json TEXT,
  api_json TEXT,
  timing_json TEXT,
  cash_raw_usdc REAL, cash_pinned_usdc REAL, cash_unpinned_usdc REAL,
  n_orders_scored INTEGER, n_cand_normal INTEGER, n_cand_relaxed INTEGER,
  n_placed INTEGER, n_cancelled INTEGER,
  n_resize_shrink INTEGER, n_resize_scale INTEGER, n_resize_skip INTEGER,
  freed_usdc REAL, deployed_usdc REAL, n_notes INTEGER
);
CREATE TABLE IF NOT EXISTS order_evaluations (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id INTEGER NOT NULL REFERENCES runs(run_id),
  captured_at TEXT NOT NULL,
  tok TEXT NOT NULL,
  condition_id TEXT, market_slug TEXT, question TEXT,
  side TEXT NOT NULL DEFAULT 'BUY',
  px REAL, rem_shares REAL, remaining_cost_usdc REAL,
  best_bid REAL, best_ask REAL, gap_cents REAL, flow_20 INTEGER, hours_to_res REAL,
  book_dark INTEGER,
  p_fill REAL, top_factor REAL, flow_factor REAL, time_factor REAL,
  df_family REAL, df_beta REAL, df REAL, edge_per_day REAL, score REAL,
  eligible INTEGER, cooldown_blocked INTEGER,
  tail_bucket TEXT, crypto INTEGER, venue_min_size REAL,
  action TEXT, action_detail TEXT
);
CREATE INDEX IF NOT EXISTS idx_ord_run ON order_evaluations(run_id);
CREATE INDEX IF NOT EXISTS idx_ord_tok ON order_evaluations(tok);
CREATE INDEX IF NOT EXISTS idx_ord_cap ON order_evaluations(captured_at);
CREATE TABLE IF NOT EXISTS candidate_evaluations (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id INTEGER NOT NULL REFERENCES runs(run_id),
  tier TEXT NOT NULL,
  captured_at TEXT,
  question TEXT, market_slug TEXT, tok TEXT, outcome TEXT, condition_id TEXT,
  best_bid REAL, depth_at_bid REAL, best_ask REAL, spread REAL, tot_pct REAL,
  vel_per_day REAL, hours_to_res REAL, vol_24h REAL,
  status TEXT NOT NULL,
  kill_reasons_json TEXT,
  p_fill REAL, df_family REAL, df_beta REAL, df REAL, score REAL,
  deploy_outcome TEXT,
  placement_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_cand_run ON candidate_evaluations(run_id);
CREATE INDEX IF NOT EXISTS idx_cand_status ON candidate_evaluations(status);
CREATE TABLE IF NOT EXISTS resize_actions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id INTEGER NOT NULL REFERENCES runs(run_id),
  ts TEXT, tok TEXT, label TEXT,
  action TEXT,
  old_rem REAL, new_rem REAL, px REAL,
  released_usdc REAL, cand_q TEXT, verdict TEXT, detail TEXT
);
CREATE INDEX IF NOT EXISTS idx_res_run ON resize_actions(run_id);
CREATE TABLE IF NOT EXISTS idle_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id INTEGER NOT NULL REFERENCES runs(run_id),
  unpinned_usdc REAL, reserve_usdc REAL, excess_usdc REAL,
  n_cand_normal INTEGER, n_cand_relaxed INTEGER,
  notice_sent INTEGER, throttle_suppressed INTEGER
);
CREATE TABLE IF NOT EXISTS run_notes (
  run_id INTEGER NOT NULL REFERENCES runs(run_id),
  seq INTEGER NOT NULL,
  ts TEXT,
  note TEXT,
  PRIMARY KEY (run_id, seq)
);
CREATE TABLE IF NOT EXISTS annotated_outcomes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  target_kind TEXT NOT NULL,
  target_id INTEGER NOT NULL,
  run_id INTEGER,
  annotated_at TEXT NOT NULL,
  filled_evidence TEXT,
  filled_shares_est REAL,
  market_status TEXT,
  our_side TEXT,
  won INTEGER,
  mark_bid REAL,
  note TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_out_target ON annotated_outcomes(target_kind, target_id);
CREATE INDEX IF NOT EXISTS idx_out_run ON annotated_outcomes(run_id);
"""


def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def classify_convergence(prices):
    """Pure resolution classifier (skill §5 GOTCHA 7 discipline): a market counts RESOLVED only
    on genuine convergence — winning side >= 0.97 AND losing side <= 0.03. Dead-book 0.0/1.0
    final prints must NOT fake the crossing on their own. Returns winning outcome index or None.
    Single-outcome inputs -> None."""
    try:
        vals = [float(x) for x in prices if x is not None]
    except Exception:
        return None
    if len(vals) < 2:
        return None
    wi = max(range(len(vals)), key=lambda i: vals[i])
    li = min(range(len(vals)), key=lambda i: vals[i])
    if vals[wi] >= 0.97 and vals[li] <= 0.03:
        return wi
    return None


def connect(path=DB_DEFAULT):
    """Open (+init schema) the telemetry DB. Returns connection or None — callers must tolerate
    None everywhere (telemetry-off degraded mode)."""
    try:
        conn = sqlite3.connect(path, timeout=10)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA temp_store=MEMORY")   # disk-full corruption lesson (skill §5.3)
        ver = conn.execute("PRAGMA user_version").fetchone()[0]
        if ver == 0:
            conn.executescript(DDL)
            conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
            conn.commit()
        elif ver > SCHEMA_VERSION:
            print(f"[db] WARNING: schema version {ver} > module {SCHEMA_VERSION} — read-only posture advised")
        return conn
    except Exception as e:
        print(f"[db] connect/init failed — telemetry OFF this run: {str(e)[:120]}")
        return None


def _insert(conn, table, cols, rec, extra=None):
    try:
        merged = dict(rec)
        if extra:
            merged.update(extra)
        keys, seen = [], set()
        for k in list(cols) + list((extra or {}).keys()):
            if k in merged and k not in seen:
                seen.add(k)
                keys.append(k)
        sql = f"INSERT INTO {table} ({','.join(keys)}) VALUES ({','.join('?' * len(keys))})"
        cur = conn.execute(sql, tuple(merged[k] for k in keys))
        conn.commit()
        return cur.lastrowid
    except Exception as e:
        print(f"[db] {table} insert failed: {str(e)[:120]}")
        return None


def _update(conn, table, pk_col, pk_val, cols, fields):
    try:
        sets = {k: v for k, v in fields.items() if k in cols}
        if not sets:
            return False
        sql = f"UPDATE {table} SET {','.join(f'{k}=?' for k in sets)} WHERE {pk_col}=?"
        conn.execute(sql, tuple(sets.values()) + (pk_val,))
        conn.commit()
        return True
    except Exception as e:
        print(f"[db] {table} update failed: {str(e)[:120]}")
        return False


# ---------------------------------------------------------------- lifecycle ----
def run_begin(conn, started_at=None, phase=None, dry_run=False, argv=None, guards=None):
    if conn is None:
        return None
    rec = {"started_at": started_at or now_iso(), "status": "running", "phase": phase,
           "dry_run": 1 if dry_run else 0,
           "invocation_json": json.dumps(argv or [], ensure_ascii=False),
           "guards_json": json.dumps(guards or {}, ensure_ascii=False, sort_keys=True)}
    return _insert(conn, "runs", RUNS_COLS, rec)


def run_finish(conn, run_id, **summary):
    """Close the run row. status defaults 'ok' (caller passes 'dry_ok'/'error' as needed).
    duration_ms computed from stored started_at unless supplied."""
    if conn is None or run_id is None:
        return False
    summary.setdefault("status", "ok")
    summary.setdefault("finished_at", now_iso())
    try:
        row = conn.execute("SELECT started_at FROM runs WHERE run_id=?", (run_id,)).fetchone()
        if row and "duration_ms" not in summary:
            summary["duration_ms"] = int((time.time() - _epoch(row[0])) * 1000)
    except Exception:
        pass
    return _update(conn, "runs", "run_id", run_id, RUNS_COLS, summary)


def _epoch(iso_z):
    """ISO 'YYYY-MM-DDTHH:MM:SSZ' -> epoch seconds, HOST-TZ-INDEPENDENT (timegm)."""
    return _calendar.timegm(time.strptime(iso_z, "%Y-%m-%dT%H:%M:%SZ"))


# ------------------------------------------------------------------- tables ----
def add_order_eval(conn, run_id, rec):
    if conn is None or run_id is None:
        return None
    rec = dict(rec)
    rec.setdefault("captured_at", rec.get("ts") or now_iso())
    return _insert(conn, "order_evaluations", ORDER_COLS, rec,
                   extra={"run_id": run_id})


def update_order_eval(conn, row_id, fields):
    if conn is None or row_id is None:
        return False
    return _update(conn, "order_evaluations", "id", row_id, ORDER_COLS, fields)


def add_candidate_eval(conn, run_id, rec):
    if conn is None or run_id is None:
        return None
    return _insert(conn, "candidate_evaluations", CAND_COLS, dict(rec), extra={"run_id": run_id})


def update_candidate_eval(conn, row_id, fields):
    if conn is None or row_id is None:
        return False
    return _update(conn, "candidate_evaluations", "id", row_id, CAND_COLS, fields)


def add_near_misses(conn, run_id, tier, rejects, cap, captured_at=None):
    """Bounded near-miss capture (owner ruling 2026-12-28): gate-rejected markets ranked by
    velocity desc, truncated to `cap` per tier per run. Missing velocity sorts LAST (misses
    without a printable book are the least actionable). Returns rows written."""
    if conn is None or run_id is None or not rejects:
        return 0
    ranked = sorted(rejects, key=lambda r: -(r.get("vel") if r.get("vel") is not None else -1e9))
    n = 0
    for r in ranked[:max(0, int(cap))]:
        rec = {"tier": tier, "captured_at": captured_at or now_iso(), "status": "rejected",
               "question": str(r.get("q", ""))[:90], "market_slug": r.get("slug"),
               "tok": r.get("tok"), "outcome": r.get("out"), "condition_id": r.get("cond"),
               "best_bid": r.get("bb"), "depth_at_bid": r.get("bd"), "best_ask": r.get("ba"),
               "spread": r.get("spr"), "tot_pct": r.get("tot"), "vel_per_day": r.get("vel"),
               "hours_to_res": r.get("hrs"), "vol_24h": r.get("vol"),
               "kill_reasons_json": json.dumps(r.get("dims") or [], ensure_ascii=False)}
        if _insert(conn, "candidate_evaluations", CAND_COLS, rec, extra={"run_id": run_id}):
            n += 1
    return n


def add_resize(conn, run_id, rec):
    if conn is None or run_id is None:
        return None
    rec = dict(rec)
    rec.setdefault("ts", now_iso())
    return _insert(conn, "resize_actions", RESIZE_COLS, rec, extra={"run_id": run_id})


def add_idle_event(conn, run_id, rec):
    if conn is None or run_id is None:
        return None
    return _insert(conn, "idle_events", IDLE_COLS, rec, extra={"run_id": run_id})


def add_notes(conn, run_id, notes):
    """notes: list of (ts, text) pairs (or bare strings). Verbatim audit trail — survives /tmp
    log rotation. Returns rows written."""
    if conn is None or run_id is None or not notes:
        return 0
    n = 0
    for seq, item in enumerate(notes, start=1):
        ts, text = item if isinstance(item, (tuple, list)) and len(item) == 2 else (None, str(item))
        try:
            conn.execute("INSERT INTO run_notes(run_id, seq, ts, note) VALUES (?,?,?,?)",
                         (run_id, seq, ts, str(text)[:2000]))
            n += 1
        except Exception as e:
            print(f"[db] note {seq} failed: {str(e)[:80]}")
    try:
        conn.commit()
    except Exception:
        pass
    return n


# ------------------------------------------------------------- annotator API ----
def outcomes_pending(conn, min_age_hours=2, max_age_days=45, limit=500):
    """Evaluation rows awaiting outcome annotation: BUY order evals and successful placements,
    aged past settle window, within the retention work-window. Timestamp comparisons NORMALIZE
    BOTH SIDES through datetime() (skill §5 GOTCHA 8 — raw-vs-raw lexcompare across formats is
    silently wrong). Modifiers sanitized via abs() so negative inputs can't produce malformed
    SQL date modifiers."""
    if conn is None:
        return []
    out = []
    _age = f"-{abs(int(min_age_hours))} hours"
    _win = f"-{abs(int(max_age_days))} days"
    try:
        rows = conn.execute("""
            SELECT o.id, o.run_id, o.captured_at, o.tok, o.condition_id, o.question, o.px,
                   o.action, o.tail_bucket, o.side
            FROM order_evaluations o
            LEFT JOIN annotated_outcomes a
              ON a.target_kind='order_eval' AND a.target_id=o.id
            WHERE a.id IS NULL AND o.side='BUY'
              AND datetime(o.captured_at) <= datetime('now', ?)
              AND datetime(o.captured_at) >= datetime('now', ?)
            ORDER BY o.captured_at LIMIT ?""", (_age, _win, int(limit))).fetchall()
        for r in rows:
            out.append({"kind": "order_eval", "id": r[0], "run_id": r[1], "captured_at": r[2],
                        "tok": r[3], "cond": r[4], "q": r[5], "px": r[6], "action": r[7],
                        "bucket": r[8], "side": r[9]})
        rows = conn.execute("""
            SELECT c.id, c.run_id, c.captured_at, c.tok, c.condition_id, c.question, c.placement_json
            FROM candidate_evaluations c
            LEFT JOIN annotated_outcomes a
              ON a.target_kind='placement' AND a.target_id=c.id
            WHERE a.id IS NULL AND c.deploy_outcome IN ('placed','dry_would_place')
              AND datetime(c.captured_at) <= datetime('now', ?)
              AND datetime(c.captured_at) >= datetime('now', ?)
            ORDER BY c.captured_at LIMIT ?""", (_age, _win, int(limit))).fetchall()
        for r in rows:
            out.append({"kind": "placement", "id": r[0], "run_id": r[1], "captured_at": r[2],
                        "tok": r[3], "cond": r[4], "q": r[5], "placement_json": r[6]})
    except Exception as e:
        print(f"[db] outcomes_pending failed: {str(e)[:120]}")
    return out


def write_outcome(conn, rec):
    if conn is None:
        return None
    rec = dict(rec)
    rec.setdefault("annotated_at", now_iso())
    return _insert(conn, "annotated_outcomes", OUTCOME_COLS, rec)


if __name__ == "__main__":
    # smoke: create/verify schema at the default path without touching a live run
    c = connect()
    if c:
        tabs = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        print(f"schema v{c.execute('PRAGMA user_version').fetchone()[0]} tables: {tabs}")
        c.close()
    else:
        print("connect FAILED"); sys.exit(1)
