> EXAMPLE OUTPUT for the invented example manuscript (not a case result).

# 引用与事实核验 (citation and fact verification): case EXAMPLE-01

Status: **completed** (every checklist item has a status; every quote located verbatim)

- Manuscript/source: EX [manuscript] EXAMPLE: Fast charging and capacity fade of pouch cells in a bench test (invented)  (file material.json, sha256 18111248a2e30480)

Severity: **critical** = invalidates or reverses a main conclusion, or is a serious integrity/ethics breach; cannot be fixed by rewording; **major** = weakens a main conclusion, its reproducibility or its compliance; fixable with added analysis, data, statements or substantially narrowed claims; **minor** = local reporting, consistency or clarity problem that does not change a conclusion; fixable by editing; **suggestion** = optional improvement; nothing is wrong as written

Counts: {'critical': 0, 'major': 1, 'minor': 3, 'suggestion': 0} | needs review: 0 | checklist: {'pass': 10, 'issue': 5, 'needs_review': 5, 'not_applicable': 0, 'not_checked': 0}

## Findings (most severe first)

### F04 [major | insufficient_evidence | AC/AC1] Conclusion generalised from one cell type at one temperature to all lithium-ion batteries
- Location: EX-P01#s3 §Abstract (verbatim)
- Original text: "Fast charging therefore shortens the life of all lithium-ion batteries."
- Also: EX-P03#s1 (scope of the data): "Ten pouch cells of one type (nominal 5 Ah) were bought from one supplier"
- Basis: one cell model, one supplier, 23 °C, two charge rates and five cells per group cannot support a statement about all chemistries and formats
- Severity basis: the headline conclusion exceeds the tested conditions; fixable by narrowing the claim
- Revision: Replace with 'In this cell type at 23 °C, 3C charging reduced capacity retention after 640 cycles compared with 1C.'
- Status: confirmed (confidence high)

### F01 [minor | insufficient_evidence | CS/CS1] Strong general statement attributed to a reference about a different topic
- Location: EX-P02#s2 §Introduction (verbatim)
- Original text: "Charging above 2C always halves cycle life [3]."
- Also: EX-P12#s3 (cited entry): "Recycling routes for spent battery packs: a review."
- Basis: entry [3] is a review of recycling routes; its title does not cover charge-rate effects, and 'always halves' is a universal claim; the cited text is not supplied, so the judgement rests on the entry only
- Severity basis: an introduction premise, not a result; fixable by citing a matching source or softening
- Revision: Cite a study of charge rate vs cycle life, or rewrite as 'High charging rates can shorten cycle life' with a matching reference.
- Status: confirmed (confidence medium)

### F02 [minor | insufficient_evidence | CS/CS2] Earlier reports cited as confirming the result cover different conditions
- Location: EX-P08#s1 §Discussion (verbatim)
- Original text: "Our results confirm that fast charging degrades lithium-ion cells, consistent with earlier reports [1, 2]."
- Also: EX-P11#s3 (cited entry [2]): "Lithium plating at low temperature."
- Basis: entry [1] (high-rate charging of pouch cells) plausibly matches; entry [2] is about low-temperature plating while this test ran at 23 °C, so it supports at most part of the sentence; cited texts not supplied
- Severity basis: a comparison sentence; the result itself does not depend on it
- Revision: Keep [1]; cite [2] only for the low-temperature mechanism, e.g. '... consistent with [1]; at low temperature plating adds further loss [2].'
- Status: confirmed (confidence medium)

### F03 [minor | inconsistency | NC/NC1] Capacity measurement rate differs between methods and the table caption
- Location: EX-P03#s2 §Methods (verbatim)
- Original text: "capacity was measured every 80 cycles at 0.2C"
- Also: EX-P06#s2 (conflicting value): "capacity measured at 0.5C"
- Basis: methods state 0.2C capacity checks; the Table 1 caption says 0.5C; a higher rate gives lower apparent capacity
- Severity basis: retention values depend on the measurement rate, but both groups were measured the same way; fixable by correcting one place
- Revision: State the rate actually used in both places, e.g. Table 1 caption: 'capacity measured at 0.2C'.
- Status: confirmed (confidence high)

## Checklist

| id | facet | item | status | findings | note |
|---|---|---|---|---|---|
| CS1 | Citation support | Key citing sentences judged: supported / partially_supported / not_supported / undeterminable | issue | F01 |  |
| CS2 | Citation support | Statements that overreach the cited scope (population, design, magnitude, certainty) | issue | F02 |  |
| CS3 | Citation support | Secondary citations, or own-result statements resting on someone else's citation | pass |  | no secondary citation found |
| CM1 | Citation mapping and metadata | Every in-text marker resolves to a reference entry | pass |  | [1]-[3] resolve to entries |
| CM2 | Citation mapping and metadata | Reference entries that are never cited | pass |  | every entry is cited |
| CM3 | Citation mapping and metadata | Entry metadata complete and consistent (authors, year, title, journal, volume/pages, DOI) | needs_review |  | entries lack DOIs; metadata cannot be verified offline |
| CM4 | Citation mapping and metadata | One consistent citation style in text and list | pass |  | numeric style throughout |
| SR1 | Source reliability and version | Preprints, in-press, unpublished data or personal communications used as support | pass |  | no preprints or unpublished sources cited |
| SR2 | Source reliability and version | Retraction / correction / version notes visible in the material | needs_review |  | no retraction or correction notes in the material; not checked online |
| SR3 | Source reliability and version | Factual statements with no source at all ('it is well known...') | pass |  | no unsourced 'well known' statement |
| EL1 | Evidence location | Each abstract/conclusion fact traceable to a result, table or figure location | pass |  | abstract retention values traceable to EX-P05 |
| EL2 | Evidence location | Figures/tables referred to in the text exist and say what the text says | issue | F03 | Table 1 caption conflicts with the methods (see F03) |
| NC1 | Numeric and statistical consistency | Numbers agree across abstract, text, tables and captions | issue | F03 |  |
| NC2 | Numeric and statistical consistency | Sample sizes and percentages arithmetically consistent | pass |  | two groups of five = ten cells |
| NC3 | Numeric and statistical consistency | Significance wording matches the reported p values / CIs | needs_review |  | p < 0.05 without test or statistic |
| AC1 | Argument chain | Conclusion jumps or generalisation beyond the evidence | issue | F04 |  |
| AC2 | Argument chain | Causal claims built on associational evidence or missing controls | pass |  | charge rate was assigned by the experimenters |
| AN1 | Academic norms | Data/code availability statement | needs_review |  | deposit announced, accession pending |
| AN2 | Academic norms | Ethics, competing interests and funding statements | pass |  | competing-interest statement present |
| AN3 | Academic norms | Authorship / duplicate-publication signals visible in the material | needs_review |  | Table 1 also appeared in an earlier abstract that is not cited |

## citation_ledger

- L01 EX-P02#s2: "Charging above 2C always halves cycle life [3]." -> **not_supported** ref: Recycling routes for spent battery packs: a review. entry title is about recycling; universal 'always halves' not covered (entry only, confidence medium)
  - [3] 3. Author D, Author E. Recycling routes for spent battery packs: a review. Example Waste Sci. 2016;9:301-329. (EX-P12)
- L02 EX-P08#s1: "consistent with earlier reports [1, 2]." -> **partially_supported** ref: [1] Capacity fade of pouch cells under high-rate charging; [2] Lithium plating at low temperature [1] matches the topic; [2] concerns low temperature, not 23 °C
  - [1] 1. Author A, Author B. Capacity fade of pouch cells under high-rate charging. J Example Energy. 2017;4:211-219. (EX-P10)
  - [2] 2. Author C. Lithium plating at low temperature. Example Electrochem Lett. 2018;7:47-53. (EX-P11)

## Uncertainties and limits

- {'type': 'needs_review', 'kind': 'check', 'id': 'CM3', 'title': 'Entry metadata complete and consistent (authors, year, title, journal, volume/pages, DOI)', 'why': 'entries lack DOIs; metadata cannot be verified offline'}
- {'type': 'needs_review', 'kind': 'check', 'id': 'SR2', 'title': 'Retraction / correction / version notes visible in the material', 'why': 'no retraction or correction notes in the material; not checked online'}
- {'type': 'needs_review', 'kind': 'check', 'id': 'NC3', 'title': 'Significance wording matches the reported p values / CIs', 'why': 'p < 0.05 without test or statistic'}
- {'type': 'needs_review', 'kind': 'check', 'id': 'AN1', 'title': 'Data/code availability statement', 'why': 'deposit announced, accession pending'}
- {'type': 'needs_review', 'kind': 'check', 'id': 'AN3', 'title': 'Authorship / duplicate-publication signals visible in the material', 'why': 'Table 1 also appeared in an earlier abstract that is not cited'}
- {'type': 'material_limit', 'detail': "EX-P07: figure image not viewable; only its caption was reviewed: Fig 1. Cell construction diagram reproduced from the supplier's datasheet."}
- {'type': 'scope', 'detail': 'Judged only from the supplied material; cited papers that were not supplied are not read, so citation-support judgements about them rely on the reference entry and the citing sentence and are marked needs_review.'}
- {'type': 'scope', 'detail': 'Figures are images the model cannot view; figure content is judged from captions and text only.'}
- {'type': 'scope', 'detail': 'Retraction/correction status and journal policies are not looked up online; only what the material states is used.'}
- {'type': 'scope', 'detail': 'Out of scope: language polishing, translation, plagiarism/similarity checking, typesetting, re-analysis of raw data.'}