# Figures whose included observations can be checked

## The task

A log axis, missing value or grouping rule can change the points visible on a scientific plot. A reader needs the figure, its units and the same denominator in the caption and supporting table.

## Using the work

Supply a delimited table, variable definitions and the figure request. Run `python3 scripts/da.py start`, profile the relevant columns, and use `scripts/da.py plot --help` to choose a plot and scales. The plotting step writes the rendered figure, caption and underlying data records. Check the displayed observations against exclusions and group counts before finalizing the report. Values outside a logarithmic domain require an explicit exclusion or a justified alternative scale.

## Observed effect

On three plotting cases with two runs per condition, the released workflow averaged 46.25/50. The unassisted agent averaged 7.0/50. Five of its six runs yielded zero under the time-limited delivery rubric, so completion drove much of the difference. The December platform result was 73.33/100. [Platform result 146197](https://play.bohrium.com/api/attempts/146197)

## Gaps in a measured series

For `plot --kind line`, an explicit missing measurement at a recorded x value now breaks its series. A valid replicate at that same x preserves the connection. For a documented expected spacing, set `--max-gap` in source x units to also break across completely absent intervals. The figure’s data CSV records one segment ID per plotted point, and its omissions file records the excluded input rows. Use scatter plots for irregular observations with no justified connecting path.

The public New York air-quality series contains 31 May dates, including five missing ozone readings. The earlier rendering connected all 26 observed points with one line spanning three unmeasured intervals. The revised output contains four trace segments and the same 26 source-linked points. These measurements are from a matched practical exercise; the revised release has no official score.

## Rendered numerical axis coverage

The output-stage check measures the complete numerical series, error-bar endpoints and declared numeric ticks together under the actual axis transform. When an unintended range clips these quantities, it repairs and re-exports the figure on its declared canvas, preserving raster resolution. A PDF read-back locates marker centers and numeric labels; rasterized output is explicitly identified as requiring visual inspection. In an earlier generated scientific figure, a manually hard-coded logarithmic bound cut the highest frequency from the delivered plot despite a correct data table. The same plotting source, without changing that bound in the source, recovered every visible series marker and all requested numeric ticks through the new save-time operation. This is a debugging replay on a known issue. A fresh model comparison is needed to establish transfer.

The first plotting workflow placed an observation beyond the rendered domain even though it appeared in the CSV. The revised delivery retained the endpoint, and in a separate two-series measurement the plotted positions of all 13 observations were recovered from the vector page. A correct data file alone cannot guarantee that an audience sees every point.
