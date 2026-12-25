#!/usr/bin/env python3
"""rk_run.py: one-shot runner for deep-research-evidence-kit 4.1.0.

Accepts EITHER a single research_bundle.json OR two compact JSON files (default in --work:
part1_screen_plan.json + part2_evidence_syn.json) to avoid hitting 16k-token reply caps on
large/complex cases. Writes standard work JSONs, executes rk_find.py --plan, rk_calc.py (when
calculations exist), and rk_finalize.py --profile deep, and prints a concise audit summary.

Usage:
  python3 rk_run.py [bundle.json ...] [--work /app/work] [--out /app/output] [--profile deep] [--render]
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent


def load_merged(paths, work: Path):
    if not paths:
        candidates = [work / "part1_screen_plan.json", work / "part2_evidence_syn.json"]
        existing = [p for p in candidates if p.is_file()]
        if existing:
            paths = [str(p) for p in existing]
        elif (work / "research_bundle.json").is_file():
            paths = [str(work / "research_bundle.json")]
        else:
            raise FileNotFoundError("no bundle files found (expected part1_screen_plan.json + part2_evidence_syn.json, or research_bundle.json)")
    merged = {}
    for ps in paths:
        p = Path(ps)
        if not p.is_file():
            raise FileNotFoundError(f"bundle file not found: {p}")
        if p.stat().st_size == 0:
            raise ValueError(f"bundle file is empty (0 bytes — likely truncated write): {p}")
        obj = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(obj, dict):
            raise ValueError(f"bundle root must be a JSON object: {p}")
        for k, v in obj.items():
            merged[k] = v
    return merged, paths


def main():
    ap = argparse.ArgumentParser(description="One-shot runner: bundle(s) -> find --plan -> calc -> finalize")
    ap.add_argument("bundles", nargs="*", help="One or more JSON files to merge (defaults to part1+part2 or research_bundle.json)")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--profile", default="deep")
    ap.add_argument("--render", action="store_true")
    a = ap.parse_args()

    work = Path(a.work)
    out = Path(a.out)
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)

    try:
        b, used = load_merged(a.bundles, work)
    except Exception as e:
        print(f"ERROR: {e}; fix the JSON file(s) and re-run rk_run.py")
        sys.exit(2)

    print(f"rk_run.py: loaded {', '.join(Path(u).name for u in used)}")

    if "screening" in b:
        (work / "screening.json").write_text(json.dumps(b["screening"], ensure_ascii=False, indent=1), encoding="utf-8")
    plan = b.get("search_plan")
    syn = b.get("synthesis") if isinstance(b.get("synthesis"), dict) else {}
    if not plan and isinstance(syn.get("subquestions"), list):
        plan = [
            {
                "id": sq.get("id"),
                "topic": sq.get("text") or sq.get("topic") or "",
                "query": (sq.get("search") or {}).get("query") if isinstance(sq.get("search"), dict) else str(sq.get("search") or ""),
                "scope": (sq.get("search") or {}).get("scope", "all") if isinstance(sq.get("search"), dict) else "all",
                "depends_on": sq.get("depends_on") or [],
                "stop_rule": (sq.get("search") or {}).get("stop_rule", "") if isinstance(sq.get("search"), dict) else "",
            }
            for sq in syn["subquestions"]
            if isinstance(sq, dict) and ((isinstance(sq.get("search"), dict) and sq["search"].get("query")) or isinstance(sq.get("search"), str))
        ]
    if plan:
        (work / "search_plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    if "evidence" in b:
        (work / "evidence.json").write_text(json.dumps(b["evidence"], ensure_ascii=False, indent=1), encoding="utf-8")
    if syn:
        if isinstance(plan, list) and not syn.get("subquestions"):
            syn["subquestions"] = [
                {
                    "id": q.get("id"),
                    "text": q.get("topic") or "",
                    "depends_on": q.get("depends_on") or [],
                    "order": i + 1,
                    "search": {"query": q.get("query") or "", "scope": q.get("scope") or "all", "stop_rule": q.get("stop_rule") or ""},
                    "status": "answered",
                }
                for i, q in enumerate(plan) if isinstance(q, dict)
            ]
        (work / "synthesis.json").write_text(json.dumps(syn, ensure_ascii=False, indent=1), encoding="utf-8")

    calcs = b.get("calculations")
    calc_items = calcs.get("calculations", []) if isinstance(calcs, dict) else (calcs if isinstance(calcs, list) else [])

    print("\n=== [1/3] rk_find.py --plan ===")
    if plan:
        r_find = subprocess.run([sys.executable, str(HERE / "rk_find.py"), "--plan", "--work", str(work)],
                                capture_output=True, text=True, timeout=60)
        print((r_find.stdout or r_find.stderr).strip()[:2000])
    else:
        print("skipped (no search_plan)")

    print("\n=== [2/3] rk_calc.py ===")
    if calc_items:
        spec_p = work / "calc_spec.json"
        spec_p.write_text(json.dumps({"calculations": calc_items}, ensure_ascii=False, indent=1), encoding="utf-8")
        r_calc = subprocess.run([sys.executable, str(HERE / "rk_calc.py"), str(spec_p), "--work", str(work)],
                                capture_output=True, text=True, timeout=60)
        print((r_calc.stdout or r_calc.stderr).strip()[:1600])
    else:
        print("skipped (no calculations)")

    print("\n=== [3/3] rk_finalize.py ===")
    cmd_fin = [sys.executable, str(HERE / "rk_finalize.py"), "--profile", a.profile, "--work", str(work), "--out", str(out)]
    if a.render:
        cmd_fin.append("--render")
    r_fin = subprocess.run(cmd_fin, capture_output=True, text=True, timeout=90)
    print((r_fin.stdout or "").strip()[:3000])
    if r_fin.stderr:
        print("STDERR:", r_fin.stderr.strip()[:600])

    ver_p = out / "verification.json"
    if ver_p.is_file():
        v = json.loads(ver_p.read_text(encoding="utf-8"))
        if v.get("errors", 0) == 0 and v.get("warnings", 0) == 0:
            print("\nREADY: 0 errors, 0 warnings. STOP immediately with a 3-line summary.")
        elif v.get("errors", 0) == 0:
            print(f"\nCLEAN (0 errors, {v.get('warnings')} warn): fix only real warnings once or STOP now.")
        else:
            print(f"\nFIX NEEDED ({v.get('errors')} error(s)): patch the JSON file(s) and re-run rk_run.py.")
    sys.exit(r_fin.returncode)


if __name__ == "__main__":
    main()
