# Classifying a mixed research collection with reasons for each label

## The task

A collection often contains overlapping topics, broad labels and documents whose headings are ambiguous. Anyone maintaining the taxonomy needs to see what text supported a category and which items still need a human decision.

## Using the work

Supply the files, taxonomy and classification rules. `python3 scripts/lib_open.py --mode classify` inventories metadata and extracts readable content. Use `scripts/lib_find.py` to examine ambiguous terms, then record the chosen labels, alternatives and evidence in the plan. Run `scripts/lib_save.py` to export the result and manifest. For a rule-by-rule offline decision ledger, fill the supplied `templates/offline.json` and let the saver build it from permitted sources. Flag unreadable inputs and abstain when the evidence is insufficient.

## Observed effect

Six internal runs with the released version averaged 35.2/40, against 35.5/40 for its predecessor, with no failed runs in the released arm. The reason for retaining the update was controlled handling of restricted passages and generation of the final record from the plan. The comparison supports similar classification quality with those changes. The December platform result was 63.67/100. [Platform result 146490](https://play.bohrium.com/api/attempts/146490)

## Revisiting a collection

The published archive can now travel with a source snapshot. On a later import the ID of an unchanged or uniquely moved source follows its bytes. Revised content gets a new ID linked to its predecessor. The change ledger records departures, ambiguous duplicate identities and new material. The offline handoff page can be searched by old or current ID, relative path, category and permitted excerpt. A stale classification plan is detected before it can write results for the updated collection. On a two-edition handoff of real public NIST measurement data with illustrative filing changes, the published category workflow reused three identifiers for unrelated content and accepted its previous plan. This revision had zero such reassignments and required a fresh plan. These are normal-entry-point observations with the same curated semantic assignments; end-to-end model and official score effects remain unmeasured.

## Keeping the parent of a supplementary release

A separately authored archive exercise included two data editions, a paper, a later correction notice, a preprint and an exact mirror. One model delivery had preserved the replacement history, the classifications and all four requested searches but omitted the article links for both data editions. The relationship reader returned both omitted links for review. After checking the two source headers, the corrected catalog could retrieve the parent from either edition. A replacement link describes revision history. The article relationship remains useful even when an earlier attachment is retained as historical.
