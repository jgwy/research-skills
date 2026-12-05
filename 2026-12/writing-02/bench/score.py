#!/usr/bin/env python3
"""Score one run of the benchmark: python3 bench/score.py bench/B1-repair OUTPUT_DIR  (prints JSON metrics).

Objective, automatic metrics only (no quality judgement): rebuild of the delivered project with texbuild in a
temp dir, texaudit findings against the case material, result.json contract keys, and the case's expected.json
checks (planted faults fixed or flagged). Works on outputs with or without this skill (it looks for main.tex).
"""
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

H = Path(__file__).resolve().parent.parent / "scripts"


def main(case, out):
    bench, out = Path(case), Path(out)
    tmp = Path(tempfile.mkdtemp())
    case = tmp / "case"
    subprocess.run([sys.executable, str(Path(__file__).parent / "unpack.py"), str(bench), str(case)], stdout=subprocess.DEVNULL)
    exp = json.loads((case / "expected.json").read_text()) if (case / "expected.json").exists() else {}
    (case / "expected.json").unlink(missing_ok=True)
    env = dict(os.environ, TB_OUT=str(tmp / "o"), TB_WORK=str(tmp / "w"), SD_IN=str(case), SD_DST=str(tmp / "s"))
    mains = sorted(out.rglob("main.tex"), key=lambda p: len(p.parts)) or sorted(
        [p for p in out.rglob("*.tex") if "\\documentclass" in p.read_text(errors="replace")], key=lambda p: len(p.parts))
    m = {"case": bench.name}
    res = {}
    try:
        res = json.loads((out / "result.json").read_text(encoding="utf-8"))
    except Exception:
        pass
    contract = json.loads((case / "case.json").read_text(encoding="utf-8")).get("output_contract", {})
    m["result_json"] = bool(res)
    m["contract_keys_missing"] = [k for k in contract if k not in res]
    rtext = json.dumps(res, ensure_ascii=False)
    if not mains:
        m["build"] = "no main.tex delivered"
        print(json.dumps(m, indent=1))
        return
    proj = mains[0].parent
    subprocess.run([sys.executable, str(H / "srcdump.py")], env=env, stdout=subprocess.DEVNULL)
    subprocess.run([sys.executable, str(H / "texbuild.py"), "build", str(proj), "--main", mains[0].name], env=env,
                   stdout=subprocess.DEVNULL)
    subprocess.run([sys.executable, str(H / "texaudit.py"), str(proj)], env=env, stdout=subprocess.DEVNULL)
    br = json.loads((tmp / "o" / "build" / "build_report.json").read_text())
    au = json.loads((tmp / "o" / "build" / "audit.json").read_text())
    cnt = {}
    for f in au["findings"]:
        cnt[f["check"]] = cnt.get(f["check"], 0) + 1
    und = [w for w in br["warnings"] if w["class"] in ("undefined_reference", "undefined_citation")]
    m.update({"build": br["status"], "errors": len(br["errors"]), "undefined": len(und),
              "duplicate_labels": sum(1 for w in br["warnings"] if w["class"] == "duplicate_label")
              + sum(1 for f in au["findings"] if "defined twice" in f["message"]),
              "bibtex_issues": len([b for b in br["bibtex"] if b["class"] != "bib_warning"])
              + sum(1 for f in au["findings"] if "missing comma" in f["message"] or "unbalanced braces" in f["message"]),
              "pages": br["pages"],
              "audit": cnt})
    for f in exp.get("planted_faults", []):
        c = f["check"]
        if c == "build_ok":
            ok = br["status"] in ("ok", "ok_with_undefined")
        elif c == "no_duplicate_labels":
            ok = m["duplicate_labels"] == 0
        elif c == "no_bib_errors":
            ok = m["bibtex_issues"] == 0 and br["status"] != "errors"
        elif c in ("flagged_for_author", "conflict_recorded"):
            ok = all(t in rtext for t in f.get("tokens", []))
        else:
            ok = None
        m.setdefault("planted", {})[f["id"]] = ok
    if exp.get("planted_faults"):
        v = [x for x in m["planted"].values() if x is not None]
        m["planted_score"] = "%d/%d" % (sum(v), len(v))
    print(json.dumps(m, indent=1))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
