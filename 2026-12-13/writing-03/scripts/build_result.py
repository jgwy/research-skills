#!/usr/bin/env python3
"""Step 3 of the faithful-rewrite skill: check the drafted replacements and write every deliverable.

Usage:
    python3 build_result.py [--work /app/work] [--out /app/output] [--no-docx]

Reads WORK/targets.json (from extract_targets.py) and WORK/edits.json (drafted by the agent):
    {"E01": {"replacement": "...", "kept_unchanged": false, "issue": "...", "change": "...",
             "fidelity": [{"point": "...", "original": "...", "revised": "..."}], "review_flag": ""}, ...}
Writes:
    OUT/result.json          case_id, result (passages + fidelity table), evidence, status, uncertainties, run_record
    OUT/result.md            the same for a human editor: drop-in passages and the fidelity table
    OUT/revised_manuscript.docx  copy of the Word file with only the numbered passages replaced (lxml if present)
Prints one line per target with automatic checks; WARN lines are things to fix in edits.json or to explain in
review_flag, then rerun. Standard library only, except the optional docx copy.
"""
import argparse
import datetime as dt
import json
import platform
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from relations import relation_differences
from extract_targets import VERSION, protected_tokens, LABEL_RE, CITE_RE  # noqa: E402

AI_PHRASES_ZH = ["值得注意的是", "值得一提的是", "综上所述", "由此可见", "总的来说", "总而言之", "不难看出", "毋庸置疑",
                 "众所周知", "随着", "发挥着", "不可替代", "具有重要意义", "重要意义", "新思路", "新视角", "广阔前景",
                 "奠定基础", "充分证明", "充分体现", "充分说明", "有力地", "无疑", "一方面", "另一方面", "首先", "其次",
                 "最后", "极其", "显著提升", "大幅", "广泛的推广", "各类场景", "至关重要", "不可或缺", "一定的"]
AI_PHRASES_EN = ["it is worth noting", "it should be noted", "in recent years", "increasing attention", "pivotal",
                 "crucial", "plays a vital role", "plays a key role", "sheds new light",
                 "sheds light", "paves the way", "a testament", "holistic", "undoubtedly", "strongly proves",
                 "key determinant", "all settings", "in conclusion", "in summary", "furthermore,", "moreover,",
                 "notably,", "not only", "delve"]
ESCALATION = ["导致", "证明", "证实", "决定了", "必然", "完全", "所有", "普遍", "一定会", "必将", "已完成", "已经开展",
              "cause", "caused", "prove", "proves", "demonstrate", "confirm", "always", "all ", "universal",
              "definitely", "certainly", "will show", "generaliz"]


def norm(s):
    return re.sub(r"\s+", "", s or "").replace("（", "(").replace("）", ")").replace("，", ",").replace("−", "-")


def lang_of(s):
    return "en" if len(re.findall(r"[A-Za-z]", s)) > 2 * len(re.findall(r"[一-鿿]", s)) else "zh"


def citation_quantities(text):
    """Collect the sole quantitative observation in a clause with one citation."""
    out = {}
    for clause in re.split(r"[;；。!?！？]|(?<!\d)\.(?=\s|$)|(?<=\d)\.(?!\d)(?=\s|$)",text):
        citations = CITE_RE.findall(clause)
        nums = protected_tokens(CITE_RE.sub(" ",clause))["numbers"]
        if len(citations)==1 and len(nums)==1:
            out.setdefault(norm(citations[0]),[]).append(nums[0])
    return {cite:values[0] for cite,values in out.items() if len(values)==1}


def check(t, e):
    orig, rep = t["original"], e.get("replacement", "")
    warns, info = [], {}
    if not rep.strip():
        return ["EMPTY replacement"], {}
    po, pr = protected_tokens(orig), protected_tokens(rep)
    differences = relation_differences(orig, rep, CITE_RE)
    if differences:
        info["scientific_relations"] = differences
        warns.append(f"Compare these meaning-bearing changes with the source: {differences}")
    rest = orig
    for h in t.get("highlights", []):
        rest = rest.replace(h, " ")
    pk = protected_tokens(rest)  # tokens outside the highlighted defect: these must survive
    nr = norm(rep)
    before = citation_quantities(orig)
    after = citation_quantities(rep)
    changes = [{"citation": c, "source": n, "replacement": after[c]} for c,n in before.items()
               if c in after and norm(n) != norm(after[c])]
    if changes:
        info["citation_quantity_changes"] = changes
        warns.append(f"Recheck each citation against its own observation: {changes}")
    for kind in ("numbers", "citations", "codes"):
        normalized_original = {norm(x) for x in po[kind]}
        normalized_revised = {norm(x) for x in pr[kind]}
        miss = [x for x in dict.fromkeys(pk[kind]) if norm(x) not in normalized_revised]
        new = [x for x in dict.fromkeys(pr[kind]) if norm(x) not in normalized_original]
        info[f"{kind}_missing"] = miss
        info[f"{kind}_added"] = new
        if miss:
            warns.append(f"{kind} dropped: {miss} (keep them, or explain in review_flag why they were repeated text)")
        if new:
            warns.append(f"{kind} added: {new} (new data/citations are not allowed unless pure arithmetic of source values)")
    dropped = [w for w in dict.fromkeys(pk["status_words"]) if w not in pr["status_words"]]
    hl_only = [x for x in dict.fromkeys(po["numbers"] + po["citations"] + po["codes"])
               if norm(x) not in nr and x not in sum((info[k + '_missing'] for k in ('numbers', 'citations', 'codes')), [])]
    if hl_only:
        info["highlight_only_tokens_removed"] = hl_only
    info["status_words_dropped"] = dropped
    if dropped:
        warns.append(f"status/hedge/negation words no longer present: {dropped} (confirm the same status is expressed)")
    low = rep.lower()
    residual = [p for p in AI_PHRASES_ZH if p in rep] + [p for p in AI_PHRASES_EN if p in low]
    info["residual_ai_phrases"] = residual
    if residual:
        warns.append(f"stock phrasing still present: {residual}")
    esc = [w for w in ESCALATION if w in low and w not in orig.lower()]
    info["new_strength_words"] = esc
    if esc:
        warns.append(f"stronger claim words not in the original: {esc} (causal/universal/completed?)")
    if lang_of(orig) != lang_of(rep):
        warns.append(f"language changed ({lang_of(orig)} -> {lang_of(rep)})")
    if LABEL_RE.match(rep) and re.match(r"^\s*[\[【(（]?E\d", rep):
        warns.append("replacement starts with the target label; give only the passage text")
    ratio = len(rep) / max(1, len(orig))
    info["length_ratio"] = round(ratio, 2)
    if ratio > 1.15 and not e.get("kept_unchanged"):
        warns.append(f"replacement is longer than the original (x{ratio:.2f}); de-padding usually shortens")
    if e.get("kept_unchanged") and norm(rep) != norm(orig):
        warns.append("kept_unchanged is true but the text differs")
    if not e.get("kept_unchanged") and norm(rep) == norm(orig):
        warns.append("text identical to the original but kept_unchanged is false")
    rows = [f for f in e.get("fidelity", []) if f.get("point")]
    if not rows:
        warns.append("no fidelity rows")
    bad_o = [f["point"] for f in rows if f.get("original") and norm(f["original"].strip("…. ")) not in norm(orig)]
    bad_r = [f["point"] for f in rows if f.get("revised") and not str(f.get("status", "")).startswith("deleted")
             and norm(f["revised"].strip("…. ")) not in nr]
    if bad_o:
        warns.append(f"fidelity 'original' is not a verbatim span of the source for rows: {bad_o}")
    if bad_r:
        warns.append(f"fidelity 'revised' is not a verbatim span of the replacement for rows: {bad_r}")
    if not rows or bad_o or bad_r:
        info["checklist_review"] = {"missing": not rows, "source_span":bad_o, "revision_span":bad_r}
    return warns, info


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--edits", default=None)
    ap.add_argument("--no-docx", action="store_true")
    a = ap.parse_args()
    work, out = Path(a.work), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    data = json.loads((work / "targets.json").read_text(encoding="utf-8"))
    edits = json.loads(Path(a.edits or work / "edits.json").read_text(encoding="utf-8"))
    if isinstance(edits, list):
        edits = {e["id"]: e for e in edits}
    targets = data["targets"]
    zh = sum(t["language"] == "zh" for t in targets) >= len(targets) / 2
    passages, table, evidence, uncertainties, hard = [], [], [], list(data.get("problems", [])), []
    for t in targets:
        e = edits.get(t["id"]) or {}
        if e.get("kept_unchanged") and not (e.get("replacement") or "").strip():
            e["replacement"] = t["original"]
        rep = re.sub(r"^\s*[\[【(（]E\d{1,2}[\]】)）]\s*", "", (e.get("replacement") or "").strip())
        e["replacement"] = rep
        warns, info = check(t, e)
        if not rep:
            hard.append(f"{t['id']}: no replacement")
        if any(info.get(k) for k in ("citations_missing", "citations_added", "numbers_missing", "numbers_added", "citation_quantity_changes")):
            if not e.get("review_flag"):
                hard.append(f"{t['id']}: citation/number difference without an explanation")
        if info.get("scientific_relations"):
            hard.append(f"{t['id']}: compare the flagged unit, comparator or citation group with its source")
        if info.get("checklist_review"):
            hard.append(f"{t['id']}: missing or unlocatable fidelity evidence")
        print(f"{t['id']}: {'OK' if not warns else 'WARN ' + ' ; '.join(warns)}")
        fid = [dict(point=f.get("point", ""), original=f.get("original", ""), revised=f.get("revised", ""),
                    status=f.get("status") or ("一致" if zh else "preserved")) for f in e.get("fidelity", []) if f.get("point")]
        for f in fid:
            table.append({"id": t["id"], **f})
        passages.append({
            "id": t["id"], "location": f"{t['location']} paragraph {t['paragraph_index']}",
            "action": "kept_unchanged" if e.get("kept_unchanged") else "rewritten",
            "original": t["original"], "replacement": rep,
            "issue_diagnosed": e.get("issue", ""), "change_made": e.get("change", ""),
            "fidelity_checklist": fid,
            "automatic_checks": {k: v for k, v in info.items() if v not in ([], None)},
            "review_flag": e.get("review_flag", ""),
        })
        if e.get("review_flag"):
            uncertainties.append(f"{t['id']}: {e['review_flag']}")
        evidence.append({"id": t["id"], "location": f"{t['location']} paragraph {t['paragraph_index']}",
                         "highlighted": t["highlights"], "commission": [c["text"] for c in t["commissions"]],
                         "source_quote": t["original"]})
    uncertainties.extend(m for m in hard if m not in uncertainties)
    missing_ids = [p["id"] for p in passages if not p["replacement"]]
    if not targets:
        status = {"code": "unable_to_determine", "label": "无法判断" if zh else "unable to determine",
                  "reason": "; ".join(data.get("problems", [])) or "no targets"}
    elif hard:
        status = {"code": "partial", "label": "部分完成" if zh else "partial", "reason": "; ".join(hard)}
    else:
        status = {"code": "success", "label": "成功" if zh else "success",
                  "reason": f"all {len(targets)} numbered passages have a drop-in replacement and a fidelity checklist"}
    docx_note = None
    if data.get("docx") and not a.no_docx:
        dst = out / "revised_manuscript.docx"
        try:
            from word_revision import write_docx
            count, issues = write_docx(data["docx"], dst, targets, edits, LABEL_RE)
            docx_note = f"replaced {count} passages"
            if issues:
                docx_note += "; retained original Word content for " + "; ".join(issues)
                uncertainties.extend(issues)
                status.update(code="partial", label="部分完成" if zh else "partial", reason=docx_note)
        except Exception as ex:
            docx_note = f"docx copy failed: {ex.__class__.__name__}: {ex}"
            uncertainties.append(docx_note)
            status.update(code="partial", label="部分完成" if zh else "partial", reason=docx_note)
            if dst.exists():
                dst.unlink()
    result = {
        "case_id": data["case_id"],
        "result": {
            "scope": {"targets": [t["id"] for t in targets], "edited_only_numbered_passages": True,
                      "unnumbered_paragraphs_changed": 0,
                      "author_requirements_applied": [r["text"] for r in data.get("requirements", [])][:30]
                      + [c for c in data.get("general_comments", [])][:10]
                      + ([(data.get("case") or {}).get("case_specific_instruction")]
                         if (data.get("case") or {}).get("case_specific_instruction") else [])},
            "passages": passages,
            "fidelity_table": table,
        },
        "evidence": evidence,
        "status": status,
        "uncertainties": uncertainties,
        "run_record": {
            "skill_version": VERSION, "generated_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "case_file": data.get("case_file"), "input_docx": data.get("docx"),
            "input_sha256": data.get("docx_sha256"), "declared_sha256": data.get("declared_sha256"),
            "sha256_match": data.get("sha256_match"), "python": platform.python_version(),
            "model_and_sampling": "as provided by the host harness (not exposed to the skill)",
            "steps": ["extract_targets.py", "agent drafting into edits.json", "build_result.py checks"],
            "docx_copy": docx_note, "missing_ids": missing_ids,
        },
    }
    (out / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    md = [f"# {data['case_id']} faithful rewrite" if not zh else f"# {data['case_id']} 保真改写稿与核对表", ""]
    md.append(f"Status: {status['label']} ({status['reason']})")
    md.append("")
    for p in passages:
        md += [f"## {p['id']} ({p['action']})", "", p["replacement"], "",
               f"- Issue: {p['issue_diagnosed']}", f"- Change: {p['change_made']}"]
        if p["review_flag"]:
            md.append(f"- Review: {p['review_flag']}")
        md += ["", "| point | original | revised | status |", "|---|---|---|---|"]
        for f in p["fidelity_checklist"]:
            md.append("| " + " | ".join(str(f[k]).replace("|", "/").replace("\n", " ")
                                       for k in ("point", "original", "revised", "status")) + " |")
        md.append("")
    if uncertainties:
        md += ["## Uncertainties", ""] + [f"- {u}" for u in uncertainties]
    (out / "result.md").write_text("\n".join(md), encoding="utf-8")
    print(f"status={status['code']}  wrote {out/'result.json'}, {out/'result.md'}" + (f"; docx: {docx_note}" if docx_note else ""))


if __name__ == "__main__":
    main()
