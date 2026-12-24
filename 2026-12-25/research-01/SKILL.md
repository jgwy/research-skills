---
name: deep-research-evidence-kit
description: "Required for every 深度研究 Agent case (/input/case.json): read this SKILL.md first and run its bundled stdlib scripts; do not solve by hand. Deep research & literature synthesis: sub-question DAG, logged search plan, dual-mode offline/live rules, deterministic math, verbatim-checked claim-evidence & GRADE certainty ledger, unit/fabrication/overclaim guards, competing-hypothesis sensitivity table, conflicts side by side, absence-verified gaps."
---

# Deep Research & Evidence Synthesis (`deep-research-evidence-kit` 3.0.0)

**Target: 8–14 requests, <200 s.** Budget: 64 reqs / 900 s / 16,384 tokens per reply.
**SPEED RULES (critical):** Do NOT run exploratory `ls`/`find`, do NOT read `README.md`, `templates/*`, or `scripts/*.py`, and do NOT `cat` raw `/input/sources/*` once `all_digests.md` is read. Execute the 6 steps below cleanly and **STOP immediately once `errors 0`**! Never hand-edit `/app/output/`.

## Mode
- **`offline_corpus` (default)**: local `/input` only. Never call web search, never fabricate papers/DOIs/numbers/quotes. Missing full text = `abstract_only` or `not_retrievable`.
- **`hybrid_live`**: only if `case.json`/`task.md` explicitly authorizes live APIs/search. Log params/hits/errors to `live_retrieval_log.json`, save excerpts under `fetched/`, fall back to `offline_corpus` on 429/timeout.

## Exact 6-Step Fast Path (pass `--input/--work/--out` if using custom dirs; never copy scripts)

1. **Prepare (1 turn):**
   ```bash
   python3 /skills/weekly-skill/scripts/rk_prepare.py --profile deep --input /input --work /app/work --out /app/output
   ```
   Emits source/record tables, `cite_as`, DOI/arXiv/overlap duplicate pairs, `all_digests.md`, `screening.prefill.json`, `source_catalog.json`, and draft `result.json`.

2. **Read corpus (1 turn):**
   `cat /app/work/all_digests.md` (if a source says truncated, read `/app/work/docs/<SID>.digest.md` in one batched call). Cite exact anchor before `|` (e.g., `M1.2`, `p2.4`, `L3`, `ABS`).

3. **Write `screening.json` + `search_plan.json` in the SAME turn, then run `--plan` (2 turns):**
   - `/app/work/screening.json` (adapt from `screening.prefill.json`, drop `kit_hint`):
     ```json
     {"criteria":[{"id":"IC1","type":"include","text":"...","basis":"case.json"},{"id":"EC-DUP","type":"exclude","text":"duplicate/version","basis":"standard"}],
      "decisions":[{"id":"REC-1","source":"M1","decision":"include","criterion":"IC1","reason":"..."}]}
     ```
     Decisions: `include|exclude|duplicate|not_retrievable|uncertain`. Include cites IC; exclude cites EC (or failed IC). Background-only = `include` + `"background only"` + `direction:"n/a"`. Count duplicates/preprints once (`EC-DUP`).
   - `/app/work/search_plan.json` (3–6 non-overlapping sub-questions):
     ```json
     [{"id":"SQ1","topic":"...","query":"regex1|regex2","scope":"all","depends_on":[],"stop_rule":"all scoped sources checked"}]
     ```
   - Run: `python3 /skills/weekly-skill/scripts/rk_find.py --plan --work /app/work`
     Inspect coverage matrix & **all Table/Caption leads**! Batch `--show S1:p2.4,S2:M2.5` only for truncated table headers.

4. **Derived math (0–1 turn; required for any diff/ratio/pct_change/quadrature/z_score/interval/unit_scale):**
   Write `/app/work/calc_spec.json` (`{"calculations":[{"id":"diff_ab","op":"diff|ratio|pct_change|quadrature|z_score|interval|weighted_mean|unit_scale|expr","operands":{"a":{"value":1.92,"evidence_id":"E1"},"b":{"value":1.78,"evidence_id":"E2"}},"unit":"V","assumptions":"..."}]}`), then run:
   `python3 /skills/weekly-skill/scripts/rk_calc.py /app/work/calc_spec.json --work /app/work`
   Keep **one consistent unit per `(answers, field)`** (`%` != `pp`, `Wh/kg` != `kWh/kg`, `uV/h` != `mV/h`, `OR` != `RD`); convert with `unit_scale` or use distinct `field` names (`unit_mismatch` guard checks this!).

5. **Write `evidence.json` + `synthesis.json` (1–2 turns):**
   - `/app/work/evidence.json` (10–22 rows; >=1 row per included source):
     ```json
     [{"id":"E1","source":"M1","pid":"M1.2","quote":"6-25 exact consecutive words keeping +/- signs and units","field":"effect","value":"-17.5 pp vs control","unit":"pp","answers":"SQ1","direction":"decrease","strength":"moderate","note":"table/context/caveat"}]
     ```
     - **Provenance rows for excluded/retracted/duplicate sources**: add `"role":"exclusion_reason"` (with `direction:"n/a"`) so quotes verify verbatim without triggering false `screening` warnings!
     - Use one direction convention per outcome (`increase|decrease|no_effect|mixed|n/a`; non-significant = `no_effect`, never increase/decrease). Anchor study design separately from outcomes.
   - `/app/work/synthesis.json` (no hard size error; `contract` keys are ALWAYS kept whole at top level — never check `RESULT_CAP` or inspect `rk_finalize.py`):
     Required keys: `question` (verbatim), `mode` (`offline_corpus|hybrid_live`), `status` (`complete|partial|cannot_determine`), `status_reason`, `summary` (3–6 sentences: verdict, certainty, conflict, boundary), `subquestions` (same IDs as `search_plan.json`, adding `facets, depends_on, order, parallel_group, search, status: answered|partial|gap, answer`), `claims` (4–8: `id, subquestion, text, evidence, outcome_terms, label: fact|inference|uncertain, strength: established|suggestive|contested|insufficient, scope`), `conflicts` (`id, topic, sides:[{position, evidence}], explanation, status: explained|unresolved`), `gaps` (2–4: `id, kind, text, basis, searched, hits_explained`), `uncertainty` (`[{type, item, detail}]`), `cannot_determine` (`[...]`), `exceptions` (`[{kind, item, detail, action}]`), `human_review` (`[...]`), **`contract`** (ALL case-specific `output_contract` keys verbatim in requested shapes!).
     Optional: `hypotheses` (`[{hypothesis, supporting:[E-ids], counter:[E-ids], sensitivity:"what flips decision"}]`) — rendered as the **Competing Hypotheses & Sensitivity** table!
     - `complete` = all steps ran, every SQ answered or logged as gap (thin evidence -> `uncertainty`, NOT `partial`). `cannot_determine` = corpus cannot answer core Q.
     - `established` needs >=2 independent consistent strong/moderate sources. No `proves`/`definitely`/`conclusively`/`证明了` on `suggestive`/`contested`/`insufficient`/`uncertain` claims. Cite ONLY DOIs/arXiv IDs from `/input` (`fabrication_guard`).
     - Derived numbers from `rk_calc.py` are automatically accepted in `claims` when `evidence_ids` overlap!

6. **Finalize & stop (1–2 turns):**
   ```bash
   python3 /skills/weekly-skill/scripts/rk_finalize.py --profile deep --work /app/work --out /app/output
   ```
   Automatic outputs include GRADE-style certainty & downgrades + numeric trace in `claim_ledger.json`, Executive Verdict Scorecard & Competing-Hypothesis Sensitivity Table in `report.md`, `evidence_matrix.csv/json`, `calculations.json`, `screening_log.csv`, `search_coverage.csv`, `outcome_review.csv`, `verification.json`, `tool_log.json`, and full top-level `output_contract` keys in `result.json`.
   Fix any `ERROR` (or real `unit_mismatch`/`overclaim`/`strength` warning) in `/app/work/*.json` and re-run once. Optional: `offline.py` only for dated cutoff/revision cases. **Once `errors 0`, STOP immediately** with a 3-line summary (`status`, counts, main limit) — do NOT run extra inspection commands!

## Exceptions
`empty_search` -> widen once else `gap`+`exceptions` | `parse_failure`/empty file -> never guess text, log + `partial` if core | `no_fulltext` -> `ABS` (`<=moderate`) or `not_retrievable` | `duplicate_version` -> `EC-DUP`, count once | `conflicting_sources` -> side-by-side conditions, never pick silently | `insufficient_evidence` -> explicit `cannot_determine`.
