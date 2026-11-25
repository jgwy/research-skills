"""Rendering helpers: Markdown -> HTML, minimal DOCX writer, DOCX/PDF/PNG previews with fallbacks.

Part of intro_kit (see intro_kit.py for the command-line interface). Stdlib only."""
import html
import os
import re
import subprocess
import zipfile

from ik_util import read_text, which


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

