# Method, field dictionary, reuse

Version 1.2.0 (2026-11-12). Dependencies: Python 3.8+ standard library. Optional, used when present: `pdftotext`
(poppler) or PyMuPDF / pypdf for PDF text, `pdftoppm` + `tesseract` for OCR of pages without a text layer,
python-docx for .docx. Paths: input `/input` (override `EV_INPUT`), work `/app/work` (`EV_WORK`), output
`/app/output` (`EV_OUTPUT`). No network, no model calls inside the scripts.

## Pipeline

| step | tool | what it guarantees |
|---|---|---|
| index | `scripts/ingest.py` | every supplied source becomes addressable paragraphs (organizer ids kept; PDF ids carry the page); claims normalised from any list shape; skeleton result written |
| retrieve | `scripts/search.py` | candidates by BM25 over paragraphs + exact number matching; cue analysis of the claim (comparator, causal, scope, significance, negation, hedge, attribution) so every element gets a sub-judgement |
| judge | the agent, `SKILL.md` rules | decomposition, four-level verdict per sub-judgement, minimal quotes with stance, qualifier, corrected wording |
| check | `scripts/finalize.py` | quotes located verbatim (or after whitespace/case/punctuation normalisation) in the cited paragraph, wrong ids auto-corrected, sentence and page recomputed, verdict gates, number presence for supported numeric parts, claim verdict recomputed, conflicts listed with both sides |

Why the checker matters: the two failures the rubric names are false support (topic-related passage treated as
support) and missed support. The gates make a "supported" verdict impossible without a located supporting quote,
and an "insufficient_evidence" verdict impossible without a record of where the agent looked; numbers in a
supported numeric sub-judgement must occur in the quoted text.

## Field dictionary (result.json)

- `status`: answered (all claims judged, all quotes located) / partial (some claims not judged or checker errors
  left) / insufficient_evidence (no claim has evidence) / input_error (no readable source or no claims);
  `status_reason` says which.
- `result.claim_verdicts[]`: `claim_id`, `claim_text`, `verdict`, `rule_verdict` (aggregation of sub-judgements),
  `qualifier`, `subclaims[]` (`id`, `text`, `type`, `core`, `verdict`, `evidence[]`, `rationale`, `searched`),
  `conflicts[]`, `limitations[]`, `corrected_claim`.
- `evidence[]`: `source_id`, `pid` (paragraph id), `page`, `section`, `sentence` (s1 = first sentence of the
  paragraph), `quote`, `stance` (supports / contradicts / qualifies / context), `quote_check` (verbatim,
  verbatim_case, verbatim_normalised, verbatim_elided, not_found).
- `claims[]` (one evidence card per sub-judgement): `claim_id`, `subclaim_id`, `kind`, `statement`, `verdict`,
  `evidence`, `source_id`, `location`, `rationale`.
- `uncertainties[]`: `type` in not_reported_or_cannot_determine, source_conflict, limitation, quote_unverified,
  no_text_layer, source_missing, source_note, not_assessed; `detail`; `human_check` where a person should look.
- `validation`: checker errors, warnings, auto-corrections, timestamp. Also written to `verification_checks.json`.
- `evidence_cards.md` / `evidence_cards.csv`: the same cards for reading or spreadsheet review.

## Annotation guide (for building a reusable benchmark)

1. Two annotators judge each sub-judgement independently with the four-level rules in `SKILL.md`; disagreements
   are arbitrated by reading the minimal quote together ("would this quote alone force acceptance?").
2. Record for each claim: gold verdict, gold minimal evidence ids, and the trap type (number swap, comparator swap,
   significance flip, causal upgrade, scope extrapolation, secondary citation, cross-source conflict).
3. Score a run with: false-support rate (gold not supported, predicted supported), miss rate (gold supported,
   predicted insufficient), exact-verdict accuracy, evidence hit rate (predicted pid in gold ids), quote locate
   rate (`quote_check` != not_found).

## Minimal example

`examples/minimal/input/` is an invented one-paragraph-per-section source and one compound claim;
`examples/minimal/verdicts/X1.json` is the verdict file an agent writes; `examples/minimal/result.example.json` is
the output of `finalize.py` on it (an EXAMPLE, not a test-case result). Run it:

```bash
export EV_INPUT=/skills/weekly-skill/examples/minimal/input EV_WORK=/tmp/ev/work EV_OUTPUT=/tmp/ev/out
python3 /skills/weekly-skill/scripts/ingest.py
cp /skills/weekly-skill/examples/minimal/verdicts/X1.json /tmp/ev/work/verdicts/
python3 /skills/weekly-skill/scripts/finalize.py
```

## Benchmark

Validation notes, the synthetic trap set and its scorer: `references/benchmark.md`.

## Limits

- Retrieval is lexical; paraphrased evidence with no shared words can be missed, so the agent also runs `--q` with
  synonyms and reads results tables. Figures are judged only through captions and text; pixel values are out of
  scope. OCR text may contain character errors; OCR quotes are flagged by their paragraph kind.
- The verdict is the agent's judgement under fixed rules; the checker validates locations and consistency, not
  meaning. A literal quote match does not prove the semantic judgement is right.
- Out of scope: summarising, translating, or verifying claims against sources that are not supplied.
