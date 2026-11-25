#!/usr/bin/env python3
"""Step 1. Read /input (case.json, target-fields.json, every material file), build the unit index, rank candidate
evidence units per requested field, and write a contract-complete placeholder /app/output/result.json at once.

Usage: python3 /skills/weekly-skill/scripts/fx_prepare.py [--input /input] [--fields PATH]
Prints a compact overview (< 4 KB). Full data: /app/work/fx/{case.json,fields.json,source.json,candidates.json}.
"""
import argparse
import math
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fxlib as L  # noqa: E402

STOP = set("""a an the of in on at to for from by with and or vs versus per as is are was were be been being this that
these those its their his her it which who whom what when where how than then into onto over under between among within
without each any all both either neither not no nor do does did done has have had value values number numbers field
reported report reports describe described description give given level levels effect effects result results data
paper study authors author using use used main based type types including include e g i etc""".split())

SYNONYMS = {
    "sample": ["n =", "n=", "subjects", "patients", "participants", "animals", "samples"],
    "size": ["n =", "n="], "participants": ["n =", "subjects", "patients"],
    "significance": ["p <", "p<", "p =", "p=", "significant"], "pvalue": ["p <", "p ="],
    "correlation": ["r =", "r=", "correlat"], "odds": ["or", "odds ratio"], "ratio": ["ratio"],
    "confidence": ["95%", "ci"], "interval": ["ci"], "temperature": ["°c", "k"], "duration": ["h", "min", "days", "weeks"],
    "time": ["h", "min", "days"], "dose": ["mg/kg", "dose"], "concentration": ["mm", "μm", "mg/l", "nmol", "mol"],
    "percentage": ["%"], "percent": ["%"], "rate": ["rate", "/h", "per"], "mean": ["mean", "±"], "sd": ["sd", "±"],
    "error": ["±", "sd", "se", "sem"], "limitation": ["limitation", "however"], "conclusion": ["conclude", "conclusion"],
    "age": ["years", "week", "old"], "replicates": ["triplicate", "duplicate", "n =", "independent", "replicate"],
    "replicate": ["triplicate", "duplicate", "n =", "independent"], "period": ["month", "year", "from", "to"],
    "baseline": ["baseline", "control", "compared"], "comparison": ["compared", "versus", "vs"],
    "units": [], "mortality": ["death", "died", "mortality", "survival"], "accuracy": ["accuracy", "auc", "%"], "weight": ["kg", "g"], "yield": ["yield", "%"], "efficiency": ["efficiency", "%"],
}


def norm_fields(obj):
    """Accept list / {fields|target_fields|targets|items: list} / {field_id: spec} and return [{field_id,name,spec}]."""
    lst = None
    if isinstance(obj, list):
        lst = obj
    elif isinstance(obj, dict):
        for k in ("fields", "target_fields", "targets", "items", "field_table", "requested_fields", "data"):
            if isinstance(obj.get(k), list):
                lst = obj[k]
                break
        if lst is None:
            cand = [v for v in obj.values() if isinstance(v, list) and v and isinstance(v[0], dict)]
            if cand:
                lst = cand[0]
            elif all(isinstance(v, (dict, str)) for v in obj.values()):
                lst = [dict(v, field_id=k) if isinstance(v, dict) else {"field_id": k, "name": v} for k, v in obj.items()]
    out = []
    for i, f in enumerate(lst or [], 1):
        if isinstance(f, str):
            f = {"field_id": f"field_{i:02d}", "name": f}
        if not isinstance(f, dict):
            continue
        fid = str(next((f[k] for k in ("field_id", "id", "fid", "key", "field") if k in f and f[k] not in (None, "")), f"field_{i:02d}"))
        name = next((f[k] for k in ("name", "label", "field_name", "title", "description", "question", "definition")
                     if isinstance(f.get(k), str) and f.get(k)), fid)
        out.append({"field_id": fid, "name": name, "spec": f})
    return out


def toks(s):
    s = L.norm(s)
    words = re.findall(r"[a-z0-9Ͱ-Ͽ一-鿿][a-z0-9Ͱ-Ͽ一-鿿:.+%/-]*", s)
    out = []
    for w in words:
        w = w.strip(".:/-")
        if len(w) < 2 or w in STOP:
            continue
        out.append(w)
        for part in re.split(r"[_/-]", w):
            if part and part != w and len(part) > 1 and part not in STOP:
                out.append(part)
    return out


def query_text(f):
    parts = []
    for k, v in f["spec"].items():
        if k in ("field_id", "id"):
            continue
        if isinstance(v, str):
            parts.append(v.replace("_", " "))
        elif isinstance(v, list):
            parts += [x for x in v if isinstance(x, str)]
    return " ".join(parts) or f["name"]


def rank(units, fields):
    N = max(1, len(units))
    utoks = [set(toks(u["text"] + " " + u.get("label", "") + " " + u.get("section", ""))) for u in units]
    utext = [L.norm(u["text"]) for u in units]
    df = {}
    for s in utoks:
        for t in s:
            df[t] = df.get(t, 0) + 1
    res = {}
    for f in fields:
        q = toks(query_text(f))
        qs = list(dict.fromkeys(q))
        extra = []
        for t in qs:
            extra += SYNONYMS.get(t, [])
        scores = []
        for i, u in enumerate(units):
            if not u["text"]:
                continue
            sc = 0.0
            for t in qs:
                if t in utoks[i] or (len(t) > 4 and t in utext[i]):
                    sc += math.log(1 + N / (1 + df.get(t, 0)))
            for e in set(extra):
                if e in utext[i]:
                    sc += 0.3
            if sc > 0:
                if u["kind"] == "table":
                    sc *= 1.15
                if "abstract" in (u.get("section") or "").lower():
                    sc *= 1.05
                scores.append((sc, u["id"]))
        scores.sort(reverse=True)
        res[f["field_id"]] = {"query_terms": qs[:20], "candidates": [{"id": i, "score": round(s, 2)} for s, i in scores[:8]]}
    return res


def placeholder(case, fields, notes):
    recs = []
    for f in fields:
        recs.append({"field_id": f["field_id"], "field_name": f["name"], "status": "extraction_failed",
                     "status_reason": "pending: not yet extracted (placeholder written at start of run)",
                     "value": None, "scalar": None, "unit": None, "statistic": None, "condition": None,
                     "comparator": None, "statement_type": None, "evidence": [], "confidence": "low"})
    res = {
        "case_id": case.get("case_id", "UNKNOWN"),
        "status": "partial" if fields else "input_error",
        "result": {"field_table": recs, "summary": {"n_fields": len(fields), "pending": len(fields)},
                   "material_notes": notes},
        "claims": [],
        "uncertainties": [{"type": "run_in_progress", "detail": "Placeholder; fields not yet extracted."}],
        "run_status": {"state": "in_progress", "updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
    }
    for k in (case.get("output_contract") or {}) if isinstance(case.get("output_contract"), dict) else []:
        res.setdefault(k, {"pending": "placeholder; filled by fx_finalize.py"})
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default=L.INPUT)
    ap.add_argument("--fields", default=None)
    a = ap.parse_args()
    L.ensure_dirs()
    case = L.load_json(os.path.join(a.input, "case.json"), None)
    notes = []
    if case is None:
        notes.append("case.json missing or not valid JSON")
        case = {}
    fpath = a.fields or os.path.join(a.input, "target-fields.json")
    if not os.path.exists(fpath):
        alt = [os.path.join(r, n) for r, _, ns in os.walk(a.input) for n in ns if "field" in n.lower() and n.endswith(".json")]
        fpath = alt[0] if alt else fpath
    fobj = L.load_json(fpath, None)
    fields = norm_fields(fobj) if fobj is not None else []
    if not fields:
        notes.append(f"target fields not found or empty at {fpath}")
        # fall back to fields named inside case.json, if any
        for k in ("target_fields", "fields", "requested_fields"):
            if k in case:
                fields = norm_fields(case[k])
                break
    units, mnotes, layouts = L.load_material(a.input)
    notes += mnotes
    if not os.path.exists(os.path.join(L.WORK, "t0.txt")):
        open(os.path.join(L.WORK, "t0.txt"), "w").write(str(time.time()))
    L.save_json(os.path.join(L.WORK, "case.json"), case)
    L.save_json(os.path.join(L.WORK, "fields.json"), {"source_path": fpath, "raw": fobj, "fields": fields})
    L.save_json(os.path.join(L.WORK, "source.json"), {"units": units, "notes": notes})
    for stem, pages in layouts.items():
        d = os.path.join(L.WORK, "layout", stem)
        os.makedirs(d, exist_ok=True)
        for i, p in enumerate(pages, 1):
            open(os.path.join(d, f"page{i}.txt"), "w", encoding="utf-8").write(p)
    cands = rank(units, fields)
    checks = L.consistency_scan(units)
    L.save_json(os.path.join(L.WORK, "consistency.json"), checks)
    L.save_json(os.path.join(L.WORK, "candidates.json"), cands)
    res_path = os.path.join(L.OUT, "result.json")
    if not os.path.exists(res_path):
        L.save_json(res_path, placeholder(case, fields, notes))
    # ---- overview
    kinds = {}
    for u in units:
        kinds[u["kind"]] = kinds.get(u["kind"], 0) + 1
    print(f"case_id={case.get('case_id')}  fields={len(fields)}  units={len(units)} {kinds}")
    for n in notes[:8]:
        print("  material:", L.clip(n, 160))
    extra_keys = [k for k in case if k not in ("case_id", "output_contract", "task_instruction", "source")]
    if extra_keys:
        print("  case.json other keys:", ", ".join(extra_keys[:15]))
    if isinstance(fobj, dict):
        other = {k: v for k, v in fobj.items() if not isinstance(v, list)}
        if other:
            print("  target-fields extra keys:", L.clip(other, 300))
    tabs = [u for u in units if u["kind"] == "table"]
    if tabs:
        print("  tables:", ", ".join(f"{u['id']}({L.clip(u['text'].splitlines()[0], 40)})" for u in tabs[:12]))
    scans = [u["id"] for u in units if u["kind"] == "no_text_layer"]
    if scans:
        print("  WARNING pages without text layer:", ", ".join(scans[:10]), "-> fields there: extraction_failed")
    if checks:
        print(f"CONSISTENCY SCAN ({len(checks)} automatic findings; each may be a source_conflict, verify before deciding):")
        for c in checks[:8]:
            print(f"  [{c['type']}] {L.clip(c['detail'], 230)}")
    print("fields (id | name | top candidate units):")
    for f in fields:
        c = cands[f["field_id"]]["candidates"][:4]
        print(f"  {f['field_id']} | {L.clip(f['name'], 70)} | {' '.join(x['id'] for x in c) or 'NONE'}")
    print(f"placeholder result.json: {res_path}. Next: fx_show.py --field <ids> (3-4 fields per call).")


if __name__ == "__main__":
    main()
