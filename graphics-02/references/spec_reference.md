# figkit spec reference (figkit 1.3.0)

A spec is one JSON file. Paths are absolute (e.g. `/input/source_data.xlsx`). Unknown keys are ignored.

## Top level

| key | meaning | default |
|-|-|-|
| `figure_id` | file stem of every output | `figure` |
| `preset` | `nature`, `cell`, `science`, `plos`, `acs`, `slide`, `chinese`, `generic` (see style_presets.json) | `generic` |
| `style` | overrides of preset values, e.g. `{"font_size_pt": 6, "line_width_pt": 0.5}` | - |
| `size_mm` | `[width, height]` in mm (journal column widths: Nature 89/183, Cell 85/174) | preset |
| `layout` | `[rows, cols]` grid of panels | `[1, n_panels]` |
| `font.family` | preferred font list; CJK fallback is added automatically when a label needs it | preset |
| `data_sources` | `{key: {"path", "sheet", "header_row", "range", "header_rows", "wide", "delimiter", "transforms"}}` | - |
| `colors` | figure-level `{"entity": "#hex"}` applied to every panel (series AND categories): one colour per entity across panels | - |
| `italic_terms` | names to italicise wherever they occur inside any text (tick labels, legend, titles), e.g. `["geneQ", "lineZ-4"]`; SVG gets an italic `<tspan>`, PDF/PNG mathtext italics | `[]` |
| `panels` | list of panel objects (below) | - |
| `entities` | scientific names to check verbatim against `source_text_files` and the figure text | `[]` |
| `source_text_files` | extracted paper text (`/app/work/text/*.txt` from inspect_inputs) | `[]` |
| `export` | `{"dpi": 600, "transparent": false, "formats": ["tif"]}` (SVG, PDF, PNG always) | dpi from preset |
| `caption`, `title` | stored in the report / SVG metadata | - |

`header_row` is the 1-based row holding column names (skip any title lines above it).

**Multi-table sheets**:
`inspect_inputs.py` lists every block of every sheet with its range, header and a ready `data_source`; copy it and
rename the `wide` names.

| key | meaning |
|-|-|
| `range` | `"A31:F37"`: only this block; its first row is the header (so other panels' blocks never leak in) |
| `header_rows` | number of header rows at the top of the range (e.g. 2 = group labels over `run A/run B`); merged group labels fill to the right; column names become `"Group | run A"` |
| `wide` | melt one-column-per-group tables to long rows: `{"id_cols": ["Hour"], "var_names": ["Group", "Replicate"], "value_name": "Signal"}` (one var name per header row; with one header row use `"var_name"`); optional `value_cols`. Blank cells are skipped and counted; tokens such as `NA`/`n.d.` are kept and reported |

After a melt, use the new names in panels (`x: "Group"`, `y: "Signal"`, `series`, `aggregate`). Every
value keeps its own cell address, so the content map lists exact cells (`'Data 2'!D34`), not just rows.
Row numbers in the content map are the file's own row numbers (Excel row / CSV line), so a reader can open the
file and find the cell.

`transforms` (unit/scale fixes, logged in the report; the file is not modified):
`[{"column": "duration", "where": {"duration_unit": "h"}, "multiply": 60, "set": {"duration_unit": "min"}, "note": "h -> min"}]`

## Panel

| key | meaning |
|-|-|
| `id` | short id used in element ids (`a`, `b`, ...); `label` = printed panel letter |
| `type` | `bar`, `hbar`, `stacked_bar`, `line`, `scatter`, `box`, `heatmap`, `pie` |
| `source` | key of `data_sources`; `filter` = `{"column": "value"}` row selection |
| `x`, `y`, `series` | category/x column, value column, grouping column (legend). Heat map: x = columns, series = rows, y = cell value |
| `aggregate` | `none` (rows are already summary values), `mean_sd`, `mean_sem`, `mean_ci95`, `median` (rows are replicates) |
| `err` / `err_low`+`err_high` | symmetric error column, or absolute lower/upper bound columns (CI) when `aggregate` is `none` |
| `n` | column with n per element (goes to the content map) |
| `err_label` | meaning of the error bars, e.g. `mean ± s.d., n = 8` (required whenever error bars are drawn) |
| `points` | overlay individual replicate values on bars, line/scatter points (semi-transparent, slightly offset, series colour) (needs an aggregate) or box plots (outlier markers are then not drawn twice) |
| `linestyles` | line charts: `{"series": "dashed"}` or a list in series order; `solid`, `dashed`, `dotted`, `dashdot` (or `-`, `--`, `:`, `-.`); `markers` = list of marker symbols in series order |
| `order` | `{"x": [...], "series": [...]}` display order |
| `colors` | `{"series or category": "#hex"}` (single-series bars and boxes are coloured per category); `palette` = list of hex colours |
| `xlabel`, `ylabel`, `title`, `unitless` | axis titles; value-axis label should end with the unit in () or [] unless `unitless: true` |
| unit exponents | `L^-1`, `h^{-1}`, `10^9` in any axis/colour-bar/legend title are rendered as real superscripts (L⁻¹, h⁻¹, 10⁹); also `mg L-1 h-1`, `mm2` inside the final (unit) bracket of an axis/legend/colour-bar title (known unit symbols only); the report records the conversion |
| `yscale`, `xscale`, `ylim`, `xlim` | `linear`/`log`; limits (`null` keeps automatic) |
| `legend` | `auto`, `none`, `outside`, `below`, or a matplotlib location such as `upper left`; `legend_title` = legend heading |
| `italic_labels` | tick labels to italicise (gene symbols, species) |
| `annotations` | `[{"kind": "bracket", "x1": "Site 1", "s1": "Control", "s2": "Treated", "text": "*", "source": "Fig. N legend"}]` (between two series in one category), `{"x1": "A", "x2": "B", ...}` (between categories) or `{"x1": "A", "text": "***", "source": ...}` (mark above one category); `{"kind": "text", "x", "y", "text", "axes_coords": true}` |
| `hlines` | `[{"y": 1, "style": "--"}]` reference lines |
| `cmap`, `color_scale`, `center`, `vmin`, `vmax`, `annotate_values`, `value_format`, `colorbar_label` | heat map options (`color_scale: "log"`, `center` for diverging maps; colour-blind-safe maps: `viridis`, `cividis`, `magma`, diverging `RdBu_r`) |
| `source_ref_col` | column holding a free-text source locator (for data transcribed from a PDF) |
| `grid` | `[row, col, rowspan, colspan]` placement in the layout |

## Outputs of `render`

`<id>.svg` (text as `<text>`, glyph ids `a-bar-0`, `a-err-0`, `a-line-1`, `a-cell-5`, ...), `<id>.pdf` (TrueType
embedded), `<id>.png` (dpi from export), `<id>_content_map.csv` (element -> value, error, n, file, sheet, columns,
rows, colour, SVG readback, ok; one row per drawn mark: replicate points, box edges, whiskers, outliers and
significance marks included), `report.json` / `report.md` (data sha256, transforms, checks, issues),
`source/` (spec copy, data and text copies, figkit copy, presets, `reproduce.sh`). The SVG and PDF carry no run date.

Readback: after writing, figkit parses the SVG, converts each glyph's geometry back to data units from the axes
position and limits, and compares with the source value (tolerance 0.5 % of the axis range; error-bar ends 1 %).
Heat-map cells are checked by colour (fill == colormap(value)). PNG pixels at glyph centres are compared with the
drawn colour (catches occlusion).

Exit code: 0 no errors, 1 errors listed, 2 nothing drawable.
