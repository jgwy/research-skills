# Field crosswalk (literature-search kit 1.4.0)

Crosswalk from the raw response fields to the record that `sk.py` writes. Generated from `sklib.FIELD_MAP`
(the same table is written into every result.json as `field_mapping`, restricted to the databases present).

## Rules

- missing = the database record has no value for the field; unknown = the field cannot be determined from any retained record (e.g. failed source); not_applicable = the field does not exist for that database
- precedence per field: crossref > europepmc > pubmed > openalex > semanticscholar > arxiv > publisher > local_document > generic > crossref_reference; the published version before its preprint
- year/date: publication date, not index date; index dates (created, firstIndexDate, created_date) are kept separately and used only for incremental tracking
- citation counts are per-database graph counts and are never summed or compared across databases
- identifiers are normalised: DOI lower-case without resolver prefix; PMCID upper-case; arXiv id without version

## Per database

### crossref

| unified field | raw source and semantics |
|---|---|
| doi | DOI |
| title | title[0] (+ ': ' + subtitle[0]) |
| authors | author[].family, given (author[].name = group/organisation author, listed last as '[group] ...') |
| year | year of date |
| date | published > issued > published-print > published-online > posted (Crossref 'published' = earliest of print and online) |
| venue | container-title[0] (institution[0].name for reports) |
| type | type (/subtype) |
| abstract | abstract (JATS tags stripped) |
| cited_by | is-referenced-by-count (citations known to Crossref only) |
| volume/issue/pages | volume, issue, page |
| references | reference[].DOI / unstructured |
| versions | relation.has-preprint / is-preprint-of / update-to / updated-by |
| index_date | created (first deposit); indexed = last re-index, not first appearance |

### crossref_reference

| unified field | raw source and semantics |
|---|---|
| doi | reference[i].DOI (often absent) |
| title | reference[i].article-title, else parsed from unstructured |
| authors | reference[i].author (first author only) |
| year | reference[i].year |
| venue | reference[i].journal-title |
| type | not given (a cited reference, not a database record) |

### europepmc

| unified field | raw source and semantics |
|---|---|
| doi | doi |
| pmid | pmid |
| pmcid | pmcid |
| title | title |
| authors | authorList.author[].lastName, firstName/initials (collectiveName); fallback authorString |
| year | pubYear |
| date | firstPublicationDate (earliest of print/electronic) |
| venue | journalInfo.journal.title / journalTitle; preprints: bookOrReportDetails.publisher |
| volume/issue/pages | journalInfo.volume, journalInfo.issue, pageInfo |
| type | pubTypeList.pubType[] (PubMed publication types) |
| abstract | abstractText (resultType=core only) |
| cited_by | citedByCount (citations from Europe PMC-indexed papers only) |
| versions | source=PPR marks a preprint; commentCorrectionList for errata/retractions |
| index_date | firstIndexDate |

### pubmed

| unified field | raw source and semantics |
|---|---|
| pmid | esummary uid |
| doi | articleids[idtype=doi] |
| pmcid | articleids[idtype=pmc] |
| title | title |
| authors | authors[].name ('Family AB') |
| year | pubdate |
| date | sortpubdate / pubdate |
| venue | fulljournalname / source (ISO abbreviation) |
| type | pubtype[] |
| volume/issue/pages | volume, issue, pages |
| abstract | not in esummary |

### openalex

| unified field | raw source and semantics |
|---|---|
| openalex | id |
| doi | doi / ids.doi |
| pmid | ids.pmid |
| pmcid | ids.pmcid |
| title | title / display_name |
| authors | authorships[].author.display_name (raw_author_name fallback) |
| year | publication_year |
| date | publication_date (earliest known) |
| venue | primary_location.source.display_name (may be a repository, not the journal) |
| type | type (OpenAlex vocabulary: article, review, preprint, ...) |
| abstract | abstract_inverted_index (reconstructed word order) |
| cited_by | cited_by_count (OpenAlex graph) |
| volume/issue/pages | biblio.volume, biblio.issue, biblio.first_page-last_page |
| references | referenced_works (OpenAlex ids, not DOIs) |
| versions | is_retracted |
| index_date | created_date |

### semanticscholar

| unified field | raw source and semantics |
|---|---|
| s2 | paperId |
| doi | externalIds.DOI |
| pmid | externalIds.PubMed |
| arxiv | externalIds.ArXiv |
| title | title |
| authors | authors[].name |
| year | year |
| date | publicationDate |
| venue | venue / journal.name |
| type | publicationTypes[] |
| abstract | abstract (may be elided) |
| cited_by | citationCount (Semantic Scholar graph) |

### arxiv

| unified field | raw source and semantics |
|---|---|
| arxiv | entry.id (version suffix vN kept apart) |
| doi | arxiv:doi (journal DOI when the author added it) |
| title | entry.title |
| authors | entry.author[].name |
| date | entry.published (v1 submission); entry.updated = latest version |
| venue | 'arXiv' (preprint) |
| type | preprint |
| abstract | entry.summary |

### local_document

| unified field | raw source and semantics |
|---|---|
| title | PDF/XML metadata or first long line |
| doi | first DOI printed in the document |
| references | DOIs printed in the text (weak edges) |

### generic

| unified field | raw source and semantics |
|---|---|
| any | common key names (title, authors, year, doi, journal/venue, pmid, ...) matched case-insensitively |

## Systematically missing fields

`sk.py coverage` counts, per database, how many parsed records carry each unified field (`field_fill_records`).
A field present in fewer than 20 % of a database's records (at least 3 records) is listed under
`systematically_missing_fields`: a property of that source or query, not of a single paper.

## Access, quota and authorisation (for live use; the kit itself is offline)

| database | key needed | public rate guidance | notes |
|---|---|---|---|
| Crossref REST | no | polite pool with a `mailto` parameter; back off on HTTP 429 | `rows` <= 1000, cursor paging |
| Europe PMC REST | no | no published hard limit; page with `cursorMark` | `resultType=core` adds abstracts |
| PubMed E-utilities | optional | 3 requests/s without an API key, 10 with one | esearch -> esummary/efetch |
| OpenAlex | no | polite pool with `mailto`; daily request cap | `per-page` <= 200, cursor paging |
| Semantic Scholar Graph | optional | shared unauthenticated pool, frequent HTTP 429; a key raises limits | `limit` <= 100 |
| arXiv API | no | about one request every 3 s | Atom XML; `opensearch:totalResults` gives the hit count |

Saved responses are replayed as they are: a 429/5xx file stays a gap (`status_notes.failed_responses`) and is
never retried or filled from memory.
