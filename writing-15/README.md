# thesis-revision-workbench (学位论文与长文档写作)

An agent skill for chapter-level edits of long manuscripts. The model writes editorial annotations for the paragraphs a
work order names; `scripts/revkit.py` imports the manuscript with paragraph ids, verifies quotes and numbers, keeps
versions and exports the revised manuscript with receipts. Original blocks are never changed.

## Inputs
`case.json` with a work order naming target paragraphs, and the manuscript as JSON paragraph objects, Markdown/text/TeX
with id markers, DOCX, or PDF/HTML as source text (`docs/METHOD.md` lists the recognised forms).

## Outputs
`result.json`, `manuscript_revised.md/.docx/.pdf` with page previews, `revised_source/` (original files with
annotations inserted), diff and version history, `evidence_map.json/.csv` and `receipts/` (import, consistency,
rollback cycle, fault injection).

## Run
An agent follows `SKILL.md`. By hand:

```bash
export REVKIT_INPUT=/path/to/case REVKIT_WORK=/path/to/work REVKIT_OUT=/path/to/out
python3 scripts/revkit.py init            # then context, propose, accept/reject, diff, cycle, faults, consistency
python3 scripts/revkit.py export --notes notes.json
```

A full synthetic run: `examples/minimal/README.md`. Self-test: `bash tests/selftest.sh`.

## Dependencies
Python 3.8+ standard library, single file. Optional: pandoc, LibreOffice, pdftotext, pdftoppm, python-docx. No network.

## Limits
The gates check that quotes are verbatim and numbers are traceable, not that a quoted number is used with the right
meaning. The consistency inventory is heuristic. Without a converter only Markdown and HTML are produced. Failure modes:
`docs/METHOD.md`.

## Reuse
`templates/` holds the proposal and notes formats; `docs/CHECKLIST.md` works without the scripts. Id patterns and work
order fields are parsed in `revkit.py`.
