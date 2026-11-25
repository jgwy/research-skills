# Evidence tracing and fact verification

Checks claims against supplied sources. Each claim is split into sub-judgements; each gets minimal verbatim evidence
with paragraph, page and sentence, a four-level verdict (supported, partially_supported, contradicted,
insufficient_evidence) and a reason. Conflicts inside or between sources are listed. The agent reads and judges; the
scripts index, retrieve and check every quote.

## Inputs and outputs

- Input folder: `case.json` (`case_id`, `task_instruction`, `output_contract`), a claims list
  (`claims-to-verify.json` or any JSON claims list) and sources (paragraph JSON, PDF, text).
- Output folder: `result.json`, `evidence_cards.md`, `evidence_cards.csv`, `verification_checks.json`
  (field dictionary in `references/method.md`).

## Run

```bash
export EV_INPUT=examples/minimal/input EV_WORK=/tmp/ev/work EV_OUTPUT=/tmp/ev/out   # defaults: /input /app/work /app/output
python3 scripts/ingest.py
python3 scripts/search.py --claim X1              # candidates; --show <PID>, --grep <regex>
cp examples/minimal/verdicts/X1.json /tmp/ev/work/verdicts/     # normally written by the agent
python3 scripts/finalize.py
```

`SKILL.md` is the agent entry point. Its commands use `/skills/weekly-skill`, the folder name the skill is installed
under; use the path of this folder instead when it is installed elsewhere.

## Dependencies

Python 3.8+ standard library. Optional: `pdftotext` (poppler), PyMuPDF or pypdf for PDFs, `pdftoppm` + `tesseract` for
pages without a text layer, python-docx for .docx. No network.

## Limits and reuse

Retrieval is lexical; figures are judged only through captions and text; a verbatim quote does not prove that the
judgement is right. `examples/trapset/` with `scripts/score_run.py` is a synthetic benchmark that can be extended:
add a paragraph, a claim and its gold verdict (`references/benchmark.md`).
