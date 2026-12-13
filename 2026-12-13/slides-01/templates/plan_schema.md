# plan.json schema (input of build_deck.py, check_deck.py and finalize.py)

Top level

| field | type | meaning |
|---|---|---|
| `template` | path or null | the case's master template (.pptx/.potx). null = default 16:9 master (record as exception) |
| `output` | path | default `/app/output/presentation.pptx` |
| `keep_existing_slides` | bool | false (default) removes the template's sample/instruction slides |
| `target_slides` | int | slide count required by the case (checked) |
| `min_font_pt` | int | body text floor from the case/work order (default 16); titles never below floor+4 |
| `max_bullets` | int | bullets per slide limit (default 6; checker warns above it) |
| `footer` | string | footer text; omit to keep the template master's footer text |
| `deck_title`, `audience`, `duration_min`, `language` | | recorded in outline and result |
| `storyline` | list of strings | 4-7 steps: problem, gap, idea/method, key results, meaning, limits |
| `coverage` | object | optional `{"C3": 5}`: digest claim candidate -> slide that states it in other words (accepted only if that slide cites the candidate's page; the checker matches the rest itself) |
| `exceptions`, `uncertainty`, `changes` | lists of strings | copied into result.json and change_log.md |
| `revision_note` | string | what this rebuild changed (goes to change_log.md) |
| `slides` | list | one object per slide, in talk order |

Slide object

| field | meaning |
|---|---|
| `role` | `title`, `motivation`, `method`, `result`, `discussion`, `limitations`, `conclusion`, `section`, `backup` |
| `layout` | optional layout name or index from the inventory; default chosen by role and content |
| `title` | the slide's claim, short |
| `subtitle` | title slide only: authors / venue / presenter lines separated by `\n` |
| `claim` | full one-sentence claim when the title is shortened |
| `bullets` | list of strings; a nested list = sub-bullets of the previous bullet; or `{"text":..,"level":1}` |
| `figure` | `{"path": crop png, "label": "Fig. N", "page": 31, "caption": "short", "schematic": false}` |
| `figures` | up to 3 figure objects placed side by side (or stacked in a tall area) |
| `table` | `{"header": [...], "rows": [[...]], "caption": "Table N (p.P), units"}`: editable table, values verbatim |
| `arrangement` | omit = auto: the builder computes the figure area under `figure-top` (visual above a short take-away) and `side` (text left, visual right) and picks the larger one whose bullets fit (`build_log.json` -> `arrangement`). Set only to override |
| `text_fraction` | width share of the text column in `side` mode (default 0.45) |
| `sources` | list of paper locations backing the slide, e.g. `"Fig. N (p.P)"`, `"Sec. S (p.P)"` |
| `quotes` | `[{"page": 31, "quote": "6-25 words copied from pages.txt"}]`; give one per content slide when the deck is not in the paper's language (finalize.py finds quotes itself otherwise); each is looked up in the paper text |
| `derived_numbers` | numbers on the slide that are computed, with the derivation, e.g. `"2.3x = 46/20 from Table N"` |
| `notes` | speaker notes (transition, emphasis, caveat, likely question + evidence); not a copy of the bullets |
| `minutes` | planned speaking time |
| `font_pt` | optional starting body size (default 24 with a visual, 28 on text-only slides; the builder shrinks in 2 pt steps to fit) |

## Native data panel

An illustrative, invented chart block within a result slide:

```json
{"role":"result","title":"The second setting reduces drift","sources":["Table 4, p. 6"],"chart":{"type":"column","label":"Table 4","page":6,"unit":"Residual drift (mm)","header":["Stage","Fixed (mm)","Floating (mm)"],"rows":[["Early",1.4,1.1],["Late",1.8,1.0]]},"notes":"Table 4 gives the two observed stages. The larger contrast is in the late readings. Temperature was not varied in this series."}
```

Supply one visual mode per page. If an extracted table has unique category and series labels, its matching numerical cells are checked before plotting. The embedded chart uses the table's categories and order. A blank cell means no reading. `output` and `pdf` set delivery filenames in the output directory. `case_fields` supplies additional task-specific fields for result.json. The optional type-specific `chart_source.py` command is only needed for editing a pre-existing chart or filling an explicitly named empty shape outside the single-build workflow.
