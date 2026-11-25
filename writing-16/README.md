# research-translation-ledger (科研成果转化写作, research translation)

A Skill that rewrites a research paper or report for another audience and genre (科普文章, 项目申报材料, 政策简报,
技术报告, 通俗摘要, 新闻稿, bilingual) and makes every change checkable by the original author.

The agent writes the target text its own way (`draft.md`) plus a short `notes.json` (conflicts in the material,
questions for the author, material gaps). Deterministic scripts then do the bookkeeping:
- link each sentence to its source paragraphs by its numbers (or by a tag the agent adds);
- audit numbers, comparison baselines, figure/table references, qualifiers, length and required sections;
- compile `result.json`, the evidence map with verbatim quotes, the change log, a two-way paragraph comparison and
  the editable and preview files.

## When to use

- Input: source material (`material.json` of any schema, PDF, docx, md, or text inside `case.json`) plus a target
  audience, genre and length.
- Output wanted: a finished rewrite that can be used directly, not advice or an outline, with traceability.
- Not for: writing new research, literature reviews from the web, or translation that must add outside facts.

## Install

Copy this folder so that `SKILL.md` sits at the skill root (for example `/skills/weekly-skill`, the path the commands in SKILL.md use).
Requirements: Python 3.8+ standard library only. Optional: LibreOffice (`soffice`), a headless Chromium or `pandoc`
for PDF/PNG previews; without them the `.md/.docx/.html` outputs are still produced and the preview is reported as
missing. Version and change log: `VERSION.md`.

## Usage (the agent follows SKILL.md §0; a human can run the same steps)

```bash
S=/skills/weekly-skill/scripts/w17.py
python3 $S init               # index material, fact list, brief guess, result.json skeleton
python3 $S read --page 1      # read every digest page init lists (pages stay under the 8 KB tool-output limit)
# write /app/work/w17/draft.md         (the finished piece, written freely; tags optional)
# python3 $S count                    (length vs window, per section)
# write /app/work/w17/notes.json       (audience_profile, keep/compress/drop, term_lock, conflicts, human_checks, material_gaps, edits)
python3 $S build              # link + audit + render + full result.json; fix every ERROR, rerun (max 2 more rounds)
python3 $S check              # final contract check
```

Defaults: case `/input/case.json`, work dir `/app/work/w17`, output `/app/output`; override with `--case`, `--work`,
`--out`. `show --ids S1-P040..S1-P045` prints full paragraphs; `show --kinds table` prints tables;
`build --no-render` skips PDF/PNG.

## Outputs (in the output dir)

| file | content |
|---|---|
| `result.json` | every `output_contract` key, `status`, full text inline, `evidence_map` (every sentence: ids -> verbatim quote, substring-checked; table rows quoted with caption and header; unlinked sentences listed with their status), `preserved_facts`, `change_log` (with audit history; errors in `unresolved`, heuristic warnings in `heuristic_flags_for_review`), `run_report` |
| `deliverable.md/.docx/.html` | the clean rewrite (tags removed); `.docx` is built without third-party libraries |
| `deliverable.pdf/.png` | preview, when a renderer is available |
| `side_by_side.md/.html` | 逐段对照 in both directions: each output paragraph with its sources, and each source paragraph with its fate (kept / compressed / dropped + reason) |
| `deliverable_tagged.md`, `audit_report.json` | the draft with the source ids attached by build, and the last audit |

## What the audit checks

ERROR (must fix): a number or unit not found in the cited paragraphs; a figure/table number absent from the source;
a forbidden term variant; length outside the window; a required section missing;
no limitation sentence; leftover placeholders.
WARN (review): dropped hedges ("up to", "may"), causal wording added to an association, overclaim words (证明, 首次,
取代 ...), rounded or mis-cited numbers, abbreviations not explained at first use, source paragraphs not accounted for.

The checks are heuristics; `references/method.md` lists what they do not catch.

## Exceptions

Missing data, internal contradictions, genre/length conflicts and confidential or unpublished material are handled
as in SKILL.md §6: the agent records them in `notes.json` (`material_gaps`, `conflicts`, `human_checks`), states them
in the text where a reader would expect the information, and never fills them from outside knowledge. If time runs
out, `build` on the partial draft still writes an honest `result.json` with `status` set accordingly.

## Self-check

`check` must print only PASS lines; then read `side_by_side.md` and the WARN list. Checklist in
`references/method.md` ("Self-check before finishing").

## Minimal example (EXAMPLE, synthetic material, not a test case)

`examples/minimal/` holds `input/case.json` + `input/material.json`, a `draft.md`, a `notes.json` and
`example-output/` (`result.example.json`, `side_by_side.example.md`). To reproduce:

```bash
cd examples/minimal
python3 ../../scripts/w17.py init  --case input/case.json --work /tmp/w17ex/w --out /tmp/w17ex/o
cp draft.md notes.json /tmp/w17ex/w/
python3 ../../scripts/w17.py build --work /tmp/w17ex/w --out /tmp/w17ex/o --no-render
python3 ../../scripts/w17.py check --work /tmp/w17ex/w --out /tmp/w17ex/o --case input/case.json
```

Expected: 0 audit errors, `status=completed`, all contract fields PASS (preview WARN when no renderer is installed).

## Validation and limits

`EVIDENCE.md` lists what the checks and the example verify and what they do not cover; `references/method.md` gives
the method.
