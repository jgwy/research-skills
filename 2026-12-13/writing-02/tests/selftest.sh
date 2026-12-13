#!/bin/sh
# Offline self-test: a tiny synthetic project with planted faults; each script must report them.
set -u
H=$(cd "$(dirname "$0")/.." && pwd); T=$(mktemp -d); export TB_OUT=$T/out TB_WORK=$T/work SD_IN=$T/in SD_DST=$T/src TB_CASE=$T/in/case.json
mkdir -p $T/in $T/proj/sections
printf 'site,depth_m\nNorth,4.25\nSouth,7.50\n' > $T/in/data.csv
printf '{"case_id":"SELFTEST","output_contract":{"case_id":"","deliverable":""}}' > $T/in/case.json
cat > $T/proj/main.tex <<'X'
\documentclass{article}
\usepackage{booktabs}
\begin{document}
\input{sections/a}
\bibliographystyle{unsrt}
\bibliography{refs}
\end{document}
X
cat > $T/proj/sections/a.tex <<'X'
\section{Sites}\label{sec:sites}
Depth was 4.25 m at North and 7.60 m at South~\cite{kim2001}. See Table~\ref{tab:depht}.
The two sites cover about 40% of the basin.
\begin{table}[htbp]\centering\caption{Depths}\label{tab:depth}
\begin{tabular}{lc}\toprule Site & Depth & Note\\ \midrule North & 4.25 & a\\ \bottomrule\end{tabular}
\end{table}
X
printf '@article{kim2001,\n author={Kim, A.},\n title={A synthetic entry},\n journal={J. Synth.},\n year={2001}\n}\n' > $T/proj/refs.bib
fail=0
python3 "$H/scripts/srcdump.py" >/dev/null || fail=1
python3 "$H/scripts/texbuild.py" build $T/proj > $T/b.txt; grep -q "table_columns" $T/b.txt || { echo "FAIL build: table_columns not reported"; fail=1; }
python3 "$H/scripts/texaudit.py" $T/proj > $T/a.txt
grep -q "7.60 not found" $T/a.txt || { echo "FAIL audit: invented number not reported"; fail=1; }
grep -q "\[percent\]" $T/a.txt || { echo "FAIL audit: unescaped percent not reported"; fail=1; }
grep -q "undefined label 'tab:depht'" $T/a.txt || { echo "FAIL audit: bad ref not reported"; fail=1; }
[ $fail = 0 ] && echo "SELFTEST PASSED" || echo "SELFTEST FAILED"; rm -rf $T; exit $fail
