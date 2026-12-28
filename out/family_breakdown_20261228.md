# OTHER-bucket subdivision — family migration map (probed pre-patch, 2026-12-28 ~08:0x Z)

Owner directive: *"Breakdown in your suggested families and remove the overall OTHER cap."*
Basis: engine's own `tail_of()` extracted verbatim; members = wallet-wide positions (entry-cost basis)
+ resting BUY orders (remaining-size cost) whose base tail was exactly `OTHER`. Named-driver buckets
(BTC*/ETH*/GEO/EQUITY/BO/GPU) were NOT rerouted by construction.

## Reconciliation
35 members · **$2,276.69** total cost == the former single OTHER bucket to the penny.
TV basis $5,458–5,463 (raw $2,294.58 + marks) → uniform family cap 20 % ≈ $1,092.

## Family summary (post-subdivision board, measured live after patch)
| Family | Members | Cost | % TV | Room @20 % | Largest members |
|---|---|---|---|---|---|
| MATHAI | 8 | $699.92 | 12.8 % | +$392 | Hadamard (owner override) $100 · twin-prime $100 · odd-perfect $100 · P-vs-NP $100 · Ramsey $100 · Yang-Mills $100 · Hodge pos+bid $100 |
| RESIDUAL | 8 | $330.29 | 6.1 % | +$761 | Alphabet-largest-cap $50 · Amodei TIME-CEO $50 · OpenAI IPO ×2 wicks $100 · Dune-Critics-Cchoice wick $50 · Jensen-Huang TIME $26 · UBS-move-out $4 |
| CONFLICT | 2 | $226.75 | 4.2 % | +$865 | US-strike-on-Cuba $132 · NATO×Russia-clash $94 |
| POLPER | 4 | $216.17 | 4.0 % | +$875 | Hamas-disarm $100 · Díaz-Canel-out (waiver-B′ leg) $65 · Maduro-leader wick $50 · Zelenskyy-Putin-meet dust $1 |
| AIRACE | 3 | $208.03 | 3.8 % | +$884 | Xiaomi-best-Chinese-AI $108 · Anthropic-best $50 · Chatbot-Arena-1550 $50 |
| HEALTHST | 4 | $200.00 | 3.7 % | +$892 | measles pos+bid $100 · hottest-year pair $100 |
| TRADECON | 2 | $124.48 | 2.3 % | +$967 | US-Canada-tariffs $100 · Fed-upper-bound-3.75 %-2027 $24 |
| CRYPTALT | 1 | $100.03 | 1.8 % | +$992 | XRP-dip-$0.60 Dec |
| NOVELTY | 1 | $94.00 | 1.7 % | +$998 | Musk tweet-bracket 140–164 |
| ELECTIONS | 2 | $77.02 | 1.4 % | +$1,015 | Luxon-next-NZ-PM $76 · Tinubu-2027 dust $1 |
| **Bare OTHER residue** | **0** | **$0.00** | — | — | everything rerouted ✓ |

Orthogonal note: **GPU bucket breaches independently** ($1,239 = 22.7 % of TV, room −$148) — untouched
by this subdivision; separate accountability thread open (overnight ~$200 GPU addition actor unattributed).

## Interpretation flags (disclosed, owner-addressable)
1. **Aggregate removal:** per directive there is NO cross-family ceiling anymore; the former −$1,184
   wall is replaced by ten independent 20 % budgets. This overrides the assistant-recommended parent
   backstop guardrail — recorded as owner's explicit choice, not relitigated.
2. **RESIDUAL keeps the standard 20 % family cap** under this reading. A literally-uncapped residual
   drawer is a one-line change awaiting a further owner word (not recommended silently).
3. **Wick parks route by their text** (e.g., Maduro clip → POLPER via name regex; IPO/Dune parks →
   RESIDUAL). Harmless for gating (rooms enormous) but semantically loose — future refinement could
   give sleeves their own attribution lane if it ever matters.
4. **Dual-listing normal:** markets held as both position and resting remainder (Hodge, measles) appear
   twice by design — cost basis tracks each instrument separately, matching engine accounting.

## Verification chain
Patcher asserted 5 unique anchors · compile-gated pre-install · unit sweep 12/13 clean (the flagged row
was a test-expectation artifact: Raising-the-Cannons → EQUITY via the PRE-EXISTING named-driver regex,
consistent with §5 tables; passthrough worked as designed) · live post-patch board: bare-OTHER $0.00 ·
hunt(0.5) instantly re-saw the three formerly-walled candidates (Russia×EU-action → CONFLICT,
Díaz-Canel-custody & Qassem-departure → POLPER) plus one RESIDUAL-class candidate — all now eligible
within family budgets at subsequent ticks.
Backup: `order_hygiene_cron.py.bak-20261228-preFamilySubdivision`. Raw probe dump: `/tmp/opencode/family_map_raw.json`.
