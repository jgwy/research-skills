# Known failure modes and fixes

| failure mode | fix |
|---|---|
| long reading leaves no result | digests read in bounded chunks, deterministic build, early result.json from init |
| the agent keeps polishing after a complete build | SKILL.md: finish at a successful build, never read scripts or rewrite result.json |
| the whole spec drafted in one response reaches the token cap | spec split into several files, terse labels |
| result.json too large | compact JSON, one quote per item, query answers as lines |
| diagnostics overwrite a contract key named `run_status` | diagnostics moved to `kg_run`; status keys keep the contract's enumeration (+ reason when asked) |
| `[type=Metric]` brackets copied from help text into queries | parser strips brackets/backticks; examples without brackets |
| graph only in side files | nodes, edges with quotes and query answers are inline in result.json |
| a near-verbatim quote (one inflected word differs) accepted as a match | fuzzy matches are replaced by the exact source wording and logged |
| the same pair marked both `distinct` and `related` | build warns; merge + distinct/related is an ERROR |
| `contradicts` used for different designs or unreported outcomes | SKILL.md: contradicts only for opposite results on the same question |
| labels in the instruction language flagged as "not in the paper" | the paper's own term goes in `alias=` |
| run cut off | early result.json keeps a valid partial result |

Notes: digests are cut at 7000 characters because agent tools may truncate longer output; preview checks are done by code,
since a text-only model cannot view images.
