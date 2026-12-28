#!/usr/bin/env python3
"""grade_hygiene_runs.py — nightly outcome annotator for hygiene_runs.db (owner ruling 2026-12-28
~23:3xZ, "build annotator now too"; doctrine §12 Telemetry & efficiency DB).

Read-only toward the venue; the ONLY thing it writes is annotated_outcomes rows. For every
un-annotated evaluation aged past the settle window (BUY order evals + successful placements) it
asks three questions and records HONEST answers:

  1. market_status — Gamma outcomePrices judged by the skill §5 GOTCHA-7 discipline: RESOLVED only
     on genuine convergence (winning side >= 0.97 AND losing side <= 0.03). Dead-book 0.0/1.0
     final prints must not fake the crossing. A closed market WITHOUT convergence grades
     'unknown' — never guessed. Otherwise 'open'.
  2. our_side + won — token->outcome re-derived from Gamma clobTokenIds; won=1/0 once resolved.
  3. filled_evidence — Data-API visible trade window probed for SELL prints at-or-above our price
     since captured_at. HONEST LIMITATION (v1): the trades endpoint exposes a bounded recent
     window and mixed timestamp formats are NOT lexcompared (skill §5 GOTCHA 8) — epoch-form
     stamps are skipped and disclosed. So the vocabulary is:
       'trade-print-at-or-above'      — direct positive evidence within the visible window
       'no-print-in-visible-window'   — absence OF EVIDENCE, explicitly NOT proof of no-fill
       'indeterminate-v1'             — probe failed / no px on record (placements v1)
     Cross-tick absence inference (order gone next tick with no recorded action) belongs to a
     future analysis join, not to guesses written here.

Rate discipline (skill §7): retries capped at 2 with backoff, sleeps between probes, polite UA.
Telegram: NONE by design (silent maintenance tool — noise ruling). Systemic failure (>25% of the
batch errored) exits non-zero so log watchers see it; coverage gaps stay visible in the DB.

Run: python3 grade_hygiene_runs.py [--limit N] [--db PATH]     (cron: 5 5 * * * daily)
"""
import importlib.util
import json
import os
import sys
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("hdb", os.path.join(HERE, "hygiene_db.py"))
hdb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hdb)

G = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"
DATA = "https://data-api.polymarket.com/v2"
UA = {"User-Agent": "Mozilla/5.0"}


def jget(u, p=None, tries=2):
    """GET with capped retries + backoff (skill §7 discipline). Returns None on exhaustion."""
    url = u + ("?" + urllib.parse.urlencode(p) if p else "")
    for a in range(max(1, tries)):
        try:
            return json.load(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=40))
        except Exception:
            if a < tries - 1:
                time.sleep(0.7 * (a + 1))
    return None


def annotate_item(conn, item, gamma_cache):
    """Build ONE annotated_outcomes record from venue probes. Pure-ish (venue reads only)."""
    rec = {"target_kind": item["kind"], "target_id": item["id"], "run_id": item.get("run_id"),
           "filled_evidence": "indeterminate-v1", "market_status": "unknown",
           "our_side": None, "won": None, "mark_bid": None, "note": ""}
    tok = str(item.get("tok") or "")
    extras = []
    if not tok:
        # No token id -> NO venue probes at all (an empty clob_token_ids filter would silently
        # return an unfiltered market and fabricate a classification). Honest degradation.
        extras.append("no token id on record — venue probes skipped")
        rec["note"] = "; ".join(extras)
        return rec
    # --- 1+2. Gamma market state (cached per token within the batch) ---
    if tok not in gamma_cache:
        g = jget(f"{G}/markets", {"clob_token_ids": tok})
        m = (g[0] if isinstance(g, list) and g else {}) or {}
        try:
            outs = [str(x) for x in json.loads(m.get("outcomes") or "[]")]
            toks = [str(t) for t in json.loads(m.get("clobTokenIds") or "[]")]
            prices = [float(x) for x in json.loads(m.get("outcomePrices") or "[]")]
        except Exception:
            outs, toks, prices = [], [], []
        gamma_cache[tok] = (m, toks, outs, prices)
        time.sleep(0.5)
    m, toks, outs, prices = gamma_cache[tok]
    win_i = hdb.classify_convergence(prices) if prices and len(prices) == len(outs) else None
    if win_i is not None:
        rec["market_status"] = f"resolved_{outs[win_i].lower()}"
        if tok in toks:
            rec["our_side"] = outs[toks.index(tok)]
            rec["won"] = 1 if outs[toks.index(tok)].lower() == outs[win_i].lower() else 0
    elif m.get("closed"):
        rec["market_status"] = "unknown"    # closed WITHOUT genuine convergence -> not graded (GOTCHA 7)
        extras.append("closed-without-convergence: resolution not graded")
    else:
        rec["market_status"] = "open"
    # --- mark price (live best bid, single try — cosmetic field) ---
    b = jget(f"{CLOB}/book", {"token_id": tok}, tries=1) or {}
    bids = [float(x["price"]) for x in b.get("bids", []) or []]
    if bids:
        rec["mark_bid"] = max(bids)
    # --- 3. fill evidence within the VISIBLE trade window ---
    cond = str(item.get("cond") or (m.get("conditionId") if isinstance(m, dict) else "") or "")
    px = item.get("px")
    if cond and px is not None:
        tr = jget(f"{DATA}/trades", {"condition": cond, "limit": 100}, tries=1)
        rows_t = tr.get("data") if isinstance(tr, dict) else tr
        if isinstance(rows_t, list):
            cap_iso = str(item.get("captured_at") or "")
            hits = 0
            skipped_epoch = 0
            for t in rows_t:
                if not isinstance(t, dict):
                    continue
                ts_raw = t.get("timestamp")
                if isinstance(ts_raw, (int, float)):
                    skipped_epoch += 1          # mixed-format defense (skill §5 GOTCHA 8): never lexcompare
                    continue
                ts_s = str(ts_raw or "")
                try:
                    if ts_s >= cap_iso and t.get("side") == "SELL" and float(t.get("price") or 0) >= float(px) - 1e-9:
                        hits += 1
                except Exception:
                    continue
            if hits:
                rec["filled_evidence"] = "trade-print-at-or-above"
                rec["note"] = f"{hits} visible SELL print(s) >= entry px within the bounded window"
            else:
                rec["filled_evidence"] = "no-print-in-visible-window"
                rec["note"] = ("absence of evidence in the visible window, NOT proof of no-fill"
                               + (f"; {skipped_epoch} epoch-form stamp(s) skipped" if skipped_epoch else ""))
        else:
            rec["note"] = "trades probe returned no usable list"
    else:
        extras.append("no condition/px on record (placement v1: px lives in placement_json)")
    if extras:
        rec["note"] = (rec["note"] + "; " if rec["note"] else "") + "; ".join(extras)
    return rec


def main():
    limit = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else 500
    dbp = sys.argv[sys.argv.index("--db") + 1] if "--db" in sys.argv else hdb.DB_DEFAULT
    conn = hdb.connect(dbp)
    if not conn:
        print("[grade] DB connect failed — nothing to do")
        sys.exit(2)
    pending = hdb.outcomes_pending(conn, min_age_hours=2, max_age_days=45, limit=limit)
    print(f"[grade] {len(pending)} pending evaluation(s) (settle>=2h, work window<=45d)")
    ok = err = 0
    gamma_cache = {}
    for item in pending:
        try:
            rec = annotate_item(conn, item, gamma_cache)
            if hdb.write_outcome(conn, rec):
                ok += 1
            else:
                err += 1   # write failure (e.g., UNIQUE race) — disclosed, never silently absorbed
        except Exception as e:
            err += 1
            print(f"[grade] item failed ({item.get('kind')}#{item.get('id')}): {str(e)[:80]}")
        time.sleep(0.5)
    total = ok + err
    print(f"[grade] done: {ok} annotated, {err} errored" + (f" of {total}" if total else ""))
    if total and err / total > 0.25:
        print("[grade] SYSTEMIC FAILURE (>25% errored) — coverage gaps are now suspect; investigate")
        sys.exit(1)
    try:
        conn.close()
    except Exception:
        pass


if __name__ == "__main__":
    main()
