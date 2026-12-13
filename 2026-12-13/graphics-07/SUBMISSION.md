# Fluorescence micrographs with calibrated scale bars

## Good task

A microscopy core comparing several fields needs the same acquired channel to retain its identity and display range across the figure. The acquisition order and pixel pitch can change between stacks. Swapping two pages or copying one bar between objectives can change the apparent signal or physical scale. This workflow produces full-field single-channel and merge panels from existing monochrome TIFF planes, with source metadata and a figure another researcher can edit.

## Good work

SKILL.md guides source interpretation and the two-argument command. make_figure.py reads figure.json, resolves named channels against embedded OME XML or an acquisition sidecar, and converts the physical X and Y spacing to micrometres. scripts/microfig.py applies the shared display transformation, renders the panels, and measures the bars on the final PNG. The SVG retains editable text over bitmap panels; PDF and 300 dpi PNG provide print and raster versions. figure_info.json links each display range, panel, source plane and physical bar, and result.json supplies the case-level output record. README.md includes the input interface and the procedure for mapping a new study's field names.

## Good effect

An original offline calibration-target example used two multi-page 16-bit TIFFs with opposite acquisition channel order. One reported spacing in embedded OME XML, in nanometres, and the other in a JSON sidecar, in micrometres. The single command produced all five requested files, matched the two acquisition orders, and used a single pooled display window for each channel. The final 300 dpi PNG contained six calibrated bars. Remeasurement recovered the requested bar length within 0.32% in each panel. An additional single-channel acquisition was rendered with a marked missing panel and a merge containing only its acquired channel. The exercise measures rendering and provenance on synthetic targets. Calibration accuracy on an experimental sample still depends on its acquisition metadata.

A second constructed example used geometric intensity targets with different aspect ratios, a declared embedded OME source, a JSON calibration in nanometres, explicit channel bounds and bars on the merge panels only. The original files were passed directly to the two-argument command. The SVG, PDF and PNG each showed six full fields. Both fixed windows and the two contributions to each merge were retained. Independent remeasurement of the two requested bars on the PNG recovered their physical lengths within 0.12%. This exercise covers a static geometric comparison. It does not establish acquisition accuracy or validate unknown metadata conventions.
