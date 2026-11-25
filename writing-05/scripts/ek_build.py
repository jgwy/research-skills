"""Deliverable assembly (Markdown, HTML, DOCX, PDF/PNG previews, CSV, result.json) and the build command.

Part of evidence_kit (see evidence_kit.py for the command-line interface). Stdlib only."""
import csv
import datetime as _dt
import html
import json
import os
import re
import subprocess
import sys
import zipfile

from ek_util import (Paths, TAG_RE, VERSION, elapsed_tag, is_trivial_number, load_index, now_iso, num_equal,
    numbers_in, read_text, split_sentences, tags_of, which, write_json, write_text)
from ek_constraints import eval_constraints
from ek_check import check_all, lex_hits, load_lexicon, print_findings

# ----------------------------------------------------------------------------------------------------------
# build
# ----------------------------------------------------------------------------------------------------------


def md_to_html(md, title):
    out = []
    in_list = False
    in_table = False
    for line in md.splitlines():
        s = line.rstrip()
        if s.startswith("|"):
            cells = [c.strip() for c in s.strip("|").split("|")]
            if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
                continue
            if not in_table:
                out.append("<table>")
                in_table = True
            out.append("<tr>" + "".join("<td>%s</td>" % inline(c) for c in cells) + "</tr>")
            continue
        if in_table:
            out.append("</table>")
            in_table = False
        m = re.match(r"^(#{1,6})\s+(.*)", s)
        if m:
            if in_list:
                out.append("</ul>")
                in_list = False
            lvl = len(m.group(1))
            out.append("<h%d>%s</h%d>" % (lvl, inline(m.group(2)), lvl))
            continue
        m = re.match(r"^\s*([-*+]|\d+[.)])\s+(.*)", s)
        if m:
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append("<li>%s</li>" % inline(m.group(2)))
            continue
        if in_list:
            out.append("</ul>")
            in_list = False
        if s.strip():
            out.append("<p>%s</p>" % inline(s))
    if in_list:
        out.append("</ul>")
    if in_table:
        out.append("</table>")
    css = ("body{font-family:'Noto Serif CJK SC','Noto Sans CJK SC','Source Han Serif SC','SimSun',serif;"
           "max-width:880px;margin:24px auto;line-height:1.6;font-size:14px;padding:0 16px}"
           "table{border-collapse:collapse;font-size:11px;margin:8px 0}td{border:1px solid #999;padding:3px 5px;"
           "vertical-align:top}h1{font-size:20px}h2{font-size:17px;border-bottom:1px solid #ccc}"
           ".tag{color:#555;font-size:11px}")
    return ("<!doctype html><html><head><meta charset='utf-8'><title>%s</title><style>%s</style></head><body>%s"
            "</body></html>" % (html.escape(title), css, "\n".join(out)))


def inline(s):
    s = html.escape(s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)", r"<i>\1</i>", s)
    s = re.sub(r"`(.+?)`", r"<code>\1</code>", s)
    s = re.sub(r"(\[C\d+(?:[,;\s]*C?\d+)*\])", r"<span class='tag'>\1</span>", s)
    return s


def write_min_docx(path, md):
    """Minimal valid DOCX from Markdown (headings, paragraphs, bullets, table rows as text)."""
    def para(text, style=None):
        t = html.escape(text, quote=False)
        ppr = "<w:pPr><w:pStyle w:val='%s'/></w:pPr>" % style if style else ""
        return ("<w:p>%s<w:r><w:rPr><w:rFonts w:eastAsia='SimSun'/></w:rPr><w:t xml:space='preserve'>%s</w:t></w:r></w:p>"
                % (ppr, t))
    body = []
    for line in md.splitlines():
        s = line.rstrip()
        if not s.strip():
            continue
        m = re.match(r"^(#{1,3})\s+(.*)", s)
        if m:
            body.append(para(m.group(2), "Heading%d" % len(m.group(1))))
        elif s.startswith("|"):
            cells = [c.strip() for c in s.strip("|").split("|")]
            if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
                continue
            body.append(para(" | ".join(cells)))
        else:
            body.append(para(re.sub(r"\*\*|`", "", s)))
    doc = ("<?xml version='1.0' encoding='UTF-8' standalone='yes'?>"
           "<w:document xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'><w:body>%s"
           "<w:sectPr/></w:body></w:document>" % "".join(body))
    styles = ("<?xml version='1.0' encoding='UTF-8' standalone='yes'?><w:styles xmlns:w='http://schemas.openxmlformats.org/"
              "wordprocessingml/2006/main'>" + "".join(
                  "<w:style w:type='paragraph' w:styleId='Heading%d'><w:name w:val='heading %d'/><w:rPr><w:b/><w:sz w:val='%d'/>"
                  "</w:rPr></w:style>" % (i, i, 36 - 4 * i) for i in (1, 2, 3)) + "</w:styles>")
    ct = ("<?xml version='1.0' encoding='UTF-8' standalone='yes'?><Types xmlns='http://schemas.openxmlformats.org/package/2006/"
          "content-types'><Default Extension='rels' ContentType='application/vnd.openxmlformats-package.relationships+xml'/>"
          "<Default Extension='xml' ContentType='application/xml'/><Override PartName='/word/document.xml' ContentType="
          "'application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml'/><Override PartName="
          "'/word/styles.xml' ContentType='application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml'/></Types>")
    rels = ("<?xml version='1.0' encoding='UTF-8' standalone='yes'?><Relationships xmlns='http://schemas.openxmlformats.org/"
            "package/2006/relationships'><Relationship Id='rId1' Type='http://schemas.openxmlformats.org/officeDocument/2006/"
            "relationships/officeDocument' Target='word/document.xml'/></Relationships>")
    drels = ("<?xml version='1.0' encoding='UTF-8' standalone='yes'?><Relationships xmlns='http://schemas.openxmlformats.org/"
             "package/2006/relationships'><Relationship Id='rId1' Type='http://schemas.openxmlformats.org/officeDocument/2006/"
             "relationships/styles' Target='styles.xml'/></Relationships>")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", doc)
        z.writestr("word/styles.xml", styles)
        z.writestr("word/_rels/document.xml.rels", drels)


def render_previews(p, md_path, html_path, base, notes, budget_s=35):
    """DOCX + PDF + PNG previews with fallbacks. Returns dict of produced files."""
    produced = {}
    docx = os.path.join(p.out, base + ".docx")
    pandoc = which("pandoc")
    try:
        if pandoc:
            subprocess.run([pandoc, md_path, "-o", docx], capture_output=True, timeout=12, check=True)
        else:
            raise RuntimeError("pandoc absent")
    except Exception as exc:
        try:
            write_min_docx(docx, read_text(md_path))
            notes.append("DOCX written by built-in minimal writer (%s)" % str(exc)[:80])
        except Exception as exc2:
            notes.append("DOCX failed: %s" % exc2)
    if os.path.exists(docx):
        produced["docx"] = docx
    pdf = os.path.join(p.out, base + ".pdf")
    soffice = which("soffice", "libreoffice")
    chrome = which("chromium", "chromium-browser", "google-chrome", "google-chrome-stable", "chrome")
    if not chrome:
        for cand in ("/ms-playwright", os.path.expanduser("~/.cache/ms-playwright")):
            if os.path.isdir(cand):
                for root, _, files in os.walk(cand):
                    for f in files:
                        if f in ("chrome", "headless_shell", "chromium") and os.access(os.path.join(root, f), os.X_OK):
                            chrome = os.path.join(root, f)
                            break
                    if chrome:
                        break
    tried = []
    import time as _t
    t0 = _t.time()
    def left():
        return budget_s - (_t.time() - t0)
    if soffice and "docx" in produced and left() > 10:
        tried.append("soffice")
        try:
            subprocess.run([soffice, "--headless", "--convert-to", "pdf", "--outdir", p.out, docx],
                           capture_output=True, timeout=max(5, min(40, left())))
        except Exception as exc:
            notes.append("soffice PDF failed: %s" % str(exc)[:80])
    if not os.path.exists(pdf) and chrome and left() > 10:
        tried.append("chrome")
        try:
            subprocess.run([chrome, "--headless", "--no-sandbox", "--disable-gpu", "--print-to-pdf=%s" % pdf,
                            "--no-pdf-header-footer", "file://" + os.path.abspath(html_path)],
                           capture_output=True, timeout=max(5, min(30, left())))
        except Exception as exc:
            notes.append("chrome PDF failed: %s" % str(exc)[:80])
    if not os.path.exists(pdf) and pandoc and which("xelatex") and left() > 15:
        tried.append("pandoc+xelatex")
        try:
            subprocess.run([pandoc, md_path, "-o", pdf, "--pdf-engine=xelatex", "-V", "CJKmainfont=Noto Serif CJK SC"],
                           capture_output=True, timeout=max(5, min(35, left())))
        except Exception as exc:
            notes.append("xelatex PDF failed: %s" % str(exc)[:80])
    if os.path.exists(pdf):
        produced["pdf"] = pdf
        ppm = which("pdftoppm")
        if ppm:
            try:
                subprocess.run([ppm, "-png", "-r", "60", "-f", "1", "-l", "1", pdf, os.path.join(p.out, base + "_page")],
                               capture_output=True, timeout=10)
                for f in os.listdir(p.out):
                    if f.startswith(base + "_page") and f.endswith(".png"):
                        produced["png"] = os.path.join(p.out, f)
            except Exception as exc:
                notes.append("PNG preview failed: %s" % str(exc)[:80])
    else:
        notes.append("no PDF renderer succeeded (tried: %s); HTML preview %s is the rendered view" %
                     (", ".join(tried) or "none available", os.path.basename(html_path)))
    return produced


def build_preserved_facts(ledger, idx, draft_md):
    facts = []
    seen = set()
    for c in ledger.get("claims") or []:
        stmt = c.get("claim") or ""
        for tok in numbers_in(stmt):
            if is_trivial_number(tok):
                continue
            for e in c.get("evidence") or []:
                b = idx.get(str(e.get("source_id")))
                q = e.get("quote") or ""
                if any(num_equal(tok, x) for x in numbers_in(q)) or (b and any(num_equal(tok, x) for x in numbers_in(b["text"]))):
                    key = (tok, e.get("source_id"))
                    if key in seen:
                        break
                    seen.add(key)
                    in_draft = any(num_equal(tok, x) for x in numbers_in(TAG_RE.sub("", draft_md)))
                    facts.append({"value": tok, "claim_id": c.get("id"), "context": stmt[:200],
                                  "source_id": e.get("source_id"), "quote": q,
                                  "in_manuscript": in_draft, "status": "verbatim_in_source"})
                    break
            else:
                if c.get("derivation"):
                    facts.append({"value": tok, "claim_id": c.get("id"), "context": stmt[:200],
                                  "derivation": c.get("derivation"), "status": "derived"})
    for t in ledger.get("terms") or []:
        facts.append(dict(t, kind="term"))
    return facts


def _load_anoms(p):
    try:
        return json.load(open(os.path.join(p.ev, "source_anomalies.json"), encoding="utf-8"))
    except Exception:
        return []


def sentence_audit(ledger, idx, draft_md):
    """Per manuscript sentence: claim tags, grades, numbers traced, wording vs grade -> OK / FLAG."""
    lex = load_lexicon()
    cmap = {str(c.get("id")).upper(): c for c in (ledger.get("claims") or [])}
    rows = []
    for ln, s_ in split_sentences(draft_md):
        tags = tags_of(s_)
        clean = TAG_RE.sub("", s_).strip()
        tagged = [cmap[t] for t in tags if t in cmap]
        grades = sorted({str(c.get("strength", "")).upper()[:1] for c in tagged})
        pool = []
        for c in tagged:
            pool += numbers_in(c.get("claim") or "") + numbers_in(str(c.get("derivation") or ""))
            for e in c.get("evidence") or []:
                if isinstance(e, dict):
                    pool += numbers_in(e.get("quote") or "")
                    b = idx.get(str(e.get("source_id")))
                    if b:
                        pool += numbers_in(b["text"])
        nums = [t for t in numbers_in(clean) if not is_trivial_number(t)]
        traced = sum(1 for t in nums if any(num_equal(t, x) for x in pool))
        strong = lex_hits(clean, lex.get("strong", []) + lex.get("causal", []))
        gen = lex_hits(clean, lex.get("general", []))
        hedged = bool(lex_hits(clean, lex.get("hedge", [])))
        issues = []
        if not tags and (nums or lex_hits(clean, lex.get("finding_verbs", []))):
            issues.append("untagged factual sentence")
        if nums and traced < len(nums):
            issues.append("%d/%d numbers untraced" % (len(nums) - traced, len(nums)))
        if strong and grades and all(g in ("C", "D") for g in grades) and not hedged:
            issues.append("strong wording on grade %s" % "/".join(grades))
        if gen:
            issues.append("generalising wording %s" % gen)
        rows.append({"line": ln, "sentence": clean[:160], "claims": tags, "grades": grades,
                     "numbers": "%d/%d" % (traced, len(nums)), "hedged": hedged,
                     "verdict": "FLAG: " + "; ".join(issues) if issues else ("OK" if tags else "framing")})
    return rows


def cmd_build(a):
    p = Paths(a)
    meta = json.load(open(p.meta, encoding="utf-8")) if os.path.exists(p.meta) else {}
    idx = load_index(p)
    ledger, F, stats = check_all(p)
    notes = []
    print("== check before build")
    nerr = print_findings(F, stats)
    if ledger is None:
        print("BUILD ABORTED: ledger unusable. result.json keeps the previous version.")
        sys.exit(1)
    claims = ledger.get("claims") or []
    draft_md = read_text(p.draft) if os.path.exists(p.draft) else ""
    lang = meta.get("lang", "en")
    zh = lang == "zh"
    case_id = meta.get("case_id")
    src = meta.get("source") or {}
    title = ledger.get("title") or (("证据驱动稿件" if zh else "Evidence-based manuscript") + " - %s" % case_id)

    # evidence table (CSV + Markdown)
    rows = []
    for c in claims:
        ev = c.get("evidence") or [{}]
        for e in ev:
            b = idx.get(str(e.get("source_id")), {})
            rows.append({"claim_id": c.get("id"), "claim": c.get("claim"), "source_id": e.get("source_id"),
                         "file": b.get("file"), "section": b.get("section"), "page": b.get("page"),
                         "locator": e.get("locator") or "", "quote": e.get("quote"), "quote_check": e.get("_match"),
                         "supports": e.get("supports") or e.get("scope") or "", "source_role": c.get("source_role"),
                         "support": c.get("support"), "strength": c.get("strength"),
                         "strength_rationale": c.get("strength_rationale"), "allowed_wording": c.get("allowed_wording") or "",
                         "conditions": c.get("conditions") or "", "uncertainty": c.get("uncertainty") or c.get("conflict_note") or ""})
    csv_path = os.path.join(p.out, "evidence_table.csv")
    os.makedirs(p.out, exist_ok=True)
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()) if rows else ["claim_id"])
        w.writeheader()
        for r in rows:
            w.writerow(r)

    def cell(x, n=None):
        s = "" if x is None else str(x)
        s = s.replace("|", "/").replace("\n", " ")
        return s if n is None or len(s) <= n else s[: n - 1] + "..."

    H = (lambda zh_, en_: zh_ if zh else en_)
    claim_md = ["## %s" % H("一、论断清单", "1. Claim list"), "",
                "| ID | %s | %s | %s | %s | %s |" % (H("论断", "Claim"), H("来源类型", "Source role"), H("支撑", "Support"),
                                                 H("强度", "Strength"), H("适用条件/不确定性", "Conditions / uncertainty")),
                "|---|---|---|---|---|---|"]
    for c in claims:
        claim_md.append("| %s | %s | %s | %s | %s | %s |" % (
            c.get("id"), cell(c.get("claim")), cell(c.get("source_role")), cell(c.get("support")), cell(c.get("strength")),
            cell("; ".join(x for x in [str(c.get("conditions") or ""), str(c.get("uncertainty") or c.get("conflict_note") or "")] if x))))
    ev_md = ["## %s" % H("二、证据表", "2. Evidence table"), "",
             "| %s | %s | %s | %s | %s |" % (H("论断", "Claim"), H("来源定位", "Locator"), H("原文摘录（逐字）", "Verbatim quote"),
                                           H("核验", "Check"), H("强度理由", "Strength rationale")),
             "|---|---|---|---|---|"]
    for r in rows:
        loc = "%s%s%s" % (r["source_id"], (" / " + cell(r["section"], 40)) if r["section"] else "",
                          (" / p.%s" % r["page"]) if r["page"] else "")
        ev_md.append("| %s | %s | %s | %s | %s |" % (r["claim_id"], cell(loc), cell(r["quote"], 300),
                                                    cell(r["quote_check"]), cell(r["strength_rationale"], 200)))
    manuscript = draft_md.strip() or H("（成稿尚未写出：见变更记录）", "(manuscript not written yet: see change log)")
    ref_lines = []
    for s in ledger.get("sources_meta") or ([src] if src else []):
        if isinstance(s, dict):
            ref_lines.append("- %s" % "; ".join("%s: %s" % (k, v) for k, v in s.items() if v not in (None, "")))
    gaps = ledger.get("gaps") or []
    conflicts = ledger.get("conflicts") or []
    hc = ledger.get("human_confirmation") or []
    gap_md = ["## %s" % H("四、边界、缺口与人工确认", "4. Boundaries, gaps and human confirmation"), ""]
    if ledger.get("overall_strength"):
        gap_md += ["**%s** %s" % (H("总体证据强度：", "Overall strength of evidence:"), ledger.get("overall_strength")), ""]
    for label, items in ((H("材料缺口", "Material gaps"), gaps), (H("证据冲突", "Conflicts"), conflicts),
                         (H("需人工确认", "Needs human confirmation"), hc)):
        gap_md.append("**%s**" % label)
        gap_md += ["- %s" % (json.dumps(x, ensure_ascii=False) if isinstance(x, dict) else x) for x in items] or ["- " + H("无", "none")]
        gap_md.append("")
    full = ["# %s" % title, "",
            "> %s" % H("三段式交付：论断清单 → 证据表 → 成稿。成稿中每个 [Cn] 指向论断清单与证据表中同编号的条目；"
                       "原文摘录为逐字引用，已由 evidence_kit 自动核对。",
                       "Three-part deliverable: claim list -> evidence table -> manuscript. Each [Cn] in the manuscript "
                       "points to the same id in the claim list and evidence table; quotes are verbatim and machine-checked."),
            ""] + claim_md + [""] + ev_md + ["", "## %s" % H("三、成稿", "3. Manuscript"), "", re.sub(r"(?m)^(#{1,4})(\s)", lambda m: "#" * min(6, len(m.group(1)) + 2) + m.group(2), manuscript), ""]
    if ref_lines:
        full += ["### %s" % H("参考来源（元数据取自案例材料，未联网核验）", "Sources (metadata from the case material, not verified online)"), ""] + ref_lines + [""]
    audit = sentence_audit(ledger, idx, draft_md) if draft_md.strip() else []
    if audit:
        n_ok = sum(1 for r in audit if r["verdict"] == "OK")
        n_flag = sum(1 for r in audit if r["verdict"].startswith("FLAG"))
        full += ["## %s" % H("附：成稿逐句核验表（脚本生成，可重跑）", "Annex: sentence-by-sentence verification (script-generated, re-runnable)"), "",
                 H("共 %d 句：%d 句有论断标注且通过核验，%d 句为无事实内容的衔接句，%d 句被标记。",
                   "%d sentences: %d tagged and verified, %d framing sentences without factual content, %d flagged.") % (
                     len(audit), n_ok, len(audit) - n_ok - n_flag, n_flag), "",
                 "| %s | %s | %s | %s | %s | %s |" % (H("行", "Line"), H("句子", "Sentence"), H("论断", "Claims"), H("强度", "Grade"),
                                                    H("数字溯源", "Numbers traced"), H("判定", "Verdict")),
                 "|---|---|---|---|---|---|"]
        for r in audit:
            full.append("| %s | %s | %s | %s | %s | %s |" % (r["line"], cell(r["sentence"], 90), ",".join(r["claims"]),
                                                            "/".join(r["grades"]), r["numbers"], cell(r["verdict"])))
        full.append("")
    revs = ledger.get("revisions") or []
    if revs and os.path.exists(os.path.join(p.ev, "draft_units.md")):
        full += ["## %s" % H("五、逐句修改记录（原文 → 修改后 → 理由）", "5. Sentence-level revision log (original -> revised -> reason)"), "",
                 "| %s | %s | %s | %s | %s |" % (H("单元", "Unit"), H("原句", "Original"), H("修改后", "Revised"), H("判定", "Verdict"), H("理由", "Reason")),
                 "|---|---|---|---|---|"]
        for r in revs:
            full.append("| %s | %s | %s | %s | %s |" % (cell(r.get("unit")), cell(r.get("original")), cell(r.get("revised")),
                                                     cell(r.get("verdict") or ", ".join(r.get("claim_ids") or [])), cell(r.get("reason"))))
        full.append("")
    full += gap_md
    deliverable_md = os.path.join(p.out, "deliverable.md")
    write_text(deliverable_md, "\n".join(full))
    write_text(os.path.join(p.out, "manuscript.md"), manuscript + "\n")
    html_path = os.path.join(p.out, "deliverable.html")
    write_text(html_path, md_to_html("\n".join(full), title))
    produced = {}

    # evidence map for result.json
    draft_units = split_sentences(draft_md) if draft_md else []
    sent_by_claim = {}
    for ln, s in draft_units:
        for t in tags_of(s):
            sent_by_claim.setdefault(t, []).append(TAG_RE.sub("", s).strip())
    evidence_map = []
    for c in claims:
        evidence_map.append({
            "claim_id": c.get("id"), "claim": c.get("claim"), "manuscript_sentences": sent_by_claim.get(c.get("id"), []),
            "evidence": [{"source_id": e.get("source_id"),
                          "locator": {"file": idx.get(str(e.get("source_id")), {}).get("file"),
                                      "section": idx.get(str(e.get("source_id")), {}).get("section"),
                                      "page": idx.get(str(e.get("source_id")), {}).get("page"),
                                      "detail": e.get("locator")},
                          "quote": e.get("quote"), "quote_check": e.get("_match"),
                          "supports": e.get("supports") or e.get("scope")} for e in (c.get("evidence") or [])],
            "source_role": c.get("source_role"), "support": c.get("support"), "strength": c.get("strength"),
            "strength_rationale": c.get("strength_rationale"), "conditions": c.get("conditions"),
            "uncertainty": c.get("uncertainty") or c.get("conflict_note"), "allowed_wording": c.get("allowed_wording")})
    facts = build_preserved_facts(ledger, idx, draft_md)
    cons = ledger.get("constraints")
    if not cons:
        try:
            cons = json.load(open(os.path.join(p.ev, "constraints_suggested.json"), encoding="utf-8"))
        except Exception:
            cons = []
    cres = eval_constraints(cons, ledger, draft_md)
    print("== constraints")
    for r in cres:
        print("  %-6s %-4s %-18s %s | %s" % (r["status"], r["id"], r["type"], r.get("measured"), str(r["requirement"])[:80]))
    n_err = sum(1 for f in F if f["level"] == "ERROR")
    vsum = {"kit_version": VERSION, "checked_at": now_iso(), "errors": n_err,
            "warnings": sum(1 for f in F if f["level"] == "WARN"), "stats": {k: v for k, v in stats.items() if k != "claim_ids"},
            "open_findings": [f for f in F if f["level"] in ("ERROR", "WARN")][:60],
            "rerun": "python3 <skill>/scripts/evidence_kit.py check --input <input> --work <work> --out <out>"}
    actions = ledger.get("change_log") or []
    if isinstance(actions, dict):
        actions = actions.get("actions") or []
    change_log = {
        "actions": actions + [{"step": "build", "detail": "assembled deliverable, evidence table, result.json; %d claims, "
                                                          "%d evidence rows, %d open errors" % (len(claims), len(rows), n_err),
                               "at": now_iso()}],
        "revisions": ledger.get("revisions") or [],
        "human_confirmation": hc, "gaps": gaps, "conflicts": conflicts,
        "unresolved": ledger.get("unresolved") or [], "render_notes": notes,
        "extraction_notes": meta.get("notes") or [], "skipped_inputs": meta.get("skipped") or [],
        "source_anomalies_machine_detected": _load_anoms(p)}
    has_draft = bool(draft_md.strip())
    n_fail = sum(1 for r in cres if r["status"] == "FAIL")
    status = "complete" if (has_draft and n_err == 0 and n_fail == 0) else ("partial" if claims else "failed")
    files = {"deliverable_md": deliverable_md, "manuscript_md": os.path.join(p.out, "manuscript.md"),
             "evidence_table_csv": csv_path, "html_preview": html_path,
             "verification_report": os.path.join(p.out, "verification_report.md")}
    files.update({k + "_file": v for k, v in produced.items()})
    deliverable = {"type": ledger.get("deliverable_type") or H("文献证据驱动写作（论断清单—证据表—成稿）",
                                                               "evidence-driven writing (claim list - evidence table - manuscript)"),
                   "language": lang, "title": title, "manuscript": manuscript, "files": files,
                   "claim_count": len(claims), "status": status}
    known = {"case_id": case_id, "deliverable": deliverable, "preserved_facts": facts, "evidence_map": evidence_map,
             "change_log": change_log}
    res = {}
    keys = meta.get("contract_keys") or list(known)
    extra = ledger.get("contract_fields") or {}
    for k in keys:
        if k in known:
            res[k] = known[k]
        elif k in extra:
            res[k] = extra[k]
        elif k == "status":
            res[k] = status
        elif k in ("claims",):
            res[k] = evidence_map
        elif k in ("uncertainties", "uncertainty"):
            res[k] = {"gaps": gaps, "conflicts": conflicts, "human_confirmation": hc}
        elif k in ("result",):
            res[k] = deliverable
        else:
            res[k] = {"note": "no dedicated content; see deliverable/evidence_map/change_log", "status": "not_applicable"}
    res["case_id"] = case_id
    res.setdefault("status", status)
    res["overall_strength"] = ledger.get("overall_strength")
    res["uncertainty"] = res["uncertainty"] if ("uncertainty" in extra and res.get("uncertainty")) else {"gaps": gaps, "conflicts": conflicts, "human_confirmation": hc,
                          "low_strength_claims": [c.get("id") for c in claims if str(c.get("strength", "")).upper()[:1] in ("C", "D")]}
    vsum["constraints"] = cres
    vsum["sentence_audit"] = audit
    res["verification"] = vsum
    t0 = meta.get("init_at")
    try:
        el = (_dt.datetime.now(_dt.timezone.utc) - _dt.datetime.strptime(t0, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=_dt.timezone.utc)).total_seconds()
    except Exception:
        el = None
    res["run_report"] = {"started_at(init)": t0, "built_at": now_iso(), "elapsed_s_since_init": el,
                         "checks_executed": ["verbatim quote match", "source id resolution", "number tracing (claims and manuscript)",
                                             "strength-vs-wording lexicon", "generalisation from single source", "claim tags per factual sentence",
                                             "case constraints PASS/FAIL"],
                         "counts": {"claims": len(claims), "quotes_verified_exact_or_loose": stats.get("quotes_exact", 0) + stats.get("quotes_loose", 0),
                                    "quotes_total": stats.get("quotes", 0), "numbers_traced_in_claims": "%s/%s" % (stats.get("claim_numbers_traced"), stats.get("claim_numbers")),
                                    "constraints_pass": sum(1 for r in cres if r["status"] == "PASS"), "constraints_fail": n_fail,
                                    "errors_open": n_err}}
    res["generated_by"] = "evidence-ledger skill %s" % VERSION
    write_json(p.result, res)  # saved before rendering, so a killed render never loses result.json
    if not a.no_render:
        produced = render_previews(p, deliverable_md, html_path, "deliverable", notes, budget_s=35)
        files.update({k + "_file": v for k, v in produced.items()})
        change_log["render_notes"] = notes
        write_json(p.result, res)
    rep = ["# Verification report (%s)" % now_iso(), "", "Re-run: `%s`" % vsum["rerun"], "",
           "- claims: %s, evidence rows: %d, errors: %d, warnings: %d" % (len(claims), len(rows), n_err, vsum["warnings"]),
           "- stats: `%s`" % json.dumps(vsum["stats"], ensure_ascii=False), "", "## Findings", ""]
    rep += ["- %s %s: %s" % (f["level"], f["where"], f["msg"]) for f in F] or ["- none"]
    rep += ["", "## Case constraints", ""] + ["- %s %s (%s): %s | %s" % (r["status"], r["id"], r["type"], r.get("measured"), r["requirement"]) for r in cres]
    rep += ["", "## Render notes", ""] + (["- " + n for n in notes] or ["- none"])
    write_text(files["verification_report"], "\n".join(rep) + "\n")
    print("\n== build: status=%s errors=%d; wrote %s" % (status, n_err, ", ".join(sorted(os.path.basename(v) for v in files.values()))))
    if notes:
        print("render notes: " + " | ".join(notes))
    print(elapsed_tag(p))
