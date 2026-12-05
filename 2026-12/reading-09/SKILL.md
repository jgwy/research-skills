---
name: literature-kg-evidence
description: "Build a queryable literature knowledge graph from supplied papers: source-specific entities, directed relations with conditions, justified alias alignment, claim evidence and incremental updates. Use for 文献知识图谱构建 / literature knowledge graph tasks, including /input/case.json. Exports JSON, CSV, GraphML, RDF and an offline viewer with a contract-complete result.json."
---

# Source-specific literature graphs

Build the graph that answers the user's questions. Its nodes, edges and queries should preserve each paper's
objects, conditions and claim ownership. The model judges the scientific meaning; the kit matches locations,
checks structure, records alignment and executes queries. Use this skill's directory as `SK` (normally
`/skills/weekly-skill`). Python 3 is required; graphviz or matplotlib supplies optional previews.

## Read, curate, build

1. `python3 $SK/scripts/kgtool.py init` writes an early partial result and indexes the supplied material.
   Read `/app/work/kg/case_*.md` for the COMPLETE case and its output contract. Each file has its own tool call.
   Read the listed `digest_*.md` files and `terms.md`. Keep source responses bounded and locations easy to track:
   never concatenate several digest files into one shell output. Parallel reads are fine.
   Use the explicit requested scope; for a broad graph read both papers' methods, results, conclusions and limits.
   Paper aliases S1, S2, ... identify independent sources. The case's root DOI/authors describe S1 only.
2. Write compact spec files, one response per paper or major block:
   `/app/work/graph.kg.md` (title, S1 entities/relations), `graph.kg.part01.md` (S2),
   `graph.kg.part02.md` (alignment/cross-paper relations), `graph.kg.part03.md` (queries/gaps/notes).
   Add parts only when needed. Keep pre-write reasoning brief and each response below 16K tokens including reasoning.
   Use the format below. There is no node, edge or alignment quota; cover the requested scientific questions.
3. `python3 $SK/scripts/kgtool.py build` exports the graph, executes queries, checks locations and writes result.json.
   Fix errors and scientifically material warnings with small edits, at most two rounds. `UNCITED` hints identify
   passages to review for relevant missing results; they do not require nodes for unrelated passages.
4. Node/edge totals in any answer text come only from the `== build` line or `result.json` stats (they count the
   delivered arrays; author metadata is separate). Finish after a successful build with the main answer, status and artifact paths. At 600 seconds, finish the
   current spec and build. If incomplete, preserve the useful partial graph and explain the remaining requirements.
   Total budget: 64 requests / 900 seconds. Source-code reading and extra output rewriting are unnecessary unless
   an actual tool defect prevents delivery.

## Curate the meaning before the syntax

- Start from the case questions and the papers' principal findings. Include the methods, datasets/samples, metrics,
  comparisons, values and conditions needed to answer them. An extra node should add a distinct research object or
  proposition. Preserve central null findings and stated limitations. Keep a source disagreement visible in the
  graph and in gaps, with both locations.
- A Finding node represents a particular result under particular conditions. Its name retains direction, comparator,
  value/unit and author hedge; evidence must contain those elements or a second quote must supply the context.
  Use complete meaningful evidence clauses, as long as needed to establish subject and relation. A copied keyword
  alone leaves the connection unresolved. Number matching is a location aid; confirm which row/group it belongs to.
- A measuring method, instrument or metric `measures` a property; the property is `measured_by` that method,
  instrument or metric. Read the predicate in its declared direction, including when labels are translated.
- Read each edge as a sentence: source label + relation + target label + conditions. The cited evidence must support
  that sentence with the same direction and scope, identifying both actual endpoint referents in the quote or
  its immediately cited context. A paragraph describing sample collection, timing or equipment does not establish
  a computation or formula for another metric: add a formula-to-metric relation only where the source explicitly
  gives that formula and names its measurement target. Record a missing calculation as a gap. Likewise, a
  distribution/diagnostic finding connects to its stated diagnostic quantity, not an unrelated performance metric.
  Connect a method to the dataset it uses and its Finding to the comparison/metric it reports.
- Preserve training, validation and testing separately: `trained_on`, `validated_on`, `tested_on`, `evaluated_on`.
  Preserve the split/subset in `cond=`. Distinguish a dataset's public identity from a paper-specific split or cohort.
- A non-significant test uses `no_significant_effect`, `no_significant_difference` or `no_detected_association` with
  estimate/test in `cond=`. Use `no_effect` for an explicit supported absence-of-effect claim. Observational evidence
  uses `associated_with`. A model winning on one metric/dataset keeps those conditions on `outperforms`.
- Set `voice=author` for the paper's own statement and `voice=cited` for its report of another study. Decide from the
  sentence's attribution, including sentences that contain citations. Keep may/suggest/possible in names or cond=.
  `(F)` means you checked that the source directly states the proposition, `(S)` a faithful source summary,
  `(I)` your inference with `reason=`. Quote matching alone leaves this semantic decision to you.
- A numerical conflict requires the same metric, units, population/split, time point and experimental variant.
  Different metrics can have different changes simultaneously. Preserve the reported percent notation; only label
  a change as percentage points when the source does so or when an explicitly labelled subtraction establishes it.
- Source-internal conflict: when a sentence contradicts itself, its own table or another section, record a gap
  `kind=conflict` citing the contested statement FIRST, then the locations it disagrees with. For each edge whose
  specific proposition is affected, write `strength=source-conflict` and explain both reports in `cond=` or `reason=`.
  The kit warns about shared conflict context but preserves your edge-specific decision. A paragraph or table can
  contain an uncontested result beside a disputed one; split those Findings and qualify each independently. Read every comparison word by word: "the reference
  method gave a lower error than ours" says the reference method beats the authors' method, whatever the surrounding text expects. An unresolved direction is `compared_with` with `cond=` giving both readings; it is
  never a plain `outperforms`/`increases` fact.
- Arithmetic check: when the author states a difference, ratio or threshold ("more than 20%", "by 3%", "2-fold"),
  recompute it from the exact table/result values it summarizes. If they disagree (synthetic example: text says
  "yield rose by more than 20%" while the table gives 48% -> 57%, a rise of 18.75%), keep the author's claim as such and add a
  `kind=conflict` gap with both locations and the arithmetic. Also check an explicitly exhaustive partition against
  its reported overall quantity when the population, run and metric are comparable. If comparability is uncertain,
  preserve both reported values as a possible discrepancy with that uncertainty. The build prints `ARITHMETIC` hints.
- Relation types must match what the sentence states. `cites` is only a paper citing a work. `part_of` is only a
  named structural component. Data or a preprocessing step that supplies a model is `input_to`. A resource that a
  paper merely proposes for future work belongs in a Limitation/Conclusion node or a `related_to` edge with reason=.
  Keep a proposed future method, a requested validation and a present result separate; each connection needs the
  source clause that names that specific proposal or goal, rather than a different future-work paragraph.
  Two papers using the same resource differently: keep separate nodes, `related` alignment with the reason.
  Every merge, related and distinct alignment decision includes defining evidence from both endpoint papers.
  Compare the actual referents: a source dataset and its derived feature representation remain different objects.
  If no listed relation states the sentence faithfully, use `related_to` with reason= or omit the edge.
- Experimental variants are separate instances when inputs, features, treatment, comparator or evaluation setup
  differ, even if they share an architecture or acronym. Keep the baseline and each ablation on distinct Model or
  Intervention nodes named with their defining difference; attach each reported result to its actual variant.
  A general architecture node may relate them without pooling their results.
- Separate empirical outcomes with different measures or statistical tests into distinct Finding nodes. A shared
  sentence or table does not transfer a p-value, uncertainty, condition or conflict from one outcome to another.
- Resolve attribution within the quoted context: a previous-study author's name, a review's threshold and the
  current authors' result identify different claims. Quote the clause naming the attribution, or include a second
  context quote. Keep implementation/registration dates distinct from publication metadata.
- Merge only the same referent with explicit evidence. Shared spelling of a model name may identify an algorithm,
  while independently trained model instances remain distinct. Study cohorts, sample groups, conditions and
  findings stay paper-specific. If uncertain, retain distinct nodes and a related decision with its reason.
- Cross-paper comparisons preserve separate results and conditions. Use `(I) reason=...` and quote both sources.
  `contradicts` requires the same question and comparable conditions; a different population or missing outcome
  is usually a comparison with that difference stated.

## Spec interface

Fields are separated by ` | `. Evidence is `@paragraph_id "verbatim words"`; multiple evidence items may follow.
On a cross-paper line use `@S1:paragraph_id` and `@S2:paragraph_id`. Copy actual ids from digests.

```
title: <graph title in the task language>
language: en
## entities
S1.m1 | Model | <source model name> | alias=<abbreviation> | voice=author | @P004 "exact defining words"
S1.d1 | Dataset | <dataset name and split> | @P006 "exact words for this dataset"
S1.f1 | Finding | <one result with conditions> | (F) | @P015 "exact result clause"
## relations
S1.m1 -> S1.d1 | trained_on | cond=<training subset as stated> | voice=author | (F) | @P006 "exact relation clause"
S1.m1 -> S1.f1 | reports | cond=<metric, test set, comparator> | (S) | @P015 "exact result clause"
## alignment
merge S1.m1 + S2.m2 | basis=<same algorithm identity> | @S1:P004 "q1" @S2:P011 "q2"
distinct S1.d1 / S2.d1 | reason=<different cohorts or data subsets> | @S1:P006 "q1" @S2:P009 "q2"
related S1.m3 ~ S2.m4 | reason=<different variants of a broader family> | @S1:P005 "q1" @S2:P012 "q2"
S1.f1 -> S2.f3 | compared_with | (I) reason=<what is comparable and what differs> | @S1:P015 "q1" @S2:P020 "q2"
## queries
Q1 | <question about these papers> | <expression>
## gaps
- <specific unresolved requirement or conflict> | kind=not_reported|missing|conflict|unclear @S2:P014
## confirm
- <specific ambiguity needing human review, if any>
## notes
- <explicit task requirement> -> <node/edge/query ids meeting it>
```

Entity types: Task, Method, Intervention, Model, Dataset, Instrument, Material, Sample, Population, Metric,
Property, Condition, Finding, Conclusion, Limitation, Hypothesis, Concept, Organization.
Papers/authors are added from supplied metadata. Stable ids use `<source>.<letter><number>`; never renumber.
Task-language labels may use source-language aliases. Quotes always preserve source wording.

Relations: uses, applied_to, measures, measured_by, trained_on, validated_on, tested_on, evaluated_on, studies,
addresses, compared_with, outperforms, underperforms, increases, decreases, no_effect, no_significant_effect,
no_significant_difference, associated_with, no_detected_association, causes, affects, predicts, supports,
contradicts, consistent_with, part_of, has_part, input_to, has_property, produces, reports, defines, depends_on, limits,
extends, derived_from, cites, is_a, related_to. Definitions: `docs/SCHEMA.md`.

## Queries and deliverables

Execute the queries the case asks for (otherwise at least three useful scientific queries). Examples:
`shared type=Metric`; `node S1.m1 depth=2`; `from S1.m1 rel=trained_on,tested_on`; `to S2.o1`;
`rel=outperforms source=S2`; `type=Finding source=S1`; `path S1.m1 S2.o2`; `text <words>`;
`compare S1.o1` (per-paper evidence kept separate); `conflicts`; `added S2`.
A question about several papers must return results from each paper: join one expression per paper with ` ; `
(`from S1.m1 rel=trained_on,tested_on ; from S2.m1 rel=trained_on,tested_on`) or use an unscoped `rel=` query.
The build prints `WARN` when such a question returns one paper only; fix the expression.
The graph engine records the actual returned nodes/edges and evidence. An empty answer includes the scope checked;
interpret it as no supported edge in the extracted graph. Use a comparison/query only when relevant to the task.

`build` produces `kg/graph.json`, node/edge/evidence/alignment CSVs, GraphML, RDF, Cypher, editable spec files,
`kg/queries.json`, incremental snapshots/update log, an offline HTML viewer and available previews; `kg_report.md`
and contract-complete `result.json` include nodes, edges, evidence and query answers inline. The status describes
completion of the requested graph with structural checks; explicit gaps and semantic uncertainty remain visible.

No manifest: input files become separate sources. PDF-only input: extract with
`pdftotext -layout FILE /app/work/material_extra/<name>.txt`, then init again; record the transformation and locator
limits. Missing/unreadable sources: build what is supported and record the missing requirements. Quote/paragraph
errors: repair from the named source, preserving source identity. Figure pixels, supplements or raw data absent
from the package remain explicit limits. Tools that fail require an honest partial result with all contract fields.

Change log and limits: `docs/REVISION.md`, `docs/EVIDENCE.md`.

## Source-linked exports

Turtle contains standard reified statements with rdf:subject, rdf:predicate and rdf:object. Follow prov:wasDerivedFrom on a statement to retrieve every quote, its paper ID, paragraph and verification status, including records with several passages.
