#!/usr/bin/env python3
"""finalize 1.0.0 - assemble /app/output/result.json from figkit reports + the agent's notes.json.

  python3 finalize.py --case /input/case.json --reports R1.json[,R2.json] --notes /app/work/notes.json \
                      [--out /app/output/result.json]

notes.json (written by the agent, every key optional):
  {"status": "completed|partial|failed", "summary": "...", "figure_request": "...",
   "entities": [{"name": "GeneA", "source": "paper.pdf p1 legend"}],
   "decisions": ["grouped bars because ...", ...],
   "edits": [{"request": "...", "spec_from": "...", "spec_to": "...", "changes": "see diff file"}],
   "manual_confirmations": ["..."], "uncertainty": ["..."],
   "material_missing": ["..."], "cannot_determine": ["..."], "run_failures": ["..."],
   "fields": {"<contract key>": <value to use verbatim>}}
Every output_contract key is filled: by notes.fields if given, else by name heuristics from the reports.
The six checkpoints (scientific entities, spatial relations, data encoding, legend/labels,
editable source, export format) are always reported, each with evidence and pass / warn / fail.
"""
import csv, json, os, re, sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from figkit import contract_names


def arg(name, default=None):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


case = json.load(open(arg("--case", "/input/case.json"), encoding="utf-8"))
contract = contract_names(case.get("output_contract"))
reports = []
for p in (arg("--reports", "") or "").split(","):
    if p and os.path.exists(p):
        reports.append(json.load(open(p, encoding="utf-8")))
notes = {}
if arg("--notes") and os.path.exists(arg("--notes")):
    notes = json.load(open(arg("--notes"), encoding="utf-8"))
out = arg("--out", "/app/output/result.json")

issues = [dict(i, figure=r["figure_id"]) for r in reports for i in r.get("issues", [])]
errors = [i for i in issues if i["level"] == "error"]
warns = [i for i in issues if i["level"] == "warning"]


def lvl(bad, warn):
    return "fail" if bad else ("warn" if warn else "pass")


MAP_KEYS = ("element_id", "glyph", "category", "series", "value_plotted", "error_low", "error_high", "n", "derivation",
            "source_file", "sheet", "columns", "source_rows", "source_cells", "source_ref", "readback_ok")
MAX_ROWS = 400 if len(reports) < 3 else 200
editable, exports, cmap, moved, lines = [], [], [], {}, []


def map_row(x):
    """Listed fields of a map row; a data mark that was not confirmed by readback says so and why."""
    rec = {k: x.get(k, "") for k in MAP_KEYS}
    if x.get("glyph") != "annotation" and x.get("readback_ok") != "True":
        rec["readback_ok"] = "False" if x.get("readback_ok") == "False" else "not read back"
        rec["readback_note"] = x.get("readback_note") or "no readback value for this mark type"
    return rec


def compact(rec):
    """One map row = one line of result.json (empty fields left out)."""
    lines.append(json.dumps({k: v for k, v in rec.items() if v not in ("", None)}, ensure_ascii=False))
    return "@@ROW%d@@" % (len(lines) - 1)


for r in reports:
    ex = r["exports"]
    editable.append({"figure_id": r["figure_id"], "svg": ex["svg"]["path"], "svg_sha256": ex["svg"]["sha256"],
                     "text_is_live_text": ex["svg"]["text_is_editable"], "text_elements": ex["svg"]["text_elements"],
                     "traceable_glyph_ids": ex["svg"]["traceable_glyph_ids"], "fonts": ex["svg"]["fonts"],
                     "spec": r["spec"], "spec_sha256": r["spec_sha256"],
                     "working_spec_sha256": r.get("spec_rendered_from_sha256"),
                     "spec_note": "delivered copy of the working spec; only data/text paths differ (relative); spec_diff.json "
                                  "quotes the working spec's sha256",
                     "rebuild": "sh %s/reproduce.sh  (figkit + spec + copies of the source data in source/data/, sha256-checked)" % r["source_folder"],
                     "size_mm": ex["svg"]["size_mm"], "preset": r["preset"], "export_params": r.get("export_params")})
    exports.append({"figure_id": r["figure_id"],
                    "pdf": {"path": ex["pdf"]["path"], "sha256": ex["pdf"]["sha256"], "fonts_embedded": ex["pdf"]["fonts"].get("all_embedded"),
                            "font_type": ex["pdf"]["font_type"]},
                    "png": {k: ex["png"].get(k) for k in ("path", "sha256", "width_px", "height_px", "dpi", "colour_type", "transparent")},
                    "size_mm": ex["svg"]["size_mm"], "colour_space": ex["colour_space"],
                    "pixel_check": r.get("pixel_check")})
    rows = list(csv.DictReader(open(r["content_map_csv"], encoding="utf-8")))
    data_dir = os.path.join(r["source_folder"], "data")
    for v in r["data_sources"].values():  # where the plotted table was read from -> the copy delivered with the figure
        c_ = os.path.join(data_dir, os.path.basename(v["path"]))
        if os.path.exists(c_):
            v["delivered_copy"] = c_
            moved[v["path"]] = c_
    if r.get("spec_rendered_from"):
        moved[r["spec_rendered_from"]] = r["spec"]
    shown = [compact(map_row(x)) for x in rows[:MAX_ROWS]]
    unread = [x["element_id"] for x in rows if x.get("glyph") != "annotation" and x.get("readback_ok") != "True"]
    cmap.append({"figure_id": r["figure_id"], "content_map_csv": r["content_map_csv"], "elements": r["elements"],
                 "readback_ok": r["readback_ok"], "readback_checked": r["readback_checked"],
                 "data_sources": {k: dict({"file": v["path"], "sheet": v.get("sheet"), "sha256": v["sha256"], "rows": v["n_rows"],
                                           "transforms": [t["transform"].get("note") for t in v.get("transforms", [])]},
                                          **({"delivered_copy": v["delivered_copy"]} if v.get("delivered_copy") else {}),
                                          **({"block_range": v["range"], "header_rows": v.get("header_rows")} if v.get("range") else {}),
                                          **({"wide_to_long": v["wide"]} if v.get("wide") else {}))
                                  for k, v in r["data_sources"].items()},
                 "marks_inside_elements": r.get("part_marks", 0), "marks_inside_elements_readback_ok": r.get("part_marks_readback_ok", 0),
                 "marks_not_confirmed_by_readback": {"count": len(unread), "ids": unread[:40]},
                 "map_rows_total": len(rows), "map_rows_listed_here": len(shown), "element_map": shown})

# in-place edits of supplied drawings (svg_tool.py edit writes <out>.changes.json)
inplace = []
for dp, _, fs in os.walk(os.path.dirname(out)):
    for f in fs:
        if f.endswith(".changes.json"):
            try:
                c = json.load(open(os.path.join(dp, f), encoding="utf-8"))
            except Exception:
                continue
            inplace.append({"edited_file": c.get("output"), "original": c.get("source"),
                            "original_sha256": c.get("source_sha256"), "edited_sha256": c.get("output_sha256"),
                            "edits": [{"op": e["edit"].get("op"), "reason": e["edit"].get("reason"),
                                       "status": e.get("status"), "changed": e.get("occurrences_changed")}
                                      for e in c.get("edits", [])], "change_log": os.path.join(dp, f)})
for c in inplace:
    editable.insert(0, {"in_place_corrected_svg": c["edited_file"], "original": c["original"],
                        "note": "supplied drawing corrected in place; nodes not listed in its change log are byte-identical"})
def _dedup(xs):
    seen, out_ = set(), []
    for x in xs:
        k = json.dumps(x, sort_keys=True, default=str)
        if k not in seen:
            seen.add(k)
            out_.append(x)
    return out_


ent = _dedup([e for r in reports for e in r.get("entity_checks", [])])
lab = _dedup([e for r in reports for e in r.get("label_checks", [])])
codes = lambda *c: [i for i in issues if i["code"] in c]
checks = {
    "scientific_entities": {"result": ("warn" if codes("entity_not_in_source") or not ent else "pass"),
                            "evidence": ent or "no entity list checked", "notes_entities": notes.get("entities")},
    "spatial_relations": {"result": lvl(codes("annotation_target"), codes("text_overlap", "text_clipped", "legend_occludes_data")),
                          "evidence": "text bounding-box overlap, clipping and legend-over-data checks after layout; auto fixes: %s"
                                      % list(dict.fromkeys(i["message"] for i in codes("auto_fix")))},
    "data_encoding": {"result": lvl(codes("readback_mismatch", "missing_column", "data_source"), codes("duplicate_keys", "magnitude_span", "unit_mismatch", "mark_not_read_back", "point_outside_axis")),
                      "evidence": ["%s: %d/%d glyphs read back from the written SVG equal the source value (tolerance 0.5%% of axis)"
                                   % (r["figure_id"], r["readback_ok"], r["readback_checked"]) for r in reports]},
    "legend_and_labels": {"result": lvl(codes("legend_mismatch", "axis_label_missing", "glyph_missing"), codes("unit_missing", "err_meaning", "legend_off", "tick_label", "annotation_unsourced")),
                          "evidence": lab[:30]},
    "editable_source": {"result": lvl(not editable or not all(e.get("text_is_live_text", True) for e in editable), False),
                        "evidence": "SVG with live <text> and per-glyph ids linked to content_map; spec + figkit.py + reproduce.sh in source/"},
    "export_format": {"result": lvl(codes("pdf_font_not_embedded", "export_failed"), codes("low_dpi", "too_wide", "font_substituted")),
                      "evidence": [{"pdf_fonts_embedded": e["pdf"]["fonts_embedded"], "png": "%sx%s px @%s dpi %s" % (
                          e["png"]["width_px"], e["png"]["height_px"], e["png"]["dpi"], e["png"]["colour_type"]),
                          "size_mm": e["size_mm"]} for e in exports]},
}
exceptions = {
    "material_missing": notes.get("material_missing", []),
    "cannot_determine": notes.get("cannot_determine", []) + notes.get("uncertainty", []),
    "run_failures": notes.get("run_failures", []) + [i["message"] for i in errors],
    "data_warnings": list(dict.fromkeys("%s: %s" % (i["figure"], i["message"]) for i in warns)),
}
status = notes.get("status") or ("completed" if reports and not errors else ("partial" if reports else "failed"))
status_reason = None
if checks["data_encoding"]["result"] == "fail" and str(status).lower() not in ("partial", "failed", "error"):
    status_reason = "status set to partial (notes said %s): data encoding check failed: %s" % (status, "; ".join(
        "%s: %s" % (i["figure"], i["message"]) for i in codes("readback_mismatch", "missing_column", "data_source"))[:600])
    status = "partial"
change_record = {"edits": notes.get("edits", []), "in_place_edits": inplace, "decisions": notes.get("decisions", []),
                 "manual_confirmations": notes.get("manual_confirmations", []),
                 "versions": [{"figure_id": r["figure_id"], "tool": r["version"], "renderer": r["renderer"],
                               "python": r["python"], "spec_sha256": r["spec_sha256"]} for r in reports]}

std = {"status": status, "editable_source": editable, "export_artifact": exports, "content_map": cmap,
       "compliance_checks": checks, "exceptions": exceptions, "change_record": change_record}


def pick(key):
    k = key.lower()
    if status_reason and "status" in k:
        return status
    if key in (notes.get("fields") or {}):
        return notes["fields"][key]
    if k == "case_id":
        return case.get("case_id")
    if k in std:
        return std[k]
    if "source" in k and ("change" in k or "record" in k or "provenance" in k):
        return {"content_map": std["content_map"], "change_record": change_record}
    rules = [("status", "status"), ("editable", "editable_source"), ("source_file", "editable_source"),
             ("export", "export_artifact"), ("preview", "export_artifact"), ("render", "export_artifact"),
             ("map", "content_map"), ("mapping", "content_map"), ("trace", "content_map"), ("element", "content_map"),
             ("check", "compliance_checks"), ("compliance", "compliance_checks"), ("valid", "compliance_checks"),
             ("qa", "compliance_checks"), ("exception", "exceptions"), ("uncertain", "exceptions"),
             ("limit", "exceptions"), ("error", "exceptions"), ("issue", "exceptions"), ("change", "change_record"),
             ("record", "change_record"), ("provenance", "change_record"), ("version", "change_record"),
             ("source", "content_map"), ("summary", None), ("result", None)]
    for frag, target in rules:
        if frag in k:
            if target is None:
                return notes.get("summary") or "see editable_source / export_artifact / content_map"
            if frag == "source" and "change" in k:
                return {"content_map": std["content_map"], "change_record": change_record}
            return std[target]
    return notes.get(key, notes.get("summary", "see result.json sections editable_source, export_artifact, content_map"))


res = {"case_id": case.get("case_id"), "status": None, "summary": notes.get("summary", "")}
for k in contract:
    res[k] = pick(k)
res["case_id"] = case.get("case_id")
if res.get("status") is None:
    res["status"] = status
for k, v in std.items():
    res.setdefault(k, v)
if status_reason:
    res["status_reason"] = status_reason
res["summary"] = notes.get("summary", "")
res["figure_request"] = notes.get("figure_request", "")
res["artifacts_index"] = sorted(os.path.join(dp, f) for dp, _, fs in os.walk(os.path.dirname(out)) for f in fs)[:80]
body = json.dumps(res, indent=1, ensure_ascii=False, default=str)
for a, b in sorted(moved.items(), key=lambda kv: -len(kv[0])):
    if a.startswith("/app/work"):  # working paths are not delivered: point at the copies in the output folder
        body = body.replace(json.dumps(a, ensure_ascii=False)[1:-1], json.dumps(b, ensure_ascii=False)[1:-1])
body = re.sub(r'"@@ROW(\d+)@@"', lambda m: lines[int(m.group(1))], body)
json.loads(body)
open(out, "w", encoding="utf-8").write(body + "\n")
missing = [k for k in contract if k not in res]
print("wrote %s status=%s contract_keys=%d missing=%s errors=%d warnings=%d checks=%s" % (
    out, status, len(contract), missing, len(errors), len(warns), {k: v["result"] for k, v in checks.items()}))
