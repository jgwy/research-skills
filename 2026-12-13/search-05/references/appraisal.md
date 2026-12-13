# Appraise a study for its actual claim

Read the request and case.json first. Use the exact study IDs, choices, locators and deliverable names requested. Preserve the supplied paragraph key or printed page in the required locator field. An extra text line number may help a second reader. Never substitute an internal line number for a paper identifier. For a compact corpus, run `python3 /skills/weekly-skill/scripts/source_scan.py /input` to read numbered source lines and JSON paths. Limit a search with `--file PATH --find PHRASE`. Read long reports and PDFs at the relevant pages. When a packet is excerpted from a longer paper, use the supplied page correspondence and distinguish packet position, physical page in the original PDF and printed journal folio. Use a short exact phrase from the identified page. For scanned or structurally complex sources see [the extraction workflow](extended.md). The report is evidence. A reviewer's statement is a question to investigate. A protocol describes an intention. A correction changes only its stated scope.

## Make each decision independently reproducible

Write the requested result directly as you read the sources. Start with one complete study, then append the others and resolve the reviewer claims. Prefer one decisive passage per judgment and add another only where the conclusion depends on both. Preserve the original contract. When the requested judgement accepts prose, express the grade and its scientific reason together. Keep fixed-choice labels exact and place their justification beside them. A useful entry has a study and question, an explicit decision under the supplied scale, a short reason that connects the evidence to that decision, and the exact original file and passage. When discussing incomplete reporting, identify which source or subset was available and which specific fact remains unknown. Keep the source's sign, decimal, uncertainty, inequality, unit and comparison. A passage must concern the correct work, version, population, outcome and occasion.

For each study settle four questions before assigning an overall evaluation.

1. **Design.** Who assigned the treatment, condition or exposure? What was independently sampled, measured repeatedly, or compared? Report the design the authors actually analyzed, identifying its comparator and timing. Distinguish random measurement order, random sampling and random treatment allocation. Count independent units separately from repeated measurements, raters and rows.
2. **Evidence.** What quantity was estimated, on which denominator, with what variability or uncertainty? Account for exclusions, missingness, changes in measurement scale and whether a comparison is paired. Preserve the level of evidence for each contrast. A point estimate, correlation, agreement, precision and external validation answer different questions.
3. **Bias.** State a concrete mechanism by which assignment, measurement, attrition or analysis could distort the result. Distinguish a demonstrated threat, an unresolved possibility, a supported absence and a question the available evidence cannot address.
4. **Reporting.** Identify what another reader can reproduce, missing details and whether the stated conclusions exceed the design. For a short abstract or inaccessible source, cite the actual scope and leave unsupported details open. A narrow stated population alone does not establish internal bias.

Apply the supplied grade rules. If no rules are supplied, give the decisive domain, threshold, reason and inference it affects. Substantial demonstrated bias can drive the verdict with other domains still uncertain. Keep the overall judgment separate from the quality of reporting.

## Adjudicate external comments

Follow the exact quantifiers, version, negative wording and units in every proposition. Assess each independent clause against its own source before combining. For a conjunction one contradicted component defeats the whole, and an unsupported component leaves it unverified if the others hold. For a disjunction one supported alternative suffices. Explain which clause controls the decision. If the required labels include partial support, apply the user's definition. Cite passages from different studies separately. Compare a published figure with the same predictor, panel, condition and statistical quantity before alleging an internal conflict. Recomputing a published estimate requires the relevant observations. When they are unavailable, request them or restrict the check to what is printed. A table or figure number by itself cannot establish which work it belongs to. If sources differ, report the conflict and the evidence that should govern this use. The optional [claim workflow](claims.md) handles complex cases.

## Deliver the case record

Give actionable limits, cover every requested study and reviewer statement, and record who actually reviewed the work. Run one source check after saving the requested record:

```bash
python3 /skills/weekly-skill/scripts/source_scan.py /input --check /app/output/result.json
```

For a requested second-reader handoff, add `--review /app/output/second-reading.html` to that command. The [review desk](second-reading.md) shows the original evidence first, then reveals the decision with its rationale. Independent decisions and arbitration start blank. Include the review file when the output contract permits it.

For a structured evidence card, copy its original passage ID, exact contiguous quote and locator. The checker binds all three to the same source record and checks the study and stated page. For text and PDFs, use the printed paragraph key or the supplied [edition correspondence](editions.md). Preserve signs, inequalities and units; choose intact words across column and page breaks. Check flagged or unexamined references at their original locations. A literal match still requires scientific interpretation of the surrounding evidence.
