---
name: research-library-manager
description: "Organize research files for a new workstation, preserve versions, reconcile accession changes and carry source-linked notes. Use for 科研资料库与文件管理, portable archives, inventory updates or archive recovery."
---

# Research file handoff

Read the requested destinations, original registers and access restrictions described in the work order, then inspect the actual input files. Never include credentials in a report or archive. Pick one route. The requested deliverable, permitted material and revision authority govern the choice.

**Prior file inventory or general document survey.** If a previous manifest defines stable file IDs, if the job requires changes.csv at the top level, or if the contents need to be extracted from papers and notes, follow [the document workflow](docs/COLLECTION.md). It preserves earlier identifiers for unique moves and assigns fresh identifiers to actual revisions. Use the current plan after a new inventory. Open the authorized, already generated archive for transfer.

**Custody catalog and portable records.** If the request supplies authoritative identities, editions, status or metadata and asks for an independently usable library, use the register workflow here. It can combine CSV, TSV, JSON, JSONL and SQLite tables and small inline lists. It writes an offline searchable handoff, original files, aliases, notes and selected readings, then compresses that actual completed tree into one ZIP. It preserves the declared source and edition even if two objects have identical bytes.

1. Inspect the registered paths and supplied access decisions. Distinguish who owns each record, what is released, what was superseded, and what must remain withheld. Compare duplicate content to the identity in its register. A later timestamp or matching filename cannot override a release decision. A missing record stays missing. Never substitute a neighboring file. Use an explicit state per record. Reserve `copy_of` for a registered backup in the mirror state. Two active owners can each adopt the same file independently. In that situation keep two current records, leave their backup and predecessor fields empty, and let the archive share the bytes. Look at the original CSV values, units and any relevant legacy notes before making a plan.
2. Write a compact JSON plan in the work folder. Use an array of objects for a small collection. The illustrative structure below uses invented filenames, quantities and identifiers. Change the actual sources and field names to those in the work order.

```json
{"folder":"archive","zip":"collection.zip",
 "sources":[{"id":"Prism","revision":"A","path":"first/trace.csv","state":"historical","register":"log L3"},
            {"id":"Prism","revision":"B","path":"final/trace.csv","state":"current","register":"log L5"},
            {"id":"Blank","path":"pending/blank.csv","state":"missing","reason":"Pending delivery per log L6"}],
 "aliases":[{"old_id":"Test 1","new_id":"Prism","basis":"register L7"}],
 "lookup":[{"where":{"band":"red"},"value":"level_mV","unit":"mV"}],
 "support":["release.txt"],"summary":"The approved second edition provides the current measurements."}
```

For a register with many rows, use a table mapping instead of individual decisions. For example, `"sources":{"file":"registry.csv","map":{"id":"sample","revision":"edition","path":"relative_path","state":"release","reason":"decision_note"},"state_map":{"approved":"current","replaced":"historical","closed":"withheld"}}`. Each map is output key to input field name. Extra mapped fields survive in the manifest. Read [portable options](docs/PORTABLE.md) for SQLite, aliases, annotation policy, folder choices and access. Supply only explicitly releasable whole documents in `support`. Do not place unrestricted alternatives to a withheld item in the support list.

For a recipient who needs named lookups set `"catalog_view":true` and add `"bookmarks":{"approved":"Record B","history":{"receipt":"Record A","revision":"1"}}`. The keys are the requested retrieval labels and the values are source IDs or unambiguous receipt and revision pairs. The index exports roles and relative paths in catalog.csv and bookmarks.csv, including a direct path for each authorized receipt. Describe any measured change and recovery action in the plan's `handoff` string. Put all required guides into the plan before delivery.

3. Run `python3 /skills/weekly-skill/scripts/portable.py /app/work/register.json`. The default output folder is /app/output. All original routes are relative to the archive. Read result.json, confirm required destinations and contract fields, check the observed readings against the input and inspect unresolved links. Use `fields` to include additional case-specific results. If another deliverable is needed inside the archive, complete it as part of the plan before packing. Preserve original bytes and authorization. Rerun a corrected edition under a new folder and ZIP name or in a fresh staging directory. Never offer a ZIP created before adding an important file.

Use `partial` with the precise limitation for unavailable data, unresolved conflicts or incomplete processing. Record external decision points separately from measurements. Keep handoff steps and file references usable without access to the ingestion machine.
