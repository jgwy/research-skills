---
name: graphical-abstract-builder
description: "Required for every Graphical Abstract case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Builds a source-traced graphical abstract (question, method, result, conclusion) from paper + data + workorder: JSON spec to layered editable SVG with PNG/PDF exports, measured layout/font/pixel checks, every number traced to the source, versioned edits, contract-complete result.json."
---

# Graphical abstract builder

**Start here.** Read this whole file before any other tool call on the case, then follow its steps in order with the bundled scripts; do not hand-build the deliverables or write your own generator scripts.

Turns the case materials into a one-page graphical abstract that a reviewer can check element by element. You do
the science (what goes on the figure, from where); the bundled scripts do layout, rendering, export, checks,
source tracing, versioning and result.json, deterministically (same spec -> same figure).

Scripts live next to this file: `S=/skills/weekly-skill/scripts` (if that dir is missing:
`S=$(dirname "$(find / -name ga_build.py -path '*scripts*' 2>/dev/null | head -1)")`). Python 3 stdlib is enough;
matplotlib/PIL/pdftotext are used when present, with fallbacks.

## Hard rules for this run

- Budget: 64 model requests, 900 s, 16k tokens per reply. Aim for <= 25 requests and <= 600 s. Decide quickly; keep the spec compact (<= ~3k tokens).
  Every build prints the elapsed time; when it says FINALISE NOW, go straight to step 5. Keep every reply short; never
  write more than one file per reply; never paste file contents back into a reply.
- Do not open, read or grep the bundled scripts, README or templates: this file is the complete interface, and
  reading the code costs requests and time you do not have (only `templates/spec_example.json` may be read once
  if a spec key is unclear).
- Do not spawn subagents. Do not use web search or any network. Use only the files under /input.
- The model cannot see images. Inspect figures through text: the build report, pdftotext, the SVG.
- Never invent a number, entity, relation or unit. If the material lacks it, leave it off the figure and record it
  in `exceptions`. A value you computed (fold change, difference) must carry `derived_from` with the operands.
- Write deliverables only under /app/output; scratch under /app/work.

## Steps

**1. Skeleton result + read the materials (2-4 requests).**
```bash
S=/skills/weekly-skill/scripts; mkdir -p /app/work /app/output
python3 $S/ga_result.py --init                     # contract-complete result.json at once (status partial)
python3 $S/extract_sources.py                      # all /input files -> /app/work/sources/*.txt + summary
```
The summary prints case.json, the full figure workorder and table headers. Then read the source text in chunks
(`sed -n '1,160p' /app/work/sources/<file>.txt`; output over 8 KB is cut), concentrating on the abstract, the
results, figure legends and the data files. If the workorder names a figure (e.g. "figure03") or a section, read
that part completely: its entities and data are the primary source. Use `grep -n` to locate terms and numbers.

**2. Decide the content (in your head, then straight into the spec).** Build a panel -> point map:
- Panel 1 *question/problem*: the gap or question, 1 sentence; optional 1-3 entities that define the system.
- Panel 2 *method/approach*: the intervention, model system, design (entities with kinds: drug, cell, mouse...).
- Panel 3 *key result*: the core quantitative result as a chart (`chart.series` straight from the table/CSV,
  with unit, error type and n in `chart.note`), plus the mechanism relations if that is the result.
- Panel 4 *conclusion*: the authors' conclusion, worded no stronger than the source; 1-2 bullets (a limitation or
  key secondary number). If the conclusion is a mechanism, draw it as 2-4 entities with
  relations in this panel; use `proposed` (dashed arrow) for links stated as hypotheses, `associates` for
  correlations. A take-home picture beats a paragraph. If the conclusion is not a
  mechanism, give the panel 1-2 `highlights` instead: the headline number(s) behind the conclusion (e.g. value
  "+40%", label "yield, new catalyst vs reference"), each with `source`, and `derived_from` with the operands when
  you computed it. They are drawn as large-number cards and traced like every other number.
- On the figure: only what a reader needs for the main line. Everything else (methods detail, secondary values,
  statistics tables) goes into `caption` / `caption_only`. 3-5 panels, <= 4 entities and <= 6 bars per panel,
  statements <= ~20 words. One chart per panel: a second quantitative result gets its own results panel (up to 5
  panels). Use `line` for a time course, `grouped_bar` for two factors, `hbar` for long category names.
- Relations connect entities of the SAME panel only (cross-panel relations are not drawn). A causal chain the
  source states is drawn with all its links inside one panel. Entities in a panel
  stack top to bottom in list order, so list a chain in its causal order, upstream entity first. Up to 5 entities per panel.
- One quantity per chart: every bar/line on one axis shares one unit and one meaning (the build FAILs a chart whose
  labels carry different units). Values in different units go to highlights, bullets, a second
  results panel or the caption.
- A relation's type must match its label: "promotes / induces / stimulates" is `activates`, "represses / suppresses / blocks" is `inhibits`;
  `binds` only for a stated interaction with no stated effect (the build WARNs on a mismatch).
- Relations: direction = causal direction in the source. Use `activates`, `inhibits`, `produces`, `binds`,
  `transports`, `measures`, `flow`; use `associates` (dashed, no head) for correlations. Never draw a
  correlational result with a causal glyph.
- Write units and symbols properly (mm³, µm, ±, °C, ×10⁶, Greek letters) in UTF-8; legend notes describe only
  marks that are actually on the figure. (The renderer also turns `+/-`, `->`, `<=`, `mm3`, `10^6` into ±, →, ≤,
  mm³, 10⁶ on the figure; the spec keeps your text for source tracing.)
- Length budget (text never gets cut with "..." on the figure: a cut is a FAIL): title <= 12 words, panel heading
  1-3 words, statement <= 20 words, bullet <= 12 words, entity note <= 5 words, relation label 1-3 words, chart note
  <= 10 words (n, error type), footer one short line. Everything longer goes in `caption`.
- Line charts over numeric categories are drawn on a true numeric x scale, so uneven sampling stays uneven; set
  `"x_scale": "category"` only for labels that are not quantities. Chart panels get more width than text panels
  automatically; a panel's `width_weight` (default 1.0, chart 1.25) overrides it.
- Colour groups (`groups`) = experimental groups / conditions; the same group gets the same colour in the chart
  and on entities. The builder assigns a colour-blind-safe palette and prints values on bars.
- **Map every workorder requirement.** Copy each item of the workorder's required elements / panels lists, verbatim,
  into `requirements`: `{"item": "<workorder text>", "covered_by": ["<entity id>", "panel3", "chart", "legend",
  "caption", "highlights", "<from>-><to>"]}`, or `{"item": "...", "exception": "<why it is not on the figure>"}` (and
  the same reason in `exceptions`). The build checks every workorder item against this list
  (`workorder_requirements_covered`) and writes the table into result.json (`workorder_requirements`).
- Workorder constraints win: canvas size (`width_mm`/`height_mm` or `width_px`/`height_px`, `dpi`), required
  elements, export formats, terminology. Copy the canvas into `spec.canvas`.

**3. Write `/app/work/ga_spec.json` (one reply) and build.**
```bash
python3 $S/ga_build.py --spec /app/work/ga_spec.json      # writes /app/output/* and result.json
```
The builder prints one line plus every non-pass check. Fix the spec and rebuild until there is no FAIL
(at most 3 rebuilds; a remaining WARN is acceptable when explained in `exceptions`):
- `numbers_traced_to_source` FAIL: a number on the figure is not in the sources. Correct it to the source value,
  or mark the series `derived_from`, or remove it.
- `entities_traced_to_source` WARN: a label is not found verbatim; use the source's own term (add `aliases` for
  abbreviations) or explain.
- `text_fit` / `text_overflow_measured` / `layout`: shorten text (move detail to caption) or reduce items. Each
  `text_fit` FAIL says how many characters fit there: shorten every failing item to that length in one edit. A
  crowded entity column is packed automatically (smaller icons, then entity notes dropped with a WARN, then a
  FAIL that names the shortfall in px): act on the FAIL; a WARN about dropped notes only needs the caption.
- `legend`, `data` (missing unit, non-zero bar baseline), `fonts`, `export`: fix or record.
- `workorder_requirements_covered` WARN: add the named items to `requirements` (or draw what is missing);
  `four_elements_present` WARN: give the panels the roles question / method / results / conclusion.

**4. Source-preserving edit (always).** The task requires a source-preserving revision. If the workorder or case
gives an edit request (revision, correction, rename, new value), apply exactly that. If none is given, make one small,
justified revision from your own review of v1 (e.g. resolve a remaining WARN, use the source's exact term, add a
missing unit or n) and say so in `reason` with `"requested_by": "self-review"`; never change a scientific value
without a source. Write `/app/work/ops.json` and apply it to the built version; v1 files stay, v2 is built next to them, and
`edit_log.json` records every op, the element-level SVG diff and the preserved ratio:
```bash
python3 $S/ga_edit.py --spec /app/output/ga_spec.json --ops /app/work/ops.json --tag v2
```
ops: `{"reason": "...", "requested_by": "workorder", "ops": [{"op": "set", "path": "title",
"value": "<exact source term>", "source": "workorder edit_request"}, {"op": "add", "path": "panels/1/bullets", "value":
{"text": "...", "source": "..."}}, {"op": "remove", "path": "panels/0/bullets/1"}]}` (paths are `/`-separated keys
and list indices into the spec). One `set` per occurrence (grep the spec first).

**5. Finalise (1-2 requests).** Put into the spec: `source_files`, `uncertainty` (judgement calls),
`exceptions` (missing data, ambiguities, anything left off and why: `{"type": "missing_value" | "ambiguity" |
"out_of_scope" | "tool_limit", "detail": "..."}`), `caption`, `caption_only`, and `result_fields` for any
output_contract field the builder does not know. Rebuild once (`ga_build.py`, or `ga_edit.py` again for v2 if an
edit was made; the last build writes result.json pointing at its own files). Verify:
```bash
python3 -c "import json;r=json.load(open('/app/output/result.json'));print(r['status'],list(r))"
```
Then stop with a 3-line summary. Do not re-read the whole report.

## Spec reference (`templates/spec_example.json` is a complete fictional example)

| key | meaning |
|---|---|
| `title`, `subtitle`, `footer` | one-line title (the finding), optional subtitle (system / design), footer (sources) |
| `canvas` | `width_mm`+`height_mm` or `width_px`+`height_px`, `dpi` (default 2400x1200 px at 300 dpi) |
| `groups` | `{id: {"label", "color"?, "source"?}}`; legend swatches in this order |
| `panels[]` | `role` (question / method / results / conclusion), `heading`, `text`, `source`, `quote` (verbatim source phrase, checked), `entities`, `relations`, `chart`, `bullets` |
| `entities[]` | `id`, `label`, `kind` (cell, bacterium, protein, gene, molecule/drug, material, device, sample, mouse/organism/patient, plant, fungus/network, tissue/tumor, data/model, virus, generic), `group`?, `note`?, `aliases`?, `source` |
| `relations[]` | `from`, `to` (entity ids), `type` (activates, inhibits, produces, binds, transports, measures, flow, associates, proposed), `label`?, `source`, `evidence`? |
| `chart` (one series) | `type` (auto / bar / hbar), `title`, `unit`, `axis_label`, `note` (error type, n), `axis_min`/`axis_max`?, `value_format`?, `source`, `series[]` = {`label`, `value`, `err`?, `group`, `source`, `value_text`?, `derived_from`?} |
| `chart` (several series) | `type` `grouped_bar` (groups x conditions) or `line` (time course / dose series), `categories` (x values in order; numeric ones get a true numeric x scale unless `x_scale` is `category`), `series[]` = {`label`, `group`, `values[]` (one per category; null for missing), `errs[]`?, `sources[]`? or `source`}, plus `title`, `unit`, `axis_label`, `x_label`, `note`. Lines get a distinct marker and dash per series (grey-scale safe) and direct end labels |
| `highlights` (panel) | up to 2 key-number cards in a panel without entities/chart: `{"value": "+40%", "label": "<= 8 words", "source", "derived_from"?}`; the value must be in the sources or derived from numbers that are |
| `requirements` | one entry per workorder requirement: `item` (workorder text), `covered_by` (entity ids, `panelN`, `chart`, `legend`, `caption`, `highlights`, `from->to`) or `exception`; checked by the build |
| `legend_notes` | extra legend items (error bar meaning, scale, abbreviations) |
| `caption`, `caption_only` | caption text; list of facts deliberately kept off the figure |
| `source_files`, `uncertainty`, `exceptions`, `result_fields`, `status`? | go to result.json (status is computed if absent) |

## What the outputs are

- `graphical_abstract.svg`: the editable source. Eight named layers (background, panels, relations, entities,
  data, text, legend, footer; Inkscape layers), every element has a stable id and a `data-source` attribute, all
  text is live `<text>`, no embedded bitmap. Rebuild from `ga_spec.json` for structural changes.
- `graphical_abstract.png` (exact canvas px at the spec dpi) and `.pdf` (vector, fonts embedded as TrueType).
- `build_report.json`: export metadata and hashes, measured text boxes (overflow, overlap, outside canvas),
  smallest font in pt, PDF font embedding, pixel ink per panel and at the margin, grey-level separability of the
  group colours, legend completeness, and the source trace (file, page, line, snippet) of every number and label.
- `result.json`: every output_contract field + `case_id`; `content_map` lists each panel, entity, relation, data
  point and legend swatch with its declared source and the automatic trace; `compliance_checks` = the report's
  checks; `exceptions` = your recorded issues + every failed check; `version_record` lists all builds and edits.
- `caption.md`, `edit_log.json` (if edited), `ga_spec*.json` (the exact inputs of each version).

## Failure handling

| situation | what to do |
|---|---|
| a required value is missing or illegible in the material | leave it off the figure; `exceptions` type `missing_value`, say where you looked |
| an entity name is ambiguous (two proteins, abbreviation clash) | use the source's full term, add `aliases`; record `ambiguity` |
| the material only shows correlation | `associates` relation, conclusion wording "associated with" |
| the PDF has no text layer | extract_sources reports it; use tesseract text if produced, else work from the other files and record `tool_limit` |
| text overflow / crowded panel | shorten, move detail to `caption_only`, fewer entities; never shrink below the 7 pt floor (the builder enforces it) |
| CJK text and no CJK font | the build reports `fonts` FAIL; use English labels or record it |
| matplotlib missing | SVG is still written; PNG via cairosvg / rsvg-convert / inkscape / magick or pdftoppm/gs from a stdlib vector PDF; checks say which renderer ran |
| a build crashes | read the last lines of the error, fix the spec JSON (most often a bad entity id in a relation or a non-numeric value) and rerun; result.json from the last good build stays |

## Limits

- Icons are simple vector glyphs by entity kind, not illustrations; spatial anatomy (organ in body, layers of a
  device) is shown as order and nesting of labelled panels, not to scale. State the scale in a legend note when
  sizes matter.
- Charts: bar / horizontal bar (one series), grouped bar and line (several series), with error bars. Scatter,
  heatmaps, images and dual axes are not drawn: reduce them to the key comparison or describe them in the caption.
- Source tracing is lexical (verbatim number / word match). A found number can still be the wrong row: the
  locator and snippet in content_map let a reviewer confirm it.

Version: graphical-abstract-builder 1.4.0. Maintainer notes and design rationale: `README.md`.
