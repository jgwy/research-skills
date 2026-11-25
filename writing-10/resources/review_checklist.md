# Self-review checklist for a revision package (reusable)

Each question names the build check that answers it. "manual" means the author must look.

| # | question | answered by |
|---|---|---|
| 1 | Does every comment, and every demand inside a comment, have a decision? | build ERROR: comment / sub-request without decision |
| 2 | Is every "we changed X" true in the revised manuscript? | build: every location anchor verified in the revised text |
| 3 | Can every location be found again by someone else? | letter lines: section + revised line range + baseline line + verbatim anchor |
| 4 | Were any results, statistics, approvals or references invented? | build ERROR: overclaim phrases (EN/ZH), supplementary items cited as present; WARN: new numbers absent from the material |
| 5 | Did any baseline number change silently? | facts_table.json: every baseline number with its baseline and revised line and status |
| 6 | Is a "throughout" / "use X instead of Y" claim true everywhere? | build ERROR while the old wording remains; op `replace_all` |
| 7 | Does a claim of shortening match the measured length? | build: section lengths before/after; ERROR on a false shortening claim |
| 8 | Are numbered sections still in order? | build ERROR on out-of-order headings |
| 9 | Is a rebutted premise conceded elsewhere? | build WARN when another edit restates the rebutted figures |
| 10 | Are conflicting requests flagged to the editor with one reconciled change? | `conflict_with` on both entries; letter section "Points for the editor's and authors' decision" |
| 11 | Are earlier-round promises tracked? | commitment_ledger.md: promise, status in baseline, status now, verified location |
| 12 | Is the status honest? | result.json `status` = completed_with_open_items when evidence, material or a confirmation is open, partial while a comment is unanswered; `status_detail.open_items` lists each |
| 13 | Is the tracked-changes file faithful? | build: accepting all revisions in the DOCX reproduces the revised Markdown |
| 14 | Is the tone right (no dismissive or grovelling language)? | build WARN on dismissive markers; manual |
| 15 | Does the letter mention tools or files instead of the science? | build ERROR on tooling mentions |
