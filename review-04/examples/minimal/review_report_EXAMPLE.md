> EXAMPLE OUTPUT for the invented example manuscript (not a case result).

# 论文逻辑与论证审查 (manuscript logic and argument review): case EXAMPLE-01

Status: **completed** (every checklist item has a status; every quote located verbatim)

- Manuscript/source: EX [manuscript] EXAMPLE: Fast charging and capacity fade of pouch cells in a bench test (invented)  (file material.json, sha256 18111248a2e30480)

Severity: **critical** = invalidates or reverses a main conclusion, or is a serious integrity/ethics breach; cannot be fixed by rewording; **major** = weakens a main conclusion, its reproducibility or its compliance; fixable with added analysis, data, statements or substantially narrowed claims; **minor** = local reporting, consistency or clarity problem that does not change a conclusion; fixable by editing; **suggestion** = optional improvement; nothing is wrong as written

Counts: {'critical': 0, 'major': 2, 'minor': 2, 'suggestion': 0} | needs review: 0 | checklist: {'pass': 7, 'issue': 6, 'needs_review': 3, 'not_applicable': 0, 'not_checked': 0}

## Findings (most severe first)

### F02 [major | insufficient_evidence | EV/EV2] Recommendation of a 1C cap is not tested by the design
- Location: EX-P08#s2 §Discussion (verbatim)
- Original text: "Manufacturers should cap charging at 1C."
- Also: EX-P01#s1 (only two rates tested): "at 1C or 3C charging"
- Basis: only 1C and 3C were tested, so the data cannot show that rates between 1C and 3C are harmful or that 1C is the right limit
- Severity basis: a practical recommendation in the discussion rests on it; fixable by narrowing or by testing intermediate rates
- Revision: Replace with 'Rates between 1C and 3C were not tested; the threshold at which retention falls remains to be measured.'
- Status: confirmed (confidence high)

### F01 [major | insufficient_evidence | RC/RC4] Conclusion generalised from one cell type at one temperature to all lithium-ion batteries
- Location: EX-P01#s3 §Abstract (verbatim)
- Original text: "Fast charging therefore shortens the life of all lithium-ion batteries."
- Also: EX-P03#s1 (scope of the data): "Ten pouch cells of one type (nominal 5 Ah) were bought from one supplier"
- Basis: one cell model, one supplier, 23 °C, two charge rates and five cells per group cannot support a statement about all chemistries and formats
- Severity basis: the headline conclusion exceeds the tested conditions; fixable by narrowing the claim
- Revision: Replace with 'In this cell type at 23 °C, 3C charging reduced capacity retention after 640 cycles compared with 1C.'
- Status: confirmed (confidence high)

### F03 [minor | insufficient_evidence | EV/EV3] Earlier reports cited as confirming the result cover different conditions
- Location: EX-P08#s1 §Discussion (verbatim)
- Original text: "Our results confirm that fast charging degrades lithium-ion cells, consistent with earlier reports [1, 2]."
- Also: EX-P11#s3 (cited entry [2]): "Lithium plating at low temperature."
- Basis: entry [1] (high-rate charging of pouch cells) plausibly matches; entry [2] is about low-temperature plating while this test ran at 23 °C, so it supports at most part of the sentence; cited texts not supplied
- Severity basis: a comparison sentence; the result itself does not depend on it
- Revision: Keep [1]; cite [2] only for the low-temperature mechanism, e.g. '... consistent with [1]; at low temperature plating adds further loss [2].'
- Status: confirmed (confidence medium)

### F04 [minor | inconsistency | SC/SC4] Capacity measurement rate differs between methods and the table caption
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
| CL1 | Claim extraction | Core claims listed from abstract, introduction, results, discussion and conclusion | pass |  | claims: 3C lowers retention (EX-P05); generalisation (EX-P01#s3); 1C cap (EX-P08#s2) |
| CL2 | Claim extraction | Author claims separated from cited views and hypotheticals | pass |  | cited views in EX-P02#s2 and EX-P08#s1 kept apart |
| EV1 | Evidence support | Each core claim has evidence from this study or a cited work | pass |  | the retention claim rests on EX-P05 |
| EV2 | Evidence support | Wording strength matches the evidence (no overclaim, hedges kept) | issue | F02 |  |
| EV3 | Evidence support | Cited support plausibly matches (needs_review when the cited work is not supplied) | issue | F03 |  |
| RC1 | Reasoning chain | No jumps or unstated assumptions between result and conclusion | issue | F02 | see F02 |
| RC2 | Reasoning chain | Alternative explanations considered | needs_review |  | cell-to-cell variation and channel effects not discussed |
| RC3 | Reasoning chain | Correlation not presented as causation | pass |  | assigned exposure; causal wording acceptable |
| RC4 | Reasoning chain | No circular reasoning or generalisation beyond the sample/conditions | issue | F01 |  |
| SC1 | Section coherence | Aims/questions from the introduction are delivered in methods and results | pass |  | question in EX-P02#s3 answered in EX-P05 |
| SC2 | Section coherence | Abstract conclusions match the body | issue | F01 | abstract generalisation (see F01) |
| SC3 | Section coherence | Methods and results use the same definitions, groups and measures | pass |  | same groups and measure throughout |
| SC4 | Section coherence | Figures/tables match the text that describes them | issue | F04 |  |
| OT1 | Other required categories | Numbers that carry a claim are consistent (fact check) | pass |  | retention values agree between abstract and results |
| OT2 | Other required categories | Statistics behind key claims are reported (statistical reporting) | needs_review |  | no test named for p < 0.05 |
| OT3 | Other required categories | Declarations that bear on the claims (data availability, competing interests) | needs_review |  | deposit announced, accession pending |

## claim_evidence_ledger

- C01 EX-P05#s1: "mean retention was 82% (SD 2) at 1C and 67% (SD 4) at 3C (p < 0.05)" -> **supported** [author_claim] evidence: ['EX-P05', 'EX-P06'] direct result; test not named
- C02 EX-P01#s3: "Fast charging therefore shortens the life of all lithium-ion batteries." -> **overstated** [author_claim] evidence: ['EX-P03'] one cell type at 23 C (F01)
- C03 EX-P08#s2: "Manufacturers should cap charging at 1C." -> **unsupported** [author_claim] rates between 1C and 3C not tested (F02)
- C04 EX-P02#s2: "Charging above 2C always halves cycle life [3]." -> **partially_supported** [cited_view] evidence: ['EX-P12'] cited premise; entry title does not match
  - [3] 3. Author D, Author E. Recycling routes for spent battery packs: a review. Example Waste Sci. 2016;9:301-329. (EX-P12)

## Uncertainties and limits

- {'type': 'needs_review', 'kind': 'check', 'id': 'RC2', 'title': 'Alternative explanations considered', 'why': 'cell-to-cell variation and channel effects not discussed'}
- {'type': 'needs_review', 'kind': 'check', 'id': 'OT2', 'title': 'Statistics behind key claims are reported (statistical reporting)', 'why': 'no test named for p < 0.05'}
- {'type': 'needs_review', 'kind': 'check', 'id': 'OT3', 'title': 'Declarations that bear on the claims (data availability, competing interests)', 'why': 'deposit announced, accession pending'}
- {'type': 'material_limit', 'detail': "EX-P07: figure image not viewable; only its caption was reviewed: Fig 1. Cell construction diagram reproduced from the supplier's datasheet."}
- {'type': 'scope', 'detail': 'Judged only from the supplied material; cited papers that were not supplied are not read, so citation-support judgements about them rely on the reference entry and the citing sentence and are marked needs_review.'}
- {'type': 'scope', 'detail': 'Figures are images the model cannot view; figure content is judged from captions and text only.'}
- {'type': 'scope', 'detail': 'Retraction/correction status and journal policies are not looked up online; only what the material states is used.'}
- {'type': 'scope', 'detail': 'Out of scope: language polishing, translation, plagiarism/similarity checking, typesetting, re-analysis of raw data.'}