---
name: literature-screening-ranker
description: "Required for every 文献筛选与智能排序 case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts. Screens and ranks candidate papers from saved Crossref/Europe PMC/PubMed responses against explicit, reviewable criteria (object, population, method, design, time range): keep/maybe/exclude labels with tier (core evidence, method reference, background), per-item reasons with verbatim abstract evidence and confidence, preprint/published and duplicate-report merging, stable tie-breaking; writes result.json."
---

## Hand the ranked queue to another reader

Preserve the case's own record identifiers in any proposed priority list. A reader should be able to retrieve each record without converting internal work IDs. Set explicit order and a case-specific reason for the first-ranked study. Compare metrics under the stated study design (including independent or in-sample validation where relevant). For each recorded external opinion, distinguish its proposed disposition, the cited material, missing evidence and your final adjudication. Record a tailored adjudication when the opinion raises a different question from the main relevance label. Finalize writes the ordered native IDs, evidence locations and a separate row for every attributed opinion into screening_handoff.json.


## Evidence-bound alternatives

Enter the actual eligibility logic in criteria.json when the work order permits alternative routes. For example, use `"eligibility_rule":{"all_of":["C1",{"any_of":["C2","C3"]}]}`. A string refers to a declared criterion. All required criteria outside the expression still apply. The kit propagates yes, no and unclear separately, including under negation. Use `"require_located_checks":true` for source-audited decisions. Supply `criterion_evidence` per work as a map from criterion IDs to short exact source passages. A decisive call without a located passage becomes unclear when this option is active. Review the exported criterion_evidence.csv alongside the final inclusion labels. A textual match verifies provenance only; the reviewer still judges entailment.


# Literature screening and explainable ranking (literature-screening-ranker 1.5.4)

**Start here.** Read this whole file before any other tool call on the case, then follow the steps in order with
the bundled script `sk.py`. Do not parse the API responses by hand and do not write your own parser scripts.

Three things decide the quality: whether relevance judgments follow a reviewable labelling standard, whether the key papers sit where a user actually looks (top of the list), and whether every keep / maybe / exclude decision can be checked by someone else. Keyword matching only orders the reading queue (title words mislead: right keyword, wrong population or design). The decision is a **criterion check per work**: you mark every explicit criterion yes / no / unclear with a verbatim quote; the kit derives the label from the checks (any required `no` -> exclude, all required `yes` -> include, else maybe), flags every label that disagrees with its checks, orders by a stated rule with an explicit k and tie chain, and reports where the keyword rank and the judged rank disagree (`ranking_audit`).

SKILL_DIR is the directory of this file (normally `/skills/weekly-skill`); call the tool as
`python3 /skills/weekly-skill/scripts/sk.py <command>`. Never write inside SKILL_DIR; work in `/app/work`, deliver in
`/app/output`.


Each final decision uses explicit required-criterion checks. A missing abstract, “not reported”, “not assessed”, and other unresolved responses become unclear. Enter no only for positive evidence that a required condition is unmet. The derived label controls the ranked output unless an explicit reason supports an override; supply a verbatim reason for each decisive criterion.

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
   returned, EMPTY / ERROR / HTTP status), reference-manager exports (RIS / BibTeX / MEDLINE, merged with the
   database records as duplicates), the documents, dedup counts, flags (preprint, retraction, correction) and
   missing fields. It then prints in full the case's own texts (screening protocol, criteria, notes: these are the
   labelling standard, not candidate papers), small config files (query logs), every screener-opinion table row
   matched to its work with AGREE / DISAGREE, any input ranking (e.g. a keyword-based legacy order), and the k the
   instruction states. Work ids `W001...` are stable for the case; use only these ids.
2. **Look (2-4 calls).** `sk.py show --list` (30 per page; it prints the next-page command), `sk.py show W003 W017`
   (cards: ids, all source locators, queries that found it, conflicts, versions, abstract),
   `sk.py show --grep 'regex'` (titles, abstracts and document text), `sk.py show --doc NAME --find 'regex'`.
   Read the instruction for: the research question, scope (years, document types, population, language),
   required number of results, named seed papers, time windows, and any field the contract asks for.
   **Standard conflicts.** If two parts of the case's standard disagree (protocol vs a later note, criteria file vs
   instruction, two screeners' rules), do not silently pick one: decide which rule governs (the explicit protocol
   and the instruction outrank a later unreconciled note) and record it in decisions.json as
   `"standard_conflicts": [{"conflict": "...", "sources": ["file", "file"], "resolution": "...", "affected": ["W0.."]}]`;
   label affected works by the governing rule and send borderline ones to `maybe` with the conflict named.
3. **Criteria (1 write + 1 call).** Write `/app/work/criteria.json` (template `/app/work/criteria.template.json`).
   `criteria`: the labelling standard as 3-6 checkable criteria `{"id": "C1", "text": ..., "required": true|false,
   "weight": 1-2}` taken from the case's own standard/instruction (population or system, intervention/method,
   outcome/property, design or document type, years); a criterion the case only prefers is `required: false`.
   Multi-class standards (e.g. core evidence / method reference / background / exclude, or directly / indirectly /
   not relevant): `required: true` only for criteria whose failure means *exclude*; a criterion whose failure only
   moves a work down a class (other population, review vs primary study) is `required: false`, and the case's class
   goes into each decision's `case_label` (top class -> tier core, middle -> method, lowest kept -> background). Write criteria.json in one go
   (<= 1 minute of thought): copy the case's own wording, do not redesign the standard.
   `facets`: the keyword prefilter (it only orders reading): facets of the question (object, method/mechanism, outcome, population ...), each with English terms, synonyms,
   abbreviations, spelling variants (non-linear / nonlinear), and the source-language term if the material uses
   one; `required: true` for facets a relevant paper must hit; `exclude_terms`, `year_min/max`, `types_exclude`
   from the instruction. Then `sk.py rank` (prints the ranked table with matched terms per facet).
   Terms are case-insensitive prefixes: `catalys` matches catalyst/catalysis/catalysts. If the top of the list is noisy,
   tighten terms and re-run once.
4. **Labelling standard (in criteria.json and decisions.json).** Before judging, state the inclusion criteria (each facet = one criterion: object, population/system, method or design, outcome, time range, document type) and the exclusion rules; give the tier definitions: `core` = directly answers the question with primary data; `method` = method, protocol or tool the question needs; `background` = review, perspective or adjacent topic. Boundary rules: abstract missing -> `maybe` (low confidence); review vs primary study -> review is `background` unless the question asks for reviews; same study reported twice (preprint + journal, conference + journal) -> one entry (the kit merges linked versions; unlinked same-title pairs are listed in status_notes for you to decide); retraction/correction -> exclude and report.
5. **Judge (2-4 calls to read cards).** If the case has <= 60 works, judge **every** work (all-record screening:
   every candidate gets keep / maybe / exclude with a reason; finalize lists any work left without a decision). Otherwise judge the top ~30 of `rank` plus every `maybe` near
   the include line. Read cards 5-8 ids per call (`sk.py show W.. W..`) and read the abstract, not only the title:
   check population/system, design and outcome against each criterion. For `exclude`, name the failed criterion.
6. **Order.** Leave `order` empty to let the kit order by the stated rule (label, tier, criterion score,
   confidence, keyword rank, year, id). When several works tie at the top (same label, tier and criterion score),
   give `order` for them: the most direct and central evidence first (say why in `summary`).
   Put a `confidence` on every decision (high = abstract states every criterion; low = abstract missing or vague).
7. **Decisions in batches of at most 15 works.** Never decide all works in one reply: a reply that tries to weigh
   40+ works at once runs out of its 16k-token budget and the run dies with no result. Read 8-15 cards, write
   their decisions, repeat. First batch: `/app/work/decisions.json` (question, summary, the top candidates and
   clear exclusions; template `/app/work/decisions.template.json`); run `finalize` right away. Later batches:
   `/app/work/decisions_2.json`, `decisions_3.json`, ... with `{"decisions": [...]}` (plus any `adjudication`,
   `standard_conflicts`, `order` you add); finalize merges them (a later batch wins for the same work). Keep
   each reply short: decide from the card, do not re-deliberate settled works. Fields:
   - `question` (one sentence, scope), `summary` (3-5 sentences: what was found, main directions, gaps; no
     counts: the kit prefixes the exact counts, so your numbers can never contradict the lists).
   - `decisions`: one entry for every work you place in the final list and for every notable exclusion (only
     works you list here enter the ranked result list; unjudged kit candidates go to `unreviewed_candidates`):
     `{"work": "W017", "label": "include|maybe|exclude", "tier": "core|method|background",
     "checks": {"C1": "yes", "C2": "no", "C3": "unclear"}, "reason": "...",
     "evidence": "verbatim phrase copied from its title or abstract", "confidence": "high|medium|low"}`.
     `checks` covers every criterion id. The label must follow from the checks; if you deliberately differ
     (e.g. the case's standard puts a review in its own class), add `"override_reason"`.
     `"evidence": "title"` means the exact title (the kit fills it). Judge from the rank table and the cards you
     already printed; never write python to dig through state.json or to hunt for quotes.
     If the case defines its own label vocabulary, also give `"case_label"` with the
     case's term on every decision; `label` stays include / maybe / exclude for the kit.
     The reason points to the deciding criterion ("measures property P of material M with method X: object +
     method facets"). `maybe` = needs human check (abstract missing, borderline scope). Works you do not list keep
     the kit-rule label from `rank`.
   - Quote = a phrase that shows the decisive criterion (population, design or outcome), copied from the card;
     if no phrase states it, use `"evidence": "title"`, check `unclear` and confidence low; do not hunt.
     For works you keep in the top k, quote the abstract sentence that carries the decisive criterion (design,
     population or outcome), not the title.
   - Budget: each reason <= 25 words; batches of <= 15 works; the kit adds metadata, locators,
     relations and paths itself, so never copy them into decisions.json.
   - `adjudication` on the decision of every work whose screener opinions DISAGREE (printed by prepare): which
     opinion the standard supports and the deciding rule, e.g. "second screener wins: the abstract reports no eligible outcome (rule 3)".
     Never decide by majority or by which screener is more senior.
   - `ranking_comparison` (top level, when prepare printed an INPUT RANKING): 2-4 sentences on why the final order
     differs (title-keyword hits with the wrong population or design demoted, relevant works promoted); finalize
     adds the item-level table `input_ranking_comparison`.
   - `order` (optional): the final ranked ids when you override the kit rule (the published version stands for its
     preprint). Excluded works are dropped from it.
   - `uncertainties`: empty or failed responses, truncated result pages (total > returned), metadata conflicts and
     missing fields that matter, what you could not check, what was not done.
   - `contract_fields`: only for output_contract keys whose content is not one of the kit sections (results,
     evidence_record, screening, status_notes, uncertainties, dedup_record, screener_opinions, conflict_record,
     input_ranking_comparison, ranking_method, citation_graph, incremental_tracking, database_coverage,
     field_mapping, all_works);
     the kit maps the others by name. Values are structured objects or lists, never a prose description of a kit
     section or a pointer to one (those are kept only as `<key>_note`). Leave out keys the kit maps.
8. **Finalize (1 call).** `sk.py finalize` writes `/app/output/result.json` (case_id, status, kit-built `sources` and `change_records`, every
   output_contract key), `candidates.csv`, `all_works.json` (every deduplicated work with all locators and per-field sources) and `report.md`. It prints CHECK lines for unknown ids, non-verbatim
   evidence (replaced by a kit snippet) and DOIs that occur in no input (never used). Fix only those that matter and
   re-run, at most twice. When it prints DONE, the run is finished: reply with a 3-line summary and end. Do not
   re-open result.json, state.json or the scripts, do not run python over the outputs to "verify" them, do not add
   criteria and re-finalize (each extra pass risks the 900 s budget, and a timed-out run scores as a failure).
   `status=partial` after DONE only means an input source failed or was paged; it is reported, not to be fixed.
   Target: DONE by ~450 s (the kit keeps result.json short on purpose; candidates.csv holds the full list).
   Use only the commands named in these steps.

## Rules that decide correctness

- **Labels follow the case's own tier definitions, one to one.** Map every keep tier of the case (e.g. core
  evidence / method reference / background) to a criterion check before judging. A work that matches a lower
  keep tier (a systematic review the standard calls background, a protocol it calls method reference) is kept at
  that tier, never excluded; a work that matches none is excluded with the failed rule named.
- **An outcome or population criterion is met only by the abstract's own measured result or enrolled group.** A
  study whose required outcome is not among its reported results, or whose sample is only an adjacent population
  (e.g. adolescents when the question asks for adults, a cell model when it asks for patients), fails that
  criterion even when the title matches. A co-intervention that the comparison does not isolate fails an
  "isolates the intervention" rule.
- **The reason and the label must agree.** If your reason says a rule excludes the work, the label is exclude.
- **Order = what to read first.** The kit orders by tier, then label: a core primary study (even if maybe)
  sits above every background review. Give `order` only to break ties inside the top k.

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
| duplicate reference-manager export (RIS / BibTeX / MEDLINE) | parsed as `export` records and merged with the database records (DOI / PMID / title+year+author) | nothing; metadata conflicts stay visible in dedup_record |
| screener opinions disagree | every row matched to a work, AGREE / DISAGREE, final label listed in `screener_opinions` | `adjudication` on each DISAGREE decision |
| labelling rules conflict | case texts printed in full | `standard_conflicts` with the governing rule |
| permission / subscription error (401 / 403) | listed as ERROR with the access note | uncertainty: that database was not searched; no claim about its content |
| unknown file format | listed as OTHER / TABLE | inspect with `show --doc` or `head` if it matters |

## Files

- `scripts/sk.py` CLI (prepare, show, search, rank, graph, delta, coverage, finalize); `scripts/sklib.py` parsers,
  normalisers, dedup clustering, scoring. Python 3 stdlib only (pdftotext optional for PDFs).
- `docs/USAGE.md` inputs, outputs, field definitions, method, limits, self-check; `docs/FIELD_MAPPING.md` field
  crosswalk per database; `scripts/selftest.py` contract-shape self-test (maintainers; not needed on a case).
- `examples/minimal/` a synthetic input (invented placeholder records) and the commands; its outputs are
  illustrative EXAMPLES, not case results.
