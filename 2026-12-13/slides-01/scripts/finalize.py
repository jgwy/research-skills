#!/usr/bin/env python3
"""Step 5: write the run record and /app/output/result.json with every output_contract key filled.

Usage: finalize.py [--case /input/case.json] [--plan /app/work/plan.json] [--status completed|partial|failed]
Reads plan.json, build_log.json, check_report.json, case_summary.json, template_inventory.json and writes:
  /app/output/evidence_map.json + evidence_map.csv   per slide: claim, sources, figures (label, page, crop), numbers
                                                     with paper-verified flag, notes length
  /app/output/outline.md                             storyline + slide table (role, claim, sources, minutes)
  /app/output/speaker_notes.md                       notes per slide (also inside the PPTX notes pages)
  /app/output/render_record.json                     files + sha256, template, layouts, fonts, tool versions,
                                                     check summary, commands to reproduce
  /app/output/change_log.md                          build history + plan["changes"]
  /app/output/figures/, plan.json, check_report.json   copies of the figures used, the plan and the checker report
                                     (recorded paths point at these copies, not at /app/work)
  /app/output/result.json            case_id, status, each contract key mapped to the matching record; the slide list
                                     carries bullets and full notes read back from the saved PPTX, the evidence map one
                                     verbatim paper sentence per slide statement where a close one is on a cited page
Status defaults to "completed" when the PPTX and PDF exist and the checker has no FAIL, else "partial".
"""
import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
WORK = os.environ.get("SLIDE_WORK", "/app/work")
OUT = os.environ.get("SLIDE_OUT", "/app/output")


def arg(name, default=None):
    a = sys.argv
    return a[a.index(name) + 1] if name in a and a.index(name) + 1 < len(a) else default


def load(p, default):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def sha(p):
    try:
        return hashlib.sha256(open(p, "rb").read()).hexdigest()[:16]
    except Exception:  # noqa: BLE001
        return None


def ver(cmd):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        return (r.stdout or r.stderr).strip().splitlines()[0][:80]
    except Exception:  # noqa: BLE001
        return None


def contract_keys(case):
    from fitlib import contract_names
    return contract_names(case.get("output_contract"))


def read_back(pptx):
    """Text of the saved deck per slide (bullets with level, table cells, subtitle, notes), via the stdlib reader."""
    try:
        from deckread import load_deck
        deck = load_deck(pptx)
    except Exception:  # noqa: BLE001
        return {}
    out = {}
    for n, s in enumerate(deck["slides"], 1):
        bullets, cells, captions = [], [], []
        for sh in s["shapes"]:
            if sh["kind"] == "table":
                cells.append([p[0] for p in sh["paras"]])
            elif sh["kind"] == "sp" and sh["ph_type"] not in ("title", "ctrTitle", "ftr", "sldNum", "dt"):
                lines = [(p[0].strip(), p[1]) for p in sh["paras"] if p[0].strip()]
                if sh["name"].startswith("Caption"):
                    captions += [t for t, _ in lines]
                elif not sh["name"].startswith("Source line"):
                    bullets += [{"text": t, "level": lv} if lv else t for t, lv in lines]
        out[n] = {"title": s["title"], "bullets": bullets, "captions": captions, "table_cells": cells, "notes": s["notes"],
                  "pictures": sum(1 for sh in s["shapes"] if sh["kind"] == "pic")}
    return out


STOP = set("with from that this than then these those their there which while where when what have been were are "
           "also only more most less both each over into using used uses such same other between across under after "
           "before about very does not and the for its can may".split())


def toks(t):
    t = t.replace("\ufb01", "fi").replace("\ufb02", "fl").replace("\ufb00", "ff").replace("\ufb03", "ffi")
    words = {w.lower()[:7] for w in re.findall(r"[A-Za-z][A-Za-z-]{2,}", t) if w.lower() not in STOP}
    nums = {x.replace(",", "") for x in re.findall(r"(?<![\w.])\d+(?:[.,]\d+)*", t)}
    return words, {x for x in nums if len(x.replace(".", "")) >= 2}


def full_numbers(t):
    """Every number of a text with its minus sign, thousands separators removed."""
    out = set()
    for m in re.finditer(r"(?<![\w.])([-\u2212]?)(\d+(?:[.,]\d+)*)", t):
        before = t[m.start() - 1] if m.start() else " "
        out.add(("-" if m.group(1) and before in " (=,[" else "") + m.group(2).replace(",", ""))
    return out


def quote_index():
    """{page: [sentence]} from the extracted paper text (captions included: they are part of the page text)."""
    try:
        from paper_digest import HEAD_PREFIX, sentences
        txt = open(os.path.join(WORK, "paper", "pages.txt"), encoding="utf-8").read()
        pages = {int(m.group(1)): m.group(2).strip().split("\n") for m in
                 re.finditer(r"^=== p(\d+) ===$(.*?)(?=^=== p\d+ ===$|\Z)", txt, re.M | re.S)}
        key = lambda ln: re.sub(r"\W|\d", "", ln)  # noqa: E731
        tops = [key(ln) for ls in pages.values() for ln in ls[:2]]
        idx = {}
        for p, ls in pages.items():  # running headers (same first lines on 3+ pages), headings, axis labels are cut off
            body = [ln for k, ln in enumerate(ls) if k > 1 or tops.count(key(ln)) < 3]
            qs = [HEAD_PREFIX.sub("", q) for _, q in sentences(["\n".join(body)])]
            qs = [re.sub(r"^[^a-z]{0,20}(?:\S+\s+){0,60}?(?=(?:Figure|Fig\.|FIG\.|Table|TABLE)\s*[\dIVX]+(?:\.\d+)?[:.]\s)", "", q)
                  if re.match(r"(?:\S+\s+){0,3}[-−\d.]+\s+[-−\d.]+\s", q) else q for q in qs]
            idx[p] = [q for q in qs if not re.search(r"[\x00-\x08\x0b-\x1f]", q)]
    except Exception:  # noqa: BLE001
        return {}
    return idx


def best_quote(text, pages, idx):
    """Closest sentence on the cited pages by shared words and numbers; None below the floor (never a guess)."""
    w, nums = toks(text)
    if not (w or nums):
        return None
    best = None
    for p in pages:
        for q in idx.get(p, []):
            qw, qn = toks(q)
            sw, sn = w & qw, nums & qn
            score = (len(sw) + 2.0 * len(sn)) / (len(w) + 2.0 * len(nums))
            key = (score, len(sn), -len(q))
            if best is None or key > best[0]:
                best = (key, p, q, sw, sn)
    if not best:
        return None
    (score, _, _), p, q, sw, sn = best
    if (len(sw) >= 3 and score >= 0.5) or (sn and len(sw) >= 2 and score >= 0.35) or (len(sn) >= 2 and score >= 0.35):
        rec = {"page": p, "quote": q, "overlap": round(score, 2), "shared_numbers": sorted(sn)}
        missing = full_numbers(text) - full_numbers(q)
        if missing:
            rec["numbers_not_in_quote"] = sorted(missing)
        return rec
    return None


def flat(t):
    """Comparison form: no spaces, ligatures, quotation marks or hyphens inside a word; signs, decimal points and
    other punctuation are kept, so a changed number does not match."""
    for a, b in (("\ufb00", "ff"), ("\ufb01", "fi"), ("\ufb02", "fl"), ("\ufb03", "ffi"), ("\ufb04", "ffl")):
        t = t.replace(a, b)
    for d in "\u2010\u2011\u2012\u2013\u2212":
        t = t.replace(d, "-")
    t = re.sub(r"(^|[\s(=,\[])-(?=\s?\.?\d)", "\\1\u00ac", t)  # a minus sign stays distinct from a hyphen
    t = re.sub(r"\s+", "", t)
    return re.sub(r"(?<=[A-Za-z])-(?=[A-Za-z])|[\"'\u201c\u201d\u2018\u2019]", "", t).lower()


def found_in(f, page):
    """f occurs in the page text and is not cut out of a longer number or a signed one."""
    for m in re.finditer(re.escape(f), page):
        a, b = page[:m.start()], page[m.end():]
        if f[:1].isdigit() and re.search(r"(\d[.,]?|[.\u00ac\u00b1])$", a):
            continue
        if f[-1:].isdigit() and re.match(r"[.,]?\d", b):
            continue
        return True
    return False


def plan_quotes(spec):
    """Quotes the plan gives for a slide ({"page", "quote"}), each looked up in the extracted paper text."""
    out, raw = [], spec.get("quotes") or []
    txt = ""
    try:
        txt = open(os.path.join(WORK, "paper", "pages.txt"), encoding="utf-8").read()
    except Exception:  # noqa: BLE001
        pass
    parts = re.split(r"^=== p(\d+) ===$", txt, flags=re.M)
    pg = {int(parts[k]): flat(parts[k + 1]) for k in range(1, len(parts) - 1, 2)}
    for q in raw if isinstance(raw, list) else [raw]:
        q = q if isinstance(q, dict) else {"quote": str(q)}
        f = flat(str(q.get("quote") or ""))
        hits = [p for p, t in pg.items() if len(f) >= 8 and found_in(f, t)]
        want = re.search(r"\d+", str(q.get("page") or ""))
        want = int(want.group()) if want else None
        rec = {"page": want, "quote": q.get("quote"), "given_in": "plan", "page_given": want}
        if hits and want is None:
            rec.update(page=hits[0], verbatim_in_paper=True, note="no page given; first page where the text occurs")
        elif want in hits:
            rec["verbatim_in_paper"] = True
        elif hits:
            rec.update(verbatim_in_paper=False, note="not on the page given; the same text occurs on p.%s" %
                       ", ".join(str(h) for h in hits[:4]))
        else:
            rec.update(verbatim_in_paper=False, note="not found in the extracted paper text")
        out.append(rec)
    return out


def cited_pages(sources):
    src = sources if isinstance(sources, str) else " ".join(str(x) for x in sources or [])
    return sorted({int(x) for m in re.findall(r"\bpp?(?:age)?s?\.?\s?(\d+(?:\s?[-–,]\s?\d+)*)", src)
                   for x in re.findall(r"\d+", m)})


def copy_in(path, *sub):
    """Copy a work file into the output folder and return the delivered path (original path when missing)."""
    try:
        dst = os.path.join(OUT, *(sub or (os.path.basename(path),)))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(path, dst)
        return dst
    except Exception:  # noqa: BLE001
        return path


def main():
    case = load(arg("--case", "/input/case.json"), {})
    plan = load(arg("--plan", os.path.join(WORK, "plan.json")), {})
    blog = load(os.path.join(WORK, "build_log.json"), {})
    rep = load(os.path.join(WORK, "check_report.json"), {})
    summ = load(os.path.join(WORK, "case_summary.json"), {})
    inv = load(os.path.join(WORK, "template_inventory.json"), {})
    caps = {c["label"]: c for c in load(os.path.join(WORK, "paper", "captions.json"), [])}
    pptx = blog.get("output") or plan.get("output") or os.path.join(OUT, "presentation.pptx")
    rnd = rep.get("render", {}) or {}
    pdf = rnd.get("pdf")
    pngs = rnd.get("pngs", [])
    slides = plan.get("slides", [])
    chk_slides = {s["n"]: s for s in rep.get("slides", [])}
    blog_slides = {s["n"]: s for s in blog.get("slides", [])}
    os.makedirs(OUT, exist_ok=True)

    deck = read_back(pptx)
    idx = quote_index()
    shipped = {}  # work path of a used figure -> delivered copy

    def deliver(path):
        if path and path not in shipped:
            shipped[path] = copy_in(path, "figures", os.path.basename(path)) if os.path.isfile(path) else path
        return shipped.get(path)

    # evidence map
    emap = []
    for i, s in enumerate(slides, 1):
        figs = s.get("figures") or ([s["figure"]] if s.get("figure") else [])
        fig_rec = []
        for f in figs:
            if not f:
                continue
            c = caps.get(f.get("label", ""), {})
            fig_rec.append({"label": f.get("label"), "paper_page": f.get("page") or c.get("page"),
                            "image": deliver(f.get("path")), "how_obtained": "cropped from the paper PDF (%s)" % c.get("crop_kind", "?")
                            if f.get("path") else "not placed", "schematic": bool(f.get("schematic")),
                            "paper_caption": (c.get("caption") or "")[:200]})
        if s.get("chart"):
            ch = s["chart"]
            details = next((v["chart"] for v in blog_slides.get(i, {}).get("visuals", []) if "chart" in v), {})
            fig_rec.append({"label":ch.get("label") or "chart", "paper_page":ch.get("page"),
                            "source":ch.get("source") or s.get("sources"), "editable_chart":details})
        if s.get("table"):
            fig_rec.append({"label": s["table"].get("label") or "table", "rebuilt_as_editable_table": True,
                            "source": s["table"].get("source") or s.get("sources")})
        ck = chk_slides.get(i, {})
        dk = deck.get(i) or {}
        pages, quotes, open_stmts = cited_pages(s.get("sources")), [], []
        if i > 1 and (s.get("role") or "").lower() not in ("title", "cover"):
            stmts = [dk.get("title") or s.get("title") or ""] + [b["text"] if isinstance(b, dict) else b
                                                                 for b in dk.get("bullets", [])]
            for t in stmts:
                q = best_quote(t, pages, idx)
                if q:
                    quotes.append(dict({"statement": t}, **q))
                else:
                    open_stmts.append(t)
            quotes += [dict(q, page_cited_on_slide=q["page"] in pages) for q in plan_quotes(s)]
        emap.append({"slide": i, "title": s.get("title"), "role": s.get("role"), "claim": s.get("claim") or s.get("title"),
                     "sources": s.get("sources") or [], "evidence_quotes": quotes, "statements_without_matched_quote": open_stmts,
                     "figures_tables": fig_rec,
                     "numbers_not_verbatim_in_paper": ck.get("unverified_numbers", []),
                     "derived_numbers": s.get("derived_numbers") or [], "minutes": s.get("minutes"),
                     "notes_words": ck.get("notes_words"), "layout": (blog_slides.get(i) or {}).get("layout")})
    json.dump(emap, open(os.path.join(OUT, "evidence_map.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    with open(os.path.join(OUT, "evidence_map.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["slide", "role", "title", "claim", "sources", "figures_tables", "unverified_numbers", "layout"])
        for e in emap:
            w.writerow([e["slide"], e["role"], e["title"], e["claim"], " | ".join(e["sources"]),
                        " | ".join("%s p%s" % (f.get("label"), f.get("paper_page", "")) for f in e["figures_tables"]),
                        " ".join(e["numbers_not_verbatim_in_paper"]), e["layout"]])
    # outline + notes
    L = ["# Talk outline", "", "Audience: %s | Duration: %s min | Slides: %d | Language: %s" % (
        plan.get("audience", "?"), plan.get("duration_min", "?"), len(slides), plan.get("language", "?")), "",
         "## Storyline (paper's own contribution order)"]
    for st in plan.get("storyline", []):
        L.append("- %s" % st)
    claims = load(os.path.join(WORK, "paper", "claims.json"), [])
    unc = set(rep.get("claims_uncovered", []))
    how = {m["id"]: m for m in rep.get("claim_matches", [])}
    claim_cov = [{"id": c["id"], "kind": "section heading" if c.get("source") == "heading" else "%s sentence" % c.get("source"),
                  "page": c["page"], "text": c["text"][:200], "slide": (how.get(c["id"]) or {}).get("slide"),
                  "matched_by": (how.get(c["id"]) or {}).get("matched_by", "not checked")} for c in claims]
    if claim_cov:
        L += ["", "## Coverage of the paper's main-claim candidates (found and matched by script, see matched_by)"]
        for c in claim_cov:
            L.append("- %s (%s, p.%s) %s [%s]: %s" % (c["id"], c["kind"], c["page"], "slide %s" % c["slide"] if c["slide"]
                                                     else "no slide", c["matched_by"], c["text"][:150]))
    L += ["", "| # | role | claim | sources | min |", "|---|---|---|---|---|"]
    for e in emap:
        L.append("| %d | %s | %s | %s | %s |" % (e["slide"], e["role"] or "", (e["claim"] or "").replace("|", "/"),
                                              "; ".join(e["sources"]).replace("|", "/"), e["minutes"] or ""))
    open(os.path.join(OUT, "outline.md"), "w", encoding="utf-8").write("\n".join(L) + "\n")
    N = ["# Speaker notes", ""]
    for i, s in enumerate(slides, 1):
        dk = deck.get(i) or {}
        N += ["## Slide %d: %s" % (i, dk.get("title") or s.get("title", "")), dk.get("notes") or s.get("notes", "(none)"), ""]
    open(os.path.join(OUT, "speaker_notes.md"), "w", encoding="utf-8").write("\n".join(N))
    # render record
    tmpl = plan.get("template")
    tinv = next((t for t in inv.get("templates", []) if t.get("path") == tmpl), {})
    try:
        import pptx as _p
        pptx_ver = _p.__version__
    except Exception:  # noqa: BLE001
        pptx_ver = None
    so = shutil.which("soffice") or shutil.which("libreoffice")
    record = {
        "editable_source": {"path": pptx, "sha256_16": sha(pptx), "format": "PPTX (Office Open XML), native text, "
                            "placeholders from the template layouts, notes pages"},
        "exports": {"pdf": pdf, "pdf_sha256_16": sha(pdf) if pdf else None, "pdf_pages": rnd.get("pdf_pages"),
                    "png_previews": pngs},
        "template": {"path": tmpl, "sha256_16": sha(tmpl) if tmpl else None, "aspect": tinv.get("aspect"),
                     "theme_fonts": tinv.get("theme_fonts"), "layouts_used": sorted(set(
                         s.get("layout") for s in blog.get("slides", []) if s.get("layout"))),
                     "footer_text": blog.get("footer_text"), "template_slides_removed": not plan.get("keep_existing_slides")},
        "fonts": {"theme": tinv.get("theme_fonts"), "in_pdf": rnd.get("pdf_fonts"),
                  "font_check": inv.get("font_check"),
                  "substitutions": [m for lvl, m in rep.get("checks", {}).get("render", []) if "substituted" in m]},
        "build_engine": blog.get("engine"),
        "tools": {"python-pptx": pptx_ver, "soffice": ver([so, "--version"]) if so else None,
                  "pdftoppm": ver(["pdftoppm", "-v"]) if shutil.which("pdftoppm") else None},
        "checks": {"fails": rep.get("fails", []), "warns": rep.get("warns", [])},
        "plan": os.path.join(OUT, "plan.json"), "check_report": os.path.join(OUT, "check_report.json"),
        "reproduce": ["python3 scripts/inspect_case.py /input/case.json   # paper digest and crops under /app/work/paper",
                      "cp %s /app/work/plan.json" % os.path.join(OUT, "plan.json"),
                      "python3 scripts/build_deck.py /app/work/plan.json",
                      "python3 scripts/check_deck.py --plan /app/work/plan.json --pptx " + pptx,
                      "python3 scripts/finalize.py"],
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    json.dump(record, open(os.path.join(OUT, "render_record.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    # the delivered plan points at the delivered crops, so the deck can be rebuilt from the output folder alone
    pj = json.dumps(plan, ensure_ascii=False, indent=1)
    for a, b in sorted(shipped.items(), key=lambda kv: -len(kv[0])):
        pj = pj.replace(json.dumps(a, ensure_ascii=False), json.dumps(b, ensure_ascii=False))
    open(os.path.join(OUT, "plan.json"), "w", encoding="utf-8").write(pj + "\n")
    if os.path.exists(os.path.join(WORK, "check_report.json")):
        copy_in(os.path.join(WORK, "check_report.json"))
    hist = load(os.path.join(WORK, "build_history.json"), [])
    C = ["# Change log", "", "## Build iterations (from build_deck.py)"]
    for h in hist:
        C.append("- %s: %s slides, %s warnings%s" % (h.get("time"), h.get("slides"), h.get("warnings"),
                                                   (" | " + h["note"]) if h.get("note") else ""))
    C += ["", "## Edits and decisions"]
    for ch in plan.get("changes", []):
        C.append("- %s" % ch)
    open(os.path.join(OUT, "change_log.md"), "w", encoding="utf-8").write("\n".join(C) + "\n")

    fails = rep.get("fails", [])
    status = arg("--status") or ("completed" if os.path.exists(pptx) and pdf and not fails else
                                 "partial" if os.path.exists(pptx) else "failed")
    exceptions = list(plan.get("exceptions", []))
    exceptions += ["checker FAIL (unresolved): %s" % f for f in fails]
    exceptions += [p for p in summ.get("problems", [])]
    if blog.get("engine", "").startswith("stdlib"):
        exceptions.append("python-pptx not installed: deck written by the bundled stdlib OOXML writer (same template "
                          "layouts, notes pages and footer; check the PDF preview)")
    for d in summ.get("digests", []):
        if "caption-band guesses" in d.get("summary", "") or "PyMuPDF" in d.get("summary", ""):
            exceptions.append("PyMuPDF not installed: figure crops are caption-band guesses from poppler; each used "
                              "crop should be checked in the PNG preview")
    uncertainty = list(plan.get("uncertainty", []))
    unv = ["slide %d: %s" % (e["slide"], ", ".join(e["numbers_not_verbatim_in_paper"])) for e in emap
           if e["numbers_not_verbatim_in_paper"]]
    badq = ["slide %d: '%s'" % (e["slide"], str(q["quote"])[:60]) for e in emap for q in e["evidence_quotes"]
            if q.get("verbatim_in_paper") is False]
    if badq:
        uncertainty.append("plan quotes not found verbatim on the page given (see evidence_quotes notes): " + "; ".join(badq))
    if unc:
        uncovered_txt = ["%s (p.%s)" % (c["id"], c["page"]) for c in claim_cov if c["id"] in unc]
        uncertainty.append("main-claim candidates not stated on any slide (see outline.md): " + ", ".join(uncovered_txt))
    if unv:
        uncertainty.append("numbers not found verbatim in the extracted paper text (check manually): " + "; ".join(unv))
    files = {"pptx": pptx, "pdf": pdf, "previews_dir": os.path.join(OUT, "preview"),
             "evidence_map": os.path.join(OUT, "evidence_map.json"), "evidence_map_csv": os.path.join(OUT, "evidence_map.csv"),
             "outline": os.path.join(OUT, "outline.md"), "speaker_notes": os.path.join(OUT, "speaker_notes.md"),
             "render_record": os.path.join(OUT, "render_record.json"), "change_log": os.path.join(OUT, "change_log.md"),
             "plan": os.path.join(OUT, "plan.json"), "check_report": os.path.join(OUT, "check_report.json")}
    if shipped:
        files["figures_dir"] = os.path.join(OUT, "figures")
    structure = []
    for e in emap:
        dk, sp = deck.get(e["slide"]), slides[e["slide"] - 1]
        rec = {"slide": e["slide"], "role": e["role"], "title": (dk or {}).get("title") or e["title"], "claim": e["claim"],
               "layout": e["layout"], "bullets": dk["bullets"] if dk else sp.get("bullets") or [],
               "figures_tables": [f.get("label") for f in e["figures_tables"]], "sources": e["sources"],
               "notes": dk["notes"] if dk else sp.get("notes") or "", "minutes": e["minutes"]}
        if dk and dk["captions"]:
            rec["captions"] = dk["captions"]
        if dk and dk["table_cells"]:
            rec["table_cells"] = dk["table_cells"]
        if rec["claim"] == rec["title"]:
            del rec["claim"]
        structure.append(rec)
    editable = {"path": pptx, "format": "pptx", "slide_count": len(deck) or len(slides), "template": tmpl,
                "slide_text_read_from": "the saved PPTX" if deck else "plan.json (the PPTX could not be read back)",
                "audience": plan.get("audience"), "duration_min": plan.get("duration_min"),
                "storyline": plan.get("storyline", []), "slides": structure, "speaker_notes": files["speaker_notes"]}
    evidence = {"file": files["evidence_map"], "csv": files["evidence_map_csv"],
                "how_quotes_were_found": "verbatim sentence or caption from the extracted text of a page the slide cites, "
                "chosen by shared words and numbers (overlap = share of the statement's words/numbers found in it); it "
                "locates the evidence, it does not judge entailment; numbers_not_in_quote lists the statement's numbers "
                "that the sentence lacks; statements with no close sentence (e.g. "
                "translated or formula-only ones) are listed for checking by hand; quotes marked given_in=plan were chosen "
                "by the author of the plan and looked up in the extracted text of the page given (spacing, case, quotation "
                "marks and in-word hyphens ignored; signs, digits and decimal points must match)",
                "per_slide": [{k: e[k] for k in ("slide", "claim", "sources", "evidence_quotes", "statements_without_matched_quote",
                                                 "figures_tables", "numbers_not_verbatim_in_paper", "derived_numbers")} for e in emap],
                "main_claim_candidates": claim_cov}
    render = {"file": files["render_record"], "pdf": pdf, "png_previews": len(pngs), "pdf_pages": rnd.get("pdf_pages"),
              "template": record["template"], "fonts": record["fonts"], "tools": record["tools"],
              "change_log": files["change_log"], "reproduce": record["reproduce"]}
    checks = {"fails": fails, "warns": rep.get("warns", []), "report": files["check_report"],
              "categories": {k: [x[0] for x in v].count("FAIL") for k, v in rep.get("checks", {}).items()}}
    exc = {"exceptions": exceptions or ["none"], "uncertainty": uncertainty or ["none recorded"]}
    rules = [
        (r"^case_?id$", lambda: case.get("case_id", summ.get("case_id"))),
        (r"status|state", lambda: status),
        (r"editable|presentation|pptx|deck|slides?$|source_file|主结果|演示", lambda: editable),
        (r"evidence|content_map|map|trace|citation|证据|映射", lambda: evidence),
        (r"render|export|pdf|preview|version|record|渲染|导出", lambda: render),
        (r"check|compliance|valid|qa|verif|合规|检查", lambda: checks),
        (r"exception|uncertain|limit|risk|issue|problem|error|异常|不确定", lambda: exc),
        (r"change|log|history|修改", lambda: {"file": files["change_log"], "changes": plan.get("changes", []),
                                              "builds": len(hist)}),
        (r"outline|storyline|structure|plan|大纲|主线", lambda: {"storyline": plan.get("storyline", []), "slides": structure}),
        (r"speaker|presenter|lecture|talk_script|slide_notes|^notes?$|^script$|讲稿|备注", lambda: {"file": files["speaker_notes"], "in_pptx_notes_pages": True}),
        (r"source|material|input", lambda: {"paper": summ.get("papers"), "template": tmpl}),
        (r"file|artifact|deliverable|output", lambda: files),
    ]
    res = load(os.path.join(OUT, "result.json"), {})
    res = {k: v for k, v in res.items() if not (isinstance(v, str) and v.startswith("pending"))}
    res["case_id"] = case.get("case_id", summ.get("case_id", "UNKNOWN"))
    for k in contract_keys(case) or summ.get("contract_keys") or []:
        if k == "case_id":
            continue
        val = None
        for pat, fn in rules:
            if re.search(pat, k, re.I):
                val = fn()
                break
        res[k] = val if val is not None else {"summary": "see files", "files": files}
    res.setdefault("status", status)
    if "status" in res:
        res["status"] = status
    res["deliverables"] = files
    res["exceptions_and_uncertainty"] = exc
    contract = case.get("output_contract") or {}
    if isinstance(contract, dict):
        for k, value in contract.items():
            desc = value.get("value") if isinstance(value, dict) else value
            if not isinstance(desc, str):
                continue
            if desc.lower().endswith(".pptx") and os.path.basename(pptx) == os.path.basename(desc):
                res[k] = os.path.basename(pptx)
            if pdf and desc.lower().endswith(".pdf") and os.path.basename(pdf) == os.path.basename(desc):
                res[k] = os.path.basename(pdf)
            if k == "evidence_map" and re.search(r"array|list", desc, re.I):
                res[k] = emap
    json.dump(res, open(os.path.join(OUT, "result.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    print("result.json written: status=%s, keys=%s; fails=%d warns=%d" % (status, list(res.keys()), len(fails),
                                                                         len(rep.get("warns", []))))


if __name__ == "__main__":
    main()
