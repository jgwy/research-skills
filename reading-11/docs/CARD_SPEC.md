# Item card specification (reading-benchmark-kit 1.7.1)

An item set is `{"version_note": str, "task_understanding": str?, "answer_format": str?, "extra_result": {}?, "items": [card, ...]}`.

| field | required | meaning |
|---|---|---|
| item_id | yes | stable id (keep the workorder's id, e.g. Q1); never reuse an id for a different question |
| task_type | yes | numeric_extraction, condition_extraction, claim_verification, comparison, conflict_check, not_reported, definition, method, other |
| question | yes | self-contained question in the case language; names object, condition, unit |
| input_material | yes | paragraph ids the answerer may use (defaults to the evidence ids) |
| answerable | no (true) | false = the material does not report it; the correct answer is a not-reported statement |
| reference_answer | yes | short answer with verbatim numbers, units, uncertainty and condition |
| key_facts | yes if answerable | 2-4 atomic facts: `accept` strings and/or `numeric {value, rel_tol | abs_tol}`; `core` (default true); `near` label stems (required on every numeric fact when a card has 2+) |
| forbidden | no | `[{id, desc, patterns}]`: typical wrong readings; any non-negated pattern in an answer gives 0 (a negation word in the same clause just before it, e.g. "no conflict with Y", "与 Y 不冲突", cancels it); a pattern that occurs in the question is a lint error |
| evidence | yes | `[{paragraph_id, quote}]`, quote verbatim from the material (whitespace-insensitive) |
| scoring_rule | no | `{"2":..,"1":..,"0":..}`; generated from the key facts when absent |
| require_citation | no (true) | false = full marks without a paragraph id |
| difficulty, difficulty_reason | yes | easy / medium / hard and why |
| data_license | no | defaults to the case's license, else "not stated; evaluation use only" |
| notes, condition, uncertainties | no | free text; card uncertainties are copied into result.uncertainties |

The kit adds `cite_ids` (evidence ids + input_material), `card_sha256` (hash of question, material, answer, facts,
forbidden, evidence, rule) and `itemset_version`.

## Scoring rule (bk_score.py, deterministic)

Normalisation: Unicode NFKC, lower case, unified minus signs and µ, collapsed spaces. Numbers are parsed from the
answer including `1.2e-3`, `1.2 x 10^-3`, decimal commas.
- 2: every key fact found, a correct paragraph id cited (full id or its `P012` tail), no forbidden pattern.
- 1: every core fact found but the citation or a non-core fact is missing; or at least half of the facts with a citation.
- 0: otherwise; any forbidden pattern; a not-reported claim on an answerable item with no fact found (false refusal);
  for unanswerable items any answer without a not-reported statement; empty, binary or non-string output.
- Role binding: for a fact with `near`, a matching value counts only if its owner is this fact. The owner is the
  fact of a label right after the value (optionally after one unit token: "5 mL solvent-B"), else of the nearest
  label before it in its clause (split at , ; and sentence ends), else the nearest following label in the clause,
  else the nearest label within 80 characters. Shared labels bind every fact that owns them; a label inside a
  longer label of another fact is ignored. Swapped values therefore miss both facts.
- Fabrication guard (answerable=false): an un-negated affirmative claim (validated, was tested, 证实, 适用于, ...) or a
  number not found in the reference, the evidence quotes or the cited paragraphs gives 0, unless the reference uses it.
- Answers longer than 4000 characters are truncated to 4000 and flagged `overlong_truncated`.

## Technical synthetic checker probes

| probe | text | required score |
|---|---|---|
| gold | reference + [citation] | 2 |
| gold_with_context | gold + the evidence quotes | 2 (catches over-broad forbidden patterns) |
| source_quote | only the evidence quotes, verbatim, + citation | 1 or 2; advisory (a miss flags source wording that binds a value to another label; logged, not blocking) |
| no_citation | reference with ids stripped | 1 |
| partial | first half of the key facts + citation | 1 |
| wrong_number | gold with every number x1.37 | 0 (or <= 1 when text facts remain) |
| swapped_roles | gold with the values of the first two `near` facts exchanged | <= 1 |
| distractor | uncited paragraph with the most key-fact hits + citation | <= 1 |
| false_refusal | "does not report this" + citation (answerable items) | 0 |
| fabricated | invented value + citation (unanswerable items) | 0 |
| hedge_plus_claim | "not reported" + an invented validation claim (unanswerable items) | 0 |
| empty / malformed | "" / binary bytes | 0, flagged |
| overlong | gold + > 4000 chars of padding | 2, flagged |

A mismatch is a checker defect (rule too strict / too lax) recorded in failure_library.json with the raw probe text.
These logs are technical: they are not agent scores and do not validate the reference answers semantically.

## result.json fields

`case_id`, `status` (answered | partial | insufficient_evidence | input_error), `result` (task_understanding,
workorder_source, itemset_version, items[] with judgeable flag and checker agreement, answer_format,
scoring_protocol, synthetic_checker, real_run (extractive baseline per-item auto/review scores, agreement, raw output paths), failure_analysis, version_log, how_to_rerun, artifacts, run_status),
`claims` (one per item: kind, item_id, statement, evidence = list of {paragraph_id, quote, verified, location}, source_id, location, condition, verified),
`uncertainties` (not_reported, conflict, needs_human_review, input_issue, scope, checker_scope). Any other
output_contract key is present and points to `result`.

## Old rule vs kit rule

`rule_comparison.json` re-scores every probe with the common keyword rule (all key values present anywhere -> 2,
else 0; no role binding, citation, forbidden patterns or fabrication guard) and counts, per probe type, how often
each rule gives the score the 0/1/2 rubric requires. It is computed on the same item set and probes, so it shows
where the old rule is already enough and where it mis-scores (no citation, partial, swapped values, hedged fabrication).
