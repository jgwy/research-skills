---
name: evidence-mindmap
description: "Use for any mind-map / 思维导图 / 导图 / outline-map task whose input is /input/case.json (paper, review, experiment plan, project plan, meeting notes, concept map). Builds an editable mind map (XMind, FreeMind .mm, OPML, Markdown, Mermaid, DOT, draw.io) with rendered PNG/PDF/SVG, every node tied to a verified source quote, typed cross-links, gaps, and a contract-complete result.json. Read this file before doing anything else."
---

# evidence-mindmap — run recipe (do this first)

`SK=/skills/weekly-skill` (if the skill is installed elsewhere, use the directory of this SKILL.md).
Budget: 64 requests / 900 s / 16K tokens per response. This recipe needs about 12-18 requests.

1. **Init (1 request).** `python3 $SK/scripts/mmtool.py init`
   It immediately writes `/app/output/result.json` (all `output_contract` keys + `case_id`, status partial), ingests
   every material file under `/input` (material.json paragraphs keep their own ids such as `S01-P012`; PDF → `p<page>.<n>`;
   docx/md → `s<n>`), and prints the task instruction, any work-order block, sections and the digest file list.
2. **Read (1 request).** Read ALL `/app/work/mm/digest_NN.md` files in ONE turn (parallel read calls; each is < 7000
   chars so nothing is truncated). If init printed a truncated work-order block, also read `/input/case.json`.
   Optional: `/app/work/mm/number_ledger.tsv` (every number per paragraph); `references.md` (reference list, rarely needed).
3. **Write the outline in THREE pieces, one per response (3 requests).** A single response is capped at 16K tokens
   *including your reasoning*; a whole 50-80-node outline in one write overflows it, the tool call is cut off and the
   write is lost. So write, each as a NEW file with the write tool:
   (1) `/app/work/map.outline.md`: header + root + question/background/method/setup branches (≤ 35 lines);
   (2) `/app/work/map.outline.part01.md`: results, conclusions, limitations/gaps and 使用要点 branches, indented
   2 spaces as children of the root (≤ 40 lines);
   (3) `/app/work/map.outline.part02.md`: `## relations`, `## gaps`, `## confirm`, `## requirements`, `## notes`.
   `build` merges them in order. Follow the format below; do not pre-read anything (the files do not exist yet).
   Language = the case instruction's language (Chinese case → Chinese labels; quotes stay verbatim in the source
   language). **50-80 nodes**, 5-8 main branches, depth ≤ 3, **10-20 relations**; more than 90 nodes forces a
   trimming round. Completeness beats brevity on the quantities the instruction names (rule 1). Keep reasoning
   short before each write: plan the branches once, then write.
4. **Build (1 request).** `python3 $SK/scripts/mmtool.py build` — verifies, renders, exports, writes result.json,
   prints `ERROR/WARN/FAIL` lines and uncited number-rich paragraphs.
   Do not check quotes yourself before building (no ad-hoc python over the material): the build verifies every
   quote, re-anchors it to the right paragraph and names the exact lines to fix.
5. **Fix and rebuild (2-4 requests, max 2 rounds).** Edit only the lines named in ERROR/FAIL (use the edit tool on
   those lines; never rewrite the whole outline), add missed key results flagged as UNCITED if they matter, rebuild.
   The write tool refuses a file changed by a script since you read it: to replace the whole outline after
   python/sed edits, use `cat > /app/work/map.outline.md <<'EOF'` in bash (never `rm` it first).
   The build already checks that the PNG/PDF/XMIND exist; do not call `read_image` (the model is text-only here).
6. **Audit pass (1 request, then at most 1 rebuild).** After the first `completed` build, answer the checklist below
   against the digests (not from memory) and add what you find to `## gaps` / `## confirm` / the tree, then rebuild:
   (a) every direction word in the text ("higher", "in the hypothesised direction", "improved") vs the sign of the
   coefficients/values in its table, per group and time point; (b) every n / % in the text vs the table at the same
   time point; (c) adjustment/covariate lists in methods vs table footnotes; (d) "no difference" claims vs the
   numbers shown; (e) what the abstract says was measured vs what the methods measured; (f) caption vs results text
   on significance; (g) every edge in `## relations` against rule 7 (drop or retype the ones that fail). Each real mismatch → `kind=conflict` gap citing both ids; none found → say so in `## notes`.
7. **Finish as soon as the audited build says `status=completed`** (WARN lines are optional polish; skip them after
   600 s). Reply with a 5-line summary (status, node/relation counts, files, open issues). Do not hand-edit
   result.json; if you must add something, put it in the outline (`## notes`, `## gaps`, `## confirm`) and rebuild.

Never stop without a build: even a partial outline produces a valid, honest result.json and previews.

## Outline format (single source of truth)

```
title: <map title>
purpose: <what the map is for>
audience: <reader named by the case>
language: zh
mode: paper            (paper|review|experiment|project|meeting|concept)
max_nodes: 90
- <root: core topic/contribution> [ROOT] {root} @S01-P001 "verbatim words"
  - <branch heading> [S] {bg}
    - <one idea, specific> [Q] {q1} @S01-P002 "exact source words, <= 25 words"
    - <your synthesis> [C](S) {c1} @S01-P021,S01-P024
    - <your inference> [G](I) {g1} @S01-P026 || reason: why this follows
  - 使用要点（for the named audience） [S] {use}
    - <how to cite/use a result correctly, e.g. which effect measure it is and what it may not be read as> [K] {u1} @S01-T2 "<table footnote defining the measure>"
## relations
{m1} -> {q1} : addresses @S01-P004 "words that state the link"
{a} <-> {b} : compares (I) || reason
{trt} -> {y1} : decreases @S01-P018 "words reporting the significant change"
{trt} -> {y2} : no_effect @fig3-ocr "<factor>; p=<value>"
## gaps
- <task asks for X; material does not report it> | kind=missing
- <text states a percentage or ratio that no column pair of its table reproduces> | kind=conflict @S01-P031,S01-T1
## confirm
- <item a human must check before use>
## requirements
- <each explicit requirement of the case/work-order block> => {q1},{m1} | min=2
## notes
- <change/decision worth logging>
```

- `[ROLE]`: ROOT, Q question/problem, B background, K concept, H hypothesis, M method, E setup/sample/variable,
  D metric/criterion, R result, C conclusion/decision, L limitation, G gap/future work, T task/step, P plan/milestone,
  A actor/owner, X risk/conflict, S heading (no evidence needed).
- `(BASIS)`: F = fact (needs a quote that the script finds verbatim), S = summary of the cited paragraphs, I =
  inference (must carry `|| reason`), N = heading. Advice, usage guidance (使用要点), research gaps you propose and anything
  that combines several facts are (S) or (I), never (F): a quote only proves the fact it quotes. An (I) node cites the
  paragraph its reasoning starts from, not an unrelated one. Omit it and the script infers it (quote → F, refs only → S).
- `@ID` accepts `S01-P012`, `P012`, `P12`, `p3.2` (PDF). Quotes may use `...` between exact fragments.
- Relation types: increases, decreases, no_effect (experimental treatment → indicator, statistic in the quote),
  associated_with (observational/cross-sectional association, never causal wording),
  causes, enables, depends_on, supports, contradicts, compares, precedes, addresses, measures, limits, cites,
  part_of, alternative_to (Chinese aliases 升高/降低/无显著影响/导致/支持/对比/针对/限制 accepted). Direction A→B.
  Only draw a link the material states (or mark it (I) with a reason). For experiments/associations draw one edge
  per tested factor × outcome, **including the null ones (no_effect)**: a reader needs to see what did not change.

## Rules

1. **Grab the right nodes, completely**: research question(s), method and its variants, setup (samples, materials,
   standards, sizes), key results WITH numbers and units exactly as written, conclusions, limitations stated by the
   authors, gaps. For the quantities the instruction names (effect sizes, CI, SE, p, n, group means), cover **every**
   group × time point × comparison the material reports, one node per comparison row, e.g.
   `<group>·<time point>·<exposure level> vs <reference>：<estimate> (95% CI <lo>–<hi>)`; do not pick a subset. Add a branch
   **使用要点** for the named audience (3-6 nodes, each with evidence): how to cite the key results correctly
   (effect measure type, units, scope, what the outcome instrument does and does not measure), and what must not be claimed (e.g. causality from a
   cross-sectional design). No decorative nodes ("概述", "其他"); one idea per node; siblings at the same granularity.
2. **Numbers**: never put quotation marks (" “” 「」) inside a label: they are read as the evidence quote.
   Copy numbers/units verbatim; every number in a label must occur in the cited paragraph (the script
   fails it otherwise). Derived numbers (e.g. 81/60 → +35%) only as (I) with the formula in `|| reason`.
3. **Cross-check text vs tables**: for each percentage or "x-fold" claim in the text, compare it with the table values
   it summarises. **Before calling it a conflict, try every plausible pair of columns/rows** (the text often compares
   against a different baseline than the one you assume, e.g. a subgroup or an earlier time point, not
   the overall control). Only if no pair reproduces the figure (within rounding) is it a `kind=conflict` gap citing
   both ids plus a `## confirm` item; show the pairs you tried in `|| note`. Never silently pick one value.
4. **Evidence**: each content node gets `@ID` and, for facts, a short exact quote. Prefer the paragraph that states the
   fact (results paragraph or table) over the abstract. Figures only described by captions: cite the caption id and
   say in `## gaps` what the image holds that text does not. The model is text-only here: do not call `read_image`
   (it fails). `init` OCRs image files (units `<image>-ocr`, e.g. panel statistics such as `<factor>; p=<value>`): cite them
   for figure-only values, but OCR reading order can mix panels, so attach a value to a panel only when its axis label
   sits next to it in the OCR text; otherwise mark the node (S) and add a `## confirm` item. Fix obvious OCR glyph
   errors (e.g. a `/` read inside a decimal) only in a confirm item, never silently, and never put a garbled glyph in a label: write
   `<factor> p 值 OCR 不清` in the label and keep the raw OCR string in `|| note`.
5. **Scope**: only the supplied material; a reason or purpose ("in order to ...") is a fact only
   when the material states it, otherwise (I) with `|| reason`; no web, no background knowledge presented as fact, no invented DOIs, years,
   sample sizes, owners or dates. Missing → `## gaps`. Domain labels in the case may be wrong: trust the material.
6. **Requirements**: copy every explicit requirement of the instruction/work-order block into `## requirements` and point
   it at the nodes that satisfy it; a requirement the material cannot meet becomes a gap, not a fake node.
7. **Relations count for correctness, not number** (every wrong edge harms the map). Before writing
   `## relations`, check each edge: (a) the cited quote itself states the link between exactly these two nodes
   (otherwise drop it or mark (I) with a reason); (b) direction A→B is the direction the source states (method →
   result it produced; evidence → claim it supports); (c) observational/cross-sectional data use `associated_with`
   or `no_effect`, never increases/decreases/causes; (d) a claim that appears in a `kind=conflict` gap may only take
   part in a `contradicts` edge, never `supports`; (e) `contradicts` only for a conflict you have verified (rule 3);
   (f) no edge between two siblings that merely restates the tree. 10-20 checked edges beat 40 loose ones.
8. **Grouping**: a branch with more than 8 children gets 2-4 sub-headings (by group, time point, outcome or
   method), so the preview stays readable; the build's `wide` warning means this was skipped.
9. **Size**: > `max_nodes` nodes is "node explosion": merge siblings, move detail into `|| note`. The PDF still gets an
   overview page plus one page per branch when the map is large.

## What the build produces (all under /app/output)

`mindmap.xmind` `mindmap.mm` `mindmap.opml` `mindmap.md` `mindmap.mmd` `mindmap.dot` `mindmap.drawio` (editable),
`mindmap.png` `mindmap.pdf` `mindmap.svg` (+ `mindmap_overview.*` when large) (previews), `evidence_map.csv`,
`mindmap.json`, `map.outline.md`, `mindmap_report.md` (+ `.docx`): purpose, files, legend, outline with sources,
evidence table, gaps/conflicts/confirmations, PASS/FAIL checks, change log. `result.json` holds every contract key:
deliverable (paths + full outline inline + stats + relations), preserved_facts (number/term nodes with quote and
check), evidence_map (node/relation → source id → quote → verification), change_log (builds, auto re-anchoring,
human confirmations, gaps, unresolved findings), plus `checks`, `coverage`, `uncertainty`, `run_report`.
Other contract shapes are mapped by key name (status/result/claims/uncertainties) — keys are read from the case.

## Exceptions

| situation | what to do |
|---|---|
| no /input/case.json or bad JSON | init reports `input_error`; still build a map from whatever material exists, status stays partial |
| no material text (scanned PDF) | init says so; try `pdftoppm -png` + `tesseract` into /app/work/ocr.txt, then `init --material /app/work/ocr.txt`; else record the gap |
| unsupported format (.doc/.pptx/.xlsx) | `soffice --headless --convert-to pdf --outdir /app/work FILE`, then `init --material /app/work/FILE.pdf` |
| conflicting statements | both nodes or one node + `kind=conflict` gap citing both ids + confirm item |
| quote not found | the build re-anchors it if it exists elsewhere; otherwise copy the exact words or drop the quote and mark (S) |
| too many nodes / too wide | merge siblings into 2-4 sub-headings; detail goes into `|| note` |
| renderer missing | build falls back (matplotlib → rsvg/cairosvg/inkscape/chromium/playwright/LibreOffice → graphviz) and logs it |
| time running out (> 700 s) | stop editing; run build once more so result.json reflects the latest outline |

More: `docs/METHOD.md` (method, node/relation definitions, checks), `docs/OUTLINE_FORMAT.md` (full grammar),
`docs/USAGE.md` (install, CLI, outputs, limits, maintenance), `EVIDENCE.md` (validation and limits),
`templates/outline_paper.md` (and review/experiment/project/meeting/concept), `examples/synthetic/` (EXAMPLE ONLY, invented material).
