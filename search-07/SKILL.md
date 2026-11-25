---
name: weekly-skill
description: "Required for every 检索覆盖率与遗漏分析 (search coverage and miss analysis) case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Freezes the reference set, matches saved search responses to it, computes coverage with the reference set as denominator, attributes each miss to a run, clause, field, window or source, and measures real supplementary gain."
---

# Search coverage and miss analysis (reference set -> hit matrix -> per-miss attribution -> supplementary gain)

**Start here.** Read this whole file before any other tool call on the case, then follow the steps in order with
the bundled scripts (`/skills/weekly-skill/scripts/`). Do not hand-build the deliverables or write your own parser.

What the scripts add: the denominator is a frozen, deduplicated reference set (never the search
results); every reference x run cell has a match level and rule; every miss is attributed by re-evaluating the
run's actual query on the reference's own metadata (which clause, which field, which year window, which source);
supplementary runs are scored by the reference items they newly retrieve, so a re-phrased re-run that adds nothing
is reported as idle. You decide the plan (which file is the reference set, which query each response belongs to,
exclusions, adjudications); the scripts do matching, counting, attribution and the report.

## Hard rules for this run

- Use only the files under `/input`. No subagents, no web search, no live API calls (the case is a fixed snapshot;
  say so). Never invent a record, DOI, query, hit count or date that is not in the material.
- Budget: 64 model requests, 900 s. Keep replies short; one step per reply. `coverage.py run` writes a complete
  `/app/output/result.json` every time it runs: run it early (step 4) and again after each improvement.
- Long tool output may be cut: use `show.py` paging (`--from`, `--n`, `--path`) instead of `cat` on big JSON.

## Steps

1. `python3 /skills/weekly-skill/scripts/ingest.py`
   Inventories `/input`, normalises every record (DOI, title, authors, year, venue, abstract, language, flags such
   as no_doi / malformed_doi / retraction / preprint / encoding_damage), stores Crossref reference lists as a
   reference graph, and prints each file's detected format and the query it says produced it.
2. Read the case instruction (printed) and the workflow / protocol files: `python3 .../show.py --file <path>`
   (JSON tree) or `--file <path> --path message.query` for one node; `show.py --list`, `--refs R003` (reference
   list of a review), `--rec R007`, `--grep 'regex'`. Identify: the research question and scope, the reference
   set source (review reference list, expert list, known-item file, included studies), each executed search
   (source, exact query text, searched fields, date window, iteration), and which runs are supplementary.
3. `python3 .../coverage.py init` drafts `/app/work/plan.json`: saved responses stored inside an envelope that also
   records the request are unwrapped, so source, exact query, page size, sort and reported total come from the request URL
   and the response; run ids come from the file names; failed responses become
   `"executed": false` runs; search-result rows never supply the
   reference set, not even through the reference lists they carry; protocol lines that name a run go into its
   `notes`. Correct it against the material (rewrite the file
   with one heredoc): `research_question`, `scope`, `reference_set.selectors` (`refgraph:<rec_id>`,
   `file:<path substring>`, `rec:R001,R002`, `doi:10.x/y`) and `provenance` (where the list comes from),
   one `runs` entry per executed search with `run_id` (use the ids the material uses), `file`, `source`, `query`
   (exact text from the material), `fields` (`title`, `title,abstract`, ... as the material states; empty = title,
   abstract, keywords), `date_from`/`date_to` (years, if a window was applied outside the query string), `logic`
   (`boolean` for Europe PMC / PubMed syntax, `relevance` for Crossref / OpenAlex free text), `total_reported`,
   `supplementary` (true for follow-up iterations) and `basis` (the miss class it targets).
   A search the material lists but that was not executed (the material names a permission or interface problem) gets
   its own run with `"executed": false` and a `notes` reason: it is reported as not executed, never as zero hits.
4. `python3 .../coverage.py run` -> prints baseline and final coverage, per-run hits, miss classes, idle
   supplementary runs and warnings, and writes all deliverables. Then fix what it reports:
   - **Exclusions** (`reference_set.exclusions`): retraction notices / retracted items, entries that are not
     publications, duplicates the script could not merge. Give each a reason; excluded items stay listed and are reported in both denominators.
   - **Adjudications**: every `needs_adjudication` cell (probable title match, DOI conflict, preprint vs version
     of record, translated title). Read both records (`show.py --rec`), then add
     `{"ref": "K11", "run": "R3", "decision": "match|no_match", "reason": "..."}`.
   - Wrong attribution usually means a wrong plan entry (query text, fields, window): correct the plan, re-run.
   Check one attribution per class yourself with `coverage.py explain --ref K12 --run R3`.
5. Supplementary searches. Later-iteration responses in the material are runs with `supplementary: true`; their
   gain is computed from the real responses, and only executed searches count toward coverage. If you design
   further queries (one per miss class: synonyms for vocabulary_gap, wider field for field_restriction, wider
   window for time_window, another source for source_not_indexed), you may check their logic with
   `coverage.py local --query '...'` and log them as `"mode": "local_snapshot"`: they are reported as DESIGNED,
   NOT EXECUTED recommendations and never change coverage, residual misses or the stop decision. Do not present
   any simulated figure as coverage. Stop when an executed targeted run adds no new reference hit or the residual
   misses are of classes no query can fix (stop rule is in the report).
6. Review: `coverage.py run` prints a deterministic sample of decisions (`review.sample_drawn` in result.json).
   Re-check up to 5 of them against the raw records (`show.py --rec`, `explain`) and record
   `{"item": "...", "agree": true|false, "note": "..."}` in `plan.spot_checks`; fix and re-run on disagreement.
7. Write `/app/work/notes.json` (one heredoc, short):
   `{"conclusion": "...", "coverage_statement": "baseline x/y -> final x/y on the frozen set of n", "per_class_explanation": {"vocabulary_gap": "...", ...}, "residual_misses": {"K06": "why it remains and what would fix it"}, "limitations": ["..."], "recommended_next_queries": ["..."]}`
   then `coverage.py run` a last time. Final reply: 3-5 lines (coverage before/after, miss classes, residual).

## Miss classes (assigned per reference x run by `coverage.py`, with the evidence string)

| class | test applied to the reference's own metadata | typical fix |
|---|---|---|
| time_window | year outside the run's window or fails the query's year clause | widen window / no year limit |
| field_restriction | a failing term is found when the field is widened (e.g. TITLE -> abstract) | search title+abstract |
| vocabulary_gap | a required term (or every OR-synonym of a concept) is absent from title/abstract/keywords | add synonyms, spelling, abbreviations |
| excluded_by_not | a NOT clause matches the record | drop or narrow the NOT clause |
| ranking_or_page_cutoff | query matches, source reported total > retained rows | page deeper / sort / narrower query |
| source_not_indexed | query matches, record absent from every response of that source | search another source |
| identifier_anomaly | near-identical record returned but DOI missing / malformed / different version | normalise ids, adjudicate |
| metadata_not_in_material | the reference has an identifier but no title or abstract anywhere in the material | keep in the denominator; report the failing clause as unknown, with the total and kept counts of the run |
| unresolvable_reference | the reference has no title, DOI or citation string | resolve the citation or exclude with reason |
| query_not_recorded | the run's query text is not in the material | report as unattributable |
| source_error | the response is an error / timeout / empty page | rerun later; report as not executed |

Match rules (in order): DOI or PMID exact; normalised title equal or similarity >= 0.92 with year +-1;
probable (similarity >= 0.75 plus first-author family name plus year +-1, or same title with different DOIs) ->
needs adjudication; same DOI with very different titles -> identifier conflict (flagged).

A reference that has only an unstructured citation string is evaluated on that string (labelled lower confidence);
its year is read from the string. Missing metadata alone is no ground for an exclusion.

Import states: when the material holds a library or import-state file, `coverage.py run` reports for each reference
whether the library holds it (`local_library`) and cross-tabulates that with the search hits. Only records returned
by executed searches count toward coverage.

## Exceptions

| situation | handling |
|---|---|
| no reference set in the material | do not use the search results as the denominator; build it only from a supplied list (review references, included studies, expert list); if none exists, status `partial` and say coverage cannot be computed |
| retracted or otherwise unusable reference | keep listed, exclude from the eligible denominator with reason, report both denominators |
| duplicate references | merged automatically (DOI or title+year), merges listed in `reference_set_build.duplicates_merged` |
| response is an error, timeout or empty | `source_error`; the run counts as not executed, not as zero coverage of the topic |
| conflicting identifiers or versions (preprint vs article, translation) | adjudicate; record the reason |
| mojibake / missing abstract | flagged; attribution on title only is labelled `title only` (lower confidence) |
| supplementary run with no new hits | reported as idle; misses are not counted as reduced |

## Output (`/app/output/`)

`result.json` (every `output_contract` key of the case + `case_id`; the main result, evidence, status and
uncertainty blocks are routed to the contract keys, and `summary`, `results`, `evidence`, `status`,
`uncertainties`, kit-built `sources` and `change_records`, `analyst_notes` are kept as named sections), `coverage_report.md`, `reference_set.csv` (frozen,
with sha256), `hit_matrix.csv` (reference x run), `miss_ledger.csv` (every non-hit cell with class and evidence),
`supplementary_log.csv` (new hits per supplementary run). Everything is recomputable with
`coverage.py run` from `/app/work/plan.json` and `/input`. See `README.md` for the method and a synthetic example.

result.json is capped at 60 KB by the kit (full data in /app/work/result_full.json and the CSV/MD files); put
long detail in those files, not in answers that you expect to appear verbatim in result.json.
