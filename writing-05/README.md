# evidence-ledger-writer

Agent Skill for evidence-driven academic writing (文献证据驱动写作): from supplied papers or drafts it produces a claim
list, an evidence table and a manuscript in which factual sentences are tagged with claims, and each supported claim has a verbatim
quote at a source block id, a support verdict and an A-D strength grade. It also audits and corrects a supplied draft.

## Use

With an agent: install the folder as a skill; the agent follows `SKILL.md`. By hand (any machine with Python 3.8+):

```bash
KIT=scripts/evidence_kit.py
python3 $KIT init  --input IN --work W --out OUT    # index the sources, write the brief and an early result.json
python3 $KIT show 1 --input IN --work W --out OUT   # read the material page by page (also: outline, get, find)
# write W/claims.jsonl + W/ledger_meta.json (or W/ledger.json) and W/draft.md
python3 $KIT check --input IN --work W --out OUT    # numbered ERROR/WARN list
python3 $KIT build --input IN --work W --out OUT    # checks + all deliverables
```

Input: a directory with `case.json` (`case_id`, `task_instruction`, `output_contract`) and the material: `material.json`
(paragraph ids kept), PDF, DOCX, JATS XML, TXT/MD, CSV/TSV. Defaults: `/input`, `/app/work`, `/app/output`.

Output: `deliverable.md` (+ `.docx`, `.html`, `.pdf` when a renderer exists), `manuscript.md`, `evidence_table.csv`,
`verification_report.md`, `result.json` (every `output_contract` key + status, uncertainty, verification).

## How it works

`init` indexes every source block under a stable id and scans for source anomalies; the writer fills the claim ledger;
`check` tests quotes, block ids, numbers, wording against grade, and tags; `build` repeats it with the constraints
and assembles the outputs.
Details: `docs/METHOD.md`; all options: `docs/USAGE.md`.

## Dependencies

Python standard library only. Optional, auto-detected: poppler, PyMuPDF or pypdf (PDF text), pandoc, LibreOffice,
Chromium or xelatex (previews). No network access.

## Limits

Verdicts and grades are the writer's judgement; lexicon checks are heuristic (English and Chinese); numbers are matched
as values without units; reference metadata are not verified online. See `docs/EVIDENCE.md` and `docs/METHOD.md`.

## Reuse and extension

`reference/wording_lexicon.json` (wording lists, add languages or fields), `reference/strength_rubric.md` (grading
rules), `templates/` (ledger schema, sentence patterns). Self-test: `bash tests/run_selftest.sh`. Example:
`examples/minimal/` (synthetic).
