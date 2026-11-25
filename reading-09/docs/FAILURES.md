# Known failure modes and safeguards

| failure mode | safeguard |
|---|---|
| unlabelled material plus PDF leaves the agent without a structure or a deliverable | prepare writes a valid extractive draft from the first call; section map from PDF headings |
| very large JSON writes take too long | explicit output budget in SKILL.md (items per field, quote length, points per section) |
| tool output above the runtime limit is cut | digest kept < 7.4 K chars, chunks < 7 K chars |
| unverified extra text and loosely matched anchors | removed; a number must be fixed by citing the right paragraph |
| the primary anchor is not the quoted paragraph | finalize moves the quoted paragraph to the front (it becomes `source_id`) |
| PDF block ids differ between extractor versions | `source_units.json` (anchor index with page, section, exact text) is shipped in the output |
| bibliographic fields declared "not reported" although present | prepare reads metadata blocks; the digest shows a `Paper metadata` line |
| paraphrase errors and missed internal conflicts | digest `xchk` lines, unit check in finalize, fidelity rules in SKILL.md |
| coarse guessed sections on unlabelled material | closing conclusion/limitation blocks detected; the agent must write `section_outline` |
| encrypted PDF | status `input_error` with reason |
| unlabelled inferences, hardened hedges, missed or spurious conflicts, truncated input not reported | `origin` per note, hedge check, structured conflicts with `why_same` and inline caveat, `gap` detection |
| one response reaches the token cap while planning | SKILL.md states the cap, asks for short pre-write reasoning and separate responses for card and sections |
