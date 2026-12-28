#!/usr/bin/env python3
"""Hermetic tests for the value-weighted rebalancer (owner ruling 2026-12-28, doctrine §12).

No network, no venue keys — order_hygiene_cron.py is NOT import-safe (module-level client()),
so pure cores are AST-extracted exactly like tests/test_s1_doctrine_consistency.py does it.
Four families: A pure-function units, B constant locks, C wiring/source anchors,
D doctrine<->code numeric agreement. Run: python3 tests/test_value_weighted_rebalancer.py
"""
import ast
import math
import os
import py_compile
import sys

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


CRON_SRC = read("order_hygiene_cron.py")
DOCTRINE = read("pmkt_high_vel_high_conf_advisor.md")

print("--- compile gate")
try:
    py_compile.compile(os.path.join(ROOT, "order_hygiene_cron.py"), doraise=True)
    check("order_hygiene_cron.py compiles", True)
except Exception as e:
    check("order_hygiene_cron.py compiles", False, str(e)[:120])

tree = ast.parse(CRON_SRC)
WANTED = {"fill_prob", "bucket_cap", "df_from_others", "score_of",
          "pick_divest_source", "deploy_order", "band_name", "cell_edge"}
ns = {"math": math, "HYST": 1.25, "CELL_EDGES": {}, "re": __import__("re")}
found = set()
for node in tree.body:
    if isinstance(node, ast.FunctionDef) and node.name in WANTED:
        exec(compile(ast.Module(body=[node], type_ignores=[]), "<cron>", "exec"), ns)
        found.add(node.name)
check("all eight rebalancer helpers extracted", found == WANTED, WANTED - found)

print("--- A1. fill_prob: v1 prior locks + shape")
fp = ns["fill_prob"]
p_at, comps_at = fp(0.0, 0, None, at_top=True)
check("at-top, no flow, unknown horizon -> 0.35 (1.0 x 0.35 x 1.0)", p_at == 0.35, p_at)
check("components logged (top/flow/time)", set(comps_at) == {"top", "flow", "time"}, comps_at)
gaps = [0.0, 1.0, 3.0, 10.0, 100.0, 10000.0]
ps = [fp(g, 2, 48.0)[0] for g in gaps]
check("monotone non-increasing in gap", all(a >= b for a, b in zip(ps, ps[1:])), ps)
bounds_ok = True
for g in gaps:
    for fl in (0, 1, 3):
        for h in (None, 0.5, 24.0, 48.0, 1000.0):
            p, _ = fp(g, fl, h)
            if not (0.01 <= p <= 0.99):
                bounds_ok = False
check("clipped to [0.01, 0.99] across the input grid", bounds_ok)
f0 = fp(0.0, 0, 48.0)[0]; f1 = fp(0.0, 1, 48.0)[0]; f2 = fp(0.0, 2, 48.0)[0]
check("flow tiers strictly increasing 0<1<2+", f0 < f1 < f2, (f0, f1, f2))
_, c_short = fp(0.0, 5, 0.5)
_, c_long = fp(0.0, 5, 1000.0)
_, c_none = fp(0.0, 5, None)
check("time factor floors at 0.4 (short)", c_short["time"] == 0.4, c_short)
check("time factor caps at 1.0 (long)", c_long["time"] == 1.0, c_long)
check("unknown horizon -> time 1.0 (neutral)", c_none["time"] == 1.0, c_none)

print("--- A2. bucket_cap + df_from_others")
bc = ns["bucket_cap"]; dfo = ns["df_from_others"]
check("spike-side cap 10% of TV", bc("BTC-spike", 1000.0) == 100.0)
check("generic family cap 20% of TV", bc("GEO", 1000.0) == 200.0 and bc("MATHAI", 1000.0) == 200.0)
check("DF: zero others -> 1.0", dfo(0.0, 200.0) == 1.0)
check("DF: others == cap -> 0.0", dfo(200.0, 200.0) == 0.0)
check("DF: others > cap clamps to 0.0", dfo(500.0, 200.0) == 0.0)
check("DF: half-cap -> 0.5", abs(dfo(100.0, 200.0) - 0.5) < 1e-9)
check("DF: non-positive cap -> 0.0 (fail-closed)", dfo(0.0, 0.0) == 0.0 and dfo(0.0, -5.0) == 0.0)
grid_ok = all(0.0 <= dfo(o, c) <= 1.0 for o in (0.0, 1.0, 99.0, 100.0, 1e9) for c in (100.0, 1e6))
check("DF always within [0,1]", grid_ok)

print("--- A3. score_of")
so = ns["score_of"]
check("product arithmetic", so(0.5, 0.5, 2.0) == 0.5)
check("negative edge clamps to 0", so(0.9, 0.9, -3.0) == 0.0)

print("--- A4. pick_divest_source (HYST margin, guards)")
pds = ns["pick_divest_source"]
fixture = {
    "tA": {"score": 0.10, "eligible": True},
    "tB": {"score": 0.50, "eligible": True},   # too strong to fund anything below 0.625
    "tC": {"score": 0.20, "eligible": False},  # ineligible (cooldown / unscorable / skipped)
    "tD": {"score": 0.30, "eligible": True},
}
check("lowest eligible source passing the 1.25x margin", pds(fixture, 0.40) == "tA", pds(fixture, 0.40))
check("margin boundary INCLUSIVE (cand 0.125 funds tA@0.10)", pds(fixture, 0.125) == "tA")
check("just below margin -> None (no forced trades)", pds(fixture, 0.1249) is None)
check("strong order never funded downward-paired", pds(fixture, 0.40) != "tB")
check("exclude set respected", pds(fixture, 0.40, exclude={"tA"}) == "tD")
check("cooldown filter respected", pds(fixture, 0.40, cooldown_ok=lambda tk, nw: tk != "tA", now=0) == "tD")
check("all cooled/excluded -> None", pds(fixture, 0.40, exclude={"tA", "tD"}) is None)

print("--- A5. deploy_order preserves ruled placement doctrine")
do = ns["deploy_order"]
rows = [
    {"tail": "BTC-crash", "vel": 9.9, "q": "btc"},     # crypto block LAST despite top velocity
    {"tail": "GPU", "vel": 0.6, "q": "gpu"},           # GPU block FIRST despite low velocity
    {"tail": "RESIDUAL", "vel": 1.0, "q": "r1"},
    {"tail": "ETH-spike", "vel": 8.0, "q": "eth"},
    {"tail": "OTHER", "vel": 2.0, "q": "o1"},          # non-crypto block
]
ordered = [r["tail"] for r in do(rows)]
check("GPU first", ordered[0] == "GPU", ordered)
check("BTC/ETH legs last", set(ordered[-2:]) == {"BTC-crash", "ETH-spike"}, ordered)
nc = [r["vel"] for r in do(rows) if r["tail"] in ("RESIDUAL", "OTHER")]
check("velocity DESC within non-crypto block (CELL_EDGES empty)", nc == sorted(nc, reverse=True), nc)

print("--- B. constant locks (parse BOTH sides of the ruling)")
consts = {}


def _lit(node):
    """literal_eval plus BinOp(*,+,-) over numbers (RESIZE_COOLDOWN_S = 24 * 3600)."""
    try:
        return ast.literal_eval(node)
    except Exception:
        pass
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Mult, ast.Add, ast.Sub)):
        left, right = _lit(node.left), _lit(node.right)
        if isinstance(left, (int, float)) and isinstance(right, (int, float)):
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Add):
                return left + right
            return left - right
    raise ValueError("non-literal")


for node in tree.body:
    if isinstance(node, ast.Assign):
        for t in node.targets:
            if isinstance(t, ast.Name) and t.id in ("PHASE", "BETA_CAP", "HYST", "STEP",
                                                     "RESIZE_COOLDOWN_S", "MAX_RESIZES"):
                try:
                    consts[t.id] = _lit(node.value)
                except Exception:
                    pass
check('PHASE ships as "shadow" (pre-acceleration invariant)', consts.get("PHASE") == "shadow", consts)
check("BETA_CAP == 0.25 (owner 2026-12-28)", consts.get("BETA_CAP") == 0.25)
check("HYST == 1.25", consts.get("HYST") == 1.25)
check("STEP == 0.25", consts.get("STEP") == 0.25)
check("cooldown == 24h", consts.get("RESIZE_COOLDOWN_S") == 86400)
check("MAX_RESIZES == 6", consts.get("MAX_RESIZES") == 6)
sf_line = [l for l in CRON_SRC.splitlines() if l.startswith("SCORES_FILE")][0]
check("SCORES_FILE repo-root-relative (ENTRY_CELLS audit pattern, no '..')",
      'os.path.join(HERE, "out", "order_scores.jsonl")' in sf_line and ".." not in sf_line, sf_line)

print("--- C. wiring anchors in the engine source")
check("wick exemption covers cancel test AND scoring (>=2 sites)", CRON_SRC.count("if tok in WICK_TOKENS") >= 2,
      CRON_SRC.count("if tok in WICK_TOKENS"))
check("deploy() places via the shared deploy_order()", "rows = deploy_order(rows)" in CRON_SRC)
check("both tiers wire score+divest under PHASE gates", CRON_SRC.count('PHASE in ("divest", "full")') == 2
      and 'score_candidates(rows, "normal")' in CRON_SRC and 'score_candidates(rows, "relaxed")' in CRON_SRC)
check("execute_resize declares global beta_total", "global beta_total" in CRON_SRC)
check("scale-up stage gated PHASE==full and not DRY", 'if PHASE == "full" and not DRY:' in CRON_SRC)
check("idle notice suppressed when resizes fired", "resizes_run[0] == 0 and (budget_normal >= MIN_CLIP or budget >= MIN_CLIP)" in CRON_SRC)
check("resizes count as activity for the throttle", 'cancels or n_placed > 0 or resizes_run[0] > 0' in CRON_SRC)
check("journal flush appends to SCORES_FILE", 'open(SCORES_FILE, "a")' in CRON_SRC)
check("dry-run simulation path exists (no venue writes)", '"DRY-RUN-SIMULATED"' in CRON_SRC and "if DRY:" in CRON_SRC)
check("cancel-landed/repost-failed disclosed loudly", "repost FAILED" in CRON_SRC and "GONE-REPOST-FAILED" in CRON_SRC)
check("sub-min target leaves order untouched (fail-safe)", "would breach venue min_order_size" in CRON_SRC)

print("--- D. doctrine <-> code agreement (doc §12)")
tokens = ["## 12. Value-weighted rebalancer", "BETA_CAP = **25% of TV**", "`PHASE`",
          "out/order_scores.jsonl", "tests/test_value_weighted_rebalancer.py",
          "order_hygiene_cron.py.bak-20261228-preValueWeighting", "1.25× relative hysteresis",
          "±25% of remaining size", "MAX_RESIZES=6", "orderMinSize", "24h per-order cooldown",
          "P(fill-before-resolution)", "self-excluded"]
missing = [t for t in tokens if t not in DOCTRINE]
check("all §12 tokens present in doctrine", not missing, missing)
check("doc hyphen-numbers agree with parsed constants",
      "1.25" in DOCTRINE and consts.get("HYST") == 1.25
      and "25% of TV" in DOCTRINE and consts.get("BETA_CAP") == 0.25
      and "MAX_RESIZES=6" in DOCTRINE and consts.get("MAX_RESIZES") == 6)

print()
if FAILS:
    print(f"{len(FAILS)} FAILURE(S): " + "; ".join(FAILS))
    sys.exit(1)
print("ALL VALUE-WEIGHTED REBALANCER TESTS PASSED")
