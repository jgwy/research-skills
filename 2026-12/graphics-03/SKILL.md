---
name: figure-local-revision-with-version-protection
description: "Required for every local-modification / version-protection figure case (/input/case.json with current.png, reference or history versions, versions.json): read this SKILL.md first. Makes only the requested local change to a raster scientific figure, keeps every earlier accepted edit pixel-identical, and delivers the figure, a before/after comparison and changes.md with measured proof."
---

# Local figure revision with version protection

Typical request: "use current.png as the base, change only X (restore the legend / colour bar / label from
version vN, or edit one label), keep every later accepted edit, do not regenerate the figure". The deliverable is
an edited copy of the real input, a comparison image and a change record backed by pixel measurements.

**You cannot look at images** (the model is text-only; `read_image` fails). Inspect figures only through
`scripts/probe.py` (OCR lines with boxes, ink blocks, colours, version diffs) and verify through numbers.
Bundled scripts need only Pillow + numpy; tesseract and scipy are used when present.

```
S=/skills/weekly-skill/scripts
```

## Start here: contract files on disk by the 4th tool call

Time is the binding limit (900 s, 64 requests). Hand-scanning pixels can use up the whole budget
before any file is written. Never write your own pixel-search loops or ASCII renders: the scripts
below answer "where is X", "what changed" and "do the edit" in one call each.

1. **Read everything in one command**: `cat /input/case.json /input/task.md /input/versions.json
   /input/capability_scope.json` (whatever exists). Note `case_id`, every `output_contract` key and value, the
   base image, the version that is the source of truth for the target, and the accepted edits that must survive.
2. **One command does the edit and writes every contract file** (figure(s), comparison, changes.md draft,
   result.json, revision_plan.json, revision_report.json under the case's output_root):
   - restore an object from an older version (legend, colour bar, label, panel; same or different resolution):
     `python3 $S/quick.py restore --from /input/reference.png --target "Legend" --names v6 v3 v7`
     (`--target` = a word printed in the object, comma-separated alternatives allowed; `--names` = base, source,
     result version ids from versions.json; `--box L T R B` instead of `--target` if the object has no text).
   - edit text labels, one round per edit, each round on top of the previous one:
     `python3 $S/quick.py text --edit "Week 2=>Week 3" --edit "Ctrl=>Control@left" --names r6 r7 r8`
     (`@left` for legend/axis entries, default centred; `@L,T,R,B` gives the old label box if OCR misses it;
     intermediate rounds go to the contract's other png keys in order). Write OLD and NEW with the exact
     characters of the request (×, β, μ, en dash); OCR matching of OLD tolerates x for ×.
   If it stops with an error it prints the candidate regions/boxes: rerun with `--box` / `@L,T,R,B`.
3. **Make changes.md right for this case** (it is a measured draft): use the case's version ids and language
   (Chinese task -> Chinese changes.md), name each accepted earlier edit from task.md / versions.json as a
   protected element with its box and changed px (from the draft table or `probe.py find`), keep all numbers as
   measured. Protected rows are only edits the case names; when versions differ in resolution most other diff
   regions are resampling residue (tick labels, edges): never describe residue as an edit or invent elements.
4. **Verify** with the numbers the command printed (`outside` = 0, locks 0, `target_mae_vs_reference` ~0 for a
   restore, OCR after each text edit) and with `probe.py diff /input/current.png /app/output/figure.png` (only
   the target regions may appear). Done; do not redo working outputs.

Other request types (delete a mark, recolour, several objects, partial masks, editable sources): use the
building blocks below; still write the contract files first (a copy of the base as the figure and a changes.md
marked "in progress"), then overwrite them.

### Building blocks (probe.py + revise.py)

A. **Locate the target and the protected edits**:
   - `python3 $S/probe.py diff /input/reference.png /input/current.png` when an older version is given. Each
     region lists its box and OCR text in both versions. The region whose text/colours match the requested object
     (e.g. "Legend ...") is the target; every other region is a later accepted edit (new title, annotation,
     recolouring) and is protected.
   - `python3 $S/probe.py info /input/current.png` for OCR lines and ink blocks; `probe.py find IMG "word"` for
     one label; `probe.py box IMG L T R B` for colours, ink box and text of a rectangle.
   - Versions exported at another resolution (same layout, different size): `diff` resamples the old one onto
     the new canvas, reports boxes in new pixels plus `old_box_in_old_pixels`, and ignores resampling residue.
     If the aspect ratio differs too, find the object in each version separately (`find`, `box`).
B. **Write `/app/work/plan.json`** (format in the header of `scripts/revise.py`). One version per requested
   round; each round's `parent` is the previous round, so earlier rounds are inherited, and lock the boxes of
   earlier rounds with `locks`. Choose the smallest operation that does the job:
   - restore an object from an older version (same canvas): `copy` from that image with `box` = the union of the
     object's extent in both versions (the diff region box plus 4-8 px), checked not to overlap any protected
     region; if it would, split the box or add a `mask`.
   - change a text label: `text` with `box` = the old label plus a small margin (background only), `old_text`,
     `text`, `align` (`center` for labels in nodes, `left` for legend/axis entries). Font size, colour and
     baseline are matched to the old ink; `sans-bold` for bold labels.
   - delete a mark: `fill` with `color: "auto"` (local background), or `copy` from a version without it.
   - versions at another resolution: `copy` with `src` = `old_box_in_old_pixels`, `box` = the region box,
     `resample: true`. If the restored object is smaller than the broken one, first `fill` (`auto`) the broken
     object's box so no ghost remains; if it is larger, make sure the box only covers background around it.
   Add a `comparison`: versions `["original", <rounds...>]` plus the reference image name when there is one;
   captions name the version ids from the case (e.g. "Before: r12 (current.png)", "After: r13", "Reference: r9").
   It draws full views with a box around each change and enlarged detail crops of every changed area.
C. **Run**: `python3 $S/revise.py /app/work/plan.json /app/output > /app/work/report.json`. Outputs go under
   the contract filenames (set each version's `output` and the comparison `output` to the contract values). The
   script refuses to write a version if any pixel outside the operation boxes changed or a lock broke; fix the
   box or mask and rerun, never weaken the check.
D. **Write `result.json` and `changes.md` immediately** (templates below), so the contract is complete before
   any polishing. `result.json` = `case_id` plus every `output_contract` key with its exact `value`.
E. **Verify, then update changes.md with the numbers**:
   - `python3 $S/probe.py diff /input/current.png /app/output/figure.png`: changed regions must be only the
     target(s).
   - restored objects: `python3 $S/probe.py diff /input/reference.png /app/output/figure.png` must show no region
     at the target box (it is now identical to the reference there) while the protected regions still differ.
   - text edits: `ocr_after` in report.json (or `probe.py box`) reads the new text; OCR may confuse ×/x, β/B,
     μ/u: judge by the characters you wrote, not by OCR spelling.
   - multi-round: the earlier round's box is unchanged in the final figure (lock result 0).
   Copy `plan.json` and `report.json` to `/app/output/revision_plan.json` and `/app/output/revision_report.json`
   (the reproducibility record) unless the case forbids extra files.

## When an editable source is given (SVG, plotting script, PPTX)

Edit only the target element/line in a copy of the source, re-render at the original size, then still prove
locality: put the re-rendered image in `images` and run a plan whose single `copy` op takes the target box from
it, so revise.py measures that nothing outside the box moved. If the re-render shifts other pixels, keep the
raster route.

## Rules that cost points when broken

- Base = the version the case names (usually current.png); never start from the reference and never redraw the
  whole figure with matplotlib. Canvas size, resolution and every pixel outside the edit boxes stay identical.
- Every accepted edit listed in task.md / versions.json after the source version must survive: name each one in
  changes.md with its box and the measured result (changed px = 0).
- The restored or edited object must be complete: all entries, symbols, colours, frame; no leftover ghost of the
  old object (check the union box), no clipped glyphs (`warning` in the report means widen the box over
  background or reduce size).
- Text edits change only the requested characters' label; keep font, size, colour, alignment of the neighbours.
- If something cannot be done exactly (e.g. the target overlaps a protected edit), do the safe part, say what was
  not done and why in changes.md. Never claim checks you did not run.

## changes.md template

```
# Changes: <case_id> <title>
Base: <file> (<version id>), size WxH. Source of truth for the target: <file> (<version id>).
## Edits
| # | round/version (parent) | object | operation | box [l,t,r,b] | changed px |
## Protected elements (verified unchanged)
| element | origin version | box | changed px in final |
(every later accepted edit, plus "all pixels outside edit boxes: 0 changed")
## Verification
- revise.py: changed_outside_op_boxes = 0 for every version; locks = 0.
- diff current -> final: regions = <list>; diff reference -> final at target box: identical / mae.
- OCR after edit: "<text>".
## Files
figure.png (final), <round files>, before_after.png (what each panel and detail crop shows),
revision_plan.json + revision_report.json (rerun: python3 revise.py revision_plan.json OUT).
## Limits
<anything approximate: e.g. re-rendered text uses DejaVu Sans matched to the old glyph size>
```

## result.json

```json
{"case_id": "<case_id>", "figure": "figure.png", "comparison": "before_after.png", "changes": "changes.md"}
```
Use exactly the keys and values of the case's `output_contract` (add any extra keys it defines).
