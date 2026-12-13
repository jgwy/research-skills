# Continuous measurements in a native chart

Choose a numeric XY chart when horizontal spacing has experimental meaning. Check the original chart type, series names and available frames with `adapt.py inspect`. Both routes below use the same data specification.

## Updating a chart already in the deck

For a populated template, place the chart specification under the exact chart name in the slide's `charts` map. A targeted `edits` item can use the same map. Here is an example with illustrative file and column names.

```json
{"slide":2,
 "charts":{"Signal scan":{"type":"scatter","csv":"calibration.csv",
    "x_column":"Wavelength [nm]","y_columns":["Direct [mV]","Reflected [mV]"],
    "display_names":{"Direct [mV]":"Direct","Reflected [mV]":"Reflected"},
    "x_quantity":"Wavelength","x_unit":"nm","y_quantity":"Signal","y_unit":"mV",
    "sources":["calibration.csv#rows 2–18","method.md#scan"]}},
 "sources":["calibration.csv#rows 2–18","method.md#scan"]}
```

The single native scatter plot keeps its frame, axis identities, legend position and matched visual series, including their theme references, marker symbols and line treatment. Bind renamed columns to existing styles with `series_styles` from source column or group to original legend name. A unique match by display name also works. Reordering a CSV keeps the original palette index with each named series. Use a null mapping for a new visual series or `colors` for intentional hexadecimal replacements. Set `markers_only:true` when a line would imply interpolation. Use `chart_title:false` to remove a sample figure title, or supply the replacement text. For a requested typeface set `font` to its actual family name.

Compatible manual scales stay in place. The adapter releases inherited bounds that would conceal observations. Explicit `x_min/x_max/x_step` and `y_min/y_max/y_step` use actual measured units. Check `x_scale` and `y_scale` in the slide's chart record. Inspect any inherited smoothing or trendline before interpreting it. Mixed plots, linked point captions and custom error ranges require individual editing.

## Building a new page

For `mode:"layouts"`, put the same specification in `chart` on a slot such as `{"idx":1,"shape_name":"Signal scan","chart":{...}}`. Select the native chart or general content index from inspection. The new graph uses discrete scatter markers. The adjacent slot can carry an interpretation, table or second figure.

## Keeping the measurements editable

For long tables use `series_column` and `y_column` in place of `y_columns`. Each series retains its own numerical X schedule in acquisition order. A known X with a missing Y leaves a blank workbook cell and a gap in the cache. An unknown X stays on the source sheet outside the plotted ranges. Supply any documented additional codes in `missing_tokens`. A real zero stays numeric. State the limitations of a wholly unobserved channel in the adjacent text.

For grouped summaries, calculate the table from the source observations before building. Give its CSV path, `derivation` and original file and row locators in `sources`. A `locator_column` in this table may name the original records contributing to each aggregate. The embedded **Source rows** sheet records CSV lines, headers, measured values, observation status and optional locators. The **Evidence** sheet lists the plotted series, source identifiers, unit-bearing axis names and both sets of linked data ranges. Open Edit Data to inspect the workbook. The graph uses its native worksheet even if a temporary computed CSV later goes away. The target chart's data workbook is regenerated, so keep any unrelated source worksheets separately.
