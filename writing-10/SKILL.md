---
name: revision-response-kit
description: "Required for every 审稿回复与论文修改 (reviewer response and manuscript revision) case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Point-by-point response letter + a fully revised manuscript: sub-request decomposition, accept/partial/decline decisions, kit-verified revised-manuscript locations, tracked changes, evidence checklist, result.json."
---

# Revision and response kit

**Start here.** Read this whole file before any other tool call on the case, then follow its steps in order with the bundled scripts; do not hand-build the deliverables or write your own generator scripts.

You are the corresponding author answering the reviewers. You write the revised manuscript yourself, in full, and
the answers; `scripts/rr_kit.py` (Python stdlib) diffs your revised manuscript against the baseline, ties every
change to the comment that asked for it, computes where each change sits in the revised text, checks coverage,
tone, numbers and overclaims, and writes all deliverables (letter, tracked-changes DOCX, evidence checklist,
result.json). The response letter never contains a hand-typed location: the kit derives each one from the revised
text, so letter, revised manuscript and version always agree.

## Run recipe (about 10-16 tool calls; budget 64 requests / 900 s)

```bash
KIT=/skills/weekly-skill/scripts/rr_kit.py     # if missing: find / -name rr_kit.py -path '*skills*' 2>/dev/null
python3 $KIT init                 # 1. index /input, split manuscript into units and comments into ids, skeleton result.json
python3 $KIT show comments        # 2. every comment with ids R1.2 and parser sub-ids R1.2a..
python3 $KIT show manuscript      # 3. the baseline with line numbers (add --page 2 if it says so)
#                                   4. meta.json (small), then the WHOLE revised manuscript in /app/work/rr/revised.md
python3 $KIT build | tail -25     #    -> first complete deliverable set (all comments listed as pending)
#                                   5. per reviewer: responses_R1.md (answers), plan_R1.json (decisions + change quotes)
python3 $KIT build | tail -25     #    after each plan file; fix every ERROR (edit revised.md or the plan), build again
python3 $KIT render               # 6. PDF + PNG previews of the .docx files (once, after the last build)
```

**Pace: write early, do not plan silently for long.** Right after `show manuscript`, write `meta.json`
and then `revised.md` with the `write` tool, and run `build` straight away: that build already saves a complete
letter, manuscript and result.json, with the comments not yet answered listed as pending. Then one reviewer per
reply: write `responses_R1.md`, then `plan_R1.json` **and build in the same bash call**:
```bash
cat > /app/work/rr/plan_R1.json <<'EOF'
[ ... ]
EOF
python3 $KIT build | tail -25
```
Every kit command ends with a `CLOCK t+Ns` line: obey it ("speed up" from 450 s, "BUILD NOW" from 600 s,
"FINISH NOW" from 720 s). Never finish without a successful `build`.

Rules: never `cat` whole files (tool output over 8 KB is cut); do not read rr_kit.py, task.md, docs/, examples/,
resources/ or templates/ during a case (their rules are in this file); no subagents, no web search, no other
generator scripts. Keep each reply under ~8k tokens.
If the baseline is longer than ~12,000 characters, write revised.md in two parts (`write` the first half, then
append the rest with `cat >> /app/work/rr/revised.md <<'EOF'`). Small corrections to revised.md use the `edit`
tool, never a full rewrite. A reviewer with more than ~6 comments goes in two files (`responses_R2a.md`,
`plan_R2a.json`, ...). Never repair JSON with python one-offs: rewrite the small plan file.

## Step 4: the revised manuscript (the main deliverable)

`/app/work/rr/meta.json` first (small):
```json
{"letter_lang": "en or zh (the language the instruction asks for, else the manuscript's)",
 "manuscript_title": "...", "letter_opening": "optional one-paragraph opening, no invented names",
 "human_confirmation": ["general items the authors must confirm"],
 "limitations": ["what this revision could not do and why"], "unresolved": ["..."],
 "preserved_facts": "one line on numbers/terms kept unchanged",
 "uncertainty": "one or two sentences: organiser summaries only, what is unverified"}
```

Then `revised.md`: start from the baseline text as `show manuscript` printed it, without the `P01 L3-3 |` prefixes (same headings, same order,
every untouched paragraph copied verbatim, same Markdown heading levels) and make every change the comments call
for, directly in the text. The kit finds your changes by comparing paragraphs, so do not reflow or re-punctuate
paragraphs no comment touches, and keep one blank line between paragraphs.

How to revise:

1. **Implement fully, where the material allows.** Every accept/partial comment changes the manuscript for real:
   a limitations comment gets a real Limitations section covering every limitation raised anywhere in the
   comments; an ethics comment gets an ethics statement whose status is itself a placeholder ("Ethics: [AUTHOR TO PROVIDE: approving committee and number, or exemption]"), never "was reviewed by";
   a disclosure (a design or analysis weakness) goes everywhere it matters (Abstract,
   Methods, Results, Limitations); an "expand the discussion" comment gets argued content (mechanism hypotheses,
   comparison framework, implications) in its own paragraphs or subsections, with citation placeholders. Tone down
   an overclaim in every section that states it (abstract, results, discussion, conclusion). Reconsider the
   Abstract and Conclusions last so they say no more and no less than the revised body. "We will revise" without
   a change in the text is not acceptable.
2. **Never invent results or declarations.** No conflict-of-interest, funding, consent, data-release ("will be made
   available") or approval statements unless the material states them: use a placeholder naming what the authors
   must declare (`build` rejects them). Never describe what "the literature" or "previous studies" show beyond the
   material; name the needed literature with a citation placeholder instead (`build` warns). New experiments, analyses, data, confidence intervals, counts, p-values and
   references that are not in the material must not appear as done. Where the text needs such a value, write an
   explicit placeholder `[AUTHOR TO PROVIDE: ...]` (中文稿 `[作者补充：……]`) naming the missing fact only, or rephrase
   the claim as a limitation / planned analysis. Procedural facts are data too: ethics approval or submission,
   deposits, tests "performed", permissions — if the material does not state them, write a placeholder, never
   "approval was obtained" / "已提交伦理审查" / "并进行了检验". Do not invent reference entries: name the needed
   literature generically with a citation placeholder.
3. **Every new sentence has a source.** A sentence you add must (a) restate something the baseline or the
   comments state, (b) be a hedged hypothesis ("may", "one possible explanation") with a citation placeholder, or
   (c) be a placeholder. No new context facts (local records, how a quantity "was calculated", that data "will be
   deposited", that a design "is conservative").
4. **Manuscript text stays manuscript text.** No revision commentary inside the paper ("as the reviewer asked",
   "revised in response to R1", "pending in this version", "本次修改", change markers, notes to the
   editor); that belongs in the letter (`build` rejects these phrases). A missing value is a bare placeholder. The only
   exception is the version line (rule 9).
5. **Keep every baseline number, unit and term** unless a comment asks to change it; never overwrite a reported
   measurement with your recomputed value (reported results may come from per-sample data you do not have). If a
   comment disputes arithmetic, compute it with `python3 -c` and explain the check in the response, adding at
   most a clarifying sentence in the text.
6. **"Throughout" must be true.** Notation, unit or wording fixes the reviewer wants everywhere are made in every
   occurrence; `build` rejects a "throughout" claim or a "use X instead of Y" request while Y still occurs. Remove
   every remaining instance of a wording a reviewer objected to (all causal verbs, not only the sentence quoted).
   Keep each stance consistent: after rebutting a comment, no other section may restate its premise as plausible.
   Supplementary tables/figures that do not exist in the material are never cited as present ("see Table S1").
7. **Conflicting comments** (one reviewer wants shorter, another wants more): substance first. Cut the redundant
   or generic sentences the first reviewer objected to, add the second reviewer's content, and report the measured
   section lengths honestly in both answers (`build` prints `LENGTHS (baseline -> revised)` and rejects a response
   claiming shortening of a section that grew). Never claim a cut you did not make; name both requests and your
   compromise for the editor (`conflict_with`, `compromise`, `confirm` in the plan).
8. **Section order and numbering.** New sections go where they belong (Limitations before Conclusions); renumber
   later sections; `build` rejects out-of-order numbering.
9. **Version line.** If the baseline states a version (e.g. "Draft 3"), update it to the revised
   version (e.g. "Draft 4, revised") so letter and manuscript name the same version.

## Step 5: answers and plan, one reviewer at a time

**5a. `responses_R1.md`** (editor: `responses_E1.md`): one section per comment id, exactly `### R1.2`, holding
the answer you would send: agree or explain, answer every demand by letter ((a), (b) ...), give the substance
(the reasoning, the numbers from the baseline, the computed check, why something cannot be done in this revision
and what you did instead), and say in words what you changed (no line numbers; the kit appends verified
locations). Typically 80-200 words per comment, longer for major comments; ~80 words when there are more than
~15 comments. You are the authors: never "we ask the authors" or "the authors should" (say what is still to be supplied). If a
comment's premise is wrong (it quotes wording, a value or an item the baseline does not contain), the decision is
`clarify`: say plainly that it does not occur, make no edit claim (`build` warns on `accept` there). Thank once, then substance; no "obviously", "the reviewer misunderstood", no grovelling, no promises
beyond this revision. Never name the kit, scripts or files in the letter (it goes to the editor). Every "we deleted /
changed / added X" must be true of revised.md: if you kept a reworded version of a sentence, say so.

**5b. `plan_R1.json`**: a JSON list, one entry per comment id printed by `show comments`, holding only decisions,
change quotes and evidence (no prose; the answer comes from the .md):
```json
[{"id": "R1.2", "type": "method|data|analysis|writing|format|citation|ethics|scope|editorial",
  "severity": "major|minor", "decision": "accept|partial|decline|clarify",
  "tone": "accept|clarify|polite-rebuttal|appeal",
  "subrequests": [{"id": "R1.2a", "text": "short paraphrase of the demand", "decision": "accept", "action": "what was done"},
                  {"id": "R1.2b", "text": "...", "decision": "decline", "action": "why not and the substitute"}],
  "changes": ["a short phrase copied exactly from each place in revised.md that implements this comment",
              "for a pure deletion: a phrase of the removed baseline text"],
  "no_edit_reason": "only when an accepted/partial item needs no manuscript change",
  "basis": "where in the baseline the answer rests (quoted phrase)",
  "evidence": {"need": "new experiment|new data|reanalysis|reference|none", "status": "in-baseline|not-available|author-to-provide",
               "note": "source in the material, or why it cannot be done here and the substitute", "author_action": "..."},
  "conflict_with": "R2.1 (only when two comments pull in opposite directions; set it on both entries)",
  "compromise": "one sentence for the editor: what each reviewer asked, what you did, what the editor should decide",
  "prior_commitment": "only if the comment cites an earlier-round promise: the promise text",
  "prior_status": "present / missing / partly present in the baseline",
  "confirm": "what a human must confirm, if anything"}]
```

- **`changes` is how the letter finds your edits.** Give one quote (5-15 words, or 8-25 Chinese characters,
  copied exactly from revised.md, no ellipsis) per changed paragraph or new section that answers the comment. A
  paragraph quoted by two comments is listed under both. `build` reports changes no comment claims (they go under
  "General and editorial changes"; quote them from the comment that asked) and quotes it cannot find (ERROR).
- **Answer every demand.** One comment often hides 2-4 demands ("report X, test Y and discuss Z"; "请补充……并说明……").
  The parser's sub-ids are a floor: whenever a comment has more than one demand, list each one in `subrequests`
  with its own decision. Editor comments get entries too.
- **Decision label = what was really done.** If the reviewer's own request (new analysis, CIs, data) is met only
  by a placeholder, the decision is `partial`, not `accept`.
- **Decline or clarify politely, with reasons from the baseline.** If a comment is factually wrong (asks to
  "correct" something already correct, cites a table/section that does not exist, misreads a number), say so
  courteously, quote the baseline in `basis`, add a clarifying sentence to the text where that prevents the
  misreading, and add a `confirm` item. Appeal tone only for requests outside the paper's scope, still offering the
  substitute. A comment about an item absent from the provided baseline (a supplementary table, an earlier
  response) is `clarify`, not `decline`: say plainly that it is not in this version, make no invented edit, and add
  a `confirm` item.
- **Earlier-round promises** (round 2+): when a comment says a promised change is missing, check the baseline,
  make the change now, and set `prior_commitment` / `prior_status`; the kit builds the commitment ledger. `prior_status: "present"`
  needs a `basis` quote from the baseline; otherwise say so and make the change now. Contract
  keys that `init` lists as "WITHOUT A KIT DEFAULT" go in `/app/work/rr/extra.json` before build.

## Step 6: build output

`build` prints `ERROR` (must fix) and `WARN` (read; fix if real) lines, then writes to `/app/output`:
`revised_manuscript.md` (+ `.docx`), `revised_manuscript_tracked.docx` (real Word revisions, accept/reject per
change, one comment per edited paragraph naming the reviewer comment; accept-all is checked to equal the revised
text), `response_letter.md` (+ `.docx`, each change with section, revised line numbers, baseline line and a
verbatim anchor), `revised_manuscript_tracked.md/.html` (`[-old-]{+new+}` with edit ids), `manuscript.diff`, `evidence_checklist.md`, `revision_ledger.json`, and `result.json` (all `output_contract`
keys + `case_id`, plus response_letter, revision_locations, evidence_checklist, status, uncertainty, verification).
To fix errors, correct revised.md with the `edit` tool, or the plan file, or write `plan_fix.json` with corrected
entries (same `id` replaces the earlier entry). To override a contract field with your own content write `/app/work/rr/extra.json` (`{"key": value}`).
`build` prints `kit errors=N`: get it to 0. result.json `status` is computed, do not edit it: `partial` while a comment
is unanswered or a check fails, `completed_with_open_items` when everything is delivered but author evidence, absent
material, placeholders, confirmations or editor decisions remain (listed in `status_detail.open_items`), `complete` only when nothing is open.
result.json holds the letter and the revised manuscript in full (`deliverable`), short tables and pointers to the full
files (facts_table.json, evidence_map.json, change_log.json); `build` keeps it under 60 KB. When build prints `DONE`, run `render` once, then stop and reply with a 3-line summary.

## Exceptions

- No manuscript text found: build still writes the letter and checklist; status stays partial; say so.
- Comment refers to material that is not in the baseline (supplementary tables, figures, previous rounds): answer
  that it is not in the provided version, make no invented edit, add a `confirm` item.
- Manuscript version in the comments differs from the baseline: revise the specified baseline only and note the
  mismatch in `limitations`.
- Comment needs data or permissions you do not have: `evidence.status: not-available`, explain, substitute.

## Files

- `scripts/rr_kit.py`: the kit (init / show / build / check). Python 3.8+, stdlib only; pandoc or python-docx
  used for .docx when present, else skipped with a note.
- `docs/METHOD.md`: comment taxonomy, decision and tone rules, location scheme, checks, and their rationale.
- `examples/minimal/`: a tiny synthetic input, revised.md, plan and the resulting letter excerpt (EXAMPLE ONLY).
- `resources/comment_taxonomy.md`: comment types, severity, decisions, tone ladder with invented example
  phrasings, conflict handling, evidence statuses (reusable outside the kit).
- `templates/response_letter_template.md`: the letter skeleton the kit renders, for manual use.
- `resources/review_checklist.md`: 15 self-review questions, each mapped to the build check that answers it.
- `docs/EVIDENCE.md`: what the checks and the self-test verify, and their limits.
- `README.md`: usage, inputs, outputs, dependencies, limits (for human users).
- `tests/selftest.sh`: runs the kit on the example; prints `SELFTEST PASS` when status, locations and the tracked
  DOCX round-trip all check out.
