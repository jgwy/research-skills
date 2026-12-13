# Revising redundant qualifications within an authorized span

## Good task

An editor may ask for a clearer discussion while explicitly protecting interview quotations, author-approved language and an uncertainty interval. The useful deliverable is the entire revised manuscript, with each substantive edit attributable to a specific source and every protected span recoverable verbatim.

## Good work

Give SKILL.md the complete draft, study record and editing scope. The agent uses scripts/prepare.py to read the files and identify candidate wording, then records protected strings and exact edits. scripts/apply_edits.py applies disjoint replacements within the approved spans. scripts/check_revision.py flags lock violations and possible losses of numbers or qualifications. scripts/build_result.py assembles the full text, evidence and change list. The agent consults the source for each warning before delivery.

## Good effect

In six development runs across three synthetic manuscripts, two blinded reviewers gave the released workflow a mean output-quality score of 97.8/100, versus 94.7 for the unaided agent. Median run times were 101 and 92 seconds respectively. The case author also wrote the Skill, which limits generalization. The first December platform attempt has no final score. [Platform record](https://play.bohrium.com/api/attempts/146382)

A local editorial handoff provided the manuscript and a study record as role-labeled attachment objects with the same basename in separate directories. The document contained a protected multiline passage and one authorized deletion of unsupported filler. The prior preparation entry stopped while resolving the attachment object. Calling its editor directly succeeded, but the JSON writer changed the line endings inside the locked text. The revised entry preserved the two distinct sources, used the explicitly designated manuscript, and delivered the complete protected text unchanged with the edited numerical result and interval in result.text.

An additional comparison asked for an edit under a narrow mandate. All three deliveries retained the measurements, two primary sources, the negative result and the observational design limit. This task did not distinguish the updated tool from the earlier or unassisted workflow. The improvement demonstrated here is the preservation of role-qualified sources and exact locked text.
