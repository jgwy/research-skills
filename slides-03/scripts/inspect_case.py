#!/usr/bin/env python3
"""Step 1: inspect /input, extract source text with page anchors, profile template/starting deck,
write a contract-complete skeleton result.json.

Usage: python3 inspect_case.py [--case /input/case.json] [--work /app/work] [--out /app/output]
Stdlib first; PyMuPDF / pdftotext / python-pptx are used when present, with fallbacks.
Prints a compact summary (< 4 KB). Full details: /app/work/inspect.json, /app/work/src/*.
"""
import json, os, re, subprocess, sys, zipfile, shutil
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402


def pdf_pages(path):
    """Return list of page texts. PyMuPDF -> pdftotext -> empty."""
    try:
        import fitz  # PyMuPDF
        doc = fitz.open(str(path))
        pages = [p.get_text("text") for p in doc]
        if sum(len(p.strip()) for p in pages) > 200:
            return pages, "pymupdf"
    except Exception:
        pass
    if shutil.which("pdftotext"):
        try:
            out = subprocess.run(["pdftotext", "-layout", str(path), "-"], capture_output=True, text=True, timeout=50).stdout
            pages = out.split("\f")
            if pages and not pages[-1].strip():
                pages = pages[:-1]
            if sum(len(p.strip()) for p in pages) > 200:
                return pages, "pdftotext"
        except Exception:
            pass
    # OCR fallback is slow: only note it
    return [], "none"


def docx_text(path):
    try:
        with zipfile.ZipFile(path) as z:
            xml = z.read("word/document.xml").decode("utf8", "ignore")
        paras = re.findall(r"<w:p[ >].*?</w:p>", xml, flags=re.S)
        return ["\n".join(re.sub(r"<[^>]+>", "", re.sub(r"</w:t>", "", p)) for p in paras)]
    except Exception:
        return []


CAP_RE = re.compile(r"^\s*((?:Fig(?:ure)?|FIG(?:URE)?|Table|TABLE|Supplementary Fig(?:ure)?|Extended Data Fig(?:ure)?|图|表)\s*\.?\s*[S]?\d+[a-zA-Z]?)[\s.:|：]", re.M)
HEAD_RE = re.compile(r"^\s*((?:\d+(?:\.\d+){0,2}\.?|[IVX]+\.|[A-H]\.)\s+[A-Z][^\n]{2,80}|(?:Abstract|ABSTRACT|Introduction|INTRODUCTION|Methods?|METHODS?|Results?|RESULTS?|Discussion|DISCUSSION|Conclusions?|CONCLUSIONS?|References|REFERENCES|Acknowledg\w+|Limitations?|Related Work|Experiments?|EXPERIMENTS?|摘要|引言|方法|结果|讨论|结论)\b[^\n]{0,60})\s*$", re.M)
NUM_RE = re.compile(r"\d+(?:\.\d+)?\s*(?:%|×|x\b|-?fold|meV|eV|K\b|nm|ms|s\b|GB|M\b|B\b)|\b\d+\.\d+\b|\b\d{2,}\b")
LIM_RE = re.compile(r"\b(limitation|limited|however|future work|fail|cannot|not able|drawback|caveat|assum|restrict|only)\b|局限|不足|未来", re.I)


def sentences(text):
    text = re.sub(r"-\n(?=[a-z])", "", text)
    text = re.sub(r"\s*\n\s*", " ", text)
    return [s.strip() for s in C.split_sentences(text) if len(s.strip()) > 25]


def build_digest(sid, pages, title_hint):
    caps, heads, nums, lims = [], [], [], []
    seen = set()
    for i, pg in enumerate(pages, 1):
        for m in CAP_RE.finditer(pg):
            start = m.start(1)
            line = re.sub(r"\s+", " ", pg[start:start + 260]).strip()
            key = re.sub(r"\s+", "", m.group(1)).lower()
            if key in seen:
                continue
            seen.add(key)
            caps.append(f"[{sid} p.{i}] {line}")
        for m in HEAD_RE.finditer(pg):
            h = re.sub(r"\s+", " ", m.group(1)).strip()
            words = re.findall(r"[A-Za-z]{3,}", h)
            lead = re.match(r"(\d+)", h)
            if len(h) < 90 and not re.search(r"\d{4,}|[=<>()\[\]]|[-,]$|^\d+\.\d{2,}", h) and (len(words) >= 2 or not lead) and not (lead and len(lead.group(1)) > 2):
                heads.append(f"[{sid} p.{i}] {h}")
        for s in sentences(pg):
            if len(s) > 400:
                s = s[:400] + "..."
            if re.search(r"University|Institute|Department|arXiv|@|Road\b|Phys\. Rev|et al\.,? \(?\d{4}|Proc\.|doi", s):
                continue
            if NUM_RE.search(s) and re.search(r"[a-zA-Z一-鿿]{4,}", s) and not re.match(r"^\[?\d+\]", s):
                nums.append((i, s))
            if LIM_RE.search(s):
                lims.append((i, s))
    full = "\n".join(pages)
    abstract = ""
    m = re.search(r"(?:Abstract|ABSTRACT|摘要)[\s.:—-]*(.{200,2200}?)(?:\n\s*\n|\n\s*(?:1\.?\s+)?Introduction|\n\s*I\.\s)", full, re.S)
    if m:
        abstract = re.sub(r"\s+", " ", m.group(1)).strip()
    else:
        abstract = re.sub(r"\s+", " ", (pages[0] if pages else "")[:1500]).strip()
    return {"captions": caps, "headings": heads, "numeric": nums, "limits": lims, "abstract": abstract}


def write_digest(work, sid, meta, dg, npages):
    d = work / "src"
    p1 = d / f"{sid}.digest1.md"
    lines = [f"# {sid} digest part 1 (structure) — {meta.get('title') or meta.get('path')} — {npages} pages",
             "Locate with: grep -n 'PATTERN' " + str(d / f"{sid}.pages.txt") + "  (page markers '=== [S1] page N ===')",
             "", "## Abstract (verbatim, whitespace-normalised)", dg["abstract"][:2200], "", "## Headings"]
    lines += dg["headings"][:60]
    lines += ["", "## Figure/Table captions (first 260 chars)"] + dg["captions"][:40]
    txt = "\n".join(lines)
    p1.write_text(txt[:7400])
    p2 = d / f"{sid}.digest2.md"
    # numeric sentences: prefer results-like pages (middle/late), cap size
    out = [f"# {sid} digest part 2 (sentences with numbers, then limitation/hedge sentences)", "## Numeric"]
    size = 0
    for i, s in dg["numeric"]:
        line = f"[p.{i}] {s}"
        if size + len(line) > 5200:
            break
        out.append(line); size += len(line)
    out.append("## Limitations / hedges")
    size = 0
    for i, s in dg["limits"]:
        line = f"[p.{i}] {s[:300]}"
        if size + len(line) > 1800:
            break
        out.append(line); size += len(line)
    p2.write_text("\n".join(out))
    return str(p1), str(p2)


TAB_RE = re.compile(r"^\s*(?:Table|TABLE|Tab\.|表)\s*[S]?(\d+|[IVXL]+)\b")


def table_dump(sid, pages, work):
    """Raw text of every table: caption + the short/numeric lines next to it (both directions), per page.
    Lets the agent copy complete rows into a native table without reading whole pages."""
    out, size = [f"# {sid} tables (raw extracted text; cells are separated by line breaks, rows usually by the row label)"], 0
    seen = set()
    for i, pg in enumerate(pages, 1):
        lines = pg.split("\n")
        for k, ln in enumerate(lines):
            m = TAB_RE.match(ln)
            if not m or m.group(1) in seen:
                continue
            # skip in-text references like "Table 2 shows" (caption lines have ':' or '.' right after the number)
            if not re.match(r"^\s*(?:Table|TABLE|Tab\.|表)\s*[S]?(\d+|[IVXL]+)\s*[:.|：]", ln):
                continue
            seen.add(m.group(1))
            cap = [ln.strip()]
            j = k + 1
            while j < len(lines) and len(lines[j].strip()) > 60 and len(cap) < 4:
                cap.append(lines[j].strip()); j += 1
            body = []
            while j < len(lines) and len(body) < 120:
                t = lines[j].strip()
                if len(t) > 75 and sum(c.isalpha() for c in t) > 0.7 * len(t) and len(body) > 3:
                    break
                if t:
                    body.append(t)
                j += 1
            if len(body) < 4:  # caption below the table: take lines above
                body, j = [], k - 1
                while j >= 0 and len(body) < 120:
                    t = lines[j].strip()
                    if len(t) > 75 and sum(c.isalpha() for c in t) > 0.7 * len(t) and len(body) > 3:
                        break
                    if t:
                        body.insert(0, t)
                    j -= 1
            block = f"\n## [{sid} p.{i}] " + " ".join(cap)[:300] + "\n" + " | ".join(body)
            if size + len(block) > 7000:
                out.append("\n(more tables: grep -n 'Table' the pages file)")
                break
            out.append(block); size += len(block)
    path = work / "src" / f"{sid}.tables.md"
    path.write_text("\n".join(out), encoding="utf8")
    return str(path), len(seen)


def coverage_digest(sid, pages, dg, work):
    """One line per figure/table (page + caption gist) and per section heading (page + first sentence after it).
    Every item must end up on a slide or in plan.omitted with a reason (check_plan.py lists the unused ones)."""
    out = [f"# {sid} coverage list: put each item on a slide or in plan.omitted with a reason", "## Figures and tables"]
    for c in dg["captions"]:
        out.append("- " + c[:200])
    out.append("## Sections (first sentence)")
    full = [(i, pg) for i, pg in enumerate(pages, 1)]
    for h in dg["headings"][:40]:
        m = re.match(r"\[[^\]]+ p\.(\d+)\] (.*)", h)
        if not m:
            continue
        pno, head = int(m.group(1)), m.group(2)
        pg = pages[pno - 1] if 0 < pno <= len(pages) else ""
        k = pg.find(head[:20])
        after = re.sub(r"\s+", " ", pg[k + len(head): k + len(head) + 400]) if k >= 0 else ""
        first = (re.split(r"(?<=[.!?])\s", after.strip(), maxsplit=1) or [""])[0][:180]
        out.append(f"- [p.{pno}] {head} :: {first}")
    path = work / "src" / f"{sid}.coverage.md"
    path.write_text("\n".join(out)[:7000], encoding="utf8")
    return str(path)


def profile_pptx(path):
    info = {"path": str(path)}
    try:
        from pptx import Presentation
        from pptx.util import Emu
        prs = Presentation(str(path))
        info["slide_size_in"] = [round(prs.slide_width / 914400, 2), round(prs.slide_height / 914400, 2)]
        lays = []
        for mi, m in enumerate(prs.slide_masters):
            for li, l in enumerate(m.slide_layouts):
                phs = []
                for ph in l.placeholders:
                    pf = ph.placeholder_format
                    phs.append({"idx": pf.idx, "type": str(pf.type).split(".")[-1].split(" ")[0], "name": ph.name,
                                "box_in": [round(ph.left / 914400, 2), round(ph.top / 914400, 2), round(ph.width / 914400, 2), round(ph.height / 914400, 2)] if ph.width else None})
                lays.append({"master": mi, "index": li, "name": l.name, "placeholders": phs})
        info["layouts"] = lays
        slides = []
        for si, s in enumerate(prs.slides, 1):
            texts = []
            for sh in s.shapes:
                if sh.has_text_frame and sh.text_frame.text.strip():
                    texts.append(sh.text_frame.text.strip()[:300])
            notes = ""
            if s.has_notes_slide:
                notes = s.notes_slide.notes_text_frame.text[:300] if s.notes_slide.notes_text_frame is not None else ""
            pics = sum(1 for sh in s.shapes if sh.shape_type == 13)
            slides.append({"no": si, "layout": s.slide_layout.name, "texts": texts, "notes": notes, "pictures": pics})
        info["slides"] = slides
        info["engine"] = "python-pptx"
    except Exception as e:
        info["engine"] = "zip-xml"
        info["python_pptx_error"] = repr(e)[:200]
        try:
            with zipfile.ZipFile(path) as z:
                names = z.namelist()
                info["layouts"] = [{"name": (re.search(r'<p:cSld name="([^"]*)"', z.read(n).decode("utf8", "ignore")) or [None, n])[1], "part": n}
                                   for n in sorted(names) if re.match(r"ppt/slideLayouts/slideLayout\d+\.xml$", n)]
                sl = sorted([n for n in names if re.match(r"ppt/slides/slide\d+\.xml$", n)], key=lambda x: int(re.findall(r"\d+", x)[-1]))
                info["slides"] = [{"no": i + 1, "texts": [t for t in re.findall(r"<a:t>([^<]*)</a:t>", z.read(n).decode("utf8", "ignore")) if t.strip()][:12]} for i, n in enumerate(sl)]
        except Exception as e2:
            info["error"] = repr(e2)[:200]
    # theme fonts / colours (stdlib, works without python-pptx)
    try:
        with zipfile.ZipFile(path) as z:
            th = [n for n in z.namelist() if re.match(r"ppt/theme/theme\d+\.xml$", n)]
            if th:
                x = z.read(sorted(th)[0]).decode("utf8", "ignore")
                maj = re.search(r"<a:majorFont>.*?<a:latin typeface=\"([^\"]*)\".*?<a:ea typeface=\"([^\"]*)\"", x, re.S)
                mnr = re.search(r"<a:minorFont>.*?<a:latin typeface=\"([^\"]*)\".*?<a:ea typeface=\"([^\"]*)\"", x, re.S)
                info["theme_fonts"] = {"major_latin": maj.group(1) if maj else None, "major_ea": maj.group(2) if maj else None,
                                       "minor_latin": mnr.group(1) if mnr else None, "minor_ea": mnr.group(2) if mnr else None}
                info["theme_colors"] = dict(re.findall(r"<a:(dk1|lt1|dk2|lt2|accent\d)>\s*<a:(?:srgbClr val|sysClr val=\"\w+\" lastClr)=\"([0-9A-Fa-f]{6})\"", x))
            ms = [n for n in z.namelist() if re.match(r"ppt/slideMasters/slideMaster\d+\.xml$", n)]
            if ms:
                x = z.read(sorted(ms)[0]).decode("utf8", "ignore")
                info["master_fonts"] = sorted(set(re.findall(r'typeface="([^"+][^"]*)"', x)))[:10]
                sps = [b for b in re.findall(r"<p:sp>.*?</p:sp>", x, re.S) if "<p:ph" not in b]
                info["master_text"] = [t for b in sps for t in re.findall(r"<a:t>([^<]*)</a:t>", b) if t.strip()][:8]
    except Exception:
        pass
    return info


def main():
    args = C.parse_args()
    work, out = Path(args.work), Path(args.out)
    (work / "src").mkdir(parents=True, exist_ok=True)
    import time
    if not (work / ".t0").exists():
        (work / ".t0").write_text(str(time.time()))
    out.mkdir(parents=True, exist_ok=True)
    case_path = Path(args.case)
    inp = case_path.parent
    try:
        case = json.loads(case_path.read_text(encoding="utf8"))
    except Exception as e:
        case = {"case_id": "UNKNOWN", "_error": f"cannot read {case_path}: {e}"}
    files = []
    for root, dirs, fs in os.walk(inp):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for f in fs:
            p = Path(root) / f
            try:
                files.append({"path": str(p), "size": p.stat().st_size})
            except Exception:
                pass
    files.sort(key=lambda x: x["path"])
    jsons = {}
    for f in files:
        p = Path(f["path"])
        if p.suffix.lower() == ".json" and p != case_path and f["size"] < 400000:
            try:
                jsons[str(p)] = json.loads(p.read_text(encoding="utf8"))
            except Exception as e:
                jsons[str(p)] = {"_error": repr(e)[:200]}
    # sources
    srcs, sid_n = [], 0
    meta_by_path = {}
    for obj in jsons.values():
        for it in C.walk_dicts(obj):
            pth = it.get("path") or it.get("file") or it.get("filename")
            if isinstance(pth, str):
                meta_by_path[os.path.basename(pth)] = it
    templates, decks, images = [], [], []
    for f in files:
        p = Path(f["path"]); ext = p.suffix.lower()
        if ext in (".pdf", ".docx", ".md", ".txt", ".tex", ".html") and p.name != "task.md":
            sid_n += 1
            meta = meta_by_path.get(p.name, {})
            sid = str(meta.get("source_id") or meta.get("id") or f"S{sid_n}")
            sid = re.sub(r"[^A-Za-z0-9_-]", "_", sid)[:20]
            if ext == ".pdf":
                pages, eng = pdf_pages(p)
            elif ext == ".docx":
                pages, eng = docx_text(p), "docx-xml"
            else:
                t = p.read_text(encoding="utf8", errors="ignore")
                pages, eng = [t[i:i + 4000] for i in range(0, len(t), 4000)] or [""], "text"
            pages = [re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", " ", pg) for pg in pages]  # keep grep text-mode
            pt = work / "src" / f"{sid}.pages.txt"
            pt.write_text("".join(f"\n=== [{sid}] page {i} ===\n{pg}" for i, pg in enumerate(pages, 1)), encoding="utf8")
            dg = build_digest(sid, pages, meta.get("title"))
            d1, d2 = write_digest(work, sid, {"title": meta.get("title"), "path": str(p)}, dg, len(pages))
            tpath, ntab = table_dump(sid, pages, work)
            cpath = coverage_digest(sid, pages, dg, work)
            d1 = d1 + ", " + cpath
            if ntab:
                d2 = d2 + ", " + tpath
            srcs.append({"source_id": sid, "path": str(p), "title": meta.get("title"), "pages": len(pages), "chars": sum(len(x) for x in pages),
                         "extract": eng, "pages_txt": str(pt), "digest": [d1, d2], "n_captions": len(dg["captions"]),
                         "captions": [c.split("] ", 1)[1][:60] for c in dg["captions"]][:40],
                         "warning": None if pages else "no extractable text (scanned PDF?): try OCR (tesseract) on a few pages, mark uncertainty"})
        elif ext in (".pptx", ".potx"):
            prof = profile_pptx(p)
            (templates if re.search(r"templ|master|potx", p.name, re.I) else decks).append(prof)
        elif ext in (".png", ".jpg", ".jpeg", ".svg", ".tif", ".tiff", ".gif", ".emf", ".eps"):
            images.append(f["path"])
    # JSON files that carry the material itself (long text fields) become text sources too
    for jp, obj in jsons.items():
        flat = []

        def walk(o, path=""):
            if isinstance(o, dict):
                for k, v in o.items():
                    walk(v, f"{path}.{k}" if path else k)
            elif isinstance(o, list):
                for i, v in enumerate(o):
                    walk(v, f"{path}[{i}]")
            elif isinstance(o, str) and len(o) > 200:
                flat.append(f"[{path}]\n{o}")
        walk(obj)
        if sum(len(x) for x in flat) > 3000:
            sid_n += 1
            sid = f"J{sid_n}"
            text = "\n\n".join(flat)
            pages = [text[i:i + 4000] for i in range(0, len(text), 4000)]
            pt = work / "src" / f"{sid}.pages.txt"
            pt.write_text("".join(f"\n=== [{sid}] page {i} ===\n{pg}" for i, pg in enumerate(pages, 1)), encoding="utf8")
            dg = build_digest(sid, pages, None)
            d1, d2 = write_digest(work, sid, {"path": jp}, dg, len(pages))
            srcs.append({"source_id": sid, "path": jp, "title": "text fields of " + os.path.basename(jp), "pages": len(pages),
                         "chars": len(text), "extract": "json-text (page = 4000-char chunk; cite the JSON field path)", "pages_txt": str(pt),
                         "digest": [d1, d2], "n_captions": len(dg["captions"]), "captions": [], "warning": None})

    insp = {"case_path": str(case_path), "case_id": case.get("case_id"), "contract": C.contract_keys(case),
            "files": files, "jsons": {k: v for k, v in jsons.items()}, "sources": srcs, "templates": templates,
            "starting_decks": decks, "images": images, "tools": C.probe_tools()}
    (work / "inspect.json").write_text(json.dumps(insp, ensure_ascii=False, indent=1), encoding="utf8")
    # skeleton result.json (contract-complete, status partial)
    C.write_skeleton(case, out, insp)
    # summary
    print("CASE", case.get("case_id"), "| contract:", ", ".join(insp["contract"]))
    ti = case.get("task_instruction") or case.get("instruction") or ""
    print("INSTRUCTION:", (ti if isinstance(ti, str) else json.dumps(ti, ensure_ascii=False))[:1200])
    other = {k: v for k, v in case.items() if k not in ("case_id", "task_instruction", "output_contract")}
    if other:
        print("CASE OTHER FIELDS:", json.dumps(other, ensure_ascii=False)[:900])
    print("FILES:", "; ".join(f"{x['path']} ({x['size']}B)" for x in files)[:700])
    for k, v in jsons.items():
        print(f"JSON {k}:", json.dumps(v, ensure_ascii=False)[:1100])
    for s in srcs:
        print(f"SOURCE {s['source_id']}: {s['path']} pages={s['pages']} chars={s['chars']} via {s['extract']} captions={s['n_captions']}"
              + (f" WARNING {s['warning']}" if s['warning'] else ""))
        print("   read:", ", ".join(s["digest"]), "| full text:", s["pages_txt"])
    for t in templates + decks:
        kind = "TEMPLATE" if t in templates else "STARTING/OTHER DECK"
        lay = ", ".join(f"{l.get('index', '?')}:{l.get('name')}" for l in t.get("layouts", []))[:500]
        print(f"{kind} {t['path']} size_in={t.get('slide_size_in')} fonts={t.get('theme_fonts')} slides={len(t.get('slides', []))}")
        print("   layouts:", lay)
        for s in t.get("slides", [])[:14]:
            print(f"   slide {s['no']}: {' | '.join(s.get('texts', []))[:150]}")
    if images:
        print("IMAGES:", ", ".join(images)[:400])
    print("TOOLS:", json.dumps(insp["tools"]))
    print(f"WROTE {work}/inspect.json and skeleton {out}/result.json (status=partial). Next: read the digests, then write {work}/plan.json")


if __name__ == "__main__":
    main()
