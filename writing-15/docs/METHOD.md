# Method, scope, limits (revkit 1.0.0)

## Problem
Agents revising a long manuscript tend to (a) rewrite or drop neighbouring text while "annotating",
(b) quote the source loosely or invent numbers, (c) describe a version history or an error test instead of
performing one, and (d) list terms mechanically without checking them against methods and results. Each of
these is hard for a reviewer to detect without re-reading the whole document.

## Approach
1. Treat the manuscript as an ordered list of immutable blocks with stable ids and sha256 hashes
   (`blocks.json`). Edits are new annotation blocks inserted after a target; original blocks can never change.
2. Every change passes a gate before it enters the state: target must be a workorder target; each quotation
   must be an exact substring of a supplied block, reference entry or source file (whitespace and typographic
   quotes normalised, recorded as the match type); each number in the new text must occur in a verified quote
   or the target. Refusals are logged with the state hash before and after.
3. Versions are append-only: accept -> new version; rollback -> a new version equal to an old one (history is
   kept); reapply -> a new version. `cycle` proves the round trip by hash equality.
4. Export renders from the state only, so the manuscript, diff, evidence map and result.json cannot disagree.
   Fidelity check: every original block text must appear verbatim in the revised Markdown; ids and order of
   original blocks must equal v0.

## Inputs recognised
- JSON with paragraph objects (`paragraph_id|block_id|id` + `text|content|body`), nested chapters, and
  `references[{ref_id,text}]`.
- Markdown / text / TeX chapters with id markers: `<!-- ID -->`, `[ID] text`, `{#ID}`, `**ID**`, `ID: text`,
  `% ID`, `\label{ID}`. Files of one directory form one document in natural filename order.
- DOCX (python-docx or raw XML), PDF and HTML as source text for quotations; PDF/plain text paragraphs as a
  last-resort manuscript (synthetic ids `<case>-B###`).
- The manuscript is the candidate with most workorder targets, preferring editable chapter files over JSON;
  other candidates become source copies and are compared paragraph by paragraph (copy conflicts).

## Size limits
Exercised on chapter-length manuscripts. Commands print at most ~4 KB; `context` truncates a
block at 3,000 characters (full text stays in `blocks.json`). Designed for up to a few thousand blocks; the
quote search is linear in corpus size.

## Known failure modes
- Id patterns outside the list above are not detected; then ids are synthetic and the targets appear missing
  (reported, never substituted).
- The consistency inventory is heuristic: abbreviation detection needs "Long form (ABBR)"; spelling variants are
  hyphen/space variants only; figure/table detection needs "Fig N" / "Table N".
- The number gate cannot tell whether a quoted number is used with the right meaning; the reviewer must read
  the annotation against its quotes (both are side by side in the evidence map).
- DOCX/PDF previews depend on pandoc / LibreOffice / LaTeX / reportlab being installed; otherwise HTML only.

## Maintenance
Single file `scripts/revkit.py`, stdlib only, Python >= 3.8. Self-test: `bash tests/selftest.sh`.
