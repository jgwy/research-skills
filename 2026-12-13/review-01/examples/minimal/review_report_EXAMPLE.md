# Citation and fact verification: case cedar-staff-example

Status: **completed** (every checklist item has a status; every quote located verbatim)

- Manuscript/source: R17-A [cited_source] Example source. Cedar staff calibration  (file cited-first.json, sha256 df2e66502feeb57b)
- Manuscript/source: R17-B [cited_source] Example source. Cedar staff calibration  (file cited-revised.json, sha256 52222930b1be538e)
- Manuscript/source: CEDAR [manuscript] Example manuscript. Corrected staff height at Cedar  (file material.json, sha256 c6c3c76df165bc6c)

Severity: **critical** = invalidates or reverses a main conclusion, or is a serious integrity/ethics breach; cannot be fixed by rewording; **major** = weakens a main conclusion, its reproducibility or its compliance; fixable with added analysis, data, statements or substantially narrowed claims; **minor** = local reporting, consistency or clarity problem that does not change a conclusion; fixable by editing; **suggestion** = optional improvement; nothing is wrong as written

Counts: {'critical': 0, 'major': 1, 'minor': 1, 'suggestion': 0} | needs review: 0 | checklist: {'pass': 6, 'issue': 6, 'needs_review': 1, 'not_applicable': 7, 'not_checked': 0}

## Findings (most severe first)

### F01 [major | factual_error | CS/CS1] The earlier offset sign propagates into the reported height
- Location: M2#s2 §Methods (verbatim)
- Original text: "The applied instrument offset was +0.8 mm [1]."
- Also: M6#s4 (edition cited): "Report R17, corrected issue B."
- Also: D3#s1 (correction notice): "Issue B supersedes issue A."
- Also: D2#s1 (issue B signed value): "The instrument offset was −0.8 mm."
- Also: M3#s1 (affected result): "Subtracting 0.8 mm gave 102.7 mm."
- Basis: The bibliography cites the corrected report. The calculation should be 103.5 − (−0.8) = 104.3 mm. Both editions give an absolute offset of 0.8 mm, below the 1.0 mm threshold.
- Severity basis: The revised sign changes the main height by 1.6 mm. The absolute offset and its acceptance decision stay the same.
- Revision: Use −0.8 mm in M2 and 104.3 mm in M1 and M3. Keep the absolute-offset conclusion.
- Status: confirmed (confidence high)

### F02 [minor | insufficient_evidence | CS/CS2] The seasonal claim needs a rainy-period source
- Location: M4#s1 §Discussion (verbatim)
- Original text: "The check established stability in both dry and rainy conditions at Cedar [1, 2]."
- Also: D4#s2 (boundary of R17-B): "The survey did not assess rainy conditions."
- Also: M7#s3 (title available only): "Seasonal survey series. Report R18."
- Basis: Issue B establishes a dry-weather check only. The R18 title does not establish which stations, months or observations were included.
- Severity basis: The extrapolation affects the discussion. The single dry-weather observation can be reported independently.
- Revision: Write that the dry-weather check at Cedar met the absolute-offset criterion [1]. Request the Cedar results in R18 before restoring the rainy-period comparison.
- Status: confirmed (confidence high)

## Checklist

| id | facet | item | status | findings | note |
|---|---|---|---|---|---|
| CS1 | Citation support | Key citing sentences judged: supported / partially_supported / not_supported / undeterminable | issue | F01 | The applied sign conflicts with R17-B D2. The R18 comparison awaits its source. |
| CS2 | Citation support | Statements that overreach the cited scope (population, design, magnitude, certainty) | issue | F02 | M4 extends the check to rainy conditions. |
| CS3 | Citation support | Secondary citations, or own-result statements resting on someone else's citation | not_applicable |  | No secondary quotation chain is given. |
| CM1 | Citation mapping and metadata | Every in-text marker resolves to a reference entry | pass |  | The markers in M2 and M4 resolve to M6 and M7. |
| CM2 | Citation mapping and metadata | Reference entries that are never cited | pass |  | M2 cites entry 1 and M4 cites entries 1 and 2. |
| CM3 | Citation mapping and metadata | Entry metadata complete and consistent (authors, year, title, journal, volume/pages, DOI) | needs_review |  | M6 matches issue B. Obtain R18 to check its metadata. |
| CM4 | Citation mapping and metadata | One consistent citation style in text and list | pass |  | Numeric markers in M2 and M4 correspond to the numbered list. |
| SR1 | Source reliability and version | Preprints, in-press, unpublished data or personal communications used as support | not_applicable |  | M6 and M7 list technical reports. |
| SR2 | Source reliability and version | Retraction / correction / version notes visible in the material | issue | F01 | M6 cites the correction and M2 uses the superseded sign. |
| SR3 | Source reliability and version | Factual statements with no source at all ('it is well known...') | pass |  | M2 locates the external offset and gives the one recorded observation. |
| EL1 | Evidence location | Each abstract/conclusion fact traceable to a result, table or figure location | issue | F01 | M1 follows the sign error in M2 and M3. |
| EL2 | Evidence location | Figures/tables referred to in the text exist and say what the text says | not_applicable |  | No figures or tables are referenced. |
| NC1 | Numeric and statistical consistency | Numbers agree across abstract, text, tables and captions | issue | F01 | M1 and M3 agree with each other but propagate the same offset error. |
| NC2 | Numeric and statistical consistency | Sample sizes and percentages arithmetically consistent | not_applicable |  | M2 has one height and no aggregate percentage. |
| NC3 | Numeric and statistical consistency | Significance wording matches the reported p values / CIs | not_applicable |  | No significance tests are claimed. |
| AC1 | Argument chain | Conclusion jumps or generalisation beyond the evidence | issue | F02 | M4 calls for evidence of stability in rainy conditions. |
| AC2 | Argument chain | Causal claims built on associational evidence or missing controls | not_applicable |  | The note reports a correction rather than a causal effect. |
| AN1 | Academic norms | Data/code availability statement | pass |  | M5 directs readers to the observation and arithmetic in M2 and M3. |
| AN2 | Academic norms | Ethics, competing interests and funding statements | pass |  | M5 declares funding and competing interests. The observation concerns a survey staff. |
| AN3 | Academic norms | Authorship / duplicate-publication signals visible in the material | not_applicable |  | No reuse or authorship dispute is asserted in the supplied note. |

## citation_ledger

- L01 M2#s1: "The field team checked the Cedar staff in dry weather [1]." -> **supported** ref: M6, R17 issue B The location and conditions match.
  - R17-B / D1 (matched) — The Cedar staff was checked in dry weather.
- L02 M2#s2: "The applied instrument offset was +0.8 mm [1]." -> **not_supported** ref: M6, R17 issue B The earlier issue has the same paragraph number and the opposite sign. See F01.
  - R17-B / D2 (matched) — The instrument offset was −0.8 mm.
- L03 M4#s1: "The check established stability in both dry and rainy conditions at Cedar [1, 2]." -> **partially_supported** ref: M6, R17 issue B Only the dry-weather part is documented.
  - R17-B / D4 (matched) — The dry-weather check met the 1.0 mm absolute offset criterion. The survey did not assess rainy conditions.
- L04 M4#s1: "The check established stability in both dry and rainy conditions at Cedar [1, 2]." -> **undeterminable** ref: M7, R18 Request the Cedar observations and dates from R18. Its title cannot establish seasonal coverage.

## Uncertainties and limits

- {'type': 'needs_review', 'kind': 'check', 'id': 'CM3', 'title': 'Entry metadata complete and consistent (authors, year, title, journal, volume/pages, DOI)', 'why': 'M6 matches issue B. Obtain R18 to check its metadata.'}
- {'type': 'scope', 'detail': 'Judged only from the supplied material; cited papers that were not supplied are not read, so citation-support judgements about them rely on the reference entry and the citing sentence and are marked needs_review.'}
- {'type': 'scope', 'detail': 'Figures are images the model cannot view; figure content is judged from captions and text only.'}
- {'type': 'scope', 'detail': 'Retraction/correction status and journal policies are not looked up online; only what the material states is used.'}
- {'type': 'scope', 'detail': 'Out of scope: language polishing, translation, plagiarism/similarity checking, typesetting, re-analysis of raw data.'}