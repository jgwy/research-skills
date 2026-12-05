#!/usr/bin/env python3
"""Reread a discussion draft against its case sheet and records.

Usage: python3 check.py WORK_DIR DRAFT
Needs WORK_DIR/sheet.json from prep.py. Prints findings to review (not verdicts) and appends one entry to
WORK_DIR/record.json (material hashes, draft hash, findings) so the run can be replayed. Standard library only.
"""
import datetime
import hashlib
import json
import re
import sys
from pathlib import Path

HEDGES_ZH = ["可能", "或许", "也许", "似乎", "大概", "一定程度上", "某种程度", "在一定程度", "不能排除", "无法排除",
             "尚不能", "难以确定", "有待", "需谨慎", "应谨慎", "谨慎解读", "潜在", "或将", "并非完全", "不一定"]
HEDGES_EN = ["may", "might", "could", "possibly", "perhaps", "potentially", "to some extent", "cannot be ruled out",
             "should be interpreted with caution", "it is possible", "appears to", "seems"]
GENERIC = ["更多研究", "进一步研究", "需谨慎", "谨慎解读", "谨慎解释", "仍需验证", "尚需验证", "存在一定局限",
           "存在诸多", "其他因素", "待核实", "仍待", "尚待检验", "尚无法评估", "无法评估", "无法判定", "不能归因",
           "难以排除", "不能排除", "无法排除", "多种因素", "混杂因素", "偏倚", "more research", "further research",
           "interpreted with caution", "other factors", "confound", "bias"]
META = ["提纲", "合作者", "研究记录", "记录未涉及", "【", "】", "evidence.", "outline", ".json", ".md", "材料显示",
        "根据材料", "自评", "来源表", "|---"]
NUM = re.compile(r"[−+-]?\d+(?:\.\d+)?")
CJK = re.compile(r"[一-鿿]+")


def norm(s):
    return s.replace("−", "-").replace("–", "-").replace("—", "-")


def grams(text, n=2):
    out = set()
    for run in CJK.findall(text):
        out.update(run[i:i + n] for i in range(len(run) - n + 1))
    out.update(w.lower() for w in re.findall(r"[A-Za-z]{6,}", text))
    return out


def sentences(text):
    return [s.strip() for s in re.split(r"(?<=[。！？；!?;])|(?<=\.)\s+", text) if s.strip()]


def main():
    work, draft_path = Path(sys.argv[1]), Path(sys.argv[2])
    sheet = json.loads((work / "sheet.json").read_text(encoding="utf-8"))
    draft = draft_path.read_text(encoding="utf-8")
    findings = []

    # 1. Numbers in the draft that appear in no material (typos, swaps, unlabelled derivations).
    source_nums = {norm(x).lstrip("+") for v in sheet["source_numbers"].values() for x in v}
    source_nums |= {x.lstrip("-") for x in source_nums}
    for x in sorted(set(NUM.findall(norm(draft)))):
        if x.lstrip("+") not in source_nums and x.lstrip("+-") not in source_nums:
            findings.append(f"NUMBER not in any material: {x} (fix, or keep only if you derived it and say how)")

    # 2. Content that exists only in unverified outline items (questions, speculation, suggestions).
    evidence_grams = grams(sheet.get("task", ""))
    for it in sheet["outline"]:
        if it["status"] in ("FACT", "BOUNDARY", "PLAN", "INTERPRETATION"):
            evidence_grams |= grams(re.sub(r"【[^】]*】", "", it["text"]))
    base = Path(sheet.get("case_dir", "")) if sheet.get("case_dir") else None
    if base and base.is_dir():
        for m in sheet["materials"]:
            if not re.search(r"outline|提纲|大纲", m["path"], re.I):
                evidence_grams |= grams((base / m["path"]).read_text(encoding="utf-8", errors="replace"))
    sents = sentences(draft)
    for it in sheet["outline"]:
        if it["status"] not in ("QUESTION", "SPECULATION", "SUGGESTION", "UNTAGGED"):
            continue
        only = grams(re.sub(r"【[^】]*】|\[[^\]]*\]", "", it["text"])) - evidence_grams
        only = {g for g in only if not re.search(r"[的是了在和与或会不也有没为这那个些说明能可吗呢么]", g)}
        for s in sents:
            hit = sorted(g for g in only if g in s)
            if hit:
                findings.append(f"UNVERIFIED-ITEM wording ({it['status']}: {it['text'][:40]}) in: {s[:90]} "
                                f"[shared: {', '.join(hit[:4])}] -> keep only if it is not stated as a defect, cause "
                                f"or mechanism and a record supports it")

    # 3. Stacked or generic hedges.
    for s in sents:
        low = s.lower()
        n = sum(low.count(h) for h in HEDGES_ZH) + sum(len(re.findall(r"\b" + re.escape(h) + r"\b", low)) for h in HEDGES_EN)
        if n >= 2:
            findings.append(f"HEDGE x{n}: {s[:90]} -> keep at most the one qualifier the evidence requires")
        for g in GENERIC:
            if g in low:
                findings.append(f"GENERIC caution '{g}': {s[:90]} -> name the specific boundary or delete")

    # 4. Working notes leaking into the manuscript.
    for t in META:
        if t in draft:
            findings.append(f"META text '{t}' in the manuscript -> rewrite as scientific prose")
    if re.search(r"^\s*(#|[-*] |\d+\. )", draft, re.M):
        findings.append("LIST/HEADING markup in the manuscript -> use connected paragraphs unless the task asks otherwise")

    # 5. Length against the editorial target.
    cjk = len(re.findall(r"[一-鿿]", draft))
    words = len(re.findall(r"[A-Za-z]+", draft))
    size = cjk + (words if sheet["language"] == "zh" else 0) if sheet["language"] == "zh" else words
    tgt = sheet.get("length_target")
    if tgt:
        lo, hi = tgt[0], tgt[1]
        state = "ok" if lo * 0.9 <= size <= hi * 1.1 else ("SHORT" if size < lo else "LONG")
        findings.append(f"LENGTH {size} vs target {lo}-{hi}: {state}")

    rec_path = work / "record.json"
    rec = json.loads(rec_path.read_text(encoding="utf-8")) if rec_path.exists() else {
        "case_id": sheet["case_id"], "manifest_sha256": sheet["manifest_sha256"], "materials": sheet["materials"],
        "checks": []}
    rec["checks"].append({"time_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
                          "draft": str(draft_path), "draft_sha256": hashlib.sha256(draft.encode()).hexdigest(),
                          "findings": findings})
    rec_path.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    print("\n".join(findings) if findings else "no findings")
    print(f"[record] {rec_path} check #{len(rec['checks'])}")


if __name__ == "__main__":
    main()
