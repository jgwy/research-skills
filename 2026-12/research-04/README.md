# topic-novelty-feasibility-assessor 1.0.0

Research topic and novelty assessment: testable question, closest-work matrix, innovation verdicts, feasibility premises.

Part of the research-evidence-kit family (one shared, stdlib-only toolkit; this skill uses profile `novelty`).
The agent instructions are in `SKILL.md`; this file is for people who want to run, check or reuse it.

## What it is for

科研选题与创新性评估: a research question (or proposal) plus a fixed set of literature materials (full texts as PDF, HTML,
Markdown, DOCX or paragraph JSON; bibliographic record responses from Crossref, Europe PMC, CSV, BibTeX or RIS).
It adds: a falsifiable problem statement; a comparison matrix (task, method, data, metric, result, comparability with reason) of the sources that are really close; a verdict per claimed innovation against the closest work with verbatim-checked evidence, separating method, data, scenario transfer and conclusion revision; 'not covered in this corpus' instead of 'nobody has done it'; feasibility premises each marked sourced (evidence), case constraint (case.json key) or assumption, with risks; contrary evidence registered with how it was weighed.

Not for: close reading of a single paper, translation, language polishing, or fact-checking of metadata against
live databases (adjacent tasks). It does not search the web: the record responses in the input are the retrieval
results, and every statement is bounded by them.

## Usage

```bash
SK=/skills/weekly-skill            # or the folder that contains this README
python3 $SK/scripts/rk_prepare.py --profile novelty --input /input --work /app/work --out /app/output
python3 $SK/scripts/rk_find.py "regex|regex" --max 3          # search every source (logged)
python3 $SK/scripts/rk_find.py --show S3:p2.4                 # print one paragraph by anchor
python3 $SK/scripts/rk_find.py --plan                          # run every planned query; search_runs.json + coverage
# the agent (or a person) writes /app/work/screening.json, evidence.json, synthesis.json (templates in /app/work)
python3 $SK/scripts/rk_finalize.py --profile novelty        # verify + write deliverables; idempotent
```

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
7. Contract keys get the matching deliverable: a research-question key gets the question, its testable form, the
   claims to test and the executed queries; a related/prior-work key gets the comparison rows; a novelty key gets
   the per-claim verdicts; a feasibility key gets the decision, conditions and premises.
   result.json stays below 70 KB: redundant fields are dropped and long free text shortened first; quotes, ids,
   anchors, claims, conflicts and gaps are kept whole; the full text of every block is in the report and CSV files.
8. Profile `novelty`: required sections exist and are consistent (see SKILL.md step 5).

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

Version 1.0.0. Change log: 1.0.0 first release (profiles deep, review, sr, trend, novelty share one kit).
