"""Review one difficult compound assertion against its source and edition."""
import argparse
import json
from pathlib import Path

from source_scan import inside, verify_quote


def evaluate(directory, check):
    operator = check.get("operator")
    parts = check.get("parts")
    if operator not in ("all", "any") or not isinstance(parts, list) or not parts:
        raise ValueError("Supply all or any and at least one part.")
    cache, findings = {}, []
    for part in parts:
        claim = part["claim"]
        state = part["state"]
        if not isinstance(claim, str) or not claim.strip() or state not in ("supported", "contradicted", "unknown"):
            raise ValueError("Every part needs a claim and a supported, contradicted or unknown state.")
        allowed = part.get("eligible_files")
        if allowed is not None and (not isinstance(allowed, list) or any(not isinstance(f, str) for f in allowed)):
            raise ValueError("eligible_files must be an array of original file names")
        eligible = None if allowed is None else {inside(directory, f) for f in allowed}
        anchors = []
        for e in part.get("evidence", []):
            filename, loc, quote = (e[k] for k in ("file", "locator", "quote"))
            if eligible is not None and inside(directory, filename) not in eligible:
                result = "source outside this part's specified scope"
            else:
                result = verify_quote(directory, filename, loc, quote, cache)
            anchors.append({"file": filename, "locator": loc, "finding": result})
        if state != "unknown" and not any(a["finding"] == "verified" for a in anchors):
            state = "unknown"
        findings.append({"claim": claim, "state": state, "checked_anchors": anchors})
    states = {row["state"] for row in findings}
    if operator == "all":
        verdict = "contradicted" if "contradicted" in states else "unknown" if "unknown" in states else "supported"
    else:
        verdict = "supported" if "supported" in states else "unknown" if "unknown" in states else "contradicted"
    return {"operator": operator, "logical_verdict": verdict, "parts": findings}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("directory", type=Path)
    p.add_argument("check", type=Path)
    args = p.parse_args()
    print(json.dumps(evaluate(args.directory, json.loads(args.check.read_text(encoding="utf-8"))),
                     indent=2, ensure_ascii=False))
