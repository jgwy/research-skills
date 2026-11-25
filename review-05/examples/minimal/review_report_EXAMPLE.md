> EXAMPLE OUTPUT for the invented example manuscript (not a case result).

# 学术规范与合规检查 (academic integrity and compliance check): case EXAMPLE-01

Status: **completed** (every checklist item has a status; every quote located verbatim)

- Manuscript/source: EX [manuscript] EXAMPLE: Fast charging and capacity fade of pouch cells in a bench test (invented)  (file material.json, sha256 18111248a2e30480)

Severity: **critical** = invalidates or reverses a main conclusion, or is a serious integrity/ethics breach; cannot be fixed by rewording; **major** = weakens a main conclusion, its reproducibility or its compliance; fixable with added analysis, data, statements or substantially narrowed claims; **minor** = local reporting, consistency or clarity problem that does not change a conclusion; fixable by editing; **suggestion** = optional improvement; nothing is wrong as written

Counts: {'critical': 0, 'major': 0, 'minor': 4, 'suggestion': 0} | needs review: 0 | checklist: {'pass': 4, 'issue': 4, 'needs_review': 3, 'not_applicable': 7, 'not_checked': 0}

## Findings (most severe first)

### F04 [minor | insufficient_evidence | CN/CN3] Strong general statement attributed to a reference about a different topic
- Location: EX-P02#s2 §Introduction (verbatim)
- Original text: "Charging above 2C always halves cycle life [3]."
- Also: EX-P12#s3 (cited entry): "Recycling routes for spent battery packs: a review."
- Basis: entry [3] is a review of recycling routes; its title does not cover charge-rate effects, and 'always halves' is a universal claim; the cited text is not supplied, so the judgement rests on the entry only
- Severity basis: an introduction premise, not a result; fixable by citing a matching source or softening
- Revision: Cite a study of charge rate vs cycle life, or rewrite as 'High charging rates can shorten cycle life' with a matching reference.
- Status: confirmed (confidence medium)

### F02 [minor | norm_issue | CP/CP1] Figure reproduced from a datasheet without permission or licence
- Location: EX-P07#s1 §Results (verbatim)
- Original text: "Fig 1. Cell construction diagram reproduced from the supplier's datasheet."
- Basis: the caption names the source but gives no permission, licence or full citation of the datasheet
- Norm / standard: Third-party copyright: reproduced figures need the rights holder's permission or an open licence, stated in the caption
- Severity basis: does not affect results; reuse of third-party material needs permission or a licence statement
- Absence check: {'terms': ['permission', 'licen[cs]e', 'CC BY'], 'hits': [], 'searched': None}
- Revision: Add 'Reproduced with permission from <supplier>, <datasheet title, year>' or redraw the diagram.
- Status: confirmed (confidence high)

### F01 [minor | norm_issue | IN/IN4] Results table re-used from the authors' earlier abstract without citing it
- Location: EX-P08#s3 §Discussion (verbatim)
- Original text: "Table 1 repeats the retention table of our earlier conference abstract."
- Also: EX-P06#s1 (re-used table): "Table 1. Capacity retention after 640 cycles"
- Basis: the text says the table repeats an earlier abstract, but the abstract is not cited and the cover statement is not supplied
- Norm / standard: Duplicate-publication norms (e.g. ICMJE overlapping publications): earlier presentation of the same data is disclosed and cited
- Severity basis: prior presentation of the same data must be disclosed and cited; results unaffected
- Absence check: {'terms': [], 'hits': [], 'searched': 'reference list EX-P10..EX-P12 and the Table 1 caption: no entry for the conference abstract'}
- Revision: Cite the conference abstract in the Table 1 caption ('Data first presented in <abstract, year>') and state the overlap in the declarations.
- Status: confirmed (confidence high)

### F03 [minor | norm_issue | PD/PD2] Data availability statement gives no repository identifier
- Location: EX-P09#s1 §Declarations (verbatim)
- Original text: "Cycling data will be deposited in an institutional archive (accession pending)."
- Basis: a future deposit with a pending accession cannot be checked; the archive is not named
- Norm / standard: Data availability policies: name the repository and give a persistent identifier for the data behind the results
- Severity basis: readers cannot locate the data; fixable by giving the identifier before publication
- Revision: Name the archive and give the accession or DOI of the deposited per-cell capacity data in the statement.
- Status: confirmed (confidence medium)

## Checklist

| id | facet | item | status | findings | note |
|---|---|---|---|---|---|
| IN1 | Academic integrity | Competing interests statement present and specific | pass |  | competing-interest statement present; no conflicting affiliation in the material |
| IN2 | Academic integrity | Funding statement present and consistent with acknowledgements/role of funder | needs_review |  | no funding statement in the declarations; may be omitted by the excerpt |
| IN3 | Academic integrity | Author contributions / authorship statement | needs_review |  | no author-contribution statement |
| IN4 | Academic integrity | Duplicate publication or data/text/image reuse signals visible in the material | issue | F01 |  |
| CN1 | Citation norms | In-text citations and reference list correspond | pass |  | [1]-[3] resolve; all entries cited |
| CN2 | Citation norms | Reference metadata complete and format consistent | pass |  | consistent numeric entries |
| CN3 | Citation norms | Statements attributed to the right source (no misattribution / secondary citing) | issue | F04 |  |
| PD1 | Privacy and data | No identifiable personal information (names, initials, exact dates, IDs, locations, faces) | pass |  | no personal data (bench study) |
| PD2 | Privacy and data | Data availability statement and stated access restrictions | issue | F03 |  |
| PD3 | Privacy and data | Use of restricted / unpublished / third-party data is authorised | not_applicable |  | no third-party or restricted data used |
| CP1 | Copyright and licences | Reproduced/adapted figures, tables or images credited with permission/licence | issue | F02 |  |
| CP2 | Copyright and licences | Software, code and datasets cited with version/licence | needs_review |  | spreadsheet program named without version |
| ET1 | Research ethics | Ethics approval with committee name and approval number (if humans/animals) | not_applicable |  | no human or animal participants |
| ET2 | Research ethics | Informed consent (or a justified waiver), including guardians for minors | not_applicable |  | no participants |
| ET3 | Research ethics | Trial registration for clinical trials | not_applicable |  | not a clinical trial |
| ET4 | Research ethics | Risk/benefit and vulnerable-group statements consistent with the actual design | not_applicable |  | no participants |
| SB1 | Submission requirements | Target journal/conference guideline items mapped to the manuscript (not_applicable if none supplied) | not_applicable |  | no target-journal guideline supplied |
| SB2 | Submission requirements | Reporting guideline for the design followed or cited (CONSORT/STROBE/PRISMA/ARRIVE/...) | not_applicable |  | no reporting guideline covers battery bench tests |

## Uncertainties and limits

- {'type': 'needs_review', 'kind': 'check', 'id': 'IN2', 'title': 'Funding statement present and consistent with acknowledgements/role of funder', 'why': 'no funding statement in the declarations; may be omitted by the excerpt'}
- {'type': 'needs_review', 'kind': 'check', 'id': 'IN3', 'title': 'Author contributions / authorship statement', 'why': 'no author-contribution statement'}
- {'type': 'needs_review', 'kind': 'check', 'id': 'CP2', 'title': 'Software, code and datasets cited with version/licence', 'why': 'spreadsheet program named without version'}
- {'type': 'material_limit', 'detail': "EX-P07: figure image not viewable; only its caption was reviewed: Fig 1. Cell construction diagram reproduced from the supplier's datasheet."}
- {'type': 'scope', 'detail': 'Judged only from the supplied material; cited papers that were not supplied are not read, so citation-support judgements about them rely on the reference entry and the citing sentence and are marked needs_review.'}
- {'type': 'scope', 'detail': 'Figures are images the model cannot view; figure content is judged from captions and text only.'}
- {'type': 'scope', 'detail': 'Retraction/correction status and journal policies are not looked up online; only what the material states is used.'}
- {'type': 'scope', 'detail': 'Out of scope: language polishing, translation, plagiarism/similarity checking, typesetting, re-analysis of raw data.'}