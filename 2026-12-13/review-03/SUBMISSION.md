# Tracing a manuscript's conclusion back through its argument

## The task

A conclusion can quietly switch population, strengthen an association into causation, or depend on an unsupported step between sections. An author needs to know exactly which passage to revise and how the revision changes the argument.

## Using the work

Supply the manuscript and any sources explicitly included for review. Start with `python3 scripts/ingest.py`, then inspect `scripts/scan.py` candidates in their section context with `scripts/show.py`. Build a ledger of claims, evidence and reasoning steps. Quote the passages on each side of a mismatch, state the consequence and propose a sentence-level change. `scripts/finalize.py` exports the human-readable report, sortable findings, checklist and requested result. Resolve a numbered PDF subsection against its source page and paragraph locator. Where evidence is absent, identify the missing support.

The claim ledger tracks which source a supporting paragraph came from, traces its sentence and section, and returns ambiguous or unavailable support for review. A reader can distinguish the precise observed scope from a claim that reaches beyond it.

## Observed effect

In a six-draw internal comparison including a held-out PDF, all six assisted draws received a result score. Three of six unassisted draws failed to deliver. In one development case the unassisted agent reached 35.5/40, close to the assisted scores of 33.5 and 34.5 on that case. The December platform evaluated the published reviewer at 87.00/100. [Platform result 146356](https://play.bohrium.com/api/attempts/146356)


The new version was compared with the published programs on an original three-page instrument report, including seven numbered sections. It followed the measurement and its final interpretation to their respective sections. The prior locator labelled all passages as Introduction. Of five controlled review items, one valid scope qualification remained confirmed. Four problematic attributions were separated for review: a lost sign, a reversed excerpt, a repeated quotation with no usable locator, and an unverified secondary citation. These checks concern the review software's traceability. They are independent of any model-based assessment of the actual manuscript.


The candidate also routed a ledger entry pointing to a missing paragraph to needs_review while keeping the direct premise tied to the source page, section and sentence. This checks traceability, not whether every correctly anchored conclusion follows logically.

## One case-shaped editorial handoff

For a structured review, the entry now produces an indexed source view, supports group statistics and source-row counterexamples, and validates a single author-facing decision record against the requested fields. General audit checklists stay available for users who explicitly ask for them. Repetitions of the same review under several kit-specific headings are excluded from the standalone result, while the working receipt keeps manuscript locations. In a known-case replay the same seven scientific judgments retained 99/100 after projection, with every supplied passage located and the numerical extrema independently traced to their table rows. This review of saved model decisions demonstrates a delivery change. A new model run is needed to measure elapsed time or judge quality gains.

On an independent review of thirteen statements, the shorter workflow retained all thirteen target decisions and all thirteen original passages. The independent reader preferred the editing recommendations in this version. The remaining risk was transfer of a finding between sources or assumptions about independent repetitions. Confirm the source owner and assignment unit again before applying a proposed rewrite.
