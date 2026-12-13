---
name: weekly-skill
description: "Required for every 检索覆盖率与遗漏分析 (search coverage and miss analysis) case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Freezes the reference set, matches saved search responses to it, computes coverage with the reference set as denominator, attributes each miss to a run, clause, field, window or source, and measures real supplementary gain."
---

## What the retained pages establish

Keep the independent eligible reference denominator fixed. For every database, preserve the number of saved records, reported total and execution status. After coverage.py run, read retrieval_bounds.json and the report headline. Confirmed identities in retained pages provide the lower count. Remaining page slots and unresolved matches give a conservative upper count; citations may duplicate across runs. Local simulations never increase observed retrieval. When the entire requested scope lacks a response, its coverage is unobserved. If all rows were supplied but the source lacks a total, use `complete_response:true` only with explicit evidence that the response is complete. The fraction of hits within the deposited pages remains separately available.


# Search coverage and miss analysis (reference set -> hit matrix -> per-miss attribution -> supplementary gain)

**Start here.** Read this whole file, then follow the steps in order with the bundled scripts in
`/skills/weekly-skill/scripts/`. Everything you need to call them is on this page: do not open the scripts' source
code, do not write your own parser, and never edit `/app/output/result.json` by hand (the kit rebuilds it on every
`coverage.py run`; your own analysis goes into `/app/work/notes.json`, which the kit embeds verbatim).

What the kit does: the denominator is a frozen, deduplicated reference set (never the search results); every
reference x run cell gets a match level and rule; every miss is attributed by re-evaluating the run's actual query on
the reference's own metadata (which clause, which field, which year window, which source, or the page cutoff of a
relevance-ranked source); each missed reference gets one primary class so the class table adds up; supplementary runs
are scored by the reference items they newly retrieve, so a rephrased re-run that adds nothing is reported as idle.
You decide the plan (which file is the reference set, which query each response belongs to, exclusions,
adjudications) and write the conclusion; the kit does matching, counting, attribution and the files.

## Budget and hard rules

- Budget: 64 model requests, 900 s. Aim to finish in about 25 requests and 500 s. One step per reply, short replies.
  `coverage.py run` writes a complete `/app/output/result.json` every time: run it by step 4 at the latest.
- Use only the files under `/input`. No subagents, no web search, no live API calls (the case is a fixed snapshot;
  say so). Never invent a record, DOI, title, query, hit count or date that is not in the material.
- Long tool output may be cut: use `show.py` paging (`--from`, `--n`, `--path`) instead of `cat` on big JSON.
- An executed saved response with total=0 is an observed zero. An absent body, failed request or timeout is
  NOT EXECUTED: its gain is unknown, never zero, and its cells are not misses.

## Steps

1. `python3 /skills/weekly-skill/scripts/ingest.py` - inventories `/input`, normalises every record (DOI, title,
   authors, year, venue, abstract; flags such as no_doi / malformed_doi / retraction / preprint / encoding_damage),
   stores Crossref reference lists as a reference graph, prints each file's format and the query it says produced it.
2. Read the case instruction and the workflow / protocol / log files (`show.py --file <path>`, `--path a.b` for one
   node, `--list`, `--refs R001` for a review's reference list, `--rec R007`, `--grep 'regex'`). Identify the research
   question and scope, the reference-set source (review reference list, expert list, known-item file, included
   studies), each search (source, exact query text, searched fields, window, page size, iteration), which runs are
   supplementary, which were not executed, and any library / import-state file.
3. `python3 .../coverage.py init` drafts `/app/work/plan.json` (saved responses in an envelope are unwrapped: source,
   query, page size, sort and reported total come from the request URL and the response; failed responses become
   `"executed": false`; search results never supply the reference set). Correct it against the material and
   rewrite it with one heredoc. Schema (see also `examples/minimal/plan.example.json`):
   ```
   {"research_question": "...", "scope": {"sources": [...], "date_window": "...", "languages": "..."},
    "reference_set": {"selectors": ["refgraph:R001" | "file:<path substring>" | "rec:R001,R002" | "doi:10.x/y"],
                      "provenance": "where the list comes from, frozen when", "exclusions": [{"ref": "K07", "reason": "..."}]},
    "runs": [{"run_id": "Q1", "file": "<path under /input>", "source": "europepmc|crossref|openalex|pubmed|...",
              "query": "exact text from the material", "fields": "title | title,abstract | (empty = default)",
              "date_from": 2008, "date_to": 2019, "logic": "boolean|relevance", "total_reported": 1270,
              "supplementary": false, "basis": "miss class a supplementary run targets", "executed": true, "notes": "..."}],
    "adjudications": [], "spot_checks": []}
   ```
   Use the run ids the material uses. `logic` is `boolean` for Europe PMC / PubMed syntax and `relevance` for
   Crossref / OpenAlex free text. A search the material lists but that was not executed (timeout, permission,
   no export) gets its own run with `"executed": false` and the reason in `notes`.
4. `python3 .../coverage.py run` - prints baseline and final coverage, per-run hits, primary miss classes, idle
   supplementary runs and warnings, and writes all deliverables. Then fix what it reports, and re-run:
   - **Exclusions**: retraction notices / retracted items, entries that are not publications, duplicates the kit
     could not merge. Each gets a reason; excluded items stay listed and both denominators are reported. Missing
     metadata or missing full text alone is no ground for exclusion.
   - **Adjudications**: every `needs_adjudication` cell (probable title match, DOI conflict, same title with a
     different first author, preprint vs version of record). Read both records (`show.py --rec`), then add
     `{"ref": "K11", "run": "Q3", "decision": "match|no_match", "reason": "..."}`.
   - A wrong attribution usually means a wrong plan entry (query text, fields, window, logic): fix the plan.
   - Check one attribution per class with `coverage.py explain --ref K12 --run Q1`.
5. Supplementary searches: later-iteration responses are runs with `supplementary: true`; their gain is computed
   from the real responses. If you design further queries (synonyms for vocabulary_gap, wider field for
   field_restriction, wider window for time_window, another source for source_not_indexed, deeper paging for
   ranking_or_page_cutoff), you may check their logic with `coverage.py local --query '...'` and log them as
   `"mode": "local_snapshot"`: they are reported as DESIGNED, NOT EXECUTED and never change coverage or the stop
   decision. Stop rule: stop when an executed targeted run adds no new reference hit, or every residual miss is of a
   class no query can fix.
6. Review: re-check up to 5 decisions from `review.sample_drawn` (one hit, one miss per main class) against the raw
   records and record `{"item": "...", "agree": true|false, "note": "..."}` in `plan.spot_checks`.
7. Write `/app/work/notes.json` (one heredoc, under 6 KB, the language of the case instruction):
   `{"conclusion": "...", "coverage_statement": "baseline x/y -> final x/y on the frozen set of n",
   "per_class_explanation": {"<class>": "which run, clause, field, window or source, with the refs"},
   "supplementary_assessment": "which run added what, which were idle or not executed, stop decision",
   "residual_misses": {"K06": "why it remains and what would fix it"}, "limitations": ["..."],
   "recommended_next_queries": ["..."]}`. If a contract key is one the kit cannot route (result.json shows
   "answered by the sections below" for it), add `"contract_overrides": {"<key>": <your answer for that key>}`.
   Then `coverage.py run` a last time and check its printed summary.
   Final reply: 3-5 lines (coverage before/after, primary miss classes, residual).

## Miss classes (per reference x run, with an evidence string)

| class | test applied to the reference's own metadata | typical fix |
|---|---|---|
| time_window | year outside the run's window or fails the query's year clause | widen window / no year limit |
| field_restriction | a failing term is found when the field is widened (e.g. TITLE -> abstract) | search title+abstract |
| vocabulary_gap | a required term (or every OR-synonym of a concept) is absent from title/abstract/keywords | add synonyms, spelling, abbreviations |
| excluded_by_not | a NOT clause matches the record | drop or narrow the NOT clause |
| ranking_or_page_cutoff | query matches (fully or partly, relevance source), source reported total > retained rows | page deeper / sort / narrower query |
| source_not_indexed | query matches, record absent from every response of that source | search another source |
| identifier_anomaly | near-identical record returned but DOI missing / malformed / different version | normalise ids, adjudicate |
| identity_unresolved | probable match not yet adjudicated | adjudicate |
| metadata_not_in_material | identifier only, no title/abstract anywhere in the material | keep in the denominator; resolve metadata, then re-test |
| unresolvable_reference | no title, DOI or citation string | resolve the citation or exclude with reason |
| query_not_recorded | the run's query text is not in the material | report as unattributable |
| source_error | response is an error / timeout / empty page | the run is NOT EXECUTED, not a miss |

Primary class of a missed reference (one per reference, so the class counts add up to the misses): the first of
identity_unresolved > identifier_anomaly > excluded_by_not > time_window > field_restriction > vocabulary_gap >
ranking_or_page_cutoff > source_not_indexed > metadata_not_in_material > query_not_recorded > unresolvable_reference >
source_error among its baseline-run classes. Every per-run class stays in `miss_ledger.csv`.

Match rules (in order): DOI or PMID exact; normalised title equal or similarity >= 0.92 with year +-1;
probable (similarity >= 0.75 plus first-author family name plus year +-1, or same title with different DOIs or
different first authors) -> needs adjudication; same DOI with very different titles -> identifier conflict (flagged).
A reference with only an unstructured citation string is evaluated on that string (lower confidence); its year is
read from the string. A DOI-only reference whose DOI encodes its year (journal.YYYY.*, Springer/Nature s#####-0YY-,
AGU YYYYxx######, Elsevier (YY)) is tested against the run's date window with that inferred year (labelled). A DOI-only reference borrows title/year from another reference list in the material when one
exists (flagged).

Import states: when the material holds a library or import-state file, the kit reports for each reference whether the
library holds it, cross-tabulates that with the search hits, gives the run rank of every retrieved-but-not-imported item
and matches each import batch to the runs and ranks it contains (e.g. an interrupted batch equal to the first N rows of
one run).

The kit also lists result-set anomalies (the seed review returned by its own search, component DOIs such as supplements,
tables and figures, preprints and version twins) and states whether stopping is a saturation stop or a budget pause
(runs not executed, cut pages or query-fixable residual misses). Use both in your conclusion. Retrieved and imported are different things; only
records returned by executed searches count toward coverage.

## Exceptions

| situation | handling |
|---|---|
| no reference set in the material | never use the search results as the denominator; status `partial`, say coverage cannot be computed |
| retracted or otherwise unusable reference | keep listed, exclude from the eligible denominator with reason, report both denominators |
| duplicate references | merged automatically (DOI or title+year), listed in `reference_set_build.duplicates_merged` |
| response is an error, timeout or empty body | NOT EXECUTED; gain unknown; never a zero-hit run |
| conflicting identifiers or versions | adjudicate; record the reason |
| mojibake / missing abstract | flagged; attribution on title only is labelled lower confidence |
| supplementary run with no new hits | reported as idle; misses are not counted as reduced |

## Output (`/app/output/`, rebuilt by every `coverage.py run`)

`result.json` (case_id + every `output_contract` key, filled from the matching kit section: reference set,
coverage, per-miss attribution, supplementary gain, status; plus `summary`, `evidence`, `uncertainties`, `sources`,
`change_records` and your `analyst_notes`), `coverage_report.md` (headline table, your conclusion, runs with exact
queries, primary-class table, every missed reference with per-run evidence, supplementary gain, stop decision,
residual misses), `reference_set.csv` (frozen, with sha256), `hit_matrix.csv` (reference x run), `miss_ledger.csv`
(every non-hit cell with class and full evidence), `supplementary_log.csv`. Everything is recomputable with
`coverage.py run` from `/app/work/plan.json` and `/input`. `result.json` stays under 80 KB; if a very large case
exceeds it, long lists are shortened with an explicit pointer and the untrimmed copy is `/app/work/result_full.json`.
See `README.md` for the method and a synthetic example.
