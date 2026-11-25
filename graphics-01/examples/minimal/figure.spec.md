title: RAP4-RK2 signalling (EXAMPLE ONLY)
canvas: 89mm
font: Arial
font_size: 7
layout: bands

## groups
G1 | Plasma membrane | order=1 | @material:s2 "at the plasma membrane"
G2 | Cytosol | order=2 | @material:s3 "in the cytosol"
G3 | Nucleus | order=3 | @material:s4 "in the nucleus"

## entities
E1 | RAP4 | type=ligand | group=G1 | @material:s2 "the peptide RAP4"
E2 | RK2 | type=receptor | group=G1 | @material:s2 "the receptor RK2"
E3 | MPK9 | type=kinase | group=G2 | @material:s3 "the kinase MPK9"
E4 | SLY1 | type=transcription_factor | group=G3 | basis=I | note=compartment of SLY1 not stated; placed with its target
E5 | ROOTIN | type=gene | group=G3 | @material:s4 "the gene ROOTIN"

## relations
R1 | E1 -- E2 | binds | @material:s2 "RAP4 binds the receptor RK2"
R2 | E2 -> E3 | activates | @material:s3 "RK2 activates the kinase MPK9"
R3 | E3 -| E4 | inhibits | @material:s3 "MPK9 inhibits the repressor SLY1"
R4 | E4 -| E5 | inhibits | @material:s4 "SLY1 represses the gene ROOTIN"

## edits
X1 | relabel E4 | new=SLY1 repressor | reason=workorder edit_request | @material:s3 "the repressor SLY1"

## gaps
- Compartment of SLY1 is not stated in the material | kind=missing

## requirements
- RAP4, RK2, MPK9, SLY1, ROOTIN => E1,E2,E3,E4,E5
- nucleus => G3
