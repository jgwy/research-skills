---
name: repro-verify
description: "Required for every 论文复现与方法验证 (paper reproduction and method verification) case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Runs the package's candidate methods in a recorded environment, freezes tolerances before running, builds a sourced parameter table, compares metrics by script, confirms each discrepancy with an ablation run, registers missing materials, writes result.json + report."
---

# Paper reproduction and method verification (repro-verify 1.8.3)

**Start here.** Read this whole file before any other tool call on the case, then follow the steps in order with the
bundled scripts. Do not read the scripts' source; this page says everything you need.

What this adds over doing it by hand: the candidates are actually run (twice, isolated copies, fixed environment) and
every number in the comparison is taken from the run record by script, never re-typed; tolerances are frozen before
the first run (`plan.preregistered.json`), so a verdict cannot be tuned after seeing the result; every parameter has
its origin class (paper explicit / case given / code default / inferred from code / self set) and a verified quote
or code line; every "result does not match" becomes an attribution with a category, evidence and an ablation run
that shows the cause; missing original code/data/licences are registered, not silently skipped; `rerun.sh` lets
anyone repeat every run.

SKILL_DIR = `/skills/weekly-skill`. Never write inside it. Work in `/app/work`, deliverables in `/app/output`.
**Do not use subagents/tasks, web search/fetch, `pip install`, `git clone` or downloads** (no network: a missing
package or dataset is a finding to record, not something to fetch; the package is the only source).
Every tool call must finish in < 60 s. Target: 16-30 model requests, <= 600 s wall.

## Steps

1. **Prepare (1 call):** `python3 /skills/weekly-skill/scripts/rv_prepare.py`
   Inventories `/input` (sha256, kind; unpacks archives), extracts anchored text (PDF `file#p<page>.<block>`,
   text/code `file#L<line>`), analyses code (constants, defaults, argparse, seeds, dtypes, imports, data reads),
   snapshots the environment (python, OS, CPU, package versions, missing imports), lists runnable candidates and
   cue lines (reported values, parameters, tolerances, availability/licence/version statements), and writes a draft
   `/app/output/result.json` (status partial) so a cut-off run still leaves an answer.
2. **Read:** `cat /app/work/digest.md` (and `digest_2.md`, ... if it says so), then every
   `/app/work/chunks/chunk_NN.md`, two per call (documents first, then the code). Read the candidates' code fully:
   differences between them (step size, precision, defaults, preprocessing, seeds, folds, formulas) are the usual
   causes. Do not re-read files you have read.
3. **Plan before running: TWO short writes** (a long write is slow; keep each under
   ~3000 tokens). Shapes in `/skills/weekly-skill/templates/plan.template.json` (read it once). Terse fields: `note`,
   `conflict`, `impact`, `basis` <= 15 words; quotes 6-20 words; no prose paragraphs.
   **3a. `/app/work/plan.json`** (scope, materials, parameters, environment differences):
   - `scope`: one sentence: which claim/metric is verified with which package material, and what is NOT done
     (e.g. organiser's synthetic test, not the authors' code / physical experiment / full benchmark).
   - `materials`: one row per item the paper, task or package mentions or needs: paper text, supplement/appendix,
     each candidate script, data files, original repository, original dataset (e.g. a public benchmark), evaluation
     script/metric definition, dependency versions, hardware, seeds, licence, and model quantities the paper lumps together or never states
     (status missing, note what they are folded into). `status` found / missing /
     needs_request / partial / not_applicable, with `source` anchor and `note`.
   - `parameters`: every parameter that can change the compared numbers: `paper_value` (+`source`, verbatim
     `quote`), `code_values` per candidate (`value @ file#Lnn`), `used_value`, `origin`, `conflict` (text vs appendix
     vs code default). Text and appendix disagree -> record both, say which you used and why.
   - `environment_differences`: paper-stated versions/hardware vs the snapshot (`impact`: tested or not).
   **3b. `/app/work/tolerances.json`** (a list; the next response): one per compared metric: `metric`, `rel` and/or
   `abs`, `origin` (case_given > paper > self_set), `basis`, the paper `reference` {value, source, quote} and the
   printed metric `key` (unknown before the first run? add `key` after it: only rel/abs are frozen). finalize builds
   every paper-vs-run row from these. **Conditions:** when the paper reports the same printed
   metric under different conditions (with vs without a step, method 1 vs method 2), write one tolerance per
   condition and give each `"runs"`: the shipped candidate that implements that condition (its `A_*` ablations
   follow by name). An ablation that moves a candidate into the other condition (e.g. `A_alt`) is listed by its
   own name in that condition's `runs`. finalize FAILS when two tolerances share a key with different paper values
   and no `runs`. `keys` maps a run to a differently named key. The case's own tolerance always wins; self-set: say why (shown digits,
   stochastic error). `rv_run.py` freezes plan + tolerances at the first run, so write both before running.
4. **Run (1 call each):** each candidate as shipped first, then one ablation per suspected cause:
   `python3 /skills/weekly-skill/scripts/rv_run.py --name A --cmd "python3 solver_a.py"`
   `python3 /skills/weekly-skill/scripts/rv_run.py --name B_w15 --cmd "python3 solver_b.py" --patch "solver_b.py::OMEGA = 1.0=>OMEGA = 1.5" --note "paper omega"`
   Options: `--cwd SUBDIR` (relative to the package root; every run happens in its own copy of /input), `--env KEY=VAL`, command-line args in `--cmd`, `--metrics-file out.json` (JSON/CSV
   outputs are parsed automatically when written), `--reps 2` (default; run-to-run variation is measured),
   `--timeout 25`. Longer than ~50 s: `--background --timeout 600 --reps 1`, then `rv_run.py --collect NAME`.
   It prints the parsed metric keys: use those exact keys later. Several edits in one run: repeat `--patch` once
   per edit. A run that prints "not seeded/deterministic" must not be described as seeded. Change ONE thing per ablation (one cause per
   run) unless you are testing the combined fix; name each ablation after the value it actually sets; keep the total to <= 8 runs.
   A failed run prints a DIAGNOSIS (missing package, missing file, timeout, network). Record it; never invent its
   output. A missing package with no network is an environment finding: you may run an ablation that removes only an
   unused import or substitutes a stdlib equivalent, recorded as an implementation patch and labelled as such.
   Never edit files under /input; patches apply to the run copy only.
5. **Compare:** first `python3 /skills/weekly-skill/scripts/rv_finalize.py --table` (1 call): it prints the auto
   rows T1, T2, ... (each run vs the paper value, with diff and verdict). Then write `/app/work/compare.json` once,
   shape in `templates/compare.template.json`:
   - `comparisons`: ONLY what the T rows do not cover: `run_vs_run` between candidates, derived quantities,
     metrics without a plan reference (reference = paper value with `source` + verbatim `quote`, or `{"run",
     "key"}`; candidate = `{"run", "key"}`). `tolerance` = the metric name from plan.json. Never type a run's number; reference it. A derived
     quantity (ratio, reduction factor, difference) is a formula over run values, no extra script needed:
     `{"formula": "a / b", "inputs": {"a": {"run": "B", "key": "iterations"}, "b": {"run": "A", "key": "iterations"}}}`.
   - `attributions`: one per outside-tolerance comparison group: `category` in parameter, implementation,
     environment, data, paper_underspecified, paper_inconsistency, randomness, numerical_precision,
     evaluation_protocol, unknown; `cause`; `evidence` (file#Lnn code line or paper quote, verbatim);
     `test_comparison` (the ablation row, T or C id, that isolates this cause; always give one when a run
     tested it). `confidence` is set by finalize from the records, not by you: confirmed (the ablation moves the
     value and closes the gap; a failed-run record shows an environment/data cause; two verified paper quotes
     disagree), confirmed_partial (a measurable move that does not close the gap alone), likely (tested but no
     isolating effect, or quote evidence only), hypothesis (no verified evidence).
   - `conclusion`: `grade` reproduced / partially_reproduced / not_reproduced / undeterminable (the rule is per
     paper claim: a claim is reproduced when an as-shipped candidate of its condition lands within tolerance; all
     claims = reproduced, some = partially, none = not. A candidate that misses a claim another candidate reproduces
     is reported per candidate with its attribution, it does not lower the grade. Write the rule grade; finalize
     enforces it), `summary` (which
     candidate matches which reported value, under which conditions; in the instruction's language), `paper_level` (what the package cannot show:
     original code/data absent, physical experiment not repeatable).
   - `unresolved`: what stays open and where a human takes over.
   - `contract`: a text answer for EVERY output_contract key listed in the digest, in the instruction's language,
     2-6 sentences each, citing anchors and C/D ids. finalize attaches the matching table under each key.
   **Size and time (a 7-8k-token write can take minutes of the 900 s).** Keep plan.json,
   tolerances.json and compare.json each under ~3000 tokens: <= 10 comparisons, <= 5 attributions, `cause` <= 2 sentences, each
   contract answer 2-5 sentences. Think briefly (a few lines listing what goes in), then write the file directly;
   never draft the file in your reasoning first. Every script prints a case clock: past 600 s, go straight to
   compare.json and finalize.
6. **Finalize (1 call):** `python3 /skills/weekly-skill/scripts/rv_finalize.py`
   Computes diffs and verdicts, checks quotes/code lines at their anchors (repairs an anchor when the quote is
   elsewhere in the same file), checks tolerances against the frozen plan, downgrades unconfirmed attributions,
   grades by rule (a more favourable self-grade is overridden), and writes `result.json` (opens with a `headline`: grade, reproduced / not reproduced ids, key numbers, main causes), `report.md` (opens with a key-results table),
   `parameters.csv`, `comparison.csv`, `attribution.csv`, `materials_checklist.csv`, `env_snapshot.json`,
   `rerun.sh`, `checks.json`. Fix printed FAILED/MISSING lines with a small edit and rerun (at most 2 loops). On
   `DONE`, stop with a 3-line summary: do not re-read the outputs, test rerun.sh or add runs after DONE. Past
   ~600 s elapsed, skip optional fixes and finish.

## Rules that decide correctness

- **Language:** every prose field you write (`scope`, `note`, `conflict`, `impact`, `cause`, `summary`,
  `paper_level`, `unresolved`, `contract`) is in the language of the case instruction (Chinese instruction ->
  Chinese prose); quotes stay verbatim in the source language; ids, keys and metric names stay as they are.
  report.md is assembled from these fields, so its language follows them.
- Facts come only from /input. Quotes are verbatim (copy from the chunk text); a value you derive (ratio, mean,
  order) is labelled as derived and its inputs cited.
- Compare like with like: same metric definition, same split/fold, same step size, same sample size, same units.
  If the paper's metric definition differs from what the code prints, say so (`evaluation_protocol`).
- Noise vs method: a gap within the measured run-to-run variation, or within the stated stochastic error (e.g. 2-3
  standard errors), is numerical noise; a gap that a one-parameter ablation closes is a method/parameter difference.
- A candidate that matches does not prove the paper; a candidate that fails is not the paper's fault until the
  ablation shows the cause. Keep "the organiser's candidate" and "the authors' original code" apart.
- **An ablation restores a stated setting, never fits the target:** each patch sets a value or behaviour that the
  paper, appendix, case or the other candidate states (step size, precision, seed, preprocessing, denominator
  definition). Never scale or shift a result to hit the paper number (e.g. `* 0.8` on a residual): that shows only
  the size of the gap, which is an `effect` row, not a reproduction. finalize warns on such patches.
- **Test a cause on the right candidate:** an ablation of a paper statement (e.g. the appendix value of a
  parameter) is run on the candidate that otherwise follows the paper's method, so only that one statement
  changes; running it on a candidate with other known deviations tests nothing about the statement.
- **Fair framing of a paper-vs-code gap:** when the shipped code cannot reach the reported number, show the
  arithmetic; say "the paper is inconsistent" only when two of its statements disagree (quote both).
- **Equal-cost accounting:** factors (speed-up, error ratio) are stated at equal cost (same
  number of function evaluations, samples or steps); if another accounting is also plausible, give both and name
  which one matches the paper's number.
- Every comparison must test something: same quantity on both sides; never compare a derived difference with a
  raw metric. An effect size you only want to report (e.g. "the preconditioner saves 12 iterations", a ratio between
  two runs) is a row with `"type": "effect"` and only `candidate` (usually a `formula`): it is shown with its value
  and no verdict (never a value against itself, never two
  different quantities); for a stochastic estimate set the tolerance from its stated or measured standard error
  (e.g. 3 SE), not a loose percentage that any value passes.
- One independent check when cheap (< 1 min): a seed sweep (`--cmd "for s in 1 2 3 4 5; do python3 x.py --seed $s; done"`
  or a patch), or an analytic / quadrature / closed-form value via `--cmd "python3 -c '...'"`. It is a recorded run
  like any other and separates noise from a method difference.
- Confidence (confirmed / likely / hypothesis) is set by finalize from the ablation results; in `contract` and
  `summary` text cite D ids instead of writing confidence words, and cite only C/D ids that exist (finalize
  fails on dangling ids).
- Parameter origin: `paper_explicit` (stated in text/table), `case_given` (case.json), `code_default` (value in a
  candidate's code), `inferred_from_code`, `self_set` (your choice, with reason), `not_reported`.
- Missing is a result: an unreported version, seed, licence, dataset version or hardware is registered as such,
  never filled with a guess.

## Exceptions

| situation | what to do |
|---|---|
| no runnable code in the package | materials + parameter table + paper-internal checks (arithmetic, text vs table); grade `undeterminable`; say what is needed |
| missing dependency / no network | DIAGNOSIS line -> material `missing`, attribution `environment`; optional clearly labelled substitute ablation |
| run > 50 s | `--background` + `--collect`; or a reduced size run labelled as reduced (state the change) |
| data needs request / benchmark not in package | material `needs_request`/`missing`; verify on the shipped synthetic data only and say so |
| text vs appendix vs code conflict | parameter `conflict`; run both values if cheap; attribution `paper_inconsistency` |
| nondeterministic candidate (no seed) | reps show variation; compare against stated error bars, attribution `randomness` |
| metric printed in an unparsed format | `--metrics-file`, or make the run print `key: value` via a recorded patch |
| encrypted / unreadable PDF, empty package | status partial with the reason; no invented content |

## Files

- `scripts/rv_prepare.py`, `scripts/rv_run.py`, `scripts/rv_finalize.py`, `scripts/rv_common.py` (stdlib; PyMuPDF /
  pdfplumber / pdftotext used when present, otherwise skipped)
- `templates/plan.template.json`, `templates/compare.template.json`: the two files you write
- `README.md`: overview, standalone use, outputs, limits; `docs/METHOD.md`: method details and design choices
- `examples/minimal/`: a synthetic two-candidate package and how to run the pipeline on it (illustrative only)

## Source-linked exports

The verifier withholds a comparison when a quoted operand is absent or its stated number disagrees with that quote. Resolve the reported source or derive the value from separately anchored operands, then finalize again.
