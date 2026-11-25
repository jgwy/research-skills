# Review rules: 学术规范与合规检查 (academic integrity and compliance check)

Scope: Academic integrity, citation norms, privacy, copyright, ethics and submission requirements.

## Checklist (fixed for this task; every item ends with a status)

- **IN Academic integrity** (Declarations and authorship.)
  - `IN1` Competing interests statement present and specific
  - `IN2` Funding statement present and consistent with acknowledgements/role of funder
  - `IN3` Author contributions / authorship statement
  - `IN4` Duplicate publication or data/text/image reuse signals visible in the material
- **CN Citation norms** (References real, resolvable, consistently formatted.)
  - `CN1` In-text citations and reference list correspond
  - `CN2` Reference metadata complete and format consistent
  - `CN3` Statements attributed to the right source (no misattribution / secondary citing)
- **PD Privacy and data** (Personal data and data access.)
  - `PD1` No identifiable personal information (names, initials, exact dates, IDs, locations, faces)
  - `PD2` Data availability statement and stated access restrictions
  - `PD3` Use of restricted / unpublished / third-party data is authorised
- **CP Copyright and licences** (Third-party material.)
  - `CP1` Reproduced/adapted figures, tables or images credited with permission/licence
  - `CP2` Software, code and datasets cited with version/licence
- **ET Research ethics** (Human/animal research oversight.)
  - `ET1` Ethics approval with committee name and approval number (if humans/animals)
  - `ET2` Informed consent (or a justified waiver), including guardians for minors
  - `ET3` Trial registration for clinical trials
  - `ET4` Risk/benefit and vulnerable-group statements consistent with the actual design
- **SB Submission requirements** (Target-journal and reporting guidelines.)
  - `SB1` Target journal/conference guideline items mapped to the manuscript (not_applicable if none supplied)
  - `SB2` Reporting guideline for the design followed or cited (CONSORT/STROBE/PRISMA/ARRIVE/...)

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
