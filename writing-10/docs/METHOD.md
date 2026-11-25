# Method: revision and response kit

Scope: one revision round of a manuscript against a list of reviewer/editor comments, where the manuscript text is
supplied (Markdown, text, JSON, DOCX or PDF) and the deliverables are a revised manuscript, a point-by-point
response letter, verifiable change locations and an evidence checklist. Not in scope: running new experiments,
searching literature, submitting to a journal system.

## 1. Pipeline

| step | who | what |
|---|---|---|
| init | kit | finds the manuscript and comment files (case.json `materials`, file names), segments the manuscript into units (`H` headings, `P` paragraphs, baseline line ranges), segments comments by reviewer (`R1`, `R2`, editor `E1`) and item (`R1.3`), floor-splits multi-demand comments into sub-ids (`R1.3a`), flags anomalies (cited tables/sections absent from the baseline, declared version), writes a skeleton result.json |
| draft | agent | the whole revised manuscript (`revised.md`), written from the baseline with every requested change made in place |
| plan | agent | per comment: type, severity, decision, tone, sub-request decisions, response text, `changes` quotes (verbatim phrases of revised.md that implement it), evidence need and status, conflicts, human-confirmation items |
| build | kit | aligns baseline and revised paragraphs (exact match, then token similarity >= 0.35 for edited paragraphs; the rest are insertions or deletions), attributes each changed paragraph to the comments whose quotes it contains (unclaimed ones are listed as general changes with a warning), renders revised manuscript, computes revised line ranges and verbatim anchors for every change, writes letter, tracked changes, diff, checklist, ledger and result.json, runs checks |

## 2. Comment taxonomy

type: method, data, analysis, writing, format, citation, ethics, scope, editorial. severity: major / minor.
decision: accept (done in full), partial (part done, rest explained), decline (not done, reasoned), clarify
(the comment rests on a misreading or asks a question; answer plus a clarifying edit where useful).
tone: accept, clarify, polite-rebuttal, appeal (outside scope / infeasible, with a substitute offered).

## 3. Location scheme

Each change is reported as: revised manuscript, section title, revised line range, unit id, baseline line, and
the first words of the new text, which the kit verifies to occur verbatim in `revised_manuscript.md`. Units keep
their baseline ids; inserted units get `P07+3` style ids, so a location stays meaningful in both versions.
Hand-written line numbers in responses are flagged, because they drift when earlier edits change line counts.

## 4. Deliverable formats

Markdown (source of truth, line-addressable), DOCX clean, DOCX with tracked changes (stdlib OOXML writer: word-level
`w:ins`/`w:del` runs and a Word comment per edited paragraph; build re-reads the DOCX and checks that accepting all
changes reproduces the revised Markdown), HTML/Markdown tracked views, unified diff, and PDF/PNG previews (`render`:
LibreOffice, else pandoc, else a plain-text PDF writer).

## 5. Checks (build)

ERROR: comment or parser sub-request without a decision; empty or thank-you-only response; accept/partial with no
applied edit and no reason; edit whose `find` text is absent or ambiguous; invalid JSON; new manuscript or response
text claiming new experiments/analyses that the material does not contain; location anchor not found.
ERROR also: a response claiming to shorten a section that the measured section length shows grew; numbered
sections out of order; `decline` on a comment about an item absent from the baseline (that is a clarification).
ERROR also: supplementary items cited as present when the material has none; a "throughout" claim or a
"use X instead of Y" request while X/Y wording still occurs.
WARN also: new text restating the figures of a comment you rebutted (possible concession).
Every command prints a CLOCK line (speed up at 450 s, build now at 600 s, finish at 720 s); unanswered comments
are listed as pending in the letter so a timeout still yields a complete, honest draft.
WARN: numbers in new text that occur nowhere in the material (possible fabrication); baseline numbers that vanished
without an edit that names them; dismissive tone markers; hand-written line/page numbers; plan ids the parser did
not produce; relocated edits.

## 6. Why these choices

- Locations computed from the revised text make "the letter says changed, the manuscript is unchanged" and
  "line 41 points to the wrong paragraph" impossible by construction.
- Placeholders (`[AUTHOR TO PROVIDE: ...]`) keep the manuscript honest when a reviewer asks for data that does not
  exist yet, and the evidence checklist turns those gaps into an author to-do list.
- One plan file per reviewer keeps each step small, so long comment lists stay manageable.
- The author writes the revised manuscript as prose (2.0.0): drafting freely and letting the
  kit diff, attribute and verify keeps the text whole and the locations verifiable. Plan `edits` (find/replace ops)
  remain supported when no revised.md exists.

## 7. Limits

Comment parsing is heuristic (numbered items, `R1.2`, `Comment 3`, `1.`, `（1）`, `①`); the agent can add ids and
cover mis-split ones with `covers`. Overclaim and tone detection are keyword based (English and Chinese). The kit
does not judge whether a scientific answer is right; that stays with the author. Status/procedure overclaims
("approval was obtained", "已提交伦理审查", "并进行了检验") are blocked unless the baseline itself says so.

Maintenance: kit version is printed by every command (`rr_kit 2.2.1`). Python 3.8+, stdlib only; optional
pandoc / python-docx for .docx.
