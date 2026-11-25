# Method: extract -> align -> ledger -> write -> audit

The failure this skill targets: a fluent Methods section that silently drops steps, mixes training and test
conditions, carries values that appear in no config or log ("smoothing" numbers), hides that two sources disagree,
and ends with boilerplate limitations: config lines are not all opened, a config is not compared with a log, and the
origin of each value cannot be shown.

1. **Extract with locators** (me_init.py, me_params.py). Every source unit gets a stable locator: paragraph ids for
   material.json, `file:L<line>` for configs/logs/code/notes, `file:R<row>` for tables. Parameters are parsed from
   YAML/INI/TOML (indentation paths, inline maps), JSON (key paths), logs (`key=value` lines, the non-numeric keys
   become the scope), code (argparse defaults, constants, keyword arguments, CLI flags) and prose ("learning rate
   of 2e-5", "学习率为 0.001").
2. **Align across sources**. Same normalised parameter (synonyms: lr / learning_rate / 学习率 ...) and compatible
   scope (e.g. `train.stage2` vs `stage=2`) -> agreement or CONFLICT. Prose values
   that match no structured value are flagged for checking.
3. **Coverage scan** of the six task elements (steps, setup, parameters, data, controls, reproducibility and
   limits) with domain profiles switched on by keyword counts. Each item is `found` (locators), `mentioned, no
   value` (e.g. "repeated runs" without a count) or `NOT FOUND`, and carries the question to ask.
4. **Element ledger** (elements.json, me_ledger.py). The agent records each element with sources and a status
   (sourced / conflict / author-confirm / missing / derived). The script resolves every locator, stores the
   verbatim source text and reports (E-) a number in a value, size, split or version field that the cited source lacks.
5. **Write from the ledger**. Prose carries anchors; tables (parameters, data, controls, checklist, questions) are
   generated from the same ledger, so text and tables cannot drift.
6. **Audit** (me_check.py). Numbers in the chapter must trace to a source (integers 0-12 are exempt); a number next to a parameter word
   ("12 epochs") must come from a source that talks about the same parameter (E-PARAM-UNSUPPORTED catches values
   borrowed from an unrelated table); units must exist in the materials; all six elements need a section; open
   conflicts and gaps must be marked in the text. me_finalize.py lists only what must be fixed, then publishes.

What is new compared with a template: the conflict detection between configs and logs, the parameter-context
number audit, the per-element status with verbatim evidence, and the question list generated from real gaps.
Boundaries: scope matching is heuristic (token sets); prose parameter extraction covers common names only; a
conflict between two prose paragraphs is not detected by the
scripts and is left to the agent's reading (the ledger and questions record it).
