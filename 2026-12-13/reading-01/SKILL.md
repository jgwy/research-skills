---
name: literature-document-parsing
description: "Required for every 文献文档解析 (scientific PDF parsing) case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Use for 文献文档解析 / scientific PDF parsing cases (/input/case.json + actual PDF, no text layer given): turns a paper PDF into a locator-keyed structure - reading order for 1-3 columns, title/authors/affiliations/abstract, heading levels, tables as cell grids (merged cells, cross-page), equations with numbers, captions, footnotes, references, header/footer removal, OCR for scans - then answers the case questions with page+block evidence."
---

# Literature document parsing (pdf-parse 1.6.0)

**Tables spanning pages.** For long tables, lookup by row key with `pa08_find.py grep "ROW" --role table`. Explicit continuations with the same header share a CSV; cite the returned row anchor (such as T2:r17) in answers and use the column header when reporting its unit. Blanks stay in their source column and row_sources in the structure gives the physical page, source row and available block. Treat grids with differing headers as separate until the source establishes a new mapping.

**Layout fidelity.** The layout reader checks recurring prose margins before choosing a two-column interpretation. For three-column papers inspect a sample around both gutters and verify that line identifiers progress down each column. A spanning heading cuts the page into bands. Keep the original page and block locators with the resulting text.

**Start here.** Read this whole file before any other tool call on the case, then follow its steps in order with the bundled scripts; do not hand-build the deliverables or write your own generator scripts.

You get a real PDF and a task (parse it and/or answer questions about it). The scripts do the parsing, pre-fill the
structure answers and find evidence candidates for each question; your job is to answer what the case asks with
verbatim evidence, review the flagged parse items, and finalize. **Budget: about 8-12 tool calls and <= 300 s.**
One long reasoning turn costs 60-170 s: keep turns short, do not re-derive what the tools computed.

SKILL_DIR = the directory of this file (normally `/skills/weekly-skill`). Never write inside it.

## Run recipe

1. **Prepare (1 bash call)**:
   `python3 /skills/weekly-skill/scripts/pa08_prepare.py --input /input --work /app/work --out /app/output`
   It inventories `/input` (sha256, declared files, missing files), parses every PDF (or scanned image), and **already
   writes a complete fallback deliverable** (`/app/output/result.json` with every output_contract key + case_id, status
   `partial`; `report.md`; `evidence_map.csv`; the parse in `/app/output/parsed/`: `<doc>.parsed.md` reading-order
   Markdown with `[pN-bMM]` anchors, `<doc>.structure.json`, `<doc>.blocks.csv`, `tables/<doc>_T<k>.csv`).
   The digest shows: the task, each detected question **with evidence candidates** (table grid, equation, section
   blocks, best paragraphs; full text in `/app/work/question_evidence.md`), layout per page, OCR pages, metadata,
   section outline, every table (size, method, warnings), figures, equations, references, coverage. If it prints
   `PREPARE STILL RUNNING` (long scan + OCR), run the same command with `--wait`.
2. **Look up only what the candidates do not settle (1-3 calls, batched)** with `scripts/pa08_find.py`:
   `cat /app/work/question_evidence.md; python3 /skills/weekly-skill/scripts/pa08_find.py table T2; ... show p4-b07`
   Other commands: `grep "REGEX" [--role R] [--page N]`, `section "Methods"`, `page 5`, `refs "Smith"`, `raw 5`
   (poppler text of a page: only to cross-check a table that has warnings), `ocr 3 X0 Y0 X1 Y1` (scans only). **Do not** open structure.json,
   result.json or the scripts' source, and do not write your own PDF/OCR code: everything you need is printed by
   these commands, and every extra call costs time.
3. **Write `/app/work/answers.json` in ONE write**: copy `/app/work/answers.template.json` (`cat` it in step 2) and
   - fill one entry per question/item the case asks (template has the detected ones; re-read the TASK line for items
     it missed, e.g. "list all tables"): `question` (case wording), `answer` (case language; numbers, symbols and
     units exactly as printed), `basis` (`directly_readable` | `reasonable_inference` | `not_reported` |
     `undeterminable` | `conflict`), `evidence`: `[{"block_id": "p4-b07" | "T2" | "Eq(3)" | "R12", "quote": "<= 30
     words copied verbatim from that block"}]`. For a table cell cite the table id and quote the cell exactly
     (e.g. `"31.40 ± 2.75"`) and the row label.
   - keep the `[parse]` entries (pre-filled from the parse with verified quotes: metadata, abstract, section hierarchy,
     each table, figures, equations, references, headers/footers/footnotes). Edit one only if the digest or a lookup
     shows it is wrong; delete none unless it is empty.
   - `table_fixes`: `[{"table": "T1", "cells": [[...], ...], "reason": "..."}]` only for a table whose grid you checked
     against `raw N` and found mis-assigned (finalize verifies every token exists on the page and writes
     `<table>.corrected.csv`). `corrections[]`: other parse errors (locator, issue, corrected value).
   - `uncertainties[]`: not reported, unreadable, conflicting, needs human review. `summary`: 2-4 sentences, case language.
4. **Finalize (1 call)**: `python3 /skills/weekly-skill/scripts/pa08_finalize.py --work /app/work --out /app/output`
   It verifies every quote against its block (re-points quotes found in another block), checks that numbers in each
   answer occur in its evidence, merges everything into `result.json` / `report.md` / `evidence_map.csv`, and sets the
   status. On `FAILED` or `UNANSWERED` lines fix `answers.json` with one small edit and rerun (at most 2 loops).
   It also prints `QA` lines (contract keys, columns per page, coverage, header/footer leaks, parse self-checks, tables,
   file list). A self-check `FLAG` (interleaved columns, unbalanced table cell, equation-number gap) is already
   recorded in `uncertainties`: if it touches an item you answer, check that item with `raw N`; otherwise leave it.
   **Never edit result.json, report.md or the parsed files by hand** - finalize rewrites them; record parse errors
   in `corrections` / `table_fixes`. **On `DONE`, stop immediately** with a 3-line summary: do not re-verify outputs.

Time guard: finalize as soon as answers.json is written - by ~300 s at the latest. A watchdog started by prepare
merges whatever exists at ~760 s if finalize never ran, but its result is weaker than yours.

If prepare crashes, read the PDF with `pdftotext -layout` page by page, still write `answers.json` with block_id set to
`page N` and run finalize; the fallback `result.json` from step 1 stays valid either way.

## Rules that decide correctness

- **Verbatim.** Quote and copy numbers, symbols, Greek letters, superscripts/subscripts and units exactly as the
  parse shows them (`^{...}` = superscript, `_{...}` = subscript in the `marked` text). Never normalise "±", "−",
  "×10^{-3}" or decimal commas. A value you computed (difference, mean) gets basis `reasonable_inference`.
- **Locators.** Every answer cites page + block/table/equation id; the finalizer turns them into
  `file p.N id bbox[x0,y0,x1,y1]` (PDF points, origin top-left).
- **Reading order.** Use the parse (column-aware) for quotes, not `raw` text: poppler output can interleave columns.
  A paragraph cut by a column/page break (or by a figure/table placed inside it) is one logical paragraph `Ln`:
  `show` prints `continues` / `continues in`, and parsed.md renders it once with all anchors. A quote that runs across
  the break cites `"block_id": "Ln"` (finalize locates both segments). Line-end hyphens are decided by the document's
  own vocabulary and wrapped URLs are restored from the PDF's link targets: quote the parse as shown.
- **Tables.** Cell attribution follows the grid; `header_rows` > 1 means a multi-level header (the Markdown joins
  levels with " / "); `spans` lists merged/spanning cells; `cross_page` marks a table continued on the next page.
  A table with warnings or `method` text-alignment: check the cells you cite against `raw N` before answering.
  A first-column group label that spans several sub-rows (e.g. one "Site" label over three sub-rows) is
  repeated in every sub-row and recorded as `rowspan` in `spans`: answer per sub-row, never merge sub-rows.
  `header_rows` 0 = the table has no header row (row 1 is data): never call row 1 a header or "column names".
- **Equations.** `linear` is a one-line rebuild from glyph positions: sums/products/integrals carry their limits
  (`∑_{k=1}^{n}`), accents stay on their letter (`x̂`), stacked fractions become `(num)/(den)`, and two numbered
  equations in one block are split (cite each as `Eq(n)`). Quote `linear` exactly for "what is equation (n)".
  Overbars drawn as lines (mean x̄) are restored as a combining macron on their letter; keep it when quoting.
  Finalize labels such a quote `matches_rebuilt_equation` (a parser rebuild, not verbatim text layer): present it as
  "rebuilt from glyph positions", never as a verbatim quote.
  Publisher math fonts without a Unicode map (PLOS/Aptara TeX_CM_*, MathPi, AdvP*, PI_chars) are decoded by the
  parser ('=' / '.' / '[' ']' / minus / Greek, brace systems as `{ row ; row`); a glyph it cannot decode is shown as
  U+FFFD: report it as unreadable in `uncertainties`, never guess it.
  Greek capitals that TeX math fonts leave unmapped (Copernicus prints Δ as "1") are restored by the parser. If the
  warning "'1' before a variable ... mis-mapped Greek capital" still appears, quote the form as printed, add an
  `uncertainties` item, and never reinterpret the glyph yourself (not "1/x", not a coefficient). Explain symbols
  only with the paper's own "where ..." sentence, cited; no meaning from outside knowledge. Equations with warnings
  (math-font glyph encoding, stacked layout) must be reported as "structure recovered, symbols to verify".
- **OCR pages** (scans): the parse already holds OCR text with per-line confidence and low-confidence words. Answer
  from it. Only if one specific word or number blocks an answer, re-OCR that region once:
  `pa08_find.py ocr PAGE X0 Y0 X1 Y1 --dpi 400` (bbox from `pa08_find.py page PAGE`). Never write your own OCR or
  image code, never call `read_image` (this model cannot see images), never try to "clean" the whole OCR text: list
  OCR errors you notice in `uncertainties` (type `ocr_error`, with the block id) instead of fixing them, and mark
  unreadable words as unreadable - do not guess them.
- **Not reported is an answer.** If the PDF does not contain it, say so (basis `not_reported`) and name what you
  checked (e.g. "grep 'keyword' found no match; sections listed in report.md"). Material conflicts -> `conflict`
  with both locators. Never use outside knowledge to fill gaps.
- **Status** (computed by finalize; do not override upward): internal states below map to the case enum (for example, `answered` -> `success`). `internal_status` retains the parser state; `answered` = parsed and every item answered with verified
  evidence; `partial` = some item unanswered/unverified or the parse is incomplete; `input_error` = a declared
  file is missing/unreadable/sha256 mismatch or the PDF is password-protected; `insufficient_evidence` = no readable
  text at all.

## Exception handling

| situation | what the tools do | what you write |
|---|---|---|
| scanned PDF / no text layer | OCR (tesseract eng+chi_sim, 300 dpi, autocontrast); per-line confidence | answers from OCR text with OCR caveat; unreadable = say so |
| garbled font encoding (cid / private-use glyphs) | page re-read by OCR, garble ratio reported | mention affected pages |
| password-protected PDF | status input_error, nothing parsed | explain; no guessed content |
| encrypted but openable | parsed; warning recorded | note it |
| two/three columns, full-width title/figures | gutter detection + band (XY-cut) ordering | nothing; cite blocks |
| table drawn as image | table listed with 0 cells and a warning | "table is an image; cells not extractable" |
| table continued on next page | merged, `cross_page: true`, both bboxes | cite both pages |
| low coverage page (< 95 %) | words missing vs pdftotext listed | usually figure-internal text; check with `raw N` if an answer depends on it |
| several PDFs | one parse per file; ids get `D1:`/`D2:` prefixes in answers | cite with prefix |

## Files

- `scripts/pa08_prepare.py` - step 1 driver (inventory, parse, fallback deliverable, digest)
- `scripts/pa08_find.py` - lookups: grep / show / table / page / section / refs / raw
- `scripts/pa08_finalize.py` - verification, status, result.json / report.md / evidence_map.csv
- `scripts/docparse.py` - standalone parser: `python3 scripts/docparse.py paper.pdf --out-dir DIR --work DIR [--ocr auto|force|off] [--pages 1-5]`
- `scripts/pdflines.py` - text-layer backends (PyMuPDF, pdfplumber, poppler) + OCR, sub/superscript and symbol-font mapping
- `scripts/layout.py` - header/footer, columns, reading order, blocks, headings, equation zones
- `scripts/docroles.py` - title/authors/affiliations/abstract/keywords, heading levels, section tree, references
- `scripts/logical.py` - logical reading layer: paragraph continuations across breaks, vocabulary de-hyphenation, URL repair from link targets
- `scripts/selftest.py` - known-truth synthetic paper (2 columns, table, equation, footnote, references, OCR copy): 16 checks
- `scripts/tables.py` - caption-anchored table regions, ruled and alignment grids, Markdown/HTML export
- `docs/USAGE.md` - inputs, outputs and every field; `docs/METHOD.md` - algorithms, validation, limits
- `examples/README.md` - minimal synthetic example (input, commands, illustrative output)

Change log: see `docs/REVISION.md`.
