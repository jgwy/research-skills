---
name: weekly-skill
description: "Required for every 系统性文献检索与纳排筛选 (systematic search and screening) case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Parses all exports, deduplicates with logged rules, screens every record with reason codes and verified snippets under versioned criteria, arbitrates reviewer conflicts and closes flow counts in an audit log."
---

# Systematic search and title/abstract screening (protocol -> dedup -> screen -> conflicts -> audit)

**Start here.** Read this whole file before any other tool call on the case, then follow the steps in order with
the bundled scripts (`/skills/weekly-skill/scripts/`). Do not hand-build the deliverables or write your own parser.

What the scripts add: every export is parsed by format, duplicates are merged by stated rules with a
merge log (and near-duplicates that are different studies are listed as NOT merged), each record's decision
carries a reason code from a fixed dictionary, the criterion ids it rests on and a snippet the script verifies is
verbatim in that record's title or abstract, the criteria version is recorded per decision (drift is flagged),
reviewer opinions supplied as fixtures are compared (agreement, Cohen's kappa, conflict types) and arbitrated, and
the flow counts are checked to close (identified - duplicates = unique = screened + not screened; screened =
include + exclude + uncertain). You judge; the scripts parse, merge, verify, count and write.
`check` also writes `criteria_matrix` (each screened record x each criterion: met / failed / triggered / not
assessed / unclear) and `gain_check`: the same records under exact-DOI dedup and with one reviewer's labels
taken as final, compared with this run, plus counts of older criteria versions and missing abstracts. Both are filled from your files; never put
such numbers in your own text.

## Hard rules for this run

- Use only the files under `/input`. No subagents, no web search, no live database queries; the case is a finite
  snapshot (say so). Never invent records, abstracts, reviewer opinions or human sign-off.
- Budget: 64 model requests, 900 s. One step per reply, short replies. `screen.py check` rewrites a complete
  `/app/output/result.json` each time: run it after the first decision batch and after every later batch.
- Screen only on title and abstract. A record without an abstract is `uncertain` with `UNC-NOABS` unless its
  title alone decides it (publication type, language, date, clearly off-topic).
- Model decisions are suggestions for the researcher: every include, every uncertain record and every
  arbitration is marked as requiring human confirmation (the scripts do this).

## Steps

1. `python3 /skills/weekly-skill/scripts/ingest.py` (inventory, record parsing, flags: no_doi, no_abstract,
   preprint, retraction, encoding_damage, malformed_doi).
2. Read the protocol material: the research question, criteria (all versions and the change notes), the search
   log (databases, queries, fields, limits, search dates), reviewer files. Use `show.py --file <path>` (JSON tree,
   `--path` for one node) or `show.py --file <path> --n 60` for text/CSV.
3. `python3 .../screen.py dedup` -> unique records `S001..`, merge log, NOT-merged near-duplicates, reviewer
   opinions mapped to `S` ids. Check each printed merge and NOT-merged pair once; a wrong merge means a wrong record
   identity, so say it in `notes.json` if you disagree (the rules are fixed for reproducibility).
4. Write `/app/work/protocol.json` with one heredoc (the draft shows the shape): `research_question`,
   `criteria_version` (the latest version the case says to apply), `criteria_source` (file + version),
   `criteria` = list of `{"id": "I1", "type": "include|exclude", "text": "...", "test": "decidable check on title/abstract, e.g. 'a comparison group is stated'"}`
   using the case's own criterion ids when it has them, `criteria_history` (each version, date and change),
   `search_protocol` = one entry per database `{database, query, fields, date_range, language, search_date, file, n_records, maps_to_criteria}`
   copied from the material (write "not stated" where missing), keep `reason_codes` and
   `human_confirmation_rules`.
5. Screen in batches of about 8: `python3 .../screen.py sheet --from 0 --n 8`, then write
   `/app/work/decisions/b01.json` (b02, ... for later batches):
   `{"criteria_version": "v3", "decisions": [{"sid": "S001", "decision": "include|exclude|uncertain", "reason_code": "EX-POP", "criteria": ["I1"], "snippet": "verbatim words from the title or abstract", "field": "title|abstract", "note": "one short reason", "arbitration_note": "only when reviewers disagree on this record"}]}`.
   After the first batch run `screen.py check` (result.json now exists), then continue. Fix every `ERROR`
   (usually a snippet that is not verbatim: copy it exactly from `sheet`; join two fragments with `...`).
6. Conflicts: `check` lists reviewer disagreements (include_vs_exclude, decided_vs_uncertain,
   same_decision_different_reason, criteria_version_mismatch). Your decision for that record is the arbitration:
   decide by the current criteria version, name the criterion and quote the snippet in `arbitration_note`
   (e.g. "I2 as worded in v3 asks for a field setting: 'plots were monitored in the field'"). Never settle a
   conflict by majority or by averaging. If the abstract cannot decide it, use `uncertain` and say what the
   full text must show.
7. Criteria drift: if a reviewer or an earlier batch used an older version, re-decide those records under the
   current version (warnings list them) and describe the change in `criteria_history`.
8. Write `/app/work/notes.json`: `{"conclusion": "...", "flow_statement": "N identified -> D duplicates -> U unique -> I include / E exclude / Q uncertain", "dedup_judgement": "...", "conflict_summary": "...", "human_confirmation_queue": ["S003: ..."], "limitations": ["..."]}`
   and run `screen.py check` a last time. Final reply: 3-5 lines (flow, conflicts, open items).

## Reason codes (dictionary also written into the result)

INC (all criteria met -> full text) | EX-POP | EX-INT | EX-COMP | EX-OUT | EX-DES | EX-PUB (publication type
the protocol does not accept) | EX-LANG | EX-DATE | EX-RETR | EX-DUP | EX-TOPIC | UNC-NOABS | UNC-PARTIAL
(partial overlap with the population/intervention) | UNC-AMBIG (criterion wording ambiguous). One code per
record: the first failing criterion in protocol order; list every failing criterion id in `criteria`.

## Deduplication rules (screen.py)

Merge when: same DOI (case-insensitive, prefix stripped) or PMID; same normalised title (similarity >= 0.92) and
year +-1 without conflicting DOIs; preprint and version of record with title similarity >= 0.85 (the version of
record becomes the primary record, the preprint stays listed as a version). Do not merge: same DOI with different
titles (identifier conflict), similar titles with different first authors, years or DOIs (listed as near-duplicates
kept separate). Each merge is logged with its rule.

## Exceptions

| situation | handling |
|---|---|
| missing DOI / different DOI formats | title + year + first-author rule; DOI normalised before comparison |
| empty abstract | UNC-NOABS unless the title decides; listed for human check |
| encoding damage (mojibake) | flagged; quote the snippet as it appears; note it |
| inconsistent export formats | each parsed by its own parser; per-file counts in the flow |
| criteria version conflict | decide by the latest version the case names; flag decisions made under older versions |
| reviewers deadlocked / conflict not decidable from the abstract | `uncertain` + escalate to a third reviewer (status unresolved) |
| reviewer opinion cannot be mapped to a record | listed as `unmapped` in the evidence |
| retracted record | EX-RETR |

## Output (`/app/output/`)

`result.json` (all `output_contract` keys + `case_id`; named sections `summary`, `results` (labels, flow,
closure), `evidence` (search protocol, criteria and history, reason codes, dedup log, reviewer opinions,
conflicts and arbitration, audit log), `status` (errors, warnings, human-confirmation queue), `uncertainties`, kit-built `sources` and `change_records`),
`prisma_flow.md`, `screening_labels.csv`, `dedup_log.csv`, `conflicts.csv`. Recompute with `screen.py check`.
See `README.md` for the method and a synthetic example.
