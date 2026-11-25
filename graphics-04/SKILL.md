---
name: route-figure
description: "Required for every 实验装置与技术路线图 case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Source-traceable apparatus, process-flow and technical-route figures (实验装置图/流程图/技术路线图) from a paper or methods text plus a figure workorder: verified entity-connection-step spec, deterministic layout, layered editable SVG + draw.io + DOT, PNG/PDF exports with pixel/font checks, and a source-preserving edit record in result.json."
---

# route-figure: apparatus and technical-route figures you can trace, edit and re-run

**Start here.** Read this whole file before any other tool call on the case, then follow its steps in order with the bundled scripts; do not hand-build the deliverables or write your own generator scripts.

`SK=/skills/weekly-skill` (if installed elsewhere, use the directory of this SKILL.md). All commands:
`python3 $SK/scripts/rf.py <command>`. Budget: 64 requests / 900 s / 16K tokens per reply. This recipe needs
10-16 requests. **No subagents, no web search, no `read_image`** (the model is text-only here; the build inspects
pixels for you). Never write your own drawing script: the spec + `rf.py build` is the only drawing path.
**Do not open the skill's scripts/ or docs/**; this file has everything, and build messages name the line to fix. Do not tune `height_mm`, `direction` or
`max_node_width` to silence a C11 height WARN: when a multi-panel figure is taller than the page, the build also
exports every panel as its own page-sized figure (`<fig>_panelA.*`, ...); a tall figure is acceptable, a wrong one is not.

## What it does

The usual failure is a figure that looks right but is wrong: component names that do not match the text, invented
tubing, reversed arrows, step numbers out of text order, legend colours that differ from the drawing, a raster-only
deliverable, CJK text turned into boxes. This skill makes the figure from a **structured intermediate
representation** (stages, entities, connections, numbered steps; each with a source id and a verbatim quote), then
`rf.py build` checks it against the material and renders it deterministically:

- every entity / stage / flow quote is found verbatim in the material (re-anchored if cited at the wrong unit);
- numbers in labels must occur in the cited text; dangling edges, self-loops, duplicate ids fail;
- step numbers must run 1..n (parallel branches 3a/3b) and follow the source-text order; arrows may not run against
  step order unless typed `recycle` (loops are drawn as return lanes);
- one legend generated from the encodings actually used; the PNG pixels are scanned for every legend colour;
- layered SVG (Inkscape layers, live `<text>`, one `<g id="node-ID">` per element with `data-source`), draw.io and
  Graphviz files, the spec itself; rebuilding from the saved spec must reproduce the SVG byte for byte;
- PNG at the workorder dpi and width, PDF with embedded fonts and extractable label text (CJK font auto-selected);
- `rf.py edit` applies a requested change to the spec and proves which SVG elements changed (all others identical).

## Run recipe

1. **Init (1 request).** `python3 $SK/scripts/rf.py init` — writes a skeleton `/app/output/result.json` with every
   `output_contract` key, ingests every file under `/input` (PDF -> units `p<page>.<n>`, text -> `s<n>`, workorder
   JSON -> `w.<key>`), prints case.json, the full workorder, and `/app/work/rf/index.md` (headings, figure captions,
   units dense in apparatus/step words, digest ranges).
2. **Read (1-2 requests).** Read the digests `/app/work/rf/digest/digest_NN.md` that hold the Methods / the figure the
   workorder names (all of them if <= 6, in ONE turn of parallel reads). If the workorder asks to redraw a paper figure
   (e.g. "figure03") read its caption; if its labels matter and are only in the image, `rf.py ocr --pdf FILE --page N`
   adds OCR units you can cite (`ocrN.k`). Extract: components/units, materials, ports/interfaces, connections
   with direction, flows (material, gas, energy, signal, waste), steps in text order with parallel branches, loops
   and termination conditions, phases/stages with their goals, inputs/outputs, and every explicit workorder requirement.
3. **Write the spec in small files, one file per reply, and build after the first panel.** The build REFUSES any
   spec file with more than 32 element lines or 6.5 KB (one reply is capped at 16K tokens). Files are read in this order and
   concatenated, so a file may simply continue the previous one:
   - (a) `/app/work/figure.spec.md`: header + `=== panel A: ... ===` + `mode:` + `## stages` (if any) + `## nodes`
     of panel A (<= 25 lines);
   - (b) `/app/work/figure.spec.part01.md`: `## edges` of panel A;
   - then **build now** (step 4): this writes a contract-complete result.json and a real figure, so a run cut
     off later still delivers;
   - (c) `figure.spec.part02.md`: `=== panel B: ... ===` + mode + stages + nodes; (d) `figure.spec.part03.md`:
     edges of panel B + `## gaps`, `## confirm`, `## requirements`; build again.
   One-panel figure: (a) nodes, (b) edges + gaps + confirm + requirements. If a build says REFUSED, do not rewrite
   anything: run `python3 $SK/scripts/rf.py split` (re-chunks the files, content unchanged) and build again.
   Label language = the language of the workorder/case instruction text (Chinese workorder -> Chinese labels;
   English workorder and English source -> English labels, even though task.md is Chinese); quotes stay verbatim in
   the source language. Keep reasoning short: plan once, then write each file.
4. **Build (1 request each time).** `python3 $SK/scripts/rf.py build`. It prints ERROR / WARN / FAIL lines naming
   the spec line to fix, and writes all files + result.json.
5. **Fix (1-3 requests, max 2 rounds).** Fix only the named lines with the edit tool, rebuild. Never "fix" a quote
   by paraphrase: copy the exact words from the digest, or drop the element into `## gaps`.
6. **Source-preserving edit (1-2 requests).** If the workorder/case asks for an edit (rename, add a component, change
   a flow, recolour), apply exactly that:
   `python3 $SK/scripts/rf.py edit --reason "<workorder text>" --op "COL.label=New label" [--op ...]`.
   Ops: `ID.label=..`, `ID.type=..`, `ID.step=..`, `ID.stage=..`, `ID.value=..`, `ID.ref=p3.2`, `ID.quote=..`,
   `+nodes: <full node line>`, `+edges: <full edge line>`, `-ID`. It writes `<fig>_v2.*` and an edit record
   (changed / added / removed / moved-only / identical element ids) and makes v2 the delivered version.
   If the case gives an existing SVG to edit, use `rf.py svgedit --in /input/x.svg --set "old=>new" [--fill ID=#hex]`
   (every other byte kept). If no edit is requested, do not change the drawing: run
   `rf.py edit --reason "editability check (no edit requested)" --op "<any node ID>.note=editability check"` (a note is
   not drawn, so v2 shows the same figure and the record proves the round trip).
7. **Finish** right after the edit build says `status=completed` (WARN lines are optional; do not re-verify what
   the build already checked; stop polishing after ~600 s). Past ~600 s with panel B not yet written: write
   only its stages + nodes + key edges in one small file, build, do the edit, finish.
   Reply with 5 lines: status, figure files, counts, open gaps/confirmations. Do not hand-edit result.json; put
   anything extra into the spec (`## gaps`, `## confirm`, `## notes`) and rebuild.

Never stop without a build: even a partial spec gives an honest partial result.json and real exports.

## Spec format (complete for the agent; human reference: docs/SPEC_FORMAT.md)

Shown as one block for reading; write it as the small files (a)-(d) of step 3.

```
title: Soil-column leaching rig and sampling route
figure_id: figure03
=== panel A: Leaching rig ===
mode: apparatus
## nodes
TANK | Feed carboy (10 L) | vessel | value="pH 5.6" @p2.1 "a 10 L feed carboy of artificial rain at pH 5.6"
SYR | Syringe pump | device | @p2.1 "delivered to the column top by a syringe pump"
COL | Soil column | vessel | @p2.2 "the acrylic soil column"
## edges
TANK -> SYR | glass line | material | @p2.1 "the syringe pump draws from the feed carboy"
SYR -> COL | top inlet | material | @p2.1 "delivered to the column top by a syringe pump"
=== panel B: Sampling route ===
mode: route
## stages
S1 | Phase 1 · Column packing | @p1.3 "column packing and conditioning"
## nodes
B1 | Pack column with sieved soil | step | stage=S1 step=1 value="1.2 g/cm3" @p2.4 "packed with sieved soil to 1.2 g/cm3"
B2 | Density deviation more than 5%? | decision | stage=S1 step=2 @p2.4 "repacked if bulk density deviated by more than 5%"
## edges
B1 -> B2 | | sequence
B2 -> B1 | yes: repack | recycle | @p2.4 "repacked if bulk density deviated by more than 5%"
## gaps
- Length of the line from the pump to the column top is not stated | kind=missing
## confirm
- Pump model (the text says only "syringe pump")
## requirements
- required parts named in the workorder => TANK,SYR,COL
```

- Node line: `ID | label | type | attrs @source "verbatim quote" || note`. Types: device, vessel, sensor, control,
  material, step, method, decision, output, milestone, waste (aliases accepted: pump, chamber, detector, reagent,
  sample, process, goal, data ...). Attrs: `stage=S1`, `step=3` / `3a`, `value="..."` (a parameter shown under the
  label; its numbers must be in the quote), `order_note="..."`.
- Edge line: `SRC -> DST | label | type | @source "quote"`; `<->` for two-way. Types: material, gas, energy, signal,
  sequence, recycle, waste, depends. `sequence`/`depends` edges between numbered steps may omit the quote (derived
  from the numbering); every other edge needs its quote.
- `(I)` before `@` marks an inferred element (drawn dashed) and needs `|| reason`. Anything the material does not
  state goes into `## gaps` (`kind=missing|ambiguous|conflict`), never into the drawing as fact.
- Header keys: `title`, `figure_id`, `mode` (apparatus | process | route), `direction` (LR | TB), `width_mm`, `dpi`,
  `height_mm` (page limit, default 240). Width/dpi default to the workorder (else 180 mm, 300 dpi).

## Rules

1. **Names from the text.** Labels use the material's component and step names (shortened, never renamed); same-kind
   parts get distinct names exactly as the text distinguishes them (column 1/column 2, inlet/outlet). Obey every
   workorder constraint on naming.
2. **Only stated connections.** Draw an edge only when its quote names both ends and the direction (from -> to as
   the material flows). If you infer a link (order of parts on a line, which port feeds what), mark the edge `(I)`
   with `|| reason`: it is drawn dashed and listed as inferred. Follow the physical chain the text describes;
   never reverse it for layout.
   A `decision` label keeps the source's condition and comparator exactly
   and its exits are labelled with what the text says happens. Unknown order -> one choice + a `kind=ambiguous` gap. Conflicting statements -> `kind=conflict`
   gap citing both ids + a `## confirm` item.
3. **Complete for the workorder.** Every component, flow (including waste exits and return flows), step,
   branch, loop and termination condition the workorder scope names; map each workorder requirement in
   `## requirements` to element ids. Missing in the material -> gap, not an invented node.
4. **Route = progression.** Stages are ordered phases with goals; steps inside are numbered in text order;
   dependencies between stages are edges, not just adjacency.
5. **Parallel branches are branches, never a chain.** When the text says "in parallel", "simultaneously",
   "separate lines", "in each of", or gives independent processing paths
   that are later combined, draw them as sibling nodes numbered `Na`, `Nb` (`Nc` ...): one edge from the common
   predecessor to each sibling and one edge from each sibling to the common successor (the merge step). Do not chain
   `Na -> Nb`. A loop (repeat until / if not, then) is a `decision` node with labelled exits (`yes`/`no` or the stated
   condition) and a `recycle` edge back to where the text says the repetition restarts.
6. **Distinct parts stay distinct.** Two parts of the same kind with different roles, models or connections in the
   text are two nodes, each with its own connections.
7. **Short labels.** Node label = the component/step name, <= 6 words or 14 CJK characters; parameters go in
   `value="..."` (one short line); the quote carries the full sentence. Edge labels only when they carry
   information (rate, phase, fraction, condition), <= 4 words / 8 CJK characters. Long labels make the figure tall.
8. **Size.** <= ~22 nodes per panel. More: group sub-steps into one node with `value="..."`.
9. **Route mode** always draws one band per stage (top to bottom, steps left to right inside the band, wrapped when
   long). Use `mode: apparatus` (left to right, rows wrapped) for circuits and set-ups.

## Outputs (/app/output)

`<fig>.svg` (layered editable source), `<fig>.drawio`, `<fig>.dot`, `<fig>.spec.md` (re-run source), `<fig>.png`,
`<fig>.pdf`, `<fig>_content_map.csv`, `<fig>_layout.json`, `<fig>_report.md` (files + hashes, content map, legend
rules, checks, exceptions, export parameters, version log, edit record, how to edit), `<fig>_v2.*` +
`<fig>_v2_edit_record.json` after an edit, and `result.json`: `case_id`, `status`, `editable_source`,
`export_artifact`, `content_map` (element -> svg id -> encoding -> legend -> source ids -> quote -> verification),
`compliance_checks` (C01-C14 PASS/WARN/FAIL with detail), `exceptions` (errors, warnings, gaps, conflicts,
confirmations, renderer failures), plus `provenance`, `edit_record`, `uncertainty`. Other contract key names are
mapped by meaning.

## Exceptions

| situation | handling |
|---|---|
| no case.json / bad JSON | init says so; build from the files present, status stays partial |
| scanned PDF (no text) | `rf.py ocr --pdf F --page N` per relevant page, cite `ocrN.k` units |
| figure only as an image | caption + OCR units; labels not readable -> `## confirm` |
| parameter missing for a part | draw the part without the value, add `kind=missing` gap |
| ambiguous order / conflicting interfaces | one reading drawn + `kind=ambiguous` / `kind=conflict` gap + confirm |
| quote not found | build re-anchors if it exists elsewhere; else copy exact words or move to gaps |
| CJK font missing | build picks a CJK font via fc-list; C13 fails if PDF text is not extractable -> report |
| renderer missing | matplotlib -> cairosvg -> rsvg-convert -> inkscape -> headless Chrome -> LibreOffice; logged |
| canvas overflow / tiny text | build wraps rows and checks >= 6 pt and page height; split into panels or group steps |
| time > 700 s | stop editing; run `rf.py build` once so result.json matches the latest spec |

For human maintainers only (the agent never needs them during a case): `README.md`, `examples/minimal/`, `docs/SPEC_FORMAT.md`, `docs/METHOD.md` (layout, encoding rules, checks, failure list, limits, maintenance).
