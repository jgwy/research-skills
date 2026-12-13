# Minimal example (synthetic; NOT a formal test case and NOT a formal result)

This example shows the full interface on a small synthetic case: one log-y growth chart with a legend, one table,
and one figure that exists only as a caption. Everything below the "ILLUSTRATIVE OUTPUT" line was produced by the
scripts on this synthetic input and is shown only to explain the fields.

## Run

```bash
SK=/skills/weekly-skill            # or the path of this skill
python3 $SK/examples/minimal/make_case.py /tmp/ex/input          # writes case.json, material.json, scope, PNG
python3 $SK/scripts/r02_prepare.py  --input /tmp/ex/input --work /tmp/ex/work --out /tmp/ex/out
cat /tmp/ex/out/figures/EX1-fig1/figure_digest.md                # what the pixels say
cp  /tmp/ex/work/interpretation.template.json /tmp/ex/work/interpretation.json   # then fill it in (see SKILL.md step 4)
python3 $SK/scripts/r02_finalize.py --work /tmp/ex/work --out /tmp/ex/out
```

Truth used to draw the chart (for checking the reader): wild type 100·e^(0.25 t), mutant 100·e^(0.15 t), t = 0..24 h;
at 24 h: 4.03e4 and 3.66e3 cells/mL. The reader returned 3.93e4-4.05e4 and 3.60e3-3.71e3 (log axis decoded from
OCR text "104 103 10? 10!", i.e. 10^n labels whose superscripts OCR flattens).

## ILLUSTRATIVE OUTPUT (example only, abridged `result.json`)

```json
{
 "case_id": "EX1",
 "status": "answered",
 "result": {
  "figures": [
   {
    "file": "artifacts/EX1-fig1.png",
    "sha256_match": true,
    "pixel_verdict": "quantitative chart",
    "caption": {
     "paragraph_id": "EX1-P002",
     "text": "Fig 1. Growth curves of wild type and mutant cells at 37 °C."
    },
    "panels": [
     {
      "panel_id": "P1",
      "axes": {
       "x": {
        "scale": "linear",
        "tick_labels": [
         "0",
         "5",
         "10",
         "15",
         "20"
        ],
        "visible_range": [
         -0.010311586352656388,
         24.059890680109362
        ],
        "title_ocr": "Time (h)",
        "unit_ocr_guess": "h"
       },
       "y": {
        "scale": "log10",
        "tick_labels": [
         "10^5",
         "10^4",
         "10^3",
         "10^2",
         "10^1"
        ],
        "visible_range": [
         9.940474164330992,
         101404.23540226629
        ],
        "title_ocr": "Cell count (cells/mL)",
        "unit_ocr_guess": "cells/mL"
       }
      },
      "legend": [
       {
        "label": "wild type",
        "colour": "rgb(59,135,189)"
       },
       {
        "label": "mutant",
        "colour": "rgb(219,66,67)"
       }
      ]
     }
    ]
   }
  ],
  "unprovided_figures": [
   {
    "figure": "Fig 2",
    "caption_paragraph_id": "EX1-P004",
    "caption_excerpt": "Fig 2. Microscopy of colonies (image not supplied).",
    "status": "caption only, pixels not supplied: no axes/points/error bars are read or reconstructed"
   }
  ],
  "status_reason": "all listed images and tables parsed within stated limits; unreadable/unreported items listed"
 },
 "claims": [
  {
   "kind": "trend",
   "statement": "At about 23.9 h the wild type reaches about 3.9e4-4.1e4 cells/mL, the mutant about 3.6e3-3.7e3 cells/mL (log axis, pixel reading)",
   "evidence": "digest P1-S1 end (23.89, 3.934e+04); P1-S2 end (23.89, 3596)",
   "source_id": "artifacts/EX1-fig1.png",
   "location": {
    "panel": "P1",
    "x_px": [
     112,
     811
    ]
   },
   "basis": "directly_readable",
   "value": 39340,
   "unit": "cells/mL",
   "uncertainty": "+/- about 4% (1 px on a log axis)",
   "origin": "agent",
   "claim_id": "M001",
   "verification": {
    "source_exists": true,
    "quote_verbatim": null,
    "numbers_traced": true,
    "basis_valid": true,
    "status": "verified"
   }
  }
 ],
 "uncertainties": [
  {
   "item": "artifacts/EX1-fig1.png P1.y2",
   "type": "undeterminable",
   "reason": "right frame line carries 0 ticks but no tick labels: mirror of the left axis, not a second data axis"
  },
  {
   "item": "EX1-P003 (Table 1)",
   "type": "not_reported",
   "reason": "no unit stated for columns ['Doubling time (h)']; not treated as dimensionless"
  }
 ]
}
```

Other files written: `report.md` (human-readable report with axis table, digitised series table, verbatim tables,
claims with verification status, gaps, uncertainties, checks, change log), `evidence_map.csv`, `checks.json`,
`tables/EX1-P003.csv|json`, `figures/EX1-fig1/{figure_analysis.json, figure_digest.md, overlay.png, panel_P1.png,
series_P1_*.csv}`.
