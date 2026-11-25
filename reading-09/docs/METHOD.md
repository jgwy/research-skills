# paper-structured-notes: method and limits

## 1. Problem chosen

A capable agent can already summarise a paper. What it does not do reliably, run after run and across input shapes,
is (a) keep the paper's own section skeleton when the input has no section labels or is a raw PDF, (b) prove that
each note's anchor and quote are real and that its numbers come from the cited paragraph, (c) declare what the paper
does not report instead of filling it, and (d) leave the notes in a form that the next reader can search and stack.
This skill moves (a), (b) and (d) into deterministic scripts and keeps the agent for reading and judgement.

## 2. Pipeline

1. **Material loading** (`notes_lib.py`). A JSON walker accepts any nesting: an object with a text field becomes
   a unit; ids, section, kind and page are taken from the usual key names; a parent object's `title` becomes the
   section of its children; reference lists are kept apart. PDFs are read as PyMuPDF text blocks with font size and
   weight; running headers/footers (short lines repeated on >= 3 pages, digits normalised) are removed; two-column
   pages are re-ordered left column first; scans fall back to tesseract OCR. Anchors are the material's own ids or
   `p<page>.<block>`.
2. **Section map**. Labelled material: contiguous runs of the same label. PDF: headings = numbered headings in bold
   or larger type, IMRaD heading words, or clearly larger type; equations, table header rows and author-contribution
   lines are rejected by alphabetic ratio, glyph and back-matter rules; everything before the Abstract heading on
   pages 1-2 is front matter. When a JSON without sections comes with a PDF, each paragraph is located in the PDF
   text (three 25-60 character probes) to attach its page, and PDF headings are carried over. Without any labels,
   roles are inferred per paragraph from cue scores and position, smoothed to a monotone IMRaD sequence, and the
   map is marked INFERRED so the agent can override it with `section_outline`.
   Roles come from heading words with a priority order (abstract, back matter, limitations, conclusion, discussion,
   results, introduction, methods); numbered subsections inherit their chapter's role ("4.2 Sample overview"
   under "4. Results" is results).
3. **Reading chunks** of <= 7000 characters in paper order with section markers, so that each `cat` stays under the
   8192-character tool-output limit of common agent runtimes (longer outputs are silently cut to head + tail).
4. **Cue extraction** for the digest: aim, data, condition, limitation and conclusion sentences, defined
   abbreviations (long form trimmed to the words whose initials match), captions. These are pointers for the agent,
   never notes by themselves.
5. **Draft deliverable** at prepare time (extractive, status `partial`), so a valid `result.json` exists from the
   first tool call even if the run is cut off.
6. **Verification at finalize** (`notes_finalize.py`):
   - anchors: ids, id ranges and suffixes are resolved against the unit list;
   - quotes: NFKC, quote/dash/minus unification, whitespace collapse, case-insensitive substring test in the cited
     unit; `...` joins ordered pieces; a quote found in another unit moves the anchor there (logged in `change_log`);
   - numbers: every number in a note and its `value` must appear in the cited units or the quote (small integers
     <= 12 ignored); numbers in a `condition` must appear somewhere in the material; failures name the unit that
     does contain the number, which makes the fix a one-line edit;
   - coverage: required card fields filled or declared `not_reported`; one note per non-back-matter section;
     section notes re-sorted to paper order;
   - knowledge points: merged when term or alias match after normalisation (case, plural, abbreviation <-> long form
     from the text); differing definitions kept as `alt_definitions`.
7. **Rendering**: `notes.md` (human), `notes.json` (machine), CSV tables, and `result.json` with every
   `output_contract` key (unknown keys are mapped by name: deliverable/result, evidence/claims, uncertainty, facts,
   change log, status).

## 3. What is machine-checked and what is not

Machine-checked: anchor existence, quote verbatim in the anchor, number traceability, section coverage and order,
duplicate knowledge points, presence of every contract key. Human (or a second reader) must still judge: whether a
paraphrase is faithful, whether the chosen findings are the important ones, whether limitations and conditions are
complete, and section roles when the map was inferred. `result.json.uncertainties` ends with this split.

## 4. Additions in 1.1.0-1.2.0 (see FAILURES.md)

- **Cross-check lines**: prepare groups sentences that state the same kind of fact in different paragraphs
  (study period / dates, sample flow: enrolled, randomised, analysed, excluded; baseline measurements) and puts them
  side by side in the digest, so disagreements are compared instead of merged.
- **Unit check**: a unit written in a note (µg/mL, kg, °C, mmol/L ...) must occur in the cited
  paragraphs or the quote; invented units fail verification.
- **Metadata line**: title, authors, journal, year, DOI from the material's own metadata block.
- **Primary anchor = quoted paragraph** and **shipped anchor index** `source_units.json`.
- **Outline for unlabelled material**.

## 4b. Additions in 1.2.4

- Claim origin per note (author statement / cited prior work / reader inference), rendered as a tag and a CSV
  column, so that unlabelled inferences and prior-study properties are not presented as this paper's results.
- Structured conflicts with two verified verbatim statements and a same-quantity line; representation differences
  kept apart; notes that state a conflicted value carry an inline caveat.
- Material gaps: units that announce a list absent from the material are reported as truncated input.
- Hedge check: a note that drops the hedge of its own quote fails on the first finalize pass (later passes report
  it as a review item, so a false alarm cannot hold the run in a loop).

## 5. Boundary vs existing tools

| tool | what it does well | what it does not do that this skill does |
|---|---|---|
| general chat model / base agent | fluent summaries, often accurate prose | no guarantee that an anchor or quote exists; numbers not traced; no structure fixed across papers |
| reference managers (Zotero, EndNote) notes / annotations | store highlights with page numbers | no section map, no field card, no conflict detection, no check that a note says what the highlight says |
| PDF summarisers (one-shot abstractive) | quick overview | generic template instead of the paper's own order; no per-claim provenance |
| knowledge-graph / literature-mining extractors | entity lists | no reading of argument order, conditions or limitations; no human-readable section notes |

What remains for people: whether paraphrases are faithful (this is where errors occur), whether
the chosen findings are the important ones; `templates/review_checklist.md` turns that into a 10-minute check.

## 6. Evidence

Validation and input-fault tests are in `docs/EVIDENCE.md`; failure modes and safeguards in `docs/FAILURES.md`.

## 7. Known limits

- Figure contents are not read (a text-only model is assumed); only captions and text about figures are used.
- PDF heading detection relies on numbering, font size/weight or heading words; papers with unnumbered same-size
  headings fall back to coarser sections.
- Inferred section maps (no labels, no PDF) are heuristic; they are flagged for review.
- Number tracing is lexical: a correct rounding or unit conversion by the agent is reported as a failure.
- Multi-paper packs are handled as one stream; per-paper cards are up to the agent.

## 8. Maintenance

Version 1.2.4 adds section 4b. 1.2.0: cross-check lines, unit check, metadata line, primary anchor fix, anchor
index. 1.1.0: 1.0.0 plus two changes that act only on material without section labels
(closing conclusion/limitation blocks detected; agent outline required). 1.0.0: first release. Scripts are standard-library Python with optional PyMuPDF / poppler / tesseract.
Re-run `examples/minimal/make_example.py` after any change; it must end with `status=answered ... DONE`.
