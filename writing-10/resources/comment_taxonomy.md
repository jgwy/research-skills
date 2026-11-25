# Comment taxonomy for revision rounds (reusable)

Use it to decompose a reviewer or editor comment, pick a decision and a tone, and choose the manuscript action.
All example phrasings are invented for illustration; they belong to no real paper or review.

## 1. Comment types

| type | what the reviewer questions | typical demands | usual manuscript action |
|---|---|---|---|
| method | design, sampling, model specification, controls | justify, add a control, change a model | clarify the method text; add the justification; if a new run is needed: placeholder + limitation |
| data | missing values, intervals, raw data, availability | report CIs, provide raw data, deposit data | report what the baseline already has; placeholders for the rest; data availability statement |
| analysis | statistics, arithmetic, robustness, sensitivity | recompute, add sensitivity analysis, test a difference | recompute what the reported numbers allow (show the formula); otherwise placeholder + limitation |
| interpretation | causal language, overreach, speculation | tone down, present as hypothesis | rewrite every occurrence; hedge; add limitation |
| scope | generalisation, policy claims, novelty | narrow the claim, compare with prior work | narrow the wording; comparison framework with citation placeholders |
| writing | clarity, structure, length, redundancy | shorten, reorganise, define terms | edit the text itself; report measured length change |
| format | notation, units, labels, numbering | use X instead of Y everywhere | replace every occurrence (`replace_all`) |
| citation | missing or wrong references | cite prior work | citation placeholder; never invent a reference |
| ethics | approval, consent, conflicts, data protection | state approval or waiver | ethics statement with placeholders for body and number |
| editorial | process requests from the editor | point-by-point letter, mark changes | the letter itself, tracked changes, version line |

## 2. Severity

- **major**: changes a conclusion, a method or the evidence base; must be answered with substance.
- **minor**: wording, notation, formatting; must still be done everywhere it applies.

## 3. Decisions

| decision | use when | must contain |
|---|---|---|
| accept | the request is done in full | the change, where it is, why it answers the request |
| partial | part is done, part cannot be done in this revision | what was done, what was not, why, the substitute |
| clarify | the comment rests on a misreading, refers to something absent, or asks a question | the clarification with a quote or computation from the manuscript; a clarifying edit if it prevents the misreading |
| decline | the request would make the paper wrong or is outside its scope | the reason, the evidence for it, an offered alternative |

A comment about an item that is not in the provided version (a supplementary table, a figure, an earlier
response) is a **clarify**, not a decline: say it is not in this version and ask the authors to confirm.

## 4. Tone ladder

| tone | when | invented example phrasing |
|---|---|---|
| accept | the reviewer is right | "We agree that results from one production batch cannot show reproducibility; we now describe the result as observed for that batch." |
| clarify | misreading or ambiguity | "The two sample sizes refer to different stages: the first counts recruited participants, the second those with complete follow-up. We rewrote the sentence to make this explicit." |
| polite rebuttal | the comment's premise is wrong | "The reported total (126) equals the sum of the three subgroups in the table (40 + 43 + 43); we therefore kept the value and added the subgroup counts to the text." |
| appeal | the request is outside what this revision can do | "Building a second prototype is not possible within this revision; we added this as a limitation and narrowed the conclusion to the prototype tested." |

Never: "obviously", "the reviewer misunderstood", "as any expert knows"; never promise results that do not exist.

## 5. Conflicting comments

When two comments pull in opposite directions (shorten vs expand; add a section vs add nothing), make one
reconciled edit, show it under both comments, report measured lengths, and refer the final call to the editor.

## 6. Evidence statuses (for the evidence checklist)

| status | meaning |
|---|---|
| in-baseline | the answer rests on text or numbers already in the manuscript |
| author-to-provide | the authors hold it (approval number, raw data, a citation); placeholder in the text |
| not-available | it requires new work (experiment, data collection, re-analysis) that this revision cannot do |
