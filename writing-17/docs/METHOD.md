# Method: evidence-anchored mind maps

## Problem the skill solves
An agent asked for a mind map of a paper typically (a) writes a Markdown/Mermaid outline with no rendered
preview, (b) mixes granularity (a 3-word heading next to a 40-word sentence), (c) drops the numbers that matter or
rounds them, (d) draws "relations" that the paper never states, (e) gives no way to check where a node came from, and
(f) misses internal inconsistencies of the material. The skill is built against these failures.

## Pipeline
```
case.json + material ──init──▶ locator-addressed units (S01-P012 / p3.2 / s7) ─▶ digest chunks + number ledger
                                                    │
                     agent writes map.outline.md (labels, roles, basis, @ids, quotes, relations, gaps, requirements)
                                                    │
 build: parse ─▶ verify evidence ─▶ audit numbers ─▶ lint structure ─▶ check relations ─▶ map requirements
        ─▶ coverage ─▶ two-sided layout ─▶ SVG/PNG/PDF ─▶ 7 editable formats ─▶ report + result.json
```
The model does the judgement (what matters, how to group, which link is real); scripts do everything mechanical and
everything that can be checked. The outline is the single source of truth, so every format is regenerated from it
and they never drift apart.

## Node definitions
| role | meaning | typical evidence |
|---|---|---|
| ROOT | the core topic or contribution | abstract sentence |
| Q | research question / problem / agenda issue | introduction |
| B | background, motivation, context | introduction |
| K | concept / term with its definition | definition sentence |
| H | hypothesis / assumption | introduction / methods |
| M | method, technique, design choice | methods |
| E | experimental setup: sample, material, standard, variable, control | methods |
| D | metric, measurement, decision criterion | methods / tables |
| R | result, finding (keep numbers + units verbatim) | results paragraph or table |
| C | conclusion, claim, decision | discussion / conclusion |
| L | limitation stated by the source | discussion |
| G | gap, open question, future work | discussion, or (I) inference |
| T / P / A | task-step / plan-milestone / actor-owner | plans, minutes |
| X | risk, conflict, disagreement | wherever stated |
| S | grouping heading | none |

Basis: **F** fact (verbatim quote verified by script), **S** summary of cited passages, **I** inference by the map
author (dashed box, reason required), **N** navigation heading. The badge on every box shows `source id · basis`.

## Relation definitions (cross-branch links, direction A → B)
causes, enables, depends_on, supports, contradicts, compares (symmetric), precedes, addresses, measures, limits,
cites, part_of, alternative_to, plus increases / decreases / no_effect for treatment → indicator edges (null
results drawn explicitly). A link needs evidence (a paragraph id, ideally a quote stating it) or must be marked (I)
with a reason. Links duplicating a parent-child edge are flagged as redundant.

## Checks (all executed by `mmtool.py build`, results printed and stored in result.json `checks`)
1. **Quote verification**: NFKC/quote/dash/space-normalised substring match; `...` fragments matched in order; fuzzy
   ≥ 0.88 accepted and labelled; otherwise ERROR.
2. **Re-anchoring**: if a quote is found verbatim in a paragraph other than the cited one, the evidence is moved there
   and the repair is logged in change_log (wrong paragraph ids are the most common evidence error).
3. **Number audit**: every number in a label must occur in the cited source text (tolerant to `37 %`, `2,315`,
   `24.0`); single digits are skipped. Derived numbers are allowed only for (I) nodes.
4. **Evidence presence**: content nodes need `@ID`; (F) needs a verified quote; (I) needs a reason.
5. **Structure lint**: duplicates and near-duplicates, depth > 5, > 9 children, < 3 or > 9 main branches, generic
   leaves, over-long labels, node explosion vs `max_nodes`.
6. **Role coverage per mode**: e.g. paper → Q, M, R, C, L must exist or the absence must be recorded as a gap.
7. **Relations**: endpoints resolve, type in vocabulary, not self/duplicate, evidenced or reasoned.
8. **Case requirements**: each `## requirements` line → PASS/FAIL against the node ids it points to.
9. **Coverage**: cited/total units per section; number-rich paragraphs and tables not cited are listed so key results
   are not silently dropped.

## Layout
Two-sided horizontal tree (first half of the branches clockwise on the right, rest on the left), column widths per
depth, subtree-height packing, branch colours inherited, bezier edges thinning with depth, cross-links as dashed
coloured arrows with labels (dotted when inferred) bulging outside columns, legend at the bottom. Maps above 45 nodes
also get a 2-level overview (`+k` hidden counts) and one PDF page per branch. Chinese text is measured as full-width
and wrapped by character; Latin text by word.

## Boundaries (what it does not do)
- It does not decide what is important: the model does. The checks catch unsupported or unanchored content and
  omissions of number-rich passages, not every conceptual omission.
- Image content is not analysed by the scripts; captions are text units. Pixel-level figure reading is out of scope.
- Fuzzy matching can accept a quote with small transcription differences (labelled `fuzzy`).
- Relation correctness is checked for evidence, not for semantic direction; a reader still has to read the quote.
