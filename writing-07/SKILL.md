---
name: intro-related-work-writer
description: "Write or revise an introduction, background, related-work section, research gap or contribution statement from supplied research material. Groups studies by the question they answer, preserves the scope of source claims, and binds manuscript sentences to source passages and citations. Supports Chinese and English, short passages and full sections, with editable output, source mapping and revision records."
---

# Introduction and related-work writer

Produce the text the user requested in a form ready to edit into their paper. The case instruction determines the
product, length, language and scope. A complete introduction should connect the problem, prior approaches, the
remaining question and the present study; these are rhetorical functions, not mandatory headings. A single
paragraph stays one paragraph. A request to revise one part stays within that part. A contribution check can be a
short revised list with reasons. Keep the supporting evidence separate from the manuscript.

The kit at `/skills/weekly-skill/scripts/intro_kit.py` (or next to this SKILL.md) reads sources, locates citations,
builds editable files and preserves evidence. It does not decide whether a paraphrase is scientifically valid.

## Work from the actual sources

```bash
K=/skills/weekly-skill/scripts/intro_kit.py
python3 -B $K init
python3 -B $K refs
python3 -B $K seeds
python3 -B $K own
python3 -B $K design
```

`init` prints the instruction, output contract and length constraints, and saves an early `result.json`.
`refs` shows bibliography (full titles) and anomalies. `seeds` gives each citing sentence an `S` id, source block and reference
numbers; use subsequent pages if needed. `own` shows the study's methods, results and discussion. `design` lists, side by
side, every passage that states the study's intensity, schedule, sample, setting or parameters. Read only pages
needed for the request. For a specific source use `ctx N`, `get BLOCK_ID`, `find "term"`, or `outline N`.
Use the kit's compact pages rather than dumping whole inputs, so each source stays easy to read and compare.
The command outputs and this file are the whole interface: do not open the kit's source code, README, docs or
examples, and do not parse `/input` files with your own scripts. Such detours waste the request budget.

Before drafting, distinguish three evidence levels:
- Direct study evidence: the supplied methods/results/tables describe what this study did or found.
- Secondary evidence: the supplied paper describes another work. Report only what this description supports;
  retain its qualification and record this level in the evidence map.
- Bibliographic metadata: a title establishes the subject of a work. It does not establish results, comparisons,
  limitations or the strength of evidence. Use title-only entries only for factual topic identification.

When an overview sentence and a detailed description disagree, prefer the narrower claim supported by the details
and flag the discrepancy separately. Locate the actual result for numerical or mechanistic claims.

Before citing, compare each reference's title with the role the source gives it. If the title cannot support that
role (a policy commentary cited for a measured effect, a review cited as if it ran its own experiment, a
simulation study grouped with field trials), keep the source's citation only where the instruction requires the
source numbering, and write an author question with `"refs":[N]` naming the mismatch. Never describe the work by
the role the title contradicts. When two passages of the paper disagree (a sample size in the methods vs the
results, a parameter stated as both fixed and tuned, a run length given two values, "low" vs "low-to-medium"
load), use only what both support or the methods value, and record a conflict with both block ids. Check
every design detail you write in the gap or contributions against the `design` listing before drafting.

## Draft with a compact evidence ledger

Write `/app/work/ledger.jsonl`: one JSON object per claim or cited work. Use as many entries as the requested
text needs; there is no quota for studies, groups, gaps or contributions. Useful types are:

```json
{"id":"B1","from":["S2"],"refs":[5],"text":"A precise background fact."}
{"id":"W1","group":"A shared research question","from":["S9"],"setting":"Stated setting","method":"Stated method","finding":"Stated finding","limitation":"not stated"}
{"id":"GAP1","text":"A bounded unresolved question","derived_from":["W1","W2"],"basis":"conflicting_findings","addressed_by":["K1"]}
{"id":"K1","text":"The study's supported contribution","artifact":"Actual table, figure or method section","evidence":[{"block":"P0NN","quote":"Exact supporting source sentence."}],"fills":["GAP1"],"scope":"Relevant population or experimental conditions"}
```

`from` copies the seed and its references. Narrow `refs` when one seed names several works for different clauses.
For evidence outside seeds, provide `evidence` with the real block id and exact quote. The quote must contain the
claimed number and its condition; a matching number elsewhere in the source paragraph cannot support it.
Items without external citations can use `"attribution":"present study"`. Later rows with the same id update it.

Write `/app/work/meta.json` with `product`, `title` (`null` when the request forbids a title or headings: build
then emits the bare paragraph and reference list), `citation_style` (`numeric` or `author-year`),
`human_confirmation` (author questions: `{"id":"Q1","refs":[140],"question":...,"why":...,"handling":...}`),
`material_gaps`, `conflicts` (`{"id":"C1","text":...,"blocks":[...],"resolution":...}`), `change_log`, and any
`revisions` (original/revised/reason). Build attaches each question to every map row citing its `refs` and writes
`author_questions.md`.
For a gap-only request, omit contribution links when no present study was supplied. A missing result, unspecified
limitation or incomplete reference remains a boundary; it is not an invitation to invent one.

Then write `/app/work/draft.md`. Each evidence-bearing clause has a tag such as `[B1]`, `[W2]`, `[GAP1, W2]`,
`[K1]` before its punctuation. Build replaces these with real citations and removes internal tags.

## Make the argument useful and faithful

- Start with the concrete research problem and the reason the existing approach leaves a practical or scientific
  difficulty. Use the source's strongest relevant evidence; generic importance statements consume the word budget.
- Group prior work by a meaningful common question, method or trade-off. Compare only dimensions stated in the
  evidence. A short paragraph may need one group; a long section may need several. Cover the works necessary to
  answer the request, including conflicting evidence, rather than a percentage of the bibliography.
- A sentence comparing several studies needs evidence for every side of the comparison. Preserve each study's
  population/system, intervention, outcome, time horizon and uncertainty. A bench measurement, a survey response,
  a model estimate and an archival record remain distinct. A source's possibility stays a possibility.
- For a list of places, materials or methods, verify the support for each member. Split the list or omit an
  unsupported member. Put the citation next to the clause it supports, with separate citations for distinct facts.
- Label evidence type only as the source states it. "Systematic review" does not imply pooling; "meta-analysis",
  "pooled", "randomised", "observational", "mostly", "primary endpoint" each need a sentence or title saying so.
- Absence is a claim. "No study/trial has...", "did not report/measure/use", "has not been tested", "尚无", "未报告",
  "均未" require a source sentence stating that absence. If the supplied description is merely
  silent, write nothing in the manuscript and add an author question. The paper's own "to our knowledge, no study has
  compared X" is the authors' judgement: write it as such ("据我们所知" / "to our knowledge") without citing the
  works named in neighbouring sentences. Likewise name the outcomes a study reported
  ("yield and grain weight") instead of a categorical exclusion ("outcomes that are not quality
  indices") the source does not define.
- Translate compound technical terms component by component and keep negations attached to the exact term:
  ultrafiltration membrane = 超滤膜, nanofiltration = 纳滤, microfiltration = 微滤. When unsure, add the
  source term in parentheses on first use.
- A work whose only support is its title, or a citing sentence about something else, has no finding to compare.
  Leave it out of the related-work comparison; do not pad coverage with "X [12], Y [15] and Z [19] also examined
  ..." lists. Cite it only for what its own citing sentence states, or raise an author question.
- Keep the source's strength of every claim: modest/small = 小幅/有限 (not 中等), slight = 轻微, moderate = 中等,
  significant = 显著 only for a statistical result, may/might/suggest = 可能/提示 (not 表明/证实).
- Do not add comparatives the source lacks ("more pronounced", "更为明显", "stronger") and do not widen a citation:
  a clause about a review cites only the review; a primary trial is never tagged onto a pooled/review clause.
  A condition, setting or design attribute of one study ("in irrigated plots", "on short documents")
  cites that study only, also in the gap paragraph; cite a pair together only on the sentence that compares them,
  once, not again on each following sentence.
- A gap is an unresolved question demonstrated by the cited evidence: derive it from what differs or is missing
  between the cited studies (method, scale, conditions, population, outcome), bounded by the present design.
  A context fact (site characteristics, regional statistics) may motivate the setting but cannot be the gap's basis. An unreported detail does not establish
  that the field lacks it. Explain a conflict or missing comparison only as far as the provided studies permit;
  frame a proposed direction as a proposal. State how the present design addresses that specific question.
- Your own synthesis or judgement sentence ("these results cannot settle ...", "both routes remain limited to
  ...") carries no reference tag, or only the GAP tag; never cite a work for a conclusion it did not state. Do not add
  units or qualifiers the source lacks (">5M" stays ">5M", not "5M samples").
- Contributions summarize what the study actually adds. Quote numbers from the results or tables, not from the
  abstract, introduction or conclusion, which can round or disagree; if they disagree, use the results value and
  record a conflict. Name only the methods, conditions and datasets the results actually report (a method
  introduced in the background but absent from the result tables is not "evaluated"). Use method or result evidence, retain relevant conditions
  and distinctions between allocated and analysed samples, and include numerical results only when useful for the
  requested introduction. Avoid exporting a Results section into an introduction.
- On revision requests, preserve useful wording and record material corrections. Put evidence limitations and
  author questions in the supporting record; manuscript prose should read naturally as the authors' text.

Every manuscript sentence that states a fact carries a tag, and a compound sentence carries one tag per clause
(`... improved yield [W3], although only in irrigated plots [W4]`). The closing gap/question sentence is
tagged with its GAP item; give that item `evidence` quotes from the methods blocks that state each present-study
design detail it names (duration, conditions, comparator), not from the abstract, so the map covers it.

Before building, reread each draft claim against its quoted sentence for **who/what, relation, quantity, condition,
comparison and certainty**. Correct any changed component. This is a short substantive edit, not a second full draft.

## Finish and deliver

```bash
python3 -B $K check
python3 -B $K build
```

Correct concrete errors once and rebuild. Treat LISTING, WIDEN, STRENGTH, ABSENT and TYPE warnings as
content defects: fix each by editing the sentence or dropping the item, unless the quoted source really says it. The checks cover source location, quoted text, citation identity,
numbers, tags and explicit case constraints. They do not certify semantic entailment. Keep your reasoning concise:
write the first ledger by about 150 s, the draft by 420 s and build by 520 s. The full budget is 64 requests / 900 s;
each response includes reasoning within a 16,384-token cap. Split long writes into small complete files.
At 600 s build what exists and describe any unfinished scope.

Build writes `introduction_related_work.md/.docx` and previews (manuscript only), `deliverable.md` (manuscript,
then a separated companion record: author questions, source conflicts, tables), `author_questions.md`,
`verification_report.md` and `result.json` with the requested keys, case id, full manuscript and source evidence.
The citation map includes verbatim source sentences and their locators. Preserve the material's numeric labels
unless author-year is requested. If another numbering/style is required, adapt the actual final text and its
reference list consistently, and record the limitation of the automatic formatter.
Do not hand-edit or rewrite built files: change the draft, ledger or meta and build again.
Stop after a successful build and a brief status/file/open-item summary. The model is text-only; rendered previews
are for human readers.

For input, dependency and CLI details read `README.md` as needed. `docs/METHOD.md` and
`docs/VALIDATION.md` explain checks and limits. `examples/minimal/` is synthetic.
