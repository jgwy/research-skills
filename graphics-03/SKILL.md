---
name: bio-pathway-figure
description: "Required for every 生物机制图与通路图 case (/input/case.json): read this SKILL.md first. For biological mechanism / pathway figures: turns the case's source paper, figure workorder and data into a source-traceable mechanism diagram: typed entities and interactions with verbatim source quotes, compartment-aware layout, data-driven colour legend, layered editable SVG plus PNG/PDF exports, pixel/text export checks, a source-preserving edit round-trip and a contract-complete result.json."
---

# Biological mechanism / pathway figure (pathfig)

Start here: run step 1 now, before reading anything else in detail.

What this skill adds over drawing by hand: every entity and arrow is a typed record with an exact source quote that a
script verifies against the extracted source text; arrow glyphs come from a fixed interaction vocabulary (activation,
inhibition, binding, phosphorylation, ubiquitination, translocation, transcription, ...) so the legend is generated from
what is drawn and cannot disagree with it; node colours are read from the case's own data file and cross-checked; the
SVG is layered with live text and stable ids, re-exported by a renderer chain that needs no third-party package, and
proven editable by a relabel-and-re-export test. You make the scientific decisions; the scripts make them checkable.

Paths: `K=/skills/weekly-skill/scripts` (use the directory of this SKILL.md if different). Inputs `/input`,
work `/app/work`, outputs `/app/output`.

## Hard rules (budget: 64 requests, 900 s, 16k tokens per reply)

- No subagents, no web search, no network. Everything comes from `/input` files. Never invent entities, interactions,
  values or citations. If the source does not say it, it is not drawn (or it is drawn dashed and listed in exceptions).
- Keep each reply short: write the spec in ONE `write` call (aim < 8 KB of JSON); never paste whole papers. Decide
  each item once, from its sentence, and move on.
- `result.json` exists from step 1 on; every later step overwrites it with a more complete version.
- Aim to finish within ~30 requests and ~10 minutes. Decide quickly and record decisions in the spec (`decisions`), not in long reasoning.
- **Do not open `scripts/`, `examples/` or `templates/`.** This file plus `docs/SPEC.md` (read it once) are the complete
  interface; `docs/RULES.md` only if a naming/glyph question remains. Do not read the scripts.
- Time guard: check `date` at step 1. After the first successful build, at most ONE more build round. If 8 minutes
  have passed, stop improving and finalize. Layout and font size are automatic: never tune `font_size`, `width_mm`,
  row/col hints or legend position to chase a warning; record the warning in `exceptions` instead.
- Error and warning messages say what to change. If one is unclear, record it in `exceptions` rather than reading
  code.
- If a step fails twice, record it in `exceptions` and move on.
- The model cannot see images. Judge the exports from the numbers the scripts print (pixel coverage, colour samples,
  label text found in the PDF, overlap warnings), not by "looking".

## Workflow

1. **Inventory** — `python3 $K/pathfig.py init`
   Lists every input file, extracts text (pdftotext / PyMuPDF / pdfplumber fallback) to `/app/work/sources/`, prints
   `case.json` and the figure workorder, writes a skeleton `/app/output/result.json`.
2. **Edit requests first** — if `/input` contains an existing figure (SVG) that the workorder asks to revise, do
   step 7 now (it takes 3 requests), then come back. Never redraw a figure that should be edited.
3. **Read** — read the workorder fully (`cat`), then the source text around the target figure / mechanism
   (`sed -n` ranges, or `python3 $K/pathfig.py find TERM1 TERM2` which prints `file:page:line: text`). Read the data
   files' header and the rows you need (`head`, `grep`). Note: required elements, relations, compartments, data
   encoding, export format/size/dpi/font, species, and any edit request.
   Then run `python3 $K/pathfig.py draft [NAME ...]` (names default to the workorder's element list; pass the
   mechanism's molecule names if it has none). It writes `/app/work/draft_spec.json` and prints one line per
   entity (guessed type/compartment + the sentence found) and per candidate edge (type from the verb between two
   names, passive voice reversed, hedges -> proposed). It is a keyword heuristic, not an answer: keep what its quote
   supports, fix wrong types/directions, drop false edges, add what it missed (feedback, translocation nodes, data).
4. **Decide and write the spec** — `/app/work/spec.json`, format in `docs/SPEC.md`. Start from the draft (it already
   has ids, quotes and locators) so you only write corrections, not the whole figure from scratch. Decision rules (`docs/RULES.md` has the full table):
   - Entity type: gene/DNA (italic) vs RNA vs protein vs complex vs family vs small molecule vs drug vs process. A
     gene and its protein product are two entities when both are discussed. Families (paralogs treated together) get `members`.
   - Lost glyphs: if `init` printed `LOST GLYPHS` (the PDF font has no Unicode map, so Greek letters vanished,
     leaving a gap inside a name), write every label, the title and the subtitle with the restored symbol (Greek letters
     as Unicode), taken from the workorder/data spelling it lists or from standard nomenclature, never the
     gap form or an ASCII stand-in. Quotes can stay as extracted. Add one exception `text_extraction`.
   - Naming: use the source's symbol; put synonyms / old names in `aliases`; human genes upper case (TP53), mouse/rat
     Capitalised (Trp53); proteins upright. One entity per molecule per compartment (a translocating protein gets a
     node in each compartment joined by a `translocation` edge).
   - Interaction type from the verb: activates/promotes -> activation; inhibits/suppresses -> inhibition;
     binds/forms a complex -> binding; phosphorylates -> phosphorylation; ubiquitinates -> ubiquitination; induces
     transcription/expression -> transcription; translocates/imports/exports -> translocation; degrades -> degradation.
     If the sign or direction is not stated, use `unknown` (dashed "?") and add an `exceptions` entry; never guess.
   - Evidence: `"evidence": "indirect"` / `"proposed"` for hedged statements ("may", "suggest", "indirectly") -> dashed.
     Mark loops that run against the main flow with `"feedback": true`.
   - Compartments in top-to-bottom order (extracellular, membrane, cytoplasm, organelles, nucleus); receptors and
     channels on the membrane; ligands extracellular.
   - Traceability: `source.quote` must be **verbatim** from the extracted text. It is optional for entities and for
     edges whose two ends are named in the sentence that states them: `check` then auto-locates the first sentence
     naming the entity / both edge ends (preferring one with the matching verb) and records it as "auto-located".
     Write a quote yourself (or keep the draft's) when the relation is stated elsewhere: feedback loops, hedged
     statements, relations described with pronouns. Elements taken from the workorder or data use
     `basis: "workorder"` / `"data"` with a locator instead of a quote.
   - Data: values on nodes (`"log2fc": 2.1`) with `data_ref: {file, match: {column: value}, column}`; legend label with
     units and the data file. Values that contradict the text: draw the data value, flag it in `exceptions`.
   - Copy the workorder's required elements/relations into `requirements`, and export settings into `export`.
   - Colour scales: fold changes -> `diverging` with domain `[-m, 0, m]`; one-sided values (expression level, -log10 p,
     counts) -> `sequential` with `[lo, hi]`.
   - Compartment order: put the compartments a translocation crosses next to each other (cytoplasm directly above
     nucleus); organelles that only send/receive one edge go last.
   - Edge `label`: leave it empty unless it adds a fact the glyph does not show (a site such as "S123"); max ~12
     characters. The glyph and badge already say "activates", "tx", "Ub"; wordy labels clutter converging edges.
     Mechanism details belong in the edge's `note` (kept in content_map), not on the canvas.
   - Write the spec in one `write` call of plain JSON (no comments). Do not set `style`, `col`, `row` or `dx` unless
     a check message asks for it.
5. **Check** — `python3 $K/pathfig.py check /app/work/spec.json`. Fix every `error` (quote not found, missing
   endpoint, data mismatch, required element missing) in one patch. Skim the `trace.auto_located` lines: if an
   auto-located sentence does not state that edge, add the right quote. Other warnings: fix if trivial, otherwise
   one line in `exceptions`.
6. **Build** — `python3 $K/pathfig.py build /app/work/spec.json`. Writes `/app/output/<figure_id>.svg` (layers:
   title, compartments, interactions, entities, legend[, data panels]), `.png` (requested dpi at the physical width),
   `.pdf` (selectable text), `.spec.json`, `edit_check/` (relabel round-trip) and the full `result.json`.
   Read the printed summary (do not open the PNG: the model is text-only). Fix only real defects: check errors,
   colour samples not matching, labels missing from the PDF text, node overlaps. Then rebuild once. Font size is
   auto-fitted; a small-font warning goes into `exceptions`, it is not a reason to rebuild.
7. **Edit an existing SVG** — if the workorder supplies an existing SVG to revise, do not redraw it: list its ids with
   `python3 $K/pathfig.py svgids IN.svg`, write the operations to `/app/work/ops.json` and run
   `python3 $K/pathfig.py svgedit IN.svg /app/output/<name>_edited.svg /app/work/ops.json`. Ops by element id:
   `{"op":"set_text","id":..,"value":..}`, `{"op":"set_attr","id":..,"attr":"stroke","value":"#b2182b"}`,
   `{"op":"remove","id":..}`, `{"op":"append","id":<parent>,"xml":"<line .../>"}` (e.g. replace one glyph
   by another). It reports which ids changed and that all others are
   untouched, re-exports PNG/PDF and writes an edit record. Cite that record in `result.json`.
8. **Finalize** — put the remaining human-readable notes in the spec (`decisions`, `notes`, `exceptions`,
   `uncertainty`, `change_record`) and rebuild once, or patch `result.json` with a short Python snippet (keep every
   contract field). `status`: `complete` only when SVG+PNG+PDF exist and no check error remains; otherwise `partial`
   with the reason in `exceptions`. Stop.

## Exception handling (record each in `exceptions` with type, detail, handling)

| situation | handling |
|---|---|
| direction or sign not stated | edge type `unknown`, dashed, "?" badge; exception `missing_direction` |
| ambiguous name (gene vs protein, synonym, family vs member) | choose by context, keep alternatives in `aliases`; exception `name_ambiguity` |
| text and data disagree | draw the data value, quote both; exception `data_text_conflict` |
| element required by the workorder but absent from the sources | do not draw it; exception `required_but_unsupported` |
| too many elements (> 40) | collapse families/complexes or split into panels; exception `readability` |
| renderer missing / export failed | the chain falls back automatically; any format still missing -> status `partial` |
| PDF text lost glyphs (Greek letters missing) | restore the symbol in labels from workorder/data/nomenclature; exception `text_extraction` |
| font missing | live text with a sans-serif stack; PDF fonts are listed in `export.pdf` |

## Files

- `scripts/pathfig.py` CLI (init, find, draft, check, build, svgids, svgedit, export); `pf_draft.py` text -> draft spec; `pf_layout.py` spec -> SVG;
  `pf_export.py` SVG -> PNG/PDF renderer chain, inspection, id-based editing; `pf_chart.py` bar/heatmap data panels.
- `docs/SPEC.md` spec format; `docs/RULES.md` naming, interaction and layout rules; `docs/USAGE.md` install,
  dependencies, limits, maintenance.
- `templates/spec_template.json`; `examples/minimal/` a tiny synthetic case with its spec (illustrative output only).
