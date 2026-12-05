---
name: bilingual-term-library
description: "Required for every 专业领域中英术语库建设 case (an input.json or /input/case.json with mode build, audit or maintain): read this SKILL.md first. Builds, audits or maintains an evidence-linked Chinese-English terminology library from offline sources: verbatim quotes with locators, concept boundaries, merges with redirects, a pending table with reasons, and a full change and run record."
---

# Evidence-linked Chinese-English term library

Two scripts do the deterministic work; you make the concept decisions. A normal case takes 8-15 requests.
Python standard library only; no network.

## Start here (every case)

1. **Scan once.** `python3 /skills/weekly-skill/scripts/scan.py <input.json> --work /app/work`
   (no argument: it finds `/input/input.json`, `/input/case.json` or the first `input.json` under `/input`).
   Read the whole output: case parameters, every source with work_id, language, reading scope and its verbatim
   excerpts, source cards, same-work groups, the old table, a verbatim check of every old evidence quote,
   duplicate candidates and change requests. It also writes `/app/work/worksheet.template.json` (old rows and topic
   slots pre-filled). Do not open the scripts' source: the usage in this file is complete, and reading them costs requests.
2. **Decide** each row with the rules below and write the decisions as two NEW files (never overwrite the
   template; smaller writes avoid broken tool calls):
   - `/app/work/ws-1.json` = `{"rows": [...]}` with every old ID / topic row;
   - `/app/work/ws-2.json` = `{"rows": [new rows], "request_answers": [...], "summary_notes": "...", "limitations": [...], "library_version": "..."}`.
3. **Build.** `python3 /skills/weekly-skill/scripts/build.py <input.json> /app/work/ws-1.json,/app/work/ws-2.json <OUT> --model <model id> [--result /app/output/result.json]`
   `<OUT>`: the case's `output_directory` placed under `/app/output` (e.g. `/app/output/outputs/C01`), unless the run
   instructions name another folder. Use `--result` when the run asks for a result.json, then add any extra fields
   it requires. The build writes terms.json, pending.json, sources.json, evidence.json, changes.json, run-log.json,
   summary.md, terms.csv and raw/ (merged worksheet + first automatic output).
4. **Fix the printed CHECKS** by writing a small `/app/work/ws-3.json` with only the corrected rows (same term_id;
   given fields replace the earlier ones) and build again with `ws-1.json,ws-2.json,ws-3.json`. Stop when CHECKS
   is empty or every remaining item is explained in `limitations`. Do not hand-edit the generated JSON.

Minimal row example (shape only; invented content):
`{"term_id": "X-03", "action": "revise", "zh": "示例量", "en": "example quantity", "definition": "…", "usage_boundary": "…",
"aliases": ["示例变体"], "status": "collected", "status_reason": "英文对应由 A 改为 B，依据 S2-E1 定义句与 S5-E2 英文用法。",
"issues_found": ["旧英文对应无文献依据", "旧证据 OE-3 为编者转述"], "request_ids": [],
"supports": [{"source_id": "S2", "excerpt_id": "S2-E1", "quote": "", "support_type": "definition", "concept_note": "中文定义句"},
{"old_evidence_id": "OE-3", "concept_note": "只证明用法"}]}`

## Worksheet rules

Row fields: `term_id, action (keep|revise|merge|to_pending|add), merge_into, zh, en, definition, usage_boundary,
aliases, status (collected|pending), status_reason, request_ids, supports, issues_found`.
A support is `{source_id, excerpt_id, quote, support_type, concept_note}`; `quote` must be a verbatim substring of
that excerpt (leave it empty to cite the whole excerpt). To keep an old evidence record, use
`{"old_evidence_id": "OE-…", "concept_note": "…"}`. Add new concepts as rows with `action: add` and a new ID in the
old ID scheme. Also fill `request_answers` (one per change request: outcome done|partial|not_done and the answer),
`summary_notes` (3-6 sentences: what was checked, key revisions, what remains) and `limitations`.
Every row needs a `status_reason` (why collected or pending, what changed and on which evidence). Aliases must be
forms that occur in the materials (build.py flags others); put explanations in the boundary, not in aliases.
Write definitions and boundaries in the case's working language (Chinese for Chinese task inputs); keep both term forms as attested.

**Evidence**
- A definition needs a definition-bearing passage (… 称为 / 指 / is called / is used here to mean). A keyword in a
  title, abstract or list proves usage only (`term_usage`), not meaning.
- `bilingual_mapping` needs a passage that links the two forms, or the same object, scale, unit and condition stated
  in a zh and an en source; say which in `concept_note`.
- Two entries of one work (same work_id, DOI, or a translated/abstract page of the same paper) count as one
  independent source. Never present them as independent confirmation.
- Lab notes, slides, old table labels and editor paraphrases are not literature evidence. A quote that scan.py
  marks `not_in_materials` or `no_literature_source` cannot support a collected row; record it in `issues_found`
  (citing it as `old_evidence_id` keeps the audit trail; build.py files it under `rejected_evidence_ids`).
- Abstract-only or failed access: cite only what was read; say what the full text would have to show. Use the
  official labels in reasons: `missing` (not provided), `unread` (provided, not read), `access_failed`,
  `concept_mismatch` (the concepts really differ).

**Concepts**
- Merge only the same concept (word-form variants, 单复数, abbreviations, 同义词) and record the redirect; keep
  near neighbours distinct and say how they differ (e.g. total vs cumulative quantity, width vs radius,
  apparent vs true value, two classification schemes with different thresholds).
- Pick the canonical form best attested for the declared subfield; list the others as aliases with a short note in
  the boundary when their use is restricted.
- Usage boundary = the closest confusion or condition a writer must respect (method, range, material class,
  classification scheme), stated concretely.
- Collected = supported by verified evidence in both languages or by a documented mapping. Otherwise pending with the
  missing piece and the passage to look for next. Fewer than the target is fine; never invent terms or quotes.

## Mode checklists

- **audit** (old table to review): one disposition per old ID; for every row note what was wrong (mapping,
  definition, duplicate, unsupported evidence, paraphrased quote) in `issues_found` and `status_reason`; replace
  non-literature evidence with material passages where they exist, otherwise move to pending.
- **build** (topics, no table): one row per topic; choose the canonical zh/en pair from the sources; record the
  sources actually read and that no web search was done.
- **maintain** (old table + change requests): keep stable IDs, answer every request in `request_answers` and tag the
  affected rows with `request_ids`; merges keep the old ID as a redirect; a requested new term that lacks evidence
  goes to pending, not away; never delete silently.

## Budget and failure handling

Stay inside the run limits (requests, wall time). Build early; an honest partial table with pending rows and
listed limitations beats an unfinished perfect one. If a material file is missing or unreadable, scan.py lists it;
record it in `limitations` and continue. Human edits after the automatic build go into a new version with
`actor: human` in changes.json; never overwrite raw/.
