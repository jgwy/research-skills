---
name: "context-flag-judgement"
description: "Required for every case of the scientific-writing task 语境判别：AI 特征是否构成编辑问题 (/input/case.json with a Word manuscript whose script-flagged candidates are yellow-highlighted and carry native comments). Read this SKILL.md first: it gives a three-command workflow that locates every candidate, judges each one 应修改 or 应保留 from its context, and writes a validated result.json with evidence and a run record."
---

# Context judgement of script-flagged expressions

A deterministic script has flagged candidate expressions (contrast/negation, ordinals, emphasis, background
lead-ins, connectors, hedges, recommendations). For **each listed candidate** decide one thing: is it an editing
problem in this context (**应修改**) or a normal academic expression that carries meaning (**应保留**)? A form
match alone never decides. Do not rewrite the manuscript and do not judge anything outside the candidate list.

Budget: finish inside ~25 tool calls. Python 3.8+ standard library only; no network.

## Start here (three steps)

```bash
S=/skills/weekly-skill/scripts          # or the directory holding this SKILL.md
python3 $S/extract_candidates.py /input/case.json --work /app/work --out /app/output
cat /app/work/manuscript.md             # read ALL of it once; it is the whole Word file, numbered
```

1. **Extract.** The script reads case.json (material path, `candidate_groups`), the Word body, tables, yellow
   highlights and native comments; resolves every candidate id to its marked span, paragraph, section, neighbours
   and cross-referencing paragraphs; reads the author-requirements table (scope, locks, design notes); writes
   `manuscript.md` (candidates shown as `⟦C0X-n: text⟧`), `candidates.json`, `decisions_template.json`, and a
   placeholder `/app/output/result.json` so a deliverable exists from the start. Options: `--ids` to override the
   candidate list, `--genre`, `--context N` neighbour paragraphs. If no candidate is located, search
   `manuscript.md` for the excerpt in the candidate table; never invent a candidate.
2. **Judge** every candidate with the test below and write `/app/work/decisions.json` (copy the template; one
   object per id, in order). Write it in one go; keep each field to 1-3 sentences.
3. **Finalize.**
   `python3 $S/finalize.py --work /app/work --out /app/output --model "<model id if your runtime states it>"`
   It checks ids (each exactly once, none extra), strict labels, non-empty fields and that every quote is verbatim
   in the manuscript, then writes `result.json` (case_id, result, evidence, status, uncertainties, run_record),
   `result.md` and `run_record.json`. Exit 2 lists problems: fix `decisions.json` and re-run. Stop when it says
   `status: success`.

## Establish what is actually marked

First confirm the candidate list and identify what each mark covers. A script mention inside a reviewer comment does not enlarge a complete explicit candidate list. For a group, compare each marked member with its local content and then check later navigation, dependency and author locks. Look for a reference to a particular item even when it uses different words. Confirm it points to this very list. The grouped output is one decision. Do not expand a short marker into every sentence between the first and last ordinal.

The same expression may occur in a section with an indispensable condition and in a section where it is rhetorical padding. Distinguish the two locations using an adjoining clause, paragraph number or native Word comment. A quotation must fit within one paragraph. For a comparison across two locations supply two evidence rows. A missing paragraph or ambiguous repeated excerpt is a reason to locate better evidence, never a reason to alter the author's unmarked text.

## The decision test (apply to each candidate, reading the whole sentence, its paragraph, and anything it points to)

Judge **the marked words only**, not the sentence they introduce. Do the deletion test: mentally remove just the
highlighted span (for a group: the ordinal labels). **If the remaining text still states the same facts, conditions,
contrasts and limits, the span is packaging -> 应修改, however important the following sentence is.** If removing it
loses a definition, a negation, a condition, an order, a comparison or an evidence limit, or makes the text claim
more than before -> 应保留. Then check the opposite risk: does the span itself claim more than the evidence nearby
supports? -> 应修改.

Two common distinctions:
- An attention flag such as "值得注意的是" before an important finding or exception is still 应修改: the finding
  carries the information; the direction is "drop the flag (or use a plain relational word such as 但/此外 where a
  contrast must be signalled) and keep the finding with its numbers".
- Ordinals over parallel facts that have no order, no dependency and no later back-reference (e.g. three
  descriptive statistics) are 应修改; ordinals are 应保留 only when sequence, dependency or a later reference to a
  numbered item exists. Read the paragraphs after the list for such references.

**应保留** when the marked expression carries one of these functions (name it in `function`):
- **Definition / concept boundary**: "X 不是 A，而是 B" that fixes what a core term means, especially when later
  measurement or analysis depends on it, or the author locked it.
- **Causal or inferential limit**: "…并不说明…", "并非…" that blocks a causal reading the data cannot support,
  or separates association from mechanism; a limitations sentence stating what the design cannot show.
- **Scope / applicability / clinical or safety condition**: "特别是…者需…", "仅限于…", "不适用于…",
  "须先…再…" when it names population, setting, threshold, precondition or exclusion.
- **Method order or dependency**: sequence words or ordinal lists when steps run in a real order, later
  steps depend on earlier ones, or the text later refers back to a numbered item ("上述第 3 步", "见第二部分").
- **Measurement corroboration / result contrast**: a progressive or parallel structure joining two independent methods,
  datasets or outcomes that each carry their own statistics; a contrast separating two metrics that behave differently.
- **Ethics or commitment** clauses, and anything the author's lock list covers.
- **Warranted intensity**: a strong modal or intensifier backed in the same place by a guideline, threshold, regulation or design reason.

**应修改** when the expression is packaging or claims more than the evidence:
- **Empty lead-in / background / significance**: era-and-trend openers, "受到越来越多关注", generic "意义重大"
  claims, where the next sentence already carries the facts or nothing specific follows.
- **Pure connector or emphasis with no relation**: attention-flag phrases before a sentence that adds
  no contrast, exception or condition (often repeating the previous sentence).
- **Ranking without basis**: superlatives, "more important" rankings or certainty markers when the text gives no
  comparison supporting the order, or the adjacent data contradict it.
- **Overclaim**: causal or decisive wording drawn from correlational, cross-sectional or single-site
  data, especially when a nearby sentence states the limitation.
- **Over-extrapolated prescription**: policy, clinical or management recommendations stated as universal from an observational or small study.
- **Inflated aims or value declarations** beyond the stated design or the researcher's role (promising mechanisms from
  a descriptive design, advocacy slogans in a research argument).

Rules that prevent the costly errors:
- Look **backwards and forwards**: definitions, design notes in the requirements table, later cross-references,
  and limitation sentences decide many cases. Quote the distant sentence when you rely on it.
- If a candidate mixes packaging with a real boundary, decide by what the marked span itself contributes; when it
  carries a protected function, choose 应保留 and say which wrapper words could be lighter in `direction`.
  Never choose 应修改 with a direction that deletes or weakens a definition, condition, negation scope, method
  order or evidence boundary.
- For 应修改 say exactly what to remove or downgrade and which facts, numbers, citations and limits must survive
  (`protect`). For 应保留 say what must be protected and why. Directions describe operations; do not write the new
  sentence.
- A grouped candidate (`candidate_groups`, several ordinals in one paragraph) gets **one** decision under its
  group id, reasoning over all members.
- Do not add uncovered highlights or other sentences as new items; mention them only in `uncertainties` if they
  affect a judgement.
- Rule codes in the candidate table or input (S-codes) are surface triggers, not verdicts; say so when relevant.

## decisions.json fields (one object per candidate)

| field | content |
|---|---|
| `id` | candidate id exactly as listed (group id once) |
| `observed_feature` | the surface form in plain words, e.g. "negation-contrast structure" |
| `trigger_vs_rule` | complete the prefilled line: does the surface form actually meet the named rule's definition (e.g. an in-paragraph list is not a consecutive paragraph-initial ordinal event)? A rule hit is not a verdict |
| `decision` | `应修改` or `应保留` (nothing else) |
| `function` | the role in this context (definition / causal limit / scope condition / method order / corroboration / empty lead-in / overclaim …) |
| `evidence` | list of `{"paragraph": N, "quote": "verbatim words"}` from manuscript.md: the candidate sentence plus the neighbouring or distant sentence that decides it |
| `direction` | handling: what to remove or downgrade (应修改) or keep as is (应保留); no rewritten text |
| `protect` | information that must not be lost: numbers, citations, populations, conditions, order, definitions |
| `uncertainty` | optional; only a real doubt |

## Exceptions and status

- No Word file / unreadable: finalize writes `unable_to_determine`; name the missing file in uncertainties.
- A candidate not locatable: judge it from the candidate table only if its sentence is findable in manuscript.md;
  otherwise leave it out, and finalize reports `partial` with the id.
- Declared sha256 mismatch: recorded automatically in uncertainties.
- Running low on budget: write decisions.json for all ids with your best judgement first, finalize, then refine.

## Reproducibility

`run_record` in result.json records the skill and script versions, input path and sha256 (with match to the
declared hash), case id, model (or "not exposed"), sampling settings, steps and validation results. Re-running
the two scripts on the same Word file reproduces the extraction and checks; the judgements are the agent's.
See `README.md` for reuse on other manuscripts and the checklist.
