---
name: literature-qa
description: "Required for every 文献智能问答 case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Evidence-anchored literature QA: answers every question and sub-question about a paragraph-numbered paper with paper_id + paragraph_id + verbatim quote per claim, keeps values/units/conditions, separates measured results, author interpretation and inference, documents not-reported items with a logged search, flags conflicts, writes result.json."
---

# Literature QA with verifiable evidence (literature-qa 1.0.0)

**Start here.** Read this whole file before any other tool call on the case, then follow its steps in order with the
bundled scripts; do not hand-build the deliverables or write your own generator scripts.

What it adds over a plain answer: every claim carries `paper_id` + `paragraph_id` + a verbatim quote that a script
checks (and repairs when the id or punctuation is off); every number in a reported claim is traced to the cited
paragraph; every sub-question is tracked by a part letter and a missing part is flagged; "the paper does not report X"
is backed by a logged keyword search whose hits are recomputed; conflicts between paragraphs are recorded with both
quotes; `coverage` is computed from what was actually read, not self-reported.

## Budget (default run)

64 model requests, 900 s, 16384 tokens per reply **including reasoning**. A reply that hits the cap ends the run.
Target: 20-36 requests, <= 650 s. Never spawn subagents, never use web search or outside knowledge, never print
whole input files with `cat` (tool output over 8 KB is cut to its first 4 KB + last 1 KB).

`L` below means `python3 /skills/*/scripts/litqa.py` (the glob finds this skill wherever it is mounted, e.g.
`/skills/literature-qa` or `/skills/weekly-skill`). If the glob matches nothing, use the directory of this SKILL.md.

## Steps

1. **Prepare (1 call):** `python3 /skills/*/scripts/litqa.py prep`
   It finds `/input/case.json` and the material (paragraphs inside case.json or in referenced/other files under
   `/input`; any JSON shape with paragraph ids, or text with `[ID]` markers), checks the paragraph manifest, splits
   each question into parts (a), (b), ... , prints identifiers, questions, section map, tables/captions, numbers in
   the abstract/conclusion that never occur in the body (conflict candidates), and the reading-chunk count. It
   already writes a contract-complete skeleton `/app/output/result.json`. Do not open case.json yourself.
   - If it prints `input_error` (no case, no questions, no paragraph text): skip to step 4 and write one draft per
     question with `"status": "input_error"` and the reason; never invent content.
2. **Read (one chunk per call):** `python3 /skills/*/scripts/litqa.py read 1`, then `read 2`, ... up to the last
   chunk. Reading is logged; `coverage` is built from this log, so read through these commands, not with `cat`.
   Up to 16 chunks: read all. More than 16: read abstract, methods, results/tables, discussion, conclusion chunks
   first, then use grep for the rest. While reading, keep a short private list per question part: paragraph id +
   the exact words you will quote. Do not re-read chunks.
3. **Targeted checks and consistency sweep (2-8 calls):**
   - `python3 /skills/*/scripts/litqa.py grep 'regex'` searches all paragraphs (smart case: lower-case pattern =
     case-insensitive; any capital = case-sensitive; use `\b` for acronyms, e.g. `\bAPS\b|plasma spray`).
     Use it for every "does the paper report / was X done" part, with the English synonyms of X.
   - `python3 /skills/*/scripts/litqa.py show ID1 ID2` prints whole paragraphs (e.g. a table you need verbatim).
   - **Consistency sweep (do it for every value a question asks for; missed conflicts are costly).**
     The same quantity is often stated 2-4 times (abstract, results text, table, caption, conclusion, a second
     table). grep its name/symbol and compare every statement: value, ± spread or CI, unit, sample/condition,
     method name, light source, counts. Also recompute every derived number the paper states that your answer uses
     (percentage drop, fold change, relative change, difference, ratio; F1 between precision and recall) from the
     values it derives from; a mismatch beyond rounding is an `arithmetic` conflict. prep's `CHECK` lines are
     machine-found candidates; confirm them before use.
   - **Check the question's premise.** If a question attributes a statement to a place ("摘要中...", "结论称..."),
     verify it with grep in that place; if the premise is wrong (e.g. the abstract does not say it), say so
     explicitly with the quote that shows what that place actually says.
4. **Write one draft file per question** with the Write tool: `/app/work/litqa/ans_1.json`, `ans_2.json`, ...
   (one question per reply, each file under ~4000 tokens; keep reasoning before each write short, the facts are
   already in your list). Shape (copy it; `templates/answer.template.json` has a filled example):
   ```json
   {"question_id": "<exact id from prep>",
    "status": "answered | partial | insufficient_evidence | input_error",
    "answer": "<answer in the question's language, organised (a) ... (b) ... with values, units, comparators>",
    "conditions": ["<condition under which the answer holds: sample, setting, dataset, temperature, time ...>"],
    "claims": [{"part": "a", "text": "<one checkable statement>",
                "basis": "measured | author_interpretation | cited_prior_work | reader_inference",
                "evidence": [{"paragraph_id": "<id>", "quote": "<verbatim 5-30 words from that paragraph>"}]}],
    "not_reported": [{"part": "c", "item": "<what the paper does not report>", "searched": "<regex you grepped>"}],
    "unanswered_parts": [{"part": "c", "text": "<what remains open>", "reason": "<why>"}],
    "conflicts": [{"what": "<the disagreement>", "a": {"paragraph_id": "", "quote": ""},
                   "b": {"paragraph_id": "", "quote": ""}, "resolution": "<which one the answer uses and why>"}]}
   ```
5. **Finalize (1 call):** `python3 /skills/*/scripts/litqa.py final`
   It merges the drafts, verifies every quote verbatim against its paragraph (repairs a wrong id when the quote is in
   another paragraph, snaps a near-verbatim quote to the exact source text), traces numbers, checks that every part
   has a claim / not_reported / unanswered entry, re-runs every `searched` regex, sets honest statuses, builds
   `coverage`, and writes `/app/output/result.json`, `/app/output/answers.md`, `/app/output/evidence_check.json` and
   `/app/answers.json`. If it prints `FAILED` / `NUMBER` / `PART` / `MISSING` lines, fix exactly those items in the
   draft files (copy the quote from the chunk text; cite the paragraph that holds the number; add a quote that
   contains the number for `QUOTE`; add the missing part)
   and run `final` again, at most 2 loops. When it prints `DONE` (or after 2 loops), stop with a 3-line summary.
   Past ~700 s (every command prints `t=`), skip optional fixes and run `final` once more.

## Answer rules (they decide correctness)

- **Answer every part.** Each part letter printed by prep needs at least one claim, a `not_reported` entry or an
  `unanswered_parts` entry. Answer in the language of the question; quotes stay verbatim in the paper's language.
- **Integrate across sections.** Methods give conditions, results/tables give values, discussion gives the authors'
  explanation, limitations give scope. A comparison question needs the values of both sides, with units.
- **Numbers:** copy value, unit, sign, ± spread, n, p, time point and comparator exactly as written. Prefer the table
  or results paragraph over the abstract. Never round, convert units or compute new statistics in a `measured`
  claim; if you compute (a difference, a ratio), put it in a separate claim with `basis: reader_inference` and say so
  in the answer ("by our calculation").
- **Who says it (`basis`):** `measured` = a result the paper reports from its own experiments/runs;
  `author_interpretation` = the authors' explanation, mechanism, attribution, recommendation or claimed advantage
  (keep their hedge: may/suggest -> 可能/表明); `cited_prior_work` = a value or statement attributed to another
  study; `reader_inference` = anything you conclude that the text does not state. `kind` (reported/inferred) is
  derived from `basis` by the script.
- **Every number needs a quote that contains it.** If a claim lists four values, give evidence items whose quotes
  contain all four (one table row or sentence each); `final` flags `QUOTE` when a number is only in the paragraph.
- **Quotes:** 5-30 consecutive words copied exactly from `paragraph_id` (no ellipsis inside, no translation, no
  merged sentences). For a table, quote the row text as printed, e.g. `Model B | Dataset 2 | 0.874±0.012`.
  One claim may cite two paragraphs (e.g. method condition + result).
- **Conditions:** list the premises the answer depends on (material/sample, process parameters, dataset/split,
  hardware, light source, concentration, temperature, number of runs, "simulation, not experiment", "at design level").
- **Not reported vs. gap.** If a part asks whether X was reported/done and the material has no X, answer "未报告/论文
  未提供" as a claim (cite the closest paragraph, e.g. a limitation statement, when one exists) and add
  `not_reported` with the regex you grepped; the part is answered. Give such an absence claim
  `basis: reader_inference` (it is your conclusion from a search) and quote only a paragraph that is actually about
  the topic (e.g. a limitation statement or the method that was used instead); never quote an unrelated paragraph. If a part asks for a value the material does not
  give, or the material is truncated/missing, put it in `unanswered_parts` with the reason; the question is
  `partial` (or `insufficient_evidence` when nothing in the material addresses it). Never fill a gap from memory.
- **Conflicts:** when abstract vs body vs table, text vs figure/table reference, or two sections disagree (value,
  unit, method name, light source, count, direction), record both sides with quotes in `conflicts`, state in the
  answer which value you used (normally the table/methods value) and do not present the disputed value as plain fact.
  Two different quantities, groups or conditions are not a conflict.
- **Status:** `answered` = every part addressed with verified evidence (documented "not reported" counts);
  `partial` = some part open (listed in `unanswered_parts`); `insufficient_evidence` = the material does not address
  the question; `input_error` = material/questions unreadable. `final` lowers a status that its checks do not support.

## Exception handling

| situation | what the script does | what you do |
|---|---|---|
| no case.json / no questions / no paragraph text | prep prints `input_error`; skeleton marks it | drafts with `input_error` + reason; no invented answers |
| manifest lists paragraph ids missing from the material | prep prints `input_gap` with the ids | treat those as unreadable; list affected parts in `unanswered_parts` |
| paragraphs without ids | ids synthesized from positions (warning) | cite the synthesized ids exactly as printed |
| very long paragraph | printed in 6000-char segments (`show ID@2`) | read every segment you cite |
| quote with wrong id / curly quotes / spacing | repaired by `final`, logged in `evidence_check.json` | nothing; if `FAILED`, recopy the words |
| question ids like `Q1` vs `C01-Q1` | matched by suffix | use the exact ids printed by prep |
| run nearly out of time | skeleton or last `final` output stays valid | run `final` with what you have; unwritten questions are listed as open |

## Files

- `scripts/litqa.py` - the whole tool (prep / read / show / grep / final), Python 3 standard library only.
- `templates/answer.template.json` - one filled draft (synthetic) showing every field.
- `README.md` - purpose, users, method and mechanism, I/O field dictionary, minimal example, self-check, FAQ, limits.
- `examples/minimal/` - a synthetic 6-paragraph case (`case.json`), its draft (`ans_1.json`) and the resulting
  `result.example.json` (illustrative output, not a formal test result), with `run_example.sh` to reproduce it.
