# Review checklist for a set of paper notes (human or second agent, ~10 minutes)

Machine checks already done by `notes_finalize.py` (see `checks.json`): anchors exist, quotes verbatim in the
anchored paragraph, numbers present in the anchored paragraphs, card fields covered, every section noted in order.
What is left for a reviewer:

## Alignment (对得上)
- [ ] Section notes follow the paper's own order; no Results content filed under Discussion or vice versa.
- [ ] If `section_map.csv` says `inferred` or `agent_outline`: boundaries match where the text changes topic.
- [ ] Each section's `purpose` states its job in the argument, not a restatement of its title.

## Retention (留得住)
- [ ] Research question matches the stated aim (not a broader paraphrase).
- [ ] Every key finding names its group, unit, time point and statistic; its `condition` is the real premise.
- [ ] Inclusion/exclusion criteria, setting, dose/intensity, dataset split or model assumptions appear in `conditions`.
- [ ] Limitations stated by the authors are all present; `[inferred]` ones are labelled and justified by anchors.

## Traceability (找得回)
- [ ] Spot-check 5 claims in `evidence_map.csv`: open `source_units.json` at the `source_id`; the quote supports
      the statement (not just shares a number).
- [ ] Conflicts between abstract, text and tables are listed with both values and both anchors.
- [ ] "Not reported" items list the paragraphs that were checked.

## Reuse (用得上)
- [ ] Knowledge points: one entry per concept, abbreviations merged as aliases, definitions from the paper.
- [ ] `paper_card_row.csv` columns are filled so the row can be stacked with other papers.
- [ ] Status in `result.json` is honest (`partial` names what is missing).
