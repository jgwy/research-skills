# Method, versioning and limits

## Why this exists
A reading benchmark fails in three common ways: an item cannot be judged (the reference answer is vague, the rule is
prose, two graders disagree), a score cannot be traced (no raw output, no card version), and a fix silently changes
old scores. The kit makes each item a card with machine-checkable key facts, proves with scripted probe answers that
the 0/1/2 rule separates right from wrong, and versions every card by hash.

## Pipeline
1. `bk_prepare.py`: inventory (sha256 of every input), schema-agnostic paragraph index, workorder detection
   (structured list with item-like keys, else numbered prose), dangling-id check, draft result.json.
2. The agent writes the cards from verbatim source text (`bk_show.py`).
3. `bk_build.py`: lint (ids, verbatim quotes, facts in reference and in evidence), version snapshot, synthetic
   checker, one real scored run (extractive baseline), outputs, result.json, status.
4. Review: the agent scores each baseline answer by the card rule while the auto scores are hidden (the build
   prints only the answers until the review is merged)
   (`/app/work/review.json`); the rebuild merges it, reports auto-vs-review agreement and logs every disagreement as
   a scorer dispute (failure library + uncertainties) for the next version.

## Real run and auto-vs-review agreement ("自动得分与人工结论对得上")
Scripted probes show the rule is self-consistent; they do not show it behaves on output nobody scripted. The
extractive baseline is a deterministic retrieve-and-quote answerer: for each item it returns the two sentences or
table rows of the item's input material that share the most words with the question, with their ids. It never sees
the reference, key facts or evidence. Its answers are typical real failures (context instead of the value, a nearby
number on a not-reported item, values without the verdict) and some full answers; they are kept as raw outputs,
scored, classified by failure type and re-scored identically on a second pass. The review column compares each auto
score with a reviewer's 0/1/2 on the same answer; the reviewer here is the drafting agent on a second pass (not an
independent human), which is stated in the output. Any agent's answers can be scored the same way with bk_score.py.

## Judgeable ("判得动")
An item is judgeable when its card is lint-clean and every probe gets the score the rule requires. Two graders who
apply bk_score.py to the same answer get the same score and the same reasons (deterministic; the checker re-scores
every probe twice in order and once in reverse order and reports whether all scores were identical).

## Traceable ("查得回")
score_sheet.csv / scores.jsonl rows carry item_id, card_sha256, itemset_version, scorer version and the raw response
file; run_config.json records budgets and settings; manifest.json hashes every output file; itemset.json records the
sha256 of the material files.

## Changeable ("改得动")
Each build compares card hashes with the last snapshot: new version v0.N+1 with added / changed / removed items.
Scores of unchanged items (same card hash, same scorer version) stay comparable and are checked to reproduce exactly;
only changed items are re-scored and marked not comparable. Checker defects and lint errors go to
failure_library.json with a fix and a proposed regression probe for the next version; the answer-failure catalogue
lists each failure type (no citation, partial, numeric error, wrong source, false refusal, fabrication, empty,
overlong, format error) with its raw example and how the rule scores it.

## Limits
- Reference answers come from one agent reading paragraph/table text, not PDF pixels; the checker validates rule
  consistency, not truth. A second reviewer should confirm references before freezing a version.
- Accept-string matching is lexical: paraphrases outside the listed variants score lower; list variants generously
  and keep the reasons column for human review of disputed scores.
- Numbers are compared with the card's tolerance; units are only checked when listed as a fact. Source text with
  lost superscripts ("1.23·104" for 1.23·10^4) is read both ways, so verbatim quotes are not scored as wrong numbers.
- The source_quote probe (the evidence quoted verbatim as an answer must get at least 1) is advisory: source
  wording can itself attach a value to another condition's phrase; such items are flagged for human scoring instead
  of blocking the build.
- The extractive baseline is a floor, not a competitor: its total says little about agents; its value is exercising
  the scorer on non-scripted text and surfacing disputes.
