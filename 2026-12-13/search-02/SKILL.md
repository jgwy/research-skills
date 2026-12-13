---
name: multi-database-merger
description: "Required for every 多数据库联合检索 case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts. Federates saved Crossref, Europe PMC, PubMed, OpenAlex, Semantic Scholar and publisher responses: cross-database field mapping, identifier and fuzzy title-author-year dedup with explainable merge evidence, field-level provenance and conflict records, per-database coverage and overlap, explicit gaps for unavailable, throttled or no-hit databases; writes result.json."
---

# Multidatabase literature reconciliation

Read `/input/case.json`. Identify whether the requested unit is a **citable document**, a study family, or a screening decision. An original journal article, a separately identified preprint, a correction notice, and a separately citable dataset carry distinct bibliographic identities even when they refer to one study. A family-level evidence synthesis can link them and choose a representative explicitly.

## Produce the bibliography first

For saved JSON search/lookup lists and CSV/TSV catalogs, call `python3 /skills/weekly-skill/scripts/document_catalog.py`. The first pass writes the actual `/app/output/result.json` and `record_map.csv`. It supplies one row per document with a native ID list, source locators per field, a typed relationship list, a separate unresolved queue and a receipt for each query or failed page. Each raw row has exactly one document or unresolved assignment. Every requested member ID must be an identifier visible in the input, including repository accession numbers. Keep separate fields for bibliographic identities, preferred versions, subject relevance, and subject-to-target relationship direction.

Read the case-linked output and the original raw items for exceptional fields. Verify that an extracted row count matches the actual source response. Inspect auxiliary material, source-query and pagination metadata, field values and any disputed identifiers. Extend the result in place for remaining case-specific requirements. Explicitly classify online publication, print issue, repository deposit and first-seen/indexing timestamps. Link each substantive judgment to a native record or field location. Preserve the machine-built document membership. A title-only row with ambiguous candidates remains separately addressable. Record linked identifiers missing from this snapshot as unobserved targets.

## Broader inputs and comparisons

When the input contains RIS, XML, original full texts, citation graphs, or asks for a ranked search or graph, use the [extended extraction and screening workflow](docs/EXTENDED_WORKFLOW.md). It also supplies source-specific query coverage and an offline HTML catalog. For such mixed cases unify membership from all supplied sources before issuing the final case result. The extended extractor's study clusters can intentionally merge versions: restore distinct document and study views when both are requested. Use saved responses offline; a live lookup requires an explicitly provided endpoint and permission. Make no inference about the unseen pages of a partially returned result. Finish once the complete case-specific deliverables are written and verified.
