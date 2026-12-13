---
name: systematic-review-with-cohort-provenance
description: "Complete a systematic review of supplied studies with two-stage screening, source-linked findings, design-specific quality appraisal, evidence-unit counts, a defensible synthesis and the requested files."
---

# Systematic review

Read the case, protocol, source inventory and relevant material together. Apply the original eligibility and evidence rules, preserving supplied identifiers. Choose one route from the actual inputs and output contract.

## Finite local review

For a small packet, go from reading the evidence to writing the answer. Record scope, search actually performed and eligibility in the review itself. Avoid separate planning documents, custom generators, restatements of the same results and unrequested validators. A local register can be screened exhaustively without an outside query. Use the literature and scientific judgment for decisions.

**One-pass export.** If the case has a CSV or TSV register, local labelled or line-addressable text, one primary evidence unit per included record, and ordinary results/evidence/uncertainty fields, use the following in one shell call. Write just the source-linked judgments in the draft. Replace the illustrative keys and repeat rows as needed.

```sh
mkdir -p /app/work
cat > /app/work/review.json <<'END'
{
  "question":"Bounded research question",
  "methods":"Scope, files searched, selection rules and evidence level",
  "register":["index.csv","id"],
  "text":"sources.md",
  "records":{
    "r":["work","unit","advance","include","criterion and concrete reason","A1,A2"]
  },
  "units":{
    "unit":["System, comparison, unit, denominator, result and uncertainty","Design-specific quality and impact on synthesis","Unreported fields in this source and their consequence","A1,A2"]
  },
  "synthesis":"Answer the question, resolve conflicting claims and cite the relevant unit IDs or passage labels",
  "uncertainty":"Material and inference limits",
  "next":"Specific missing analysis or data, and the decision it could change",
  "changes":["Describe actual revisions or the initial screening decision"]
}
END
python3 -B /skills/weekly-skill/scripts/review_rows.py /app/work/review.json
```

- Register is the file and the unique record ID column. Give every row six values in order. Use the same work ID for versions of one report. Give distinct reports different work IDs even when they reuse observations. The second value names the underlying dataset, or a dash for an unrelated exclusion. The third is the metadata decision (advance, exclude, merge, uncertain). The fourth is the final decision (include, exclude, merge, uncertain). Then give the reason and references. State which source establishes reuse, and which observations are new.
- Use one four-value entry in units for each distinct included dataset. References are comma-separated passage labels from lines starting with `A1 |` or `[A1]`, physical text lines like `L12`, or `file.md#A1`. The register line is included automatically. A dash in the last record field is sufficient for a metadata-only decision.
- This produces result.json, review.md and editable screening and evidence CSVs. It retrieves the actual passage quotes, links record lines and tallies report families and independent units. Read the short completion message, correct unresolved citations and finish. Additional case-specific fields can be included under `fields` in the draft. Use direct delivery when the case specifies a different structure or exact file list. Do not duplicate the packet in another report.

## Other review formats

For different small cases, write the required files directly with the same scientific distinctions. For multiformat document extraction, structured search interfaces or extensive two-round assessments, consult [the full workflow](full-workflow.md). Use prescribed search functions and stop conditions. For explicitly dated revision histories, selection-rule changes or partial overlap across multiple cohorts, the optional calculation below produces a source crosswalk and cutoff ledger. Use explicit metadata or reviewer decisions backed by a verbatim passage.

    python3 -B /skills/weekly-skill/scripts/cohorts.py /input --out /app/work/observations

Use `--cutoffs YYYY-MM-DD ...` for dates in the work order, or `--crosswalk FILE` for a records array with record_id, source_path, locator, quote and fields established by that passage. Common authorship or a shared archive alone cannot establish observation overlap.

## Interpretation for every route

Keep instrument, unit, population, observation window, comparator, denominator, method, null, sign, uncertainty and adjustments together for each endpoint. Distinguish measured estimates from bounds, transformed expressions of the same statistic and multiple analyses of one sample. Explain differences in design, selection or sample size before comparing statistical evidence. Significance alone cannot rank physical effects. State exactly what can be pooled and why.

Appraise design-specific strengths and risks at the level actually available. Record a missing denominator or method with the affected study and locator. A title can support provisional inclusion without establishing that each safeguard worked. Avoid assigning numerical quality grades without an applicable scale. Keep the conclusions limited to the material examined. Report access failures, genuine disagreements and unsettled decisions explicitly.
