# Bilingual terminology review

Open [the offline group review](example/versioned-mode/review.html) to inspect a maintained two-sense entry for *mode* using five anchored source records from the Python 3.7 and 3.13 English and Chinese references. The statistical term and file parameter share a spelling but have distinct stable IDs. The edition records the changed tie rule, a relocated quotation and the unresolved streaming-estimator request. The source excerpts, original intake, editorial decisions and [release record](example/versioned-mode/release.json) support reuse. The workflow runs offline. The worksheet is an editor-prepared example; its compilation does not record a model or independent human evaluation.

Reproduce the example from the skill folder:

    python3 -B scripts/scan.py example/versioned-mode/input.json --work work
    python3 -B scripts/build.py example/versioned-mode/input.json example/versioned-mode/decisions.json release --model offline-editorial-worksheet

The three descriptive-statistics examples below retain their original inputs and worksheets. Their first automatic artifacts are consolidated in [the original snapshot](example/first-automatic-outputs.json). New runs write separate snapshots under raw/. The matched model comparison reported below concerns the December 4 predecessor. The December 12 changes have been measured on the offline compiler and scanner.

A Skill for building (`build`), auditing (`audit`) and maintaining (`maintain`) a bilingual terminology library from
offline literature excerpts. Every collected term carries its Chinese and English forms, a short meaning, a usage
boundary, aliases attested in the materials, and evidence records (verbatim quote + locator + source/work ID).
Unsupported candidates go to a pending table with the missing piece named. Old IDs are kept, merges leave
redirects, and every change records before/after values.

**Type: general-purpose (通用型).** The workflow is domain-independent. Verified on:
- Descriptive statistics for scientific reports: the accumulated table in `example/results/` (real public sources:
  the English and Simplified Chinese Python 3.13 `statistics` reference and the NIST/SEMATECH e-Handbook, section
  1.3.5.1).
- The structure of the organisers' materials-science reference suite (gas adsorption and pore-structure
  characterisation; audit / build / maintain cases with `input.json`, `sources.json`, source cards, old table, old
  evidence and change requests): measured on synthetic look-alike cases, see "Matched baseline" below.

## How it runs

```sh
python3 scripts/scan.py path/to/input.json --work WORK          # one read of everything; writes WORK/worksheet.template.json
# the agent writes its decisions to WORK/ws-1.json (old IDs / topics) and WORK/ws-2.json (new rows, request answers, summary)
python3 scripts/build.py path/to/input.json WORK/ws-1.json,WORK/ws-2.json OUT --model MODEL_ID
# fix printed CHECKS with WORK/ws-3.json (only corrected rows) and build again
```

Python 3.8+ standard library only; no network. `SKILL.md` is the agent-facing procedure.

What the scripts do deterministically:
- `scan.py`: resolves input paths (falls back to a file-name search), prints every source with work ID, language,
  reading scope, access status and verbatim excerpts, the source cards, same-work groups (one paper reached through
  two entries), the old table, a verbatim check of each old evidence quote (`verbatim`, `verbatim_elsewhere`,
  `not_in_materials`, `no_literature_source`), duplicate candidates and change requests.
- `build.py`: checks every quote against the excerpts, demotes collected rows without verified evidence or without
  definition/boundary, flags aliases that never occur in the materials, empty reasons, unaccounted old IDs and
  unanswered requests; files unverified old evidence under `rejected_evidence_ids`; writes `terms.json`,
  `pending.json`, `sources.json` (with work groups and cited excerpts), `evidence.json`, `changes.json`
  (before/after, merges with redirects, retired old evidence, request answers), `run-log.json`, `summary.md`
  (including the per-ID issue list of an audited table), `terms.csv` and `raw/` (merged worksheet + first
  automatic output, kept when a later build overwrites the main files).

## Replay the shipped example

```sh
for c in C01 C02 C03; do
  python3 -B scripts/build.py example/$c/input.json example/results/$c/raw/worksheet.json replay/$c --model none
done
```
`example/results/` is the archived output. Its decision worksheets come from the previous release of this Skill and
were re-compiled with the current `build.py` (no model call in the compilation; the C03 request answers were written
by the maintainer from that worksheet, see its run-log). C01 audits a constructed eight-row intake table, C02 builds
six terms from the frozen excerpts, C03 applies four change requests (duplicate merge, sampling-frame fix, one
addition, one request left pending for lack of a passage).

## Matched baseline (measured)

Same runner for both arms: the DeepSeek Harness 0.1.1-rc.2 headless profile with `deepseek-v4.1-flash-1017`,
64 requests / 900 s / 16k tokens per response, offline. Arm A = no Skill, arm B = this Skill; the case files were
identical. Four synthetic cases shaped like the reference suite (audit of a 7-row table, build from 6 topics,
maintenance with 6 change requests, and a held-out build case in another sub-field); two runs per arm and case.
Each output was scored on a 50-point sheet derived from R01-R04, R12 and R13 (completion, correctness against a
pre-written key, field completeness, verbatim-quote verifiability, stability and exception handling).

| case | A: mean score / wall s / requests | Skill: mean score / wall s / requests |
|---|---|---|
| audit (7-row table) | 44.0 / 708 / 17.5 | 48.5 / 448 / 17.5 |
| build (6 topics) | 43.0 / 616 / 24.0 | 47.5 / 667 / 18.0 |
| maintain (6 requests) | 45.0 / 619 / 21.0 | 48.0 / 570 / 15.0 |
| held-out build | 45.5 / 271 / 14.0 | 48.5 / 167 / 13.0 |

Observed differences: without the Skill the agent invented aliases that occur nowhere in the materials, collected a
term with one-language evidence, once kept a lab slide as evidence for a collected row, and once used 899 of 900 s.
Limits: synthetic cases, two runs per cell, one scorer; the per-case gaps (3-4.5 points of 50) are small and a
single draw would not show them. The synthetic cases are not shipped (they are evaluation data).

## Limits

- Offline only: the Skill organises and checks supplied materials; it does not claim web retrieval.
- `collected` means accepted by the compiler of the table; `review_status` stays `not_reviewed` until a human
  reviewer signs off. A schema-valid file is not an academic verification.
- Concept decisions (pairing, merging, boundaries) are made by the agent; the scripts verify links, quotes, IDs
  and completeness, not scientific truth.
