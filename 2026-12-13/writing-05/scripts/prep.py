#!/usr/bin/env python3
"""Build a private claim sheet from a discussion-drafting case.

Usage: python3 prep.py CASE_JSON WORK_DIR
Reads the case manifest, resolves its materials relative to the manifest, and writes
WORK_DIR/sheet.md (for the writer) and WORK_DIR/sheet.json (for check.py). Standard library only.
"""
from claim_scope import identify_records
import hashlib
import json
import re
import sys
from pathlib import Path

# Source-status classes, checked in this order; the first match wins for each outline item.
STATUS_RULES = [
    ("SUGGESTION", r"未获批|未批准|尚未批|未落实|未安排|待审批|尚未立项|未立项|not (?:yet )?(?:approved|funded|scheduled)|pending approval|unfunded|declined"),
    ("SPECULATION", r"推测|猜测|无数据|没有数据|speculat|guess|no data"),
    ("QUESTION", r"提问|疑问|问题|待核实|未核实|是否|会不会|是不是|question|unverified|\?|？"),
    ("SUGGESTION", r"建议|未立项|也许可以|或许可以|suggest|could try|unfunded"),
    ("PLAN", r"计划|已立项|已批准|已获批|下一步|后续|planned|approved|next step"),
    ("BOUNDARY", r"设计边界|范围|局限|限制|边界|scope|limitation|boundary"),
    ("INTERPRETATION", r"解释|机制|interpret|mechanism"),
    ("FACT", r"记录|结果|测得|观察|record|result|measured|observed"),
]
NO_RECORD = r"记录未涉及|无记录|未记录|无数据|没有数据|not recorded|no record|no data"
USE = {
    "FACT": "state plainly with its number, interval and condition",
    "BOUNDARY": "attach once to the specific conclusion it limits",
    "INTERPRETATION": "keep as the author's interpretation, tied to what was actually measured and its limit",
    "QUESTION": "do not write as a defect; omit, or answer it with a recorded fact if the record settles it",
    "SPECULATION": "omit (no data); never present as a likely cause or mechanism",
    "PLAN": "closing future-tense sentence with the stated scope and timing",
    "SUGGESTION": "omit or at most name it as untested scope; not a required next step",
    "UNTAGGED": "check the records yourself and assign a class",
}
NUM = re.compile(r"[−+-]?\d+(?:\.\d+)?")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def classify(text):
    tag = " ".join(re.findall(r"[【\[(（]([^】\])）]{1,40})[】\])）]", text)) or text
    for name, pattern in STATUS_RULES:
        if re.search(pattern, tag, re.I):
            return name
    for name, pattern in STATUS_RULES:
        if re.search(pattern, text, re.I):
            return name
    return "UNTAGGED"


def outline_items(text):
    items = []
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        s = re.sub(r"^(?:[-*+]|\d+[.)、])\s*", "", s)
        cls = classify(s)
        items.append({"text": s, "status": cls, "no_record": bool(re.search(NO_RECORD, s, re.I)),
                      "use": USE[cls]})
    return items


def walk_unrecorded(obj, path=""):
    """Collect values stored under keys that name untested or unrecorded things."""
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = f"{path}.{k}" if path else k
            if re.search(r"not_|untested|unrecorded|missing|limitation|scope|未", k, re.I):
                out.append((p, v))
            out.extend(walk_unrecorded(v, p))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out.extend(walk_unrecorded(v, f"{path}[{i}]"))
    return out


def main():
    case_path, work = Path(sys.argv[1]), Path(sys.argv[2])
    work.mkdir(parents=True, exist_ok=True)
    case = json.loads(case_path.read_text(encoding="utf-8"))
    base = case_path.parent
    task = case.get("task") or case.get("task_instruction") or ""
    m = re.search(r"(\d{2,5})\s*[—–~\-至到]+\s*(\d{2,5})\s*(字|词|words?)", task)
    target = [int(m.group(1)), int(m.group(2)), m.group(3)] if m else None
    lang = "zh" if re.search(r"中文|汉字|字", task) else ("en" if re.search(r"English|英文", task, re.I) else "as task")
    files, outline, numbers, unrecorded, missing = [], [], {}, [], []
    materials=case.get("materials") or []
    if isinstance(materials,dict):
        materials=[{"path":v,"role":k} if isinstance(v,str) else v for k,v in materials.items()]
    if isinstance(materials,str):
        materials=[materials]
    for descriptor in materials:
        rel=descriptor if isinstance(descriptor,str) else descriptor.get("path") or descriptor.get("filename")
        if not isinstance(rel,str):
            missing.append(str(descriptor))
            continue
        role=descriptor.get("role","") if isinstance(descriptor,dict) else ""
        p = base / rel
        if not p.is_file():
            missing.append(rel)
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        is_outline=bool(re.search(r"outline|提纲|大纲",rel+" "+str(role),re.I))
        files.append({"path": rel, "sha256": sha(p), "chars": len(text), "is_outline":is_outline})
        numbers[rel] = sorted(set(NUM.findall(text)), key=lambda x: (len(x), x))
        if is_outline:
            outline.extend(outline_items(text))
        if rel.endswith(".json"):
            try:
                unrecorded.extend(walk_unrecorded(json.loads(text)))
            except json.JSONDecodeError:
                pass
    # Outline-like files that are not named as such: fall back to any markdown with status brackets.
    if not outline:
        for entry in files:
            p = base / entry["path"]
            if p.is_file() and p.suffix == ".md":
                t = p.read_text(encoding="utf-8", errors="replace")
                if t.count("【") >= 3:
                    entry["is_outline"]=True
                    outline.extend(outline_items(t))
    record_numbers, measured_intervals=identify_records(base,files)
    sheet = {"record_numbers":record_numbers,"measured_intervals":measured_intervals,"case_id": case.get("case_id"), "case_dir": str(base.resolve()), "task": task, "length_target": target, "language": lang,
             "manifest_sha256": sha(case_path), "materials": files, "missing_materials": missing,
             "outline": outline, "unrecorded_or_untested": unrecorded, "source_numbers": numbers}
    (work / "sheet.json").write_text(json.dumps(sheet, ensure_ascii=False, indent=1), encoding="utf-8")
    lines = [f"# Claim sheet: {case.get('case_id')}", "", f"Task: {task}", "",
             f"Length target: {target}  Language: {lang}", ""]
    if missing:
        lines += [f"MISSING MATERIALS: {missing}", ""]
    lines += ["## Outline items by source status (verify each against the records; the tag is a hint)", ""]
    for i, it in enumerate(outline, 1):
        flag = " [no record]" if it["no_record"] else ""
        lines.append(f"{i}. {it['status']}{flag}: {it['text']}\n   -> {it['use']}")
    lines += ["", "## Recorded as untested / unrecorded (real boundaries; attach only where an inference needs them)", ""]
    for p, v in unrecorded:
        lines.append(f"- {p}: {json.dumps(v, ensure_ascii=False)}")
    if measured_intervals:
        lines.append("## Measurements and their associated uncertainty")
        for row in measured_intervals[:30]:
            lines.append(f"- {row['path']}.{row['estimate_key']} = {row['estimate']} with {row['interval_key']} {row['interval']}")
    lines += ["", "## Fill before drafting: one row per claim",
              "| claim (group, outcome, condition) | number + interval/test, unit | status | use: main / attached boundary / plan / omit |",
              "|---|---|---|---|", ""]
    (work / "sheet.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
