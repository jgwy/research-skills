---
name: deep-research-evidence-kit
description: "Required for every 深度研究 Agent case (/input/case.json): read this SKILL.md first and run its bundled stdlib scripts; do not solve by hand. Deep research & literature synthesis: sub-question DAG, logged search plan, dual-mode offline/live rules, deterministic math, verbatim-checked claim-evidence & GRADE certainty ledger, unit/fabrication/overclaim guards, competing-hypothesis sensitivity table, conflicts side by side, absence-verified gaps."
---

# Deep Research & Evidence Synthesis (`deep-research-evidence-kit` 3.1.1)

**Target: 8–14 reqs, <200 s.** Budget: 64 reqs / 900 s / 16k tokens/reply.
**SPEED:** Run `rk_prepare.py` FIRST before reading ANY individual `/input/sources/*` files! Do NOT `ls`/`find` or read `README.md`/`scripts/*.py` (unless a traceback occurs) — **every exact validator rule is in `templates/validator_rules.md` (read it once in Step 2)**. **STOP at `errors 0`**. Never edit `/app/output/`.

## Mode
- **`offline_corpus` (default)**: `/input` only; no web search/fabrication. Missing full text = `abstract_only`/`not_retrievable`.
- **`hybrid_live`**: only if authorized; log hits/errors to `live_retrieval_log.json`, save in `fetched/`, fall back on 429/timeout.

## Exact 6-Step Fast Path (pass `--input/--work/--out` if using custom dirs; never copy scripts)

1. **Prepare FIRST (1 turn, BEFORE reading individual source files!):**
   ```bash
   python3 /skills/weekly-skill/scripts/rk_prepare.py --profile deep --input /input --work /app/work --out /app/output
   ```
   Emits source/record tables, `cite_as`, DOI/arXiv/overlap duplicate pairs, `all_digests.md`, `table_index.md`, `screening.prefill.json`, `source_catalog.json`, and draft `result.json`.

2. **Read corpus + rules (1 turn, 3 parallel calls):**
   - `cat /app/work/table_index.md` (`<=5.8 KB`)
   - `cat /app/work/all_digests.md` (if cut, read `docs/<SID>.digest.md`)
   - `cat /skills/weekly-skill/templates/validator_rules.md` (all validator rules; skip `scripts/*.py`!)
   Batch `rk_find.py --show SID:anchor,...` for `(REV)/(TBL)/(NUM)` leads. Cite anchor before `|`.

3. **Write `screening.json` + `search_plan.json` in the SAME turn, then run `--plan` (2 turns):**
   - `/app/work/screening.json` (adapt from `screening.prefill.json`, drop `kit_hint`):
     ```json
     {"criteria":[{"id":"IC1","type":"include","text":"...","basis":"case.json"},{"id":"EC-DUP","type":"exclude","text":"duplicate/version","basis":"standard"}],
      "decisions":[{"id":"REC-1","source":"M1","decision":"include","criterion":"IC1","reason":"..."}]}
     ```
     Decisions: `include|exclude|duplicate|not_retrievable|uncertain`. Include cites IC; exclude cites EC (or failed IC). Background-only = `include` + `"background only"` + `direction:"n/a"`. Count duplicates/preprints once (`EC-DUP`).
   - `/app/work/search_plan.json` (3–6 non-overlapping sub-questions):
     ```json
   [{"id":"SQ1","topic":"...","query":"regex1|regex2","scope":"all","depends_on":[],"stop_rule":"all scoped checked"}]
   ```
   Run: `python3 /skills/weekly-skill/scripts/rk_find.py --plan --work /app/work`
   Inspect coverage & **Table/Caption leads**. Batch `--show S1:p2.4,S2:M2.5` only for cut table headers.

4. **Derived math (0–1 turn; for diff/ratio/pct_change/quadrature/z_score/interval/unit_scale):**
   Write `/app/work/calc_spec.json` (`{"calculations":[{"id":"diff_ab","op":"...","operands":{"a":{"value":1.92,"evidence_id":"E1"},"b":{"value":1.78,"evidence_id":"E2"}},"unit":"V","assumptions":"..."}]}`), then run:
   `python3 /skills/weekly-skill/scripts/rk_calc.py /app/work/calc_spec.json --work /app/work`
   One unit per `(answers, field)` (`%`!=`pp`, `Wh/kg`!=`kWh/kg`, `uV/h`!=`mV/h`, `OR`!=`RD`).

5. **Write `evidence.json` + `synthesis.json` separately (keep each `<10 KB`, never bundle giant JSON):**
   - `/app/work/evidence.json` (10–22 rows; >=1 row per included source):
     ```json
     [{"id":"E1","source":"M1","pid":"M1.2","quote":"6-25 exact consecutive words keeping +/- signs and units","field":"effect","value":"-17.5 pp vs control","unit":"pp","answers":"SQ1","direction":"decrease","strength":"moderate","note":"table/context/caveat"}]
     ```
     - **Provenance rows for excluded/retracted/duplicate sources**: add `"role":"exclusion_reason"` (with `direction:"n/a"`) so quotes verify verbatim without triggering false `screening` warnings!
     - Use one direction convention per outcome (`increase|decrease|no_effect|mixed|n/a`; non-significant = `no_effect`, never increase/decrease). Anchor study design separately from outcomes.
   - `/app/work/synthesis.json` (no hard size error; `contract` keys are ALWAYS kept whole at top level — never check `RESULT_CAP` or inspect `rk_finalize.py`):
     Required keys: `question` (verbatim), `mode` (`offline_corpus|hybrid_live`), `status` (`complete|partial|cannot_determine`), `status_reason`, `summary` (4–6 crisp sentences covering: (1) direct verdict, (2) key numbers+units+uncertainty, (3) main conflict & explaining condition, (4) actual read methodological limits/biases, (5) observation that flips the decision), `subquestions` (same IDs as `search_plan.json`, adding `facets, depends_on, order, parallel_group, search, status: answered|partial|gap, answer`), `claims` (4–8: `id, subquestion, text, evidence, outcome_terms, label: fact|inference|uncertain, strength: established|suggestive|contested|insufficient, scope`), `conflicts` (`id, topic, sides:[{position, evidence}], explanation, status: explained|unresolved`), `gaps` (2–4: `id, kind, text, basis, searched, hits_explained`), `uncertainty` (`[{type, item, detail}]`), `cannot_determine` (`[...]`), `exceptions` (`[{kind, item, detail, action}]`), `human_review` (`[...]`), **`contract`** (ALL case-specific `output_contract` keys verbatim in requested shapes!).
     Optional: `hypotheses` (`[{hypothesis, supporting:[E-ids], counter:[E-ids], sensitivity:"what flips decision"}]`) — rendered as the **Competing Hypotheses & Sensitivity** table!
     - `complete` = all steps ran, every SQ answered or logged as gap (thin evidence -> `uncertainty`, NOT `partial`). `cannot_determine` = corpus cannot answer core Q.
     - `established` needs >=2 independent consistent strong/moderate sources. No `proves`/`definitely`/`conclusively`/`证明了` on `suggestive`/`contested`/`insufficient`/`uncertain` claims. Cite ONLY DOIs/arXiv IDs from `/input` (`fabrication_guard`).
     - Derived numbers from `rk_calc.py` are automatically accepted in `claims` when `evidence_ids` overlap!

6. **Finalize & stop (1–2 turns):**
   ```bash
   python3 /skills/weekly-skill/scripts/rk_finalize.py --profile deep --work /app/work --out /app/output
   ```
   Automatic outputs include GRADE-style certainty & downgrades + numeric trace in `claim_ledger.json`, Executive Verdict Scorecard & Competing-Hypothesis Sensitivity Table in `report.md`, `evidence_matrix.csv/json`, `calculations.json`, `screening_log.csv`, `search_coverage.csv`, `outcome_review.csv`, `verification.json`, `tool_log.json`, and full top-level `output_contract` keys in `result.json`.
   Fix any `ERROR` (or real `unit_mismatch`/`overclaim`/`strength` warning) in `/app/work/*.json` and re-run once. Optional: `offline.py` for dated revisions. **NEVER end with a prose-only status message before `rk_finalize.py` succeeds (`result.json` + `report.md` written)!** At `errors 0`, STOP with a 3-line summary (`status`, counts, main limit).

## Exceptions
`empty_search` -> widen once else `gap`+`exceptions` | `parse_failure`/empty file -> never guess text, log + `partial` if core | `no_fulltext` -> `ABS` (`<=moderate`) or `not_retrievable` | `duplicate_version` -> `EC-DUP`, count once | `conflicting_sources` -> side-by-side conditions, never pick silently | `insufficient_evidence` -> explicit `cannot_determine`.
