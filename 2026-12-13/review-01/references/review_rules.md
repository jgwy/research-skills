# Review rules: 引用与事实核验 (citation and fact verification)

Scope: Whether citations support the statements they are attached to, whether factual statements are sourced reliably, and whether every conclusion can be traced to a located piece of evidence.

## Checklist (fixed for this task; every item ends with a status)

- **CS Citation support** (Does the cited work support the sentence it is attached to?)
  - `CS1` Key citing sentences judged: supported / partially_supported / not_supported / undeterminable
  - `CS2` Statements that overreach the cited scope (population, design, magnitude, certainty)
  - `CS3` Secondary citations, or own-result statements resting on someone else's citation
- **CM Citation mapping and metadata** (Markers resolve; entries are complete and consistent.)
  - `CM1` Every in-text marker resolves to a reference entry
  - `CM2` Reference entries that are never cited
  - `CM3` Entry metadata complete and consistent (authors, year, title, journal, volume/pages, DOI)
  - `CM4` One consistent citation style in text and list
- **SR Source reliability and version** (Is the source of each fact citable and current?)
  - `SR1` Preprints, in-press, unpublished data or personal communications used as support
  - `SR2` Retraction / correction / version notes visible in the material
  - `SR3` Factual statements with no source at all ('it is well known...')
- **EL Evidence location** (Can every reported fact be found?)
  - `EL1` Each abstract/conclusion fact traceable to a result, table or figure location
  - `EL2` Figures/tables referred to in the text exist and say what the text says
- **NC Numeric and statistical consistency** (Numbers agree with each other.)
  - `NC1` Numbers agree across abstract, text, tables and captions
  - `NC2` Sample sizes and percentages arithmetically consistent
  - `NC3` Significance wording matches the reported p values / CIs
- **AC Argument chain** (Inference from the cited/own evidence.)
  - `AC1` Conclusion jumps or generalisation beyond the evidence
  - `AC2` Causal claims built on associational evidence or missing controls
- **AN Academic norms** (Declarations relevant to sourcing.)
  - `AN1` Data/code availability statement
  - `AN2` Ethics, competing interests and funding statements
  - `AN3` Authorship / duplicate-publication signals visible in the material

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


## References that share a paragraph number or have a correction notice

Start with the edition named by the manuscript. Locate any superseding note in the supplied material and record which assertion changed. For a passage in an available source use one ledger row per claim and reference pair. A separate row can preserve a historical reading when the manuscript actually discusses it.

```json
{
  "id": "L01",
  "pid": "M-P07",
  "quote": "An exact citing sentence with its marker [2].",
  "refs": "[2]",
  "reference_entry": "Reference list location and edition",
  "support": "partially_supported",
  "cited_passage": {
    "source_id": "ID printed by ingest",
    "pid": "Paragraph ID in that source",
    "quote": "One continuous quotation with the quantity and its qualifier."
  },
  "note": "Identify which part is supported and what further evidence is needed."
}
```

A citation can disagree on a signed offset while preserving its absolute magnitude. Recompute each consequence separately. Trace the value into the abstract, table or conclusion, and leave an unaffected decision in place. For a compound sentence, a missing second source keeps that part open. It does not invalidate a documented first part.

The passage check normalizes whitespace and common text-extraction variants. It checks the stated source and paragraph directly. A mismatched excerpt makes the result partial and the row undeterminable until corrected. Keep the full sign and any uncertainty or scope qualifier in the excerpt. The reviewer remains responsible for matching the reference entry to the source and for judging the scientific implication.
