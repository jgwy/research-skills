---
name: measured-artwork-export
description: "Export publication artwork from a supplied Matplotlib make_figure() and measure the actual TIFF, PDF or EPS against a journal specification. Check physical size, labels, fonts, strokes, image pixels and effective resolution, then deliver the artwork with preflight.json and result.json."
---

# Export and check an existing scientific figure

Read the live case, requirements and plotting source. Identify the exact filename, units, format, original scientific content, permitted layout changes and requested report fields. Use the original observations, masks, order, units, gaps, image orientation and annotations. Review the factory and its local dependencies before execution. Run only trusted local plotting code in the task environment.

## Run the three-argument exporter

Use Python 3 with Matplotlib, NumPy and Pillow. PDF and point measurements use PyMuPDF. EPS rendering also uses Ghostscript. Keep both Python files together. Replace paths with the actual requirement and source filenames.

```sh
python3 /skills/weekly-skill/export_artwork.py /input/requirements.json /input/artwork.py /app/output
```

The program calls the supplied zero-argument `make_figure()` from its source directory. It sets the requested physical trim, adjusts permitted margins and minimum print sizes and writes the exact `file_name`. It reopens the artifact and creates `preflight.json` and `result.json`. The source stays unchanged. Work in a fresh output directory.

## Inspect the result and resolve any gaps

1. Open `preflight.json`. Each check carries `metric`, `required`, `measured` and `pass`. Compare those rows against every field in the live specification, including prose instructions. `observations` holds the detailed data behind the checks. Confirm the artifact name, case ID, status, limitations and every additional field in the live `output_contract`.
2. TIFF checks examine actual pixels, tags, channels, compression and alpha. Any reported TIFF font or stroke points use an explicitly labelled companion vector layout. For PDF, check the actual page, source labels, embedded font programs, selectable symbols, ordered scientific paths and any placed images. EPS checks distinguish native font markers from the Ghostscript interpretation. Verify the rendering and check for visible collisions, clipping, missing symbols and changed data.
3. `artwork_checks.py` separates visible scientific line segments from legend handles and ticks. A missing sample breaks the path. For a native image it compares the source color-mapped pixels against the decoded stream after the placement transform. Effective ppi uses the two placement lengths in physical points. Keep the measured minimum of the two axes. Upsampling and changing a resolution tag cannot create new source detail.
4. If a field is unfamiliar, map its units or name explicitly in a working copy and add a real final-file measurement where needed. Preserve the original requirements, including thresholds. If the output needs a correction, fix the exporting code or allowed presentation settings, rerun and remeasure the final bytes. Keep `all_pass` equal to the conjunction of actual checks. Keep unresolved measurements false with a concrete limitation. Deliver the named artwork and both JSON files, with extra files only if requested.

## Scope

Common controls include `width_mm`, `height_mm`, `dpi`, `color_mode`, `compression`, `transparent`, `fonts`, `minimum_data_line_pt`, `require_vector`, `max_file_bytes` and image requirements such as `keep_native_pixel_dimensions`, `preserve_orientation` and `minimum_effective_ppi`. Explicit settings can be nested under dimensions, raster, vector, font or image sections.

A clipped or transformed path, text drawn as outlines, mathematical typesetting, rotated or translucent imagery and special print profiles may require targeted inspection. An opaque pixel comparison covers only the visible opaque samples. The exporter cannot establish external application compatibility or restore lost detail. EPS has no live transparency. For an unavailable interpreter or contradictory requirements, give the exact remaining limitation and the most complete measured handoff possible.
