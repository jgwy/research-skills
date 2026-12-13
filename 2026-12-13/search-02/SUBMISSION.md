# Merging literature from several databases without losing field provenance

## Research task

The same paper may arrive through several databases with different dates, author spellings or completeness. Merging on title alone can attach a citation or measurement to the wrong work. A reviewer needs to see the original record behind every disputed field.

## Using the work

Supply saved database responses or bibliography exports alongside the case. Run `python3 scripts/sk.py prepare`, then use the coverage and finalization steps in `SKILL.md`. The kit maps native field paths, identifies candidate duplicates, records the evidence for each merge and keeps conflicting values with their sources. Its per-database summary shows unique works, overlap and missing fields. The two example database exports under `examples/minimal/input/responses/` illustrate how to trace one record back to its source.

## Measured effect

In a four-case replay, the mean of the case scores was 42.4/50 for this release, 36.5 for the previous implementation and 41.2 for the no-Skill agent. On the fresh held-out input the release averaged 37.75 versus 39 for the no-Skill agent. The improvement over the earlier merge procedure was more consistent than the difference from unaided search.

The published implementation received 77.67/100 in its December replay. [Public evaluation record](https://play.bohrium.com/api/attempts/146359).

## Review conflicting identifiers and traverse source links

Run the normal prepare, coverage and finalize workflow. Open catalog.html beside its output CSV and JSON files to search the full catalog locally and expand every work’s sources. In identifier_review.csv, one secondary catalog key can be linked to competing deposited DOI identities. Such a key is quarantined for automatic identity linking across that connected group. Unambiguous matching DOIs and compatible title, author and year remain available. In relations.csv, distinguish a relation deposited by a source from retrieval of the target record; links outside the retained catalog carry no target locator. Consult the original record when a disputed identifier or version link matters.

A controlled multi-database exchange paired three real gravitational-wave papers with separately formatted catalog observations. A corrupted secondary identifier conflated two different events in the published workflow. The revision recovered all three works with two source locators per work, retained the contested secondary identity separately, and marked an external version declaration as unobserved. Measurements refer to this matched offline exercise. The revision has no official platform score.

## Separate the bibliography from the study family

A compact document-first workflow reads common JSON export shapes and writes the bibliography and a one-row-per-record join table immediately. A preprint and correction remain independently citable while typed links preserve study relationships. Sparse ambiguous items get an explicit review row. Every chosen field identifies its native source record. The broader extractor remains available for non-JSON and multi-step search. In a replay on a previously diagnosed synthetic catalog, this command produced all four citable documents, five document-or-pending groups, and all eight native record mappings. The frozen local file rubric read 100/100 on its output. This was a known-case interface replay, not an unseen model trial.

On a separate retrieval task, all four model runs, including the unassisted run, respected the multiple publication versions and catalogue state. The new handoff addresses a practical defect seen in an earlier case. A bibliographic record needed for citation could be missing from the short list even when it remained in the internal group table.
