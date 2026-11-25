## alignment
merge S1.o1 + S2.o1 | basis=same metric name and abbreviation CR, both from mass loss | @S1:A-P002 "corrosion rate (CR) was measured by mass loss" @S2:B-P002 "Corrosion rate (CR) was derived from mass loss"
merge S1.m1 + S2.m1 | basis=same named test | @S1:A-P001 "salt spray test (SST)" @S2:B-P001 "salt spray test"
distinct S1.p1 / S2.p1 | reason=different specimens: 12 steel plates vs 8 aluminium panels | @S1:A-P001 "coating W1 on 12 steel plates" @S2:B-P001 "8 aluminium panels"
related S1.i1 ~ S2.i1 | reason=both coatings, different products (W1 vs W2) and substrates | @S1:A-P001 "We tested coating W1 on 12 steel plates" @S2:B-P001 "Coating W2 was applied to 8 aluminium panels"
## queries
Q1 | What changes the corrosion rate, in which paper and under which conditions? | to S1.o1 rel=decreases,increases,no_effect
Q2 | How is corrosion rate evidenced in each paper? | compare S1.o1
Q3 | How are coating W1 and coating W2 connected? | path S1.i1 S2.i1
## gaps
- exposure temperature of paper B not reported | kind=not_reported @S2:B-P002
## notes
- requirement: >= 3 queries -> Q1-Q3 plus automatic shared/conflicts/added S2
