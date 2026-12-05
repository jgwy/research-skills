---
name: "fluorescence-montage-scale-bars"
description: "Required for every fluorescence micrograph montage / scale-bar case (/input/case.json): multi-channel merges, panel grids, insets, time series, per-objective scale bars, fixing wrong scale bars. Read this SKILL.md first; one script builds the figure, record and result.json and verifies every bar from pixels."
---

# Fluorescence montage with calibrated scale bars

You cannot view images in this environment (`read_image` is refused). Do not try to look at, crop-preview or
pixel-probe the micrographs by hand: that burns the time budget. `scripts/microfig.py` does all image work
(reading 8/16-bit and multi-page TIFF/PNG/JPEG, display windows, channel merge, crops, insets, layout, labels, bars,
PNG/SVG/PDF/TIFF export, record, result.json) and checks the result from the written pixels.

## Start here (target: done in 5-8 tool calls)

1. `python3 /skills/weekly-skill/scripts/microfig.py inspect /input`
   Prints the output contract, every image (size, mode, pages, file DPI tag, percentiles per page) and every
   metadata/calibration text file. Also read `/input/task.md` once.
2. Write `/app/work/spec.json` (format below) from the task text and metadata. Decide each panel's pixel size with
   the calibration rules below and write how you got it into `pitch_source`.
3. `python3 /skills/weekly-skill/scripts/microfig.py render /app/work/spec.json`
   Writes the figure files, the record file, `/app/output/result.json`, and prints `VERIFY: PASS` or `PROBLEM:` lines
   (bar length recovered from pixels, text clipped or overlapping, missing contract files).
   If the case supplies a draft or finished figure whose scale bars must be checked, run
   `python3 /skills/weekly-skill/scripts/microfig.py bars /input/<draft>.png`: it lists the solid bars it finds (pixel
   length, thickness, position, width of the image row they sit on). Convert each with the calibration rules below
   and put the findings (bar, measured px, implied um, what is wrong) in `record_extra`.
4. If a PROBLEM is printed, change the spec (shorter/longer bar, other corner, smaller font) and rerun. At most two
   re-renders. Do not edit or debug the script.
5. If the contract asks for an extra text deliverable (e.g. a `.md` note), write it yourself from the record's
   numbers. Then stop; the script already wrote result.json with `case_id` and every contract key.

## Calibration rules (decide `pitch_um` per panel)

- Pixel size comes from, in order: a value stated for that exact image (case text, acquisition JSON, OME/metadata
  `PhysicalSizeX/Y`), then the objective calibration table for that objective and camera. Magnification alone is not
  a pixel size. File DPI / resolution tags (72, 96, 300 dpi) are export settings, never specimen calibration.
- Convert units first: nm / 1000 = um; mm x 1000 = um.
- Binning: if the table is measured at 1x1 and the image was recorded at NxN binning, pitch = table value x N. If the
  metadata already gives the binned pixel size, do not multiply again.
- Resized exports: if an image was resized from the original by factor f (new px = old px x f), pitch = original
  pitch / f. A crop does not change pitch; it only changes the field shown.
- Anisotropic pixels: set `pitch_y_um`; the script keeps physical aspect.
- Different objectives or fields get their own bar. One shared bar is only allowed when the task says so and every
  covered panel has the same displayed scale.
- If no calibration can be derived from /input, do not invent one: leave that panel's `scalebar` out and say in
  `record_extra` which bar is unresolved and what information is missing.
- Script math (recorded per bar): canvas px = bar_um / pitch_um x (displayed canvas px per source px). The record
  also stores the length re-measured on the final PNG and the recovered um.

## Display rules

- Separate grayscale channels: use `layers` with `channel` + `color`. Single-channel panels default to gray; merges
  add linear, clipped channels (e.g. blue / green / magenta). Use the colours the task or metadata assigns.
- Windows: a window given in the task/metadata goes in `channels.<name>.window`. Otherwise leave it out: the script
  derives ONE window per channel from the pooled 0.5/99.9 percentiles of every image of that channel in the figure,
  so conditions or time points stay comparable. Never per-panel auto contrast for comparisons.
- Pre-merged RGB images: `{"file": "x.png", "rgb": true}`; colours stay untouched.
- One band of an RGB file: `{"file": "x.png", "band": 1, "channel": "...", "color": "gray"}`.
- Multi-page stacks: `page` = index in file order. Compute it from the stated axis order, e.g. for TCYX
  page = t x SizeC + c; for CZYX page = c x SizeZ + z. Never project Z unless asked.
- Upscaled insets use nearest-neighbour by default (no interpolation smoothing); downscaled panels use area averaging.
  No smoothing, denoising, gamma or local contrast.

## Spec format (`/app/work/spec.json`)

```json
{
  "width_cm": 18, "dpi": 300, "font_pt": 8, "letter_pt": 10,
  "outputs": {"png": "figure.png", "svg": "figure.svg", "pdf": "figure.pdf"},
  "record": "panel_record.json",
  "grid": {"rows": 1, "cols": 3},
  "col_titles": ["Nuc", "Mem", "Overlay"],
  "row_titles": [],
  "panel_letters": "auto",
  "channels": {"nuc": {"window": [150, 2400]}, "mem": {}},
  "panels": [
    {"id": "a", "row": 0, "col": 0, "pitch_um": 0.2167, "pitch_source": "well_B3 metadata PhysicalSizeX 216.7 nm",
     "layers": [{"file": "well_B3.tif", "page": 0, "channel": "nuc", "color": "gray"}]},
    {"id": "b", "row": 0, "col": 1, "pitch_um": 0.2167,
     "layers": [{"file": "well_B3.tif", "page": 1, "channel": "mem", "color": "gray"}],
     "roi_boxes": [{"rect": [120, 64, 248, 192], "style": "dashed", "color": "white", "marks": "c"}]},
    {"id": "c", "row": 0, "col": 2, "pitch_um": 0.2167, "crop": [120, 64, 248, 192],
     "layers": [{"file": "well_B3.tif", "page": 0, "channel": "nuc", "color": "#00FFFF"},
                {"file": "well_B3.tif", "page": 1, "channel": "mem", "color": "#FF0000"}],
     "corner_texts": [{"text": "45 min", "corner": "upper-left"}],
     "scalebar": {"um": 5, "corner": "lower-right", "color": "white"}}
  ],
  "record_extra": {"notes": ["..."]},
  "result_extra": {}
}
```

Field notes:
- `outputs`: keys png, svg, pdf, tif, jpg; values are file names in `/app/output`. Use exactly the names in the
  output_contract. The SVG keeps text, bars and ROI boxes as editable elements over embedded panel bitmaps; the PDF has the same
  layout with vector text, bars and boxes (raster page fallback if matplotlib is missing).
- `record`: the contract's record/check file name (`.json` written as JSON, `.md` as a table). Put task-specific
  findings (e.g. what was wrong in a draft, unresolved calibrations, chosen windows' rationale) in `record_extra`;
  they are merged into the record.
- What the record contains (no need to read the script): canvas px, dpi and size in cm; display window per channel
  and how it was chosen; per panel: letter, layers (file, page, channel, colour, window), crop, displayed rectangle,
  display scale (canvas px per source px), pitch and `pitch_source`, resample mode, ROI boxes, and the scale bar
  (um, label, exact and drawn canvas px, derivation formula, length re-measured from the PNG and recovered um);
  then `verification` and your `record_extra` keys.
- `crop`: `[left, top, right, bottom]` in source pixels, right/bottom exclusive. `roi_boxes.rect` uses the same
  source-pixel coordinates of the panel it is drawn on, so an inset's crop and its box are the same numbers.
- `scalebar`: `um` required; optional `label` (default "<um> µm"), `corner` (lower-right / lower-left / upper-right /
  upper-left), `color`, `thickness_px`, `pt`, `show_label`, `margin_frac`. Only put a bar on the panels the task
  names.
- `corner_texts`: time stamps, channel names, treatment labels inside a panel (`corner`, `color`, `pt`).
- `panel_letters`: "auto" (a, b, ...), "upper" (A, B, ...), an explicit list, or false. Letters follow panel order
  in the list, so list panels in reading order.
- `width_cm` or `width_px`; height follows from the grid. `cell_aspect` (width/height) forces a cell shape.
  `gap_px`, `background` are optional.
- `cover`: `[{"rect": [l, t, r, b], "color": "black"}]` blanks a burned-in old bar/label in source pixels when only a
  finished figure is supplied; then calibrate that panel from its known original pixel size and resize factor.
- `input_dir` / `output_dir` / `work_dir` default to `/input`, `/app/output`, `/app/work`.

## Before you stop

- `VERIFY: PASS`, every contract file exists, result.json was written by the render step.
- Each bar sits only on the requested panels, with the requested length and unit, and the record shows its
  derivation and the recovered length.
- If something could not be resolved from the inputs, the record says so explicitly instead of guessing.
