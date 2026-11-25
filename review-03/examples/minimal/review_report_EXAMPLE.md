> EXAMPLE OUTPUT for the invented example manuscript (not a case result).

# 研究方法与统计审查 (research methods and statistics review): case EXAMPLE-01

Status: **completed** (every checklist item has a status; every quote located verbatim)

- Manuscript/source: EX [manuscript] EXAMPLE: Fast charging and capacity fade of pouch cells in a bench test (invented)  (file material.json, sha256 18111248a2e30480)

Severity: **critical** = invalidates or reverses a main conclusion, or is a serious integrity/ethics breach; cannot be fixed by rewording; **major** = weakens a main conclusion, its reproducibility or its compliance; fixable with added analysis, data, statements or substantially narrowed claims; **minor** = local reporting, consistency or clarity problem that does not change a conclusion; fixable by editing; **suggestion** = optional improvement; nothing is wrong as written

Counts: {'critical': 0, 'major': 1, 'minor': 2, 'suggestion': 0} | needs review: 0 | checklist: {'pass': 7, 'issue': 7, 'needs_review': 4, 'not_applicable': 3, 'not_checked': 0}

## Coverage by facet

| facet | findings | severity | checklist |
|---|---|---|---|
| DS Study design | 0 | {} | DS1:pass DS2:pass DS3:needs_review DS4:pass |
| VA Variable definitions | 0 | {} | VA1:pass VA2:issue VA3:not_applicable VA4:pass |
| SM Statistical methods | 0 | {} | SM1:issue SM2:not_applicable SM3:needs_review SM4:issue |
| SS Sample size and power | 0 | {} | SS1:needs_review SS2:pass |
| RR Results reporting | 2 | {'minor': 2} | RR1:issue RR2:issue RR3:issue RR4:not_applicable |
| OT Other required categories | 1 | {'major': 1} | OT1:pass OT2:issue OT3:needs_review |

## Findings (most severe first)

### F03 [major | insufficient_evidence | OT/OT2] Conclusion generalised from one cell type at one temperature to all lithium-ion batteries
- Location: EX-P01#s3 §Abstract (verbatim)
- Original text: "Fast charging therefore shortens the life of all lithium-ion batteries."
- Also: EX-P03#s1 (scope of the data): "Ten pouch cells of one type (nominal 5 Ah) were bought from one supplier"
- Basis: one cell model, one supplier, 23 °C, two charge rates and five cells per group cannot support a statement about all chemistries and formats
- Severity basis: the headline conclusion exceeds the tested conditions; fixable by narrowing the claim
- Revision: Replace with 'In this cell type at 23 °C, 3C charging reduced capacity retention after 640 cycles compared with 1C.'
- Status: confirmed (confidence high)

### F01 [minor | reporting_gap | RR/RR2] Group comparison reported with p < 0.05 but no named test, statistic or CI
- Location: EX-P04#s1 §Methods > Statistical analysis (verbatim)
- Original text: "Final capacity retention was compared between groups."
- Also: EX-P05#s1 (result): "mean retention was 82% (SD 2) at 1C and 67% (SD 4) at 3C (p < 0.05)"
- Basis: no test named, no statistic, no CI, software 'a spreadsheet program' without version; Welch t from 82/2/5 vs 67/4/5 = 15/sqrt(0.8+3.2) = 7.5 (df about 5.9), consistent with p < 0.05
- Severity basis: recomputation from the means/SDs confirms a large difference, so the conclusion stands; the report cannot be checked as written
- Absence check: {'terms': ['t-test|Welch|Mann|ANOVA|Wilcoxon', 'confidence interval|95% CI'], 'hits': [], 'searched': None}
- Revision: State 'Welch t-test, t = 7.5, df about 5.9' (or the test actually used), give the mean difference with 95% CI and the software and version.
- Status: confirmed (confidence high)

### F02 [minor | inconsistency | RR/RR3] Capacity measurement rate differs between methods and the table caption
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
| DS1 | Study design | Design type matches the research question | pass |  | two-arm bench comparison fits the question |
| DS2 | Study design | Control/comparator and group allocation | pass |  | 1C group is the comparator |
| DS3 | Study design | Blinding and bias control (selection, measurement, confounding) | needs_review |  | allocation of cells and tester channels not described |
| DS4 | Study design | Primary outcome / hypothesis stated in advance | pass |  | question stated in EX-P02#s3 |
| VA1 | Variable definitions | Exposure, outcome and covariates defined with measurement method | pass |  | capacity checks every 80 cycles |
| VA2 | Variable definitions | Cut-points, units and coding justified and consistent | issue | F02 | measurement rate differs (see F02) |
| VA3 | Variable definitions | Missing-data handling stated | not_applicable |  | all cells completed the test |
| VA4 | Variable definitions | Variable type matches the statistical model | pass |  | continuous outcome, two groups |
| SM1 | Statistical methods | Test/model matches data structure, distribution and independence | issue | F01 | test not named (see F01) |
| SM2 | Statistical methods | Multiple comparisons handled | not_applicable |  | one comparison |
| SM3 | Statistical methods | Repeated measures / clustering / interaction handled | needs_review |  | repeated capacity measurements analysed only at the last check |
| SM4 | Statistical methods | Assumption checks or sensitivity analyses reported; software stated | issue | F01 | software without version (part of F01) |
| SS1 | Sample size and power | A priori sample size with effect size source, alpha and power | needs_review |  | no basis given for five cells per group |
| SS2 | Sample size and power | Actual vs planned sample, exclusions and attrition reported | pass |  | ten cells planned and all analysed |
| RR1 | Results reporting | Effect sizes with confidence intervals | issue | F01 | no CI (see F01) |
| RR2 | Results reporting | Exact p values with test statistics / degrees of freedom | issue | F01 |  |
| RR3 | Results reporting | Tables/figures agree with the text and the abstract | issue | F02 |  |
| RR4 | Results reporting | Reporting guideline items for the design (CONSORT/STROBE/ARRIVE/...) | not_applicable |  | no reporting guideline covers battery bench tests |
| OT1 | Other required categories | Methods borrowed from others are cited (citation support) | pass |  | methods are standard and need no borrowed citation |
| OT2 | Other required categories | Conclusions do not exceed what the statistics show (significance vs importance, causal wording) | issue | F03 |  |
| OT3 | Other required categories | Ethics / registration / data availability relevant to the design | needs_review |  | deposit announced, accession pending |

## Uncertainties and limits

- {'type': 'needs_review', 'kind': 'check', 'id': 'DS3', 'title': 'Blinding and bias control (selection, measurement, confounding)', 'why': 'allocation of cells and tester channels not described'}
- {'type': 'needs_review', 'kind': 'check', 'id': 'SM3', 'title': 'Repeated measures / clustering / interaction handled', 'why': 'repeated capacity measurements analysed only at the last check'}
- {'type': 'needs_review', 'kind': 'check', 'id': 'SS1', 'title': 'A priori sample size with effect size source, alpha and power', 'why': 'no basis given for five cells per group'}
- {'type': 'needs_review', 'kind': 'check', 'id': 'OT3', 'title': 'Ethics / registration / data availability relevant to the design', 'why': 'deposit announced, accession pending'}
- {'type': 'material_limit', 'detail': "EX-P07: figure image not viewable; only its caption was reviewed: Fig 1. Cell construction diagram reproduced from the supplier's datasheet."}
- {'type': 'scope', 'detail': 'Judged only from the supplied material; cited papers that were not supplied are not read, so citation-support judgements about them rely on the reference entry and the citing sentence and are marked needs_review.'}
- {'type': 'scope', 'detail': 'Figures are images the model cannot view; figure content is judged from captions and text only.'}
- {'type': 'scope', 'detail': 'Retraction/correction status and journal policies are not looked up online; only what the material states is used.'}
- {'type': 'scope', 'detail': 'Out of scope: language polishing, translation, plagiarism/similarity checking, typesetting, re-analysis of raw data.'}