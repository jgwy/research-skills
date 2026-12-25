# deep-research-evidence-kit 3.1.1

Structured, auditable, dual-mode Skill for deep research and multi-source literature evidence synthesis. Stdlib-only Python 3.8+ (optional PyMuPDF / poppler / tesseract / pandoc / matplotlib / LibreOffice with graceful fallbacks).

## Purpose & Scope

Given a research question (or editorial/evaluation task) and a collection of literature materials (PDF, HTML/MathML, Markdown, TXT, DOCX, JSON, CSV, BibTeX, RIS), the kit guides an agent to:

1. Decompose the question into independently searchable sub-questions with explicit facets, dependencies, scopes, and stop rules.
2. Screen records and sources transparently against coded inclusion/exclusion criteria (`IC`/`EC`/`EC-DUP`), merging duplicate DOIs, arXiv IDs, preprint/journal pairs, and overlapping full texts.
3. Run planned searches in one logged batch (`rk_find.py --plan`) that surfaces numeric/table/caption leads across the corpus and generates `search_coverage.csv`.
4. Perform derived arithmetic, uncertainty propagation, z-scores, asymmetric intervals, and unit conversions deterministically via `rk_calc.py` with explicit assumptions and operand evidence IDs.
5. Produce a verbatim-verified, sign-preserving claim-evidence ledger (`claim_ledger.json`, `evidence_matrix.csv/json`) guarded against fabricated DOIs/arXiv IDs (`fabrication_guard`), overclaiming (`overclaim_guard`), and uncited table evidence contradicting broad claims (`outcome_review.csv`).
6. Handle conflicting evidence side by side, back research gaps with re-run absence searches, state honest boundaries (`cannot_determine`), and follow a structured exception playbook across offline and live-retrieval modes.

Out of scope: single-paper line-by-line translation, copy-editing, or ungrounded web speculation.

## Quickstart

```bash
SK=/skills/weekly-skill   # or path to this folder
# 1. Index corpus, detect duplicate/version pairs, build all_digests.md & draft result.json
python3 $SK/scripts/rk_prepare.py --profile deep --input /input --work /app/work --out /app/output

# 2. Read table/revision index and compact digest bundle (separate calls so neither truncates)
cat /app/work/table_index.md
cat /app/work/all_digests.md

# 3. After writing screening.json and search_plan.json, execute all queries once
python3 $SK/scripts/rk_find.py --plan --work /app/work

# 4. Inspect full paragraphs or table headers as needed
python3 $SK/scripts/rk_find.py --show S1:p2.4,S3:L12 --work /app/work

# 5. Deterministic calculations (optional but recommended for derived numbers)
python3 $SK/scripts/rk_calc.py /app/work/calc_spec.json --work /app/work

# 6. After writing evidence.json and synthesis.json, verify & emit all deliverables
python3 $SK/scripts/rk_finalize.py --profile deep --work /app/work --out /app/output

# 7. Optional cutoff-aware version ledger (for dated revisions/corrections)
python3 $SK/scripts/offline.py /app/work/offline.json /app/output/evidence-ledger

# 8. Optional visual previews (evidence_map.png + report.pdf/PNG when tools exist)
python3 $SK/scripts/rk_finalize.py --profile deep --work /app/work --out /app/output --render
```

Never edit files in `/app/output/` directly. Modify `/app/work/*.json` and re-run `rk_finalize.py`.

## Dual-Mode Execution

- **`offline_corpus` (default)**: Closed corpus under `/input`. No external network calls, no fabricated citations or simulated live searches. Missing full texts become `abstract_only` or `not_retrievable`.
- **`hybrid_live`**: Activated only when the task explicitly authorizes or provides live search/API tools. Queries, timestamps, hit counts, and HTTP errors are logged to `/app/work/live_retrieval_log.json`, fetched excerpts are stored in `/app/work/fetched/`, and any 429/timeout/network failure degrades cleanly to `offline_corpus`.

## Requirements & Dependencies

- Required: Python 3.8+ standard library only.
- Optional (graceful fallback if missing): PyMuPDF (`fitz`) for PDF layout blocks; poppler `pdftotext`; `tesseract` OCR for scanned PDFs; `pandoc` for styled HTML; `matplotlib` for `evidence_map.png`; LibreOffice (`soffice`) + `pdftoppm` for `report.pdf` / `report_page1.png`.
- Network: not required in `offline_corpus` mode.
- Permissions: read-only access to `/input` and skill directory; write access to `/app/work` and `/app/output`.

## Input Contract

- `/input/case.json`: flexible schema; reads `case_id`/`id`, research question/proposal, criteria/protocol, constraints, material list, and `output_contract` (list or dict of required output keys).
- Documents under `/input`: `.pdf`, `.md`, `.txt`, `.tex`, `.html`/`.htm`/`.xml`, `.docx`, `.json`.
- Bibliographic records: Crossref (`message.items`), Europe PMC (`resultList.result`), arXiv/OpenAlex/Semantic Scholar JSON, generic record JSON lists, CSV (with `title` OR catalog columns `doi`/`url`/`path`/`year`), BibTeX (`.bib`), RIS (`.ris`).
- Anchors: native labels are preserved verbatim (e.g., `Field.17`, `P2`, `L3`, `ABS`, PDF `p<page>.<block>`).

## Output Artifacts (`/app/output/`)

| File | Description |
|---|---|
| `result.json` | `case_id`, `status`, `status_reason`, `summary`, **all `output_contract` keys preserved at top level**, `verification` summary, and `artifacts` list. |
| `report.md` / `report.html` | Readable synthesis with Executive Summary, Decomposition DAG, Coverage Matrix, Screening Flow, Verified Derived Calculations, Claim-Evidence Traceability Ledger (Facts / Inferences / Cannot-Determine), Side-by-Side Conflicts, Absence-Verified Gaps, Uncertainty/Exception Register, and Per-Source Matrix. |
| `claim_ledger.json` | Machine-readable claim-to-evidence ledger with `claim_id`, `label`, `strength`, `confidence_tier`, `contradiction_flag`, `conflict_ids`, `overclaim_warning`, and verified `evidence_links` (source, anchor, value, unit, direction, exact quote). |
| `evidence_matrix.csv` / `.json` | Row-level and source-level extraction matrix including `unit`, `verified`, and `contradiction_flag`. |
| `calculations.json` | Deterministic `rk_calc.py` outputs with formulas, operands, evidence IDs, units, and assumptions (when run). |
| `screening_log.csv` | Per-record and per-source eligibility decisions with stage, criterion ID, and rationale. |
| `search_coverage.csv` | Per-query paragraph hits across every scoped source and top anchors from `rk_find.py --plan`. |
| `outcome_review.csv` | Cross-source numeric/table lead audit checking broad assertions (`only`, `never`, `consistently`, etc.). |
| `verification.json` | Full audit record: quote checks, anchor repairs, `delivered_passages`, `fabrication_guard`, `overclaim_warnings`, absence searches, errors/warnings. |
| `tool_log.json` | Chronological log of every script invocation with arguments and summaries. |
| `evidence-ledger/analysis.json` | Optional cutoff-aware version selection ledger from `offline.py`. |

## Verification Guards

1. **Verbatim & attribution check**: quotes must occur in the cited source anchor (normalised whitespace/Unicode, preserving `+`/`-` signs; ordered `...` fragments allowed). Quotes from another source fail with `attribution`.
2. **Delivered passage check**: recursively validates `{source/record/source_id, anchor/pid, quote}` objects inside custom `output_contract` fields independently of internal extraction tables.
3. **Fabrication guard**: rejects any DOI or `arXiv:` identifier appearing in synthesis outputs that is absent from `/input`.
4. **Overclaim guard**: warns when definitive proof wording (`proves`, `definitely`, `conclusively`, `证明了`, `毫无疑问`) accompanies `suggestive`, `contested`, `insufficient`, or `uncertain` claims.
5. **Cross-source coverage review (`outcome_review.py`)**: surfaces uncited table/caption/numeric passages across the whole corpus for broad coverage claims.
6. **Absence verification**: re-runs each research gap's `searched` regex across all sources and requires `hits_explained` for any hits.
7. **Deterministic math (`rk_calc.py`)**: safe-AST evaluator (no `eval`), rejects non-finite results and division by zero, tracks operand IDs and assumptions.

## Exception Handling

| Exception | Kit Behavior |
|---|---|
| `empty_search` | Logged in `search_coverage.csv` and `tool_log.json`; widens or records as gap. |
| Invalid regex | `rk_find.py` falls back to literal escaped search and records note. |
| `pdf_parse_error` / scan | PyMuPDF -> `pdftotext` -> OCR fallback; empty results flagged in `exceptions`, never guessed. |
| `no_fulltext` (`abstract_only` / `metadata_only`) | Abstract indexed at anchor `ABS` (strength capped <= `moderate`); metadata-only marked `not_retrievable`. |
| `duplicate_version` | Detected across records AND full-text DOIs/arXiv IDs/text overlap; counted once in PRISMA flow. |
| `rate_limit` / `tool_error` / timeout | Mode B degrades gracefully to Mode A; recorded in `exceptions` and `uncertainty`. |
| `conflicting_sources` | Side-by-side table; opposite directions without a conflict entry trigger a warning. |
| `insufficient_evidence` | Explicit `cannot_determine` status/section rather than overclaiming. |
| `permission_denied` | Withheld material excluded from public quotes; recorded in `exceptions`. |

## Runnable Synthetic Example

`examples/minimal/` holds a self-contained **synthetic** 3-source example (two conflicting observations, one duplicate DOI, one abstract-only record, one missing metric):

```bash
python3 examples/minimal/run_example.py
```

It runs the complete pipeline (`rk_prepare -> rk_find --plan -> rk_calc -> rk_finalize`) in a temp directory and prints the verification summary. All names, numbers, and DOIs in `examples/minimal/` are invented placeholders.

## Limits & Maintenance

- In `offline_corpus` mode, coverage and absence claims apply strictly to the supplied corpus, never the entire literature.
- Verbatim checks confirm textual provenance and sign preservation; scientific comparability (study design, confounding, population equivalence) remains an analytical judgment documented for human review.
- Image-only tables without selectable text or OCR output may be missed and should be noted as limitations.
- **Version 3.1.1**: Added `templates/validator_rules.md` (single-turn compact reference listing every exact `rk_finalize.py`, `rk_calc.py`, `rk_find.py`, and `outcome_review.py` rule) and ordered Step 1 (`rk_prepare.py` first before reading individual source files) + Step 2 (parallel read of `table_index.md`, `all_digests.md`, and `validator_rules.md`).
- **Version 3.1.0**: Added round-robin `table_index.md` (`<=5.8 KB`) surfacing revision/errata/retraction notices, buried table/caption rows, and statistical lines omitted from truncated `all_digests.md` bundles on 9–10 paper corpora; raised `RESULT_CAP` from 40 KB to 65 KB to avoid compressing synthesis prose on large `output_contract` schemas; calibrated `grade_certainty` scope-limit regex to stop false downgrades on ordinary peer-reviewed scope clauses; preserved `v3`'s full read-search-calc-synthesize order, 6–25 word quotes, and zero-bloat artifact layout.
- **Version 3.0.0**: Added automatic GRADE-style certainty & downgrade scoring (`certainty_grade`, `downgrades`, `numeric_trace` in `claim_ledger.json`), `unit_mismatch` guard (`%` vs `pp`, `Wh/kg` vs `kWh/kg`, `uV/h` vs `mV/h`, `OR`/`RR` vs `RD`), `role='exclusion_reason'` provenance rows, verified `rk_calc.py` claim-number pool integration, Executive Verdict Scorecard & Competing-Hypothesis Sensitivity Table in `report.md`, and ultra-tight 6-step speed rules in `SKILL.md`.
- **Version 2.0.0**: Added `rk_calc.py`, `fabrication_guard`, `overclaim_guard`, `claim_ledger.json`, `evidence_matrix.json`, `all_digests.md` fast-path bundle, `source_catalog.json`, cross-source DOI/arXiv duplicate detection, catalog CSV parsing, normalized sign-preserving `delivered_passages`, dual-mode offline/live guidance, exception recovery matrix, `templates/rubric_checklist.md`, and runnable `examples/minimal/run_example.py`.
- **Version 1.1.0**: Added `delivered_passages`, `outcome_review.py` table/caption lead scanner, and preserved custom `contract` fields in `result.json`.
- **Version 1.0.1 / 1.0.0**: Core prepare/find/finalize pipeline and optional cutoff-aware `offline.py` ledger.
