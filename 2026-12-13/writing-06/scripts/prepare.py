"""Stage one manuscript-revision case and write a clause map for review.

Usage: python3 prepare.py [/input/case.json] [--work /app/work]

Copies the case materials into WORK/case/, numbers paragraphs and sentences of the
manuscript, marks candidate defensive cues (a cue is only a prompt to look, never a
decision), lists numbers, quotations and lock-like instructions in the record, and
starts WORK/run_record.json with input hashes. Writes WORK/scan.md.
"""
import argparse
import hashlib
import json
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

CUES = {
    "rebuttal-of-unmade-claim": [
        r"并不(意味着|代表|说明|表示|认为|主张)", r"(绝不|从未|无意|并非要)(主张|声称|认为|打算)", r"当然[，,]",
        r"we do not (claim|suggest|argue|imply)", r"this does not (mean|imply)", r"\bof course\b",
        r"not intended to", r"we never",
    ],
    "unsupported-doubt": [
        r"偶然", r"并不(完全)?可靠", r"保持.{0,6}谨慎", r"格外(小心|谨慎)", r"存疑", r"随时.{0,4}推翻",
        r"保留态度", r"may (simply )?be (due to )?chance", r"sceptic|skeptic", r"cautious", r"unreliable",
        r"overturn", r"with (great )?caution",
    ],
    "open-ended-confounders": [
        r"(等|等等)(诸多|多种|很多)?(因素|问题)", r"诸多因素", r"无法排除", r"尚未(意识|想到|发现)",
        r"other (factors|problems|issues)", r"cannot (rule out|exclude)", r"not yet (thought|aware)",
        r"(many|numerous|various) (factors|confounders)",
    ],
    "stacked-hedge": [
        r"(或许|也许|可能|似乎|在某种程度上|某种).{0,12}(或许|也许|可能|似乎|在某种程度上|某种)",
        r"\b(may|might|could|possibly|perhaps|somewhat|to some extent)\b.{0,40}\b(may|might|could|possibly|perhaps|somewhat|to some extent)\b",
    ],
    "sweeping-scope": [
        r"(所有|任何|一切)(国家|人群|情况|城市|患者|其他)", r"适用于所有", r"\b(all|any|every) (other )?(settings|populations|patients|cities|cases|contexts)\b",
    ],
}
NULL_CUES = r"无(统计学)?(显著)?差异|差异无统计学意义|未见|未达到|no (statistically )?significant|did not|not significant|null"
LOCK_CUES = r"原样|一字不改|不得改写|不作任何修改|不要修改|锁定|已确认|须保留|verbatim|unchanged|do not (edit|change|alter)|locked|approved"
QUOTE_RE = r"“[^”]{2,}”|「[^」]{2,}」|\"[^\"\n]{6,}\""
NUM_RE = r"[−\-–]?\d+(?:\.\d+)?"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sentences(par):
    parts = re.split(r"(?<=[。！？；!?;])|(?<=[.!?])\s+(?=[A-Z\"“])", par)
    return [p.strip() for p in parts if p and p.strip()]


def material_specs(materials):
    if isinstance(materials, dict):
        pairs = materials.items()
    elif isinstance(materials, list):
        pairs = (("", item) for item in materials)
    else:
        raise ValueError("Materials must be a list or a map of roles to paths.")
    for role, item in pairs:
        if isinstance(item, str):
            yield str(role), item
        elif isinstance(item, dict):
            path = item.get("path") or item.get("file") or item.get("filename")
            if not isinstance(path, str) or not path:
                raise ValueError("An attachment object needs a local path or file field.")
            yield str(item.get("role") or role), path
        else:
            raise ValueError("An attachment must name a file.")


def visible_text(path):
    if path.suffix.lower() != ".docx":
        return path.read_bytes().decode("utf-8-sig")
    from xml.etree import ElementTree as ET
    from zipfile import ZipFile
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    with ZipFile(path) as archive:
        body = ET.fromstring(archive.read("word/document.xml")).find(ns+"body")
    def flow(node):
        if node.tag in {ns+"del",ns+"moveFrom",ns+"instrText",ns+"delText"}:
            return ""
        if node.tag==ns+"t":return node.text or ""
        if node.tag==ns+"tab":return "\t"
        if node.tag in {ns+"br",ns+"cr"}:return "\n"
        return "".join(flow(ch) for ch in node)
    return "\n\n".join(flow(p) for p in body.iter(ns+"p"))


def stage_materials(base, work, mats):
    base=base.resolve()
    found=[];manuscripts=[]
    for role, name in material_specs(mats):
        path=Path(name)
        if path.is_absolute() and path.parts[1:2]==("input",): path=base/path.relative_to("/input")
        elif not path.is_absolute():path=base/path
        if not path.is_file():
            matches=[f for f in base.rglob(path.name) if f.is_file()]
            if len(matches)>1:raise ValueError("Ambiguous attachment: "+name)
            if not matches:
                print("Material not found: "+name,file=sys.stderr);continue
            path=matches[0]
        path=path.resolve();relative=path.relative_to(base)
        dst=work/"case"/"materials"/relative
        dst.parent.mkdir(parents=True,exist_ok=True)
        if path.suffix.lower()==".docx":
            dst=dst.with_name(dst.name+".txt")
            dst.write_text(visible_text(path),encoding="utf-8")
        else:shutil.copyfile(path,dst)
        found.append((role,path,dst))
        if re.search(r"manuscript|original|draft|原稿|讨论稿",role,re.I):manuscripts.append(dst)
    if len(manuscripts)>1:raise ValueError("Multiple manuscript roles; determine the requested version before editing.")
    original=manuscripts[0] if manuscripts else next((d for _,p,d in found if re.search(r"original|draft|manuscript|原稿",p.name,re.I)),None)
    if original is None:original=next((d for _,_,d in found if d.suffix.lower() in {".txt",".md"} and "evidence" not in d.name.lower()),None)
    records=[d for _,_,d in found if d!=original]
    if original:
        alias=work/"case"/"original.txt";shutil.copyfile(original,alias);original=alias
    return found,original,records


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("case", nargs="?", default="/input/case.json")
    ap.add_argument("--work", default="/app/work")
    a = ap.parse_args()
    case_path = Path(a.case)
    case = json.loads(case_path.read_text(encoding="utf-8"))
    base = case_path.parent
    work = Path(a.work)
    (work / "case").mkdir(parents=True, exist_ok=True)
    mats = case.get("materials") or []
    found,original,records=stage_materials(base,work,mats)
    for extra in base.glob("*.md"):
        dest=work/"case"/"context"/extra.name
        dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(extra,dest)

    out = ["# Clause map (cues are prompts to look, not decisions)", ""]
    out.append(f"case_id: {case.get('case_id')}")
    out.append(f"task: {case.get('task') or case.get('task_instruction')}")
    out.append(f"manuscript: {original}")
    out.append(f"records: {', '.join(str(r) for r in records)}")
    out.append("")
    if original is not None:
        text = original.read_text(encoding="utf-8")
        lines = text.splitlines()
        out.append("## Manuscript by paragraph and sentence")
        pno = 0
        for ln, line in enumerate(lines, 1):
            if not line.strip():
                continue
            pno += 1
            out.append(f"### P{pno} (source line {ln})")
            for sno, s in enumerate(sentences(line), 1):
                tags = [k for k, pats in CUES.items() if any(re.search(p, s, re.I) for p in pats)]
                if re.search(NULL_CUES, s, re.I):
                    tags.append("NULL-RESULT-keep")
                if re.search(QUOTE_RE, s):
                    tags.append("QUOTATION-verbatim")
                nums = re.findall(NUM_RE, s)
                tag = f" [{'; '.join(tags)}]" if tags else ""
                numtxt = f" {{numbers: {' '.join(nums)}}}" if nums else ""
                out.append(f"- P{pno}.S{sno}{tag}{numtxt}: {s}")
        out.append("")
        quotes = re.findall(QUOTE_RE, text)
        out.append("## Quotations in the manuscript (keep verbatim unless the record says otherwise)")
        out += [f"- {q}" for q in quotes] or ["- none"]
        out.append("")
    out.append("## Record lines that look like locks or authorisation limits")
    hits = 0
    for r in records:
        for ln, line in enumerate(visible_text(r).splitlines(), 1):
            if re.search(LOCK_CUES, line, re.I):
                out.append(f"- {r.name}:{ln}: {line.strip()}")
                hits += 1
    if not hits:
        out.append("- none found by pattern; still read the whole record")
    out.append("")
    out.append("## Record section ids (use as material_id with the file name)")
    for r in records:
        for line in visible_text(r).splitlines():
            if re.match(r"#{1,4}\s", line) or re.search(r"(材料编号|Material ID|ID)[:：]", line):
                out.append(f"- {r.name}: {line.strip()}")
    (work / "scan.md").write_text("\n".join(out) + "\n", encoding="utf-8")

    record = {
        "started_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "case_id": case.get("case_id"),
        "inputs": {str(p): sha(p) for _, p, _ in found},
        "manuscript": str(original) if original else None,
        "steps": [{"step": "prepare", "command": "python3 scripts/prepare.py " + str(case_path), "output": str(work / "scan.md")}],
    }
    (work / "run_record.json").write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    print((work / "scan.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
