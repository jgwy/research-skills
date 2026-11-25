# Structural problem taxonomy and edit actions

Reusable classification used by `scripts/build.py` (CAT and ACTION fields). Each row: what the problem looks like,
how to confirm it in the text, and the edit action that fixes it. Language polishing is deliberately out of scope.

| dimension (CAT) | typical problem | confirm by | action(s) |
|---|---|---|---|
| research_question | aim/question absent or vague | no aim sentence in the introduction; question only implied | state_research_question (NEW sentence from the paper's own aim words) |
| research_question | question and method talk past each other (causal question, correlational design) | compare the aim sentence with the design/analysis sentences | align_claim, narrow_claim |
| research_question | contribution or "first" claim not backed by the work | search the body for the method/result the claim names | align_claim, delete, author_check |
| section_structure | method content in Results / results in Methods | sentence describes how data were obtained vs what was found | move (TARGET = destination id) |
| section_structure | discussion inside Results, results inside Discussion | interpretation/literature comparison inside a results subsection | move, retitle, add_section |
| section_structure | related content scattered over sections | same topic in several places | merge, move, reorder |
| section_structure | aim restated in Results/Discussion | aim sentence repeated outside the introduction | delete, condense |
| argument_chain | claim without evidence | no result/citation backs the sentence | add_evidence_pointer, narrow_claim, delete |
| argument_chain | numbers inconsistent between abstract, results, conclusion | same quantity, different values | author_check (never guess the right value) |
| argument_chain | circular or leaping argument | conclusion restates the premise; missing intermediate result | add_content (author), narrow_claim |
| paragraph_flow | paragraph does two jobs | two topics, no link | split |
| paragraph_flow | abrupt jump between paragraphs | no shared concept, no connective | add_transition (NEW bridging sentence), reorder |
| redundancy | same content in two places | near-identical sentences (prepare.py lists candidates) | merge, delete, condense |
| conclusion_boundary | generalisation beyond sample/conditions | one sample group, one setting, one condition range | narrow_claim (NEW with the condition) |
| conclusion_boundary | causal wording for correlational or null results | "proves", "causes", "improves" vs design and p values | narrow_claim |
| conclusion_boundary | missing limitations | no limitation statement | add_limitation (NEW from facts already in the paper) |

Severity: major = changes what the paper may claim or breaks the question-to-conclusion chain; moderate = misplaced
or repeated block that misleads or slows the reader; minor = local transition or small repeat.

Decision support: every finding carries a verbatim quote, its location id, the evidence ids and a confidence, so
the author can accept, partly accept or reject it without re-reading the whole paper.
