# Document collection workflow

Read the case's previous inventory when it supplies one. Pass its path with `--previous /input/<relative-file>` on the ordinary open command. A case may declare the same path as `library_update.previous_snapshot`. A retained workspace automatically uses the previous committed inventory for this collection. Supply a standard manifest with file_id, source_path and sha256 columns, or the earlier exported source_snapshot.json. On a repeated run edit the **current** plan.template.json and retain its source_revision when saving plan.json. Compare current evidence again for revised, ambiguous or withdrawn records. A unique byte-identical move carries its original ID; a revision gets a fresh ID and names its predecessor. Duplication alone does not establish which copy inherits a departed identity.

The save command writes changes.csv, source_snapshot.json and a searchable handoff.html alongside the ordinary task outputs. Search by current/retired source ID, path, category or an excerpt. Attach the case-specific scientific answer and sources requested in result.json. The archived organizer handoff includes its offline page and matching file tree.

# 科研资料库与文件管理: library kit (organize mode)

**Start here.** Read this whole file before any other tool call on the case, then follow the steps in order with the
bundled scripts. Do not write your own parsing/copy code, do not hand-build result.json, do not use subagents, do not
call web search or external APIs (use only `/input` materials unless the case explicitly provides an endpoint).
**Budget: 8-14 tool calls, finish by ~500 s.** Keep every reply short; never write everything in one long reply.

SKILL_DIR = the directory of this file (normally `/skills/weekly-skill`). Never write inside it or inside `/input`.
Run the commands exactly as written: **do not pipe them through `head`/`tail`** (their output is already bounded to
< 7 KB and the first lines matter most), and do not read the scripts' source code: everything you need is below.

## Run recipe

1. **Open (1 call):** `python3 /skills/weekly-skill/scripts/lib_open.py --mode organize`
   It inventories each file found in `/input` (sha256, size, permissions, type by content, encoding, unreadable /
   encrypted / empty / scanned files, archives), extracts text per page (PDF, Word, Excel, PowerPoint, text, HTML,
   JSON, CSV, BibTeX/RIS; OCR for pages without a text layer), joins metadata tables to files, checks recorded
   hashes, finds duplicate and version groups **by content** with paragraph diffs, checks old indexes for broken
   references, lists the case's questions with candidate passages and extracted annotations, writes
   `/app/work/plan.template.json` and **already saves a contract-complete fallback `/app/output/result.json`**.
   On `CHECKPOINT`, repeat the same command until it prints `OPEN DONE`. Each invocation runs in the foreground and reuses completed extractions. A long-running extractor yields a visible per-file exception.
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
   paragraph; `FAILED` if found nowhere or if its numbers differ), materializes the organized library in
   `/app/output/library` (copies only, sha256 verified, never overwrites: name conflicts get `__conflictN`; withheld
   and unreadable files are not copied), packs and re-verifies `/app/output/archive/<case_id>_archive.zip`, writes the repaired references
   (`index_crosswalk.csv` and repaired JSON indexes, also included inside the archive), and writes: `result.json` (mapped onto the case's `output_contract`; works,
   answers, versions, exceptions and one evidence row per quote, each fact once), `REPORT.md` (first paragraph diffs,
   metadata comparison, re-run commands), `manifest.csv` (sha256, size, permissions per file), `ops_log.csv` (every
   operation), `replay.py` (verify / replay / rollback from the two CSV files); `evidence.csv` only when result.json would grow too large.
   What was left out is listed under `omitted`. Files that the case names are added.
   On `FAILED` lines fix plan.json with one small edit (copy quotes exactly from `lib_find.py show`) and rerun (at most
   2 loops). On `DONE`, **stop** with a 3-line summary. Never edit result.json or the products by hand.
   **Keep `/app/output` as the script writes it:** the script already delivers the library tree and the archive; do
   not copy files, folders or archives into it yourself and do not add your own reports. Only when the case's `output_contract` requires a file the script reports as not produced, write
   that one file.
   **Write short:** say each fact once (an answer gives the result; its claims carry the evidence; `basis`, `notes` and
   exception details add only what is not said elsewhere).

The first open call saves a partial result before parsing. After the template is ready, save the case-specific decisions promptly.

## What you decide (organize)

- **rules**: if the case states a directory or naming convention, translate it into `rules.layout` / `rules.naming`
  using the fields `{project} {year} {doc_type} {category} {first_author} {short_title} {doc_id}` (+ `{version_suffix}
  {ext}` in naming) **in exactly the order the case gives** ("year / category / project" ->
  `{year}/{category}/{project}`, not another order) and set `rules_source` to the case sentence. Otherwise use `{project}/{year}/{doc_type}`.
- **per-file year**: a superseded version is filed under its own year: keep/set `year` on that file entry (its own
  date line), not the canonical's year.
- **metadata**: one entry per work (document), not per file. Keep a value only when a source supports it and name that
  source in `field_sources` (metadata row, embedded PDF/Word properties, title page / first page text, admin note).
  Prefer the document's own text as the source and cite tables as corroboration. Use admin notes, aliases and cross-references between files to attach a file to its work and project, and
  say which link you used.
  Where `field_conflicts` lists a disagreement, decide with the document's own title page / text unless the case gives
  a precedence rule, and say which value you kept in `notes`. Unknown = leave empty (it is reported as missing). Never
  infer authors/year/DOI from the file name alone.
- **access**: a file marked restricted / confidential / embargoed (path, text, metadata, admin note) or outside
  the case's stated access scope gets role `withheld`: it is not copied into the delivery or archive, only its hash
  and the reason are recorded. Check every `withheld` AUTO-GUESS (false positives: set the real role).
  Describe a withheld file only by its path, sha256 and the reason (marking, folder, admin note); never restate its
  content (names, dates, terms, quotes), not in titles, notes, basis or exceptions either.
- **versions**: roles `canonical | superseded | duplicate | supplement | alias | withheld`. Decide by content (digest diffs,
  sha256) and administrative notes, never by file name alone; write the basis (note line, diff, date). Byte-identical
  copies are `duplicate` (delivered once). Older/preprint versions are `superseded` with `superseded_by`; they are
  kept under `_versions/`.
- Read the crosswalk by source index and reference. A qualified path identifies the named file; a basename with multiple possible records requires an explicit evidence-backed choice. Follow the `repaired_index` column to the portable JSON copy. Equal index filenames from different directories retain their directory provenance under `repaired_indexes/`.
- **index_repairs** (if present): for each broken reference choose `repoint` (give `target_file`), `restore`
  (file absent: needs the owner/backup; a record with real metadata stays `restore`, never `remove`), `remove`
  (an entry the notes declare obsolete) or `keep`; give the basis. A reference to a specific version that is not in the
  library (e.g. an unfiled intermediate revision) is `restore`, never a repoint to another version of the same work.
- **archive**: put `{"retention": ..., "access_scope": ..., "provenance": ...}` in `plan.archive` from the case text
  (a hand-over to a named recipient, such as another lab or institution, states an access scope: write it); a value the case does not state stays
  out (reported as "not specified").
- **project**: every file of a hand-over belongs to a project when any link supports it (its own text, an admin note,
  the bundle/zip it came in, a field log or data table of the same campaign). Put the link in `field_sources.project`
  and mark an indirect link as `inferred: <link>`; use no project only when nothing links the file.
  Records, logs and data files (including those unpacked from an archive) are documents of the library, not `_admin`
  support files; `_admin` is only for the case's own catalogues, notes and indexes.
- **answers**: only if the template has an `answers` list (the case asked questions/searches) - see below.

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
| run interrupted | repeat open to resume parsing, then rerun `lib_save.py` after completing the plan | - |

## Files

- `scripts/lib_open.py` scan + digest + template + fallback; `scripts/lib_find.py` lookups; `scripts/lib_save.py`
  validation, materialization, products, result.json; `scripts/libcore.py` extraction, chunking, BM25, quote
  location, metadata, similarity.
- `README.md` usage, outputs, limits; `docs/SCHEMA.md` plan and output field dictionary; `examples/` a minimal
  illustrative example (not a test case).
