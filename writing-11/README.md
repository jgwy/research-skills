# academic-translation-bilingual (学术翻译与双语写作)

An agent skill for translating academic papers between English and Chinese, producing an editable,
sentence-aligned bilingual deliverable whose facts are checked by code rather than trusted.

- Entry point for the agent: `SKILL.md` (recipe and rules).
- CLI: `python3 scripts/bt.py {prepare|glossary|next|check|fix|finalize|render|status|selftest}`; Python 3.8+ stdlib only.
  Optional: PyMuPDF/pdftotext/tesseract (PDF input), LibreOffice or PyMuPDF (PDF/PNG previews).
- Validation and limits: `docs/EVIDENCE.md`.
- Design and checks: `docs/METHOD.md`. Conventions: `docs/TRANSLATION_STYLE.md`. Term suggestions:
  `resources/term_bank.txt`. Worked example: `examples/minimal/README.md`.

What it adds over plain model translation:

1. Full coverage under a per-response token cap: the paper is cut into id'd units and fed in batches sized to the
   agent's tool-output limit; untranslated units are reported as pending, never silently dropped.
2. Traceability: every target sentence keeps its source id (paragraph#sentence) in every output, including a
   CAT-tool alignment file.
3. Verifiable fidelity: numbers, units, citations, formulas, hedges, negations, causal wording and locked terms
   are compared unit by unit; the QA report shows first-draft vs final error counts.
4. Accountable revision: every change after checking carries a reason and appears as a real Word revision;
   waived checks and translator doubts become a human-confirmation list.

Reuse: `btcore.py` is importable (`split_sentences`, `check_pair`, `term_candidates`), and
`bt.py --work DIR --out DIR prepare --case case.json` works on any case.json that points to a PDF, DOCX, HTML,
TXT or a material.json with paragraph ids.

License of bundled text: all files are original work for this skill; the example text is synthetic.
