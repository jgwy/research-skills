---
name: citation-chain-tracer
description: "Required for every 引文追踪与关联文献发现 case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts. Citation tracking from seed papers over saved Crossref reference lists, Europe PMC citations/references responses, OpenAlex/Semantic Scholar responses and retained reference graphs: backward and forward edges at two levels, co-citation and bibliographic coupling, shortest citation paths with per-hop direction and source locator, preprint/journal identity merging; writes result.json."
---

# Citation tracking and related-paper discovery (citation-chain-tracer 1.4.0)

**Start here.** Read this whole file before any other tool call on the case, then follow the steps in order with
the bundled script `sk.py`. Do not parse the API responses by hand and do not write your own parser scripts.

Three things decide the quality: whether every expanded paper can be traced back along citation edges, whether every edge points back to a data source, and whether the deduplicated, identity-merged list is clean enough to drop into a review. The kit builds the edges only from retained data (reference lists, citation responses, edge tables, DOIs printed in documents) and keeps the locator of each edge.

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
At finalize it also writes `gain_check` (the same snapshot traced the plain way: reference list only, direct
links only, one main-term query, exact-DOI dedup, against your final list) and `citation_graph.network_roles`
(foundational nodes, bridge nodes by betweenness, recent hotspots in the retained graph), so the value of multi-hop
tracing and identity merging is measured, not claimed. The kit fills both from your files; nothing to write, and
never put such numbers in your own text.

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
4. **Seeds and graph (1-2 calls).** Identify the seed paper(s) from the instruction (DOI, title, or a named document) with `sk.py show --grep`, then
   `sk.py graph --seeds W017` (several seeds allowed; DOIs or PMIDs also accepted). It prints backward (the seed cites), forward (cites the seed), level-2 both ways, co-citation (cited together with the seed) and coupling (shares references with the seed), the most-cited nodes and the works with no retained edge. Edge kinds: `crossref_reference_list` (deposited references with DOIs, from any saved Crossref record), `openalex_referenced_works` (ids; unresolved ones have no metadata), `citations_response` / `references_response` (Europe PMC, Semantic Scholar), `edge_table`, `doi_in_document_text` (weaker: DOI printed in the document). Entries of a single-work response's deposited reference list are works too (flag `reference_entry`, type 'cited reference': author, year, journal, DOI and a title parsed from the reference text; no abstract), so backward references have W ids you can rank and explain. `ext:...` nodes (e.g. OpenAlex ids without metadata) are references outside the retained records: count and report them, never present them as papers with metadata.
   For a distant paper: `sk.py graph --seeds W017 --path W033` prints the hop chain with direction and source per hop.
5. **Classify (in decisions).** finalize fills `relation` (seed / backward / forward / level 2 / co-cited / coupled / indirect) and `path` (each hop with direction, edge kind and source locator) for every listed work from graph.json; give your own `relation` only for works with no retained edge (e.g. `topic_only`). For every result give a tier: `foundation` (old, highly co-cited or cited by many seeds/citers), `method_or_data_source` (backward edge whose reference is the method or dataset), `follow_up` (forward: improves, applies or criticises the seed; say which from the abstract), `parallel` (coupling/co-citation without a direct edge), `bridge` (connects two seeds or clusters). Also give `"role"` on each decision: for a forward citer, how it relates to the seed (applies it, extends it, disputes it, or cites it in passing); for a backward reference, what the seed takes from it (method, data or context). It is copied into `forward_citation_list` / `backward_reference_list`; use the case's own vocabulary when it defines one. Note missing directions: no forward data for a new preprint, citation responses with total > returned, references not deposited.
Works with no retained citation edge to any seed (keyword hits only) are `maybe` (topic_only) or excluded, never mixed into the traced list as if connected. The same reference may arrive from several sources; count it once (`backward_by_source`). If the citing list is a truncated page (total > returned), say so.
6. **Identity.** Check the cards of merged works with `versions` or conflicts and the `version_links_not_merged` list; keep one entry per paper (published version first) and say which versions it stands for.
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
