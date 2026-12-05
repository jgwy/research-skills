---
name: academic-slides-from-template
description: "Required for every 学术 PPT 生成与编辑 case (/input/case.json): read this SKILL.md first and use its scripts. Builds a native editable presentation.pptx on the organiser template/starting deck from the paper and slide work order: template layouts kept, speaker notes, native tables/charts, cropped paper figures, per-slide claim-source map with verified quotes and numbers, untouched slides preserved in edit mode, PDF/PNG export with render checks, versions, change log, result.json."
---

# Academic slides from a template (slidekit 1.0.0)

Start here: run `python3 /skills/weekly-skill/scripts/deck.py intake` before anything else. Do not hand-build the
PPTX with your own python-pptx code: `deck.py build` does it on the real template and checks it.

## Update the source data of an existing native chart

For a numeric update to a finished presentation, keep the latest base deck and use the chart's exact Selection Pane name. Prepare a UTF-8 CSV with a named categorical first column and one or more numeric series in the same unit. Copy the source values and leave unavailable observations empty. Run `python3 scripts/chart_source.py original.pptx update.csv revised.pptx --slide N --shape "Observed drift" --mode refresh --unit "Drift (mV)" --source "supplied data, table or sheet locator" --receipt chart-change.json`. This modifies the embedded Excel data and the chart caches in place across changing category counts. It preserves the chart's location and style and retains neighboring text, notes and slides. If the data change a count, source version or descriptive caption, pass `--captions edits.json` with `shape, before, after` entries on that same slide. The tool applies each edit only at its unique text anchor and adds it to the receipt. Existing chart axis limits may intentionally be fixed; inspect them against the new range. Keep the receipt, CSV and revised deck in the deliverable and regenerate the final preview. Use the base builder for other chart types and edits.


## Hard rules (budget: 64 requests, 900 s, 16k tokens per reply)

- No subagents, no web search, no network installs. One tool call per step; never wait on yourself.
- Keep every reply short: the plan file is the only long thing you write (<= ~6k tokens; split into
  `/app/work/plan.json` + `/app/work/plan_part2.json` when a deck has > 10 slides).
- `intake` already writes a placeholder `/app/output/result.json`; every `build` rewrites it completely. Aim to run
  the first `build` by request ~20 and to finish by request ~40.
- Facts come only from the files in /input. Every number on a slide must be copied exactly from the source (no
  rounding, no unit changes). If something is missing, say so in `exceptions`; never invent data, figures or
  references.

## Workflow

1. **Intake (1 call)**: `python3 /skills/weekly-skill/scripts/deck.py intake`. It prints the mode
   (generate / edit / adapt), required slide count, audience, duration, language, the full work order, the
   template's layouts and fonts, the starting deck's slides, the sources and the figure/table captions with pages.
   If the work order is truncated in the print, `cat` the file.
2. **Read the source (3-6 calls)**: `deck.py text --pages 1-3` (<= 7000 chars per call), `deck.py text --layout
   --pages 4-4` for tables (keeps columns aligned), `deck.py find "64\.\d" "Table 8"` for exact numbers.
   Read the abstract, methods, every results paragraph and table, discussion/limitations. For a long paper, read
   the abstract, conclusion and results pages first, then the pages the captions point to.
3. **Plan (1-2 writes)**: write `/app/work/plan.json` (schema below). Decide the storyline first: question ->
   approach -> key results (one result per slide) -> limitations -> take-home. Then one slide per narrative role.
4. **Build (1 call)**: `python3 /skills/weekly-skill/scripts/deck.py build`. It prints one line per slide and every
   FAIL/WARN. If it says export is pending, run `deck.py finalize`.
5. **Fix and rebuild (1-3 rounds)**: edit plan.json for each FAIL/WARN (cut words when text does not fit, fix a
   number or quote that is not in the source, add missing notes/sources), rebuild. Every build is saved as
   `versions/presentation_vN.pptx` with its plan and a diff in `CHANGELOG.md`; that is the version record.
6. **Finish**: `deck.py check` shows the final checks. Reply with 3-6 lines: deck path, slide count, status, open
   issues. Do not paste the plan.

## Plan schema (`/app/work/plan.json`)

```json
{
  "mode": "generate",
  "footer": "short footer text (optional)",
  "storyline": {"question": "...", "approach": "...", "key_results": "...", "limitations": "...", "take_home": "..."},
  "uncertainty": ["what you could not verify and why"],
  "exceptions": [{"type": "figure_bitmap_no_data", "detail": "a figure is a bitmap; no printed values",
                  "handling": "original figure cropped and cited; not redrawn"}],
  "slides": [
    {"n": 1, "role": "title", "title": "Paper title", "subtitle": "Authors / venue / presenter line",
     "notes": "speaker script", "seconds": 30, "sources": [{"loc": "paper.pdf p1", "quote": "exact words"}]},
    {"n": 2, "role": "result", "title": "Claim sentence with the key number: Y raises yield to 64.2%",
     "bullets": ["short point", "  - sub-point (two leading spaces = level 2)"],
     "table": {"header": ["Setting", "Yield (%)"], "rows": [["Control", "48.5"], ["Y", "64.2"]], "source": "Table 8",
               "caption": "Table 8 (p31): yields per condition"},
     "notes": "40-90 words the presenter says: what to look at, why it matters, the exact number.",
     "seconds": 90, "sources": [{"loc": "paper.pdf p31 Table 8", "quote": "verbatim phrase from the text"}],
     "derived": ["15.7 points = 64.2-48.5, if the paper prints it"]}
  ]
}
```

- `role`: title, outline, background, problem, question, method, data, result, comparison, ablation, discussion,
  limitations, conclusion, future, closing. The builder picks the template layout from the role and content
  (title layout, title+content, two-content for bullets + visual, title-only for a large visual). Override with
  `"layout": "<layout name from intake>"` only when needed.
- One visual per slide at most: `table` (native, editable; copy cells exactly), `chart` (native, editable;
  `{"type": "column|bar|line|pie|stacked|scatter", "categories": [...], "series": [{"name": "...", "values": [...]}],
  "unit": "...", "source": "Table 8"}`), or `figure` (`{"page": 31, "ref": "Figure 8", "caption": "..."}` crops the
  original figure from the PDF by its caption; `{"file": "path/in/input.png"}` for an image file; `{"from_deck": 3}`
  reuses the starting deck's picture on slide 3). Bullets + visual = two columns automatically.
- A chart has one unit on its value axis: never put series with different units (e.g. % and mg/L) in one
  chart; use a table, or chart the main quantity and state the other in a bullet.
- Redraw a chart **only** from numbers printed in a table or the text. A figure whose data are not printed is cropped
  and cited, never re-plotted or estimated; record that in `exceptions` (`figure_bitmap_no_data`).
- `sources`: every content slide needs >= 1 `{"loc", "quote"}`; the builder prints the locators as a small
  "Source: ..." line at the bottom of the slide (so keep `loc` short: `paper.pdf p31 Table 8`). `loc` = file + page + section/figure/table.
  `quote` = 5-25 words copied character-for-character from the `text`/`find` output (the build verifies it).
- `numbers`: the build checks that every number in titles, bullets, tables and charts occurs in the source. A value
  you computed goes in `derived` with its formula; prefer quoting the paper's own number.
- `notes`: required on every slide (40-90 words; in the deck language); they carry the explanation that is cut from
  the slide. `seconds` per slide should add up to the talk duration (+-15%).

## Content rules

- **Slide count, order, roles exactly as the work order says** (count title and closing slides in the total).
- Titles are claims (a full statement with the key number), <= ~10 words / 25 CJK characters (two lines at most);
  not topic labels. A slide with a visual takes <= 3 short bullets.
- <= 5 bullets per slide (or the work order's limit), <= ~15 words each; no paragraphs from the paper.
- Each key result gets its own slide with its table/figure; methods compressed to what the audience needs.
- Audience: reviewers -> motivation and significance, fewer symbols; peers -> method details,
  ablations. Language: write all slide text and notes in the work-order language (terms and symbols as the paper
  prints them).
- Limitations slide: only limitations the paper states (cite them). Never add claims the paper does not make.
- Wording, scope and language follow the paper and the work order, labels included.
- Template: never set fonts or colours yourself; the builder inherits the template's master, theme fonts, colours,
  footer and slide-number placeholders, removes the template's sample slides (generate/adapt), and never writes
  to master/layout/theme parts (checked by hash).

## Modes

- **generate**: new deck on the target template from the paper.
- **edit** (starting deck given; work order lists slides to change): list every final slide in order. A slide that
  stays unchanged is `{"n": k, "from": <starting slide number>}` with no other field (left untouched, checked).
  A slide to revise is `{"from": j, ...fields to replace}` (title/bullets/notes/table/chart/figure; formatting of the
  existing text box is kept). Give every revised slide a claim title, notes and sources unless the work order forbids
  it; shortening may merge lines but loses no quantity. A new slide has no `from`. Starting slides you do not list are deleted (logged).
  Respect the requested positions and the total count.
- **adapt** (starting deck in another style -> target template, or another audience/language): build from the
  target template (`mode` "adapt"); write each slide's content explicitly (translated/re-targeted), use
  `"figure": {"from_deck": k}` to carry pictures, and take no value from a supplied deck on
  trust: look it up in the source; log a correction in `exceptions`, type `starting_deck_error`.

## Exceptions to report (in plan `exceptions`; the builder adds its own)

`material_missing` (a referenced figure/table/section is absent), `figure_bitmap_no_data`, `cannot_determine`
(fact not in the source), `template_slot_shortage` (content needs more placeholders than the layout has; the
builder adds a text box/two-column split), `slide_limit` (content cut to fit the count; say what was cut),
`font_missing_in_renderer` (auto), `export_failed` (auto), `starting_deck_error`. Distinguish missing material,
undeterminable facts and run failures.

## Outputs (all under /app/output)

`presentation.pptx` (editable source) · `presentation.pdf` (LibreOffice export) · `previews/slide-NN.png` ·
`result.json` (contract fields: case_id, status, editable_source, export_artifact, content_map, compliance_checks,
exceptions, plus storyline/uncertainty/records) · `plan.md` (slide plan, roles, timing) · `claim_source_map.csv`
· `speaker_notes.md` · `CHANGELOG.md` + `versions/` (every build, its plan, diffs, rollback) · `check_report.json`
· `figures/` (crops used). If `output_contract` has extra keys, add them under `"result_fields"` in the plan.

## When something fails

- `build` crashes: read the last traceback line, fix the plan field it names, rebuild. Never `pip install` anything (no network).
  If python-pptx is missing, `deck.py build` uses the stdlib builder automatically (same plan file; charts become
  native tables; reported).
- Export pending after build: `deck.py finalize` (waits up to 50 s more). No LibreOffice: the PPTX is still
  delivered; result.json reports `export_failed`.
- A FAIL you cannot fix (e.g. source lacks a number the work order asks for): leave it, explain it in `exceptions`
  and `uncertainty`; status stays `partial`. Never fake a pass.

More: `README.md` (method, limits, example), `examples/minimal/` (illustrative input and plan; not a real case).

## Revising styled chart data

Refresh by series name and category label through chart_source.py. Align each physical series with its column header and preserve unique flat category labels when reordering rows. Named series retain their existing visual identity. Custom markers, point colors and individual labels follow their category. Added series use the theme defaults. Supply explicit data ranges for custom error bars or externally linked labels. Speaker notes remain in the source slide.
