---
name: scientific-figure-series
description: "Required for every scientific figure series style, asset reuse, panel replacement or incremental addition case. Read this SKILL.md before editing /input/case.json materials."
---

# Scientific figure series

Read the case, task and referenced files. List required output fields, basenames, dimensions, formats and source-to-panel assignments. Inspect every panel and its exemplar in the source orientation. Separate scientific invariants (labels, units, direction, stage order, node and connector counts) from the changeable appearance. Follow the case for which panel establishes the style and which panel versions are frozen.

Make an asset registry keyed by scientific role. Record source file/element, viewBox, semantic meaning and intended panel occurrences. Make named style tokens for the actual requested palette, typography, outline, geometry and spacing. Compare visual assets to the reference, including silhouettes, shape vocabulary and placement. Preserve distinct roles even if visually similar.

Use the provided image editing or generation interface when the case calls for it. Supply the original and approved exemplar, precisely bound the editable region, and request the reusable artwork without lettering. Compose supplied assets as supplied and keep all lettering, connections and placement in the editable master. For raster imports, embed approved local raster assets at their native aspect ratio. Keep originals and the generated model output in the work directory. Record the actual method and any tool limitation.

For SVG sources use the bundled stdlib editor. Prepare an explicit JSON plan in the work directory. Paths are relative to the plan or absolute. The top-level fields are `styles` (role to SVG presentation attributes), `assets` (role to file, optional element_id and viewBox), and `figures` (ordered records with input, output and rules). A rule contains `match` with optional tag, attrs, text, an exact integer `count`, and a style role, asset role or both. Match by unique id when possible. Icon replacement accepts an optional `box` array [x,y,width,height] in the parent coordinate system; it otherwise reads the target rectangle. Choose a drawable leaf for replacement. Never target a group containing protected scientific text or connectors. Prefer a standalone SVG asset with inline fills; if a selectable group inherits styling, extract it with inherited transforms and computed paints before import. Use vector paint and live text for series-wide changes.

Run `python /skills/weekly-skill/series.py PLAN OUT`. The printed JSON records actual match counts. For new panels copy the closest homologous layout, substitute current content and keep the same registry. Use case-directed per-panel differences and do not duplicate a previous panel's scientific labels. If the inputs are JSON or raster only, generate the editable master from the specified geometry, preserving any raster background and registered coordinate frame; the SVG editor can then operate on its leaf elements.

For a mid-series replacement, append or update its figure rules in the existing plan and pass `--only PANEL-OUTPUT.svg` to regenerate just that deliverable. Each placed icon has a `data-series-asset` role and retains its intrinsic viewBox in a nested viewport; these names allow a downstream editor to identify shared roles without relying on color. Source artwork is stored once per role within each output SVG.

Deliver each required SVG and render each requested PNG at the contract dimensions with CairoSVG, Inkscape or rsvg-convert. Inspect the outputs at full and reduced scale. Confirm label readability, endpoint counts, orientation, approved asset placements, and that every panel uses the same styles for the same roles. Export the reusable registry and style configuration using accessible output-relative paths; include referenced artwork when a consumer would otherwise need a work-directory path. Write result.json last with the actual case_id and all output_contract fields, exact filenames and types. List limitations only where an expected capability was unavailable.

## Nested source artwork

When a series asset is a nested group, set element_id to the actual artwork. The importer retains the selected group's enclosing transforms and inherited paint, and keeps its source viewport. Inspect the final panel at native size against the selected asset, including the placement of the symbol and the unchanged text.
