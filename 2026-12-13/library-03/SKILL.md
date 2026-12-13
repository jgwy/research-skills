---
name: library-kb-qa
description: "Required for every 科研知识库问答 case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Research file library kit (qa mode): answer questions from a research file library with claim-level citations (source file, locator, verbatim quote), version conflicts and graded uncertainty. Every item is traceable to file, sha256, page and verbatim text."
---

## Questions asking for a numerical change or ratio

For small differences or magnitudes in scientific notation, calculate from the two original fields before writing the conclusion. Select the authoritative row and edition on each side using the case manifest, actual relative path and exact record key. Bind the unit as a source field. Compute the exact difference of the printed estimates, or a declared-precision ratio. A difference between editions alone does not establish drift, independence, covariance, statistical significance or a measurement epoch.

Use `python3 /skills/weekly-skill/scripts/quantity.py /input /app/work/calc.json` for a quick readout. On ordinary save, add the same spec to the answer's `calculations` array and put its token, e.g. `{{gap}}`, exactly where the derived number belongs in `answer` and relevant claim text. The save step reads the sources again, checks units and writes both operation and operand provenance. The returned wordings and claim-level source references should still follow the case. Keep matching operands and derived values distinct when comparing a measured uncertainty. A calculated difference or ratio is a separate quantity from its uncertainty. [Field selectors and versions](docs/QUANTITIES.md)

## Updating an existing collection

Read the case's previous inventory when it supplies one. Pass its path with `--previous /input/<relative-file>` on the ordinary open command. A case may declare the same path as `library_update.previous_snapshot`. A retained workspace automatically uses the previous committed inventory for this collection. Supply a standard manifest with file_id, source_path and sha256 columns, or the earlier exported source_snapshot.json. On a repeated run edit the **current** plan.template.json and retain its source_revision when saving plan.json. Compare current evidence again for revised, ambiguous or withdrawn records. A unique byte-identical move carries its original ID; a revision gets a fresh ID and names its predecessor. Duplication alone does not establish which copy inherits a departed identity.

The save command writes changes.csv, source_snapshot.json and a searchable handoff.html alongside the ordinary task outputs. Search by current/retired source ID, path, category or an excerpt. Attach the case-specific scientific answer and sources requested in result.json.

# 科研知识库问答: library kit (qa mode)

**Start here.** Read this whole file before any other tool call on the case, then follow the steps in order with the
bundled scripts. Do not write your own parsing/copy code, do not hand-build result.json, do not use subagents, do not
call web search or external APIs (use only `/input` materials unless the case explicitly provides an endpoint).
**Budget: 8-14 tool calls, finish by ~500 s.** Keep every reply short; never write everything in one long reply.

SKILL_DIR = the directory of this file (normally `/skills/weekly-skill`). Never write inside it or inside `/input`.
Run the commands exactly as written: **do not pipe them through `head`/`tail`** (their output is already bounded to
< 7 KB and the first lines matter most), and do not read the scripts' source code: everything you need is below.

## Run recipe

1. **Open (1 call):** `python3 /skills/weekly-skill/scripts/lib_open.py --mode qa`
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
   - `plan 1`, `plan 2` print `/app/work/plan.template.json` in parts (use this instead of `cat` when it is large)
4. **Write `/app/work/plan.json` in ONE write**: start from the template (same structure; replace every `TODO`, fix
   machine guesses, delete nothing you cannot justify deleting). Fields are explained below and in `docs/SCHEMA.md`.
4b. **Optional passage index (in the same call as step 4):** when the case asks for an offline-inspectable index or
   a question needs several concepts in one passage, also write `/app/work/offline.json` from
   `templates/offline.json` (see "Passage index" below). You do not run anything for it: `lib_save.py` runs it and
   records the ranked passages under `evidence_ledger` in result.json.
5. **Save (1 call):** `python3 /skills/weekly-skill/scripts/lib_save.py`
   It validates the plan, verifies every quote against the extracted text (re-points a quote found in another
   paragraph; `FAILED` if found nowhere or if its numbers differ), catalogues every source with its sha256 (nothing is copied or changed), and writes a
   compact set of text files to `/app/output`: `result.json` (mapped onto the case's `output_contract`; works,
   answers, versions, exceptions and one evidence row per quote, each fact once), `REPORT.md` (first paragraph diffs,
   metadata comparison, re-run commands), `manifest.csv` (sha256, size, permissions per file), `ops_log.csv` (every operation); `evidence.csv` only when result.json would grow too large.
   What was left out is listed under `omitted`. Files that the case names are added.
   On `FAILED` lines fix plan.json with one small edit (copy quotes exactly from `lib_find.py show`) and rerun (at most
   2 loops). On `DONE`, **stop** with a 3-line summary. Never edit result.json or the products by hand.
   **Keep `/app/output` as the script writes it:** do not copy files, folders or archives into it and do not add
   your own reports. Only when the case's `output_contract` requires a file the script reports as not produced, write
   that one file.
   **Write short:** say each fact once (an answer gives the result; its claims carry the evidence; `basis`, `notes` and
   exception details add only what is not said elsewhere).

The inventory saves a partial result on entry. Complete the plan promptly.

## What you decide (qa)

Every question in the case gets one entry in `answers` (keep its id):
- Search with the question's terms plus synonyms / abbreviations / the other language (`lib_find.py search ...` several
  queries in one bash call), then `show ... --context 1` the best chunks.
- `answer`: in the case language, short and direct; every key statement is a `claim` with >= 1 `evidence`
  (`{"chunk": id, "quote": <= 40 words copied verbatim}`). Numbers and units exactly as in the quote.
- **Versions**: answer from the canonical file; where another version or file disagrees, add a claim for it and set
  status `conflict` or explain in `uncertainty`. A duplicate copy is not independent support.
- **No basis**: status `not_in_library`; `answer` says what is missing (e.g. file listed in metadata but absent,
  page unreadable, permission denied); `checked` = what you searched. Never fill a gap from general knowledge.
- `confidence`: `high` (direct quote, including clean OCR text), `medium` (combined/derived from quotes),
  `low` (doubtful OCR words, partial evidence).
- The overall status becomes `partial` / insufficient when any question has no basis: that is the honest result,
  do not hide it. Search/QA/annotation runs are **read-only**: sources are catalogued with sha256 (not copied).
- Status values: `answered | partial | not_in_library | conflict`.

## Passage index (optional, `/app/work/offline.json`)

Builds a SQLite passage index (BM25) over the explicitly permitted document revisions and ranks passages for each
question independently. For a conjunctive question add `required_concepts`: an object from each required concept
label to a list of source-grounded aliases; results show coverage per passage, and with several concepts verify that
they describe the same specimen and condition before citing the passage. For bilingual material add justified query
variants as separate question ids, then compare the retrieved passages and contradictions. A top rank only names a
candidate: the answer still cites the quote and locator that establish it (in plan.json, verified by lib_save).

Sources: only material the case permits the recipient to read. `access` must be explicitly `"allowed"`; omitted or
unknown access excludes the content, and files marked restricted (plan role `withheld`, or a restriction marking)
are always excluded. For PDF and Office material use `"file_id"` from `/app/work/lib/inventory.json` (cited by chunk
id); for a plain UTF-8 file under `/input` set `"root": "/input"` and give its `"path"` relative to it (cited by line id
such as L2). `lib_save.py` writes the
index to `/app/output/evidence-ledger/` (`passages.sqlite`, `analysis.json`); set `"deliver": false` when the
recipient may receive only metadata (it then stays in `/app/work/evidence-ledger/`). Never edit result.json by hand
for it.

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
| run interrupted | rerun `lib_save.py` (rebuilds the derived tree deterministically); repeat open to resume cached extractions | - |

## Files

- `scripts/lib_open.py` scan + digest + template + fallback; `scripts/lib_find.py` lookups; `scripts/lib_save.py`
  validation, materialization, products, result.json; `scripts/libcore.py` extraction, chunking, BM25, quote
  location, metadata, similarity; `scripts/offline.py` + `scripts/sources.py` the optional ledger run by lib_save
  (spec template `templates/offline.json`).
- `README.md` usage, outputs, limits; `docs/SCHEMA.md` plan and output field dictionary; `examples/` a minimal
  illustrative example (not a test case).
