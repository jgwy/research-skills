# Validation and limits (r02-figparse 1.1.0)

Measured with the scripts in this package unless stated otherwise. What is checked is the reader on known truth, the
table parser on invented tables and the behaviour on faulty inputs.

## 1. Pixel reader accuracy on known truth (`scripts/selftest.py`, tesseract 5)

| chart | scale type | max range error | median series error | legend matched | note |
|---|---|---|---|---|---|
| linear, 2 series | correct | 0.19% | 0.04% of span | 2/2 | |
| log-y, 10^n labels | correct | 0.19% | 0.08% of decades | 0/1 | before the 10^n decoder: read as linear, range error 75% |
| log-log, 10^n labels | correct | 0.24% | 0.05% | 1/1 | before the 10^n decoder: linear, 32% |
| dual y axis | correct (y and y2) | 1.06% | 0.06% | 0/1 | |
| x-only spectrum | correct | 0.22% | - | - | peak 0.14 and trough 0.20 x-units off (axis 160 x-units wide) |
| bars on a truncated axis with error bars | correct | 0.27% | - | - | 3/3 bars matched to category labels; top error <= 0.32% of span, error-bar half-width error <= 0.19%, non-zero base flagged |
| line + square/circle markers | correct | 0.20% | - | 2/2 | 12/12 points read at the x ticks, max error 1.5% of span |
| photo-like texture | - | - | - | - | "no quantitative axes", as expected |

Minimal example (synthetic log-y growth curves): digitised 24 h values 3.93e4-4.05e4 vs truth 4.03e4 (wild
type), 3.60e3-3.71e3 vs 3.66e3 (mutant).

## 2. Tables and source fidelity (`scripts/tablelib.py`)

- Synthetic table (Tensile 41.0-52.8 MPa; Compressive written as 255.0, 263.5, 248.1, 271.0 MPa): the parser keeps
  the cells verbatim and flags "all values start with '2' and are 5.5x the same-unit column 'Tensile (MPa)'; without
  the leading '2' they would be [55.0, 63.5, 48.1, 71.0] (1.3x)" as a suspected merged footnote mark for review.
- Flattened exponents are flagged, never rewritten; concise uncertainties and decimal commas are parsed; spanning
  two-row headers are rebuilt; continuation rows inherit their row label.
- Group rows (a label row with empty value cells) are attached to the rows beneath them.

## 3. Fault handling (one fault injected at a time)

| injected fault | prepare / finalize | status | contract keys |
|---|---|---|---|
| none (no interpretation yet) | ok / ok | partial | complete |
| image file missing | ok / ok | input_error | complete |
| image sha256 mismatch | ok / ok | input_error | complete |
| material.json malformed | ok / ok | input_error | complete |
| only a scanned PDF (no text layer) | ok / ok (OCR fallback read the page) | partial | complete |
| scope lists a table id not in material | ok / ok | input_error | complete |
| no scope at all | ok / ok (all PNGs + detected tables) | partial | complete |
| tesseract absent | ok; axes "uncalibrated", warning | - | complete |
| Pillow and scipy absent | ok via built-in PNG decoder; no markers/overlay | - | complete |

Prepare takes 1.5-10 s per case; finalize under 1 s.

## Limits

- Touching markers merge (marker counts are lower bounds); rotated y titles OCR poorly (Greek/superscripts);
  same-colour curves fragment at crossings.
- Automatic claim verification checks that a quote is verbatim and that numbers trace to a source; it does not prove
  that an interpretation is right.
- Accuracy on a new figure depends on its resolution, fonts and layout; read the calibration residuals and the overlay
  image before using a digitised value.
