---
name: research-trends-with-coverage-reconciliation
description: "Describe emerging themes and changes over time from a research corpus. Distinguish availability, revisions, new observation cohorts, denominator shifts and changes within a retained report panel."
---

# Trend and frontier analysis

Read the actual time basis, corpus inclusion rule, requested windows, themes, scientific question and artifact contract. In a compact set of sources, work directly from the source records and passages, with a single script for counting if useful. Use [the full workflow](full-workflow.md) when you need PDF/Office extraction, search logging, year/theme matrices or alternative date-basis tables; it is optional for a small packet.

Build a dated timeline with four identifiers where available: raw database record, work across publication versions, dated release, and actual independently observed cohort or window. Preserve the first public date as distinct from revision and indexing dates. A revised text is visible only from its release date. Anchor a method or outcome to the edition where it was actually documented. A reprocessed public dataset can add a report without adding a new population. Keep unknown identities and missing dates visible.

For a structured revision history, run the optional one-call reconciler:

    python3 -B /skills/weekly-skill/scripts/cohorts.py /input --out /app/work/observations

Use --cutoffs YYYY-MM-DD ... to pass dates supplied in prose. The script reads local record tables, producing cohort-ledger.json, cohort-crosswalk.csv and cohort-report.md. Recognized fields include record_id, work_id/DOI/arxiv_id, dated release, cohort_id/cohort_ids, themes, metric/count/selection_rule, locator and explicitly superseded work. To add a small source-derived mapping from prose, pass --crosswalk FILE with a records array. Each manual row needs record_id, source_path, locator, the exact local quote and only fields that the passage supports.

For each window show counts **and denominators**, the unit counted, and sensitivity to the reporting/observation date. Separate new and removed publications, within-work revision, new and lost cohort coverage, and category changes in reports present at both cutoffs. Give the common-panel numerator/denominator beside the full-corpus ratio. Distinguish a new topic entering the sample from a shift among retained reports. An unclassified revision is an evidence gap and should not establish a scientific decline. An unchanged cohort with a revised count and a changed threshold supplies a change in the catalog, not a change in the underlying physical or population rate. Overlapping themes need not sum to 100%.

Organize the final answer into defensible stages or developments. Ground each representative work, trend, turning point and unresolved gap in an exact source passage, date and definition. Include alternative explanations, effect on the conclusion and what would settle it. Write the exact requested output filenames under /app/output and preserve the case ID, limitations, source map and every required result.json field.
