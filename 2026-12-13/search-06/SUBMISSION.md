# Tracing patent publications, families and claim versions

## Research task

A technical reviewer following an invention needs the relevant publication, the relationship to other family members and the claim version in force in the supplied record. An application number, publication number and grant number can refer to different events.

## Using the work

Provide patent documents, bibliographic exports and any related papers. The procedure in `SKILL.md` inventories the materials with `scripts/ingest.py`, then uses `scripts/patent.py` to record numbers by type, priority claims, document relationships, claim versions and sources for status statements. It can read text-layer facsimiles or attempt OCR on scans. Start with the front-page example in `examples/minimal/input/`. Unresolved priority links or missing register coverage remain open for review; an applicable legal status requires a dated authoritative source.

## Measured effect

In two separate development exercises the published version scored 94 and 96 out of 100, one run each. The no-Skill agent scored 100 and 0 on the first, then 0 and 96 on the second. Two time-limited unaided sessions did not deliver results, and host load affected that comparison. This exact revision has no held-out measurement in that particular development series.

The December replay returned an evaluation-service error. No numeric competition result was issued for this release. [Public evaluation record](https://play.bohrium.com/api/attempts/146368).

A staged facsimile exercise used two image-only technical-publication front pages received at separate times. On the second call, the prior release kept the newly arrived document OCR-pending and delivered one publication. The current foreground OCR mode delivered both titles and both publication identifiers. Its per-document and per-page cache survives an interrupted call, and its renderer and recognizer share the current ingest deadline. Unfinished pages are listed explicitly.

In a separate comparison with six patent publications and two optical studies, both assisted sessions recovered the source identities and bounded scientific claims. The unassisted report missed part of the source evidence. The revised method also supports an additional image-only document arriving after the first inventory. Status beyond the observation date still requires an authoritative source.
