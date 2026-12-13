---
name: template-faithful-academic-deck
description: "Adapt an academic presentation to an actual PowerPoint template, including 学术 PPT 模板与格式适配. Use for cross-template migration, institutional master selection, native editable charts and tables, scientific correction and PDF delivery."
---

# Academic template adaptation

Read the work order, audience, talk length, slide count and output contract. Identify the target **venue template**, the previous talk and the current scientific evidence. Retain materials the work order protects. Treat sample claims, notes, charts and inherited demo values as examples. New data and corrections take precedence over draft text.

## Inspect and choose a route

Run `python3 /skills/weekly-skill/scripts/adapt.py inspect --input /input` to see the actual master, layout, native slot indices, positions in inches, source notes and requested filenames. For a small edit of an existing talk, use `outline` in place of `inspect`. Read research files and any material truncated in the preview. Calculate required values with the supplied observations before designing the slides. Check units, denominators, rounding, missingness and the limits of inference. Lead with the audience's decision or question. A short claim and the data that establish it belong together. Put the reasoning and scientific qualifications in the narration. For a group comparison, give each group one named row, with its sample count, estimate, unit and any supplied uncertainty together. A table or a short statement per condition is easier to read than parallel lists of labels, counts and differences. Distinguish a difference of summaries from a summary of paired differences.

Write a single plan at `/app/work/adapt.json`. Use the required filenames in `output_files`, add `changes` and `uncertainties` arrays and pass any extra required keys in `contract_fields`. Choose the interface by the actual target deck.

**A. The target has a design or sample pages, and you need a new sequence.** Use `mode:"layouts"`. Give one entry per final slide. Use the actual named layout and master from inspection. On a two-column or comparison slide, supply `slots` identified by layout index. The native title and body positions, background and master elements come from that layout. Example with illustrative data and filenames:

```json
{"template":"venue.pptx","source_deck":"draft.pptx","mode":"layouts",
 "output_files":{"pptx":"talk.pptx","pdf":"talk.pdf","result":"result.json"},
 "slides":[{"layout":"Two Content","master":"Measurements","title":"Loss fell in both bands",
   "claim":"The second scan had lower measured loss on this sample.",
   "sources":["log.csv#rows 2–3","methods.md#repeat measurement"],
   "slots":[{"idx":1,"chart":{"type":"column","csv":"log.csv","quantity":"Loss","unit":"dB"}},
            {"idx":2,"body":[{"text":"Two matched bands","bold":true},"One sample limits generalization."]}],
   "notes":"Compare both bands in log.csv rows 2–3. These are two readings of the same sample."}],
 "changes":["Replaced the provisional plot."],"uncertainties":["One sample."]}
```

For a single main area supply `body`, `image`, `table` or `chart` directly on the entry. A table is a rectangular row array headed by its column names. An image uses its source path and original aspect ratio. For a continuous numeric horizontal axis, use a native scatter chart as described below. A category chart takes a wide category CSV or `categories` and a `series` mapping. Use `category_title` for a measured category label with units, and `quantity` plus `unit` for the vertical scale. For a fixed linear range use e.g. `"axis":{"min":0,"max":20,"step":5}` in measured values. The adapter detects measured values outside old manual bounds. To require an unchanged scale set `"axis":{"mode":"keep"}`. Put new derived tables in the work directory, reference their absolute paths and give a plain-language `derivation` in the chart. Cite the original inputs in `sources`. The embedded workbook receives its own evidence sheet. Use `copy_notes_from` with an original slide number to carry forward an approved speaker cue.

**Continuous measurements on existing or new slides.** Use `type:"scatter"` in a named existing scatter frame under `charts` or in a new layout slot under `chart` for delay, concentration, voltage, frequency, wavelength or another measured numeric X. Set `csv` and `x_column`. For wide source tables, provide `y_columns`; for independent series with their own observation schedules, use `series_column` and `y_column`. For a new layout pick the slot by native index. Preserve an existing chart by using its exact shape name. Declare both axis titles with `x_quantity/x_unit` and `y_quantity/y_unit`, or provide `x_axis_title/y_axis_title`. Optional numerical `x_min/x_max/x_step` and `y_min/y_max/y_step` control scaling. Include the source file and row locators in the slot's `sources`. Missing observations remain missing; use `missing_tokens` only for missing-value codes documented in the case. A real zero remains a measured zero. The editable workbook contains original source coordinates and statuses, with separate numerical X and Y range references for each plotted series. Existing frames keep matched lines, markers and colors when source columns move. Use `markers_only:true` for independent points. A summary CSV can provide a `locator_column` naming the original records behind each row. [Scatter plan and provenance](docs/XY_SCATTER.md)

**B. The template already contains the correct frames or the user wants a few edits.** Work directly in that file. Select original, one-based slide numbers regardless of any final order. For a pure permutation use `order` and an empty `edits` list. Omit `order` to retain the sequence. Preserve original notes or set `notes_mode:"replace"` to remove superseded notes on changed pages. Example with fictional labels:

```json
{"template":"working.pptx","order":[3,1,2],"edits":[{"slide":2,
 "text":{"Result heading":"The measured change was largest in the first band"},
 "charts":{"Measurement":{"csv":"table.csv","display_names":{"Run A [mm]":"A","Run B [mm]":"B"},
 "quantity":"Displacement","unit":"mm"}},"notes":"Table 1 gives the original observations.",
 "sources":["table.csv#Table1"]}]}
```

The same page can combine an existing numeric chart and table with a full-frame photograph. Here is an illustrative edit. The free-region box gives left, top, width and height in slide inches. To replace a named picture or empty shape, simply give its file path as the value. A native table takes the existing number of rows and columns including headings, with null to leave an individual cell as supplied.

```json
{"slide":2,"charts":{"Signal scan":{"type":"scatter","csv":"scan.csv",
 "x_column":"Wavelength","y_columns":["Direct","Reflected"],
 "x_axis_title":"Wavelength (nm)","y_axis_title":"Signal (mV)"}},
 "tables":{"Summary":{"rows":[["Channel","Unit"],["Direct","mV"],["Reflected","mV"]],"pt":16}},
 "images":{"Detector view":{"file":"detector.png","box":[0.6,1.5,3.5,2.8],"alt":"Detector alignment"}},
 "sources":["scan.csv#data rows","detector.png#full frame"]}
```

For an updated XY chart keep the original frame via this map. Match visual styles by name or link renamed series with `series_styles`. A new heading inside a chart uses `chart_title`, or false to remove an obsolete heading. Keep text, named charts, tables, pictures and speaking notes in one slide entry. Use the complete template sequence when only the sample values need replacing.

For full replacement on a target with the correct pages use `mode:"populate"` with a `slides` list of named text, chart and image edits, one per page. Supply each claim, sources and notes. [Advanced template and series options](docs/MANIFEST.md) covers master collisions, series colors, aliases and layouts. For a paper without a usable template or missing python-pptx see [the paper workflow](docs/NEW_DECK_WORKFLOW.md).

## What the audience should see

Headline the measured comparison or the decision. If groups differ in sample count, present each condition with its denominator and signed estimate. State whether the summary is calculated before or after paired subtraction. Use the largest practical plot inside the supplied frame, legible tick labels and a short legend. Keep the result on the page and the detailed evidence locator in the notes, except where visible attribution is required. A surprising reversal should be readable without decoding two separate lists.

## Build and review

Run `python3 /skills/weekly-skill/scripts/adapt.py build --plan /app/work/adapt.json`. The builder saves an editable deck and result before rendering. Examine actual PDF pages, the reported native layout and slot references, figure labels, chart data, notes and unfilled contract keys. Resolve issues in the plan, then rebuild from the originals. The new-layout workflow retains an unambiguous explicit series color from a same-layout sample when series names match. For a renamed series use series_styles to associate the new and original labels. Specify intentional replacements in colors. Use descriptive full names on both axes where available. Use an equivalent `short_title` to protect the result and qualification in a small title frame. Report any missing source, export failure or unsupported object explicitly. Keep only requested files and referenced artifacts in the output. 
