# research-trend-evolution-kit 1.1.0

Research frontier and trend analysis: dated counts, theme evolution, representative works, evidenced gaps.

Part of the research-evidence-kit family (one shared, stdlib-only toolkit; this skill uses profile `trend`).
The agent instructions are in `SKILL.md`; this file is for people who want to run, check or reuse it.

## What it is for

研究前沿与趋势分析: a research question (or proposal) plus a fixed set of literature materials (full texts as PDF, HTML,
Markdown, DOCX or paragraph JSON; bibliographic record responses from Crossref, Europe PMC, CSV, BibTeX or RIS).
It adds: year counts computed from record metadata, not estimated (one count per study: preprint/journal versions merged; date basis and missing years stated; small corpora flagged as corpus description, not field trend); every source assigned to themes with the words that justify it; stages whose drivers and representative works are tied to evidence rows, with a selection criterion per representative work (first method, turning point, most complete) instead of citation counts alone; evolution events with when and why; gaps confirmed by re-run absence searches instead of 'not retrieved'.

Not for: close reading of a single paper, translation, language polishing, or fact-checking of metadata against
live databases (adjacent tasks). It does not search the web: the record responses in the input are the retrieval
results, and every statement is bounded by them.

## Usage

```bash
SK=/skills/weekly-skill            # or the folder that contains this README
python3 $SK/scripts/rk_prepare.py --profile trend --input /input --work /app/work --out /app/output
python3 $SK/scripts/rk_find.py "regex|regex" --max 3          # search every source (logged)
python3 $SK/scripts/rk_find.py --show <SID>:<anchor>                 # print one paragraph by anchor
# the agent (or a person) writes /app/work/screening.json, evidence.json, synthesis.json (templates in /app/work)
python3 $SK/scripts/rk_finalize.py --profile trend        # verify + write deliverables; idempotent
```

Requirements: Python 3.8+ (stdlib only). Optional: PyMuPDF (better PDF blocks), poppler `pdftotext` (fallback),
tesseract (OCR for scanned PDFs). Every optional tool has a fallback; nothing needs network.

## Input contract

- `/input/case.json`: any shape. Read keys: `case_id`, the question/proposal, protocol (criteria with ids),
  constraints, material lists (`id` + `path`), `output_contract` (dict or list of keys). Everything else is shown
  to the agent compactly in `case_brief.md`.
- Other files under `/input` are classified by content: record sets (Crossref `message.items`, Europe PMC
  `resultList.result`, JSON lists with title + DOI/year, CSV with a title column, BibTeX, RIS) or documents.
- Source ids: the case's own id for a file when it gives one, else the file stem. Record ids: the case's id, else
  R1..Rn. Anchors: the source's own paragraph ids, PDF `p<page>.<block>`, text `L<line>`, record abstract `ABS`.

## Outputs (`/app/output`)

| file | content |
|---|---|
| `result.json` | `case_id`, `status`, `status_reason`, `summary`, every `output_contract` key (mapped to one block), the remaining blocks, `verification` counts, `omitted`; about 12-20 KB |
| `report.md` | year x theme table, absence searches, check messages, kit calls, re-run notes |
| `sources.csv` | one row per source/record: title, year, DOI, parse status, themes with their basis, evidence ids, screening decision with criterion and reason |
| `year_counts.csv` | studies per year, cumulative, per theme |
| `year_counts_sensitivity.csv` | the same studies counted by record year (versions merged), online-first date, earliest version (preprint) and per record (versions not merged) |
| `window_themes.csv` | per time window (case/synthesis `windows`, else stage periods, else 3-year bins): studies, studies per year, theme counts and shares, ids |
| `evidence_matrix.csv` | only when the comparison fields (or the evidence rows) do not fit result.json |

Each fact is written in one place: claims, stages, gaps and decisions cite E ids; an evidence row holds source, paragraph
anchor, verbatim quote, field and value. A part that does not fit moves whole to another file and is listed in `omitted`.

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
6. Profile `trend`: required sections exist and are consistent (see SKILL.md step 5).

## Exceptions handled

Missing case.json keys (generic fallbacks), unreadable or scanned PDFs (pdftotext, then OCR; else recorded as
parse failure), records without full text (abstract-only evidence or `not_retrievable`), duplicates and
preprint/journal versions, missing years, off-topic sources (flagged by topic-term counts), empty searches (logged),
invalid JSON written by the agent (reported with the file name), verification errors (status becomes `partial`
with the reason).

## Self-check

Run `rk_finalize.py` until it prints `errors 0`; open `result.json` and `report.md`; spot-check three evidence rows against the
source paragraphs (`rk_find.py --show SID:anchor`).

## Limits

Coverage is the supplied corpus only, so absence statements are corpus statements. Quote verification proves
that the text exists, not that it supports the claim; claim-level support is still the agent's judgement and is
listed for human review. Year counts on small corpora describe the corpus, not the field.

## Example

`examples/minimal/` holds a synthetic two-source example (invented content, labelled EXAMPLE) with the input shape
and an excerpt of the output shape. It is not a formal case and not a case result.

## Maintenance

Version 1.1.0. Change log: 1.1.0 adds date-basis sensitivity counts (online-first, earliest version, per record) and time-window theme shares; 1.0.0 first release (profiles deep, review, sr, trend, novelty share one kit).
