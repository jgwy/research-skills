# Method: source-bound schematics (sci-figure-forge 1.3.0)

The problem this skill solves: a base agent asked for a "mechanism figure" draws an illustration. It flips
inhibition into activation, flattens containment into peer boxes, invents doses and gene names, colours a legend by
hand so it no longer matches the data table, and ships a raster that cannot be edited. Each of those is checkable,
so the skill moves them out of the model's judgement into a deterministic build.

## Pipeline

1. **Ingest** (`init`). Every file under `/input` becomes addressable units with stable ids (PDF text blocks per
   page, workorder JSON leaves, CSV rows, SVG text elements, OCR of images and scanned PDFs). The caption of the
   target figure and every paragraph citing it are collected into `focus.md`, so the model reads the evidence
   for that figure first. An early contract-complete `result.json` exists from the first minute.
2. **Extract** (model). The model writes a compact spec: groups (hierarchy), entities (typed), relations
   (typed, directed), each with a source id and verbatim quote; plus data mapping, chart, edits, gaps,
   confirmations and the workorder requirements mapped to element ids.
3. **Verify** (`build`). Deterministic checks, each reported as PASS/WARN/FAIL in `compliance_checks`:
   - traceability: every quote is found verbatim (normalised for case, dashes, Greek letters, hyphenation) in its
     cited unit; otherwise re-anchored to the unit that holds it, or FAIL;
   - label-source: numbers and gene-like tokens in labels must occur in the source (invented values FAIL);
   - relation-sign: an activation whose quote reads negative (inhibit/block/reduce...) or an inhibition whose quote
     reads positive is flagged; relation-direction: quote names the target before the source without "by";
   - relation-grammar: `-|` must be an inhibition; part-of/located-in becomes containment, not an arrow;
   - containment: every entity is drawn inside its group box and inside no foreign group;
   - layout: node overlaps, label overflow, relations crossing nodes, relation crossings, out-of-canvas;
   - typography: smallest text at final print size vs the workorder minimum (font size raised when needed);
   - data-mapping: legend categories = categories of the data rows mapped to drawn elements; palette covers every
     category; entity categories that disagree with the data FAIL; unmapped rows listed;
   - requirements: each workorder requirement points at existing element ids or a recorded gap;
   - export: PDF fonts embedded (pdffonts), every label present as selectable PDF text, PNG pixel size and dpi tag,
     ink fraction / bounding box / margins (pixel inspection without a vision model).
4. **Render**. Layered SVG at physical size (mm), Inkscape layers (groups, relations, entities, relation labels,
   legend, data panel), live `<text>`, every element `id` + `data-source`. Arrowheads, T-bars and dashes are
   explicit geometry because common converters drop `<marker>` and `stroke-dasharray`.
5. **Edit**. `## edits` produce v2 from the same verified model with frozen geometry; the build diffs v1 and v2
   SVG element by element and reports unexpected changes. `svgedit` does the same for an SVG supplied as input.

## Layout

`bands`: one band per top-level group in the given order (e.g. extracellular -> membrane -> cytoplasm -> nucleus,
or sample -> processing -> measurement). Inside a band, entities flow left to right by causal rank (longest path
over directed relations, feedback edges removed by DFS); a hub with two or more targets in its own band gets its
targets on a sub-row below. Rows wider than the canvas wrap. `layered`: rows by causal rank, groups drawn around
members. Edges are straight unless they would cross an entity, then a quadratic curve bent to the free side and
kept inside the drawing area. Relation labels are placed at the first point along the edge that overlaps no entity.

## Limits (known)

- Layout is heuristic: dense graphs (> ~30 entities, many feedback edges) need `pos=row,col` hints.
- Text width is estimated from Helvetica metrics; a much wider substitute font can overflow boxes (the build
  checks the estimate, not the rendered glyphs).
- The model cannot see images: figure panels that exist only as raster images are read through OCR and captions.
- Colours are RGB (sRGB). CMYK conversion for print is left to the journal pipeline.

## Changes in 1.3.0
- Layout: a labelled edge between row neighbours gets room for its label pill on the line; legend swatches show the
  real node colours; finer bends are tried before an edge crosses a node; bent edges avoid group titles; a legend
  header never ends a column; relation pills stay on the canvas.
- A title wider than the canvas is set smaller on one line (floor = body size); a long subtitle continues on extra
  lines instead of running off the canvas.
- When a data table drives the fills, entities outside the table are neutral grey, so no type tint can be read as a
  data category.
- Checks: loss-of-function quotes whose drawn sign disagrees; workorder panels that the
  figure does not letter.
