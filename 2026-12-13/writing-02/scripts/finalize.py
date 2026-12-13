#!/usr/bin/env python3
"""finalize: attach the machine-verified build record to result.json and check the contract (stdlib only).

Usage
  python3 finalize.py [--project /app/output/latex] [--main main.tex]

Reads /input/case.json, /app/output/result.json (written by the agent), /app/output/build/build_report.json
(texbuild) and /app/output/build/audit.json (texaudit). It
  1. writes /app/output/latex/build.sh and /app/output/BUILD.md (engine, TeX Live, exact commands and passes,
     package versions, PDF sha256) from the real build report;
  2. adds result.json["reproducibility"] and result.json["verification"] (build status, errors, undefined
     refs/cites, audit findings by check, PDF pages, unresolved ?? in the PDF text) - measured, not written by hand;
  3. checks case_id and that every output_contract key exists and is non-empty, that every file path named in
     result.json exists under /app/output, and prints what is missing.
It never invents content: missing fields are reported, not filled.
"""
import json
import os
import re
import sys
from pathlib import Path

OUT = Path(os.environ.get("TB_OUT", "/app/output"))
CASE = Path(os.environ.get("TB_CASE", "/input/case.json"))


def load(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:
        return default


def paths_in(o, acc):
    if isinstance(o, dict):
        for v in o.values():
            paths_in(v, acc)
    elif isinstance(o, list):
        for v in o:
            paths_in(v, acc)
    elif isinstance(o, str) and re.fullmatch(r"[\w./-]+\.(tex|bib|pdf|png|md|csv|json|sh|log|cls|sty|txt|docx)", o):
        acc.add(o)
    return acc


def main(argv):
    proj = Path("/app/output/latex")
    mainf = "main.tex"
    for i, a in enumerate(argv):
        if a == "--project":
            proj = Path(argv[i + 1])
        if a == "--main":
            mainf = argv[i + 1]
    case = load(CASE, {}) or {}
    res = load(OUT / "result.json")
    if res is None:
        print("result.json missing or not valid JSON at %s: write it first (every output_contract key + case_id)" % (OUT / "result.json"))
        return 1
    br = load(OUT / "build" / "build_report.json", {}) or {}
    au = load(OUT / "build" / "audit.json", {}) or {}
    problems = []
    if br:
        cmds = [c["cmd"] for c in br.get("commands", [])]
        sh = ["#!/bin/sh", "# Reproduce the PDF: run from this directory. Generated from the measured build.",
              "set -e", "export SOURCE_DATE_EPOCH=1700000000 FORCE_SOURCE_DATE=1"] + cmds
        if proj.exists():
            (proj / "build.sh").write_text("\n".join(sh) + "\n", encoding="utf-8")
        md = ["# Build record (measured)", "",
              "- Engine: %s (%s)" % (br.get("engine"), br.get("engine_banner", "")),
              "- TeX Live: %s" % br.get("texlive"),
              "- Main file: %s/%s" % (proj.name, br.get("main")),
              "- Passes: %s; status: %s; pages: %s" % (br.get("passes"), br.get("status"), br.get("pages")),
              "- PDF sha256: %s" % br.get("pdf_sha256", "n/a (no PDF)"), "",
              "## Commands (in %s/)" % proj.name, "", "```sh"] + cmds + ["```", "",
              "Or: `cd %s && sh build.sh`. SOURCE_DATE_EPOCH fixes the PDF timestamps so rebuilds are comparable." % proj.name,
              "", "## Package versions loaded (from the log)", ""] + ["- " + p for p in br.get("packages", [])[:80]]
        kept = br.get("preserved_source_inputs") or {}
        if any(kept.values()):
            md += ["", "## Supplied inputs retained in the clean build", ""]
            for role, paths in kept.items():
                md.extend(f"- {role}: {path}" for path in paths)
        (OUT / "BUILD.md").write_text("\n".join(md) + "\n", encoding="utf-8")
        res["reproducibility"] = {"engine": br.get("engine"), "engine_version": br.get("engine_banner"),
                                  "texlive": br.get("texlive"), "commands": cmds, "passes": br.get("passes"),
                                  "pdf_sha256": br.get("pdf_sha256"), "record": "BUILD.md",
                                  "rebuild": "cd %s && sh build.sh" % proj.name,
                                  "packages_loaded": len(br.get("packages", []))}
    else:
        problems.append("no build report: run texbuild.py build before finalize")
    cnt = {}
    for f in au.get("findings", []):
        cnt[f["check"]] = cnt.get(f["check"], 0) + 1
    und = [w.get("key") for w in br.get("warnings", []) if w.get("class") in ("undefined_reference", "undefined_citation")]
    res["verification"] = {
        "build_status": br.get("status", "not built"), "errors": len(br.get("errors", [])),
        "undefined_refs_or_cites": und, "pages": br.get("pages"),
        "unresolved_marks_in_pdf_text": br.get("pdf_unresolved_marks"),
        "overfull_boxes": sum(1 for w in br.get("warnings", []) if w.get("class") == "overfull"),
        "audit_findings": cnt, "audit_file": "build/audit.json" if au else None,
        "method": "texbuild.py clean-room build + texaudit.py static checks; numbers checked against the material text"}
    unc = [f["message"].split()[2] for f in au.get("findings", []) if "is never cited" in f.get("message", "")]
    if unc:
        res["verification"]["uncited_bib_entries"] = unc
        problems.append(".bib entries never cited: %s - delete them (\\cite and .bib must match one to one) unless the "
                        "work order asks for the full list; if kept on purpose, say so in decisions" % ", ".join(unc[:10]))
    blen = (au.get("stats") or {})
    rng = re.search(r"(\d{2,5})\s*[-–—~～至到]\s*(\d{2,5})\s*(汉字|字|中文字|words?|英文词|词)", json.dumps(case, ensure_ascii=False))
    if rng and blen:
        lo, hi = int(rng.group(1)), int(rng.group(2))
        n = blen.get("body_cjk_chars", 0) if rng.group(3) in ("汉字", "字", "中文字") else blen.get("body_words", 0)
        res["verification"]["body_length"] = {"requested": rng.group(0), "measured": n,
                                              "unit": "CJK chars" if rng.group(3) in ("汉字", "字", "中文字") else "words"}
        if n < 0.9 * lo or n > 1.1 * hi:
            problems.append("body length %d is outside the requested %s: cover the requested material fully (every "
                            "source point, definitions, transitions) or trim; if the material cannot support it, mark "
                            "that requirement 'partly met' with the reason" % (n, rng.group(0)))
    # repair/migrate: diff the supplied project against the delivered one; every hunk must have a change_log row
    inp = CASE.parent
    srcmain = None
    for p in sorted(inp.rglob("*.tex"), key=lambda x: len(x.parts)) if inp.exists() else []:
        try:
            if "\\documentclass" in p.read_text(encoding="utf-8", errors="replace"):
                srcmain = p
                break
        except Exception:
            pass
    if srcmain is not None and proj.exists():
        import difflib
        sdir = srcmain.parent
        hunks, dl = [], []
        names = sorted({str(p.relative_to(sdir)) for p in sdir.rglob("*") if p.is_file() and p.suffix in (".tex", ".bib", ".cls", ".sty")}
                       | {str(p.relative_to(proj)) for p in proj.rglob("*") if p.is_file() and p.suffix in (".tex", ".bib")})
        for rel in names:
            a = (sdir / rel).read_text(encoding="utf-8", errors="replace").splitlines() if (sdir / rel).exists() else []
            b = (proj / rel).read_text(encoding="utf-8", errors="replace").splitlines() if (proj / rel).exists() else []
            d = list(difflib.unified_diff(a, b, "original/" + rel, "latex/" + rel, n=1, lineterm=""))
            dl += d
            for ln in d:
                m = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", ln)
                if m:
                    hunks.append((rel, int(m.group(1)), int(m.group(2) or 1)))
        (OUT / "changes.diff").write_text("\n".join(dl) + "\n", encoding="utf-8")
        rows = (res.get("change_log") or {}).get("changes") or [] if isinstance(res.get("change_log"), dict) else []
        def covered(rel, start, ln):
            for r in rows:
                f = str(r.get("file") or "")
                try:
                    line = int(r.get("line") or 0)
                except (TypeError, ValueError):
                    line = 0
                if f and (f.endswith(rel) or rel.endswith(f)) and (line == 0 or start - 3 <= line <= start + ln + 3):
                    return True
            return False
        unrec = ["%s:%d" % (rel, st) for rel, st, ln in hunks if not covered(rel, st, ln)]
        res["verification"]["diff"] = {"file": "changes.diff", "original": str(sdir), "hunks": len(hunks),
                                       "files_changed": len({h[0] for h in hunks}), "hunks_without_change_log_row": unrec}
        if unrec:
            problems.append("edits not recorded in change_log.changes (file:line of the new file): " + ", ".join(unrec[:15]))
    cid = case.get("case_id")
    if cid and res.get("case_id") != cid:
        problems.append("case_id is %r, case.json says %r" % (res.get("case_id"), cid))
        res["case_id"] = cid
    for k in (case.get("output_contract") or {}):
        if k not in res or res[k] in (None, "", [], {}):
            problems.append("output_contract key '%s' missing or empty" % k)
    if "status" not in res:
        problems.append("no 'status' field (complete / complete_with_open_checks / partial / failed)")
    missing = sorted(p for p in paths_in(res, set()) if not (OUT / p).exists() and not (proj / p).exists()
                     and not p.startswith("/input"))
    if missing:
        problems.append("paths named in result.json that do not exist under /app/output: " + ", ".join(missing[:12]))
    if br.get("status") not in ("ok",) and res.get("status") in ("complete", "completed", "success"):
        problems.append("status says complete but the build status is %s" % br.get("status"))
    (OUT / "result.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print("result.json: %d keys, %d bytes; build %s, %s error(s), undefined %d, audit %s" % (
        len(res), (OUT / "result.json").stat().st_size, br.get("status"), len(br.get("errors", [])), len(und),
        ", ".join("%s=%d" % kv for kv in sorted(cnt.items())) or "clean"))
    if problems:
        print("FIX:")
        for p in problems:
            print("  - " + p)
        return 1
    print("OK: contract keys present, files exist, BUILD.md + latex/build.sh written.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
