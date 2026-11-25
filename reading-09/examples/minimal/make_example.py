#!/usr/bin/env python3
"""Build a SYNTHETIC mini case (invented paper, not a real study) and run the whole pipeline on it.

python3 make_example.py /tmp/notes-example
Creates <dir>/input (case.json + material.json), runs notes_prepare.py, writes example notes as an agent would,
runs notes_finalize.py and prints the status. The notes below are illustrative only.
"""
import json
import os
import subprocess
import sys

d = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "notes-example")
inp, work, out = (os.path.join(d, x) for x in ("input", "work", "output"))
os.makedirs(inp, exist_ok=True)
S = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "scripts")
paras = [
    ("Abstract", "SYNTHETIC EXAMPLE. We asked whether a mulch layer (ML) reduces soil water loss in a pot trial. "
     "Pots with ML lost 18.2 % less water than bare pots over 10 days (p = 0.03)."),
    ("Introduction", "Soil water loss limits seedling survival. Few pot trials have tested thin mulch layers."),
    ("Methods", "Forty pots (n = 40) were split into ML and bare groups and kept at 25 °C in a growth chamber."),
    ("Methods", "Water loss was measured by daily weighing; groups were compared with a two-sided t-test."),
    ("Results", "Mean water loss was 41.5 g with ML and 50.8 g without ML (p = 0.03)."),
    ("Discussion", "The effect was observed only at 25 °C; field conditions were not tested, which limits transfer."),
]
mat = {"paragraphs": [{"paragraph_id": f"EX-P{i:03d}", "section": s, "text": t} for i, (s, t) in enumerate(paras, 1)]}
case = {"case_id": "EX1", "task_instruction": "Synthetic example: write structured notes with anchors.",
        "output_contract": {"case_id": "", "status": "", "result": "", "claims": "", "uncertainties": ""}}
json.dump(mat, open(os.path.join(inp, "material.json"), "w"), indent=1)
json.dump(case, open(os.path.join(inp, "case.json"), "w"), indent=1)
subprocess.run([sys.executable, os.path.join(S, "notes_prepare.py"), "--input", inp, "--work", work, "--out", out], check=True)
card = {"language": "en", "paper": {"title": "Synthetic mulch pot trial (invented)", "study_type": "pot experiment"},
        "card": {
            "research_question": [{"text": "Does a mulch layer reduce soil water loss in pots?", "ids": ["EX-P001"],
                                   "quote": "We asked whether a mulch layer (ML) reduces soil water loss in a pot trial"}],
            "data": [{"text": "40 pots, two groups", "ids": ["EX-P003"], "quote": "Forty pots (n = 40) were split into ML and bare groups",
                      "value": "n = 40"}],
            "methods": [{"text": "Daily weighing; two-sided t-test", "ids": ["EX-P004"],
                         "quote": "Water loss was measured by daily weighing"}],
            "conditions": [{"text": "Growth chamber at 25 °C", "ids": ["EX-P003"], "quote": "kept at 25 °C in a growth chamber"}],
            "key_findings": [{"text": "Water loss 41.5 g (ML) vs 50.8 g (bare), p = 0.03", "ids": ["EX-P005"],
                              "quote": "Mean water loss was 41.5 g with ML and 50.8 g without ML", "condition": "25 °C, 10 days"}],
            "conclusions": [{"text": "ML reduced water loss by 18.2 %", "ids": ["EX-P001"],
                             "quote": "Pots with ML lost 18.2 % less water than bare pots", "condition": "pot trial at 25 °C"}],
            "limitations": [{"text": "Field conditions not tested", "ids": ["EX-P006"],
                             "quote": "field conditions were not tested, which limits transfer"}]},
        "not_reported": [{"field": "future_work", "item": "no next steps stated", "checked": ["EX-P006"]}],
        "summary": "Illustrative synthetic notes."}
secs = {"sections": [
    {"sec_id": "S01", "purpose": "states question and headline result", "summary": "ML cut water loss by 18.2 %.",
     "points": []},
    {"sec_id": "S02", "purpose": "motivates the trial", "summary": "Water loss limits survival.", "points": [
        {"text": "Few pot trials tested thin mulch", "ids": ["EX-P002"], "quote": "Few pot trials have tested thin mulch layers"}]},
    {"sec_id": "S03", "purpose": "design and measurement", "summary": "40 pots, weighing, t-test.", "points": []},
    {"sec_id": "S04", "purpose": "reports the effect", "summary": "41.5 vs 50.8 g.", "points": []},
    {"sec_id": "S05", "purpose": "scope of the result", "summary": "Only 25 °C tested.", "points": []}],
    "knowledge_points": [{"term": "mulch layer", "type": "method", "definition": "layer on the soil surface",
                          "aliases": ["ML"], "ids": ["EX-P001"], "quote": "a mulch layer (ML)"}]}
json.dump(card, open(os.path.join(work, "notes_card.json"), "w"), indent=1)
json.dump(secs, open(os.path.join(work, "notes_sections.json"), "w"), indent=1)
subprocess.run([sys.executable, os.path.join(S, "notes_finalize.py"), "--work", work, "--out", out], check=True)
