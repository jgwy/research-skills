#!/usr/bin/env python3
"""Step 5: export the deck to PDF (LibreOffice headless), render PNG previews, and run technical checks:
page count, every slide title visible in the PDF text, text beyond page edges, notes present, fonts
embedded vs template theme fonts vs installed fonts, master/theme unchanged vs the template, blank pages.
Writes /app/output/presentation.pdf, /app/output/previews/slide-NN.png, /app/work/render_check.json.

Usage: python3 render_check.py [--work /app/work] [--out /app/output] [--pptx presentation.pptx]
If the conversion times out (cold LibreOffice start), just run it again once.
"""
import hashlib, json, os, re, shutil, subprocess, sys, zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402


def soffice_bin():
    for b in ("soffice", "libreoffice"):
        if shutil.which(b):
            return shutil.which(b)
    for p in ("/usr/bin/soffice", "/usr/lib/libreoffice/program/soffice", "/opt/libreoffice/program/soffice",
              "/Applications/LibreOffice.app/Contents/MacOS/soffice"):
        if os.path.exists(p):
            return p
    return None


def convert(pptx, outdir, work):
    sb = soffice_bin()
    if not sb:
        return None, "LibreOffice (soffice) not found: PDF export not possible in this environment"
    prof = Path(work) / "lo_profile"
    prof.mkdir(parents=True, exist_ok=True)
    cmd = [sb, "--headless", "--norestore", f"-env:UserInstallation=file://{prof}", "--convert-to", "pdf", "--outdir", str(outdir), str(pptx)]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=52)
    except subprocess.TimeoutExpired:
        subprocess.run(["pkill", "-u", str(os.getuid()), "-f", "soffice.bin"], capture_output=True)
        return None, "LibreOffice conversion timed out after 52 s (cold start); run render_check.py again"
    pdf = Path(outdir) / (Path(pptx).stem + ".pdf")
    if pdf.exists() and pdf.stat().st_size > 0:
        return pdf, None
    return None, f"conversion failed: {(r.stderr or r.stdout)[-300:]}"


_FC = {}


def font_has(ch):
    """True if some installed font covers the character (fontconfig); unknown -> True."""
    if ch in _FC:
        return _FC[ch]
    ok = True
    if shutil.which("fc-list") and not ("\u4e00" <= ch <= "\u9fff"):
        try:
            out = subprocess.run(["fc-list", f":charset={ord(ch):x}", "family"], capture_output=True, text=True, timeout=5).stdout
            ok = bool(out.strip())
        except Exception:
            ok = True
    _FC[ch] = ok
    return ok


def pdf_info(pdf):
    pages = []
    try:
        import fitz
        doc = fitz.open(str(pdf))
        for pg in doc:
            W, H = pg.rect.width, pg.rect.height
            words = pg.get_text("words")
            out = [w for w in words if w[2] > W + 1 or w[3] > H + 1 or w[0] < -1 or w[1] < -1]
            pages.append({"text": pg.get_text("text"), "offpage_words": len(out), "w": W, "h": H,
                          "offpage_sample": " ".join(w[4] for w in out[:6]), "offpage_where": ("top" if out and out[0][1] < 0 else "bottom/side") if out else None})
        return pages, "pymupdf"
    except Exception:
        pass
    if shutil.which("pdftotext"):
        t = subprocess.run(["pdftotext", "-layout", str(pdf), "-"], capture_output=True, text=True, timeout=40).stdout
        return [{"text": x, "offpage_words": None} for x in t.split("\f") if x.strip() or True][:-1] or [], "pdftotext"
    return [], "none"


def previews(pdf, outdir):
    outdir.mkdir(parents=True, exist_ok=True)
    for f in outdir.glob("slide-*.png"):
        f.unlink()
    made = []
    try:
        import fitz
        doc = fitz.open(str(pdf))
        for i, pg in enumerate(doc, 1):
            pix = pg.get_pixmap(matrix=fitz.Matrix(1.0, 1.0), alpha=False)
            p = outdir / f"slide-{i:02d}.png"
            pix.save(str(p))
            s = pix.samples
            step = max(3, (len(s) // 15000) // 3 * 3)
            ink = sum(1 for k in range(0, len(s), step) if s[k] < 200) / max(1, len(s) // step)
            made.append({"png": str(p), "ink": round(ink, 4)})
        return made, None
    except Exception:
        pass
    if shutil.which("pdftoppm"):
        subprocess.run(["pdftoppm", "-r", "50", "-png", str(pdf), str(outdir / "slide")], timeout=50)
        fs = sorted(outdir.glob("slide-*.png"))
        return [{"png": str(f), "ink": None} for f in fs], None
    return [], "no renderer for PNG previews (PyMuPDF/pdftoppm missing)"


def contact_sheet(prevs, path):
    try:
        from PIL import Image
        ims = [Image.open(p["png"]) for p in prevs]
        if not ims:
            return None
        tw = 320
        th = int(ims[0].height * tw / ims[0].width)
        cols = 4
        rows = -(-len(ims) // cols)
        sheet = Image.new("RGB", (cols * (tw + 8) + 8, rows * (th + 8) + 8), "white")
        for k, im in enumerate(ims):
            t = im.convert("RGB").resize((tw, th))
            sheet.paste(t, (8 + (k % cols) * (tw + 8), 8 + (k // cols) * (th + 8)))
        sheet.save(path)
        return str(path)
    except Exception:
        return None


def zip_hash(path, pattern):
    try:
        with zipfile.ZipFile(path) as z:
            names = sorted(n for n in z.namelist() if re.match(pattern, n))
            h = hashlib.sha256()
            for n in names:
                h.update(z.read(n))
            return h.hexdigest()[:16], len(names)
    except Exception:
        return None, 0


def same_parts(tpl, deck, pattern):
    try:
        with zipfile.ZipFile(tpl) as A, zipfile.ZipFile(deck) as B:
            names = [n for n in A.namelist() if re.match(pattern, n)]
            bn = set(B.namelist())
            diff = [n for n in names if n not in bn or A.read(n) != B.read(n)]
            return {"n": len(names), "identical": bool(names) and not diff, "diff": diff}
    except Exception as e:
        return {"n": 0, "identical": None, "diff": [repr(e)[:80]]}


def fonts_report(pdf, insp):
    rep = {"pdf_fonts": [], "theme_fonts": None, "installed": {}}
    if shutil.which("pdffonts"):
        t = subprocess.run(["pdffonts", str(pdf)], capture_output=True, text=True, timeout=30).stdout
        for line in t.splitlines()[2:]:
            parts = line.split()
            if parts:
                rep["pdf_fonts"].append(re.sub(r"^[A-Z]{6}\+", "", parts[0]))
        rep["pdf_fonts"] = sorted(set(rep["pdf_fonts"]))
    tpl = (insp.get("templates") or insp.get("starting_decks") or [{}])[0]
    tf = tpl.get("theme_fonts") or {}
    rep["theme_fonts"] = tf
    fams = ""
    if shutil.which("fc-list"):
        fams = subprocess.run(["fc-list", ":", "family"], capture_output=True, text=True, timeout=30).stdout.lower()
    for k, v in tf.items():
        if v:
            rep["installed"][v] = (v.lower() in fams) if fams else None
    missing = [f for f, ok in rep["installed"].items() if ok is False]
    rep["substituted"] = missing
    return rep


def main():
    args = C.parse_args([("--pptx", {"default": "presentation.pptx"})])
    work, out = Path(args.work), Path(args.out)
    insp = C.load_json(work / "inspect.json", {})
    plan = C.load_json(work / "plan.json", {}) or {}
    pptx = out / args.pptx
    rep = {"pptx": str(pptx), "checks": [], "exceptions": []}

    def chk(name, ok, detail):
        rep["checks"].append({"check": name, "result": "pass" if ok is True else ("fail" if ok is False else "not_checked"), "detail": detail})

    if not pptx.exists():
        print("ERROR: no deck; run build_deck.py first")
        sys.exit(1)
    # pptx structure
    n_slides, notes_n, titles = 0, 0, []
    try:
        from pptx import Presentation
        prs = Presentation(str(pptx))
        n_slides = len(prs.slides)
        for s in prs.slides:
            if s.has_notes_slide and s.notes_slide.notes_text_frame is not None and s.notes_slide.notes_text_frame.text.strip():
                notes_n += 1
            titles.append(s.shapes.title.text if s.shapes.title is not None else "")
    except Exception as e:
        with zipfile.ZipFile(pptx) as z:
            n_slides = len([n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)])
            notes_n = len([n for n in z.namelist() if re.match(r"ppt/notesSlides/notesSlide\d+\.xml$", n)])
        rep["exceptions"].append({"type": "python-pptx unavailable for reading", "detail": repr(e)[:120]})
    req = (plan.get("meta") or {}).get("slide_count_required")
    chk("slide_count", (n_slides == int(req)) if req else None, f"{n_slides} slides; required {req}")
    chk("speaker_notes", notes_n == n_slides, f"{notes_n}/{n_slides} slides have notes")
    # template inheritance
    tpl = (insp.get("templates") or insp.get("starting_decks") or [None])[0]
    if tpl:
        a, b, la, lb = same_parts(tpl["path"], pptx, r"ppt/(slideMasters/slideMaster\d+|theme/theme\d+)\.xml$"), None, None, None
        same = a["identical"]
        chk("template_master_theme_unchanged", same, f"{a['n']} master/theme parts of the template compared byte-for-byte with the deck: {'identical' if same else 'differ: ' + ', '.join(a['diff'][:4])}")
    else:
        chk("template_master_theme_unchanged", None, "no template supplied")
    # export
    pdf, err = convert(pptx, out, work)
    if err:
        rep["exceptions"].append({"type": "export_failed", "detail": err})
        chk("pdf_export", False, err)
    else:
        chk("pdf_export", True, str(pdf))
        pages, eng = pdf_info(pdf)
        chk("pdf_page_count", len(pages) == n_slides, f"PDF pages {len(pages)} vs slides {n_slides} ({eng})")
        miss = []
        for i, t in enumerate(titles, 1):
            if i <= len(pages) and t.strip():
                head = C.squash(t)[:14]
                if head and head not in C.squash(pages[i - 1]["text"]):
                    miss.append(i)
        chk("titles_rendered", not miss, f"slides whose title text is not found in the PDF page: {miss}" if miss else "all titles found in rendered text")
        # characters present in the slide text but absent from the rendered page = missing glyphs / dropped text
        import unicodedata
        miss_g = []
        try:
            from pptx import Presentation as _P
            for i, sl in enumerate(_P(str(pptx)).slides, 1):
                if i > len(pages):
                    break
                txt = "".join(sh.text_frame.text for sh in sl.shapes if sh.has_text_frame)
                for sh in sl.shapes:
                    if sh.has_table:
                        txt += "".join(c.text for r in sh.table.rows for c in r.cells)
                pdf_chars = set(unicodedata.normalize("NFKC", pages[i - 1]["text"]))
                cand = {ch for ch in unicodedata.normalize("NFKC", txt) if not ch.isspace() and ord(ch) > 127}
                lost = sorted({ch for ch in cand if ch not in pdf_chars or not font_has(ch)})
                if lost:
                    miss_g.append(f"slide {i}: {''.join(lost[:8])}")
        except Exception:
            miss_g = None
        if miss_g is not None:
            chk("glyphs_rendered", not miss_g, ("characters missing from the PDF (font lacks the glyph): " + "; ".join(miss_g[:6]) +
                                                " -> replace them with common characters") if miss_g else "all non-ASCII slide characters found in the PDF text")
        off = [i for i, p in enumerate(pages, 1) if p.get("offpage_words")]
        detail = "; ".join(f"slide {i} ({pages[i - 1].get('offpage_where')}: '{pages[i - 1].get('offpage_sample')}')" for i in off)
        chk("no_text_off_page", (not off) if eng == "pymupdf" else None,
            f"text beyond page edges: {detail} -> shorten that title/bullet text in plan.json and rebuild" if off else "none")
        prevs, perr = previews(pdf, out / "previews")
        blank = [i for i, p in enumerate(prevs, 1) if p.get("ink") is not None and p["ink"] < 0.002]
        chk("png_previews", bool(prevs) and not blank, f"{len(prevs)} PNG previews; near-blank pages: {blank}" if prevs else perr)
        rep["previews"] = [p["png"] for p in prevs]
        cs = contact_sheet(prevs, out / "previews" / "contact_sheet.png")
        if cs:
            rep["contact_sheet"] = cs
        fr = fonts_report(pdf, insp)
        rep["fonts"] = fr
        chk("template_fonts_available", (not fr["substituted"]) if fr["installed"] else None,
            f"theme fonts {fr['theme_fonts']}; not installed (renderer substituted): {fr['substituted']}; PDF fonts: {fr['pdf_fonts'][:8]}")
        if fr["substituted"]:
            rep["exceptions"].append({"type": "font_substitution", "detail": f"theme fonts {fr['substituted']} not installed in the render environment; PDF uses {fr['pdf_fonts'][:5]}. The PPTX keeps the template fonts; they display correctly where installed."})
        rep["pdf"] = str(pdf)
    mt = [t for t in ((tpl or {}).get("master_text") or []) if t.strip() and not re.fullmatch(r"[<>#‹›*\d\s]+|Click to.*|单击.*", t.strip())]
    tt = (plan.get("meta") or {}).get("template_text")
    covered = (C.load_json(work / "build_log.json", {}) or {}).get("template_text_covers") or []
    if mt and covered:
        chk("template_fixed_text_review", True, f"master text replaced on every slide by a slide-level cover (master unchanged): {covered[:4]}")
        rep["exceptions"].append({"type": "template_text_covered", "detail": f"master text that names another occasion was covered on each slide with {covered[:4]}; the master/layouts stay byte-identical, so removing the cover restores the template"})
    elif mt and str(tt).lower() == "keep":
        chk("template_fixed_text_review", True, f"master text {mt[:4]} kept: judged to fit this occasion and audience (meta.template_text = keep)")
    elif mt:
        chk("template_fixed_text_review", None, f"text baked into the master appears on every slide: {mt[:4]}; set meta.template_text to 'keep' or {{'old': 'new'}} and rebuild")
        rep["exceptions"].append({"type": "template_fixed_text", "detail": f"master text {mt[:4]} is shown on every slide; no decision recorded; flag for human confirmation"})
    bl = C.load_json(work / "build_log.json", {}) or {}
    adj = bl.get("font_size_adjustments", [])
    chk("text_fit", not any(a.get("size_pt", 99) <= 12 for a in adj), f"{len(adj)} placeholders shrunk to fit (estimate); smallest {min([a['size_pt'] for a in adj], default=None)} pt")
    (work / "render_check.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf8")
    for c in rep["checks"]:
        print(f"{c['result'].upper():12s} {c['check']}: {c['detail'][:200]}")
    for e in rep["exceptions"]:
        print("EXCEPTION:", json.dumps(e, ensure_ascii=False)[:300])
    print("Next: finalize.py")


if __name__ == "__main__":
    try:
        main()
    finally:
        _n = C.elapsed_note(__import__("os").environ.get("TALK_WORK", "/app/work"))
        if _n:
            print(_n)
