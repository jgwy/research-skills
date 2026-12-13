---
name: search-coverage-reconciliation
description: "Use for 检索覆盖率与遗漏分析, missed-literature audits and supplementary retrieval gains. Reconcile frozen references with actual database results, keep native identifiers and separate ambiguous identity, incomplete pages and unavailable sources."
---

# Coverage of a known reference set

Read the user's work order in `/input/case.json` and the source inventory. Work offline on supplied files. Keep the independent eligible bibliography fixed when evaluating every search or simulation. Match at the requested work, edition or version level. An inaccessible article may still have a verifiable bibliographic identity. Apply the supplied eligibility criteria to the correct date field before interpreting the counts.

## Separate reference, authority, inventory, query and return tables

Read the scope and all table headers before choosing a route. When the bibliography, authority records, returned rows and run ledger are separate CSV or TSV files, use the linked-table route directly. Diagnostic probes establish candidate mechanisms only. Keep inventory membership, the uncapped search predicate, retained records and optional action pilots separate.

Use the original files. Write one decision file under /app/work, with actual filenames, catalog work IDs and scientific eligibility judgments, then run the exporter once. The following illustrates the structure.

```json
{
  "catalog":"works.csv","seeds":"references.csv","returns":"records.csv","runs":"actions.csv",
  "eligible":["w1","w2"],"excluded":{"w3":"design-specific reason"},
  "basis":"How the independent reference was assembled and dated",
  "budget":1,
  "inventories":{"source":"collection.csv"},
  "predicate":{"source":["local-record-id"]},
  "incomplete":{"other":"Why membership cannot be inferred"},
  "diagnoses":{"w2":["Cause with supporting observation",["diagnostic-id","row-id"],"Next test if still missing"]},
  "limits":"Scope and denominator uncertainty"
}
```

    python3 -B /skills/weekly-skill/scripts/linked_tables.py /app/work/decisions.json --out /app/output

- Classify all relevant catalog works, including eligible nonseed discoveries. The program freezes only resolved eligible seed works. Use catalog work IDs for all sets, gains, holdings and miss decisions. Preserve seed row IDs for versions and exclusions, and return row IDs for retrieval evidence.
- Use inventories only for explicitly exhaustive sources. Supply the full uncapped baseline predicate's matched local IDs from the diagnostic record. A failed query or partial list leaves membership open. Each baseline omission needs a cause, diagnostic IDs and a next step if unresolved. When explicitly requested, add `additional_unretrieved` as the number of unresolved seeds allowed to be additional eligible missed works for sensitivity.
- Recognized headers include catalog handle, title, doi, arxiv, seed_id and identifier_or_note, response record, inventory local_id, and run, phase, source, credits, state, query and returned_ids. The optional `columns` map uses filename then original header then recognized header. The README gives the conventions. The exporter records unambiguous repairs for unquoted commas in query prose. Inspect any ambiguous row before drawing conclusions.
- The computed result contains the frozen reference, baseline, library, actions, selected final set, miss audit, identity and source trail. Confirm the requested types and names. A list of indexed works contains actual IDs. Its coverage denominator is the entire eligible frozen reference. Only chosen actions contribute to the final union. Avoid a second competing report. Supply any other required fields or files directly from the same decisions. Stop once the requested artifacts are complete.

## A reference table and a saved multi-run response

For a CSV or TSV reference set and one or more JSON exports containing individual runs, run:

    python3 /skills/weekly-skill/scripts/snapshot.py REFERENCES RUNS [OTHER_RUNS ...] --out /app/output

Set `--year-field FIELD --years START END` when the requested publication window applies to that particular column. For an exact calendar cutoff use the source dates, then list explicit exclusions using repeated `--exclude "ID=reason"`. Omit the options when eligibility is already fixed. Use actual paths and the case's year field. Resolve any uncertain first-publication date against the supplied metadata. Include a clear reason for every exclusion. The first run writes native evidence, result.json and reviewable CSVs. There is no need to split the source, write a parser or create a search plan for this route.

Verify the printed denominator, run states and unresolved records. Complete the user's analysis with only the evidence the case needs. If additional analysis is needed, create `/app/work/interpretation.json` with a short `conclusion`, `per_reference` keyed by original ID (observed query/field or date, plausible explanation and actual next verification), and `recommendations`. Rerun the command with `--notes /app/work/interpretation.json`. The results and source ledger remain available. For a special output schema use `contract_fields` in the notes to provide the requested additional top-level values or deliver the case-specific projection from the computed ledger. Preserve the ledger alongside it. Write the scientific account in the requested language.

## Other sources and complex review plans

For a review reference graph, separate native database envelopes, PDF bibliography, library import comparison, use of relationships across translated editions, complex adjudication or a non-tabular reference, open `docs/standard.md`. Its ingest/plan/run commands support those cases. Do not mix both workflows in one output directory.

## What the numbers mean

Use each work at most once per union, while retaining every supporting database, run, source row and returned identifier. Confirm a DOI after normalization, or an otherwise unambiguous matching title, author and year. Keep conflicting identifiers or edition metadata unresolved until independent evidence settles them. A matching title alone can be a homonym. A query matching a description without a returned record does not establish retrieval. Record unavailable requests as unknown. A successful, complete response containing no rows establishes an observed zero. Report predictions from unissued searches separately.

The identity-only upper bound may assign already-returned, unresolved identities once each. Unseen pages and unavailable sources are outside that calculation. A separate full-retrieval bound may be wider. Do not call every discrepancy a vocabulary failure. For a likely field restriction, name the searched field, the relevant text or missing metadata and the wider executed run if supplied. Show exactly which study was added and identify repeated hits separately from marginal gain. End with a concrete source check or query for each outstanding problem. Avoid describing coverage of the provided set as recall of the entire literature.

The scripts need Python 3 with no extra package for this route. They surface evidence for adjudication; confirm the meaning of author strings, date fields and changes to search syntax before declaring an identity or causal explanation. Respect the runtime budget and stop after verifying the required output.
