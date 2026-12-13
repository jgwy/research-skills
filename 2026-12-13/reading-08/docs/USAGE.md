# npkit usage

Requirements: Python >= 3.8, standard library only. Optional: `pdftotext` (poppler) or PyMuPDF for PDFs,
`pdftoppm` + `tesseract` for scanned PDFs, `rdflib` (if installed, build also parses the TriG it wrote).

## Inputs
A directory with `case.json` (`case_id`, `task_instruction`, `output_contract`, optional `source` {title, doi,
...} and `organizer_supplied_scope` listing required paragraph ids) and the material: `material.json` (any list of
blocks with a text field; ids such as `paragraph_id` are kept), PDF, DOCX, JATS/XML, Markdown or text.

## Commands
```bash
K=path/to/skill/scripts/npkit.py
python3 $K --input IN --work WORK --out OUT init       # index + brief + skeleton result.json
python3 $K --input IN --work WORK --out OUT show 1     # page through the text (outline/get/find for long papers)
# write WORK/assertions/batch1.json ... (format: SKILL.md step 3; fields: reference/FIELDS.md)
python3 $K --input IN --work WORK --out OUT check      # rule findings (reference/RULES.md) + partial result.json
python3 $K --input IN --work WORK --out OUT build      # exports
```
Defaults are `/input`, `/app/work`, `/app/output` (env `NP_INPUT`, `NP_WORK`, `NP_OUT`).

## Outputs and how to consume them
- `nanopubs.trig` / `nanopubs.nq` / `nanopubs.jsonld`: the same quads; `rdflib.Dataset().parse(f, format="trig")`.
  Each assertion is one nanopublication (Head, assertion, provenance, pubinfo graphs) with a temporary URI under
  `http://purl.org/nanopub/temp/`; sign/publish with nanopub tooling to get trusty URIs.
- `assertions.csv`, `evidence.csv`: one row per assertion / evidence span (char offsets into the source block).
- `result.json`: contract keys + `claims`, `uncertainties`, `run_status`. `qc_report.json`: all findings.
- `nanopub_report.md/.html`: tables for human review (metadata with origins, assertions, evidence, confidence basis).

## Re-checking by hand
For an evidence item, open the block `paragraph_id` in the material and take `text[char_start:char_end]`: it equals
`quote` (`verbatim_check` exact/loose) or is flagged (`near`). The sentence number follows the kit's splitter.

## Scope and limits
- Assertions are written by the agent; the kit verifies form, evidence and wording rules, not scientific truth.
- Figures are not read as images (text-only model): figure claims rest on captions or text and are marked indirect.
- Heuristic checks (compound, hedge, negation, causal, support overlap) can miss or over-flag; warnings are
  reported, not silently fixed. Cross-language support checks are skipped (statement language != source language).
- The relation vocabulary is local; `close_match` pointers to BFO/SIO are given only where the meaning coincides.

## Build your own case
1. material.json: `{"paper_id", "title", "paragraphs": [{"paragraph_id": "X01-P001", "type":
   "paragraph|figure_caption|table", "section", "text"}]}` in document order (tables and captions split out). For a PDF
   case, just place the PDF.
2. case.json: `case_id`, `task_instruction`, `output_contract` {case_id, status
   (answered|partial|insufficient_evidence|input_error), result, claims, uncertainties}, `source` {paper_id, title, doi},
   optional `organizer_supplied_scope.required_paragraph_ids`.
3. Check the structure of any output with `python3 tests/score_output.py CASE_DIR OUTPUT_DIR` (verbatim rate, scope
   coverage, RDF syntax). Content still needs a reader.

## Maintenance
Version in `scripts/np_util.py` (VERSION). Self-test: `python3 tests/run_selftest.py` (20-sample pass + 18 seeded
faults). Add a relation: append to `reference/relations.json` (id, group, causal, definition).
