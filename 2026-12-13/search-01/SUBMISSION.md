# Screening a literature shortlist with a reason for each decision

## Research task

A reviewer combining database exports needs to see why a promising title was excluded and which eligibility requirement remains unresolved. A relevance ranking alone leaves the next reviewer to repeat the screening.

## Using the work

Give the Skill a protocol and saved candidate records. Start with `python3 scripts/sk.py prepare`, then follow the ranking and finalization steps in `SKILL.md`. Apply mandatory criteria separately from preferences, retain the record identifier and supporting text, and set aside records that require full text. The reviewer receives the ordered shortlist in `candidates.csv` and can trace merged records through `all_works.json`. The bundled minimal example uses synthetic records. Search coverage ends at the supplied exports.

## Measured effect

On a held-out screening exercise, this release returned all 42 supplied records and scored 39/50 in one blinded product review. Two no-Skill runs scored 44 and 47 on the same input. The observed benefit on that exercise was the inspectable decision trail; the unaided model gave stronger justifications on the reviewer's rubric.

The published implementation received 65.67/100 in its December replay. [Public evaluation record](https://play.bohrium.com/api/attempts/146358).

## Evidence-bound alternatives

Enter the actual eligibility logic in criteria.json when the work order permits alternative routes. For example, use `"eligibility_rule":{"all_of":["C1",{"any_of":["C2","C3"]}]}`. A string refers to a declared criterion. All required criteria outside the expression still apply. The kit propagates yes, no and unclear separately, including under negation. Use `"require_located_checks":true` for source-audited decisions. Supply `criterion_evidence` per work as a map from criterion IDs to short exact source passages. A decisive call without a located passage becomes unclear when this option is active. Review the exported criterion_evidence.csv alongside the final inclusion labels. A textual match verifies provenance only; the reviewer still judges entailment.

A title-qualified alternative-route screen used real publisher-deposited metadata for three gravitational-wave papers. With the same curated checks in both arms, the flat mandatory-criteria release excluded all three, while the revised expression admitted all three and exported the source locations for the nine checks. Measurements refer to this matched offline exercise. The revision has no official platform score.

## Handing screening decisions to a second reader

The finalizer now writes an ordered source-native record list, a disposition for each identifier, and one adjudication row per explicitly attributed reader proposal. Each row keeps the proposed opinion separate from the final disposition, rationale, unresolved criteria and original source location. This improves the handoff when a manuscript quotes native accessions while the review process uses internal work IDs.
