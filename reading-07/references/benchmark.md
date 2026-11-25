# Validation, trap set and reuse

## Validation and limits

- The verdict workflow was tried on open-access papers given as paragraph JSON, as a multi-page PDF, and as two sources
  of which one was an abstract only, with claims written and labelled by the author of this skill.
- Deterministic parts (quote location, sentence and page numbers, verdict gates, aggregation) can be re-run on any
  verdict file with `finalize.py`; the synthetic sets in `examples/` are the reproducible check.
- Limits: the labels come from one annotator, and a verdict is the agent's judgement under fixed rules. Accuracy on
  other papers is not implied; use the trap set and your own labelled claims to measure it.

## Trap set (reusable, synthetic)

`examples/trapset/` is an invented two-source case with 8 claims, each built around one failure type: true
positive, number swap (within-arm change vs between-arm difference), significance flip, causal/certainty upgrade,
excluded-population extrapolation, secondary citation attributed to the study, cross-source conflict, compound
claim with a contradicted part. `gold.json` holds the verdicts and the trap type.

```bash
export EV_INPUT=/skills/weekly-skill/examples/trapset/input EV_WORK=/tmp/trap/work EV_OUTPUT=/tmp/trap/out
python3 /skills/weekly-skill/scripts/ingest.py
# ... verify the claims with the normal steps, then:
python3 /skills/weekly-skill/scripts/score_run.py /tmp/trap/out/result.json /skills/weekly-skill/examples/trapset/gold.json
```
`score_run.py` reports verdict accuracy, false support (topic-related judged supported) and missed support.
To extend the set: add a paragraph to the synthetic source, a claim, and its gold verdict + trap type.

## Annotation and scoring sheet

Per claim: gold verdict, gold minimal evidence ids, trap type; arbitration rule = "would this quote alone force a
reader to accept the sub-judgement?". Metrics: exact verdict, false support, missed support, evidence id hit,
quote located (finalize.py `quote_check`), human re-check items (`result.review_effort`).
