---
name: curve-image-data-recovery
description: "Required for every curve-image data recovery / editable redraw case (/input/case.json with a chart image): read this SKILL.md first. One command digitizes the curves (axis calibration from tick marks and OCR'd labels, linear or log, lines, dashed lines, markers, legend names), then writes the data table, an editable SVG/script redraw, notes and result.json. No image viewing needed."
---

# Curve image -> data -> editable redraw

The model in this harness cannot look at images (`read_image` is refused). Do not try to view, crop or eyeball the
figure. `scripts/curve_recover.py` does all pixel work and prints a text report. Your job is to run it, act on its
FLAGS, and make the deliverables match the case text.

## Start here (finish the first full output within 3 tool calls)

1. Read `/input/task.md` (or the case's task file) and `/input/case.json` (`output_contract`, required columns).
2. Run, from any directory:
   ```sh
   python3 /skills/weekly-skill/scripts/curve_recover.py --case /input/case.json --out /app/output
   ```
   It writes every file named in `output_contract` that it can infer from the extension (`.csv` data, `.svg`/`.png`/
   `.pdf` redraw, `.py` runnable replot script, `.md` notes, `.xlsx`, extra `.json`), plus `result.json`, and keeps
   `recovery_record.json`, `overlay.png` and (if the contract has no `.py`) `replot.py` in `/app/work`.
   CSV columns follow the names quoted in the task (e.g. `series,x,y`), then `segment,x_px,y_px,quality` for traceability (`quality` = `estimated` for partly hidden markers).
   It takes about 5-30 s and prints `[time] step` progress lines. Run it in the foreground; if the shell moves it to
   a background job, wait for that job's output instead of starting a second copy.
3. Read the printed report: plot box, tick readings, calibration residuals, one line per series (kind, points,
   x range, segments), axis titles, masked text boxes, `verify` (share of points lying on source ink) and FLAGS.

## Fix what the report flags (at most two reruns)

Write `/app/work/overrides.json` and rerun with `--overrides /app/work/overrides.json`:

| situation in the report | override |
|---|---|
| series without legend name (`black line 3`, `#7a3e9d markers 1`) | `"names": {"black line 3": "Sample 2 fit"}`; use the legend/task wording verbatim. A hint says which markers a line runs through |
| series that is not data (reference line, annotation arrow, frame piece) | `"drop": ["name"]` |
| tick label misread / axis not calibrated / residual > 2 px | `"ycal": [[pixel, value], ...]` (pixels from the report's tick list), `"yscale": "log"` |
| axis title or title missing / misread | `"xlabel": "Depth (µm)"`, `"ylabel": "..."`, `"title": "..."` (take wording from the task text when OCR failed) |
| a region must be ignored (inset, callout, scale bar) | `"mask": [[x0, y0, x1, y1]]` in image pixels |
| task asks for other columns or point density | `"columns": ["sample", "depth_um", "counts"]`, `"max_points": 300` |
| frame not found | `"plot_box": [x0, y0, x1, y1]` |

Do not write your own digitizer or debug the script's internals; overrides cover the known failure modes. When
the report shows no FLAGS and `verify` puts nearly every point on source ink, the data are done: do not re-derive
pixels, spend the remaining effort on the notes and on matching the case's requirements. If a value
is genuinely unreadable, leave the gap and say so in the notes.

## Make it match the case

- Several images or panels: run once per image with `--image /input/<file> --out /app/work/<panel>` and merge the
  CSVs into the contract file (add a `panel` column), or compose the panels in the replot script.
- Extra deliverables the script did not infer (e.g. a specific PDF size, a code file name, XLSX sheet names): adapt
  the generated replot script (it reads the CSV; `STYLE` and `AXES` hold colours, line styles, markers, limits,
  ticks, labels) and rerun it. Keep text editable (`svg.fonttype = none` is already set).
- In-plot text (condition labels, panel notes) is OCR'd into `AXES["annotations"]` of the replot script and redrawn;
  check its wording against the task text and fix it there.
- Only data series go into the data file. Fitted / guide lines go in only when the task asks for them; label them as
  fits.
- Values are image-derived approximations: keep them labelled so, never "measured data".

## Before you finish

- Edit the notes draft the script wrote (`.md` in the contract) so it is specific to this case: calibration ticks
  used, per-series point counts and ranges, uncertainty (the report gives x/y resolution), occluded or merged parts,
  any override you applied and why, open questions for the author. Keep the language of the task.
- `result.json` must keep `case_id` and every `output_contract` key with the exact file names; update `flags` if you
  resolved them. Check every listed file exists (`ls -la /app/output`).
- Re-run the replot script once if you changed the CSV, so figure and data agree.
