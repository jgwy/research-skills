---
name: weekly-skill
description: "Required for every 文献证据溯源与事实核验 (evidence tracing and fact verification) case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Splits each claim into sub-judgements, finds minimal verbatim evidence (paragraph, page, sentence), judges supported / partially_supported / contradicted / insufficient_evidence, lists conflicts, writes checked evidence cards. Also for '帮我核验这句话' / citation checks."
---

# Evidence tracing and fact verification (claim -> sub-judgement -> evidence -> location -> verdict -> reason)

**Start here.** Read this whole file before any other tool call on the case, then follow its steps in order with the bundled scripts; do not hand-build the deliverables or write your own generator scripts.

What this skill adds over a plain agent: a paragraph index of every supplied source (JSON, PDF with page numbers,
text), candidate retrieval with number matching, a fixed four-level verdict rule set that separates "topically
related" from "supports", and a deterministic checker that proves every quote is verbatim at its cited location,
recomputes sentence/page locations, enforces verdict gates, aggregates sub-judgements and lists cross-source
conflicts. You do the reading and judging; the scripts do indexing, locating and checking.

## Hard rules for this run

- No subagents, no web search, no internet: only the files under `/input`. Do not write your own parser or
  generator scripts; use the bundled ones. Keep every reply short (well under 4,000 words); one claim per step.
- Budget: 64 model requests and 900 s in total. A complete `/app/output/result.json` exists from step 1 on; it is
  rewritten each time you run `finalize.py`. Run `finalize.py` after every 3 claims. If `search.py` prints `LATE`,
  or you have used about 45 requests, write the remaining verdicts compactly and finish.
- Language: write every prose field (`text` of sub-judgements, `rationale`, `qualifier`, `searched`, `limitations`,
  `counter_evidence_check`, `corrected_claim`, the final summary) in the language of the case instruction
  (Chinese instruction -> Chinese prose); quotes stay verbatim in the source language; verdict codes stay the four
  English values. The evidence cards follow the same language.
- Claims are questions to check, not facts. Never use outside knowledge as evidence; never invent numbers,
  pages or quotes. A quote must be copied character for character from `search.py --show` output.

## Steps

1. `python3 /skills/weekly-skill/scripts/ingest.py`
   Indexes every source under `/input` (organizer `material.json`-style paragraph lists keep their own
   `paragraph_id`; PDFs get `<SRC>-pPP-NN` ids with page numbers, OCR only for pages with no text layer), reads the
   claims (`/input/claims-to-verify.json` or any claims list), and writes a skeleton result. Read its summary:
   source ids, abstract-only / missing sources, pages without text, the claim list.
   If it prints `no claims found`, read `/input/case.json` and the JSON files under `/input` yourself and write
   `/app/work/claims.json` as `{"claims":[{"claim_id":"...","text":"..."}]}`; then continue.
   If there is no readable source at all, run `finalize.py` (status becomes `input_error`) and stop.
2. For each claim, in order:
   a. `python3 /skills/weekly-skill/scripts/search.py --claim <ID>`: cue analysis (comparators, causal words,
      scope words, significance, negation, hedges, numbers and which paragraphs contain them) and the top candidate
      paragraphs. Candidates are only topically related until you have read them.
   b. `python3 /skills/weekly-skill/scripts/search.py --show <PID> [<PID> ...]` (at most 3 ids per call): full text
      with numbered sentences. Read the result/table paragraph, not only the abstract. Use
      `search.py --grep "<regex>"` for an exact number or phrase, `--q "<words>"` for a different angle
      (e.g. limitations, the opposite finding, the other source).
      `--claim` also lists COUNTER-EVIDENCE candidates (same topic plus negation / limitation wording): read the
      relevant ones in the same `--show` call. Before any supported or partially_supported verdict, record in
      `counter_evidence_check` what contrary or limiting evidence you looked for and what you found (quote it as
      `qualifies` / `contradicts` evidence if it bears on the claim).
   c. Decompose and judge (rules below), then write `/app/work/verdicts/<ID>.json` with one heredoc
      (`cat > /app/work/verdicts/<ID>.json <<'EOF' ... EOF`), format below.
3. `python3 /skills/weekly-skill/scripts/finalize.py` after every 3 claims and at the end. Fix every `ERROR`
   (usually a quote that is not verbatim: re-copy it from `--show`) and every `WARN` you agree with, then re-run.
   Stop when it reports no errors, or when the budget is nearly spent (then the status stays `partial` with reasons).
4. Final reply: one short paragraph (status, verdict counts, main conflicts). The deliverables are already in
   `/app/output`: `result.json`, `evidence_cards.md`, `evidence_cards.csv`, `verification_checks.json`.

## Decomposition (split it, without duplicates)

One sub-judgement per independently checkable element of the claim:
`fact` (what was done / observed), `numeric` (each number with its unit and condition), `comparison` (direction
and comparator: A vs B, which baseline), `causal` (X causes / leads to Y), `scope` (population, setting,
generalisation words: all, any, always, consensus, including ...), `significance` (significant, p, CI),
`attribution` (who reported it: this paper's own result vs a cited work vs another source), `method`.
Do not split a phrase that cannot be false on its own; do not check the same element twice and never add a
sub-judgement that only restates the comparator, the attribution ("reported by this study") or a detail already
inside another sub-judgement (finalize.py warns on near-duplicates). Typical size: 1-4 sub-judgements; a simple
claim is one sub-judgement. Mark the element the
claim is mainly about with `"core": true`, background parts with `"core": false`.

## Verdict rules (four levels; apply to each sub-judgement)

- **supported**: the quoted passage entails the sub-judgement as worded: same subject, direction, comparator,
  magnitude (equal or within the stated rounding), population / condition, significance, and no stronger certainty
  than the source ("suggests" in the source does not support "proves").
- **partially_supported**: the core is entailed but something is missing or weaker: association stated as
  causation, hedged result stated as certain, a narrower population or condition than claimed, an approximate
  value, or support only from abstract/discussion wording without the result itself.
- **contradicted**: the source explicitly says the opposite or a different value for the same quantity under the
  same condition (e.g. claim "significantly lowered", source "showed no significant difference"; claim 30 %, table
  gives 12 % for that comparison; claim "higher", table shows lower).
- **insufficient_evidence**: the sources do not report it. Includes: only topically related passages;
  extrapolation beyond what was tested (a claim about a population, material, protocol or comparator the paper
  never studied is NOT contradicted unless the paper explicitly excludes it); values that would need figure
  pixels or supplementary files that were not supplied. Always say where you looked (`searched`).

Tests that prevent the two classic errors:
- False support: ask "would a reader who sees only this quote be forced to accept the sub-judgement?" If the
  quote is about the same topic but does not state the asserted element (number, direction, comparator, scope),
  it is not support.
- Missed support: before writing insufficient_evidence, check the results text, tables (rows are inside the
  paragraph text) and figure captions, and `--grep` the key number or term once.
- Preserve comparator, negation, significance and conditions exactly; check which column / group / time point a
  table value belongs to before using it.
- Causal upgrade: a claim of causation resting on an association, or on a paper that says causality is not
  established ("no causal claim can be made", "cannot infer causality"), gets `insufficient_evidence` for the causal
  sub-judgement (quote the disclaimer with stance `qualifies`), not `contradicted`. Use `contradicted` only when the
  source reports evidence against the effect (null result, opposite direction, a different value).
- Cross-check numbers inside the source: when a value appears in a table and also in the text (abstract,
  results, discussion, figure caption), compare them. If they disagree (different value, a stated ratio
  that the table values do not give, two places naming one group differently), record it under `inconsistencies` with
  both quotes and say which one your verdict relies on. `inconsistencies` is for one source disagreeing with
  itself; two sources disagreeing is a conflict (evidence with opposite stances, listed automatically).
- A sentence citing other work ("[11]", "et al.") is secondary: it supports "the paper reports that X found" but
  not "this study showed". Abstract wording that is stronger than the results: quote both, judge by the results.

Claim-level verdict (finalize.py recomputes it and warns on a mismatch), using `core` = the claim's own
assertions (the effect, the number, the comparison, the causal link) and non-core = a premise or background clause
("because ...", "according to an earlier survey, ..."): all supported -> supported; some core element supported or partially
supported and something else fails -> partially_supported (the qualifier names the failing part and how); no core
element supported and a core element contradicted -> contradicted; otherwise insufficient_evidence. A supported
background element never rescues a contradicted core. Override only with `"override_reason"`.

Conflicts: when two sources (or abstract vs results of one source) disagree on the same sub-judgement, give both
quotes with `stance` "supports" and "contradicts", use partially_supported (or insufficient_evidence if neither side
is the cited source) and explain the possible reason only from the material (design, population, measure,
time point). finalize.py lists both locations under `uncertainties`.

## Verdict file format (`/app/work/verdicts/<claim_id>.json`)

```json
{"claim_id": "CL1",
 "subclaims": [
  {"id": "CL1.a", "text": "reminder R shortened the return delay vs no reminder",
   "type": "comparison", "core": true, "verdict": "supported",
   "evidence": [{"pid": "X-P017", "quote": "exact words copied from --show", "stance": "supports"}],
   "rationale": "Table row: median 4 days vs 9 days, same loans"},
  {"id": "CL1.b", "text": "the delay with the reminder was 2 days", "type": "numeric", "core": true, "verdict": "contradicted",
   "evidence": [{"pid": "X-P011", "quote": "...came back after a median of 4 days...", "stance": "contradicts"}],
   "rationale": "the source gives 4 days; no passage states 2 days"},
  {"id": "CL1.c", "text": "...", "type": "causal", "core": false, "verdict": "insufficient_evidence", "evidence": [],
   "searched": "results, Tables 1-3, discussion; grep 'opinion|survey'", "rationale": "reasons were not studied"}],
 "verdict": "partially_supported",
 "qualifier": "direction supported; the stated delay is contradicted (4 days, not 2)",
 "limitations": [{"detail": "one library", "pid": "X-P006"}],
 "inconsistencies": [{"description": "methods say 120 loans per group, Table 1 lists 118",
   "sides": [{"pid": "X-P001", "quote": "..."}, {"pid": "X-P017", "quote": "..."}],
   "effect_on_verdict": "verdict uses the table value"}],
 "counter_evidence_check": "searched limitations/discussion and grep 'however|not'; P024 says only printed books were included -> added as qualifies",
 "corrected_claim": "wording the evidence does support"}
```
Limitations must come from the material (sample size, design, single setting, abstract-only source) with the
paragraph id that shows them; no generic boilerplate, and never claim a table or section is absent without
checking it with `--grep`. `inconsistencies` is optional (only real ones).
`stance` is one of supports, contradicts, qualifies (adds a condition/limitation), context. Use 1-2 minimal quotes
per sub-judgement (for a number or comparison that appears both in a table and in the text, quote both): the shortest complete sentence or table row that decides it (quotes may be a sentence fragment;
join non-adjacent fragments with "..."). The `pid` must be the paragraph the quote comes from; finalize.py
computes page, sentence number and checks the text.

## Exceptions (what to do, what is recorded)

| situation | handling |
|---|---|
| PDF page without text layer | ingest OCRs up to 6 pages (`--ocr-pages N` to change); OCR quotes are marked `ocr`; remaining pages listed in uncertainties |
| abstract-only or missing source | judge only what the abstract states; add a limitation; missing declared files become `source_missing` |
| claim needs a figure value / supplement | insufficient_evidence with `searched`; never estimate from captions |
| claim cites a source that is not supplied | evidence only from supplied sources; say the cited source was unavailable |
| compound claim, evidence for part only | split; each part gets its own verdict; claim verdict by the aggregation rule (partially_supported needs a supported core part) |
| conflicting sources | both quotes and locations, qualified verdict, reason from the material only |
| request outside claim verification (e.g. "summarise", "translate") | out of scope for this skill: state it and do not produce verdicts |
| budget nearly spent | finalize.py anyway: unassessed claims are listed as `not_assessed`, status `partial` |

## Output (`/app/output/result.json`)

All `output_contract` keys of `/input/case.json` plus `case_id`: `status` (answered / partial /
insufficient_evidence / input_error, with `status_reason`), `result` (verdict scale, summary counts, per-claim
verdicts with sub-judgements, evidence, qualifier, conflicts, limitations, corrected wording, source metadata),
`claims` (one evidence card per sub-judgement: kind, statement, verdict, evidence quotes, source_id, location =
source + paragraph id + page + sentence, rationale), `uncertainties` (not reported / cannot determine, conflicts,
limitations, unverified quotes, pages without text, unassessed claims), `validation` (checker errors, warnings,
auto-corrections). See `references/method.md` for the method, field dictionary and a worked synthetic example.
