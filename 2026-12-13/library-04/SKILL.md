---
name: annotation-knowledge-base
description: "Required for every 阅读批注与知识沉淀 case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Research file library kit (annotate mode): extract highlights/comments/notes from PDFs, Word and text files with page anchors, merge them across duplicate versions, build structured, sourced notes with explained links and a retrieval index. Every item is traceable to file, sha256, page and verbatim text."
---

## Recover physical selections and reading sessions

Open the input archive once using the ordinary annotate command below. Then use `lib_find.py annots` for a compact inventory, `lib_find.py mark ORIGINAL_ID` for selected wording, its PDF quadrilaterals and nearby lines on the same column, or `lib_find.py history QUERY` for chronological reading events from local structured exports. Both lookups accept `--files` and `-k`. Do not infer a reader's purpose from a commonly repeated sentence. Check the actual geometry, the native subject and identifier, neighboring text and supplied color key. Nearby lines are contextual evidence and have their own location, distinct from selected words. Elaborate on the traceable scientific meaning in the retrieval answer.

The saved `annotation_handoff.json` retains a source-reading-event list alongside per-file native selections. A reading of a superseded edition remains assigned to that edition and records its successor. A reopen on a byte-identical download remains a separate dated event with its original path and its canonical copy. Reading a document is not proof that every mark was made during that session. A loose event without enough information to resolve its file stays in the recovery queue. For a clipped HTML fragment, validate the specified element and the recorded quote. Unanchored or unsupported marks and absent exports need a precise limitation. Pass your normal answer and evidence plan to save; the script handles the physical inventory and chronology independently.

## Updating an existing collection

Read the case's previous inventory when it supplies one. Pass its path with `--previous /input/<relative-file>` on the ordinary open command. A case may declare the same path as `library_update.previous_snapshot`. A retained workspace automatically uses the previous committed inventory for this collection. Supply a standard manifest with file_id, source_path and sha256 columns, or the earlier exported source_snapshot.json. On a repeated run edit the **current** plan.template.json and retain its source_revision when saving plan.json. Compare current evidence again for revised, ambiguous or withdrawn records. A unique byte-identical move carries its original ID; a revision gets a fresh ID and names its predecessor. Duplication alone does not establish which copy inherits a departed identity.

The save command writes changes.csv, source_snapshot.json and a searchable handoff.html alongside the ordinary task outputs. Search by current/retired source ID, path, category or an excerpt. Attach the case-specific scientific answer and sources requested in result.json.

# 阅读批注与知识沉淀: library kit (annotate mode)

**Start here.** Read this whole file before any other tool call on the case, then follow the steps in order with the
bundled scripts. Do not write your own parsing/copy code, do not hand-build result.json, do not use subagents, do not
call web search or external APIs (use only `/input` materials unless the case explicitly provides an endpoint).
**Budget: 8-14 tool calls; write plan.json by ~300 s and finish by ~450 s.** Keep every reply short; never write everything in one long reply.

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
   On `CHECKPOINT`, repeat the same foreground command. Completed extracts are cached.
2. **Read the rest of the digest:** `cat` each remaining part it names (`/app/work/lib/digest_2.md`, ...), **one part
   per call** (each < 7 KB). Part 2 has admin notes, metadata tables and aliases verbatim; part 3 questions and
   annotations. Read the case instruction again: it may define rules (layout, naming, precedence, filters).
3. **Look up what is unclear (1-4 calls; chain commands with `;` in one call):**
   `python3 /skills/weekly-skill/scripts/lib_find.py <cmd>`
   - `search "words" [--files F03,F05]` BM25 over paragraphs (page + section; identical text in duplicates collapsed)
   - `grep "REGEX"`, `show CHUNK_ID --context 1`, `page F03 2`, `file F03`, `diff F03 F07`, `annots [F03]`
   - `notes "words" [--tag T] [--doc D01] [--kind finding]` searches the saved notes (after step 5)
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
   2 loops). On `DONE`, **stop** with a 3-line summary. Never edit result.json or the products by hand: to change
   anything, edit plan.json and rerun `lib_save.py` (it rebuilds every output). You do not need to inspect
   result.json: it already holds every annotation with file, page, rect/position, type, colour, comment, your
   `meaning`/`tags`, `duplicate_of` and an automatic `version_check`; the notes with verbatim evidence; links; the
   retrieval self-check; a `search_index` (by tag, document, note kind, annotation type + query command); exceptions;
   hashes and re-run commands. `notes.md` and `notes_index.json` are delivered next to it.
   **Keep `/app/output` as the script writes it:** do not copy files, folders or archives into it and do not add
   your own reports. Only when the case's `output_contract` requires a file the script reports as not produced, write
   that one file.
   **Write short:** say each fact once (an answer gives the result; its claims carry the evidence; `basis`, `notes` and
   exception details add only what is not said elsewhere).

The inventory saves a partial result on entry. Complete the plan promptly.

## What you decide (annotate)

The scan already extracted every annotation it could find (PDF highlight/underline/strike/sticky note with page,
rect, colour and the text under the mark; Word comments with their anchored text; marks in
text/markdown/HTML (`==x==`, `<mark>`, `<u>`, `~~x~~`/`<del>`, with line and character position); annotation
lists embedded in case.json). They are numbered A01... (`lib_find.py annots`).
- **annotation_edits**: per annotation, `meaning` (what the mark says: e.g. a conclusion, a method, an open doubt), `tags`,
  and `anchor_fix` only if the anchored text is wrong/empty (give the correct verbatim text). Use the colour/type
  convention if the case or an admin note defines one; otherwise do not invent colour meanings.
- Identical annotations in duplicate copies are merged automatically onto the canonical copy (`duplicate_of`); count
  and report unique marks (rows without `duplicate_of`), not raw extraction rows.
- **Versions:** set each file's `role` in plan.documents (`canonical` = current version, `superseded`, `duplicate`).
  lib_save then re-anchors every mark made on a non-current version in the canonical file and records
  `version_check` = `carried_over` (same text found, with the current chunk/page) / `carried_over_context_changed`
  (marked words found but the numbers in their sentence differ: both sentences shown) / `changed_wording` /
  `changed_numbers` / `changed_or_removed` (with the nearest current passage). A changed mark stays on its own
  version: do not transfer it; a note built on it must say which version its numbers come from.
- **extra_annotations** (only when needed): marks no extractor reports but the page text shows, e.g. a handwritten
  or margin remark read by OCR on a scan ("margin:", "handwritten", "手写", a remark in a different hand/pen), or a
  mark described in an admin note. One entry each: `{"file": "F07", "page": 1, "type": "handwritten_note",
  "text": "<verbatim from lib_find.py page>", "meaning": "...", "tags": [...], "basis": "OCR of page 1"}`. lib_save
  verifies the text in that page and numbers them X01...; cite them in notes like A.. ids. Mark OCR ones low
  confidence.
- Colour/type conventions apply to the mark types they name (highlight colours, underline, strike-through). A sticky
  note or comment means what its own text says; do not give it a colour meaning.
- **notes**: structured notes built from the annotations: `kind` = `question | method | finding | reusable_point |
  to_verify`; `text` = your sentence; `from_annotations` = ids; `evidence` = verbatim quotes with chunk ids; `tags`.
- **links**: between notes, documents (D..), methods, authors or projects, each with `relation` and `basis` (the
  shared entity/method/result, not only a shared keyword). Fewer, explained links beat many.
- If the case asks questions/retrieval tests, also fill `answers`: name the matching note ids (N..) and annotation
  ids (A..) in the answer text and cite the notes' evidence quotes. lib_save compares the notes your answer cites with
  a keyword search over the notes (`lib_find.py notes "..."`) and reports recall per question. Tag notes with the
  words a reader would search for (topic, entity, method, document, the colour meaning), so the search finds them.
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
- **Language**: write `summary`, meanings, notes and answers in the language of the case's `task_instruction`
  (case.json), not of task.md: an English instruction gets English output even though task.md is Chinese.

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
| run interrupted | rerun `lib_save.py` (rebuilds the derived tree deterministically); repeat open to resume cached extractions | - |

## Files

- `scripts/lib_open.py` scan + digest + template + fallback; `scripts/lib_find.py` lookups; `scripts/lib_save.py`
  validation, materialization, products, result.json; `scripts/libcore.py` extraction, chunking, BM25, quote
  location, metadata, similarity.
- `README.md` usage, outputs, limits; `docs/SCHEMA.md` plan and output field dictionary; `examples/` a minimal
  illustrative example (not a test case).
