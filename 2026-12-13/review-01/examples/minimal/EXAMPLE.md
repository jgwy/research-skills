# Follow a corrected source through a measurement claim

The Cedar survey, manuscript and reference reports are invented. The first issue reported an offset of +0.8 mm. The corrected issue gives −0.8 mm under the same paragraph identifier. The manuscript cites the corrected edition but carries the earlier sign into its main result.

## Reproduce the handoff

Use Python 3.9 or later from the skill root. Choose a fresh demo directory so unrelated findings stay separate.

```sh
D=examples/minimal
export RV_INPUT="$PWD/demo/input"
export RV_WORK="$PWD/demo/work"
export RV_OUTPUT="$PWD/demo/output"
mkdir -p "$RV_INPUT" "$RV_WORK/findings" "$RV_OUTPUT"
cp "$D/case.json" "$D/material.json" "$D/cited-first.json" "$D/cited-revised.json" "$RV_INPUT/"
python3 scripts/ingest.py
python3 scripts/scan.py
python3 scripts/show.py --read --source R17-B
cp "$D/findings_EXAMPLE.json" "$RV_WORK/findings/b1.json"
python3 scripts/finalize.py
```

The supplied findings represent the human judgments for this worked example. For a new review, prepare these judgments from the new manuscript and sources. The scripts locate passages and produce deliverables.

## What to look for

Open the generated `citation_ledger.csv` or the [illustrative ledger](citation_ledger_EXAMPLE.csv). The grouped citation in the discussion yields two rows. The evidence boundary is different for each reference.

| Row | Judgment | Reason |
| --- | --- | --- |
| L01 | Supported | The supplied report identifies Cedar and dry weather. |
| L02 | Not supported | The sign in the cited revision is negative. |
| L03 | Partially supported | R17 documents the dry check only. |
| L04 | Undeterminable | The R18 title alone cannot settle rainy-period coverage. Request the station record and dates. |

The corrected height is 103.5 − (−0.8) = 104.3 mm. Both signs have magnitude 0.8 mm, so the 1.0 mm absolute criterion remains satisfied. The [review report](review_report_EXAMPLE.md) identifies the manuscript locations to change. The [structured example](result_EXAMPLE.json) also records the unresolved request.

For reuse, pin each available source quotation to its `source_id` and `pid`. Copy the whole signed quantity into a contiguous excerpt. If that passage cannot be located, check edition, location and text against the supplied source. A matching location establishes the quotation. The support judgment still depends on what the study actually measured.
