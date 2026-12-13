# formula-reader: usage

Version 2.1.0. Python 3.8+ standard library only. Optional tools, used when present and skipped with a recorded
note when absent: `pdftotext` (poppler) or PyMuPDF for PDFs, `xelatex` or `pdflatex` for the LaTeX compile check,
`pdftoppm` for the PNG preview.

## Inputs

A case directory (mounted at `/input`):

| file | use |
|---|---|
| `case.json` | `case_id`, `task_instruction`, `output_contract` (keys copied into result.json) |
| `material.json` (or any JSON with paragraph-like objects `{paragraph_id/id, text}`) | citable paragraphs; their ids are the `source_id`s |
| `*.xml` / `*.mml` / `*.xhtml` (e.g. `artifacts/publisher-source.xml`, `artifacts/source-formulas.xml`) | every `<math>` element is a formula; ids and labels are collected from the element and its ancestors; duplicates across files are merged |
| `*.pdf` | text via pdftotext; pages become paragraphs `<file>#page<N>`; numbered formula-like lines are listed |
| `*.tex` | `equation`/`align`/`\[ \]`/`$$ $$` bodies taken verbatim |
| `*.md`, `*.txt` | blank-line blocks become paragraphs `<file>#B<NNN>` |

No file name is required; the loader is shape-tolerant. If no paragraphs exist, XML `<p>` elements are used.

## Commands

```bash
S=/skills/weekly-skill/scripts
python3 $S/fx_prepare.py --input /input --work /app/work --out /app/output   # inventory + draft result
python3 $S/fx_show.py --formula F01 F02            # formula cards
python3 $S/fx_show.py C01-P012 --grep 'where' --numbers 'MPa|mm'
python3 $S/fx_calc.py --spec /app/work/calc.json   # numeric + dimension checks
python3 $S/fx_finalize.py --work /app/work --out /app/output
python3 $S/selftest.py                             # known-answer tests (41 checks)
```

After the first complete finalize, `DONE (first pass)` (printed while less than 420 s have elapsed since prepare)
asks for one audit round: extra checks appended to calc.json, only new items in `/app/work/interp_3.json`, one more
finalize. Statistics helpers available in any `expr`: `t_pooled`, `t_welch`, `df_welch`, `p_t`, `p_z`, `t_crit`, `cohen_d`.

## Outputs (`/app/output`)

| file | content |
|---|---|
| `result.json` | `case_id`, `status`, `status_reason`, `result`, `claims`, `uncertainties`, other contract keys, `provenance` |
| `report.md` | human-readable: per formula LaTeX, variable table, derivation steps, checks, warnings |
| `variables.csv` | formula, symbol, definition, unit, value/range, basis, source_id, verbatim quote, quote_verified |
| `evidence_map.csv` | every claim with kind, basis, source_id, location, evidence |
| `formulas.tex`, `formulas.pdf`, `formulas_preview-1.png` | all formulas as a compilable LaTeX document and its rendering |
| `formulas/<FID>.md` | formula cards (LaTeX, structure, python form, symbols, definition candidates, context) |
| `checks.json` | verification failures, change records, compile status |

`result.result.formulas[]` fields: `fid`, `label`, `kind` (display/inline), `type` (equation/expression/reaction),
`source_ids`, `files`, `paragraph_id`, `location`, `latex`, `latex_from_mathml`, `latex_note`, `latex_compiles`,
`structure` (counts of fractions, scripts, roots, tables; relations; fence sequence), `python_form`, `meaning`,
`variables[]`, `derivation[]`, `assumptions_and_limits[]`, `numeric_checks[]`, `warnings[]`, `reviewed_by_agent`.

Variable `basis` values: `original_definition` (a verified verbatim quote defines it), `context_inference`
(follows from the surrounding text; reason in `note`), `common_knowledge` (standard meaning not stated in the
source), `undefined`. A row whose quote cannot be verified is downgraded from `original_definition` automatically.

Numeric check verdicts: `consistent` (within rounding of the reported digits, min 1%), `approximately_consistent`
(<= 5%), `mismatch` (with a diagnosis: sign, power of ten, factor 2/4/pi/100), `unit_mismatch`,
`unit_inconsistent` (adding unlike dimensions, exp/log of a dimensioned value), `no_real_result` (domain error),
`not_computable` (missing inputs, listed), `computed_only`; dimension checks: `dimensionally_consistent` /
`unit_inconsistent`.

## Symbol conventions

- Upright letters (`mathvariant="normal"`, multi-letter `mi`) are written `\mathrm{...}`; adjacent upright letters are
  merged (`\mathrm{M}\mathrm{g}` -> `\mathrm{Mg}`), which renders identically.
- `Δx`, `δx`, `∂x`, `∇x` directly followed by an identifier are one symbol; split letters of known dimensionless
  groups (Nu, Ra, Re, Pr, Gr, Bi, Pe, ...) are merged. Other adjacent capitals before a subscripted letter
  (`P D_max`) are flagged, never merged silently.
- Python names: `\sigma_{y}` -> `sigma_y`, `\bar{u}_{m}` -> `u_bar_m`, `Re^{*}` -> `Re_star`, `n'` -> `n_prime`.
- Units: SI prefixes p n µ/u m c d k M G T on m g s A K mol N Pa J W V C Ω F T H S Hz L bar atm eV cal M(olar);
  min h d, %, ppm, deg/°, rad, in, lb, lbf, psi, Torr, Å. `°C` is treated as K for differences only.

## Limits

- Presentation MathML only (content MathML is converted by children order). Formula images are not read: the model is
  text-only and math OCR is not available.
- Sums, products, integrals, limits and piecewise systems are converted to LaTeX but not evaluated automatically;
  pass an explicit `expr` for the evaluable part.
- The definition finder is regex-based (patterns `X is/denotes ...`, `the noun (X)`, `the noun X`, `X = value unit`);
  lists ending in "respectively" are not split. The agent reviews every auto row.
- Temperatures with offsets (°C to K) are not converted in products.

Changes are recorded in `docs/METHOD.md`.
