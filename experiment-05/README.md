# 实验结果解释与异常分析 (experimental result interpretation and anomaly analysis) - experiment-result-interpreter 1.0.0

Interprets actual result files (raw curves, workbooks, scripts, papers): computed trends with fit statistics, anomalies with stated thresholds and deviation size (data_profile.py), ranked candidate causes with supporting and excluding evidence, verification steps a second person can execute, and next experiments; every statement points to its file, sheet, row or column; nothing is fabricated.

## When to use / not to use

- Use: one case = a set of experimental results plus its materials (raw curves, workbooks, scripts, protocol, paper)
  and an output contract.
- Not for: literature review, full statistical modelling, manuscript writing, or replacing a safety/ethics review.

## Inputs

`/input/case.json` (any of: `case_id`, `task_instruction`, `materials`, constraints, `output_contract` as a dict,
list or JSON-schema) plus any files under `/input` (PDF, DOCX, XLSX/XLS, CSV/TSV, JSON, MD/TXT, MATLAB `.m`/`.mat`).
Nothing is assumed from file names. Every file is listed; in a folder with more than 12 files of one type only the first
is extracted, the rest are counted in a WARN line and in the result's `uncertainty` (curves: unless `data_profile.py traces` was run).

## Usage (in an agent harness the agent follows SKILL.md)

```bash
S=/skills/weekly-skill/scripts
python3 $S/exp_prepare.py --input /input --work /app/work --out /app/output   # inventory + extracts + draft result
python3 $S/exp_find.py "keyword" --file <name>                                  # search extracts with locators
python3 $S/data_profile.py {traces,table,compare,spec} FILE...                   # deterministic computation
python3 $S/exp_finalize.py --profile interpret                                  # merge, verify, write result.json
```

Other paths: `exp_prepare.py` and `exp_finalize.py` take `--input --work --out`; `data_profile.py` and `exp_find.py` read
`EXP_WORK` / `EXP_OUT`. The scripts are stdlib Python 3.8+.
Optional: PyMuPDF or poppler `pdftotext` (PDF), openpyxl or pandas (workbooks; a stdlib xlsx reader is built in),
scipy (`.mat`), pandoc (HTML report). Every optional dependency has a fallback or a reported warning.

## Outputs (`/app/output`)

- `result.json`: `case_id`, every output_contract field (mapped from the answer sections), all sections, `computed`
  (profile), `status` (`complete` / `partial` / `blocked` + reason), `sources`, `verification`
  (sources resolve to input files, quotes verbatim, required sections), `run_record`.
- `report.md` (and `report.html` when pandoc is present): the same content for reading.
- `data_profile.md` (+ `trace_features.csv` in the work folder): every computed statistic with its rule.

## Method

1. Inventory and extraction with stable locators (page, line, sheet row, JSON path).
2. Profile the data with `data_profile.py`: `traces` (features per raw curve, saturation / toe / discontinuity flags,
   metadata join with within-group level comparison), `table` (per-group statistics, trend fits, unit-scale suspects),
   `compare` (paired differences), `spec` (tolerance check).
3. Outliers by robust z and Tukey fences with stated severity rules; derived quantities recomputed from the raw data.
4. The agent writes the judgement sections against a fixed template; every item should carry a locator (the finalizer warns).
5. The finalizer verifies and assembles the result; defects are listed, not hidden.

## Failure handling

Missing case.json or contract: the draft still has `case_id` and a status, and `exp_finalize.py` adds a default output table. Unreadable file: listed
as a warning, the run continues. Missing records or settings: recorded in `missing_information` and
`confirmations`, never estimated silently.

## Self-check

Run `exp_finalize.py`: zero ERROR lines, warnings read and either fixed or explained. Re-run `data_profile.py`
after any change of data or exclusions; the report numbers must match `data_profile.md`.

## Limits

Causes are ranked candidates, not proof: only the supplied data and records are used, and what they cannot decide is
listed in `unexplained`. The skill does not certify safety or ethics.

## Maintenance

Version 1.0.0. Files: `SKILL.md` (agent procedure), `scripts/`, `templates/` (answer/model shapes with invented
values), `examples/minimal/` (invented example, not a real case).
