# Preserve uncertainty and source-specific limits in literature data

The spreadsheet and CSV cleaner preserves source identity, raw values, the signed unit conversion, and documented uncertainties. Below-detection observations stay outside point statistics. A numeric censoring bound requires a compatible limit statement from the same source and matching analyte or method. The normalized bound links to the original passage, and an ambiguous limit remains pending even if a different channel in the same article reports a convenient threshold.

On an independent optical measurement example the source reported 0.12 and 0.45 mg/L detection limits for distinct channels. The original release assigned the first limit to three channels. The revised cleaner recovered 120 and 450 µg/L for the named channels and left the unsupported channel's upper limit unknown. The quantified standard check retained 803 ± 16 µg/L. These are local tool observations.

## Direct delivery into a researcher's schema

The short projection route takes the supplied extraction and authority tables, an explicit source-defined scientific identity and a case-specific output mapping. It preserves raw fields and source locators, normalizes point, interval, limit and uncertainty quantities, compares them to the independently reported source, and selects one agreeing canonical record per observation. The complete ledger, analysis subset, exceptions and structured receipt are saved together under user-specified filenames. On a known previously failed exercise, a hand-authored format/rule map delivered 25 distinct extraction rows, including 18 canonical observations and 4 unresolved rows, and scored 100/100 on that fixture. No prepared case values or outputs are required in the reusable package.

## Delivering before interpretation is finished

A single intake command immediately saves every identifiable extraction with its source file, row, locator, original literal and original unit. Unreviewed rows remain visible. A curator can then enter a few source-backed observations at a time. Each update saves the verified table, member links, specific rejection reasons and structured result. An interrupted session can resume with its previous evidence.

On a local replay of a literature extraction batch, the initial command produced the complete 23-row intake without a hand-written input adapter. Three short groups of source-passage declarations produced 3, then 7, then 9 confirmed observations. Eight original occurrences remained in review, including a printed source-dimension conflict, incorrect uncertainty directions and a confidence mismatch. An explicit plan supplied the source readings and version precedence in this replay. Automatic interpretation of arbitrary scientific passages is outside the numeric comparator.

In a model-assisted rerun of that 23-row extraction, the workflow finished in nine requests and 266 seconds. In a separate exercise it preserved 17 extraction entries and 12 distinct scientific observations, including the direction of a measured rotation. The files had been written by the time the second session reached its time limit. The archival records permit inspection of the delivered data independently of session completion.
