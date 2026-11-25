# Field dictionary (npkit 1.4.1)

Every field below is written by the agent (A), computed by the kit (K), or both (A+K). Kit-computed values are
reproducible from the source index; agent values are checked where a rule exists (see RULES.md).

## Assertion (one per nanopublication)

| field | by | type | definition | rules |
|---|---|---|---|---|
| id | A | string | stable local id (A1, A2 ...); a later batch with the same id replaces the earlier one | unique |
| statement | A | string | one atomic, independently true/false sentence in the source language | G1-G6 |
| gloss | A | string | the statement in the instruction language when it differs (e.g. Chinese) | optional |
| subject | A | string | the entity the claim is about, named as in the source | W-SUBJECT |
| predicate | A | enum | relation id from relations.json, direction subject -> object | E-PREDICATE, W-CAUSAL |
| object | A | string | entity, outcome or value | |
| qualifiers | A | object | measure, condition, population, value, unit, statistic, comparator, time, location | numbers checked by E-NUM |
| polarity | A | enum | positive / negative (null results, "not detected", "no difference") | W-NEGATION |
| modality | A | enum | asserted / hedged / speculative, matching the source's wording | W-HEDGE |
| claim_type | A | enum | finding, measurement, method, interpretation, limitation, background | W-SECONDARY |
| split_from | A | string | paragraph id + sentence of the compound source sentence | optional |
| support | A | enum | supported (default) / not_found (conclusion requested but not substantiated) | |
| uncertainty | A | string | why the assertion is uncertain or indirect | optional |
| confidence | A+K | enum | high / medium / low; the exported level is the kit's rule level (C1-C6), the agent's level is kept as agent_level | RULES.md C |
| confidence_basis | A+K | list | agent reason; plus "capped from X to Y by the structural rule: ..." only when the rule lowered the agent's level | |
| nanopub_uri | K | IRI | http://purl.org/nanopub/temp/npkit/<case_id>/<id> (temporary, unsigned) | |

## Evidence item

| field | by | definition |
|---|---|---|
| paragraph_id | A | id of the source block (organiser paragraph id, or kit id `<file>-p<page>-<n>` for PDFs) |
| quote | A | exact words from that block (minimal sufficient span) |
| type | A | direct / indirect / background_citation |
| figure_table | A | Table/Figure label when the span is a caption or table text |
| exact_text | K | the exact source substring matched (exported as the quote) |
| char_start, char_end | K | 0-based character offsets of exact_text in the block text (end exclusive) |
| sentence | K | sentence number(s) within the block (S3 or S2-S3) by the kit's splitter |
| section, page, file | K | from the index |
| verbatim_check | K | exact / loose (punctuation or spacing differs) / near (>= 0.85 similarity, flagged) |

## Provenance and publication info

| field | by | definition |
|---|---|---|
| source_metadata.<field> | K (+A via np_meta.json) | title, authors, year, journal, doi, url, version, material_version, paper_id, license, dates; each `{value, origin}`; null = not reported in the material. `journal` may be derived from a known DOI prefix / URL host (origin says "derived"); `version` is the paper's version, `material_version` the input's |
| paper_iri | K | https://doi.org/<doi> when a DOI is in the material, else the source URL, else a temporary IRI |
| created | K | UTC time of the build |
| generated_by | K | npkit version; assertions authored by the agent and verified by the kit |

## RDF layout (TriG / N-Quads / JSON-LD; identical quads)

```
<np>          a np:Nanopublication ; np:hasAssertion <np#assertion> ; np:hasProvenance <np#provenance> ; np:hasPublicationInfo <np#pubinfo>   (graph <np#Head>)
<subject-term> rel:<predicate> <object-term> ; rdfs:label ...                                                                   (graph <np#assertion>)
<np#assertion> npx:statement, npx:modality, npx:polarity, npx:claimType, npx:confidence, npx:qualifier_* ; prov:wasQuotedFrom <paper> ;
               prov:wasDerivedFrom <np#evidenceN> . <np#evidenceN> prov:value "exact text" ; npx:paragraphId ; npx:sentence ; npx:charStart ; npx:charEnd ; dct:isPartOf <paper>   (graph <np#provenance>)
<np>          dct:created ; prov:wasGeneratedBy ; dct:source <paper> ; npx:caseId ; <paper> npx:source_title/_authors/_year/_doi ...  (graph <np#pubinfo>)
```
Prefixes: np = http://www.nanopub.org/nschema#, prov = W3C PROV-O, dct = Dublin Core terms, rel/npx = local
namespaces under http://purl.org/nanopub/temp/npkit/. The URIs are temporary: sign and publish with nanopub tooling
(e.g. nanopub-java or the nanopub Python library) to obtain trusty URIs.

## result.json (reading-topic contract)

| key | content |
|---|---|
| case_id | as given |
| status | answered (0 errors, scope covered) / partial / insufficient_evidence / input_error, with status_reason |
| result | summary, source (metadata + origins), paper_iri, assertions (each inline: statement, gloss, triple, qualifiers, quote + locator, modality, confidence), predicate counts, coverage_notes, verification line, exports, schema |
| claims | full assertion records (kind = claim_type, evidence with location, source_id, location, confidence, confidence_basis) |
| uncertainties | agent items + not-reported metadata + not_found assertions + open QC findings + input notes |
| run_status, change_log | stage, kit version, seconds since init, qc_summary, serialisation_check, how a human takes over |
