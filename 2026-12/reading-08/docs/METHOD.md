# Method: what the skill adds to a base agent, and where it stops

## Problem chosen
Of the five directions in the topic (assertion splitting, evidence binding, source metadata, quality checking,
reuse), the skill targets the chain **atomic assertion -> minimal verbatim evidence with exact offsets ->
provenance with origins -> validated nanopublication export**, with machine-checkable locations and serialization. Semantic entailment remains a curator decision.

## Components
1. **Sentence-level source index** (`init`): any material.json shape (organiser paragraph ids kept), PDF via
   pdftotext/PyMuPDF with header/footer removal and an OCR fallback, DOCX, JATS/XML, text. Each block gets sentence
   spans, a section role and a CITES-OTHERS flag. Paged reading keeps every tool output under an 8 KB
   limit, so the agent never loses half of a paragraph.
2. **Provenance with origins**: title, authors (citation line and full author line for PDFs), year, journal, DOI,
   dates, licence, version, each with the place it was read from; absent fields stay null and become
   not_reported uncertainties. This blocks the most common silent error: metadata filled in from memory.
3. **Assertion model**: statement + subject / predicate / object, predicate from a 36-relation controlled vocabulary
   with definitions and causal/associative groups, qualifiers (measure, condition, population, value, unit,
   statistic, comparator), polarity, modality (asserted/hedged/speculative), claim type, split_from.
4. **Evidence binding**: the agent copies a minimal quote; the kit finds it in the cited block with a
   character-level normalising matcher, exports the exact source substring and its char offsets and sentence
   number, and points to the right block when the quote is in another paragraph.
5. **Rule-coded QC** (reference/RULES.md): 7 error and 20 warning codes covering verbatim evidence, numbers,
   vocabulary, atomicity, hedges, negation, causal vs associative wording, secondary citations, subject/support
   mismatch, minimality, duplicates and required-scope coverage. Open findings are carried into `uncertainties`.
6. **Support confidence**: retain the lower of the curator assessment and the deterministic location/heuristic score.
   A successful lexical check cannot raise a curator's lower confidence. Both reasons remain visible.
7. **Exports from one quad list**: TriG, N-Quads and JSON-LD (identical quads; nanopub Head / assertion /
   provenance / pubinfo graphs), re-parsed line by line (and with rdflib when installed); flat CSV tables; a
   readable report; result.json mapped onto whatever output_contract keys the case uses.
8. **Run discipline**: skeleton result.json at the first call, partial refresh at every `check`, time warnings at
   380 s and 480 s, batches of <= 10 assertions (a single large JSON write can take minutes and hit the 16 k
   token cap).

## What the scripts add to a plain agent
| capability | plain agent | skill |
|---|---|---|
| valid result at any time | depends on the run finishing | skeleton at init, refreshed at every check |
| exact evidence offsets | writes its own extractor each run | kit matcher with char offsets |
| controlled relation per assertion | free-text relations | 36-relation vocabulary, checked (E-PREDICATE) |
| parseable nanopublications | hand-written serialisation | TriG + N-Quads + JSON-LD from one quad list, re-parsed |
| reproducible confidence | free judgment | rules C1-C6 with listed reasons + agent level |
| metadata without guessing | may be filled from memory | every value carries its origin; absent = null + not_reported |
| rule-coded QC | none | 7 error + 20 warning codes, 18/18 seeded faults caught |

Reading, coverage of table values and extra consistency findings remain the agent's work.

## Boundary with existing tools
- **General chat model** (the base agent): it can extract claims, but it re-invents an extractor, a matcher and a
  serialiser each run and can run out of time. The skill fixes those parts so the model's budget goes into reading.
- **Nanopublication tooling** (e.g. nanopub-java, the nanopub Python library, Nanodash): these sign, publish and
  edit nanopublications that already exist. They do not extract assertions from a paper. The skill's TriG output
  uses temporary URIs and is meant as their input.
- **Reference managers / PDF readers**: they keep citations and highlights, but not atomic subject-relation-object
  assertions bound to character offsets.
- **Rule-only claim extractors**: they lack the reading and judgment of an LLM. The skill keeps the LLM for
  judgment and moves verification into deterministic code.

## Boundaries
- The kit does not decide what is true; the agent writes the assertions. The checks catch form and evidence
  errors, and flag semantic risks heuristically (false positives and misses are possible; warnings are reported).
- Text-only model: figures are covered through captions and text; image-only evidence is marked indirect.
- Nanopublication URIs are temporary (http://purl.org/nanopub/temp/); no signing or publishing is attempted.
- Cross-language support/subject checks are skipped when statement and source languages differ (use `gloss` for
  the instruction language and keep `statement` in the source language).

## Evidence
Validation and limits: `docs/EVIDENCE.md`.

## Scope-sensitive extraction (1.3.0)
The case request determines assertion count. Preserve one estimate with its interval and test; split independent
outcomes, conditions and interpretations. Non-significant comparisons and associations have distinct predicates,
so null test results retain their scope. Quotes must support the complete statement and triple, including attribution
and qualifiers.

## Table pages with Roman-numeral labels (1.4.1)
Table pages were detected by "Table <digit>" only, so a paper labelling tables "TABLE I/II/III" (IEEE style) got no
column-preserving layout blocks and its table cells could not be quoted row by row. Detection now also accepts
Roman numerals and supplementary labels ("Table S1"); no other behaviour changes.
