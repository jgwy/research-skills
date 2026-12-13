---
name: literature-data-cleaning
description: Clean and reconcile numeric literature extractions, retain source-specific raw values, normalize units and produce editable observation and review tables.
---

# Literature extraction handoff

**First shell action — save the incoming occurrences.**

```bash
python3 /skills/weekly-skill/scripts/rows.py start
```

This writes `/app/output/result.json`, `lineage.csv` and `observations.csv` before interpretation. It prints the work order, detected columns, source passages and roles. Open the supplied policy and the specific source passages needed. Use these saved tables as your working deliverable.

**For narrative evidence, send a short batch per source.** Copy the source's own values and scientific identity. The script compares every occurrence, applies units and errors, keeps conflicting rows visible and links duplicate extractions. Each call saves the tables immediately. In this example one pulse source uses two unit spellings:

```bash
python3 /skills/weekly-skill/scripts/rows.py apply <<'EOF_BATCH'
{"aliases":["ms","millisecond"],"to":"s","scale":0.001}
{"anchor":"P3#timing","role":"duration","scope":"sensor A, run 4","value":"12.1 +0.4 -0.2","unit":"ms"}
EOF_BATCH
```

Use the file's own anchor and role exactly. Keep distinct experiments, conditions, roles and versions separate where scientifically justified. For authoritative equivalent versions, give the preferred one `"priority":0`. Optional `confidence` is a number in percent. A source defect can be declared with `{"anchor":"…","role":"…","review":"specific discrepancy in the cited passage"}`. Attach `{"meta":{"interpretation":"…"}}` to a batch for cross-source limitations. Missing, censored and signed quantities retain their distinctions. The comparator supports signed points, inequalities, symmetric and asymmetric errors; send intervals to the tabular route below.

**For a structured authority table and an exact ledger / analysis subset,** use the [projection recipe](docs/PROJECT.md) after the first save. It supports interval endpoints, decimal locales, transformation rules, custom headers and filenames. For PDFs, workbooks or source-specific detection limits the [extended route](docs/EXTENDED_CLEANER.md) has the extraction commands.

When contract aliases or source columns differ, see the [short field map](docs/FIELDS.md). Finish the required files and result fields directly. Deliver the saved paths and specific unresolved source issues.
