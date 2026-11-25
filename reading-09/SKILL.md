---
name: paper-structured-notes
description: "Use for 文献总结与结构化笔记 / literature summary and structured reading notes: turns a paper (/input/case.json with material.json paragraphs, PDF, docx or text) into notes aligned with the paper's own sections, a field-based paper card (question, data, methods, conditions, findings, conclusions, limitations), a de-duplicated knowledge-point list, every note anchored to paragraph id/page with a machine-verified verbatim quote; writes result.json (case_id, status, result, claims, uncertainties)."
---

# Paper -> section-aligned, anchored, verifiable notes (paper-structured-notes 1.2.4)

What this adds over a plain summary: the note skeleton is the paper's own section map (not a generic template);
every note carries an anchor (`paragraph_id` / `p<page>.<block>`) plus a verbatim quote that a script checks; numbers
are traced to the cited paragraph; card fields that the paper does not report are declared, not invented; knowledge
points are merged across synonyms and abbreviations; every note says who asserts it (the paper, a cited study, or
the note-taker's inference); conflicts are recorded with both verbatim statements and the notes that use a conflicted
value carry a caveat; truncated input (a list announced but absent) is reported, never filled. Output = Markdown notes + JSON + CSV tables, ready to search,
compare across papers and re-use.

## Run recipe (target 12-20 model requests, <= 450 s)

SKILL_DIR is the directory of this file (normally `/skills/weekly-skill`). Never write inside it; everything goes to
`/app/work` and `/app/output`. Do not read the scripts' source; this page tells you everything you need.

1. **Prepare (1 call, < 30 s)**:
   `python3 /skills/weekly-skill/scripts/notes_prepare.py --input /input --work /app/work --out /app/output`
   It finds the material (material.json-like paragraphs with ids, PDF with page/block anchors, docx, md/txt; when
   both JSON and PDF exist the JSON ids are primary and PDF pages are attached), builds the **section map in the
   paper's order** (labels, PDF headings, or inferred cues), finds abbreviations, captions and cue sentences, splits
   the full text into reading chunks, and **already writes a valid extractive draft** to `/app/output`
   (status `partial`). If the run is cut off later, that output stands.
2. **Read**: `cat /app/work/digest.md` (instruction, section map, captions, abbreviations, cue sentences, chunk
   list), then `cat` **every** `/app/work/chunks/chunk_NN.md` in order, two chunks per call (each < 7 KB; lines look like
   `[X1-P031 p.5] text` and `## S03 Methods [methods]` marks a section start). Do not grep or re-read what you have
   read, and do not open case.json/task.md again (the digest quotes the instruction). More than 14 chunks: read the digest, the abstract/introduction end, all methods/results/discussion/
   conclusion/limitations chunks, and use `python3 /skills/weekly-skill/scripts/notes_show.py --grep "regex"` for the rest.
3. **Write the notes in TWO writes** (copy the shapes from `/app/work/notes.template.json`; read it once):
   **Response cap: one response may hold at most 16384 tokens INCLUDING reasoning; a response that
   hits the cap ends the whole run with no notes.** So do not plan the notes in your reasoning: after the last
   chunk, keep thinking under ~2000 tokens (list the conflicts from the `xchk` lines, nothing more) and put the
   content straight into the write call. Write `notes_card.json` in one response and `notes_sections.json` in the
   next response, never both in one.
   - `/app/work/notes_card.json`: `language`, `paper` (title, authors, year, venue, doi, study_type, field), `card`
     with lists for `research_question, background_gap, data, methods, conditions, key_findings, conclusions,
     limitations, future_work`, plus `not_reported`, `conflicts`, `summary`.
   - `/app/work/notes_sections.json`: `sections` (one per section-map row, same `sec_id`, paper order, skip
     back_matter/front_matter) and `knowledge_points` (12-20). If the digest says the map is INFERRED (no section
     labels in the material), also add `section_outline` [{title, role, first, last}] in the paper's real order,
     with boundaries taken from the text, and key the section notes to it as S01, S02, ... (S01 = first row).
   Each note item is `{"text", "ids", "quote", "condition", "value", "origin"}` - see the rules below.
   **Before writing the card, scan your reading for disagreements** (2-3 lines of reasoning, no more), by kind:
   value (abstract vs body vs table), arithmetic (counts/components that do not add up), unit (a unit inconsistent
   with the other values), figure_ref (text cites a figure/table number whose caption is about something else),
   direction (text says higher where the table says lower), scope (a method choice the results contradict),
   timing/count/label. Each goes into `conflicts` as a flat object `{kind, item, a_id, a_quote, b_id, b_quote, why_same}`.
   **Output budget (every 1000 tokens cost ~20 s of the 900 s):**
   keep each file under ~5000 tokens (about 12-15 KB of JSON). Card: <= 4 items per field (key_findings <= 6).
   Sections: `purpose` one short sentence, `summary` <= 2 sentences, 1-3 `points`; for a section of 1-2
   paragraphs one point is enough. Knowledge points: 12-20 with one-line definitions. Quotes 6-15 words.
   Do not repeat the same fact in several fields; pick the most specific one. Do not write extra report files -
   finalize writes all deliverables.
4. **Finalize (1 call)**: `python3 /skills/weekly-skill/scripts/notes_finalize.py --work /app/work --out /app/output`
   It resolves anchors (repairs an id when the quote is found in another paragraph; the quoted paragraph becomes the
   primary anchor), checks quotes verbatim, traces every number and unit to the cited paragraphs, checks card/section coverage and order, merges duplicate knowledge points,
   sets the honest `status`, and writes `result.json`, `notes.md`, `notes.json`, `knowledge_points.csv`,
   `evidence_map.csv`, `section_map.csv`, `paper_card_row.csv`, `source_units.json` (anchor index), `checks.json`. If it prints `FAILED`/`MISSING` lines, fix exactly those
   items with one small edit (copy the quote from the chunk text; drop a number you cannot trace, or cite the
   paragraph that has it) with a small python/edit patch and run it again - at most 2 loops. When it prints `DONE`,
   stop with a 3-line summary (no extra inspection of result.json, no extra report files).
   Every script prints the elapsed time: past ~600 s, skip optional fixes and finish.

## Rules for the note items (they decide correctness)

- **Language**: write `text`, `summary`, section notes and definitions in the language of the task instruction
  (Chinese instruction -> Chinese notes). `quote` is ALWAYS verbatim source text (6-15 words, copied from the chunk,
  never translated). Term names keep the paper's spelling; add the translation in `aliases`.
- **Anchors**: `ids` = the most specific paragraph(s) that state it (not the abstract when the body has the detail;
  cite the table/figure unit for its numbers). `quote` must come from `ids[0]`.
- **Numbers and units**: keep value, unit, sign, n, p, CI, SD, time point and group exactly; a number or unit that is
  not in the cited paragraph fails verification (never supply a unit the paper does not state, e.g. "µg/mL").
  Never compute new statistics; label any derived comparison as inference in `text`.
- **Paraphrase fidelity** (errors sit in paraphrases, not in checked quotes): keep the
  paper's procedural order (e.g. "filter, then normalise the signal" must not become the reverse); a count
  you write ("five models") must match the list you give; do not add scope words the paper does not use
  (single-centre/multicentre, prospective, causal, significant); copy bibliographic fields from the digest's
  `Paper metadata` line instead of declaring them not reported.
- **Roles of numbers and dates**: every count keeps its role (enrolled, randomised, withdrawn, excluded, analysed);
  "n = 46 after withdrawals" is 46 analysed. `paper.year` is the PUBLICATION year from the metadata or a publication
  line; leave it empty when neither gives it (finalize blanks a year it cannot trace).
  Bibliographic fields come only from the digest's `Paper metadata` line (the supplied files' metadata block);
  finalize records that provenance in `paper.metadata_source`. Never add a field the metadata does not give.
- **Who asserts it (`origin`)**: omit for what this paper itself states or finds. `"origin": "inferred"` for anything
  you derive: arithmetic, an explanation or attribution the paper does not give, a condition carried over from
  another paragraph, a "may not benefit" claim no analysis tested. `"origin": "cited"` for a cited study's result or
  an instrument property (reliability, validity) reported from another study. finalize tags these in every output.
- **Hedges**: keep the paper's modal strength (may/likely/suggest/we infer/we suspect -> 可能/推测/提示); a note
  that drops the hedge of its own quote fails verification. Write "roughly constant" only if the quote says so.
- **Limitations**: first the constraints the authors state anywhere (limitations section, stated simplifying
  assumptions, conditions not reached, measurements restricted to one setting), then inferred ones.
- **Cross-checks**: the digest's `xchk` lines group statements of the same kind (study period, sample flow,
  baseline measurements) from different paragraphs. Compare them; every disagreement goes to `conflicts` with both
  ids and both statements (e.g. two different follow-up durations for one cohort, "not measured" in one paragraph vs a value in another).
- **Conditions (留得住)**: for every finding and conclusion fill `condition` with the premise that makes it hold
  (population, setting, dose/intensity, temperature/pressure, dataset/split, model assumption, time window).
  `conditions` (card) collects the study-wide premises and inclusion/exclusion criteria.
- **Section notes (对得上)**: follow the section map order exactly; `purpose` = the section's job in the
  argument (e.g. "defines the outcome measures used in Results"), `summary` 1-3 sentences, 2-4 `points` with
  anchors, `link_next` = how it leads to the next section. Do not merge Results into Discussion or vice versa.
- **Card fields (用得上)**: 1-4 items each; `key_findings` 3-6 items with values; `limitations` = those the
  authors state plus clearly labelled `[inferred]` ones (e.g. a randomised vs analysed n mismatch). A field the
  paper does not report: leave it empty and add `{"field", "item", "checked": [ids]}` to `not_reported`.
  You may add domain fields to `card` as extra lists of items (e.g. `population`, `intervention`, `comparator`,
  `outcomes`, `materials`, `model`, `dataset_split`, `metrics`); they are verified and rendered like the others.
- **Knowledge points (知识点)**: concepts, variables (with unit), methods, metrics, datasets/materials, named results,
  abbreviations. One entry per thing: synonyms and the abbreviation go in `aliases`; definition from the paper
  with its anchor; no two entries that contradict each other.
- **Conflicts and gaps (找得回)**: numbers that disagree between abstract, text and tables go to `conflicts` with
  both verbatim statements; never silently pick one, and do not state a conflicted value as plain fact in the
  summary (finalize adds a caveat to every note that uses it). Two different quantities, groups or time points are
  not a conflict (e.g. a whole-sample mean vs one subsample's mean; two schedule statements that add up to the same
  date): `why_same` must hold or the record is dropped. The digest's `gap` lines (a unit announcing a list or
  steps that are absent) are reported by finalize; in the section note say the list is missing from the material. Unreadable/missing material (figure-only data, OCR text, an
  absent section) goes to `not_reported` or is stated in `summary`.
- Never add facts from outside the material (no web, no prior knowledge of the paper).

## Status (computed by finalize; do not override upward)

`answered` = required card fields (question, data, methods, findings, conclusions, limitations) filled or declared
not reported, every non-back-matter section noted in order, every item verified. `partial` = something missing or
unverified (listed in `uncertainties` and `checks.json`). `input_error` = no readable material under /input, or it is encrypted.
`insufficient_evidence` = material has no extractable text (e.g. encrypted, or a scan where OCR failed).

## Exception handling

| situation | what the tools do | what you do |
|---|---|---|
| material.json without section labels | section map INFERRED from cues (or from PDF headings when a PDF is supplied) | give `section_outline` from the text |
| PDF only | page/block anchors `p<page>.<n>`, headings by font/numbering, running headers removed, two-column order fixed | cite `p<page>.<n>`; mention page in text only if useful |
| scanned PDF (no text layer) | OCR (tesseract eng+chi_sim) of the first pages, warning in uncertainties | note OCR limits; `not_reported` for unread pages |
| encrypted / unreadable PDF or no material | `input_error` / `insufficient_evidence` with the reason | report it; do not invent content |
| very long paper (> 14 chunks) | chunk list in digest | read key sections fully, grep the rest, say what was skimmed |
| non-English paper | same pipeline (CJK sentence split) | quotes stay in the paper's language |
| multi-paper pack | one stream, ids keep their prefixes | keep papers apart in `paper`/`summary`; one card per paper is acceptable via `card` items naming the paper |
| figures without data text | captions listed in digest | only what caption/text state; values read from images are not available |

## Files

- `scripts/notes_prepare.py` - step 1 (inventory, section map, chunks, digest, draft deliverable)
- `scripts/notes_lib.py` - loaders (JSON any shape, PDF via PyMuPDF/pdftotext/OCR, docx, text), section roles, cues
- `scripts/notes_show.py` - print paragraphs by id, `--section S03` or `--grep regex` (for verbatim quotes)
- `scripts/notes_finalize.py` - merge, anchor/quote/number verification, coverage, KP de-duplication, rendering
- `templates/notes.template.json` - the two note files' shapes and rules
- `docs/USAGE.md` - inputs, outputs, field dictionary, anchor format, standalone use, troubleshooting
- `docs/METHOD.md` - how section mapping, verification and merging work; boundary vs other tools; limits
- `docs/EVIDENCE.md` - validation and limits; `docs/FAILURES.md` - known failure modes and safeguards
- `README.md` - overview, Chinese quick start, dependencies, formats, limits, maintenance
- `templates/paper_note_template.md`, `templates/review_checklist.md` - reusable note layout and review checklist
- `examples/minimal/README.md` + `examples/minimal/make_example.py` - synthetic end-to-end example (illustrative,
  not a formal case result)
