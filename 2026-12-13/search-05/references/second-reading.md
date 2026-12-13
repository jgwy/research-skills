# Independent reading and adjudication

The offline page is a handoff for a person who must check the scientific decision. It has no network dependencies. Keep the generated file with the protected source collection and the result. It contains excerpts. The command reads a supplied case.json, a completed result and the source files. It leaves the result in place.

```sh
python3 scripts/source_scan.py input --check output/result.json --review output/second-reading.html
```

A minimal illustrative result has a case identifier and an array of decisions similar to the following entry. In actual work use the client's required schema.

```json
{"case_id":"example","results":[{"study":"A","dimension":"design","judgment":"unclear","rationale":"The order of calibration was randomized. Sampling is unspecified.","evidence":[{"file":"report.txt","locator":"L2","quote":"The calibration order was randomized."}]}]}
```

An input may register each study's files under study_inventory using study and file or files. The reader_statements property may point to a JSON file with statement IDs, text and study IDs. A matching study and statement ID connects the original question to the judgment. Decisions recognized under common names such as judgement, verdict, decision, grade, rating and overall appear as rows. Other structures need direct case review. The quotation check accepts exact file or source_file, locator and quote entries. Use L7, L7-L9, $.section[0].value, p.4 or p.4 L3-L6 for a supported locator when the contract allows. PDF numbers count physical pages starting at one. PDF line numbers refer to pdftotext -layout output, counting blank lines. Text extraction may differ across tools. If extraction fails, inspect the original page or a legible scan with the alternate workflow.

1. Filter by study or inspect flagged passages. Locate any numerical qualification, population and nearby negation. The page displays the original source as evidence. A flag calls for inspection.
2. Write the independent interpretation before revealing the initial assessment. Identify the applicable design rule and the evidence that would change the conclusion.
3. Reveal the first decision. Record agreement, disagreement or insufficient evidence. Record the decisive passage, any arbitration and a checklist improvement if appropriate. Export decisions to a local JSON file. The review does not store drafts in the browser once a tab closes.
4. Pair the JSON with the same HTML file to resume. The importer compares case, study, decision positions and the quoted passages. If a decision changed, return to the revised source and issue a new review. Arbitrated findings remain separate from the source result.

The page matches literal source text. A small context window cannot resolve full study design, unit independence or a compound claim. A physical page check requires Poppler or a readable PyMuPDF text layer. A phrase repeated at the same locator is flagged for closer reading.

## Short source cards

A plain-text paragraph that starts with a bracketed key can also be cited as a unit. The card reader records the original line range, any stated printed pages and an explicit document ID from the inventory or a short Markdown heading. It reads the native anchor, source_key, paragraph_key and card_id fields and lists of anchors, source_keys, paragraph_keys and evidence_keys. Printed page numbers are compared only with that passage. Reused keys need enough file, paper or page information to disambiguate them. The lookup retains unresolved and ambiguous results for review.

A location match alone does not imply a verbatim quotation. The report lists total keyed citations, resolved positions, quotations, exact quotation checks and any conflicts separately. Where the first capital differs, it displays the actual words and asks for confirmation. A card containing both quotations and paraphrases warrants inspection of the exact author text. For a compound statement, the reader can review its individual decisions and their evidence positions separately.
