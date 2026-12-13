# Portable research archives with source-aware index repair

## The task

Separate instrument runs commonly use the same filename for a measurement. When their indexes are merged, a link that still opens can silently point to a different specimen or instrument. The receiving researcher needs to follow each index offline and distinguish a missing record from a choice between plausible records.

## Using the work

Supply the file collection, original indexes, access instructions and folder or naming rules. Start with `python3 scripts/lib_open.py --mode organize`, inspect the proposed file groups, and record the organization plan. Run `python3 scripts/lib_save.py` to deliver verified copies, metadata, version relationships, a crosswalk and the archive. Each resolved entry in a repaired JSON index points from its own directory to the delivered file. Indexes with identical basenames keep their source-directory identities. The crosswalk records ambiguity and missing references, including candidates for manual investigation.

## Observed effect

A synthetic two-instrument handoff included four identifiable references, one ambiguous filename and one reference to an absent directory. Using the same inputs and semantic plan, the earlier release made two correct routing decisions out of six and silently linked all entries to one instrument. The revised workflow made all six intended decisions. The three repaired JSON indexes and the crosswalk could be opened from the resulting archive. All four resolved links led to the intended delivered measurement. This exercise checks the filing and recovery tools; the new release has no blind model-replay score. The earlier release received 60.33/100 in the December competition. [Public platform record](https://play.bohrium.com/api/attempts/146489)

## Revisiting a collection

The published archive can now travel with a source snapshot. On a later import the ID of an unchanged or uniquely moved source follows its bytes. Revised content gets a new ID linked to its predecessor. The change ledger records departures, ambiguous duplicate identities and new material. The offline handoff page can be searched by old or current ID, relative path, category and permitted excerpt. A stale archive plan is detected before it can write results for the updated collection. On a two-edition handoff of real public NIST measurement data with illustrative filing changes, the December 10 source-aware organizer reused three identifiers for unrelated content and accepted its previous plan. This revision had zero such reassignments and required a fresh plan. These are normal-entry-point observations with the same curated semantic assignments; the official effect remains unknown.


## Portable handoff

A separate catalog route resolves accession changes, original versions and reader notes before creating the ZIP. A constructed instrument archive had three signed retrievals, a separately withdrawn measurement, an absent accession and three legacy annotations. One note followed a unique record to the current edition. A changed reading stayed on its original edition for a reviewer, and a third remained attached to withdrawn evidence. The new archive contains the restored notes, original database, custody records, relative file routes and the readings. The local result remains partial because of real limitations in the supplied collection.

## Independent use of a shared file

The catalog distinguishes the scientific role of a receipt from the stored file. Two current users can share one immutable object and retain independent custody. A backup has an explicit link to its source, while an earlier edition retains a distinct history link. On a two-station exercise a shared protocol was previously mislabeled as a backup despite both stations having adopted it independently. The revised handoff kept both current records, stored one set of bytes and retained a separate verified backup for a different observation. All five named recipient lookups resolved in the relocated archive.
