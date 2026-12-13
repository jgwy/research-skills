# Repairing two-panel XRD artwork

## Good task

A materials researcher has a finished powder diffraction illustration with reliable experimental profiles. Its specimen captions, angular ticks, peak positions, legend colors and standard-card identifiers may have changed during assembly. A reviewer needs a local repair that preserves the measurements, records the reason for each edit and produces the same figure in vector and raster form. The inputs are the supplied SVG, PNG, data.json and conversion tool. Unknown phase identification and reinterpretation of experimental measurements lie outside this scope.

## Good work

Read SKILL.md and run `python3 fix_figure.py INPUT_PACKAGE OUTPUT_DIR`. The entry point retains the source SVG document, resolves explicit links to data.json, applies localized edits and regenerates the PNG. The panel_sources.py module associates individual annotations with their panel, specimen or reference card. It checks horizontal tick positions against each panel's linear scale and uses the original metadata when a single peak falls in the stated detail window. An explicit JSON binding file can identify a differently named element or provide a display format. Conflicting assignments stay visible for review.

Each changed field has an original value, revised value, data pointer and reason. The result record distinguishes the number of elements from the number of changed fields. The supplied converter is tried first. If its dependencies fail, an alternate local renderer can provide a review image and the report records the limitation.

## Good effect

On a synthetic survey and detail illustration, the earlier matcher could not associate the panel-specific fields. The revised entry checked 22 fields and corrected six printed annotations and one legend stroke. The two SVG documents had the same 57 elements in the same order. The four experimental paths, element transforms and all other marks stayed unchanged. The supplied converter exported a 1200 by 630 PNG. A separate rendering of the corrected SVG had zero mean absolute channel difference from that PNG, using the same rendering library.

A second example with vertically stacked panels used an array of sample records and a legend swatch styled inside a path. Four of six bound fields required correction. All five paths retained their geometry. The supplied converter produced a 600 by 300 image when its native Cairo dependency was available. A separate run without that dependency delivered a PyMuPDF preview and marked the export for review. These observations cover the two local illustration packages. Complex stylesheets, compound text and ambiguous peak assignments can require explicit bindings or individual attention.
