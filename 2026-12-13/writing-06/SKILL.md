---
name: defensive-language-revision
description: "Required for every case of the task 'remove redundant defensive expressions from a manuscript' (/input/case.json with a study record and an original discussion, e.g. a request to polish a paper discussion): read this SKILL.md first. Removes unsupported doubts, sweeping claims set up only to be denied and stacked hedges, keeps data, comparisons, negative results, documented limits, locks and quotations, and delivers the contract JSON with the full revised text, changes and evidence."
---

# Removing redundant defensive expressions, keeping necessary limits

Use this for a revision case whose input is a study record plus a complete manuscript (usually a discussion) and an
editing request such as "polish for journal submission while keeping core findings and boundaries". The aim is a
clearer statement of what the record supports: delete or repair defensive padding, keep every real qualification.
Fewer words and fewer hedges are not goals in themselves; an accurate original may stay as it is.

Budget: finish in about 15 model requests. Every command below is local; no network is needed.

## Start here

1. **Stage and map** (one command):
   `python3 /skills/weekly-skill/scripts/prepare.py /input/case.json --work /app/work`
   It accepts either a list of source paths or a mapping/array of local material records with a path and optional role. It preserves each source-relative directory, creates the canonical case/original.txt for the selected working manuscript, and copies the materials to `/app/work/case/`, prints a clause map (`/app/work/scan.md`: paragraphs, sentences,
   numbers, quotations, cue tags, lock-like lines in the record, record section ids) and starts
   `/app/work/run_record.json`. Then read the full record and the full manuscript yourself; tags are prompts to
   look, never decisions.
2. **Write the boundary list first** (in your head or `/app/work/keep.md`): from the record, every finding with its
   number, comparator, unit and interval; every negative or null result; the design type (non-random, observational,
   in vitro, cross-sectional...); each limit the authors report; what was not measured; the authors' next steps;
   every lock (paragraphs to leave untouched, verbatim quotations, confirmed translations, required language).
   Locked text and quotations go into `/app/work/locks.json` as a JSON array of exact source strings.
3. **Classify each flagged or suspicious sentence** with the table below, then decide the smallest edit.
4. **Apply edits on exact spans**:
   `python3 /skills/weekly-skill/scripts/apply_edits.py /app/work/case/original.txt /app/work/edits.json /app/work/revised.txt --protect /app/work/locks.json [--allow-lines FIRST:LAST]`
   `edits.json` = `[{"before": "exact original span", "after": "replacement or empty"}]`; spans must be unique,
   non-overlapping and outside locks. Use `--allow-lines` (physical line numbers from `nl -ba`) when only some
   paragraphs are authorised. Output must be a new file name.
5. **Check**: `python3 /skills/weekly-skill/scripts/check_revision.py /app/work/case/original.txt /app/work/revised.txt --locks /app/work/locks.json`
   A FAIL must be fixed. Read every WARN: a lost number, or a removed sentence that carried a null result, design
   limit, scope limit or next step, is acceptable only if the same content survives elsewhere in the revision.
6. **Deliver**: write `/app/work/changes.json` and `/app/work/evidence.json`, then
   `python3 /skills/weekly-skill/scripts/build_result.py --case /input/case.json --revised /app/work/revised.txt --changes /app/work/changes.json --evidence /app/work/evidence.json --out /app/output/result.json`
   It validates the contract, writes `/app/output/result.json` and `/app/output/run_record.json`, and prints the
   JSON. Return exactly that JSON object as the final response (no prose around it).

If time or requests run short, deliver the best complete revision through step 6 at once (status `partial` with the
reason); a complete original-plus-safe-edits text beats an unfinished rewrite.

## Decision table

| pattern in the manuscript | test against the record | action |
|---|---|---|
| Rebuttal of a claim nobody made ("this does not mean X cures/applies to all...", "we do not claim...") | the record and manuscript never make that claim | delete; if it hides a real scope limit, state that limit plainly once |
| Doubt that contradicts the reported statistics ("may be chance", "may not be reliable", "readers should be very cautious") | interval excludes the null, sensitivity analysis agrees | delete, or state the result with its interval |
| Open-ended list of confounders or "problems we have not thought of" | factor is not in the record, or the record shows it was matched, measured, adjusted or controlled | delete the list; keep the record's own design limitation sentence |
| Stacked hedges on one finding ("may to some extent possibly suggest...") | design supports association / in vitro / short-term inference | one calibrated qualifier at the level the design supports ("was associated with", "in this in vitro model") |
| Sweeping non-generalisability ("cannot apply anywhere else, may be overturned at any time") | record names the actual scope (e.g. one site, a small sample, a short follow-up) | replace with that concrete scope limit |
| Repeated concession already stated in the same paragraph | same content | keep one instance |

Always keep, even when they sound defensive: the design type and its consequence (association, not causation);
every null or negative result with its numbers; what was not measured and the conclusion it blocks; limits the
authors report; next steps as written (do not upgrade "should be tested" to "will show"); interpretations the
record supports; locked paragraphs and verbatim or confirmed quotations character for character, even if they
contain a hedge. Never add data, citations, mechanisms or new limits that are not in the record. Keep the
manuscript's language (do not translate a Chinese draft to English or the reverse), its heading and paragraph
order. Smooth the join where a sentence was removed, but do not rewrite sentences that were already accurate.

## Change log and evidence

- `changes`: one entry per major edit: `{"before": exact original text, "after": new text or "", "type":
  "rebuttal-of-unmade-claim | unsupported-doubt | open-ended-confounders | stacked-hedge | sweeping-scope |
  repeated-concession | flow", "reason": why it was redundant or what it now says, "material_id": record file and
  section, e.g. "evidence.md#E2"}`. Group several cues of one sentence in one entry.
- `evidence`: entries for the findings kept (numbers and comparators), for each necessary boundary kept (design,
  null results, unmeasured items, reported limits, next steps), and for each lock honoured. Use the record's own
  section ids with the file name.
- `uncertainties`: only real gaps that affect the delivered text (e.g. a hedge the record neither supports nor
  contradicts and that you therefore kept); else `[]`.
- `status`: `success` with an empty reason; `partial` + reason if part of the text could not be checked;
  `unable_to_determine` if the manuscript or record is missing; never invent files, results or states.

## Worked mini-example (synthetic, not from any case)

Record: "Mulch plots retained 14% more soil moisture than bare plots (95% CI 9-19%); no difference in seedling
height (p = 0.62); one field season; irrigation identical across plots." Manuscript: "Mulch plots retained 14% more
soil moisture (95% CI 9-19%). Naturally, this does not prove that mulch will rescue every drought-stricken farm.
Rainfall, wind, soil type, pests and irrigation could all have distorted the result, so the finding may be
unreliable. Seedling height did not differ (p = 0.62). The study covered one field season."
Edits: delete the "Naturally..." sentence (rebuttal of an unmade claim); delete the confounder sentence (irrigation
was identical; the others are not in the record; the CI excludes zero). Keep the null height result and the
one-season limit verbatim. Two change entries, evidence for the moisture finding, the null result, the season limit.

## Reproducibility

`/app/work` keeps the staged inputs, `scan.md`, `locks.json`, `edits.json`, `revised.txt`, `check.txt`,
`changes.json`, `evidence.json`; `run_record.json` holds input and output sha256 and each command. Re-running steps
4-6 with the same files reproduces the delivered text exactly. Scripts need only Python 3 standard library.
Failure modes: an ambiguous or missing span stops `apply_edits.py` before writing (add context to `before`); a
missing lock fails `check_revision.py`; an invalid field stops `build_result.py` with the reason.
