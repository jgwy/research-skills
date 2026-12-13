---
name: study-quality-appraisal
description: "Assess study design, evidence, bias and reporting for a specific use. Resolve reviewer claims with exact source positions and preserve a portable second reading. Use for 文献研究质量评价 and methodological appraisal."
---

# Study quality for a stated use

Read case.json and the work order. Preserve the requested filenames, exact record fields, study IDs, scales and claim IDs. Start the real result as soon as you have read **one** study. Give a short decision and its decisive reason together whenever prose is allowed. Use separate labels and reasons only where required.

## Source and delivery

**Short text or JSON cards.** Use `python3 /skills/weekly-skill/scripts/source_scan.py /input` for source lines and properties. Read the original cards. Write the required result directly, with exact passage IDs. Keep an ID exactly as assigned even when the quotation is a shorter part of an item.

**Multiple PDFs or a long packet.** Use the three commands below. Address pages by one-based position in the supplied file. Original PDF and printed numbers label citations and can exceed the packet length. Read one study, then save its actual judgment before opening another. Each save immediately updates the requested result. Use the documented commands directly. Save the first study before testing quotes or exploring auxiliary tools. Preserve time for the comparison and the final handoff.

1. `python3 /skills/weekly-skill/scripts/study.py open` indexes PDF text once, records original page coordinates when supplied, and saves an honest partial inventory.
2. `python3 /skills/weekly-skill/scripts/study.py read 1` shows candidate passages with source positions. Select a source by its number or filename. Use `--find 'phrase|alternative'` for a missing point. Inspect original pages for layout, qualifiers or formulas. Avoid collecting every possible passage. Choose one decisive, short quotation for each required domain.
3. Write one short fragment of the requested JSON in the work folder. Example only, if a list called studies is required, a file containing `{"studies":[{"id":"A","decision":"insufficient","reason":"The only supplied record is a title."}]}` adds a single item. Run `python3 /skills/weekly-skill/scripts/study.py save /app/work/a.json --next 2` to publish the first item locally and immediately read source 2. Use one distinct file per source. Saving the same filename again replaces that contribution. On the last fragment, include any remaining case-specific fields and use `--finish`. The tool joins lists and nested objects while retaining the original schema. Omit `--next` on the last command. See [saved fragments](references/staging.md).

## What justifies the conclusion

- **Design.** Who selected or assigned the condition, to what unit, against which comparator, over what period? Each design assessment should stand on its own and name the comparison, independent unit, sample size, setting and timing. Separate assignment from sampling or measurement order. Identify overlapping data, duplicates, follow-ups and corrections. Count independent units, repeated observations and exclusions separately.
- **Evidence.** Identify the estimand, denominator, units, uncertainty and eligible comparisons. Preserve the sign, limit, confidence level and reference setting. Distinguish association, agreement, accuracy and generalizability. Preserve a cautious statement of association when the paper proposes a mechanism without isolating it. A projection, simulation or sensitivity estimate has a different role from an observed result.
- **Bias.** Explain a concrete mechanism and whether it was demonstrated, plausible, excluded or left open. Attribute the concern to the study that reported it. A related study can motivate a follow-up without proving the same bias here.
- **Reporting.** Distinguish missing documentation, inaccessible methods and observed failure. Relate the grade to the main inference, state the threshold and explain what remains reproducible.

Resolve each proposition and qualifier separately against the correct version. A conjunction needs both clauses, and an explicit contradiction defeats it. Silence alone leaves a clause unresolved. Compare like with like and state what additional study, observation or data would change the conclusion. Cite a shared observing program at the documented level. Claim an identical data set only when the specific observations match. Repeat essential dependence and scope limits in the recommendation. [Detailed reasoning](references/appraisal.md)

## Finish

Use the requested card key or explicitly labeled packet page in the main locator field. Preserve the printed page as well when requested. Choose intact words and preserve signs. Save result.json before checking it once with `python3 /skills/weekly-skill/scripts/source_scan.py /input --check /app/output/result.json`. Inspect actual warnings and correct the affected entry. For each named percentage, check the entire subject and denominator. Before calling information unreported, compare it to the other judgments on that same source. A mechanism found only in a different paper must be identified as an external consideration. Read-again prompts are possible leads, never automatic judgments. For a requested reader handoff add `--review /app/output/second-reading.html`. A blank review contains no human opinion. A literal match confirms location only. [Edition references](references/editions.md) · [Reader instructions](references/second-reading.md) · [Complex or scanned sources](references/extended.md).
