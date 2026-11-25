# Minimal example (SYNTHETIC - every work, author and DOI here is fictitious)

Input: `input/case.json`, `input/manuscript.md` (numbered list with a preprint duplicate of [2]),
`input/library_export.txt` (BibTeX content; .txt so the bundle holds only plain-text extensions) (one record to fill the placeholder; one copy of [3] in another export).
Decisions: `decisions.example.json`.

    cd examples/minimal
    export CK_INPUT=$PWD/input CK_OUTPUT=/tmp/ck_ex/out CK_WORK=/tmp/ck_ex/work
    python3 ../../scripts/citekit.py init
    mkdir -p /tmp/ck_ex/work && cp decisions.example.json /tmp/ck_ex/work/decisions.json
    python3 ../../scripts/citekit.py build --quick

Illustrative output (EXAMPLE ONLY, abridged):

    BUILD status=complete style=gbt7714/numeric works=4 merged=2 uncited=0 edits=2 errors=0
    Silica coatings reduce wear on soft polymers<sup>[1]</sup>. Thicker coatings crack more often under bending<sup>[2,3]</sup>.
    Plasma pre-treatment improves adhesion of such coatings<sup>[4]</sup>. A fictitious preprint reported similar results<sup>[2]</sup>.
    [2] POE A, DOE J, MOE B. Cracking of thick coatings under bending[J]. Exampl Surf Sci, 2019, 7: 100-110. DOI:10.0000/example.0002.
