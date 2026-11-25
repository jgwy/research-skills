# Validation and limits

## Checked by the kit (deterministic)
- Numbering, numeric systems: the rendered text is parsed again; order 1..N by first appearance, every listed work
  cited (works kept as uncited at the end excluded), unresolved citations counted. Author-year systems: only
  unresolved citations are counted. A list-only product has no order to prove.
- Wording: text outside citation markers is compared with the input; unrecorded changes are reported (CHECK) and do not
  change the status.
- Duplicates: rules D1-D7 and guard G1 (`reference/dedup_rules.md`), one logged decision per matched pair; pairs are
  compared only inside groups of at most 60 records that share a key (DOI, first author, title words, year + page).
- Reference integrity offline (`ck_audit.py`): DOI structure, DOI-year and volume-year conflicts, DOI on another
  journal, one DOI on different titles, missing fields, cross-source conflicts.
- Draft mode: one evidence row per sentence, verbatim material sentence, EVIDENCE FLAGS for numbers and works that the
  quoted sentence does not carry.
- Optional Crossref lookup (time-boxed); with no network every record is reported as "not verified online".

## Not checked
- Whether a cited work supports a sentence: these verdicts are the agent's, at title/abstract level unless the case
  supplies full texts. Unreviewed citations are reported as such.
- Full text of cited works; styles other than GB/T 7714, APA 7, Vancouver and IEEE.

## Known failure modes
- Claim verdicts too lenient: a citation on another subject can be rated `partial` or `supported`. `show` tags
  low-overlap citations and `build` asks for a per-record second look.
- An edit that does not match the original text is an EDIT ERROR: correct it once, then leave it as an open item.
- One oversized decisions file can be cut off: write it in parts (`decisions_claims1.json`, ...).
- Rebuilding more than the case asks for: set `scope` or `draft`.
- Reference-string parsing is heuristic and may misplace a field; `refs` shows every parsed field.
- No usable material gives `failed`. No records, many unresolved citations, a failed numbering check, an edit that did not apply, a style
  outside the four in decisions.json, or a recognised request for an unsupported style gives `partial`, also when
  decisions.json names a supported style.
- A style request is recognised by name (Chicago, MLA, Turabian, Nature, Science, ACS, AIP, Elsevier Harvard, Cell,
  Springer, AMA 11). Other names are not recognised, and neither is a request that also names a supported style. When
  decisions.json sets a style, Nature, Science, ACS, AIP, Cell and Springer count only next to a style word.

## Self-test
`bash tests/selftest.sh` runs the synthetic example end to end and checks the status of unsupported and supported
style requests.
