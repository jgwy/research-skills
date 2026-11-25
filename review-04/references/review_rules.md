# Review rules: 论文逻辑与论证审查 (manuscript logic and argument review)

Scope: Claims, evidence, reasoning chains and section coherence.

## Checklist (fixed for this task; every item ends with a status)

- **CL Claim extraction** (The core claims with their qualifiers.)
  - `CL1` Core claims listed from abstract, introduction, results, discussion and conclusion
  - `CL2` Author claims separated from cited views and hypotheticals
- **EV Evidence support** (Each claim has evidence of matching strength.)
  - `EV1` Each core claim has evidence from this study or a cited work
  - `EV2` Wording strength matches the evidence (no overclaim, hedges kept)
  - `EV3` Cited support plausibly matches (needs_review when the cited work is not supplied)
- **RC Reasoning chain** (Premises to conclusion without gaps.)
  - `RC1` No jumps or unstated assumptions between result and conclusion
  - `RC2` Alternative explanations considered
  - `RC3` Correlation not presented as causation
  - `RC4` No circular reasoning or generalisation beyond the sample/conditions
- **SC Section coherence** (Sections agree and deliver.)
  - `SC1` Aims/questions from the introduction are delivered in methods and results
  - `SC2` Abstract conclusions match the body
  - `SC3` Methods and results use the same definitions, groups and measures
  - `SC4` Figures/tables match the text that describes them
- **OT Other required categories** (Quick pass over the remaining categories.)
  - `OT1` Numbers that carry a claim are consistent (fact check)
  - `OT2` Statistics behind key claims are reported (statistical reporting)
  - `OT3` Declarations that bear on the claims (data availability, competing interests)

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
