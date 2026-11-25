# paper-structured-notes: usage

## What it does

Give it one paper; get notes that a reader or a later agent can trust and re-use:

| goal (task focus) | how it is met | where to look |
|---|---|---|
| 对得上 aligned with the paper | section map built from the paper's own headings/labels, one note per section in that order | `section_map.csv`, `notes.md` "Section notes" |
| 留得住 nothing essential dropped | fixed card fields incl. `conditions` and `limitations`; each finding carries its condition | `notes.json.paper_card`, `paper_card_row.csv` |
| 找得回 every note traceable | anchor id + page + verbatim quote, verified by script | `evidence_map.csv`, `checks.json` |
| 用得上 re-usable | JSON + CSV tables, merged knowledge points with aliases, one comparison row per paper | `knowledge_points.csv`, `paper_card_row.csv` |

## Inputs

Anything under `/input` (or `--input DIR`):

- `case.json` (optional but expected): `case_id`, `task_instruction`, `output_contract`, `source`.
- Material, detected by content, not by name:
  - JSON with paragraph-like objects (any nesting; ids from `paragraph_id`/`pid`/`id`/...; text from
    `text`/`content`/...; section from `section`/`heading`/parent `title`; tables from `rows`/`cells`).
    References lists (`references`, `bibliography`) are kept apart.
  - PDF: PyMuPDF blocks (fallback `pdftotext -layout`, then OCR with tesseract for scans).
  - `.docx` (heading styles), `.md`/`.txt`/`.tex` (Markdown headings or IMRaD heading words).
- When a JSON material and a PDF of the same paper are both present, the JSON ids are the anchors and each
  paragraph gets the PDF page where its text is found; if the JSON has no section labels, the PDF headings are used.

## Commands

```bash
S=/skills/weekly-skill/scripts            # or the scripts/ folder next to this file
python3 $S/notes_prepare.py  --input /input --work /app/work --out /app/output
cat /app/work/digest.md; cat /app/work/chunks/chunk_01.md   # ... every chunk
python3 $S/notes_show.py X1-P031 X1-P032 --work /app/work   # exact text for quoting
python3 $S/notes_show.py --grep "accuracy|limitation" --work /app/work
# write /app/work/notes_card.json and /app/work/notes_sections.json (shape: templates/notes.template.json)
python3 $S/notes_finalize.py --work /app/work --out /app/output
```

All scripts are Python 3.8+ standard library; PyMuPDF, poppler and tesseract are used when present.
Output to the terminal is kept under ~3.5 KB per call.

## Anchor format

`<unit id> | <section id> <section title> | p.<page>`, e.g. `X1-P031 | S06 Results | p.5`.
Unit ids: the material's own paragraph id; `p<page>.<n>` for PDF blocks (n = reading order on the page after
running headers/footers are removed); `L<line>` for text files; `para<n>` for docx. `/app/work/units.json` holds the
full text of every unit, so any anchor can be resolved without the original file.

## Field dictionary

Paper card (`notes.json.paper_card`, one list of items per field; an item is `text, ids, quote, condition, value,
verified, quote_check, issues`):

| field | content | machine-checkable | needs a human |
|---|---|---|---|
| research_question | aim / hypothesis / question as stated | anchor, quote | faithful paraphrase |
| background_gap | the gap or motivation the paper claims | anchor, quote | - |
| data | sample, dataset, materials, n, period, setting | numbers traced | representativeness |
| methods | design, measurement, models, statistics | anchor, quote | adequacy |
| conditions | premises: inclusion/exclusion, setting, dose, temperature, split, assumptions | anchor | completeness |
| key_findings | results with values, groups, p/CI | numbers traced | interpretation |
| conclusions | what the authors conclude, with its condition | anchor | over-reach |
| limitations | stated by authors first; inferred ones carry `origin: inferred` | anchor | completeness |
| (every item) `origin` -> `claim_origin` | `author_statement` (default), `cited_prior_work` (a cited study's result or instrument property), `reader_inference` (the note-taker's inference); tagged `[推断/inferred]` / `[引自前人研究/cited]` in notes.md | hedge kept (see below) | whether the label is right |
| (every item) `conflict_ref` | ids of the conflicts whose values the note states; notes.md adds a caveat | yes (shared unit + value) | - |
| `conflicts` | `{kind, item, a_id, a_quote, b_id, b_quote, why_same}`; kind value/arithmetic/unit/figure_ref/label/count/direction/scope/timing; `representation` = same fact worded differently (kept apart) | both quotes verbatim | whether it is a real conflict |
| `material_gap` (uncertainties) | a unit that announces a list/steps absent from the material (truncated input) | yes (prepare) | - |
| future_work | stated next steps | anchor | - |
| (extra keys) | domain fields the agent adds (population, intervention, comparator, outcomes, model, dataset_split ...) | anchor, numbers | - |

`not_reported` (field, item, checked ids) and `conflicts` (item, detail, ids) become `uncertainties`.
Section notes: `sec_id, title, role, range, pages, purpose, summary, points[], link_next`.
Knowledge points: `kp_id, term, type, definition, aliases, ids, quote, verified, alt_definitions`.
Claims (`result.json.claims`, `evidence_map.csv`): every card item and section point as
`claim_id, kind, statement, evidence (verbatim quote), source_id, location, condition, value, verified, checks`.

## Outputs (`/app/output`)

| file | content |
|---|---|
| `result.json` | `case_id`, `status`, `result` (paper, section_map, paper_card, section_notes, argument_flow, knowledge_points, files), `claims`, `uncertainties`, `run_status`, `sources`, `change_log`; plus any other `output_contract` key |
| `notes.md` | human-readable notes: summary, card table, section notes in paper order, knowledge points, review items |
| `notes.json` | the same content as data |
| `evidence_map.csv`, `knowledge_points.csv`, `section_map.csv`, `paper_card_row.csv` | searchable / stackable tables |
| `checks.json` | verification counts, failures, repairs, coverage, elapsed time |
| `source_units.json` | anchor index: every unit id -> page, section, kind, exact text (PDF block ids depend on the extractor version) |
| `paper_card_row.csv` | one fixed-column row per paper, for stacking cards of several papers |

## Status values

`answered`, `partial`, `input_error`, `insufficient_evidence` (definitions in SKILL.md). `partial` always names what
is missing in `run_status.reason` and `uncertainties`.

## Troubleshooting

| message | meaning | fix |
|---|---|---|
| `FAILED ... quote_not_verbatim` | the quote is not in any unit | copy it from the chunk text exactly (or `notes_show.py ID`) |
| `FAILED ... number_not_in_anchor:3.47` | a number in the note is not in the cited units | cite the unit that has it, or drop the number |
| `FAILED ... unit_not_in_anchor:µg/mL` | the unit is not written in the cited units | cite the paragraph that states it or drop the unit |
| `FAILED ... hedge_dropped:'may'` | the quote is hedged but the note is not | keep the hedge (可能/推测/提示) or set `origin: inferred` |
| `FAILED conflict K2 ... quote_not_verbatim` | a conflict side is not a verbatim quote | copy a/b quotes from their units |
| `FAILED ... no_valid_anchor` | ids do not exist | use ids exactly as printed in the chunks |
| `MISSING card fields` | required field empty and not declared | add items or a `not_reported` entry |
| `MISSING section notes: S07` | a section has no note | add `{"sec_id": "S07", ...}` |
| `anchor repaired to X` (change_log) | quote found in another unit; the anchor was moved there | none (logged) |
| `section_outline rejected` | outline ids missing or out of order | use first/last ids from the chunks in paper order |
