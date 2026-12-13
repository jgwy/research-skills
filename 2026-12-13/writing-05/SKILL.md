---
name: discussion-drafting-without-defensive-hedging
description: "Required for every research-discussion drafting case (/input/case.json with study records and a status-labelled outline): read this SKILL.md first. Drafts a complete, editable discussion that states findings at the strength the records support, keeps real design limits and negative results, and does not turn unverified outline questions into study defects."
---

# Drafting a discussion from records without redundant defensive language

A discussion draft goes wrong in two opposite ways: it drops real limits (design, negative results, power scope), or it
adds doubts nobody recorded (a collaborator's "could X explain it?" written as a flaw, a stack of "may / to some extent /
should be interpreted with caution"). This skill separates **recorded facts, real boundaries, author interpretations,
open questions, speculation and plans** before writing, so every qualification in the text has a source and a job.

## Start here (about 8-15 requests; stay well inside 64 requests / 900 s)

1. **Prepare the sheet.** `python3 /skills/weekly-skill/scripts/prep.py /input/case.json /app/work/discussion`
   It resolves the materials relative to the manifest, records their sha256, reads the length/language target from the
   task, classifies every outline item by its source-status tag, and lists untested/unrecorded fields. Then read every
   material file in full yourself: the tag classification is a hint, the records decide.
2. **Decide each claim** (table below) and complete the claim rows in `/app/work/discussion/sheet.md`: group, outcome,
   condition, point estimate + interval/test + unit copied digit for digit, status, use.
3. **Draft** the discussion to `/app/work/discussion/draft.md` (structure below). Save it early.
4. **Check.** `python3 /skills/weekly-skill/scripts/check.py /app/work/discussion /app/work/discussion/draft.md`
   It flags quantities found only in an outline or under a different sign, uncoupled estimates and intervals, sentences that reuse wording that exists only in unverified outline items,
   stacked or generic hedges, working-note text in the manuscript, and length. Every flag is a prompt to reread that
   sentence against the records. A value stated as a directional decrease can be the magnitude of a negative contrast. Keep that sign convention explicit. Real limits stay. For an estimate outside its expected row, recover the reported comparison, its two bounds, units and independent sample definition before touching the sentence. Revise, re-run once.
5. **Deliver** (see Delivery). The check log in `/app/work/discussion/record.json` is the replay record.

## How each kind of source item enters the text

| source status | in the discussion |
|---|---|
| recorded result (incl. null and unfavourable results) | state plainly: group, outcome, condition, estimate, interval, direction. No hedge on a result whose interval already carries the uncertainty. |
| design boundary / untested condition in the records | state once, attached to the conclusion it limits ("in the laboratory-scale runs at the single tested temperature" rather than a separate list of weaknesses). |
| author interpretation / mechanism with partial measurement | present as interpretation consistent with the specific measurement, and name that measurement's own limit (e.g. one sample, one time point). Do not upgrade to "demonstrated". |
| collaborator question the records answer | use the recorded fact if it helps the reader (e.g. a logged control), never the doubt. |
| collaborator question with no record | omit. Do not write it as a defect, a "possible confounder", a generic bias, or an "its influence cannot yet be assessed / remains to be verified" sentence. If an approved plan will measure it, the plan sentence may say what it will record. |
| speculation without data | omit. Never offer it as a likely cause or the "main" mechanism. |
| approved / funded plan | close with it in future tense, with its stated scope, design and timing. |
| unfunded suggestion | omit, or at most name the condition as untested; do not present it as a required next step. |
| outline conclusion that contradicts the numbers (e.g. "ineffective" for an interval that includes useful effects) | follow the records: report the estimate and interval and say what the data can and cannot exclude. |

Null and power: "no discernible difference (estimate, CI)" is not equivalence and not "no effect". When power was set
for a stated effect size, say the comparison was powered for that size only and is inconclusive for smaller effects.
Observational or non-random designs: keep associations associative and name the actual assignment rule (e.g. self-selected
participants), without inventing a motive or a specific bias the records do not show. Pre-period balance checks or
independent validation sets that exist in the records are evidence: report them where they bear on the boundary.

Differences between stages or sites: explain them only by recorded design differences (setting, assignment, sample,
outcome unit) and report each estimate in its own terms. Do not answer an outline question such as "does this mean
the first stage overestimated?" with "this cannot be determined / remains to be verified", and do not list unrecorded
variables as reasons the difference "cannot be attributed": that is the outline doubt in another form.

Data meaning: keep each statistic as reported (median and IQR stay median and IQR; an approximate derived percentage
stays labelled as approximate and secondary to the primary unit; a single run has no interval). A second stage in a
different setting or unit is a different estimate, not proof that the first stage was biased.

## Write a discussion, not a list of caveats

A signed estimate with an interval quantifies measurement uncertainty. A restriction to a surveyed subgroup limits generalization. An unrandomized deployment limits causal attribution. These can all be necessary in one paragraph. Keep each next to the assertion it qualifies. Prune duplicated padding within the same proposition, even if a different clause needs its own qualifier. A suggested experiment, a pending application and a funded experiment require different verb tenses and degrees of commitment.

For a null-compatible interval, explain what magnitude the interval still permits when that point matters. Distinguish a preplanned power calculation from actual evidence on a smaller effect. Evidence at one stage can motivate a second question without establishing a mechanism or a formal difference between the two stages.

## Structure of the draft

- Paragraph 1: the central finding in its actual setting, with numbers and interval.
- Paragraph 2: the other recorded outcomes, including null/unfavourable ones and independent stages or validation,
  and the interpretation or mechanism at its measured strength.
- Paragraph 3: scope (design, setting, untested conditions) attached to the conclusions, then the approved next work.
Connected prose in the requested language and editorial length (aim for the middle of the range); no headings, bullets,
tables, source labels, file names or self-assessment unless the task asks. Retain every distinct qualifier required by the record; delete "more research is needed" / "interpret with caution" unless tied to a named
boundary. Hedging an interval-backed finding does not make it more accurate.

## Delivery

- Main response: the complete discussion text only, ready to edit. No preamble, no notes after it.
- If the host instruction also asks for files (e.g. an output folder or a result.json), save the same final text there
  (e.g. `/app/output/discussion.md`) and fill the requested fields; do not alter the text between copies.
- Missing material or a substantive conflict that blocks completion: say precisely what is missing and draft the part
  the records support. Do not invent facts or execution evidence.

## Usage notes

- Install: copy this folder to the agent's skill directory (evaluated at `/skills/weekly-skill`). Python 3 standard
  library only; no network, no credentials. If the folder lives elsewhere, call the scripts from that path.
- Inputs: a case manifest with `task` and `materials` (paths relative to the manifest); any language. Outline status tags
  in 【】, [] or () are recognised in Chinese and English; untagged items are listed as UNTAGGED for manual judgement.
- The source scanner traces named numerical estimate/interval fields in JSON records to their draft sentences. It reports a missed or moved observation for editorial review. It leaves ambiguous source structures and free prose to the writer.
- Limits: the checks are lexical. They cannot judge paraphrase, omitted claims or whether a hedge is justified; the
  writer rereads each flagged sentence against the records. Derived numbers (differences, percentages) are flagged
  when not printed in a material; keep them only if computed from recorded values and labelled.
- Failure handling: if `prep.py` reports missing materials, continue with the rest and state the gap in one sentence. If
  a script fails, follow the same steps by hand; the draft is what matters.
- Self-check before sending: every number traced to a record; every negative result and design boundary present;
  no unverified question or speculation written as a flaw or cause; length near target; plan in future tense.
- Reuse: domain-general (lab, field, engineering, social science); the classification table applies to any
  record-plus-outline drafting task, including English manuscripts.
