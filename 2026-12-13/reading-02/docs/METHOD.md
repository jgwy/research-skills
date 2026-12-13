# Method, validation and limits (r02-figparse 1.1.0)

## Why this design

An agent that runs on a text-only model cannot see the figure: without tools it can only paraphrase the caption,
improvise OCR, or invent axis values. This skill
moves vision into deterministic, auditable scripts and gives the model a < 6 KB text digest plus files it can cite.

## Figure pipeline (`figlib.py`, `fig_analyze.py`)

1. **Load** with Pillow (alpha composited on white) or a built-in PNG decoder.
2. **Classify** the image: near-white fraction, colour bins, share of grid cells with continuous-tone texture
   (photos/renders) - used only when no axis is found.
3. **Axis-first detection.** Long thin dark low-chroma lines (row/column run lengths) are candidates; a candidate is
   an *axis* only if it carries >= 3 short perpendicular marks (ticks; a tick must end within the band, which rejects
   curves and text touching the line). Thick lines (photo edges) are rejected by thickness. Panels are assembled from
   a horizontal axis plus the vertical axes meeting its ends (y left, y2 right); x-only panels (spectra) are kept;
   tick-bearing lines inside a stronger panel (box tops, curves) are discarded.
4. **Tick labels** are read by Tesseract on a strip next to each axis (two page-segmentation modes), split digits are
   merged ("125" + "0"), and **power-of-ten labels** whose superscripts OCR flattens ("103", "10°", "10!", "10-1") are
   decoded from their equal spacing with readable exponents as anchors.
5. **Calibration** is a pixel-space RANSAC over all label pairs, for linear and for log10 separately: the model with
   most inliers (residual <= 2 px + 1% of the labelled span) wins, then is least-squares refit; rejected labels are
   reported as OCR outliers. **Scale type** = more inliers; then lower residual; then the tick pattern (uniform
   spacing -> linear; minor ticks at 2..9 x 10^k -> log10). The decision text is stored with the calibration.
6. **Titles and units**: horizontal title under the x labels; rotated strips beside the y / y2 labels (both
   rotations tried, the more alphabetic kept). Units are taken from "(...)", "[...]", ", unit", "/ unit", "in unit".
7. **Series**: ink inside the panel is clustered by RGB-cube peaks; anti-aliased blends with white or black fold into
   their parent colour; OCR word boxes and legend swatches are blanked. Columns are scanned for runs, runs are tracked
   with slope prediction, and fragments are merged. Each trace is sampled (default 25 points + extrema) into a CSV
   with pixel coordinates, calibrated values and errors. A per-colour summary (x span, highest and lowest point)
   is robust to fragmentation and gives peak/trough positions for spectra.
8. **Legend**: a text line with a short horizontal stroke or compact symbol just left of it (or OCR'd as a leading
   dash) is a legend entry; its colour is matched to the nearest ink cluster.
9. **Bars**: a colour component that fills >= 85% of its bounding box and stands on the x axis is a bar. Its top
   edge is read on the calibrated y axis, its base value is reported (a base above 0 means a truncated axis), the
   OCR word under it gives its category, and the dark run through its centre column gives the error-bar ends.
10. **Values at the ticks**: every trace is read at each labelled x tick, at unlabelled major ticks on the same step
   grid, and, on a categorical x axis, at each category label. Line+marker charts usually put their data points
   there, so this yields the data table (`data_points.csv`) without manual clicking.
11. **Markers**: connected components of dark ink of symbol size and aspect, with shape from fill ratio (square,
   circle, triangle, hollow) and calibrated centroids.
12. **Scale bars**: short thick uniform bars near a "<number> <nm|µm|mm...>" label give units per pixel.

## Table pipeline (`tablelib.py`)

Pipe, TSV, HTML, multi-space and structured records are parsed; flattened text is reported as unrecovered (the agent
may reconstruct it; `r02_finalize.py` checks that no token is invented and >= 90% are kept). Cells stay verbatim;
alongside, the parser records value, decimals, ± error, concise uncertainty (0.03157(5) -> ± 0.00005), ranges
(0.8–40 µM), comparators, in-cell units and marks. Units come from column headers and row labels. Group rows
(a label row with empty value cells) label the rows beneath them. Two anomaly detectors never edit values but raise
`uncertainties`: flattened exponents ("3.40·105" probably 3.40x10^5) and a column whose values all share a leading
digit and are >= 4x a same-unit sibling column, while the values without that digit match the sibling's scale
(suspected merged footnote/reference mark). Percentages stated in text near "Table N" are compared with relative
changes between cells of the same row/column (reported as candidates, not proof).

## Claim verification (`r02_finalize.py`)

For every claim: the source id must exist; text evidence must be a verbatim substring of the cited paragraph
(whitespace, quote and dash normalised; table evidence cell by cell); every number in the statement must be found in
the evidence, the cited paragraph, the location, or the pixel readings (2% tolerance; small integers allowed as
labels); `basis` must be from the allowed set. Status is computed from what was actually parsed.

## Validation [measured with tesseract 5]

Synthetic known-truth charts (`selftest.py`, matplotlib, 150 dpi):

| chart | scale correct | max range error | median series error | legend | other |
|---|---|---|---|---|---|
| linear, 2 series | yes | 0.19% | 0.04% of y span | 2/2 | |
| log-y (10^n labels) | yes | 0.19% | 0.08% of decades | 0/1 | before the 10^n decoder: wrong scale, 75% range error |
| log-log (10^n labels) | yes | 0.24% | 0.05% | 1/1 | |
| dual axis | yes (y and y2) | 1.06% | 0.06% | 0/1 | |
| x-only spectrum | yes | 0.22% | - | - | peak 0.14, trough 0.20 x-units off (axis 160 x-units wide) |
| bars on a truncated axis, error bars | yes | 0.27% | - | - | 3/3 bars by category; bar top error <= 0.32% of span; error-bar half-width error <= 0.19%; non-zero base flagged |
| line + markers, numeric x | yes | 0.20% | - | 2/2 | 12/12 points read at the ticks; max error 1.5% of span |
| photo-like texture | - | - | - | - | correctly "no quantitative axes" |

The reader was also tried on published open-access figures of several chart types and on photographs, checked by
eye (not shipped); the weaknesses seen there are in the limits below.

## Limits (value boundary vs general tools)

- Not a vision model: it does not recognise objects in photos or micrographs beyond scale bars; descriptions of
  photos come from captions and must be marked as such.
- Same-colour overlapping curves can merge or swap at crossings (flagged "monochrome").
- Vertical coloured bars and their error bars are read; horizontal bars, stacked bars, box plots and significance
  stars are not (report them from the caption/table or as undeterminable). The error-bar type (SD/SE/CI) is never
  in the pixels.
- Ink with low saturation (brown, olive-grey) is handled as dark/grey ink and can merge with black curves;
  near-black colours (navy) can merge with black. The digest notes legend entries that share one colour cluster.
- Values at the ticks are curve readings: on a smooth curve without markers they are readings, not data points.
- Touching or overlapping markers merge; marker counts are lower bounds.
- Rotated axis titles OCR poorly when they contain Greek letters or superscripts; units are then taken from captions.
- Compared with manual digitisers (e.g. WebPlotDigitizer) it needs no clicks and records every step, but it has no
  interactive correction except the override file.
