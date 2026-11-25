# Usage — evidence-ledger-writer v1.4.3

## Requirements
- Python >= 3.8, standard library only. No network access needed or used.
- Optional (auto-detected, each with a fallback): `pdftotext`/`pdftoppm` (poppler) for PDF text and PNG previews,
  PyMuPDF or pypdf as PDF fallbacks, `pandoc` for DOCX (fallback: built-in minimal DOCX writer), LibreOffice
  `soffice`, Chromium or `pandoc + xelatex` for the PDF preview (fallback: HTML preview, noted in change_log).

## Inputs
| path | content |
|---|---|
| `/input/case.json` | `case_id`, `task_instruction`, `output_contract`, optional `source`, organizer blocks, inline drafts |
| `/input/**` | material: `material.json` (paragraph ids kept), PDF, DOCX, JATS XML, TXT/MD, CSV/TSV, images (listed) |

Any JSON list of objects with a text-like field (`text`, `content`, `paragraph` ...) is indexed; ids are taken from
`paragraph_id`/`id`/... when present, otherwise generated (`<file>-p<page>-NNN`). `task.md` in /input is not indexed.

## Commands
```bash
KIT=/skills/weekly-skill/scripts/evidence_kit.py
python3 $KIT init            # index + case_brief.md + sources.md + constraints_suggested.json + skeleton result.json
python3 $KIT show N           # page N of the material (<= 7000 chars)
python3 $KIT outline N        # long material: one line per block
python3 $KIT get ID ID ...    # full text of chosen blocks
python3 $KIT find "keyword"  # search blocks
python3 $KIT check           # validate ledger.json (+ draft.md); numbered ERROR/WARN list
python3 $KIT build           # check + deliverables + result.json + previews + verification_report.md
# local paths: add --input DIR --work DIR --out DIR (or env EK_INPUT / EK_WORK / EK_OUT)
```

## Files the agent writes
- `/app/work/claims.jsonl` (one claim per line, appended in batches) + `/app/work/ledger_meta.json`; or a single
  `/app/work/ledger.json` — schema in `templates/ledger_template.json`; rules in `reference/strength_rubric.md`.
  Optional `constraints` list overrides the auto-detected ones; types: `length` (min, max, unit zh_chars|words|chars),
  `sections` (required headings), `min_count` (field, min), `contains` (all), `manual` (status, evidence).
- `/app/work/draft.md` — Markdown manuscript; each factual sentence ends with `[Cn]` tags.

## Outputs (`/app/output`)
| file | content |
|---|---|
| `result.json` | every output_contract key + `case_id`, `status` (complete / partial / failed), `uncertainty`, `verification` (errors, stats, constraint PASS/FAIL), `run_report` |
| `deliverable.md` / `.docx` / `.html` / `.pdf` (+ `_page-1.png`) | claim list, evidence table, manuscript, sources, gaps/conflicts/confirmations, revision log |
| `manuscript.md` | the manuscript alone (editable) |
| `evidence_table.csv` | one row per claim × evidence item (UTF-8 with BOM, opens in Excel) |
| `verification_report.md` | all findings, constraint results, render notes, and the re-run command |

## Self-check
`bash tests/run_selftest.sh` builds the EXAMPLE cleanly and verifies that seven seeded faults (paraphrased quote, wrong
anchor, causal wording on a weak claim, generalisation from one source, changed number, flipped sign, untagged invented fact) are
caught.

## Minimal example (EXAMPLE ONLY — synthetic)
`examples/minimal/input/` (case.json + material.json), `examples/minimal/work/` (ledger.json, draft.md) and
`examples/minimal/output_excerpt.md` (a truncated excerpt of what `build` produces). Reproduce the full outputs in a
scratch directory (the skill directory may be read-only):
```bash
SK=/skills/weekly-skill; T=$(mktemp -d); cp -r $SK/examples/minimal/input $T/input
python3 $SK/scripts/evidence_kit.py init --input $T/input --work $T/work --out $T/out
cp $SK/examples/minimal/work/ledger.json $SK/examples/minimal/work/draft.md $T/work/
python3 $SK/scripts/evidence_kit.py build --input $T/input --work $T/work --out $T/out && ls $T/out
```

## Code layout
`scripts/evidence_kit.py` is the only entry point (`python3 scripts/evidence_kit.py <command>`, any cwd). It imports
sibling modules: `ek_util.py` (I/O, normalisation, number matching, sentence/tag parsing), `ek_ingest.py` (source
ingestion, anomaly scan, `init`), `ek_pages.py` (`show`, `outline`, `get`, `find`), `ek_check.py` (`check`),
`ek_constraints.py` (length/count constraints), `ek_build.py` (`build`, renderers, result.json). Stdlib only.

## Maintenance
Version 1.4.3 (2026-11). Validation and limits: `docs/EVIDENCE.md`. Extend `reference/wording_lexicon.json` for new languages/fields; keep lists specific.
Known limits are in `docs/METHOD.md`.
