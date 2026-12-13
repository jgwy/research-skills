---
name: nanopub-assertion-builder
description: "Required for every nanopublication 构建 (nanopublication builder) case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Extract or revise scientific nanopublications: atomic assertions, minimal sufficient verbatim evidence, source provenance, faithful qualifiers and machine-readable export. Use for Nanopublication, 阅读14, 纳米出版物, claim decomposition, evidence binding and assertion validation from /input/case.json. Includes a source index and TriG/N-Quads/JSON-LD/CSV exporter."
---

# Evidence-first nanopublications

**Start here.** Read this whole file before any other tool call on the case, then follow its steps in order with the bundled scripts; do not hand-build the deliverables or write your own generator scripts.

Produce the assertions requested by the case, each with its source and the evidence that supports its exact meaning.
The model decides scientific entailment; the Python kit handles indexing, quote offsets, field checks and exports.
Use `/skills/weekly-skill/scripts/npkit.py` (or this skill directory's `scripts/npkit.py`). Work in `/app/work`.

## Query a delivered assertion

A publication has its original identifier as dct:identifier in the head graph. Its IRI encodes the full UTF-8 identifier, so long IDs, punctuation and non-Latin study labels stay distinct. Run `python3 scripts/np_query.py /app/output/nanopubs.jsonld --id "original identifier"` to follow its head to the actual assertion and provenance graphs and list its own statement, paragraph, exact words and character offsets. Omit --id to list the archive. These local temporary IRIs do not claim public registration.

## Workflow

1. `python3 /skills/weekly-skill/scripts/npkit.py init`
   Read each `/app/work/case_*.txt` separately for the complete task, contract, scope and metadata.
   This also saves an early partial result. Never concatenate several reading chunks into one tool output.
2. Read indexed material with `show 1`, `show 2`, etc. For a long paper use `outline 1`, then `get ID ID ...` for
   requested passages and the methods/results needed to interpret them. Read the whole requested scope.
   `layout P` exposes PDF table rows as `<file>-p<P>-layout` blocks; include the relevant header with a row quote
   when column meaning matters. Each printed chunk fits the tool output limit.
3. Write `/app/work/assertions/batch01.json`, `batch02.json`, etc., each a JSON list of at most 10 assertions.
   Keep reasoning before each write brief; write the actual batch directly. The 16,384-token response limit includes
   reasoning. Save the first batch promptly, then continue by source section.
4. Write `np_meta.json` (format below, including `scope_conditions`), then
   `python3 /skills/weekly-skill/scripts/npkit.py check`
   Run it once after all batches. Correct ERRORs and substantive WARNs (always W-ANTECEDENT, W-REQUIRES,
   W-NUM-QUOTE, W-TRIPLE, W-OVERHEDGE, W-UNCOVERED, W-SCOPE-WIDE) in one replacement batch with the same ids; later files replace
   earlier ids. For W-ABSTRACT-ONLY, read the listed body sentences: when one states the same result, add it to
   `link_evidence` in `np_meta.json` (no batch rewrite needed); ignore candidates that do not. Re-check once.
   Compare each final statement and triple with its cited evidence using the rules below.
5. `python3 /skills/weekly-skill/scripts/npkit.py build`
   It writes result.json and all exports. Fix an actual build error once, then finish with the status and files.
   At 600 seconds finish the current batch and build. Budget: aim for <= 35 tool calls in total (hard limit 64
   requests, 900 seconds). This file is the complete interface: do not open `reference/`, `docs/` or `scripts/`
   source, do not inspect output files with ad-hoc scripts, and do not write extra report files; build already
   writes the readable reports. Put any processing notes in `np_meta.json` `change_log` before build.

## Scope and atomicity

The case's passages, questions and output shape determine coverage. A paragraph list defines the required scope,
with context read as needed. Represent each required paragraph by its distinct scientific assertions or a
`coverage_notes` explanation. For a whole-paper request, cover principal findings, central null results, key
comparisons, author conclusions, stated limitations and the method conditions that make them interpretable.
Use as many assertions as this requires; there is no target count. Background and individual table cells become
assertions when they answer the task or are needed to interpret a central result.

One assertion has one proposition and one condition set. Split independently testable outcomes and the author's
interpretation of them. Keep an estimate, its unit, uncertainty and comparison together. A regression row's
coefficient, confidence interval and p-value describe the same estimate. Retain opposing source statements as
separate assertions linked by an explicit conflict; include the conflict in the summary as well.

## Semantic decisions

For each assertion check whose claim, about which entity, what relation, under which conditions, with what certainty:

- Preserve identity, direction, comparator, time, setting, population, units and procedural order. Locate each
  number's group and variable. Quote table headers and method context as additional evidence when needed.
- Start with the shortest source clause that states the proposition, then paraphrase conservatively. Copy enough
  evidence to establish subject and relation; add a span for an antecedent, condition or statistic. Evidence length
  follows sufficiency. The evidence set must stand alone: a reader who sees only these spans must recover the whole
  assertion. If a span refers back ("This pattern held in both groups ...", "It was then repeated ...", "Such
  samples ..."), add the earlier sentence that defines the referent as another evidence item. Every number, bound or
  condition in the statement or qualifiers must appear in a quoted span, not only elsewhere in the paragraph.
- Statement, triple and qualifiers express the same proposition. Each condition in the statement (tolerance such as
  "within the stated tolerance", comparator, range, setting) also appears in `qualifiers`, and the subject names the
  entity the source attributes the property to (e.g. "simulated peak heights at 20 °C", not "peak heights").
- Keep the source verb. The subject is the scientific entity (method, model, sample, quantity), not "the authors" or
  "this paper", unless the claim is about what the authors did; the object is an entity, value or comparator, never a
  verb phrase ("compared with the reference", "could be improved", "shows ..."). A method/model/study that uses or is built from data or components: `uses`. `used_for`:
  the purpose a method serves. `requires`: only when the source states necessity (need, require, must, necessary,
  only if). `enables`: only when the source says the subject makes something possible.
- Validity conditions travel with the conclusion. When the source limits a conclusion (e.g. "for the dose
  range tested", "for adults over 65", a sample or setting), record it once in `np_meta.json`
  `scope_conditions` with `applies_to` listing EVERY assertion that states or restates that conclusion (abstract,
  results, discussion, conclusion). Check/build then add the condition to each one's `qualifiers.condition` and its
  quote as a `scope_condition` evidence item (context, not support). A separate limitation assertion is added as well,
  not instead. Study-wide framing (assay type, material origin, overall range of the study) is not a scope condition:
  state it once in `study_conditions` (written to result.json, attached to no assertion; W-SCOPE-WIDE flags a
  condition attached to more than 6 assertions).
- A comparison ("compared to", "agrees with", "differs from") uses a comparison/model predicate, not `uses`. Keep an
  achieved result and the authors' hope or plan in separate assertions; each conclusion sentence of a required
  paragraph (including "shows the approach is practical"-type statements) gets its own assertion.
- Preserve negation and hedges. A non-significant test establishes that a difference/association was not detected:
  use `no_significant_difference` or `no_detected_association` with test details. Use `no_effect_on` for an explicit
  supported no-effect claim, and `similar_to` when similarity/equivalence is actually stated. Observational findings
  use association predicates. Author causal speculation remains a hedged interpretation.
- Use `claim_type: background` and evidence `type: background_citation` for a claim attributed to another study.
  Read the sentence's subject and verb to decide attribution, including sentences with in-text citations.
- An author inference uses `claim_type: interpretation` and evidence type `indirect`. Modality follows the source
  wording, not the claim type: `hedged` only when the quoted sentence hedges (may, suggest, likely, indicate,
  consistent with, cannot be ruled out), `speculative` for hopes and plans, otherwise `asserted` (e.g. "matches
  the reference values", "the model reproduces the observed trend" are asserted). Keep your own mechanisms or appraisal out of extracted claims. Record uncertainty when it changes
  interpretation or marks an unresolved requirement.
- When the results/discussion/conclusions restate an abstract claim, cite that body sentence as evidence too (the
  abstract alone caps confidence at medium); `check` lists candidate body sentences (W-ABSTRACT-ONLY) and
  `link_evidence` attaches a confirmed one. Do not write "supported by P0xx" in confidence_basis without quoting P0xx.
- Confidence concerns support for this formulated claim in this material. Explain any ambiguity or source conflict
  that limits it. A successful quote-location check establishes where words occur; semantic support is your judgment.

## Assertion input

Statements follow the task language. Evidence preserves the source language. A source-language statement may
instead have `gloss` in the task language. Omit unused fields and empty qualifier keys.

```json
[{"id":"A1","statement":"One atomic proposition with original scope and hedge.",
  "subject":"source entity","predicate":"has_value","object":"reported value",
  "qualifiers":{"measure":"reported measure","population":"reported population","value":"reported value","unit":"reported unit"},
  "polarity":"positive","modality":"asserted","claim_type":"measurement",
  "evidence":[{"paragraph_id":"source id","quote":"exact source words supporting this proposition","type":"direct"}],
  "confidence":"medium","confidence_basis":"Specific reason for the support assessment."}]
```

`claim_type`: finding, measurement, method, interpretation, limitation, background.
`modality`: asserted, hedged, speculative. `polarity`: positive or negative.
For a requested but unsupported conclusion use `support: not_found`, no evidence, and `uncertainty`.
For propositions split from one sentence, use `split_from` with its paragraph/sentence locator.

Predicates (definitions in `reference/relations.json`):
`increases decreases no_effect_on causes prevents mediates positively_associated_with negatively_associated_with
associated_with not_associated_with no_detected_association higher_than lower_than similar_to no_significant_difference
has_value predicts agrees_with disagrees_with contains part_of has_part is_a has_property has_limitation
detected_in not_detected_in uses used_for enables improves requires compared_with consistent_with
sufficient_for provides_basis_for`.
`compared_with`: a stated comparison without a verdict ("we compared X to Y"). `sufficient_for`: "is sufficient"
(not necessity). `provides_basis_for`: groundwork/foundation, not an achieved capability. `consistent_with`:
"consistent with zero/X within uncertainty". `agrees_with` only when the source states agreement.
Comparison qualifiers identify measure, condition and comparator explicitly.

Write `/app/work/np_meta.json` before build:
```json
{"summary":"A concise answer to the task, including material conflicts affecting its conclusion.",
 "metadata":{"authors":{"value":"authors copied from material","origin":"file and location"}},
 "coverage_notes":[{"paragraph_id":"id","note":"reason no distinct assertion is needed"}],
 "scope_conditions":[{"condition":"limit as stated","paragraph_id":"id","quote":"exact sentence stating it","applies_to":["A3","A9"]}],
 "study_conditions":[{"condition":"study-wide setting","paragraph_id":"id","quote":"exact sentence stating it"}],
 "link_evidence":{"A5":["P-ID S2"]},
 "change_log":[{"step":"what was done","detail":"passages read, batches, fixes after check"}],
 "uncertainties":[{"item":"specific unresolved issue","type":"not_reported","location":"id"}]}
```
Metadata comes from supplied material with its origin. `init` already reads the case.json and material.json source
blocks (title, authors, DOI, URL, license) and derives the journal from a known DOI prefix with that origin; keep those
values, add only what the text states (e.g. a printed citation line). `version` is the paper's version (preprint,
version of record); the input's `material_version` is a separate field. Missing fields stay null. Name the material/sections checked
for a requested absent field. Distinguish unreadable or missing input from a field the readable paper omits.

## Checks and outputs

ERRORs cover invalid JSON, unknown paragraph/predicate, missing fields, absent quotes/evidence and untraceable numbers.
WARNs flag possible compound claims, hedge/negation, attribution, scope and wording overlap. Resolve their meaning
against the source. `check` refreshes partial result.json.

`build` writes all contract keys and inline assertions in `result.json`, full records in `claims`, readable
`nanopub_report.md/.html`, `nanopubs.trig/.nq/.jsonld`, `assertions.csv`, `evidence.csv`, `qc_report.json` and
reproducibility files. Use the computed status and state unresolved limits. Finish after a successful build unless
an actual content issue remains.

Scans: init tries OCR; retain OCR uncertainty. Figure-only evidence: use text/caption claims with an explicit
uninspected-figure limit. A kit failure requires a partial result.json with case_id, all contract fields, usable
assertions and the failure reason. Supporting docs and synthetic examples are in `docs/`, `reference/`, `examples/`.
