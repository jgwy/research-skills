---
name: academic-slides-from-template
description: "Use for academic PowerPoint creation, template adaptation and local edits. Inspect the real starting deck; edit named objects with styles preserved; deliver the editable PPTX, PDF, source mapping and change record."
---

# Academic presentation editing

Read the current case JSON, work order and source list. Determine whether the user requested local edits to an existing deck or creation/reorganization of a full talk. Scripts are in this skill's `scripts/` directory (usually `/skills/weekly-skill/scripts`).

## Local editing of a starting deck

1. Read the work order, relevant source and `python3 scripts/edit_session.py inspect STARTING.pptx` in one tool turn. The inspector prints slide numbers, actual shape names, geometry, compact text, chart data, table cells, and notes. Use `--slide N` to focus on one page. Identify the specified objects and source locator.
2. Edit a copy. For a native category chart backed by a CSV, write any requested caption changes to a JSON array of `{"shape":"PowerPoint name","before":"unique original substring","after":"replacement"}`. Run the following from the skill directory using real paths. `--captions` is optional. The source file supplies categories in column one and series names in its header; missing cells stay missing. Existing series and point styles follow their names. For a new chart in an empty reserved panel use `--mode insert --type column|bar|line`.
   
   ```sh
   python3 scripts/chart_source.py STARTING.pptx SOURCE.csv /app/work/edited.pptx --slide N --shape 'Shape name' --mode refresh --unit 'Quantity (unit)' --source 'Source locator' --captions /app/work/captions.json --receipt /app/work/receipt.json
   ```
   
   For other small edits, act on the supplied deck with the available Office tools. Prepare a receipt after the edits: a JSON object or array with one record per affected slide containing its one-based `slide`, `source` (actual file and locator), optional `shape`, and `change` explaining the operation. The chart helper already writes a compatible receipt. Pass only approved slide numbers in receipts so that unexpected changes stay visible.
3. Finish the edit with one command:
   
   ```sh
   python3 scripts/edit_session.py finish /input/case.json STARTING.pptx /app/work/edited.pptx /app/work/receipt.json --out /app/output
   ```
   
   This reopens both decks, compares actual slide contents, checks unrequested pages, writes the edited version and its original, renders the PDF and per-page previews, and fills the structured result and change record. Inspect the revised page preview and the printed exceptions. Resolve a concrete error and rerun if necessary. Add any case-specific output fields that need human interpretation. When the outputs meet the work order, return their locations. The full-deck pipeline is unnecessary for a local edit.

## New decks, master adaptation and structural revisions

Read `docs/full-deck.md` and run `python3 scripts/deck.py intake`. That workflow indexes papers and figures, selects template layouts, creates a slide plan, builds a complete editable presentation, and records source evidence. Keep each reported value attached to its paper unit, condition and figure/table. Use original figure crops for raster evidence with unavailable underlying values. Deliver the actual notes, exports, and source records specified by the current case.
