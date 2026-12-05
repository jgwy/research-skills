## entities
S2.i1 | Intervention | coating W2 | @B-P001 "Coating W2 was applied to 8 aluminium panels"
S2.p1 | Sample | 8 aluminium panels | @B-P001 "8 aluminium panels"
S2.m1 | Method | salt spray test | @B-P001 "In the salt spray test"
S2.o1 | Metric | Corrosion rate | alias=CR | @B-P002 "Corrosion rate (CR) was derived from mass loss"
## relations
S2.i1 -> S2.o1 | no_effect | cond=aluminium panels vs uncoated, 240 h | @B-P001 "the corrosion rate did not differ from uncoated panels (p = 0.40)" @B-P002 "after 240 h of exposure"
