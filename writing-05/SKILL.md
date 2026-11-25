---
name: evidence-ledger-writer
description: "Read first for ANY /input/case.json task on evidence-driven writing (文献证据驱动写作: 论断清单—证据表—成稿, evidence map, 引用核验, 证据强度, 不确定性; writing or auditing a draft from supplied papers). 15-25 call recipe + checker: critical appraisal of the source, verbatim quotes verified against paragraph ids, support verdicts, A-D strength, calibrated argued prose, early result.json with all output_contract keys, DOCX/PDF previews, verification report."
---

# Evidence-ledger writer (v1.4.3)

You are the expert reviewer; the kit only makes your work checkable. Deliver **claim list → evidence table →
manuscript**: each factual sentence ends with `[Cn]`; each `Cn` has a verbatim quote at a block id, a support
verdict, an A–D grade with rationale. `scripts/evidence_kit.py` (stdlib) verifies it and writes the outputs.

## Run recipe (≈ 15–25 tool calls; budget 64 requests / 900 s)

```bash
KIT=/skills/weekly-skill/scripts/evidence_kit.py   # adjust if the skill is mounted elsewhere
python3 $KIT init        # 1. index /input, brief, skeleton /app/output/result.json, SOURCE ANOMALIES
python3 $KIT show 1      # 2. then show 2, 3 ... one call each until "(END)"; never cat whole files (>8 KB is cut)
#                          3. APPRAISE: at most 2 python calls, then write claims at once (see below)
#                          4. append claims to /app/work/claims.jsonl (<= 6 lines per call) + /app/work/ledger_meta.json
python3 $KIT check       # 5. fix every ERROR (append corrected line, same id); refreshes a partial result.json
#                          6. write /app/work/draft.md
python3 $KIT build       # 7. full checks + deliverables + result.json + previews; fix ERRORs, build again
```
`show`/`get`/`find`/`check`/`build` print `t+Ns`. **Time plan: claims written by ~t+300s; at t+480s stop improving, finish the draft and run `build`.** Never end without a
successful `build`. Do not read the kit source (`scripts/*.py`), the lexicon or task.md. Do not open PDF/PNG previews.

## Step details

1. **init** prints task, language (Chinese instruction → Chinese manuscript; quotes stay in source language),
   output_contract keys, organizer and PASS/FAIL constraints, machine-detected SOURCE ANOMALIES, skipped files, and
   whether a **draft to audit** exists (audit mode: units D1…Dn in `/app/work/evidence/draft_units.md`).
2. **show N** pages the material (≤ 7000 chars; references hidden, `--refs` to include; `find "term"`). LONG
   MATERIAL: `outline N` then `get ID ID …`. `CITES-OTHERS` blocks are second-hand. PDF tables: `pdftotext -layout -f P -l P f.pdf -`.
3. **Appraise like a critical reviewer (the most important step).** In at most 2 `python3` calls (one script, all checks; do not pre-verify quotes — `check` does that) recompute what the text claims
   from its own tables: percentages, ratios, sums of parts, fitted constants, unit conversions; test
   statistics for consistency (p in [0, 1], t vs p, χ² ≥ 0, n vs %); compare abstract ↔ body ↔ tables ↔ captions ↔
   supplied extra files; check reference-list oddities and novelty claims; note confounds (variables changed
   together), missing replicates, dropped conditions. Each discrepancy becomes a `conflicting` claim (both quotes) and
   a `conflicts` entry with your recomputed value in `derivation`. Before calling something a conflict, try the
   other plausible baseline, denominator or unit (e.g. percent vs fraction, per-group vs pooled n); unresolved doubts go to
   `human_confirmation`, not to the prose. Copy names, units and conditions exactly.
4. **Claims** — `/app/work/claims.jsonl`, one JSON object per line (the fields below suffice; open the templates only to fix an ERROR:
   `templates/claims_example.txt`; schema
   `templates/ledger_template.json`; grading `reference/strength_rubric.md`): `{"id":"C1","claim","source_role",
   "evidence":[{"source_id":"S1-P012","quote","locator"}],"support","strength","strength_rationale","conditions","uncertainty"}`
   - 8–12 atomic claims in 2 appends of ≤ 6 lines (a long single write costs minutes of generation): the key findings, method facts that bound them (design, n, conditions,
     statistics) and every discrepancy from step 3; never reuse a quote for a different quantity;
   - `quote`: ≤ 30 words copied exactly — no paraphrase, translation or "..." joins (use 2 items);
   - inside JSON strings never use ASCII `"` for quotation marks (write “ ” or 「 」), or the line breaks;
   - `support`: supported | partial | conflicting | not_supported | not_found;
   - `strength`: A (replicated + statistics, or independent sources agree) | B (own result, small n / no test / one
     condition) | C (interpretation, mechanism, secondary citation, abstract-only) | D (not found / contradicted).
     Grade each claim on its own evidence (a design fact stated plainly can be A/B even when findings are C);
   - `source_role`: own_result | method | author_interpretation | secondary_citation | background | metadata |
     derived (+ `derivation`) | planned; gaps → `not_found` claim (D) + `gaps` entry.
   `/app/work/ledger_meta.json`: `{"title":..., "sources_meta":[{authors, year, title, journal, doi, "status":"from
   material, not verified online"}], "gaps":[], "conflicts":[], "human_confirmation":[], "overall_strength":"one line: study-level
   grade and why", "change_log":[]}`; audit mode only: `"revisions":[{"unit":"D2","original","revised","verdict","reason"}]`.
5. **check**: wrong block id (suggests the right one), non-verbatim quote, number not in the cited block, strong or
   causal verb on grade C/D, "widely/共识" from one source, gap cited as fact, untagged sentence with numbers. Fix
   ERRORs; never delete honest gaps to silence it.
6. **Draft — write as an expert answering the research question, not as a list of claims.** Open with the direct
   answer and its strength; organise by argument (what is shown → how strong and why → where it breaks: conflicts,
   confounds, missing data → bounded conclusion and what would settle it); end with a conclusion paragraph. Report unfavourable results too;
   every recomputed number in the prose must be one your python printed. Explain strength in words (e.g. "single bench study, no replicates or statistics"), not bare grade letters. Wording per
   grade (`templates/manuscript_patterns.md`): A 结果显示/showed; B 在该研究条件下/under the tested conditions; C 作者推测
   /may; D 材料未报告/not reported. No causal wording for associations, no consensus from one study, conflicts stated
   with both values, secondary citations attributed, nothing absent from the material. Tags go before the full stop
   (`……[C3]。`, `[C2, C5]`, `[C1、C3]`); sentences of pure reasoning may stay untagged. Follow genre, audience, length,
   sections. Audit mode: the manuscript is the corrected text; every changed sentence has a `revisions` entry.
7. **build** writes `/app/output`: `deliverable.md` (claims, evidence table, manuscript, gaps/conflicts/confirmations,
   revision log, per-sentence verification), `manuscript.md`, `evidence_table.csv`, `.docx`, `.html`, `.pdf` + PNG,
   `verification_report.md`, `result.json` (all output_contract keys + case_id, status, uncertainty, verification).
   `status` is `complete` only with 0 errors and all constraints PASS; otherwise `partial` — keep it honest.
   When build prints `status=complete`, stop and reply with a 3-line summary; do not re-inspect the outputs.

## Exceptions

Abstract only → strength ≤ C and say so. Disagreeing sources/sections → `conflicting` claim with both quotes and both
values. Facts absent from the material → `not_found` + `gaps`, 材料未报告 / not reported, no web. Unreadable file →
listed by init; gap + grade D. Reference metadata → from the material only, unverified, for human confirmation.
Time short → `build` now; a partial status is acceptable, a missing result.json is not.

## Files

`scripts/evidence_kit.py` (CLI; imports sibling `ek_*.py` modules), `templates/` (claims_example.txt, ledger_template.json, manuscript_patterns.md),
`reference/` (strength_rubric.md, wording_lexicon.json), `README.md`, `docs/` (USAGE, METHOD, EVIDENCE = validation and limits), `examples/minimal/`
(**EXAMPLE ONLY**), `tests/run_selftest.sh`.
