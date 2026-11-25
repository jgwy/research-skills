# Method, checks, limits (route-figure 1.6.0)

## Pipeline

1. `init`: material -> numbered units (pdftotext per page, PyMuPDF / pdfplumber fallback; docx XML; JSON flattened
   to key paths; CSV rows; OCR on demand with pdftoppm + tesseract eng+chi_sim). Digests < 6.5k chars (one tool read
   never truncates). Index of headings, captions and units dense in apparatus/step words.
2. Agent writes the spec (structured intermediate representation: stage - entity - connection - step - flow).
3. `build`: parse -> verify -> layout -> render -> inspect -> report.
   - Layout (stdlib, deterministic): loop/recycle edges and DFS back edges are excluded from ranking; longest-path
     ranks; pure sources pulled next to their first consumer; barycentric ordering (6 sweeps); columns wrapped into
     rows to fit the target width; edges between adjacent columns get one elbow, all others run in horizontal lanes
     between rows (entering targets from the left), so no segment crosses a node. Route mode lays each stage out
     the same way inside a band, with a stage column and progression arrows on the left; stage-to-stage edges cross
     in the band gap. Short returns to the neighbouring column use a local elbow instead of a lane. Up to 30 candidate
     layouts (font factor 0.92 / 0.84 / 0.76 x left-to-right rows or top-to-bottom ranks x five start orders for the
     barycentric sweep; smaller fonts are tried only if nothing fits the page) are scored: fit to the
     page height first, then edge-edge crossings + 5 x edges through nodes + a font penalty; the best is kept. A multi-panel figure taller than the page is also exported
     panel by panel (`<fig>_panelA.*`).
   - Rendering: SVG written directly (layers stages/edges/nodes/labels/legend/annotations; arrowheads as polygons so
     every editor shows them); PNG/PDF drawn by matplotlib from the same primitives (pdf.fonttype 42 = embedded
     TrueType, falls back to Type 3). Fallback renderers for the SVG: cairosvg, rsvg-convert, Inkscape, headless
     Chrome, LibreOffice.
   - Font: CJK labels -> best `fc-list :lang=zh` sans regular face; else DejaVu Sans. The same family leads the SVG
     font-family list.
4. `edit`: line-level ops on the spec -> v2 build -> element-level SVG diff (identical / moved only / changed /
   added / removed). `svgedit`: text or fill change on a given SVG, every other byte kept, re-exported.

## Checks (result.json `compliance_checks`)

C01 entities/stages verbatim-sourced; C02 edges sourced; C03 label numbers in source; C04 no dangling/self-loop;
C05 step numbering 1..n in text order; C06 arrows agree with step order; C07 legend = encodings used, each colour
present in PNG pixels; C08 layered SVG with live text and per-element groups; C09 byte-identical rebuild from the
spec; C10 no overlap / edge through node / overflow, with the edge-edge crossing count; C11 width, page height, smallest text >= 5.5 pt; C12 PNG size,
dpi tag, non-blank, not clipped; C13 PDF fonts embedded, every label extractable (no tofu); C14 workorder
requirements mapped.

## Failure list this skill was built against

Renamed components; invented tubing; reversed flow arrows; a return flow drawn as a forward edge; waste exit
missing; steps renumbered or out of text order; parallel branches flattened; stages drawn as a flat list; legend
colours not matching shapes; raster-only output; text converted to outlines (not editable); CJK boxes; tiny text
after scaling to column width; figure clipped at the canvas edge.

## Limits

- Layout is layered/orthogonal: good for circuits, flows and routes; not a physical CAD drawing (no real geometry,
  no zoom insets). An inset can be drawn as a separate panel.
- Edges spanning more than one row of a wrapped layout may cross a node; C10 reports it (WARN).
- Quote verification proves the words exist in the cited unit, not that the drawing interprets them correctly:
  the `## gaps` / `## confirm` lists carry that residual uncertainty.
- The agent may be text-only; pixel checks are numeric (size, colours, bbox), not visual review.

## Maintenance

Stdlib Python 3.8+; matplotlib and PIL optional (fallbacks logged). Version string in `scripts/rf.py` (`VERSION`, now 1.6.0).
Add a node/edge type in `scripts/rf_spec.py` (NODE_TYPES / EDGE_TYPES / aliases); the legend and checks pick it up.
