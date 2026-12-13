# Search coverage and miss analysis skill

Purpose: measure how much of a known reference set a literature search retrieved, say for every missed item which
run, query clause, field, date window or source caused the miss, and show whether supplementary searches really
reduced the misses. Works offline on saved responses (Crossref, Europe PMC, OpenAlex, RIS/BibTeX/CSV exports).

## Combined response exports

When the reference table is independent and one JSON file contains multiple runs, run `python3 scripts/snapshot.py bibliography.csv export.json --out results`. Use `--year-field` and an inclusive two-year `--years` window only for an explicit eligibility rule. The command accepts table records with reference identifiers and bibliographic metadata; the JSON may be a list of requests or an object with a runs list. Keep the original file and identifiers. For each record include the query, database, run ID, role, response status and returned items where available. A record identifier is interpreted in the context of its own run. Add explanations with `--notes` as described in SKILL.md. The tool directly emits the reference inventory, item-by-run matrix, match evidence, supplemental log and structured answer. Large inventories remain in CSV. Use docs/standard.md for native one-query-per-file workflows.

The identity sensitivity is a maximum matching problem: one unresolved returned identity can add at most one eligible work, and two copies of one DOI can add at most one hit. A failed query concerns the scope of an additional search. It cannot add a candidate to an estimate limited to existing returned identities. An unreported date remains provisional unless the investigator makes and documents an exclusion. Inspect substantial metadata contradictions before accepting a candidate. The script's exact title/first author/year route deliberately leaves uncertain near matches for adjudication.

## Files
- `SKILL.md`: the agent procedure (start here).
- `scripts/srclib.py`: record normalisation for Crossref / Europe PMC / OpenAlex / generic JSON, RIS, BibTeX, CSV;
  DOI and title normalisation; record matching; a boolean query evaluator (AND/OR/NOT, phrases, wildcards,
  `TITLE:(...)`, `term[tiab]`, `PUB_YEAR:[a TO b]`) with an explain mode; output-contract routing.
- `scripts/ingest.py`: inventory of `/input` -> `/app/work/records.json`, `sources.json`, `refgraph/`, `docs/`.
- `scripts/show.py`: paged viewer (records, JSON trees, documents, grep).
- `scripts/coverage.py`: `init` (draft plan), `run` (all deliverables), `local` (check the logic of a designed query on the supplied
  snapshot), `explain` (why a reference was or was not retrieved by a run).
- `examples/minimal/`: an invented example input, plan and illustrative output (marked EXAMPLE).

## Method
1. Reference set: selected from a supplied list (review reference list, included studies, expert list), merged
   for duplicates (DOI, then normalised title + year), each entry enriched with the richest copy of the same work
   found anywhere in the material (for abstract-level query checks). Frozen with a sha256 of ids, DOIs and titles.
   Exclusions (with their reason) keep their row and are reported in both denominators.
2. Hit matrix: each reference x run gets `hit` / `miss` / `needs_adjudication` with match level and rule.
3. Coverage: hits / eligible reference items, per run, per source, baseline union and after supplementary runs.
4. Attribution (per reference x run; one primary class per missed reference by a fixed precedence, so the class
   counts add up to the number of misses): the run's own query is re-evaluated on the reference's metadata. Failing date clause ->
   time_window; failing term found in a wider field -> field_restriction; failing term absent everywhere ->
   vocabulary_gap; NOT clause -> excluded_by_not; query matches but not returned -> ranking_or_page_cutoff (total >
   retained) or source_not_indexed; identifier problems -> identifier_anomaly; no metadata ->
   unresolvable_reference; no query text -> query_not_recorded; failed response -> source_error.
5. Supplementary gain: new reference hits per supplementary run relative to the union before it; a run with no
   new hits is reported as idle. Stop rule: stop when a targeted run adds nothing or the residual misses are of
   classes no query can fix.
6. Review: a deterministic sample of decisions is drawn; the checks the agent records in `plan.spot_checks` are counted (a
   model self-check, not a human second rater).

## Standalone usage
```
SK_INPUT=examples/minimal/input SK_WORK=/tmp/w SK_OUTPUT=/tmp/o python3 scripts/ingest.py
cp examples/minimal/plan.example.json /tmp/w/plan.json
SK_INPUT=examples/minimal/input SK_WORK=/tmp/w SK_OUTPUT=/tmp/o python3 scripts/coverage.py run
```
Requirements: Python 3.8+, stdlib only (pdftotext/tesseract optional for PDFs).

## Run records (`scripts/runlog.py`)

Every `result.json` carries three top-level lists, built by the kit from files and logged events (nothing to write):
`sources` (every input file: sha256 prefix, role, the query and date it states, record count, use), `uncertainties`, and
`change_records` (edits of `plan.json` / `notes.json` between two kit runs, reference-set merges, exclusions and repairs, adjudications, coverage movement per supplementary run). Rows state object,
before, after, reason, who (agent / kit rule / kit check) and the run step. An empty `change_records` means that no
such event happened. The lists are cut to a byte budget and are never dropped by the size cap; the full lists are in
`run_records.json`. A contract key that asks for one of them by name (for example `change_records`) gets the same rows;
content the agent wrote for such a key stays, and the kit rows then sit under `kit_<name>`.

## Limits
- Offline: no live database is queried; designed `local` queries are recommendations and never count toward coverage.
- Relevance-ranked sources (Crossref, OpenAlex) are approximated as "at least half of the terms occur".
- Attribution on a reference with title only (no abstract anywhere in the material) is labelled lower confidence.

## Input handling (srclib 1.1.0)
- A saved response stored inside an envelope with its request is unwrapped; the request URL gives source, exact
  query, page size, sort and filters. An envelope without a response body is a not-executed run.
- `coverage.py init` drafts one run per response file (failed ones as `executed: false`), names it after its file and
  attaches the protocol line that mentions it; search results never supply the reference set.
- A reference with an identifier but no title gets class `metadata_not_in_material`; a title found for the same DOI
  elsewhere in the material is used instead and flagged. A citation string is evaluated as text (lower confidence).
  A date clause is tested only when the year is known.
- Library / import-state files: `local_library` per reference and a cross table with the search hits in the summary;
  imports do not count toward coverage.

## result.json layout and size
Each output_contract key gets the matching kit section once (reference set, coverage, per-miss attribution with one
primary class per missed reference, supplementary gain, status); the generic `results` block is not repeated when the
contract keys already carry it. The agent's `notes.json` is embedded verbatim as `analyst_notes` and at the top of
`coverage_report.md`. `result.json` is kept under 80 KB (`srclib.cap_result`); only a very large case is shortened,
with an explicit "truncated ... full table in <file>" note, and the untrimmed result is kept in
`/app/work/result_full.json`.

## Joining separate source tables

Use `scripts/linked_tables.py PLAN --input INPUT_DIR --out OUTPUT_DIR` with the decision file shown in SKILL.md. The inputs remain read-only. The method is for a small number of independent actions with additive nonnegative costs. It maximizes distinct eligible recovery within budget, breaking ties by lower cost and then fewer actions.

| Decision key | Table fields |
| --- | --- |
| catalog | work_id, handle or id, plus doi, arxiv, pmid and title where present |
| seeds | seed_id or reference_id, with a persistent identifier in its own column or identifier_or_note |
| returns | record, local_id or id, plus available bibliographic identifiers and title |
| runs | run, phase (baseline or supplement), source, credits, state, returned_ids separated by spaces, commas or semicolons |
| inventories | Source name to exhaustive file, with local_id and publication identifiers |
| predicate | Source name to the local identifiers satisfying the baseline predicate without truncation |

For variant headers, add a mapping such as `"columns":{"works.csv":{"Publication":"work_id"}}`. The script collapses arXiv revisions only for work-level assessments. A unique full title that points to a different paper from the identifier triggers quarantine. A short title does not nullify a verified identifier. Set `allow_title_only` only if exact unique title matching is authorized. Source-specific date eligibility, scientific scope, diagnostic attribution and reasons are analyst decisions.

For eligible frozen works F, indexed works I, baseline returns B for that source and uncapped predicate matches M, the three fractions use denominators |F|, |F ∩ I| and |F ∩ M| respectively. A failed response contributes no verified records and leaves its state visible. The program records matched identifiers in evidence and never treats a diagnostic identifier as a returned publication.
