# Common requests — reusable instructions

Registry of recurring requests so they can be re-run verbatim on demand.
Each entry: what to ask → exact how-to. Keep entries terse and operational.

---

## R1 — Portfolio 4-panel chart (total / high-prob-at-$1 / cash-out / cash+pinned)

**Ask:** "Make me the portfolio graph" / "the 4-panel chart" / "refresh the portfolio PNG".

**What it produces:** `polymarket/out/portfolio_4panel.png`, four stacked panels from
`polymarket/portfolio_hourly.csv` (15-min logger, cron 5-59/15):
1. **Portfolio total** — cash + positions at mark (`total_current_usdc`), dark line + indigo fill.
2. **High-prob positions counted at $1/sh** — book valued at redemption for every near-certain
   leg (>0.97; `total_adjusted_usdc`). Pure face value of those legs = `near_face_usdc` column.
3. **Cash-out value** — `total_current_usdc` minus `mark_air_usdc`: what you would REALISE selling
   everything at the best bid right now. The shaded gap to panel 1 is the **air** (liquidity
   discount), largest on the wrong side of a wide/gapped book. air is logged only since
   2026-12-14 06:10 UTC, so this panel is blank before that (no fabricated history).
4. **Cash view** — green free/spendable cash (`cash_usdc`) stacked under orange pinned-in-resting-
   orders (`pinned_usdc`; only logged since 2026-12-13 17:09 UTC, older rows blank).
   **Since owner request 2026-12-27: panels 1–2 carry a FIXED y-floor of 5400** (rev 2, same
   day — originally specified 5200; early low-era history clips below by design; the value
   lives in `gen_portfolio_chart.py` per the style-lives-in-script convention so reruns stay
   identical).

**How to run (one command):**
```bash
cd /home/hermes/polymarket && python3 gen_portfolio_chart.py
```

**Publish (optional, when asked for a link):**
```bash
cd /home/hermes/polymarket && git add out/portfolio_4panel.png && \
  git commit -q -m "portfolio charts: refresh" && git push -q origin main
# raw link (always latest): https://raw.githubusercontent.com/adrbaragt/polymarket/main/out/portfolio_4panel.png
```

**Data notes / gotchas:**
- Source CSV grows 4x/hour via `portfolio_hourly.py` cron (5-59/15; was :05 hourly until 2026-12-15);
  columns added later are padded
  blank for older rows — plot code must tolerate empty strings (see `gen_portfolio_chart.py`).
- Cash figure is CLOB collateral balance; it EXCLUDES funds locked in unfilled resting orders
  (that's the `pinned_usdc` band). Free + pinned ≈ gross spendable.
- `mark_air_usdc` = Σ(mark − size×best_bid) over legs whose book read succeeded; a FLOOR estimate
  (failed reads skipped, never inflated). Cash-out (panel 3) = total − air. Logged since 2026-12-14.
- Colors/style live in the script; change there, not ad-hoc, so reruns stay identical.

---

## R2 — One-page PDF digest (paper movement system + real-money book)

**Ask:** "assemble the one page pdf digest".

**Generator:** `/tmp/opencode/make_digest_pdf.py` (reportlab, A4, verified 1 page) →
`pmovement/out/digest_YYYY-MM-DD.pdf`. Rebuild data section from live sources first:
`pmovement/brackets.jsonl` (dedupe by id; forward source = evidence, retro = prior only),
CLOB/data-api reads for the real-money buckets, crontab/git-log for ops lines. Verify page count
with `pdfinfo`/pypdf before showing.

---

## R3 — Attribute a portfolio move to specific legs (mark vs cashable)

**Ask:** "the portfolio moved $X, which legs did it?" / "is the drop due to <market>?"

**Data:** `portfolio_positions.csv` — one row per position per capture, appended by
`portfolio_hourly.py` (cron 5-59/15, 4x/hour since 2026-12-15). Columns: `ts_utc, title, outcome, condition_id, token_id,
size, mark_px, mark_val, best_bid, best_ask, cashable_val, air_usdc` (`air_usdc` =
mark_val − cashable_val, logged per leg and as `mark_air_usdc` on the headline CSV since
06:10 UTC 2026-12-14; older rows blank — pad-tolerant). Air = dollars of mark that would
evaporate selling every leg at today's best bid: latent fragility / wealth recoverable only
by holding to resolution. Failed book reads skip the leg from air sums (air is a floor,
never inflated). Public endpoints only, so no api-key derives. Starts 2026-12-14T06:05Z.
Air trend is an early warning: air widening on a leg while its mark is flat = book
gapping before the mark catches up (Suez pattern).

**How to run (diff two captures):**
```bash
cd /home/hermes/polymarket && python3 - <<'EOF'
import csv, collections
rows = list(csv.DictReader(open("portfolio_positions.csv")))
ts = sorted({r["ts_utc"] for r in rows})
if len(ts) < 2:
    raise SystemExit(f"only {len(ts)} capture(s) so far — wait for the next :05 cron")
a, b = ts[-2], ts[-1]                       # or pick explicit timestamps
def snap(t):
    d = {}
    for r in rows:
        if r["ts_utc"] == t:
            d[(r["title"], r["outcome"])] = (float(r["size"]), float(r["mark_val"]))
    return d
A, B = snap(a), snap(b)
print(f"{a} -> {b}")
for k in sorted(set(A) | set(B), key=lambda k: (B.get(k, (0, 0))[1] - A.get(k, (0, 0))[1])):
    sa, va = A.get(k, (0.0, 0.0)); sb, vb = B.get(k, (0.0, 0.0))
    if abs(vb - va) > 0.5 or sa != sb:
        why = "EXIT" if k not in B else ("NEW" if k not in A else "mark" if abs(sa-sb) < .01 else "size")
        print(f"  {k[0][:44]:46} {k[1]:4} {va:8.2f} -> {vb:8.2f}  ({vb-va:+7.2f}) {why}")
print(f"positions mark: {sum(v[1] for v in A.values()):,.2f} -> {sum(v[1] for v in B.values()):,.2f}")
EOF
```

**Reading it:** compare the per-leg mark delta against the headline `total_current_usdc` delta
in `portfolio_hourly.csv`. Cash-side events (fills, redemptions, liquidations) show as `size`/
`EXIT`/`NEW` rows plus a `cash_usdc` change; everything else is mark drift. `cashable_val`
(size x best bid) is the honest floor — a leg whose `mark_val` sits far above it is a
gap/one-sided-book artifact (Suez carried $16.30 marked vs $2.93 cashable; the `POS-CAP ...
mark-air $` log line tracks the total).

**Gotchas:** manual reruns inside the same second as the cron merge into one `ts_utc` group
(duplicate rows, no corruption). Titles are quoted by the csv module — always read with
`csv.DictReader`, never split on commas. Book-read failures blank `best_bid/cashable_val`
(counted in the `POS-CAP ... book-read failed` count) — treat blank cashable as unknown, not zero.

---

## R4 — Weekly compounding audit (owner green-light 2026-12-27 "Ok do it")

**Ask:** *"run the compounding audit"* · automatic cron `33 9 * * 1` (Monday 09:33 UTC — after weekend settlement waves process).

**What it produces:** `out/compounding_audit.csv` (one row per audit, append-keyed) + `out/compounding_audit.md` (latest snapshot + methodology + decision rules; refreshed idempotently) + a compact TG digest (`--no-tg` suppresses). Measures flow-subtracted paces (panel-3 basis: Equity − seed − net external flows) over 7-day/14-day windows plus the post-largest-deposit era rate (PROVISIONAL until ≥3-day sample); CENTRAL projection rate is SELF-CALIBRATING each week (= trailing 7-day $/day ÷ current equity), anchored against LULL 0.25 %/d (supply-bound floor) and HOT-era rows; forward projections 30/91/182/365 d; **§9 regime test** off `out/realized_tracker.csv` (banked share of banked+unrealized growth: ≥60 % edge-leaning confirmed · 30–60 % mixed · <30 % REGIME WARNING); **falsification signal** = equity vs the PREVIOUS audit's central trajectory (under −10 % two weeks running ⇒ central row declared dead; single-week drawdown > $500 halts extrapolation claims until two clean weeks).

**How to run:** `/usr/bin/python3 /home/hermes/polymarket/compounding_audit.py [--no-tg]`. Stdlib-only, read-only on the book. Installed 2026-12-27 with R10 crontab backup + collision scan (minute :33 was free; effective lines 46→47 verified).

---

## Conventions applying to all entries
- Never echo secrets (POLY_PK etc.); state files with keys are gitignored.
- Chart/push commits go to github.com/adrbaragt/polymarket, main branch.
- Paper side stays paper-only; real-money actions need explicit owner approval.
