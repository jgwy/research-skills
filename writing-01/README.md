# evidence-locked-paper-writer

A Skill for academic paper writing tasks built from supplied material (`/input/case.json` + `material.json`,
PDF, DOCX, JATS XML, CSV, TXT or XLSX). The agent drafts the manuscript section by section; every factual sentence
carries a source anchor such as `{{M01-P012}}`. Scripts then check each number and citation against the anchored
material and produce an editable manuscript with an evidence trail. `SKILL.md` is the agent's run recipe; this file
is for people.

## What it adds over writing directly
1. **Material index**: every paragraph, table, caption and reference gets a stable id; the case's own `M01-P012`
   ids are kept. intake.py prints the task, plan, detected gaps and reference list itself, and the material in at
   most a few parts of <= 22 KB (whole when small), so the agent needs one or two read calls.
2. **Anchored drafting**: every factual sentence carries `{{unit-id}}`. Numbers, units, n, p-values and captions
   come only from the anchored units.
3. **Deterministic checker** (`check.py`, run inside `build.py`):
   - each number against its anchored paragraph: exact, rounded, unit mismatch or unsourced; a number found in
     another paragraph is re-anchored automatically and marked "anchor auto-corrected" in the evidence map;
   - derived numbers written as `{{calc: …}}`, recomputed;
   - each citation against the material reference list and against the citation markers inside the anchored
     source paragraph (claim–citation binding);
   - required sections and length;
   - abstract numbers missing from the body;
   - causal or novelty wording that the source doesn't use, undefined acronyms, placeholders and invented DOIs.
4. **Gap detection at intake**: missing reference list, figures cited without a caption, images without
   captions, and files named in the case but not supplied.
5. **Editable outputs with a review trail**:
   - `manuscript.md`, `.docx` and `.pdf`, plus a PNG preview and `manuscript_annotated.md`;
   - `evidence_map.csv/json` (claim -> unit -> location -> source quote picked by the script);
   - `preserved_facts.json`;
   - `change_log.md/json`, with a PASS/FAIL checklist of the case requirements and the human confirmation items;
   - `revision_diff.md` (revise mode), `check_summary.json` and a compact `result.json` (every `output_contract`
     key, kept under ~56 KB with the full manuscript text; the complete tables stay in the files above).
6. **A bounded run**: about 8-12 tool calls. build.py ends with one verdict line (DONE / ONE fix round / FINAL),
   allowing at most one fix round, and says FINAL after 480 s.

## Local use
```bash
export W01_INPUT=/path/to/case_dir W01_WORK=/tmp/w01/work W01_OUTPUT=/tmp/w01/output
python3 -B scripts/intake.py          # index + plan.json + early result.json; prints digest and what to read
# write $W01_WORK/draft/01_*.md ... in the syntax described in SKILL.md
python3 -B scripts/build.py           # check + all deliverables + result.json
bash tests/selftest.sh             # synthetic example: clean draft has 0 errors; seeded errors are caught
```
Environment variables:
- `W01_PART_BYTES`: material chunk size, default 22000.
- `W01_SOFFICE_TIMEOUT`: LibreOffice limit in seconds, default 35.
- `W01_NO_PREVIEW=1`: skip PDF/PNG rendering.

## Files
- Entry points: `scripts/intake.py`, `scripts/check.py`, `scripts/build.py`, `scripts/finalize.py`.
- Libraries: `scripts/common.py`, `scripts/draftlib.py`, `scripts/docxwriter.py`, `scripts/caseio.py`.
- Python 3 standard library only. The scripts use pdftotext, PyMuPDF, python-docx, LibreOffice and pandoc when
  present, and fall back to the next option when one is missing. For example, the PDF preview is tried with
  LibreOffice, then PyMuPDF, then pandoc.
- `templates/section-contracts.md`: what each section must contain, with Chinese and English headings.
- `references/method.md`: method, checks and limits.
- `examples/minimal/`: a labelled synthetic example, not a test case.
- `tests/selftest.sh`: the self-test.
- `VALIDATION.md`: what is checked, what is not, known failure modes.

## Limits
- The checker verifies traceability, not scientific correctness. A sentence anchored to the right paragraph can
  still misread it. Interpretive sentences (`{{inference}}`) are not checked beyond numbers and wording flags.
- Number matching is lexical with unit normalisation. Unit conversions must be written as `{{calc}}`, or they
  are flagged.
- Figure content is not read by the scripts. The agent must look at images itself; unread figures are listed as
  human confirmation items.
