# Method: plan-first, evidence-anchored proposal drafting

## Problem
A general agent asked for a grant-proposal chapter from a published paper tends to (1) present the paper authors'
results as the applicant's preliminary work, (2) add numbers or capabilities that are not in the material, (3) use
"first / world-leading / fills a gap" instead of a concrete difference, (4) let goals, contents, route and metrics
drift apart (three goals, two routes), (5) skip arithmetic constraints (months, budget cap), and (6) return text whose
sources cannot be checked.

## Approach
1. **Single source of truth.** The agent writes one structured source (`proposal_src*.md`): evidence claims, the
   plan (goals, work packages, milestones, metrics, risks, confirmations, gaps) and the prose sections that cite them
   by id. Everything a reviewer sees (annotated draft, clean draft, Word, PDF, matrices, evidence map, result.json) is
   generated from it, so the tables cannot disagree with the text.
2. **Plan before prose.** The plan file is written and checked first; the sections then cite G#/WP#/M#/K#, which turns
   "goal-content-route one-to-one" into a reference check.
3. **Claims are anchored, not asserted.** Each fact is a claim with a block id and an exact quote; the builder
   verifies the quote in the extracted material, relocates it if the block id was wrong, and audits every number in
   the claim and in every paragraph against the cited blocks and the plan.
4. **Status is explicit.** Claim kinds separate published (source authors), cited (the paper's references),
   work-order requirements, plans (拟开展), inferences (flagged) and gaps. Applicant-owned achievements without
   evidence are blocked by a pattern check and redirected to human-confirmation items.
5. **Deterministic gate + bounded repair.** gp_build.py returns ERROR/WARN items with codes and fix hints; the agent
   repairs the src (max 3 rounds) under a time guard. Outputs are always written, so a timeout leaves an honest partial.

6. **Source-conflict scan before writing (1.4.0).** Abstracts are written separately from results and sometimes
   disagree with them. gp_prep lists every abstract number that the main text never repeats, next to the closest body
   sentence, so the agent can tell "reported only in the abstract" from "same quantity, different value" and record the
   latter as a gap instead of copying one value.

## Three-level traceability
paragraph id (〔BG1〕) → element markers ([C#], [G#], [WP#] ...) → source location (file, page/paragraph id,
verbatim quote, verification result). `evidence_map.csv` lists every link; result.json carries the same rows.

## Why this is new relative to templates and plain agents
Templates give headings; plain agents give fluent text. Neither verifies quotes against the material, audits numbers
per paragraph, enforces goal/WP/milestone/metric closure and arithmetic caps, or blocks author-results-as-own-work.
Those are mechanical checks a language model does unreliably and a script does exactly.

## Boundaries
No scientific judgement of novelty; no access to literature outside the material (by design);
pattern-based language checks can miss paraphrased violations; the human-confirmation list is the hand-off point.
