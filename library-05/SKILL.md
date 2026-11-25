---
name: annotation-knowledge-base
description: "Required for every 阅读批注与知识沉淀 case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Research file library kit (annotate mode): extract highlights/comments/notes from PDFs, Word and text files with page anchors, merge them across duplicate versions, build structured, sourced notes with explained links and a retrieval index. Every item is traceable to file, sha256, page and verbatim text."
---

# 阅读批注与知识沉淀: library kit (annotate mode)

**Start here.** Read this whole file before any other tool call on the case, then follow the steps in order with the
bundled scripts. Do not write your own parsing/copy code, do not hand-build result.json, do not use subagents, do not
call web search or external APIs (use only `/input` materials unless the case explicitly provides an endpoint).
**Budget: 8-14 tool calls, finish by ~500 s.** Keep every reply short; never write everything in one long reply.

SKILL_DIR = the directory of this file (normally `/skills/weekly-skill`). Never write inside it or inside `/input`.
Run the commands exactly as written: **do not pipe them through `head`/`tail`** (their output is already bounded to
< 7 KB and the first lines matter most), and do not read the scripts' source code: everything you need is below.

## Run recipe

1. **Open (1 call):** `python3 /skills/weekly-skill/scripts/lib_open.py --mode annotate`
   It inventories each file found in `/input` (sha256, size, permissions, type by content, encoding, unreadable /
   encrypted / empty / scanned files, archives), extracts text per page (PDF, Word, Excel, PowerPoint, text, HTML,
   JSON, CSV, BibTeX/RIS; OCR for pages without a text layer), joins metadata tables to files, checks recorded
   hashes, finds duplicate and version groups **by content** with paragraph diffs, checks old indexes for broken
   references, lists the case's questions with candidate passages and extracted annotations, writes
   `/app/work/plan.template.json` and **already saves a contract-complete fallback `/app/output/result.json`**.
   If it prints `OPEN STILL RUNNING`, run it again with `--wait`.
2. **Read the rest of the digest:** `cat` each remaining part it names (`/app/work/lib/digest_2.md`, ...), **one part
   per call** (each < 7 KB). Part 2 has admin notes, metadata tables and aliases verbatim; part 3 questions and
   annotations. Read the case instruction again: it may define rules (layout, naming, precedence, filters).
3. **Look up what is unclear (1-4 calls; chain commands with `;` in one call):**
   `python3 /skills/weekly-skill/scripts/lib_find.py <cmd>`
   - `search "words" [--files F03,F05]` BM25 over paragraphs (page + section; identical text in duplicates collapsed)
   - `grep "REGEX"`, `show CHUNK_ID --context 1`, `page F03 2`, `file F03`, `diff F03 F07`, `annots [F03]`
   - `plan 1`, `plan 2` print `/app/work/plan.template.json` in parts (use this instead of `cat` when it is large)
4. **Write `/app/work/plan.json` in ONE write**: start from the template (same structure; replace every `TODO`, fix
   machine guesses, delete nothing you cannot justify deleting). Fields are explained below and in `docs/SCHEMA.md`.
5. **Save (1 call):** `python3 /skills/weekly-skill/scripts/lib_save.py`
   It validates the plan, verifies every quote against the extracted text (re-points a quote found in another
   paragraph; `FAILED` if found nowhere or if its numbers differ), catalogues every source with its sha256 (nothing is copied or changed), and writes a
   compact set of text files to `/app/output`: `result.json` (mapped onto the case's `output_contract`; works,
   answers, versions, exceptions and one evidence row per quote, each fact once), `REPORT.md` (first paragraph diffs,
   metadata comparison, re-run commands), `manifest.csv` (sha256, size, permissions per file), `ops_log.csv` (every operation); `annotations.csv` / `evidence.csv` only when result.json would grow too large.
   What was left out is listed under `omitted`. Files that the case names are added.
   On `FAILED` lines fix plan.json with one small edit (copy quotes exactly from `lib_find.py show`) and rerun (at most
   2 loops). On `DONE`, **stop** with a 3-line summary. Never edit result.json or the products by hand.
   **Keep `/app/output` as the script writes it:** do not copy files, folders or archives into it and do not add
   your own reports. Only when the case's `output_contract` requires a file the script reports as not produced, write
   that one file.
   **Write short:** say each fact once (an answer gives the result; its claims carry the evidence; `basis`, `notes` and
   exception details add only what is not said elsewhere).

Time guard: a watchdog started by lib_open saves the template-based result at ~700 s if lib_save never ran; that
result is much weaker than yours, so write plan.json as soon as you can.

## What you decide (annotate)

The scan already extracted every annotation it could find (PDF highlight/underline/strike/sticky note with page,
rect, colour and the text under the mark; Word comments with their anchored text; `==text==` / `<mark>` in
text/HTML; annotation lists embedded in case.json). They are numbered A01... (`lib_find.py annots`).
- **annotation_edits**: per annotation, `meaning` (what the mark says: e.g. a conclusion, a method, an open doubt), `tags`,
  and `anchor_fix` only if the anchored text is wrong/empty (give the correct verbatim text). Use the colour/type
  convention if the case or an admin note defines one; otherwise do not invent colour meanings.
- Identical annotations in duplicate copies are merged automatically (`duplicate_of`); annotations on an older version
  stay attached to that version - say in `meaning` whether the passage still exists in the current version.
- **notes**: structured notes built from the annotations: `kind` = `question | method | finding | reusable_point |
  to_verify`; `text` = your sentence; `from_annotations` = ids; `evidence` = verbatim quotes with chunk ids; `tags`.
- **links**: between notes, documents (D..), methods, authors or projects, each with `relation` and `basis` (the
  shared entity/method/result, not only a shared keyword). Fewer, explained links beat many.
- If the case asks questions/retrieval tests, also fill `answers` (cite the notes' evidence quotes).
- This mode is **read-only**: sources are catalogued with sha256 and the annotations/notes are written as new files;
  no source file is copied or modified.

## Rules

- **Content, not names.** Same sha256 = same bytes; same text with different bytes = re-export; similar text = versions
  (read the diff). File names, aliases and folders are hints only.
- **Every value has a source** (`field_sources`): a metadata row, embedded properties, a chunk id of the document text,
  or an admin note line. A value you cannot source stays empty and is listed as missing.
- **Verbatim quotes** (<= 40 words) copied from `lib_find.py` output; numbers/units exactly as printed; quote in the
  document's language (translate only in your own text).
- **Access.** Respect restrictions stated in the case, metadata or admin notes: restricted content is not quoted
  to people outside the stated scope and not delivered (role `withheld`); say so instead.
- **Honest status.** Skipped (no permission, unreadable, encrypted, scanned), withheld, missing (listed but absent),
  hash-mismatched and unresolved items stay visible in `exceptions` and make the status `partial` (lib_save adds the
  reasons); never write
  "all done" when something was skipped. Add your own findings to `plan.exceptions`
  (`{"file", "type", "detail", "handling"}`).
- **Language**: write `summary`, answers and notes in the language of the case's `task_instruction` (case.json).

## Exception handling (what the scripts do / what you write)

| situation | scripts | you |
|---|---|---|
| no read permission / broken link / unreadable dir | recorded, not copied, counted as skipped | mention in summary; do not guess content |
| encrypted or corrupt file | recorded; copied as-is if readable | no content claims from it |
| scanned page without text layer | OCR (tesseract) with an `ocr_used` flag; else `no_text_layer` | treat OCR quotes as low confidence |
| recorded hash differs from actual | `hash_mismatch` exception | do not make it canonical without a reason |
| metadata row points to an absent file | `broken_reference` + relocation candidates | `index_repairs` decision |
| same name, different content | both kept (`__conflictN`), logged | decide roles by content |
| duplicate copies | role `duplicate`, recorded as alias, copied once | basis = identical sha256 |
| quote not found | `FAILED` line | fix the quote or drop the claim |
| run interrupted | rerun `lib_save.py` (rebuilds the derived tree deterministically); watchdog fallback at ~700 s | - |

## Files

- `scripts/lib_open.py` scan + digest + template + fallback; `scripts/lib_find.py` lookups; `scripts/lib_save.py`
  validation, materialization, products, result.json; `scripts/libcore.py` extraction, chunking, BM25, quote
  location, metadata, similarity.
- `README.md` usage, outputs, limits; `docs/SCHEMA.md` plan and output field dictionary; `examples/` a minimal
  illustrative example (not a test case).
