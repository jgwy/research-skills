# Deduplication rules (ck_cite.compare) - explainable merge criteria

Every compared pair is logged in `dedup_log.csv` with the rule, the evidence string (title similarity, first authors,
years, DOIs) and the final decision. Titles are compared after Unicode/accents/punctuation normalisation as token
Jaccard similarity (stop words removed; CJK as character bigrams).

| rule | condition | decision |
|---|---|---|
| D1 | same normalised DOI | merge |
| D2 | same arXiv id (version suffix ignored) | merge |
| D3 | one record is a preprint (arXiv/bioRxiv/medRxiv/*Rxiv, SSRN, Research Square, preprint DOI prefixes such as 10.48550, 10.1101), the other is not; title sim >= 0.70; same first author; years within 2 | merge; keep the published record, note the preprint DOI/URL; listed for confirmation |
| D4 | title sim >= 0.88; same first author (accent-insensitive, 5-letter prefix); years within 1 | merge |
| D4b | title sim >= 0.88; no authors on either; same year | merge |
| D6 | one Chinese and one English title; same year, volume and first page | merge (bilingual export of the same article) |
| D6b | Chinese/English titles; same year and first page | candidate |
| D5 | title sim >= 0.65; same (or missing) first author; years within 2 | candidate (version/edition?) |
| D7 | title sim >= 0.90 and same first author but different DOIs, neither a preprint | candidate (erratum, reprint, conference vs journal) |
| G1 | same first author and same year but title sim < 0.40 | **never merge** (different works; avoids merging namesakes) |

Agent overrides go into `decisions.json` -> `merge: [{"a","b","decision":"merge|reject","reason"}]` and are logged as
"agent decision".

Canonical record: highest completeness (authors, title, container, year, volume, issue, pages, DOI, publisher, URL;
+3 if not a preprint; +1 if from the manuscript's own list); when Crossref data exist and members disagree on
year/volume/issue, the member agreeing with Crossref wins. Empty fields of the canonical record are filled from other
members (non-preprint first) with provenance `Rn (file line)`; truncated author lists are replaced by a complete one
from another member or Crossref.
