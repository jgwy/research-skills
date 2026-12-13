# library-kb-qa (科研知识库问答)

Agent Skill + stdlib Python kit (`libkit 1.0.0`) that lets an agent answer questions from a research file library with claim-level citations (source file, locator, verbatim quote), version conflicts and graded uncertainty. Mode: `qa`.

## Install / requirements
- Python >= 3.9, standard library only. Optional and auto-detected: PyMuPDF (`fitz`) for PDF text, annotations and
  page labels (fallback: poppler `pdftotext`/`pdfinfo`), `tesseract` (eng+chi_sim) for scanned pages,
  `pdftoppm` for rendering. Without them the kit still runs and reports what it could not read.
- No network access is used.

## Usage
```
python3 scripts/lib_open.py --mode qa [--input /input]   # scan, digest, template, fallback result
python3 scripts/lib_find.py search "terms"                    # lookups (search, grep, show, page, file, diff, annots, plan)
# agent writes /app/work/plan.json from /app/work/plan.template.json
python3 scripts/lib_save.py                                  # verify, materialize, write products + result.json
```
Paths can be redirected for local use with `LIBKIT_INPUT`, `LIBKIT_WORK`, `LIBKIT_OUT`.

## Inputs
`/input/case.json` (any of `case_id`, `task_instruction`, `output_contract`, question/search lists, embedded documents)
plus any files/directories under `/input` (PDF, DOCX, XLSX, PPTX, TXT/MD/HTML, CSV/JSON metadata, BibTeX/RIS, ZIP).

## Outputs (`/app/output`)
| file | content |
|---|---|
| `result.json` | `case_id`, status, summary, every `output_contract` key, then the remaining blocks; checks; `omitted` (what is elsewhere or not delivered); about 12-20 KB |
| `REPORT.md` | status, how to verify, first paragraph diffs between versions, metadata-table comparison, index references that resolve |
| `manifest.csv` | one row per input file: sha256, size, permissions, role, version, metadata, field sources, status |
| `ops_log.csv` | every operation with source/target sha256 and status |
| `evidence.csv` | only when the evidence rows do not fit result.json |
| `evidence-ledger/` | optional, only when `/app/work/offline.json` exists: `passages.sqlite` (passage index of the permitted sources) and `analysis.json` (ranked passages per question) built by lib_save; restricted files never enter it |

Each fact is written in one place; result.json rows point to each other by id (F.. files, D.. works, E.. evidence).
Full tables stay in the run workspace (`/app/work`); a file the case names (or an
archive / folder its `output_contract` requires) is delivered in full.

## Method
Content sha256 for exact duplicates; 5-character shingle Jaccard on normalized text for re-exports and versions; file
name stems only as a weak hint; paragraph-level diffs for version differences; metadata joined from tables by file
name, DOI or title with per-field provenance and cross-source conflict detection; BM25 (CJK bigrams) over
page/paragraph chunks with section headings; quote verification by normalized substring match (fuzzy match only when
all numbers agree).

## Limits
- Access-restricted files (plan role `withheld`, or a confidential/embargo marking in the path or first line) are
  cited by file and sha256 only: their sentences are replaced by `[restricted content not reproduced]` in every
  delivered text file.
- Semantic decisions (categories, version roles when notes are silent, answers) are the agent's, recorded with their
  basis; the scripts verify and record them but cannot prove them right.
- OCR quality bounds what scanned pages can support. Handwriting is not read reliably.
- Read-only: in qa mode sources in `/input` are hashed and catalogued, never copied, renamed or moved.

## Self-check
Hash the sources against `manifest.csv` (command in `REPORT.md`); the status line of `REPORT.md`; `exceptions` in result.json is empty
only when nothing was skipped.

Maintainer notes: version libkit 1.0.0; report issues with the case's `case_id` and `ops_log.csv`.

For questions comparing precise reported quantities, read [quantity fields, units and edition binding](docs/QUANTITIES.md). The same calculation can be inspected independently and performed again as part of the regular answer save.
