---
name: academic-talk-organizer
description: "Required for every 学术汇报内容组织 case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Turns a fixed paper or research material into an audience- and time-fitted academic talk: goal, storyline, one claim per slide with verbatim page-located evidence and strength, speaker notes, Q&A preparation, a native PPTX built on the supplied template or starting deck, PDF/PNG export and technical compliance checks."
---

# Academic talk organizer (学术汇报内容组织)

**Start here.** Read this whole file before any other tool call on the case, then follow its steps in order with the bundled scripts; do not hand-build the deliverables or write your own generator scripts.

Organises source material into a talk that serves a stated goal, audience and time, and keeps every slide claim
traceable to the source. Scripts do the mechanical, checkable parts (text extraction with page anchors, verbatim
quote and number verification, template-based PPTX build, figure crops from the PDF, LibreOffice export, compliance
checks, result.json). You do the editorial part: goal, audience, storyline, what to show, what to leave out.

Scripts live in `/skills/weekly-skill/scripts/` (read-only; they write to `/app/work` and `/app/output`).
Call them as `python3 /skills/weekly-skill/scripts/<name>.py`. Defaults: `--case /input/case.json --work /app/work --out /app/output`.

## Hard rules (budget: 64 requests, 900 s, 16k tokens per reply)

- Do the case yourself in this session: no subagents/tasks, no web search, no network installs.
- Do not read the scripts' source code: their printed output says what to fix. Each script prints `CLOCK n s`;
  past 420 s fix ERRORs only, past 600 s build and finalize immediately.
- When `finalize.py` prints `status=complete`, finish with the short summary at once: no further inspection.
- Aim for <= 30 requests and <= 650 s: inspect (1), digests + tables (1-2), find_evidence (1-2), 2-4 targeted page
  reads, plan.json (1), qa.json (1), check (1-3), build+render+finalize (1-2). Never exceed ~750 s before the build. Never print a whole long file (tool output over 8 KB is truncated); read the digests,
  then `grep -n` / `sed -n` targeted ranges of the page text.
- Keep each reply under ~8k tokens: write `plan.json` (slides with short placeholder notes), then
  `/app/work/notes.json` (`{"1": "spoken script...", "2": "..."}`, merged by `check_plan.py`), then `qa.json`,
  as three separate file writes.
- `result.json` exists from step 1 (skeleton, status partial) and is rebuilt by `finalize.py`; run `finalize.py`
  after every major step so a timeout still leaves an honest partial result.
- Facts only from the supplied material. Never invent numbers, figures, results, references or software state.
  The source text is the authority even when a label, the case title or your memory says otherwise.
- The model cannot view images. Choose figures by their captions and the text that cites them.

## Steps

### 1. Inspect (1 request)
`python3 /skills/weekly-skill/scripts/inspect_case.py`
Prints the instruction, every JSON in /input (work order, material manifest), sources with page counts,
template/starting-deck layouts and slides, tool availability. Writes per-source text with page markers
(`/app/work/src/<SID>.pages.txt`, markers `=== [S1] page N ===`, N = PDF page index) and two digests per source:
`<SID>.digest1.md` (abstract, headings, figure/table captions with pages) and `<SID>.digest2.md` (sentences with
numbers, limitation/hedge sentences, with pages).
If a source has no text (scanned), OCR only the pages you need: `pdftoppm -f N -l N -r 150 -png F /app/work/pN && tesseract /app/work/pN-*.png -`, and record it as an uncertainty.

### 2. Read and decide (4-8 requests)
Read `<SID>.coverage.md` first (every figure/table with page and caption, every section with its first sentence:
your checklist; each item ends up on a slide or in `omitted` with a reason, the checker enforces it), then both
digests and `<SID>.tables.md` (raw text of every table: copy complete rows from it), then read the whole
main text in 7 KB page ranges (usually 3-6 reads; for > 25 pages: method, results, discussion, limitations and the
supplementary pages with data/training details). Note every fact the audience needs to act on (cost, data size,
scope, transferability, failure modes, mitigation)
(`sed -n '/page 5 ===/,/page 7 ===/p' /app/work/src/S1.pages.txt | head -c 7000`). Depth wins over speed.
Budget: finish by ~650 s.
Collect evidence in one or two calls instead of reading pages: `python3 /skills/weekly-skill/scripts/find_evidence.py
"error rate ;; Table 2 ;; limitation ;; baseline"` prints every matching sentence as `E7 [S1 p.N] sentence`
(all words of a query must match; `--any` for OR; `--max 8`). A query that is just a label (`"Fig. 7"`, `"TABLE VI"`)
prints that figure's caption and the sentences that cite it: run it for every figure you plan to show. **Cite evidence by these ids** in plan.json and
qa.json (`"evidence": ["E7", "E12"]`): `check_plan.py` expands them into verbatim quotes with pages, so you never
retype quotes and they cannot be misquoted. Full quote dicts remain allowed for text found by other means.
Fix these from the work order / instruction before planning (they are binding): mode (generate / adapt / edit),
exact total slide count, duration, audience, language, template / starting deck, what must be preserved, required
records. If two inputs conflict, follow the more specific one (work order over generic instruction) and record the
conflict in `plan.uncertainties`.

Editorial decisions (this is the value of the talk, spend thought here):
1. **Goal**: one sentence saying what the audience should believe or decide afterwards, plus 2-3 `goal_checks`
   (observable: "a reviewer can state the main effect size and its condition").
2. **Audience**: prior knowledge, what they care about, likely objections. Experts: skip textbook background, show
   controls and limits. Non-specialists: one background slide, define each term once in notes, fewer numbers per slide.
3. **Storyline** by occasion, not by paper section order (see `reference/narrative_patterns.md` for the patterns):
   group meeting = problem, key idea, method at working depth, main evidence, caveats, what it means for us;
   defense = gap, contributions, method, evidence per contribution, boundaries, summary;
   review / funding = claim and why it matters, evidence strength, risks, next step / ask;
   conference = hook, problem, approach, headline results, take-away.
   Whatever the occasion, **the last content slide answers the goal** (role `conclusion`): the verdict /
   contributions, where it applies and where not, and the key limits with page locators. The checker enforces it.
4. **Time**: title 20-40 s, content slides 50-90 s, give the 1-2 key results the most time; total seconds between 90%
   and 100% of the duration. Slide count is exact when fixed (count the title slide and any closing slide).
5. **Selection**: list in `omitted` what you leave out and why (time, audience, weak evidence). This makes the
   selection reviewable.

### 3. Write the plan (3 requests) — `/app/work/plan.json`, `/app/work/notes.json`, then `/app/work/qa.json`
Decide the outline in step 2, then write plan.json straight away: do not draft the whole deck in your reasoning
first (the plan write is the slowest request of the run; long deliberation there costs minutes).
```json
{"meta": {"title": "...", "subtitle": "...", "presenter": "...", "language": "en|zh-CN|...", "occasion": "group meeting",
  "audience": "...", "audience_needs": "prior knowledge / concerns / likely objections",
  "duration_min": 10, "slide_count_required": 9, "goal": "...", "goal_checks": ["...", "..."],
  "storyline": ["problem: ...", "idea: ...", "evidence: ...", "limits: ...", "implication: ..."],
  "base": "template|starting_deck", "template_text": "keep | {\"<master text>\": \"<text for this talk>\"}"},
 "slides": [
  {"no": 1, "role": "title", "title": "...", "bullets": ["subtitle / authors / occasion"], "notes": "...", "seconds": 30},
  {"no": 2, "role": "problem|background|positioning|setup|method|result|discussion|limitation|conclusion|agenda|section|thanks|qa",
   "title": "One full-sentence claim (the headline the audience should remember)",
   "bullets": ["<= 4 short supporting points, each <= 12 words (zh <= 25 chars)"],
   "figure": {"ref": "Fig. 7", "source": "S1", "page": 13, "caption": "short caption in talk language"},
   "table": {"header": ["Setting", "Error [unit]"], "rows": [["condition X", "0.42"]], "caption": "Table 6 (S1 p.14), selected rows"},
   "evidence": ["E7", "E12"],
   "strength": "strong|moderate|weak|inference",
   "notes": "the spoken script for this slide's seconds (~2.2 words or ~3.3 Chinese characters per second): why it matters, how to read the figure/table, the caveat",
   "transition": "one bridging sentence to the next slide",
   "seconds": 70, "layout": "optional exact layout name", "base_slide": null, "change": "adapt/edit mode: what changed and why"}],
 "omitted": [{"content": "...", "reason": "..."}],
 "uncertainties": ["conflicts, missing figures, unreported values, anything a reviewer must confirm"],
 "changes": ["adapt/edit mode: deck-level changes (removed/merged/reordered slides)"]}
```
`qa.json`: `{"questions": [{"q": "...", "type": "mechanism|data|control|limitation|scope|reproducibility|cost",
"answer": "2-3 sentences, same strength as the evidence", "slides": [4], "backup": "slide 8 / notes",
"evidence": ["E4"]}]}` with 6-8 questions covering at least
mechanism, data, control/baseline, limitation and scope. If the paper does not report something, the answer says so.

Content rules (checked by `check_plan.py` where marked *):
- * Every content slide has >= 1 evidence item: an id from `find_evidence.py` (preferred) or
  `{"source": "S1", "loc": "p.14, Table VI", "quote": "verbatim text from pages.txt"}`. Quotes stay in the source
  language even in a Chinese talk; `loc` = PDF page index.
- * Every number on a slide (title/bullets) appears verbatim in the source, with its unit. No rounding, no derived
  ratios on slides; a derived value goes in the notes with its formula and source values.
- * Numbers in notes and Q&A answers are also checked: exact source values only ("14.3", never "about 14").
- **Speaking time**: notes must fill the slot (~130 words/min; Chinese ~200 characters/min); `build_deck.py` adds
  [m:ss-m:ss] stamps and puts a Q&A summary into the last slide's notes. The checker rejects notes far too short.
- **Setup slide** (role `setup`) for talks of >= 8 slides: what was tested (systems/datasets, conditions, sizes,
  baselines, metrics) with numbers; adopters and reviewers judge scope from it.
- **Depth for the audience**:
  - Key result tables are shown complete as native tables when they have <= 10 rows (else the rows that carry the
    claim, captioned "selected rows"); never a partial table without that caption.
  - **Positioning** (role `positioning` or `background`): the prior approaches the paper names and what is new here.
  - The setup slide carries the domain conditions an expert checks first (e.g. instrument or model settings, datasets,
    sizes, sampling, baselines), per condition when they differ.
  - Experts get the method core on a slide: the defining equation or architecture, the loss/objective, the
    training/validation data (sizes, conditions) and the cost, each with numbers from the source.
  - If the paper validates beyond the headline metric, one slide
    shows it with its numbers or figure.
  - Use every main figure that supports a claim, on the slide whose claim it supports (never a figure that shows
    something else); a content slide should not be 3 bare bullets when a table or figure exists.
  - Bibliographic facts (authors, order, venue, year) only as printed in the supplied file, never from memory.
  - A comparison shows the values of both sides; every bullet supports its slide's title; titles give units.
  - Units exactly as printed; if the source looks wrong, keep it and flag it in the notes
    and `uncertainties` (not as a slide bullet).
  - A figure must stay legible: give it at least half the slide width and ~2.5 in height; if it cannot get that
    beside a table, put it on its own slide or drop it into `omitted`.
  - Title slide: exact paper title, ALL authors as printed (or first author et al. when > 6), venue/year or
    arXiv/DOI id, occasion, and the talk's question for this audience
    (e.g. "Question for us: should we adopt X for Y?"); slide 2's notes give a one-sentence roadmap.
  - Equations in unicode (Δ, Σ, ε, digit subscripts ₀-₉ / superscripts ⁰-⁹), never ASCII (`w_a*Delta y^2`);
    letter subscripts stay plain ("Tm", "T_m"): rare modifier letters (꜀, ᵢ) render as empty boxes.
  - Before writing "the paper does not report X", search for it with `find_evidence.py` across the whole PDF; list
    the terms in the QA item's `searched` field: the checker re-runs them and rejects the answer if they match.
  - Typography: unicode 10⁻³, H₂O, Å, ±, ×; never "10-3" or "A" for Å.
- Evidence density: a result slide carries the numbers behind its claim (2-6 values, or a native table), not just a
  sentence. Dense is fine in notes; slides stay <= 5 bullets.
- * Exact slide count, total time within 90-100% of the duration, notes on every slide and different from the bullets,
  <= 5 bullets per slide, a QA set.
- * **Figure-claim binding**: a slide that shows a figure carries, in its `evidence`, the caption or a sentence that
  cites that figure (from `find_evidence.py "Fig. N"`), and that sentence must support the slide's title. If the
  citing sentence says the figure shows something else (e.g. a schematic, while the slide claims measured values), move
  the figure to the slide whose claim it supports. The checker rejects a figure no evidence quote on its slide cites,
  and warns when one figure appears on two slides.
- **Figures: claim only what the caption or the paper's text about that figure says.** You cannot see the plot;
  never describe curve positions, gaps or trends that the text does not state ("method A costs about as much as B" is
  forbidden unless the text says it). Put the sentence that cites the figure in `evidence`.
- **Coverage**: the talk must carry the paper's key quantitative evidence, not only its headlines: every result
  slide shows its numbers (exact, with units and condition; a native `table` for 2-6 rows), and one slide (or the
  method slide) states the setup: data/systems, conditions, baselines, metrics. Check that each main table/figure
  of the paper is either used or listed in `omitted` with a reason.
- **Your own recommendations** (adopt / next steps / what it means for us) are allowed only when labelled: prefix
  the bullet with "[our inference]" in an English talk ("[推断]" only in a Chinese talk; the checker rejects a mix) and use strength `inference`; never present them as findings.
- Use the paper's wording for what it measured ("within the stated measurement precision", not "negligible").
- Strength: strong = direct quantitative or controlled evidence in the source; moderate = qualitative/visual
  agreement, single setting, or indirect support; weak = authors' hypothesis, speculation, extrapolation. Keep the
  source's hedges ("suggests", "may") — never upgrade them.
- One message per slide; at most one figure per slide; a figure only when its caption supports that slide's claim
  (`figure.page` = the page where the caption is, from digest1). Put the figure reference in `figure.ref` exactly as
  the caption labels it ("Fig. 7", "FIG. 7", "Table 6", "TABLE VI").
- Key numbers from a source table: prefer `table` (an editable native table of the 2-6 rows/3-5 columns that carry
  the claim, values copied exactly; every cell number is checked) over a picture of the whole table. A slide may carry a
  figure and a table together (stacked on the right). Visual slides need 2-4 takeaway bullets beside the visual
  (what to read off it, the key numbers); never a bare table on an empty slide.
- Include an explicit limitations/boundaries slide or bullet whenever the occasion is not a 3-minute pitch.
- adapt/edit mode (a starting deck is supplied and the work order asks to adapt or edit it): set `meta.base` to
  `starting_deck`, give each kept slide `base_slide` (its 1-based number in the starting deck) and a `change`
  note; starting-deck slides not referenced are removed (log them in `changes`). Preserve what the work order
  says to preserve verbatim (e.g. the title text). `build_deck.py` logs each reused slide's old text next to its new
  title, so the change log is a real diff: in `change` say only why, and check `base_slide` numbers against the
  starting-deck listing printed by `inspect_case.py`.
- * **Template fixed text**: when the template (or starting deck) master carries fixed text on every slide (a footer
  naming a group, course or occasion), decide in `meta.template_text`: `"keep"` if it fits this talk's occasion and
  audience, else `{"<master text>": "<short text for this talk, e.g. the occasion>"}`. `build_deck.py` then covers it
  on each slide with an opaque box in the background colour (master and layouts stay byte-identical; recorded as an
  exception). The checker asks for this decision whenever master text exists.
- Figures: `build_deck.py` finds the figure from its caption; when the caption page holds only body text next to the
  caption (journals often print the caption on the page facing the figure), it takes the caption-less graphics block
  on the facing page and records both pages. Keep `figure.page` = the caption page from digest1.
- Do not invent context that is not in the inputs. A talk "ask" or
  recommendation must be labelled "[our inference]".

### 4. Check and fix (1-4 requests)
`python3 /skills/weekly-skill/scripts/check_plan.py` → fix every ERROR in plan.json/qa.json (edit the file, do not
rewrite it whole), rerun until no ERROR. WARNINGs are advice: fix the cheap ones once, never loop on them.
`notes.json` is merged and then renamed to `notes.merged.json`; to change notes later, edit plan.json directly. Near-miss quotes (>= 75% verbatim) are trimmed to their verbatim part
automatically. JSON tips: no trailing commas; inside strings use single quotes or \" for quotation marks. Quote not found: re-copy the exact text from `pages.txt`
(`grep -n 'distinctive words' /app/work/src/S1.pages.txt`); PDF line breaks and hyphenation are normalised by the checker.

### 5. Build, export, finalize (1-2 requests)
```
cd /app/work && python3 /skills/weekly-skill/scripts/build_deck.py && python3 /skills/weekly-skill/scripts/render_check.py; python3 /skills/weekly-skill/scripts/finalize.py
```
(If that call times out at the 60 s tool limit, run `render_check.py` and `finalize.py` again in one call.)
`build_deck.py` uses the template's layouts (title / title-and-content / two-content / title-only), never changes
the theme fonts or colours (it only lowers font size when text would overflow), crops each figure from the PDF by
its caption, adds a small evidence footer (strength + source locator) and speaker notes (notes, time, sources) to
every slide (with the verified page and slide number n/N). `render_check.py` exports `/app/output/presentation.pdf` and PNG previews with LibreOffice and checks
slide count, notes, master/theme unchanged, page count, titles rendered, text off-page, blank pages, fonts.
If the export times out, rerun `render_check.py` once. Fix what a FAIL points at (usually: shorten text, wrong figure
ref) and rebuild; do not loop more than twice.

### 6. Report
`finalize.py` writes `result.json` (all output_contract keys + case_id; status complete only when the deck, PDF and
a clean plan check exist) and the companion records in /app/output: `deck_plan.md` (goal, audience, storyline, time
table, omitted content), `evidence_map.csv` (slide → verbatim quote → verified page), `speaker_script.md`,
`qa_prep.md`, `change_log.md`, `previews/`, and `rebuild/` (scripts + plan inputs + README to regenerate the deck). Do not hand-edit result.json except to add a field the contract asks
for that the script could not fill. Finish with a short summary: files, status, open exceptions.

## Exceptions (detect, handle, record — never hide)
| situation | handling |
|---|---|
| no template / starting deck in /input | build on python-pptx default, `template_missing` exception |
| figure caption not found / crop empty / vector figure unreadable | placeholder box naming the figure and page; `missing_figure` |
| scanned PDF or symbols lost in extraction | OCR the needed pages; quote only text you could read; uncertainty |
| template layout lacks a title/body placeholder | text box fallback; `template_conflict` |
| text needs <= 12 pt | `text_overflow_risk`: shorten bullets and rebuild |
| LibreOffice missing / export fails twice | keep the PPTX, status partial, `export_failed` |
| theme font not installed in the renderer | PPTX keeps the template font; `font_substitution` recorded |
| python-pptx missing | automatic: stdlib OOXML editor keeps the template masters/layouts/theme and writes notes, native tables, pictures; do not work around it |
| time running out (> 650 s or > 45 requests) | stop editing, run build + finalize, report partial honestly |

## Files
- `scripts/inspect_case.py`, `find_evidence.py`, `check_plan.py`, `build_deck.py`, `render_check.py`, `finalize.py`, `common.py`, `template_ooxml.py` (stdlib template editor), `minimal_pptx.py`
- `reference/narrative_patterns.md` — storylines by occasion, audience adaptation, evidence-strength rubric, Q&A types.
- `reference/README.md` — method, dependencies, limits, maintenance; `examples/minimal_example.md` — a worked
  minimal call with illustrative (not real) input and output.
