# Figure spec format (route-figure 1.6)

The spec is the single source of truth: `rf.py build --spec FILE` regenerates every output from it, byte-identical
for the same spec. One element per line, so an edit changes one line.

## Header (before the first `##` section or panel marker)

| key | meaning | default |
|---|---|---|
| `title` | figure title drawn on top | none |
| `figure_id` | file stem (`figure03` -> `figure03.svg` ...) | workorder `figure_id`, else `figure` |
| `mode` | `apparatus` / `process` (left-to-right layered) or `route` (one band per stage, top to bottom) | `route` if stages exist |
| `direction` | `LR` or `TB` | `TB` for route, else `LR` |
| `width_mm`, `dpi` | physical width and raster resolution | workorder, else 180 mm / 300 dpi |
| `height_mm` | page height limit for the size check | 240 |
| `max_node_width` | wrap width of node labels in pt | 128 (LR) / 120 (TB) |

## Panels

`=== panel A: Set-up ===` starts a panel; each panel has its own `mode` line and sections. Panels are
stacked (A above B) with one shared legend. Node ids must be unique across panels. Header lines before the first
panel apply to all panels.

## Sections

- `## stages`: `S1 | Phase 1 · Goal | optional subtitle | @ref "quote"`
- `## nodes`: `ID | label | type | attrs (I) @ref1,ref2 "verbatim quote" || note`
- `## edges`: `[EID:] SRC -> DST | label | type | attrs @ref "quote" || note` (`<->` two-way)
- `## legend`: `type = custom legend text` (optional override)
- `## gaps`: `- text | kind=missing|ambiguous|conflict @ids`
- `## confirm`: `- item a human must check`
- `## requirements`: `- requirement text => ID1,ID2` (`legend`, `export`, `edit`, `gap` allowed as targets)
- `## notes`: free change notes

## Attributes

`stage=S1` (band), `step=1`/`3a` (badge; must run 1..n in text order), `value="..."` (second line under the label;
numbers must be in the cited text), `order_note="reason"` (accepts a step whose text comes earlier).

## Types and encodings

Nodes: device (blue rect), vessel (light-blue rounded), sensor (purple), control (purple light), material (orange
parallelogram), step (green rounded), method (olive rounded), decision (yellow diamond), output (grey stadium),
milestone (red hexagon), waste (grey dashed). Edges: material (blue 1.8 pt solid), gas (cyan dashed), energy (red),
signal (purple dashed), sequence (black), recycle (green dash-dot, drawn as a return lane), waste (grey dotted),
depends (grey dashed). Colours are distinguishable for common colour-vision deficiencies and each type also differs
by shape or dash, so the figure survives greyscale printing.

## Sources

`@p3.2` = PDF page 3 paragraph 2, `@s12` = text paragraph 12, `@w.export.dpi` = workorder key, `@ocr4.3` = OCR unit.
Quotes are matched after normalisation (case, spacing, punctuation, line-break hyphens); `...` joins fragments of one
unit. A quote found elsewhere is re-anchored and reported.
