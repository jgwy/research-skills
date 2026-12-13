# Synthetic example (invented content, NOT a real case or answer)

Two invented mini-papers (`input/`) and the spec an agent would write (`graph.kg*.md`). Run
`bash ../../tests/run_selftest.sh` to build it. Example output (illustrative, from the self-test):

```
== build complete: nodes=14 edges=8 merged=2 cross-paper-edges=2 queries=6 (answered 6) errors=0 warnings=0
QUERY Q1 [answered] to S1.o1 rel=decreases,increases,no_effect -> 3 nodes, 2 edges
QUERY Q2 [answered] compare S1.o1 -> 3 nodes, 2 edges
```

What it shows: the shared metric CR is one node (id S1.o1 kept) carrying two edges from two papers with their own
conditions (steel/500 h vs aluminium/240 h, never pooled); the two specimen sets stay distinct; the cited claim
in A-P003 is a secondary report; the missing temperature of paper B is a gap.
