#!/usr/bin/env python3
"""tfdeck: template-faithful academic deck builder with page-level evidence map.

Subcommands (run from anywhere; state lives in /app/work/ppt):
  init    read /input, write a contract-complete skeleton result.json, profile the template
          (masters, layouts, placeholders, theme fonts/colours), digest the paper(s) with page locators,
          crop figures/tables by caption, digest any starting deck.
  build   plan (/app/work/plan.md) -> /app/output/presentation.pptx built ON the template's own layouts,
          text fitted by a size ladder, figures contain-fitted, footers/slide numbers inherited, notes,
          static checks; then PDF export (LibreOffice) + PNG previews + render checks + result.json.
  finish  wait for a still-running export, then run render checks and rewrite result.json.
Python 3 stdlib + python-pptx (required for the pptx); PyMuPDF / PIL / poppler / LibreOffice optional with fallbacks.
"""
import json, os, re, shutil, subprocess, sys, time, glob, zipfile, struct, copy, hashlib, datetime

VERSION = "tfdeck 1.2.0"
IN = os.environ.get("TFDECK_INPUT", "/input")
OUT = os.environ.get("TFDECK_OUTPUT", "/app/output")
WORK = os.environ.get("TFDECK_WORK", "/app/work")
ST = os.path.join(WORK, "ppt")
PLAN = os.path.join(WORK, "plan.md")
from delivery_contract import output_names
try:
    with open(os.path.join(IN, "case.json"), encoding="utf-8") as src:
        delivery = output_names(json.load(src), {})
except (OSError, ValueError):
    delivery = output_names({}, {})
DECK = os.path.join(OUT, delivery["pptx"])
PDF = os.path.join(OUT, delivery["pdf"])
PDF_NATIVE = os.path.join(os.path.dirname(PDF), os.path.splitext(os.path.basename(DECK))[0] + ".pdf")
RESULT = os.path.join(OUT, delivery["result"])
PREV = os.path.join(OUT, "preview")
T0 = time.time()


# ----------------------------------------------------------------- utils
def jload(p, default=None):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def jdump(obj, p):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    os.replace(tmp, p)


def run(cmd, timeout=40, env=None):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
        return r.returncode, r.stdout, r.stderr
    except FileNotFoundError:
        return 127, "", "not found: %s" % cmd[0]
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"


def have(cmd):
    return shutil.which(cmd) is not None


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 16), b""):
            h.update(b)
    return h.hexdigest()[:16]


def norm(s):
    import unicodedata
    s = unicodedata.normalize("NFKC", s).lower().replace("­", "")
    s = re.sub(r"-\s*\n\s*", "", s)
    for a_, b_ in (("–", "-"), ("—", "-"), ("−", "-"), ("‐", "-"), ("’", "'"), ("‘", "'"),
                   ("“", '"'), ("”", '"')):
        s = s.replace(a_, b_)
    s = re.sub(r"\s+", "", s)
    return re.sub(r"(?<=[a-z])-(?=[a-z])", "", s)


def cjk(s):
    return len(re.findall(r"[　-鿿＀-￯]", s))


def img_size(p):
    """(w, h) pixels via PIL or stdlib header parsing (png/jpeg/gif/bmp)."""
    try:
        from PIL import Image
        with Image.open(p) as im:
            return im.size
    except Exception:
        pass
    try:
        with open(p, "rb") as f:
            d = f.read(65536)
        if d[:8] == b"\x89PNG\r\n\x1a\n":
            return struct.unpack(">II", d[16:24])
        if d[:6] in (b"GIF87a", b"GIF89a"):
            return struct.unpack("<HH", d[6:10])
        if d[:2] == b"BM":
            w, h = struct.unpack("<ii", d[18:26]); return w, abs(h)
        if d[:2] == b"\xff\xd8":
            i = 2
            while i < len(d):
                if d[i] != 0xFF:
                    i += 1; continue
                m = d[i + 1]
                if m in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    h, w = struct.unpack(">HH", d[i + 5:i + 9]); return w, h
                i += 2 + struct.unpack(">H", d[i + 2:i + 4])[0]
    except Exception:
        pass
    return None


def state():
    return jload(os.path.join(ST, "state.json"), {}) or {}


def save_state(s):
    jdump(s, os.path.join(ST, "state.json"))


def import_pptx():
    """python-pptx if importable (never installs anything); None -> stdlib writer (ooxml_lite)."""
    if os.environ.get("TFDECK_FORCE_LITE"):
        return None
    try:
        import pptx  # noqa
        return pptx
    except Exception:
        return None


def lite():
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import ooxml_lite
    return ooxml_lite


# ----------------------------------------------------------------- inputs
def find_inputs():
    files = []
    for root, _, fs in os.walk(IN):
        for f in fs:
            files.append(os.path.join(root, f))
    case = jload(os.path.join(IN, "case.json"), {}) or {}
    material = {}
    for cand in [case.get("material"), case.get("material_json"), "material.json"]:
        if isinstance(cand, str) and os.path.exists(os.path.join(IN, cand)):
            material = jload(os.path.join(IN, cand), {}) or {}
            break
    if isinstance(case.get("material"), dict):
        material = case["material"]
    pptxs = [f for f in files if f.lower().endswith((".pptx", ".potx", ".ppt"))]
    pdfs = [f for f in files if f.lower().endswith(".pdf")]
    imgs = [f for f in files if f.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".bmp", ".svg", ".emf", ".tif", ".tiff"))]
    texts = [f for f in files if f.lower().endswith((".md", ".txt", ".tex", ".csv", ".docx", ".html")) and not f.endswith("task.md")]
    jsons = [f for f in files if f.lower().endswith(".json") and os.path.basename(f) not in ("case.json",)]
    workorder = {}
    wo_path = None
    for f in jsons:
        b = os.path.basename(f).lower()
        if "workorder" in b or "work_order" in b or "work-order" in b or ("slide" in b and "order" in b):
            workorder = jload(f, {}) or {}; wo_path = f
    blob = json.dumps([case, material, workorder], ensure_ascii=False).lower()

    def role_of(p):
        b = os.path.basename(p).lower()
        for k, v in list(workorder.items()) + list(material.items()) + list(case.items()):
            if isinstance(v, str) and v and os.path.basename(v).lower() == b:
                kk = k.lower()
                if "template" in kk or "模板" in kk:
                    return "template"
                if "start" in kk or "deck" in kk or "draft" in kk or "source_deck" in kk or "old" in kk:
                    return "starting"
        if any(t in b for t in ("template", "模板", "master", ".potx")):
            return "template"
        if any(t in b for t in ("start", "draft", "old", "original", "deck", "初稿", "旧")):
            return "starting"
        return None
    template = starting = None
    for p in pptxs:
        r = role_of(p)
        if r == "template" and not template:
            template = p
        elif r == "starting" and not starting:
            starting = p
    rest = [p for p in pptxs if p not in (template, starting)]
    if not template and rest:
        template = rest.pop(0)
    papers = [p for p in pdfs]
    return dict(case=case, material=material, workorder=workorder, workorder_path=wo_path, template=template,
                starting=starting, extra_pptx=rest, papers=papers, images=imgs, texts=texts, files=files, blob=blob)


def contract_fields(case):
    oc = case.get("output_contract") or case.get("outputs") or []
    if isinstance(oc, dict):
        keys = list(oc.keys())
    elif isinstance(oc, list):
        keys = [k if isinstance(k, str) else (k.get("name") or k.get("field") or str(k)) for k in oc]
    elif isinstance(oc, str):
        keys = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", oc)
    else:
        keys = []
    if "case_id" not in keys:
        keys.insert(0, "case_id")
    return keys


# ----------------------------------------------------------------- template profile
PH_ROLE = {"TITLE": "title", "CENTER_TITLE": "title", "SUBTITLE": "subtitle", "BODY": "body", "OBJECT": "body",
           "PICTURE": "picture", "DATE": "date", "FOOTER": "footer", "SLIDE_NUMBER": "sldnum", "TABLE": "table",
           "CHART": "chart", "VERTICAL_BODY": "vbody", "VERTICAL_TITLE": "vtitle", "VERTICAL_OBJECT": "vbody"}


def ph_kind(ph):
    try:
        t = str(ph.placeholder_format.type).split(".")[-1].split(" ")[0]
    except Exception:
        t = "BODY"
    return PH_ROLE.get(t, t.lower())


def theme_info(prs):
    from lxml import etree
    ns = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
    out = {}
    try:
        master = prs.slide_masters[0]
        for rel in master.part.rels.values():
            if rel.reltype.endswith("/theme"):
                root = etree.fromstring(rel.target_part.blob)
                out["theme_name"] = root.get("name")
                for tag in ("majorFont", "minorFont"):
                    f = root.find(".//a:fontScheme/a:" + tag, ns)
                    if f is not None:
                        out[tag] = {k: (f.find("a:" + k, ns).get("typeface") if f.find("a:" + k, ns) is not None else "")
                                    for k in ("latin", "ea", "cs")}
                cs = root.find(".//a:clrScheme", ns)
                cols = {}
                if cs is not None:
                    for el in cs:
                        tag = el.tag.split("}")[1]
                        c = el[0] if len(el) else None
                        cols[tag] = (c.get("val") or c.get("lastClr")) if c is not None else None
                out["colors"] = cols
    except Exception as e:
        out["error"] = str(e)
    return out


def master_text_sizes(prs):
    """Inherited level-1 sizes (pt) for title and body from the master txStyles."""
    ns = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main",
          "p": "http://schemas.openxmlformats.org/presentationml/2006/main"}
    res = {"title": 44.0, "body": 28.0}
    try:
        el = prs.slide_masters[0]._element
        for key, path in (("title", "p:txStyles/p:titleStyle/a:lvl1pPr/a:defRPr"),
                          ("body", "p:txStyles/p:bodyStyle/a:lvl1pPr/a:defRPr")):
            d = el.find(path, ns)
            if d is not None and d.get("sz"):
                res[key] = int(d.get("sz")) / 100.0
    except Exception:
        pass
    return res


def ph_inherited_size(ph, kind, master_sizes):
    """Placeholder lstStyle lvl1 size on the layout, else master default."""
    try:
        ns = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
        d = ph._element.find(".//a:lstStyle/a:lvl1pPr/a:defRPr", ns)
        if d is not None and d.get("sz"):
            return int(d.get("sz")) / 100.0
        d = ph._element.find(".//a:p/a:pPr/../a:r/a:rPr", ns)
    except Exception:
        pass
    return master_sizes["title" if kind == "title" else "body"]


def profile_template_lite(path):
    L = lite()
    pkg = L.Pkg(path)
    W, H = pkg.slide_size()
    ms = pkg.master_sizes()
    layouts = []
    for l in pkg.layouts():
        phs = [{"idx": p["idx"], "kind": p["kind"], "name": p["name"], "box": p["box"],
                "size_pt": (p["size_pt"] or ms["title" if p["kind"] == "title" else "body"]) if p["kind"] in ("title", "body", "subtitle") else None}
               for p in l["placeholders"]]
        layouts.append({"master": l["master"], "index": l["index"], "name": l["name"], "placeholders": phs})
    prof = {"path": path, "sha": sha(path), "slide_width": W, "slide_height": H,
            "aspect": "16:9" if abs(W / H - 16 / 9) < 0.02 else ("4:3" if abs(W / H - 4 / 3) < 0.02 else "%.3f" % (W / H)),
            "masters": len(pkg.masters()), "layouts": layouts, "master_placeholders": pkg.master_placeholder_kinds(),
            "theme": pkg.theme_info(), "master_sizes": ms, "template_slides": len(pkg.slide_parts()), "reader": "ooxml_lite"}
    prof["roles"] = choose_roles(layouts)
    return prof


def profile_template(path):
    pptx = import_pptx()
    if pptx is None:
        return profile_template_lite(path)
    from pptx import Presentation
    prs = Presentation(path)
    W, H = prs.slide_width, prs.slide_height
    ms = master_text_sizes(prs)
    layouts = []
    for mi, master in enumerate(prs.slide_masters):
        for li, lay in enumerate(master.slide_layouts):
            phs = []
            for ph in lay.placeholders:
                k = ph_kind(ph)
                try:
                    box = [ph.left, ph.top, ph.width, ph.height]
                except Exception:
                    box = None
                phs.append({"idx": ph.placeholder_format.idx, "kind": k, "name": ph.name,
                            "box": box, "size_pt": ph_inherited_size(ph, k, ms) if k in ("title", "body", "subtitle") else None})
            layouts.append({"master": mi, "index": li, "name": lay.name, "placeholders": phs})
    master_ph = [ph_kind(p) for p in prs.slide_masters[0].placeholders]
    prof = {"path": path, "sha": sha(path), "slide_width": W, "slide_height": H,
            "aspect": "16:9" if abs(W / H - 16 / 9) < 0.02 else ("4:3" if abs(W / H - 4 / 3) < 0.02 else "%.3f" % (W / H)),
            "masters": len(prs.slide_masters), "layouts": layouts, "master_placeholders": master_ph,
            "theme": theme_info(prs), "master_sizes": ms, "template_slides": len(prs.slides)}
    prof["roles"] = choose_roles(layouts)
    return prof


def choose_roles(layouts):
    def kinds(l):
        return [p["kind"] for p in l["placeholders"]]

    def nm(l):
        return (l["name"] or "").lower()
    roles = {}
    cand = {r: [] for r in ("title", "section", "content", "two", "figure", "title_only", "closing")}
    for l in layouts:
        k = kinds(l); n = nm(l)
        body = k.count("body"); has_t = "title" in k
        if "subtitle" in k or any(w in n for w in ("title slide", "cover", "封面", "标题幻灯片", "首页")):
            cand["title"].append((0 if "subtitle" in k else 1, l["index"]))
        if any(w in n for w in ("section", "节", "章节", "divider", "过渡")):
            cand["section"].append((0, l["index"]))
        if has_t and body == 1 and "picture" not in k and not any(w in n for w in ("caption", "说明", "vertical", "竖排", "section", "节")):
            cand["content"].append((0 if any(w in n for w in ("content", "内容", "text", "正文")) else 1, l["index"]))
        if has_t and body >= 2 and not any(w in n for w in ("comparison", "对比", "vertical")):
            cand["two"].append((0 if body == 2 else 1, l["index"]))
        if "picture" in k:
            cand["figure"].append((0 if has_t else 1, l["index"]))
        if has_t and body == 0 and "picture" not in k and "subtitle" not in k:
            cand["title_only"].append((0, l["index"]))
        if any(w in n for w in ("end", "closing", "thank", "结束", "致谢", "结语")):
            cand["closing"].append((0, l["index"]))
    for r, c in cand.items():
        roles[r] = sorted(c)[0][1] if c else None
    fb = {}
    if roles["content"] is None:
        roles["content"] = roles["two"] if roles["two"] is not None else roles["title_only"]
        fb["content"] = "no single-body layout; using %s" % roles["content"]
    if roles["title"] is None:
        roles["title"] = roles["section"] if roles["section"] is not None else roles["content"]
        fb["title"] = "no title layout; using layout %s" % roles["title"]
    if roles["section"] is None:
        roles["section"] = roles["title_only"] if roles["title_only"] is not None else roles["title"]
        fb["section"] = "no section layout; using layout %s" % roles["section"]
    if roles["figure"] is None:
        roles["figure"] = roles["title_only"] if roles["title_only"] is not None else roles["content"]
        fb["figure"] = "no picture-placeholder layout; figure placed in the content area of layout %s (explicit fallback)" % roles["figure"]
    if roles["two"] is None:
        fb["two"] = "no two-content layout; text+figure slides use the content layout with the body narrowed (override recorded)"
    if roles["title_only"] is None:
        roles["title_only"] = roles["content"]
    if roles["closing"] is None:
        roles["closing"] = roles["content"]
    roles["_fallbacks"] = fb
    return roles


# ----------------------------------------------------------------- source digest
CAP_RE = re.compile(r"^\s*((?:Fig(?:ure)?|FIG(?:URE)?|Table|TABLE|Tab\.|Extended Data Fig\.?|Supplementary Fig(?:ure)?\.?)\s*\.?\s*S?\d+[a-z]?|(?:Table|TABLE|Tab\.)\s*S?[IVX]{1,5}|[图表]\s*S?\d+)[\s.:：|]")
ROMAN = {"I": 1, "V": 5, "X": 10}


def roman(r):
    tot = 0
    for i, ch in enumerate(r):
        v = ROMAN[ch]
        tot += -v if i + 1 < len(r) and ROMAN[r[i + 1]] > v else v
    return tot


def cap_id(label):
    l = label.strip()
    m = re.search(r"S?\d+[a-z]?", l)
    if m:
        n = m.group(0)
    else:
        rm = re.search(r"(S?)([IVX]{1,5})\b", l)
        n = rm.group(1) + str(roman(rm.group(2)))
    if re.match(r"(?i)tab|\u8868", l):
        return "tab" + n.lower(), "Table " + (n if m else l.split()[-1])
    return "fig" + n.lower(), "Fig. " + n


FLAT_POWERS = set()  # flattened forms ("107") of exponents recovered as "10^7", filled while reading PDFs


def page_text_sup(pg):
    """Page text like get_text("text"), but a raised/smaller span right after a digit is written as an exponent:
    "10" + superscript "7" -> "10^7" (PDF text otherwise flattens it to "107")."""
    d = pg.get_text("dict")
    lines_out = []
    for b in d.get("blocks", []):
        if b.get("type") != 0:
            continue
        for l in b.get("lines", []):
            spans = l.get("spans", [])
            if not spans:
                continue
            maxs = max(sp["size"] for sp in spans)
            bases = [sp["bbox"][3] for sp in spans if sp["size"] >= maxs * 0.95]
            base = max(bases) if bases else None
            txt = ""
            for sp in spans:
                t = sp["text"]
                small = sp["size"] < maxs * 0.85
                raised = bool(sp.get("flags", 0) & 1) or (small and base is not None and sp["bbox"][3] < base - sp["size"] * 0.2)
                if raised and re.fullmatch(r"\s*[-\u2212\u2013]?\d{1,3}\s*", t) and re.search(r"\d\s*$", txt):
                    m = re.search(r"(\d+)\s*$", txt)
                    e = t.strip().replace("\u2212", "-").replace("\u2013", "-")
                    FLAT_POWERS.add(m.group(1) + e.lstrip("-"))
                    txt = txt.rstrip() + "^" + e
                else:
                    txt += t
            lines_out.append(txt)
    return "\n".join(lines_out) + "\n"


FLAT_POWERS = set()  # flattened forms ("107") of exponents recovered as "10^7", filled while reading PDFs


def page_text_sup(pg):
    """Page text like get_text("text"), but a raised/smaller span right after a digit is written as an exponent:
    "10" + superscript "7" -> "10^7" (PDF text otherwise flattens it to "107")."""
    d = pg.get_text("dict")
    lines_out = []
    for b in d.get("blocks", []):
        if b.get("type") != 0:
            continue
        for l in b.get("lines", []):
            spans = l.get("spans", [])
            if not spans:
                continue
            maxs = max(sp["size"] for sp in spans)
            bases = [sp["bbox"][3] for sp in spans if sp["size"] >= maxs * 0.95]
            base = max(bases) if bases else None
            txt = ""
            for sp in spans:
                t = sp["text"]
                small = sp["size"] < maxs * 0.85
                raised = bool(sp.get("flags", 0) & 1) or (small and base is not None and sp["bbox"][3] < base - sp["size"] * 0.2)
                if raised and re.fullmatch(r"\s*[-\u2212\u2013]?\d{1,3}\s*", t) and re.search(r"\d\s*$", txt):
                    m = re.search(r"(\d+)\s*$", txt)
                    e = t.strip().replace("\u2212", "-").replace("\u2013", "-")
                    FLAT_POWERS.add(m.group(1) + e.lstrip("-"))
                    txt = txt.rstrip() + "^" + e
                else:
                    txt += t
            lines_out.append(txt)
    return "\n".join(lines_out) + "\n"


def pdf_pages_text(pdf):
    pages = []
    try:
        import fitz
        doc = fitz.open(pdf)
        for pg in doc:
            try:
                pages.append(page_text_sup(pg))
            except Exception:
                pages.append(pg.get_text("text"))
        return pages, "pymupdf (superscripts kept as ^)"
    except Exception:
        pass
    if have("pdftotext"):
        rc, out, _ = run(["pdftotext", "-layout", pdf, "-"], timeout=50)
        if rc == 0:
            return out.split("\f")[:-1] if out.endswith("\f") else out.split("\f"), "pdftotext"
    return [], "none"


def paragraphs(page_text):
    lines = [l.rstrip() for l in page_text.split("\n")]
    paras, cur = [], []
    for l in lines:
        if not l.strip():
            if cur:
                paras.append(" ".join(cur)); cur = []
            continue
        if CAP_RE.match(l) and cur:
            paras.append(" ".join(cur)); cur = []
        cur.append(l.strip())
        if len(" ".join(cur)) > 900:
            paras.append(" ".join(cur)); cur = []
    if cur:
        paras.append(" ".join(cur))
    return [re.sub(r"\s+", " ", p).strip() for p in paras if p.strip()]


def is_prose(text):
    t = (text or "").strip()
    if len(t) < 120:
        return False
    lines = [l for l in t.split("\n") if l.strip()]
    digits = sum(ch.isdigit() for ch in t) / float(len(t))
    return digits < 0.12 and len(t) / max(1, len(lines)) > 40


def grow_region(fitz, cap, col, gfx, blocks, direction, gap=24, is_tab=False):
    """Grow a region from the caption edge over graphics and non-prose text, stopping at prose or a big gap."""
    items = []
    for g in gfx:
        if g.intersects(col) and g.width * g.height < col.width * col.height * 0.9:
            items.append((fitz.Rect(g), "g"))
    for b in blocks:
        r = fitz.Rect(b[:4]); t = (b[4] or "").strip()
        if r == cap or not r.intersects(col) or not t:
            continue
        if re.fullmatch(r"\d{1,4}", t) and (r.y0 < col.height * 0.08 or r.y1 > col.height * 0.92):
            continue  # running page number, not a figure label
        items.append((r, "p" if (is_prose(t) or CAP_RE.match(t)) else "t"))
    if direction == "up":
        items = [it for it in items if it[0].y1 <= cap.y0 + 3]
        items.sort(key=lambda it: -it[0].y1)
    else:
        items = [it for it in items if it[0].y0 >= cap.y1 - 3]
        items.sort(key=lambda it: it[0].y0)
    region, front, score = None, (cap.y0 if direction == "up" else cap.y1), 0.0
    used, barrier, changed = set(), None, True
    while changed:
        changed = False
        for i, (r, kind) in enumerate(items):
            if i in used:
                continue
            if barrier is not None and ((direction == "up" and r.y0 < barrier - 1) or (direction == "down" and r.y1 > barrier + 1)):
                continue
            near = (r.y1 >= front - gap) if direction == "up" else (r.y0 <= front + gap)
            if not near:
                continue
            if kind == "t" and not is_tab:
                # figures: short text only as labels touching existing artwork
                if region is None or not r.intersects(fitz.Rect(region.x0 - 15, region.y0 - 15, region.x1 + 15, region.y1 + 15)):
                    continue
            used.add(i); changed = True
            if kind == "p":  # adjacent prose ends the region in this direction
                barrier = r.y1 if direction == "up" else r.y0
                continue
            region = fitz.Rect(r) if region is None else region | r
            front = min(front, r.y0) if direction == "up" else max(front, r.y1)
            if is_tab:
                score += r.width * r.height * (0.15 if kind == "g" else 1.0)
            else:
                score += r.width * r.height * (1.0 if kind == "g" else 0.3)
    if region is None or region.height < 15 or region.width < 30:
        return None, 0.0
    if direction == "up":
        region.y1 = min(region.y1, cap.y0)
    else:
        region.y0 = max(region.y0, cap.y1)
    return region, score



def facing_graphic(fitz, doc, pidx, cap_y, own_label):
    """Journals often print a figure caption on the page facing the artwork. Return (page_index, rect) of the
    caption-less graphics block on the previous page (caption in the top half) or next page (else), or None."""
    H0 = doc[pidx].rect.height
    order = (pidx - 1, pidx + 1) if cap_y < 0.5 * H0 else (pidx + 1, pidx - 1)
    for pj in order:
        if not (0 <= pj < len(doc)):
            continue
        pg = doc[pj]
        W, H = pg.rect.width, pg.rect.height
        caps = [b for b in pg.get_text("blocks") if CAP_RE.match((b[4] or "").strip()) and len((b[4] or "").split()) >= 6]
        if any(cap_id(CAP_RE.match(b[4].strip()).group(1))[0] != own_label for b in caps):
            continue
        rs = []
        try:
            rs += [fitz.Rect(i["bbox"]) for i in pg.get_image_info()]
        except Exception:
            pass
        try:
            rs += [fitz.Rect(d["rect"]) for d in pg.get_drawings()]
        except Exception:
            pass
        rs = [r for r in rs if r.width >= 20 and r.height >= 20 and r.y0 > 0.04 * H and r.y1 < 0.96 * H
              and (r.width < 0.98 * W or r.height < 0.98 * H)]
        if not rs:
            continue
        u = fitz.Rect(rs[0])
        for r in rs[1:]:
            u |= r
        u = fitz.Rect(u.x0 - 4, u.y0 - 4, u.x1 + 4, u.y1 + 4) & pg.rect
        covered = 0
        step = 6.0
        nx, ny = max(1, int(u.width / step)), max(1, int(u.height / step))
        for i in range(nx):
            x = u.x0 + (i + 0.5) * step
            for j in range(ny):
                y = u.y0 + (j + 0.5) * step
                if any(r.x0 <= x <= r.x1 and r.y0 <= y <= r.y1 for r in rs):
                    covered += 1
        if u.width * u.height >= 0.2 * W * H and u.width > 0.3 * W and covered > 0.25 * nx * ny:
            return pj, u
    return None


def _use_facing(fitz, doc, pno, cap, own, fid, label, txt, figs, figdir):
    """Crop the figure from the facing page when the caption page holds no artwork for it. True when done."""
    alt = facing_graphic(fitz, doc, pno - 1, cap.y0, own)
    if alt is None:
        return False
    pj, region = alt
    out = os.path.join(figdir, fid + ".png")
    try:
        doc[pj].get_pixmap(clip=region, dpi=200).save(out)
    except Exception:
        return False
    figs[fid] = {"id": fid, "label": label, "page": pj + 1, "caption_page": pno, "caption": re.sub(r"\s+", " ", txt)[:400],
                 "file": out, "bbox_pt": [round(v, 1) for v in region],
                 "method": "graphics block on the page facing the caption (caption on p.%d)" % pno,
                 "text_inside": re.sub(r"\s+", " ", doc[pj].get_textbox(region) or "").strip()[:160], "suspect": ""}
    return True


def _gfx_cover(region, gfx, step=6.0):
    """Fraction of the region covered by image/drawing boxes (grid sample)."""
    rs = [g for g in gfx if g.intersects(region) and g.width >= 12 and g.height >= 12]
    nx, ny = max(1, int(region.width / step)), max(1, int(region.height / step))
    hit = 0
    for i in range(nx):
        x = region.x0 + (i + 0.5) * step
        for j in range(ny):
            y = region.y0 + (j + 0.5) * step
            if any(r.x0 <= x <= r.x1 and r.y0 <= y <= r.y1 for r in rs):
                hit += 1
    return hit / float(nx * ny)

def crop_figures(pdf, tag, figdir):
    """Crop figure/table regions next to their captions (PyMuPDF), else whole-page renders (pdftoppm)."""
    figs = {}
    try:
        import fitz
        doc = fitz.open(pdf)
    except Exception:
        doc = None
    if doc is not None:
        for pno, pg in enumerate(doc, 1):
            blocks = pg.get_text("blocks")
            W, H = pg.rect.width, pg.rect.height
            gfx = [fitz.Rect(r["bbox"]) if isinstance(r, dict) else fitz.Rect(r) for r in []]
            try:
                for info in pg.get_image_info():
                    gfx.append(fitz.Rect(info["bbox"]))
            except Exception:
                pass
            try:
                for d in pg.get_drawings():
                    r = fitz.Rect(d["rect"])
                    if r.width > 2 or r.height > 2:
                        gfx.append(r)
            except Exception:
                pass
            for b in blocks:
                txt = (b[4] or "").strip()
                m = CAP_RE.match(txt)
                if not m:
                    continue
                fid, label = cap_id(m.group(1))
                if tag:
                    fid = tag + "-" + fid
                if fid in figs:
                    continue
                cap = fitz.Rect(b[:4])
                is_tab = fid.split("-")[-1].startswith("tab")
                col = fitz.Rect(0, 0, W, H)
                if cap.width < W * 0.55 and not (cap.x0 < W * 0.45 and cap.x1 > W * 0.55):  # two-column page: caption column
                    col = fitz.Rect(0, 0, W / 2, H) if cap.x1 <= W * 0.55 else fitz.Rect(W / 2, 0, W, H)
                cands = []
                for direction in (("up", "down") if not is_tab else ("up", "down")):
                    reg, score = grow_region(fitz, cap, col, gfx, blocks, direction, is_tab=is_tab)
                    if reg is not None:
                        cands.append((score, direction, reg))
                own = cap_id(m.group(1))[0]
                if not cands:
                    if not is_tab and _use_facing(fitz, doc, pno, cap, own, fid, label, txt, figs, figdir):
                        continue
                    continue
                cands.sort(key=lambda c: -c[0])
                if not is_tab:
                    up = [c for c in cands if c[1] == "up"]
                    if up and up[0][0] >= 0.25 * cands[0][0]:
                        cands = up  # figures: caption normally sits below the artwork
                score, direction, region = cands[0]
                for x in blocks:  # never swallow running prose of the neighbouring column
                    xr = fitz.Rect(x[:4])
                    if is_prose(x[4] or "") and xr.y0 < region.y1 - 2 and xr.y1 > region.y0 + 2:
                        if xr.x1 <= cap.x0 + 5 and xr.x1 > region.x0:
                            region.x0 = xr.x1 + 4
                        elif xr.x0 >= cap.x1 - 5 and xr.x0 < region.x1:
                            region.x1 = xr.x0 - 4
                try:  # word-level trim: glyphs of neighbouring-column prose that the block boxes missed
                    prose_blocks = {i for i, x in enumerate(blocks) if is_prose(x[4] or "")}
                    for wd in pg.get_text("words"):
                        if wd[5] in prose_blocks and wd[3] > region.y0 + 2 and wd[1] < region.y1 - 2:
                            if wd[2] <= cap.x0 + 5 and wd[2] > region.x0 and wd[0] < region.x0 + region.width * 0.25:
                                region.x0 = wd[2] + 4  # survives the 3 pt padding below
                            elif wd[0] >= cap.x1 - 5 and wd[0] < region.x1 and wd[2] > region.x1 - region.width * 0.25:
                                region.x1 = wd[0] - 4
                except Exception:
                    pass
                region = region & fitz.Rect(0, 0, W, H)
                if not is_tab:
                    rin = re.sub(r"\s+", " ", pg.get_textbox(region) or "").strip() if not region.is_empty else ""
                    if (region.is_empty or region.height < 60 or region.width * region.height < 0.06 * W * H or (is_prose(rin) and _gfx_cover(region, gfx) < 0.12)) \
                            and _use_facing(fitz, doc, pno, cap, own, fid, label, txt, figs, figdir):
                        continue
                if region.is_empty or region.width < 30 or region.height < 15:
                    continue
                region = fitz.Rect(region.x0 - 3, region.y0 - 3, region.x1 + 3, region.y1 + 3) & pg.rect
                if direction == "up":
                    region.y1 = min(region.y1, cap.y0 - 1)  # never show a sliver of the caption itself
                else:
                    region.y0 = max(region.y0, cap.y1 + 1)
                out = os.path.join(figdir, fid + ".png")
                try:
                    pix = pg.get_pixmap(clip=region, dpi=200)
                    pix.save(out)
                except Exception:
                    continue
                inside = re.sub(r"\s+", " ", pg.get_textbox(region) or "").strip()
                bb = [round(v, 1) for v in region]
                dup = [k for k, v in figs.items() if v.get("bbox_pt") == bb]
                figs[fid] = {"id": fid, "label": label, "page": pno, "caption": re.sub(r"\s+", " ", txt)[:400],
                             "file": out, "bbox_pt": bb, "method": "pymupdf caption-anchored crop (%s of caption)" % ("above" if direction == "up" else "below"),
                             "text_inside": inside[:160], "suspect": ("same region as %s" % dup[0]) if dup else ("contains prose" if is_prose(inside) else "")}
        return figs
    # fallback: caption text via pdftotext, whole-page render
    pages, _ = pdf_pages_text(pdf)
    for pno, t in enumerate(pages, 1):
        for para in paragraphs(t):
            m = CAP_RE.match(para)
            if not m:
                continue
            fid, label = cap_id(m.group(1))
            if tag:
                fid = tag + "-" + fid
            if fid in figs:
                continue
            out = os.path.join(figdir, "%s.png" % fid)
            if have("pdftoppm"):
                run(["pdftoppm", "-png", "-r", "110", "-f", str(pno), "-l", str(pno), "-singlefile", pdf, out[:-4]], timeout=30)
            if os.path.exists(out):
                figs[fid] = {"id": fid, "label": label, "page": pno, "caption": para[:400], "file": out,
                             "bbox_pt": None, "method": "whole-page render (no PyMuPDF): crop not possible"}
    return figs


def digest_starting_lite(path, mediadir):
    L = lite()
    pkg = L.Pkg(path)
    W, H = pkg.slide_size()
    slides = []
    for i, sp in enumerate(pkg.slide_parts(), 1):
        d = L.slide_texts(pkg, sp)
        pics = []
        for mp in d["pictures"]:
            ext = os.path.splitext(mp)[1].lstrip(".") or "png"
            fn = os.path.join(mediadir, "sd%d-%d.%s" % (i, len(pics) + 1, ext))
            open(fn, "wb").write(pkg.parts[mp])
            pics.append({"id": "sd%d-%d" % (i, len(pics) + 1), "file": fn})
        slides.append({"slide": i, "id": "sd%d" % i, "layout": d["layout"], "title": d["title"], "text": d["text"],
                       "direct_formatting": d["fonts"], "pictures": pics, "notes": d["notes"]})
    return {"path": path, "sha": sha(path), "slides": slides, "slide_count": len(slides), "aspect": "%.3f" % (W / H)}


def digest_starting(path, mediadir):
    if import_pptx() is None:
        return digest_starting_lite(path, mediadir)
    from pptx import Presentation
    prs = Presentation(path)
    slides = []
    for i, s in enumerate(prs.slides, 1):
        texts, fonts, pics = [], set(), []
        for shp in s.shapes:
            if shp.has_text_frame:
                for p in shp.text_frame.paragraphs:
                    t = "".join(r.text for r in p.runs).strip()
                    if t:
                        texts.append(("  " * p.level) + t)
                    for r in p.runs:
                        if r.font.name:
                            fonts.add(r.font.name)
                        if r.font.size:
                            fonts.add("%spt" % r.font.size.pt)
            if shp.shape_type == 13 or getattr(shp, "image", None) is not None:
                try:
                    im = shp.image
                    fn = os.path.join(mediadir, "sd%d-%d.%s" % (i, len(pics) + 1, im.ext))
                    open(fn, "wb").write(im.blob)
                    pics.append({"id": "sd%d-%d" % (i, len(pics) + 1), "file": fn})
                except Exception:
                    pass
        notes = ""
        try:
            if s.has_notes_slide:
                notes = s.notes_slide.notes_text_frame.text
        except Exception:
            pass
        title = ""
        try:
            title = s.shapes.title.text if s.shapes.title is not None else ""
        except Exception:
            pass
        slides.append({"slide": i, "id": "sd%d" % i, "layout": s.slide_layout.name, "title": title, "text": texts,
                       "direct_formatting": sorted(fonts), "pictures": pics, "notes": notes})
    return {"path": path, "sha": sha(path), "slides": slides, "slide_count": len(slides),
            "aspect": "%.3f" % (prs.slide_width / prs.slide_height)}


def cmd_init(args):
    os.makedirs(ST, exist_ok=True); os.makedirs(OUT, exist_ok=True)
    figdir = os.path.join(ST, "figs"); os.makedirs(figdir, exist_ok=True)
    inp = find_inputs()
    case = inp["case"]
    fields = contract_fields(case)
    st = {"fields": fields, "case_id": case.get("case_id", "unknown"), "template": inp["template"],
          "starting": inp["starting"], "papers": inp["papers"], "workorder": inp["workorder"],
          "workorder_path": inp["workorder_path"], "exceptions": [], "t_init": time.strftime("%Y-%m-%dT%H:%M:%S")}
    exc = st["exceptions"]
    # skeleton result first (cap-safe)
    skel = {k: "pending: not yet built" for k in fields}
    skel["case_id"] = st["case_id"]; skel["status"] = "partial"
    if os.path.exists(RESULT) is False:
        jdump(skel, RESULT)
    pptx = import_pptx()
    st["writer"] = "python-pptx" if pptx is not None else "ooxml_lite (stdlib zipfile/xml; python-pptx not importable)"
    prof = None
    if not inp["template"]:
        exc.append({"type": "template_missing", "detail": "no .pptx/.potx template found under /input; the deck will use python-pptx's default master (NOT the requested template)"})
    else:
        try:
            prof = profile_template(inp["template"])
        except Exception as e:
            exc.append({"type": "template_unreadable", "detail": "%s: %s" % (inp["template"], e)})
    st["profile"] = prof
    if prof:
        jdump(prof, os.path.join(ST, "template_profile.json"))
    # sources
    sources, figs = [], {}
    digest_parts, cur = [], ""
    multi = len(inp["papers"]) > 1
    for k, pdf in enumerate(inp["papers"]):
        tag = ("d%d" % (k + 1)) if multi else ""
        pages, how = pdf_pages_text(pdf)
        if not pages or sum(len(p.strip()) for p in pages) < 200:
            exc.append({"type": "pdf_no_text", "detail": "%s has no text layer (%s); OCR needed" % (pdf, how)})
            if have("tesseract") and have("pdftoppm"):
                pages = []
                for pno in range(1, 40):
                    base = os.path.join(ST, "ocr_%s_%d" % (k, pno))
                    rc, _, _ = run(["pdftoppm", "-png", "-r", "150", "-f", str(pno), "-l", str(pno), "-singlefile", pdf, base], timeout=20)
                    if rc != 0 or not os.path.exists(base + ".png"):
                        break
                    rc, o, _ = run(["tesseract", base + ".png", "-", "-l", "eng+chi_sim"], timeout=40)
                    pages.append(o)
                    if time.time() - T0 > 45:
                        break
                how = "tesseract OCR (partial)" if pages else how
        src = {"id": tag or "paper", "path": pdf, "sha": sha(pdf), "pages": len(pages), "extractor": how, "paras": {}}
        for pno, t in enumerate(pages, 1):
            for n, para in enumerate(paragraphs(t), 1):
                pid = "%sp%d.%d" % ((tag + "-") if tag else "", pno, n)
                src["paras"][pid] = para
                line = "[%s] %s\n" % (pid, para)
                if len(cur) + len(line) > 6800:
                    digest_parts.append(cur); cur = ""
                cur += line
        try:
            f = crop_figures(pdf, tag, figdir) if (time.time() - T0) < 40 else {}
        except Exception as e:
            f = {}; exc.append({"type": "figure_crop_failed", "detail": str(e)[:200]})
        figs.update(f)
        sources.append(src)
    for t in inp["texts"]:
        try:
            if t.lower().endswith(".docx"):
                with zipfile.ZipFile(t) as z:
                    x = z.read("word/document.xml").decode("utf8", "ignore")
                txt = re.sub(r"<w:p[ >].*?</w:p>", lambda m: re.sub(r"<[^>]+>", "", m.group(0)) + "\n", x)
                txt = re.sub(r"<[^>]+>", "", txt)
            else:
                txt = open(t, encoding="utf-8", errors="ignore").read()
        except Exception:
            continue
        tag = re.sub(r"[^a-z0-9]", "", os.path.basename(t).lower())[:10] or "txt"
        src = {"id": tag, "path": t, "sha": sha(t), "pages": None, "extractor": "text", "paras": {}}
        for n, para in enumerate([p for p in re.split(r"\n\s*\n", txt) if p.strip()], 1):
            pid = "%s-s%d" % (tag, n)
            src["paras"][pid] = re.sub(r"\s+", " ", para).strip()[:1200]
            line = "[%s] %s\n" % (pid, src["paras"][pid])
            if len(cur) + len(line) > 6800:
                digest_parts.append(cur); cur = ""
            cur += line
        sources.append(src)
    for im in inp["images"]:
        fid = "img-" + re.sub(r"[^A-Za-z0-9]+", "_", os.path.splitext(os.path.basename(im))[0])[:30]
        figs[fid] = {"id": fid, "label": os.path.basename(im), "page": None, "caption": "input image " + os.path.relpath(im, IN),
                     "file": im, "bbox_pt": None, "method": "input file"}
    if cur:
        digest_parts.append(cur)
    for old in glob.glob(os.path.join(ST, "digest_*.md")):
        os.remove(old)
    for i, d in enumerate(digest_parts, 1):
        open(os.path.join(ST, "digest_%02d.md" % i), "w", encoding="utf-8").write(d)
    sd = None
    if inp["starting"]:
        try:
            sd = digest_starting(inp["starting"], figdir)
            for s in sd["slides"]:
                for p in s["pictures"]:
                    figs[p["id"]] = {"id": p["id"], "label": "starting deck slide %d picture" % s["slide"], "page": None,
                                     "caption": "picture from starting-deck slide %d (%s)" % (s["slide"], s["title"]),
                                     "file": p["file"], "bbox_pt": None, "method": "extracted from starting deck"}
            jdump(sd, os.path.join(ST, "starting_deck.json"))
        except Exception as e:
            exc.append({"type": "starting_deck_unreadable", "detail": str(e)[:200]})
    for f in figs.values():
        sz = img_size(f["file"]) if os.path.exists(f["file"]) else None
        f["px"] = list(sz) if sz else None
    st["sources"] = [{k: v for k, v in s.items() if k != "paras"} for s in sources]
    jdump({s["id"]: s["paras"] for s in sources}, os.path.join(ST, "paras.json"))
    jdump(figs, os.path.join(ST, "figures.json"))
    alltext = " ".join(t for src_ in sources for t in src_["paras"].values())
    risky = [f for f in FLAT_POWERS if not re.search(r"(?<![\d^.])%s(?!\d)" % f, alltext)]  # never printed flat
    jdump(sorted(risky), os.path.join(ST, "flat_powers.json"))
    st["starting_digest"] = bool(sd)
    save_state(st)
    # ---- print summary (< 4 KB)
    wo = inp["workorder"]
    print("== %s init  case_id=%s  fields=%s  writer=%s" % (VERSION, st["case_id"], ",".join(fields), st["writer"]))
    instr = case.get("task_instruction") or case.get("instruction") or case.get("task") or ""
    if instr:
        print("instruction:", str(instr)[:700])
    if wo:
        s = json.dumps(wo, ensure_ascii=False)
        print("workorder (%s):" % os.path.relpath(inp["workorder_path"], IN), s[:1500] + (" ...[cat it]" if len(s) > 1500 else ""))
    other = {k: v for k, v in case.items() if k not in ("case_id", "task_instruction", "output_contract", "material")}
    if other:
        s = json.dumps(other, ensure_ascii=False)
        print("case extra keys:", s[:700] + (" ...[cat /input/case.json]" if len(s) > 700 else ""))
    print("template:", inp["template"], "| starting deck:", inp["starting"], "| papers:", ", ".join(os.path.relpath(p, IN) for p in inp["papers"]))
    if prof:
        print("template: %s, %d master(s), %d layouts, %d sample slide(s) (will be removed), theme fonts major=%s minor=%s" % (
            prof["aspect"], prof["masters"], len(prof["layouts"]), prof["template_slides"],
            prof["theme"].get("majorFont"), prof["theme"].get("minorFont")))
        for l in prof["layouts"]:
            print("  layout %d '%s': %s" % (l["index"], l["name"], ",".join(p["kind"] for p in l["placeholders"])))
        r = prof["roles"]
        print("role -> layout:", {k: v for k, v in r.items() if not k.startswith("_")})
        for k, v in r["_fallbacks"].items():
            print("  FALLBACK %s: %s" % (k, v))
        try:
            from pptx import Presentation as _P
            mt = master_fixed_texts(_P(inp["template"]))
            if mt:
                print("MASTER TEXT (fixed, on every slide): %s -> decide `master_text: keep | <text for this talk>` in the plan header" % [m["text"] for m in mt][:4])
        except Exception:
            pass
    print("sources:", "; ".join("%s %s pages=%s (%s)" % (s["id"], os.path.basename(s["path"]), s["pages"], s["extractor"]) for s in sources))
    print("figures/tables (%d):" % len(figs))
    for f in list(figs.values())[:40]:
        print("  %s p%s px=%s | %s%s" % (f["id"], f["page"], f["px"], f["caption"][:80],
              (" || crop text: " + f["text_inside"][:70]) if f.get("text_inside") else "") + ("  SUSPECT: " + f["suspect"] if f.get("suspect") else ""))
    if sd:
        print("starting deck: %d slides -> /app/work/ppt/starting_deck.json (ids sd1..sd%d)" % (sd["slide_count"], sd["slide_count"]))
        for s in sd["slides"]:
            print("  sd%d [%s] %s | %s | fmt=%s" % (s["slide"], s["layout"], s["title"][:40], " / ".join(s["text"][1:4])[:120], ",".join(s["direct_formatting"])[:40]))
    print("digests:", " ".join(sorted(glob.glob(os.path.join(ST, "digest_*.md")))))
    for e in exc:
        print("EXCEPTION", e["type"], "-", e["detail"])
    print("NEXT: read ALL digest files in one turn, then write the plan (see SKILL.md) and run build.")


# ----------------------------------------------------------------- plan parsing
def parse_plan(path):
    deck = {"meta": {}, "slides": [], "result": {}}
    cur = None
    for raw in open(path, encoding="utf-8").read().split("\n"):
        line = raw.rstrip()
        if not line.strip() or line.strip().startswith("<!--"):
            continue
        m = re.match(r"^##\s*(\d+)\s*\[([\w-]+)\]\s*(.*)$", line)
        if m:
            cur = {"n": int(m.group(1)), "role": m.group(2).lower(), "title": m.group(3).strip(), "bullets": [],
                   "figs": [], "notes": "", "src": "", "caption": "", "subtitle": "", "from": "", "change": "",
                   "time": None, "left": [], "right": [], "claim": "", "layout": ""}
            deck["slides"].append(cur); continue
        if cur is None:
            m = re.match(r"^(result\.)?([\w.-]+)\s*:\s*(.*)$", line)
            if m and m.group(1):
                deck["result"][m.group(2)] = m.group(3)
            elif m:
                deck["meta"][m.group(2).lower()] = m.group(3)
            continue
        m = re.match(r"^(\s*)[-*]\s+(.*)$", line)
        if m:
            lvl = min(len(m.group(1).replace("\t", "  ")) // 2, 3)
            cur["bullets"].append(parse_bullet(m.group(2), lvl)); continue
        m = re.match(r"^\s*(title|subtitle|notes|src|source|fig|figs|figure|caption|from|change|time|claim|layout)\s*:\s*(.*)$", line, re.I)
        if m:
            k, v = m.group(1).lower(), m.group(2).strip()
            if k in ("fig", "figs", "figure"):
                cur["figs"] += [x for x in re.split(r"[,\s]+", v) if x]
            elif k == "notes":
                cur["notes"] = (cur["notes"] + " " + v).strip()
            elif k in ("src", "source"):
                cur["src"] = v
            elif k == "time":
                try:
                    cur["time"] = float(re.findall(r"[\d.]+", v)[0])
                except Exception:
                    pass
            else:
                cur[k] = v
            continue
        if cur["notes"] and not line.startswith(" "):
            cur["notes"] += " " + line.strip()
        elif cur["bullets"]:
            cur["bullets"][-1]["text"] += " " + line.strip()
    return deck


def parse_bullet(s, lvl):
    refs, quote = [], ""
    m = re.search(r'\s"([^"]{3,})"\s*$', s) or re.search(r"\s“([^”]{3,})”\s*$", s)
    if m:
        quote = m.group(1); s = s[:m.start()]
    m = re.search(r"\s@([\w.,;\-]+)\s*$", s)
    if m:
        refs = [r for r in re.split(r"[,;]", m.group(1)) if r]; s = s[:m.start()]
    for m in re.finditer(r"\s@((?:d\d+-)?p\d+(?:\.\d+)?(?:[,;](?:d\d+-)?p\d+(?:\.\d+)?)*)", s):  # stray inline ids
        refs += [r for r in re.split(r"[,;]", m.group(1)) if r and r not in refs]
    s = re.sub(r"\s@(?:d\d+-)?p\d+(?:\.\d+)?(?:[,;](?:d\d+-)?p\d+(?:\.\d+)?)*", "", s)
    return {"text": s.strip(), "level": lvl, "refs": refs, "quote": quote}


def resolve_page_fig(fid, figs, st):
    """Ids like page5 / d2-page5: whole-page render of the paper page (fallback when a crop is wrong)."""
    m = re.match(r"^(?:(d\d+)-)?page(\d+)$", fid)
    if not m or fid in figs:
        return
    papers = st.get("papers") or []
    k = int(m.group(1)[1:]) - 1 if m.group(1) else 0
    if k >= len(papers):
        return
    pno = int(m.group(2)); out = os.path.join(ST, "figs", fid + ".png")
    try:
        import fitz
        fitz.open(papers[k])[pno - 1].get_pixmap(dpi=150).save(out)
    except Exception:
        if have("pdftoppm"):
            run(["pdftoppm", "-png", "-r", "120", "-f", str(pno), "-l", str(pno), "-singlefile", papers[k], out[:-4]], timeout=30)
    if os.path.exists(out):
        sz = img_size(out)
        figs[fid] = {"id": fid, "label": "Paper p.%d" % pno, "page": pno, "caption": "full page %d of %s" % (pno, os.path.basename(papers[k])),
                     "file": out, "bbox_pt": None, "method": "whole-page render", "px": list(sz) if sz else None}


# ----------------------------------------------------------------- text fitting
def text_width_pt(s, size):
    c = cjk(s)
    return (len(s) - c) * size * 0.55 + c * size * 1.02


def wrap_lines(text, size, width):
    """Greedy line-break simulation: CJK glyphs break anywhere, Latin words only at spaces (renderer behaviour)."""
    toks = re.findall(r"[\u2e80-\u9fff\uf900-\ufaff\u3000-\u303f\uff00-\uffef]|[^\s\u2e80-\u9fff\uf900-\ufaff\u3000-\u303f\uff00-\uffef]+|\s+", text)
    lines, cur = 1, 0.0
    for t in toks:
        if t.isspace():
            w = size * 0.35
        elif cjk(t):
            w = size * 1.04
        else:
            w = text_width_pt(t, size) + size * 0.25  # renderer inserts CJK/Latin spacing
        if cur + w > width and cur > 0:
            lines += 1
            cur = 0.0 if t.isspace() else w
            while cur > width:  # a single long word wider than the box
                lines += 1; cur -= width
        else:
            cur += w
    return lines


def fit_size(paras, box_w, box_h, start, floor, step_list):
    """Largest ladder size <= start where all paragraphs fit; returns (size, fits, lines)."""
    W = box_w / 12700.0 - 14.4  # emu->pt minus default insets
    H = box_h / 12700.0 - 7.2
    sizes = [s for s in step_list if s <= start] or [floor]
    lines = 0
    for sz in sizes:
        lines, hneed = 0, 0.0
        for text, lvl in paras:
            s_ = sz - 2 * lvl
            ind = s_ * (1.1 + 0.9 * lvl)  # bullet hanging indent + level indent of typical masters
            n = wrap_lines(text, s_, max((W - ind) * 0.92, 40))  # 8 % safety for font metrics
            pitch = 1.32 if cjk(text) else 1.2  # CJK fonts have taller line boxes
            lines += n
            hneed += n * s_ * pitch + s_ * 0.45
        if hneed <= H:
            return sz, True, int(lines)
    return sizes[-1], False, int(lines)


# ----------------------------------------------------------------- build

def master_fixed_texts(prs):
    """Non-placeholder text boxes baked into the slide master(s): [{text, left, top, width, height, size, color}]."""
    out = []
    for m in prs.slide_masters:
        for sh in m.shapes:
            try:
                if sh.is_placeholder or not sh.has_text_frame:
                    continue
                t = sh.text_frame.text.strip()
                if not t or re.fullmatch(r"[<>#\u2039\u203a*\d\s]+", t):
                    continue
                sz, col = None, None
                for para in sh.text_frame.paragraphs:
                    for r in para.runs:
                        sz = sz or (r.font.size.pt if r.font.size else None)
                        try:
                            col = col or (str(r.font.color.rgb) if r.font.color and r.font.color.type is not None else None)
                        except Exception:
                            pass
                out.append({"text": t, "left": int(sh.left), "top": int(sh.top), "width": int(sh.width), "height": int(sh.height),
                            "size": sz or 12, "color": col or "595959"})
            except Exception:
                continue
    return out


def _boxes_overlap(a, b):
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


def master_bg_rgb(prs):
    try:
        x = prs.slide_master._element.xml
        bg = re.search(r"<p:bg>(.*?)</p:bg>", x, re.S)
        mm = re.search(r"<a:srgbClr val=\"([0-9A-Fa-f]{6})\"", bg.group(1)) if bg else None
        return mm.group(1) if mm else "FFFFFF"  # theme background (bg1/lt1) is white in nearly all templates
    except Exception:
        return "FFFFFF"


def add_master_text_cover(slide, box, text, bg):
    """Opaque box in the background colour over a master text box, carrying the replacement text (master untouched)."""
    from pptx.util import Pt
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    shp = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, box["left"], box["top"], box["width"], box["height"])
    shp.name = "master-text-cover"
    shp.fill.solid(); shp.fill.fore_color.rgb = RGBColor.from_string(bg.upper())
    shp.line.fill.background()
    tf = shp.text_frame
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.text = text
    for para in tf.paragraphs:
        for r in para.runs:
            r.font.size = Pt(box["size"])
            try:
                r.font.color.rgb = RGBColor.from_string(box["color"].upper())
            except Exception:
                pass
    try:  # lowest z-order: slide text (source tags, footers) stays visible on top of the cover
        el = shp._element
        tree = el.getparent()
        tree.remove(el)
        tree.insert(2, el)
    except Exception:
        pass
    return shp

def clone_footer_placeholders(slide, footer_text, show_footer=True):
    """Copy date/footer/slide-number placeholders from the slide's layout so they inherit position and style."""
    from lxml import etree
    added = []
    layout = slide.slide_layout
    present = {ph.placeholder_format.type for ph in slide.placeholders}
    for ph in layout.placeholders:
        k = ph_kind(ph)
        if k not in ("footer", "sldnum"):
            continue
        if ph.placeholder_format.type in present:
            continue
        el = copy.deepcopy(ph._element)
        # strip geometry so the slide placeholder inherits position from the layout
        ns = {"p": "http://schemas.openxmlformats.org/presentationml/2006/main",
              "a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
        spPr = el.find("p:spPr", ns)
        if spPr is not None:
            for c in list(spPr):
                spPr.remove(c)
        if k == "footer":
            if not show_footer or not footer_text:
                continue
            for t in el.iter("{%s}t" % ns["a"]):
                t.text = ""
            ts = list(el.iter("{%s}t" % ns["a"]))
            if ts:
                ts[0].text = footer_text
            else:
                txb = el.find("p:txBody", ns)
                p = txb.find("a:p", ns)
                if p is None:
                    p = etree.SubElement(txb, "{%s}p" % ns["a"])
                r = etree.Element("{%s}r" % ns["a"])
                etree.SubElement(r, "{%s}t" % ns["a"]).text = footer_text
                end = p.find("a:endParaRPr", ns)
                if end is not None:
                    end.addprevious(r)
                else:
                    p.append(r)
        ids = [int(x.get("id")) for x in slide.shapes._spTree.iter("{%s}cNvPr" % ns["p"]) if x.get("id", "").isdigit()]
        el.find(".//p:cNvPr", ns).set("id", str(max(ids + [1]) + 1))
        slide.shapes._spTree.append(el)
        added.append(k)
    return added


def place_picture(slide, fpath, box, ph=None):
    """Contain-fit picture in box (l,t,w,h EMU). Uses the picture placeholder when given (keeps inheritance)."""
    sz = img_size(fpath)
    if not sz:
        raise ValueError("cannot read image size: %s" % fpath)
    iw, ih = sz
    l, t, w, h = box
    sc = min(w / iw, h / ih)
    pw, phh = int(iw * sc), int(ih * sc)
    pl, pt_ = int(l + (w - pw) / 2), int(t + (h - phh) / 2)
    if ph is not None:
        how = "picture placeholder idx %d" % ph.placeholder_format.idx
        pic = ph.insert_picture(fpath)
        pic.crop_left = pic.crop_right = pic.crop_top = pic.crop_bottom = 0
        pic.left, pic.top, pic.width, pic.height = pl, pt_, pw, phh
    else:
        pic = slide.shapes.add_picture(fpath, pl, pt_, pw, phh)
        how = "free picture in content area"
    return pic, {"img_px": [iw, ih], "box_emu": [pl, pt_, pw, phh], "aspect_err": abs((pw / phh) / (iw / ih) - 1), "how": how}


def add_small_text(slide, text, l, t, w, h, size, italic=False):
    from pptx.util import Pt
    tb = slide.shapes.add_textbox(l, t, w, h)
    tf = tb.text_frame; tf.word_wrap = True
    tf.text = text
    for p in tf.paragraphs:
        for r in p.runs:
            r.font.size = Pt(size); r.font.italic = italic
    return tb


def fill_body(tf, bullets, size_override, ladder_note):
    from pptx.util import Pt
    tf.clear()
    first = True
    for b in bullets:
        p = tf.paragraphs[0] if first else tf.add_paragraph()
        first = False
        p.text = b["text"]
        p.level = b["level"]
        if size_override:
            for r in p.runs:
                r.font.size = Pt(max(size_override - 2 * b["level"], 10))


def bullet_paras(bullets):
    return [(b["text"], b["level"]) for b in bullets]


def title_budget(w_emu, h_emu, size=20):
    """Rough capacity of a title box at the 20 pt floor, as a character budget the agent can act on."""
    W = w_emu / 12700.0 - 14.4
    lines = max(1, int((h_emu / 12700.0 - 7.2) // (size * 1.25)))
    return "%d Latin / %d CJK characters" % (int(lines * W / (size * 0.58)), int(lines * W / (size * 1.05)))


def caption_text(f, sd, n):
    """Figure caption line: the plan's caption, else label + paper page + the paper caption cut at a word boundary."""
    if sd.get("caption") and n == 1:
        return sd["caption"]
    if not f.get("page"):
        return f["label"]
    body = re.sub(r"^\s*\S+\s*\S*?[.:]\s*", "", f["caption"])
    first = re.split(r"(?<=[.\u3002])\s", body, maxsplit=1)[0]
    if 15 <= len(first) <= 140:
        body = first  # the caption's first sentence is a complete, untruncated title
    elif len(body) > 110:
        body = body[:110].rsplit(" ", 1)[0].rstrip(",;:") + " ..."
    return "%s (paper p.%s): %s" % (f["label"], f["page"], body)


def check_claims(rec, sd, bul, fig_ids, srcnorm, allnorm, figs, errors, warns):
    """Quote / source-id / number / figure-number checks for one slide (shared by both writers)."""
    # evidence check per bullet
    for b in bul:
        c = {"text": b["text"], "refs": b["refs"], "quote": b["quote"], "quote_status": "none", "numbers_unverified": []}
        if b["quote"]:
            q = norm(b["quote"])
            hit = [r for r in b["refs"] if r in srcnorm and q in srcnorm[r]]
            if hit:
                c["quote_status"] = "verified@" + hit[0]
            else:
                loc = [pid for pid, t in srcnorm.items() if q and q in t]
                if loc:
                    c["quote_status"] = "verified@%s (ref corrected)" % loc[0]; c["refs"] = [loc[0]]
                else:
                    c["quote_status"] = "NOT FOUND"
                    errors.append("slide %d: quote not in source: \"%s\"" % (rec["slide"], b["quote"][:60]))
        elif b["refs"]:
            bad = [r for r in b["refs"] if r not in srcnorm and r not in figs and not re.match(r"^sd\d+", r)]
            c["quote_status"] = "ref-only" + (" (unknown ids %s)" % bad if bad else "")
            if bad:
                warns.append("slide %d: unknown source id(s) %s" % (rec["slide"], bad))
        flat = set(jload(os.path.join(ST, "flat_powers.json"), []) or [])
        for num in re.findall(r"(?<![\w.^])\d{2,}(?![\w^])", b["text"]):
            if num in flat:
                warns.append("slide %d: '%s' is a flattened power in the PDF text (the paper prints %s^%s): write it as %s^%s or in words" % (
                    rec["slide"], num, num[:2], num[2:], num[:2], num[2:]))
        if re.search(r"(?i)(about|around|approximately|roughly|nearly|over|~|\u2248|\u7ea6|\u5927\u7ea6|\u8fd1)\s*10\d{1,2}(?![\d.,%])", b["text"]):
            warns.append("slide %d: '%s' looks like a power of ten written flat (10^N): check the paper" % (
                rec["slide"], re.search(r"10\d{1,2}", b["text"]).group(0)))
        scope = "".join(srcnorm.get(r, "") for r in b["refs"]) or allnorm
        for num in re.findall(r"(?<![\w.])\d+(?:[.,]\d+)?", b["text"]):
            if len(num) == 1 and num in "0123456789":
                continue
            if num.replace(",", "") not in scope.replace(",", "") and num not in allnorm:
                c["numbers_unverified"].append(num)
        if c["numbers_unverified"]:
            warns.append("slide %d: number(s) %s not found in cited source text" % (rec["slide"], c["numbers_unverified"]))
        rec["claims"].append(c)
    # figure-number consistency: 'Fig. N' mentioned in text must be attached or cited
    txt_all = sd["title"] + " " + " ".join(b["text"] for b in bul) + " " + sd["caption"]
    shown = {x.split("-")[-1] for x in fig_ids}
    for m in re.finditer(r"(?i)\b(fig(?:ure)?\.?|tab(?:le)?\.?)\s*(S?\d+|S?[IVX]{1,5})\b|([\u56fe\u8868])\s*(S?\d+)", txt_all):
        kind = (m.group(1) or m.group(3) or "").lower()
        num = (m.group(2) or m.group(4) or "")
        if re.fullmatch(r"S?[IVX]{1,5}", num):
            num = num[:-len(num.lstrip("S"))] + str(roman(num.lstrip("S")))
        fidn = ("tab" if kind.startswith(("tab", "\u8868")) else "fig") + num.lower()
        if fig_ids and fidn not in shown and fidn in figs:
            errors.append("slide %d: text cites %s but the slide shows %s; attach %s or fix the text" % (
                rec["slide"], m.group(0), ", ".join(figs[x]["label"] for x in fig_ids if x in figs), fidn))


def finalize_build(st, deck, smap, removed, errors, warns, exc):
    st["removed_template_slides"] = removed
    figs_all = jload(os.path.join(ST, "figures.json"), {}) or {}
    shown = {f["id"] for r in smap for f in r["figures"]}
    avail = [k for k, v in figs_all.items() if not v.get("suspect") and not k.startswith(("sd", "page")) and "figs" not in k.split("-")[-1][:4]]
    want_figs = min(len(avail), max(3, int(round(len(smap) * 0.4))))
    if len(shown) < want_figs:
        unused = [k for k in avail if k not in shown][:8]
        warns.append("deck shows %d paper figures/tables for %d slides; add `fig:` to results/method slides (unused: %s)" % (len(shown), len(smap), ", ".join(unused)))
    # slide count / time checks
    wo = st.get("workorder") or {}
    want = None
    for k in ("slide_count", "slides", "total_slides", "num_slides", "page_count", "n_slides"):
        v = wo.get(k)
        if isinstance(v, (int, float)) or (isinstance(v, str) and v.isdigit()):
            want = int(v); break
        if isinstance(v, dict):
            for kk in ("exact", "total", "count", "max", "target"):
                if isinstance(v.get(kk), (int, float)):
                    want = int(v[kk]); break
    if want is not None and want != len(smap):
        errors.append("slide count %d != required %d" % (len(smap), want))
    st["required_slides"] = want
    save_state(st)
    jdump({"slides": smap}, os.path.join(ST, "smap.json"))
    shutil.copy(PLAN, os.path.join(OUT, "slide_plan.md"))
    print("built %s: %d slides (template slides removed: %d)" % (DECK, len(smap), removed))
    for e in errors:
        print("ERROR", e)
    for w in warns[:25]:
        print("WARN", w)
    if len(warns) > 25:
        print("WARN ... %d more (see /app/work/ppt/build_report.json)" % (len(warns) - 25))
    jdump({"errors": errors, "warns": warns}, os.path.join(ST, "build_report.json"))
    write_result(st, deck, smap, [], errors, warns, exc)
    started = start_export()
    if started:
        finish(wait=40)
    else:
        write_result(st, deck, smap, [], errors, warns, exc)
    return 0


def cmd_build(args):
    os.makedirs(os.path.dirname(DECK), exist_ok=True)
    st = state()
    if not st:
        cmd_init([]); st = state()
    if not os.path.exists(PLAN):
        print("ERROR no plan at %s; write it first (SKILL.md)" % PLAN); return 2
    deck = parse_plan(PLAN)
    exc = [e for e in st.get("exceptions", [])]
    pptx = import_pptx()
    figs = jload(os.path.join(ST, "figures.json"), {}) or {}
    paras = jload(os.path.join(ST, "paras.json"), {}) or {}
    flat = {}
    for sid, ps in paras.items():
        flat.update(ps)
    srcnorm = {pid: norm(t) for pid, t in flat.items()}
    allnorm = "".join(srcnorm.values())
    errors, warns = [], []
    if pptx is None:
        return cmd_build_lite(st, deck, figs, srcnorm, allnorm, errors, warns, exc)
    from pptx import Presentation
    from pptx.util import Pt, Emu
    tpl = st.get("template")
    prs = Presentation(tpl) if tpl else Presentation()
    prof = st.get("profile") or profile_template_safe(prs)
    roles = prof["roles"]
    # remove template sample slides (keep masters/layouts)
    removed = 0
    sldIdLst = prs.slides._sldIdLst
    for sldId in list(sldIdLst):
        prs.part.drop_rel(sldId.rId); sldIdLst.remove(sldId); removed += 1
    W, H = prs.slide_width, prs.slide_height
    layouts = list(prs.slide_layouts) if len(prs.slide_masters) == 1 else [l for m in prs.slide_masters for l in m.slide_layouts]
    footer_text = deck["meta"].get("footer", "")
    mfixed = master_fixed_texts(prs)
    mt_choice = (deck["meta"].get("master_text") or "").strip()
    mt_cover = mt_choice if mt_choice and mt_choice.lower() not in ("keep", "none", "") else ""
    mbg = master_bg_rgb(prs)
    mt_log = {"master_texts": [m["text"] for m in mfixed], "decision": "cover: " + mt_cover if mt_cover else ("keep" if mt_choice.lower() == "keep" else "undecided"),
              "footer_skipped_on": []}
    lang = deck["meta"].get("lang", "")
    ms = prof.get("master_sizes", {"title": 40, "body": 28})
    TITLE_LADDER = [44, 40, 36, 32, 30, 28, 26, 24, 22, 20]
    BODY_LADDER = [32, 28, 26, 24, 22, 20, 18, 16, 14]
    body_floor = 14
    content_box = None
    try:
        cl = layouts[roles["content"]]
        for ph in cl.placeholders:
            if ph_kind(ph) == "body":
                content_box = (ph.left, ph.top, ph.width, ph.height)
    except Exception:
        pass
    if content_box is None:
        content_box = (int(W * 0.06), int(H * 0.22), int(W * 0.88), int(H * 0.66))
    smap = []
    for sd in deck["slides"]:
        role = sd["role"] if sd["role"] in roles else ("content" if sd["role"] not in ("title", "section", "closing", "figure", "two", "title_only") else sd["role"])
        if role == "content" and sd["figs"] and (not sd["bullets"]):
            role = "figure"
        if role == "content" and sd["figs"]:
            role = "two"
        li = None
        if sd.get("layout"):
            for i, l in enumerate(layouts):
                if l.name == sd["layout"]:
                    li = i
        if li is None:
            li = roles.get(role)
            if li is None:
                li = roles["content"]
        lay = layouts[li]
        slide = prs.slides.add_slide(lay)
        rec = {"slide": len(smap) + 1, "plan_no": sd["n"], "role": role, "layout": lay.name, "layout_index": li,
               "title": sd["title"], "placeholders_used": [], "overrides": [], "figures": [], "claims": [],
               "src": sd["src"], "notes_chars": 0, "from": sd["from"], "change": sd["change"], "time_min": sd["time"],
               "fit": {}}
        cap_in_ph = False
        phs = {ph.placeholder_format.idx: ph for ph in slide.placeholders}
        title_ph = next((p for p in slide.placeholders if ph_kind(p) == "title"), None)
        bodies = [p for p in slide.placeholders if ph_kind(p) == "body"]
        subs = [p for p in slide.placeholders if ph_kind(p) == "subtitle"]
        pics = [p for p in slide.placeholders if ph_kind(p) == "picture"]
        # title
        if title_ph is not None:
            title_ph.text = sd["title"]
            start = ph_inherited_size(title_ph, "title", ms)
            sz, ok, _ = fit_size([(sd["title"], 0)], title_ph.width, title_ph.height, start, 20, TITLE_LADDER)
            if sz < start:
                for p in title_ph.text_frame.paragraphs:
                    for r in p.runs:
                        r.font.size = Pt(sz)
                rec["overrides"].append("title size %g->%g pt (ladder)" % (start, sz))
            if not ok:
                warns.append("slide %d: title too long for this layout's title box: keep it <= %s; put detail in the bullets or caption" % (rec["slide"], title_budget(title_ph.width, title_ph.height)))
            rec["placeholders_used"].append("title")
            rec["fit"]["title_pt"] = sz
        elif sd["title"]:
            add_small_text(slide, sd["title"], int(W * 0.05), int(H * 0.05), int(W * 0.9), int(H * 0.12), 28)
            rec["overrides"].append("layout has no title placeholder: title as textbox")
        # subtitle / title slide body
        sub_text = sd["subtitle"] or " / ".join(b["text"] for b in sd["bullets"] if b["level"] == 0)
        if role in ("title", "section", "closing") and subs:
            subs[0].text = sub_text if role == "title" else (sd["subtitle"] or sub_text)
            rec["placeholders_used"].append("subtitle")
            body_items = [] if role == "title" else []
        bul = sd["bullets"]
        fig_ids = [f for f in sd["figs"] if f]
        for f in fig_ids:
            resolve_page_fig(f, figs, st)
        missing_figs = [f for f in fig_ids if f not in figs or not os.path.exists(figs[f]["file"])]
        for f in missing_figs:
            errors.append("slide %d: figure id '%s' unknown (see figures list from init)" % (rec["slide"], f))
        fig_ids = [f for f in fig_ids if f not in missing_figs]
        body_ph = bodies[0] if bodies else None
        if role in ("title",) and subs:
            body_ph = None
        if role in ("section", "closing") and subs:
            body_ph = None
        text_box = None
        fig_box = None
        if role == "two":
            if len(bodies) >= 2:
                bodies_sorted = sorted(bodies, key=lambda p: p.left)
                body_ph = bodies_sorted[0]
                rph = bodies_sorted[1]
                fig_box = (rph.left, rph.top, rph.width, rph.height)
                rph._element.getparent().remove(rph._element)
                rec["placeholders_used"].append("body(left)+right area for figure")
            elif body_ph is not None:
                l, t, w, h = body_ph.left, body_ph.top, body_ph.width, body_ph.height
                body_ph.left, body_ph.top, body_ph.width, body_ph.height = l, t, int(w * 0.5), h
                fig_box = (l + int(w * 0.53), t, int(w * 0.47), h)
                rec["overrides"].append("body narrowed to 50% for figure (no two-content layout)")
        if role == "figure":
            if pics:
                fig_box = None
            else:
                fig_box = content_box
                if body_ph is not None and not bul:
                    body_ph._element.getparent().remove(body_ph._element); body_ph = None
        # body text
        if body_ph is not None and (bul or role in ("content", "two", "closing")):
            items = bul if bul else [{"text": sd["claim"] or "", "level": 0, "refs": [], "quote": ""}]
            if role == "figure" and pics and bul:
                items = bul
            start = ph_inherited_size(body_ph, "body", ms)
            sz, ok, lines = fit_size(bullet_paras(items), body_ph.width, body_ph.height, start, body_floor, BODY_LADDER)
            fill_body(body_ph.text_frame, items, sz if sz < start else None, None)
            if sz < start:
                rec["overrides"].append("body size %g->%g pt (ladder)" % (start, sz))
            if not ok:
                warns.append("slide %d: body overflows at the %d pt floor (%d lines est.); cut or split bullets" % (rec["slide"], body_floor, lines))
            rec["fit"]["body_pt"] = sz; rec["fit"]["body_fits"] = ok
            rec["placeholders_used"].append("body")
        elif body_ph is not None and role == "figure" and pics and len(fig_ids) == 1 and not bul:
            body_ph.text = caption_text(figs[fig_ids[0]], sd, 1)  # the layout's own caption placeholder
            cap_in_ph = True
            rec["placeholders_used"].append("caption(body)")
        elif body_ph is not None and role in ("title", "section", "figure") and not bul:
            # leave empty placeholder out of the rendered slide
            body_ph._element.getparent().remove(body_ph._element)
        elif bul and body_ph is None and not (role in ("title", "section", "closing") and subs):
            l, t, w, h = content_box
            if fig_ids:
                w = int(w * 0.5); fig_box = (l + int(content_box[2] * 0.53), t, int(content_box[2] * 0.47), h)
            tb = slide.shapes.add_textbox(l, t, w, h)
            tb.text_frame.word_wrap = True
            sz, ok, _ = fit_size(bullet_paras(bul), w, h, 24, body_floor, BODY_LADDER)
            fill_body(tb.text_frame, bul, sz, None)
            rec["overrides"].append("layout has no body placeholder: bullets in textbox at content area (%g pt)" % sz)
            if not ok:
                warns.append("slide %d: text overflows at floor; shorten" % rec["slide"])
        # remove unused empty placeholders except footer-type (avoid 'Click to add text' in render)
        for ph in list(slide.placeholders):
            k = ph_kind(ph)
            if k in ("body", "subtitle", "picture", "table", "chart") and ph.has_text_frame and not ph.text_frame.text.strip():
                if k == "picture" and fig_ids and role == "figure":
                    continue
                ph._element.getparent().remove(ph._element)
        # figures
        if fig_ids:
            cap_h = 0 if cap_in_ph else int(H * 0.06)
            boxes = []
            n = len(fig_ids)
            if role == "figure" and pics and n == 1:
                p0 = pics[0]
                boxes = [(p0.left, p0.top, p0.width, p0.height - cap_h, p0)]
            else:
                l, t, w, h = fig_box or content_box
                gap = int(w * 0.03)
                cw = int((w - gap * (n - 1)) / n)
                boxes = [(l + i * (cw + gap), t, cw, h - cap_h, None) for i in range(n)]
                if role == "figure" and pics:
                    for p0 in pics:
                        if p0._element.getparent() is not None:
                            p0._element.getparent().remove(p0._element)
                    rec["overrides"].append("%d figures: placed side by side in the picture area" % n)
            for fid, (l, t, w, h, ph0) in zip(fig_ids, boxes):
                f = figs[fid]
                try:
                    pic, info = place_picture(slide, f["file"], (l, t, w, h), ph0)
                except Exception as e:
                    import traceback
                    traceback.print_exc()
                    errors.append("slide %d: figure %s failed: %s" % (rec["slide"], fid, e)); continue
                cap = caption_text(f, sd, n)
                pl, pt_, pw, phh = info["box_emu"]
                if not cap_in_ph:
                    add_small_text(slide, cap, l, pt_ + phh + int(H * 0.005), w, int(H * 0.06), 12, italic=True)
                info.update({"id": fid, "label": f["label"], "page": f["page"], "source_caption": f["caption"][:200], "crop_method": f["method"]})
                rec["figures"].append(info)
                if info["aspect_err"] > 0.01:
                    errors.append("slide %d: figure %s distorted (%.1f%%)" % (rec["slide"], fid, info["aspect_err"] * 100))
            rec["placeholders_used"].append("picture" if any(b[4] is not None for b in boxes) else "picture(area)")
        # source tag
        if sd["src"]:
            dbox = None
            for lph in lay.placeholders:
                if ph_kind(lph) == "date":
                    dbox = (lph.left, lph.top, lph.width, lph.height)
            if dbox and dbox[1] > H * 0.8:
                sl, stp, sw, sh_ = dbox  # the date slot of the layout's footer row is unused: source tag goes there
            else:
                sl, stp, sw, sh_ = int(W * 0.04), int(H * 0.885), int(W * 0.6), int(H * 0.045)
            add_small_text(slide, ("\u6765\u6e90: " if lang.startswith("zh") else "Source: ") + sd["src"], sl, stp, sw, sh_, 9)
        # footer / page number
        if role != "title":
            show_ft = True
            if mfixed and footer_text:
                for lph in lay.placeholders:
                    if ph_kind(lph) == "footer" and lph.width and any(_boxes_overlap((lph.left, lph.top, lph.width, lph.height),
                                                                                    (m["left"], m["top"], m["width"], m["height"])) for m in mfixed):
                        show_ft = False  # the master already prints text there: never overprint it
                        mt_log["footer_skipped_on"].append(sd.get("n"))
            added = clone_footer_placeholders(slide, footer_text, show_footer=show_ft)
            rec["footer"] = added
        else:
            rec["footer"] = []
        if mt_cover:
            for mbox in mfixed:
                add_master_text_cover(slide, mbox, mt_cover, mbg)
        # notes
        notes = sd["notes"].strip()
        srcline = sd["src"]
        if notes or srcline:
            ns_ = slide.notes_slide
            ns_.notes_text_frame.text = notes + (("\n[Sources] " + srcline) if srcline else "")
            rec["notes_chars"] = len(notes)
        if not notes:
            warns.append("slide %d: no speaker notes" % rec["slide"])
        check_claims(rec, sd, bul, fig_ids, srcnorm, allnorm, figs, errors, warns)
        smap.append(rec)
    os.makedirs(OUT, exist_ok=True)
    try:
        prs.core_properties.title = deck["meta"].get("deck", "") or (smap[0]["title"] if smap else "")
        prs.core_properties.comments = "Built by %s from template %s (sha %s)" % (VERSION, os.path.basename(tpl or "default"), prof.get("sha", ""))
    except Exception:
        pass
    if mfixed:
        if mt_cover:
            exc.append({"type": "template_master_text_covered", "detail": "master text %s covered on every slide by a slide-level box carrying '%s' (master/layouts unchanged; delete the 'master-text-cover' shapes to restore)%s" % (
                mt_log["master_texts"][:3], mt_cover, ("; overlapping layout footer slot left empty on slides %s" % mt_log["footer_skipped_on"]) if mt_log["footer_skipped_on"] else "")})
        else:
            exc.append({"type": "template_master_text", "detail": "master prints fixed text %s on every slide; decision: %s%s" % (
                mt_log["master_texts"][:3], mt_log["decision"],
                ("; plan footer not placed on slides %s because the layout footer slot overlaps that master text" % mt_log["footer_skipped_on"]) if mt_log["footer_skipped_on"] else "")})
            if mt_log["decision"] == "undecided":
                warns.append("template master prints fixed text %s on every slide: add `master_text: keep` (it suits this talk) or `master_text: <text for this talk>` (covers it on each slide) to the plan header" % mt_log["master_texts"][:3])
    prs.save(DECK)
    return finalize_build(st, deck, smap, removed, errors, warns, exc)


def cmd_build_lite(st, deck, figs, srcnorm, allnorm, errors, warns, exc):
    """Same plan semantics as cmd_build, written with the stdlib OOXML writer (no python-pptx)."""
    L = lite()
    tpl = st.get("template")
    if not tpl:
        errors.append("no template and no python-pptx: cannot create a deck without a base package")
        write_result(st, deck, None, [], errors, warns, exc); return 1
    pkg = L.Pkg(tpl)
    removed = pkg.remove_all_slides()
    W, H = pkg.slide_size()
    layouts = pkg.layouts()
    prof = st.get("profile") or profile_template_lite(tpl)
    roles = prof["roles"]
    ms = prof.get("master_sizes", {"title": 40, "body": 28})
    footer_text = deck["meta"].get("footer", "")
    lang = deck["meta"].get("lang", "")
    TITLE_LADDER = [44, 40, 36, 32, 30, 28, 26, 24, 22, 20]
    BODY_LADDER = [32, 28, 26, 24, 22, 20, 18, 16, 14]
    body_floor = 14

    def size_of(ph):
        return ph.get("size_pt") or ms["title" if ph["kind"] == "title" else "body"]

    content_box = None
    try:
        for ph in layouts[roles["content"]]["placeholders"]:
            if ph["kind"] == "body" and ph["box"]:
                content_box = tuple(ph["box"])
    except Exception:
        pass
    if content_box is None:
        content_box = (int(W * 0.06), int(H * 0.22), int(W * 0.88), int(H * 0.66))
    smap = []
    for sd in deck["slides"]:
        role = sd["role"] if sd["role"] in roles else "content"
        if role == "content" and sd["figs"] and not sd["bullets"]:
            role = "figure"
        if role == "content" and sd["figs"]:
            role = "two"
        li = None
        if sd.get("layout"):
            for l in layouts:
                if l["name"] == sd["layout"]:
                    li = l["index"]
        if li is None:
            li = roles.get(role)
            if li is None:
                li = roles["content"]
        lay = layouts[li]
        slide = pkg.add_slide(lay)
        rec = {"slide": len(smap) + 1, "plan_no": sd["n"], "role": role, "layout": lay["name"], "layout_index": li,
               "title": sd["title"], "placeholders_used": [], "overrides": [], "figures": [], "claims": [],
               "src": sd["src"], "notes_chars": 0, "from": sd["from"], "change": sd["change"], "time_min": sd["time"], "fit": {}}
        cap_in_ph = False
        phs = [p for p in lay["placeholders"] if p["box"]]
        title_ph = next((p for p in phs if p["kind"] == "title"), None)
        bodies = [p for p in phs if p["kind"] == "body"]
        subs = [p for p in phs if p["kind"] == "subtitle"]
        pics = [p for p in phs if p["kind"] == "picture"]
        bul = sd["bullets"]
        if title_ph is not None:
            start = size_of(title_ph)
            sz, ok, _ = fit_size([(sd["title"], 0)], title_ph["box"][2], title_ph["box"][3], start, 20, TITLE_LADDER)
            slide.add_placeholder_text(title_ph, [(sd["title"], 0)], sz if sz < start else None)
            if sz < start:
                rec["overrides"].append("title size %g->%g pt (ladder)" % (start, sz))
            if not ok:
                warns.append("slide %d: title too long for this layout's title box: keep it <= %s; put detail in the bullets or caption" % (rec["slide"], title_budget(title_ph["box"][2], title_ph["box"][3])))
            rec["placeholders_used"].append("title"); rec["fit"]["title_pt"] = sz
        elif sd["title"]:
            slide.add_textbox((int(W * 0.05), int(H * 0.05), int(W * 0.9), int(H * 0.12)), [(sd["title"], 0)], 28)
            rec["overrides"].append("layout has no title placeholder: title as textbox")
        sub_text = sd["subtitle"] or " / ".join(b["text"] for b in bul if b["level"] == 0)
        used_sub = False
        if role in ("title", "section", "closing") and subs and (sub_text or sd["subtitle"]):
            slide.add_placeholder_text(subs[0], [(sub_text if role == "title" else (sd["subtitle"] or sub_text), 0)])
            rec["placeholders_used"].append("subtitle"); used_sub = True
        fig_ids = [f for f in sd["figs"] if f]
        for f in fig_ids:
            resolve_page_fig(f, figs, st)
        missing = [f for f in fig_ids if f not in figs or not os.path.exists(figs[f]["file"])]
        for f in missing:
            errors.append("slide %d: figure id '%s' unknown (see figures list from init)" % (rec["slide"], f))
        fig_ids = [f for f in fig_ids if f not in missing]
        body_ph = bodies[0] if bodies else None
        body_box = tuple(body_ph["box"]) if body_ph else None
        body_override = None
        if role in ("title", "section", "closing") and subs:
            body_ph = None
        fig_box = None
        if role == "two":
            if len(bodies) >= 2:
                bs = sorted(bodies, key=lambda p: p["box"][0])
                body_ph, body_box = bs[0], tuple(bs[0]["box"])
                fig_box = tuple(bs[1]["box"])
                rec["placeholders_used"].append("body(left)+right area for figure")
            elif body_ph is not None:
                l, t, w, h = body_box
                body_box = (l, t, int(w * 0.5), h); body_override = body_box
                fig_box = (l + int(w * 0.53), t, int(w * 0.47), h)
                rec["overrides"].append("body narrowed to 50% for figure (no two-content layout)")
        if role == "figure":
            fig_box = None if pics else content_box
        if body_ph is not None and (bul or (role in ("content", "two", "closing") and sd["claim"])):
            items = bul if bul else [{"text": sd["claim"], "level": 0, "refs": [], "quote": ""}]
            start = size_of(body_ph)
            sz, ok, lines = fit_size(bullet_paras(items), body_box[2], body_box[3], start, body_floor, BODY_LADDER)
            slide.add_placeholder_text(body_ph, bullet_paras(items), sz if sz < start else None, box=body_override)
            if sz < start:
                rec["overrides"].append("body size %g->%g pt (ladder)" % (start, sz))
            if not ok:
                warns.append("slide %d: body overflows at the %d pt floor (%d lines est.); cut or split bullets" % (rec["slide"], body_floor, lines))
            rec["fit"]["body_pt"] = sz; rec["fit"]["body_fits"] = ok
            rec["placeholders_used"].append("body")
        elif body_ph is not None and role == "figure" and pics and len(fig_ids) == 1 and not bul:
            slide.add_placeholder_text(body_ph, [(caption_text(figs[fig_ids[0]], sd, 1), 0)])  # layout caption placeholder
            cap_in_ph = True
            rec["placeholders_used"].append("caption(body)")
        elif bul and body_ph is None and not (role in ("title", "section", "closing") and subs):
            l, t, w, h = content_box
            if fig_ids:
                w = int(w * 0.5); fig_box = (l + int(content_box[2] * 0.53), t, int(content_box[2] * 0.47), h)
            sz, ok, _ = fit_size(bullet_paras(bul), w, h, 24, body_floor, BODY_LADDER)
            slide.add_textbox((l, t, w, h), bullet_paras(bul), sz)
            rec["overrides"].append("layout has no body placeholder: bullets in textbox at content area (%g pt)" % sz)
            if not ok:
                warns.append("slide %d: text overflows at floor; shorten" % rec["slide"])
        if fig_ids:
            cap_h = 0 if cap_in_ph else int(H * 0.06)
            n = len(fig_ids)
            if role == "figure" and pics and n == 1:
                p0 = pics[0]; b0 = p0["box"]
                boxes = [(b0[0], b0[1], b0[2], b0[3] - cap_h, p0)]
            else:
                l, t, w, h = fig_box or (tuple(pics[0]["box"]) if (role == "figure" and pics) else content_box)
                gap = int(w * 0.03); cw = int((w - gap * (n - 1)) / n)
                boxes = [(l + i * (cw + gap), t, cw, h - cap_h, None) for i in range(n)]
                if role == "figure" and pics:
                    rec["overrides"].append("%d figures: placed side by side in the picture area" % n)
            for fid, (l, t, w, h, ph0) in zip(fig_ids, boxes):
                f = figs[fid]
                sz_ = img_size(f["file"])
                if not sz_:
                    errors.append("slide %d: figure %s unreadable image" % (rec["slide"], fid)); continue
                iw, ih = sz_
                sc = min(w / iw, h / ih)
                pw, phh = int(iw * sc), int(ih * sc)
                pl, pt_ = int(l + (w - pw) / 2), int(t + (h - phh) / 2)
                slide.add_picture(f["file"], (pl, pt_, pw, phh), ph0)
                info = {"img_px": [iw, ih], "box_emu": [pl, pt_, pw, phh], "aspect_err": abs((pw / phh) / (iw / ih) - 1),
                        "how": ("picture placeholder idx %d" % ph0["idx"]) if ph0 else "free picture in content area"}
                cap = caption_text(f, sd, n)
                if not cap_in_ph:
                    slide.add_textbox((l, pt_ + phh + int(H * 0.005), w, int(H * 0.06)), [(cap, 0)], 12, italic=True)
                info.update({"id": fid, "label": f["label"], "page": f["page"], "source_caption": f["caption"][:200], "crop_method": f["method"]})
                rec["figures"].append(info)
                if info["aspect_err"] > 0.01:
                    errors.append("slide %d: figure %s distorted (%.1f%%)" % (rec["slide"], fid, info["aspect_err"] * 100))
            rec["placeholders_used"].append("picture" if any(b[4] is not None for b in boxes) else "picture(area)")
        if sd["src"]:
            dbox = next((p["box"] for p in lay["placeholders"] if p["kind"] == "date" and p["box"]), None)
            if dbox and dbox[1] > H * 0.8:
                box = tuple(dbox)
            else:
                box = (int(W * 0.04), int(H * 0.885), int(W * 0.6), int(H * 0.045))
            slide.add_textbox(box, [(("来源: " if lang.startswith("zh") else "Source: ") + sd["src"], 0)], 9)
        rec["footer"] = []
        if role != "title":
            for p in lay["placeholders"]:
                if p["kind"] == "footer" and footer_text:
                    slide.add_footer(p, footer_text); rec["footer"].append("footer")
                elif p["kind"] == "sldnum":
                    slide.add_footer(p, ""); rec["footer"].append("sldnum")
        notes = sd["notes"].strip()
        if notes or sd["src"]:
            slide.set_notes(notes + (("\n[Sources] " + sd["src"]) if sd["src"] else ""))
            rec["notes_chars"] = len(notes)
        if not notes:
            warns.append("slide %d: no speaker notes" % rec["slide"])
        slide.finish()
        check_claims(rec, sd, bul, fig_ids, srcnorm, allnorm, figs, errors, warns)
        smap.append(rec)
    os.makedirs(OUT, exist_ok=True)
    pkg.save(DECK)
    return finalize_build(st, deck, smap, removed, errors, warns, exc)


def profile_template_safe(prs):
    layouts = []
    for li, lay in enumerate(prs.slide_layouts):
        layouts.append({"master": 0, "index": li, "name": lay.name,
                        "placeholders": [{"idx": p.placeholder_format.idx, "kind": ph_kind(p)} for p in lay.placeholders]})
    return {"layouts": layouts, "roles": choose_roles(layouts), "master_sizes": master_text_sizes(prs), "sha": "", "theme": theme_info(prs)}


# ----------------------------------------------------------------- export + render checks
def soffice_bin():
    for b in ("soffice", "libreoffice", "/usr/bin/soffice", "/usr/lib/libreoffice/program/soffice", "/opt/libreoffice/program/soffice",
              "/Applications/LibreOffice.app/Contents/MacOS/soffice"):
        if shutil.which(b) or os.path.exists(b):
            return shutil.which(b) or b
    return None


def start_export():
    b = soffice_bin()
    st = state()
    os.makedirs(os.path.dirname(PDF), exist_ok=True)
    for p in {PDF, PDF_NATIVE}:
        if os.path.exists(p):
            os.remove(p)
    if not b:
        st["export"] = {"status": "unavailable", "detail": "LibreOffice (soffice) not found"}
        save_state(st); return False
    home = os.path.join(WORK, "lo_home"); os.makedirs(home, exist_ok=True)
    env = dict(os.environ, HOME=home)
    log = open(os.path.join(ST, "export.log"), "w")
    p = subprocess.Popen([b, "--headless", "--norestore", "-env:UserInstallation=file://" + home, "--convert-to", "pdf",
                          "--outdir", os.path.dirname(PDF), DECK], stdout=log, stderr=log, env=env, start_new_session=True)
    st["export"] = {"status": "running", "pid": p.pid, "t0": time.time(), "bin": b}
    save_state(st)
    return True


def finish(wait=45):
    st = state()
    ex = st.get("export", {})
    t_end = time.time() + wait
    while ex.get("status") == "running" and not os.path.exists(PDF_NATIVE) and not os.path.exists(PDF) and time.time() < t_end:
        time.sleep(1)
    time.sleep(0.5)
    if PDF_NATIVE != PDF and os.path.exists(PDF_NATIVE):
        os.replace(PDF_NATIVE, PDF)
    deck = parse_plan(PLAN)
    sm = (jload(os.path.join(ST, "smap.json"), {}) or {}).get("slides", [])
    rep = jload(os.path.join(ST, "build_report.json"), {}) or {}
    errors, warns = list(rep.get("errors", [])), list(rep.get("warns", []))
    render = []
    if os.path.exists(PDF):
        ex["status"] = "done"; ex["seconds"] = round(time.time() - ex.get("t0", time.time()), 1)
        fit_report = None
        if shutil.which("pdftohtml") and import_pptx():
            try:
                from pathlib import Path
                from render_fit import fit
                fit_report = fit(Path(DECK), Path(PDF), already_rendered=True)
                jdump(fit_report, os.path.join(OUT, "title_fit.json"))
                for row in fit_report["after"]:
                    if row["state"] != "clear":
                        warns.append("render: unresolved title fit on slide %s (%s)" % (row["slide"], row["state"]))
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                warns.append("render: title fit could not be measured: %s" % exc)
        render = render_checks(sm, errors, warns)
        if fit_report:
            render["title_fit"] = fit_report["outcome"]
        for w in warns:
            if w.startswith("render"):
                print("WARN", w)
    elif ex.get("status") == "running":
        print("EXPORT still running (%ds); run: python3 %s finish" % (time.time() - ex.get("t0", 0), os.path.abspath(__file__)))
        ex["status"] = "running"
        warns.append("export not finished yet")
    st["export"] = ex
    save_state(st)
    write_result(st, deck, sm, render, errors, warns, st.get("exceptions", []))
    return 0


def render_checks(sm, errors, warns):
    out = {"pdf": PDF, "pdf_sha": sha(PDF)}
    pages = None
    try:
        import fitz
        doc = fitz.open(PDF)
        pages = len(doc)
        texts = [pg.get_text("text") for pg in doc]
        off = []
        for i, pg in enumerate(doc, 1):
            r = pg.rect
            for b in pg.get_text("blocks"):
                if b[3] > r.height * 1.002 or b[2] > r.width * 1.002 or b[1] < -2:
                    off.append(i)
        out["text_off_page"] = sorted(set(off))
        overlap = []
        for i, pg in enumerate(doc, 1):
            bl = [fitz.Rect(b[:4]) for b in pg.get_text("blocks") if (b[4] or "").strip()]
            hit = False
            for a_ in range(len(bl)):
                for b_ in range(a_ + 1, len(bl)):
                    inter = bl[a_] & bl[b_]
                    if max(bl[a_].y1, bl[b_].y1) < pg.rect.height * 0.25:
                        continue  # a wrapped title splits into overlapping blocks; not an overflow
                    if min(bl[a_].y0, bl[b_].y0) > pg.rect.height * 0.86:
                        continue  # footer row: template decoration next to footer/slide number, not body overflow
                    if not inter.is_empty:
                        small = min(bl[a_].get_area(), bl[b_].get_area()) or 1
                        if inter.get_area() > 0.15 * small and inter.height > 3:
                            hit = True
            if hit:
                overlap.append(i)
        out["text_overlap"] = overlap
        out["pdf_images_per_page"] = [len(pg.get_images()) for pg in doc]
    except Exception:
        texts = []
        if have("pdfinfo"):
            rc, o, _ = run(["pdfinfo", PDF], timeout=20)
            m = re.search(r"Pages:\s+(\d+)", o)
            pages = int(m.group(1)) if m else None
        if have("pdftotext"):
            rc, o, _ = run(["pdftotext", "-layout", PDF, "-"], timeout=30)
            texts = o.split("\f")
    out["pdf_pages"] = pages
    if pages is not None and pages != len(sm):
        errors.append("PDF has %s pages but deck has %d slides" % (pages, len(sm)))
    # title order check
    miss = []
    for rec in sm:
        i = rec["slide"] - 1
        if i < len(texts):
            tt = norm(rec["title"])[:18]
            if tt and tt not in norm(texts[i]):
                miss.append(rec["slide"])
    out["title_not_found_on_page"] = miss
    per = []
    imgs = out.get("pdf_images_per_page") or []
    for rec in sm:
        i = rec["slide"] - 1
        row = {"slide": rec["slide"], "pdf_page": i + 1 if (pages and i < pages) else None,
               "title_found": rec["slide"] not in miss if i < len(texts) else None,
               "text_off_page": rec["slide"] in (out.get("text_off_page") or []),
               "pictures_in_pptx": len(rec.get("figures", [])),
               "images_in_pdf_page": imgs[i] if i < len(imgs) else None}
        dev = []
        if row["title_found"] is False:
            dev.append("title text not found on PDF page")
        if row["text_off_page"]:
            dev.append("text outside the page")
        if rec["slide"] in (out.get("text_overlap") or []):
            dev.append("text blocks overlap in the render (body overflow into caption/footer?): shorten this slide")
            row["text_overlap"] = True
        if row["images_in_pdf_page"] is not None and row["images_in_pdf_page"] < row["pictures_in_pptx"]:
            dev.append("fewer images on the PDF page than pictures on the slide")
        row["deviation"] = dev or "none"
        per.append(row)
        if dev:
            warns.append("render slide %d: %s" % (rec["slide"], "; ".join(dev)))
    out["per_slide"] = per
    if miss:
        warns.append("render: slide title not found in PDF page text for slides %s (font/encoding or overflow)" % miss)
    if out.get("text_off_page"):
        errors.append("render: text runs off the page on slides %s" % out["text_off_page"])
    # fonts
    fonts = []
    if have("pdffonts"):
        rc, o, _ = run(["pdffonts", PDF], timeout=20)
        for line in o.splitlines()[2:]:
            parts = line.split()
            if parts:
                fonts.append(parts[0].split("+")[-1])
    out["pdf_fonts"] = sorted(set(fonts))
    st = state()
    th = (st.get("profile") or {}).get("theme", {})
    want = set()
    for k in ("majorFont", "minorFont"):
        for kk in ("latin", "ea"):
            v = (th.get(k) or {}).get(kk)
            if v and not v.startswith("+"):
                want.add(v)
    subs = []
    fl = " ".join(out["pdf_fonts"]).lower().replace(" ", "")
    for f in sorted(want):
        if f.lower().replace(" ", "") not in fl:
            subs.append(f)
    avail = {}
    if have("fc-list"):
        for f in want:
            rc, o, _ = run(["fc-match", f], timeout=10)
            avail[f] = o.strip()
    out["theme_fonts"] = sorted(want)
    def installed(f):
        m = re.search(r'"([^"]+)"', avail.get(f, ""))
        return bool(m) and m.group(1).lower().replace(" ", "") == f.lower().replace(" ", "")
    real = [f for f in subs if not installed(f)]
    out["fonts_installed_but_not_embedded"] = [f for f in subs if installed(f)]
    cjk_fb = [f for f in out["pdf_fonts"] if re.search(r"(?i)cjk|han|hei|song|ming|kai|gothic|wqy|droid", f)]
    out["font_substitution"] = [{"theme_font": f, "rendered_with": avail.get(f, "unknown"),
                                 "cjk_glyphs_rendered_with": cjk_fb or None, "pdf_fonts": out["pdf_fonts"],
                                 "note": "font not installed in the render environment; the pptx keeps the theme font, the PDF uses the substitute (fc-match) and a CJK fallback font for CJK glyphs"} for f in real]
    subs = real
    if subs:
        warns.append("render: theme font(s) %s substituted in PDF (%s); pptx keeps the theme fonts" % (subs, "; ".join(avail.get(f, "?") for f in subs)))
    # previews
    os.makedirs(PREV, exist_ok=True)
    for old in glob.glob(os.path.join(PREV, "*.png")):
        os.remove(old)
    if have("pdftoppm"):
        run(["pdftoppm", "-png", "-r", "60", PDF, os.path.join(PREV, "slide")], timeout=40)
    else:
        try:
            import fitz
            doc = fitz.open(PDF)
            for i, pg in enumerate(doc, 1):
                pg.get_pixmap(dpi=60).save(os.path.join(PREV, "slide-%02d.png" % i))
        except Exception:
            pass
    pngs = sorted(glob.glob(os.path.join(PREV, "*.png")))
    out["previews"] = pngs
    if len(pngs) != len(sm):
        warns.append("render: %d previews for %d slides" % (len(pngs), len(sm)))
    print("export: pdf pages=%s previews=%d fonts=%s substitutions=%s off-page=%s" % (
        pages, len(pngs), ",".join(out["pdf_fonts"])[:120], [s["theme_font"] for s in out["font_substitution"]], out.get("text_off_page")))
    return out


# ----------------------------------------------------------------- inheritance audit (re-open the saved pptx)
def audit_pptx():
    if import_pptx() is None:
        try:
            names = [l["name"] for l in ((state().get("profile") or {}).get("layouts") or [])]
            return lite().audit(DECK, names or None)
        except Exception as e:
            return {"ok": False, "error": "lite audit failed: %s" % e}
    res = {"ok": True, "slides": []}
    try:
        from pptx import Presentation
        prs = Presentation(DECK)
        tpl_layouts = [l["name"] for l in ((state().get("profile") or {}).get("layouts") or [])]
        for i, s in enumerate(prs.slides, 1):
            lay = s.slide_layout
            lay_idx = {p.placeholder_format.idx for p in lay.placeholders}
            used = [p.placeholder_format.idx for p in s.placeholders]
            inh = [i_ for i_ in used if i_ in lay_idx]
            fonts = set()
            for shp in s.shapes:
                if shp.has_text_frame:
                    for p in shp.text_frame.paragraphs:
                        for r in p.runs:
                            if r.font.name:
                                fonts.add(r.font.name)
            row = {"slide": i, "layout": lay.name, "layout_in_template": lay.name in tpl_layouts if tpl_layouts else None,
                   "master": lay.slide_master.name if hasattr(lay.slide_master, "name") else "master0",
                   "placeholders": len(used), "inherited_placeholders": len(inh), "explicit_font_faces": sorted(fonts)}
            if fonts:
                res["ok"] = False
            if tpl_layouts and lay.name not in tpl_layouts:
                res["ok"] = False
            res["slides"].append(row)
        res["masters"] = len(prs.slide_masters)
        res["layouts_available"] = len(prs.slide_layouts)
    except Exception as e:
        res = {"ok": False, "error": str(e)}
    return res


# ----------------------------------------------------------------- result.json
def write_result(st, deck, sm, render, errors, warns, exc):
    sm = sm or []
    fields = st.get("fields") or ["case_id", "status"]
    prof = st.get("profile") or {}
    audit = audit_pptx() if os.path.exists(DECK) else {"ok": False, "error": "no pptx"}
    ex = st.get("export", {})
    wo = st.get("workorder") or {}
    dur = None
    for k in ("duration_minutes", "duration", "time_minutes", "talk_minutes", "minutes"):
        if isinstance(wo.get(k), (int, float)):
            dur = float(wo[k]); break
    times = [r.get("time_min") for r in sm]
    if dur and sm and not all(times):
        words = [max(1, len(r.get("title", "")) + sum(len(c["text"]) for c in r.get("claims", []))) for r in sm]
        tot = sum(words)
        times = [round(t if t else dur * w / tot, 2) for t, w in zip(times, words)]
    for r, t in zip(sm, times):
        r["time_min"] = t
    per = {x["slide"]: x for x in ((render or {}).get("per_slide") or [])}
    content_map = []
    for r in sm:
        content_map.append({
            "slide": r["slide"], "role": r["role"], "layout": r["layout"], "title": r["title"],
            "claims": [{"text": c["text"], "source": c["refs"], "quote": c["quote"], "check": c["quote_status"],
                        "numbers_not_found": c["numbers_unverified"]} for c in r["claims"]],
            "figures": [{"id": f["id"], "label": f["label"], "source_page": f["page"], "source_caption": f["source_caption"],
                         "aspect_error_pct": round(f["aspect_err"] * 100, 3), "placement": f["how"], "crop": f["crop_method"]} for f in r["figures"]],
            "source_locator": r["src"], "notes_chars": r["notes_chars"], "time_min": r.get("time_min"),
            "from_starting_slide": r.get("from") or None, "change": r.get("change") or None, "overrides": r["overrides"],
            "render_check": per.get(r["slide"], "not rendered")})
    jdump(content_map, os.path.join(OUT, "content_map.json"))
    n_claims = sum(len(r["claims"]) for r in sm)
    n_ver = sum(1 for r in sm for c in r["claims"] if c["quote_status"].startswith("verified"))
    n_cited = sum(1 for r in sm for c in r["claims"] if c["refs"] or c["quote"])
    figs_all = [f for r in sm for f in r["figures"]]
    checks = [
        {"check": "template_layouts_inherited", "pass": bool(audit.get("ok")), "detail": "every slide built on a template layout; no explicit font faces on runs (theme fonts inherited)" if audit.get("ok") else str(audit.get("error") or [s for s in audit.get("slides", []) if s["explicit_font_faces"] or s["layout_in_template"] is False][:5])},
        {"check": "template_sample_slides_removed", "pass": True, "detail": "%s sample slide(s) from the template removed; masters/layouts kept" % st.get("removed_template_slides", 0)},
        {"check": "slide_count", "pass": (st.get("required_slides") in (None, len(sm))), "detail": "%d slides; required %s" % (len(sm), st.get("required_slides"))},
        {"check": "text_fits_ladder", "pass": not any("overflow" in w for w in warns), "detail": "title ladder 44..20 pt, body ladder 32..14 pt (floor 14); estimated, then verified on the PDF render"},
        {"check": "figures_aspect_preserved", "pass": all(f["aspect_err"] < 0.01 for f in figs_all), "detail": "%d figures contain-fitted; max aspect error %.3f%%" % (len(figs_all), max([f["aspect_err"] * 100 for f in figs_all] or [0]))},
        {"check": "evidence_mapping", "pass": n_claims == 0 or n_cited == n_claims, "detail": "%d/%d bullets carry a source id; %d verbatim quotes verified in the source text" % (n_cited, n_claims, n_ver)},
        {"check": "speaker_notes", "pass": all(r["notes_chars"] > 0 for r in sm), "detail": "%d/%d slides with notes" % (sum(1 for r in sm if r["notes_chars"]), len(sm))},
        {"check": "footer_and_slide_number", "pass": all(r.get("footer") for r in sm if r["role"] != "title") if prof.get("master_placeholders") and "sldnum" in prof.get("master_placeholders", []) else None, "detail": "date/footer/slide-number placeholders cloned from each slide's layout (inherited position/style); title slide exempt"},
        {"check": "pdf_export", "pass": bool(render) and render.get("pdf_pages") == len(sm), "detail": ("PDF pages %s vs %d slides; LibreOffice %ss" % (render.get("pdf_pages"), len(sm), ex.get("seconds"))) if render else "export %s" % ex.get("status")},
        {"check": "render_text_on_page", "pass": (not render.get("text_off_page")) if render else None, "detail": "no text block outside the page in the PDF" if render else "not rendered"},
        {"check": "render_titles_match", "pass": (not render.get("title_not_found_on_page")) if render else None, "detail": "each slide title found on the matching PDF page; missing: %s" % (render.get("title_not_found_on_page") if render else "n/a")},
        {"check": "font_substitution_recorded", "pass": True, "detail": render.get("font_substitution") if render else "not rendered"},
    ]
    if dur:
        checks.append({"check": "talk_time", "pass": abs(sum(t or 0 for t in times) - dur) <= max(1.0, dur * 0.15), "detail": "planned %.1f min vs %.1f min" % (sum(t or 0 for t in times), dur)})
    exc_all = list(exc) + [{"type": "error", "detail": e} for e in errors]
    status = "completed"
    if errors or not os.path.exists(DECK):
        status = "partial"
    if not os.path.exists(DECK):
        status = "failed" if not sm else "partial"
    if not render:
        status = "partial"
        exc_all.append({"type": "export", "detail": "PDF export %s: %s" % (ex.get("status"), ex.get("detail", "see /app/work/ppt/export.log"))})
    editable = {"path": DECK if os.path.exists(DECK) else None, "sha256_16": sha(DECK) if os.path.exists(DECK) else None,
                "format": "pptx (OOXML; python-pptx %s)" % _pptx_version(), "slides": len(sm),
                "template": {"path": prof.get("path"), "sha256_16": prof.get("sha"), "aspect": prof.get("aspect"),
                             "theme": prof.get("theme", {}).get("theme_name"), "theme_fonts": {k: prof.get("theme", {}).get(k) for k in ("majorFont", "minorFont")},
                             "layouts_used": sorted({r["layout"] for r in sm}), "role_fallbacks": (prof.get("roles") or {}).get("_fallbacks")},
                "slide_structure": [{"slide": r["slide"], "role": r["role"], "layout": r["layout"], "title": r["title"]} for r in sm],
                "plan": os.path.join(OUT, "slide_plan.md"), "notes": "speaker notes stored in each slide's notes page (with [Sources] line)"}
    export = {"pdf": PDF if os.path.exists(PDF) else None, "previews_dir": PREV, "render": render or None,
              "renderer": ex.get("bin"), "status": ex.get("status")}
    changes = [{"slide": r["slide"], "from": r.get("from"), "change": r.get("change"), "overrides": r["overrides"]} for r in sm]
    record = {"tool": VERSION, "built_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "inputs": {"template": prof.get("path"), "starting_deck": st.get("starting"),
              "sources": st.get("sources")}, "rerun": "python3 <skill>/scripts/ppt.py init && python3 <skill>/scripts/ppt.py build  (plan: /app/output/slide_plan.md copied to /app/work/plan.md)",
              "export": export, "changes": changes, "inheritance_audit": audit}
    jdump(record, os.path.join(OUT, "render_record.json"))
    uncertainty = [w for w in warns if "number" in w or "quote" in w or "font" in w or "crop" in w][:20]
    res = jload(RESULT, {}) or {}
    plan_res = deck.get("result", {}) if deck else {}
    for k in fields:
        kl = k.lower()
        if k == "case_id":
            v = st.get("case_id")
        elif kl == "status":
            v = status
        elif any(w in kl for w in ("editable", "pptx", "deck", "presentation", "source_file")) or kl in ("editable_source", "source"):
            v = editable
        elif any(w in kl for w in ("export", "render", "pdf", "preview")):
            v = export
        elif any(w in kl for w in ("content_map", "evidence", "mapping", "claim_source", "claim", "trace", "provenance")):
            v = content_map
        elif any(w in kl for w in ("compliance", "check", "validation", "qa", "verification")):
            v = checks
        elif any(w in kl for w in ("exception", "error", "issue", "failure", "limitation")):
            v = exc_all
        elif any(w in kl for w in ("change", "version", "modification", "revision", "record", "log")):
            v = record
        elif any(w in kl for w in ("plan", "outline", "structure", "storyline", "slides")):
            v = {"storyline": deck["meta"].get("storyline", "") if deck else "", "slides": editable["slide_structure"], "file": editable["plan"]}
        elif any(w in kl for w in ("time", "duration", "schedule")):
            v = {"target_min": dur, "per_slide": [{"slide": r["slide"], "min": r.get("time_min")} for r in sm]}
        elif any(w in kl for w in ("note", "script", "speaker")):
            v = [{"slide": r["slide"], "chars": r["notes_chars"]} for r in sm]
        elif any(w in kl for w in ("uncertain", "confidence", "risk")):
            v = uncertainty or ["no unverified numbers or quotes flagged by the checker"]
        elif any(w in kl for w in ("template", "layout", "master", "inherit")):
            v = {"template": editable["template"], "audit": audit}
        elif any(w in kl for w in ("figure", "chart", "table", "image")):
            v = [f for r in content_map for f in r["figures"]]
        else:
            v = plan_res.get(k) or res.get(k) or "see /app/output/render_record.json and content_map.json"
        if k in plan_res and k not in ("case_id", "status"):
            v = {"summary": plan_res[k], "data": v} if not isinstance(v, str) else plan_res[k]
        res[k] = v
    res["case_id"] = st.get("case_id")
    if "status" not in res:
        res["status"] = status
    res["uncertainty"] = res.get("uncertainty") if "uncertainty" in fields else (uncertainty or [])
    res["artifacts"] = {"pptx": DECK, "pdf": PDF if os.path.exists(PDF) else None, "previews": PREV,
                        "content_map": os.path.join(OUT, "content_map.json"), "render_record": os.path.join(OUT, "render_record.json"),
                        "plan": os.path.join(OUT, "slide_plan.md")}
    jdump(res, RESULT)
    print("result.json written: status=%s slides=%d errors=%d warns=%d claims=%d verified_quotes=%d" % (status, len(sm), len(errors), len(warns), n_claims, n_ver))


def _pptx_version():
    if import_pptx() is None:
        return "n/a; written by the stdlib ooxml_lite writer"
    try:
        import pptx
        return pptx.__version__
    except Exception:
        return "n/a"


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("init", "build", "finish", "audit"):
        print(__doc__); return 2
    c = sys.argv[1]
    if c == "init":
        return cmd_init(sys.argv[2:])
    if c == "build":
        return cmd_build(sys.argv[2:])
    if c == "finish":
        return finish(wait=50)
    if c == "audit":
        print(json.dumps(audit_pptx(), ensure_ascii=False, indent=1)[:3500])
        return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
