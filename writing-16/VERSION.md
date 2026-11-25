# Version and maintenance

- Skill: `research-translation-ledger`
- Version: 2.4.2
- Runtime: Python 3.8+ standard library; optional system tools listed in references/method.md

## Change notes

- 2.4.2: documentation wording and unused glossary entries only; no change to the checks that run.
- 2.4.1: `preserved_facts.key_claims_and_qualifiers` is built from the evidence map (conclusion / limitation rows with the
  verbatim source quote, scope words, strength in source vs text); `source_conclusions_and_limits_not_linked` lists the
  source's conclusion and limitation sentences without a link of their own; `build` prints unlinked limitations.
- 2.4.0: text directly under a heading is linked, audited and quoted; English number words and Chinese month numbers are
  traced; wider limitation markers; confidence levels are not audited as results; tables quoted by caption + header +
  matching rows; heuristic warnings reported separately from errors; every unlinked sentence listed in `evidence_map`;
  list items keep their own lines; priority facts count as carried when their numbers occur in the new text;
  `internal_id_in_text` ERROR.
- 2.3.0: fact checks `false_conflict`, `model_mix`, `unsupported_advice`; draft.md and notes.json written in one reply.
- 2.2.0: `init` and `count` print a length target; `must_keep_missing` is a warning.
- 2.1.0: `count` command (length vs window per section); build prints elapsed time; notes.json carries an audience profile,
  keep/compress/drop with reasons and a term lock; number records keep each source excerpt once per sentence.
- 2.0.1: links by numbers and own tags only; neutral wording for unused paragraphs.
- 2.0.0: the writer drafts `draft.md` freely plus a short `notes.json`; `build` links sentences to source paragraphs,
  audits, and builds result.json and the paragraph comparison.
- 1.x: plan-and-tag design; paged source digest, deterministic audit, compile to result.json, .md/.docx/.html and previews;
  from 1.5.0 the `baseline_check` for percentages and number records grouped per sentence.
