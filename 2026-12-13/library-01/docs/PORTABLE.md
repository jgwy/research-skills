# Portable register options

Use Python 3.10 or later. The portable command uses the standard library. Read the source registry without changing input bytes. Each staged file must be authorized for the recipient. Unrequested source directories are never copied automatically.

## A source table

A source list can also take an object with `file`, optional `key` for a JSON array, optional `table` for SQLite, optional exact field values under `where`, and `map` from output keys to column names. `defaults` sets constant fields. `state_map` translates source labels. Inline `additional` rows may supply records from another register. Use the same table specification or inline arrays for `aliases` and `notes`.

Each record has id, path, state and, where relevant, revision, register and reason. Include category, owner, title, dates, lineage, applicable permissions and any original identifiers required by the task. Use `destination` to give an explicit relative path starting with files/. Keys for an unavailable item can use an empty path. Place every denied source in the withheld state. Use review only for **releasable historical copies** whose scientific disposition is unresolved. Use missing for an item not delivered. Neither of the first two unavailable states copies source bytes.

- Current is the authorized edition. Historical and withdrawn objects remain available for audit only. Mirror means a verified identical duplicate of the specified source and revision. It does not create an extra current measurement.
- Set `deduplicate:false` to preserve separate physical copies. The default shares identical bytes while retaining all source rows. For per-owner access boundaries exclude prohibited material or produce separate authorized releases.
- A later explicit withdrawal applies to the entire matching source and revision. Optional `states` overrides by id and revision can restrict a record to historical, withdrawn, withheld or review. Multiple incompatible current candidates require reconciliation.
- Provide alias edges as old_id, new_id and basis. Cycles and divergent aliases require a custodian. Aliases concern identity. Revised content belongs in a separate record.
- In notes, map note_id, source_id, revision, quote, body and policy from the original data. Use pinned for a fixed annotation. Use follow_unique only for authorized migration of an exact plain-text record line. The original and current source must each contain the quoted line exactly once. A changed, ambiguous or lost anchor stays pending. A SQLite example is `{"file":"reading.db","table":"notes","map":{"note_id":"number","source_id":"accession","revision":"edition","body":"message","policy":"mode","quote":"line"}}`.
- Lookup items use `ids` to select canonical sources, `where` for exact CSV or TSV string conditions and `value` for a column name. Declare the original unit in `unit`. Values are never silently converted. By default only current and historical holdings are queried and the response labels each edition. Request an explicit review if a needed match is absent.
- Support copies only the explicitly listed original files. Omit any register or database with unreleasable fields. Use the mapped fields to retain an authorized subset. The access text appears in README.md.
- The released archive is portable. Extract the ZIP into a new empty folder, open handoff.html, search for a current or former identifier and open the record in its relative location. The outer result.json reports the archive name, editions, actual lookups and pending decisions.

This route takes explicit source decisions. It does not interpret a handwritten attachment, merge conflicting ownership, or determine whether an unpublished work is available to the recipient. Those decisions require the relevant records.

## Logical records and file sharing

Provide the role of a record independently of its file name or digest. For an adopted record use current, including when another owner uses the same original bytes. A mirror is a designated backup. Its copy_of refers to the backup's original receipt, optionally qualified by target_revision. The resolver verifies matching bytes. A version can name a previous receipt, while a provisional derivative stays outside current results. The review state with role provisional describes an authorized proposal. An explicit link between current records is not automatically inferred. A supplied backup tag on an independently current item is retained for inspection in the full manifest but excluded from the backup column. Unavailable items retain only metadata and recovery directions.

A catalog view adds package, catalog, handoff and issues fields. Bookmarks add lookups. The CSV files contain direct member paths relative to the archive root, even when two entries resolve to a single stored object. Any unresolved or ambiguous requested bookmark must be addressed before finalizing. Do not redistribute restricted data through support files.
