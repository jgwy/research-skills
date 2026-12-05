# EXAMPLE agent-written files for the toy input (synthetic placeholders, invented; not a case result)

These are the three files the agent writes in `/app/work` (SKILL.md steps 3-5) for `input/`. Running
`rk_finalize.py --profile sr` on them gives `errors 0, warnings 0`.

screening.json
```json
{
 "criteria": [
  {
   "id": "IC1",
   "type": "include",
   "text": "outcome Y measured with and without treatment X",
   "basis": "case.json protocol.inclusion[0]"
  },
  {
   "id": "IC2",
   "type": "include",
   "text": "primary study",
   "basis": "case.json protocol.inclusion[1]"
  },
  {
   "id": "EC1",
   "type": "exclude",
   "text": "outcome Y not measured",
   "basis": "case.json protocol.exclusion[0]"
  },
  {
   "id": "EC2",
   "type": "exclude",
   "text": "duplicate or superseded version",
   "basis": "case.json protocol.exclusion[1]"
  },
  {
   "id": "EC-DUP",
   "type": "exclude",
   "text": "repeat or other version of a record already kept",
   "basis": "kit standard rule"
  }
 ],
 "decisions": [
  {
   "id": "R1",
   "source": "SA",
   "stage1": "include",
   "stage1_reason": "title names study A on X; no abstract",
   "stage2": "include",
   "criterion": "IC1;IC2",
   "reason": "A1 reports Y with and without X in a trial",
   "pid": "A1"
  },
  {
   "id": "R2",
   "source": "SB",
   "stage1": "include",
   "stage1_reason": "title names study B; no abstract",
   "stage2": "include",
   "criterion": "IC1;IC2",
   "reason": "B1 reports Y with and without X",
   "pid": "B1"
  },
  {
   "id": "R3",
   "source": "",
   "stage1": "unclear",
   "stage1_reason": "metadata only",
   "stage2": "not_retrievable",
   "criterion": "IC1",
   "reason": "no full text or abstract in the input; IC1 cannot be checked"
  }
 ]
}
```

evidence.json
```json
[
 {
  "id": "E1",
  "source": "SA",
  "pid": "A1",
  "quote": "treatment X raised outcome Y by 10 units compared with the untreated control",
  "field": "effect",
  "value": "+10 units vs untreated control (n = 3)",
  "direction": "increase",
  "strength": "weak"
 },
 {
  "id": "E2",
  "source": "SA",
  "pid": "A2",
  "quote": "Only one example site was observed, in a single run",
  "field": "quality:replication",
  "value": "one site, one run",
  "direction": "n/a",
  "strength": "weak"
 },
 {
  "id": "E3",
  "source": "SB",
  "pid": "B1",
  "quote": "Treatment X did not change outcome Y at the second example site",
  "field": "effect",
  "value": "difference 0.5 units, not significant",
  "direction": "no_effect",
  "strength": "weak"
 }
]
```

synthesis.json
```json
{
 "question": "Does placeholder treatment X change outcome Y in system Z?",
 "pico": {
  "population_or_object": "system Z",
  "intervention_or_exposure": "treatment X",
  "comparator": "untreated control",
  "outcomes": "outcome Y",
  "study_designs": "primary trials",
  "time_window": "2001-2005",
  "language": "English"
 },
 "search_strings": [
  {
   "database": "Crossref",
   "string": "(\"treatment X\" OR \"X treatment\") AND (\"outcome Y\" OR \"Y level\")",
   "fields": "bibliographic query",
   "limits": "2001-2005; English",
   "intent": "X AND Y concept blocks; no system-Z block, because the criteria do not require it and it would drop eligible records",
   "executed": "not executed live; records supplied by the case"
  }
 ],
 "quality": [
  {
   "source": "SA",
   "tool": "P scale (templates/quality_scales.md)",
   "domains": [
    {
     "domain": "design_control",
     "score": 2,
     "judgement": "low",
     "evidence": [
      "E1"
     ]
    },
    {
     "domain": "replication",
     "score": 0,
     "judgement": "high",
     "evidence": [
      "E2"
     ]
    },
    {
     "domain": "measurement",
     "score": 0,
     "judgement": "unclear",
     "basis": "method not reported"
    },
    {
     "domain": "duration_or_scope",
     "score": 1,
     "judgement": "some",
     "evidence": [
      "E2"
     ]
    },
    {
     "domain": "confounding",
     "score": 0,
     "judgement": "unclear",
     "basis": "not reported"
    },
    {
     "domain": "statistics",
     "score": 0,
     "judgement": "unclear",
     "basis": "no variance reported"
    },
    {
     "domain": "reporting",
     "score": 1,
     "judgement": "some",
     "basis": "A1-A2"
    },
    {
     "domain": "conflict_of_interest",
     "score": 0,
     "judgement": "unclear",
     "basis": "not stated"
    }
   ],
   "overall": "low",
   "effect_on_synthesis": "single-run study: its increase cannot carry an established claim"
  },
  {
   "source": "SB",
   "tool": "P scale (templates/quality_scales.md)",
   "domains": [
    {
     "domain": "design_control",
     "score": 1,
     "judgement": "some",
     "evidence": [
      "E3"
     ]
    },
    {
     "domain": "replication",
     "score": 0,
     "judgement": "unclear",
     "basis": "not reported"
    },
    {
     "domain": "measurement",
     "score": 0,
     "judgement": "unclear",
     "basis": "not reported"
    },
    {
     "domain": "duration_or_scope",
     "score": 0,
     "judgement": "unclear",
     "basis": "not reported"
    },
    {
     "domain": "confounding",
     "score": 0,
     "judgement": "unclear",
     "basis": "not reported"
    },
    {
     "domain": "statistics",
     "score": 1,
     "judgement": "some",
     "evidence": [
      "E3"
     ]
    },
    {
     "domain": "reporting",
     "score": 1,
     "judgement": "some",
     "basis": "B1"
    },
    {
     "domain": "conflict_of_interest",
     "score": 0,
     "judgement": "unclear",
     "basis": "not stated"
    }
   ],
   "overall": "low",
   "effect_on_synthesis": "null result from a poorly reported study"
  }
 ],
 "status": "complete",
 "status_reason": "all steps ran; evidence is two low-quality studies and one record without text",
 "summary": "EXAMPLE. The two included studies disagree: A reports an increase of Y under X, B no change. Both are low quality, so the effect is contested and unresolved.",
 "claims": [
  {
   "id": "C1",
   "text": "Evidence on the effect of X on Y is contested in this corpus.",
   "evidence": [
    "E1",
    "E3"
   ],
   "label": "fact",
   "strength": "contested",
   "scope": "two example sites"
  }
 ],
 "conflicts": [
  {
   "id": "K1",
   "topic": "effect of X on Y",
   "sides": [
    {
     "position": "increase",
     "evidence": [
      "E1"
     ]
    },
    {
     "position": "no clear effect",
     "evidence": [
      "E3"
     ]
    }
   ],
   "explanation": "different sites; conditions of B not reported",
   "status": "unresolved"
  }
 ],
 "gaps": [
  {
   "id": "G1",
   "text": "No replicated or multi-site study",
   "kind": "evidence_gap",
   "basis": "A states one site and one run; B reports no replication",
   "searched": "replicat|repeated run|multi-site"
  }
 ],
 "uncertainty": [
  {
   "type": "bias",
   "item": "SA",
   "detail": "single run"
  }
 ],
 "exceptions": [
  {
   "kind": "no_fulltext",
   "item": "R3",
   "detail": "metadata only",
   "action": "not_retrievable; listed for retrieval"
  }
 ],
 "human_review": [
  "retrieve record R3 and screen it"
 ]
}
```

Resulting report.md (excerpt, EXAMPLE; the registration time and hash change per run)
```
## Eligibility criteria and screening

- **IC1** (include): outcome Y measured with and without treatment X [basis: case.json protocol.inclusion[0]]
- **IC2** (include): primary study [basis: case.json protocol.inclusion[1]]
- **EC1** (exclude): outcome Y not measured [basis: case.json protocol.exclusion[0]]
- **EC2** (exclude): duplicate or superseded version [basis: case.json protocol.exclusion[1]]
- **EC-DUP** (exclude): repeat or other version of a record already kept [basis: kit standard rule]

Flow (computed): {"records_identified": 3, "decisions": 3, "sources_with_text": 2, "duplicates_or_versions_removed": 0, "stage1_excluded": 0, "fulltext_assessed": 3, "stage2_excluded": 1, "included": 2, "uncertain": 0, "check": "decisions = stage1_excluded + stage2_excluded + included + uncertain", "note": "counted by rk_finalize.py from screening.json"}

Protocol registration: criteria v1 (from case.json) frozen at <UTC time of the run> (sha256 <first 16 hex of the criteria hash>) before screening; changes found by the diff are listed in result.json (protocol_registration.changes).

Second screener: rk_finalize.py re-screens every record with fixed metadata rules; agreement and rule per record are in screening_log.csv (screener_2_rule, agreement).

| record/source | stage 1 | final | criterion | reason |
|-|-|-|-|-|
| R1 (SA) | include | include | IC1, IC2 | A1 reports Y with and without X in a trial |
| R2 (SB) | include | include | IC1, IC2 | B1 reports Y with and without X |
| R3  | unclear | not_retrievable | IC1 | no full text or abstract in the input; IC1 cannot be checked |

## Quality appraisal

- **SA** (P scale (templates/quality_scales.md)): overall **low**, score 4/16 = 25 % -> low. design_control: low (2/2) [E1=SA A1]; replication: high (0/2) [E2=SA A2]; measurement: unclear (0/2) [method not reported]; duration_or_scope: some (1/2) [E2=SA A2]; confounding: unclear (0/2) [not reported]; statistics: unclear (0/2) [no variance reported]; reporting: some (1/2) [A1-A2]; conflict_of_interest: unclear (0/2) [not stated]. Effect on synthesis: single-run study: its increase cannot carry an established claim
- **SB** (P scale (templates/quality_scales.md)): overall **low**, score 3/16 = 19 % -> low. design_control: some (1/2) [E3=SB B1]; replication: unclear (0/2) [not reported]; measurement: unclear (0/2) [not reported]; duration_or_scope: unclear (0/2) [not reported]; confounding: unclear (0/2) [not reported]; statistics: some (1/2) [E3=SB B1]; reporting: some (1/2) [B1]; conflict_of_interest: unclear (0/2) [not stated]. Effect on synthesis: null result from a poorly reported study
```
