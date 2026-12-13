# systematic-review-protocol-kit 1.1.1

Systematic review: search strings, criteria, two-round screening, quality appraisal, traceable synthesis.

Part of the research-evidence-kit family (one shared, stdlib-only toolkit; this skill uses profile `sr`).
The agent instructions are in `SKILL.md`; this file is for people who want to run, check or reuse it.

## What it is for

系统性文献综述: a research question (or proposal) plus a fixed set of literature materials (full texts as PDF, HTML,
Markdown, DOCX or paragraph JSON; bibliographic record responses from Crossref, Europe PMC, CSV, BibTeX or RIS).
It adds: the question turned into structured search elements and an executable boolean string per named database (fields, synonyms, limits, intent, marked as not executed live when the records were supplied); criteria ids kept verbatim and applied in two rounds with a criterion + reason per exclusion; flow counts computed by the kit from the decisions; quality appraisal per included study with domain judgements anchored to quotes and an explicit effect on the synthesis; a verbatim-checked evidence table; conclusions graded by strength; conflicts and absence-checked gaps.

Not for: close reading of a single paper, translation, language polishing, or fact-checking of metadata against
live databases (adjacent tasks). It does not search the web: the record responses in the input are the retrieval
results, and every statement is bounded by them.

## Small registered reviews

For a finite CSV or TSV and labelled text, the worked draft in SKILL.md replaces the longer sequence below. Save the decisions as UTF-8 JSON and run

```sh
python3 scripts/review_rows.py review.json --input ./materials --out ./review
```

Use new output directories. The program copies local excerpts into result.json and writes the same study decisions to Markdown and CSV. It uses source line numbers in the register and preserves native text labels. A duplicate text label needs a unique line locator. Disagreements about common samples and the interpretation of a reported bound require a reader. The paper and unit counts reflect the supplied work and unit IDs. For papers containing several partially overlapping datasets use the observation ledger and a separate synthesis.

## Full workflow

```bash
SK=/skills/weekly-skill            # or the folder that contains this README
python3 $SK/scripts/rk_prepare.py --profile sr --input /input --work /app/work --out /app/output
python3 $SK/scripts/rk_find.py "regex|regex" --max 3          # search every source (logged)
python3 $SK/scripts/rk_find.py --show S3:p2.4                 # print one paragraph by anchor
python3 $SK/scripts/rk_find.py --plan                          # run every planned query; search_runs.json + coverage
# the agent (or a person) writes /app/work/screening.json, evidence.json, synthesis.json (templates in /app/work)
python3 $SK/scripts/rk_live.py                         # optional: run each search string once against public APIs (recorded); no request when the case forbids live search
python3 $SK/scripts/rk_finalize.py --profile sr        # verify + write deliverables; idempotent
```

Requirements: Python 3.8+ (stdlib only). Network is optional and used only by `rk_live.py`, never when the case forbids live/network search. Optional: PyMuPDF (better PDF blocks), poppler `pdftotext` (fallback),
tesseract (OCR for scanned PDFs), pandoc (HTML report). Every optional tool has a fallback; only rk_live.py uses the network and it records an outage instead of failing.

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
| `screening_log.csv` columns | stage 1 + reason, final decision, clause ids, screener 1 (agent), screener 2 (fixed rule), agreement, criteria version |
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
6. Search plan: `rk_find.py --plan` executes each planned query (`search_plan.json`) over its declared scope and
   stores hits per source (`search_runs.json`); finalize warns on queries with no hit and adds the coverage matrix.
   Screening: an include that cites an exclusion id (or an exclude citing only inclusion ids) is flagged.
7. result.json stays below 40 KB: redundant fields are dropped and long free text shortened first; quotes, ids,
   anchors, claims, conflicts and gaps are kept whole; the full text of every block is in the report and CSV files.
8. Profile `sr`: required sections exist and are consistent (see SKILL.md step 5).
9. Protocol registration: `rk_prepare.py` freezes the case's criteria (ids, text, year window, sha256) in
   `protocol_registration.json` before any decision; finalize diffs the criteria used in screening against it and
   warns on dropped or reworded clauses (criteria cannot be relaxed silently).
10. Second screener: fixed metadata rules (retraction notice, publication year outside the protocol window, no full
    text, version groups, off-topic flag) re-screen every record; each disagreement with the agent's decision is
    listed for human adjudication, with the agreement rate.
11. Search-string test: `rk_query.py` parses each string (AND/OR/NOT, phrases, wildcards, field tags of PubMed,
    Scopus, Web of Science, Europe PMC, arXiv, OpenAlex; limit clauses treated as met) and runs it over the supplied
    records' title + abstract; it reports matches per string and which included records no string retrieves.
12. Live execution (`rk_live.py`, optional): each string is sent once to the database's public API (Europe PMC,
    PubMed, arXiv, OpenAlex, Crossref, DBLP, Semantic Scholar) with URL, time, HTTP status, hit count and how many
    supplied records appear in the first page. Timeouts, blocked APIs and missing network are recorded as such.
    Case gate: before any request it scans the case's instruction fields (and /input/task.md) for phrases that forbid
    live, web, network or external search (English and Chinese, e.g. "do not search online", "no network", "不得联网",
    or "only the supplied records" in a sentence about searching); on a match it sends nothing and records every
    string as `not_run: the case forbids live search (<phrase>)`, and the search record says so.
    Live results are a reproducibility record, never evidence.
13. Quality scales (`templates/quality_scales.md`): four design-specific scales (primary experimental, computational,
    review, observational/modelling) with 0/1/2 anchors per domain; finalize computes points, percent and grade
    (high >= 75 %, moderate 50-74 %, low < 50 %) and checks the stated overall grade; only high/moderate studies can
    support an `established` claim.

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

Version 1.1.1. Change log: 1.1.1 rk_live.py honours a case that forbids live/network search (no request, reason
recorded); neutral example date window in the finalize hint; example timestamp replaced by a placeholder; 1.1.0 protocol registration + diff, rule-based second screener, search-string test and
optional live execution, scored quality scales, real title/abstract round and multi-clause include checks,
split criteria/screening contract keys, explicit flow arithmetic; 1.0.0 first release (profiles deep, review, sr,
trend, novelty share one kit).
