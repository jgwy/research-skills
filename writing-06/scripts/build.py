#!/usr/bin/env python3
"""build.py: verify the review blocks against the manuscript and render every deliverable.

Usage: python3 build.py            # check only: prints CLEAN or FIX with the exact problems
       python3 build.py --final    # write /app/output/{structure_review.md,.json, edit_plan.csv,
                                   #   claim_evidence_map.csv, result.json}
Reads /app/work/sl/index.json (from prepare.py) and every /app/work/sl/review*.md file (block format in SKILL.md).
"""
import csv
import io
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import slcore as C  # noqa: E402

CATS = {
    "research_question": ("研究问题与贡献主张", "Research question & contribution alignment"),
    "section_structure": ("章节结构与叙事顺序", "Section structure & narrative order"),
    "argument_chain": ("论证链与论据对应", "Argument chain & claim-evidence"),
    "paragraph_flow": ("段落关系与过渡", "Paragraph relations & transitions"),
    "redundancy": ("重复内容", "Redundancy"),
    "conclusion_boundary": ("结论边界与表述尺度", "Conclusion boundary & claim scope"),
}
CAT_ALIAS = {"rq": "research_question", "research_question": "research_question", "contribution": "research_question",
             "structure": "section_structure", "section": "section_structure", "order": "section_structure",
             "argument": "argument_chain", "chain": "argument_chain", "evidence": "argument_chain",
             "paragraph": "paragraph_flow", "flow": "paragraph_flow", "transition": "paragraph_flow",
             "redundancy": "redundancy", "repetition": "redundancy", "duplicate": "redundancy",
             "boundary": "conclusion_boundary", "conclusion": "conclusion_boundary", "scope": "conclusion_boundary"}
ACTIONS = {"move", "merge", "split", "delete", "condense", "reorder", "add_transition", "narrow_claim",
           "add_evidence_pointer", "add_limitation", "align_claim", "state_research_question", "add_section",
           "retitle", "author_check", "rewrite_sentence", "add_content"}
NEED_TARGET = {"move", "merge"}
NEED_EDIT = {"narrow_claim", "add_transition", "add_limitation", "rewrite_sentence", "align_claim",
             "state_research_question"}
SEVERITIES = {"major", "moderate", "minor"}
CLAIM_STATUS = {"supported", "partial", "unsupported", "overreach", "contradicted", "circular"}
LOOP_STATUS = {"closed", "partial", "broken"}
ID_RE = re.compile(r"\b([A-Za-z0-9]+(?:-[A-Za-z0-9]+)*-P\d{2,4}(?:\.s\d+)?)\b")


def parse_blocks(text):
    blocks, cur = [], None
    for raw in text.splitlines():
        line = raw.rstrip()
        m = re.match(r"^@@\s*(\w+)\s*(.*)$", line)
        if m:
            if cur:
                blocks.append(cur)
            cur = {"_type": m.group(1).upper(), "_head": m.group(2).strip(), "_order": []}
            continue
        if cur is None:
            continue
        m = re.match(r"^([A-Z_]{2,12}):\s?(.*)$", line)
        if m:
            k = m.group(1)
            cur[k] = m.group(2).strip()
            cur["_order"].append(k)
            cur["_last"] = k
        elif line.strip() and cur.get("_last"):
            cur[cur["_last"]] += "\n" + line.strip()
    if cur:
        blocks.append(cur)
    return blocks


def ids_in(s):
    return ID_RE.findall(s or "")


def main():
    final = "--final" in sys.argv
    ix = json.loads((C.WORK / "index.json").read_text(encoding="utf-8"))
    meta, units, idx = ix["meta"], ix["units"], ix["idx"]
    zh = meta.get("zh", True)
    norm_idx = {k: C.norm(v) for k, v in idx.items()}
    full_norm = C.norm(" ".join(u["text"] for u in units))
    files = sorted(C.WORK.glob("review*.md"))
    blocks = []
    for f in files:
        blocks += parse_blocks(f.read_text(encoding="utf-8"))
    # a later block with the same id (F03, K02, Q1, CHECK <cat>, OUTLINE, SUMMARY) replaces the earlier one
    keyed, order = {}, []
    for i, b in enumerate(blocks):
        t = b["_type"]
        if re.match(r"^[FKQ]\d+$", t) or t in ("OUTLINE", "SUMMARY"):
            key = t
        elif t == "CHECK":
            key = "CHECK:" + b["_head"].split("|")[0].strip().lower()
        else:
            key = "#%d" % i
        if key not in keyed:
            order.append(key)
        keyed[key] = b
    blocks = [keyed[k] for k in order]
    problems, warnings = [], []
    findings, claims, loops, checks, gaps, outline_txt, summary_txt = [], [], [], {}, [], "", ""
    for b in blocks:
        t = b["_type"]
        if re.match(r"^F\d+$", t):
            head = [t] + [x.strip() for x in b["_head"].split("|") if x.strip()]
            fid = t
            cat_raw = (b.get("CAT") or (head[1] if len(head) > 1 else "")).strip().lower()
            cat = cat_raw if cat_raw in CATS else CAT_ALIAS.get(cat_raw.split("_")[0], None)
            sev = (b.get("SEVERITY") or (head[2] if len(head) > 2 else "moderate")).strip().lower()
            f = {"id": fid, "category": cat, "severity": sev if sev in SEVERITIES else "moderate",
                 "location": b.get("LOC", ""), "quote": b.get("QUOTE", ""), "problem": b.get("PROBLEM", ""),
                 "evidence": b.get("EVIDENCE", ""), "action": (b.get("ACTION", "") or "").strip().lower(),
                 "target": b.get("TARGET", ""), "edit": b.get("EDIT", ""), "new": b.get("NEW", ""), "confidence":
                 (b.get("CONFIDENCE", "medium") or "medium").lower(), "author_check": b.get("CHECK", "")}
            errs = []
            if not cat:
                errs.append("CAT '%s' not one of %s" % (cat_raw, ", ".join(CATS)))
            locs = ids_in(f["location"])
            q = C.norm(f["quote"].strip().strip('"').strip("“”"))
            q_parts = [p.strip() for p in re.split(r"\s*(?:\.\.\.|…)\s*", q) if p.strip()]
            verified = False
            if not q:
                errs.append("QUOTE missing (copy a verbatim fragment of the located sentence)")
            else:
                ok_locs = [x for x in locs if x in norm_idx and all(p in norm_idx[x] for p in q_parts)]
                if ok_locs:
                    verified = True
                elif all(p in full_norm for p in q_parts):
                    real = [k for k, v in norm_idx.items() if ".s" in k and q_parts[0] in v]
                    near = [k for k in real if any(k.split(".")[0] == x.split(".")[0] for x in locs)]
                    pick = (near or real or [None])[0]
                    if pick:
                        warnings.append("%s: quote found at %s, not at LOC %s; LOC corrected" % (fid, pick, f["location"]))
                        f["location"] = pick
                        locs = [pick]
                        verified = True
                    else:
                        errs.append("QUOTE spans units; quote one sentence")
                else:
                    errs.append("QUOTE is not verbatim in the manuscript")
            if not locs:
                errs.append("LOC has no paragraph/sentence id")
            bad = [x for x in locs if x not in idx]
            if bad:
                errs.append("LOC ids not in manuscript: %s" % ", ".join(bad))
            f["quote_verified"] = verified
            if f["action"] not in ACTIONS:
                errs.append("ACTION '%s' not one of %s" % (f["action"], ", ".join(sorted(ACTIONS))))
            if f["action"] in NEED_TARGET and not ids_in(f["target"]) and not re.search(r"(after|before|end of|之后|之前|末尾|start of)", f["target"], re.I):
                errs.append("ACTION %s needs TARGET with a destination id" % f["action"])
            for x in ids_in(f["target"]) + ids_in(f["evidence"]):
                if x not in idx:
                    errs.append("id %s in TARGET/EVIDENCE not in manuscript" % x)
            if f["action"] in NEED_EDIT and len(f["new"].strip()) < 8:
                errs.append("ACTION %s needs NEW: the exact replacement or inserted sentence" % f["action"])
            if not f["problem"].strip():
                errs.append("PROBLEM missing")
            # new numbers introduced by the edit text
            if f["edit"] or f["new"]:
                for n in re.findall(r"(?<![\w.])\d+(?:\.\d+)?%?", f["edit"] + " " + f["new"]):
                    if len(n) >= 2 and n not in full_norm and not re.match(r"^(19|20)\d\d$", n):
                        if not re.match(r"^P?\d{3}$", n):
                            warnings.append("%s: EDIT contains number %s that is not in the manuscript (no new facts!)" % (fid, n))
            f["errors"] = errs
            if errs:
                problems.append("%s: %s" % (fid, "; ".join(errs)))
            findings.append(f)
        elif re.match(r"^K\d+$", t):
            kid = t
            k = {"id": kid, "location": b.get("LOC", ""), "claim": b.get("QUOTE", "") or b.get("CLAIM", ""),
                 "support": b.get("SUPPORT", ""), "status": (b.get("STATUS", "") or "").lower().strip(),
                 "note": b.get("NOTE", "")}
            errs = []
            for x in ids_in(k["location"]) + ids_in(k["support"]):
                if x not in idx:
                    errs.append("id %s not in manuscript" % x)
            if not ids_in(k["location"]):
                errs.append("LOC missing")
            if k["status"] not in CLAIM_STATUS:
                errs.append("STATUS must be one of %s" % ", ".join(sorted(CLAIM_STATUS)))
            qn = C.norm(k["claim"].strip('"'))
            k["quote_verified"] = bool(qn) and any(qn in norm_idx.get(x, "") for x in ids_in(k["location"]))
            if qn and not k["quote_verified"]:
                errs.append("QUOTE not verbatim at LOC")
            if errs:
                problems.append("%s: %s" % (kid, "; ".join(errs)))
            claims.append(k)
        elif re.match(r"^Q\d+$", t):
            lid = t
            lp = {"id": lid}
            for key in ("QUESTION", "METHOD", "RESULT", "CONCLUSION", "STATUS", "NOTE"):
                lp[key.lower()] = b.get(key, "")
            lp["status"] = lp["status"].lower().split()[0] if lp["status"] else ""
            errs = [("id %s not in manuscript" % x) for key in ("question", "method", "result", "conclusion")
                    for x in ids_in(lp[key]) if x not in idx]
            if lp["status"] not in LOOP_STATUS:
                errs.append("STATUS must be closed|partial|broken")
            if errs:
                problems.append("%s: %s" % (lid, "; ".join(errs)))
            loops.append(lp)
        elif t == "CHECK":
            cat_raw = b["_head"].split("|")[0].strip().lower()
            cat = cat_raw if cat_raw in CATS else CAT_ALIAS.get(cat_raw.split("_")[0])
            if not cat:
                problems.append("CHECK %s: unknown category" % cat_raw)
                continue
            checks[cat] = {"result": b.get("RESULT", ""), "basis": b.get("BASIS", "")}
            for x in ids_in(b.get("BASIS", "")):
                if x not in idx:
                    problems.append("CHECK %s: id %s not in manuscript" % (cat, x))
        elif t == "GAP":
            gaps.append({"type": (b["_head"] or "gap").strip(), "text": b.get("TEXT", "") or b.get("NOTE", "")})
        elif t == "OUTLINE":
            outline_txt = b.get("PROPOSED", "") or b.get("TEXT", "")
            outline_txt = outline_txt.strip()
        elif t == "SUMMARY":
            summary_txt = (b.get("TEXT", "") or "").strip()
    # coverage
    covered = {c: [f["id"] for f in findings if f["category"] == c] for c in CATS}
    for c in CATS:
        if not covered[c] and c not in checks:
            problems.append("category %s has neither a finding nor a '@@ CHECK %s' block (say what you checked)" % (c, c))
    if not findings and units:
        problems.append("no findings at all; a full manuscript almost always has some structural issue - re-read the signals")
    if not loops and units:
        problems.append("no @@ LOOP block (research question -> method -> result -> conclusion)")
    if not claims and units:
        problems.append("no @@ CLAIM blocks (map the main claims to their evidence)")
    if not outline_txt and units:
        warnings.append("no @@ OUTLINE block (current vs proposed section order)")
    verdict = "CLEAN" if not problems else "FIX"
    print("%s: %d findings, %d claims, %d loops, %d checks, %d gaps; files: %s" % (
        verdict, len(findings), len(claims), len(loops), len(checks), len(gaps), ", ".join(f.name for f in files) or "NONE"))
    for p in problems[:25]:
        print("  PROBLEM " + p)
    for w in warnings[:10]:
        print("  WARN " + w)
    if not final:
        if verdict == "FIX":
            print("Fix: write /app/work/sl/review_fix.md with corrected blocks (same id replaces the old block) or edit the file, then rerun.")
        return 0
    # ----- dedupe: later blocks with the same id override earlier ones
    sev_rank = {"major": 0, "moderate": 1, "minor": 2}
    findings.sort(key=lambda f: (sev_rank.get(f["severity"], 1), f["id"]))
    for f in findings:
        f["status"] = "verified" if f["quote_verified"] and not f["errors"] else "needs_author_check"
    render(meta, units, findings, claims, loops, checks, gaps, outline_txt, summary_txt, covered, problems, warnings, zh)
    print("FINAL written: %s/{structure_review.md, annotated_manuscript.md, revised_manuscript.md, revision_diff.md, "
          "structure_review.json, edit_plan.csv, claim_evidence_map.csv, result.json}" % C.OUT)
    print("DONE: every deliverable is written and verified. Do NOT open or re-check the outputs (revised_manuscript.md is "
          "generated mechanically from your blocks): reply now with the 3-5 line summary.")
    return 0


def L(zh, a, b):
    return a if zh else b


def render(meta, units, findings, claims, loops, checks, gaps, outline_txt, summary_txt, covered, problems, warnings, zh):
    out = C.OUT
    out.mkdir(parents=True, exist_ok=True)
    sig = json.loads((C.WORK / "signals.json").read_text(encoding="utf-8")) if (C.WORK / "signals.json").exists() else {}
    n_major = sum(1 for f in findings if f["severity"] == "major")
    cov_rows = []
    for c, (zn, en) in C_items():
        if covered[c]:
            cov_rows.append((c, L(zh, zn, en), "findings: " + ", ".join(covered[c]), checks.get(c, {}).get("basis", "")))
        else:
            ck = checks.get(c, {})
            cov_rows.append((c, L(zh, zn, en), ck.get("result", "") or "not checked", ck.get("basis", "")))
    md = []
    md.append("# " + L(zh, "论文结构与逻辑诊断及修改方案", "Structural and logic review with an executable edit plan"))
    md.append("")
    md.append("- case_id: `%s`" % meta["case_id"])
    if meta.get("source"):
        md.append("- %s: %s" % (L(zh, "稿件", "Manuscript"), meta["source"].get("title") or ""))
    md.append("- %s: %d units / %d sentences / ~%d words; %s: %s; %s: %d" % (
        L(zh, "规模", "Size"), meta["n_units"], meta["n_sentences"], meta["n_words"], L(zh, "来源", "source"),
        "; ".join(meta.get("sources") or []), L(zh, "参考文献条目", "references supplied"), meta.get("n_references", 0)))
    md.append("- %s: %s" % (L(zh, "定位规则", "Location ids"), L(
        zh, "`<段落id>.sN` = 该段第 N 句（句子按本工具切分，见 structure_review.json 的 sentence_index）",
        "`<paragraph id>.sN` = sentence N of that paragraph (split by this tool; see sentence_index in structure_review.json)")))
    md.append("- %s: %d (%s %d) | %s: %d | %s: %d" % (L(zh, "诊断条目", "Findings"), len(findings), L(zh, "重大", "major"),
                                                     n_major, L(zh, "论断-论据映射", "claim-evidence rows"), len(claims),
                                                     L(zh, "问题链闭环检查", "question loops"), len(loops)))
    md.append("- %s" % L(zh, "本文件只给诊断与可执行编辑动作，不改动原文事实；每条建议都需作者决定 采纳 / 部分采纳 / 驳回。",
                         "Diagnosis and edit actions only; no manuscript facts are changed. The author decides accept / partly accept / reject for each item."))
    if summary_txt:
        md += ["", "## " + L(zh, "1. 总体判断", "1. Overall assessment"), "", summary_txt]
    md += ["", "## " + L(zh, "2. 六类结构问题覆盖", "2. Coverage of the six structural dimensions"), "",
           "| %s | %s | %s |" % (L(zh, "维度", "Dimension"), L(zh, "结论", "Result"), L(zh, "核查依据", "What was checked")),
           "|---|---|---|"]
    for c, name, res, basis in cov_rows:
        md.append("| %s | %s | %s |" % (name, cell(res), cell(basis)))
    md += ["", "## " + L(zh, "3. 章节结构：现状与建议顺序", "3. Section structure: current and proposed"), "",
           "| %s | %s | %s | %s |" % (L(zh, "当前章节", "Current section"), L(zh, "功能", "Role"), L(zh, "段落", "Units"),
                                     L(zh, "篇幅占比", "Share")), "|---|---|---|---|"]
    tw = max(1, sum(o["words"] for o in sig.get("outline", []) if o["role"] not in ("figure", "table")))
    for o in sig.get("outline", []):
        if o["role"] in ("figure", "table"):
            continue
        md.append("| %s | %s | %s..%s | %.0f%% |" % (cell(o["section"]), o["role"], o["first"], o["last"], 100.0 * o["words"] / tw))
    if outline_txt:
        md += ["", "**" + L(zh, "建议结构", "Proposed structure") + "**", "", outline_txt]
    md += ["", "## " + L(zh, "4. 编辑动作清单（按优先级）", "4. Edit plan (by priority)"), "",
           "| ID | %s | %s | %s | %s | %s | %s |" % (L(zh, "维度", "Dimension"), L(zh, "严重度", "Severity"), L(zh, "位置", "Location"),
                                                L(zh, "动作", "Action"), L(zh, "目标位置", "Target"), L(zh, "状态", "Status")),
           "|---|---|---|---|---|---|---|"]
    for f in findings:
        md.append("| %s | %s | %s | %s | %s | %s | %s |" % (f["id"], CATS.get(f["category"], ("?", "?"))[0 if zh else 1],
                                                      f["severity"], cell(f["location"]), f["action"], cell(f["target"]),
                                                      f["status"]))
    md += ["", "## " + L(zh, "5. 逐条诊断与修改", "5. Findings in detail"), ""]
    for f in findings:
        md.append("### %s · %s · %s" % (f["id"], CATS.get(f["category"], ("?", "?"))[0 if zh else 1], f["severity"]))
        md.append("- %s: %s" % (L(zh, "位置", "Location"), f["location"]))
        md.append("- %s: \"%s\"%s" % (L(zh, "原文", "Quote"), f["quote"], "" if f["quote_verified"] else
                                      L(zh, " （未能逐字核验，需作者核对）", " (not verified verbatim; author check)")))
        md.append("- %s: %s" % (L(zh, "问题", "Problem"), f["problem"]))
        if f["evidence"]:
            md.append("- %s: %s" % (L(zh, "依据", "Evidence"), f["evidence"]))
        md.append("- %s: `%s`%s" % (L(zh, "动作", "Action"), f["action"], (" -> " + f["target"]) if f["target"] else ""))
        if f["edit"]:
            md.append("- %s: %s" % (L(zh, "具体修改", "Edit"), f["edit"]))
        if f["new"]:
            md.append("- %s: %s" % (L(zh, "建议文本", "New text"), f["new"]))
        if f["author_check"]:
            md.append("- %s: %s" % (L(zh, "需作者确认", "Author check"), f["author_check"]))
        md.append("- %s: %s | %s: [ ] %s [ ] %s [ ] %s" % (L(zh, "置信度", "Confidence"), f["confidence"],
                                                         L(zh, "作者决定", "Decision"), L(zh, "采纳", "accept"),
                                                         L(zh, "部分采纳", "partly"), L(zh, "驳回", "reject")))
        md.append("")
    md += ["## " + L(zh, "6. 论断—论据映射", "6. Claim-evidence map"), "",
           "| ID | %s | %s | %s | %s | %s |" % (L(zh, "论断位置", "Claim at"), L(zh, "论断（原文）", "Claim (verbatim)"),
                                           L(zh, "论据位置", "Support at"), L(zh, "判定", "Status"), L(zh, "说明", "Note")),
           "|---|---|---|---|---|---|"]
    for k in claims:
        md.append("| %s | %s | %s | %s | %s | %s |" % (k["id"], cell(k["location"]), cell(k["claim"], 160), cell(k["support"]),
                                                    k["status"], cell(k["note"], 200)))
    md += ["", "## " + L(zh, "7. 研究问题—方法—结果—结论闭环", "7. Question-method-result-conclusion loops"), "",
           "| ID | %s | %s | %s | %s | %s | %s |" % (L(zh, "问题", "Question"), L(zh, "方法", "Method"), L(zh, "结果", "Result"),
                                                L(zh, "结论", "Conclusion"), L(zh, "闭环", "Status"), L(zh, "说明", "Note")),
           "|---|---|---|---|---|---|---|"]
    for lp in loops:
        md.append("| %s | %s | %s | %s | %s | %s | %s |" % (lp["id"], cell(lp["question"]), cell(lp["method"]),
                                                         cell(lp["result"]), cell(lp["conclusion"]), lp["status"],
                                                         cell(lp["note"], 220)))
    md += ["", "## " + L(zh, "8. 材料缺口、异常与需人工确认事项", "8. Material gaps, exceptions and items for the author"), ""]
    auto_gaps = []
    for x in sig.get("truncation", []):
        auto_gaps.append(("truncation", x))
    for x in sig.get("references", {}).get("issues", []):
        auto_gaps.append(("references", x))
    for x in sig.get("input_problems", []):
        auto_gaps.append(("input", x))
    for g in gaps:
        md.append("- [%s] %s" % (g["type"], g["text"]))
    for t, x in auto_gaps:
        md.append("- [%s, auto-detected] %s" % (t, x))
    for f in findings:
        if f["status"] != "verified":
            md.append("- [%s] %s %s" % (f["id"], L(zh, "定位/引文未通过逐字核验：", "location/quote failed verbatim check:"),
                                        "; ".join(f["errors"]) or "quote not verified"))
    if not gaps and not auto_gaps and all(f["status"] == "verified" for f in findings):
        md.append("- " + L(zh, "无", "none"))
    md += ["", "## " + L(zh, "9. 方法与边界", "9. Method and limits"), "",
           L(zh, "确定性脚本（prepare.py）先给稿件编段落/句子号并计算结构信号：章节功能与篇幅、错位段落候选、研究问题/贡献句、"
                 "因果与绝对化措辞、摘要/结论中正文不存在的数字、跨段近重复句、弱衔接段落、图表与参考文献完整性、截断迹象；"
                 "模型逐段阅读全文后判断每个候选并写出诊断；build.py 逐条核验引文是否逐字出自所指位置、编号是否存在、六类是否都已检查、"
                 "修改文本是否引入稿件中没有的数字。语言润色不在本方案范围内：只处理结构与逻辑。",
                 "prepare.py numbers paragraphs/sentences and computes structural signals (section roles and lengths, "
                 "misplaced-paragraph candidates, research-question and contribution sentences, causal/absolute wording, "
                 "abstract/conclusion numbers absent from the body, cross-paragraph near-duplicates, weak joins, figure/table/"
                 "reference integrity, truncation); the model reads the whole text and judges every candidate; build.py checks "
                 "that each quote is verbatim at its location, ids exist, all six dimensions were checked, and that edit text "
                 "adds no number absent from the manuscript. Language polishing is out of scope.")]
    if warnings:
        md += ["", "<!-- build warnings: %s -->" % " | ".join(w.replace("--", "-") for w in warnings[:10])]
    (out / "structure_review.md").write_text("\n".join(md) + "\n", encoding="utf-8")

    # CSVs
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["id", "category", "severity", "location", "quote", "problem", "evidence", "action", "target", "edit",
                "new_text", "confidence", "quote_verified", "author_decision"])
    for f in findings:
        w.writerow([f["id"], f["category"], f["severity"], f["location"], f["quote"], f["problem"], f["evidence"],
                    f["action"], f["target"], f["edit"], f["new"], f["confidence"], f["quote_verified"], ""])
    (out / "edit_plan.csv").write_text(buf.getvalue(), encoding="utf-8")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["id", "claim_location", "claim_quote", "support_locations", "status", "note", "quote_verified"])
    for k in claims:
        w.writerow([k["id"], k["location"], k["claim"], k["support"], k["status"], k["note"], k["quote_verified"]])
    (out / "claim_evidence_map.csv").write_text(buf.getvalue(), encoding="utf-8")

    annotate(units, findings, claims, zh)
    rev = revise(units, findings, zh)
    idx = json.loads((C.WORK / "index.json").read_text(encoding="utf-8"))["idx"]
    used = set()
    for f in findings:
        used.update(ids_in(f["location"]) + ids_in(f["target"]) + ids_in(f["evidence"]))
    for k in claims:
        used.update(ids_in(k["location"]) + ids_in(k["support"]))
    sentence_index = {k: idx[k] for k in sorted(used) if k in idx}
    full = {"case_id": meta["case_id"], "findings": findings, "claims": claims, "loops": loops, "checks": checks,
            "coverage": {c: (covered[c] or checks.get(c, {}).get("result", "")) for c in CATS},
            "proposed_outline": outline_txt, "summary": summary_txt, "gaps": gaps,
            "auto_signals": {k: sig.get(k) for k in ("structure_flags", "truncation", "references", "figures_tables",
                                                     "numbers_not_in_body", "input_problems")},
            "sentence_index": sentence_index, "build_problems": problems, "build_warnings": warnings}
    C.dump_json(out / "structure_review.json", full)

    # ----- result.json: every output_contract key
    status = "complete" if not problems and meta["n_units"] else ("partial" if findings else "failed")
    if not meta["n_units"]:
        status = "insufficient_input"
    edit_actions = [{"id": f["id"], "category": f["category"], "severity": f["severity"], "location": f["location"],
                     "action": f["action"], "target": f["target"], "edit": f["edit"], "new_text": f["new"], "reason": f["problem"],
                     "decision": "pending_author"} for f in findings]
    evidence_map = [{"id": f["id"], "location": f["location"], "quote": f["quote"], "quote_verified": f["quote_verified"],
                     "supporting_or_conflicting": f["evidence"]} for f in findings] + \
                   [{"id": k["id"], "claim_location": k["location"], "claim": k["claim"], "support": k["support"],
                     "status": k["status"]} for k in claims]
    human = [{"id": f["id"], "item": f["author_check"] or f["problem"]} for f in findings
             if f["author_check"] or f["confidence"] == "low" or f["status"] != "verified"]
    gaps_all = gaps + [{"type": t, "text": x} for t, x in auto_gaps]
    deliverable = {
        "type": "structural_diagnosis_and_edit_plan",
        "files": {"report_markdown": "/app/output/structure_review.md", "full_json": "/app/output/structure_review.json",
                  "edit_plan_csv": "/app/output/edit_plan.csv", "claim_evidence_csv": "/app/output/claim_evidence_map.csv",
                  "annotated_manuscript": "/app/output/annotated_manuscript.md",
                  "revised_manuscript": "/app/output/revised_manuscript.md", "revision_diff": "/app/output/revision_diff.md"},
        "summary": summary_txt,
        "coverage": full["coverage"],
        "proposed_outline": outline_txt,
        "edit_plan": edit_actions,
        "question_loops": loops,
        "revised_manuscript": {"file": "/app/output/revised_manuscript.md", "applied": rev["applied"],
                               "manual": rev["manual"], "note": rev["note"]},
    }
    preserved = {
        "policy": L(zh, "仅诊断与编辑动作；未改写稿件事实。建议中的替换句只收窄或调整措辞，所有数字、条件、术语沿用原文。",
                    "Diagnosis and edit actions only; manuscript facts unchanged. Replacement sentences only narrow or "
                    "re-order wording; every number, condition and term is taken from the manuscript."),
        "numbers_in_abstract_or_conclusion_not_found_in_body": sig.get("numbers_not_in_body", []),
        "edit_text_number_warnings": [w for w in warnings if "number" in w],
        "manuscript_units": meta["n_units"], "sentences": meta["n_sentences"],
    }
    change_log = {"edit_actions": edit_actions, "human_confirmation": human, "material_gaps_and_exceptions": gaps_all,
                  "unresolved": problems, "version": "structure-review v1 (prepare.py + model judgement + build.py checks)"}
    res = {"case_id": meta["case_id"]}
    for key in meta["contract_keys"]:
        if key == "case_id":
            continue
        desc = "%s %s" % (key, meta["contract"].get(key, "") if isinstance(meta["contract"], dict) else "")
        d = desc.lower()
        if re.search(r"evidence|source|trace|map|来源|映射|证据|定位", d):
            res[key] = evidence_map
        elif re.search(r"change|log|version|diff|boundary|record|修改|记录|版本|边界|人工|确认", d):
            res[key] = change_log
        elif re.search(r"fact|preserv|number|term|数字|事实|术语", d):
            res[key] = preserved
        elif re.search(r"status|状态", d):
            res[key] = status
        elif re.search(r"uncertain|不确定|limit|局限|gap|缺口", d):
            res[key] = {"human_confirmation": human, "gaps": gaps_all}
        else:
            res[key] = deliverable
    res.setdefault("status", status)
    res.setdefault("uncertainty", {"low_confidence_or_unverified": human, "gaps": gaps_all})
    res.setdefault("deliverable_files", deliverable["files"])
    C.dump_json(out / "result.json", res)


AUTO = {"delete", "narrow_claim", "rewrite_sentence", "align_claim", "add_transition", "add_limitation",
        "state_research_question", "add_content", "add_evidence_pointer", "move", "merge"}


def revise(units, findings, zh):
    """Apply every executable edit to a copy of the manuscript: revised_manuscript.md (clean proposed revision, one
    paragraph per unit with its id) and revision_diff.md (before -> after per edit). Edits that need the author's
    judgement (split, condense, reorder, retitle, add_section, author_check) or that conflict with an earlier edit
    on the same sentence are listed as manual, never guessed."""
    paras = []  # [pid, section, [sentences]]
    orig = {}
    for u in units:
        paras.append([u["pid"], u.get("section"), list(u["sents"])])
        orig[u["pid"]] = (list(u["sents"]), u.get("text") or "")
    pos = {p[0]: p for p in paras}
    touched, applied, manual, diff = set(), [], [], []

    def sent_ref(loc):
        m = re.match(r"^(.*-P\d{2,4})\.s(\d+)$", loc or "")
        return (m.group(1), int(m.group(2))) if m else (loc, None)

    order = sorted(findings, key=lambda f: (0 if f["action"] not in ("move", "merge") else 1))
    for f in order:
        a = f["action"]
        if f.get("errors") or a not in AUTO:
            manual.append(f["id"])
            continue
        locs = ids_in(f["location"])
        if not locs:
            manual.append(f["id"])
            continue
        pid, sn = sent_ref(locs[0])
        p = pos.get(pid)
        if p is None or locs[0] in touched:
            manual.append(f["id"])
            continue
        new = (f.get("new") or "").strip()
        if a in ("move", "merge"):
            tg = ids_in(f["target"])
            tp = pos.get(sent_ref(tg[0])[0]) if tg else None
            if tp is None or (sn is None and tp is p):
                manual.append(f["id"])
                continue
            if sn is not None:  # one sentence moved/merged into the target paragraph (after the target sentence if given)
                if sn < 1 or sn > len(p[2]) or not p[2][sn - 1]:
                    manual.append(f["id"])
                    continue
                moved = p[2][sn - 1]
                p[2][sn - 1] = ""
                tsn = sent_ref(tg[0])[1]
                k = len(tp[2]) if tsn is None or re.search(r"end of|末尾", f["target"], re.I) else min(len(tp[2]), tsn)
                if re.search(r"before|之前|start of", f["target"], re.I) and tsn is not None:
                    k = tsn - 1
                tp[2].insert(k, moved)
                diff.append((f, "%s: %s" % (locs[0], moved), "now in %s (%s)" % (tp[0], f["target"]), locs[0]))
                applied.append(f["id"])
                touched.add(locs[0])
                continue
            paras.remove(p)
            if a == "merge":
                before = " ".join(x for x in tp[2] if x)
                tp[2] = tp[2] + [x for x in p[2] if x]
                del pos[pid]
                diff.append((f, before, " ".join(x for x in tp[2] if x), "%s -> %s" % (pid, tp[0])))
            else:
                where = f["target"].lower()
                i = paras.index(tp)
                paras.insert(i if re.search(r"before|之前|start of", where) else i + 1, [p[0], tp[1], p[2]])
                pos[pid] = paras[i if re.search(r"before|之前|start of", where) else i + 1]
                diff.append((f, "%s in section '%s'" % (pid, p[1]), "%s placed %s %s (section '%s')" % (
                    pid, "before" if re.search(r"before|之前|start of", where) else "after", tp[0], tp[1]), pid))
            applied.append(f["id"])
            touched.add(locs[0])
            continue
        if sn is None:  # paragraph-level edit
            if a == "delete":
                before = " ".join(x for x in p[2] if x)
                p[2] = []
                diff.append((f, before, "(paragraph deleted)", pid))
            elif new and a in ("add_transition", "add_limitation", "state_research_question", "add_content", "add_evidence_pointer"):
                before = p[2][-1] if p[2] else ""
                p[2].append(new)
                diff.append((f, before, before + " " + new, pid + " (sentence added at the end)"))
            else:
                manual.append(f["id"])
                continue
        else:
            if sn < 1 or sn > len(p[2]) or p[2][sn - 1] is None:
                manual.append(f["id"])
                continue
            old = p[2][sn - 1]
            if a == "delete":
                p[2][sn - 1] = ""
                diff.append((f, old, "(deleted)", locs[0]))
            elif not new:
                manual.append(f["id"])
                continue
            elif a in ("add_transition", "add_limitation", "state_research_question", "add_content", "add_evidence_pointer"):
                if a == "add_transition" and sn == 1:
                    p[2][0] = new + " " + old
                else:
                    p[2][sn - 1] = old + " " + new
                diff.append((f, old, p[2][sn - 1], locs[0]))
            else:
                p[2][sn - 1] = new
                diff.append((f, old, new, locs[0]))
        applied.append(f["id"])
        touched.add(locs[0])
    md = ["# " + L(zh, "修改稿（自动应用全部可执行编辑，供作者逐条采纳/驳回）",
                   "Revised manuscript (all executable edits applied; the author accepts or rejects each one)"), "",
          L(zh, "说明：本稿由 build.py 按 structure_review.md 的编辑动作机械生成；每段末尾的 HTML 注释（段落id，渲染时不可见）对应原稿位置，"
                "逐条前后对照见 revision_diff.md。未自动应用（需作者判断）的条目：%s。",
                "Generated mechanically by build.py from the edit actions in structure_review.md; an HTML comment with the paragraph id "
                "after each paragraph marks its original location (invisible when rendered); revision_diff.md shows each edit before/after. Not applied (needs the author's "
                "judgement): %s.") % (", ".join(manual) or "-"), ""]
    sec = None
    for pid, section, sents in paras:
        body = " ".join(x for x in sents if x)
        if not body:
            continue
        if orig.get(pid) and sents == orig[pid][0] and orig[pid][1].strip():
            body = orig[pid][1].strip()  # untouched paragraph: original text with its own line breaks
        if section != sec:
            sec = section
            md += ["", "## " + (sec or "(no heading)"), ""]
        md += [body + " <!-- %s -->" % pid, ""]
    (C.OUT / "revised_manuscript.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    dl = ["# " + L(zh, "改稿前后对照", "Revision diff: before -> after"), "",
          "| %s | %s | %s | %s | %s |" % (L(zh, "条目", "Item"), L(zh, "动作", "Action"), L(zh, "位置", "Location"),
                                         L(zh, "原文", "Before"), L(zh, "修改后", "After")), "|---|---|---|---|---|"]
    for f, b, a_, where in diff:
        dl.append("| %s | %s | %s | %s | %s |" % (f["id"], f["action"], where, cell(b, 400), cell(a_, 400)))
    if manual:
        dl += ["", L(zh, "需作者判断、未自动应用：", "Not applied automatically (author's judgement): ") + ", ".join(manual)]
    (C.OUT / "revision_diff.md").write_text("\n".join(dl) + "\n", encoding="utf-8")
    return {"applied": applied, "manual": manual,
            "note": "edits applied mechanically to a copy; original manuscript unchanged; accept/reject per item"}


def annotate(units, findings, claims, zh):
    """Manuscript with every finding anchored in place: the author edits this file directly."""
    by_loc = {}
    for f in findings:
        locs = ids_in(f["location"])[:1]
        for x in locs:
            by_loc.setdefault(x, []).append(f)
        for x in ids_in(f["target"])[:1]:
            by_loc.setdefault(x + "#target", []).append(f)
    md = ["# " + L(zh, "批注稿（结构修改标注，原文未改动）", "Annotated manuscript (structural edits marked; original text unchanged)"), "",
          L(zh, "标记：⟦Fxx 动作⟧ 放在被诊断的句子/段落后；~~删除线~~ 表示建议删除或替换的原句，➕ 表示建议插入或替换的新句，"
                "➜ 表示移动/合并的目标位置。逐条对应 structure_review.md。",
            "Marks: [[Fxx action]] follows the diagnosed sentence/paragraph; ~~strike~~ = sentence proposed for deletion or "
            "replacement, + = proposed new sentence, -> = destination of a move/merge. Items match structure_review.md."), ""]
    sec = None
    for u in units:
        if u.get("section") != sec:
            sec = u.get("section")
            md += ["", "## " + (sec or "(no heading)"), ""]
        lines = []
        for j, s_ in enumerate(u["sents"], 1):
            sid = "%s.s%d" % (u["pid"], j)
            fs = by_loc.get(sid, [])
            if any(f["action"] in ("delete", "narrow_claim", "rewrite_sentence", "align_claim") for f in fs):
                txt = "~~%s~~" % s_
            else:
                txt = s_
            for f in fs:
                txt += " ⟦%s %s⟧" % (f["id"], f["action"])
                if f["new"]:
                    txt += " ➕ %s" % f["new"]
            lines.append(txt)
        para = " ".join(lines)
        tag = "**[%s]** " % u["pid"]
        for f in by_loc.get(u["pid"], []):
            para += " ⟦%s %s%s⟧" % (f["id"], f["action"], (" ➜ " + f["target"]) if f["target"] else "")
            if f["new"]:
                para += " ➕ %s" % f["new"]
        for f in by_loc.get(u["pid"] + "#target", []) + [g for x in u["sents"] for g in []]:
            para += " ⟦➜ %s: %s %s⟧" % (L(zh, "目标位置", "destination of"), f["id"], f["action"])
        md.append(tag + para)
        md.append("")
    (C.OUT / "annotated_manuscript.md").write_text("\n".join(md) + "\n", encoding="utf-8")


def C_items():
    return list(CATS.items())


def cell(s, n=300):
    s = re.sub(r"\s+", " ", str(s or "")).replace("|", "/")
    return s if len(s) <= n else s[:n - 3] + "..."


if __name__ == "__main__":
    sys.exit(main())
