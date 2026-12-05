# Method, validation rules, limits and maintenance

## Pipeline

1. `kgtool.py init` - ingestion. Finds `case.json`, the corpus manifest (any `*manifest*.json` listing DOIs / source
   ids), every JSON file holding paragraph lists (combined index and per-paper files; `source_id` from the record, the
   enclosing object, the manifest's file list or the file name primary/secondary), publisher JATS XML (kept for
   formula-tolerant quote checks), md/txt. Duplicated paragraphs (combined index + per-paper file) are deduplicated;
   differing texts for one id are reported. Papers get aliases S1, S2... in manifest order, primary first.
   Paragraph ids are kept exactly as supplied and resolved inside one paper, so the same id in two papers never
   collides. Output: digests (< 7000 chars each), `terms.md` (abbreviation definitions per paper and
   abbreviations/technical tokens present in every paper = alignment candidates), early `result.json`.
2. The agent writes a line-based spec (SKILL.md). Reading and judgement stay with the model; bookkeeping,
   verification, alignment, querying and export are deterministic code.
3. `kgtool.py build` - parse, verify, align, query, export, report (below).

## Validation rules (kg_check.py)

ERROR (the build reports status partial until fixed):
- unknown or ambiguous paragraph id; quote not found in the cited paragraph or anywhere in the same paper;
- quote found only in another paper (**wrong-source citation**);
- a number in a label or condition that does not occur in the cited paragraph(s);
- an entity or relation without evidence; `(I)` without `reason=`; effect relations without a quote;
- a cross-paper relation of a type other than compared_with / consistent_with / contradicts / related_to / extends /
  cites / is_a, or one that does not quote both papers (**no cross-paper synthesis**);
- `merge` across papers of instance-level types (Population, Sample, Finding, Conclusion, Condition, Limitation,
  Hypothesis, Paper): the same words in two papers do not make the same cohort, specimen or result.

WARN: name/alias not found verbatim in the paper (possible hallucinated entity); unreviewed cross-paper candidates
(same name or alias, abbreviation of the other's name, near-identical wording); same name and type twice in one
paper (duplicate node); merging different types; merge evidence quoting one paper only; dataset merges.

Auto-repair (logged in the change log): a quote that sits in another paragraph of the same paper is re-anchored.

## Alignment model

Nodes are written per paper (`S1.m1`, `S2.m4`). `merge` unions members into one canonical node whose id is the
earliest member's id (so ids from the first paper survive an update) and whose aliases are the members' names.
Edges are remapped to canonical nodes but keep their own paper, conditions and evidence: a merged metric node can
carry two `no_effect` edges from two trials with different n and protocols, never one pooled edge. `distinct` and
`related` become explicit `distinct_from` / `related_to` edges with the reason, so non-merges are queryable. Same-name
researchers in two manifests are reported as candidates, never merged on name alone.

## Incremental update

`update_log.json` replays the build paper by paper: v1 = first paper only (`graph_v1_S1.json`), then each added
paper's new nodes, nodes merged into existing ones (with the members that joined), kept-apart and related decisions,
new edges and conflict edges. `ids_preserved` asserts that every v1 id still exists unchanged. To add a third paper
later: put its material under `/input` (or `/app/work/material_extra/`), re-run `init`, append a `graph.kg.partNN.md`
with `S3.*` entities, alignment lines against existing ids, and rebuild; existing ids stay valid.

## Queries

`kg_query.py` evaluates expressions over the canonical graph (shared, node, from, to, rel=, type=, path, text,
compare, conflicts, added). Each result stores the subgraph, per-edge evidence, `undetermined` items (inferred,
hedged, secondary-report and cross-paper edges; gaps mentioning the nodes) and `no_result` when nothing matches.

## Limits

- Extraction quality depends on the agent's reading; the code verifies grounding (quotes, numbers, sources, merge
  types), not completeness. Coverage hints (`UNCITED result paragraph`) point at result paragraphs with statistics that
  no node cites.
- Quotes are matched after normalisation (case, quotes, dashes, spacing); formula-tolerant matching ignores
  punctuation and symbols, so a quote that differs only in a symbol is accepted (marked as such).
- Figures are captions only: values that exist only in images or supplements are listed as gaps, not inferred.
- Previews use graphviz `dot` when installed, else a built-in matplotlib layout (paper S1 | shared | paper S2 columns).

## Maintenance

Pure Python 3 standard library for all logic; matplotlib or graphviz
only for previews. Self-check: `bash tests/run_selftest.sh` (builds the synthetic example and checks the outputs).
Extend the vocabulary in `kg_spec.py` (ENTITY_TYPES, REL_TYPES) and the cross-paper rules in `kg_check.py`
(INSTANCE_TYPES, CROSS_OK).

## What is new, and where the boundary lies

| capability | plain agent | this skill | where |
|---|---|---|---|
| a valid result at any time | depends on the run finishing | early result.json, deterministic build | scripts/kgtool.py |
| every node/edge bound to source_id + paragraph_id + verbatim quote | not enforced | enforced by code; independent re-check available | tests/score_run.py |
| wrong-paper citations | no check | refused (quote found in the other paper -> ERROR) | kg_check.py; exception table in README |
| cross-paper fusion of samples/results | no check | refused by type rules | scorer field `cross_paper_fusion_edges` |
| alias alignment with recorded reasons | no record | merge / distinct / related lines; unreviewed candidates flagged | kg/alignment.csv |
| queries answered from the graph | none | executed by code, empty results reported as no_result | kg/queries.json |
| incremental update with stable ids | none | v1 (first paper) snapshot + update log, ids_preserved asserted | kg/update_log.json |

Boundary versus existing tools [I]: a general chat model can list entities but does not verify quotes or keep paper
provenance per edge; reference managers (Zotero etc.) store bibliographic metadata, not claim-level relations;
graph databases (Neo4j, RDF stores) store and query graphs but do not extract or ground them - this skill exports to
them (`graph.cypher`, `graph.ttl`, `graph.graphml`) rather than replacing them. Out of scope: reading figure pixels,
supplementary data, full-corpus (hundreds of papers) entity resolution, ontology mapping to external identifiers.

## Scope and semantic preservation (1.2.0)
The input task determines which nodes, relations and comparisons are needed. Training, validation and test-set
relations remain distinct during normalization. Statistical non-significance preserves its limited meaning through
separate relation types. Node summary exports retain inferred and secondary-report labels. Complete case metadata is
provided in bounded UTF-8 chunks so long task constraints remain accessible.

## Conflict, relation typing, query scope and totals (1.3.0)

- An edge whose evidence paragraph carries a `kind=conflict` gap is exported with `strength=source-conflict` and the gap
  text in its reason, so a self-contradictory sentence never reads as a settled fact in claims or query answers.
- `ARITHMETIC` build hints list author statements of differences, ratios or thresholds in cited evidence; the curator
  recomputes them from the table values and records a mismatch as a conflict gap.
- `input_to` separates "supplies the model" from `part_of`; WARNs flag `cites` without a Paper endpoint and `part_of`
  used for data or preprocessing.
- Queries accept ` ; ` unions; a multi-paper question answered from one paper produces a scope warning.
- Reported totals count exactly the delivered node/edge arrays; author metadata is counted separately.
