# Usage

## Requirements
Python >= 3.8, standard library only. Optional, used when present: `pdftotext` (poppler) or PyMuPDF / pypdf /
pdfminer for PDF text; LibreOffice (`soffice`), Chromium/Playwright or pandoc + xelatex for the PDF preview;
`pdftoppm` for the PNG preview. Nothing is downloaded; no network access is needed.

## Inputs (material checklist / 输入材料清单)
| input | required | notes |
|---|---|---|
| `case.json` | yes | `case_id`, `task_instruction`, `output_contract`; optional `organizer_workorder` (sections, draft size, months, unit cap, goals, required files, limits) |
| work order file (`*workorder*.json`, `*guideline*.json`) | optional | merged with the inline block |
| source papers / notes | yes (>= 1) | `material.json` with paragraph ids (preferred), PDF, XML/HTML, DOCX, TXT/MD |
| applicant's own results, platform proof, real funder guideline | optional | when absent (usual case) the draft lists them as human-confirmation items instead of inventing them |

## Commands
```bash
S=/skills/weekly-skill                         # or the directory of this skill
python3 $S/scripts/gp_prep.py --case /input/case.json --work /app/work/gp --out /app/output
#   -> /app/work/gp/digest_part_*.md (read), constraints.json, sources.jsonl, facts_candidates.md
#   -> /app/output/result.json skeleton (status in_progress)
# write /app/work/gp/proposal_src_1_plan.md, proposal_src_2a_text.md, proposal_src_2b_text.md
#   (format: templates/proposal_src.md; all proposal_src*.md files are read in name order)
python3 $S/scripts/gp_build.py --work /app/work/gp --out /app/output --case /input/case.json      # check + render
python3 $S/scripts/gp_build.py ... --final       # also render PDF/PNG even if ERRORs remain
```
Exit code of gp_build.py: 0 no ERROR, 2 ERRORs remain (outputs still written, `status: partial`), 3 no src file.

## Outputs
See the table in SKILL.md. `result.json` always contains `case_id` and every key of the case's `output_contract`
(read at run time, so other contract shapes are kept), plus `status`, `uncertainty`, `checks`, `boundaries`, `runtime`.

## Using it by hand (without an agent)
Write the three src files yourself in any editor, run gp_build.py, and read `check_report.md`; it is a linter for a
proposal draft: unanchored paragraphs, numbers that are not in the sources, superlatives, plan inconsistencies.
The checklist in `references/checklist.md` lists every check code and the judgement items it cannot automate.

## Self-test
```bash
cd $S/examples/minimal && python3 ../../scripts/gp_prep.py --case input/case.json --work /tmp/gp_ex/work --out /tmp/gp_ex/out \
  && cp src/*.md /tmp/gp_ex/work/ && python3 ../../scripts/gp_build.py --work /tmp/gp_ex/work --out /tmp/gp_ex/out --case input/case.json
```
Expected: `ERROR=0`, `claims_verified=4/4`, `units=50/50`. The example material is synthetic (EXAMPLE ONLY).

## Limits
- The checker verifies traceability and consistency, not scientific merit; judgement items are in the checklist.
- Quote matching is exact after normalisation (case, spaces, dashes, ligatures); paraphrased quotes fail by design.
- Number audit compares numeric tokens; Chinese-numeral multiples and shares (三倍, 两成) are refused (CN_NUMERAL) so
  they get rewritten in digits; other Chinese-word numbers are not audited.
- The abstract-vs-body consistency scan only finds numbers missing from the main text; a conflict whose value also
  appears elsewhere for another quantity is not detected.
- Applicant-claim detection is pattern-based (我们/本团队/申请人 + 已/完成/具备…); negations (而非/并非) are exempt.
