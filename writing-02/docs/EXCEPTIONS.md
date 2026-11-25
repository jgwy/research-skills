# Exception handling (prepare.py + apply.py)

| situation | input | behaviour |
|---|---|---|
| no text supplied | case.json only | digest prints "NO TEXT FOUND"; apply --final writes result.json with status `input_error` and the reason |
| non-UTF-8 encoding | Chinese draft.txt in GB18030 | decoded (utf-8 -> gb18030 -> big5 -> latin-1 fallback); 2 sentences segmented; lint flags priority and colloquial wording |
| Word draft | draft.docx | paragraphs read from word/document.xml without extra libraries |
| LaTeX source | sec.tex with \section, $math$, \si, \cite, \ref | heading kept, prose polished, commands/math gated, `polished_sec.tex` rebuilt in place |
| glossary rows conflict | two rows with opposite preferred forms | digest prints the conflict; no automatic replacement for that term; listed as a human-confirmation item |
| overlong input | 399 paragraphs, 26.5 K chars | 7 batches under the tool-output limit; SKILL tells the agent to finalize after ~600 s with status partial and list what was not reached |
| mixed languages (en + ja) | English draft with Japanese spans | English sentences segmented and edited; the scripts do not block edits to Japanese spans, the SKILL rule tells the agent to keep them verbatim |
| unknown sentence id in an edit | wrong id prefix | edit not applied, listed under problems, status `partial` with the reason |
| target genre not stated | no genre words | defaults to journal-article register and says so in the digest |
| suspected data error | p value above 1, negative chi-square | FLAG only; value kept; appears in human_confirmation |
| scripts fail | (by design) | SKILL fallback: write polished.md, a revision table and result.json by hand with the same keys |
