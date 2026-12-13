# repro-verify 1.9.0: paper reproduction and method verification

A Skill for agents that must check a paper's reported numbers by running the candidate implementations shipped with
a case package, and explain every difference. Sub-scenario: parameter / code / metric verification and discrepancy
attribution (复现清单 + 参数复原 + 结果比较 + 差异归因 + 复现报告).

## Choose a workflow

Read `SKILL.md` first. A small numerical case with a fixed output schema uses `scripts/rv_direct.py`.
Use `freeze(path, protocol)` before execution and `run(argv, cwd)` for each reviewed program.
The caller supplies a scientific reference calculation and writes the requested outputs, including any raw files.
`difference` converts scalar units via `rv_dimensions.py`, then applies the additive absolute and relative limit.
It returns `not_compared` for missing data or incompatible units. Use the case's own formula when it differs.
Examples of both workflows are in `examples/minimal/README.md`.

For larger packages or conventional reported values, see `docs/full-workflow.md`.
The full workflow produces the following files in `/app/output`.

| file | content |
|---|---|
| `result.json` | `case_id`, a `headline` (grade, reproduced / not reproduced ids, key numbers, main causes), typed output fields and narrative answers with supporting tables, `status`, `reproduction_grade`; each table (materials, environment, parameters, runs, comparisons, attributions, evidence, uncertainties, change log) appears once: under its contract key, or at top level when no contract key carries it. Full per-row provenance is in the CSVs and `run_logs/` |
| `report.md` | human-readable reproduction report (8 sections) |
| `comparison.csv` | reference vs reproduced value, source, abs/rel diff, tolerance (and whether it was frozen before the first run), run-to-run noise, verdict |
| `attribution.csv` | cause category, evidence (verified code line / quote), ablation comparison, confidence |
| `parameters.csv` | parameter, paper value, per-candidate code value, used value, origin class, source, conflict |
| `materials_checklist.csv` | checkbox list: found / missing / needs_request / partial, source, sha256 version |
| `env_snapshot.json` | python, OS, CPU, GPU, package versions, missing imports, fixed run environment |
| `rerun.sh` | re-runs every recorded command with the same environment and patches |
| `checks.json` | every automatic check that failed or warned |
| `run_logs/` | stdout, stderr and run.json of every run |

## How it works (one line per step)

1. `rv_prepare.py` inventory + anchored text + code analysis + environment snapshot + draft result.
2. Agent reads the digest and chunks, writes `plan.json` (materials, parameters, environment differences, tolerances).
3. `rv_run.py` runs each candidate and each one-change ablation in an isolated copy (2 reps, fixed thread/hash-seed
   env), parses metrics, freezes `plan.json` at the first run.
4. Agent writes `compare.json` (comparisons that reference run keys, attributions, conclusion, contract answers).
5. `rv_finalize.py` computes every diff and verdict, verifies quotes and code lines, checks pre-registration, grades
   by rule, writes all deliverables.

Grades: `reproduced` (each published claim matched by at least one eligible candidate), `partially_reproduced`, `not_reproduced`,
`undeterminable` (nothing runnable / nothing comparable). A self-grade more favourable than the rule is overridden.

## Standalone use

Python >= 3.8, stdlib only. Optional: PyMuPDF, pdfplumber or poppler `pdftotext` for PDFs (skipped if absent).
Paths default to `/input`, `/app/work`, `/app/output`; override with `--input` and the env vars `RV_WORK`, `RV_OUT`.
See `examples/minimal/README.md` for a complete run on a synthetic package.

## Limits

- Runs only what the package ships (no network: no cloning repositories, no dataset downloads). Missing original
  code/data is registered, and the conclusion separates "verified on the package" from "paper-level reproduction".
- Metric parsing covers `key: value`, `key = value`, multi `k=v` lines, JSON lines/objects, JSON/CSV output files;
  other formats need `--metrics-file` or a recorded print patch.
- Each tool call is assumed to be limited to 60 s: long runs use `--background` / `--collect`.
- Image-only figures cannot be read (text-only model); values must come from text, tables or run outputs.

## Maintenance

Version 1.9.0 (2026-12). Files: `SKILL.md` (agent procedure), `scripts/` (6 Python files), `templates/` (the two JSON
files the agent writes), `docs/METHOD.md`, `examples/minimal/`. Change the metric parser in `rv_run.py:parse_stdout`,
the grade rule in `rv_finalize.py:rule_grade`, the contract-key mapping in `rv_finalize.py:KEYMAP`.
