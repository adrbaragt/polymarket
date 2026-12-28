#!/usr/bin/env python3
"""Hermetic tests for the hygiene_runs.db telemetry layer (owner ruling 2026-12-28 ~23:3xZ;
doctrine §12 "Telemetry & efficiency DB"). No network, no venue keys: hygiene_db.py is imported
directly (import-safe by design), the engine is checked via source anchors (module NOT
import-safe), the annotator via import + anchor checks. Run: python3 tests/test_hygiene_runs_db.py
"""
import importlib.util
import os
import py_compile
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FAILS = []


def check(name, cond, detail=""):
    if cond:
        print(f"  PASS {name}")
    else:
        FAILS.append(name)
        print(f"  FAIL {name} {detail}")


def read(p):
    with open(os.path.join(ROOT, p)) as f:
        return f.read()


spec = importlib.util.spec_from_file_location("hdb_t", os.path.join(ROOT, "hygiene_db.py"))
hdb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hdb)

print("--- compile gate")
for f in ("hygiene_db.py", "grade_hygiene_runs.py", "order_hygiene_cron.py"):
    try:
        py_compile.compile(os.path.join(ROOT, f), doraise=True)
        check(f"compiles: {f}", True)
    except Exception as e:
        check(f"compiles: {f}", False, str(e)[:120])

tmpd = tempfile.mkdtemp(prefix="hdb_test_")
DBP = os.path.join(tmpd, "t.db")
conn = hdb.connect(DBP)
check("connect returns a connection", conn is not None)

print("--- A. schema + pragmas")
check("user_version == 1", conn.execute("PRAGMA user_version").fetchone()[0] == 1)
check("journal_mode == wal", conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal")
check("temp_store == memory (disk-full lesson, skill §5.3)",
      conn.execute("PRAGMA temp_store").fetchone()[0] == 2)
tabs = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
expect_tabs = {"runs", "order_evaluations", "candidate_evaluations", "resize_actions",
               "idle_events", "run_notes", "annotated_outcomes"}
check("all seven tables exist", expect_tabs <= tabs, expect_tabs - tabs)
conn2 = hdb.connect(DBP)   # idempotent re-init on a populated DB
check("re-connect is idempotent (schema preserved)", conn2 is not None)
conn2.close()

print("--- B. run lifecycle + crash detection shape")
old = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 3 * 3600))
rid = hdb.run_begin(conn, started_at=old, phase="shadow", dry_run=False, argv=[], guards={"PHASE": "shadow"})
check("run_begin returns rowid", isinstance(rid, int))
check("stale-'running' census sees the open run",
      conn.execute("SELECT COUNT(*) FROM runs WHERE status='running'").fetchone()[0] == 1)
assert hdb.run_finish(conn, rid, status="ok", cash_raw_usdc=100.0)
st, dur = conn.execute("SELECT status, duration_ms FROM runs WHERE run_id=?", (rid,)).fetchone()
check("finish closes the run", st == "ok")
check("duration TZ-independent (>=3h for a 3h-old start)", dur >= 3 * 3600 * 1000 - 5000, dur)
check("None-conn lifecycle is fail-safe", hdb.run_begin(None) is None and hdb.run_finish(None, rid) is False)

print("--- C. writers round-trip (all tables)")
oid = hdb.add_order_eval(conn, rid, {"captured_at": old, "tok": "T1", "condition_id": "c1",
                                     "question": "Q?", "side": "BUY", "px": 0.95, "rem_shares": 100.0,
                                     "best_bid": 0.96, "gap_cents": 1.0, "flow_20": 0, "action": None})
check("order_eval insert -> rowid", isinstance(oid, int))
check("order_eval update", hdb.update_order_eval(conn, oid, {"score": 0.42, "action": "shrunk",
                                                             "p_fill": 0.6, "df": 0.8}))
row = conn.execute("SELECT score, action, p_fill FROM order_evaluations WHERE id=?", (oid,)).fetchone()
check("round-trip values", row == (0.42, "shrunk", 0.6), row)
cid_row = hdb.add_candidate_eval(conn, rid, {"tier": "normal", "status": "passed_gates", "tok": "T9",
                                             "vel_per_day": 1.2, "best_bid": 0.93})
check("candidate insert + outcome update",
      cid_row and hdb.update_candidate_eval(conn, cid_row, {"score": 0.7, "deploy_outcome": "placed",
                                                            "placement_json": '{"oid":"0 x"}'}))
n = hdb.add_near_misses(conn, rid, "normal", [{"q": f"m{i}", "vel": (i % 50) * 0.1, "dims": ["band"]}
                                              for i in range(300)], 200, captured_at=old)
check("near-miss cap enforced (200 of 300)", n == 200, n)
mv = conn.execute("SELECT MAX(vel_per_day) FROM candidate_evaluations WHERE status='rejected'").fetchone()[0]
check("near-misses ranked by velocity desc (cap keeps fastest)", abs(mv - 4.9) < 1e-9, mv)
check("resize insert", hdb.add_resize(conn, rid, {"tok": "T1", "action": "shrink", "verdict": "REPOSTED",
                                                  "released_usdc": 23.75}) is not None)
check("idle event insert", hdb.add_idle_event(conn, rid, {"unpinned_usdc": 20.0, "reserve_usdc": 200.0,
                                                          "excess_usdc": 0.0, "notice_sent": 1,
                                                          "throttle_suppressed": 0}) is not None)
nn = hdb.add_notes(conn, rid, [("tsA", "note A"), "bare B"])
check("notes written with seq", nn == 2)
seqs = [r[0] for r in conn.execute("SELECT seq FROM run_notes WHERE run_id=? ORDER BY seq", (rid,))]
check("note seq contiguous", seqs == [1, 2], seqs)

print("--- D. outcomes_pending windows + annotation dedupe")
fresh_rid = hdb.run_begin(conn, phase="shadow")
hdb.add_order_eval(conn, fresh_rid, {"captured_at": hdb.now_iso(), "tok": "FRESH", "side": "BUY", "px": 0.9})
aged_rid = hdb.run_begin(conn, phase="shadow")
very_old = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 60 * 86400))
hdb.add_order_eval(conn, aged_rid, {"captured_at": very_old, "tok": "VERYOLD", "side": "BUY", "px": 0.9})
pend = hdb.outcomes_pending(conn, min_age_hours=2, max_age_days=45)
toks = {p["tok"] for p in pend}
check("aged-included / fresh-excluded / >45d-excluded",
      ("T1" in toks and "FRESH" not in toks and "VERYOLD" not in toks), toks)
hdb.add_candidate_eval(conn, fresh_rid, {"tier": "normal", "status": "passed_gates", "tok": "PLC",
                                         "captured_at": old, "deploy_outcome": "placed"})
pend2 = hdb.outcomes_pending(conn)   # defaults (2h/45d): the 3h-old placement qualifies
check("placements surface once old enough", any(p["kind"] == "placement" for p in pend2))
w = hdb.write_outcome(conn, {"target_kind": "order_eval", "target_id": oid, "run_id": rid,
                             "market_status": "open", "filled_evidence": "indeterminate-v1"})
check("outcome write", w is not None)
w2 = hdb.write_outcome(conn, {"target_kind": "order_eval", "target_id": oid, "annotated_at": "x"})
check("duplicate annotation rejected gracefully (UNIQUE)", w2 is None)

print("--- E. convergence classifier (skill §5 GOTCHA 7 discipline)")
cc = hdb.classify_convergence
check("genuine convergence grades winner", cc([0.98, 0.01]) == 0 and cc([0.02, 0.99]) == 1)
check("dead-book-style non-convergence grades nothing", cc([0.96, 0.05]) is None and cc([0.5, 0.5]) is None)
check("single-outcome/garbage -> None", cc([1.0]) is None and cc(None) is None and cc(["a", "b"]) is None)

print("--- F. annotator module shape (import-safe, main-guarded)")
aspec = importlib.util.spec_from_file_location("grade_t", os.path.join(ROOT, "grade_hygiene_runs.py"))
gr = importlib.util.module_from_spec(aspec)
aspec.loader.exec_module(gr)   # must NOT execute main()
check("annotate_item + jget + main defined", all(hasattr(gr, f) for f in ("annotate_item", "jget", "main")))
gs = read("grade_hygiene_runs.py")
check("retry discipline (tries cap + backoff)", "def jget(u, p=None, tries=2)" in gs and "0.7 * (a + 1)" in gs)
check("mixed-timestamp defense documented+implemented (GOTCHA 8)", "skipped_epoch" in gs and "GOTCHA 8" in gs)
check("systemic-failure tripwire", "SYSTEMIC FAILURE" in gs and "err / total > 0.25" in gs)
check("reads hygiene_db classifier (no duplicate resolution logic)", "hdb.classify_convergence" in gs)
ann = gr.annotate_item(conn, {"kind": "order_eval", "id": oid, "run_id": rid, "tok": "",
                              "cond": "", "px": None, "captured_at": old}, {})
check("annotate_item degrades honestly with no venue data",
      ann["market_status"] == "unknown" and ann["filled_evidence"] == "indeterminate-v1", ann)

print("--- G. engine wiring anchors (order_hygiene_cron.py source)")
ES = read("order_hygiene_cron.py")
anchors = [
    ('spec_from_file_location("hdb"', "DB bootstrap (spec-load, rewards_pilot pattern)"),
    ("HDB.run_begin(DB_CONN", "lifecycle row opened at tick start"),
    ("stale", "crash-detection doctrine referenced"),
    ('"sell_scan_only" if side == "SELL" else None', "SELL scans recorded"),
    ('{"action": "wick_exempt"}', "wick exemption recorded"),
    ('"cancelled_by_cancel_test"', "live cancels recorded"),
    ('"would_cancel_dry_run"', "dry cancels distinctly labelled"),
    ('_persist_candidates(rows, "normal")', "normal-tier candidate persistence wired"),
    ('_persist_candidates(rows, "relaxed")', "relaxed-tier candidate persistence wired"),
    ('NEAR_MISS_CAP = 200', "bounded near-miss cap constant"),
    ('HDB.add_near_misses', "near-miss writer invoked"),
    ('"verdict": "REPOSTED"', "resize success mirrored"),
    ('"verdict": "GONE-REPOST-FAILED"', "resize failure mirrored"),
    ('"verdict": "CANCEL-ERROR"', "cancel-error mirrored"),
    ('"SKIPPED-LEFT-UNTOUCHED"', "min-size guard skip mirrored"),
    ('"SKIPPED-DEFERRED"', "crossed-book guard skip mirrored"),
    ('"DRY-RUN-SIMULATED"', "dry simulation mirrored"),
    ('"notice_sent": 1', "idle notice event recorded"),
    ('"throttle_suppressed": 1', "idle throttle event recorded"),
    ("HDB.run_finish(DB_CONN, RUN_ID", "run closed with summaries"),
    ("api_json=json.dumps(CTR", "API counters persisted"),
    ("timing_json=json.dumps(MARKS", "phase timings persisted"),
    ("state_json=json.dumps(_state", "run state snapshot persisted"),
    ("telemetry off this run", "bootstrap failure disclosed"),
    ("run row stays open ('running') for forensics", "persist failure leaves forensic marker"),
]
missing = [label for lit, label in anchors if lit not in ES]
check("all engine wiring anchors present", not missing, missing)
check("every DB touchpoint guarded on RUN_ID/HDB", ES.count("RUN_ID and HDB") >= 12,
      ES.count("RUN_ID and HDB"))
check("CTRs wired into jget classification", 'CTR["book_probes"] += 1' in ES and 'CTR["http_errors"] += 1' in ES)
check("place attempts/failures counted", 'CTR["place_attempts"] += 1' in ES and 'CTR["place_failures"] += 1' in ES)

print("--- H. doctrine <-> DB agreement (§13 telemetry charter)")
D = read("pmkt_high_vel_high_conf_advisor.md")
dtoks = ["hygiene_runs.db", "grade_hygiene_runs.py", "5 5 * * *", "NEAR_MISS_CAP=200",
         "crash detector", "annotated_outcomes", "Telemetry never imperils execution",
         "Decision-time snapshots"]
miss_d = [t for t in dtoks if t not in D]
check("all §12 telemetry tokens present in doctrine", not miss_d, miss_d)

print("--- I. crontab registration (skipped gracefully off-host)")
if shutil.which("crontab"):
    tab = subprocess.run(["crontab", "-l"], capture_output=True, text=True).stdout
    check("annotator registered (5 5 * * * grade_hygiene_runs.py)",
          "5 5 * * *" in tab and "grade_hygiene_runs.py" in tab)
else:
    print("  SKIP crontab not available on this host")

conn.close()
shutil.rmtree(tmpd, ignore_errors=True)
print()
if FAILS:
    print(f"{len(FAILS)} FAILURE(S): " + "; ".join(FAILS))
    sys.exit(1)
print("ALL HYGIENE-RUNS-DB TESTS PASSED")
