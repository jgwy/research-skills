# Portable research collections

Begin with SKILL.md. Use the [portable register workflow](docs/PORTABLE.md) for governed source editions and citation migration. It emits a searchable folder and the matching ZIP from an identical file list. Follow [the general workflow](docs/COLLECTION.md) for inherited file identities and document extraction. The following notes apply to that longer route.

# research-library-manager (科研资料库与文件管理)

Agent Skill + stdlib Python kit (`libkit 1.1.0`) that lets an agent organize a research file library into an agreed directory tree with a metadata manifest, content-based duplicate/version chains, index recovery, an operations log, a verify/replay/rollback script and a checksummed archive package. Mode: `organize`.

## Install / requirements
- Python >= 3.8, standard library only. Optional and auto-detected: PyMuPDF (`fitz`) for PDF text, annotations and
  page labels (fallback: poppler `pdftotext`/`pdfinfo`), `tesseract` (eng+chi_sim) for scanned pages,
  `pdftoppm` for rendering. Without them the kit still runs and reports what it could not read.
- No network access is used.

## Usage
```
python3 scripts/lib_open.py --mode organize [--input /input]   # scan, digest, template, fallback result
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
| `REPORT.md` | status, how to verify, first paragraph diffs between versions, metadata-table comparison, index references that resolve, organized tree |
| `manifest.csv` | one row per input file: sha256, size, permissions, role, version, target path, metadata, field sources, status |
| `ops_log.csv` | every operation with source/target sha256 and status |
| `replay.py` | `verify` (hash sources and copies), `replay --root DIR` (redo every copy), `rollback`; reads the two CSV files |
| `evidence.csv` | only when the evidence rows do not fit result.json |
| `library/` | the organized copies in the agreed layout (withheld / unreadable files are not copied) |
| `archive/` | `<case_id>_archive.zip` (library + manifest + chains + log + SHA256SUMS) and `archive_info.json` (retention, access scope, provenance, verification) |
| `index_crosswalk.csv`, `<index>.repaired.json` | every old index / metadata reference -> delivered path or recovery action; a repaired copy of each JSON index |
| `SHA256SUMS.txt` | `cd /app/output && sha256sum -c SHA256SUMS.txt` checks every delivered copy |

Each fact is written in one place; result.json rows point to each other by id (F.. files, D.. works, E.. evidence).
The agent plan and full kit tables stay in the run workspace (`/app/work`); the organized copies and the archive are
delivered in `/app/output`. Background or detached processes are never started: every script runs in the foreground.

## Method
Content sha256 for exact duplicates; 5-character shingle Jaccard on normalized text for re-exports and versions; file
name stems only as a weak hint; paragraph-level diffs for version differences; metadata joined from tables by file
name, DOI or title with per-field provenance and cross-source conflict detection; BM25 (CJK bigrams) over
page/paragraph chunks with section headings; quote verification by normalized substring match (fuzzy match only when
all numbers agree).

## Limits
- Semantic decisions (categories, version roles when notes are silent, answers) are the agent's, recorded with their
  basis; the scripts verify and record them but cannot prove them right.
- OCR quality bounds what scanned pages can support. Handwriting is not read reliably.
- Copy-only: sources in `/input` are never modified; "moves" are expressed as copies + rename map + rollback.

## Self-check
`python3 /app/output/replay.py verify`; the status line of `REPORT.md`; `exceptions` in result.json is empty
only when nothing was skipped.

Maintainer notes: version libkit 1.1.0; report issues with the case's `case_id` and `ops_log.csv`.

## Portable index handoff

The organizer resolves index entries against the referencing directory and the inventory root. It uses a unique basename when neither path exists and the entry supplies only a filename. Conflicting matches remain unresolved with candidate paths. A named directory that is absent generates a recovery item. Use a recorded source pointer or an owner's clarification to resolve it.

Open `index_crosswalk.csv` in the output directory or archive. Its `repaired_index` column identifies the rewritten JSON document, and `delivered_path` is relative to the archive root. Open the rewritten document from its own directory to follow its relative links. Repaired names are qualified by their source directories when they would collide. The output preserves the delivered source indexes separately from these derivative files.
