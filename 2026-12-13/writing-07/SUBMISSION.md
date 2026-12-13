# Tracking editing authority across manuscript requests

## Good task

A co-author may request a literal quotation, a faithful translation and a revision of one sentence in successive turns. A correct edit applied to yesterday’s draft is still a wrong deliverable. This Skill records the requested operation, source version and permitted span for each part of the conversation.

## Good work

Start from SKILL.md and run turnkit.py plan on the case manifest. Select the relevant source and paragraph, record any locked wording, and route each request to quotation, translation, judgment, drafting, revision or clarification. Use the paragraph and sentence views to bind the delivered content to its source. The record and finish commands assemble the turn-level artifacts and final response. When a referenced draft cannot be identified, the workflow asks a focused version question.

## Good effect

Across three development runs of the final published package the output-quality scores averaged 99.0/100 and every final answer retained its turn record. The harness exposed the full request sequence in one session. Its behavior with a genuinely unavailable future turn remains unmeasured. The December platform replay scored 69.67/100. [Platform record](https://play.bohrium.com/api/attempts/146384)

A separate two-turn exercise exposed an editorial risk in the published planner. It showed a later revised attachment and its quotation request before the first answer. The revised planner reveals a single pending request, then opens the next one after the earlier response has been saved. Its native paragraph operation changed the permitted first sentence and preserved all remaining text including the original line break. A deleted duplicate sentence was detected, as were two changed numerical relationships: a signed estimate and a probability inequality. The compound response left evidence for both source files. These operations were exercised on original materials in the ordinary command-line workflow; they leave the semantic judgment to the model.
