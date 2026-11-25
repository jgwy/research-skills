# Systematic search and screening skill

Purpose: turn supplied database exports and a criteria table into a reproducible title/abstract screening:
logged deduplication, one decision per unique record with a reason code, criterion ids and a verified verbatim
snippet, versioned criteria with drift flags, reviewer conflict analysis with arbitration, and an audit log whose
counts close. It does not do full-text eligibility, data extraction, risk of bias or synthesis.

## Files
- `SKILL.md`: agent procedure (start here).
- `scripts/srclib.py`, `scripts/ingest.py`, `scripts/show.py`: parsing of RIS / BibTeX / CSV / Crossref / Europe
  PMC / OpenAlex / generic JSON, inventory and paged viewing.
- `scripts/screen.py`: `dedup` (clusters + merge log + reviewer-fixture mapping + protocol draft), `sheet`
  (records to screen), `check` (validation, flow counts, conflicts, kappa, all deliverables).
- `examples/minimal/`: invented input, decisions and illustrative output (marked EXAMPLE).

## Method
- Dedup: DOI/PMID exact (normalised); title similarity >= 0.92 and year +-1 without conflicting DOIs; preprint
  <-> version of record (similarity >= 0.85, one side a preprint). Not merged and listed: same DOI but different
  titles; similar titles with different authors / years / DOIs.
- Screening: decision in {include, exclude, uncertain}; reason code from a fixed dictionary (INC, EX-POP, EX-INT,
  EX-COMP, EX-OUT, EX-DES, EX-PUB, EX-LANG, EX-DATE, EX-RETR, EX-DUP, EX-TOPIC, UNC-NOABS, UNC-PARTIAL, UNC-AMBIG);
  snippet must be verbatim in the title or abstract (checked); criteria version recorded per decision.
- Conflicts: reviewer pairs compared per record; types include_vs_exclude, decided_vs_uncertain,
  same_decision_different_reason, +criteria_version_mismatch; agreement and Cohen's kappa; the agent's decision is
  the arbitration recommendation with criterion and snippet; deadlocks stay unresolved for a third reviewer.
- Audit: steps with input and output counts, actor, basis, and the time with its basis (file write or count); closure checks:
  identified - duplicates = unique; unique = screened + not screened; screened = include + exclude + uncertain;
  sum of exclusion reasons = excluded.
- Human confirmation: includes, uncertain records, title-only exclusions, invalid rows and every arbitration.
- Criteria matrix (`criteria_matrix` in result.json): every screened record x every criterion of the protocol, as
  met / failed (include criteria), triggered / not triggered (exclude criteria), not assessed (screening stops at the
  first failing criterion in protocol order) or unclear (needs full text).
- Gain check (`gain_check` in result.json, section in prisma_flow.md): replays and counts on the same
  records: exact-DOI dedup (records left vs the rules, similar pairs kept apart), one reviewer's labels taken as final
  (labels that would differ from the arbitrated decisions), reviewer opinions under older criteria versions, records
  without abstract and where they went, verbatim snippet count. Measured on the case's own data; not a benchmark.

## Standalone usage
```
SK_INPUT=examples/minimal/input SK_WORK=/tmp/w SK_OUTPUT=/tmp/o python3 scripts/ingest.py
SK_INPUT=examples/minimal/input SK_WORK=/tmp/w SK_OUTPUT=/tmp/o python3 scripts/screen.py dedup
mkdir -p /tmp/w/decisions && cp examples/minimal/decisions.example.json /tmp/w/decisions/b01.json
SK_INPUT=examples/minimal/input SK_WORK=/tmp/w SK_OUTPUT=/tmp/o python3 scripts/screen.py check
```
Python 3.8+, stdlib only.

## Run records (`scripts/runlog.py`)

Every `result.json` carries three top-level lists, built by the kit from files and logged events (nothing to write):
`sources` (every input file: sha256 prefix, role, the query and date it states, record count, use), `uncertainties`, and
`change_records` (edits of `protocol.json` / decision batches between two kit runs, merges, criteria versions, re-decided records, reviewer arbitration). Rows state object,
before, after, reason, who (agent / kit rule / kit check) and the run step. An empty `change_records` means that no
such event happened. The lists are cut to a byte budget and are never dropped by the size cap; the full lists are in
`run_records.json`. A contract key that asks for one of them by name (for example `change_records`) gets the same rows;
content the agent wrote for such a key stays, and the kit rows then sit under `kit_<name>`.

## Limits
Finite supplied snapshot only; no live database search. Model decisions are suggestions; kappa between the
agent and a reviewer is not a human inter-rater statistic. Title similarity thresholds can miss heavily
re-titled versions; such pairs appear only if the DOIs link them.
