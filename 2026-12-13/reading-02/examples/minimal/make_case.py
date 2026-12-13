#!/usr/bin/env python3
"""Build the minimal EXAMPLE case (synthetic, not a formal test case) in DIR:
  DIR/case.json, DIR/material.json, DIR/organizer-supplied-scope.json, DIR/artifacts/EX1-fig1.png
Usage: python3 make_case.py DIR      (needs matplotlib for drawing the example chart)
The chart: two curves on a log-y axis with a legend; one table with units in the header and a concise uncertainty.
"""
import hashlib, json, os, sys

import numpy as np

d = sys.argv[1]
os.makedirs(os.path.join(d, "artifacts"), exist_ok=True)
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

t = np.linspace(0, 24, 100)
fig, ax = plt.subplots(figsize=(6, 4))
ax.semilogy(t, 1e2 * np.exp(0.25 * t), color="tab:blue", label="wild type")
ax.semilogy(t, 1e2 * np.exp(0.15 * t), color="tab:red", label="mutant")
ax.set_xlim(0, 24); ax.set_ylim(10, 1e5); ax.set_xlabel("Time (h)"); ax.set_ylabel("Cell count (cells/mL)"); ax.legend()
png = os.path.join(d, "artifacts", "EX1-fig1.png")
fig.savefig(png, dpi=150); plt.close(fig)
sha = hashlib.sha256(open(png, "rb").read()).hexdigest()
paras = [
    {"paragraph_id": "EX1-P001", "type": "paragraph", "text": "Growth of the wild type was faster than that of the mutant (Fig 1)."},
    {"paragraph_id": "EX1-P002", "type": "figure_caption", "text": "Fig 1. Growth curves of wild type and mutant cells at 37 °C."},
    {"paragraph_id": "EX1-P003", "type": "table", "text": "Table 1. Fitted growth rates.\n| Strain | Rate (h-1) | Doubling time (h) |\n| wild type | 0.250(3) | 2.77 |\n| mutant | 0.150(4) | 4.62 |"},
    {"paragraph_id": "EX1-P004", "type": "figure_caption", "text": "Fig 2. Microscopy of colonies (image not supplied)."},
]
json.dump({"case_id": "EX1", "paragraphs": paras}, open(os.path.join(d, "material.json"), "w"), indent=1)
scope = {"required_actual_image_files": [{"file": "artifacts/EX1-fig1.png", "sha256": sha}], "required_literal_source_table_ids": ["EX1-P003"]}
json.dump(scope, open(os.path.join(d, "organizer-supplied-scope.json"), "w"), indent=1)
case = {"case_id": "EX1", "topic_title": "figure parsing (EXAMPLE)",
        "task_instruction": "Extract axes, units, series, trends and uncertainty from the supplied figure and table; cite paragraph_id.",
        "output_contract": {"case_id": "keep", "status": "answered|partial|insufficient_evidence|input_error", "result": "structured",
                            "claims": "kind, evidence, source_id, location", "uncertainties": "not reported / undeterminable"},
        "organizer_supplied_scope": scope}
json.dump(case, open(os.path.join(d, "case.json"), "w"), indent=1)
print("example case written to", d)
