#!/usr/bin/env python3
"""Step 4: independent checks of the built deck + PDF/PNG export. Re-opens the files; does not trust the builder.

Usage: check_deck.py [--pptx /app/output/presentation.pptx] [--plan /app/work/plan.json] [--paper /app/work/paper]
                     [--template TEMPLATE.pptx] [--slides N] [--min-font 16] [--no-render]
Checks (each reported as PASS / WARN / FAIL with slide numbers):
  structure   slide count vs target; every slide has a title; no empty leftover placeholders; nothing off-slide
  fit         estimated text overflow per text box (same metric as the builder) and fonts below the floor;
              after rendering, text outside the page in the PDF
  template    every slide uses a layout of the template master; theme fonts/colours unchanged; footer present;
              no hard-coded font faces overriding the theme
  notes       every slide has notes; notes are not a copy of the slide text (word overlap)
  evidence    every content slide lists sources; each 'Fig./Table N' cited on a slide or in sources exists in the
              paper's caption index; page numbers exist; every number on a slide is found in the paper text
              (+ claim coverage, section pages, dataset/number, title dataset vs figure, table provenance)
  language    no whole English lines left in a CJK deck
  render      soffice PDF export, page count == slide count, PNG previews, fonts in the PDF vs theme fonts
Writes /app/work/check_report.json; prints a compact summary. Exit code 0 even on FAIL (read the report).
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from fitlib import norm_bullets  # noqa: E402
WORK = os.environ.get("SLIDE_WORK", "/app/work")
OUT = os.environ.get("SLIDE_OUT", "/app/output")
EMU_PT = 12700
LABEL_RE = re.compile(r"(?:(Extended Data |Supplementary )?(Fig(?:ure)?s?\.?|FIG\.?|Table|TABLE|Tab\.)\s*([0-9]+(?:\.[0-9]+)?|S[0-9]+|[IVX]+)\b|([图表])\s*([0-9]+(?:\.[0-9]+)?))")
NUM_RE = re.compile(r"(?<![\w.])[-−–]?\d+(?:[.,]\d+)*(?:\s?[×x]\s?10\^?[-−–]?\d+)?")


def arg(name, default=None):
    a = sys.argv
    return a[a.index(name) + 1] if name in a and a.index(name) + 1 < len(a) else default


def norm_num_text(s):
    s = s.replace("−", "-").replace("–", "-").replace(" ", "").replace(" ", "").replace("\xa0", " ")
    return s


def label_key(kind, num):
    k = kind.lower()
    if k.startswith(("tab", "表")):
        return "table:" + num.upper()
    return "fig:" + num.upper()


def cap_keys(caps):
    keys = set()
    for c in caps:
        keys.add(("table:" if c["kind"] == "table" else "fig:") + str(c["num"]).upper())
    return keys


def words(s):
    return [w for w in re.findall(r"[A-Za-z]{3,}|[一-鿿]", s.lower())]


def overlap(notes, slide_text):
    nw, sw = words(notes), set(words(slide_text))
    if not nw:
        return 0.0
    # share of notes trigrams that also occur in the slide text
    def grams(ws):
        return set(tuple(ws[i:i + 3]) for i in range(max(0, len(ws) - 2)))
    ng, sg = grams(nw), grams(words(slide_text))
    if not ng:
        return sum(1 for w in nw if w in sw) / len(nw)
    return len(ng & sg) / len(ng)


def render(pptx, outdir, timeout=52):
    res = {"pdf": None, "pngs": [], "problems": []}
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        res["problems"].append("LibreOffice (soffice) not found: no PDF export possible in this environment")
        return res
    pdf = os.path.join(outdir, os.path.splitext(os.path.basename(pptx))[0] + ".pdf")
    if not (os.path.exists(pdf) and os.path.getmtime(pdf) >= os.path.getmtime(pptx)):
        prof = "file:///tmp/lo_profile_%d" % os.getuid()
        cmd = [soffice, "-env:UserInstallation=" + prof, "--headless", "--convert-to", "pdf", "--outdir", outdir, pptx]
        t0 = time.time()
        try:
            subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            res["problems"].append("soffice timed out after %ds (first start is slow): run check_deck.py again" % timeout)
            return res
        res["convert_s"] = round(time.time() - t0, 1)
    if not os.path.exists(pdf):
        res["problems"].append("soffice produced no PDF")
        return res
    res["pdf"] = pdf
    prev = os.path.join(outdir, "preview")
    os.makedirs(prev, exist_ok=True)
    for f in os.listdir(prev):
        if f.startswith("slide-") and f.endswith(".png"):
            os.remove(os.path.join(prev, f))
    if shutil.which("pdftoppm"):
        try:
            subprocess.run(["pdftoppm", "-r", "110", "-png", pdf, os.path.join(prev, "slide")], timeout=40,
                           capture_output=True)
        except subprocess.TimeoutExpired:
            res["problems"].append("pdftoppm timed out")
    else:
        try:
            import fitz
            d = fitz.open(pdf)
            for i, pg in enumerate(d):
                pg.get_pixmap(dpi=110).save(os.path.join(prev, "slide-%02d.png" % (i + 1)))
        except Exception as e:  # noqa: BLE001
            res["problems"].append("no PNG renderer: %s" % e)
    res["pngs"] = sorted(os.path.join(prev, f) for f in os.listdir(prev) if f.startswith("slide-"))
    # page count + fonts
    try:
        info = subprocess.run(["pdfinfo", pdf], capture_output=True, text=True, timeout=20).stdout
        m = re.search(r"Pages:\s+(\d+)", info)
        res["pdf_pages"] = int(m.group(1)) if m else None
    except Exception:  # noqa: BLE001
        res["pdf_pages"] = None
    try:
        pf = subprocess.run(["pdffonts", pdf], capture_output=True, text=True, timeout=20).stdout.splitlines()[2:]
        res["pdf_fonts"] = sorted(set((ln.split()[0].split("+")[-1], ln.split()[-5] if len(ln.split()) > 5 else "?")
                                      for ln in pf if ln.strip()))
    except Exception:  # noqa: BLE001
        res["pdf_fonts"] = []
    # text outside the page (overflow that the renderer did not clip)
    try:
        import fitz
        d = fitz.open(pdf)
        out = []
        for i, pg in enumerate(d):
            W, H = pg.rect.width, pg.rect.height
            for b in pg.get_text("blocks"):
                if b[3] > H + 1 or b[2] > W + 1 or b[1] < -1 or b[0] < -1:
                    out.append(i + 1)
                    break
        res["text_outside_page"] = sorted(set(out))
    except Exception:  # noqa: BLE001
        res["text_outside_page"] = "not checked (PyMuPDF missing)"
    res["text_collisions"] = text_collisions(pdf)
    return res


def text_collisions(pdf):
    """Rendered words that overlap other words (a bullet run into the source line, footer, caption or another
    box). Poppler `pdftotext -bbox`; returns {slide: [(word, other), ...]} or a string when not checked."""
    if not shutil.which("pdftotext"):
        return "not checked (pdftotext missing)"
    try:
        html = subprocess.run(["pdftotext", "-bbox", pdf, "-"], capture_output=True, text=True, timeout=30).stdout
    except Exception as e:  # noqa: BLE001
        return "not checked (%s)" % e
    out = {}
    for pno, page in enumerate(html.split("<page ")[1:], 1):
        ws = []
        for m in re.finditer(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">([^<]*)</word>', page):
            x0, y0, x1, y1 = (float(m.group(k)) for k in range(1, 5))
            if x1 > x0 and y1 > y0:
                ws.append((x0, y0, x1, y1, m.group(5)))
        hits = []
        for i in range(len(ws)):
            a0, b0, a1, b1, wa = ws[i]
            for j in range(i + 1, len(ws)):
                c0, d0, c1, d1, wb = ws[j]
                ix, iy = min(a1, c1) - max(a0, c0), min(b1, d1) - max(b0, d0)
                if ix <= 0 or iy <= 0:
                    continue
                small = min((a1 - a0) * (b1 - b0), (c1 - c0) * (d1 - d0))
                if ix * iy > 0.2 * small:
                    hits.append((wa, wb))
        if hits:
            out[pno] = hits[:3]
    return out


def theme_of(path):
    try:
        z = zipfile.ZipFile(path)
        th = sorted(n for n in z.namelist() if re.match(r"ppt/theme/theme\d+\.xml$", n))
        x = z.read(th[0]).decode("utf-8", "replace") if th else ""
        fonts = re.findall(r'<a:(major|minor)Font><a:latin typeface="([^"]*)"', x)
        clr = re.search(r"<a:clrScheme.*?</a:clrScheme>", x, re.S)
        lays = sorted(re.findall(r'<p:cSld name="([^"]*)"', "".join(
            z.read(n).decode("utf-8", "replace")[:3000] for n in z.namelist() if re.match(r"ppt/slideLayouts/slideLayout\d+\.xml$", n))))
        masters = len([n for n in z.namelist() if re.match(r"ppt/slideMasters/slideMaster\d+\.xml$", n)])
        return {"fonts": dict(fonts), "colors": clr.group(0) if clr else "", "layouts": lays, "masters": masters}
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)}


def main():
    pptx = arg("--pptx", os.path.join(OUT, "presentation.pptx"))
    plan_p = arg("--plan", os.path.join(WORK, "plan.json"))
    paper = arg("--paper", os.path.join(WORK, "paper"))
    floor = float(arg("--min-font", 0) or 0)
    plan = json.load(open(plan_p, encoding="utf-8")) if os.path.exists(plan_p) else {}
    template = arg("--template", plan.get("template"))
    target = arg("--slides", plan.get("target_slides"))
    floor = floor or float(plan.get("min_font_pt", 16))
    rep = {"pptx": pptx, "checks": {}, "slides": []}
    fails, warns = [], []

    def add(cat, level, msg):
        rep["checks"].setdefault(cat, []).append([level, msg])
        (fails if level == "FAIL" else warns if level == "WARN" else []).append("%s: %s" % (cat, msg))

    if not os.path.exists(pptx):
        print("FAIL: %s does not exist; run build_deck.py first" % pptx)
        return
    from fitlib import est_height
    from deckread import load_deck
    deck = load_deck(pptx)  # stdlib reader: works without python-pptx
    SW, SH = deck["SW"], deck["SH"]
    slides = deck["slides"]
    n = len(slides)
    rep["n_slides"] = n
    if target:
        try:
            t = int(target)
            add("structure", "PASS" if n == t else "FAIL", "slide count %d vs required %d" % (n, t))
        except ValueError:
            pass
    caps, pages_txt, npages = [], "", 0
    if os.path.exists(os.path.join(paper, "captions.json")):
        caps = json.load(open(os.path.join(paper, "captions.json"), encoding="utf-8"))
    if os.path.exists(os.path.join(paper, "pages.txt")):
        pages_txt = open(os.path.join(paper, "pages.txt"), encoding="utf-8").read()
        npages = len(re.findall(r"^=== p\d+ ===$", pages_txt, re.M))
    paper_norm = norm_num_text(pages_txt)
    page_texts = {}
    for m in re.finditer(r"^=== p(\d+) ===$(.*?)(?=^=== p\d+ ===$|\Z)", pages_txt, re.M | re.S):
        page_texts[int(m.group(1))] = norm_num_text(m.group(2))
    paper_nospace = re.sub(r"\s+", "", paper_norm)
    known = cap_keys(caps)
    headings = []
    if os.path.exists(os.path.join(paper, "headings.json")):
        headings = json.load(open(os.path.join(paper, "headings.json"), encoding="utf-8"))
    dataset_vocab = set()
    for c in caps:  # dataset-like names: "on the X ...", "X test/validation/val/training set", "X dataset"
        for m in re.finditer(r"\b(?:on|of)\s+(?:the\s+)?([A-Z][A-Za-z0-9-]{2,})|\b([A-Z][A-Za-z0-9-]{2,})(?:\s+[0-9/]+)?\s+"
                             r"(?:test|val|validation|training|train|dataset|data set|benchmark)", c.get("caption", "")):
            dataset_vocab.add(m.group(1) or m.group(2))
    dataset_vocab = {w for w in dataset_vocab if re.search(r"[A-Z].*[A-Z]|\d", w)}  # names, not 'The'/'Using'
    tab_csv = []
    for c in caps:
        if c.get("table_csv") and os.path.exists(c["table_csv"]):
            tab_csv.append({"label": c["label"], "caption": c["caption"],
                            "text": open(c["table_csv"], encoding="utf-8").read()})
    tinfo = theme_of(template) if template and os.path.exists(template) else None
    dinfo = theme_of(pptx)
    tmpl_layouts = set(tinfo["layouts"]) if tinfo and "layouts" in tinfo else None
    if tinfo and "fonts" in tinfo:
        if tinfo["fonts"] != dinfo.get("fonts"):
            add("template", "FAIL", "theme fonts changed: template %s, deck %s" % (tinfo["fonts"], dinfo.get("fonts")))
        if tinfo["colors"] != dinfo.get("colors"):
            add("template", "FAIL", "theme colour scheme changed")
        if dinfo.get("masters", 0) > tinfo.get("masters", 1):
            add("template", "WARN", "deck has more slide masters than the template")
    elif not template:
        add("template", "WARN", "no template given to the checker (pass --template or plan.template)")
    plan_slides = plan.get("slides", [])
    hard_fonts = 0
    for i, s in enumerate(slides, 1):
        info = {"n": i, "layout": s["layout"]}
        spec = plan_slides[i - 1] if i - 1 < len(plan_slides) else {}
        role = (spec.get("role") or "").lower()
        if tmpl_layouts is not None and s["layout"] not in tmpl_layouts:
            add("template", "FAIL", "slide %d uses layout '%s' not in the template" % (i, s["layout"]))
        title = s["title"]
        info["title"] = title
        if not title:
            add("structure", "FAIL", "slide %d has no title" % i)
        texts, has_footer, min_pt = [], False, None
        for sh in s["shapes"]:
            bx = sh["box"]
            if bx:
                if bx[0] < -EMU_PT * 2 or bx[1] < -EMU_PT * 2 or bx[0] + bx[2] > SW + EMU_PT * 4 or \
                        bx[1] + bx[3] > SH + EMU_PT * 4:
                    add("fit", "FAIL", "slide %d: shape '%s' extends beyond the slide" % (i, sh["name"]))
            if sh["kind"] == "table":
                texts.append(sh["text"])
                continue
            if sh["ph_type"] in ("ftr", "sldNum", "dt"):
                has_footer = has_footer or sh["ph_type"] == "ftr"
                continue
            if sh["kind"] != "sp":
                continue
            txt = sh["text"]
            if sh["ph_type"] and not txt:
                add("structure", "WARN", "slide %d: empty placeholder '%s' left (shows 'Click to add' in edit view)" % (i, sh["name"]))
            if not txt:
                continue
            hgt = bx[3] if bx else 0
            is_src = sh["name"].startswith(("Source line", "Caption")) or (
                txt.startswith(("Source", "来源", "出处")) and hgt < EMU_PT * 30)
            if not is_src:
                texts.append(txt)
            hard_fonts += sh["font_named"]
            paras = [p for p in sh["paras"] if p[0].strip()]
            sizes = [p[2] for p in paras if p[2]]
            if sizes and bx:
                mn = min(sizes)
                min_pt = mn if min_pt is None else min(min_pt, mn)
                if mn < floor and not is_src and not (hgt < EMU_PT * 40 and mn >= 10):
                    add("fit", "FAIL", "slide %d: text '%s' at %.0f pt < floor %.0f pt" % (i, txt[:30], mn, floor))
                base = max(sizes)
                mx = max(l for _, l, _ in paras)
                h = est_height([(t, l) for t, l, _ in paras], base, bx[2] / EMU_PT,
                               sub_delta=(base - mn) / mx if mx else 4, bullet=bool(sh["ph_type"]))
                if h > hgt / EMU_PT * 1.08 and hgt > EMU_PT * 20:
                    add("fit", "FAIL" if h > hgt / EMU_PT * 1.12 else "WARN",
                        "slide %d: text in '%s' needs ~%.0f pt of height, box has %.0f pt" % (i, sh["name"], h, hgt / EMU_PT))
        info["min_font_pt"] = min_pt
        info["pictures"] = sum(1 for sh in s["shapes"] if sh["kind"] == "pic")
        for sh in s["shapes"]:
            if sh["kind"] == "pic" and sh["box"]:
                bw, bh = sh["box"][2] / float(SW), sh["box"][3] / float(SH)
                if (bw < 0.36 and bh < 0.42) or bw * bh < 0.09:
                    add("fit", "WARN", "slide %d: figure '%s' is only %.0f%% x %.0f%% of the slide, too small to read "
                        "from the back of a room: show one figure per slide, drop a bullet, or use figure-top"
                        % (i, sh["name"], bw * 100, bh * 100))
        slide_text = "\n".join(texts)
        if not has_footer and role not in ("title", "cover") and tinfo is not None:
            add("template", "WARN", "slide %d has no footer placeholder" % i)
        notes = s["notes"]
        info["notes_words"] = len(words(notes))
        if not notes:
            add("notes", "FAIL", "slide %d has no speaker notes" % i)
        else:
            ov = overlap(notes, slide_text)
            info["notes_overlap"] = round(ov, 2)
            if ov > 0.45:
                add("notes", "WARN", "slide %d notes repeat the slide text (%.0f%% trigram overlap)" % (i, ov * 100))
            if len(words(notes)) < 12:
                add("notes", "WARN", "slide %d notes are very short" % i)
        # evidence
        srcs = spec.get("sources") or []
        if isinstance(srcs, str):
            srcs = [srcs]
        if not srcs and role not in ("title", "cover", "section", "qa", "thanks", "agenda", "outline"):
            add("evidence", "FAIL", "slide %d has no paper source (sources: [...])" % i)
        cite_text = slide_text + " " + " ".join(srcs) + " " + json.dumps(spec.get("figure") or spec.get("figures") or "")
        for m in LABEL_RE.finditer(cite_text):
            kind = m.group(2) or m.group(4)
            num = m.group(3) or m.group(5)
            if known and label_key(kind, num) not in known:
                add("evidence", "FAIL", "slide %d cites %s %s, which is not in the paper's caption index" % (i, kind, num))
        for m in re.finditer(r"\bp(?:p|age)?\.?\s?(\d+)\b|第\s*(\d+)\s*页", cite_text):
            pg = int(m.group(1) or m.group(2))
            if npages and pg > npages:
                add("evidence", "FAIL", "slide %d cites page %d but the PDF has %d pages" % (i, pg, npages))
        if pages_txt:
            # facts the paper does not print: years anywhere, venue/acronym tokens on the title slide
            derived_all = " ".join(spec.get("derived_numbers") or [])
            alltxt = "\n".join(sh["text"] for sh in s["shapes"] if sh["kind"] != "pic" and sh["ph_type"] not in ("ftr", "sldNum", "dt"))
            unprinted = [y for y in sorted(set(re.findall(r"(?<!\d)(?:19|20)\d{2}(?!\d)", alltxt)))
                         if y not in pages_txt and y not in derived_all]
            if role in ("title", "cover") or i == 1:
                unprinted += [t for t in sorted(set(re.findall(r"\b[A-Z][A-Za-z]*[A-Z][A-Za-z]*\b|\b[A-Z]{2,}\b", alltxt)))
                              if t not in pages_txt and len(t) <= 12]
            if unprinted:
                add("evidence", "WARN", "slide %d shows %s, not found in the paper text: remove facts the PDF does not "
                    "print (venue, year, affiliation), or confirm them in pages.txt" % (i, ", ".join(unprinted[:6])))
            flat = re.findall(r"\b\d+(?:\.\d+)?\s?\+\s?\d+(?:\.\d+)?\s?[-−]\s?\d+(?:\.\d+)?\b", alltxt)
            if flat:
                add("evidence", "WARN", "slide %d writes asymmetric errors flattened (%s); write them as printed, "
                    "value (+upper/−lower)" % (i, ", ".join(flat[:3])))
            derived = " ".join(spec.get("derived_numbers") or [])
            miss = []
            body_for_nums = re.sub(LABEL_RE, " ", slide_text)
            body_for_nums = re.sub(r"\bp\.?\s?\d+\b|\(\d{4}\)|\b(19|20)\d{2}\b", " ", body_for_nums)
            for m in NUM_RE.finditer(norm_num_text(body_for_nums)):
                tok = m.group(0).strip().lstrip("-")
                core = tok.replace(",", "")
                if len(re.sub(r"\D", "", core)) < 2 and "." not in core:
                    continue  # single digits: list counts, section numbers
                if core in derived or tok in derived:
                    continue
                variants = {tok, core, tok.replace(" ", "")}
                if not any(v in paper_norm or v in paper_nospace for v in variants):
                    miss.append(tok)
            # page-level audit: numbers should sit on a page the slide cites
            cited = set(int(x) for x in re.findall(r"\bp(?:p|age)?\.?\s?(\d+)\b", " ".join(srcs)))
            if cited and page_texts:
                off = []
                for m in NUM_RE.finditer(norm_num_text(body_for_nums)):
                    tok = m.group(0).strip().lstrip("-")
                    if (len(re.sub(r"\D", "", tok)) < 3 and "." not in tok) or tok in miss or tok in derived:
                        continue
                    on = [pg for pg, t in page_texts.items() if tok in t]
                    if on and not any(pg in cited for pg in on):
                        off.append("%s (on p.%s)" % (tok, ",".join(map(str, on[:3]))))
                if off:
                    add("evidence", "WARN", "slide %d numbers not on any page its sources cite (%s): %s; check the "
                        "number/dataset or add the right source" % (i, ",".join(map(str, sorted(cited))), "; ".join(off[:5])))
            # section citations: "Sec. S (p.N)" must point to a page inside section S
            src_all = " ".join(srcs)
            for m in re.finditer(r"(?:Sec(?:tion)?\.?|§)\s*([0-9]{1,2}(?:\.[0-9]{1,2}){0,2}|[IVX]{1,4})(?:\s*[A-H])?\s*\(\s*p(?:p|age)?\.?\s*(\d+)", src_all):
                sec, pg = m.group(1), int(m.group(2))
                hs = [h for h in headings if h["num"] == sec]
                if not hs:
                    continue
                start = hs[0]["page"]
                top = sec.split(".")[0]
                k0 = headings.index(hs[0])
                later = [h["page"] for h in headings[k0 + 1:] if h["num"].split(".")[0] != top
                         and (h["num"].isdigit() or re.match(r"^[IVX]+$", h["num"]))]
                end = min(later) if later else 10 ** 6
                if pg < start or pg > end:
                    add("evidence", "WARN", "slide %d cites Sec. %s (p.%d) but Sec. %s starts on p.%d%s: check which "
                        "section the cited text is in" % (i, sec, pg, sec, start, "" if end == 10 ** 6 else
                                                          " and the next section starts on p.%d" % end))
            # dataset/number association: a number next to a dataset word should be in a table about that dataset
            for line in slide_text.split("\n"):
                toks = set(re.findall(r"\b[A-Z][A-Za-z0-9-]{2,}\b", line)) & dataset_vocab
                nums_l = [x for x in re.findall(r"(?<![\d.])\d+\.\d+(?![\d])", line)]
                if not toks or not nums_l:
                    continue
                for t in toks:
                    about = [c for c in tab_csv if t in c["caption"]]
                    if not about or len(about) == len(tab_csv):
                        continue
                    for nv in nums_l:
                        if any(nv in c["text"] for c in about):
                            continue
                        elsewhere = [c["label"] for c in tab_csv if nv in c["text"] and c not in about]
                        if elsewhere:
                            add("evidence", "WARN", "slide %d: %s is next to '%s' but appears only in %s, whose caption "
                                "does not mention %s: check the dataset/split" % (i, nv, t, ", ".join(elsewhere[:2]), t))
            figlabels = [f.get("label") for f in (spec.get("figures") or ([spec["figure"]] if spec.get("figure") else []))
                         if f and f.get("label")]
            src_join = " ".join(srcs)
            for fl in figlabels:
                num = re.sub(r"\D*", "", fl, count=0) if False else fl.split()[-1]
                if num not in re.findall(r"(?:Fig(?:ure)?s?\.?|FIG\.?|Table|TABLE|Tab\.|图|表)\s*([0-9IVX]+(?:\.[0-9]+)?|S[0-9]+)", src_join):
                    add("evidence", "WARN", "slide %d shows %s but its sources do not cite it: show only the figure "
                        "that backs this slide's claim, and cite it" % (i, fl))
            if miss:
                add("evidence", "WARN", "slide %d numbers not found verbatim in the paper: %s (fix, or list them in "
                    "derived_numbers with how they were derived)" % (i, ", ".join(sorted(set(miss))[:8])))
                info["unverified_numbers"] = sorted(set(miss))
        rep["slides"].append(info)
    # figure/claim dataset match: a slide whose title names dataset X should not show a figure/table about dataset Y
    capd = {}
    for c in caps:
        capd[("table:" if c["kind"] == "table" else "fig:") + str(c["num"]).upper()] = c.get("caption", "")
    for i, spec in enumerate(plan_slides, 1):
        tset = set(re.findall(r"[A-Za-z][A-Za-z0-9-]{2,}", spec.get("title") or "")) & dataset_vocab
        if not tset:
            continue
        for f in (spec.get("figures") or ([spec["figure"]] if spec.get("figure") else [])):
            m = LABEL_RE.search(str(f.get("label") or ""))
            if not m:
                continue
            kind, num = (m.group(2), m.group(3)) if m.group(2) else (m.group(4), m.group(5))
            cap = capd.get(label_key(kind, num), "")
            cset = set(re.findall(r"[A-Za-z][A-Za-z0-9-]{2,}", cap[:160])) & dataset_vocab
            nz = lambda w: re.sub(r"[^a-z0-9]", "", w.lower())  # noqa: E731
            same = any(nz(a).startswith(nz(b)) or nz(b).startswith(nz(a)) for a in tset for b in cset
                       if len(nz(a)) >= 3 and len(nz(b)) >= 3)
            if cset and not same:
                add("evidence", "WARN", "slide %d title is about %s but its %s is about %s: show the figure/table for "
                    "the title's dataset, or retitle" % (i, "/".join(sorted(tset)), f.get("label"), "/".join(sorted(cset))))
    # editable tables: every numeric cell must be in the cited table's extracted text (digits only: PDF table
    # extraction often drops the decimal point); values found only in another table mean a mislabelled table
    csv_by = {}
    for c in caps:
        tp = c.get("table_csv") or ""
        if tp and not os.path.exists(tp):
            tp = os.path.join(paper, "tables", os.path.basename(tp))
        if c.get("kind") == "table" and c.get("table_csv") and os.path.exists(tp):
            csv_by["table:" + str(c["num"]).upper()] = (c["label"], open(tp, encoding="utf-8").read())
    for i, spec in enumerate(plan_slides, 1):
        tb = spec.get("table")
        if not isinstance(tb, dict) or not csv_by:
            continue
        refs = " ".join([str(tb.get("caption") or ""), str(tb.get("source") or "")] + list(spec.get("sources") or []))
        keys = []
        for m in LABEL_RE.finditer(refs):
            kind, num = (m.group(2), m.group(3)) if m.group(2) else (m.group(4), m.group(5))
            k = label_key(kind, num)
            if k.startswith("table:") and k in csv_by and k not in keys:
                keys.append(k)
        if not keys:
            continue
        cells = [str(x) for r in (tb.get("rows") or []) for x in (r if isinstance(r, list) else [r])]
        vals = [v for x in cells for v in re.findall(r"(?<![\d.])\d+\.\d+(?![\d])", x)]
        dg = lambda v: v.replace(".", "")  # noqa: E731
        has = lambda txt, v: re.search(r"(?<!\d)%s(?!\d)" % re.escape(dg(v)), txt.replace(".", "")) is not None  # noqa: E731
        miss = [v for v in vals if not any(has(csv_by[k][1], v) for k in keys)]
        if vals and len(miss) * 2 >= len(vals):
            other = [lab for k2, (lab, txt) in csv_by.items() if k2 not in keys and all(has(txt, v) for v in miss)]
            if not other:
                continue  # extraction may be garbled: warn only on a positive mislabel
            add("evidence", "WARN", "slide %d table values %s are not in %s as extracted%s: check which table they "
                "come from and cite that one" % (i, ", ".join(miss[:6]), "/".join(csv_by[k][0] for k in keys),
                                                  (" but are in " + ", ".join(other[:3])) if other else ""))
    # title slide must carry the paper's own title as printed (largest horizontal font on PDF page 1; PyMuPDF only)
    ptitle = None
    try:
        import fitz  # noqa: F401  (optional)
        st = json.load(open(os.path.join(paper, "status.json"), encoding="utf-8"))
        pdfp = st.get("pdf") if os.path.exists(st.get("pdf") or "") else None
        if pdfp:
            spans = []
            for b in fitz.open(pdfp)[0].get_text("dict")["blocks"]:
                for ln in b.get("lines", []):
                    if abs(ln.get("dir", (1, 0))[0] - 1) > 0.01:
                        continue  # rotated margin stamps (arXiv id) are not the title
                    for sp in ln["spans"]:
                        if sp["text"].strip():
                            spans.append((sp["size"], sp["bbox"][1], sp["text"].strip()))
            if spans:
                big = max(x[0] for x in spans)
                ptitle = " ".join(x[2] for x in sorted(spans, key=lambda x: x[1]) if x[0] >= big - 0.6)[:250]
    except Exception:  # noqa: BLE001
        ptitle = None
    if ptitle and len(ptitle) >= 12 and slides:
        tw_ = [w for w in re.findall(r"[a-z0-9]{3,}", ptitle.lower())]
        s1 = " ".join(sh["text"] for sh in slides[0]["shapes"] if sh["kind"] != "pic").lower()
        if tw_ and sum(1 for w in tw_ if w in s1) < 0.8 * len(tw_):
            add("evidence", "WARN", "title slide does not carry the paper's title as printed: '%s'. Put it on slide 1 "
                "verbatim (title, or the subtitle's first line in a translated deck); a talk title may only be added" % ptitle)
        rep["paper_title"] = ptitle
    # typeset notation: caret exponents and "printed as" extraction notes do not belong on a slide
    caret = []
    for i, spec in enumerate(plan_slides, 1):
        for t in [spec.get("title") or ""] + [x for x, _ in norm_bullets(spec.get("bullets"))]:
            if re.search(r"\^\s*[{(]|\\[A-Za-z]{2,}\s*[{(]|[\w)\]]\s*\^\s*[-−+]?\w|\b[A-Za-z]_(?:\{|[a-z]{2,}\b)|\b10\s*[-−]\d{1,3}\b(?!\s*(?:%|[-−]))|printed as|extract(?:ed|ion) (?:as|text)", t):
                caret.append("slide %d '%s'" % (i, t[:60]))
    if caret:
        add("fit", "WARN", "notation on slides: %s. Write powers with superscripts (3.4 × 10⁻⁵, 10¹⁹), units with their "
            "symbols (μm, °C), and keep extraction remarks out of the slide text" % "; ".join(caret[:5]))
    # language consistency: in a Chinese/Japanese/Korean deck no bullet or title may be a whole English sentence
    lang = str(plan.get("language") or "").lower()
    if lang[:2] in ("zh", "ja", "ko") or "chinese" in lang or "中文" in lang:
        bad = []
        for i, spec in enumerate(plan_slides, 1):
            if i == 1 or (spec.get("role") or "").lower() in ("title", "cover"):
                continue
            items = [spec.get("title") or ""] + [t for t, _ in norm_bullets(spec.get("bullets"))]
            for t in items:
                if t and not re.search(r"[\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]", t) and \
                        len(re.findall(r"\b[a-z]{3,}\b", t)) >= 3:
                    bad.append("slide %d '%s'" % (i, t[:50]))
        if bad:
            add("language", "WARN", "%d line(s) left in English in a %s deck: %s. Write them in the deck language "
                "(keep names, symbols, units and numbers as printed)" % (len(bad), lang, "; ".join(bad[:5])))
    # engine-side coverage: every main-claim candidate from paper_digest (claims.json) must be cited by a slide
    claims = []
    if os.path.exists(os.path.join(paper, "claims.json")):
        claims = json.load(open(os.path.join(paper, "claims.json"), encoding="utf-8"))
    cov = plan.get("coverage") or {}
    if isinstance(cov, list):
        cov = {str(c.get("id") or c.get("claim")): c.get("slide") for c in cov if isinstance(c, dict)}
    slide_txt = []
    for k, sl in enumerate(slides):
        spec = plan_slides[k] if k < len(plan_slides) else {}
        src = " ".join(spec.get("sources") or []) if not isinstance(spec.get("sources"), str) else spec["sources"]
        body = "\n".join(sh["text"] for sh in sl["shapes"] if sh["kind"] != "pic")
        if (spec.get("role") or "").lower() in ("title", "cover") or k == 0:
            body = ""  # bibliographic lines (DOI, dates) would fake coverage
        pages_c = set(int(x) for x in re.findall(r"\bp(?:p|age)?\.?\s?(\d+)\b", src))
        slide_txt.append((norm_num_text(body), body.lower(), src, pages_c))  # notes do not count as coverage
    df = {}
    for t in page_texts.values():
        for w in set(re.findall(r"[a-z]{5,}", t.lower())):
            df[w] = df.get(w, 0) + 1
    common = {w for w, n in df.items() if n > 0.5 * max(1, len(page_texts))}
    uncovered, cross, matches = [], [], []
    all_body = "".join(t[1] for t in slide_txt)
    n_cjk = len(re.findall(r"[\u4e00-\u9fff]", all_body))
    deck_cjk = n_cjk > 0.3 * max(1, len(re.findall(r"[A-Za-z\u4e00-\u9fff]", all_body)))
    for c in claims:
        ok, how, at = False, None, None
        nums = [x for x in c.get("numbers", []) if not re.match(r"^(19|20)\d\d$", x)]
        for k, (body, low, src, pgs) in enumerate(slide_txt, 1):
            hit = [n for n in nums if re.search(r"(?<![\d.])%s(?![\d])" % re.escape(n.rstrip("%")) +
                                                ("\\s?%" if n.endswith("%") else ""), body)]
            strong = [n for n in nums if "." in n or n.endswith("%") or len(n) >= 3]
            if (strong and any(n in strong for n in hit)) or (not strong and len(hit) >= 2 and c["page"] in pgs):
                ok, how = True, "number on the slide: %s" % ", ".join(hit[:4])
            elif c["source"] == "heading":
                m = re.match(r"^\s*((\d+(\.\d+)*)|[IVX]+)\.?\s", c["text"])
                secnum = m.group(1) if m else None
                if secnum and re.search(r"(Sec(tion)?\.?|§|章节|节)\s*%s\b" % re.escape(secnum), src):
                    ok, how = True, "slide cites this section"
            elif c["page"] in pgs:
                cwords = set(w for w in re.findall(r"[a-z]{5,}", c["text"].lower()) if w not in common)
                shared = sorted(w for w in cwords if w in low)
                if len(shared) >= 3 or (len(cwords) <= 6 and len(shared) >= 2):
                    ok, how = True, "cited page + shared words: %s" % ", ".join(shared[:6])
            if ok:
                at = k
                break
        if not ok and c["source"] == "heading":
            at = next((k for k, t in enumerate(slide_txt, 1) if c["page"] in t[3]), None)
            if at:
                ok, how = True, "slide cites the page of this section (section not named)"
        if not ok and str(c["id"]) in cov:
            sn = cov[str(c["id"])]
            try:
                ok = bool(sn) and c["page"] in slide_txt[int(sn) - 1][3]
                if ok:
                    how, at = "declared in plan.coverage; that slide cites the page (wording not checked)", int(sn)
            except (ValueError, IndexError, TypeError):
                ok = False
        if not ok and deck_cjk and not re.search(r"[\u4e00-\u9fff]", c["text"]):
            # translated deck: English claim words cannot match; accept a slide that cites the claim's page,
            # recorded separately so a reader can confirm it
            hits = [k + 1 for k, t in enumerate(slide_txt) if c["page"] in t[3] and t[0]]
            if hits:
                ok, how, at = True, "translated deck: cited page only (wording not checked)", hits[0]
                cross.append("%s->slide %s" % (c["id"], hits[0]))
        if not ok:
            uncovered.append(c)
        matches.append({"id": c["id"], "slide": at if ok else None, "matched_by": how if ok else "no match"})
    rep["claim_matches"] = matches
    rep["claims_total"], rep["claims_uncovered"] = len(claims), [c["id"] for c in uncovered]
    if cross:
        rep["claims_cross_language_page_match"] = cross
        add("evidence", "PASS", "translated deck: %d claim candidates matched by cited page only (%s); confirm the "
            "slide states them" % (len(cross), ", ".join(cross[:8])))
    if uncovered:
        add("evidence", "WARN", "%d of %d main-claim candidates are on no slide: %s. Put each on a slide (merge related "
            "ones; cite its page), or map it in plan.coverage {id: slide} if a slide already covers it in other words"
            % (len(uncovered), len(claims), "; ".join("%s p%s '%s'" % (c["id"], c["page"], c["text"][:70])
                                                      for c in uncovered[:6])))
    used = {}
    for i, spec in enumerate(plan_slides, 1):
        for f in (spec.get("figures") or ([spec["figure"]] if spec.get("figure") else [])):
            if f and f.get("path"):
                used.setdefault(f["path"], []).append(i)
    for pth, sl in used.items():
        if len(sl) > 1:
            add("evidence", "WARN", "the same figure %s is shown on slides %s; show each figure once and use "
                "a different figure/table or a text-only layout elsewhere" % (os.path.basename(pth), sl))
    if hard_fonts:
        add("template", "WARN", "%d text runs hard-code a font face (theme fonts preferred)" % hard_fonts)
    # render
    if "--no-render" not in sys.argv:
        r = render(pptx, os.path.dirname(pptx))
        rep["render"] = r
        for p in r["problems"]:
            add("render", "FAIL", p)
        if r.get("pdf"):
            if r.get("pdf_pages") is not None and r["pdf_pages"] != n:
                add("render", "FAIL", "PDF has %s pages, deck has %d slides" % (r["pdf_pages"], n))
            else:
                add("render", "PASS", "PDF %s (%s pages), %d PNG previews" % (r["pdf"], r.get("pdf_pages"), len(r["pngs"])))
            tc = r.get("text_collisions")
            if isinstance(tc, dict) and tc:
                add("fit", "FAIL", "rendered text overlaps other text on slides %s (e.g. %s): the box overflows in the "
                    "exported PDF; cut words or a bullet on those slides (or let the figure take less room) and rebuild"
                    % (sorted(tc), "; ".join("slide %d '%s' over '%s'" % (k, v[0][0], v[0][1]) for k, v in sorted(tc.items())[:3])))
            elif isinstance(tc, dict):
                add("fit", "PASS", "no overlapping text in the rendered PDF")
            if isinstance(r.get("text_outside_page"), list) and r["text_outside_page"]:
                add("fit", "FAIL", "rendered text runs outside the page on slides %s" % r["text_outside_page"])
            if tinfo and tinfo.get("fonts"):
                pdf_f = " ".join(f for f, _ in r.get("pdf_fonts", [])).lower().replace(" ", "")
                for k, f in tinfo["fonts"].items():
                    if f and f.lower().replace(" ", "") not in pdf_f:
                        add("render", "WARN", "theme %s font '%s' not in the PDF (substituted by the renderer: %s); "
                            "record it in the render record" % (k, f, ", ".join(sorted(set(x for x, _ in r.get("pdf_fonts", []))))[:120]))
    rep["fails"], rep["warns"] = fails, warns
    os.makedirs(WORK, exist_ok=True)
    json.dump(rep, open(os.path.join(WORK, "check_report.json"), "w"), indent=1, ensure_ascii=False)
    print("deck: %s, %d slides; FAIL %d, WARN %d" % (pptx, n, len(fails), len(warns)))
    for f in fails[:25]:
        print("FAIL", f)
    for w in warns[:20]:
        print("WARN", w)
    if rep.get("render", {}).get("pdf"):
        print("render: %s, previews in %s/preview/" % (rep["render"]["pdf"], os.path.dirname(pptx)))
    print("report: %s/check_report.json" % WORK)
    try:
        el = time.time() - int(open(os.path.join(WORK, "t0.txt")).read().strip())
        if el > 540:
            print("TIME: %d s since the run started (cap 900 s): do not fix further; run finalize.py now and record the "
                  "open WARN items as uncertainty." % el)
        else:
            print("time: %d s since start; at most one targeted fix round, then finalize.py" % el)
    except Exception:  # noqa: BLE001
        pass


if __name__ == "__main__":
    main()
