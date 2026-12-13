---
name: literature-auto-classifier
description: "Required for every 文献与资料自动分类 case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Research file library kit (classify mode): classify, tag, rename and de-duplicate a batch of literature files (preprint vs published vs supplement), with a controlled tag vocabulary, rename map and rollback. Every item is traceable to file, sha256, page and verbatim text."
---

# 文献与资料自动分类: library kit (classify mode)

**Start here.** For an existing inventory see Updating an existing collection below and pass the prior snapshot at intake. Read this whole file before any other tool call on the case, then follow the steps in order with the
bundled scripts. Do not write your own parsing/copy code, do not hand-build result.json, do not use subagents, do not
call web search or external APIs (use only `/input` materials unless the case explicitly provides an endpoint).
**Budget: 8-14 tool calls, finish by ~500 s.** Keep every reply short; never write everything in one long reply.

SKILL_DIR = the directory of this file (normally `/skills/weekly-skill`). Never write inside it or inside `/input`.
Run the commands exactly as written: **do not pipe them through `head`/`tail`** (their output is already bounded to
< 7 KB and the first lines matter most), and do not read the scripts' source code: everything you need is below.

## Source relationships

For each supplementary file identify both its parent article and its position in the revision history. These are separate relationships. Preserve a finder path from every intake ID to the actual object. A correction notice can replace an attachment while the article remains current. Give each classification its own short source quote and location. When the user requests a JSON catalog, run `python3 /skills/weekly-skill/scripts/companions.py /app/output/catalog.json` on the actual catalog path. It reads records and directed relations and reports supplements without one resolvable parent. Resolve the link using the source or leave it explicitly open. It cannot establish a scientific link merely because two titles match.

## Run recipe

1. **Open (1 call):** `python3 /skills/weekly-skill/scripts/lib_open.py --mode classify`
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
4b. **Optional taxonomy ledger (in the same call as step 4):** when the case defines categories or category rules,
   also write `/app/work/offline.json` from `templates/offline.json` (see "Taxonomy ledger" below). You do not run
   anything for it: `lib_save.py` runs it and records the decisions under `evidence_ledger` in result.json.
5. **Save (1 call):** `python3 /skills/weekly-skill/scripts/lib_save.py`
   It validates the plan, verifies every quote against the extracted text (re-points a quote found in another
   paragraph; `FAILED` if found nowhere or if its numbers differ), materializes the library in
   `/app/work/library` (copies only, sha256 verified, never overwrites: name conflicts get `__conflictN`), and writes a
   compact set of text files to `/app/output`: `result.json` (mapped onto the case's `output_contract`; works,
   answers, versions, exceptions and one evidence row per quote, each fact once), `REPORT.md` (first paragraph diffs,
   metadata comparison, re-run commands), `manifest.csv` (sha256, size, permissions per file), `ops_log.csv` (every
   operation), `replay.py` (verify / replay / rollback from the two CSV files); `evidence.csv` only when result.json would grow too large.
   What was left out is listed under `omitted`. Files that the case names are added.
   On `FAILED` lines fix plan.json with one small edit (copy quotes exactly from `lib_find.py show`) and rerun (at most
   2 loops). On `DONE`, **stop** with a 3-line summary. Never edit result.json or the products by hand.
   **Keep `/app/output` as the script writes it:** do not copy files, folders or archives into it and do not add
   your own reports. Only when the case's `output_contract` requires a file the script reports as not produced, write
   that one file.
   **Write short:** say each fact once (an answer gives the result; its claims carry the evidence; `basis`, `notes` and
   exception details add only what is not said elsewhere).

The inventory saves a partial result on entry. Complete the plan promptly.

## What you decide (classify)

- **category** (one per work): use the case's category list if it gives one; otherwise define <= 6 categories that
  fit this batch. `classification_basis` = where the decision comes from (title, abstract or first-page chunk id,
  metadata row). Boundary case: pick the primary category and add the other one as a tag; say so in the basis.
- **tags** (3-6 per work): lowercase, singular, controlled: research object, method, material/system. Merge
  synonyms/abbreviations into one canonical tag and list the merges in `plan.tag_synonyms`
  (`{"variant": "canonical"}`). No tag that is not supported by the document text.
- **doc_type**: `journal_article | preprint | review | supplement | conference_paper | thesis | dataset | protocol |
  lab_record | report | other`.
- **naming**: keep the default `{first_author}_{year}_{short_title}{version_suffix}{ext}` unless the case defines a
  template (translate it into `rules.naming`; `rules.layout` default `{category}/{doc_type}`). Missing fields degrade
  to `UnknownAuthor` / `unknown-year`, never to guesses.
- **metadata + versions**: one entry per work. Fill title/authors/year/DOI/venue only from a named source
  (`field_sources`); resolve `field_conflicts` with the document's own first page. Roles `canonical | superseded |
  duplicate | supplement`: preprint vs published vs revised vs supplementary decided by content (diff, DOI, "preprint"
  / "accepted" statements, admin notes) - the basis must say which.

## Taxonomy ledger (optional, `/app/work/offline.json`)

Extract categories and their allowed/excluded meanings from the case. Give term weights as case-derived choices,
name their source in the report, and keep the `rule_version`. Each distinct matching term counts once per document;
taxonomy terms with Latin or numeric edges match whole tokens at those edges, so list needed morphological variants
separately. Ties and documents with no enabled matching category go to manual review: inspect the locator evidence,
then put the final category and its basis in plan.json. Confirm phrase boundaries where a category word also occurs
inside an unrelated term; if a positive rule loses, inspect the exclusions and their passage locators.

Sources: only material the case permits the recipient to read. `access` must be explicitly `"allowed"`; omitted or
unknown access excludes the content, and files marked restricted (plan role `withheld`, or a restriction marking)
are always excluded. For PDF and Office material use `"file_id"` from `/app/work/lib/inventory.json` (cited by chunk
id); for a plain UTF-8 file under `/input` set `"root": "/input"` and give its `"path"` relative to it (cited by line id
such as L2). `lib_save.py` writes the
ledger to `/app/output/evidence-ledger/analysis.json`; set `"deliver": false` when the recipient may receive only
metadata (it then stays in `/app/work/evidence-ledger/`). Never edit result.json by hand for it.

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


## Updating an existing collection

Read the case's previous inventory when it supplies one. Pass its path with `--previous /input/<relative-file>` on the ordinary open command. A case may declare the same path as `library_update.previous_snapshot`. A retained workspace automatically uses the previous committed inventory for this collection. Supply a standard manifest with file_id, source_path and sha256 columns, or the earlier exported source_snapshot.json. On a repeated run edit the **current** plan.template.json and retain its source_revision when saving plan.json. Compare current evidence again for revised, ambiguous or withdrawn records. A unique byte-identical move carries its original ID; a revision gets a fresh ID and names its predecessor. Duplication alone does not establish which copy inherits a departed identity.

The save command writes changes.csv, source_snapshot.json and a searchable handoff.html alongside the ordinary task outputs. Search by current/retired source ID, path, category or an excerpt. Attach the case-specific scientific answer and sources requested in result.json.

