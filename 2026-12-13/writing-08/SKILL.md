---
name: bilingual-term-library
description: "Build, audit or maintain a Chinese–English terminology release with stable IDs, cited passages, units, version history and independently reviewable changes."
---

# Deliver the terminology release

Use this workflow for building, auditing or maintaining the actual case, including an unfamiliar source packet. Select the case's input.json or case.json. Run the scanner once:

    python3 -B /skills/weekly-skill/scripts/release.py scan /input/case.json --work /app/work/glossary

The scanner accepts an explicit source index/history or a materials list, resolves a catalog's external text files, preserves their printed locators and preloads historical IDs. Check the counts and read only passages or files needed for the decisions. A catalog mirror can supply a useful locator; it belongs to the same work and edition. Distinguish an original quotation in a card from a card author's paraphrase of an external source.

## Decide the terms

Write /app/work/ws.json with a top-level library_version and rows. Each row has a stable term_id, action (keep, revise, merge, to_pending, add), zh, en, unit if applicable, definition, usage_boundary, aliases, status, status_reason and supports. Each support has source_id, excerpt_id, one short verbatim quote (or an empty quote for the whole indexed passage), support_type and concept_note. An old_evidence_id can carry a previously cited passage. Quotes must resolve inside the named source. State where an inferred bilingual match draws its equivalence from; separate the two senses of a homograph when the measured quantities, units or contexts differ.

Maintain each original ID. A merge names merge_into and retains the prior lookup form on the canonical row. If the forms overlap but the bilingual equivalents disagree, include a merge_basis object with source_id, excerpt_id, quote and reason linking the two senses. For a pending entry, write needed_evidence and the concrete reason it is unresolved. Distinguish old and new source editions and retain superseded evidence in history. Record request_answers for declared change requests using request_id, outcome, answer and term_ids. Preserve original source scope and factual limits. For larger cases, split the worksheet into two JSON files with rows and pass comma-separated paths.

## Publish the files locally

    python3 -B /skills/weekly-skill/scripts/release.py build /input/case.json /app/work/ws.json --work /app/work/glossary --out /app/output

This reads the case's **actual file contract**. Bare names such as terms.json go in /app/output itself. Relative or explicitly designated subdirectories are honored. A count or filename listed inside result.json is useful only alongside the actual file. The script writes all seven files, adapts lists/wrappers as declared, records old and new versions and returns a DELIVERED receipt with their paths. If a case specifies an additional artifact, write it at its requested location. Use one small worksheet patch to address any concrete outstanding check. End the run after the physical deliverables are in place.

If a custom case requires a specialized table and you have already generated a complete edition, use the same handoff without redoing the science:

    python3 -B /skills/weekly-skill/scripts/release.py deliver /input/case.json DIRECTORY_CONTAINING_SEVEN_FILES --out /app/output

## Meeting review

The compiler also writes review.html with searchable terms, pending cases, shared forms and evidence. An independent reviewer can export decisions locally. To retain actual review decisions with a version-checked receipt, run scripts/review.py RELEASE REVIEW_DECISIONS.json NEW_REVIEW_LOG.json. A changed term or passage is flagged for review. The real-document meeting example is in example/versioned-mode; the included statistics C01–C03 exercises retain their original input and source records. Do not claim a human review, model comparison or online literature search that did not occur.
