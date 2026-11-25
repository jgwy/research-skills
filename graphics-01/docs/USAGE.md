# Usage, dependencies, outputs, maintenance

## Install
Copy the folder; no build step. Python >= 3.8 standard library for the core. Used when present (each has a logged
fallback): PyMuPDF (`pymupdf`/`fitz`: PDF text, SVG -> PDF, PDF -> PNG), Pillow (pixel checks, TIFF), poppler
(`pdftotext`, `pdffonts`, `pdftoppm`, `pdftops`), ghostscript (`gs`: PNG/EPS fallback), tesseract (OCR),
rsvg-convert / cairosvg / inkscape / LibreOffice (alternative SVG converters), fontconfig (`fc-list`, font check).
Fonts: the SVG names the workorder font first with a Helvetica/Arial/Liberation/DejaVu fallback stack; the PDF
embeds whatever the converter used and the report names it. Install the target font (e.g. Arial or Liberation Sans)
for a byte-faithful match.

## CLI
```
python3 scripts/figtool.py init                     # ingest /input, early result.json, focus.md, digests
python3 scripts/figtool.py find curd "firmness"     # locate terms -> unit ids
python3 scripts/figtool.py build                    # spec -> SVG/PDF/PNG/TIFF(/EPS) + checks + result.json
python3 scripts/figtool.py svgedit in.svg ops.txt   # source-preserving edit of an existing SVG
```
Environment overrides: `FIG_INPUT` (default /input), `FIG_WORK` (/app/work/fig), `FIG_OUT` (/app/output),
`FIG_SPEC` (/app/work/figure.spec.md). To rebuild a delivered figure elsewhere: set `FIG_SPEC` to the delivered
`figure.spec.md`, `FIG_INPUT` to the source folder, run `init` then `build`.

## Outputs (/app/output)
| file | content |
|---|---|
| figure.svg | editable layered source v1 (live text, ids, data-source attributes) |
| figure.pdf / figure.png / figure.tiff (/ figure.eps) | exports at the workorder size and dpi |
| figure_v2.* | edited version (when `## edits`), v1 untouched |
| edit_record.json | each edit: before/after, reason, evidence; SVG element diff v1 -> v2 |
| content_map.csv | element id -> label, type, glyph, group, source id, quote, verification, version, data mapping |
| figure.spec.md | the single source of truth used for the build |
| figure_report.md | human-readable report: files, legend grammar, data mapping, content map, checks, gaps, edit log |
| source_tools/ | the exact scripts used (rebuild without this skill) |
| result.json | every output_contract key + case_id, plus edit_record, figure_report, run_report |

## Export presets
- Double column 180 mm, single column 85-89 mm; 600 dpi PNG/TIFF (line art may ask 1000-1200: set `dpi:`).
- Minimum text 5-7 pt at final size (`min_font_pt:` or the workorder's minimum); minimum line 0.25 pt.
- Okabe-Ito colour-blind-safe palette; inhibition red T-bar; indirect = dashed; translocation = dotted.

## Maintenance
Version 1.3.0 (2026-11). Extend entity shapes in `TYPE_STYLE` and relation glyphs in `REL_STYLE`
(`scripts/figrender.py`); checks live in `scripts/figtool.py` (`verify_ev`, `check_label`, `check_relation_sign`,
`geometry_checks`, `apply_data`). Each new check must report through the `issues` list so it reaches
`compliance_checks`.
