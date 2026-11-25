# Drawing rules (what pathfig enforces or draws)

## Interaction vocabulary -> glyph
| type | glyph | typical verbs |
|---|---|---|
| activation | solid line, filled arrow | activates, stimulates, promotes, induces (protein level) |
| inhibition | red line, T-bar | inhibits, suppresses, blocks, antagonises |
| binding | line with dots at both ends, no direction | binds, interacts with, forms a complex with |
| phosphorylation / dephosphorylation | teal arrow + "+P" badge / purple open arrow + "-P" badge | phosphorylates / dephosphorylates |
| ubiquitination, acetylation, methylation, sumoylation | teal arrow (covalent modification) + Ub / Ac / Me / SU badge | ... |
| hydroxylation, glycosylation, palmitoylation, deubiquitination | teal arrow + OH / Gly / Palm badge; purple open arrow + -Ub | hydroxylates ... |
| cleavage, degradation | brown arrow + "cut" / brown double bar + "deg" (distinct from the red inhibition T-bar) | cleaves, degrades, targets for degradation |
| translocation, secretion | dashed line, open arrow | translocates, imports, exports, releases |
| transcription / repression | open arrow + "tx" / T-bar + "tx" | induces transcription/expression of; represses |
| translation | open arrow + "tl" | translated into |
| catalysis | open-circle head | catalyses |
| conversion | dotted arrow | converted to, produces (metabolite) |
| recruitment | arrow + "rec" | recruits |
| association | dashed line, no head | correlates / associated (no mechanism) |
| unknown | dashed arrow + "?" | effect stated without sign or mechanism |

Hedged evidence ("may", "suggests", "indirectly", "proposed") -> `evidence: "indirect"/"proposed"` -> dashed line,
explained in the legend.

## Entity shapes
protein = rounded box; receptor/channel = tall box straddling the membrane; ligand / small molecule = ellipse;
gene = square box, italic label, baseline; RNA = box with wave, italic; complex = octagon, bold; family = stacked
boxes; drug = diamond; process/phenotype = hexagon; cell type = large ellipse with nucleus.

## Naming
- Use the source's symbol. Human gene symbols upper case (HGNC: TP53), mouse/rat Capitalised (MGI/RGD: Trp53).
  Gene/RNA italic, protein upright. Put synonyms and old names in `aliases`; the check warns if neither the label nor
  an alias occurs in the sources.
- A gene and its product discussed separately = two entities linked by transcription/translation.
- Family vs member: use `family` with `members` when the source treats paralogs together.
- Same molecule in two compartments = two nodes (same label) + a translocation edge.

## Layout (default `style.flow: vertical`)
Compartment bands top -> bottom in spec order. Inside a band each upstream->downstream level is a row; nodes of a
row are ordered by the position of their upstream partners. Pure regulators (drug, phosphatase) sit one level above
their target. Edges flagged `feedback` (or found closing a cycle) are drawn as outer loops. `style.flow: horizontal`
puts levels in columns instead (long linear cascades in one compartment).

## Legend and data
The legend lists exactly the interaction and entity types drawn, the dashed-evidence and feedback conventions when
used, and the colour scale (discrete swatches with domain ticks and the data file). Nodes that have no value
keep their type colour with a dotted outline. Values outside the domain saturate and are flagged by `check`.

## Export checks (build)
SVG: layers, live text count, every entity/edge id present, no embedded rasters. PNG: size, dpi at physical width,
ink per quadrant (blank detection), each legend swatch / node fill colour sampled from the pixels. PDF: page size in
mm, fonts (embedded), every label present in the extracted text. Font size in pt at the print width (>= 6 pt).
Edit round-trip: a label is changed by id in a copy of the SVG, re-exported, and every other element is verified
byte-identical.

Every glyph is unique per type: colour family (dark grey = activity, red = inhibition, teal = covalent modification,
purple = removal of a modification, brown = proteolysis), head shape and badge. The legend draws each used type with
its badge, so the legend row and the canvas edge look the same. A site `label` is shown after the type badge
("+P S123" style), so the modification type never disappears behind a site name.
