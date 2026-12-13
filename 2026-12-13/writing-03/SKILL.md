---
name: faithful-rewrite
description: "Required for every 保真改写 / faithful de-AI rewrite case (/input/case.json naming a Word .docx with numbered targets E01-E08, highlights and comments): read this SKILL.md first. Rewrites only the numbered passages into drop-in text without AI padding, repetition or inflation, keeping every fact, status, citation placement and claim strength; writes result.json with replacements and a fidelity checklist."
---

# Faithful rewrite of flagged manuscript passages

Purpose: an editor has already flagged passages (E01, E02, ...) in a Word manuscript. For each one, produce a version
that can replace the original paragraph verbatim, reads like a careful researcher wrote it, and says exactly what the
original said: same facts, same research status, same citations on the same claims, same strength. Nothing outside
the numbered passages changes.

Dependencies: Python 3.8+ standard library. `lxml` is optional (only for the extra revised .docx copy).
No network, no model-specific setting. Scripts are in `scripts/` next to this file (`/skills/weekly-skill/scripts/`).

## Start here (keep the whole run under ~15 tool calls)

1. **Extract** (one call; writes a contract-complete placeholder result at once):
   `python3 /skills/weekly-skill/scripts/extract_targets.py /input/case.json --work /app/work --out /app/output`
   It resolves the Word file from the case (`material.path`, then `materials/`, then any .docx under /input), checks
   its SHA-256 against the case, and prints: author requirements (scope, genre, language, locks), then for every
   target its full paragraph text, HIGHLIGHT spans, COMMISSION (the native Word comment = the editor's brief),
   KEEP EXACT tokens (numbers, citations, codes) and STATUS/HEDGE/NEGATION words. Full paragraphs, unnumbered
   context, tables and references are in `/app/work/targets.json`; read a table or neighbouring paragraph there
   when a target refers to it. Also read the case's `case_specific_instruction` and the common instructions.
2. **Draft all passages in one file**: write `/app/work/edits.json` (schema below) for every target in one write.
For a Word replacement, keep linked citation labels and Word field displays intact. Leave note markers immediately after the evidence they explain. If a rewrite cannot preserve a native attachment, the builder keeps the original Word passage and marks the document output partial; provide a narrower replacement and rerun.
3. **Build and check**: `python3 /skills/weekly-skill/scripts/build_result.py --work /app/work --out /app/output`
   It prints `OK` or `WARN` per target, then writes `/app/output/result.json`, `result.md` and
   `revised_manuscript.docx` (only numbered passages replaced; comments kept). Fix every WARN that is real (edit
   edits.json, rerun); for a WARN that is intended (e.g. a number that appeared twice and is now stated once), say
   why in that target's `review_flag`. When flagged spans, units and field attachments have been resolved, stop. A remaining partial export needs a specific explanation.

If the Word file is missing or unreadable, the placeholder stays with status `unable_to_determine` and the problem
listed; never reconstruct a manuscript from the case description.

## Give each sentence a scientific job

Find the information that would be hardest to reconstruct if the sentence were lost. Lead with that observation, condition, proposed action or attributed finding. Place general interpretation after its closest observation. If two clauses say the same thing, keep the wording that identifies who, what, when and how much. Keep a shared premise in scope for every clause it originally governed. Material in a highlight can contain a unique exception even when its surrounding phrase is disposable.

Before moving a claim, identify the observation to which its citation belongs. Compare the complete bundle including the threshold operator, measurement units, which endpoint changed, reference level and interval for each group. A plan and an observation may share a value. Keep the verbs that distinguish them. Preserve a reported equality or strict bound at its actual precision. For a signed change, check the subtraction order. Present the comparator and finding closely enough that a reader can recover the direction without looking at the checklist.

After drafting, prefer a short pair of exact evidence spans over descriptive labels. For evidence distributed across sentences, use separate rows. State any legitimate removal of repetition and name the sentence that retains its unique content. Resolve any measured unit, inequality or citation-bundle change reported by the builder. When the issue is genuinely ambiguous, leave the affected claim faithful to the source and flag the exact wording for human judgment.

## How to rewrite one target

Read the whole paragraph, its highlight, its commission and the paragraph before and after. The highlight marks the
specific defect; the replacement covers the whole numbered paragraph, so you may re-link its sentences, but every
non-highlighted proposition must survive.

**Diagnose the pattern, then apply the matching move** (name both in `issue` and `change`):

| AI pattern in the highlight | Move |
|---|---|
| Stock opener / filler ("众所周知", "随着……的快速发展", "In recent years, ... has attracted increasing attention") | Delete it; start with the paragraph's real subject or finding. |
| Empty significance or praise ("发挥着不可替代的作用", "提供了新思路", "sheds new light on") | Replace with the concrete content the paragraph already gives: what the method does, what the study can show. If the paragraph gives no concrete content, delete the claim; never invent one. |
| Restating the same trend or number | Say it once, in the sentence that carries the data; keep each distinct item (each trait, stage, value) visible. |
| Mechanical summary / parallelism ("一方面……另一方面……", "首先……其次……最后", "not only... but also") | State the actual relation in one plain sentence (order, condition, dependency). |
| Vague risk or effect ("存在一些不足", "会带来一定的挑战", "may pose certain challenges") | Name what is affected and how, using only the paragraph's own terms (which signal, which measurement, which condition); keep what is unmeasured as unmeasured. Do not replace one vague phrase with another ("可能受到影响") and do not add a mechanism the source does not state. |
| Inflation of evidence ("有力地证实了", "无疑表明", "strongly proves", "is the key determinant of") | Downgrade to what the evidence type supports: a correlation/frequency "is associated with / accounts for x of y", a comparison against a null model "lower than expected under the null model", an interview "said / reported". |
| Over-generalisation ("适用于各类场景", "具有广泛的推广价值", "applies to all settings") | Restate the actual sample or study scope as the boundary; keep any follow-up as a suggestion or plan. |
| Any deleted inflated claim | Remove it outright. Do not keep it in negated form ("not applicable to all settings", "does not prove", "并非适用于所有场景"): a negated echo keeps the AI framing and adds a claim the author never made. |
| Highlighted wording that contradicts the paragraph's own data | Follow the data and the commission; record the contradiction in `review_flag`. |

**Protect (every point below maps to a fidelity row when the passage contains it):**
- Research status: planned / proposed / expected / design value / pending freeze / not yet tested / completed. A plan
  stays a plan (keep 拟、计划、预计、待、尚未 / plan, will, expected, pending); a design value is not a measured value.
- Objects, data and comparators: every number with its unit, sample size, comparator and source of the comparator.
  Do not compute new numbers (ratios, differences, percentages) that the source does not state.
- Terms and definitions: keep the manuscript's technical terms and abbreviations; no synonyms for defined terms.
- Method steps and direction: order of steps, gating conditions ("only after X"), increase vs decrease per variable.
- Citations: each citation stays attached to the same clause/claim; never add, drop, merge or move one.
- Shared premise and negation scope: a qualifier or negation that covers several clauses must still cover all of them.
- Evidence kind: observation, interpretation, plan, constructed example, participant self-report, literature
  finding. Keep each in its own kind: a constructed example is not data, a self-report is not an observed sequence,
  another paper's finding is not this study's result.
- Contrasts and concessions: keep the connective that sets a recommendation, expectation or other study against
  this study's unmeasured or opposite state (但 / 而 / however / whereas / rather than) in the same order.
- Claim strength and boundary: keep hedges (可能、部分、尚待 / may, suggest) at the same strength; keep exceptions
  and dissenting cases; never strengthen a descriptive relation into a causal one.

**Writing standard:** same language as the passage (an English passage stays English even if the comments are in
Chinese); same register and genre as the author requirements; specific subjects and verbs; one claim per sentence
where the original overloaded one; usually shorter than the original. Do not add hedges, facts, citations or
transitions the original does not need. Do not copy the label (`[E01]`) into the replacement.

**Unchanged passages:** if the case or commission allows keeping a passage that is already clear (e.g. "E01 若原句已
清楚，可保留并说明理由"), either keep it (`kept_unchanged: true`, `issue` = why it is already clear: which status,
object and scope it states plainly) or make a light, equivalent edit that is a real improvement. Do not rewrite it
just to show activity.

## edits.json schema

```json
{
  "E01": {
    "replacement": "full drop-in paragraph text, no label",
    "kept_unchanged": false,
    "issue": "pattern found in the highlighted text and where",
    "change": "move applied (deleted / merged / made concrete / downgraded / bounded) and what replaced it",
    "fidelity": [
      {"point": "research status", "original": "short verbatim span", "revised": "short verbatim span", "status": "preserved"},
      {"point": "citation [3] on detection-rate values", "original": "...", "revised": "...", "status": "preserved"}
    ],
    "review_flag": "empty, or what the author must check (contradiction, missing evidence, intended deletion)"
  }
}
```

Fidelity rows: 3-6 per rewritten passage, one per protected point that the passage contains (status, numbers and
comparator, terms, method/direction, citation ownership, negation/premise scope, evidence kind, strength/boundary).
Quote short verbatim spans copied from both texts (build_result.py warns when a quoted span is not found). `status` is `preserved`, `deleted (repeat)` for
an intentionally removed duplicate, `deleted (stock phrasing)` for removed filler or inflation, `bounded` when a claim
was narrowed to the source's evidence, or `needs author check`. Mark a row `preserved` only after comparing the two
quoted spans; a checklist that claims more than the text does costs more than an honest `needs author check`.

## Output contract (written by build_result.py)

`/app/output/result.json`: `case_id`; `result` = `scope` + `passages` (id, location, action, original, replacement,
issue_diagnosed, change_made, fidelity_checklist, automatic_checks, review_flag) + flattened `fidelity_table`;
`evidence` (per target: location, highlighted spans, commission, source quote); `status` (`success` when every target
has a replacement and no unexplained citation/number difference; `partial` with the reason otherwise;
`unable_to_determine` when the manuscript is unavailable); `uncertainties` (review flags, SHA mismatch, missing
targets); `run_record` (skill version, input path and SHA-256 vs declared, Python version, steps, docx copy result;
model and sampling are whatever the host harness used and are not visible to the skill). If the case names another
output directory, pass it as `--out`.

## Configuration and reuse

- Scope: targets are found from paragraph labels (`[E01]`, `【E01】`, `E01:`) and from comments that start with an
  ID; any count (E01-E09) works. Targets inside table cells are supported. Unnumbered paragraphs are context only.
- Language, genre, locks, author wishes: read from the requirement table/comments printed first; they override the
  defaults here. A case-level `case_specific_instruction` overrides both.
- Other inputs: a direct `.docx` path works as the first argument; `--work/--out` relocate files.
- Self-check before finishing: every ID present; each replacement is the whole paragraph; no new numbers or
  citations; status words and hedges still expressed; build_result.py shows no unexplained WARN.
