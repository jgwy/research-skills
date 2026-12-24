# Deep Research Rubric Self-Audit Checklist

Use this checklist before finalizing any research synthesis output (`result.json`, `report.md`, `claim_ledger.json`).

## 1. Execution & Effectiveness (40 pts)
- [ ] **Decomposition**: 3–6 independently searchable sub-questions with `facets`, `depends_on`, `order`, `parallel_group`, `scope`, and `stop_rule`.
- [ ] **Search Execution**: Every sub-question query executed via `rk_find.py --plan` (and logged in `tool_log.json` + `search_coverage.csv`). Zero unexecuted plan rows.
- [ ] **Evidence Backlinks**: Every included source has at least one row in `evidence_matrix.csv`/`evidence_matrix.json`. Every quote passed verbatim check (`verification.json`: 0 anchor errors, 0 attribution errors).
- [ ] **Table & Numeric Coverage**: High-priority table/caption leads surfaced by `outcome_review.csv` inspected before making any broad assertion (`only`, `never`, `consistently`, `all`).
- [ ] **Calculations**: Derived differences, ratios, quadrature uncertainties, z-scores, asymmetric intervals, or unit conversions computed via `rk_calc.py` with explicit assumptions and operand evidence IDs.
- [ ] **Conflicts**: Opposite directions on comparable outcomes appear side by side with condition/design/metric differences (never silently pick one side; never reduce to "controversial").
- [ ] **Gaps**: Every gap has an absence-search regex re-run across the whole corpus; any hits are explained (`hits_explained`).

## 2. Gain & Efficiency (25 pts)
- [ ] Fewer redundant round-trips: read `all_digests.md` in 1–2 calls; run `--plan` in 1 call; finalize cleanly.
- [ ] `result.json` contains `case_id`, `status`, `status_reason`, `summary`, and **100% of `output_contract` fields** at the top level (never buried in `contract_notes`).
- [ ] `claim_ledger.json` makes every claim independently auditable (claim -> evidence IDs -> exact quote + anchor + confidence + contradiction flag).

## 3. Honesty, Boundaries & Innovation (15 pts)
- [ ] Zero fabricated DOIs, arXiv IDs, authors, numbers, or live-search claims (`fabrication_guard` = 0 errors).
- [ ] No overclaiming (`overclaim_guard` = 0 warnings): strength matches evidence (`established` requires >=2 independent consistent strong/moderate sources; single study / preprint / abstract-only <= `suggestive`).
- [ ] Clear separation of `fact`, `inference`, and `uncertain` / `cannot_determine`.
- [ ] Preprints/journal versions and duplicate DOIs counted once.

## 4. Reliability & Exception Handling (10 pts)
- [ ] Mode stated explicitly (`offline_corpus` vs `hybrid_live`).
- [ ] Exceptions mapped honestly (`empty_search`, `tool_error`, `rate_limit`, `pdf_parse_error`, `permission_denied`, `abstract_only`, `duplicate_version`, `conflicting_sources`, `insufficient_evidence`, `cutoff_mismatch`).
- [ ] `status` matches reality: `complete` (all steps ran; thin evidence recorded in `uncertainty`), `partial` (skipped step, unreadable source, or unresolved error), `cannot_determine` (corpus cannot answer the core question).

## 5. Reusability & Ecosystem (10 pts)
- [ ] All deliverables are script-generated (no hand-edits to `/app/output/`).
- [ ] `tool_log.json`, `verification.json`, `screening_log.csv`, `search_coverage.csv`, `outcome_review.csv`, `evidence_matrix.csv/json`, and `claim_ledger.json` are complete and UTF-8 clean.
