## Review conflicting identifiers and traverse source links

Run the normal prepare, coverage and finalize workflow. Open catalog.html beside its output CSV and JSON files to search the full catalog locally and expand every work’s sources. In identifier_review.csv, one secondary catalog key can be linked to competing deposited DOI identities. Such a key is quarantined for automatic identity linking across that connected group. Unambiguous matching DOIs and compatible title, author and year remain available. In relations.csv, distinguish a relation deposited by a source from retrieval of the target record; links outside the retained catalog carry no target locator. Consult the original record when a disputed identifier or version link matters.


# Multi-database federated search and merge (multi-database-merger 1.5.1)

**Start here.** Read this whole file before any other tool call on the case, then follow the steps in order with
the bundled script `sk.py`. Do not parse the API responses by hand and do not write your own parser scripts.

Three things decide the quality: whether results from different databases merge into one non-duplicated record set with usable fields; whether each key field traces back to its source database and raw response; and whether databases or fields that were not covered are stated instead of silently dropped. The kit does the field mapping, the dedup with evidence and the per-field provenance; you check the hard merges and explain coverage.

SKILL_DIR is the directory of this file (normally `/skills/weekly-skill`); call the tool as
`python3 /skills/weekly-skill/scripts/sk.py <command>`. Never write inside SKILL_DIR; work in `/app/work`, deliver in
`/app/output`.


Record set = the records the databases returned to queries and lookups. Deposited reference lists inside a
per-DOI lookup are citations made by that paper, not search results: in a merge/coverage case prepare keeps them out
of the record set, the per-database counts and the shortlist, and reports them separately (prepare prints
`REFERENCE LISTS: ...`). Every merged record carries a normalised `doc_type` and `field_source` labels
`<database>#<i>` (database + index into its record locators).

During prepare, shared identifiers and explicit version relations retain their provenance. Without identifiers, a title match needs a compatible year and first author. A title bucket with competing DOI identities leaves an unkeyed record unresolved for manual review. Inspect possible_duplicates and report the specific missing discriminator, rather than silently assigning the ambiguous record.

## Hard limits (64 model requests, 900 s, 16k tokens per reply)

- Target <= 20 requests and <= 600 s. Every reply < 4k tokens. Never write all deliverables in one turn.
- Do NOT spawn subagents. Do NOT use web search or live APIs: the case is source-bound. Use only the files under
  `/input` (saved Crossref / Europe PMC / PubMed / publisher responses, documents, reference graph, snapshots);
  call an external endpoint only if case.json explicitly provides one. Do NOT call `read_image`.
- `sk.py prepare` already writes a contract-complete draft `/app/output/result.json`; every later `finalize`
  overwrites it with a better one. Write decisions.json by ~400 s (every sk command prints the seconds since
  prepare and warns after 420 s) and finalize; improve afterwards only if time remains. `sk.py rank` also
  refreshes the draft with kit-rule labels, so a cut-off run still delivers a labelled, ranked list.
- Write decisions.json in batches: first the top candidates and the clear exclusions (one write), finalize, then
  add the rest if time remains. A late single giant write is what times runs out.
- Never read or grep the kit's source (`scripts/*.py`): finalize prints which kit section fills each
  output_contract key (`contract_mapping`); a key shown as "not produced" goes into `contract_fields`.

## What the tool does and what you do

`sk.py` does the mechanical part: it parses every saved response format into normalised
records with a locator `file::$.json.path` per record, merges duplicates into works (shared DOI / PMID / PMCID /
arXiv id; identical normalised title + year + first author; preprint <-> published links from Crossref relations)
with the merge evidence and field conflicts, scores relevance with your stated criteria, builds the citation graph,
classifies incremental changes, verifies your evidence quotes and rejects ids or DOIs that occur in no input.
Relevance judgments, tiers, the plan and the explanations are yours: the tool adds no literature and no claims.
At finalize it also writes `gain_check`: the same snapshot handled the plain way (each database alone, exact-DOI
dedup, one main-term query) against the merged, deduplicated set and your final list, so cross-database recall and
merge gains are measured, not claimed. The kit fills it from your files; nothing to write, and never put such
numbers in your own text.

## Steps

1. **Prepare (1 call).** `python3 /skills/weekly-skill/scripts/sk.py prepare`
   Prints the task instruction, the output_contract keys, every response file (database, query, total hits,
   returned, EMPTY / ERROR / HTTP status), the documents, dedup counts, flags (preprint, retraction, correction)
   and missing fields. Work ids `W001...` are stable for the case; use only these ids.
2. **Look (2-4 calls).** `sk.py show --list` (30 per page; it prints the next-page command), `sk.py show W003 W017`
   (cards: ids, all source locators, queries that found it, conflicts, versions, abstract),
   `sk.py show --grep 'regex'` (titles, abstracts and document text), `sk.py show --doc NAME --find 'regex'`.
   Read the instruction for: the research question, scope (years, document types, population, language),
   required number of results, named seed papers, time windows, and any field the contract asks for.
3. **Criteria (1 write + 1 call).** Write `/app/work/criteria.json` (template `/app/work/criteria.template.json`):
   facets of the question (object, method/mechanism, outcome, population ...), each with English terms, synonyms,
   abbreviations, spelling variants (non-linear / nonlinear), and the source-language term if the material uses
   one; `required: true` for facets a relevant paper must hit; `exclude_terms`, `year_min/max`, `types_exclude`
   from the instruction. Then `sk.py rank` (prints the ranked table with matched terms per facet).
   Terms are case-insensitive prefixes: `catalys` matches catalyst/catalysis/catalysts. If the top of the list is noisy,
   tighten terms and re-run once.
4. **Coverage (1 call).** A library, collection or import-state export in `/input` is not a database: coverage
   lists it under `local_state_snapshots` (database works it matches, with the match evidence; entries found only in the
   snapshot; database works not in it). Write the contract's comparison key (already held / to add) from that section in
   `contract_fields`: already-held = matched works with their evidence; to-add = the relevant database works not in the
   snapshot (one entry per merged work, never a preprint whose published version is listed).
   Then: `sk.py coverage`: works per database, works found only in one database, pairwise overlaps, per-database field fill rates and systematically missing fields, every merged work with its merge evidence and conflicting fields. The field crosswalk (raw path and meaning of every field per database) is written automatically as `field_mapping` (see `docs/FIELD_MAPPING.md`); never retype it. Database-specific query syntax matters: compare each response's query string (prepare's RESPONSES table) and say where one database was queried differently (field tags, phrase quotes, filters) and what that changed.
5. **Hard cases (1-2 calls).** Read the cards (`sk.py show W.. W..`) of works with conflicts (year, DOI, title, venue, author count) and the `version_links_not_merged` / `possible_duplicates` pairs listed by prepare/finalize. For each: same paper, version (preprint/published), erratum or review report, or different paper. Two records with different DOIs are different papers unless one is a preprint of the other (then the kit has already merged them under the published DOI) or a relation links them: a different year, venue or co-author list with a similar title is a separate paper (often the same group's earlier or follow-up study), never "the same study". Never exclude a merged published work as a duplicate of another work. Every kit conflict already carries `kept`, `kept_from` and the precedence `rule`; record in `contract_fields` -> `merge_decisions` only the cases where you disagree with the kit or decide a kept-apart pair (or use the decision `note`), with which value you keep and why (field precedence: publisher-registered Crossref metadata for bibliographic fields, PubMed/Europe PMC for PMID/PMCID and publication types, published version over preprint; missing is not the same as unknown).
6. **Gaps.** For every response that errored, returned nothing or stops at a page boundary: which database, which query, what is therefore not covered, and the degradation (results rest on the other databases).
7. **Decisions (1-2 writes, each < 3k tokens).** Write `/app/work/decisions.json` (template
   `/app/work/decisions.template.json`):
   - `question` (one sentence, scope), `summary` (3-5 sentences: what was found, how many, main directions, gaps).
   - `decisions`: one entry for every work you place in the final list and for every notable exclusion (only
     works you list here enter the ranked result list; unjudged kit candidates go to `unreviewed_candidates`):
     `{"work": "W017", "label": "include|maybe|exclude", "tier": "core|method|background", "reason": "...",
     "evidence": "verbatim phrase copied from its title or abstract", "confidence": "high|medium|low"}`.
     `"evidence": "title"` means the exact title (the kit fills it). Judge from the rank table and the cards you
     already printed; never write python to dig through state.json or to hunt for quotes.
     If the case defines its own label vocabulary, also give `"case_label"` with the
     case's term on every decision; `label` stays include / maybe / exclude for the kit.
     The reason points to the deciding criterion ("measures property P of material M with method X: object +
     method facets"). `maybe` = needs human check (abstract missing, borderline scope). Works you do not list keep
     the kit-rule label from `rank`.
   - Every record screened: when prepare shows <= 70 works, give every work a decision (a clear exclusion is
     one short line: work, label exclude, reason naming the failed facet, evidence "title"), so no work is left
     unjudged; write those exclusions as a second batch file `/app/work/decisions_more1.json`
     (`{"decisions": [...]}`, same entry shape; never rewrite decisions.json for it) and re-run finalize. Above 70 works judge the
     kit include/maybe works and the notable exclusions; finalize lists the rest as unreviewed.
   - Budget: at most ~70 (<= 70 works) or ~35 decision entries, each reason <= 25 words (one write); the kit adds metadata, locators,
     relations and paths itself, so never copy them into decisions.json.
   - `order`: the final ranked ids (most useful first: direct evidence, then methods, then background; within a
     tier prefer primary studies with full metadata over reviews; the published version stands for its preprint).
   - `uncertainties`: empty or failed responses, truncated result pages (total > returned), metadata conflicts and
     missing fields that matter, what you could not check, what was not done.
   - `contract_fields`: only for output_contract keys whose content is not one of the kit sections (results,
     evidence_record, status_notes, uncertainties, citation_graph, incremental_tracking, database_coverage, field_mapping, all_works, dedup_record);
     the kit maps the others by name. Values are structured objects or lists, never a prose description of a kit
     section or a pointer to one (those are kept only as `<key>_note`). Leave out keys the kit maps.
8. **Finalize (1 call).** `sk.py finalize` writes `/app/output/result.json` (case_id, status, kit-built `sources` and `change_records`, every
   output_contract key), `candidates.csv`, `all_works.json` (every deduplicated work with all locators and per-field sources) and `report.md`. It prints CHECK lines for unknown ids, non-verbatim
   evidence (replaced by a kit snippet) and DOIs that occur in no input (never used). Fix only those that matter and
   re-run, at most twice. When it prints DONE, stop with a 3-line summary: do not re-open result.json, state.json
   or the scripts (the kit keeps result.json short on purpose; candidates.csv holds the full list).
   Use only the commands named in these steps.

## Rules that decide correctness

- **No fabrication.** Every result is a work id from `sk.py`; never add a paper, DOI, author, year, citation
  count, citation edge or status that is not in `/input`. A paper you know of but the material does not contain
  is at most an uncertainty ("not in the retained responses"), never a result.
- **Traceable.** Every result keeps its source locators and the query that retrieved it; every reason points to
  a verbatim title/abstract phrase or a rule. Metadata comes from the merged record (published version first);
  conflicting fields stay visible.
- **Document types.** When the case limits document types, check each listed work's `type` and flags before
  including it: `preprint`, `data_paper` (data journal / data descriptor venue), `conference_abstract`,
  `thesis_or_repository`, `correction_notice`, `reference_entry` (type unknown). Exclude what the case excludes, with
  that reason.
- **One entry per study.** Before ordering, scan your list for the same study twice (a preprint and a journal
  paper whose titles differ slightly, same first author, years within 1, flag `preprint` on one): keep the
  published one, exclude the other with reason "version of Wxxx". Respect any result cap in case.json (the kit
  moves works ranked below it to `over_cap_candidates`). Every included work gets a tier.
- **Honest status.** Empty responses, HTTP errors, rate limits, truncated pages (total > returned) and missing
  fields are reported, never silently dropped. No claim about live database coverage, the "latest" literature or
  global novelty beyond the retained snapshot dates.
- **Status.** finalize sets `completed` (or the contract's equivalent) when you wrote decisions; set `"status":
  "partial"` in decisions.json when part of the task could not be done from the material.

## Exception handling

| situation | what the tool does | what you write |
|---|---|---|
| response with HTTP 4xx/5xx, rate limit, error body | listed as ERROR with status; no records | uncertainty: database/query not covered; no retry is possible offline |
| empty result list | listed EMPTY | report it; try other retained queries/sources |
| total hits > returned (paged) | `truncated_or_paged` in status_notes | say coverage is limited to the retained page(s) |
| same paper from several databases | merged into one work; `merge_evidence`, `field_source`, conflicts kept | nothing, unless the conflict matters |
| preprint and published version | one work with `versions` (published DOI first) | rank the published version; mention the preprint |
| same title, different DOIs, not linked | kept apart; listed in `version_links_not_merged` / `possible_duplicates` | decide: version, erratum, review report, or different paper |
| retraction / correction notice | flags `retraction*` / `correction*`; kit rule excludes | report separately; never present a retracted paper as evidence |
| missing DOI / authors / venue | `missing_metadata` per work | keep the work if relevant; mark the gap |
| entries of a deposited reference list (Crossref per-DOI lookup) | merge/coverage cases: kept OUT of the record set and counted per lookup in `reference_lists_not_in_record_set` (citations, not search results); citation cases keep them as thin `reference_entry` works | nothing; never count them as a database or shortlist them in a merge case |
| peer-review report, decision letter, supplementary file | kit rule excludes (type / title / `.s00N` DOI) | nothing; they are not papers |
| unknown file format | listed as OTHER / TABLE | inspect with `show --doc` or `head` if it matters |

## Files

- `scripts/sk.py` CLI (prepare, show, search, rank, graph, delta, coverage, finalize); `scripts/sklib.py` parsers,
  normalisers, dedup clustering, scoring. Python 3 stdlib only (pdftotext optional for PDFs).
- `docs/USAGE.md` inputs, outputs, field definitions, method, limits, self-check; `docs/FIELD_MAPPING.md` field
  crosswalk per database; `scripts/selftest.py` contract-shape self-test (maintainers; not needed on a case).
- `examples/minimal/` a synthetic input (invented placeholder records) and the commands; its outputs are
  illustrative EXAMPLES, not case results.
