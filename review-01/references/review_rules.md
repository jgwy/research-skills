# Review rules: 论文质量审查 (manuscript quality review)

Scope: Whole-manuscript quality, structural completeness, factual consistency and publishability.

## Checklist (fixed for this task; every item ends with a status)

- **ST Structure and completeness** (Sections present and doing their job; abstract mirrors the body; conclusions answer the stated aims.)
  - `ST1` Required sections present and in a usable order (IMRaD or the field's equivalent)
  - `ST2` Abstract matches the body (aims, design, key numbers, conclusions)
  - `ST3` Conclusions answer the aims/questions stated in the introduction
  - `ST4` No hollow key part (methods detailed enough to repeat; limitations stated)
- **FC Factual and numeric consistency** (The manuscript agrees with itself.)
  - `FC1` Numbers agree across abstract, text, tables and captions
  - `FC2` Sample sizes / group counts / percentages are consistent and arithmetically correct
  - `FC3` Terms, abbreviations and definitions are used consistently
- **CS Citation support** (Citations exist, resolve and fit what they are cited for.)
  - `CS1` Every in-text citation resolves to a reference entry and vice versa
  - `CS2` Statements presented as established facts carry a citation
  - `CS3` Cited statements plausibly match the cited work (needs_review when the cited work is not supplied)
- **MD Method design** (The design can answer the question.)
  - `MD1` Controls / comparators appropriate to the question
  - `MD2` Sample and sampling described and adequate for the claims
  - `MD3` Measures / metrics valid for the question
  - `MD4` Replication, randomisation, blinding where the design needs them
- **SR Statistical reporting** (Analyses named, appropriate and fully reported.)
  - `SR1` Tests/models named and suited to the data structure
  - `SR2` Effect sizes with CI or dispersion, exact p values, test statistics
  - `SR3` Multiple comparisons, assumptions and missing data handled
- **AC Argument chain** (Hypothesis -> data -> conclusion holds.)
  - `AC1` Conclusions stay within the data (no extrapolation beyond sample/conditions)
  - `AC2` Causal wording matches the design (association vs causation)
  - `AC3` Alternative explanations and limitations addressed
- **AN Academic norms** (Declarations and permissions.)
  - `AN1` Data (and code) availability statement
  - `AN2` Ethics approval and consent where humans/animals are involved
  - `AN3` Competing interests and funding statements
  - `AN4` Third-party material permissions / reporting guideline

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
