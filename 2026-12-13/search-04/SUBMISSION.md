# Auditing which known papers a literature search missed

## Research task

A reviewer may know that a key study is missing without knowing whether the database lacked it, the search terms ruled it out or the retrieval failed. Those causes call for different next searches.

## Using the work

For a tabular bibliography plus a multi-run JSON export, start with `python3 scripts/snapshot.py REFERENCES RUNS --out OUTPUT`. The script preserves source row and retrieval IDs, exclusion records and all overlaps. It bounds unresolved identities by a one-to-one assignment across retained records. For separate database responses, provide the reference set, each saved search response and the query/window used. Run `python3 scripts/ingest.py`, draft the search plan with `python3 scripts/coverage.py init`, then run `python3 scripts/coverage.py run` after reviewing that plan. The hit matrix records each reference/run pair. The miss ledger preserves matching evidence, filters, date coverage and source failures. Supplementary runs keep their own denominators, so a recovered record counts once. Claims about misses apply to the supplied reference set.

## Measured effect

A paired confirmation of the underlying coverage workflow measured 38.6/43 across four runs, versus 34.6 across five runs with its predecessor. The published package subsequently removed illustrative wording from the instructions. Earlier comparisons showed that a completed unaided run could match the toolkit on an individual case. Reviewers can inspect the actual recovery by comparing `hit_matrix.csv`, `miss_ledger.csv` and `supplementary_log.csv`.

The published implementation received 74.67/100 in its December replay. [Public evaluation record](https://play.bohrium.com/api/attempts/146367).

## What the retained pages establish

Keep the independent eligible reference denominator fixed. For every database, preserve the number of saved records, reported total and execution status. After coverage.py run, read retrieval_bounds.json and the report headline. Confirmed identities in retained pages provide the lower count. Remaining page slots and unresolved matches give a conservative upper count; citations may duplicate across runs. Local simulations never increase observed retrieval. When the entire requested scope lacks a response, its coverage is unobserved. If all rows were supplied but the source lacks a total, use `complete_response:true` only with explicit evidence that the response is complete. The fraction of hits within the deposited pages remains separately available.

A fixed three-paper reference list and an incomplete saved result originally gave a single coverage of 1/3. With a total of two records and one saved positive, the revision correctly bounded full retrieval between 1/3 and 2/3. With a failed-only request, the previous pooled headline was 0/3 and the revision left point coverage unobserved. Measurements refer to this matched offline exercise. The revision has no official platform score.


On an independently constructed bibliography and saved-search dataset, the previous assisted run split one response file into multiple temporary exports. That split lost source identifiers, first-online year and explicit page-completeness metadata. An identity-only ceiling was subsequently inflated by an unavailable request. The revised reader used the original files directly and preserved the observed overlap, retained a work with restricted full-text access, and separated an unresolved returned identity from an item absent from the saved records. The resulting identity bound changed appropriately when the inaccessible request was considered in a separate full-retrieval view. This is a controlled replay of an existing case with analyst-written interpretation. A distinct experiment is needed to measure the new model workflow.

## Reconcile separate bibliographic and retrieval files

For linked tables the reviewer supplies scientific eligibility and source-specific diagnostic judgments once. The reader resolves bibliographic keys across the original files and uses the same work identifiers for every coverage set. It retains seed identifiers for deduplication, source identifiers for citations and a separate record of unselected retrieval alternatives. The inventory fraction, within-source recall and predicate capture use different reference populations. A controlled replay recovered the actual indexed publication list, corrected a denominator that included unrelated inventory rows and preserved the residual omission after applying the budget.
