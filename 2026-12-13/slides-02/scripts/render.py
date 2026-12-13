"""Export the deck to PDF with LibreOffice (detached, resumable), render PNG previews, and check the render:
page count, every slide title present on its page, no text outside the page or outside its shape boxes,
fonts embedded / substituted. Stdlib + poppler; PyMuPDF optional."""
import glob
import json
import os
import re
import shutil
import subprocess
import time

from common import WORK, OUT, wpath, opath, load_json, dump_json, norm

EXPORT_DIR = None


def _soffice():
    for c in ("soffice", "libreoffice", "/usr/bin/soffice", "/usr/lib/libreoffice/program/soffice",
              "/opt/libreoffice/program/soffice", "/Applications/LibreOffice.app/Contents/MacOS/soffice"):
        p = shutil.which(c) or (c if os.path.exists(c) else None)
        if p:
            return p
    return None


def start_export(pptx):
    d = wpath("export", "x")[:-2]
    for f in glob.glob(os.path.join(d, "*.pdf")):
        os.remove(f)
    so = _soffice()
    if not so:
        st = {"state": "no_renderer"}
        dump_json(st, wpath("export", "state.json"))
        return st
    prof = "file://" + wpath("lo_profile", "x")[:-2]
    log = open(os.path.join(d, "soffice.log"), "w")
    p = subprocess.Popen([so, f"-env:UserInstallation={prof}", "--headless", "--norestore", "--convert-to", "pdf",
                          "--outdir", d, pptx], stdout=log, stderr=log, start_new_session=True)
    st = {"state": "running", "pid": p.pid, "started": time.time(), "pptx": pptx, "dir": d, "soffice": so}
    dump_json(st, wpath("export", "state.json"))
    return st


def wait_export(max_wait=35):
    try:
        st = load_json(wpath("export", "state.json"))
    except Exception:
        return {"state": "not_started"}
    if st.get("state") in ("no_renderer", "done", "failed"):
        return st
    pdf = os.path.join(st["dir"], os.path.splitext(os.path.basename(st["pptx"]))[0] + ".pdf")
    t0 = time.time()
    while time.time() - t0 < max_wait:
        alive = _alive(st["pid"])
        if os.path.exists(pdf) and os.path.getsize(pdf) > 0 and not alive:
            st.update(state="done", pdf=pdf, seconds=round(time.time() - st["started"], 1))
            dump_json(st, wpath("export", "state.json"))
            return st
        if not alive and not os.path.exists(pdf):
            log = open(os.path.join(st["dir"], "soffice.log")).read()[-600:]
            st.update(state="failed", log=log)
            dump_json(st, wpath("export", "state.json"))
            return st
        time.sleep(1)
    st["state"] = "running"
    return st


def _alive(pid):
    try:
        r = os.waitpid(pid, os.WNOHANG)
        if r[0] == pid:
            return False
    except ChildProcessError:
        pass
    except OSError:
        pass
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:
        with open(f"/proc/{pid}/stat") as f:
            if f.read().split()[2] == "Z":
                return False
    except Exception:
        pass
    return True


def run(cmd, timeout=40):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout
    except Exception as e:
        return 1, str(e)


def pdf_pages_words(pdf):
    """[(page_w, page_h, [(x0,y0,x1,y1,word)])] via pdftotext -bbox (points, top-left origin)."""
    rc, x = run(["pdftotext", "-bbox", pdf, "-"], timeout=40)
    pages = []
    if rc != 0:
        return pages
    for m in re.finditer(r'<page width="([\d.]+)" height="([\d.]+)">(.*?)</page>', x, re.S):
        words = [(float(a), float(b), float(c), float(d), _unesc(w)) for a, b, c, d, w in
                 re.findall(r'xMin="([-\d.]+)" yMin="([-\d.]+)" xMax="([-\d.]+)" yMax="([-\d.]+)">([^<]*)<', m.group(3))]
        pages.append((float(m.group(1)), float(m.group(2)), words))
    return pages


def _unesc(s):
    return s.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&#39;", "'")


def render_checks(pdf, slide_boxes, slide_titles, slide_size_emu, theme_fonts):
    """slide_boxes: per slide list of [x0,y0,x1,y1] in EMU of every text-bearing shape (incl. layout/master)."""
    checks, per_slide = [], {}
    pages = pdf_pages_words(pdf)
    n = len(pages)
    checks.append({"check": "export_page_count", "result": "pass" if n == len(slide_titles) else "fail",
                   "detail": f"PDF pages {n}, slides {len(slide_titles)}"})
    sw, sh = slide_size_emu
    miss_title, out_page, spill = [], [], []
    for i, (pw, ph, words) in enumerate(pages[:len(slide_titles)]):
        sx, sy = pw / sw, ph / sh
        text = norm(" ".join(w[4] for w in words))
        t = norm(slide_titles[i])[:40]
        if t and norm(t).replace(" ", "") not in text.replace(" ", ""):
            miss_title.append(i + 1)
        boxes = [(b[0] * sx - 9, b[1] * sy - 9, b[2] * sx + 9, b[3] * sy + 9) for b in slide_boxes[i]]
        bad_out, bad_spill = [], []
        for (x0, y0, x1, y1, w) in words:
            if x0 < -1 or y0 < -1 or x1 > pw + 1 or y1 > ph + 1:
                bad_out.append(w)
                continue
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            if boxes and not any(b[0] <= cx <= b[2] and b[1] <= cy <= b[3] for b in boxes):
                bad_spill.append(w)
        if bad_out:
            out_page.append((i + 1, " ".join(bad_out[:6])))
        if len(bad_spill) >= 2:
            spill.append((i + 1, " ".join(bad_spill[:8])))
        per_slide[i + 1] = {"words": len(words), "outside_page": len(bad_out), "outside_boxes": len(bad_spill)}
    checks.append({"check": "render_titles_present", "result": "pass" if not miss_title else "warn",
                   "detail": "every slide title found in its PDF page" if not miss_title else
                   f"title text not found on rendered page(s) {miss_title} (font/encoding or wrap; inspect)"})
    checks.append({"check": "render_text_inside_page", "result": "pass" if not out_page else "fail",
                   "detail": "no text outside the page" if not out_page else f"text outside page: {out_page[:5]}"})
    checks.append({"check": "render_text_inside_shapes", "result": "pass" if not spill else "fail",
                   "detail": "all rendered words inside their text boxes (+9 pt)" if not spill else
                   f"text spills out of its box (overflow) on slides: {spill[:6]}"})
    # words drawn over other words: the box checks
    # above cannot see this because both words sit inside some box
    coll = []
    for i, (pw, ph, words) in enumerate(pages[:len(slide_titles)]):
        ws = [w for w in words if w[2] > w[0] and w[3] > w[1]]
        hit = None
        for a in range(len(ws)):
            for b in range(a + 1, len(ws)):
                ix = min(ws[a][2], ws[b][2]) - max(ws[a][0], ws[b][0])
                iy = min(ws[a][3], ws[b][3]) - max(ws[a][1], ws[b][1])
                if ix > 0 and iy > 0 and ix * iy > 0.2 * min((ws[a][2] - ws[a][0]) * (ws[a][3] - ws[a][1]),
                                                             (ws[b][2] - ws[b][0]) * (ws[b][3] - ws[b][1])):
                    hit = f"'{ws[a][4]}' over '{ws[b][4]}'"
                    break
            if hit:
                break
        if hit:
            coll.append((i + 1, hit))
    checks.append({"check": "render_text_collisions", "result": "pass" if not coll else "fail",
                   "detail": "no rendered words overlap" if not coll else
                   f"rendered text overlaps other text on slides {coll[:6]}: cut bullets/words or shorten the "
                   "table/caption on those slides and rebuild"})
    # fonts
    rc, out = run(["pdffonts", pdf])
    fonts = []
    if rc == 0:
        for line in out.splitlines()[2:]:
            parts = line.split()
            if parts:
                fonts.append({"name": parts[0], "embedded": "yes" in parts[-5:-2] if len(parts) > 5 else None})
    names = " ".join(f["name"].lower() for f in fonts)
    subst = []
    for tf in theme_fonts:
        if tf and not tf.startswith("+") and tf.lower().replace(" ", "") not in names.replace("-", "").replace(",", ""):
            subst.append(tf)
    not_emb = [f["name"] for f in fonts if f["embedded"] is False]
    checks.append({"check": "render_fonts", "result": "pass" if not subst and not not_emb else "warn",
                   "detail": (f"PDF fonts: {sorted(set(f['name'].split('+')[-1] for f in fonts))[:8]}"
                              + (f"; template font(s) {subst} not installed in the renderer, substituted "
                                 "(PPTX keeps the template font; PDF uses a fallback)" if subst else "")
                              + (f"; not embedded: {not_emb[:4]}" if not_emb else ""))})
    return checks, per_slide, fonts, subst


def previews(pdf, n):
    d = opath("previews", "x")[:-2]
    for f in glob.glob(os.path.join(d, "*.png")):
        os.remove(f)
    rc, _ = run(["pdftoppm", "-r", "96", "-png", pdf, os.path.join(d, "slide")], timeout=50)
    files = sorted(glob.glob(os.path.join(d, "slide*.png")))
    if not files:
        try:
            import fitz  # type: ignore
            doc = fitz.open(pdf)
            for i, p in enumerate(doc, 1):
                f = os.path.join(d, f"slide-{i:02d}.png")
                p.get_pixmap(dpi=96).save(f)
                files.append(f)
        except Exception:
            pass
    return files
