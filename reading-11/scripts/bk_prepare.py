#!/usr/bin/env python3
"""Step 1: inventory the case, index the material, find the workorder, write a card template and a valid draft
result.json at once.  python3 bk_prepare.py [--input /input] [--work /app/work] [--out /app/output]"""
import argparse, hashlib, json, os, re, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bk_lib  # noqa: E402

DEFAULT_CONTRACT = {"case_id": "", "status": "", "result": "", "claims": "", "uncertainties": ""}


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def draft_result(case, status, note, extra):
    contract = case.get("output_contract") if isinstance(case.get("output_contract"), dict) else DEFAULT_CONTRACT
    r = {k: None for k in contract}
    r.update({"case_id": case.get("case_id", "UNKNOWN"), "status": status,
              "result": {"stage": "draft written by bk_prepare.py; cards not yet built", "note": note, **extra},
              "claims": [], "uncertainties": [{"type": "run_state", "description": note}]})
    for k in contract:
        if r.get(k) is None:
            r[k] = {"note": "filled at finalize"}
    return r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    a = ap.parse_args()
    os.makedirs(a.work, exist_ok=True); os.makedirs(a.out, exist_ok=True)
    t0 = time.time()
    case_path = os.path.join(a.input, "case.json")
    try:
        case = json.load(open(case_path, encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        case = {"case_id": "UNKNOWN"}
        r = draft_result(case, "input_error", f"case.json unreadable: {e}", {})
        json.dump(r, open(os.path.join(a.out, "result.json"), "w"), ensure_ascii=False, indent=1)
        print("INPUT_ERROR case.json unreadable:", e); return
    items, files, warnings = bk_lib.load_materials(a.input)
    by_id = {it["paragraph_id"]: it for it in items}
    # workorder: structured lists anywhere in case.json or other json inputs, else prose in the instruction
    cands = bk_lib.find_workorder(case, "case.json")
    for f in files:
        if f["file"].endswith(".json"):
            try:
                cands += bk_lib.find_workorder(json.load(open(os.path.join(a.input, f["file"]), encoding="utf-8")), f["file"])
            except Exception:  # noqa: BLE001
                pass
    cands.sort(key=lambda c: (-c["score"], abs(len(c["items"]) - 4)))
    wo_src, wo_items = None, []
    if cands:
        wo_src, wo_items = cands[0]["path"], cands[0]["items"]
    else:
        txt = " ".join(str(case.get(k, "")) for k in ("task_instruction", "task", "instruction"))
        wo_items = bk_lib.prose_workorder(txt)
        wo_src = "task_instruction (prose)" if wo_items else None
    instr = json.dumps(case, ensure_ascii=False)
    referenced = sorted(set(bk_lib.PID_RE.findall(instr + json.dumps(wo_items, ensure_ascii=False))))
    dangling = [p for p in referenced if p not in by_id]
    slots = []
    n = len(wo_items) if wo_items else 4
    for i in range(n):
        w = wo_items[i] if i < len(wo_items) else {}
        wtxt = json.dumps(w, ensure_ascii=False)
        ids = [p for p in bk_lib.PID_RE.findall(wtxt)]
        slots.append({"item_id": str(w.get("item_id") or w.get("id") or f"Q{i + 1}"), "workorder_entry": w,
                      "task_type": "", "question": "", "input_material": [p for p in ids if p in by_id],
                      "answerable": True, "reference_answer": "", "key_facts": [], "forbidden": [], "evidence": [],
                      "scoring_rule": {}, "difficulty": "", "difficulty_reason": "", "notes": ""})
    lic = None
    for k in ("license", "data_license", "licence", "rights"):
        for d in (case, case.get("source") if isinstance(case.get("source"), dict) else {}):
            if isinstance(d, dict) and d.get(k):
                lic = d[k]
    src = case.get("source") if isinstance(case.get("source"), dict) else {}
    meta = {"case_id": case.get("case_id"), "case_sha256": sha(case_path), "source": src,
            "data_license_default": lic or "not stated in the case; organizer-supplied material, evaluation use only (verify before redistribution)",
            "materials": [{**f, "sha256": sha(os.path.join(a.input, f["file"]))} for f in files],
            "n_paragraphs": len(items), "tables": [it["paragraph_id"] for it in items if "table" in it["type"].lower()],
            "workorder_source": wo_src, "workorder_n": len(wo_items), "referenced_ids": referenced, "dangling_ids": dangling,
            "warnings": warnings, "output_contract": case.get("output_contract"),
            "task_instruction": case.get("task_instruction")}
    meta["prepare_time_unix"] = time.time()
    json.dump(meta, open(os.path.join(a.work, "case_meta.json"), "w"), ensure_ascii=False, indent=1)
    json.dump({"paragraphs": items}, open(os.path.join(a.work, "material_index.json"), "w"), ensure_ascii=False, indent=1)
    with open(os.path.join(a.work, "outline.txt"), "w", encoding="utf-8") as f:
        for it in items:
            f.write(f"{it['paragraph_id']} | {it['type'][:9]} | {it['section'][:18]} | {re.sub(r'\s+', ' ', it['text'])[:110]}\n")
    json.dump({"version_note": "", "items": slots}, open(os.path.join(a.work, "cards.template.json"), "w"), ensure_ascii=False, indent=1)
    status = "partial"
    note = "draft only"
    if not items:
        status = "insufficient_evidence" if files else "input_error"
        note = "no paragraph/table text found in the inputs" if files else "no material files in /input"
    r = draft_result(case, status, note, {"workorder_source": wo_src, "workorder_items": wo_items,
                                          "dangling_ids": dangling})
    json.dump(r, open(os.path.join(a.out, "result.json"), "w"), ensure_ascii=False, indent=1)
    # summary (< 4 KB)
    print(f"case {case.get('case_id')} | materials {[f['file'] for f in files]} | paragraphs {len(items)} | tables {meta['tables'][:12]}")
    print(f"license default: {meta['data_license_default']}")
    print(f"workorder from {wo_src}: {len(wo_items)} items")
    for i, w in enumerate(wo_items[:8]):
        print(f"  [{i + 1}] {json.dumps(w, ensure_ascii=False)[:300]}")
    if dangling:
        print(f"DANGLING ids (referenced but absent from material): {dangling}")
    for w in warnings[:6]:
        print("WARNING", w)
    shown, budget = [], 2200
    for pid in referenced:
        if pid in by_id and budget > 200:
            t = bk_lib.render_html_table(by_id[pid]["text"])
            t = t if len(t) <= 700 else t[:700] + " ...[cut; bk_show.py for the rest]"
            shown.append(f"== {pid} [{by_id[pid]['type']}]\n{t}"); budget -= len(t)
    if shown:
        print("Referenced paragraphs (verbatim):"); print("\n".join(shown))
    print(f"wrote /app/work: case_meta.json material_index.json outline.txt cards.template.json; draft result.json ({status}); {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
