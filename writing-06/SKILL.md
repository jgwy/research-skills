---
name: paper-structure-logic-review
description: "Required for every 论文结构与逻辑优化 (paper structure and logic optimisation) case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Six-dimension structural diagnosis of a full manuscript (research question, section order, claim-evidence chain, paragraph flow, redundancy, conclusion boundary): each finding pinned to a sentence id with a verified verbatim quote and an executable edit (move/merge/split/delete/narrow)."
---

# Paper structure and logic review: located findings, executable edits, verified quotes

**Start here.** Read this whole file before any other tool call on the case, then follow the recipe in order with
the bundled scripts. Do not hand-build result.json, do not write your own analysis scripts, do not read the scripts.

`SK=/skills/weekly-skill` (if that path does not exist, use the directory containing this SKILL.md).
Budget: 64 model requests, 900 s, 16k tokens per reply. This recipe takes 12-25 tool calls and 5-10 minutes.
Never use subagents/tasks or web search. Keep every reply you write under ~6,000 words: write the review in
several files (step 4), never all in one reply. The model is text-only: never open images.

## What the deliverable is (and is not)

A structural diagnosis of the supplied manuscript and an edit plan the author can execute and verify, not a
rewritten paper and not language polishing. Every finding says WHERE (paragraph id, sentence id, verbatim quote),
WHAT kind of structural problem (one of six dimensions), WHY (evidence location in the text), and WHAT TO DO
(an action from a fixed vocabulary, with a destination id or the exact new sentence). The scripts verify that every
quote is verbatim at its location and that all six dimensions were examined.

## Recipe

1. **Prepare** (1 call): `python3 $SK/scripts/prepare.py`
   Indexes the manuscript into units (`C01-P012`; sentences `C01-P012.s3`), writes chunk files, structural signals
   and an early result.json. Read its digest: it names the signal files and the chunk count.
2. **Read the signals** (1-2 calls): `cat /app/work/sl/signals.md` (and `signals_2.md` if listed). These are
   deterministic CANDIDATES: section outline with guessed roles and word shares, paragraphs that read like another
   section, research-question and contribution sentences, causal/absolute wording in abstract/discussion/conclusion,
   abstract/conclusion numbers absent from the body, near-duplicate sentences across paragraphs, weak paragraph
   joins, figure/table/reference integrity, truncation. Roles are guessed from headings and wording: verify.
3. **Read the whole manuscript** (one call per chunk): `cat /app/work/sl/chunk_01.md`, `chunk_02.md`, ... until
   the last. Do not skip chunks; do not grep instead. While reading, note candidate findings with their ids.
   Also read `/input/case.json`'s `task_instruction` once (prepare.py prints the contract keys; the instruction may
   narrow the scope, e.g. only the discussion, or ask for a specific extra).
4. **Write the review in 2-4 files** (one write per call), `/app/work/sl/review_01.md`, `review_02.md`, ...
   in the block format below: `review_01.md` = SUMMARY + the major/moderate findings; `review_02.md` = remaining
   findings + CLAIM blocks + LOOP blocks; `review_03.md` = CHECK blocks for dimensions without findings + OUTLINE +
   GAP blocks. Write PROBLEM/EDIT/NOTE in the language of the case instruction (Chinese instruction -> Chinese);
   QUOTE is always copied verbatim from the chunk text (original language).
5. **Check** (1 call): `python3 $SK/scripts/build.py`. It prints CLEAN or FIX with exact problems (quote not
   verbatim, unknown id, missing TARGET/NEW, dimension not covered, new number in an edit). Fix by writing
   `/app/work/sl/review_fix.md` containing corrected blocks (a block with the same id replaces the old one), rerun.
6. **Final** (1 call): `python3 $SK/scripts/build.py --final`. Writes `/app/output/structure_review.md` (the report),
   `annotated_manuscript.md` (every finding anchored in the text), `revised_manuscript.md` (every executable edit
   applied to a copy: deletions, NEW sentences, sentence and paragraph moves/merges, paragraph ids kept),
   `revision_diff.md` (before -> after per edit), `structure_review.json`, `edit_plan.csv`,
   `claim_evidence_map.csv` and `result.json` (every output_contract key + case_id). Because the revision is
   generated from your blocks, make every NEW sentence a drop-in replacement and every TARGET an exact id. Do not edit result.json by
   hand afterwards. If ~600 s have passed, go to --final with what you have (unchecked items become author checks).
7. Finish with a 3-5 line summary (counts, the 3 most important edits, open items). Do not open or inspect the
   output files after `--final`: each extra look-and-fix loop costs minutes of the 900 s budget.

## Block format (review_*.md)

```
@@ SUMMARY
TEXT: 3-6 sentences: what the paper argues, its design, the 2-4 structural problems that matter most, overall verdict.

@@ F01 | conclusion_boundary | major
LOC: C01-P048.s2
QUOTE: verbatim fragment (>= 6 words / 10 CJK chars) of that sentence; use ... between two fragments of one sentence
PROBLEM: what is wrong structurally, in one or two sentences, naming the mismatch
EVIDENCE: C01-P031.s4 reports one site and one season only; C01-P012.s1 sampled a single batch
ACTION: narrow_claim
TARGET: (move/merge: destination id, e.g. "after C01-P014" / "merge into C01-P022")
NEW: exact replacement or inserted sentence (required for narrow_claim, rewrite_sentence, align_claim,
     add_transition, add_limitation, state_research_question); built only from manuscript facts
EDIT: optional extra instruction (e.g. "then delete the duplicate clause in C01-P050.s1")
CHECK: optional question the author must answer (e.g. "is 7.8% a typo for a value in Table 2?")
CONFIDENCE: high | medium | low

@@ K01
LOC: C01-P002.s5
QUOTE: verbatim claim text
SUPPORT: C01-P030.s2; C01-P031   (or NONE)
STATUS: supported | partial | unsupported | overreach | contradicted | circular
NOTE: why

@@ Q1
QUESTION: C01-P004.s3
METHOD: C01-P011; C01-P015
RESULT: C01-P030.s1
CONCLUSION: C01-P048.s2
STATUS: closed | partial | broken
NOTE: where and why the loop breaks (e.g. question asks X, conclusion answers Y)

@@ CHECK paragraph_flow
RESULT: no major issue
BASIS: what you checked, with ids (e.g. "transitions C01-P021->P029 follow the measurement order; P036->P037 ...")

@@ OUTLINE
PROPOSED: the recommended section order as a short numbered list with unit ranges (only changes you justify in findings)

@@ GAP missing_references
TEXT: material gap or exception (truncated text, missing reference list, figures cited but not supplied,
      ambiguous headings) and how it limited the review
```

Dimensions (CAT): `research_question` (question stated? carried through? contribution claims match the work done),
`section_structure` (section order, content in the wrong section, length balance, missing/merged sections),
`argument_chain` (claim -> evidence, leaps, circularity, evidence too weak, number inconsistencies between
abstract/results/conclusion), `paragraph_flow` (transitions, logic jumps, a paragraph doing two jobs -> split),
`redundancy` (same content repeated within or across sections -> merge/delete/condense),
`conclusion_boundary` (overgeneralisation beyond samples/conditions, causal wording for correlational or
non-significant results, missing limitations, future work presented as findings).
Actions: move, merge, split, delete, condense, reorder, add_transition, narrow_claim, add_evidence_pointer,
add_limitation, align_claim, state_research_question, add_section, retitle, rewrite_sentence, add_content,
author_check. Severity: major (changes what the paper can claim, or breaks the question-to-conclusion chain),
moderate (a reader would be misled or slowed; misplaced or repeated block), minor (local transition, small repeat).

## Judgement rules (what makes the review correct)

- **Real problems only.** Every finding must survive the question "would a careful editor of this journal flag
  this?". Never invent a defect to fill a dimension; never flag word choice, grammar or style (out of scope). If a
  dimension is fine, write a CHECK block with what you examined and why it holds. Published papers often have
  few major problems: 6-14 well-founded findings beat 25 weak ones. Typical real ones: methods content inside
  Results (or results inside Methods), repeated background or method text, related points scattered over several
  sections, conclusions phrased more strongly or more
  broadly than the data (one sample group or setting, null or correlational result), a contribution or
  "first" claim with no support in the body, a number in the abstract or conclusion that differs from the results,
  a research question never answered explicitly, a results subsection that is actually discussion.
- **Verify every signal before using it.** A near-duplicate pair may be a legitimate recap (abstract, summary
  paragraph); a causal word may be justified by an RCT or experiment; a "missing section" may be an artefact of the
  segmented material (leaf headings only). Use a signal only when the text confirms it, and cite the text.
  Journal formats are not defects: Methods placed after the Discussion, a combined Results and Discussion, or
  no separate Conclusion are legitimate when the journal uses them; flag order only when it hurts the argument.
  PDF-extracted text contains running headers, figure labels and broken lines: never treat those as the author's text
  problems.
- **Locate precisely.** LOC is the sentence id where the problem sits (paragraph id for whole-paragraph problems);
  QUOTE is copied from that sentence. EVIDENCE names the other ids that show the problem (the duplicate, the
  result that contradicts, the method that cannot support). For moves and merges, TARGET names the exact destination.
- **Executable edits.** "Improve the logic" is not an action. Say: move C04-P027 to the Statistical analysis subsection
  after C04-P019; merge C04-P036 into C04-P013 and delete the repeated sentences s2-s4; replace C04-P052.s3 with
  the NEW sentence. NEW sentences use only facts and numbers already in the manuscript; when a fix needs facts the
  author has (e.g. which value is correct), use CHECK instead of guessing.
- **Claim-evidence map:** 5-10 K blocks for the paper's main claims (abstract conclusion, contribution statements,
  each main conclusion sentence), each with its support ids and a status. **Loops:** one Q block per research
  question/aim (usually 1-3).
- **Respect the material.** The domain label in case.json can be wrong: trust the text. Figures are not
  visible: judge only their captions and how the text uses them. A truncated manuscript, missing reference list
  or missing sections are reported as GAP blocks (and as findings only when they are the author's problem).
- **Scope from the instruction.** If the case instruction restricts the scope (one section, one dimension) or asks
  for a specific product (e.g. a revised outline, a paragraph-level merge plan), cover it explicitly: put the requested
  product in OUTLINE or SUMMARY and keep the six-dimension coverage via CHECK blocks.

## Exceptions

- No manuscript text found (prepare.py prints NO MANUSCRIPT TEXT): write one GAP block describing what was
  supplied, CHECK blocks stating "not assessable: no text", run `build.py --final`; status becomes insufficient_input.
- PDF without a text layer: prepare.py reports it; do not invent content; report as GAP.
- build.py keeps FIX after two rounds: run `--final` anyway; unverified items are listed for the author.

## Files

- `scripts/prepare.py` (index + signals + early result.json), `scripts/build.py` (verification + rendering),
  `scripts/slcore.py` (loaders: material JSON, PDF via pdftotext/PyMuPDF/pdfplumber, DOCX via stdlib zip, text),
  `scripts/caseio.py` (shape-tolerant case loader). Stdlib only; optional PDF libraries are used when present.
- `resources/taxonomy.md`: the six dimensions, typical problems and the matching edit actions (for human readers).
- `README.md`: local usage, outputs, limits, maintenance. `examples/minimal/`: a synthetic input and an
  example review file (labelled as an example, not a test case).
