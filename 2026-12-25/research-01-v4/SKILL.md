---
name: deep-research-evidence-kit
description: "Required for every 深度研究 Agent case (/input/case.json): read this SKILL.md first and execute its 4-step rk_prepare + rk_run workflow; do not solve by hand. Deep research & literature synthesis: sub-question DAG, logged search plan, dual-mode offline/live rules, deterministic math, Risk-of-Bias & heterogeneity matrices, GRADE certainty & numeric trace, unit/fabrication/overclaim guards, competing-hypothesis sensitivity table, absence-verified gaps."
---

# Deep Research & Evidence Synthesis (`deep-research-evidence-kit` 4.0.0)

**Target: 6–14 requests, <250 s.** Budget: 64 reqs / 900 s / 16,384 tokens/reply.
**SPEED & CAP RULES:**
1. Do NOT run `ls`/`find`, do NOT read `README.md`, `templates/*`, or `scripts/*.py` (`rk_run.py` prints exact fix hints).
2. Keep `research_bundle.json` compact (quotes `<=18 words`; cite E-ids instead of repeating quotes). **NEVER** write a giant Python builder script >5k tokens (risks 16k reply-cap truncation!).
3. Stop immediately once `rk_run.py` prints `READY` (`0 errors`). Never hand-edit `/app/output/`.

## Mode
- **`offline_corpus` (default)**: `/input` only. Zero web search, zero fabricated papers/DOIs/numbers/quotes. Missing full text = `abstract_only` or `not_retrievable`.
- **`hybrid_live`**: only if `case.json`/`task.md` explicitly authorizes live APIs. Log params/hits/errors to `live_retrieval_log.json`, store excerpts in `fetched/`, fall back to `offline_corpus` on 429/timeout.

## Exact 4-Step Workflow (pass `--input/--work/--out` for custom dirs; never copy scripts)

1. **Prepare (Turn 1):**
   ```bash
   python3 /skills/weekly-skill/scripts/rk_prepare.py --profile deep --input /input --work /app/work --out /app/output
   ```
   Creates `all_digests.md`, `bundle.prefill.json`, `source_catalog.json`, DOI/arXiv/overlap duplicates, and draft `result.json`.

2. **Read corpus (Turn 2):**
   `cat /app/work/all_digests.md` (if a source says truncated, batch `/app/work/docs/<SID>.digest.md`). Copy exact anchor before `|` (`M1.2`, `p2.4`, `L3`, `ABS`).

3. **Write `/app/work/research_bundle.json` directly (Turn 3):**
   ```json
   {
     "screening": {"criteria":[{"id":"IC1","type":"include","text":"...","basis":"case.json"},{"id":"EC-DUP","type":"exclude","text":"dup/version","basis":"std"}],"decisions":[{"id":"R1","source":"M1","decision":"include","criterion":"IC1","reason":"..."}]},
     "search_plan": [{"id":"SQ1","topic":"...","query":"re1|re2","scope":"all","depends_on":[],"stop_rule":"all checked"}],
     "calculations": [{"id":"diff_ab","op":"diff|ratio|pct_change|quadrature|z_score|interval|weighted_mean|unit_scale|expr","operands":{"a":{"value":1.92,"evidence_id":"E1"},"b":{"value":1.78,"evidence_id":"E2"}},"unit":"V","assumptions":"independent Gaussian; rounded"}],
     "evidence": [{"id":"E1","source":"M1","pid":"M1.2","quote":"6-18 verbatim words +/- units","field":"effect","value":"-17.5 pp","unit":"pp","answers":"SQ1","direction":"decrease","strength":"moderate","note":"context"},
                  {"id":"E2","source":"M3","pid":"M3.1","quote":"...","field":"duplicate_check","role":"exclusion_reason","value":"superseded","unit":"","answers":"SQ1","direction":"n/a","strength":"weak","note":"same DOI"}],
     "synthesis": {
       "question":"<verbatim>","mode":"offline_corpus","status":"complete|partial|cannot_determine","status_reason":"...",
       "summary":"<3-6 sentences: direct answer, GRADE certainty, heterogeneity/conflict, key RoB, flip condition>",
       "subquestions":[{"id":"SQ1","text":"...","facets":{"object":"","mechanism_or_variable":"","method":"","time_range":"","comparison":""},"depends_on":[],"order":1,"parallel_group":"A","search":{"query":"...","scope":"all","stop_rule":"..."},"status":"answered|partial|gap","answer":"with E-ids"}],
       "claims":[{"id":"C1","subquestion":"SQ1","text":"...","evidence":["E1"],"outcome_terms":["..."],"label":"fact|inference|uncertain","strength":"established|suggestive|contested|insufficient","scope":"..."}],
       "conflicts":[{"id":"K1","topic":"...","sides":[{"position":"...","evidence":["E1"]},{"position":"...","evidence":["E2"]}],"explanation":"condition/design diff","status":"explained|unresolved"}],
       "gaps":[{"id":"G1","kind":"evidence_gap|method_limit|scope","text":"...","basis":"...","searched":"regex","hits_explained":"..."}],
       "hypotheses":[{"hypothesis":"...","supporting":["E1"],"counter":["E2"],"sensitivity":"exact obs flipping decision"}],
       "uncertainty":[{"type":"bias|conflict|missing_material|abstract_only|duplicate_version|unit_limit","item":"...","detail":"..."}],
       "cannot_determine":["..."],
       "exceptions":[{"kind":"no_fulltext|duplicate_version|parse_failure|off_topic|empty_search","item":"...","detail":"...","action":"..."}],
       "human_review":["..."],
       "contract":{"<every_output_contract_key>":"exact requested shape (NEVER truncated)"}
     }
   }
   ```
   - `search_plan`: **3–6** non-overlapping SQs. `calculations`: `[]` if no math needed (`decimals` optional, default 4).
   - **Zero false warnings:** Add `"role":"exclusion_reason"` (`direction:"n/a"`) for excluded/retracted/duplicate provenance rows. Keep **one unit per `(answers, field)`** (`%`!=`pp`, `Wh/kg`!=`kWh/kg`, `uV/h`!=`mV/h`, `OR`/`RR`!=`RD`). Non-significant = `no_effect`.
   - **Integrity:** `established` needs >=2 independent strong/moderate sources. No `proves`/`definitely`/`conclusively`/`证明了` on `suggestive`/`contested`/`insufficient`/`uncertain` claims. Cite ONLY DOIs/arXiv IDs from `/input`. Derived numbers from `calculations` auto-verify in `claims` when `evidence_ids` overlap!
   - **Large-case safety:** If the case needs >20 evidence rows or large `contract` JSON, put `screening`/`search_plan`/`calculations` in `part1_screen_plan.json` and `evidence`/`synthesis` in `part2_evidence_syn.json` (`rk_run.py` auto-merges both!).

4. **Run ONE command (Turn 4):**
   ```bash
   python3 /skills/weekly-skill/scripts/rk_run.py /app/work/research_bundle.json --work /app/work --out /app/output
   ```
   Executes `rk_find --plan` + `rk_calc` + `rk_finalize`, generating `result.json` (all `output_contract` keys preserved at top level), `report.md/html` (Executive Synthesis Card, **Cross-Study Heterogeneity Matrix**, **4-Domain Risk-of-Bias Matrix**, **GRADE & Numeric Trace Ledger**, **Competing-Hypothesis Sensitivity Table**, Conflicts, Absence-Verified Gaps), `claim_ledger.json`, `evidence_matrix.csv/json`, `calculations.json`, `screening_log.csv`, `search_coverage.csv`, `outcome_review.csv`, `verification.json`, `tool_log.json`.
   If `FIX NEEDED`, patch only the listed item and re-run `rk_run.py` once. **Once `0 errors`, STOP immediately** with a 3-line summary!

## Exceptions
`empty_search` -> widen once else `gap`+`exceptions` | `parse_failure`/empty -> log + `partial` if core | `no_fulltext` -> `ABS` (`<=moderate`) or `not_retrievable` | `duplicate_version` -> `EC-DUP`, count once | `conflicting_sources` -> side-by-side conditions | `insufficient_evidence` -> `cannot_determine`.
