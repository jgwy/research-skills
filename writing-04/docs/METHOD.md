# Method, new capabilities and boundaries

## 1. What a base agent does not do reliably
| capability | base agent (same model, no skill) | citekit |
|---|---|---|
| finish a long citation job in budget | may run out of time with no output | a pre-build at `init`, then one bounded recipe |
| renumbering after delete/move/merge | renumbers by hand or not at all; no proof | tokens carry record ids, numbers assigned after all edits by first appearance; for numeric systems the rendered text is re-parsed to prove order 1..N and that every listed work is cited |
| dedup with reasons | silent merges or none | rules D1-D7 + guard G1, one logged decision per matched pair (`dedup_log.csv`) |
| keep prose untouched | free rewriting | wording check: text outside citation markers compared to the input, unrecorded changes are reported |
| metadata truth | trusts the list | Crossref DOI lookup + title search, field-level mismatch report, fills only empty fields with provenance |
| traceability | prose summary | every citing sentence -> marker -> formatted reference -> input record (file + paragraph/line) -> check |

## 2. Pipeline
1. `init` parses manuscript and every reference source into one record schema (src + loc kept), detects the target
   style and network permission, and prints an audit (dangling, uncited, order, placeholders, paragraph-end clusters,
   uncited claim-like sentences, missing fields, conflicts between exports, near-miss author-year citations).
2. The agent decides (decisions.json): product shape (process / scope / draft), edits, merges to confirm or reject,
   field fixes with sources, claim-citation verdicts, open items.
3. `verify` (optional, time-boxed) checks records against Crossref; unreachable network is reported, not retried.
4. `build` applies everything on tokenised text, renumbers, formats, exports, renders previews, writes result.json
   (audit report first, full product inline) and proves consistency.

## 3. Algorithms
- **Marker tokens.** Each in-text marker becomes `⟦c|form|R5,L9⟧`; edits operate on tokens, so deleting a
  paragraph removes its citations and nothing else needs manual renumbering. Numbering is a single pass over the final
  paragraph order; ranges are compressed (`[3-5]`), numbers sorted inside a marker.
- **Author-year resolution.** Surname + year match, accent-insensitive; a/b suffix by title; fuzzy fallback
  (edit distance 1 or year +/-1) resolves and flags the mismatch instead of failing.
- **Dedup.** Token Jaccard on normalised titles (CJK bigrams), first-author key, year window, DOI/arXiv identity,
  preprint detection by container/DOI prefix; union-find; canonical = most complete non-preprint member or the one
  agreeing with Crossref.
- **Formatting.** Type-aware mapping tables in `reference/style_rules.md` (GB/T 7714-2015 type codes, author
  truncation, uppercase surnames; APA 7 with sentence case guarded by proper nouns found in the manuscript).

## 4. Boundary vs existing tools
- **Reference managers (Zotero, EndNote, NoteExpress)** format and deduplicate libraries well, but need field codes in
  a Word file to renumber, do not read an agent's plain-text manuscript, do not judge whether a cited work supports a
  sentence, and log no reasons for merges. citekit works on plain text/JSON/Markdown inputs and records reasons.
- **General chat model alone**: can judge claim support but loses bookkeeping on long lists.
- citekit does not replace full-text verification: claim checks are title/abstract level unless the case supplies
  full texts; it does not implement Chicago, MLA or publisher-specific styles (flagged when requested).
