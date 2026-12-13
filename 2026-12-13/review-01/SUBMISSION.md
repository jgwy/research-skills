# A citation audit that connects each assertion to its source

## The task

An article can cite a real paper and still attribute the wrong quantity, population or direction to it. A reviewer must be able to check the manuscript wording against the supplied reference and identify what correction follows.

## Using the work

Run `python3 scripts/ingest.py` over the manuscript and references in the case, then use `scripts/scan.py` and `scripts/show.py` to locate candidate issues. For each checked assertion, relate the citing passage, reference entry and source content; record partial support or missing source material explicitly. `scripts/finalize.py` produces a citation ledger, `review_report.md`, findings and checklist CSVs, and the structured result. A scan hit needs confirmation in context before it becomes a finding.

## Revision-aware citation checks

The [worked example](examples/minimal/EXAMPLE.md) uses two invented survey reports with the same paragraph numbers. The corrected instrument offset changes the reported height by 1.6 mm while preserving the absolute-offset decision. A separate seasonal citation remains unresolved because only its bibliographic entry is supplied. A sortable CSV pairs each manuscript claim with the chosen source and edition.

With the earlier signed excerpt accidentally attached to the corrected edition, the original finalizer accepted the manuscript quote and reported completion. The new optional passage check identified the mismatch and returned a partial result. Restoring the corrected excerpt produced three verified source passages and one explicitly unresolved reference. This exercise checks the quotation and handoff workflow.

## Earlier observations

In an internal blind review on two development cases and a held-out case, the published workflow averaged 33.7/40 on result quality and the general agent 24.25/40. Two general-agent draws failed to produce an output. On a held-out case both unassisted outputs scored above the two assisted outputs. The December platform scored this release 78.00/100. [Platform result 146352](https://play.bohrium.com/api/attempts/146352)
