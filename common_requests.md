# Common requests — reusable instructions

Registry of recurring requests so they can be re-run verbatim on demand.
Each entry: what to ask → exact how-to. Keep entries terse and operational.

---

## R1 — Portfolio 3-panel chart (total / high-prob-at-$1 / cash+pinned)

**Ask:** "Make me the portfolio graph" / "the 3-panel chart" / "refresh the portfolio PNG".

**What it produces:** `polymarket/out/portfolio_3panel.png`, three stacked panels from
`polymarket/portfolio_hourly.csv` (hourly logger, cron):
1. **Portfolio total** — cash + positions at mark (`total_current_usdc`), dark line + indigo fill.
2. **High-prob positions counted at $1/sh** — book valued at redemption for every near-certain
   leg (>0.97; `total_adjusted_usdc`). Pure face value of those legs = `near_face_usdc` column.
3. **Cash view** — green free/spendable cash (`cash_usdc`) stacked under orange pinned-in-resting-
   orders (`pinned_usdc`; only logged since 2026-12-13 17:09 UTC, older rows blank).

**How to run (one command):**
```bash
cd /home/hermes/polymarket && python3 gen_portfolio_chart.py
```

**Publish (optional, when asked for a link):**
```bash
cd /home/hermes/polymarket && git add out/portfolio_3panel.png && \
  git commit -q -m "portfolio charts: refresh" && git push -q origin main
# raw link (always latest): https://raw.githubusercontent.com/adrbaragt/polymarket/main/out/portfolio_3panel.png
```

**Data notes / gotchas:**
- Source CSV grows hourly via `portfolio_hourly.py` cron (:05); columns added later are padded
  blank for older rows — plot code must tolerate empty strings (see `gen_portfolio_chart.py`).
- Cash figure is CLOB collateral balance; it EXCLUDES funds locked in unfilled resting orders
  (that's the `pinned_usdc` band). Free + pinned ≈ gross spendable.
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

## Conventions applying to all entries
- Never echo secrets (POLY_PK etc.); state files with keys are gitignored.
- Chart/push commits go to github.com/adrbaragt/polymarket, main branch.
- Paper side stays paper-only; real-money actions need explicit owner approval.
