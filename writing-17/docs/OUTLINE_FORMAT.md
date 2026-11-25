# Outline format (MMO) — full grammar

`map.outline.md` is the single source of truth. `mmtool.py build` parses it (`scripts/mm_outline.py`) and regenerates
every file from it. Plain UTF-8 text; one item per line; indentation (2 spaces per level, tabs = 4) gives the tree.

## 1. Header (before the first node)

`key: value` lines. All optional; unknown keys are kept in `mindmap.json`.

| key | meaning | default |
|---|---|---|
| `title` | map title (PDF heading, file titles) | root label |
| `purpose` | what the map is for (report, result.json) | — |
| `audience` | reader named by the case | — |
| `language` | `zh` or `en`: legend, badges, report language | from the case instruction |
| `mode` | `paper` `review` `experiment` `project` `meeting` `concept` (role-coverage lint) | guessed by `init` |
| `max_nodes` | node budget; above it the build warns `node_explosion` | 90 |
| `source` | free text describing the material | from case.json |

Only the first word of `mode` is read, so `mode: paper   (paper|review|...)` is fine.

## 2. Node line

```
<indent>- <label> [ROLE](BASIS) {id} @REF[,REF...] "quote" ["quote2"] || note
```

Tokens may appear in any order after the `- `; whatever remains after removing them is the label.

| token | form | required | notes |
|---|---|---|---|
| label | free text | yes | one idea; specific; numbers and units copied verbatim. **No quotation marks** (`" “” 「」 『』`) inside a label: they are read as the quote |
| `[ROLE]` | `[ROOT]` or one capital letter | recommended | see §4 |
| `(BASIS)` | `(F)` `(S)` `(I)` `(N)` | no | inferred when absent: quote → F, refs only → S, `[S]`/no refs → N |
| `{id}` | `[A-Za-z0-9_-]+` | for any node used in relations/requirements | duplicates are renamed `{id_2}` with a warning |
| `@REF` | source locator(s), comma-separated | content nodes | `S01-P012`, `P012`, `P12` (resolved against the case prefix), `p3.2` (PDF page 3, unit 2), `s7` (docx/md unit), `file-s3` |
| quote | `"…"` `“…”` `「…」` `『…』` | facts | ≤ 25 words, exact; `...` joins exact fragments; may be in the source language |
| `\|\| note` | rest of line | no | shown in report/notes fields; required reason for `(I)` |

Exactly one top-level item (the root). Several top-level items are wrapped under a synthetic root named after `title`
(with a warning). Depth > 5 (`too_deep`), > 9 children under one parent (`wide`) or > 9 main branches
(`many_branches`) produce lint warnings.

HTML comments `<!-- … -->` (multi-line allowed) and other `#` headings are ignored, so templates and examples can carry
explanations.

## 3. Sections after the tree

A line `## <name>` (any `#` level 1-3) switches section. Chinese names are accepted.

| section | aliases | line form |
|---|---|---|
| `## relations` | links, 关系 | `{a} -> {b} : <type> (BASIS) @REF "quote" \|\| note` |
| `## gaps` | 缺口 | `- <text> \| kind=missing\|conflict\|unclear\|scope @REF "quote" \|\| note` |
| `## confirm` | confirmations, 人工确认 | `- <item a human must check> @REF` |
| `## requirements` | 要求, checks | `- <requirement text> => {id},{id} \| min=N` |
| `## notes` | 说明 | `- <decision / change worth logging>` |

### Relations

- Arrows: `->`, `-->`, `=>`, `→` (directed A→B), `<->` (symmetric).
- Endpoints: `{id}`, a bare id, or an exact/unique label substring.
- Types: `increases decreases no_effect associated_with causes enables depends_on supports contradicts compares precedes addresses
  measures limits cites part_of alternative_to`. Aliases: increase/improves/raises/提高/增加/升高/促进 → increases;
  reduces/lowers/suppresses/降低/减少/抑制/下降 → decreases; null/no_change/无影响/无显著影响/无差异/无显著关联 → no_effect;
  associated/correlated/相关/关联/正相关/负相关 → associated_with (observational data, no causal claim);
  cause/leads_to/导致/引起 → causes; allows/使能/支撑 → enables;
  requires/依赖/需要 → depends_on; evidence_for/支持/证据/验证 → supports; conflict(s)/冲突/矛盾 → contradicts;
  contrast/vs/对比/比较 → compares; before/then/next/先于/时序 → precedes; solves/解决/针对 → addresses;
  tests/测量/评价 → measures; constrains/限制 → limits; references/引用 → cites; 组成 → part_of; 替代 → alternative_to.
- A relation needs evidence (`@REF`, ideally a quote stating the link) or `(I)` with `|| reason`; otherwise the build
  reports `relation_unsupported`.

### Gaps

`kind=missing` (task asks, material silent), `conflict` (two places disagree: cite both ids), `unclear` (ambiguous
wording/figure only), `scope` (outside the material or the task). Default `missing`.

### Requirements

One line per explicit requirement of the instruction or work-order block. The build marks it PASS when at least `min`
(default 1) of the listed node ids exist and carry valid evidence (headings excepted), otherwise FAIL. A requirement the
material cannot satisfy belongs in `## gaps`, not as an invented node.

## 3b. Splitting a large outline

`build` also reads `map.outline.part*.md` files next to the main outline (sorted by name). Tree lines of each part are
appended after the main tree; `##` sections of each part after the main sections. A part continues the root's tree,
so its branches are indented 2 spaces (as direct children of the root). This keeps each model response small; the
merged text is what `/app/output/map.outline.md` contains.

## 4. Roles

| role | meaning | role | meaning |
|---|---|---|---|
| ROOT | core topic / contribution | R | result / finding, usually quantitative |
| Q | research question / problem / issue | C | conclusion / claim / decision |
| B | background / motivation | L | limitation / caveat |
| K | concept / term + definition | G | gap / open question / future work |
| H | hypothesis / assumption | T | task / action item / step |
| M | method / approach / design | P | plan / milestone / deliverable |
| E | setup / sample / material / variable | A | actor / owner / stakeholder |
| D | data / metric / criterion | X | risk / conflict / inconsistency |
| S | structural heading (no evidence) | | |

Mode-dependent coverage lint (`coverage_role` WARN when no node has the role): paper → Q, M, R, C, L;
review → Q, K, R, X, G; experiment → Q, E, T, D, X; project → Q, P, T, A, X; meeting → Q, C, X, T, A; concept → K.

## 5. What the build checks

Quote matching normalises whitespace, case, dashes and quote marks, then tries exact, `...`-fragment and fuzzy
matching (score ≥ 0.88 counts as verified-fuzzy; 0.6-0.88 is "weak" and not verified). A quote found in another unit
than the one cited is re-anchored automatically (`relocated`, printed as AUTO-REPAIR).

| code | severity | trigger |
|---|---|---|
| `quote_not_found` | ERROR | quote not found in any unit |
| `unknown_ref` | ERROR | `@REF` does not resolve to a unit |
| `fact_unverified` | ERROR | node or relation marked `(F)` without a verified quote |
| `summary_no_ref` | ERROR | `(S)` leaf without `@REF` |
| `no_evidence` | ERROR | content node with no basis, no ref and no `(I)` reason |
| `number_unsupported` | ERROR | a number in a fact/summary label is absent from all cited units |
| `number_inferred` | WARN | an `(I)` node's number is not in the sources (allowed; say how it was derived) |
| `inference_no_reason` | WARN | `(I)` without `\|\| reason` |
| `empty_label`, `duplicate`, `near_duplicate`, `generic_leaf`, `long_label` | ERROR/WARN | label problems |
| `too_deep`, `wide`, `many_branches`, `few_branches`, `single_child`, `too_small`, `node_explosion` | WARN/INFO | shape |
| `role`, `coverage_role` | WARN | unknown role letter; mode role missing |
| `relation_endpoint`, `relation_self`, `relation_no_evidence` | ERROR | bad endpoint, self-loop, no evidence and no `(I)` reason |
| `relation_type`, `relation_dup`, `relation_redundant` | WARN | unknown type, duplicate, link that only repeats a tree edge |
| `basis_advice` | WARN | node under a usage/advice heading (使用要点 …) or a [G] gap node written as (F); recorded as (S). The same nodes default to (S)/(I) when no basis is given |
| `causal_edge_observational` | WARN | increases/decreases/causes edge when init detected an observational design |

Numbers are extracted as written (`4.0x 15 x30cm` → 4.0, 15, 30; a standard code such as `ABC-205` is a name, not a number).
Derived numbers (81/60 → +35%) belong in `(I)` nodes with the formula in the note.

Build status is `completed` when there are no ERROR findings, the PNG rendered and every check (requirements included)
is PASS, otherwise `partial`; result.json is valid either way.
