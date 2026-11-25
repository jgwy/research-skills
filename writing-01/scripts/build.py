#!/usr/bin/env python3
"""Step 5: run the checker, then render every deliverable and result.json in one call.

    python3 /skills/weekly-skill/scripts/build.py

Outputs under $W01_OUTPUT (default /app/output):
  manuscript.md              clean, editable Markdown (heading levels, numbered citations, reference list)
  manuscript.docx            the same as an editable Word file (real Heading styles, captions, tables, figures)
  manuscript.pdf + preview/  rendered preview (LibreOffice, else pandoc; PNG pages via pdftoppm/PyMuPDF)
  manuscript_annotated.md    every claim followed by its source anchor ids (for reviewers)
  evidence_map.csv / .json   claim -> material unit -> location -> verbatim quote -> number/citation checks
  preserved_facts.json       every number in the manuscript with its source value and verification status
  change_log.md / .json      actions, decisions, conflicts, material gaps, human-confirmation items, unresolved
  revision_diff.md           (revise mode) sentence-level diff against the supplied original
  check_report.json          the checker report used for the above
  result.json                every output_contract key + case_id (via finalize.py)
Stages that fail are recorded in result.json (failed_stages); the rest still render.
"""
import csv
import difflib
import glob
import json
import os
import re
import shutil
import subprocess
import sys

sys.dont_write_bytecode = True  # never leave __pycache__ in the skill directory
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402
import draftlib as D  # noqa: E402
import check  # noqa: E402
import finalize  # noqa: E402
from docxwriter import write_docx  # noqa: E402


def best_quote(text, numbers, claim, maxlen=200):
    """Pick the source sentence that best supports the claim (numbers first, then word overlap)."""
    t = C.norm_text(text)
    sents = re.split(r"(?<=[.!?。！？;；])\s+|\n+", t)
    words = set(re.findall(r"[A-Za-z]{4,}|[一-鿿]{2}", C.norm_text(claim).lower()))
    best, score = "", -1
    for s in sents:
        if not s.strip():
            continue
        sn = C.extract_numbers(s)
        sc = 0
        for n in numbers:
            if any(C.number_matches({"value": float(n["raw"].replace(",", "")) if re.match(r"^-?[\d,.]+$", n["raw"]) else 0,
                                      "decimals": None, "raw": n["raw"], "unit": ""}, [x])[0] for x in sn):
                sc += 5
        sl = s.lower()
        sc += sum(1 for w in words if w in sl) * 0.2
        if sc > score:
            best, score = s, sc
    best = best.strip()
    return best if len(best) <= maxlen else best[:maxlen - 1] + "…"


def run(cmd, timeout=180):
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout)
        return r.returncode == 0, (r.stdout + r.stderr).decode("utf-8", "replace")[-500:]
    except Exception as e:  # noqa: BLE001
        return False, str(e)


def _pdf_ok(pdf, lang):
    """A preview is only accepted if it exists and (for Chinese) really contains CJK glyphs."""
    if not os.path.exists(pdf) or os.path.getsize(pdf) < 500:
        return False
    if not lang.startswith("zh"):
        return True
    txt = ""
    try:
        import fitz
        txt = "".join(pg.get_text() for pg in fitz.open(pdf))
    except Exception:
        if shutil.which("pdftotext"):
            ok, _ = run(["pdftotext", pdf, pdf + ".txt"], timeout=10)
            txt = C.read_text(pdf + ".txt")
    return C.cjk_count(txt) > 10 or not txt


def md_to_html(md_text):
    try:
        import markdown
        return markdown.markdown(md_text, extensions=["tables"])
    except Exception:
        out = []
        for blk in re.split(r"\n\s*\n", md_text):
            b = blk.strip()
            if not b:
                continue
            m = re.match(r"^(#{1,4})\s+(.*)", b)
            if m:
                out.append("<h%d>%s</h%d>" % (len(m.group(1)), html_escape(m.group(2)), len(m.group(1))))
            else:
                out.append("<p>%s</p>" % html_escape(b).replace("\n", "<br/>"))
        return "\n".join(out)


def html_escape(t):
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def render_fitz(md_path, pdf, lang):
    import fitz
    html = md_to_html(C.read_text(md_path))
    font = "china-s" if lang.startswith("zh") else "Times-Roman"
    css = "* {font-family: %s; font-size: 10.5pt; line-height: 1.5;} h1 {font-size: 16pt; text-align:center;} " \
          "h2 {font-size: 13pt;} h3 {font-size: 11pt;} table, td, th {border: 0.5px solid #888; font-size: 9pt;}" % font
    story = fitz.Story(html=html, user_css=css)
    writer = fitz.DocumentWriter(pdf)
    mediabox = fitz.paper_rect("a4")
    where = mediabox + (60, 60, -60, -60)
    more = True
    while more:
        dev = writer.begin_page(mediabox)
        more, _ = story.place(where)
        story.draw(dev)
        writer.end_page()
    writer.close()


def render_pdf(docx_path, md_path, out_dir, lang):
    pdf = os.path.join(out_dir, "manuscript.pdf")
    log = []
    for exe in ("soffice", "libreoffice"):
        if shutil.which(exe):
            ok, msg = run([exe, "--headless", "--convert-to", "pdf", "--outdir", out_dir, docx_path], timeout=int(os.environ.get("W01_SOFFICE_TIMEOUT", "35")))
            log.append("%s: %s" % (exe, "ok" if ok else msg))
            if ok and _pdf_ok(pdf, lang):
                return pdf, "LibreOffice from manuscript.docx", log
            break  # one LibreOffice attempt only: keep build under the 60 s tool limit
    try:
        render_fitz(md_path, pdf, lang)
        if _pdf_ok(pdf, lang):
            return pdf, "PyMuPDF Story from manuscript.md", log
        log.append("pymupdf: produced no usable text")
    except Exception as e:  # noqa: BLE001
        log.append("pymupdf: %s" % e)
    if shutil.which("pandoc"):
        font_args = []
        if lang.startswith("zh"):
            for fam in ("Noto Sans CJK SC", "Noto Serif CJK SC", "Source Han Serif SC", "WenQuanYi Micro Hei", "SimSun"):
                ok, out = run(["fc-list", ":family=%s" % fam], timeout=20) if shutil.which("fc-list") else (False, "")
                if ok and out.strip():
                    font_args = ["-V", "CJKmainfont=%s" % fam]
                    break
        for eng in ("xelatex", "lualatex", "pdflatex"):
            if shutil.which(eng):
                ok, msg = run(["pandoc", md_path, "-o", pdf, "--pdf-engine=%s" % eng, "-V", "geometry:margin=2.2cm"] + font_args, timeout=25)
                log.append("pandoc/%s: %s" % (eng, "ok" if ok else msg[-200:]))
                if ok and _pdf_ok(pdf, lang):
                    return pdf, "pandoc + %s from manuscript.md" % eng, log
    return None, None, log


def render_png(pdf, out_dir):
    prev = os.path.join(out_dir, "preview")
    os.makedirs(prev, exist_ok=True)
    if shutil.which("pdftoppm"):
        ok, _ = run(["pdftoppm", "-png", "-r", "70", "-f", "1", "-l", "3", pdf, os.path.join(prev, "page")], timeout=20)
        pngs = sorted(glob.glob(os.path.join(prev, "page*.png")))
        if ok and pngs:
            return pngs
    try:
        import fitz
        doc = fitz.open(pdf)
        out = []
        for i, pg in enumerate(doc):
            if i >= 3:
                break
            p = os.path.join(prev, "page-%d.png" % (i + 1))
            pg.get_pixmap(dpi=70).save(p)
            out.append(p)
        return out
    except Exception:
        return []


def main(argv):
    C.ensure_dirs()
    failed = []
    check.main([])  # prints the summary, length line and up to 15 errors
    report = C.read_json(os.path.join(C.WORK, "check_report.json"), {}) or {}
    spans = report.get("spans", [])
    issues = report.get("issues", [])
    units = {u["id"]: u for u in C.load_units()}
    refs = {r["rid"]: r for r in C.load_refs()}
    plan = C.load_plan()
    meta = C.read_json(os.path.join(C.IDX, "intake_meta.json"), {}) or {}
    lang = plan.get("language", "en")
    zh = lang.startswith("zh")
    style = plan.get("citation_style", "numeric")
    draft = D.read_draft()
    parsed = D.parse(draft)
    blocks = parsed["blocks"]

    # ---------------- citation numbering in order of first appearance
    order = []
    for m in D.CITE_RE.finditer(draft):
        for rid in re.findall(r"@(R\d+)", m.group(1)):
            if rid in refs and rid not in order:
                order.append(rid)
    num_of = {rid: i + 1 for i, rid in enumerate(order)}
    if plan.get("keep_source_numbers", True) and order and all((refs[r].get("num") or 0) > 0 for r in order if r != "R0"):
        # tasks ask to keep the source's citation numbering: [n] = the material's own reference number
        top = max([r.get("num") or 0 for r in refs.values()] + [0])
        num_of = {rid: (refs[rid]["num"] if rid != "R0" else top + 1) for rid in order}
        order = sorted(order, key=lambda r: num_of[r])

    def cite_repl(m):
        rids = [r for r in re.findall(r"@(R\d+)", m.group(1))]
        if style == "author-year":
            parts = []
            for r in rids:
                ref = refs.get(r, {})
                if ref.get("first_author") and ref.get("year"):
                    parts.append("%s et al., %s" % (ref["first_author"], ref["year"]))
                else:
                    parts.append("[%s]" % num_of.get(r, r))
            return "(" + "; ".join(parts) + ")"
        nums = sorted(num_of[r] for r in rids if r in num_of)
        bad = [r for r in rids if r not in num_of]
        txt = ", ".join(str(n) for n in nums) + ((", " if nums else "") + ", ".join("?" + b for b in bad) if bad else "")
        return "[%s]" % txt

    def clean(t):
        return D.CITE_RE.sub(cite_repl, D.strip_markup(t, lang=lang))

    ref_lines = []
    for rid in order:
        r = refs[rid]
        body = re.sub(r"^\s*\[?\d{1,3}[\].)]?\s+", "", r["text"]).strip()
        ref_lines.append(("%d. %s" % (num_of[rid], body)) if style != "author-year" else body)

    # ---------------- manuscript.md / annotated / docx blocks
    md, ann, dblocks = [], [], []
    title_done = False
    has_ref_heading = any(b["kind"] == "heading" and re.search(r"^(references|参考文献)", b["text"], re.I) for b in blocks)
    images = meta.get("images", [])
    for b in blocks:
        k = b["kind"]
        if k == "note":
            continue
        if k == "heading":
            lvl = b["level"]
            md.append("%s %s\n" % ("#" * lvl, b["text"]))
            ann.append("%s %s\n" % ("#" * lvl, b["text"]))
            if lvl == 1 and not title_done:
                dblocks.append({"kind": "title", "text": b["text"]})
                title_done = True
            else:
                dblocks.append({"kind": "heading", "level": max(1, lvl - 1) if title_done else lvl, "text": b["text"]})
            if re.search(r"^(references|参考文献)", b["text"], re.I):
                for rl in ref_lines:
                    md.append(rl + "\n")
                    dblocks.append({"kind": "para", "text": rl})
            continue
        if k == "image":
            m = re.match(r"!\[([^\]]*)\]\(([^)]+)\)", b["text"])
            p = m.group(2) if m else ""
            cand = [p, os.path.join(C.INPUT, p), os.path.join(os.path.dirname(meta.get("case_path", C.INPUT)), p)]
            path = next((c for c in cand if c and os.path.exists(c)), None)
            md.append(b["text"] + "\n")
            ann.append(b["text"] + "\n")
            dblocks.append({"kind": "image", "path": path, "text": p})
            continue
        ct = clean(b["text"])
        md.append(ct + "\n")
        a = D.ANCHOR_RE.sub(lambda m: " ^[%s]^" % m.group(1).strip(), b["text"])
        ann.append(D.CITE_RE.sub(cite_repl, a) + "\n")
        dct = re.sub(r"(【待补充：[^】]*】|\[TO CONFIRM: [^\]]*\])", r"==\1==", ct)
        dblocks.append({"kind": "caption" if k == "caption" else ("table" if k == "table" else "para"), "text": dct})
    if not has_ref_heading and ref_lines:
        h = "参考文献" if zh else "References"
        md.append("## %s\n" % h)
        ann.append("## %s\n" % h)
        dblocks.append({"kind": "heading", "level": 1, "text": h})
        for rl in ref_lines:
            md.append(rl + "\n")
            ann.append(rl + "\n")
            dblocks.append({"kind": "para", "text": rl})
    md_text = "\n".join(md)
    C.write_text(os.path.join(C.OUTPUT, "manuscript.md"), md_text)
    ann_head = ("<!-- Annotated version: ^[ids]^ after each claim = material unit ids from the case "
                "(see evidence_map.csv). calc = derived number with its formula; gap = missing material. -->\n\n")
    C.write_text(os.path.join(C.OUTPUT, "manuscript_annotated.md"), ann_head + "\n".join(ann))
    files = {"manuscript_md": "manuscript.md", "manuscript_annotated_md": "manuscript_annotated.md"}
    title = next((b["text"] for b in dblocks if b["kind"] == "title"), "Manuscript")
    try:
        write_docx(dblocks, os.path.join(C.OUTPUT, "manuscript.docx"), lang=lang, title=title)
        files["manuscript_docx"] = "manuscript.docx"
    except Exception as e:  # noqa: BLE001
        failed.append("docx: %s" % e)

    # ---------------- evidence map + preserved facts
    ev_rows, facts = [], []
    status_counts = {}
    for s in spans:
        if s.get("block_kind") == "heading":
            continue
        claim = clean(s["text"]).strip()
        if not claim and not s["anchors"]:
            continue
        ids = s.get("src_ids", [])
        quotes = []
        for i in ids[:3]:
            if i in units and not i.startswith("CASE-"):
                quotes.append({"unit": i, "file": units[i].get("file"), "location": units[i].get("loc"),
                               "quote": best_quote(units[i]["text"], s.get("numbers", []), s["text"])})
            elif i.startswith("CASE-"):
                quotes.append({"unit": i, "file": "case.json", "location": units.get(i, {}).get("loc", i), "quote": "(task requirement)"})
        sp_issues = [x["code"] + ": " + x["msg"] for x in issues if x["span"] == s["sid"]]
        types = s.get("types", [])
        gap = [a.get("text") for a in s["anchors"] if a["type"] == "gap"]
        verdict = "verified" if ids and not [x for x in sp_issues if x.startswith("E")] else (
            "gap" if gap else ("interpretation" if "inference" in types else ("plan" if "plan" in types else
                                                                            ("unanchored" if not ids else "issues"))))
        if any(n.get("status") == "auto_reanchored" for n in s.get("numbers", [])) and verdict == "verified":
            verdict = "verified (anchor auto-corrected)"
        row = {"claim_id": s["sid"], "section": s["section"], "claim": claim[:400], "anchor_type": ",".join(types) or "none",
               "source_units": ids, "sources": quotes,
               "numbers": ["%s%s:%s" % (n["raw"], n.get("unit", ""), n["status"]) for n in s.get("numbers", [])],
               "citations": ["[%s] %s" % (num_of.get(r, "?"), refs.get(r, {}).get("text", "")[:120]) for r in s.get("cites", [])],
               "gap": gap, "verification": verdict, "checker_notes": [x[:160] for x in sp_issues
                                                                       if not x.startswith("W-REANCHORED")][:3]}
        ev_rows.append(row)
        for n in s.get("numbers", []):
            status_counts[n["status"]] = status_counts.get(n["status"], 0) + 1
            facts.append({"value": n["raw"], "unit": n.get("unit", ""), "claim_id": s["sid"],
                          "source_units": ids[:3], "status": n["status"]})
    C.write_json(os.path.join(C.OUTPUT, "evidence_map.json"), ev_rows, compact=True)
    C.write_json(os.path.join(C.OUTPUT, "preserved_facts.json"), facts, compact=True)
    with open(os.path.join(C.OUTPUT, "evidence_map.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["claim_id", "section", "claim", "anchor_type", "source_units", "source_location", "source_quote",
                    "numbers(value:status)", "citations", "verification", "checker_notes"])
        for r in ev_rows:
            w.writerow([r["claim_id"], r["section"], r["claim"], r["anchor_type"], "; ".join(r["source_units"]),
                        "; ".join("%s %s" % (q["file"], q["location"]) for q in r["sources"]),
                        " || ".join(q["quote"] for q in r["sources"]), "; ".join(r["numbers"]),
                        " | ".join(r["citations"]), r["verification"], " | ".join(r["checker_notes"])])
    files.update({"evidence_map_csv": "evidence_map.csv", "evidence_map_json": "evidence_map.json",
                  "preserved_facts_json": "preserved_facts.json"})

    # ---------------- revision diff
    actions = []
    original = C.read_text(os.path.join(C.WORK, "original.md"))
    if original.strip():
        def sents(t):
            # split after 。！？ always, after .!? only when followed by space + capital/bracket (not at n.m or e.g.)
            parts = re.split(r"(?<=[。！？])|(?<=[.!?])(?=\s+[A-Z(\[\"“])|\n+", t)
            return [x.strip() for x in parts if x and x.strip() and not re.fullmatch(r"#+.*|```.*", x.strip())]
        diff = list(difflib.unified_diff(sents(original), sents(D.strip_markup(D.CITE_RE.sub(cite_repl, draft), keep_gap=True, lang=lang)),
                                         "original", "revised", lineterm="", n=0))
        C.write_text(os.path.join(C.OUTPUT, "revision_diff.md"), "```diff\n" + "\n".join(diff) + "\n```\n")
        files["revision_diff"] = "revision_diff.md"
        actions.append("revision: %d sentence-level changes against the supplied original (revision_diff.md)" % sum(
            1 for d in diff if d[:1] in "+-" and not d.startswith(("+++", "---"))))

    # ---------------- change log
    sec_units = {}
    for s in spans:
        sec_units.setdefault(s["section"] or "(front)", set()).update(i for i in s.get("src_ids", []) if not i.startswith("CASE-"))
    for sec, us in sec_units.items():
        actions.append("%s: written from material units %s" % (sec, ", ".join(sorted(us)[:25]) + (" …" if len(us) > 25 else "") if us else "(no material anchors)"))
    hist = [json.loads(l) for l in C.read_text(os.path.join(C.WORK, "check_history.jsonl")).splitlines() if l.strip()]
    if hist:
        actions.append("consistency checker ran %d time(s); errors per run: %s" % (len(hist), [h["errors"] for h in hist]))
    notes_txt = C.read_text(os.path.join(C.WORK, "notes.md"))
    tagged = {"CONFLICT": [], "GAP": [], "CONFIRM": [], "DECISION": [], "CHANGE": []}
    for ln in notes_txt.splitlines() + [b["text"] for b in blocks if b["kind"] == "note"]:
        m = re.match(r"^\s*[-*]?\s*(?:NOTE:\s*)?(CONFLICT|GAP|CONFIRM|DECISION|CHANGE)\s*[:：]\s*(.+)", ln.strip(), re.I)
        if m:
            tagged[m.group(1).upper()].append(m.group(2).strip())
    gaps_in_text = [a.get("text") for s in spans for a in s["anchors"] if a["type"] == "gap"]
    decl = plan.get("declarations_in_material", {})
    human = ["Missing material (shown in the text as placeholders): %s" % g for g in gaps_in_text]
    human += tagged["CONFIRM"]
    missing_decl = [k.replace("_", " ") for k, v in decl.items() if not v and k in ("data_availability", "funding", "competing_interests", "author_contributions", "ethics")]
    if missing_decl and not any(re.search(r"funding|competing|ethic|declar|资助|利益|伦理|声明", h, re.I) for h in human):
        human.append("Declarations not in the material (author must supply): %s" % ", ".join(missing_decl))
    # Checker warnings are NOT human-confirmation items. Only substantive ones
    # are kept, in a separate editor-facing list.
    keep = ("W-ROUNDED", "W-UNIT", "W-CITE-UNATTESTED", "W-CAUSAL", "W-HYPE", "W-ABSTRACT-NUM", "W-SECTION-GAP")
    warn = [x for x in issues if x["sev"] == "W" and x["code"] in keep]
    span_text = {sp["sid"]: D.strip_markup(sp["text"], lang=lang)[:90] for sp in spans}
    checker_notes = ["%s: \"%s\" - %s" % (x["section"] or "-", span_text.get(x["span"], ""), x["msg"]) for x in warn[:25]]
    unresolved = ["Checker error %s [%s]: %s" % (x["code"], x["span"], x["msg"]) for x in issues if x["sev"] == "E"]
    unresolved += ["Stage failed: %s" % f for f in failed]
    uncited = [x["msg"] for x in issues if x["code"] == "I-UNCITED-REF"]
    uncited = ["%d entries of the material reference list are not cited (normal for a shortened manuscript)" % len(uncited)] if uncited else []
    clog = {
        "actions": actions + ["CHANGE: " + c for c in tagged["CHANGE"]],
        "decisions": tagged["DECISION"],
        "conflicts": tagged["CONFLICT"],
        "material_gaps": tagged["GAP"] or [g for g in meta.get("gaps", []) if not re.search(r"model cannot view|OCR|vision|reference-anchors", g)],
        "human_confirmation": human,
        "automated_consistency_notes": checker_notes,
        "unresolved": unresolved,
        "references_not_cited": uncited,
        "checker_summary": report.get("summary", {}),
    }
    def _src(t):  # {{C02-P012, C02-P013}} -> [source: C02-P012, C02-P013]; {{gap}} etc. dropped
        t = re.sub(r"\{\{\s*((?:[A-Za-z0-9]+-[A-Za-z0-9~-]+)(?:\s*,\s*[A-Za-z0-9]+-[A-Za-z0-9~-]+)*)\s*\}\}", r"[source: \1]", t)
        return re.sub(r"\s*\{\{[^}]*\}\}", "", t).strip()
    for k_ in ("actions", "decisions", "conflicts", "material_gaps", "human_confirmation", "unresolved"):
        clog[k_] = [_src(x) for x in clog[k_]]
    # ---------------- constraint checklist (every case requirement as PASS/FAIL)
    cons = []
    present = set(report.get("summary", {}).get("sections_present", []))
    for req in plan.get("required_sections", []):
        t = req.get("title") if isinstance(req, dict) else str(req)
        gap_only = any(x["code"] == "W-SECTION-GAP" and x["section"] == t for x in issues)
        cons.append({"item": "section: %s" % t, "result": "PASS" if t in present and not gap_only else
                     ("PASS (gap declared)" if gap_only else "FAIL")})
    rng = plan.get("length") or {}
    ln = report.get("summary", {}).get("length", {})
    if rng.get("unit") in ln:
        v = ln[rng["unit"]]
        okl = (not rng.get("min") or v >= rng["min"]) and (not rng.get("max") or v <= rng["max"])
        cons.append({"item": "length %s-%s %s" % (rng.get("min"), rng.get("max"), rng["unit"]), "measured": v,
                     "result": "PASS" if okl else "FAIL"})
    n_conf = len(human)
    for rf in plan.get("required_files", []):
        low = rf.lower()
        mreq = re.search(r"(?:至少|at least|>=)\s*(\d+)", rf)
        need = int(mreq.group(1)) if mreq else None
        if re.search(r"人工确认|human|confirm", low):
            cons.append({"item": rf, "measured": n_conf, "result": "PASS" if n_conf >= (need or 1) else "FAIL"})
        elif re.search(r"风险|risk", low):
            nr = len(re.findall(r"风险|risk", md_text, re.I))
            cons.append({"item": rf, "measured": nr, "result": "CHECK" if nr else "FAIL"})
        elif re.search(r"映射|map|对应", low):
            cons.append({"item": rf, "result": "PASS" if ev_rows else "FAIL", "file": "evidence_map.csv"})
        elif re.search(r"修改|change|记录|log", low):
            cons.append({"item": rf, "result": "PASS", "file": "change_log.md" + (" + revision_diff.md" if "revision_diff" in files else "")})
        elif re.search(r"图注|caption|图表", low):
            ncap = sum(1 for b in blocks if b["kind"] == "caption")
            cons.append({"item": rf, "measured": ncap, "result": "PASS" if ncap else "FAIL"})
        elif re.search(r"正文|manuscript|docx|md|稿", low):
            cons.append({"item": rf, "result": "PASS" if "manuscript_docx" in files else "FAIL", "file": "manuscript.docx + manuscript.md"})
        else:
            cons.append({"item": rf, "result": "CHECK", "note": "not machine-checkable; see deliverable"})
    sm0 = report.get("summary", {})
    cons.append({"item": "every number traced to its anchored material unit", "measured": "%s/%s" % (
        sm0.get("numbers_verified"), sm0.get("numbers")), "result": "PASS" if sm0.get("numbers") == sm0.get("numbers_verified") else "FAIL"})
    cons.append({"item": "citations only from the material reference list", "result": "FAIL" if any(
        x["code"] in ("E-CITE-ID", "E-DOI") for x in issues) else "PASS"})
    cons.append({"item": "checker errors", "measured": sm0.get("errors"), "result": "PASS" if not sm0.get("errors") else "FAIL"})
    clog["constraint_checklist"] = cons
    C.write_json(os.path.join(C.OUTPUT, "change_log.json"), clog)
    L = ["# Change log and review checklist (case %s)\n" % meta.get("case_id")]
    L.append("## Constraint checklist\n")
    L += ["- %s: **%s**%s" % (c["item"], c["result"], (" (measured %s)" % c["measured"]) if "measured" in c else "") for c in cons]
    L.append("")
    for key, title_ in (("actions", "Actions"), ("decisions", "Decisions"), ("conflicts", "Conflicts in the material"),
                        ("material_gaps", "Material gaps"), ("human_confirmation", "Human confirmation needed"),
                        ("unresolved", "Unresolved"), ("automated_consistency_notes", "Automated consistency notes (for the editor)"),
                        ("references_not_cited", "Material references not cited")):
        L.append("## %s\n" % title_)
        L += ["- [ ] %s" % x if key in ("human_confirmation", "unresolved") else "- %s" % x for x in clog[key]] or ["- none"]
        L.append("")
    C.write_text(os.path.join(C.OUTPUT, "change_log.md"), "\n".join(L))
    files.update({"change_log_md": "change_log.md", "change_log_json": "change_log.json"})
    # the full checker report stays in work/ (it can exceed 100 KB); output/ gets a compact summary only
    C.write_json(os.path.join(C.OUTPUT, "check_summary.json"), {
        "summary": report.get("summary", {}),
        "errors": [{k: x[k] for k in ("code", "span", "section", "msg")} for x in issues if x["sev"] == "E"][:40]})
    files["check_summary"] = "check_summary.json"
    for stale in ("check_report.json",):
        if os.path.exists(os.path.join(C.OUTPUT, stale)):
            os.remove(os.path.join(C.OUTPUT, stale))

    sections = []
    for b in blocks:
        if b["kind"] == "heading" and b["level"] <= 2:
            body = "\n".join(x["text"] for x in blocks if x["kind"] in ("para", "caption") and x["section"] == b["text"])
            body = D.strip_markup(body, lang=lang)
            sections.append({"title": b["text"], "cjk_chars": C.cjk_count(body), "words": C.word_count(body)})
    sm = report.get("summary", {})
    summary = ("%s manuscript draft, %d sections, %d claim spans (%d anchored), %d numbers (%d verified), %d citations "
               "to %d material references; checker errors=%d warnings=%d." % (
                   "Chinese" if zh else ("bilingual" if "+" in lang else "English"), len(sections), sm.get("spans", 0),
                   sm.get("anchored_spans", 0), sm.get("numbers", 0), sm.get("numbers_verified", 0), sm.get("citations", 0),
                   len(order), sm.get("errors", 0), sm.get("warnings", 0)))
    C.write_json(os.path.join(C.WORK, "build_meta.json"), {
        "manuscript_md": True, "files": files, "failed_stages": failed, "language": lang, "sections": sections,
        "summary": summary, "number_status_counts": status_counts})
    meta = {"manuscript_md": True, "files": files, "failed_stages": failed, "language": lang, "sections": sections,
            "summary": summary, "number_status_counts": status_counts}
    r = finalize.write_result(stage="final")  # result.json exists before the slow preview render
    if os.environ.get("W01_NO_PREVIEW") != "1":
        pdf, how, log = (None, None, [])
        if "manuscript_docx" in files:
            pdf, how, log = render_pdf(os.path.join(C.OUTPUT, "manuscript.docx"), os.path.join(C.OUTPUT, "manuscript.md"), C.OUTPUT, lang)
        if pdf:
            files["manuscript_pdf"] = "manuscript.pdf (%s)" % how
            pngs = render_png(pdf, C.OUTPUT)
            if pngs:
                files["preview_png"] = [os.path.relpath(p, C.OUTPUT) for p in pngs]
            else:
                failed.append("png preview")
        else:
            failed.append("pdf preview (%s)" % "; ".join(log)[-300:])
        C.write_json(os.path.join(C.WORK, "build_meta.json"), meta)
        r = finalize.write_result(stage="final")
    print("build: %s" % summary)
    try:
        import time as _t
        el = _t.time() - float(C.read_text(os.path.join(C.WORK, "start_time.txt")).strip())
    except Exception:  # noqa: BLE001
        el = 0
    hist_n = len([l for l in C.read_text(os.path.join(C.WORK, "check_history.jsonl")).splitlines() if l.strip()])
    n_err = report.get("summary", {}).get("errors", 0)
    len_bad = any(c["item"].startswith("length") and c["result"] == "FAIL" for c in cons)
    if el > 480 or hist_n >= 3:
        verdict = "FINAL: stop now. Deliverables and result.json are written; reply with a 2-3 line final message."
    elif hist_n >= 2:
        verdict = ("FINAL: this was the fix round. Stop now and reply with a 2-3 line final message%s." % (
            " (remaining errors are listed as unresolved in the change log)" if n_err or len_bad else ""))
    elif n_err or len_bad:
        verdict = ("ONE fix round: fix ALL listed errors%s in ONE response (one python edit script or whole-file "
                   "rewrites), run build.py once more, then stop. If an error is wrong (the value IS in that unit), add a "
                   "'CONFLICT: checker says ... but ...' line to notes.md instead; never read the scripts." % (
                       " and the length" if len_bad else ""))
    else:
        verdict = "DONE: no errors, length OK. Stop now and reply with a 2-3 line final message."
    print("files: %s" % ", ".join(sorted(files)))
    if failed:
        print("FAILED STAGES: %s" % failed)
    print("constraints: " + "; ".join("%s=%s" % (c["item"][:40], c["result"]) for c in cons))
    print("result.json status=%s" % r["status"])
    print("elapsed %d s, build #%d -> %s" % (el, hist_n, verdict))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
