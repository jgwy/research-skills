# Source-bound figure kit

Draws, corrects and checks 2-D scientific charts so that every drawn mark can be traced to the source cell it comes
from. The figure is described in a JSON spec; the scripts draw it, re-read the written SVG, compare it with the data
and write the records needed to review or rebuild it. `SKILL.md` is the step-by-step procedure for an agent.

## What it does

- Bar, horizontal bar, stacked bar, line, scatter, box, heat-map, pie and multi-panel charts from one spec.
- Keeps the file row and cell of each value through filters, wide-to-long reshaping, replicate aggregation
  (mean with s.d., s.e.m. or 95% CI; median) and logged unit transforms. The data files are not modified.
- Maps each mark (bars, markers, medians, cells, sectors, replicate points, box edges, whiskers, outliers,
  significance marks) to its source, and reads geometry back from the SVG. Heat-map cells are checked by fill colour.
  A mark that could not be read back is listed as such.
- Checks axis labels and units, legend and series, entity names, font glyphs, text overlap, PDF fonts and PNG size.
- Inventories, audits and edits an existing SVG chart in place; text outside the listed edits is copied unchanged.

## Inputs

`case.json` (`case_id`, instruction, `output_contract` as a list, object, schema or string), data tables
(CSV, TSV, XLSX, JSON), optionally a paper or legend (PDF), a work order (JSON) and an existing SVG.

## How to run

```bash
S=scripts
python3 $S/inspect_inputs.py /input/case.json --out out --work work     # survey and placeholder result.json
python3 $S/figkit.py template > work/fig_v1.json                        # edit: data source, columns, labels
python3 $S/figkit.py render work/fig_v1.json --out out/fig_v1
python3 $S/figkit.py diff work/fig_v1.json work/fig_v2.json             # change record between two specs
python3 $S/svg_tool.py inventory FIG.svg                                # existing SVG: also audit, edit, preview
python3 $S/finalize.py --case /input/case.json --reports out/fig_v1/report.json --notes work/notes.json --out out/result.json
```

Without `--out`/`--work` the scripts use `/app/output` and `/app/work`. Spec options: `references/spec_reference.md`;
size and font presets: `references/style_presets.json`; runnable example: `examples/minimal/`.

## Outputs

| file | content |
|-|-|
| `<id>.svg`, `.pdf`, `.png` | SVG with live text and an id per data mark; PDF (TrueType); PNG at the chosen dpi. The SVG and PDF carry no run date |
| `<id>_content_map.csv` | one row per mark: value, error, n, file, sheet, columns, rows, cells, readback result |
| `report.json`, `report.md` | data hashes, transforms, checks, issues, export parameters |
| `source/` | spec, copies of the data and text files, `figkit.py`, presets, `reproduce.sh` |
| `<file>.changes.json` | before/after of every in-place SVG edit |
| `result.json` | contract fields, element map, six check results, exceptions, change record, status |

When the data-encoding check fails, a status other than partial, failed or error is set to `partial` with a reason.

## Dependencies

Python 3 standard library; matplotlib 3.6 or newer for drawing. Optional: openpyxl (a built-in XLSX reader is the
fallback), poppler (`pdftotext`, `pdffonts`, `pdftoppm`) or PyMuPDF for PDF text, and rsvg-convert, Inkscape or
LibreOffice for previews of an edited SVG. Nothing is installed at run time and no network is used.

## Limits

- No statistical tests or P values: marks are drawn as stated in the source. No 3-D charts, maps, chemical
  structures or schematics.
- Without matplotlib only a simple SVG (one rectangle per value for bar, line and scatter specs) is written: no
  readback and no content map, so `finalize.py` cannot complete its record.
- Replicate points are not drawn on horizontal bars. Error-bar caps have no row of their own.
- The SVG audit expects bars and numeric y-axis tick labels, as in matplotlib output.
- Byte-identical reruns need the same matplotlib version and fonts. A missing font is replaced and reported.
- Style presets follow commonly stated journal sizes; check the current author guide.

## Reuse

`figkit.py` and `svg_tool.py` work on their own from the command line. A figure's `source/` folder can be rebuilt
with `sh reproduce.sh`. Add a journal by adding an entry to `style_presets.json`, or override single values with
`style` in the spec.
