# Answering questions in a research collection with retrievable passages

## The task

A convincing answer from a local library can combine text from the wrong revision or use a source the reader cannot inspect. A curator needs the supporting passage and an explicit record of unresolved parts of the question.

## Using the work

Provide the question set, documents, available metadata and access restrictions. Start with `python3 scripts/lib_open.py --mode qa`. Use `scripts/lib_find.py` to open the page or passage behind each proposed answer, record the source and any competing interpretation, then run `scripts/lib_save.py`. When the offline plan is provided, the saver exports `evidence-ledger/passages.sqlite` and a ranked-passage ledger. Restricted sources are kept out of that index. Missing evidence can be carried into the final answer as an uncertainty.

## Observed effect

The published revision averaged 54.2/55 over six internal runs. The earlier implementation averaged 54.5/55 on the same set. This comparison addresses whether restricting the exported evidence and generating it through the saver preserved QA quality. It does not measure performance on a larger or differently permissioned collection. The December submission scored 66.33/100. [Platform result 146512](https://play.bohrium.com/api/attempts/146512)

## Revisiting a collection

The published archive can now travel with a source snapshot. On a later import the ID of an unchanged or uniquely moved source follows its bytes. Revised content gets a new ID linked to its predecessor. The change ledger records departures, ambiguous duplicate identities and new material. The offline handoff page can be searched by old or current ID, relative path, category and permitted excerpt. A stale QA citation plan is detected before it can write results for the updated collection. On a two-edition handoff of real public NIST measurement data with illustrative filing changes, the published offline question-answering workflow reused three identifiers for unrelated content and accepted its previous plan. This revision had zero such reassignments and required a fresh plan. These are normal-entry-point observations with the same curated semantic assignments; end-to-end model and official score effects remain unmeasured.

The source-bound decimal calculator rereads precise numerical fields and their units and editions during the ordinary save operation. It replaces named calculation slots in the answer and its claims, and ships a provenance record for both operands. In an independently constructed two-edition optical spacing example (pipe-delimited and CSV sources), the main library workflow delivered an exact signed change of −3 × 10⁻⁸ nm and an explicitly rounded 22-significant-digit ratio with both original row references.

A separate model response copied the operands accurately but gave their difference three decimal orders too small. Rereading the two recorded editions and subtracting the original decimal values recovered the correct exponent. This is a deterministic correction to the calculation. It does not identify the intended editions if the record selection itself is wrong.
