# Validation and limits

## Checked by the kit (deterministic; `check` and `build`)
- Quotes: the named block must exist (BLOCK error) and each evidence quote must match its normalised text (QUOTE
  error); a near match (similarity >= 0.85) is only a warning.
- Citations of background and work items: reference numbers must exist (error); when the quote carries numeric
  markers, every listed reference must be among them (PRECISION error); a quoted block that does not cite the
  reference is a warning (CITE).
- Numbers of a ledger item with evidence must be in its quotations (NUM error; years and trivial numbers are skipped).
- Contributions need a quote that is not from the introduction only (abstract evidence is accepted; a number quoted
  only from abstract, introduction or conclusion is a SUMMARY warning); gap and contribution links must name ledger ids.
- Draft text: unknown tags, raw citations, untagged sentences about other studies, process language, generic filler,
  overclaims, and wording warnings (LISTING, WIDEN, STRENGTH, ABSENT, TYPE).
- Explicit case constraints (sections, length, counts). Coverage of the works the source cites in its introduction is
  reported, not enforced.
- Reference audit: cited but missing, placeholder DOI, duplicates, title vs citing sentence.

## Not checked
- Whether a paraphrase is faithful in meaning: the checks are lexical.
- What the cited papers themselves say: statements about them rest on the supplied paper's description.
- Reference metadata online; figure pixels.

## Known failure modes
- One item that bundles several works: split it, one item per fact.
- Too many works known only by title; limitations the source does not state; process language in the text.
- Length loops and polishing after a successful build: `check` prints LENGTH PASS/FAIL, build says when to stop.
- The kit logs corrections of supplied claims but does not decide which source wins: that is a SKILL.md rule.
- Retyping quotes is slow and error-prone: use seeds (`"from":["S7"]`).
- Two values of one parameter in the source can be overlooked: compare the passages listed by `design`.
- Section headings and reference lists in PDF or text input are recovered heuristically; scanned PDFs need tesseract.

## Tests
`sh tests/selftest.sh` (synthetic example end to end) and `sh tests/exceptions.sh` (nine scenarios: the unmodified example and eight variants).
