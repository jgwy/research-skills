# Formula reader (formula-reader 2.1.0)

Turns the formulas of a paper into checkable objects: LaTeX converted deterministically from publisher MathML (or taken
from TeX), a variable table in which every row points to a paragraph, derivation steps with assumptions, and
unit-aware numeric and dimensional re-computation. Every quote is verified verbatim by a script.

## Inputs and outputs

- Input folder: `case.json`, a material JSON with paragraph ids, and formulas as XML/MathML, TeX, JSON catalogue or PDF.
- Output folder: `result.json`, `report.md`, `variables.csv`, `evidence_map.csv`, `formulas.tex` (and PDF/PNG when a
  LaTeX engine is present), `formulas/` cards, `checks.json`. Fields are defined in `docs/USAGE.md`.

## Run

```bash
python3 scripts/fx_prepare.py  --input /input --work /app/work --out /app/output   # inventory + draft result
python3 scripts/fx_show.py     --formula F01 --work /app/work --out /app/output    # formula card
python3 scripts/fx_calc.py     --spec /app/work/calc.json --work /app/work         # numeric + dimension checks
# write /app/work/interp*.json (format in SKILL.md)
python3 scripts/fx_finalize.py --work /app/work --out /app/output
python3 scripts/selftest.py                                                        # known-answer tests
```

`SKILL.md` is the agent entry point; `examples/minimal/` is a synthetic end-to-end case. `/skills/weekly-skill` in the
commands is the installed skill folder; use the path of this folder instead when it is installed elsewhere.

## Dependencies

Python 3.8+ standard library. Optional: `pdftotext` (poppler) or PyMuPDF for PDFs, `xelatex`/`pdflatex` for the compile
check, `pdftoppm` for the preview. No network.

## Statistics and audit round

The evaluator also recomputes reported statistics from table summaries (`t_pooled`, `t_welch`, `df_welch`, `p_t`,
`p_z`, `t_crit`, `cohen_d`; pure Python, known-answer tests in `selftest.py`). After the first complete finalize the
agent gets one audit round for statements no check covers yet (see SKILL.md step 7).

## Limits and reuse

Formula images are not read; sums, integrals and piecewise systems are converted but not evaluated automatically; the
definition finder is regex-based and its rows need review. See `docs/METHOD.md`. To extend: the Unicode-to-LaTeX and unit
tables are in `scripts/fxlib.py`; re-run `selftest.py` after a change.
