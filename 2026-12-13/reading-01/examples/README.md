# Minimal example (synthetic; illustrative output, not a real case result)

## 1. Make an input

```bash
mkdir -p /tmp/ex/input/artifacts /tmp/ex/work /tmp/ex/out
python3 /skills/weekly-skill/scripts/selftest.py --work /tmp/ex/st --keep      # builds st/synthetic.pdf and self-checks the parser
cp /tmp/ex/st/synthetic.pdf /tmp/ex/input/artifacts/paper.pdf
cat > /tmp/ex/input/case.json <<'EOF'
{"case_id": "EX1",
 "task_instruction": "Parse the PDF into sections, tables and equations. What is the mean of the Treated group in Table 1?",
 "output_contract": {"case_id": "keep", "status": "answered|partial|insufficient_evidence|input_error",
                     "result": "main result", "claims": "claims with evidence and location", "uncertainties": "gaps"}}
EOF
```

## 2. Run

```bash
S=/skills/weekly-skill/scripts
python3 $S/pa08_prepare.py --input /tmp/ex/input --work /tmp/ex/work --out /tmp/ex/out
python3 $S/pa08_find.py table T1 --out /tmp/ex/out
cat > /tmp/ex/work/answers.json <<'EOF'
{"summary": "Two-page synthetic paper parsed; Table 1 has 3 rows x 3 columns.",
 "answers": [{"question": "What is the mean of the Treated group in Table 1?", "answer": "4.10",
              "basis": "directly_readable", "evidence": [{"block_id": "T1", "quote": "Treated"}, {"block_id": "T1", "quote": "4.10"}]}],
 "corrections": [], "uncertainties": []}
EOF
python3 $S/pa08_finalize.py --work /tmp/ex/work --out /tmp/ex/out
```

## 3. Illustrative output (shape only)

Digest excerpt printed by prepare:

```
CASE EX1 | statuses answered/partial/insufficient_evidence/input_error | parse 0.4s
QUESTIONS/ITEMS detected (1):
  Q1 What is the mean of the Treated group in Table 1?
DOC artifacts/paper.pdf -> parsed/paper.* | 2/2 pages | backend pymupdf | columns 2-col: 1; 1-col: 2 | OCR pages none | coverage vs pdftotext 1.0
  title: A Synthetic Two-Column Paper for Parser Checks [p1-b03]
  T1 Table 1 p2 3x3 hdr1 ruled-grid(pymupdf) cov1.00
```

Finalize prints `DONE status=answered ...`; `result.json` then holds, for the answer:

```json
{"question": "What is the mean of the Treated group in Table 1?", "answer": "4.10", "basis": "directly_readable",
 "evidence": [{"block_id": "T1", "quote": "4.10", "verified": "exact",
               "location": "artifacts/paper.pdf p.2 p2-b03 bbox[47,70,546,142]"}], "verified": true}
```
