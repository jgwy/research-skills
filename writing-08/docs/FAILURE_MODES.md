# Failure modes and how the skill handles them

| situation | what happens | where it shows |
|---|---|---|
| config and log disagree (stirring rate 90 rpm vs 110 rpm) | CONFLICT in the digest; ledger status `conflict`; both values in text and table; one question | digest, parameter_table.csv, author_questions.md |
| value only hinted ("probably the older centrifuge") | status `author-confirm`, value kept as a hint, question | reproducibility_checklist.md |
| value absent from every supplied file | status `missing`, empty value, `[to be confirmed: ...]` in the text | verification_report.md coverage, questions |
| draft number contradicts the material | correction logged in `changes`; E-DRAFT-VALUE if the draft value survives | change_log.md |
| invented / borrowed number in the prose | E-NUM-UNTRACED or E-PARAM-UNSUPPORTED; finalize lists it for one fix round | verification_report.md |
| file named in case.json is missing | gap "MISSING FILE"; never reconstructed | digest, change_log.md |
| PDF without text layer / image-only data | OCR when available, otherwise a stated gap | warnings in the digest |
| run cut short | watchdog at 600 s / 790 s publishes the chapter or the ledger tables (status partial) | result.json run_report.watchdog |
| a script crashes | me_finalize.py fallback writes a partial result.json with the error | result.json run_report.error |

Known limits: heuristic scope matching can miss a conflict when the two files name the same setting
differently (for example `stage2` vs `phase B`); prose-to-prose contradictions
are not detected by script; the audit cannot judge whether a step order is scientifically right, only that its
values are sourced.
