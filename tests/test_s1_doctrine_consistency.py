#!/usr/bin/env python3
"""Doc↔code consistency + S1-program unit tests (audit 2026-12-27, owner: "review all our
documents ... write unit tests, hunt for bugs, fix commit, push").

No network, no venue keys. Three families of checks:
  A. pure-function unit tests (calibrate grading windows, study parsers, cron S1 helpers)
  B. hermetic graduation-tracker test (tmp sqlite + fixture attribution rows, TG suppressed)
  C. doctrine↔code consistency: constants parsed from BOTH sides must agree; artifact CSVs
     must still reproduce the numbers cited in doctrine §11.
Run: python3 tests/test_s1_doctrine_consistency.py
"""
import ast
import csv
import importlib.util
import json
import os
import py_compile
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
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


def read(p):
    with open(os.path.join(ROOT, p)) as f:
        return f.read()


DOCTRINE = read("pmkt_high_vel_high_conf_advisor.md")
CRON_SRC = read("order_hygiene_cron.py")

print("--- compile gate (all scripts we test or cite)")
for f in ("order_hygiene_cron.py", "ladder/calibrate.py", "ladder/fill_study.py",
          "ladder/latency_probe.py", "gen_portfolio_chart.py", "compounding_audit.py"):
    p = os.path.join(ROOT, f)
    ok = os.path.exists(p)
    if ok:
        try:
            py_compile.compile(p, doraise=True)
        except Exception as e:
            ok = False
            detail = str(e)[:100]
        else:
            detail = ""
    check(f"compiles: {f}", ok, detail if ok else "missing or syntax error")

cal = load("ladder/calibrate.py", "cal_under_test")
fs = load("ladder/fill_study.py", "fs_under_test")
lp = load("ladder/latency_probe.py", "lp_under_test")

print("--- A1. calibrate.band boundaries")
cases = [(None, None), (0.0, "<0.50"), (0.499, "<0.50"), (0.5, "0.50-0.80"), (0.799, "0.50-0.80"),
         (0.8, "0.80-0.90"), (0.899, "0.80-0.90"), (0.9, "0.90-0.95"), (0.949, "0.90-0.95"),
         (0.95, "0.95-0.97"), (0.969, "0.95-0.97"), (0.97, "0.97-0.99"), (0.989, "0.97-0.99"),
         (0.99, ">=0.99"), (1.0, ">=0.99")]
check("band() all 15 boundary cases", all(cal.band(x) == b for x, b in cases),
      [(x, cal.band(x), b) for x, b in cases if cal.band(x) != b])

print("--- A2. calibrate time helpers")
a = cal.parse_iso("2026-12-27T12:00:00+00:00")
bnaive = cal.parse_iso("2026-12-27T12:00:00")
check("parse_iso aware passthrough", a is not None and a.utcoffset().total_seconds() == 0)
check("parse_iso naive gets UTC", bnaive is not None and bnaive.tzinfo is not None)
check("parse_iso garbage -> None", cal.parse_iso("not-a-date") is None)
res_t = cal.parse_iso("2026-12-27T12:00:00+00:00")
check("hrs_before 6h", abs(cal.hrs_before(res_t, "2026-12-27T06:00:00+00:00") - 6.0) < 1e-9)
check("hrs_before negative after resolution", cal.hrs_before(res_t, "2026-12-27T13:00:00+00:00") < 0)
snaps = [(0.90, 0.91, "2026-12-26T00:00:00+00:00"),   # 36h out
         (0.92, 0.93, "2026-12-26T13:00:00+00:00"),   # 23h out  <- inside [20,28]
         (0.93, 0.94, "2026-12-26T14:00:00+00:00"),   # 22h out  <- inside, LAST
         (0.95, 0.96, "2026-12-27T00:00:00+00:00")]   # 12h out  (outside)
w = cal.pick_window(snaps, res_t, 20, 28)
check("pick_window takes LAST inside window", w is not None and w[0] == 0.93, w)
check("pick_window empty outside", cal.pick_window(snaps[:1], res_t, 20, 28) is None)

print("--- A3. study parsers share calendar semantics")
for mod, nm in ((fs, "fill_study"), (lp, "latency_probe")):
    d = mod.parse_iso("2026-12-27T12:00:00")
    check(f"{nm}.parse_iso naive->UTC", d is not None and d.tzinfo is not None)
    check(f"{nm}.parse_iso bad->None", mod.parse_iso("???") is None)

print("--- A4. latency probe s/ms regression lock (the quiet-loop bug class)")
LP_SRC = read("ladder/latency_probe.py")
check("quiet bounds convert epoch seconds -> ms explicitly",
      "int(t_lo.timestamp() * 1000)" in LP_SRC and "int(t_hi.timestamp() * 1000)" in LP_SRC)
check("move-window exclusion is interval-based (near_move)", "def near_move(" in LP_SRC
      and "any(a <= ms <= b for a, b in move_windows)" in LP_SRC)

print("--- A5. cron S1 helpers (ast-extracted; module itself is NOT import-safe)")
tree = ast.parse(CRON_SRC)
wanted = {"horizon_floor", "band_name", "_ledger_cell_edges", "cell_edge"}
ns = {"os": os, "json": json, "HERE": ROOT, "CAL_TIGHTEN": 0.0}
found = set()
for node in tree.body:
    if isinstance(node, ast.FunctionDef) and node.name in wanted:
        exec(compile(ast.Module(body=[node], type_ignores=[]), "<cron>", "exec"), ns)
        found.add(node.name)
check("all four S1 helpers extracted", found == wanted, wanted - found)
hf = ns["horizon_floor"]
check("floor None->0.95", hf(None) == 0.95)
check("floor 6h->0.90", hf(6) == 0.90)
check("floor 24h->0.90 (inclusive)", hf(24) == 0.90)
check("floor 24.1h->0.95", hf(24.1) == 0.95)
check("floor 48h->0.95 (inclusive)", hf(48) == 0.95)
check("floor 48.1h->0.97", hf(48.1) == 0.97)
check("floor 848h->0.97", hf(848) == 0.97)
ns["CAL_TIGHTEN"] = 0.02
check("tighten adds +0.02 (6h->0.92)", hf(6) == 0.92)
check("tighten caps at 0.98 (>48h)", hf(848) == 0.98)
check("tighten None-horizon ->0.97", hf(None) == 0.97)
ns["CAL_TIGHTEN"] = 0.0
bn = ns["band_name"]
check("band_name matches calibrate.band", all(bn(x) == (cal.band(x) or "") for x in (0.1, 0.55, 0.85, 0.93, 0.96, 0.98, 0.995)))
edges = ns["_ledger_cell_edges"]()
# independent recompute from the ledger csv
agg = {}
with open(os.path.join(ROOT, "out", "calibration_ledger.csv")) as f:
    for r in csv.DictReader(f):
        for bk, vk in (("t24_band", "t24_bid"), ("t48_band", "t48_bid")):
            b = (r.get(bk) or "").strip()
            if not b:
                continue
            try:
                bidv = float(r.get(vk) or 0.0)
            except Exception:
                bidv = 0.0
            a2 = agg.setdefault(b, [0, 0, 0.0])
            a2[0] += 1
            a2[1] += int(str(r.get("win")) == "1")
            a2[2] += bidv
expect = {b: (w2 / n - s / n) for b, (n, w2, s) in agg.items() if n >= 5}
check("cell edges == independent ledger recompute", edges == expect and len(edges) > 0,
      {k: (round(edges.get(k, 0), 4), round(v, 4)) for k, v in expect.items() if abs(edges.get(k, 0) - v) > 1e-9})
check("fat/core/chaser ordering as taught in §11.2",
      edges.get("0.90-0.95", 0) > edges.get("0.95-0.97", 0) > edges.get("0.97-0.99", 0) > edges.get(">=0.99", 0))
ns["CELL_EDGES"] = edges   # module assigns CELL_EDGES = _ledger_cell_edges() at import; replicate for cell_edge
ce = ns["cell_edge"]
check("cell_edge routes bb through band_name", ce({"bb": 0.93}) == edges.get("0.90-0.95"), ce({"bb": 0.93}))
print("--- A6. S1 shared-path constants resolve INSIDE the repo (2026-12-27 audit bug class)")
check("cron ENTRY_CELLS points at <repo>/out/entry_cells.jsonl",
      'os.path.join(HERE, "out", "entry_cells.jsonl")' in CRON_SRC
      and ".." not in CRON_SRC.split("ENTRY_CELLS")[1].split("#")[0].split("\n")[0])
check("cron ledger read uses repo-root-relative out/", 'os.path.join(HERE, "out", "calibration_ledger.csv")' in CRON_SRC)

print("--- B. graduation tracker (hermetic: tmp sqlite + fixtures, TG suppressed)")
os.environ["S1_NO_TG"] = "1"
tmpd = tempfile.mkdtemp(prefix="grad_test_")
db_path = os.path.join(tmpd, "mini.db")
con = sqlite3.connect(db_path)
con.execute("CREATE TABLE markets (market_id TEXT, clob_token_ids TEXT, resolved_prices TEXT, status TEXT)")
con.executemany("INSERT INTO markets VALUES (?,?,?,?)", [
    ("m1", '["tokW1","tokW1b"]', "[1,0]", "closed"),
    ("m2", '["tokL1"]', "[0,1]", "closed"),
    ("m3", '["tokO1"]', None, "open"),           # unresolved -> counts as open
    ("m4", "not-json", "[1,0]", "closed"),       # corrupt token column -> skipped safely
])
con.commit()
con.close()


def entry(tok, i, band="0.90-0.95"):
    return json.dumps({"ts": f"2026-12-27T00:00:{i:02d}Z", "tier": "normal", "tok": tok,
                       "q": "fixture leg", "px": 0.92, "shares": 108.7, "usd": 100.0,
                       "hrs_at_entry": 20.0, "band": band, "tail": "BTC", "verdict": "RESTING-CONFIRMED"})


def run_grad(entry_rows, state_name):
    ep = os.path.join(tmpd, entry_rows and "ent_" + state_name or "ent_x")
    with open(ep, "w") as f:
        f.write("\n".join(entry_rows) + "\n")
    sp = os.path.join(tmpd, state_name)
    cal.ENTRY_CELLS, cal.GRAD_STATE, cal.DB = ep, sp, db_path
    import io, contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        cal.graduation_report()
    return buf.getvalue(), sp


# sub-threshold: 2 resolved (1W/1L) + 1 open -> report only, NO state file
out, sp = run_grad([entry("tokW1", 1), entry("tokL1", 2), entry("tokO1", 3)], "state_sub.json")
check("sub-threshold: no notification state written", not os.path.exists(sp))
check("sub-threshold: W/L/open counted correctly", "1W/1L" in out and "open 1" in out, out[-200:])
# threshold crossed WITH a loss -> continues-phase-in proposal, state recorded, TG suppressed
rows8w = [entry("tokW1", i) for i in range(1, 9)]
rows2l = [entry("tokL1", i) for i in range(9, 11)]
out, sp = run_grad(rows8w + rows2l, "state_loss.json")
st = json.load(open(sp))
check("threshold+loss: state records notify@10", st.get("grad_notified") is True and st.get("count_at_notify") == 10, st)
check("threshold+loss: TG suppressed in test mode", st.get("tg_sent") is False)
check("threshold+loss: continues-phase-in wording", "CONTINUES" in out, out[-200:])
# all-clean threshold -> promotion proposal wording
out_c, sp_c = run_grad([entry("tokW1", i) for i in range(1, 11)], "state_clean.json")
check("all-clean: promotion proposal wording", "promote" in out_c.lower() and "OWNER RULING REQUIRED" in out_c, out_c[-220:])
# missing attribution file degrades gracefully (production state today)
cal.ENTRY_CELLS = os.path.join(tmpd, "does_not_exist.jsonl")
import io as _io, contextlib as _cl
buf = _io.StringIO()
with _cl.redirect_stdout(buf):
    cal.graduation_report()
check("missing attribution file -> graceful notice", "no entry-cell attribution" in buf.getvalue())
del os.environ["S1_NO_TG"]

print("--- C1. engine constants vs doctrine numbers")
consts = {}
for node in ast.parse(CRON_SRC).body:
    if isinstance(node, ast.Assign):
        for t in node.targets:
            if isinstance(t, ast.Name) and t.id in ("CUSHION", "RELAX_RESERVE", "MIN_CLIP",
                                                     "VEL_NORMAL", "VEL_RELAXED", "CRYPTO_MARKET_CAP"):
                try:
                    consts[t.id] = ast.literal_eval(node.value)
                except Exception:
                    pass
check("CUSHION == $20 (R3 / §7)", consts.get("CUSHION") == 20.0, consts)
check("RELAX_RESERVE == $200 (§7 excess-above-$200)", consts.get("RELAX_RESERVE") == 200.0, consts)
check("MIN_CLIP == $0 (owner 2nd ruling)", consts.get("MIN_CLIP") == 0.0, consts)
check("velocity floors both 0.5 (§7)", consts.get("VEL_NORMAL") == 0.5 and consts.get("VEL_RELAXED") == 0.5, consts)
check("CRYPTO_MARKET_CAP == 0.05 (owner 2026-12-27)", consts.get("CRYPTO_MARKET_CAP") == 0.05, consts)
check("doctrine cites $20 cushion + $200 reserve + 0.5%/day + 72–96h + 12–96 hours + 1.5–11%",
      all(tok in DOCTRINE for tok in ("≥ $20 uncommitted", "excess above $200", "0.5%/day",
                                      "72–96h", "12–96 hours", "1.5% and 11%")))
rp_src = read("rewards_pilot.py")
_rp_consts = {}
for node in ast.parse(rp_src).body:
    if isinstance(node, ast.Assign):
        for t in node.targets:
            if isinstance(t, ast.Name) and t.id in ("TOTAL_CAP", "MARKET_CAP", "CASH_FLOOR", "MAX_POOL"):
                try:
                    _rp_consts[t.id] = ast.literal_eval(node.value)
                except Exception:
                    pass
check("pilot caps == doctrine §5.5 ($500/$100/floor $60/pool ≤$80)",
      _rp_consts.get("TOTAL_CAP") == 500.0 and _rp_consts.get("MARKET_CAP") == 100.0
      and _rp_consts.get("CASH_FLOOR") == 60.0 and _rp_consts.get("MAX_POOL") == 80.0, _rp_consts)
check("doctrine §5.5 quotes the same numbers",
      all(tok in DOCTRINE for tok in ("**$500**", "`CASH_FLOOR = $60`", "$3–80/day"))
      and "(code carried $50" not in DOCTRINE)
check("doctrine depth gate cites 100/40 split + 2¢ spread",
      "≥ **100 shares**" in DOCTRINE and "≥ 40 sh" in DOCTRINE and "≤ **2¢**" in DOCTRINE)
check("frontmatter equity refreshed in BOTH advisors (stale '(~$1.5k)' pattern gone)",
      "≈$5.5K" in DOCTRINE and "(~$1.5k)" not in DOCTRINE
      and "≈$5.5K" in read("pmkt_high_vel_movement_advisor.md")
      and "$1.5k" not in read("pmkt_high_vel_movement_advisor.md"))

print("--- C2. audit fixes are locked in the engine source")
check("deploy depth recheck mirrors hunt's crypto-aware gate",
      "(40 if crypto else 100)" in CRON_SRC and '40 if r.get("crypto") else 100' in CRON_SRC)
check("relaxed-tier guard requires ACTUAL excess over reserve",
      "unpinned2 > RELAX_RESERVE and budget >= MIN_CLIP" in CRON_SRC)
check("zero-size clip guard present", "zero-size clip" in CRON_SRC)
check("fat-tail phase-in literal intact (200 core / 100 fat)",
      "200.0 if bb >= 0.95 else 100.0" in CRON_SRC)
check("40%-of-book discipline intact", "0.40 * bd * bb" in CRON_SRC)

print("--- C3. shared-path constants agree across grader/engine")
CAL_SRC = read("ladder/calibrate.py")
check("breaker alert path identical in both files",
      '"/tmp/opencode/calibration_alert.json"' in CRON_SRC and "calibration_alert.json" in CAL_SRC)
check("attribution file basename shared", "entry_cells.jsonl" in CRON_SRC and "entry_cells.jsonl" in CAL_SRC)
check("grader TIGHTEN == engine breaker tighten default (0.02)", cal.TIGHTEN == 0.02 and '"tighten", 0.02' in CRON_SRC)
check("graduation constants match §11.6 rule 6 (~10 legs, fat band 0.90-0.95)",
      cal.GRAD_N == 10 and cal.FAT_BAND == "0.90-0.95" and "~10 resolved fat-zone legs" in DOCTRINE)

print("--- C4. artifact CSVs still reproduce the doctrine §11 numbers")
fill_rows = list(csv.DictReader(open(os.path.join(ROOT, "out", "fill_study_20261227.csv"))))
fat_touch = next(r for r in fill_rows if r["entry_band"] == "0.90-0.95" and r["variant"] == "touch")
core_touch = next(r for r in fill_rows if r["entry_band"] == "0.95-0.98" and r["variant"] == "touch")
check("fill study: fat touch 75.0% n=52, core touch 23.0% n=87",
      fat_touch["fill_pct"] == "75.0" and fat_touch["entries"] == "52"
      and core_touch["fill_pct"] == "23.0" and core_touch["entries"] == "87",
      (fat_touch, core_touch))
check("doctrine §11.3 quotes the measured rates", all(t in DOCTRINE for t in
      ("**75.0%**", "63.5%", "53.8%", "**23.0%**", "14.9%", "10.3%")))
lat_rows = list(csv.DictReader(open(os.path.join(ROOT, "out", "latency_study_20261227.csv"))))
moves = [r for r in lat_rows if r["moved_gt_0.75pct"] == "1"]
quiets = [r for r in lat_rows if r["moved_gt_0.75pct"] == "0"]
resp = [r for r in moves if abs(float(r["d_plus30"])) > 0.005]
absorbed = sorted(float(r["absorbed_within_5min"]) for r in resp if r["absorbed_within_5min"])
agree = sum(1 for r in resp if (float(r["d_plus30"]) > 0) == (float(r["btc_ret"]) > 0))
med = absorbed[len(absorbed) // 2]
qresp = [r for r in quiets if abs(float(r["d_plus30"])) > 0.005]
qabs_all = sorted(abs(float(r["d_plus30"])) for r in quiets)   # mirror latency_probe.stats(): median over ALL rows incl. flats
check("latency: 24 move events, all responded", len(moves) == 24 and len(resp) == 24, (len(moves), len(resp)))
check("latency: median absorbed-within-5min ~= 92%", abs(med - 0.92) < 0.005, med)
check("latency: direction agreement 20/24", agree == 20, agree)
check("latency: quiet baseline 120 sampled / 111 responded / median |d30| 2.9c (all-rows basis)",
      len(quiets) == 120 and len(qresp) == 111 and abs(qabs_all[len(qabs_all) // 2] - 0.029) < 0.0005,
      (len(quiets), len(qresp), qabs_all[len(qabs_all) // 2]))
check("doctrine §11.4 quotes 92% / 20/24 / 2.9¢",
      "median 92%" in DOCTRINE and "20/24" in DOCTRINE and "2.9¢" in DOCTRINE)

print("--- C5. calibration ledger schema health")
led_path = os.path.join(ROOT, "out", "calibration_ledger.csv")
with open(led_path) as f:
    rdr = csv.DictReader(f)
    hdr = rdr.fieldnames
    rows = list(rdr)
BANDS = {"<0.50", "0.50-0.80", "0.80-0.90", "0.90-0.95", "0.95-0.97", "0.97-0.99", ">=0.99", ""}
check("ledger header == grader COLS", hdr == cal.COLS, hdr)
check("ledger win column binary", all(r["win"] in ("0", "1") for r in rows))
check("ledger bands within known vocabulary",
      all(r[c] in BANDS for r in rows for c in ("final_band", "t24_band", "t48_band")))
check("ledger non-empty and unique by market_id",
      len(rows) > 1000 and len({r["market_id"] for r in rows}) == len(rows))

print("--- C6. crontab registration (skipped gracefully off-host)")
if shutil.which("crontab"):
    tab = subprocess.run(["crontab", "-l"], capture_output=True, text=True).stdout
    check("daily grader registered (33 4 * * * calibrate.py)", "33 4 * * *" in tab and "calibrate.py" in tab)
    check("hygiene cron registered (10 */2 * * *)", "10 */2 * * *" in tab and "order_hygiene_cron.py" in tab)
else:
    print("  SKIP crontab not available on this host")

print()
if FAILS:
    print(f"{len(FAILS)} FAILURE(S): " + "; ".join(FAILS))
    sys.exit(1)
print("ALL CONSISTENCY TESTS PASSED")
