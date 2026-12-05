# Patent and technical literature search skill (patentkit 2.0.0)

Purpose: from patent numbers or a technical topic, locate patents in a supplied corpus (office facsimiles,
exports, records) and related technical papers, with normalised numbers by type, observed family links and
their basis, claim versions, legal-status statements graded by source, and a source authorisation register.
Not a substitute for patent counsel: no drafting, infringement, freedom-to-operate or valuation opinions.

## Files
- `SKILL.md`: agent procedure (start here).
- `scripts/srclib.py`, `scripts/ingest.py`, `scripts/show.py`: inventory; column-aware PDF text (pdftotext -bbox
  word boxes, PyMuPDF fallback; two-column pages read left then right, gutter line numbers dropped); parallel
  OCR of image-only pages in a detached background worker started by ingest.py (pdftoppm + tesseract TSV word boxes, one thread per page, front page first then pages from the end; same column logic), cached per page (atomic writes) so a
  time-limited call resumes; JSON / CSV / RIS exports; boolean query evaluator.
- `scripts/patent.py`: `build` (records, numbers, INID fields, claims, segments, links), `records`, `number`,
  `claims`, `diff`, `topic` (hits with matched terms and abstract snippets, plus near misses with their blocking terms), `check` (patent numbers, DOIs and quotes must exist in the material, incl. bibliographic records; deliverables).
- `examples/minimal/`: invented placeholder front page, answers and illustrative output (marked EXAMPLE).

## Number normalisation (field map)
| form seen | normalised | type |
|---|---|---|
| US 6,900,017 B2 / Patent No.: 6,900,017 | US6900017B2 | grant |
| US 2010/0123456 A1 / Pub. No. | US20100123456A1 | pre-grant publication |
| Appl. No.: 12/345,678 | US12/345678 | application |
| Provisional application No. 60/111,222 | US60/111222 | provisional (priority) |
| PCT/US2004/012345 | PCT/US2004/012345 | PCT application |
| WO 2005/012345 A1, WO 98/12345 | WO2005012345A1, WO1998012345 | WO publication |
| EP 1 234 567 B1 | EP1234567B1 | EP grant |
OCR repair: l/I -> 1, O/o -> 0 inside mostly-digit tokens; repaired numbers are flagged.

## Number roles
Each number is tagged by the nearest preceding INID code or label on the front page: own number ((10)/(11),
Patent No., Pub. No.), own application ((21), Appl. No.), own prior publication ((65)), related application
((60)/(62)/(63), continuation/division text), priority ((30), incl. foreign numbers such as "(SE) 0000 111"),
PCT ((86)/(87)), cited reference ((56), PATENT DOCUMENTS). Export rows map fields by name
(publication_number, application_number, priority, events). Only own/application/priority/related roles create
family links; a cited number creates a citation link only.

## Family and status policy
Observed links only, typed by basis: same publication from two sources (compared field by field incl. main-group classification; export status/family columns found by name); shared application or priority number
(same application or simple-family evidence); one document citing another's number (relation only); family id in
a secondary export (secondary claim); same title (weak). Current legal status is unknown unless a dated official
register extract is supplied; the last observed event (grant date, publication date) is reported with its INID
source; secondary status values are attributed with their export date.

## Source grading
green: official public documents in the material; yellow: secondary exports / aggregators (attribute, verify);
red: login, licence or confidential sources (not accessed; the degraded output is described).

## Standalone usage
```
SK_INPUT=examples/minimal/input SK_WORK=/tmp/w SK_OUTPUT=/tmp/o python3 scripts/ingest.py
SK_INPUT=examples/minimal/input SK_WORK=/tmp/w SK_OUTPUT=/tmp/o python3 scripts/patent.py build
cp examples/minimal/answers.example.json /tmp/w/answers.json
SK_INPUT=examples/minimal/input SK_WORK=/tmp/w SK_OUTPUT=/tmp/o python3 scripts/patent.py check
```
Python 3.8+, stdlib only; pdftotext / pdftoppm / tesseract optional.

## Run records (`scripts/runlog.py`)

Every `result.json` carries three top-level lists, built by the kit from files and logged events (nothing to write):
`sources` (every input file: sha256 prefix, role, the query and date it states, record count, use), `uncertainties`, and
`change_records` (edits of answer files between two kit runs, OCR number repairs, document splits, cross-source conflicts and their handling, topic-query rounds, size cuts). Rows state object,
before, after, reason, who (agent / kit rule / kit check) and the run step. An empty `change_records` means that no
such event happened. The lists are cut to a byte budget and are never dropped by the size cap; the full lists are in
`run_records.json`. A contract key that asks for one of them by name (for example `change_records`) gets the same rows;
content the agent wrote for such a key stays, and the kit rows then sit under `kit_<name>`.

## Limits
Claims are parsed from "What is claimed is" style text (or, without a header, from the last "1. A ..." followed
by "2. ... claim 1"); heavily garbled OCR may split claims wrongly (check with `claims`); an unreadable OCR
number is reported as unreadable, never guessed. Claim comparison: `added_limitation_clauses` splits claim 1 at
";", ":", "wherein", "such that" and lists clauses of the later version with no close (>= 0.75) counterpart in
the earlier one; a person must confirm scope. OCR needs pdftoppm + tesseract; without them image-only pages stay
empty and are reported. Family lists are never exhaustive. Classification codes are taken as printed.

## result.json size cap
`result.json` is kept under about 120 KB (`srclib.cap_result`): case_id and every output_contract key are kept. The analyst's
own answers (`queries`, `analyst_notes`, conclusions) are never shortened; the kit tables in `result.json` are compact
(numbers by role, family groups, status evidence, clause-level claim changes, topic hits, paper list) and the full kit
tables are written to `/app/output/kit_tables.json`. Anything else that has to be cut carries an explicit
"truncated ... full table in <file>" note; the untrimmed result is delivered as `/app/output/result_full.json`.
