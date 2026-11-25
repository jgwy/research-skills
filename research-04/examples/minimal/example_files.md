# EXAMPLE agent-written files for the toy input (placeholders, invented)

screening.json
```json
{"criteria": [{"id": "IC1", "type": "include", "text": "reports outcome Y with and without treatment X", "basis": "derived from research_question"},
              {"id": "EC-DUP", "type": "exclude", "text": "repeat of another included record", "basis": "standard rule"}],
 "decisions": [{"id": "R1", "source": "SA", "decision": "include", "criterion": "IC1", "reason": "reports Y with and without X"},
               {"id": "R2", "source": "SB", "decision": "include", "criterion": "IC1", "reason": "reports Y with and without X"},
               {"id": "R3", "source": "", "decision": "not_retrievable", "criterion": "IC1", "reason": "metadata only; no text in input"}]}
```

evidence.json
```json
[{"id": "E1", "source": "SA", "pid": "A1", "quote": "treatment X raised outcome Y by 10 units compared with the untreated control", "field": "effect", "value": "+10 units vs control (n = 3)", "answers": "SQ1", "direction": "increase", "strength": "weak"},
 {"id": "E2", "source": "SB", "pid": "B1", "quote": "Treatment X did not change outcome Y at the second example site", "field": "effect", "value": "0.5 units, not significant", "answers": "SQ1", "direction": "no_effect", "strength": "weak"}]
```

synthesis.json (excerpt)
```json
{"question": "Does placeholder treatment X change outcome Y in system Z?", "status": "partial",
 "status_reason": "two small studies; record C has no text",
 "summary": "The two example studies disagree: A reports an increase, B no change.",
 "claims": [{"id": "C1", "text": "Evidence on the effect of X on Y is contested in this corpus.", "evidence": ["E1", "E2"], "label": "fact", "strength": "contested"}],
 "conflicts": [{"id": "K1", "topic": "effect of X on Y", "sides": [{"position": "increase", "evidence": ["E1"]}, {"position": "no change", "evidence": ["E2"]}], "explanation": "different sites; conditions not reported in B", "status": "unresolved"}],
 "gaps": [{"id": "G1", "text": "No replicated runs", "kind": "evidence_gap", "basis": "A states a single run; B gives no replication", "searched": "replicat|repeated run"}]}
```

Resulting result.json (excerpt, EXAMPLE)
```json
{"claims": [{"id": "C1", "text": "Evidence on the effect of X on Y is contested in this corpus.", "evidence": ["E1", "E2"], "label": "fact", "strength": "contested"}],
 "evidence": [{"id": "E1", "source": "SA", "pid": "A1", "quote": "treatment X raised outcome Y by 10 units compared with the untreated control", "field": "effect", "value": "+10 units vs control (n = 3)", "answers": "SQ1", "direction": "increase", "strength": "weak"}],
 "omitted": [{"what": "title, DOI, parse status, theme assignment per source", "where": "sources.csv"}]}
```
