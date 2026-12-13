---
name: relation-diagram-arrow-reflow
description: "Required for every relationship-diagram arrow-correction and layout-reflow case (a /input/case.json with an original diagram image plus a relations list): read this SKILL.md first. Choose scoped image editing or full diagram reflow from the allowed changes; preserve artwork, verify endpoints on the final pixels, and record source, edits and remaining uncertainties."
---

# Relationship diagram: arrow correction and layout reflow

Read the original, the authoritative directed relation list, allowed edits and layout requirement. Write down which connectors may change, which nodes may move, and which labels, legends or camera-frame regions are locked. The current challenge asks for a real image-editing model. Consult the installed tools and task-specific capability scope. Use an authorized image-editing operation when available; attach the source diagram and a region mask or guide, then save the returned pixels in the workspace. Record the actual tool/model name, the requested change and the resulting file. If the environment lacks this operation, deliver the available deterministic figure and explicitly record the model step as unavailable. Use a viewer when available, supplemented by the image checks below.

### A scoped connector correction

When only an edge end is wrong and the surrounding layout must survive, retain the original canvas. Prepare a JSON plan in the workspace with case_id, source (image path), relations (source/target node list and authoritative edge types), protected (locked pixel rectangles), and edits. Each edit provides source, target, route (ordered original pixel centers, including bends), ink and background (#RRGGBB), width and head in pixels, and allowed (inclusive rectangles specifically permitted for the repair). Absolute file paths or paths relative to the plan work. Set model_required false only when the actual case permits a purely deterministic method.

Run `python3 /skills/weekly-skill/scripts/local_arrows.py PLAN WORK/guide`. The helper checks the terminal segment adjacent to each endpoint against the supplied relation and node bounds. It inspects arrow, flat bar or plain line signatures and emits edit-mask.png (white means editable), figure.png as a geometry guide, and edit_record.json. If a locked area blocks the correction or the direction cannot be read, inspect that edge before acting.

Use the image-edit operation with the ORIGINAL as the image to edit, not a blank generation canvas. Attach the white edit mask, and the geometry guide if the tool accepts reference images. Specify the source, target and terminal types, instruct it to preserve the intermediate bends, unrelated marks, lettering and locked areas, and request the original pixel dimensions. Convert the mask polarity if the tool requires it. Apply the retained response with `python3 /skills/weekly-skill/scripts/local_arrows.py PLAN WORK/final --model-image RETURNED_IMAGE --provider ACTUAL_TOOL_NAME`. Only authorized pixels are composited. Compare the saved PNG against the original outside the mask, and inspect endpoint signatures in the record. A mismatched or unreadable return is unresolved. If capability is unavailable, keep the deterministic result and its partial status. Copy the actual final image and requested change record to the output paths and adapt the manifest to the supplied contract. Keep intermediate masks and drafts in the workspace.

This mode preserves already-correct routes. It supports flat backgrounds and sufficiently long terminal segments. For textures or intersecting unrelated marks, provide the image model with an explicit protected mask; inspect any uncertain terminator manually. A wholesale reflow uses the workflow below only when node movement is authorized.

### A full reflow with authorized node movement

Use the routed output below as the model's layout guide. Give the image editor the original diagram, the computed reflow, permitted node moves, targeted edges and a list of locked objects. Save the actual return. For a response geometrically aligned to the guide, run `python3 /skills/weekly-skill/scripts/check_reflow.py WORK/plan.json WORK/routes.json RETURNED_IMAGE WORK/model-check.json` to inspect returned endpoints and node crossings. Read all returned labels and compare with the relation list as well. If the editor moves a node, register its actual rectangle and route in workspace copies for rechecking. Publish the accepted final pixels and update changes.md and result.json to describe that file, method and limitations. Unverifiable relationships remain partial. With a limited edit scope prefer local edits across all protected elements.

### When the editor returns a larger or smaller canvas

Keep the original and the unmodified response. If the entire picture is scaled at a fixed aspect ratio, set `registration_landmarks` in the plan to at least two widely separated, distinctive boxes surrounding intact corners, unrelated arrows or other stationary details. Landmark boxes use [left, top, right, bottom) source coordinates. The command normalizes the scale and measures landmark offsets and local image correlation before applying the masks. Inspect the registered edges. A nonmatching aspect, shifted diagram, blank region or poor registration requires a new edit or a manually confirmed alignment. The tool uses the supplied foreground and background colors to recognize antialiased edge pixels, and reports the competing terminal fits in edit_record.json. A missing or reversed terminator is left unresolved.

## Prepare the full-layout guide

1. Read `/input/case.json`, `/input/task.md`, the relations file and `/input/capability_scope.json` (one `cat` each).
   Note every explicit requirement in task.md: orientation, row order, which elements must be kept (legend, edge labels,
   line styles), output names.
2. Run the pipeline once; it writes the deterministic guide and draft manifest:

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
- Respect the task capability scope and use the installed image editor when permitted. Keep the original tool return and distinguish model edits from deterministic cleanup.
- If the script fails outright, keep the traceback line, rerun once with `--orient` set explicitly; if it still fails,
  draw the nodes as labelled boxes with matplotlib from relations.json (same labels, same directions), write
  figure.png, changes.md and result.json, and say in changes.md that the original artwork could not be reused.
