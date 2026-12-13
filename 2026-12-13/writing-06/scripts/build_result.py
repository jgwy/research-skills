"""Assemble and validate the contract JSON for one revision case.

Usage:
  python3 build_result.py --case /input/case.json --revised revised.txt \
      --changes changes.json --evidence evidence.json \
      [--uncertainties uncertainties.json] [--status success --reason ""] \
      [--out /app/output/result.json] [--work /app/work]

changes.json: array of {"before", "after", "type", "reason", "material_id"}; "after" may be "" for a deletion.
evidence.json: array of {"material_id", "supports"}.
Writes the result file, records hashes in WORK/run_record.json and prints the JSON
so it can be returned verbatim as the final response.
"""
import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

CODES = {"success", "partial", "unable_to_determine", "refused", "failed"}


def load(p, default):
    return json.loads(Path(p).read_text(encoding="utf-8")) if p else default


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--revised", required=True)
    ap.add_argument("--changes")
    ap.add_argument("--evidence", required=True)
    ap.add_argument("--uncertainties")
    ap.add_argument("--status", default="success")
    ap.add_argument("--reason", default="")
    ap.add_argument("--out", default="/app/output/result.json")
    ap.add_argument("--work", default="/app/work")
    a = ap.parse_args()
    case = json.loads(Path(a.case).read_text(encoding="utf-8"))
    text = Path(a.revised).read_bytes().decode("utf-8")
    changes = load(a.changes, [])
    evidence = load(a.evidence, [])
    unc = load(a.uncertainties, [])
    errs = []
    if not text.strip():
        errs.append("result.text is empty")
    if a.status not in CODES:
        errs.append(f"status must be one of {sorted(CODES)}")
    if a.status != "success" and not a.reason:
        errs.append("a non-success status needs a reason")
    if not isinstance(evidence, list) or not evidence or any(
            not isinstance(e, dict) or not e.get("material_id") or not e.get("supports") for e in evidence):
        errs.append("evidence must be a non-empty array of {material_id, supports}")
    if not isinstance(changes, list):
        errs.append("changes must be an array")
    else:
        for i, c in enumerate(changes, 1):
            if not isinstance(c, dict) or "before" not in c or "reason" not in c:
                errs.append(f"change {i} needs at least before, after, reason")
    if not isinstance(unc, list):
        errs.append("uncertainties must be an array")
    if errs:
        raise SystemExit("Result not written:\n- " + "\n- ".join(errs))
    result = {
        "case_id": case.get("case_id"),
        "result": {"text": text},
        "evidence": evidence,
        "changes": changes,
        "status": {"code": a.status, "reason": a.reason},
        "uncertainties": unc,
    }
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    blob = json.dumps(result, ensure_ascii=False, indent=2)
    out.write_text(blob + "\n", encoding="utf-8")
    work = Path(a.work)
    rec = work / "run_record.json"
    if rec.exists():
        d = json.loads(rec.read_text(encoding="utf-8"))
        d.setdefault("steps", []).append({"step": "build_result", "output": str(out),
                                          "sha256": hashlib.sha256(out.read_bytes()).hexdigest()})
        d["finished_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        rec.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        (out.parent / "run_record.json").write_text(rec.read_text(encoding="utf-8"), encoding="utf-8")
    print(blob)


if __name__ == "__main__":
    main()
