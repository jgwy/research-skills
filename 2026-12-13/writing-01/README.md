# grounded-paper-writer

A light-touch Skill for academic paper writing, rewriting and revision built from supplied material
(`/input/case.json` with material.json, PDF, DOCX, JATS XML, CSV, TXT, XLSX, BibTeX or RIS). The agent writes and
revises the manuscript in its own way; the Skill adds a material reader, a source-grounding check and writing rules.
`SKILL.md` is the agent's guide; this file is for people.

## What it adds over writing directly
1. **Material reader** (`scripts/read_material.py`): one command prints every material unit with a stable id
   (PDF text layer, DOCX paragraphs, CSV rows, JATS XML, XLSX strings, BibTeX/RIS entries, OCR text of images), the
   reference list, and detected gaps (figures without images, files named but missing, bibliography entries lacking
   author/title/venue/year/volume/pages/DOI). An author draft supplied for revision is marked as such, not as evidence.
2. **Source-grounding check** (`scripts/ground.py manuscript.md`): every sentence is matched to its two most similar
   material units. It reports numbers found in no material unit, numbers that are simple derivations (difference,
   ratio, percent change) with their formula, scope/causal/rationale words (only, all, because, therefore, which
   accounts for, 均, 因此 ...) that the source text does not use, and sentences with almost no overlap with any
   material. Output: `grounding_sheet.md` (flagged sentences beside their sources) and `grounding_map.csv`
   (every sentence -> unit id, file, location, number status), the starting point of the evidence map.
3. **Contract check** (`scripts/check_result.py`): result.json parses, case_id matches, every output_contract key is
   present and non-empty, named files exist, the docx opens and shows its heading styles.
4. **Word revision tools** (`scripts/word_map.py`, `scripts/word_delivery.py`): exact, style-preserving edits of an
   author's DOCX.
5. **Writing rules** in SKILL.md: the material as the only witness, claim strength, no padding, conflicts and
   gaps made visible, references never completed.

## Local use
```bash
export W01_INPUT=/path/to/case_dir W01_WORK=/tmp/w/work W01_OUTPUT=/tmp/w/output
python3 -B scripts/read_material.py            # digest with unit ids; index in $W01_WORK/index
python3 -B scripts/ground.py $W01_OUTPUT/manuscript.md
python3 -B scripts/check_result.py
bash tests/selftest.sh                         # synthetic example: clean text passes, seeded defects are flagged
```
Python 3 standard library; python-docx, pdftotext/PyMuPDF and tesseract are used when present.

## Files
- `scripts/read_material.py`, `scripts/ground.py`, `scripts/check_result.py`, `scripts/word_map.py`,
  `scripts/word_delivery.py`; libraries `scripts/intake.py`, `scripts/caseio.py`, `scripts/common.py`,
  `scripts/finalize.py`.
- `templates/section-contracts.md`: what each section must contain (Chinese and English headings).
- `examples/minimal/`: a labelled synthetic input and manuscript, not a test case.
- `tests/selftest.sh`, `VALIDATION.md`.

## Limits
- The grounding check is lexical: it matches words and numbers, not meaning. A misread table cell whose value
  exists elsewhere in the material, or a paraphrase that reverses a direction without a flagged word, is not caught;
  the agent's own re-reading is still required.
- Derived numbers are recognised only as a single difference, ratio or percent change of two source values.
- Figures are not read; image OCR is used only for labels.

### Matching a claim to a table row

In a controlled manuscript revision, prefer a row keyed by the full combination of categorical labels over the first occurrence of a number. Running `scripts/ground.py` on a Markdown draft also opens referenced CSV and TSV resources under the selected input directory and writes `row_evidence.csv` in the work directory. Each line pairs an excerpt with its source file, CSV line, resolved labels, source fields and any discrepancy. A numerical claim can legitimately differ from a raw row after a documented calculation. Use the original measurements and show the calculation. An ambiguous match needs further reading.

The record compares structured table headers conservatively and treats a numeric operator as part of the source. A shortened unknown heading, a transcription spanning multiple rows, a table with more than 10,000 records or one keyed exclusively by numbers needs a separate explicit lookup. Multiple-line CSV values point to the physical line where the row ends. Mixed data and narrative files can still be indexed with the usual reader. All work is offline.

### Handoff

Separate a working copy from publication prose with `python3 scripts/author_queries.py working.md reading.md change_log.md`. The input must be separate from a fresh output. Trailing editor tags after a complete sentence are copied to the log in the appropriate section and removed from the new reading copy. Genuine incomplete fields remain in place for author action. The tool operates on Markdown and preserves the original working file.
