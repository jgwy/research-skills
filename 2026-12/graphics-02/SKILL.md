---
name: relation-diagram-arrow-reflow
description: "Required for every relationship-diagram arrow-correction and layout-reflow case (a /input/case.json with an original diagram image plus a relations list): read this SKILL.md first. One script corrects every arrow from the relations list, reflows the diagram (for example to a vertical, top-to-bottom layout) reusing the original node artwork, re-checks every arrowhead on the produced pixels, and drafts changes.md and result.json."
---

# Relationship diagram: arrow correction and layout reflow

The model in this harness cannot look at images. Do not call image viewers. Everything about the figure comes from the
script below, which reads the pixels (node boxes, OCR text, which end of each connector carries an arrowhead or an
inhibition bar) and reports it as text.

## Start here (3 steps, about 10 requests)

1. Read `/input/case.json`, `/input/task.md`, the relations file and `/input/capability_scope.json` (one `cat` each).
   Note every explicit requirement in task.md: orientation, row order, which elements must be kept (legend, edge labels,
   line styles), output names.
2. Run the pipeline once; it writes a complete, contract-valid result immediately:

   ```bash
   python3 /skills/weekly-skill/scripts/g02.py run --case /input/case.json --out /app/output --work /app/work
   ```

   Outputs: `/app/output/figure.png` (the corrected, reflowed figure), `figure.svg` (same figure, every link an
   editable group with source/target/terminator metadata), `changes.md` (draft change log in the language of task.md),
   `reflow_record.json` (plan + checks, for reproduction), `result.json` (`case_id` + every output_contract field).
   Work files: `/app/work/plan.json`, `inspect.json`, `verify.json`, `ocr_words.json`.
3. Read the printed summary and compare it with each task.md requirement:
   - `all_terminators_ok: true` means that, for every connector, the terminator read back from the final pixels at
     both ends (arrow, bar or none) matches relations.json; `bad_edges` lists any that do not.
     `no_route_crosses_a_node: true` means no connector runs through a node. `node_side_scan_agrees` is a second,
     coarser scan of each node side; it can undercount when connectors meet close together, so it is information,
     not a failure.
   - `rows` is the reading order (first row on top). `relations` lists every relation with what the original drawing
     showed (for example "drawn at the source end: direction reversed").
   - `extras` are elements kept from the original outside the nodes (title, legend, footnote).
   If everything matches, go to "Finish". Otherwise apply a fix below and re-render.

## Fixes (edit `/app/work/plan.json`, then re-render)

```bash
python3 /skills/weekly-skill/scripts/g02.py render --plan /app/work/plan.json --case /input/case.json --out /app/output
```

| problem in the summary or task.md | fix |
|---|---|
| horizontal layout wanted, or orientation guessed wrong | rerun `run ... --orient horizontal` (or `vertical`) |
| a layer is too wide / too many nodes in one row | rerun with `--max-per-row 2` (wide layers wrap into balanced sub-rows) |
| task.md fixes the left-to-right order of a row | swap the `rect` x-coordinates of those nodes in plan.json |
| a node shows `box_source: not found` (redrawn as a plain box) | find its text in `/app/work/ocr_words.json`, set the node's `crop` to the box around it `[left, top, right, bottom]` in original pixels, keep `rect` the same aspect ratio |
| an extra (title/legend/footnote) is wrong or unwanted | edit or delete it in `extras` |
| `all_terminators_ok: false` | look at `bad_edges`; usually a terminator is covered where connectors meet: change that edge's `ports` fraction (`[src_side, frac, dst_side, frac]`, sides N/E/S/W) or add `via` points, re-render once |
| relation colour or dash wrong | set `color` ("#rrggbb") or `dashed` on that edge |

Plan fields: `size` [W, H]; `nodes[]` with `crop` (box in original.png) and `rect` (box on the new canvas);
`edges[]` with `source`, `target`, `end`/`start` (`arrow`, `bar`, `none`), `dashed`, `label`, `ports`, optional `via`
(list of [x, y] corner points); `extras[]` with `crop` and `rect`. Coordinates are pixels, origin top-left.

Do not read or debug the script source, and do not write your own pixel probes: the summary, `verify.json` and
`inspect.json` hold everything needed. At most two re-renders; then finish with what you have and record any
remaining issue in changes.md. The whole case should take well under 10 minutes.

## Finish (always)

1. Open `/app/output/changes.md` and make it match the case: keep the relation table and the layout section, then add
   one line per explicit task.md requirement saying how it is met (for example the vertical order, the kept legend,
   the dashed-line meaning, the edge label). Keep the language of task.md. State only what the summary and checks
   support; put anything uncertain under the "to confirm" section.
2. Confirm `/app/output/result.json` has `case_id` and every output_contract key pointing to existing files.
3. Final answer: the output paths, the corrected relations, and the check results, in a few lines.

## Rules

- relations.json decides direction and type; the original drawing is only evidence of what was wrong. Never add,
  delete, merge or rename nodes or relations, and never change labels, numbers or colours of the node artwork (the
  script pastes the original node pixels unchanged; only connectors are redrawn, so no old arrow survives).
- Inhibition/negative relations get a flat bar at the target; dashed or "uncertain/proposed" relations stay dashed;
  bidirectional relations get heads at both ends; feedback edges are routed around the side and keep their label.
- Respect `/input/capability_scope.json` (no external image generation or network unless it says so).
- If the script fails outright, keep the traceback line, rerun once with `--orient` set explicitly; if it still fails,
  draw the nodes as labelled boxes with matplotlib from relations.json (same labels, same directions), write
  figure.png, changes.md and result.json, and say in changes.md that the original artwork could not be reused.
