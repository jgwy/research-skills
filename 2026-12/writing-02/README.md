# latex-compile-companion

An Agent Skill for LaTeX writing and compilation: the agent writes (or repairs, or migrates) a LaTeX
project from the supplied material, and four small stdlib scripts make every claim about it checkable.

## Why this design
An agent can usually write LaTeX. What it does badly, and what a human must re-check by hand, is: knowing
which engine/class/package combinations actually compile in *this* environment; reading a TeX log down to the
root cause (file:line) instead of the first message; noticing silent damage that still compiles (a `7%` that
comments out the rest of a line, a table row with one cell too many, a `\ref` to a mistyped label, a number that
is not in the source); and leaving a build record someone else can replay. The scripts do exactly those parts and
nothing else, so the agent keeps its full budget for the writing judgement.

| script | does | writes |
|---|---|---|
| `srcdump.py` | dumps every input (PDF via `pdftotext -layout`, material.json units, DOCX, text/CSV/BibTeX) with stable locators (`file.pdf p2 L14`, unit ids, `file L14`) | `/app/work/source/*.txt`, `ALL.txt`, `DATA.txt` (material without LaTeX sources) |
| `texbuild.py probe` | engines, TeX Live year, 40+ packages via `kpsewhich`, CJK fonts, four smoke compiles (pdfLaTeX/XeLaTeX x article/ctexart x hyperref) | `/app/work/texbuild/probe.json` |
| `texbuild.py build` | clean-room copy, engine -> BibTeX -> engine until the .aux is stable (max 5), log doctor with 25 error classes, undefined refs/cites with near-miss keys, overfull boxes, BibTeX problems, `??` count in the PDF text, previews | `/app/output/main.pdf`, `preview/`, `build/build_report.json`, `.log`, `.blg` |
| `texaudit.py` | numbers typeset vs numbers in the material, unescaped `%`/`&`/`#`, labels never referenced / refs to undefined labels, `\cite` vs .bib (missing, uncited, duplicate, incomplete, unbalanced), table cell counts vs column spec, missing images, floats without caption/label, internal notes typeset | `/app/output/build/audit.json` |
| `finalize.py` | adds measured `reproducibility` + `verification` blocks to result.json, writes `BUILD.md` and `latex/build.sh`, checks case_id / contract keys / named paths | `result.json`, `BUILD.md`, `latex/build.sh` |

## Use
```bash
S=/skills/weekly-skill/scripts
cat /input/case.json; python3 $S/srcdump.py; python3 $S/texbuild.py probe
# ... write /app/output/latex/{main.tex,sections/*.tex,tables/*.tex,refs.bib} (or cp -r the supplied project) ...
python3 $S/texbuild.py build && python3 $S/texaudit.py     # fix, repeat (<= 3 rounds)
# ... write /app/output/result.json (schema in SKILL.md) ...
python3 $S/finalize.py
```
Options: `texbuild.py build DIR --main paper.tex --engine xelatex`; `texaudit.py DIR --source FILE`;
`finalize.py --project DIR --main paper.tex`. Reuse outside an agent: every script runs alone; paths can be redirected for local use with `TB_OUT`, `TB_WORK`,
`TB_CASE`, `SD_IN`, `SD_DST`.

## Requirements and limits
- Python 3.8+ (stdlib only); TeX Live (pdflatex/xelatex/lualatex, bibtex; biber only if biblatex is used);
  poppler-utils for PDF text and previews (optional: without them the corresponding fields say n/a).
- No network use. Missing packages are reported by the probe, never downloaded.
- The number audit compares tokens: it cannot tell a correct derived value (a percentage the author computed)
  from an invented one; such hits are for the agent to justify in the records, not errors by themselves.
- Figures are never inspected visually (the workflow assumes a text-only model).
- Verified locally on TeX Live 2026 (macOS) and on a TeX Live 2023 Debian image; other distributions may name
  fonts differently (the probe lists them).

## Exceptions
| situation | behaviour |
|---|---|
| no TeX engine | `texbuild` says so, exit 3; deliver sources + BUILD.md, status `partial` |
| package missing | probe lists it; replace with core LaTeX (`references/error_catalog.md`) and record it |
| XeLaTeX + hyperref fails (missing font metric in minimal installs) | probe shows FAILED; drop hyperref or use pdfLaTeX for non-CJK text |
| BibTeX syntax error | listed under BIBTEX and by texaudit (unbalanced braces, missing fields) |
| scanned PDF | srcdump says "no text layer"; record the gap |
| script crash | run the engine by hand in `/app/work/texbuild/clean`; keep result.json valid |

## Benchmark (reusable)
`bench/` holds two synthetic cases with invented content: `B1-repair` (a broken
three-file project with eight planted faults listed in `expected.json`, including a missing image and a citation
with no entry that must be flagged, not invented, and a table value that disagrees with the data file) and
`B2-write` (a material.json-to-LaTeX section). `python3 bench/unpack.py bench/B1-repair DIR` writes a runnable case (LaTeX files are stored in JSON because
skill bundles allow only text formats); `python3 bench/score.py CASE_DIR OUTPUT_DIR` rebuilds whatever project an agent delivered
(with or without this skill) and prints objective metrics: build status, errors, undefined refs/cites, duplicate
labels, BibTeX problems, audit findings (numbers not in the material, escapes, table cells, citations) and the
planted-fault score. `docs/EVIDENCE.md` states what was validated and the limits.

## Self-test and maintenance
`sh tests/selftest.sh` builds a tiny synthetic project with planted faults and checks that each script reports
them. Version 3.0.0 (2026-11-23). Design: the agent writes, the
scripts measure.

## 中文速览
本 Skill 让 Agent 自己撰写/修复 LaTeX 工程，脚本只负责“可核验”：材料带定位转文本、环境探测、干净目录多轮编译并把报错归因到文件:行号、
数值与材料逐一比对、引用/标签/表格列数静态检查、把实测的构建记录写入 result.json 和 BUILD.md。
