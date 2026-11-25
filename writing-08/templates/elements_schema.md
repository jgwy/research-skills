# work/elements.json schema (the element ledger)

One JSON object. Every `src` is a list of locators exactly as the digest prints them: a paragraph id (`C01-P012`),
a file line (`settings.yaml:L9`), a table row (`data.csv:R3`), or `"author"` for something only the author can
supply. Keep strings short (no prose paragraphs here; the prose goes in the sections). `me_ledger.py` checks every
locator exists and every number in `value` appears in the cited source.

```json
{
  "steps": [
    {"id": "S1", "name": "Assign skeins to baths", "input": "60 washed skeins",
     "action": "random assignment from a printed list",
     "output": "2 groups of 30", "check": "group sizes counted before dyeing", "src": ["C01-P009"]}
  ],
  "setup": [
    {"id": "E1", "item": "software", "value": "R 4.2", "src": ["C01-P026"], "status": "sourced"},
    {"id": "E2", "item": "instrument", "value": "", "src": ["notes.md:L6"], "status": "author-confirm",
     "note": "notes name a device but flag it as a guess"}
  ],
  "parameters": [
    {"id": "P1", "name": "bath volume", "value": "750", "unit": "mL", "applies_to": "stage 1 mordanting",
     "src": ["settings.yaml:L7", "session.txt:L3"], "status": "sourced"},
    {"id": "P2", "name": "stirring rate", "value": "90 (settings) vs 110 (session)", "unit": "rpm",
     "applies_to": "stage 2 dyeing", "src": ["settings.yaml:L11", "session.txt:L8"], "status": "conflict"}
  ],
  "datasets": [
    {"id": "D1", "name": "...", "version": "", "size": "...", "split": "...", "preprocessing": "...",
     "use": "fitting / selection / test", "src": ["C01-P021"]}
  ],
  "controls": [
    {"id": "C1", "baseline": "undyed reference", "version": "", "same_budget": "yes/no/unknown",
     "metric": "colour difference", "statistics": "mean and SD over 5 skeins", "src": ["C01-P052"]}
  ],
  "reproducibility": [
    {"id": "R1", "item": "code", "value": "https://...", "src": ["notes.md:L9"], "status": "sourced"},
    {"id": "R2", "item": "dye lot number", "value": "", "src": ["author"], "status": "missing"}
  ],
  "limitations": [
    {"id": "L1", "scenario": "concrete failure scenario (what breaks, when)", "scope": "where results do / do not apply",
     "src": ["C01-P060"]}
  ],
  "questions": [
    {"id": "Q1", "topic": "stirring rate stage 2", "question": "Settings say 90 rpm, session log says 110 rpm: which value produced the reported results?",
     "why": "conflict", "src": ["settings.yaml:L11", "session.txt:L8"]}
  ],
  "changes": [
    {"target": "draft sentence or item", "before": "每周浇水3次", "after": "每周浇水2次",
     "reason": "draft contradicts C01-P004", "src": ["C01-P004"]}
  ]
}
```

**Short form for parameters** (use it when `elements_draft.json` already lists many config/log rows): instead of
retyping them, write `"parameters": "draft"` plus `"parameters_drop": ["P4", "P9"]` (rows that are not parameters
or are duplicates), `"parameters_patch": {"P6": {"name": "bath volume", "applies_to": "stage 1 mordanting"},
"P20": {"value": "90 (settings) vs 110 (session)", "src": ["settings.yaml:L11", "session.txt:L8"],
"status": "conflict"}}` and `"parameters_add": [{...new rows from the paper or notes...}]`. me_ledger.py merges them.

Status values: `sourced` (value read from the cited source), `conflict` (sources disagree: give both values),
`author-confirm` (hint only, not reliable), `missing` (no source at all; value must stay empty), `derived`
(computed from sourced values: put the formula in `note`). Never put a number in `value` that is not in the cited
source; a missing value is an empty string plus a question.

Minimums for a complete chapter: >= 4 steps (each with input, action, output, check), every parameter the
materials give (merge the pre-filled `elements_draft.json` rows, drop duplicates, fill `applies_to`), every dataset
or sample set with its split and use, every comparison condition, >= 5 reproducibility items, >= 3 limitations that
each name a concrete failure scenario, and one question per conflict / missing item.
