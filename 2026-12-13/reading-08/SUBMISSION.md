# Keep the evidence for each scientific assertion separate

## Research task

A curator needs to query one scientific claim without pulling the text of another measurement into the answer. Long identifiers often differ only near their end. Shortening these names can make two results appear to be a single assertion.

## Method and use

Start with SKILL.md. Identify the requested statements and preserve scope, polarity, units and qualifiers. Export the head, assertion, provenance and publication information as named graphs. The publication IRI encodes the complete case and assertion identifiers. The head keeps the exact original identifier. Query the exported graphs offline to check which source passage supports each result. Ambiguous or missing evidence stays open.

## Observed results

Two optical measurements had different source identifiers with a shared prefix. The earlier export merged two measurements and their evidence into one publication. The revised export kept eight distinct named graphs. Each identifier retrieved one observation and its own passage. On a second model-driven extraction, all three workflows, including unassisted extraction, correctly handled the test records. The demonstrated improvement concerns long identifiers and evidence integrity.
