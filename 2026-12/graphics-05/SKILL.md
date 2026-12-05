---
name: xrd-figure-audit-repair
description: "Required for every XRD figure self-check and repair case (XRD 图稿自查与修复, /input/case.json): read this SKILL.md first. One script audits the draft (plotting script, raster image, data, reference cards), redraws the figure from the measured data and writes every contract file and result.json."
---

# XRD figure self-check and repair

You cannot view images (read_image is refused). Do not try to look at, crop or pixel-probe the figure yourself:
the script below already reads the draft through its plotting script, OCR and pixel analysis, and checks the new
figure programmatically. Budget: finish in about 15 tool calls.

## Start here (3 steps)

1. Run it once (about 10 s). It writes every file of the output contract plus result.json immediately:
   ```bash
   python3 /skills/weekly-skill/scripts/xrd_fix.py run
   ```
   Console: wavelength used, strongest peaks per trace with unassigned peaks, **AUTO-DETECTED DRAFT ISSUES**
   (each with evidence), what the draft image shows (OCR text, stick rows, trace colours, legend swatches), and a
   RENDER CHECK of the new figure. Details: `/app/work/xrd/facts.json`.
2. Read `/input/task.md` once. Then change two files in ONE python call (`json.load`, modify, `json.dump` with
   `ensure_ascii=False`); the write tool refuses to overwrite a file you have not read:
   - `/app/work/xrd/spec.json`: the figure. Set every requirement from task.md: trace order (list order = bottom
     to top), `label` of each trace (sample names exactly as the task writes them; use `$_2$`-style
     mathtext for subscripts), `normalize` only if the task asks, `xlim`, `xlabel`/`ylabel` exactly as requested
     (language included), `hide_y_ticks`, `width_cm`, `height_cm`, `dpi`, `label_mode` (`legend` or `inline`),
     `reference_rows` labels (phase + card number), and `annotations`
     (`{"text": "(111)", "near_2theta": 28.44, "trace": 1, "window": 0.4}`; `trace` is the index in `traces`; the
     label is snapped to the measured maximum of that trace).
   - `/app/work/xrd/findings.json`: the audit. Keep only real problems, merge duplicates (one issue per problem),
     add task-specific ones (reviewer comments, layout, export size/dpi/format) and fill `fix` and `status_after`
     for each. Write in the language of task.md. Put claims that need the author into `unresolved`.
3. Rerun `python3 /skills/weekly-skill/scripts/xrd_fix.py run`. It re-renders every figure format in the contract,
   rewrites the report file(s) and result.json, and prints the RENDER CHECK. Fix anything it reports (overlaps,
   clipped text, text over sticks, `text_crosses_trace` -> raise `label_headroom`/`gap_fraction` or move the
   label, `cjk_font_ok: false`, annotation not on a local maximum) and rerun. At most
   three reruns; then stop. Finish with a two-line summary.

The console is your only view of the draft. If the task or a reviewer asks about something the console does not
show (OCR missed a word, a colour is ambiguous), write "not machine-readable from the raster draft; checked against
the data instead" and move on. Never write your own OCR, pixel or crop probes: past runs that did so spent the
whole 900 s and delivered half-finished reports. Do not debug or rewrite the script. If one input is not parsed, say so in findings and continue; if the figure
needs something the spec cannot express, copy the supplied plotting script from `/input` to `/app/work`, fix it there and
run it, keeping the script's audit and the report files.

## What to check (the audit checklist)

Report each item only if it is actually wrong; state the evidence (data column, reference value, conversion,
script line, OCR text). Confirm checked-and-correct items briefly when the task or a reviewer asks about them.

| item | typical defect | evidence source |
|---|---|---|
| trace identity | legend or label names the wrong sample; colours swapped between legend and lines | AUTO issues "legend-data mismatch"; unique peaks per trace |
| x axis | "θ" instead of 2θ, missing unit, range cutting the strongest reflections or far wider than the data, reversed axis | draft xlabel/xlim, `trace_peaks` |
| y axis | counts/% shown on an offset stack, missing a.u., normalisation not stated or applied to one trace only | probe `scale`/`offset` per trace |
| reference sticks | 2θ computed as θ (arcsin not doubled), wrong wavelength (Co/Mo instead of Cu), wrong card, no phase/card label | `stick_rows` explanation with mean deviation |
| hkl labels | label at the wrong reflection or on the wrong trace; hkl absent from the supplied card | "hkl label misplaced" with the correct angle |
| phase claims | extra peak given a definite phase without evidence | `unassigned_peaks`; keep it "unassigned / to be confirmed" |
| stacking | traces overlap, order differs from the requested order | "traces overlap" |
| data integrity | smoothing, cropping, rescaling beyond what the task allows | probe correlation; `plotted_equals_input` in verify |
| export | dpi, physical width, file formats, fonts (CJK glyphs), clipped labels | RENDER CHECK `raster`, `cjk_font_ok`, `clipped_text` |

## Boundaries

- Never smooth, subtract background, crop away or edit measured points. Normalise only when the task asks (each
  trace by its own maximum, stated in the report).
- Use only the references in /input. Convert d to 2θ with the case wavelength (stated in task.md or the data
  header; Cu Kα1 1.5406 Å is a labelled default). Do not invent phases, cards or hkl.
- An observed peak without a supplied reflection stays unassigned; give a possible origin only as a hypothesis
  for the author. In the figure mark it with a short symbol (`"*"` or `"?"`, one annotation per peak) and explain
  the symbol in the report and, if there is room, in the trace label (e.g. "... (* unassigned)"). Never place a
  long text annotation among peaks.
- Keep the y title consistent with the ticks: hidden ticks on an offset stack -> "Intensity (a.u.)" (or the
  task's wording); counts only with visible, meaningful ticks.
- Deliver the exact filenames of output_contract; result.json keeps `case_id` and every contract key (the script
  writes it; keep it if you edit reports by hand).

## Files the script leaves (reproducibility record)

`/app/work/xrd/facts.json` (inputs parsed, peaks, reference matches, draft probe), `spec.json` (final figure
spec), `findings.json` (audit), `verify.json` (post-render checks: data identity, stick positions, annotation
positions, pixel size and dpi, overlaps). JSON reports in the contract embed the verification and the spec; a
`.py` contract file receives a standalone copy of the plotting code with the final spec.
