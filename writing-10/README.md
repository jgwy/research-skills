# revision-response-kit

A skill for one revision round of a manuscript: it turns a baseline manuscript and a list of reviewer/editor comments
into a revised manuscript, a point-by-point response letter, verifiable change locations, tracked changes, an evidence
checklist and a structured `result.json`. The author (a person or an agent) writes the revised text and the answers;
`scripts/rr_kit.py` compares, locates, checks and renders.

## Inputs

- `case.json` in the input directory (`/input` by default) with the task instruction, the `output_contract` keys and
  the list of `materials`; the manuscript and the comments as Markdown, text, JSON, DOCX or PDF files.
- Files the author writes in the work directory: `meta.json`, `revised.md` (the whole revised manuscript),
  `responses_*.md` (one section per comment id) and `plan_*.json` (decisions, change quotes, evidence status).
  Formats: `SKILL.md`, steps 4 and 5.

## Run

```bash
export RR_INPUT=/path/to/input RR_WORK=/path/to/work RR_OUT=/path/to/output   # defaults: /input, /app/work/rr, /app/output
python3 scripts/rr_kit.py init              # index the material, skeleton result.json
python3 scripts/rr_kit.py show comments     # comments with ids; also: show manuscript
python3 scripts/rr_kit.py build             # after writing the files above: checks + all outputs; repeat after fixes
python3 scripts/rr_kit.py check             # the same checks without rewriting outputs
python3 scripts/rr_kit.py render            # PDF and PNG previews of the DOCX files
```

A complete small example (synthetic) is in `examples/minimal/`; `bash tests/selftest.sh` runs it end to end.

## Outputs

| file | content |
|---|---|
| `result.json` | contract keys, letter and revised manuscript inline, locations, open items, status, verification |
| `revised_manuscript.md` / `.docx` | the revised manuscript |
| `response_letter.md` / `.docx` | answers with decisions and computed locations |
| `revised_manuscript_tracked.docx` / `.md` / `.html`, `manuscript.diff` | the changes |
| `evidence_checklist.md`, `facts_table.json`, `evidence_map.json`, `change_log.json`, `revision_ledger.json` | evidence needs, baseline numbers, change-to-source map, change log |
| `commitment_ledger.md` | only when the plan names promises from an earlier round |

## Dependencies

Python 3.8+ standard library. Optional: pandoc or python-docx for the clean DOCX files (a standard-library writer is
the fallback), `pdftotext` or PyMuPDF to read PDF material, LibreOffice or pandoc for PDF previews (fallback: plain-text PDF), `pdftoppm` for PNG previews.

## Failures and limits

Build errors are printed with the comment id and keep the status `partial`; missing evidence is listed as open and
never filled in. The kit runs no experiments, searches no literature and does not judge scientific correctness. See
`docs/EVIDENCE.md` (what is verified, limits) and `docs/METHOD.md` (method and rules).

## Reuse

`resources/comment_taxonomy.md`, `resources/review_checklist.md` and `templates/response_letter_template.md` can be used
without the kit. Phrase patterns and checks are regular expressions and functions in `scripts/rr_kit.py`; rerun
`tests/selftest.sh` after a change.
