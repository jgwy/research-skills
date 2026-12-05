# Minimal example (EXAMPLE ONLY: invented placeholder records, not a case result)

Input: `input/case.json` plus two saved responses: a Crossref work list with a published paper, its preprint and an
off-topic record, and an empty Europe PMC response.

```bash
export SK_INPUT=$PWD/input SK_WORK=/tmp/ex/work SK_OUT=/tmp/ex/out
python3 ../../scripts/sk.py prepare --input $SK_INPUT --work $SK_WORK --out $SK_OUT
cat > $SK_WORK/criteria.json <<'J'
{"facets": [{"name": "method", "terms": ["placeholder method x"], "weight": 2, "required": true},
            {"name": "material", "terms": ["material y"], "weight": 1}],
 "criteria": [{"id": "C1", "text": "applies placeholder method X", "required": true, "weight": 2},
              {"id": "C2", "text": "measures a property of material Y", "required": true, "weight": 1}]}
J
python3 ../../scripts/sk.py rank
cat > $SK_WORK/decisions.json <<'J'
{"decisions": [{"work": "W001", "label": "include", "tier": "core", "checks": {"C1": "yes", "C2": "yes"},
                "reason": "applies method X to material Y (C1, C2)", "evidence": "title", "confidence": "high"},
               {"work": "W002", "label": "exclude", "checks": {"C1": "no", "C2": "unclear"},
                "reason": "fails C1: no method X", "evidence": "title", "confidence": "medium"}]}
J
python3 ../../scripts/sk.py finalize
```

Illustrative output (EXAMPLE): `prepare` reports 3 records -> 2 works (the preprint is merged into the published
paper through the Crossref `has-preprint` relation; DOI, title-version and venue conflicts are kept), the Europe PMC
response as EMPTY, and the Crossref page as truncated (total 120 > returned 3). `rank` labels W001 `include`
(method@title, material@title) and W002 `exclude` (required facet `method` not matched). `finalize` writes
`result.json` with `candidate_papers[0].work_id = "W001"`, its two source locators, the version list, and
`status_notes.empty_responses = ["responses/europepmc_example.json"]`; with the decisions above, `ranking_method`
shows the derived labels (W001 include, judgment_score 1.0; W002 exclude, failed C1) and k = 1.
