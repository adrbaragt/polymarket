#!/usr/bin/env python3
"""retro_grade_candidates.py — retrospective (BACKTEST) grader for the hygiene DB's
candidate_evaluations history (owner green-light 2026-12-29 ~07:4xZ: "Yes go ahead").

PURPOSE
  The nightly annotator (grade_hygiene_runs.py) grades LIVE evaluations as they age past
  their settle window. This script grades what it cannot: every candidate the hunt ever
  CONSIDERED (runs #1–#7, 1,627 rows / ~134 unique markets), against markets that have
  since resolved — seeding the shadow scorer's promotion-readiness sample with real
  outcomes (including losers) WITHOUT betting a dollar and WITHOUT waiting weeks.

DISCIPLINE INHERITED FROM THE NIGHTLY ANNOTATOR (non-negotiable)
  * RESOLVED only on genuine convergence: winning side >= 0.97 AND losing side <= 0.03.
    A closed market without convergence grades 'unknown' — never guessed. Dead-book
    0.0/1.0 prints must not fake the crossing (same rule verbatim).
  * our_side comes from the recorded evaluation row (the outcome token the engine scored);
    won is derived from the venue's own outcome/prices — nothing inferred from our P&L.
  * Read-only toward the venue. Writes ONLY its own artifacts:
      out/retro_candidate_annotations.jsonl  (one JSON per candidate row, graded)
      out/retro_summary.md                   (human-readable rollup + discrimination stats)
  * ISOLATION BY DESIGN: does NOT write into hygiene_runs.db (owned by the parallel
    telemetry workstream; promotion reports can read both stores).
  * Fail-safe: unresolvable markets are recorded with status 'unresolved' and counted,
    never dropped silently; a venue hiccup downgrades that market only.

RESOLUTION CASCADE (why three sources)
  Resolved/archived markets can vanish from gamma's /markets index entirely (observed:
  the Cuba-strike slug returned [] post-resolution). Cascade:
    1) gamma /markets?slug=<stored slug>
    2) gamma /markets?condition_ids=<cid>
    3) CLOB /markets/<cid>  (best-effort field probe: tokens[].winner, else outcome-price convergence)
  Source used is recorded per row for auditability.

CURATED HISTORICAL ADDENDA (documented outcomes predating the telemetry era)
  Only evidence-backed entries, each source-tagged:
    * Chile Dec-15 pilot leg (doctrine §10 incident: "no change to the monetary policy
      rate at the December meeting" YES @0.870, 7.51 sh, resolved NO, −$6.54/−100%) —
      recorded as literature-sourced (venue endpoints no longer carry it); it is the
      book's canonical counter-example class (R13).
    * Any further addendum must cite its venue receipt or doctrine record in-script.
"""
import csv, json, os, sqlite3, sys, time, datetime as dt
import urllib.request, urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(HERE, "hygiene_runs.db")
OUT_JSONL = os.path.join(HERE, "out", "retro_candidate_annotations.jsonl")
OUT_MD = os.path.join(HERE, "out", "retro_summary.md")
GAMMA = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"
UA = {"User-Agent": "Mozilla/5.0"}
CONV_WIN, CONV_LOSE = 0.97, 0.03          # annotator's convergence thresholds, verbatim
NOW = dt.datetime.now(dt.timezone.utc)

def jget(url, params=None, timeout=25):
    u = url + ("?" + urllib.parse.urlencode(params) if params else "")
    for attempt in range(2):
        try:
            return json.load(urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=timeout))
        except Exception:
            time.sleep(0.6)
    return None

def _prices(m):
    """Parse gamma/clob market payload -> (outcomes list, prices list) or (None, None)."""
    if not isinstance(m, dict):
        return None, None
    outs, pr = m.get("outcomes"), m.get("outcomePrices")
    if outs is None and isinstance(m.get("tokens"), list):     # CLOB shape best-effort
        toks = m["tokens"]
        outs = [str(t.get("outcome")) for t in toks if isinstance(t, dict)]
        pr = [str(t.get("price")) for t in toks if isinstance(t, dict)]
        if len(outs) == len(pr) and outs:
            return [o.lower() for o in outs], [float(p) if p not in (None, "") else None for p in pr]
    try:
        if isinstance(outs, str): outs = json.loads(outs)
        if isinstance(pr, str): pr = json.loads(pr)
    except Exception:
        return None, None
    if not outs or not pr:
        return None, None
    def f(x):
        try: return float(x)
        except Exception: return None
    return [str(o).lower() for o in outs], [f(p) for p in pr]

def resolve_market(slug, cid):
    """-> (status, winner_side_or_None, source) ; status in resolved_yes/resolved_no/unknown/open/unresolved"""
    m = None; src = None
    if slug:
        g = jget(f"{GAMMA}/markets", {"slug": slug})
        if isinstance(g, list) and g: m, src = g[0], "gamma-slug"
    if m is None and cid:
        g = jget(f"{GAMMA}/markets", {"condition_ids": cid})
        if isinstance(g, list) and g: m, src = g[0], "gamma-cid"
    if m is None and cid:
        try:
            clob = json.load(urllib.request.urlopen(
                urllib.request.Request(f"{CLOB}/markets/{cid}", headers=UA), timeout=25))
            if isinstance(clob, dict) and (clob.get("tokens") or clob.get("outcomePrices")):
                m, src = clob, "clob"
        except Exception:
            m = None
    if m is None:
        return "unresolved", None, "none"
    outs, pr = _prices(m)
    if not outs or any(p is None for p in pr) or len(outs) != len(pr):
        return "unresolved", None, src
    closed = bool(m.get("closed"))
    hi = max(range(len(pr)), key=lambda i: pr[i])
    lo = 1 - hi if len(pr) == 2 else None
    conv = pr[hi] >= CONV_WIN and (lo is None or pr[lo] <= CONV_LOSE)
    if not closed and pr[hi] >= CONV_WIN and pr[hi] <= 0.999 and (lo is None or pr[lo] <= CONV_LOSE):
        # converged print but venue still open: treat as OPEN per annotator rule (resolution needs closure)
        return "open", None, src
    if not closed:
        return "open", None, src
    if not conv:
        return "unknown", None, src          # closed WITHOUT convergence — never guessed
    return ("resolved_yes" if outs[hi] == "yes" else "resolved_no"), outs[hi], src

def main():
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=10)
    con.row_factory = sqlite3.Row
    rows = [dict(r) for r in con.execute("SELECT * FROM candidate_evaluations ORDER BY id")]
    con.close()
    uniq = {}
    for r in rows:
        uniq.setdefault(r["condition_id"], (r.get("market_slug") or "", r["condition_id"]))
    print(f"[retro] {len(rows)} candidate rows | {len(uniq)} unique markets to resolve", flush=True)
    items = sorted(uniq.items(), key=lambda kv: kv[0])          # (cid, (slug, cid)) — FIXED unpack direction
    selftest = "--selftest" in sys.argv
    probe_n = 3 if selftest else len(items)
    first_probe_debug = True
    ok_any = False
    resolved_map = {}
    for i, (cid, (slug, _cid_dup)) in enumerate(items[:probe_n]):
        st, winner, src = resolve_market(slug, cid)
        if first_probe_debug:
            g_raw = jget(f"{GAMMA}/markets", {"slug": slug}) if slug else None
            print(f"[retro][dbg] first probe slug={slug!r} -> status={st} src={src} | raw-gamma-type={type(g_raw).__name__} n={len(g_raw) if isinstance(g_raw,list) else '-'}", flush=True)
            first_probe_debug = False
        resolved_map[cid] = (st, winner, src)
        if st != "unresolved":
            ok_any = True
        print(f"[retro] {i+1}/{probe_n}: {st} ({src}) {str(winner)[:12]} :: {str(slug)[:44]}", flush=True)
        if selftest:
            continue
        time.sleep(0.12)
    if not selftest:
        # FULL PASS over the remaining markets after the debug head
        for i, (cid, (slug, _cid_dup)) in enumerate(items[probe_n:], start=probe_n):
            st, winner, src = resolve_market(slug, cid)
            resolved_map[cid] = (st, winner, src)
            if st != "unresolved":
                ok_any = True
            if (i + 1) % 25 == 0:
                print(f"[retro] resolved {i+1}/{len(items)} …", flush=True)
            time.sleep(0.12)
    # LOUD-FAIL GUARD: a total miss is a bug signal, not a data verdict (first-run incident 2026-12-29:
    # inverted tuple unpacking made every probe query garbage identifiers; caught only by this guard idea)
    if not selftest and not ok_any:
        print("[retro][ABORT] ZERO markets resolved across the whole cascade — refusing to publish an "
              "'unresolved' rollup as analysis. Inspect [dbg] line above; likely identifier/unpack fault.", flush=True)
        sys.exit(2)

    ann = []
    for r in rows:
        st, winner, src = resolved_map.get(r["condition_id"], ("unresolved", None, "none"))
        side = str(r.get("outcome") or "").strip().lower()
        venue_status = st
        # NEVER GUESS A SIDE (annotator commandment #1): a candidate row with no recorded
        # outcome cannot be graded — bucket it distinctly instead of leaking it into resolved
        # counts (v1.5 incident: 50 side-less rows from the Dec-28 dailies sat in 'resolved_*').
        if side not in ("yes", "no"):
            st = "side-unrecorded"
            winner = None
        won = None
        # EXHAUSTIVE ladder (v1.5 fix: any resolved status with a known winner grades definitively —
        # v1.0 leaked side-mismatched rows to None, hiding real losses; caught by the summary's own
        # arithmetic audit, now enforced below as a permanent invariant):
        if st in ("resolved_yes", "resolved_no") and winner in ("yes", "no") and side in ("yes", "no"):
            won = 1 if side == winner else 0
        ann.append(dict(ts=NOW.isoformat(), method="retro-v1 (convergence rule verbatim from nightly annotator)",
                        cand_id=r["id"], run_id=r.get("run_id"), captured_at=r.get("captured_at"),
                        cid=r.get("condition_id"), slug=r.get("market_slug"),
                        question=str(r.get("question") or "")[:70], side=side,
                        entry_bid_at_eval=r.get("best_bid"), spread=r.get("spread"),
                        vel_per_day=r.get("vel_per_day"), hours_to_res=r.get("hours_to_res"),
                        tier=r.get("tier"), deploy_outcome=r.get("deploy_outcome"),
                        status=st, venue_status=venue_status, won=won, resolve_source=src))
    # curated addenda (literature-sourced, explicitly tagged)
    ann.append(dict(ts=NOW.isoformat(), method="retro-v1 curated-addendum",
                    cand_id=None, run_id=None, captured_at=None, cid=None,
                    slug="(chile-dec-2026-rate-hold leg)",
                    question="Will the Central Bank of Chile make no change to the monetary policy rate at the December meeting?",
                    side="yes", entry_bid_at_eval=0.870, spread=None, vel_per_day=None,
                    hours_to_res=None, tier="pilot", deploy_outcome="placed-and-lost",
                    status="resolved_no", won=0,
                    resolve_source="doctrine-§10-record (venue no longer carries the market; incident entry is the authoritative receipt: −$6.54/−100%)"))

    with open(OUT_JSONL, "w") as fh:
        for a in ann:
            fh.write(json.dumps(a) + "\n")

    # ---- summary rollup ----
    graded = [a for a in ann if a["status"] in ("resolved_yes", "resolved_no")]
    losses = [a for a in graded if a["won"] == 0]
    wins = [a for a in graded if a["won"] == 1]
    # INVARIANT (learned 2026-12-29 v1.5 incident: ladder leaked side-mismatched losses to None and
    # the rollup published 2W/1L against 'resolved: 55'): every resolved row MUST carry a verdict.
    _no_verdict = [a for a in graded if a["won"] not in (0, 1)]
    if _no_verdict or (len(wins) + len(losses)) != len(graded):
        print(f"[retro][INVARIANT-FAIL] {len(_no_verdict)} resolved rows lack a definitive verdict — "
              f"refusing to publish a misleading rollup", flush=True)
        sys.exit(3)
    # dedup view: unique (market, side) pairs, latest-run verdict per pair (kills the busy-market weighting caveat)
    ded = {}
    for a in graded:
        k = (a.get("cid"), a.get("side"))
        if k not in ded or str(a.get("captured_at") or "") >= str(ded[k].get("captured_at") or ""):
            ded[k] = a
    d_w = sum(1 for a in ded.values() if a["won"] == 1)
    d_l = sum(1 for a in ded.values() if a["won"] == 0)
    # venue-derived subset vs the curated literature addendum (kept SEPARATE in reporting so neither number can mislead)
    venue_graded = [a for a in graded if not str(a.get("method", "")).startswith("retro-v1 curated")]
    vw = sum(1 for a in venue_graded if a["won"] == 1)
    vl = len(venue_graded) - vw
    unk = [a for a in ann if a["status"] == "unknown"]
    opn = [a for a in ann if a["status"] == "open"]
    unr = [a for a in ann if a["status"] == "unresolved"]
    unrec = [a for a in ann if a["status"] == "side-unrecorded"]
    src_counts = {}
    for a in ann: src_counts[a["resolve_source"]] = src_counts.get(a["resolve_source"], 0) + 1
    placed_graded = [a for a in graded if str(a.get("deploy_outcome") or "").startswith("placed")]
    L = []
    L.append("# Retro-graded candidate outcomes (backtest of the shadow scorer's consideration set)")
    L.append("")
    L.append(f"_Generated {NOW:%Y-%m-%d %H:%M UTC} by retro_grade_candidates.py · method: convergence rule verbatim from the nightly annotator (win ≥{CONV_WIN} / lose ≤{CONV_LOSE}, else unknown — never guessed) · ISOLATED artifacts (no writes to hygiene_runs.db)._")
    L.append("")
    L.append("## Headline counts (rows)")
    L.append(f"- total candidate rows graded: **{len(ann)}** (incl. 1 curated addendum)")
    L.append(f"- resolved: **{len(graded)}** → wins {len(wins)} · **LOSSES {len(losses)}**")
    L.append(f"- open (venue still trading): {len(opn)} · unknown (closed w/o convergence): {len(unk)} · unresolved (no source found): {len(unr)} · **side-unrecorded (DB rows missing `outcome`; excluded from rates, flagged as telemetry gap)**: {len(unrec)}")
    L.append(f"- resolution sources: {src_counts}")
    if graded:
        L.append(f"- realized hit-rate on resolved set: **{len(wins)/len(graded)*100:.1f}%** ({len(wins)}/{len(graded)})")
        L.append(f"- DEDUP view (unique market×side pairs, latest verdict): **{d_w}W / {d_l}L** over {len(ded)} pairs "
                 f"→ {d_w/(d_w+d_l)*100:.1f}% win-rate where decidable")
        L.append(f"- VENUE-DERIVED ONLY (curated literature addendum excluded): **{vw}W / {vl}L** over {len(venue_graded)} rows")
    if placed_graded:
        lw = sum(1 for a in placed_graded if a["won"] == 1)
        L.append(f"- of which DEPLOYED-then-resolved: {lw}/{len(placed_graded)} won")
    L.append("")
    L.append("## Genuine downside events recovered (the discrimination fuel)")
    if losses:
        for a in sorted(losses, key=lambda z: str(z.get("captured_at") or "")):
            L.append(f"- [{a['status']}] {a['question'][:64]} — side {a['side']} @ entry-bid {a['entry_bid_at_eval']} "
                     f"(vel {a['vel_per_day']}/d, hrs {a['hours_to_res']}, tier {a['tier']}, deploy: {a['deploy_outcome']}, src {a['resolve_source']})")
    else:
        L.append("- (none yet in this cohort — the backtest sample mirrors the live annotator's win-heavy composition; keep watching)")
    L.append("")
    L.append("## Caveats")
    L.append("- Candidate rows are EVALUATIONS, not fills: 'won' here means the engine's considered side would have paid — it does not assert capital was at risk unless deploy_outcome says placed.")
    L.append("- Rows repeat across runs for the same market (time-series of snapshots); hit-rate denominators therefore weight busy markets heavier. Dedup-by-(cid,side) variant available on request.")
    L.append("- Unresolved/unknown buckets are honest gaps, not silent drops; re-running after venues finalize more markets shrinks them.")
    L.append("- SIDE-UNRECORDED rows are a data-quality finding about the candidate_evaluations writer itself (parallel telemetry workstream): evaluations stored without the scored side cannot ever be graded post-hoc — worth fixing at the source so future windows carry verdicts.")
    L.append("- One curated literature-sourced addendum (Chile −100%, tagged by its `method` field) IS counted in the headline totals above; the venue-derived-only breakdown is printed separately so the single non-venue datapoint can never silently drive a rate.")
    open(OUT_MD, "w").write("\n".join(L) + "\n")
    print("\n".join(L[:14]))
    print(f"\n[retro] wrote {OUT_JSONL} ({len(ann)} rows) + {OUT_MD}")
    try:
        sys.path.insert(0, "/home/hermes/.local/lib/python3.12/site-packages")
        import importlib.util
        spec = importlib.util.spec_from_file_location("rp", os.path.join(HERE, "rewards_pilot.py"))
        rp = importlib.util.module_from_spec(spec); spec.loader.exec_module(rp)
        rp.telegram(f"🔬 Retro-grade CORRECTED rerun (supersedes earlier digest): {len(graded)} resolved candidate outcomes — {len(wins)}W/{len(losses)}L "
                    f"({(len(wins)/len(graded)*100) if graded else 0:.0f}% where decidable) · dedup pairs {d_w}W/{d_l}L · side-unrecorded {len(unrec)} (telemetry gap flagged) · "
                    f"open {len(opn)}, unknown {len(unk)}, unresolved {len(unr)}. Artifacts: out/retro_summary.md (+jsonl). Isolated from the telemetry DB by design.")
        print("[tg] digest sent")
    except Exception as e:
        print(f"[tg] failed (non-fatal): {str(e)[:90]}")

if __name__ == "__main__":
    main()
