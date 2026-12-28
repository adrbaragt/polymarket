#!/usr/bin/env python3
"""Hermetic tests for LLM spend accounting (owner ruling 2026-12-28 ~22:3xZ: end-of-run messages
carry consumed tokens rounded up to the K + cost in cents, 'est.' labelled).

No network: the accumulator/fold/format functions are exercised on fixture responses. Both
implementation copies (carry_advisor.py and pmovement/pmv_lib.py) must round and disclose
IDENTICALLY — parity is a first-class check. Run: python3 tests/test_llm_usage_reporting.py
"""
import importlib.util
import os
import py_compile
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, "/home/hermes/.local/lib/python3.12/site-packages")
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


print("--- compile gate")
for f in ("carry_advisor.py", "pmovement/pmv_lib.py", "pmovement/report.py"):
    try:
        py_compile.compile(os.path.join(ROOT, f), doraise=True)
        check(f"compiles: {f}", True)
    except Exception as e:
        check(f"compiles: {f}", False, str(e)[:120])

spec = importlib.util.spec_from_file_location("ca_t", os.path.join(ROOT, "carry_advisor.py"))
ca = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ca)
sys.path.insert(0, os.path.join(ROOT, "pmovement"))
import pmv_lib as pv  # noqa: E402

CA_MODEL_ORIG = ca.MODEL
pv_cfg_orig = pv.cfg


def reset(mod):
    mod.LLM_USAGE.update({"calls": 0, "prompt_tokens": 0, "completion_tokens": 0,
                          "explicit_cost_usd": 0.0, "unmeasured": 0})


def acc(mod, j):
    mod._acc_llm_usage(j)


print("--- A1. zero-spend runs emit nothing (no noise)")
reset(ca); reset(pv)
check("advisor empty -> ''", ca.fmt_llm_spend() == "", ca.fmt_llm_spend())
check("pmv_lib empty -> ''", pv.fmt_llm_spend() == "", pv.fmt_llm_spend())

print("--- A2. standard measured call: tokens ceil to K, cents ceil, 'est.' labelled")
fixture = {"usage": {"prompt_tokens": 12345, "completion_tokens": 678}}
reset(ca); reset(pv)
acc(ca, fixture); acc(pv, fixture)
sa, sp = ca.fmt_llm_spend(), pv.fmt_llm_spend()
# 13023 tokens -> ceil 14K; est $ = 12345*2e-8 + 678*1.5e-7 = $0.0003486 -> ceil 1 cent
check("segment text (both impls)", sa == "≈14K tok · ≈1¢ est.", sa)
check("PARITY advisor == pmv_lib", sa == sp, (sa, sp))

print("--- A3. K-rounding boundaries")
reset(ca)
ca.LLM_USAGE.update({"calls": 1, "prompt_tokens": 1000})
check("exactly 1000 -> 1K", "≈1K tok" in ca.fmt_llm_spend(), ca.fmt_llm_spend())
reset(ca)
ca.LLM_USAGE.update({"calls": 1, "prompt_tokens": 1001})
check("1001 -> 2K (rounded UP per owner)", "≈2K tok" in ca.fmt_llm_spend(), ca.fmt_llm_spend())

print("--- A4. explicit response cost wins over pricing fallback")
reset(ca); reset(pv)
acc(ca, {"usage": {"prompt_tokens": 10, "completion_tokens": 5, "cost": 0.0123}})
acc(pv, {"usage": {"prompt_tokens": 10, "completion_tokens": 5, "cost": 0.0123}})
check("explicit 1.23c -> 2c", "≈2¢ est." in ca.fmt_llm_spend(), ca.fmt_llm_spend())
check("parity on explicit cost", ca.fmt_llm_spend() == pv.fmt_llm_spend())
reset(ca)
acc(ca, {"usage": {"prompt_tokens": 10, "completion_tokens": 5}, "cost": 0.0042})
check("top-level cost field honored", "≈1¢ est." in ca.fmt_llm_spend(), ca.fmt_llm_spend())

print("--- A5. float-noise guard on whole-cent ceiling")
reset(ca)
acc(ca, {"usage": {"prompt_tokens": 1, "completion_tokens": 1, "cost": 0.03}})
check("$0.03 prints 3c (no 4c float overshoot)", "≈3¢ est." in ca.fmt_llm_spend(), ca.fmt_llm_spend())

print("--- A6. unmeasured responses counted, never silently dropped")
reset(ca); reset(pv)
acc(ca, {}); acc(pv, {})                       # no usage block at all
check("all-unmeasured honest line", ca.fmt_llm_spend() == "1 call(s), usage unreported", ca.fmt_llm_spend())
reset(ca)
acc(ca, fixture); acc(ca, {})                  # one measured + one unmeasured
seg = ca.fmt_llm_spend()
check("mixed run discloses the gap", "+1 unmeasured call(s)" in seg and "≈14K tok" in seg, seg)

print("--- A7. unknown model pricing degrades to tokens-only disclosure")
reset(ca)
ca.MODEL = "mystery/model-x"
acc(ca, fixture)
seg = ca.fmt_llm_spend()
check("tokens still reported, cents marked n/a", "≈14K tok" in seg and "cents n/a" in seg, seg)
ca.MODEL = CA_MODEL_ORIG
reset(pv)
pv.cfg = lambda: {"llm": {"model": "mystery/model-x"}}
acc(pv, fixture)
check("pmv_lib same degradation", "≈14K tok" in pv.fmt_llm_spend() and "cents n/a" in pv.fmt_llm_spend(),
      pv.fmt_llm_spend())
pv.cfg = pv_cfg_orig

print("--- A8. accumulator spans multiple attempts (retries bill too)")
reset(ca)
acc(ca, fixture); acc(ca, fixture)             # advisor's two attempts
check("two calls accumulate", ca.LLM_USAGE["calls"] == 2 and ca.LLM_USAGE["prompt_tokens"] == 24690)
check("two-call segment ~27K tok", "≈27K tok" in ca.fmt_llm_spend(), ca.fmt_llm_spend())

print("--- B. wiring/source anchors")
ca_src, pv_src, rp_src = read("carry_advisor.py"), read("pmovement/pmv_lib.py"), read("pmovement/report.py")
DOCTRINE = read("pmkt_high_vel_high_conf_advisor.md")
check("doctrine §7 records the spend-reporting ruling", "LLM spend" in DOCTRINE and "probed 2026-12-28" in DOCTRINE)
check("pricing probe dated in BOTH impls", ca_src.count("probed 2026-12-28") >= 1 and pv_src.count("probed 2026-12-28") >= 1)
check("price literals match the 2026-12-28 probe", "(0.00000002, 0.00000015)" in ca_src and "(0.00000002, 0.00000015)" in pv_src)
check("advisor folds usage on EVERY attempt", "_acc_llm_usage(j)" in ca_src)
check("pmv_lib folds usage on every call", "_acc_llm_usage(j)" in pv_src)
check("verdict head carries the spend line", 'f"LLM spend: {_spend_seg}\\n"' in ca_src)
check("movement digest carries the spend line", "LLM SPEND (this run)" in rp_src and "L.fmt_llm_spend()" in rp_src)
check("digest omits line when nothing was spent", 'if _sp:' in rp_src)

print()
if FAILS:
    print(f"{len(FAILS)} FAILURE(S): " + "; ".join(FAILS))
    sys.exit(1)
print("ALL LLM-SPEND REPORTING TESTS PASSED")
