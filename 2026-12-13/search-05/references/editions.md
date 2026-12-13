# Preserve the reader's page basis

A reviewer holding an extract may see three positions for the same paragraph. The first is the page in the supplied packet, the second is its physical position in the original PDF and the third is the page number printed on the article. A named paragraph or source-card key remains useful when the original is an agency update or structured record.

Prefer an explicit source ID, a filename and one unambiguous locator. Preserve the requested key and retain any second locator in an additional field only when allowed. Illustrative evidence record for an excerpt, with fictional names and values:

```json
{"source_id":"Optics","file":"Optics-pages.pdf","locator":"packet page 2, physical page 5, printed 418","quote":"measurements from two independent benches"}
```

The source checker accepts a supplied page-map.json or page_map.json keyed by source ID. Each value is a list of rows with packet_page, physical_page and printed_page as available. A source ID matches an unambiguous filename stem or a stem with a short suffix like -pages. Ambiguity needs explicit resolution. If necessary, create a local correspondence document from the supplied records using a mapping of this form:

```json
{"Optics":{"file":"article.pdf","pages":[{"packet_page":2,"physical_page":5,"printed_page":418}]},"Notes":"update.md"}
```

Run `python3 scripts/source_scan.py INPUT --check OUTPUT/result.json --documents WORK/documents.json`. To hand off a second reading when requested, add `--review OUTPUT/read.html`. Do not infer a missing page correspondence. For a complete PDF, use a physical page such as p.4. Physical page numbers start at one. Printed folios require a documented mapping.

A joint locator must agree in all specified coordinates. A plain page number can be ambiguous in an excerpt. The checker inspects the pages consistent with the recorded number and asks for the basis when more than one plausible page has the same quote. It normalizes font ligatures and line wrapping while preserving signs, units and digits. For modest supplied packets, a unique match elsewhere in the same paper produces a suggestion only. Review its context and update the original decision if warranted. The exported reader file leaves unresolved references visible.

Text layers can omit mathematics, legends and symbols. A missing hit needs visual inspection when the source is legible. The program never uses a different study to supply a missing phrase. A recorded uncertainty should distinguish unavailable evidence from a demonstrated reporting or design problem.
