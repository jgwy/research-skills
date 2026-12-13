---
name: fluorescence-montage-scale-bars
description: "Build full-field fluorescence montages from multichannel TIFFs and acquisition metadata. Use this Skill for comparable channel display, additive merges, calibrated scale bars, editable SVG labels, print PDF and 300 dpi PNG."
---

# Calibrated fluorescence montage

Read the supplied case request, figure.json and its referenced acquisition files. Run the supplied entry point using the actual input and output directories:

    python3 /skills/weekly-skill/make_figure.py /input /app/output

The entry point reads original pixels, channel identities and pixel sizes before it prepares the layout. It writes figure.svg, figure.pdf, figure.png, figure_info.json and result.json. Use Python 3 with Pillow and NumPy. Matplotlib enables vector PDF annotation; when it is unavailable a raster-page PDF is produced and identified in figure_info.json. SVG labels and bars remain editable. The command accepts sample names or IDs, embedded OME declarations and JSON sidecars. It reads ordered rows and columns from the top level or `layout`, and accepts `display_range` or `window` for fixed intensity limits. Select scale-bar destinations by column name. Run directly for these forms, then compare the saved row and column order, windows and per-panel calibration with the work order.

When figure.json uses different field names, read the values and units in this case's own configuration. Copy make_figure.py and the scripts directory together to a working directory and place a normalized figure_plan.json beside the copy, using the schema in README.md. Run that copy with the same two arguments and the original input directory. Keep the normalized plan, inputs and working copy together for replay. Preserve every supplied order, channel color, display window, bar rule and naming requirement. Use the alternate plan only to translate field names or represent an explicitly requested layout. If a supplied sidecar uses a nonstandard metadata representation, normalize its literal values to a JSON sidecar in a staged copy of the inputs, recording the exact original source and unit conversion. Do not synthesize missing measurements.

For different acquisition orders, identify channels by their names, then resolve each source TIFF page independently. Explicit OME TiffData plane mappings take precedence. Select T and Z explicitly for higher-dimensional stacks. A merge takes the named available channels, records them, and labels unavailable panels. Keep acquisition bit depth and linear display settings in the record. Pooled bounds are shared across samples and the merge; specified bounds override the automatic range. Every panel uses the full field and retains the native pixel width-to-height ratio. Use the horizontal specimen pitch to calculate the length of the horizontal bar in native pixels, then account for the actual displayed width.

Read figure_info.json and its verification block. Confirm that the recorded channels, order, dimensions and physical units match the case, its scale bars remeasure correctly on the PNG, and all required files exist. Resolve reported issues against the source before marking the delivery complete. If case.json requires additional scientific fields beyond the paths already produced, fill those fields in result.json from the actual files and measurements. A question requiring unavailable calibration, an ambiguous axis assignment or a multi-file OME series should identify the unresolved source and the affected panel.
