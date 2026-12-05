---
name: figure-export-preflight
description: "Required for every scientific-figure export and file-inspection case (/input/case.json): journal export at physical size and DPI, colour mode, compression, fonts, vector vs raster, preflight of rejected files. Read this SKILL.md first: one script exports every deliverable and writes the measured check table."
---

# Figure export and file inspection

You cannot view images (`read_image` is refused). Every check here is done from bytes, metadata, Poppler/MuPDF and
pixel statistics by `scripts/figexport.py`. Deliver all contract files within the first ~10 tool calls, then refine.

## Start here

1. **Probe** (prints the contract, the numbers with units in task.md, every text input in full, and measurements of
   every figure input: pixels, dpi, mode, alpha, PDF pages/page size/fonts/Type 3/embedded bitmaps and their ppi):
   ```bash
   python3 /skills/weekly-skill/scripts/figexport.py probe /input
   ```
2. **Plan**: write `/app/work/plan.json` from the task and spec files (schema below). One entry per deliverable file.
3. **Run** (exports everything, measures every output and source, writes the check table and `result.json`):
   ```bash
   python3 /skills/weekly-skill/scripts/figexport.py run /app/work/plan.json
   ```
   It prints `SUMMARY`, each `FAIL` row and a log of every transformation; the full record is
   `/app/work/export_record.json`. It also writes `/app/output/reproduce/` (this script, the plan and a README with
   the re-run command and the log), so the export can be re-run outside the skill. Every plan key is documented
   below; you do not need to read the script source.
4. **Fix or explain each FAIL.** A FAIL on a deliverable caused by the plan (wrong width, mode, compression) -> fix the
   plan and rerun once. A FAIL that is a property of the source (bitmap below the required ppi, Type 3 fonts in a PDF
   master, renderer limits named in the log) cannot be fixed by re-export: keep it in the table and report it.
5. **Write the notes/report file** the contract asks for (outline below), then re-run step 3 or edit `result.json`
   to add your own fields. Finish with `ls -l /app/output` and `cat /app/output/result.json`.

## plan.json

```json
{
  "case_id": "CASE-ID",
  "outputs": [
    {"file": "plate.pdf", "source": "/input/src/draw_plate.py", "width_mm": 120, "height_mm": 80,
     "min_font_pt": 7, "max_font_pt": 9, "min_line_pt": 0.25, "scripts_min": true},
    {"file": "plate.tif", "source": "/input/src/draw_plate.py", "width_mm": 120, "height_mm": 80,
     "dpi": 450, "mode": "CMYK", "compression": "lzw", "max_mb": 15, "min_font_pt": 7, "max_font_pt": 9,
     "min_line_pt": 0.25, "scripts_min": true},
    {"file": "inset.png", "source": "/input/master.pdf", "page": 2, "width_mm": 60, "dpi": 300, "mode": "L"}
  ],
  "inspect_inputs": [{"file": "/input/old/plate_v0.jpg", "against": "plate.tif"}],
  "check_table": {"file": "checks.csv", "columns": ["file", "check", "required", "measured", "pass", "note"]}
}
```

- `source`: the authoritative master. `.svg` (CairoSVG, else librsvg via ctypes, else MuPDF), `.pdf` (+ `page`),
  `.eps` (Ghostscript), a matplotlib `.py` script, or a raster (resampled; reported as upsampling when it is).
  Prefer the editable master over any previously exported file.
- Matplotlib scripts run **unchanged** in a copy of their folder; their own `savefig`/`show` calls are suppressed.
  The script then resizes the figure to `width_mm` x `height_mm`, raises text below `min_font_pt` and strokes below
  `min_line_pt`, caps text above `max_font_pt` (use it when the original was drawn much larger than print size; a
  single-column figure usually reads well at 6-9 pt), sets TrueType (Type 42) fonts, and saves the vector master
  that every output of that source is rendered from. Set `scripts_min: true` when the minimum applies to all text
  including sub/superscripts. Data, colours, markers, labels and limits are not touched.
- Width only -> height follows the source aspect. For SVG/PDF/raster sources, width and height with a different
  aspect -> fitted without stretching and centred on white margins (only when the log says so). A matplotlib script
  is instead re-laid out at the exact target size (no margins, no stretching of data).
- Output type follows the extension: `.pdf` (vector, live text), `.svg`, `.eps`, `.tif/.tiff`, `.png`, `.jpg`.
  Raster keys: `dpi`, `mode` (`RGB`, `L` grayscale, `1` line art, `CMYK`), `compression` (`lzw`, `zip`,
  `packbits`, `group4` for mode 1, `none`), `background` (default white; opaque unless `"transparent": true`),
  `icc_profile` (path, for managed CMYK), `max_mb`, `jpeg_quality`.
- PDF rule keys (default on): `no_type3`, `live_text`, `no_raster`; `pages` (default 1); `min_font_pt`, `min_line_pt`.
  Set `"no_raster": false` when the figure legitimately contains a photo.
- `inspect_inputs`: previously submitted or rejected files to judge against a deliverable's spec (`against`), or
  any extra file without `against` for a facts-only report. Sources used by outputs are always reported (pages,
  fonts and Type 3, embedded bitmaps and their effective ppi at the final width).
- `check_table.file`: `.json`, `.csv` or `.md`; `columns` may use the case's own column names (synonyms such as
  `filename`, `requirement`, `actual`, `status`, `remediation` map automatically). Use exactly the columns the case
  asks for.

Physical size = pixels / dpi x 25.4 mm. Required pixels = ceil(mm / 25.4 x dpi). Effective ppi of a placed bitmap =
its pixels / placed inches; scaling a page to the final width scales that too. Upsampling meets a pixel count but adds
no detail: report the true effective resolution and ask for the original image.

## Notes / report outline (write it in the case's language)

Use only facts printed by `probe`/`run` (copy numbers verbatim). Describe a transformation only if the log names it;
do not describe a bitmap's colour depth, a font's nature or a margin you did not see in the output.

1. Deliverables: each file with its spec and measured values (format, size in mm and px, dpi, mode, alpha,
   compression, bytes; PDF page size, fonts and types, raster count).
2. Problems found in the inputs (rejected files, master): each with the measured value that violates the rule.
3. What was done: source used, renderer/backend, geometry, text/stroke adjustments (counts from the log), font type,
   background flattening, colour conversion. State that data and labels were not changed.
4. Reproduce: `python3 reproduce/figexport.py run reproduce/plan.json` (files in `/app/output/reproduce/`), plus the
   plan content.
5. Not resolved or not measurable: source-limited items (low-resolution bitmaps, Type 3 in a master, renderer gaps
   named in the log), and anything you did not measure. Never claim a check you did not run.
6. Advice to the author for each source-limited FAIL (e.g. supply the original camera image at >= N px wide;
   re-export from the plotting software with TrueType fonts).

## Boundaries

- Do not redraw, crop, recolour, retouch or "enhance" the artwork; do not change data, units or wording.
- Keep the original files untouched; write only under `/app/output` (deliverables) and `/app/work` (scratch).
- If the script fails on a source, fall back to the source's native tool (matplotlib `savefig` with
  `pdf.fonttype=42`, `pdftocairo -r DPI -tiff`, `gs -sDEVICE=pdfwrite`) and verify with
  `python3 /skills/weekly-skill/scripts/figexport.py inspect FILE --width-mm W`.
