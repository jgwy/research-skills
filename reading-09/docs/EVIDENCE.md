# Validation and limits

## Re-runnable check

`python3 examples/minimal/make_example.py /tmp/ex` builds a synthetic paper, runs prepare and finalize and must end with
`status=answered ... DONE`. Changing one number in a note makes finalize report it as `FAILED` and lowers the status.

## Development checks

- The skill was run on openly licensed papers in four input shapes: JSON with section labels, JSON without labels plus
  PDF, PDF only, and JSON without labels or PDF. Deliverables were re-checked by a separate script that reloads the
  material and tests, per claim, that the anchor exists, the quote is verbatim and the numbers occur in the anchors.
- Quotes and anchors are machine-checked; remaining errors were found in paraphrase sentences, which need a reader.

## Input faults (local tests of the scripts)

| input | prepare / finalize behaviour | status written |
|---|---|---|
| no material at all (case.json only) | `no_material` | `input_error` with reason |
| encrypted PDF | PyMuPDF reports password; no text read | `input_error` ("encrypted / password-protected") |
| scanned PDF (image-only) | 0 text chars detected -> OCR (tesseract eng+chi_sim), warning in uncertainties | draft `partial` until notes are written |
| Chinese Markdown paper | headings by `#`, CJK sentence split | draft `partial`, then normal |
| docx paper | heading styles -> sections | normal |
| file named in case.json missing | warning "file named in case.json not found" -> uncertainties; other material used | normal or `partial` |
| unsupported format only (.xlsx) | not read as text | `input_error` |
| material.json without section labels | coarse map + mandatory agent outline | normal |
| JSON + PDF of the same paper | JSON ids kept, pages from PDF, PDF headings used when JSON has none | normal |
| no network | the skill never uses the network | unaffected |
| fabricated number / non-verbatim quote in a note | `FAILED` lines, item marked unverified | `partial` until fixed |

## Limits

- The checks prove that anchors, quotes, numbers and coverage hold; they do not prove that a paraphrase is faithful or
  that the chosen findings are the important ones (`templates/review_checklist.md`).
- Run time and note quality depend on the model that reads the paper; results vary between runs of the same input.
