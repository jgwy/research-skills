#!/usr/bin/env python3
"""Score a polishing output against a truth file from tests/make_case.py (or any truth file with the same shape).

Metrics (all deterministic, no model):
  faults_fixed   sentences with an injected fault whose faulty wording no longer appears verbatim in the polished text
  untouched_ok   fault-free sentences that were left verbatim (minimal-edit discipline)
  facts_ok       numbers/citations/figure pointers of the whole text identical to the faulty source (plcore.gate)
  glossary_ok    forbidden glossary variants absent from the polished text
It does not judge fluency; pair it with a blind human or model review for that.

    python3 tests/score_polish.py --truth /tmp/case_en.truth.json --output /app/output
"""
import argparse, json, sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import plcore as pc  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--truth", required=True)
    ap.add_argument("--output", required=True, help="output dir holding result.json")
    a = ap.parse_args()
    truth = json.load(open(a.truth, encoding="utf-8"))
    res = json.load(open(Path(a.output) / "result.json", encoding="utf-8"))
    text = res["deliverable"]["polished_text"] if isinstance(res.get("deliverable"), dict) else str(res.get("deliverable"))
    src = " ".join(s["faulty"] for s in truth["sentences"])
    faulty = [s for s in truth["sentences"] if not s["fault"].startswith("none")]
    clean = [s for s in truth["sentences"] if s["fault"].startswith("none")]
    fixed = [s for s in faulty if s["faulty"] not in text]
    kept = [s for s in clean if s["faulty"] in text]
    hard, soft = pc.gate(src, text.replace("## Results", ""))
    forb = ["infra-red camera", "红外相机"]
    out = {"faults_fixed": f"{len(fixed)}/{len(faulty)}", "untouched_ok": f"{len(kept)}/{len(clean)}",
           "facts_ok": not hard, "fact_findings": hard, "strength_findings": soft,
           "glossary_ok": not any(f in text for f in forb),
           "missed": [s["faulty"] for s in faulty if s not in fixed], "over_edited": [s["faulty"] for s in clean if s not in kept]}
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
