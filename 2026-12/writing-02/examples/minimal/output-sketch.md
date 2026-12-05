# Illustrative output (SYNTHETIC EXAMPLE - not a real case result)

Input: `examples/minimal/case.json` + `material.json` (an invented seed-germination note).

```
$ python3 scripts/srcdump.py
INPUT FILES (file | kind | bytes | lines -> dump):
  material.json | material | 1323 | 4 -> /app/work/source/material.json.txt
[EX-P001] (Methods) Seeds were kept either in darkness or under a light cycle [1]. ...
$ python3 scripts/texbuild.py build && python3 scripts/texaudit.py
BUILD: OK | engine pdflatex | passes 3 | pages 1 | TeX Live 2023 | pdflatex(rc 0) -> bibtex(rc 0) -> pdflatex(rc 0) -> pdflatex(rc 0)
PDF: /app/output/main.pdf (1 pages) sha256 ..., unresolved ??/[?] in PDF text: 0
AUDIT: 3 tex, 1 bib entries, 2 labels, 2 refs, 1 cites; source numbers 6
findings: none
```

Files written by the agent (illustrative):
```latex
% sections/01-methods.tex
\section{Methods}\label{sec:methods}
% src: EX-P001
Seeds were kept either in darkness or under a light cycle~\cite{okafor2019}. The germination fraction is
\begin{equation}
  G = \frac{n}{N},
  \label{eq:germination}
\end{equation}
where $n$ is the number of germinated seeds and $N$ the number sown (Eq.~\eqref{eq:germination}).
Table~\ref{tab:1} gives the counts per regime.
\input{tables/tab-1}
```
result.json (abridged, illustrative): `{"case_id": "EXAMPLE-SYNTHETIC-01", "status": "complete", "deliverable":
{"main": "latex/main.tex", "pdf": "main.pdf", "requirements": [{"requirement": "germination fraction as display
math", "status": "met", "where": "latex/sections/01-methods.tex:5-8"}]}, "preserved_facts": [{"fact": "seeds
germinated in darkness", "value": "18 of 50", "source": "EX-P002", "manuscript": "latex/tables/tab-1.tex:7"}], ...}`
