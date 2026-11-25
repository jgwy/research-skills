#!/usr/bin/env python3
"""ga_result.py - write /app/output/result.json with every output_contract field of the case + case_id.

Called by ga_build.py / ga_edit.py after every build; also usable alone:
  python3 ga_result.py --init [--case /input/case.json] [--out /app/output]   # early skeleton (status partial)
  python3 ga_result.py --spec /app/work/ga_spec.json [--report /app/output/build_report.json]

Field values come from the spec, the latest build report, the edit log and (for fields this script does not know)
spec["result_fields"][<field>]. Nothing is invented: unknown fields without a spec value are marked as such.
"""
import argparse
import glob
import json
import os
import time

KNOWN = ("case_id", "status", "editable_source", "export_artifact", "content_map", "compliance_checks", "exceptions")


def load_case(case_path):
    try:
        return json.load(open(case_path, encoding="utf-8"))
    except Exception:
        return {}


def contract_fields(case):
    oc = case.get("output_contract")
    if isinstance(oc, dict):
        f = list(oc.get("fields") or oc.get("required") or oc.keys())
    elif isinstance(oc, list):
        f = [x if isinstance(x, str) else (x.get("name") or x.get("field") or str(x)) for x in oc]
    elif isinstance(oc, str):
        f = [x.strip() for x in oc.replace(";", ",").split(",") if x.strip()]
    else:
        f = []
    for k in KNOWN:
        if k not in f:
            f.append(k)
    return f


def init_result(case_path, out):
    case = load_case(case_path)
    os.makedirs(out, exist_ok=True)
    res = {}
    for f in contract_fields(case):
        res[f] = None
    res.update({"case_id": case.get("case_id", "unknown"), "status": "partial",
                "editable_source": None, "export_artifact": None, "content_map": [],
                "compliance_checks": [{"check": "build", "result": "fail", "detail": "figure not built yet (skeleton written at start)"}],
                "exceptions": [{"type": "run_incomplete", "detail": "skeleton result; the figure build has not finished"}]})
    for f in res:
        if res[f] is None:
            res[f] = "pending: not produced yet"
    json.dump(res, open(os.path.join(out, "result.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    return res


def content_map(spec, report):
    tr = report.get("trace", {})
    ent_tr = {e.get("id"): e for e in tr.get("entities", [])}
    ser_tr = {}
    for s in tr.get("series", []):
        ser_tr.setdefault(s.get("label"), s)
    q_tr = {q["element"]: q for q in tr.get("quotes", [])}
    rows = []
    for pi, p in enumerate(spec.get("panels") or []):
        P = "panels[%d]" % pi
        rows.append({"element": "panel-%d" % (pi + 1), "layer": "layer-panels", "role": p.get("role"), "text": p.get("heading"),
                     "statement": p.get("text"), "source": p.get("text_source") or p.get("source"),
                     "quote_check": q_tr.get(P + ".text", {}).get("status")})
        for e in p.get("entities") or []:
            t = ent_tr.get(e.get("id"), {})
            rows.append({"element": "ent-%s" % e.get("id"), "layer": "layer-entities", "role": "entity:" + str(e.get("kind", "generic")),
                         "text": e.get("label"), "group": e.get("group"), "source": e.get("source"),
                         "auto_trace": {"status": t.get("status"), "locator": t.get("locator")}})
        for r in p.get("relations") or []:
            rows.append({"element": "rel-%s-%s-%s" % (r.get("from"), r.get("type"), r.get("to")), "layer": "layer-relations",
                         "role": "relation", "text": "%s --%s--> %s%s" % (r.get("from"), r.get("type"), r.get("to"),
                                                                         (" (" + r["label"] + ")") if r.get("label") else ""),
                         "source": r.get("source"), "evidence_strength": r.get("evidence", "stated in source")})
        ch = p.get("chart")
        if ch:
            for s in ch.get("series") or []:
                if isinstance(s.get("values"), list):
                    cats = ch.get("categories") or []
                    srcs = s.get("sources") if isinstance(s.get("sources"), list) else []
                    errs = s.get("errs") if isinstance(s.get("errs"), list) else []
                    for vi, v in enumerate(s["values"]):
                        lab = "%s / %s" % (s.get("label"), cats[vi] if vi < len(cats) else vi + 1)
                        t = ser_tr.get(lab, {})
                        rows.append({"element": "point:%s" % lab, "layer": "layer-data", "role": "data_point", "text": lab,
                                     "value": v, "error": errs[vi] if vi < len(errs) else None, "unit": ch.get("unit"),
                                     "group": s.get("group"), "encoding": "%s; series colour + marker/dash" % ch.get("type", "grouped_bar"),
                                     "source": srcs[vi] if vi < len(srcs) else s.get("source"),
                                     "auto_trace": {"status": t.get("status"), "locator": t.get("locator")}})
                    continue
                t = ser_tr.get(s.get("label"), {})
                rows.append({"element": "bar:%s" % s.get("label"), "layer": "layer-data", "role": "data_point",
                             "text": s.get("label"), "value": s.get("value"), "error": s.get("err"), "unit": ch.get("unit"),
                             "group": s.get("group"), "encoding": "bar length (axis from %s) + printed value + group colour" % (ch.get("axis_min", 0)),
                             "source": s.get("source"), "derived_from": s.get("derived_from"),
                             "auto_trace": {"status": t.get("status"), "locator": t.get("locator")}})
        der = {d["element"]: d for d in tr.get("derived", [])}
        num = {}
        for n in tr.get("numbers", []):
            num.setdefault(n["element"], []).append({"number": n["text"], "status": n["status"], "locator": n.get("locator")})
        for hi, h in enumerate(p.get("highlights") or []):
            if not isinstance(h, dict):
                continue
            path = "%s.highlights[%d]" % (P, hi)
            rows.append({"element": "panel-%d-highlight%d" % (pi + 1, hi + 1), "layer": "layer-data", "role": "highlight",
                         "text": "%s %s" % (h.get("value"), h.get("label", "")), "source": h.get("source"),
                         "derived_from": h.get("derived_from"), "derivation_check": der.get(path, {}).get("status"),
                         "auto_trace": num.get(path, [])})
        for bi, b in enumerate(p.get("bullets") or []):
            b = b if isinstance(b, dict) else {"text": b}
            rows.append({"element": "panel-%d-bullet%d" % (pi + 1, bi + 1), "layer": "layer-text", "role": "bullet",
                         "text": b.get("text"), "source": b.get("source"), "quote_check": q_tr.get("%s.bullets[%d]" % (P, bi), {}).get("status")})
    for gid, g in (spec.get("groups") or {}).items():
        g = g if isinstance(g, dict) else {"label": str(g)}
        rows.append({"element": "legend-swatch-%s" % gid, "layer": "layer-legend", "role": "colour_group", "text": g.get("label"),
                     "source": g.get("source", "group definition in spec")})
    return rows


def write_result(case_path, out, spec, report):
    case = load_case(case_path)
    fields = contract_fields(case)
    checks = report.get("checks", [])
    fails = [c for c in checks if c["result"] == "fail"]
    exc = []
    for e in spec.get("exceptions") or []:
        exc.append(e if isinstance(e, dict) else {"type": "note", "detail": str(e)})
    for c in fails:
        exc.append({"type": "check_failed", "check": c["check"], "detail": c["detail"][:400]})
    files = report.get("files", {})
    st = spec.get("status")
    if not st:
        st = "completed" if not fails and files.get("png") and files.get("pdf") else ("partial" if files.get("svg") else "failed")
    edit_log = None
    elp = os.path.join(out, "edit_log.json")
    if os.path.exists(elp):
        try:
            edit_log = json.load(open(elp, encoding="utf-8"))
        except Exception:
            edit_log = None
    versions = []
    for rp in sorted(glob.glob(os.path.join(out, "build_report*.json"))):
        try:
            r = json.load(open(rp, encoding="utf-8"))
            versions.append({"tag": r.get("tag"), "built_at_utc": r.get("built_at_utc"), "spec_sha256": r.get("spec_sha256"),
                             "svg": r.get("files", {}).get("svg"), "sha256": r.get("sha256")})
        except Exception:
            pass
    res = {
        "case_id": case.get("case_id", spec.get("case_id", "unknown")),
        "status": st,
        "editable_source": {
            "svg": files.get("svg"), "spec": files.get("spec_copy"),
            "format": "SVG 1.1, text as <text> (editable), %d named layers (inkscape:groupmode=layer), stable ids, "
                      "data-source attribute per element; no embedded raster" % len(report.get("svg", {}).get("layers", [])),
            "layers": report.get("svg", {}).get("layers"),
            "rebuild_command": "python3 <skill>/scripts/ga_build.py --spec %s --out %s" % (files.get("spec_copy"), out),
            "edit_command": "python3 <skill>/scripts/ga_edit.py --spec %s --ops ops.json --tag v2" % files.get("spec_copy"),
            "element_count": report.get("element_count")},
        "export_artifact": {
            "png": {"path": files.get("png"), "width_px": report.get("canvas", {}).get("width_px"),
                    "height_px": report.get("canvas", {}).get("height_px"), "dpi": report.get("canvas", {}).get("dpi"),
                    "sha256": report.get("sha256", {}).get(files.get("png"))},
            "pdf": {"path": files.get("pdf"), "sha256": report.get("sha256", {}).get(files.get("pdf")),
                    "fonts": next((c["detail"] for c in checks if c["check"] == "pdf_export_fonts_embedded"), None)},
            "physical_size_mm": [report.get("canvas", {}).get("width_mm"), report.get("canvas", {}).get("height_mm")],
            "renderer": report.get("export", {}).get("renderer"), "fonts": report.get("export", {}).get("fonts"),
            "colour": "Okabe-Ito colour-blind-safe palette, sRGB; values printed on bars so colour is never the only channel",
            "build_report": os.path.join(out, "build_report%s.json" % ("" if report.get("tag") in (None, "v1") else "_" + report.get("tag")))},
        "content_map": content_map(spec, report),
        "compliance_checks": checks,
        "exceptions": exc or [{"type": "none", "detail": "no failed checks; see uncertainty for judgement calls"}],
    }
    extra = spec.get("result_fields") or {}
    for f in fields:
        if f in res:
            continue
        if f in extra:
            res[f] = extra[f]
            continue
        fl = f.lower()
        if any(w in fl for w in ("source_file", "sources", "material", "input")):
            res[f] = spec.get("source_files") or "see content_map[].source"
        elif any(w in fl for w in ("caption", "legend")):
            res[f] = spec.get("caption") or "see caption.md"
        elif any(w in fl for w in ("version", "change", "edit", "record", "history", "log")):
            res[f] = {"versions": versions, "edit_log": edit_log}
        elif "uncertain" in fl:
            res[f] = spec.get("uncertainty") or []
        elif any(w in fl for w in ("check", "qa", "validation")):
            res[f] = checks
        elif any(w in fl for w in ("figure", "artifact", "output", "file")):
            res[f] = {"svg": files.get("svg"), "png": files.get("png"), "pdf": files.get("pdf")}
        else:
            res[f] = "not produced: field '%s' has no value in spec.result_fields" % f
    # always-present traceability extras (not contract fields, harmless)
    res.setdefault("workorder_requirements", report.get("requirements") or [])
    res.setdefault("source_files", spec.get("source_files"))
    res.setdefault("caption", spec.get("caption"))
    res.setdefault("on_figure_vs_caption", spec.get("caption_only") or [])
    res.setdefault("uncertainty", spec.get("uncertainty") or [])
    res.setdefault("version_record", {"versions": versions, "edit_log": edit_log, "tool": report.get("tool"),
                                      "written_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
    res.setdefault("source_trace_summary", {k: {s: sum(1 for x in report.get("trace", {}).get(k, []) if x.get("status") == s)
                                                for s in ("found", "verbatim", "partial", "derived", "not_found")}
                                            for k in ("numbers", "entities", "quotes")})
    json.dump(res, open(os.path.join(out, "result.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    return res


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--init", action="store_true")
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--spec")
    ap.add_argument("--report")
    a = ap.parse_args()
    if a.init:
        try:
            os.makedirs("/app/work", exist_ok=True)
            if not os.path.exists("/app/work/.ga_t0"):
                open("/app/work/.ga_t0", "w").write(str(time.time()))
        except Exception:
            pass
        r = init_result(a.case, a.out)
        print("skeleton result.json written: fields %s" % list(r.keys()))
    else:
        spec = json.load(open(a.spec, encoding="utf-8"))
        rep = json.load(open(a.report or os.path.join(a.out, "build_report.json"), encoding="utf-8"))
        r = write_result(a.case, a.out, spec, rep)
        print("result.json written: status=%s, %d content_map rows, %d exceptions" % (r["status"], len(r["content_map"]), len(r["exceptions"])))
