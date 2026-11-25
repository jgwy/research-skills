#!/usr/bin/env python3
"""ga_edit.py - source-preserving edit: apply JSON ops to the spec, rebuild as a new version, diff the SVGs.

Usage:
  python3 ga_edit.py --spec /app/output/ga_spec.json --ops /app/work/ops.json --tag v2 [--out /app/output]
ops.json: {"reason": "...", "requested_by": "workorder|qa", "ops": [
   {"op": "set",    "path": "panels/2/chart/series/0/value", "value": 7.3, "source": "Table 4"},
   {"op": "add",    "path": "panels/1/entities", "value": {...}},          # append to a list
   {"op": "remove", "path": "panels/0/bullets/1"}]}
The old version's files are kept untouched; the new spec is written as ga_spec_<tag>.json and rebuilt with
ga_build.py --tag <tag>. edit_log.json records each op, the element-level SVG diff (added / removed / changed /
unchanged ids) and the preservation ratio, then result.json is rewritten to point at the new version.
"""
import argparse
import copy
import json
import os
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))


def walk(doc, path):
    parts = [p for p in path.strip("/").split("/") if p != ""]
    cur = doc
    for p in parts[:-1]:
        cur = cur[int(p)] if isinstance(cur, list) else cur.setdefault(p, {})
    return cur, parts[-1] if parts else None


def apply(spec, ops):
    log = []
    for o in ops:
        par, key = walk(spec, o["path"])
        old = None
        if o["op"] == "set":
            if isinstance(par, list):
                old = par[int(key)]
                par[int(key)] = o["value"]
            else:
                old = par.get(key)
                par[key] = o["value"]
        elif o["op"] == "add":
            tgt = par[int(key)] if isinstance(par, list) else par.setdefault(key, [])
            tgt.append(o["value"])
        elif o["op"] == "remove":
            old = par.pop(int(key)) if isinstance(par, list) else par.pop(key, None)
        else:
            raise SystemExit("unknown op %s" % o["op"])
        log.append({"op": o["op"], "path": o["path"], "old": old, "new": o.get("value"), "source": o.get("source")})
    return log


def svg_elems(path):
    out = {}
    try:
        root = ET.parse(path).getroot()
    except Exception:
        return out
    for e in root.iter():
        i = e.get("id")
        if i:
            txt = "".join(e.itertext()) if e.tag.endswith("text") else ""
            out[i] = (tuple(sorted((k, v) for k, v in e.attrib.items())), txt)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", required=True, help="spec of the version being edited")
    ap.add_argument("--ops", required=True)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--sources", default="/app/work/sources")
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--old-svg", help="SVG of the version being edited (default graphical_abstract.svg in --out)")
    a = ap.parse_args()
    ops = json.load(open(a.ops, encoding="utf-8"))
    if isinstance(ops, list):
        ops = {"ops": ops}
    spec = json.load(open(a.spec, encoding="utf-8"))
    new = copy.deepcopy(spec)
    log = apply(new, ops["ops"])
    new_spec = os.path.join(a.out, "ga_spec_%s.json" % a.tag)
    json.dump(new, open(new_spec, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    old_svg = a.old_svg or os.path.join(a.out, "graphical_abstract.svg")
    r = subprocess.run([sys.executable, os.path.join(HERE, "ga_build.py"), "--spec", new_spec, "--out", a.out, "--sources", a.sources,
                        "--case", a.case, "--tag", a.tag, "--no-result"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=55)
    print(r.stdout.decode("utf-8", "replace")[-2500:])
    new_svg = os.path.join(a.out, "graphical_abstract_%s.svg" % a.tag)
    A, B = svg_elems(old_svg), svg_elems(new_svg)
    added = sorted(set(B) - set(A))
    removed = sorted(set(A) - set(B))
    changed = sorted(i for i in set(A) & set(B) if A[i] != B[i])
    unchanged = len(set(A) & set(B)) - len(changed)
    entry = {"tag": a.tag, "from_spec": os.path.abspath(a.spec), "to_spec": new_spec, "from_svg": old_svg, "to_svg": new_svg,
             "time_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "reason": ops.get("reason"),
             "requested_by": ops.get("requested_by"), "ops": log,
             "svg_diff": {"added": added[:60], "removed": removed[:60], "changed": changed[:80], "unchanged_count": unchanged,
                          "preserved_ratio": round(unchanged / max(1, len(A)), 3)},
             "old_files_kept": os.path.exists(old_svg)}
    elp = os.path.join(a.out, "edit_log.json")
    hist = []
    if os.path.exists(elp):
        try:
            hist = json.load(open(elp, encoding="utf-8"))
        except Exception:
            hist = []
    hist.append(entry)
    json.dump(hist, open(elp, "w", encoding="utf-8"), indent=1, ensure_ascii=False, default=str)
    sys.path.insert(0, HERE)
    import ga_result
    rep = json.load(open(os.path.join(a.out, "build_report_%s.json" % a.tag), encoding="utf-8"))
    ga_result.write_result(a.case, a.out, new, rep)
    print("EDIT %s: %d op(s); svg elements added %d, removed %d, changed %d, unchanged %d (preserved %.0f%%)" % (
        a.tag, len(log), len(added), len(removed), len(changed), unchanged, 100 * entry["svg_diff"]["preserved_ratio"]))
    print("changed ids: %s" % (changed[:15] + added[:5]))


if __name__ == "__main__":
    main()
