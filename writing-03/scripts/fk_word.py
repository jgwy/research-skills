"""Word-to-Word template fitting: the manuscript's content is moved into the Word template (its styles, page
setup, headers/footers), pseudo-headings (bold, short, numbered paragraphs) become real Heading styles, direct
formatting that fights the template is removed, captions get the Caption style. Needs python-docx."""
import copy, re

HEAD_WORDS = re.compile(r"(?i)^(abstract|introduction|background|methods?|materials and methods|results|discussion|"
                        r"conclusions?|acknowledg\w*|references|bibliography|appendix|funding|data availability|summary)\b")


def para_text(p):
    return "".join(r.text for r in p.runs).strip() if p.runs else p.text.strip()


def is_all_bold(p, normal_size=None):
    runs = [r for r in p.runs if r.text.strip()]
    if not runs:
        return False
    return all(r.bold or (p.style is not None and p.style.font.bold) for r in runs)


def classify(doc):
    """Return a list of (kind, element, info) for the body in order."""
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    out = []
    body = doc.element.body
    first_text_seen = False
    for el in body.iterchildren():
        tag = el.tag.split("}")[-1]
        if tag == "tbl":
            out.append(("table", el, {}))
            continue
        if tag != "p":
            continue
        p = Paragraph(el, doc)
        t = para_text(p)
        sname = p.style.name if p.style is not None else ""
        if not t:
            out.append(("empty", el, {}))
            continue
        if sname.lower().startswith("heading"):
            m = re.search(r"(\d)", sname)
            out.append(("heading", el, {"level": int(m.group(1)) if m else 1, "text": t, "was": sname}))
        elif sname.lower() == "title":
            out.append(("title", el, {"text": t}))
        elif not first_text_seen and is_all_bold(p) and len(t) < 250:
            out.append(("title", el, {"text": t, "was": "bold paragraph"}))
        elif is_all_bold(p) and len(t) < 120 and (re.match(r"^(\d+(\.\d+)*)\.?\s+\S", t) or HEAD_WORDS.match(t)):
            m = re.match(r"^(\d+(?:\.\d+)*)\.?\s+", t)
            lvl = (m.group(1).count(".") + 1) if m else 1
            out.append(("heading", el, {"level": lvl, "text": t, "was": "bold paragraph (pseudo-heading)"}))
        elif re.match(r"^(Table|Fig\.?|Figure)\s*\d+[.:]?\s", t):
            out.append(("caption", el, {"text": t, "kind": "table" if t.startswith("Table") else "figure"}))
        elif re.match(r"^\[\d+\]\s|^\d+\.\s+[A-Z][a-z]+\s+[A-Z]{1,3}[,.]", t):
            out.append(("reference", el, {"text": t}))
        else:
            out.append(("text", el, {"text": t}))
        first_text_seen = True
    return out


def strip_direct_format(el, keep_bold_italic_in_text=True):
    """Remove run-level font/size (and bold for headings) so the template style governs."""
    W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    removed = 0
    for rpr in el.iter(W + "rPr"):
        for child in list(rpr):
            name = child.tag.split("}")[-1]
            if name in ("rFonts", "sz", "szCs", "color") or (not keep_bold_italic_in_text and name in ("b", "bCs")):
                rpr.remove(child)
                removed += 1
    ppr = el.find(W + "pPr")
    if ppr is not None:
        for child in list(ppr):
            if child.tag.split("}")[-1] in ("spacing", "ind", "jc", "numPr"):
                ppr.remove(child)
                removed += 1
    return removed


def set_style(el, style_id):
    W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    from lxml import etree
    ppr = el.find(W + "pPr")
    if ppr is None:
        ppr = etree.SubElement(el, W + "pPr")
        el.remove(ppr)
        el.insert(0, ppr)
    ps = ppr.find(W + "pStyle")
    if ps is None:
        ps = etree.SubElement(ppr, W + "pStyle")
        ppr.remove(ps)
        ppr.insert(0, ps)
    ps.set(W + "val", style_id)


def style_id(doc, name, fallback):
    for s in doc.styles:
        try:
            if s.name == name:
                return s.style_id
        except Exception:
            pass
    return fallback


def fit(manuscript, template, out_docx, caption_table="above"):
    """Restyle the manuscript in place (its package keeps images, footnotes, comments, fields, revisions) after
    importing the template's style definitions and page setup."""
    from docx import Document
    src = Document(manuscript)
    tpl = Document(template)
    W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    changes, human = [], []
    # 1. template styles replace the manuscript's style definitions
    s_el, t_el = src.styles.element, tpl.styles.element
    for child in list(s_el):
        s_el.remove(child)
    for child in t_el:
        s_el.append(copy.deepcopy(child))
    changes.append({"action": "style definitions (docDefaults, Normal, Heading 1-n, Title, Caption, ...) imported from the template"})
    # an explicit font name must win over a theme font reference (Word gives the theme attribute precedence, and
    # renderers without the theme font fall back to a different family)
    fixed = 0
    for rf in s_el.iter(W + "rFonts"):
        if rf.get(W + "ascii") or rf.get(W + "hAnsi"):
            for att in ("asciiTheme", "hAnsiTheme", "cstheme", "eastAsiaTheme"):
                if rf.get(W + att) is not None and (att != "eastAsiaTheme" or rf.get(W + "eastAsia")):
                    del rf.attrib[W + att]
                    fixed += 1
    if fixed:
        changes.append({"action": "%d theme-font references removed where the template style names an explicit font" % fixed})
    # 2. page setup from the template (size, margins, columns); header/footer references are template-package specific
    body = src.element.body
    t_sect = tpl.element.body.find(W + "sectPr")
    s_sect = body.find(W + "sectPr")
    if t_sect is not None:
        new_sect = copy.deepcopy(t_sect)
        dropped = 0
        for ref in list(new_sect):
            if ref.tag.split("}")[-1] in ("headerReference", "footerReference"):
                new_sect.remove(ref)
                dropped += 1
        if s_sect is not None:
            for ref in s_sect:
                if ref.tag.split("}")[-1] in ("headerReference", "footerReference"):
                    new_sect.insert(0, copy.deepcopy(ref))
            body.replace(s_sect, new_sect)
        else:
            body.append(new_sect)
        changes.append({"action": "page size, margins and columns taken from the template section properties"})
        if dropped:
            human.append("the template defines %d header/footer part(s); they were not transplanted automatically - add them in Word (Insert > Header) if required" % dropped)
    ids = {"title": style_id(src, "Title", "Title"), "caption": style_id(src, "Caption", "Caption"),
           "normal": style_id(src, "Normal", "Normal")}
    for lvl in (1, 2, 3):
        ids["h%d" % lvl] = style_id(src, "Heading %d" % lvl, "Heading%d" % lvl)
    have = {st.style_id for st in src.styles}
    items = classify(src)
    counts = {"heading": 0, "pseudo_heading": 0, "caption": 0, "table": 0, "text": 0, "reference": 0, "title": 0}
    seq = []
    for kind, el, info in items:
        if kind == "empty":
            continue
        if kind == "table":
            counts["table"] += 1
            seq.append(("table", None))
            continue
        if kind == "title":
            strip_direct_format(el, keep_bold_italic_in_text=False)
            set_style(el, ids["title"])
            counts["title"] += 1
            changes.append({"action": "title paragraph -> style '%s' (was %s)" % (ids["title"], info.get("was", "Title"))})
        elif kind == "heading":
            lvl = min(info["level"], 3)
            sid = ids["h%d" % lvl]
            strip_direct_format(el, keep_bold_italic_in_text=False)
            set_style(el, sid)
            counts["heading"] += 1
            if "pseudo" in info.get("was", ""):
                counts["pseudo_heading"] += 1
                changes.append({"action": "pseudo-heading '%s' (manual bold/size) -> real style %s, level %d (navigation pane / TOC)" % (info["text"][:50], sid, lvl)})
        elif kind == "caption":
            strip_direct_format(el)
            if ids["caption"] in have:
                set_style(el, ids["caption"])
                changes.append({"action": "caption '%s' -> style %s" % (info["text"][:40], ids["caption"])})
            else:
                human.append("template has no Caption style; caption '%s' kept as Normal" % info["text"][:40])
            counts["caption"] += 1
        else:
            n = strip_direct_format(el)
            if n:
                changes.append({"action": "%s paragraph '%s...': %d direct-format overrides removed so the template style applies" % (kind, info["text"][:30], n)})
            counts["text" if kind == "text" else "reference"] += 1
        seq.append((kind, info.get("kind")))
    order_ok = True
    for i, (k, sub) in enumerate(seq):
        if k == "table":
            prev = seq[i - 1] if i else (None, None)
            nxt = seq[i + 1] if i + 1 < len(seq) else (None, None)
            if caption_table == "above" and not (prev[0] == "caption" and prev[1] == "table"):
                order_ok = False
                human.append("table #%d has no caption directly above it" % (sum(1 for x in seq[:i] if x[0] == "table") + 1))
            if caption_table == "below" and not (nxt[0] == "caption" and nxt[1] == "table"):
                order_ok = False
    src.save(out_docx)
    return {"counts": counts, "changes": changes, "human": human, "caption_order_ok": order_ok}


def texts(path):
    from docx import Document
    d = Document(path)
    paras = [para_text(p) for p in d.paragraphs if para_text(p)]
    cells = [c.text.strip() for t in d.tables for r in t.rows for c in r.cells]
    styles = [(para_text(p)[:40], p.style.name) for p in d.paragraphs if para_text(p)]
    return paras, cells, styles
