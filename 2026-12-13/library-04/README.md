# annotation-knowledge-base (阅读批注与知识沉淀)

Agent Skill + stdlib Python kit (`libkit 1.1.0`) that lets an agent extract highlights/comments/notes from PDFs, Word and text files with page anchors, merge them across duplicate versions, build structured, sourced notes with explained links and a retrieval index. Mode: `annotate`.

## Install / requirements
- Python >= 3.8, standard library only. Optional and auto-detected: PyMuPDF (`fitz`) for PDF text, annotations and
  page labels (fallback: poppler `pdftotext`/`pdfinfo`), `tesseract` (eng+chi_sim) for scanned pages,
  `pdftoppm` for rendering. Without them the kit still runs and reports what it could not read.
- No network access is used.

## Usage
```
python3 scripts/lib_open.py --mode annotate [--input /input]   # scan, digest, template, fallback result
python3 scripts/lib_find.py search "terms"                    # lookups (search, grep, show, page, file, diff, annots, plan)
# agent writes /app/work/plan.json from /app/work/plan.template.json
python3 scripts/lib_save.py                                  # verify, materialize, write products + result.json
python3 scripts/lib_find.py notes "query" [--tag T] [--doc D01] # search the saved notes (retrieval entry point)
```
Paths can be redirected for local use with `LIBKIT_INPUT`, `LIBKIT_WORK`, `LIBKIT_OUT`.

## Inputs
`/input/case.json` (any of `case_id`, `task_instruction`, `output_contract`, question/search lists, embedded documents)
plus any files/directories under `/input` (PDF, DOCX, XLSX, PPTX, TXT/MD/HTML, CSV/JSON metadata, BibTeX/RIS, ZIP).

## Outputs (`/app/output`)
| file | content |
|---|---|
| `result.json` | `case_id`, status, summary, every `output_contract` key, then the remaining blocks; checks; `omitted` (what is elsewhere or not delivered); about 15-32 KB |
| `REPORT.md` | status, how to verify, first paragraph diffs between versions, metadata-table comparison, index references that resolve |
| `manifest.csv` | one row per input file: sha256, size, permissions, role, version, metadata, field sources, status |
| `ops_log.csv` | every operation with source/target sha256 and status |
| `notes.md`, `notes_index.json` | structured notes with sources; search entry points (tag, document) and the retrieval self-check |
| `annotations.csv` | only when the annotation details do not fit result.json |
| `evidence.csv` | only when the evidence rows do not fit result.json |

Each fact is written in one place; result.json rows point to each other by id (F.. files, D.. works, E.. evidence, A.. annotations, N.. notes).
Full tables stay in the run workspace (`/app/work`); a file the case names (or an
archive / folder its `output_contract` requires) is delivered in full.

## Method
Content sha256 for exact duplicates; 5-character shingle Jaccard on normalized text for re-exports and versions; file
name stems only as a weak hint; paragraph-level diffs for version differences; marks on a non-current version are re-anchored in the canonical
version (carried_over / changed_wording / changed_numbers / changed_or_removed, with the nearest current passage);
retrieval self-check compares the notes an answer cites with a BM25 search over the notes (recall per question); metadata joined from tables by file
name, DOI or title with per-field provenance and cross-source conflict detection; BM25 (CJK bigrams) over
page/paragraph chunks with section headings; quote verification by normalized substring match (fuzzy match only when
all numbers agree).

## Limits
- Semantic decisions (categories, version roles when notes are silent, answers) are the agent's, recorded with their
  basis; the scripts verify and record them but cannot prove them right.
- OCR quality bounds what scanned pages can support. Handwriting is not read reliably.
- Copy-only: sources in `/input` are never modified; "moves" are expressed as copies + rename map + rollback.

## Self-check
Hash the sources against `manifest.csv` (command in `REPORT.md`); the status line of `REPORT.md`; `exceptions` in result.json is empty
only when nothing was skipped.

Maintainer notes: version libkit 1.1.0; report issues with the case's `case_id` and `ops_log.csv`.
