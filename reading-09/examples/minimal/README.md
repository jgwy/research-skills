# Minimal example (synthetic; illustrative only, not a formal case result)

`make_example.py` invents a six-paragraph "paper" (a pot trial that does not exist), runs the full pipeline and
writes example notes the way an agent would:

```bash
python3 examples/minimal/make_example.py /tmp/notes-example
# -> status=answered ... items=9 verified=9 ... DONE
ls /tmp/notes-example/output
# checks.json evidence_map.csv knowledge_points.csv notes.json notes.md paper_card_row.csv result.json section_map.csv
```

Input shape used (any similar JSON works; see docs/USAGE.md):

```json
{"paragraphs": [{"paragraph_id": "EX-P001", "section": "Abstract", "text": "SYNTHETIC EXAMPLE. We asked ..."}]}
```

One note item as the agent writes it (in `/app/work/notes_card.json`):

```json
{"text": "Water loss 41.5 g (ML) vs 50.8 g (bare), p = 0.03", "ids": ["EX-P005"],
 "quote": "Mean water loss was 41.5 g with ML and 50.8 g without ML", "condition": "25 °C, 10 days"}
```

and the same item after `notes_finalize.py` (in `result.json.claims`):

```json
{"claim_id": "C005", "kind": "key_findings", "statement": "Water loss 41.5 g (ML) vs 50.8 g (bare), p = 0.03",
 "evidence": "Mean water loss was 41.5 g with ML and 50.8 g without ML", "source_id": "EX-P005",
 "location": "EX-P005 | S04 Results", "condition": "25 °C, 10 days", "verified": true, "checks": ["exact"]}
```

Try breaking it: change `41.5` to `41.7` in the note and re-run finalize; it prints
`FAILED key_findings: ... number_not_in_anchor:41.7 (not found anywhere in the material)` and the status drops to
`partial`.
