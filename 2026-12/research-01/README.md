# deep-research-evidence-kit 1.0.1

Deep research agent: decomposition, search plan, logged tool steps, evidence-linked synthesis.

Part of the research-evidence-kit family (one shared, stdlib-only toolkit; this skill uses profile `deep`).
The agent instructions are in `SKILL.md`; this file is for people who want to run, check or reuse it.

## What it is for

深度研究 Agent: a research question (or proposal) plus a fixed set of literature materials (full texts as PDF, HTML,
Markdown, DOCX or paragraph JSON; bibliographic record responses from Crossref, Europe PMC, CSV, BibTeX or RIS).
It adds: a decomposition tree in which each sub-question names its facets, dependencies, search order, scope and stop rule; logged search and parsing steps (tool_log.json with parameters and hit counts); a verbatim-checked evidence table (a script rejects quotes that are not in the cited paragraph or come from another source); conclusions linked one-to-one to evidence rows; conflicts detected from opposite directions on the same outcome; gaps backed by re-run absence searches; version/duplicate records counted once; status and limits stated.

Not for: close reading of a single paper, translation, language polishing, or fact-checking of metadata against
live databases (adjacent tasks). It does not search the web: the record responses in the input are the retrieval
results, and every statement is bounded by them.

## Usage

```bash
SK=/skills/weekly-skill            # or the folder that contains this README
python3 $SK/scripts/rk_prepare.py --profile deep --input /input --work /app/work --out /app/output
python3 $SK/scripts/rk_find.py "regex|regex" --max 3          # search every source (logged)
python3 $SK/scripts/rk_find.py --show S3:p2.4                 # print one paragraph by anchor
python3 $SK/scripts/rk_find.py --plan                          # run every planned query; search_runs.json + coverage
# the agent (or a person) writes /app/work/screening.json, evidence.json, synthesis.json (templates in /app/work)
python3 $SK/scripts/rk_finalize.py --profile deep        # verify + write deliverables; idempotent
# cutoff-aware evidence chains (SKILL.md step 8): fill /app/work/offline.json (shape: templates/offline.json), then
python3 $SK/scripts/offline.py /app/work/offline.json /app/output/evidence-ledger   # writes analysis.json
# carry its findings into synthesis.json (uncertainty / exceptions / human_review), then the last run:
python3 $SK/scripts/rk_finalize.py --profile deep --render
```

Nothing in /app/output is edited by hand: result.json and the reports come from rk_finalize.py, the ledger from
offline.py; changes go into the work files and the script is re-run.

Requirements: Python 3.8+ (stdlib only). Optional: PyMuPDF (better PDF blocks), poppler `pdftotext` (fallback),
tesseract (OCR for scanned PDFs), pandoc (HTML report). Every optional tool has a fallback; nothing needs network.

## Input contract

- `/input/case.json`: any shape. Read keys: `case_id`, the question/proposal, protocol (criteria with ids),
  constraints, material lists (`id` + `path`), `output_contract` (dict or list of keys). Everything else is shown
  to the agent compactly in `case_brief.md`.
- Other files under `/input` are classified by content: record sets (Crossref `message.items`, Europe PMC
  `resultList.result`, arXiv API / OpenAlex / Semantic Scholar style lists (arXiv id, `summary` or inverted-index
  abstracts), JSON lists with title + DOI/year, CSV with a title column, BibTeX, RIS) or documents.
- Source ids: the case's own id for a file when it gives one, else the file stem. Record ids: the case's id, else
  R1..Rn. Anchors: the source's own paragraph ids, PDF `p<page>.<block>`, text `L<line>`, record abstract `ABS`.

## Outputs (`/app/output`)

| file | content |
|---|---|
| `result.json` | `case_id`, `status`, `status_reason`, `summary`, every `output_contract` key (mapped to the matching section), the remaining sections, `verification` counts |
| `report.md`, `report.html` | readable product: plan/criteria, screening, profile sections, conclusions with locators, conflicts, gaps with absence checks, uncertainty, per-source matrix, evidence rows, re-run notes |
| `evidence_matrix.csv` | one row per evidence item: id, source, anchor, field, value, direction, strength, verified, quote |
| `screening_log.csv` | one row per record/source decision: stages, criterion, reason |
| `verification.json` | every check result, anchor repairs, absence searches, error/warning list |
| `tool_log.json` | every kit call with parameters and a result summary (re-run record) |
| `evidence-ledger/analysis.json` | cutoff-aware ledger from `offline.py`: per claim its citations with role (supports / disputes / context), located or not in the version available at the cutoff, revision reviews for superseded versions, a claim status (located support, located counterevidence, mixed, unresolved), independent supporting works, and the version log (selected, superseded, after cutoff, undated, withheld, withdrawn) |
| `search_coverage.csv` | each planned query run by `rk_find.py --plan`: scope, paragraph hits per source, top anchors (the coverage matrix in the report) |

## Method (what the scripts check)

1. Anchoring: each quote must be a verbatim (normalised) substring of the cited paragraph; a quote found in another
   paragraph of the same source repairs the anchor (logged); a quote found only in another source is an
   attribution error; numbers in a value must occur in the paragraph.
2. Claims: fact claims need at least one verified row; inferences name their premise rows; strengths come from a
   fixed vocabulary (established, suggestive, contested, insufficient).
3. Screening: every record and source has a decision with a criterion id and reason; excluded sources are not used
   as support; duplicate/version records are flagged from DOI, PMID, title similarity, Crossref relations and text
   overlap.
4. Conflicts: rows with opposite `direction` on the same outcome must appear in a conflict entry with both sides.
5. Gaps: each gap's `searched` regex is re-run over every source; hits must be explained, so a gap rests on an
   absence search rather than a retrieval miss.
6. Search plan: `rk_find.py --plan` executes each planned query over its declared scope and stores hits per source
   (`search_runs.json`); finalize warns on a plan that was never executed and on queries with no hit, and adds the
   coverage matrix. Screening: an include that cites an exclusion id (or an exclude citing only inclusion ids) is flagged.
7. result.json stays below 40 KB: redundant fields are dropped and long free text shortened first; quotes, ids,
   anchors, claims, conflicts and gaps are kept whole; the full text of every block is in the report and CSV files.
8. Profile `deep`: required sections exist and are consistent (see SKILL.md step 5).
9. Cutoff-aware evidence chains (`offline.py`, `sources.py`, `timeline.py`): reads only sources marked
   `access: allowed` (parsed units via `rk_source`, or a UTF-8 file via `path` relative to offline.json with line
   ids `L<n>`); groups versions by the declared `work`, selects the latest version dated on or before the cutoff
   (ties are flagged as ambiguous, withdrawn versions are not selected); checks that each citation's quote occurs at
   its locator in the selected version; for a quote cited from a superseded version it lists the matching
   locators in the current version for review.

## Exceptions handled

Missing case.json keys (generic fallbacks), unreadable or scanned PDFs (pdftotext, then OCR; else recorded as
parse failure), records without full text (abstract-only evidence or `not_retrievable`), duplicates and
preprint/journal versions, missing years, off-topic sources (flagged by topic-term counts), empty searches (logged),
invalid JSON written by the agent (reported with the file name), verification errors (status becomes `partial`
with the reason).

## Self-check

Run `rk_finalize.py` until it prints `errors 0`; open `report.md`; spot-check three evidence rows against the
source paragraphs (`rk_find.py --show SID:anchor`).

## Limits

Coverage is the supplied corpus only, so absence statements are corpus statements. Quote verification proves
that the text exists, not that it supports the claim; claim-level support is still the agent's judgement and is
listed for human review. Year counts on small corpora describe the corpus, not the field.

## Example

`examples/minimal/` holds a synthetic two-source example (invented content, labelled EXAMPLE) with the input shape
and an excerpt of the output shape. It is illustrative only.

## Maintenance

Version 1.0.1. Change log: 1.0.1 the cutoff-aware evidence-chain step is part of the documented steps (its
findings go into synthesis.json, never hand-edited into result.json) and the unused library-inventory input path was
removed from sources.py; 1.0.0 first release (profiles deep, review, sr, trend, novelty share one kit).
