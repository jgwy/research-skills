---
name: weekly-skill
description: "Required for every 跨语言文献检索 (cross-language literature search) case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Profiles each view's language and version (original, translation, abstract-only, duplicate), groups views into works, checks glossary terms against the texts, runs per-language queries, counts each work once and aligns evidence."
---

# Cross-language known-item search (views -> works -> glossary -> per-language queries -> aligned evidence)

**Start here.** Read this whole file before any other tool call on the case, then follow the steps in order with
the bundled scripts (`/skills/weekly-skill/scripts/`). Do not hand-build the deliverables or write your own parser.

What the scripts provide: each file or record is a *view* with measured languages (title, opening
section, body separately, with the stopword / script evidence), DOIs and version cues; views are grouped into
*works* (identical text = exact duplicate; shared DOI; shared numeric content = same study in another language),
so counts are per work, never per file. Glossary terms are counted in the views of their language, so a literal
translation that the paper does not use is caught. Queries in each language are executed against every view, and
aligned evidence (original sentence <-> translated sentence) is verified verbatim on both sides.

## Hard rules for this run

- Use only `/input`. No subagents, no web search, no external translation API: you translate terms yourself
  (controlled translation, recorded in the glossary) and the scripts check them against the texts. Never claim
  coverage of languages, databases or studies that are not in the material.
- Budget: 64 model requests, 900 s; short replies. `xlang.py views` writes a first `result.json`; `xlang.py run`
  rewrites it after every change.
- A view's language is what its text is written in, not what the metadata or file name says; when they differ,
  record both. A translation and its original are two versions of one work: count the work once.

## Steps

1. `python3 /skills/weekly-skill/scripts/ingest.py`, then read the case instruction and questions
   (`python3 .../show.py --file case.json`): question ids, question language, target languages, what to return.
2. `python3 .../xlang.py views` -> table of views (V1..) with languages, DOIs, cues, work grouping (W1..) and a
   role guess. Check each guess against the text (`xlang.py show --view V2 --n 15`, `xlang.py grep 'translat|tradu'`).
   Then write `/app/work/version_labels.json` with one heredoc:
   `{"W4": {"views": {"V7": {"version": "original", "body_language": "es", "evidence": ["quote showing it"], "attribution": "authors / journal / DOI as printed"}, "V8": {"version": "author_translation", "body_language": "en", "evidence": ["Translated from the Spanish by the authors"]}}, "note": "how the versions relate"}, ...}`
   Versions: `original`, `publisher_translation`, `author_translation`, `abstract_only` (e.g. an English abstract of a
   non-English article), `bilingual`, `exact_duplicate_of_Vn`, `metadata_record`, `unknown` (say why). If the
   grouping is wrong (two different studies merged, or one study split), say so in `note` and explain from the text.
3. Glossary: `/app/work/glossary.json` =
   `{"terms": [{"concept": "drought tolerance", "type": "term|abbreviation|transliteration|local_name|broader|narrower", "forms": {"en": ["drought tolerance"], "es": ["tolerancia a la sequía"], "zh": ["耐旱性"]}, "source": "agent controlled translation; checked in V7/V8"}]}`
   Take target-language forms from the papers' own wording where they exist (grep for them). Then
   `xlang.py terms`: each form is `attested` (used by a view in that language), `attested_other_language_only`,
   `not_attested` (a literal translation the texts do not use: replace it or keep it only as a recall term and say
   so) or `no_view_in_this_language` (question-side term).
4. Queries: `/app/work/queries.json` =
   `{"questions": [{"id": "Q1", "question": "...", "question_language": "ja", "target_languages": ["es", "en"], "queries": [{"language": "es", "query": "(sequia OR estiaje) AND toleranc* AND (maiz OR cultivar*)", "from_terms": ["drought tolerance"]}, {"language": "en", "query": "..."}], "answer": {"work": "W4", "views": ["V7", "V8"], "full_text_language": "es", "statement": "short answer to the question with the value and its unit"}, "evidence_pairs": [{"claim": "yield loss 21%", "source": {"view": "V7", "quote": "verbatim original"}, "target": {"view": "V8", "quote": "verbatim translation/abstract"}}], "false_positive_review": [{"view": "V9", "matched_terms": ["yield"], "why_not_relevant": "..."}]}]}`
   Boolean syntax: AND / OR / NOT, quotes for phrases, `*` suffix wildcard; accents are ignored when matching.
   One query per target language per question; add a back-translation check in `notes` for high-risk terms.
   A query in language L uses only L's forms (no forms borrowed from another language), so its hits measure
   retrieval in L. Include the question language among the query languages (the glossary needs its forms too, even when no
   view is in that language: the run then records "no view in this language").
   Also give each question a `"literal_baseline": [{"language": "es", "query": "..."}]`: the query a dictionary
   translation of the same key concepts would produce (same AND structure as your controlled query, literal
   word choice instead of the papers' own terms; no stopwords or filler words). `xlang.py run` executes it next to your controlled
   query and records whether the literal version misses the answer or pulls in off-target works (the measured
   gain of the glossary). Every off-answer view a query hits must appear in `false_positive_review` (view, matched
   terms, why it is or is not about the asked concept); `run` warns about unreviewed ones.
5. `python3 .../xlang.py run` -> per question and language the views and works retrieved, whether the answer
   work was retrieved, verification of every evidence quote. Fix every `ERROR` (non-verbatim quote) and every
   warning you agree with (answer not retrieved by its own queries: fix the query).
6. `/app/work/notes.json`: `{"conclusion": "...", "per_question": {"Q1": "found W4 (original V7 + author translation V8); counted once"}, "terminology_findings": ["literal translation X is not used by the paper; the paper uses Y"], "back_translation_checks": ["..."], "version_conflicts": [{"work": "W4", "views": ["V7", "V8"], "original": "quote", "other": "quote", "note": "..."}], "limitations": ["..."]}`
   and `xlang.py run` a last time. Final reply: 3-5 lines.

## Rules that decide correctness

- Publisher XML (JATS) is read structurally: article title, own DOI (`article-id`), `xml:lang`, `article-type`
  (e.g. `translation`), translated titles and abstracts per language. Reference lists are dropped: a DOI the paper
  only cites never links two views into one work (`cited_dois_ignored` counts them).
- Language of a view = language of its body text; a non-English article with an English abstract is a
  non-English full text plus an English abstract (two languages, one version), not an English paper.
- Version evidence must be a quote (a sentence that states the version or the language of the text) or a
  measured fact (identical text hash, shared DOI, same numbers in both languages); otherwise `unknown`.
- Version check: for every work with two languages, compare every claim that both versions state, value by
  value and wording by wording; every mismatch goes into `notes.json` -> `version_conflicts` with both quotes,
  and an evidence pair compares two different views (two quotes from one file are not aligned evidence).
- Evidence alignment: the same claim in both languages with numbers matching (decimal comma vs point is the same
  number); a mismatch between original and translation is a version conflict to report, citing both quotes.
- Same words, different meaning: a hit that matches the query terms but is about another concept is a false
  positive; list it in `false_positive_review` with the reason (e.g. same abbreviation for another entity).

## Exceptions

| situation | handling |
|---|---|
| term has no established translation | use the source term + transliteration / description; mark `not_attested` honestly |
| language detection uncertain (short text, mixed) | record both guesses and the evidence; decide from the body |
| no translation tool / quota | not needed: controlled agent translation checked against the texts; say so |
| original not available (only a translation or abstract) | answer with the available version and state that the original was not supplied |
| original and translation disagree | report both quotes as a version conflict; do not pick one silently |
| exact duplicate files | one work, duplicates listed and excluded from counts |

## Output (`/app/output/`)

`result.json` (all `output_contract` keys + `case_id`; named sections `summary`, `results` (questions with
per-language runs and answers; works with versions), `evidence` (glossary with attestation, language detection
evidence, grouping links, translation method), `status`, `uncertainties`, kit-built `sources` and `change_records`), `crosslang_report.md`, `versions.csv`,
`glossary.csv`, `queries_and_hits.csv`. Recompute with `xlang.py run`. See `README.md`.
