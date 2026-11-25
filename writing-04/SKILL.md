---
name: citation-reference-manager
description: "Required for every 参考文献与引用管理 (reference and citation management) case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Covers (写作04 参考文献与引用管理: 引用插入/定位, 编号重排, 文献去重, GB/T 7714 / APA / Vancouver 格式转换, BibTeX/RIS/EndNote/CNKI, DOI 来源核验, 正文-文献一致性, 论断-文献匹配). Kit parses manuscript + library, audits, merges duplicates with stated rules, renumbers by first citation, formats, checks DOIs offline + Crossref, proves consistency."
---

# Citation & reference manager (citekit 1.6.0)

**Start here.** Read this whole file before any other tool call on the case, then follow its steps in order with the bundled scripts; do not hand-build the deliverables or write your own generator scripts.

You are the editor; `scripts/citekit.py` (stdlib Python) does the bookkeeping and proves it. You decide what only a
reader can decide: which source supports which sentence, whether a flagged pair is really the same work, what the
case asks you to delete, move, insert or keep. Everything you decide goes into one file, `/app/work/decisions.json`;
`build` applies it, renumbers, formats and re-parses its own output to prove the numbering.

## Run recipe (12-20 tool calls; budget 64 requests / 900 s; plan to finish by ~t+420 s)

Time plan: decisions.json written by ~t+300 s (in parts, each file under ~6 KB: short reasons, no restated automatic merges),
`build` right after. Every tool call prints `[t+Ns]`.

```bash
K=/skills/weekly-skill/scripts/citekit.py      # or the scripts/ dir next to this SKILL.md
python3 $K init        # 1. reads /input, prints instruction, contract keys, files, target style, AUDIT; writes an automatic pre-build (status partial) so outputs exist from minute one
python3 $K show 1      # 2. citing + flagged sentences with ids and resolved records; `show 2`... until END
python3 $K refs 1      # 3. all records: R = manuscript list (#n), L = library export; DUP clusters, missing fields
python3 $K verify      # 4. Crossref DOI/title check (auto-skipped if the case forbids web access)
#                        5. write /app/work/decisions.json + decisions_claims1.json ... (one heredoc each; schema below)
python3 $K build       # 6. apply, renumber, format, previews, result.json; fix any EDIT ERROR or CHECK CLAIM VERDICTS line and build again (max 2 rebuilds)
```
Never `cat` large inputs (tool output > 8 KB is cut); use `show N`, `refs N`, `find TEXT`, `issues KIND`.
Do not read the kit source, the pre-build in /app/output or /app/work/ck/*.json, and do not write your own scripts
over them: `refs` shows where each record is cited, `find TEXT` searches, `issues KIND` lists findings. Do not open PDF/PNG previews (the model cannot see images). If `init` finds no
manuscript or no records, read the input yourself (`head -c 3000 FILE`, `pdftotext FILE - | head`) and still build.

## Step 0: decide what the product is (before anything else)

Read `task_instruction` and name the product in one line. Three shapes, all built by the same `build`:
- **Process the given manuscript** (reformat, renumber, dedup, verify, insert citations): use `edits`. If the case
  names a part (one section, the introduction, a paragraph), set `"scope": ["Introduction"]` (section names or unit
  ids) so the product and its numbering cover exactly that part.
- **Write or rewrite text with citations** (e.g. a related-work paragraph, a revised section, a summary with
  sources): write the requested text yourself to `/app/work/draft.md` (Markdown, `## ` headings, the case's
  language and length), cite with record ids in brackets, e.g. `[R5]`, `[R5, L9]`, and set `"draft": "draft.md"`.
  The kit resolves the ids, numbers or formats them in the target style, lists only the cited works and audits
  them. Every factual sentence carries the record(s) that actually support it; nothing outside the material.
  Draft rules (check these first): (a) exact form: "one paragraph" = ONE paragraph with no `## ` heading,
  a word range is respected (count it), the requested order of topics is kept; (b) each claim at the strength the
  material states it: keep its hedges ("appears to", "is thought to", "is believed to"), keep stated conditions next to numbers, no
  added qualifiers ("uniformly", "invariably"), settings, causes or conditions; a study's method stays as the
  material says (a questionnaire is not a controlled trial); (c) cite for each claim the record(s) the material itself cites
  for it (the material's own [n] next to that fact), not a related work found by title; (d) in `claim_checks`
  quote the material location (paragraph id) in the reason, e.g. `"P2NN: median patient age 54 years"`;
  (f) short sentences: one claim per sentence, <= 30 words, no semicolon chains; one citation per fact: two numbers
  from different sources get separate markers right after each number (`tensile strength 40 MPa [R21] and hardness 72 Shore A [R22]`);
  (g) give each claim_check `"source": ["P2NN.S2"]` (material sentence ids from `show`); build quotes those sentences
  verbatim into evidence_map (one row per sentence) and prints EVIDENCE FLAGS (number not in the quoted material, work
  not cited by the material sentence, two numbers under one citation group, long sentence). Fix the draft for every
  flag and build ONCE more; flags you cannot fix stay as open items automatically;
  (e) material-only: in draft mode the kit keeps every reference exactly as the material gives it (DOI, volume,
  issue, pages, authors) and reports Crossref differences of cited works as human_confirmation items. Do not write
  `field_fixes` from Crossref/web in draft mode (they are not applied); do not run `verify` more than once.
- **Reference list only** (convert/clean a library): no edits; build lists every deduplicated record.
What matters most is claim-citation support (does the cited work support this sentence?)
and correct placement; formatting is necessary but secondary. Spend your time there, not on re-reading files.

## What to decide (the judgement the kit cannot make)

Read the instruction first: it fixes the target style, the citation system, superscript or bracket markers, the
language, and any structural revision (deleted/moved/merged sections, new text needing citations). Do exactly what it
asks; do not rewrite the prose or translate it unless told to.

1. **Structural edits (编得顺).** Every deletion, move or merge the case requests becomes an edit; never renumber by
   hand. Citations in deleted text disappear; works that are then uncited follow `uncited` (default `keep_end`; use
   `drop` when the target style lists only cited works, e.g. GB/T 7714 / Vancouver / IEEE after a deletion).
2. **Insertion (挂得对).** For each placeholder (`[CITATION NEEDED]`, `[?]`, `[待引]`) and each sentence the case
   says needs support, pick the record whose title (and abstract, if given) actually supports that sentence. Put the
   marker on that sentence, not at the paragraph end; one sentence may need two records, one record may support
   several sentences. If no record supports it, do not force one: add a `human_confirmation` item ("no supporting
   record in the library") and leave the placeholder. Insert only where the case asks (placeholders, named
   sentences): do not add markers elsewhere. A narrative mention (`Smith et al. (2011)`) whose year/author matches no
   record is an open item, never a reason to attach a different work. A placeholder you fill with a work that only
   partly fits gets verdict `partial` with the reason, not `supported`.
3. **Claim-citation match (对得上).** Read every citing sentence in `show` against the titles it resolves to. Give a
   `claim_checks` verdict (keyed by `sid`, or by `"text": "<words of the sentence>"` for draft text) for EVERY citing sentence (one compact entry per sentence, `"refs": [...]` for several
   records, reason <= 12 words; unreviewed citations are reported as such): `supported` (topic and claim
   fit the title/abstract), `partial` (topic fits, the specific claim cannot be confirmed from title-level metadata),
   `mismatch` (different topic or contradicts), `unverifiable` (no record / no metadata). A record whose subject
   differs from the sentence (e.g. a policy commentary cited for a measured effect) is a `mismatch`, not `partial`.
   `show` tags `[LOW title overlap]` citations: judge each of those explicitly as `supported` or `mismatch` (low
   keyword overlap alone is not a mismatch: method papers often have unrelated titles; the subject decides).
   If your own reason says the record is about another subject, place, organism, material or method than the
   sentence, the verdict is `mismatch`, never `partial`; `build` prints CHECK CLAIM VERDICTS for LOW-overlap
   citations judged `partial` and for group entries (`"refs": [...]`) that cover a LOW-overlap or non-supported
   record: give each listed record its own entry and build once more. Use a group entry only when every record in it
   is `supported`; never let one record's problem mark the others.
   For a clear mismatch with an obvious correct record in the list, add `replace_citation`; otherwise flag it.
4. **Duplicates (收得净).** The kit merges on explicit rules (D1 same DOI, D2 same arXiv id, D3 preprint +
   published, D4 same normalised title + first author + year +/-1, D6 Chinese/English variants with equal
   year/volume/pages) and never merges same-author different-title works (G1). Review `dedup_candidate` pairs and
   confirm (`merge`) or reject them in `merge`, with a reason. Automatic merges are already applied: never restate
   them in `merge` (it only costs generation time); list only candidates and overrides.
5. **Verification.** `verify` marks each record verified / metadata_mismatch / doi_not_found / not_found_by_title.
   If it reports the network unreachable, that is final: do not retry, curl or write your own fetcher; records stay
   "not verified online" and you check them offline (syntax, cross-export conflicts, title/author plausibility).
   A DOI that does not resolve and whose title Crossref cannot find is a suspected fabricated or mis-cited entry:
   say so in `human_confirmation` (do not delete it unless the case asks). Offline checks need no network: `init`
   AUDIT lists `doi_invalid_structure` (a DOI whose structure cannot exist for its publisher's pattern), `doi_year_conflict`,
   `year_volume_conflict` (volume/year offset differs from the journal's other entries), `doi_container_conflict` and
   `doi_shared_by_different_titles`. `build` reports each as an open item and marks invalid-DOI entries UNVERIFIED in the
   list. Call such an entry what it is (suspected fabricated / metadata error), not a "typo"; fix a field only when
   another input record or Crossref gives the value, and check every sentence that cites it (verdict `unverifiable`). Contradicted fields (year, volume,
   pages) go into `field_fixes` only when the evidence is unambiguous (Crossref or another input record), with
   `source`. If the case says to use only the supplied material/library, set `"metadata": "material"`: the list then
   keeps input metadata verbatim and Crossref differences become open items (also automatic in draft mode). Empty fields are filled by `build` from Crossref automatically, with provenance. No network or
   forbidden: write "not verified online" items; never invent DOIs, pages or authors.
6. **Dangling citations** (`#N cited but not in the list`): do not guess the intended work; keep `[?]` and list
   it, unless the material itself shows the right record (then `replace_citation`).

## decisions.json (all keys optional; ids come from `show`/`refs`)

```json
{"style": "gbt7714|apa7|vancouver|ieee", "system": "numeric|author-year", "marker": "bracket|superscript|keep",
 "uncited": "keep_end|drop", "scope": ["Introduction"], "draft": "draft.md", "metadata": "material|enrich",
 "edits": [
  {"op": "delete_unit", "unit": "P212", "reason": "revision request: section removed"},
  {"op": "move_unit", "unit": "P230", "before": "P228", "reason": "..."},
  {"op": "insert_citation", "sid": "P2NN.S3", "refs": ["R5"], "position": "end", "reason": "R5 reports this measurement"},
  {"op": "replace_citation", "sid": "P2NN.S1", "old": ["R3"], "new": ["R8"], "reason": "R3 is about X, not Y"},
  {"op": "remove_citation", "sid": "P209.S3", "refs": ["R4"], "form": "parenthetical", "reason": "duplicate of the narrative citation"},
  {"op": "edit_text", "unit": "P210", "old": "exact original text (markers may be included)", "new": "new text", "reason": "..."},
  {"op": "delete_reference", "ref": "R12", "reason": "only if the case asks to remove it"}],
 "merge": [{"a": "R15", "b": "L9", "decision": "merge|reject", "reason": "same DOI 10.x/y"}],
 "field_fixes": [{"ref": "R16", "field": "year", "value": "2015", "source": "Crossref DOI 10.x/y", "reason": "..."}],
 "claim_checks": [{"sid": "P2NN.S1", "ref": "R3", "verdict": "mismatch", "reason": "R3 studies topic X; the sentence states a result about topic Y"}],
 "human_confirmation": ["..."]}
```
`field_fixes.field`: authors (`"Surname AB; Surname C"`), first_author, title, container, year, volume, issue,
pages, doi, url, publisher, place, type. Reference entries are changed only through `field_fixes`, never `edit_text`.
`position` may be `"after:<exact words>"` to place the marker inside the sentence (after the clause it supports).
Section headings are units too: after a move/delete, renumber numbered headings with `edit_text` on the heading
unit (`"old": "2. Results", "new": "3. Results"`); `build` renders the edited heading. A placeholder written in front
of its sentence gets the new marker at that sentence's end.
`remove_citation` takes optional `"form": "parenthetical"|"narrative"` or `"occurrence": N` (Nth marker in the
sentence). If `build` prints an EDIT ERROR, correct that edit once and rebuild; if it still fails, move it to
`human_confirmation` and build. Never copy or modify the input files, never re-run `init` with other paths, never
debug the kit source: one honest open item costs less than minutes of debugging.
**Write decisions in parts** (each reply is capped at 16k tokens including reasoning; one oversized write ends the
run with nothing): `decisions.json` holds style/system/marker, edits, merge, field_fixes and human_confirmation;
claim checks go to `decisions_claims1.json`, `decisions_claims2.json`, ... (a JSON object `{"claim_checks": [...]}` or a
bare list), at most ~40 entries per file, one file per tool call, short reasons, little deliberation before each
write. `build` merges every `decisions_*.json` (lists are concatenated).
Inside JSON strings never use ASCII `"` as quotation marks (write “ ” or 「 」). Write the file with
`cat > /app/work/decisions.json <<'EOF' ... EOF`, then `build`.

## Outputs (written by build; do not hand-edit them)

`result.json` holds the deliverable inline (full revised text, full reference list, citation and reference audits),
so the files are for editing, not the only place the result lives. `/app/output/`: `manuscript_revised.md/.docx/.pdf` (+ PNG preview), `references_<style>.md`, `references.bib`,
`references.ris`, `citation_map.csv` (sentence -> new marker -> record -> verdict), `renumber_map.csv` (old -> new
number), `dedup_log.csv` (rule + evidence), `verification.csv` (missing fields, Crossref result, filled fields with
source), `change_log.md`, `report.md`, `result.json` (every output_contract key + case_id, status, summary,
consistency proof, human_confirmation). `status` is `complete` only when the rendered text re-parses with
sequential first-citation order, every listed work cited, and every edit applied; open items stay listed.
When `build` prints `status=complete` and no EDIT ERROR, stop and reply in 3 lines (status, counts, open items).
At t+480 s stop reviewing and build with what you have; a build with fewer claim checks beats no build.

## Exceptions

Library file unparsed or corrupt -> init lists it under FILES/problems; read it with `head` and add the needed
records' facts as `human_confirmation`, never invent them. Ambiguous author-year citation -> init shows
`ambiguous_citation`; resolve with `replace_citation` naming the right record. Mixed numeric and author-year text ->
choose the system the case asks for. Chinese case: Chinese headings and 等 in GB/T; keep the manuscript language.
Unsupported manuscript format (scanned PDF/image) -> OCR with `tesseract` if available, else report the limit.

Files: `scripts/citekit.py` (CLI) + `ck_*.py` modules, `scripts/docxwriter.py`; `README.md` (usage, limits,
exception table, 中文快速上手); `docs/` (METHOD, VALIDATION); `reference/` (style rules, dedup rules);
`examples/minimal/` (**synthetic example only**); `tests/` (selftest).
