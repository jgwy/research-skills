---
name: deep-research-evidence-kit
description: "Required for every 深度研究 Agent case (/input/case.json): read this SKILL.md first and run its bundled stdlib scripts; do not solve by hand. Deep research & literature synthesis: sub-question DAG, logged search plan, dual-mode offline/live rules, deterministic math, verbatim-checked claim-evidence ledger, fabrication/overclaim guards, conflicts side by side, absence-verified gaps."
---

# Deep Research & Evidence Synthesis (`deep-research-evidence-kit` 2.0.0)

**Target: 10–16 requests, <250 s.** Budget: 64 reqs / 900 s / 16,384 tokens per reply. Keep replies concise; **do NOT read `scripts/*.py` source** (everything you need is below). Never edit `/app/output/` by hand. Full docs & exception playbook: `README.md`, `templates/rubric_checklist.md`.

## Mode
- **`offline_corpus` (default)**: local `/input` files only. Never call web search, never fabricate papers/DOIs/numbers/quotes. Missing full text = `abstract_only` or `not_retrievable`.
- **`hybrid_live`**: only if `case.json`/`task.md` explicitly authorizes live APIs/search. Log params/hits/errors to `live_retrieval_log.json`, save excerpts under `fetched/`, fall back to `offline_corpus` on 429/timeout.

## Fast-Path Workflow (Pass `--input/--work/--out` if using custom dirs; never copy scripts)

1. **Prepare (1 call):**
   ```bash
   python3 /skills/weekly-skill/scripts/rk_prepare.py --profile deep --input /input --work /app/work --out /app/output
   ```
   Outputs source/record tables, `cite_as`, DOI/arXiv/overlap **duplicate pairs**, warnings, `all_digests.md`, `screening.prefill.json`, `source_catalog.json`, and draft `result.json`.

2. **Read corpus (1 call):**
   `cat /app/work/all_digests.md` (if a source says truncated, read `/app/work/docs/<SID>.digest.md`). Cite exact anchor printed before `|` (e.g., `M1.2`, `p2.4`, `L3`, `ABS`).

3. **Screen & Plan (write 2 files in 1 turn, then 1 bash call):**
   - `/app/work/screening.json` (start from `screening.prefill.json`, drop `kit_hint`):
     ```json
     {"criteria":[{"id":"IC1","type":"include","text":"...","basis":"case.json"},{"id":"EC-DUP","type":"exclude","text":"duplicate/version","basis":"standard"}],
      "decisions":[{"id":"REC-1","source":"M1","decision":"include","criterion":"IC1","reason":"..."}]}
     ```
     Decisions: `include|exclude|duplicate|not_retrievable|uncertain`. Include cites IC IDs; exclude cites EC IDs (or failed IC). Background-only = `include` + `"background only"` in reason + direction `n/a`. Abstract-only = cite via `ABS` (`strength<=moderate`). Count duplicate/preprint pairs once (`EC-DUP`).
   - `/app/work/search_plan.json` (3–6 non-overlapping sub-questions):
     ```json
     [{"id":"SQ1","topic":"...","query":"regex1|regex2","scope":"all","depends_on":[],"stop_rule":"all scoped sources checked"}]
     ```
   - Run: `python3 /skills/weekly-skill/scripts/rk_find.py --plan --work /app/work`
     Inspect coverage matrix & **all Table/Caption leads**! Batch `--show S1:p2.4,S2:M2.5` only where full table headers/context are needed.

4. **Derived math (0–1 call; required for any diff/ratio/quadrature/z-score/interval/unit conversion):**
   Write `/app/work/calc_spec.json` (`{"calculations":[{"id":"diff_ab","op":"diff|ratio|pct_change|quadrature|z_score|interval|weighted_mean|unit_scale|expr","operands":{"a":{"value":1.92,"evidence_id":"E1"},"b":{"value":1.78,"evidence_id":"E2"}},"unit":"V","assumptions":"..."}]}`), then run:
   `python3 /skills/weekly-skill/scripts/rk_calc.py /app/work/calc_spec.json --work /app/work`

5. **Extract evidence (1 turn): `/app/work/evidence.json`** (10–20 rows; every included source >= 1 row):
   ```json
   [{"id":"E1","source":"M1","pid":"M1.2","quote":"6-25 exact consecutive words keeping +/- signs and units","field":"effect","value":"-17.5 pp vs control","unit":"pp","answers":"SQ1","direction":"decrease","strength":"moderate","note":"table/context/caveat"}]
   ```
   Anchor design/allocation separately from outcomes. Use one direction convention per outcome (`increase|decrease|no_effect|mixed|n/a`; non-significant = `no_effect`, never increase/decrease). Keep `...` only for ordered fragments within the same paragraph.

6. **Synthesize (1 turn): `/app/work/synthesis.json`** (under ~12 KB; cite E-ids instead of repeating quotes):
   - Keys: `question` (verbatim), `mode` (`offline_corpus|hybrid_live`), `status` (`complete|partial|cannot_determine`), `status_reason` (required), `summary` (3–6 sentences: answer, strength, main conflict, key boundary), `subquestions` (same IDs as `search_plan.json`, adding `facets`, `depends_on`, `order`, `parallel_group`, `search`, `status: answered|partial|gap`, `answer`), `claims` (4–8: `id, subquestion, text, evidence, outcome_terms, label: fact|inference|uncertain, strength: established|suggestive|contested|insufficient, scope`), `conflicts` (`id, topic, sides:[{position, evidence}], explanation, status: explained|unresolved`), `gaps` (2–4: `id, kind, text, basis, searched, hits_explained`), `uncertainty` (`[{type, item, detail}]`), `cannot_determine` (`[...]`), `exceptions` (`[{kind, item, detail, action}]`), `human_review` (`[...]`), **`contract`** (ALL case-specific `output_contract` keys verbatim at their requested shapes!).
   - `complete` = all steps ran and every SQ answered or logged as gap (thin evidence goes in `uncertainty`, NOT `partial`). `cannot_determine` = corpus cannot answer core question (explicit abstention!).
   - Strength: `established` requires >=2 independent consistent strong/moderate sources (no duplicate versions, no review double-counting primaries). Never use definitive verbs (`proves`/`definitely`/`conclusively`/`证明了`) on `suggestive`/`contested`/`insufficient`/`uncertain` claims.
   - **DOIs/arXiv IDs**: cite ONLY identifiers present in `/input` (`fabrication_guard` errors on unknown IDs).

7. **Finalize & fix (1–2 calls):**
   ```bash
   python3 /skills/weekly-skill/scripts/rk_finalize.py --profile deep --work /app/work --out /app/output
   ```
   Fix any `ERROR` (`anchor`, `attribution`, `delivered_passage`, `fabrication_guard`, `cross_source_scope`, missing contract field) and address key `WARN`s (`overclaim_guard`, `strength`, unexplained absence hits) in `/app/work/*.json`, then re-run once. Optional: run `offline.py` only for dated revision/cutoff cases; add `--render` only if previews are needed and clock < 500 s.
   Once `errors 0` and `result.json` + `report.md` exist, **STOP immediately** with a 3-line summary (`status`, verified counts, main limit).

## Exception Rules
- `empty_search`: widen regex once; if 0 hits, record as `gap` + `exceptions`.
- `pdf_parse_error` / empty file: never infer missing text; log `parse_failure`, set `partial` if core source.
- `no_fulltext`: cite abstract via `ABS` (`<=moderate`) or mark `not_retrievable`.
- `duplicate_version`: merge via `EC-DUP`; cite kept peer-reviewed/latest version.
- `conflicting_sources`: present both sides with differing conditions; never silently pick one.
- `insufficient_evidence`: explicit `cannot_determine` / `uncertain` abstention.
