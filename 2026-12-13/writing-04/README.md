# context-flag-judgement: usage notes

Purpose: decide, for each script-flagged candidate in a Word manuscript, whether it is an editing problem
(应修改) or a functional academic expression (应保留), with traceable evidence and a handling direction, without
rewriting the text or widening the candidate list.

## Files

| file | version | role |
|---|---|---|
| `SKILL.md` | 4.0 | trigger, workflow, decision test, output fields, exceptions |
| `scripts/extract_candidates.py` | 4.0 | Word/case reader: candidates, highlights, comments, groups, requirements, manuscript view, placeholder result |
| `scripts/finalize.py` | 4.0 | validator and writer of result.json / result.md / run_record.json |

Dependencies: Python 3.8+ standard library (zipfile, xml.etree, json). No python-docx, network or credentials.

## Steps

1. `python3 scripts/extract_candidates.py CASE.json|FILE.docx --work WORK --out OUT [--ids A-1,A-2] [--genre TEXT] [--context N]`
2. Read `WORK/manuscript.md` in full; fill `WORK/decisions.json` from `WORK/decisions_template.json`.
3. `python3 scripts/finalize.py --work WORK --out OUT [--model NAME] [--uncertainty TEXT]`; repeat until exit 0.

## Inputs the reader understands

- case/input JSON with `material.path` or `material.filename` (searched next to the JSON and under `materials/`),
  `material.sha256` (compared with the file read), `case_id`, `candidate_groups` (id, paragraph_anchor, members).
- Word: body paragraphs, tables (author-requirements key/value table; candidate table whose first column is the
  id), yellow highlight or yellow shading, native comments containing one candidate id, bookmarks.
- Candidate id discovery order: `--ids`, candidate table, comments, groups. Locating order: comment range, group
  anchor and members, table excerpt matched against body text, inline id token.

## Limits and failure handling

- Tracked deletions are ignored (accepted-text view). Text in text boxes, headers and footnotes is not indexed.
- A comment that names several ids is treated as a note, not an anchor.
- Unlocated candidate: listed in `exceptions`; finalize reports `partial` until it is answered or excluded.
- Missing Word file: extraction writes an empty packet; finalize reports `unable_to_determine`.
- Quotes are checked whitespace-insensitively against the whole manuscript; a quote found in another paragraph
  has its paragraph number corrected and a note added.

## Self-check before delivery

- Every listed id answered once; group ids once; no new items.
- Each decision names a contextual function, not just the surface form.
- No 应修改 direction deletes a definition, condition, negation scope, method order, ethics clause or evidence
  boundary; every 应修改 lists what must survive.
- Status `success` only when finalize exits 0.

## Reuse

Works for any genre: pass `--genre`, an explicit `--ids` list when the candidate list lives outside the Word
file, and `--context 2` for longer-range context. The decision test in SKILL.md is genre-neutral; author locks
and design notes are read from the requirements table and must be honoured.

## Worked example (`examples/X01/`)

A small synthetic manuscript (four candidates) processed end to end: `case.json` (input descriptor, with the
Word file's sha256), `manuscript.md` (the extraction view of that Word file; the .docx itself is not shipped),
`decisions.json` (hand-written for illustration, not a model run), and the finalize outputs `result.json`,
`result.md`, `run_record.json`. It shows the expected field content and a `success` status; it is not an
evaluation result.

### Repeated candidate anchors

Use candidate_ids or the supplied candidate table to set the scope. For a grouped expression, the extractor records each ordinal in its own display span and retains the single group identifier. Inspect the later cross-reference suggestions and confirm their subject before deciding. A complete quote must be located within one paragraph. Split evidence across paragraphs into separate rows. Disambiguate repeated excerpts with their own paragraph number or nearby distinctive words. Use the same commands as above.
