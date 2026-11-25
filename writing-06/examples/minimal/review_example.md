@@ SUMMARY
TEXT: EXAMPLE OUTPUT (illustrative). A one-plot, one-summer comparison is concluded as a universal causal rule; a calibration sentence sits in Results; the introduction's background sentence is repeated in Results.

@@ F01 | conclusion_boundary | major
LOC: M-P005.s1
QUOTE: Mulching therefore prevents drought stress in all vineyards
PROBLEM: One plot and one summer of moisture data cannot support a claim about drought stress in all vineyards; drought stress was not measured.
EVIDENCE: M-P002.s3 (single pilot plot, one summer); M-P003.s2 (only topsoil moisture measured)
ACTION: narrow_claim
NEW: In this single pilot plot, 10 cm straw mulch was associated with higher topsoil moisture during one summer.
CONFIDENCE: high

@@ F02 | section_structure | moderate
LOC: M-P004.s2
QUOTE: Moisture probes were calibrated against oven-dried samples
PROBLEM: Calibration is a method detail inside Results.
ACTION: move
TARGET: after M-P003.s2
CONFIDENCE: high

@@ F03 | redundancy | minor
LOC: M-P004.s3
QUOTE: Mulch is widely used to conserve soil water in many regions
PROBLEM: Repeats the introduction background (M-P002.s2) inside Results.
EVIDENCE: M-P002.s2
ACTION: delete
CONFIDENCE: high

@@ K01
LOC: M-P001.s3
QUOTE: Mulching therefore prevents drought stress in all vineyards
SUPPORT: M-P004.s1
STATUS: overreach
NOTE: moisture difference in one plot only

@@ Q1
QUESTION: M-P002.s3
METHOD: M-P003
RESULT: M-P004.s1
CONCLUSION: M-P005.s1
STATUS: partial
NOTE: the result answers the question; the conclusion goes beyond it

@@ CHECK research_question
RESULT: no major issue
BASIS: M-P002.s3 states a precise question that M-P003 and M-P004.s1 answer

@@ CHECK argument_chain
RESULT: see K01 (abstract and conclusion overreach); the 4.1-point difference matches 18.3 vs 14.2 in M-P004.s1
BASIS: M-P001.s2 vs M-P004.s1

@@ CHECK paragraph_flow
RESULT: no major issue
BASIS: short sections, each a single paragraph

@@ OUTLINE
PROPOSED: 1 Introduction (M-P002) / 2 Methods (M-P003 + calibration sentence) / 3 Results (M-P004.s1) / 4 Conclusion with limitation (M-P005 narrowed)
