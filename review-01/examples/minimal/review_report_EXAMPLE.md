> EXAMPLE OUTPUT for the invented example manuscript (not a case result).

# 论文质量审查 (manuscript quality review): case EXAMPLE-01

Status: **completed** (every checklist item has a status; every quote located verbatim)

- Manuscript/source: EX [manuscript] EXAMPLE: Fast charging and capacity fade of pouch cells in a bench test (invented)  (file material.json, sha256 18111248a2e30480)

Severity: **critical** = invalidates or reverses a main conclusion, or is a serious integrity/ethics breach; cannot be fixed by rewording; **major** = weakens a main conclusion, its reproducibility or its compliance; fixable with added analysis, data, statements or substantially narrowed claims; **minor** = local reporting, consistency or clarity problem that does not change a conclusion; fixable by editing; **suggestion** = optional improvement; nothing is wrong as written

Counts: {'critical': 0, 'major': 1, 'minor': 3, 'suggestion': 0} | needs review: 0 | checklist: {'pass': 10, 'issue': 7, 'needs_review': 5, 'not_applicable': 2, 'not_checked': 0}

## Findings (most severe first)

### F02 [major | insufficient_evidence | AC/AC1] Conclusion generalised from one cell type at one temperature to all lithium-ion batteries
- Location: EX-P01#s3 §Abstract (verbatim)
- Original text: "Fast charging therefore shortens the life of all lithium-ion batteries."
- Also: EX-P03#s1 (scope of the data): "Ten pouch cells of one type (nominal 5 Ah) were bought from one supplier"
- Basis: one cell model, one supplier, 23 °C, two charge rates and five cells per group cannot support a statement about all chemistries and formats
- Severity basis: the headline conclusion exceeds the tested conditions; fixable by narrowing the claim
- Revision: Replace with 'In this cell type at 23 °C, 3C charging reduced capacity retention after 640 cycles compared with 1C.'
- Status: confirmed (confidence high)

### F03 [minor | insufficient_evidence | CS/CS3] Strong general statement attributed to a reference about a different topic
- Location: EX-P02#s2 §Introduction (verbatim)
- Original text: "Charging above 2C always halves cycle life [3]."
- Also: EX-P12#s3 (cited entry): "Recycling routes for spent battery packs: a review."
- Basis: entry [3] is a review of recycling routes; its title does not cover charge-rate effects, and 'always halves' is a universal claim; the cited text is not supplied, so the judgement rests on the entry only
- Severity basis: an introduction premise, not a result; fixable by citing a matching source or softening
- Revision: Cite a study of charge rate vs cycle life, or rewrite as 'High charging rates can shorten cycle life' with a matching reference.
- Status: confirmed (confidence medium)

### F01 [minor | inconsistency | FC/FC1] Capacity measurement rate differs between methods and the table caption
- Location: EX-P03#s2 §Methods (verbatim)
- Original text: "capacity was measured every 80 cycles at 0.2C"
- Also: EX-P06#s2 (conflicting value): "capacity measured at 0.5C"
- Basis: methods state 0.2C capacity checks; the Table 1 caption says 0.5C; a higher rate gives lower apparent capacity
- Severity basis: retention values depend on the measurement rate, but both groups were measured the same way; fixable by correcting one place
- Revision: State the rate actually used in both places, e.g. Table 1 caption: 'capacity measured at 0.2C'.
- Status: confirmed (confidence high)

### F04 [minor | reporting_gap | SR/SR2] Group comparison reported with p < 0.05 but no named test, statistic or CI
- Location: EX-P04#s1 §Methods > Statistical analysis (verbatim)
- Original text: "Final capacity retention was compared between groups."
- Also: EX-P05#s1 (result): "mean retention was 82% (SD 2) at 1C and 67% (SD 4) at 3C (p < 0.05)"
- Basis: no test named, no statistic, no CI, software 'a spreadsheet program' without version; Welch t from 82/2/5 vs 67/4/5 = 15/sqrt(0.8+3.2) = 7.5 (df about 5.9), consistent with p < 0.05
- Severity basis: recomputation from the means/SDs confirms a large difference, so the conclusion stands; the report cannot be checked as written
- Absence check: {'terms': ['t-test|Welch|Mann|ANOVA|Wilcoxon', 'confidence interval|95% CI'], 'hits': [], 'searched': None}
- Revision: State 'Welch t-test, t = 7.5, df about 5.9' (or the test actually used), give the mean difference with 95% CI and the software and version.
- Status: confirmed (confidence high)

## Checklist

| id | facet | item | status | findings | note |
|---|---|---|---|---|---|
| ST1 | Structure and completeness | Required sections present and in a usable order (IMRaD or the field's equivalent) | pass |  | Abstract, Introduction, Methods, Results, Discussion, Declarations, References present |
| ST2 | Structure and completeness | Abstract matches the body (aims, design, key numbers, conclusions) | issue | F02 | abstract generalisation (see F02) |
| ST3 | Structure and completeness | Conclusions answer the aims/questions stated in the introduction | pass |  | the question (capacity loss 3C vs 1C) is answered in EX-P05 |
| ST4 | Structure and completeness | No hollow key part (methods detailed enough to repeat; limitations stated) | needs_review |  | no limitations paragraph; methods omit the cycling voltage window |
| FC1 | Factual and numeric consistency | Numbers agree across abstract, text, tables and captions | issue | F01 |  |
| FC2 | Factual and numeric consistency | Sample sizes / group counts / percentages are consistent and arithmetically correct | pass |  | ten cells, two groups of five, all completed: counts agree |
| FC3 | Factual and numeric consistency | Terms, abbreviations and definitions are used consistently | pass |  | 1C/3C and 'retention' used consistently |
| CS1 | Citation support | Every in-text citation resolves to a reference entry and vice versa | pass |  | markers [1]-[3] all resolve; every entry cited |
| CS2 | Citation support | Statements presented as established facts carry a citation | pass |  | no uncited 'well known' statement found |
| CS3 | Citation support | Cited statements plausibly match the cited work (needs_review when the cited work is not supplied) | issue | F03 |  |
| MD1 | Method design | Controls / comparators appropriate to the question | pass |  | 1C group serves as comparator |
| MD2 | Method design | Sample and sampling described and adequate for the claims | issue | F02 | one supplier, one cell type (see F02) |
| MD3 | Method design | Measures / metrics valid for the question | pass |  | capacity retention is a standard measure for the question |
| MD4 | Method design | Replication, randomisation, blinding where the design needs them | needs_review |  | allocation of cells to groups and tester channels not described |
| SR1 | Statistical reporting | Tests/models named and suited to the data structure | issue | F04 | test not named (see F04) |
| SR2 | Statistical reporting | Effect sizes with CI or dispersion, exact p values, test statistics | issue | F04 |  |
| SR3 | Statistical reporting | Multiple comparisons, assumptions and missing data handled | not_applicable |  | single comparison; no missing data |
| AC1 | Argument chain | Conclusions stay within the data (no extrapolation beyond sample/conditions) | issue | F02 |  |
| AC2 | Argument chain | Causal wording matches the design (association vs causation) | pass |  | assigned charge rates; causal wording acceptable for this bench design |
| AC3 | Argument chain | Alternative explanations and limitations addressed | needs_review |  | no limitations discussed |
| AN1 | Academic norms | Data (and code) availability statement | needs_review |  | deposit announced, accession pending |
| AN2 | Academic norms | Ethics approval and consent where humans/animals are involved | not_applicable |  | no human or animal participants |
| AN3 | Academic norms | Competing interests and funding statements | pass |  | competing-interest statement present |
| AN4 | Academic norms | Third-party material permissions / reporting guideline | needs_review |  | Fig 1 reproduced without a permission line |

## Uncertainties and limits

- {'type': 'needs_review', 'kind': 'check', 'id': 'ST4', 'title': 'No hollow key part (methods detailed enough to repeat; limitations stated)', 'why': 'no limitations paragraph; methods omit the cycling voltage window'}
- {'type': 'needs_review', 'kind': 'check', 'id': 'MD4', 'title': 'Replication, randomisation, blinding where the design needs them', 'why': 'allocation of cells to groups and tester channels not described'}
- {'type': 'needs_review', 'kind': 'check', 'id': 'AC3', 'title': 'Alternative explanations and limitations addressed', 'why': 'no limitations discussed'}
- {'type': 'needs_review', 'kind': 'check', 'id': 'AN1', 'title': 'Data (and code) availability statement', 'why': 'deposit announced, accession pending'}
- {'type': 'needs_review', 'kind': 'check', 'id': 'AN4', 'title': 'Third-party material permissions / reporting guideline', 'why': 'Fig 1 reproduced without a permission line'}
- {'type': 'material_limit', 'detail': "EX-P07: figure image not viewable; only its caption was reviewed: Fig 1. Cell construction diagram reproduced from the supplier's datasheet."}
- {'type': 'scope', 'detail': 'Judged only from the supplied material; cited papers that were not supplied are not read, so citation-support judgements about them rely on the reference entry and the citing sentence and are marked needs_review.'}
- {'type': 'scope', 'detail': 'Figures are images the model cannot view; figure content is judged from captions and text only.'}
- {'type': 'scope', 'detail': 'Retraction/correction status and journal policies are not looked up online; only what the material states is used.'}
- {'type': 'scope', 'detail': 'Out of scope: language polishing, translation, plagiarism/similarity checking, typesetting, re-analysis of raw data.'}