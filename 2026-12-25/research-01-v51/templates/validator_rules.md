# Exact Validator Rules Reference (`deep-research-evidence-kit` 3.1.1)

This file lists EVERY check enforced by `rk_finalize.py`, `rk_calc.py`, `rk_find.py`, and `outcome_review.py`. Read this once before writing JSON; you do NOT need to inspect `scripts/*.py`.

## 1. CLI Commands
- `rk_prepare.py --profile deep --input <IN> --work <W> --out <OUT>`
  Generates `all_digests.md`, `table_index.md` (`<=5.8 KB`, round-robin `(REV)`/`(TBL)`/`(NUM)` leads missed by truncated digests), `screening.prefill.json`, `source_catalog.json`, `corpus.json`, draft `result.json`.
- `rk_find.py --plan --work <W>` (reads `<W>/search_plan.json`, writes `search_runs.json` & `search_coverage.csv`).
  Other flags: `--show S1:p2.4,S2:M2.5`, `--doc <SID>`, `--max N`, `--width N`, `--numbers <PAT>`, `--grep <PAT>`, `--force`.
- `rk_calc.py <W>/calc_spec.json --work <W>` (writes `<W>/calculations.json`).
  Supported `op` and exact `operands` keys:
  - `diff`: `{"a", "b"}` -> `a - b`
  - `ratio`: `{"a", "b"}` -> `a / b` (`b != 0`)
  - `pct_change`: `{"a", "b"}` -> `100*(a-b)/b` (default unit `%`)
  - `quadrature`: `{"values": [...]}` -> `sqrt(sum(v^2))`
  - `z_score`: `{"a", "b", "s_combined"}` or `{"a", "b", "sa", "sb"}` (emits `diff`, `combined_error`, `value`)
  - `interval`: `{"center", "lower", "upper"}` (emits `low`, `high`, `value:[low,high]`)
  - `weighted_mean`: `{"items": [{"value", "sigma" or "weight"}]}` (emits `se_if_inverse_variance`)
  - `unit_scale`: `{"value", "factor"}` -> `value * factor`
  - `expr`: `expr` string + named `operands` (safe AST; no `eval`).
  Each operand may be a bare number or `{"value": num, "evidence_id": "E1"}`. Add `"unit"`, `"assumptions"`, optional `"decimals"` (default round).
- `rk_finalize.py --profile deep --work <W> --out <OUT>` (optional `--render`).

## 2. Exact `rk_finalize.py` Checks (`ERROR` vs `WARN`)
- **`anchor` / `attribution` (ERROR)**: Every evidence row `source` and `pid` must exist; `quote` must appear verbatim inside that source's anchor (normalizes whitespace, `±`/`+/-`, smart quotes; **strictly preserves `+`/`-` signs**; ordered `...` fragments allowed). Quote found in another source = `attribution` ERROR.
- **`signed_quantity` (ERROR)**: Don't strip or flip `+`/`-` signs on numeric quotes/values.
- **`delivered_passage` (ERROR)**: Any dict inside `contract` having `{source|record|source_id, anchor|pid, quote}` is independently verbatim-verified.
- **`fabrication_guard` (ERROR)**: Every DOI (`10.xxxx/...`) or `arXiv:YYYY.NNNNN` in `synthesis` or `contract` MUST appear in `/input`.
- **`cross_source_scope` (ERROR, `outcome_review.py`)**: If a claim contains broad wording (`only`, `sole`, `exclusively`, `consistently`, `unanimous`, `none`, `never`, `all papers/sources/studies`, `no paper/source/study/evidence`, `仅有/只有/唯一/均未/一致表明/所有研究/没有研究`) AND there are uncited numeric/table passages matching its `outcome_terms` (or SQ regex) in non-excluded sources -> ERROR. Fix by citing the passage, narrowing the claim, or setting precise `outcome_terms`.
- **`claims` (ERROR if 0 claims; WARN otherwise)**:
  - Allowed `label`: `fact | inference | uncertain`. Allowed `strength`: `established | suggestive | contested | insufficient`.
  - `inference` must cite >=1 premise `evidence` ID.
  - Every multi-digit non-year number in `claim.text` must appear in cited `evidence` (`quote`/`value`) OR linked `calculations.json` (`status=="ok"` with overlapping `evidence_ids`, fields `value/low/high/diff/combined_error/se_if_inverse_variance`).
  - `established` requires `>=2` independent primary sources (`>=3` if any row is `weak`).
- **`overclaim_guard` (WARN)**: Avoid `proves/proved/proven/definitely/conclusively/unquestionably/guarantees/证明了/毫无疑问/完全证实` on `suggestive`, `contested`, `insufficient`, or `uncertain` claims (negations are ignored).
- **`screening` (WARN on `deep`)**: Every record ID and every standalone non-abstract source ID needs a decision (`include|exclude|duplicate|not_retrievable|uncertain`), `criterion`, and `reason`. Includes cite `IC*`; excludes cite `EC*` (or explain failed IC).
  - **Provenance rows** for excluded/retracted/duplicate sources: set `"role": "exclusion_reason"` (accepted roles: `context|exclusion_reason|retraction_notice|duplicate_check|background_context|screening_provenance`) and `"direction": "n/a"` — verified verbatim without triggering `screening` warnings or counting toward `established`!
- **`unit_mismatch` (WARN)**: `check_unit_consistency` groups non-provenance rows with non-empty `unit` by `(answers, field.lower())` (skipping groups of size <2) and flags any group mixing: `%`/`percent`/`pct` vs `pp`/`percentage_points`; `Wh/kg` vs `kWh/kg`; `uV/h`/`μV/h` vs `mV/h`; `mA/cm2` vs `A/cm2`; `mg/L` vs `g/L`; `OR`/`odds_ratio` vs `RD`/`risk_difference`; `RR`/`relative_risk` vs `RD`/`risk_difference`. Convert via `rk_calc.py` or use distinct `field` names.
- **`NUM_RE` / claim numbers**: `NUM_RE = r"(?<![\w.])[-−+]?\d+(?:[.,]\d+)*(?:\s?[×x]\s?10\^?[-−]?\d+)?"`, normalized with `%.6g` (years `1900–2100` & single digits `0–9` exempt).
- **`miss_r` / `miss_s` (WARN on `deep`)**: `miss_r = [r for r in C.records if r not in dec_by]`; `miss_s` = non-abstract docs neither in `dec_by` nor linked to a decided record. Give every record & standalone doc a decision row.
- **`conflicts` (WARN)**: Opposite directions (`increase` vs `decrease` vs `no_effect`) sharing the same `(answers)` key require a `conflicts` entry with `sides` (>=2 evidence IDs/sources) and `explanation`.
- **`gaps` / `absence` (WARN)**: Each gap needs `basis` and/or `searched` regex; if `searched` hits any paragraph in the corpus, add `hits_explained`.
- **`profile=deep` required `synthesis.json` sections**: `subquestions` (>=3, IDs matching `search_plan.json`, each answered by >=1 `evidence` row or `status:"gap"`), `claims` (>=1), `conflicts`, `gaps`, `uncertainty`, `cannot_determine`, `exceptions`, `human_review`, `contract` (ALL `case.json` `output_contract` keys verbatim; **NEVER** truncated; `RESULT_CAP=65000` only trims supplementary prose). Optional: `hypotheses: [{hypothesis, supporting:[E], counter:[E], sensitivity}]`.
- **`grade_certainty` (auto in `claim_ledger.json`)**: Starts `high`, downgrades for `single_source`, `abstract_only_or_preprint`, `weak_design_or_small_n`, `inconsistency_conflict`, `overlap_or_duplicate_risk`, `review_overlap_risk`, `indirectness_or_scope_limit` (`pilot/prelimin/single-site/small sample/abstract-only`), `references_excluded_context`.
- **Stop rule**: Once `rk_finalize.py` reports `errors 0` and no actionable warnings, **STOP immediately** (do not hand-edit `/app/output/`).
