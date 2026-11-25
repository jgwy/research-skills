# grant-proposal-evidence-chain (基金申请书 七要素 + 可核验证据链)

An agent skill that drafts the seven elements of an NSFC-style grant proposal (立项依据, 科学问题, 研究目标, 研究内容,
创新点, 技术路线, 研究基础与可行性) from supplied papers and a work order. The model writes structured source files;
scripts verify quotes, numbers, attribution and plan consistency and render every output from them.

## Inputs
`case.json` (task, `output_contract`, optional work order), source papers or notes as `material.json` with paragraph
ids, PDF, XML/HTML, DOCX or TXT/MD. Details: `docs/USAGE.md`.

## Outputs
Annotated and clean draft (`proposal.md`, `proposal_clean.md`), Word/HTML/PDF/PNG versions, `evidence_map.csv`,
`plan_matrix.csv`, `check_report.md/json`, `change_log.md` and `result.json` with every `output_contract` key.

## Run
An agent follows `SKILL.md`. By hand:

```bash
python3 scripts/gp_prep.py --case CASE.json --work WORK --out OUT
# write WORK/proposal_src_*.md (format: templates/proposal_src.md)
python3 scripts/gp_build.py --work WORK --out OUT --case CASE.json [--final]
```

Self-test on the synthetic example: `docs/USAGE.md`.

## Dependencies
Python 3.8+ standard library. Optional: pdftotext, PyMuPDF, pypdf or pdfminer (PDF text); LibreOffice,
Chromium/Playwright or pandoc + xelatex (PDF preview); pdftoppm (PNG preview). No network.

## Limits
The checks cover traceability and consistency, not scientific merit. Applicant results, platform, team and the real
funder guideline are listed as human-confirmation items, never invented. See `EVIDENCE.md`.

## Reuse
`gp_build.py` works as a linter for hand-written proposal sources; `references/checklist.md` lists every check code and
the judgement items. Section list, size range, months, unit cap and number of goals are read from the work order.
Design: `docs/METHOD.md`. History: `CHANGELOG.md`.
