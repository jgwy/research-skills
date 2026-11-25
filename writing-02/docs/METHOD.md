# Method: what the skill adds to a base agent, and its boundaries

## What a base agent does not do reliably
- Finish: rewriting and documenting a long text in one pass may not end within a time limit.
- Keep facts fixed while rewriting: nothing checks numbers, citations or claim strength.
- Explain each change at sentence level in a form a third person can audit.

## What the skill does
1. Segmentation with stable ids (`<paragraph>.S<nn>`), batches under the tool-output limit, lint hints per sentence
   (agreement, articles, spacing, colloquial / promotional / Chinglish lists, Chinese register and punctuation).
2. Minimal sentence edits written by the model in a fixed block format (NEW, TYPE, WHY, FLAG, ACK). A suspected data
   error is FLAGged, never fixed.
3. Conservation gates (deterministic, `scripts/plcore.py`), run on every edited sentence:
   - HARD: numbers with units, citation markers ([3], [93-97], author-year, \cite), figure/table/equation pointers,
     math spans, LaTeX commands, loss of negation. A violating edit is reverted at --final.
   - SOFT: hedges vs boosters, causal vs associative wording, quantifier classes (ALL/MOST/MANY/SOME/FEW/ONLY),
     statistical terms. Allowed when declared (TYPE strength -> human-confirmation item, unless the
     instruction forbids changing claim strength) or acknowledged (ACK with a reason).
4. Glossary-driven consistency: conflict detection between glossary rows, automatic replacement of forbidden variants
   for non-conflicting rows (logged and gated), drift detection (hyphen/space/case/US-UK), abbreviation first-use checks.
5. Rewrite and review are separate channels: the model edits, the scripts verify; the model never grades itself.
6. Output: the complete polished text inside result.json, per-sentence revisions with reason and word diff, evidence
   entries (locator + verbatim source sentence + polished sentence + check result), per-fact preservation list,
   format-preserving rebuild of .md/.txt/.tex drafts, DOCX/PDF/PNG previews.

## Boundary vs existing tools
| tool | what it does well | what this skill adds |
|---|---|---|
| general chat model alone | fluent rewriting | bounded batches, machine-checked preservation of numbers/citations/claim strength, auditable per-sentence log |
| grammar checkers (rule-based) | spelling, agreement | genre register, Chinese text, glossary enforcement, meaning-carrier gates, author queries |
| CAT / translation tools with termbases | term consistency in translation | conflict detection inside the glossary, strength and negation gates, polishing of non-translated text |
| LaTeX editors | syntax, compilation | wording edits that never touch commands, math or keys (LaTeX command gate), source rebuilt in place |
| human copy-editor | judgement, style | speed and a complete, checkable record; the skill leaves judgement calls (FLAG) to the human |

## Known limits
Lexical gates miss paraphrased hedges outside `resources/lexicon.json`; sentence splitting can mis-split unusual
abbreviations (merge ids S02+S03 to compensate); fluency still depends on the model.
