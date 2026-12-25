---
name: deep-research-evidence-kit
description: "Required for every 深度研究 Agent case (/input/case.json): read this SKILL.md first and run its bundled stdlib scripts; do not solve by hand. Deep research & literature synthesis: sub-question DAG, logged search plan, dual-mode offline/live rules, deterministic math, verbatim-checked claim-evidence & GRADE certainty ledger, unit/fabrication/overclaim guards, competing-hypothesis sensitivity table, conflicts side by side, absence-verified gaps."
---

# Deep Research & Evidence Synthesis (`deep-research-evidence-kit` 4.0.0)

**Target: 8–14 reqs, <200 s.** Budget: 64 reqs / 900 s / 16,384 tokens/reply.
**SPEED:** Run `rk_prepare.py` FIRST before reading raw `/input/sources/*`. No `ls`/`find`, no reading `README.md`/`templates/*`/`scripts/*.py`. Follow the 6 steps, never edit `/app/output/`, **never exit prose-only before `rk_finalize.py` finishes**, and **STOP at `errors 0`**.

## Mode
- **`offline_corpus` (default)**: `/input` only; no web search/fabrication. Missing full text = `abstract_only`/`not_retrievable`.
- **`hybrid_live`**: only if authorized; log hits/errors to `live_retrieval_log.json`, save in `fetched/`, fall back on 429/timeout.

## Exact 6-Step Fast Path (pass `--input/--work/--out` if using custom dirs; never copy scripts)

1. **Prepare (1 turn):**
   ```bash
   python3 /skills/weekly-skill/scripts/rk_prepare.py --profile deep --input /input --work /app/work --out /app/output
   ```
   Emits source/record tables, `cite_as`, DOI/arXiv/overlap duplicate pairs, `all_digests.md`, `table_index.md`, `screening.prefill.json`, `source_catalog.json`, and draft `result.json`.

2. **Read corpus (1 turn, 2 parallel calls so neither truncates):**
   `cat /app/work/table_index.md` (`<=5.8 KB`: `(REV)/(TBL)/(NUM)` leads) AND `cat /app/work/all_digests.md` (if cut, read `docs/<SID>.digest.md`). Cite anchor before `|`.

3. **Write `screening.json` + `search_plan.json` in the SAME turn, then run `--plan` (2 turns):**
   - `/app/work/screening.json` (adapt from `screening.prefill.json`, drop `kit_hint`):
     ```json
     {"criteria":[{"id":"IC1","type":"include","text":"...","basis":"case.json"},{"id":"EC-DUP","type":"exclude","text":"duplicate/version","basis":"standard"}],
      "decisions":[{"id":"REC-1","source":"M1","decision":"include","criterion":"IC1","reason":"..."}]}
     ```
     Decisions: `include|exclude|duplicate|not_retrievable|uncertain`. Include cites IC; exclude cites EC (or failed IC). Background-only = `include` + `"background only"` + `direction:"n/a"`. Count duplicates/preprints once (`EC-DUP`).
   - `/app/work/search_plan.json` (3–6 non-overlapping sub-questions forming a **DAG**: Wave A parallel `depends_on:[]`, Wave B `depends_on:["SQ1","SQ2"]`):
     ```json
     [{"id":"SQ1","topic":"...","query":"regex1|regex2","scope":"all","depends_on":[],"parallel_group":"A","stop_rule":"all scoped checked"}]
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
   Auto-emits **PRISMA 2020** (`include > duplicate`), **DAG** waves, side-by-side **Conflicts**, **Bounded Scenarios**, inline **Tool-Call Ledger**, GRADE + `numeric_trace`, Scorecard & Sensitivity table, `evidence_matrix`, `calculations`, `screening_log`, `search_coverage`, `outcome_review`, `verification`, `tool_log`, and full `output_contract` keys.
   Fix any `ERROR` (or real `unit_mismatch`/`overclaim`/`strength` warning) in `/app/work/*.json` and re-run once. Optional: `offline.py` only for dated cutoff/revision cases. **Once `errors 0`, STOP immediately** with a 3-line summary (`status`, counts, main limit) — do NOT run extra inspection commands!

## Exceptions
`empty_search` -> widen once else `gap`+`exceptions` | `parse_failure`/empty file -> never guess text, log + `partial` if core | `no_fulltext` -> `ABS` (`<=moderate`) or `not_retrievable` | `duplicate_version` -> `EC-DUP`, count once | `conflicting_sources` -> side-by-side conditions, never pick silently | `insufficient_evidence` -> explicit `cannot_determine`.
