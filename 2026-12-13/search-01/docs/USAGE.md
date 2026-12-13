# Usage, method and limits (literature-search kit 1.5.4)

## Purpose and scope

An offline, source-bound literature-search toolkit for agent runs: the case supplies saved database responses
(Crossref, Europe PMC, PubMed E-utilities, OpenAlex, Semantic Scholar, arXiv Atom, generic JSON/CSV record lists,
edge tables) and documents (PDF, text, HTML/JATS XML). The kit turns them into one deduplicated, traceable work list
that the agent ranks and explains. It does not call live APIs, does not read images and adds no literature.

Requirements: Python 3.8+ standard library. Optional: `pdftotext` (poppler) or PyMuPDF for PDF documents; without
them a PDF is listed as unreadable. Install: copy the folder; no packages. Paths default to `/input`,
`/app/work`, `/app/output`; override with `SK_INPUT`, `SK_WORK`, `SK_OUT`.

## Commands

| command | reads | writes | purpose |
|---|---|---|---|
| `prepare [--input --work --out]` | every file under input | `work/sk/state.json`, `INDEX.txt`, `docs/*.txt`, templates, draft `result.json` | inventory, parse, dedup |
| `show [W001 ...] [--list] [--grep RX] [--file F] [--doc F --find RX]` | state | - | look at works, responses, documents |
| `search --all 'a\|b' 'c' [--not 'x'] [--round R1 --subq Q1 --note ...] [--fulltext]` | state | `work/sk/query_log.json` | one logged local query round (AND of OR-groups); new vs cumulative hits |
| `rank [--criteria F] [--fulltext]` | `work/criteria.json` | `work/sk/rank.json` | transparent facet scoring and kit-rule labels |
| `graph [--seeds W001 doi ...] [--path W017] [--max-hops 3]` | state | `work/sk/graph.json` | citation edges, backward/forward 1-2 levels, co-citation, coupling, paths |
| `delta --previous GLOB --current GLOB --window-start D --window-end D [--tz]` | state + raw previous files | `work/sk/delta.json` | incremental classification inside a window |
| `coverage` | state | `work/sk/coverage.json` | per-database works, unique works, overlaps, per-database field fill rates and systematically missing fields, merges |
| `finalize` | `work/decisions.json` + all of the above | `output/result.json`, `candidates.csv`, `all_works.json` (every work, complete), `report.md` (+ `citation_edges.csv`, `citation_graph.dot`/`.png` after `graph`) | merge, verify, map output_contract |

All terminal output is capped at ~3.5 KB; full tables are in `work/sk/`.

## Records, works and locators

- Record: one bibliographic item in one response, with `locator = file::$.json.path` (e.g.
  `responses/crossref_page1.json::$.response.message.items[3]`). Documents use `file::$`.
- Work: a cluster of records judged to be the same paper. Merge evidence per work (`merge_evidence`):
  `shared_id doi:...` (also PMID, PMCID, arXiv id without version, OpenAlex, S2), `title+year+first_author match`
  (identical normalised title, years within 1, same first-author family name, no DOI conflict),
  `version link: relation has-preprint` (Crossref relations) or one-preprint same-title pairs.
- Kept apart for review: same normalised title with different unlinked DOIs (`version_links_not_merged`), title
  token Jaccard >= 0.75 (`possible_duplicates`).
- Field precedence: crossref > europepmc > pubmed > openalex > semanticscholar > arxiv > publisher > document >
  generic; the published version before its preprint. `field_source` names the record each field came from;
  disagreements (year, DOI, title, venue, author count) are listed as `conflicts`.
- Field crosswalk: `docs/FIELD_MAPPING.md` (raw path and semantics of every unified field per database; also written
  into result.json as `field_mapping`). Every conflict records the `kept` value, the record it came from (`kept_from`)
  and the precedence `rule`. Crossref organisation authors (`author[].name`) are kept as `[group] ...` after the
  persons and never used as the first-author match key.
- Flags: `preprint` (posted-content, PPR, preprint DOI prefixes), `data_paper` (data-journal venue or data-descriptor type), `conference_abstract` (meeting-abstract venue or type), `thesis_or_repository`, `retracted`, `retraction_notice_for:<doi>`,
  `correction_for:<doi>`, `retraction_type`, `correction_notice`.

## Scoring rule (rank)

score = sum over facets of weight x best match (2 in title, 1 in abstract, 0.5 in document text with `--fulltext`)
+ bonus (abstract present 0.2, >1 source 0.2, log10(1+citations)/6 up to 0.5). Labels: `exclude` on an exclusion
term, year/type rule or retraction flag; `maybe` when a required facet is missing but another facet matched;
`include` when all required facets match and the facet score is at least half the maximum. Ties: year desc, id.
The agent's decisions override labels; every override keeps its reason and verbatim evidence.

## Criterion checks and judged ranking (1.4.0)

The keyword score above only orders the reading queue. The screening decision is made per work against explicit
criteria (`criteria.json` -> `criteria`: id, text, required, weight) taken from the case's labelling standard:
- every decision carries `checks` {criterion id: yes | no | unclear} plus a verbatim title/abstract quote;
- derived label: any required criterion `no` -> exclude; all required `yes` -> include; otherwise maybe (human check);
  a label that differs from its checks is reported in `kit_checks` unless the decision gives `override_reason`;
- judgment_score = weighted share of criteria met (unclear = half), 0-1;
- order (when the agent gives none): label, tier (core > method > background), judgment_score, confidence
  (high > medium > low), keyword-match rank, year (newer first), work id; ties are listed with the key that resolved them;
- k = the case's cap, else the number of included works;
- `ranking_audit`: works whose keyword rank and judged rank fall on different sides of k (keyword false positives
  demoted, under-ranked relevant works promoted) and labels that disagree with their checks;
- for cases with <= 40 works every work must be judged (all-record screening); finalize lists any left out.

## Case texts, exports, opinions and input rankings (1.5.0)

- **Case texts.** Markdown files, and text files named like a protocol, criteria, standard, guideline, notes or
  query log, are the case's own instructions. They are not candidate papers. `prepare` prints them in full, and
  they never become works. A text file with a PMID, DOI or abstract layout is still read as a document.
- **Reference-manager exports.** RIS (`.ris`, `.enw`), BibTeX (`.bib`) and PubMed MEDLINE (`.nbib`, or `.txt`
  starting with `PMID- `) are parsed as `export` records. The rule that merges database records also merges these.
  Export fields have the lowest precedence, so a metadata variant (lower-case title, missing DOI, year one off)
  appears as a field conflict in `dedup_record`. Leading `#` lines of a CSV or export are kept as the file's note.
- **Screener opinions.** A CSV with reviewer, screener, opinion, label or decision columns and no title/rank column
  is an opinion table, not a record table. Each row is matched to a work by DOI, PMID, preprint id or exact title,
  and marked AGREE or DISAGREE. `screener_opinions` in result.json lists every row with its final label, rank and
  the agent's `adjudication`. Disagreements without an adjudication are listed in `uncertainties`.
- **Standard conflicts.** The agent records the conflict, the governing rule and the affected works in
  `standard_conflicts`. When a contract key asks for conflicts, `conflict_record` collects duplicates and versions,
  screener disagreements, standard conflicts and label-vs-check disagreements.
- **Input rankings.** A CSV with a title column and a rank or score column (for example a keyword-based legacy
  order) is kept as records and also compared with the final order. `input_ranking_comparison` lists the works
  that were demoted from, promoted into or kept in the top k, each with the reason.
- **k.** "k = N", "前 N 位" or "top N" in the instruction sets the top-k used by `ranking_method` and the
  comparison. It is not a cap: every record is still labelled. A cap applies only through case.json keys such as
  `max_results`.
- **Contract-key routing.** Specific keys are routed first:
  - comparison or legacy keys go to `input_ranking_comparison`;
  - opinion or disagreement keys go to `screener_opinions`;
  - conflict keys go to `conflict_record`;
  - rationale or reason keys go to `screening`;
  - evidence or log keys go to `evidence_record`;
  - standard or criteria keys go to `ranking_method`.

  Only then do the generic result and candidate patterns apply. This fixes `evidence_records` being routed to the
  results list.

## Graph

Edges come from Crossref `reference[].DOI` (kind crossref_reference_list), OpenAlex `referenced_works` (openalex_referenced_works), Europe PMC `citations`/`references`
responses (seed from `request.id`), Semantic Scholar `citingPaper`/`citedPaper`, edge tables (`citing/cited`,
`source/target`, `from/to`), and DOIs printed in a document's text (`doi_in_document_text`, weaker). Each edge keeps
up to 4 source locators. Unresolved targets are kept as `ext:doi:...` nodes (not results). Per seed: backward,
forward, level-2 both ways, co-citation counts (works cited together with the seed), bibliographic coupling (shared
references) and shortest undirected paths with per-hop direction and source.

## Delta (incremental tracking)

Previous snapshot = files matching `--previous` (their works plus every DOI/PMID/title string in the raw files).
For each work in the current files: `retraction_or_correction`, `retracted_item`, `already_seen` (key in snapshot),
`version_update` (seen work with a new identifier), `new`, `new_late_indexed` (published before the window,
indexed inside), `out_of_window_before/after`, `date_unknown`. Event date = index/created date when present
(Crossref `created`, Europe PMC `firstIndexDate`, OpenAlex `created_date`), else publication date. Window bounds
are inclusive at date granularity. Dedup key: published DOI > PMID > arXiv id > normalised title|year. The alert set
has a digest so a re-run with the same inputs can be shown to be idempotent; the new watermark is the latest index
date seen.

## result.json

`case_id`, `status`, `question`, `summary`, ranked results (each: work_id, label, tier, title, authors, year,
venue, DOI, PMID, type, source_dbs, source_locators, found_by_queries, relevance_reason, evidence, evidence_check,
score, matched_terms, flags, metadata_conflicts, versions, missing_metadata), excluded (reason, source),
evidence_record (method, every response with query/total/returned/status, dedup merges, criteria, ranking rule,
query rounds, plan, why the search ended), status_notes (responses that gave nothing or an error, parse errors, truncated pages,
conflicts, retraction flags, possible duplicates, kit checks), uncertainties, database_coverage, and when built
citation_graph / incremental_tracking. Further kit sections: `screening` (every work with final label, kit label, score, reason, locator), `human_review_items` (maybe labels, unjudged kit includes, possible duplicates, unmerged version links, kit checks), `ranking_method` (rule, criteria, k/cap, tie-break, override), and after `graph`: `citation_edge_list`, `forward_citation_list`, `backward_reference_list`. Each output_contract key is filled: by the agent's `contract_fields`, else by
the kit section whose name matches (the section is then moved under the contract key), else marked not produced.
Size: above 88,000 bytes (run records not counted) the kit writes whitespace-free JSON, then shortens secondary sections and, last,
the ranked list, until it is below that size or nothing more can be shortened. This is a target, not a hard limit; the run
records have their own byte budgets on top; candidates.csv and all_works.json always hold the full lists. Status: the contract's "completed"
value when the agent wrote decisions; "partial" when a retained source failed or was access-limited, or when the agent
says so. Truncated result pages alone do not make a run partial (they are a property of the retained snapshot) but are
always listed in status_notes and uncertainties.

## Run records (`scripts/runlog.py`)

Every `result.json` carries three top-level lists, built by the kit from files and logged events (nothing to write):
`sources` (every input file: sha256 prefix, role, the query and date it states, record count, use), `uncertainties`, and
`change_records` (edits of `decisions.json` / `criteria.json` between two kit runs, labels changed from the kit rule, merges,
field-conflict resolutions, replaced quotes, relabels, moves, tracking state, size cuts). Rows state object,
before, after, reason, who (agent / kit rule / kit check) and the run step. An empty `change_records` means that no
such event happened. The lists are cut to a byte budget and are never dropped by the size cap; the full lists are in
`run_records.json`. A contract key that asks for one of them by name (for example `change_records`) gets the same rows;
content the agent wrote for such a key stays, and the kit rows then sit under `kit_<name>`.

## Limits

- Offline only: coverage is what the retained responses contain; paging beyond the retained page is impossible.
- Title matching is lexical: synonyms must be given as facet terms; a paper whose title and abstract are missing
  can only be judged from metadata (label it `maybe`).
- Same-title different-DOI pairs (versions, errata, review reports) need a human or agent decision.
- PDF title detection is heuristic (first long line or embedded DOI); check `prepare`'s DOCUMENTS table.

## Self-check

`python3 scripts/selftest.py` runs prepare -> rank -> graph -> finalize on the minimal example under 46
output_contract shapes plus routing assertions (every kit section name, several aliases mapped onto one section, an alias next to the
section's own name, unknown and Chinese keys) and checks exit codes, that every contract key is present and that no
section is left as a "moved to" pointer. Expected last line: `PASS: 47 shapes, 0 failed`.

Run `examples/minimal/` (see its README): 3 records -> 2 works, one EMPTY response, a truncated page, W001
included with two source locators. Then on a real case check that every result has a locator and that `finalize`
prints no CHECK line.
