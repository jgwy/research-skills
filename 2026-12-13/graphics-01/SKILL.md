---
name: scientific-figure-series
description: "Use an available image generation/editing model and registered source assets to create a consistent, reusable scientific figure series. Handles fixed labels, repeated object counts, reserved regions, and subsequent additions to an approved series."
---

# Unify a scientific figure series

Read the case, its actual panels and its requested deliverables. Identify each scientific role, the source object or official asset, the approved exemplar, and the required number of occurrences in each panel. Separate the art to edit from labels, connectors, numbers, orientations and other locked content. Use an available image model to produce the requested visual change. Preserve its actual raw result. Reuse a single approved result wherever that role recurs unless the work order explicitly distinguishes variants.

## Image-edit and layout workflow

From the installed directory, run:

    python3 model_series.py prepare PLAN.json /app/output/project

Write the short plan using [the interface](FORMAT.md). For every role awaiting an image edit, the project contains jobs/ROLE/request.json and prompt.txt with the ordered draft and style-reference paths. Attach both actual images to the available editing tool: original artwork first, approved style exemplar second. The edit prompt identifies the physical object, required details and style. Request a clean reusable artwork plate; keep scientific lettering and connectors in editable layers. When the task requests a full-figure edit or requires a textured area to be restored, provide the actual original image to the model and retain its complete returned plate. Use only the authorized crop/mask when composing it. Put the tool invocation and return in the work record.

Import the **actual image tool result** once. Accept a returned local PNG/JPEG/WebP path, a data-image URL in a provider JSON wrapper, or a structured result with exactly one returned image:

    python3 model_series.py ingest /app/output/project ROLE RETURN --provider TOOL_NAME --call-id ACTUAL_OPERATION_ID

A JSON wrapper may already contain provider and operation_id, in which case omit the flags. If the provider exposes no operation identifier, give the true tool name only. The importer archives the original bytes, source dimensions, background policy and resulting crop. It removes only the edge-connected exterior for an isolated asset; internal white regions stay intact unless the source explicitly designates an interior hole. If no image model is available, record the outstanding edit, faithfully distinguish supplied artwork from model returns and report the corresponding limitation in result.json.

    python3 model_series.py build /app/output/project /app/output

The builder keeps labels and scientific lines in their source coordinate system, uses one artwork definition and named instances per role, preserves aspect ratio, applies approved style tokens to named elements, enforces required counts, and chooses among authorized placements outside reserved space. Optional anchor constraints keep attached objects within a specified distance of a fixed endpoint. Inspect the previews for scientific meaning, object identity, view direction, palette, typography and legibility. A raw model return may still need another genuine edit if it changes the requested object.

The build writes the SVGs, PNGs, style-config.json, asset-map.json, placement-report.json and result.json. Use the case’s output names and add any requested metadata fields. The project carries the reusable assets and their provenance, including its actual returned plates. For a new panel, prepare the additional panel declaration against the same project and use build with --only PANEL_ID. For replacing a registered panel, use prepare --replace-panel with a plan containing only that panel. The other figures retain their approved renderings.

For editable SVG work involving existing nested transforms or local asset fragments, series.py remains available. It imports approved native vector groups with their ancestor styling and element IDs, verifies selector counts and supports per-panel output. Permit generated art to control appearance while keeping the original scientific relationships, stage sequence and connections explicit.
