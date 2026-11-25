# Extraction and quality rules (npkit 1.4.1)

The rules are written so that two curators (or two runs) reach the same decision. Codes in brackets are the kit's
automatic checks; rules without a code are curator rules the kit cannot test.

## G. Granularity (one assertion = one checkable proposition)

- G1 One subject, one relation, one object, one condition set. If a sentence holds two results ("A increased X and
  decreased Y"), it yields two assertions with the same `split_from`. [W-COMPOUND: ';', 'whereas', 'while', 'but',
  ', and <verb>', > 45 words, >= 5 distinct numbers]
- G2 A result and its interpretation are separate: "X rose (finding), suggesting Y (interpretation, hedged)".
- G3 Do not split what must stay together to be true: a value with its unit, the condition under which it holds,
  the statistic that qualifies it, the population. These go into `qualifiers`.
- G4 Comparisons name both sides and the measure: subject `group A`, predicate `higher_than`, object `group B`,
  `qualifiers.measure`.
- G5 Lists of parallel measurements (e.g. one property at several temperatures) may stay in one `has_value` assertion only if the source
  reports them as one table row and they share subject and measure; otherwise one assertion per value.
- G6 Duplicates are merged: same subject, predicate, object and conditions -> one assertion with several evidence
  items. [W-DUPLICATE: Jaccard >= 0.8 on content words]

## E. Evidence binding

- E1 Verbatim: the quote is an exact substring of the cited block after Unicode/space/dash/quote normalisation.
  [E-QUOTE; W-QUOTE-NEAR if similarity >= 0.85 - the export then uses the exact source span]
- E2 Minimal sufficient: the shortest span that alone supports the statement; usually one sentence or clause.
  [W-EVIDENCE-LONG: > 70 words or > 80 % of a multi-sentence paragraph]
- E3 Complete: every number and condition in the statement or qualifiers appears in the quoted span.
  [E-NUM: not in the cited paragraph at all; W-NUM-QUOTE: in the paragraph but outside the quote]
- E4 Direct vs indirect: `direct` when the span states the claim; `indirect` when it supports it only by inference
  (explain in `uncertainty`); `background_citation` when the span reports someone else's work.
  [W-SECONDARY: citation marker in the evidence sentence of a direct finding]
- E5 Prefer results/tables over the abstract for quantitative claims; the abstract is a summary of them. Abstract-only
  support lowers confidence (C3).
- E6 Topic match: the evidence must be about the statement's subject. [W-SUPPORT: < 30 % of content words shared;
  W-SUBJECT: no subject word in the cited paragraph(s); skipped when statement and source languages differ]

## R. Relation and wording

- R1 The predicate comes from relations.json [E-PREDICATE]. Direction is always subject -> object.
- R2 Observational designs (cross-sectional, cohort, correlation) take association predicates; causal or effect
  predicates need a manipulation or an explicit causal statement. [W-CAUSAL both ways]
- R3 Hedges are preserved: "may/might/suggest/likely/可能/提示" -> modality hedged; author speculation -> speculative.
  [W-HEDGE]
- R3b Modality follows the source wording, not the claim type: an outright author conclusion ("matches the reference
  values") stays asserted even when claim_type is interpretation. [W-OVERHEDGE]
- R3c Evidence alignment: a claim stated in the abstract and restated in the body cites the body sentence too
  (candidates printed by check; attach with np_meta link_evidence). [W-ABSTRACT-ONLY]
- R3d Required scope is checked per sentence: every substantive sentence of a required paragraph is quoted or named in
  a coverage note with its S-number. [W-UNCOVERED]
- R4 Negative findings keep their polarity and use the negative predicates (not_associated_with, no_effect_on,
  similar_to, not_detected_in). [W-NEGATION]

## P. Provenance

- P1 Metadata only from the material: case.json `source`, material.json top-level fields, PDF front matter and
  citation line. Every value carries its origin. Missing values stay null and are listed as not_reported.
- P2 The paper IRI is https://doi.org/<doi> when the DOI is in the material; otherwise the given URL; otherwise a
  temporary IRI. No identifier is invented.
- P3 Version: the material/case version string when given; otherwise not_reported.

## C. Confidence (rule level, reproducible)

Start at high (3). Subtract 1 for each: C1 hedged/speculative modality; C2 only indirect/background evidence;
C3 abstract-only evidence; C4 an open evidence-support flag (QUOTE-NEAR, SUPPORT, ANTECEDENT; wording heuristics
such as NEGATION or HEDGE stay in qc_report.json and do not change confidence, 1.3.7). C5 any evidence error or no evidence -> low. C6 interpretation/hypothesis is at most medium.
Floor: low. The agent's own level is kept as `agent_level`; the basis lists every reason.

## S. Status

answered = build with 0 errors and every required paragraph covered; partial = errors left or scope missing;
insufficient_evidence = material readable but no assertion could be supported; input_error = no readable material.
