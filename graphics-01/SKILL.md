---
name: sci-figure-forge
description: "Required for every 科研示意图生成与编辑 case (/input/case.json): read this SKILL.md first. Turns a source paper + figure workorder (+ data table, + existing SVG) into a source-bound editable relationship / mechanism / workflow schematic: verified entity-relation spec -> layered SVG with live text -> PDF/PNG/TIFF exports with journal checks -> source-preserving v2 edit with element diff -> contract-complete result.json."
---

# sci-figure-forge: run recipe (do this first)

`SK=/skills/weekly-skill` (if installed elsewhere, use the directory of this SKILL.md). Python: `python3`.
Budget: 64 requests / 900 s / 16K tokens per reply. This recipe needs about 10-16 requests and 3-8 minutes.
Do NOT spawn subagents, do NOT use web search, do NOT call `read_image` (the model is text-only here; the
build inspects pixels for you). **This file is complete: do NOT open `scripts/`, `docs/` or `examples/`**
(not needed; costs time). Keep every reply short: plan
once, then write.

1. **Init (1 request).** `python3 $SK/scripts/figtool.py init`
   Writes an early contract-complete `/app/output/result.json` (status partial), ingests every file under `/input`
   (PDF -> units `p<page>.<n>`; workorder JSON -> `wo:<path>`; CSV rows -> `<stem>:r<n>`; existing SVG text ->
   `<stem>:t<n>`; images -> OCR), prints the case fields and the workorder, and writes `/app/work/fig/focus.md`
   (workorder + caption of the target figure + every paragraph citing it) and `digest_NN.md` (all units).
2. **Read (1 request).** Read `/app/work/fig/focus.md` and the digests you need in ONE turn (parallel reads).
   For a long paper read focus.md plus the Results digests; use `python3 $SK/scripts/figtool.py find TERM ...`
   for any entity you still need to locate (prints unit ids + text). Read the workorder fully if init truncated it.
3. **Write the spec (1-2 requests)** to `/app/work/figure.spec.md` with the write tool, format below.
   Extract first, draw second: every entity, group and relation comes from the source with a verbatim quote.
4. **Build (1 request).** `python3 $SK/scripts/figtool.py build`
   Verifies quotes and labels, renders `figure.svg` (+ `figure_v2.svg` when `## edits` exist), exports PDF/PNG/TIFF,
   checks fonts, dpi, pixels, overlaps, containment, sign/direction, data-legend mapping, then writes
   `content_map.csv`, `edit_record.json`, `figure_report.md`, `result.json`. It prints FAIL/WARN lines.
5. **Fix (1-4 requests, max 3 rounds).** Fix every FAIL with the edit tool on the named spec line, rebuild.
   WARN lines: fix sign/direction/containment/panels/layout ones; data or font WARNs are fine once explained in `## gaps`.
6. **Existing SVG to edit?** If `/input` holds an SVG the case asks you to modify, also run
   `python3 $SK/scripts/figtool.py svgedit /input/<file>.svg /app/work/svg_ops.txt` (ops below): it edits that file
   in place-preserving mode, exports PDF/PNG and writes `<name>_edited_edit_record.json` with an id-level diff.
   Mention the edited files in `## notes` and rebuild once so result.json lists them.
7. **Finish** when the build prints `status=completed` (or after 700 s: rebuild once, stop). The build already
   checked the files, fonts, pixels and text layer: do not re-inspect outputs with ad-hoc python. Reply with a 5-line
   summary. Never hand-edit result.json; put extra facts in `## notes` / `## gaps` / `## confirm` and rebuild.

Never stop without a build: even a partial spec produces an honest result.json and previews.

## Spec format (`/app/work/figure.spec.md`)

```
title: <what the figure shows; printed as the figure title (show_title: no to hide)>
subtitle: <system, condition, colour encoding, e.g. "Pilot batch, 42 °C; node colour = firmness grade">
figure_id: figure03
canvas: 180mm              (width; 85-89mm single column, 180mm double; from the workorder when it says)
font: Arial                (workorder font; the build keeps a fallback stack and reports substitution)
font_size: 7
dpi: 600
formats: svg,pdf,png,tiff  (add eps if asked)
layout: bands              (bands = one horizontal band per top-level group, e.g. compartments or stages;
                            layered = rows by causal rank, groups drawn around members)
panel: a                   (one letter for the schematic; a ## chart panel gets the next letter)

## groups
G1 | Milk phase | order=1 | @p3.1 "verbatim words naming the compartment"
G2 | Gel network | order=3 | parent= | kind=compartment | @p4.2 "..."
G3 | Cooling | order=4 | panel=b | @p2.1 "..."        (panel=<letter>: this group is a lettered panel; do not
                                                     repeat the letter in its label; one group per letter)

## entities
E1 | Milk sugar | type=small_molecule | group=G1 | @p1.2 "the milk sugar"
E2 | Curd (set) | type=material | group=G2 | pos=1,2 | @p2.2 "..."
E3 | <label> | type=material | group=G2 | key=<data key if the label differs> | basis=I | note=<why inferred>
E4 | Starter culture | type=organism | group=G1 | mod=42 °C | @p3.1 "..."    (mod= small badge: stated site/modification/state)

## relations
R1 | E1 -> E5 | converts | @p3.1 "the milk sugar is fermented to lactic acid"
R2 | E5 -| E7 | inhibits | @p3.1 "the acid suppresses spoilage yeasts"
R3 | E5 -> E2 | causes | label=pH 4.6 | @p3.1 "at pH 4.6 the curd sets"

## data                     (optional: a table drives fill colours + legend)
file: data/texture.csv
key: sample                 (column whose values equal entity labels or key=)
color_by: grade             (category column -> colour swatches; a NUMERIC column (ratio, z-score)
                            -> continuous blue-white-red scale centred at 0 with a colour bar)
badge: value                (optional: print each mapped entity's value in a badge under it)
order: soft, medium, firm   (optional legend order; must list every category)
title: Firmness grade (Table 1)

## chart                    (optional: a data panel drawn from CSV values)
file: data/x.csv
kind: bar                   (bar | point)
x: sample
y: firmness
group: batch                (optional series column)
error: sd                   (optional)
ylabel: Firmness (N)

## edits                    (version 2; v1 is kept; geometry of untouched elements is frozen)
X1 | relabel E6 | new=Drained curd | reason=workorder edit 1 | @p2.2 "the drained curd ..."
X2 | retype R10 | new=associated_with | reason=only a correlation is stated | @p3.2 "..."
X3 | reverse R4 | reason=... | @...        X4 | remove E9 | reason=...      X5 | recolor E2 | new=#0072B2
X6 | add-entity E11 | label=Whey | type=material | group=G3 | @p2.3 "..."
X7 | add-relation R11 | E6 -> E11 | converts | @...                       X8 | move E3 | new=G2

## gaps
- <workorder asks for X; the source does not give it> | kind=missing @p3.3
- <text and caption disagree on Y> | kind=conflict @p2.3,p3.2
## confirm
- <item a human must check before submission>
## requirements
- <each explicit workorder requirement> => E1,E2,R10      (ids of groups/entities/relations/edits X1..;
  gap1, gap2 ... for one met by a gap; keywords export, data, chart, legend for those blocks)
## notes
- <decisions worth logging>
```

Fields are separated by ` | `. `@ID "quote"`: ID from the digests (several: `@p2.1,p2.3`), quote = exact words
from that unit (use `...` between exact fragments). `basis=I` + `note=` marks an inference (no quote needed).

**Entity types (shape):** protein, enzyme, kinase, receptor, transcription_factor (rounded box); complex (double
box); gene, dna, rna, mirna, promoter (box); ligand, small_molecule, metabolite, drug, inhibitor, ion (ellipse);
process, phenotype, outcome, disease (hexagon); cell, organelle, tissue, organism, structure, pathogen (stadium);
step, method, device (box); sample, data, measurement, condition (parallelogram); concept, component, material, other.

**Relation types (glyph):** activates (arrow), inhibits (T-bar, red), activates_indirect / inhibits_indirect
(dashed), binds (plain line, no head), converts (blue arrow: produces / is converted to / is expressed as),
translocates (dotted blue arrow), regulates (circle head, sign not stated), precedes (grey arrow, step order),
causes, feedback, measures, input_to, associated_with (dotted, no head, never causal). Arrow token: `->`, `-|`,
`--`. Containment (part_of / located_in / contains) is never an arrow: put the entity in the group.

## Rules

1. **Correct before pretty.** Each relation's type and direction must be what its quote states: "A inhibits /
   blocks / represses / reduces B" is `-| inhibits`, never an arrow; "B is activated by A" is `A -> B`;
   observational "correlates with" is `associated_with`. Indirect or unresolved directness -> `*_indirect` or
   `regulates` + a `## gaps` line. Same entity in two places = two entities joined by
   `translocates`. **Loss-of-function results:** if removing a regulator lowers a target, the regulator promotes
   it; if removing it raises the target, the regulator represses it. The build WARNs when such a quote and the
   drawn sign disagree.
2. **Nothing the source does not say.** No gene, compound, dose, time point or unit that is not in the material
   (the build FAILs invented numbers and flags unknown names). A requested element the material lacks becomes a
   `kind=missing` gap mapped in `## requirements`, never a fake node. Domain labels in the case may be wrong:
   the files are the evidence. A data-table row becomes an entity only when the source gives it a role in the
   figure; other rows go to `## gaps`.
3. **Hierarchy = groups.** Compartments, organs, stages, modules, sample sets are groups; nest with `parent=`.
   Order bands as the reader travels (outside -> inside, upstream -> downstream, time order).
4. **Cover the workorder.** Copy every explicit requirement (required elements, panels, legend, data mapping,
   export parameters, edit request) into `## requirements` and point it at ids or gaps. Use the workorder's
   width, dpi, font, formats and minimum font size.
5. **Data drives the legend.** If a table defines categories or values for drawn elements, use `## data` (and
   `## chart` for values); never type colours or numbers by hand. The build fails a legend that does not match
   the data and lists rows/categories that no element uses.
6. **Edits preserve the source.** Requested changes (relabel, retype, add, remove, recolor, move, reverse) go in
   `## edits` so v1 stays intact and v2 differs only in the targeted elements (the build proves it with an SVG
   element diff). The task requires a source-preserving edit: if the case names none, make the one revision your
   audit shows the figure needs (e.g. a missing stated entity added), each with evidence and a reason; if no revision is justified, say so in `## notes`. A correction of a supplied
   draft SVG with `svgedit` (step 6) also counts as the source-preserving edit.
7. **Panels and layout.** If the workorder names panels (a, b, c ...), give each panel's group `panel=<letter>`
   (the build WARNs `[panels]` when the workorder names panels the figure does not letter; fix it, a panel letter
   per named panel is a required figure element);
   a `## chart` gets the letter after the header `panel:`. Layout hints only when the build complains: `pos=row,col` (1-based: row 1 = first row inside the band; col = order) fixes
   crossings or "relation crosses entity" WARNs; keep labels short (<= 3 words, details in `note=`).
8. **Redrawing a source figure: its own labels are the node list.** focus.md lists short text blocks from the
   figure's page (in-figure labels). Each one is a node of the original: draw it, or say in `## gaps` why not.
9. **Only stated locations.** Draw compartments (cytosol, nucleus, membrane ...) only if the source states them.
   Otherwise group by what the source does state (stage, module, sample), or use `layout: layered` with no groups.
   A structure that contains others (cell, complex) is a group around them.
10. **Removal is repression.** A stated degradation, sequestration or cleavage of Y by X is `X -| Y`
   (or X -> "Y degradation" process -| Y). Use `binds` only for a stated interaction with no stated effect.
11. **Honest status.** Missing material, contradictions and render fallbacks stay visible in `## gaps` /
   `## confirm`; the build copies them into `exceptions`.

## svgedit ops (`/app/work/svg_ops.txt`)

```
text "old label" => "new label"
attr #element-id fill=#D55E00
delete #element-id
attr #shape1 d=M212,58 L212,70
attr #shape1 fill=none
attr #shape1 stroke=#C0392B             (change a glyph's geometry; use the element ids init printed)
```
Read the draft SVG once (it is text) to get element ids and coordinates before writing ops.

## Exceptions

| situation | what to do |
|---|---|
| no / bad /input/case.json | init reports `INPUT_ERROR`; still build from the files present; status stays partial |
| PDF has no text layer | init OCRs it automatically (ids `p<page>.ocr<n>`); quote OCR text exactly, fix glyph errors only in `## confirm` |
| quote not found | build re-anchors it when the words exist elsewhere; else copy the exact words or set basis=I with a note |
| source contradicts itself | draw the better-supported reading, add a `kind=conflict` gap citing both ids + a confirm line; the alternative may be the v2 edit |
| data and legend disagree | the data wins; the build reports it; explain in gaps |
| font missing | build reports the substitute; fonts are embedded in the PDF; keep going |
| converter missing | build falls back (PyMuPDF -> rsvg -> cairosvg -> inkscape -> LibreOffice; pdftoppm/gs for PNG) and logs it |
| > 700 s elapsed | stop editing; build once more; finish |

More: `docs/METHOD.md` (method and checks), `docs/USAGE.md` (install, CLI, outputs, limits, maintenance),
`examples/minimal/` (EXAMPLE ONLY: invented material, its spec and what the build prints).
