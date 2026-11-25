# Cross-language known-item search skill

Purpose: answer known-item research questions across languages over a finite set of supplied document views
(original articles, publisher translations, abstract-only records, duplicates), reporting for every hit which
language and which version it is, counting each study once, and aligning the evidence between languages.

## Files
- `SKILL.md`: agent procedure (start here).
- `scripts/srclib.py`, `scripts/ingest.py`, `scripts/show.py`: inventory and parsing (PDF, XML/HTML, text,
  Crossref / Europe PMC / OpenAlex JSON, RIS, BibTeX, CSV); stdlib language identification (script ranges for
  zh / ja / ko / ru; stopword profiles + diacritics for en / pt / es / fr / de / it); boolean query evaluator.
- `scripts/xlang.py`: `views` (view profiles, work grouping, role guesses), `terms` (glossary attestation),
  `run` (per-language retrieval, work-level dedup, evidence-pair verification, deliverables), `grep`, `show`.
- `examples/minimal/`: invented two-view example (Spanish article + English abstract), queries, output (EXAMPLE).

## Method
1. View profile: languages of title, opening sentences and body measured separately with evidence; DOIs found in
   the text or metadata; cues for translation ("translated from ...", "versión original",
   "tradução") and abstract-only status; normalised-text hash.
2. Work grouping (union-find): identical normalised text (exact duplicate), shared DOI, or shared numeric content
   (>= 4 numbers with >= 50 % overlap, or >= 3 with >= 75 %; decimal comma = point). The agent confirms or
   corrects version labels with quoted evidence.
3. Glossary: concept -> forms per language with type (term, abbreviation, transliteration, local name, broader,
   narrower). Each form is counted in the views of its language: attested / attested in other language only /
   not attested (literal translation the papers do not use) / query-side only.
4. Retrieval: one boolean query per question and target language, run on every view (title, opening, body;
   accent-insensitive, suffix wildcard); hits aggregated to works so translations and duplicates count once.
5. Literal-translation baseline: per question the word-by-word query is run beside the glossary-controlled
   one; the result records whether the literal version misses the answer or adds off-target works. Off-answer hits
   of every query must be reviewed as possible false positives (same words, other concept).
6. Publisher XML (JATS): title, own DOI, xml:lang, article-type (translation), translated titles/abstracts are read
   from the markup; reference lists are dropped so cited DOIs never merge two works.
7. Evidence alignment: claim-level pairs (original quote <-> translated or abstract quote) verified verbatim in
   both views; numeric disagreement between versions is reported as a version conflict.

## Standalone usage
```
SK_INPUT=examples/minimal/input SK_WORK=/tmp/w SK_OUTPUT=/tmp/o python3 scripts/ingest.py
SK_INPUT=examples/minimal/input SK_WORK=/tmp/w SK_OUTPUT=/tmp/o python3 scripts/xlang.py views
cp examples/minimal/queries.example.json /tmp/w/queries.json
SK_INPUT=examples/minimal/input SK_WORK=/tmp/w SK_OUTPUT=/tmp/o python3 scripts/xlang.py run
```
Python 3.8+, stdlib only.

## Run records (`scripts/runlog.py`)

Every `result.json` carries three top-level lists, built by the kit from files and logged events (nothing to write):
`sources` (every input file: sha256 prefix, role, the query and date it states, record count, use), `uncertainties`, and
`change_records` (edits of glossary / queries / version labels between two kit runs, version labels that differ from the script guess, collapsed duplicates, reviewed off-answer hits). Rows state object,
before, after, reason, who (agent / kit rule / kit check) and the run step. An empty `change_records` means that no
such event happened. The lists are cut to a byte budget and are never dropped by the size cap; the full lists are in
`run_records.json`. A contract key that asks for one of them by name (for example `change_records`) gets the same rows;
content the agent wrote for such a key stays, and the kit rows then sit under `kit_<name>`.

## Limits
No live multilingual database and no machine-translation service: translation is the agent's own, recorded and
checked against the texts. Language identification is heuristic for short texts (it reports its evidence).
Grouping by numbers can merge two reports of the same dataset; the agent must confirm every group.
