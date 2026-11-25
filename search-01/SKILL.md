---
name: traceable-literature-search
description: "Required for every 学术文献检索 case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts. Offline, source-bound academic literature search over saved Crossref/Europe PMC/PubMed/publisher responses and documents: multi-round query planning with keyword expansion, cross-source dedup with merge evidence, transparent relevance ranking, per-result source locators, and explicit empty/failed/conflict records; writes result.json."
---

# Traceable academic literature search (traceable-literature-search 1.4.0)

**Start here.** Read this whole file before any other tool call on the case, then follow the steps in order with
the bundled script `sk.py`. Do not parse the API responses by hand and do not write your own parser scripts.

Builds a traceable candidate set for a research question from the retained responses: query rounds with expanded terms (synonyms, abbreviations, variants), one deduplicated work list with source locators, a stated ranking rule, per-result relevance reasons with verbatim evidence, and a record of what is missing (sources that gave nothing, page cuts, absent fields).

SKILL_DIR is the directory of this file (normally `/skills/weekly-skill`); call the tool as
`python3 /skills/weekly-skill/scripts/sk.py <command>`. Never write inside SKILL_DIR; work in `/app/work`, deliver in
`/app/output`.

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
3. **Criteria (1 write + 1 call).** Write `/app/work/criteria.json` (template `/app/work/criteria.template.json`)
   in one go (copy the case's wording; do not redesign it). `criteria`: the relevance standard as 3-6 checkable
   criteria `{"id": "C1", "text": ..., "required": true|false, "weight": 1-2}` (topic/object, population or system,
   method, outcome, design or document type, years); `required: true` only where failing means not relevant.
   `facets`: the keyword prefilter (it only orders reading; title words mislead): facets of the question (object, method/mechanism, outcome, population ...), each with English terms, synonyms,
   abbreviations, spelling variants (non-linear / nonlinear), and the source-language term if the material uses
   one; `required: true` for facets a relevant paper must hit; `exclude_terms`, `year_min/max`, `types_exclude`
   from the instruction. Then `sk.py rank` (prints the ranked table with matched terms per facet).
   Terms are case-insensitive prefixes: `catalys` matches catalyst/catalysis/catalysts. If the top of the list is noisy,
   tighten terms and re-run once.
4. **Query rounds (2-4 calls).** Plan 2-4 rounds that mirror how you would search: the core concept AND the key qualifier, then each synonym/abbreviation family, then a gap round for a sub-topic the first rounds missed. One call each:
   `sk.py search --round R1 --subq core --all 'material m|synonym m' 'method x|abbrev x' --note 'core concept x qualifier'`
   (each quoted argument is an OR-group; groups are ANDed; `--not 'review for'` drops noise; `--fulltext` also searches document text).
   The tool logs hits, new hits and the cumulative unique count per round. Stop when a round adds no new relevant work, and write that as `stop_condition`. Also note which retained database queries (prepare's RESPONSES table) contributed which works: this is the real retrieval record.
5. **Optional (1 call).** `sk.py coverage` when several databases were queried (overlap and unique works per database), `sk.py graph --seeds Wxxx` when the instruction names a seed paper.
6. **Decisions (1-2 writes, each < 3k tokens).** Write `/app/work/decisions.json` (template
   `/app/work/decisions.template.json`):
   - `question` (one sentence, scope), `summary` (3-5 sentences: what was found, how many, main directions, gaps).
   - `decisions`: one entry for every work you place in the final list and for every notable exclusion (only
     works you list here enter the ranked result list; unjudged kit candidates go to `unreviewed_candidates`):
     `{"work": "W017", "label": "include|maybe|exclude", "tier": "core|method|background",
     "checks": {"C1": "yes", "C2": "no", "C3": "unclear"}, "reason": "...",
     "evidence": "verbatim phrase copied from its title or abstract", "confidence": "high|medium|low"}`.
     Read the abstract on the card, not only the title, and mark every criterion. The kit derives the label from
     the checks (a required `no` -> exclude; all required `yes` -> include; else maybe), lists any disagreement
     (fix it or add `"override_reason"`), and reports where the keyword rank and the judged rank disagree. With
     <= 40 works, decide every work (finalize lists any left without a decision); otherwise the top ~30 + borderline.
     `"evidence": "title"` means the exact title (the kit fills it). Judge from the rank table and the cards you
     already printed; never write python to dig through state.json or to hunt for quotes.
     If the case defines its own label vocabulary, also give `"case_label"` with the
     case's term on every decision; `label` stays include / maybe / exclude for the kit.
     The reason points to the deciding criterion ("measures property P of material M with method X: object +
     method facets"). `maybe` = needs human check (abstract missing, borderline scope). Works you do not list keep
     the kit-rule label from `rank`.
   - Quote = a phrase that shows the decisive criterion; if none states it, `"evidence": "title"`, check `unclear`,
     confidence low; do not hunt for quotes.
   - Budget: at most ~40 decision entries, each reason <= 25 words (1-2 writes); the kit adds metadata, locators,
     relations and paths itself, so never copy them into decisions.json.
   - `order`: the ranked ids of the top k, most central first: the seed and the primary studies that answer the
     question directly, then reviews/syntheses, then method or adjacent papers; never by year alone. Works you leave out of `order` follow the kit rule (label, tier, criterion score, confidence,
     keyword rank, year, id; stated in `ranking_method` with k and ties). The published version stands for its
     preprint: a work flagged `preprint` whose card shows a published version is not excluded as a preprint.
   - `uncertainties`: empty or failed responses, truncated result pages (total > returned), metadata conflicts and
     missing fields that matter, what you could not check, what was not done.
   - `contract_fields`: only for output_contract keys whose content is not one of the kit sections (results,
     evidence_record, status_notes, uncertainties, citation_graph, incremental_tracking, database_coverage, field_mapping, all_works, dedup_record);
     the kit maps the others by name. Values are structured objects or lists, never a prose description of a kit
     section or a pointer to one (those are kept only as `<key>_note`). Leave out keys the kit maps.
7. **Finalize (1 call).** `sk.py finalize` writes `/app/output/result.json` (case_id, status, kit-built `sources` and `change_records`, every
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
| entries of a deposited reference list | thin works flagged `reference_entry` (no abstract; title parsed from reference text) | judge from title/venue/year; confidence medium at most |
| peer-review report, decision letter, supplementary file | kit rule excludes (type / title / `.s00N` DOI) | nothing; they are not papers |
| unknown file format | listed as OTHER / TABLE | inspect with `show --doc` or `head` if it matters |

## Files

- `scripts/sk.py` CLI (prepare, show, search, rank, graph, delta, coverage, finalize); `scripts/sklib.py` parsers,
  normalisers, dedup clustering, scoring. Python 3 stdlib only (pdftotext optional for PDFs).
- `docs/USAGE.md` inputs, outputs, field definitions, method, limits, self-check; `docs/FIELD_MAPPING.md` field
  crosswalk per database; `scripts/selftest.py` contract-shape self-test (maintainers; not needed on a case).
- `examples/minimal/` a synthetic input (invented placeholder records) and the commands; its outputs are
  illustrative EXAMPLES, not case results.
