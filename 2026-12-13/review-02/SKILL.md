---
name: methods-statistics-review
description: "Review study design, measurement, sample size and statistical claims against supplied protocols, data and manuscripts. Locate source passages, recompute independent contrasts and distinguish methodological flaws from missing evidence."
---

# Research methods and statistics review

Read the case and the primary manuscript or excerpt first. Use the supplied materials offline. Preserve their exact units, wording, signs and locators. Use the case's requested verdicts, severity scale and output fields.

**For a bounded set of claims with its own answer schema**, read the applicable protocol and data alongside those claims. Use the calculation below where relevant. Write the requested `/app/output/result.json` directly from that record and your reading, with each claim addressed once, decisive evidence, consequence and a precise correction where warranted. Keep supported claims intact. Include the protocol locator, eligible IDs or lines and calculation inputs. Complete the requested scope here. The full checklist and rendered reports below are for a comprehensive review.

For a full manuscript review use the indexing, review and finalization steps below. Use the same statistics record in all findings. For PDFs, `ingest.py` and `show.py` supply paragraph and page references in either workflow.

## Relate the decision to what the data can establish

Distinguish a false statement from an assumption the records cannot test. A reason code for a loss does not establish whether the missing measurements were exchangeable. If an assertion presents an untested mechanism as known, explain exactly which part of the claim is unsupported, state whether the mechanism itself is unresolved, and retain the original assumption in its precise form when suggesting a qualification. A sensitivity scenario describes the stated hypothetical values and is a bound only under explicit bounding assumptions.

## Paired studies with a long-form table

Read the design for the independent unit, intervention order, required measurements in each condition, aggregation, contrast direction, tie policy and prespecified decision rule. Keep each quoted count attached to its actual noun. Separate individual readings, matched technical differences and independent contrasts.

Run one command with the actual column names and protocol values. Replace placeholders and choose the applicable options.
```
python3 /skills/weekly-skill/scripts/stats.py paired-rows TABLE --unit ID --condition COLUMN --before REF --after TARGET --value VALUE --combine mean --required N --label 'protocol locator' --out /app/work/paired.json
```
- `--required N` means exactly N numeric readings per condition, or use `--required A,B` for unequal targets. Apply eligibility to the entire independent unit before any estimate. Use `--available` only if the plan allows partial cells. If the policy is unknown, describe the ambiguity and label any calculation conditional.
- Use `--replicate COLUMN` for within-condition IDs. Use `--repeat COLUMN` instead only when those IDs also identify matched technical contrasts across conditions. Composite independent IDs take comma-separated columns. Omit `--combine` for single readings or choose `median` when prescribed.
- For a paired sign test, append `--sign lower`, `--sign higher` or `--sign two-sided`. Lower favors a negative target-minus-reference difference. Pass the stated rule with `--alpha '<A'` or `--alpha '<=A'` and the stated increment with `--resolution STEP` where applicable. Midpoints round to even unless `--rounding half-up` is chosen. The inclusive binomial tail uses independent nonzero differences. All eligible differences enter the paired median, distinct from subtracting marginal medians.
- For a paired Student interval, use `--level PERCENT` instead of sign options. A fixed-SD count factor and an SE ratio recalculated with a different SD answer different questions. Omit optional sensitivity analyses unless the question needs them.

An incomplete required replicate leaves the full contrast unknown. Preserve its row and exclude the unit from all comparisons. A missing value supplies neither zero nor a direction. If sensitivity is requested, state each hypothetical completion conditionally. A stated decision threshold stands independently of any missing power calculation. Apply this distinction to the report and checklist as well as the main answer.

For noninferiority, read the prespecified outcome direction, contrast definition, margin and CI confidence level or one-sided bound from the protocol. Use --ni-higher M for a lower margin where higher is favorable, or --ni-lower M for an upper margin where lower is favorable. The output tests the relevant endpoint and separately reports whether the interval contains the null. A margin met at the prespecified confidence level can support noninferiority while superiority remains unestablished. Do not use an incompatible confidence level or invert the contrast silently.


## Full review workflow

### Scope

- Use only the files under `/input`. No subagents, no web search, no external APIs (unless the case explicitly
  provides an endpoint). Do not write your own parser or report generator; use the bundled scripts.
- Everything you need is in this file. Do not open the scripts' source, `profile.json` or `examples/`: that
  uses up the run budget. Use the original page if a symbol or a two-column table appears misaligned in the index.
- The budget is a ceiling of 64 requests, 900 seconds and 16,384 tokens per response including reasoning. Save a first batch soon after reading the central methods, results and conclusions. Then complete the requested checks and any missing cross-references. Keep a reserve for final output. End once the evidence and deliverables are complete. Never set a minimum number of criticisms.
- Use the indexed paragraph and page together. The same words can occur in an abstract, main results or supplement. Preserve the sign, decimal point and comparison operator. When a passage appears at several locations, add the distinguishing clause. Give ellipsis-separated excerpts in their original order.
- Quotes are copied character for character from `show.py` output (shortest decisive fragment; join two fragments
  of one paragraph with "..."). Never invent numbers, pages, standards, journal rules or reference metadata.
- Report only what you can show from the text. A checklist item with no problem is a valid result (`pass` with a note saying what you verified and where).

### Determine what inference an interval can support

For each significance, equivalence or noninferiority statement, pair the **specific contrast** and effect scale with the model, population, sidedness, level, multiplicity adjustment and margin. Attach an excerpt for each. Ratios use a null of one; differences usually use zero. Record missing criteria as a reporting gap. Never compare an adjusted interval with an unadjusted p value as though the two tested the same hypothesis. A null-compatible interval can still exclude clinically important effects if genuine margins were prespecified. Equivalence requires both bounds to fit the prespecified region with the confidence level required by the design. Noninferiority is a directional one-bound question; resolve orientation from the manuscript before interpreting.

Run `python3 /skills/weekly-skill/scripts/interval_claim.py LOW HIGH NULL --margins LEFT RIGHT --rounded` for reported equivalence claims; omit margins where absent. The utility uses decimal arithmetic and compares only interval geometry. At the printed boundary request unrounded estimates and method details. Record the numerical output in the finding's reasoning, alongside the manuscript locator and actual procedure. A p value for a difference is insufficient by itself to establish equivalence. A sign change in just one subgroup does not establish an interaction; look for the between-subgroup contrast.

### Steps

1. `python3 /skills/weekly-skill/scripts/ingest.py` - indexes every file (PDF pages via pdftotext with OCR
   fallback, organizer paragraph JSON, text/docx), finds the manuscript, prints sources, problems (missing files,
   pages without text, images that cannot be viewed), the case's own review items and the task instruction.
   If the case lists review items / facets / claims, every one must be answered (step 5, `case_items`).
   If no text can be read, run `finalize.py` (status input_error), state what failed, and stop.
2. `python3 /skills/weekly-skill/scripts/scan.py` - the candidate digest. Candidates are pointers, not findings.
3. Read the manuscript: `show.py --toc`, then `show.py --read` and `show.py --read --from <NEXT id>` until END
   (about 5-8 calls for a full paper; sentences are numbered `[s3]`, cite them as `PID#s3`). Note problems as you
   go. Use `show.py --scan <module>` for full candidate lists, `show.py --grep "<regex>"` to check a number or a
   term everywhere, `show.py --refs` / `--cites N` for the reference list and the sentences citing entry N,
   `show.py --tables` for every table/caption paragraph in one place (use it for the recomputation pass).
4. Write the findings and checks together when feasible. Use numbered batches for longer reviews.
   `finalize.py --template` prints a ready-to-fill `b1` skeleton with every checklist id.
   Use the logged `stats.py` results for identifiable comparisons. Required finding fields:
   check, title, pid, quote, nature, severity, reasoning, revision; the rest are optional (facet follows from check;
   add `"recompute": ["R3"]` when a stats.py record backs the finding). Other top-level keys a batch may carry:
   `"overrides": {"F07": "minor", "F09": {"delete": true}}` (re-rate or drop an earlier finding without rewriting
   its batch) and, in the last batch, `"summary": "<3-5 sentence overall assessment: the main problems and what
   they do to the conclusions>"`.
   ```
   cat > /app/work/findings/b1.json <<'EOF'
   {"findings": [ ... ], "checks": { ... }}
   EOF
   python3 /skills/weekly-skill/scripts/finalize.py
   ```
   Fix every ERROR (usually a non-verbatim quote: re-copy it) and every WARN you agree with (rewrite the batch file).
   To revise a finding, write it again with the same id in a later batch (the later version replaces it).
5. Give every checklist item below a status in a `"checks"` object (any batch file; the last one wins), and, if the
   case listed its own review items, a `"case_items"` object keyed by the item id or number shown by ingest.py.
6. When evidence and requested coverage are complete, run `finalize.py`. Add `--render` for requested HTML and PDF copies. Give a short final reply with status, counts by severity, the three most important
   findings with locators. The deliverables are in `/app/output`: `result.json` (every output_contract key),
   `review_report.md`, `findings.csv`, `checklist.csv`, `review_checks.json`.

## Recomputation tool (`stats.py`, logged; finalize.py puts the log into result.json and the report)

```
S=/skills/weekly-skill/scripts/stats.py
python3 $S t2 M1 SD1 N1 M2 SD2 N2 --label "outcome A" --reported "t=2.21, p=0.034"
python3 $S paired MDIFF SDDIFF N        # paired t from the SD of differences
python3 $S prepost MPRE SDPRE MPOST SDPOST N   # paired t range when only pre/post SDs are given
python3 $S p t T DF | p chi2 X DF | p F F D1 D2 | p z Z   # p implied by a reported statistic
python3 $S chi2 "12 8; 5 15"            # chi2, df, p, expected counts, cells < 5
python3 $S ci EST LO HI [--log]            # geometry alone
python3 $S ci EST LO HI --level P --wald  # two-sided symmetric normal interval
python3 $S ci EST LO HI --level P --df DF # two-sided Student interval with known df
python3 $S holm ALPHA P1 P2 ...            # one complete prespecified family
python3 $S pct K N | sum TOTAL A B C | span 2016-03 2017-09
python3 $S power D N1 N2 [ALPHA] | n D [POWER] [ALPHA]   # prespecified effect sensitivity or prospective planning
```
If a result has consequences for a central finding, run the corresponding command and cite its log id. A verified agreement can anchor a pass. Use prospective power for a prespecified effect to describe sensitivity. Avoid declaring adequacy from observed post-hoc power. Keep experimental units distinct from repeated sensor readings and avoid counting a shared control twice.

Interval inversion is conditional on the authors' actual method. The confidence level can be a percentage or probability. Use the ratio scale only for a reported multiplicative effect. If an interval came from resampling, a profile likelihood, a one-sided bound or an unknown procedure, record geometry only. A pointed claim about multiplicity requires the stated family, raw values and correction. Report the named endpoint that changed interpretation. Recompute only what the paper supplies. Keep unsupported critiques as needs_review and explain the decisive missing input.

## Finding format

```json
{"id": "F01", "facet": "DS", "check": "DS1",
 "title": "Methods and the table caption give different measurement conditions",
 "pid": "<paragraph id>", "quote": "<verbatim sentence fragment>",
 "evidence": [{"pid": "<other paragraph id>", "quote": "<verbatim>", "role": "conflicting value"}],
 "nature": "inconsistency", "severity": "minor",
 "severity_basis": "both groups were measured the same way, so the comparison stands; fixable by correcting one place",
 "reasoning": "methods give condition X for the measurement; the table caption gives condition Y for the same values",
 "revision": "State the condition actually used in both places, e.g. change the caption to 'measured under condition X'.",
 "confidence": "high", "absent_terms": [], "searched": "", "author_acknowledged": ""}
```
- `nature`: factual_error (contradicted by the paper's own data or the supplied source) | inconsistency (two places
  disagree) | insufficient_evidence (claim stronger than its evidence) | method_flaw (design/analysis cannot answer
  the question as done) | reporting_gap (may be fine, but a required item is not reported) | norm_issue (academic
  norm / compliance) | suggestion (advisory, nothing wrong).
- `severity`: critical (invalidates or reverses a main conclusion, or a serious integrity/ethics breach) | major
  (weakens a main conclusion, its reproducibility or compliance; fixable with added analysis/data/statements or
  narrowed claims) | minor (local reporting/consistency/clarity; conclusions unchanged) | suggestion (optional).
  Severity follows the effect on the main conclusions, not how sure or how striking the error is: a wording slip,
  label error, wrong cross-reference or a typo-level number that does not change a conclusion is **minor** even
  when it is certain; if your own severity_basis says the conclusion is unaffected or hedged, it is not major.
  Reserve critical for a central inference that fails. The finalizer warns
  above 6 majors; then re-rate with `"overrides"` in your next batch.
- A "missing X" finding: put the regexes you searched in `absent_terms` (finalize.py greps them and warns if X is
  actually present) and quote the paragraph where X should have been (e.g. the statistical-analysis paragraph).
- `confidence: low` or anything you cannot settle from the material -> it is listed as needs_review, not as an error.
- Language: write `title`, `reasoning`, `severity_basis`, `revision` and check notes in the language of the case's
  task instruction (a Chinese instruction -> Chinese text); quotes stay verbatim in the manuscript's language.
- `revision` must be executable: what to add, which sentence to change and the replacement wording, or which claim
  to narrow. Never "clarify", "improve" or "add more detail" alone.

## False-positive control (each of these is a reviewer error)

- Not defects: field conventions, journal-format differences, deliberate design choices the authors justify,
  explicitly hypothetical statements, views attributed to other authors, limitations the authors already state
  (then at most a lower-severity point that quotes the acknowledgement in `author_acknowledged`).
- Before reporting an inconsistency, check that both places refer to the same quantity, group, time point and unit
  (`show.py --grep` the number). Before reporting "not reported", grep synonyms and the end matter.
- One finding per distinct problem: merge repeats of one problem (and the same root cause seen in two places,
  e.g. one undeclared software version behind two analyses; missing CI + missing test details) into one finding with extra `evidence`.
- No boilerplate gaps: before "CI / df / assumptions / missing data / declaration not reported", check figure and
  table captions, supplementary-file mentions and end matter. If the supplied material visibly lacks end matter
  (organizer paragraph JSON that stops after the discussion), a missing declaration is a `needs_review` check, not a
  finding. Figure images are not visible: never report what a figure lacks; judge only captions and text.
- Hunt the checkable errors first: recompute sums (enrolled - excluded = analysed), k/n
  percentages, group counts against the stated n, date spans against stated durations, estimates against their CI,
  t/F against p, the same quantity in abstract vs results vs tables vs discussion (scan `NUMBERS` and `ARITH`).
- Reference-list formatting (punctuation, missing pages, volume/issue typos) is low value: at most one aggregated
  finding with 2-3 examples, and at most two calls spent on it, unless the case asks for a reference audit.
- After b1, do a recomputation pass: for every results table and every
  test statistic, recompute with `stats.py` (one bash call can run 5-10 recomputations), cite the record ids in
  `recompute` and put reported vs recomputed in `reasoning`. Then a
  cross-section pass: every number, n, group label, time point and date that appears twice.
- `pass` needs positive evidence: the note names the paragraph that shows the item is done properly. If you
  found a related problem, or the item is done but incompletely (only some outcomes checked, a test named
  without its software or version, a definition given for one group but not the other), it is `issue` or
  `needs_review`, never `pass`. An item whose checklist row lists a finding cannot be `pass`.
- Keep each finding compact (reasoning and revision 1-3 sentences each): short findings compose fast, and the
  time saved buys more real findings.
- `pass` only after a specific check (say what and where). Several outcomes or subgroups tested without
  correction is not a pass for multiplicity.
- Report the smallest set of distinct, substantiated findings. Preserve specific evidence for a pass.

## Task focus: 研究方法与统计审查

- Work the five facets in order: design -> variables -> statistical methods -> sample size -> results reporting,
  then the quick OT pass. Read Methods and Statistical analysis paragraphs fully and every Results table.
- Always separate method_flaw ("the analysis as done cannot support the claim", e.g. independent-samples test on
  paired data, a test whose assumptions the data plainly violate) from reporting_gap ("may be fine, but the
  item is not reported", e.g. no power calculation, no CI). Missing reporting is normally minor or major, rarely
  critical; a flaw that undermines a main result is major or critical.
- Recompute what you can from the text (k/n percentages, totals, group sizes adding up, CI symmetric around an
  estimate, df vs n) and show the arithmetic in `reasoning`.
- An acceptable practice in the field (e.g. descriptive statistics only in a pilot, non-parametric test with small
  n) is not a defect: record it as pass with a note.

## Checklist for this task (ids for `"check"` and `"checks"`)

- **DS Study design** (Design matches the research question; bias controlled.)
  - `DS1` Design type matches the research question
  - `DS2` Control/comparator and group allocation
  - `DS3` Blinding and bias control (selection, measurement, confounding)
  - `DS4` Primary outcome / hypothesis stated in advance
- **VA Variable definitions** (Exposures, outcomes, covariates defined and coded consistently.)
  - `VA1` Exposure, outcome and covariates defined with measurement method
  - `VA2` Cut-points, units and coding justified and consistent
  - `VA3` Missing-data handling stated
  - `VA4` Variable type matches the statistical model
- **SM Statistical methods** (Tests fit the data and the questions.)
  - `SM1` Test/model matches data structure, distribution and independence
  - `SM2` Multiple comparisons handled
  - `SM3` Repeated measures / clustering / interaction handled
  - `SM4` Assumption checks or sensitivity analyses reported; software stated
- **SS Sample size and power** (Sample size justified; attrition accounted for.)
  - `SS1` A priori sample size with effect size source, alpha and power
  - `SS2` Actual vs planned sample, exclusions and attrition reported
- **RR Results reporting** (Numbers complete and consistent.)
  - `RR1` Effect sizes with confidence intervals
  - `RR2` Exact p values with test statistics / degrees of freedom
  - `RR3` Tables/figures agree with the text and the abstract
  - `RR4` Reporting guideline items for the design (CONSORT/STROBE/ARRIVE/...)
- **OT Other required categories** (Quick pass over the remaining categories.)
  - `OT1` Methods borrowed from others are cited (citation support)
  - `OT2` Conclusions do not exceed what the statistics show (significance vs importance, causal wording)
  - `OT3` Ethics / registration / data availability relevant to the design

`"checks"` format: `{"DS1": {"status": "pass", "note": "what was verified", "loc": "<pid#s>"}, "DS2": {"status":
"issue"}}` with status pass | issue | needs_review | not_applicable | not_checked. An item named by a finding's
`"check"` is set to issue automatically; every other item needs an explicit status, otherwise it is reported as
not_checked and the result stays partial.

## Exceptions

- Unreadable pages / scanned PDF: ingest.py OCRs pages without a text layer (bounded); list remaining unreadable
  pages as limits and do not review what you could not read. Figures: judged from captions/text only (say so).
- Missing reference list or cited sources not supplied: citation-support items become needs_review with the reason.
- Very long manuscripts: read abstract, methods, results, discussion, conclusion and end matter first; record any
  section you did not read in a needs_review check note.
- Conflict between data and conclusion: report it with both quotes; do not decide which is right if the material
  does not say.

Method details, checklist rationale and the severity anchors: `references/review_rules.md`. Usage and the worked
example (marked EXAMPLE): `README.md`, `examples/`.
