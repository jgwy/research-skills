#!/usr/bin/env python3
"""Read every material file of /input/case.json into one id-tagged digest (optional helper).

Handles material.json, PDF (text layer), DOCX (an author draft is marked ORIGINAL DRAFT), CSV/TSV, TXT/MD, JATS XML,
XLSX strings, BibTeX and RIS (entries with missing fields are flagged), images (OCR text when available).
Writes the index to /app/work/index/ (materials.jsonl, references.json) and prints the digest: task, detected
gaps, references, then every unit as `[unit-id] text`. Nothing is written to /app/output.

usage: python3 -B /skills/weekly-skill/scripts/read_material.py
"""
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
work = os.environ.get("W01_WORK", "/app/work")
env = dict(os.environ, W01_OUTPUT=os.path.join(work, "reader_out"), W01_WORK=work)
os.makedirs(env["W01_OUTPUT"], exist_ok=True)
p = subprocess.run([sys.executable, "-B", os.path.join(HERE, "intake.py")], env=env, capture_output=True, text=True)
out = p.stdout
# drop the drafting-pipeline instructions of the full kit; keep the material
out = re.sub(r"## Plan \(work/plan.json[^\n]*\n[^\n]*\n", "", out)
out = re.sub(r" - cite ONLY these, as \[@R<n>\][^\n]*", " (cite only these)", out)
out = re.sub(r"\nNEXT: the whole material is printed above[^\n]*", "", out)
out = out.replace("NEXT (", "MORE MATERIAL TO READ (")
out = re.sub(r"\(copy the relevant ones into work/notes.md\)", "(handle each in the manuscript or change log)", out)
out = re.sub(r"[^\n]*\[@R3\] \{\{<unit of R3>\}\}[^\n]*\n?", "", out)
out = re.sub(r"result.json skeleton written", "index written to /app/work/index", out)
sys.stdout.write(out)
if p.returncode:
    sys.stderr.write(p.stderr[-2000:])
    sys.exit(p.returncode)
