---
name: academic-slides-from-template
description: "Use for academic PowerPoint creation and revision, including 学术 PPT 生成与编辑. Inspect and edit the supplied deck, native plots, spreadsheets, tables, claims and notes. Export the requested editable PowerPoint and actual PDF with slide-level sources."
---

# Academic PowerPoint creation and editing

Read the current request, `/input/case.json` and the controlling source documents. Use the actual slide and data files. Preserve protected content, source precision, uncertainty and alignment with the paper. Change page order only when requested. Honor the audience, requested language, presentation duration and output names. Show the numerical reference or decision threshold next to the visible contrast. A source label or speaker note alone leaves the audience guessing. Keep full quantity names, offsets and axis units visible at presentation size. The bundled commands are written for Python 3 and python-pptx. For a **new deck, whole-talk redesign or manuscript conversion**, use [the complete-deck workflow](docs/full-deck.md). For **existing deck edits, including insertion, deletion and reordering**, use the single revision plan below.

## One revision plan for the entire work order

1. Set `S=/skills/weekly-skill/scripts` in the command where it is used. Run `python3 "$S/edit_session.py" inspect STARTING.pptx` together with a read of the relevant CSV headers, data and instructions. Identify the one-based page and exact object name. Add `--layouts` to list layout names or `--slide N` for a single page. Distinguish the latest values from archived examples. Check the measured unit, sample identity, denominator, missing cells and any rounding instructions. Recompute each group count after exclusions. When stating a range of counts, take its minimum and maximum from that same calculation. Give each results page a short scientific takeaway in the title.
2. Write one JSON file in the work directory. Put the requested PowerPoint and PDF **filenames** in `deck` and `pdf`. List the evidence filename and locator in `source`, with more specific overrides on individual operations. Include each authorized edit in `edits`. Use absolute input paths or paths relative to the plan. Calculate any derived quantities using the actual eligible records before writing the plan.
3. Execute once from the original input, using absolute paths. The tool refreshes native data and linked Excel sheets, records changed objects and per-slide sources, renders the PDF and generates previews. It compares unrequested pages against the original. Correct any genuine issue in the plan and rebuild from the original.

    python3 /skills/weekly-skill/scripts/revise.py STARTING.pptx /app/work/revision.json --case /input/case.json --out /app/output

### Reorder, insert or remove in the same plan

Use **one-based original slide numbers** everywhere in `edits`, `order`, `remove`, `protected` and `layout_from`. The final `order` lists each retained original once, with new slide objects at the desired positions. List every deletion explicitly in `remove`. A `protected` slide may move intact. Keep it in place if the work order fixes its position. If the order is unchanged omit `order`. A deletion alone closes the gap.

For instance, a three-page input can become a sequence of the cover, a new native chart and the revised original second page.

```json
{
  "order": [1, {
    "layout_from": 2, "title": "The reference reading remained stable",
    "source": "readings.csv, reference series",
    "chart": {"csv": "readings.csv", "type": "line", "unit": "Current (mA)"},
    "caption": "Measurements cover one session.",
    "notes": "Explain the sampling interval and calibration."
  }, 2],
  "remove": [3], "protected": [1],
  "edits": [{"kind": "notes", "slide": 2, "append": "Discuss the sampling window.", "source": "protocol, time window"}]
}
```

Choose an existing `layout_from` or a unique `layout` name. Use one or two blocks from `chart`, `table` and `body`. A chart takes the category CSV described below, or `type: scatter` with `series_column`, `x_column`, `y_column`, `x_title` and `y_title`. A table uses `{"csv":"summary.csv"}` with formatted header and rows, or inline `header` and `rows`. Body text can be a string or bullet list. Include the slide's evidence, interpretation and narration. Inspect `page-history.json` for the original-to-final correspondence and `changes.json` for removals and edits. Resolve any navigation links to deleted pages before removing them.

### Operation reference

Every operation has a one-based `slide`, a `kind` and an exact `shape` name except for speaker notes. The following fragments illustrate a hypothetical file interface. Build operations from the available work order and evidence.

- **Native bar, column or line chart**: `{"kind":"category","slide":2,"shape":"Profile","csv":"levels.csv","quantity":"Sound level","unit":"dB","data_format":"0.0"}`. The first CSV column holds distinct categories. Other columns are named quantitative series. Blank readings stay missing. Name the measured quantity in words with its unit so a projected chart stands on its own. A single full label in `unit` also works. Omit both to preserve the original title. Include `data_format` only to show or reformat native value labels. Series and point styles follow their existing names and category keys.
- **Native numeric XY scatter**: `{"kind":"xy","slide":2,"shape":"Sensor response","csv":"measured.csv","series_column":"sensor","x_column":"position","y_column":"response","x_unit":"mm","y_unit":"V"}`. Supply one row per observation in acquisition order. Each series has its own X values and may have a different count. Match legend names and use numeric values converted to the chart's displayed units. Review [XY details](docs/scatter-revision.md) only for special cases.
- **Update an existing table from CSV by identifier**: `{"kind":"table","slide":3,"shape":"Register","key":"Site","key_field":"site_id","csv":"register.csv","columns":{"Reading":"value","Review":"status"},"missing":"—"}`. The first row supplies exact destination headings. Map output headings to CSV fields. Each row is matched by identity, even if shuffled. To exempt untouched records, supply `skip_rows` with the original identifiers. Preserve significant trailing zeros as strings. For a few cells use `"cells":[{"row":"Site A","column":"Reading","before":"pending","value":"2.30"}]` instead of the CSV fields. Select by first-column text and header or by one-based row/column including the header.
- **Caption, title or interpretation**: `{"kind":"text","slide":3,"shape":"Finding","before":"Earlier reading","after":"New reading"}`. Use a unique exact phrase in the original paragraph. Text may span styles. For a single-paragraph object, `value` replaces the whole text. Edits retain the first affected run's style. Keep separate edits for differently styled scientific symbols. For a native line break, edit each side with its own before and after pair. This leaves the break, adjacent formatting and any unrelated field intact.
- **Speaker notes**: `{"kind":"notes","slide":3,"append":"Source location and oral explanation."}`. Use `before` and `after` for a correction to an existing note. Move from observation to scope, uncertainty and the next question. Avoid repeating the title as the script.

Minimal illustrative plan: `{"deck":"talk.pptx","pdf":"talk.pdf","source":"equipment.csv, detector row","edits":[{"kind":"text","slide":2,"shape":"Label","before":"provisional","after":"calibrated"}]}`.

### When the units or data range change

Inspect the original `value_axis`. Ordinary linear category charts keep compatible bounds. The editor refits an inherited scale that clips the revised measurements, compresses them below 5% of the range or has unusable tick spacing. To choose a common scale for several panels, add `"axis":{"min":0,"max":100,"step":20,"format":"0"}` to each category operation or new chart. For a fresh range use `"axis":{"mode":"fit","zero":true}`. Use `"axis":{"mode":"keep"}` for a locked scale. A locked axis that cuts through the data requires a decision before export. Pie, log and percentage-stacked charts need their own conventions.

## Delivery

Compare the native values and rendered content to the intended change. Check the returned issue list, chart units, visible extrema and note sources. In `compliance_checks.category_axes`, inspect the saved scale and projected column heights. A result of `unmeasured` calls for a visual comparison against the source. Automatic height checks cover zero-based, explicitly bounded clustered columns with visible grids, numeric ticks and distinct solid RGB series colors. For linear scatter plots with identifiable grids and marker fills the finish record checks visible marker positions **inside the data frame**. A second series drawn in the legend alone is inadequate. For an unsupported plot, inspect its native data, the rendered file and the actual limitations. Check the exact output contract in result.json. The plan can supply `extra_fields` for new case-specific metadata. Write any explicitly requested extra files and reconcile their references. Only name artifacts actually stored. Once the required artifacts, editable sources and case record agree, report their paths and any limitations.

For a new chart in a reserved blank panel, use `scripts/chart_source.py` in insert mode. For complex charts with custom error ranges, overlapping groups or operations outside the plan's scope, edit the actual native objects and their sources in a copy, then finish with `python3 /skills/weekly-skill/scripts/edit_session.py finish /input/case.json STARTING.pptx EDITED.pptx RECEIPT.json --out /app/output`. A receipt is a JSON list of changed slides with `slide`, `source`, `shape` and `change`. The standalone finish command defaults to presentation.pptx and presentation.pdf. Explicitly reconcile requested names and file references after that route.

## Check the chart's independent source

The finish command also examines the actual linked Excel cells for native category and XY series. Open `compliance_checks.linked_chart_sources`. A conflict reports the formula, series and zero-based index within that formula plus the two values. Verify the controlling source before repairing the chart or workbook. Rebuild from the approved source to update both copies together. A silent worksheet-only change can leave the figure and PDF looking correct while a collaborator sees different numbers in Edit Data. A literal chart, unavailable external source, formula without a saved result, complex range or missing openpyxl can require manual review. To inspect an existing source alone use `python3 /skills/weekly-skill/scripts/linked_data.py FILE.pptx`.

## Signed measurements

For clustered columns that cross zero, retain one linear value scale spanning all observations. Use `"axis":{"mode":"fit","zero":true}` for an unlocked range. Category names sit below the data by default on a signed plot. Choose `labels_below:false` to retain their original placement. In the actual PDF check the sign, series, category and height together. The delivery record reports measured values when the native colors, grid and ticks are directly recoverable. A zero without a rendered bar is recorded separately. Expand the plot when small signed contrasts are hard to see. If projection cannot be measured, inspect the rendered slide directly.
