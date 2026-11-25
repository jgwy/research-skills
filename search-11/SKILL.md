---
name: weekly-skill
description: "Required for every 专利与技术文献检索 (patent and technical literature search) case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Parses facsimiles and exports, normalises publication/grant/application/priority numbers, lists observed family links, diffs claim versions, separates patents from papers and grades every source and status claim."
---

# Patent and technical literature search (numbers -> records -> family -> status -> claims -> topic)

**Start here.** Read this whole file before any other tool call on the case, then follow the steps in order with
the bundled scripts (`/skills/weekly-skill/scripts/`). Do not hand-build the deliverables or write your own parser.

What the scripts provide: facsimile text is read column by column (two-column patent pages, gutter
line numbers removed; image-only pages OCR'd in parallel with a per-page cache), every number in every document
is found and normalised by type
(`US6900017B2` grant, `US20100123456A1` pre-grant publication, `US12/345678` application, `US60/111222`
provisional, `PCT/US2004/012345`, `WO2005012345A1`, `EP...`, `CN...`), letter/digit OCR confusions are repaired
and flagged, front-page INID fields ((21) application, (22) filed, (45) date of patent, (43) publication date,
(60)/(63)/(65) related data, (51) classification, (73) assignee ...) are read into fields, and every number gets its ROLE on the page (own number, own application, prior
publication, related application, priority, cited reference), so a cited patent is never mistaken for a family
member. Documents holding several front pages are split at the boundary; the same publication seen in two sources
is compared field by field (conflicts listed); family groups are built from observed links only and typed (one
application / simple-family candidate / extended); claims are numbered with independent claims marked; claim 1 of
every pair of publications in a group is diffed word by word (earlier -> later) with independent-claim matching;
legal-status evidence is tabulated per record by source. You decide and explain; the scripts
parse, normalise, link, diff and check that every number and quote you report exists in the material.

## Hard rules for this run

- Use only the supplied files. No subagents, no web search, no login or paywalled database, no upload. Never state
  a number, family member, date, status or claim text that is not in the material.
- Legal status: the material is a snapshot. Report `current official legal status: unknown (not determinable
  from the supplied material)` plus the last observed event with its source and date (e.g. "granted, (45) Date
  of Patent per the USPTO facsimile"). A status field from a secondary export is reported as "<value> according
  to <source>, exported <date>; not verified against the official register".
- Family: only observed links (shared application / priority numbers, related-application data, a family id in
  an export). Say that the list is not exhaustive and whether the basis supports a simple family (same priority)
  or only a looser relation. Never call two patents one family because their titles or topics are similar.
- Budget: 64 model requests, 900 s; short replies. `patent.py build` writes a first `result.json`;
  `patent.py check` rewrites it.

## Steps

1. `python3 /skills/weekly-skill/scripts/ingest.py` (column-aware PDF text, OCR of image-only pages within a
   ~42 s budget per call, JSON/CSV exports, papers). If it prints `[OCR INCOMPLETE]`, run it again (cached pages
   are reused) until it does not. Read the case instruction: which numbers, topics and comparisons are asked.
2. `python3 .../patent.py build` -> patent records `P1..` (document, segment or export row) with numbers by
   role, claims, family groups `F1..`, cross-source conflicts, claim-1 comparisons and status evidence; it also
   writes a first complete `/app/output/result.json`. **Trust these tables; do not re-parse the PDFs or patch the
   scripts.** Look at raw text only to confirm a specific point (`show.py --doc D01 --page 1`). Then for detail:
   `patent.py records --from 0 --n 3` (INID fields, classification, dates, numbers with OCR flags),
   `patent.py number 'US 6,900,017'` (normalise + every occurrence), `patent.py claims --rec P1 --n 4`,
   `patent.py diff --a P2 --b P1 --claim 1` (two versions of one claim), `patent.py topic '(sensor* AND membrane) OR ...'`
   (boolean search over patents and papers, logged for the report; build the topic query from keywords, IPC/CPC
   classes and assignees seen in the records; run 1-3 variants, not more), `show.py --grep 'regex'` for anything else.
3. The source register lists what each saved response says about itself (query, date, source): cite these values, and
   report it when another supplied file states them differently. For each record you use, compare the same publication across sources (facsimile vs export): number, kind
   code, dates, assignee, title, status. A disagreement is a conflict to report with both sources.
   Use the kit's `claim_comparisons`: `added_limitation_clauses` / `dropped_clauses` (clause-level, OCR-tolerant:
   start from these), plus word lists, categories and independent-claim matching
   for the claim question: describe the scope change in your words only from those words; if claim-1 categories
   differ, compare the closest independent claims and say so. Give each added or dropped limitation its own item
   with the quoted words; recognition errors are not changes.
4. Write one file per query, `/app/work/answers/Q1.json`, `Q2.json`, ... (one heredoc each, under ~2,500 words), plus `/app/work/answers.json` holding
   only `source_register`, `uncertainties`, `not_done` (and `family_links_added` if any). Shape (the per-query file
   is one element of `queries`):
   ```json
   {"queries": [{"id": "Q1", "type": "number|topic|claims|status", "query": "as asked", "strategy": "how you searched (number forms tried, classes, keywords, sources)",
     "results": [{"pid": "P1", "numbers": ["<number>"], "role": "<role in the answer>",
       "number_relations": {"grant": "<number or 'not in material'>", "pre_grant_publication": "...", "application": "...", "priority": ["..."]},
       "dates": {"priority": "...", "filed": "...", "published": "...", "granted": "..."}, "assignee": "...",
       "family_observed": [{"member": "<number>", "basis": "<shared number and where it is printed>", "type": "<link type>"}],
       "legal_status": "unknown (not in material)", "legal_status_source": "...", "last_observed_event": "granted ... per (45)",
       "claims_scope": "claim 1 summary in your words, no wider than the text", "quotes": [{"pid": "P1", "quote": "verbatim text"}],
       "kind": "patent|technical_literature", "relevance": "why it answers the query", "confidence": "high|medium|low", "human_review": "what a person must verify"}]}],
    "source_register": [{"source": "<office PDF file>", "type": "official office facsimile (public document)", "grade": "green", "displayable": "bibliographic data, claims, short quotes", "limits": "snapshot; no status after the print date"},
                        {"source": "<secondary export file>", "type": "secondary export", "grade": "yellow", "displayable": "bibliographic fields with attribution", "limits": "status and family not verified"}],
    "uncertainties": ["..."], "not_done": ["..."]}
   ```
   Grades: green = official public document or register extract in the material; yellow = secondary export or
   aggregator (use with attribution, verify); red = needs login, licence or is confidential (do not access or show;
   say what capability is lost). Then `python3 .../patent.py check` and fix every `ERROR` (a number or quote
   not found in the material).
5. `/app/work/notes.json`: `{"conclusion": "...", "number_handling": "...", "family_and_status": "...", "claims_comparison": "...", "topic_findings": "patents vs papers", "limitations": ["..."]}`
   and `patent.py check` a last time. Final reply: 3-5 lines.

## Budget plan (64 requests, 900 s)

ingest (1-3 calls) -> build (1) -> records/claims/topic (3-6) -> one answers/Qn.json per question (one call each)
-> answers.json + notes.json (1-2) -> check (1). About 15-25 requests. Do not read whole documents page by page.

## Rules that decide correctness

- Publication number != application number != grant number != priority number; keep each in its own field with
  its kind code. A US pre-grant publication (A1) and the grant (B1/B2) of the same application are two
  publications of one application, and their claims usually differ: compare claim 1 of each.
- Claims: quote or paraphrase only what the claim says; mark independent claims; never widen a claim's scope or
  turn it into an infringement or validity opinion.
- Topic searches: patents and scientific papers are listed separately; a paper is prior art / technical context,
  not a family member. State the query, fields and classes used.
- OCR: a number repaired from OCR (`ocr_corrected`) is reported with the raw form and flagged for human check.
  A file holding several front pages is split into segments; keep the boundary and do not mix their fields.

## Exceptions

| situation | handling |
|---|---|
| number not found | say it is not in the supplied corpus; list the forms tried; no guess |
| same number, conflicting fields across sources | report both with sources; prefer the official document; flag |
| status only in a secondary export | attribute it with export date; current status unknown |
| missing fields (no claims, no dates) | `not in material` for that field |
| authorisation lacking (login, licence, confidential) | do not access; grade red; describe the degraded output |
| rate limit / timeout / failed response in the material | record as not executed for that source |

## Output (`/app/output/`)

`result.json` (all `output_contract` keys + `case_id`; named sections `summary`, `results` (queries with
answers, patent records with numbers by role, family groups, legal-status evidence, claim comparisons, topic
searches, technical literature), `evidence` (source register with green/yellow/red grades, links, cross-source
conflicts, OCR repairs, normalisation rules), `status`, `uncertainties`, kit-built `sources` and `change_records`), `patent_report.md`,
`patent_records.csv`, `family_links.csv`. Recompute with `ingest.py && patent.py build && patent.py check`.
See `README.md`.

result.json is capped at 60 KB by the kit (full data in /app/work/result_full.json and the CSV/MD files); put
long detail in those files, not in answers that you expect to appear verbatim in result.json.
