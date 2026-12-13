#!/usr/bin/env python3
"""Step 3 of the context-judgment workflow: validate the filled decisions and write the deliverables.

Usage:
  python3 finalize.py --work /app/work --out /app/output [--decisions /app/work/decisions.json] [--model NAME]

Reads WORK/candidates.json (from extract_candidates.py) and the decisions file: a JSON list, one object per
candidate: id, observed_feature, decision (应修改 | 应保留), function, evidence [{paragraph, quote}], direction,
protect. Checks: every candidate id exactly once, no extra ids, strict binary label, all fields non-empty, every
quote an exact substring of its paragraph (whitespace-insensitive), group candidates answered once.
Writes OUT/result.json (case_id, result, evidence, status, uncertainties, run_record), OUT/result.md (review table)
and OUT/run_record.json. Exit code 0 = complete, 2 = written but with listed problems (fix and re-run).
"""
import argparse
import json
import os
import platform
import re
import sys
import time
from pathlib import Path

VERSION = "5.0"
LABELS = ("应修改", "应保留")
FIELDS = ("observed_feature", "trigger_vs_rule", "function", "direction", "protect")


def norm(s):
    return re.sub(r"\s+", "", s or "")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--decisions", default=None)
    ap.add_argument("--model", default=os.environ.get("DSH_MODEL") or os.environ.get("MODEL") or None)
    ap.add_argument("--uncertainty", action="append", default=[], help="extra uncertainty line (repeatable)")
    a = ap.parse_args()
    work, out = Path(a.work), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    packet = json.loads((work / "candidates.json").read_text(encoding="utf-8"))
    dec_path = Path(a.decisions) if a.decisions else work / "decisions.json"
    raw = json.loads(dec_path.read_text(encoding="utf-8"))
    rows = raw.get("decisions", raw) if isinstance(raw, dict) else raw
    cands = {c["id"]: c for c in packet["candidates"]}
    order = packet["candidate_ids"]
    texts = {}
    for c in packet["candidates"]:
        for loc in c.get("locations", []):
            texts[loc["paragraph"]] = c.get("paragraph_text", "")
        for nb in c.get("neighbours", []):
            texts[nb["paragraph"]] = nb["text"]
        for x in c.get("cross_reference_candidates", []):
            texts.setdefault(x["paragraph"], x["text"])
    full = {}
    md = work / "manuscript.md"
    if md.exists():
        for line in md.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^#*\[(P\d+|T\d+ r\d+c\d+)\] (.*)$", line)
            if m:
                full[m.group(1)] = re.sub(r"⟦(?:[A-Z]\d{2}-\d+|P\d{2}-\d+|hl): ", "", m.group(2)).replace("⟧", "")
    by_number={int(k[1:]):v for k,v in full.items() if k.startswith("P") and k[1:].isdigit()}
    by_number.update(texts)
    locations={}
    for block in packet.get("paragraph_index",[]):
        by_number[block["paragraph"]]=block["text"]
        locations.setdefault(block["locator"],[]).append(block["paragraph"])
    def hits(quote):
        return [pn for pn,t in by_number.items() if quote in norm(t)]

    problems, seen = [], {}
    for r in rows:
        seen[r.get("id")] = seen.get(r.get("id"), 0) + 1
    for i in order:
        if seen.get(i, 0) != 1:
            problems.append(f"{i}: answered {seen.get(i, 0)} times (need exactly 1)")
    for i in seen:
        if i not in cands:
            problems.append(f"{i}: not in the candidate list; remove it (do not widen the scope)")
    for r in rows:
        i = r.get("id")
        if r.get("decision") not in LABELS:
            problems.append(f"{i}: decision must be exactly 应修改 or 应保留, got {r.get('decision')!r}")
        for f in FIELDS:
            if not str(r.get(f, "")).strip():
                problems.append(f"{i}: empty field {f}")
        ev = r.get("evidence") or []
        if not ev:
            problems.append(f"{i}: no evidence quote")
        for e in ev:
            q = norm(e.get("quote", ""))
            p = e.get("paragraph")
            if isinstance(p,str):
                if p in locations and len(locations[p])==1:
                    p=locations[p][0]
                elif re.fullmatch(r"P?\d+",p):
                    p=int(p.lstrip("P"))
            src=norm(by_number.get(p,"")) if isinstance(p,int) else ""
            if not q:
                problems.append(f"{i}: empty quote")
                continue
            if q not in src:
                options=hits(q)
                if len(options)!=1:
                    e["verification"]="ambiguous" if options else "not_found"
                    e["possible_paragraphs"]=options
                    problems.append(f"{i}: {e['verification']} source fragment. Find a single whole paragraph and use a distinguishing passage.")
                    continue
                p=options[0]
                e["note"]="Unique quotation relocated to the matching paragraph."
            e["paragraph"]=p
            e["verification"]="located"
            e["locator"]=next((k for k,ids in locations.items() if p in ids),f"P{p}")
        c = cands.get(i)
        if c:
            locs = c.get("locations", [])
            if not locs:
                problems.append(f"{i}: no unambiguous manuscript anchor")
            if any(m.get("start") is None for m in c.get("group_members_found",[])):
                problems.append(f"{i}: one or more group members unresolved")
            r["locator"]=", ".join(dict.fromkeys(l["locator"] for l in locs))
            r["marked_text"]=c.get("marked_text", "")
            if c.get("script_trigger"):
                r.setdefault("script_trigger", c["script_trigger"])
            if c.get("group"):
                r.setdefault("group_members", c["group"].get("members"))
    rank = {k: n for n, k in enumerate(order)}
    rows.sort(key=lambda r: rank.get(r.get("id"), 10 ** 6))

    n_mod = sum(r.get("decision") == "应修改" for r in rows)
    n_keep = sum(r.get("decision") == "应保留" for r in rows)
    complete = not problems and len(rows) == len(order) and order
    status = ("success" if complete else
              ("unable_to_determine: manuscript not readable" if not order else "partial: " + "; ".join(problems[:6])))
    unc = list(packet.get("exceptions", [])) + a.uncertainty
    if packet["input"].get("sha256_match") is False:
        unc.append("Word file sha256 differs from the declared case value; judgements refer to the file actually read")
    for r in rows:
        if r.get("uncertainty"):
            unc.append(f"{r['id']}: {r['uncertainty']}")
    run_record = {
        "skill": "context-flag-judgement", "skill_version": VERSION,
        "tools": [packet.get("tool"), f"finalize.py {VERSION}"],
        "input": packet["input"], "case_id": packet.get("case_id"),
        "model": a.model if a.model and not a.model.strip().startswith("<") else "not exposed to the run (recorded as unknown)",
        "sampling": "harness defaults; no seed exposed",
        "python": platform.python_version(),
        "steps": ["extract_candidates.py -> manuscript.md, candidates.json, placeholder result.json",
                  "agent read manuscript.md in full and judged each candidate in context",
                  "finalize.py validated ids, labels, fields and verbatim quotes, wrote result.json/result.md"],
        "checks": {"candidates": len(order), "answered": len(rows), "problems": problems},
        "finished_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    result = {
        "case_id": packet.get("case_id"),
        "result": {"decisions": rows, "summary": {"candidates": len(order), "应修改": n_mod, "应保留": n_keep},
                   "scope_note": "Only the listed candidates are judged; no rewritten text is produced."},
        "evidence": [{"id": r.get("id"), "locator": r.get("locator"), "quotes": r.get("evidence")} for r in rows],
        "status": status,
        "uncertainties": unc or ["none beyond those recorded per candidate"],
        "run_record": run_record,
    }
    (out / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "run_record.json").write_text(json.dumps(run_record, ensure_ascii=False, indent=1), encoding="utf-8")
    md_lines = [f"# Candidate judgements — {packet.get('case_id')}", "",
                f"Status: {status}. 应修改 {n_mod}, 应保留 {n_keep}, candidates {len(order)}.", "",
                "| ID | Observed feature (trigger vs rule) | Decision | Contextual function | Evidence (paragraph: quote) | Direction | Must survive |",
                "|---|---|---|---|---|---|---|"]
    for r in rows:
        ev = "; ".join(f"{e.get('locator', e.get('paragraph'))}: “{e.get('quote', '')}”" for e in r.get("evidence") or [])
        cells = [r.get("id"), f"{r.get('observed_feature')} ({r.get('trigger_vs_rule')})", r.get("decision"), r.get("function"), ev,
                 r.get("direction"), r.get("protect")]
        md_lines.append("| " + " | ".join(str(x or "").replace("|", "/").replace("\n", " ") for x in cells) + " |")
    md_lines += ["", "Uncertainties: " + "; ".join(result["uncertainties"])]
    (out / "result.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    print(f"status: {status}")
    for p in problems:
        print("  PROBLEM", p)
    print(f"wrote {out/'result.json'}, {out/'result.md'}, {out/'run_record.json'}")
    sys.exit(0 if complete else 2)


if __name__ == "__main__":
    main()
