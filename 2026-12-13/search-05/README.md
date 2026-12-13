# Study quality appraisal and independent review

The main command and compact procedure are in SKILL.md. [Second reading](references/second-reading.md) describes the offline review, exact passage lookup and decision export. [Multi-part judgments](references/claims.md) gives examples of the reasoning policy. Python 3.10 or later is sufficient for text and JSON. For PDFs install Poppler or PyMuPDF. Keep the source files and exported notes in the authorized working directory.

## Alternate full-document workflow

# Study quality appraisal skill

Purpose: for each supplied paper, a dimension -> judgement -> evidence -> grade table in which every judgement
points to a verbatim sentence with page / section / sentence locator, missing reporting is recorded as
`not_reported` (abstention), and the overall risk grade follows a stated rule. It is an appraisal aid, not peer
review, fact checking or a clinical / policy decision.

## Files
- `SKILL.md`: agent procedure (start here).
- `scripts/ingest.py`, `scripts/srclib.py`, `scripts/show.py`: inventory; PDF (pdftotext, OCR fallback), XML/HTML,
  text, and Crossref / Europe PMC records (abstract-only documents).
- `scripts/appraise.py`: `index` (sentence index, sections, design guess), `items` (checklist with candidate
  sentences), `show` / `grep` (navigation), `check` (quote verification, grading, deliverables).
- `scripts/checklists.json`: 8 condensed checklists (RCT after RoB 2 domains; observational after ROBINS-I / NOS;
  systematic review after AMSTAR 2; diagnostic after QUADAS-2; lab/animal after ARRIVE / SYRCLE; computational;
  qualitative after CASP / COREQ; case report after JBI), each plus shared design (D1, D2), evidence
  sufficiency (S1-S3; S4 for randomised trials) and reporting (R2-R5) items. Item = id, dimension, question, evidence needed, cue words.
  These are condensed paraphrases for screening-level appraisal, not the official instruments.
- `examples/minimal/`: invented input, appraisal file and illustrative output (marked EXAMPLE).

## Grading rule
Overall from bias items: high if any item is high or >= 3 are some_concerns / not_reported; some_concerns if any
is some_concerns / not_reported; low if all are low; a document supplied only as an abstract is
insufficient_evidence, with the provisional rule result shown. The agent may disagree only with an explicit override reason; the rule
result is always reported.

## Review loop
`review_sheet.csv` has blank columns for a second reviewer (agree / reason), adjudication and a checklist change
proposal, so that disagreements become checklist improvements (new item text or evidence requirement) instead of
one-off fixes.

## Standalone usage
```
SK_INPUT=examples/minimal/input SK_WORK=/tmp/w SK_OUTPUT=/tmp/o python3 scripts/ingest.py
SK_INPUT=examples/minimal/input SK_WORK=/tmp/w SK_OUTPUT=/tmp/o python3 scripts/appraise.py index
cp examples/minimal/appraisal.example.json /tmp/w/appraisals/D01.json
SK_INPUT=examples/minimal/input SK_WORK=/tmp/w SK_OUTPUT=/tmp/o python3 scripts/appraise.py check
```
Python 3.8+, stdlib only; pdftotext / tesseract optional.

## Run records (`scripts/runlog.py`)

Every `result.json` carries three top-level lists, built by the kit from files and logged events (nothing to write):
`sources` (every input file: sha256 prefix, role, the query and date it states, record count, use), `uncertainties`, and
`change_records` (edits of appraisal files between two kit runs, grade overrides, designs that differ from the script guess, opinion checks, duplicate studies). Rows state object,
before, after, reason, who (agent / kit rule / kit check) and the run step. An empty `change_records` means that no
such event happened. The lists are cut to a byte budget and are never dropped by the size cap; the full lists are in
`run_records.json`. A contract key that asks for one of them by name (for example `change_records`) gets the same rows;
content the agent wrote for such a key stays, and the kit rows then sit under `kit_<name>`.

## Limits
Sentence splitting of two-column PDFs can merge or split sentences (quotes are checked against the sentence and
its neighbours). Design detection is keyword-based and must be confirmed by the agent. Figures are not read.
