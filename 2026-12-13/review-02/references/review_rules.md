# Review rules: 研究方法与统计审查 (research methods and statistics review)

Scope: Research design, variable definitions, statistical methods, sample size and results reporting.

## Checklist (fixed for this task; every item ends with a status)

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

Status values: `pass` (verified, note says what and where), `issue` (at least one finding), `needs_review` (cannot
be settled from the material; say why), `not_applicable` (does not apply to this design or material; say why),
`not_checked` (not reached; keeps the result partial).

## Finding nature (what kind of problem)

| nature | use when | not when |
|---|---|---|
| factual_error | the paper's own data/tables or the supplied source contradict the statement | the two places describe different groups, times or units |
| inconsistency | two places in the material disagree on the same quantity/term | a rounding difference within stated precision |
| insufficient_evidence | the wording is stronger than the evidence (causal from association, general from one setting, uncited 'established' fact, citation that does not cover the statement) | the authors hedge appropriately |
| method_flaw | the design/analysis as done cannot answer the question | the method is acceptable but under-reported (use reporting_gap) |
| reporting_gap | an item needed to assess or repeat the work is not reported | the item is present elsewhere (grep first) |
| norm_issue | declarations, ethics, consent, licences, privacy, citation format, authorship | a journal-style preference |
| suggestion | optional improvement | anything that is actually wrong |

## Severity anchors

- **critical**: invalidates or reverses a main conclusion, or a serious integrity/ethics breach (e.g. identifiable
  patient data published; human research with no approval at all; headline number contradicted by its own table).
- **major**: weakens a main conclusion, its reproducibility or its compliance, and needs added analysis, data,
  statements or a narrowed claim (e.g. a main conclusion that rests on an analysis the methods do not describe;
  a key result that cannot be reproduced from what is reported).
- **minor**: local reporting, consistency or clarity problem; conclusions unchanged (e.g. exact p missing for a
  secondary outcome; abbreviation defined twice; one reference entry missing a year).
- **suggestion**: optional, nothing wrong.
Severity basis to state: does it affect a main conclusion; is it fixable by rewording or does it need new work;
does it affect reproducibility or compliance.

## False-positive control

1. Same quantity? Same group, time point, unit, denominator before calling two numbers inconsistent.
2. Present elsewhere? Grep synonyms and the end matter before "not reported" (`absent_terms`).
3. Whose statement? Cited views, hypotheticals and deliberate controls are not author contradictions.
4. Field convention or author choice? Not a defect unless it changes a conclusion.
5. Already acknowledged? Lower the severity and quote it in `author_acknowledged`.
6. Can the material settle it? If not, `confidence: low` -> needs_review, never a confident error.

## Boundaries

- Judged only from the supplied material; cited papers that were not supplied are not read, so citation-support judgements about them rely on the reference entry and the citing sentence and are marked needs_review.
- Figures are images the model cannot view; figure content is judged from captions and text only.
- Retraction/correction status and journal policies are not looked up online; only what the material states is used.
- Out of scope: language polishing, translation, plagiarism/similarity checking, typesetting, re-analysis of raw data.
