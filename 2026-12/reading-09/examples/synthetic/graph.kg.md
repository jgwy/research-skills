title: SYNTHETIC example graph (invented papers; not a real case)
language: en
## entities
S1.m1 | Method | salt spray test | alias=SST | @A-P001 "using the salt spray test (SST)"
S1.i1 | Intervention | coating W1 | @A-P001 "We tested coating W1 on 12 steel plates"
S1.p1 | Sample | 12 steel plates | @A-P001 "coating W1 on 12 steel plates"
S1.o1 | Metric | corrosion rate | alias=CR | @A-P002 "The corrosion rate (CR) was measured by mass loss"
S1.f1 | Finding | W1 lowered corrosion rate 0.42 -> 0.18 mm/year (p = 0.01) | @A-P001 "reduced the corrosion rate from 0.42 to 0.18 mm/year (p = 0.01)"
S1.x1 | Finding | thicker coatings may delay pitting (cited prior work) | voice=cited | @A-P003 "thicker coatings may delay pitting [4]"
S1.l1 | Limitation | no test beyond 500 h | @A-P003 "Our plates were not tested beyond 500 h"
## relations
S1.i1 -> S1.o1 | decreases | cond=steel plates, 500 h, 35 °C | @A-P001 "Coating W1 reduced the corrosion rate from 0.42 to 0.18 mm/year (p = 0.01)" @A-P002 "after 500 h of salt spray exposure at 35 °C"
S1.m1 -> S1.p1 | applied_to | @A-P001 "12 steel plates using the salt spray test"
