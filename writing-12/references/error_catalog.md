# LaTeX error catalog (symptom -> root cause -> fix)

`scripts/texbuild.py build` classifies each log error into one of these classes (field `class` in
`/app/output/build/build_report.json`). Fix the first error of each file first: later errors are often cascades.
Compile with `-file-line-error` so every error carries `file:line`; `l.N` in the log is the line where TeX
noticed the problem, the cause can be earlier (an unclosed brace or environment).

| class | typical log message | root cause | fix |
|---|---|---|---|
| missing_package | ``File `siunitx.sty' not found`` | package not installed (no network to install) | remove it; replace its commands (table below); or ship the .sty only if the case supplied it |
| missing_file | ``File `map-east.jpg' not found``, `Unable to load picture` | wrong name/extension/path, or file not supplied | use the existing file (check `figures/`), keep extension-less `\includegraphics{figures/map-east}`; if absent: placeholder box + gap |
| undefined_command | `Undefined control sequence` + `l.N ...\cmd` | package not loaded/not installed, typo, template-only command | load the package if installed; else define a fallback `\newcommand` or rewrite; template commands come from the class |
| math_mode | `Missing $ inserted` | `_` or `^` in text (file names, IDs like `batch_A`), math command in text, blank line in math | `\_` in text, `$...$` around math, no blank lines inside equations |
| unescaped_ampersand | `Misplaced alignment tab character &` | `&` in running text | `\&` |
| table_columns | `Extra alignment tab has been changed to \cr` | a row has more cells than the column spec | add the missing column to the spec or merge cells (`\multicolumn`); `texaudit.py` names the row |
| environment_mismatch | ``\begin{enumerate} on input line 41 ended by \end{table}`` | missing `\end{...}` | add the `\end` where the list/float really ends |
| unicode_char | `Unicode character ± (U+00B1) not set up for use with LaTeX` | pdfLaTeX cannot set the character | `$\pm$`, `$-$`, `--`, `$\lambda$`; CJK text -> XeLaTeX + ctex |
| missing_glyph (warning) | `Missing character: There is no 中 in font lmroman10` | XeLaTeX font lacks the glyph (CJK in a Latin font) | `ctexart` / `\usepackage{ctex}` or `\setCJKmainfont{<installed font>}` (see `texbuild.py probe`) |
| option_clash | `Option clash for package natbib` | the class already loads it with other options | remove your `\usepackage`, or pass options via `\PassOptionsToPackage` before `\documentclass` |
| class_error | a class-defined error naming a front-matter command that the document never calls | template-required field absent | supply from the material, else visible `[TO BE SUPPLIED BY AUTHORS]` + human check |
| missing_font | ``Font \XeTeXLink@font=pzdr at 1sp not loadable: Metric (TFM) file`` | hyperref under XeLaTeX needs the ZapfDingbats metric pzdr.tfm, absent in minimal TeX installs | remove hyperref (refs and citations still work, only links are lost) or use pdfLaTeX when there is no CJK text; record the decision |
| missing_font | `fontspec Error: The font "SimSun" cannot be found` | font not installed | use an installed font (`fc-list :lang=zh`), e.g. Noto Serif CJK SC; record the substitution |
| runaway_argument | `Paragraph ended before \textbf was complete` | missing `}` before a blank line | close the brace |
| brace_imbalance | `Missing } inserted`, `Extra }, or forgotten \endgroup` | unbalanced braces, `\left` without `\right` | balance them; look above `l.N` |
| list_structure | `Something's wrong--perhaps a missing \item` | text directly inside itemize/enumerate, or a list not closed | add `\item` / close the list |
| float_nesting | `Not in outer par mode`, `Float(s) lost` | figure/table inside a box, minipage or another float | move the float out; use `\captionof` inside minipages |
| float_queue | `Too many unprocessed floats` | many floats without text between them | `[htbp]`, `\clearpage`, fewer floats |
| bad_length | `Missing number, treated as zero`, `Illegal unit of measure` | malformed length (`width=0.8`) | `width=0.8\linewidth` |
| preamble_only | `Can be used only in preamble` | `\usepackage` etc. after `\begin{document}` | move to the preamble |
| fatal_stop | `Emergency stop`, `File ended while scanning use of ...` | consequence of an earlier error or an unclosed group at EOF | fix the earlier error |

Warnings that still matter after a clean compile:

| warning | meaning | fix |
|---|---|---|
| ``Reference `fig:sites' ... undefined`` | no `\label{fig:sites}` (often a case mismatch: `fig:Sites`) | make label and ref identical |
| ``Citation `okafor2019' ... undefined`` | key not in .bib (case-sensitive) or BibTeX not run | same key in `\cite` and `.bib`; texbuild.py runs BibTeX automatically |
| `Label(s) may have changed. Rerun` | another pass needed | texbuild.py reruns until the .aux is stable |
| `Overfull \hbox (7.6pt too wide)` | text/table wider than the line | tabularx / `p{}` columns / `\small`, allow breaks in long tokens; do not hide with `\resizebox` |
| BibTeX `I didn't find a database entry` | cite key missing in .bib | add the entry from the material or fix the key |
| BibTeX `Warning--empty journal` | entry lacks a field | complete it from the material, else human check |

## Substitutions for packages that are not installed

Observed on a minimal TeX Live 2023/Debian install: siunitx, biblatex/biber, algorithm2e, algorithmic,
mhchem, physics, newtxmath, lmodern and the publisher classes elsarticle, IEEEtran, revtex4-2, llncs, acmart were
absent. Other images differ: `texbuild.py probe` lists what is missing *there*.

| missing | replacement with core LaTeX / installed packages |
|---|---|
| siunitx `\SI{12}{\hertz}`, `\si{\kilo\pascal}`, `\num{1e3}` | `12~Hz`, `kPa`, `$10^{3}$`; or a fallback `\providecommand{\SI}[2]{#1\,#2}` with the unit text written out |
| biblatex + biber | natbib + BibTeX (`\bibliographystyle{unsrtnat}`, `\bibliography{refs}`); map `\parencite`->`\citep`, `\textcite`->`\citet`, `\printbibliography`->`\bibliography{refs}` |
| mhchem `\ce{KBr}` | `KBr` or `$\mathrm{KBr}$` |
| physics `\dv`, `\abs` | `\frac{\mathrm{d}y}{\mathrm{d}x}`, `\lvert x\rvert` |
| algorithm2e / algorithmic | `algorithm` + `algpseudocode` if installed, else an `enumerate` or `verbatim` listing |
| newtxmath / lmodern | drop (default Computer Modern); `mathptmx` for Times if installed |
| missing publisher class | `article` with the template's required fields as plain commands; record it as a deviation |
| biber missing but biblatex present | `\usepackage[backend=bibtex]{biblatex}` (BibTeX backend) |

## Reading a log quickly

- `texbuild.py build` keeps the full log at `/app/output/build/<main>.log`; `grep -n "^!\|:[0-9]*: " main.log` lists errors.
- The first error is the one to fix; `Emergency stop` is never the cause.
- A clean exit code is not success: check undefined references, `??` in the PDF text and BibTeX warnings.
