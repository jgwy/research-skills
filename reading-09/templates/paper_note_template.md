# Reusable paper note template (same layout as the generated notes.md)

Hand-written and generated notes share this layout, so they can be stacked, searched and compared. Every line that
states a fact ends with an anchor `[<unit id> | <section> | p.<page>]` and, where it matters, a verbatim quote.
Anything that is the note-taker's inference is marked `[inferred]`.

```
# Structured reading notes: <title>
case_id | status (answered|partial|insufficient_evidence|input_error) | authors | year | venue | doi | study_type | field

## Summary                      3-5 sentences: question, approach, main result + its condition, main limitation
## Paper card                   field | note | anchor | verbatim evidence | condition
   research_question            what is asked / hypothesised
   background_gap               the gap the authors claim
   data                         sample/dataset/materials, n, period, setting
   methods                      design, measurements, models, statistics
   conditions                   premises: inclusion/exclusion, setting, dose, temperature, split, assumptions
   key_findings                 values with group, unit, p/CI, time point
   conclusions                  what the authors conclude + under which condition
   limitations                  stated by authors; [inferred] ones labelled
   future_work                  stated next steps
   (domain fields)              population, intervention, comparator, outcomes, model, dataset_split, metrics ...
## Section notes                one block per section of the paper, in the paper's order:
   ### S03 <title> [role] (<first id>..<last id>, p.<pages>)
   - Purpose: the section's job in the argument
   - Summary: 1-2 sentences
   - point [anchor] - "verbatim quote"
   - Leads to next: hand-over to the next section
## Knowledge points             id | term | type | definition | aliases | anchors   (one entry per concept)
## Not reported, conflicts and review items
```

Knowledge point types: concept, variable (with unit), method, metric, dataset, material, result, abbreviation.
Machine-checked vs human-checked fields: docs/USAGE.md. Review steps: templates/review_checklist.md.
