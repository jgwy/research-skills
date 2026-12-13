---
name: incremental-literature-tracker
description: "Required for every 最新文献发现与追踪 case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts. Replays a literature subscription over saved Crossref/Europe PMC/PubMed/arXiv snapshots and local import states: watermark/snapshot-based increment detection in a requested time window and time zone, stable dedup keys across DOI/PMID/arXiv/title, classification of truly new, late-indexed, version updates, retractions/corrections and already-seen items, idempotent alert sets with digest and new watermark; writes result.json."
---

# Incremental new-literature tracking (incremental-literature-tracker 1.5.0)

**Start here.** Read the case, its exact window and replay policy, and the input inventory. Work offline. Use the paginated route below for an explicit transport manifest and cursor history. For ordinary saved bibliographic responses use the existing `sk.py` workflow. Case-specific boundaries and output requirements take priority.

## Cursor-driven replay

When a replay must read a page manifest, use the portable functions in `scripts/page_chain.py` in the replay itself. For a standalone Python deliverable, copy that file as the beginning of the requested program and append your case reader and event handling. For a multi-file deliverable, keep the module beside the replay and import both functions. Rebuild from the supplied inputs on each fresh run, including after a changed receipt or page status.

```python
plan = page_chain(pages, initial_cursors, ordered_window_ids)
usable = committed_rows(plan, deliveries)
```

Normalize manifest column names to page, window, source, cursor_in, cursor_out and status, and pass the designated success value as the fourth argument if it differs from `"ok"`. Give pages in source transport order. Use `receipt=` for another row-to-page key. Each page must have a unique ID. The program advances even through empty successes and rejects any page that cannot start from its own source's last committed token. A retry from that token can resume independently.

**Process only usable rows from here on.** Filter before decoding dates or identifiers, building edition histories or emitting any notice, reference, repair, quarantine or pending item. Record blocked pages from `plan["rejected"]`. For each window use `plan["checkpoints"][window_id]`. An accepted row cannot enter earlier than its page's window in `plan["accepted"]`. Apply capture and publication times within those constraints. Keep original receipt IDs. Respect exact boundary operators. For a staged publication, record when captured, why deferred, when effective, and its actual release window or pending status.

Use the canonical publication identity and highest verified edition for notices. A repair retires only the identified conflict. A citation requires an observed directed source-target pair and source evidence. Collapse repeat routes and keep counter updates separate. Save enough state to resume without repeated side effects. For a requested replay check, recalculate from the modified inputs and reconcile all outgoing and pending rows with admitted pages. Keep the supplied originals unchanged. Deliver the requested replay and outputs directly. The snapshot instructions below apply only to the snapshot route.

## Bibliographic snapshots

Three things decide the quality: whether each time window really yields the papers that are new relative to the previous snapshot, whether duplicates and false alarms are suppressed, and whether every increment decision can be replayed. The kit classifies each current item against the previous snapshot and the window with the date field it used, so every alert has a replayable basis.

SKILL_DIR is the directory of this file (normally `/skills/weekly-skill`); call the tool as
`python3 /skills/weekly-skill/scripts/sk.py <command>`. Never write inside SKILL_DIR; work in `/app/work`, deliver in
`/app/output`.


Build alerts from the primary identities attached to each old response record or from explicit seen-ID state. References and identifiers appearing in abstracts are discovery leads, not imported works. Distinguish an unchanged retraction flag from the first observed correction, and inspect which snapshot actually introduces a published-version DOI.

## Preserve the subscription window on replay

Use the named time zone exactly as documented in the case, passing the IANA zone name or UTC offset to `delta --tz`. For the snapshot command, a date-only endpoint covers the local day and timestamp endpoints are inclusive by default. For a half-open subscription hold captures exactly at the right edge for the next window. A date-only event that cannot be placed relative to a boundary within its day stays unresolved. Date evidence too coarse for the requested window requires review. Keep source time, comparison zone and date field in the run record. Treat a re-index timestamp alone as insufficient to establish a paper's first appearance. The next-state ledger postpones future and unresolved events. Pass that saved state as part of `--previous` on the next run. Do not silently discard different works that happen to share a title.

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
At finalize it also writes `gain_check`: the same snapshot tracked the plain way (alert every record whose
publication date falls in the window, exact-DOI dedup, one main-term query) against the kit's identity-, index-date-
and version-aware classification, with the false and missed alerts the plain rule would produce by class. The kit
fills it from your files; nothing to write, and never put such numbers in your own text.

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
4. **Identify the states (from prepare).** Find the previous snapshot / import state / watermark files and the current-window responses (prepare marks file names that look like states; open small state files with `sk.py show --doc NAME` or `head -c 1500`). Read the subscription config, the window start/end and the time zone from case.json or the state file; if the window is not given, use the last watermark as start and the latest retained retrieval date as end, and say so.
5. **Delta (1-2 calls).** `sk.py delta --previous 'state/*previous*' --current 'responses/*' --window-start 2000-01-01 --window-end 2000-01-31 --tz UTC` (globs or substrings of input paths). It prints per-class counts, the alert digest, the new watermark and one line per item with the date field it used. Classes: `new`, `new_late_indexed`, `new_article_via_supplement` (a component record whose parent article the snapshot lacks: report the parent DOI), `version_update`, `retraction_or_correction`, `retracted_item` (alert), `already_seen`, `non_article_record` (peer-review report, decision letter), `out_of_window_before/after`, `date_unknown` (suppressed or review). Dates come from the current run's records only. Apply the topic criteria to every alert class alike. If several windows/runs exist, run delta once per window in order (previous = everything before it).
6. **Alerts (in decisions).** Every alert class item must get a decision: off-topic alerts `exclude` with reason "off-topic" (finalize then removes them from the alert set, recomputes counts and digest, and the accounting closes). Put alert items first in `order` with `label: include` and `tier` = `new_finding` / `version_update` / `retraction_or_correction`; suppressed items `exclude` with the reason (the kit class plus the key or date behind it). Merge alerts per work (one alert even if several databases returned it). The delta class decides alert membership: an `already_seen`, `out_of_window_*` or `non_article_record` item is never an alert on a relevance label alone (finalize moves it to the suppressed list). Crossref `indexed` is the latest re-indexing time, not a first-index date: a record created or published years before the window that shows up only because it was re-indexed is a legacy record, not news. Keep such an item only with `"kit_override": "<the record's own date field and value>"` when that field really falls in the window. Suppress a new record as a version or duplicate of a seen work only when they share an identifier or a kit version link; a related but distinct report (companion paper, trial update, different title) is a new alert with a `note` naming the related work. Output keys such as `alerts` / `notifications` are filled by the kit from its `alert_set` section (grouped by new_finding / late_indexed / version_update / retraction_or_correction, with the suppressed list, digest and accounting): do not write them in `contract_fields`. In `contract_fields`, under the contract's own key for the run log, give the subscription settings, the window, the retrieval time, result counts, the key rule, digest, new watermark, and what a repeated run does (failed or rate-limited sources are retried next run from the same watermark; already-alerted keys are never re-sent). Reminder content is not a scientific conclusion: describe what changed, not what is true.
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
     method facets"). `maybe` = needs human check (abstract missing, borderline scope); an item that clearly matches the subscription topic is `include`, not `maybe`. Works you do not list keep
     the kit-rule label from `rank`.
   - Every current-window record screened (works that exist only in the previous snapshot or state files are not
     candidates: never label them include; the kit keeps them out of the new results): when <= 70 works, give every
     current-window work a decision (a clear exclusion is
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

- `scripts/page_chain.py` admits pages and rows before a cursor-driven replay.

- `scripts/sk.py` CLI (prepare, show, search, rank, graph, delta, coverage, finalize); `scripts/sklib.py` parsers,
  normalisers, dedup clustering, scoring. Python 3 stdlib only (pdftotext optional for PDFs).
- `docs/USAGE.md` inputs, outputs, field definitions, method, limits, self-check; `docs/FIELD_MAPPING.md` field
  crosswalk per database; `scripts/selftest.py` contract-shape self-test (maintainers; not needed on a case).
- `examples/minimal/` a synthetic input (invented placeholder records) and the commands; its outputs are
  illustrative EXAMPLES, not case results.
