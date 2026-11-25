"""Markdown -> DOCX (stdlib OOXML), HTML, and PDF/PNG previews with graceful fallbacks."""
import html
import os
import re
import shutil
import subprocess
import time
import zipfile

CT = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
</Types>"""
RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""
DOC_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"""
STYLES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:eastAsia="SimSun"/><w:sz w:val="22"/></w:rPr></w:rPrDefault>
<w:pPrDefault><w:pPr><w:spacing w:after="120" w:line="300" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>
<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:basedOn w:val="Normal"/><w:pPr><w:jc w:val="center"/></w:pPr><w:rPr><w:b/><w:sz w:val="36"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/><w:pPr><w:outlineLvl w:val="0"/></w:pPr><w:rPr><w:b/><w:sz w:val="30"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:basedOn w:val="Normal"/><w:pPr><w:outlineLvl w:val="1"/></w:pPr><w:rPr><w:b/><w:sz w:val="26"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading3"><w:name w:val="heading 3"/><w:basedOn w:val="Normal"/><w:pPr><w:outlineLvl w:val="2"/></w:pPr><w:rPr><w:b/><w:sz w:val="23"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Quote"><w:name w:val="Quote"/><w:basedOn w:val="Normal"/><w:pPr><w:ind w:left="567"/></w:pPr><w:rPr><w:i/><w:color w:val="555555"/></w:rPr></w:style>
</w:styles>"""


def _runs(text):
    """**bold** and *italic* inline markup -> w:r elements."""
    out = []
    for part in re.split(r"(\*\*[^*]+\*\*|\*[^*]+\*)", text):
        if not part:
            continue
        rpr = ""
        if part.startswith("**") and part.endswith("**"):
            part, rpr = part[2:-2], "<w:rPr><w:b/></w:rPr>"
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            part, rpr = part[1:-1], "<w:rPr><w:i/></w:rPr>"
        out.append(f'<w:r>{rpr}<w:t xml:space="preserve">{html.escape(part, quote=False)}</w:t></w:r>')
    return "".join(out)


def _para(text, style=None):
    ppr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    return f"<w:p>{ppr}{_runs(text)}</w:p>"


def _table(rows):
    cells_xml = []
    for r in rows:
        tds = "".join(f'<w:tc><w:tcPr><w:tcW w:w="0" w:type="auto"/></w:tcPr>{_para(c.strip())}</w:tc>' for c in r)
        cells_xml.append(f"<w:tr>{tds}</w:tr>")
    borders = "".join(f'<w:{b} w:val="single" w:sz="4" w:space="0" w:color="999999"/>' for b in ("top", "left", "bottom", "right", "insideH", "insideV"))
    return f'<w:tbl><w:tblPr><w:tblW w:w="5000" w:type="pct"/><w:tblBorders>{borders}</w:tblBorders></w:tblPr>{"".join(cells_xml)}</w:tbl>'


def md_to_docx(md, path):
    body = []
    lines = md.splitlines()
    i = 0
    while i < len(lines):
        ln = lines[i].rstrip()
        if not ln.strip():
            i += 1
            continue
        if ln.lstrip().startswith("|"):
            rows = []
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                cells = [c for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r"\s*:?-{2,}:?\s*", c) for c in cells):
                    rows.append(cells)
                i += 1
            body.append(_table(rows))
            continue
        m = re.match(r"^(#{1,4})\s+(.*)$", ln)
        if m:
            lvl = len(m.group(1))
            body.append(_para(m.group(2), "Title" if lvl == 1 else f"Heading{min(lvl - 1, 3)}"))
        elif re.match(r"^\s*[-*]\s+", ln):
            body.append(_para("• " + re.sub(r"^\s*[-*]\s+", "", ln)))
        elif ln.startswith(">"):
            body.append(_para(ln.lstrip("> "), "Quote"))
        else:
            body.append(_para(ln))
        i += 1
    doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
           + "".join(body) +
           '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1440" w:right="1300" w:bottom="1440" w:left="1300"/></w:sectPr>'
           "</w:body></w:document>")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CT)
        z.writestr("_rels/.rels", RELS)
        z.writestr("word/_rels/document.xml.rels", DOC_RELS)
        z.writestr("word/document.xml", doc)
        z.writestr("word/styles.xml", STYLES)
    return path


def md_to_html(md, title="Document"):
    out, in_table, in_list = [], False, False
    for ln in md.splitlines():
        s = ln.rstrip()
        if s.lstrip().startswith("|"):
            cells = s.strip().strip("|").split("|")
            if all(re.fullmatch(r"\s*:?-{2,}:?\s*", c) for c in cells):
                continue
            if not in_table:
                out.append("<table>")
                in_table = True
            out.append("<tr>" + "".join(f"<td>{_inline(c.strip())}</td>" for c in cells) + "</tr>")
            continue
        if in_table:
            out.append("</table>")
            in_table = False
        if re.match(r"^\s*[-*]\s+", s):
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{_inline(re.sub(r'^\s*[-*]\s+', '', s))}</li>")
            continue
        if in_list:
            out.append("</ul>")
            in_list = False
        m = re.match(r"^(#{1,4})\s+(.*)$", s)
        if m:
            out.append(f"<h{len(m.group(1))}>{_inline(m.group(2))}</h{len(m.group(1))}>")
        elif s.startswith(">"):
            out.append(f"<blockquote>{_inline(s.lstrip('> '))}</blockquote>")
        elif s.strip():
            out.append(f"<p>{_inline(s)}</p>")
    if in_table:
        out.append("</table>")
    if in_list:
        out.append("</ul>")
    css = ("body{font-family:'Noto Sans CJK SC','Noto Serif CJK SC','WenQuanYi Micro Hei','PingFang SC','Microsoft YaHei',sans-serif;"
           "max-width:820px;margin:32px auto;line-height:1.7;color:#222;padding:0 16px}"
           "table{border-collapse:collapse;width:100%;font-size:13px}td{border:1px solid #bbb;padding:4px 6px;vertical-align:top}"
           "blockquote{color:#555;border-left:3px solid #ccc;margin:0;padding-left:12px}h1{text-align:center}")
    return (f"<!doctype html><html><head><meta charset='utf-8'><title>{html.escape(title)}</title>"
            f"<style>{css}</style></head><body>" + "\n".join(out) + "</body></html>")


def _inline(t):
    t = html.escape(t, quote=False)
    t = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<i>\1</i>", t)
    return t


def render_previews(docx_path, html_path, out_dir, timeout=40):
    """PDF + PNG preview within one overall time budget (default 40 s): office renderer, headless browser, pandoc,
    then PyMuPDF (HTML story) as the last resort. Returns produced files, the method and failed attempts."""
    t_end = time.time() + timeout
    left = lambda: max(1.0, t_end - time.time())  # noqa: E731
    res = {"pdf": None, "png": None, "method": None, "attempts": []}
    pdf = os.path.join(out_dir, os.path.splitext(os.path.basename(docx_path))[0] + ".pdf")

    def ok():
        return os.path.isfile(pdf) and os.path.getsize(pdf) > 500

    def run(name, args):
        if res["pdf"] or time.time() >= t_end:
            return
        try:
            subprocess.run(args, capture_output=True, timeout=left())
            if ok():
                res.update(pdf=pdf, method=name)
        except Exception as e:  # noqa
            res["attempts"].append(f"{name}: {type(e).__name__}")

    for exe in ("soffice", "libreoffice"):
        if shutil.which(exe):
            run(exe, [exe, "--headless", "--convert-to", "pdf", "--outdir", out_dir, docx_path])
    for exe in ("chromium", "chromium-browser", "google-chrome", "chrome", "headless_shell"):
        if shutil.which(exe):
            run(exe, [exe, "--headless", "--no-sandbox", "--disable-gpu", f"--print-to-pdf={pdf}",
                      "file://" + os.path.abspath(html_path)])
    if shutil.which("pandoc"):
        for eng in ("xelatex", "wkhtmltopdf", "weasyprint"):
            if shutil.which(eng):
                args = ["pandoc", html_path, "-o", pdf, f"--pdf-engine={eng}"]
                if eng == "xelatex":
                    args += ["-V", "CJKmainfont=Noto Sans CJK SC"]
                run(f"pandoc+{eng}", args)
    if not res["pdf"] and time.time() < t_end:
        try:  # PyMuPDF: lay out the HTML as a story (no external renderer needed)
            import fitz  # type: ignore
            story = fitz.Story(html=open(html_path, encoding="utf-8").read())
            writer = fitz.DocumentWriter(pdf)
            rect = fitz.paper_rect("a4")
            where = rect + (50, 50, -50, -50)
            more = 1
            while more:
                dev = writer.begin_page(rect)
                more, _ = story.place(where)
                story.draw(dev)
                writer.end_page()
            writer.close()
            if ok():
                res.update(pdf=pdf, method="pymupdf")
        except Exception as e:  # noqa
            res["attempts"].append(f"pymupdf: {type(e).__name__}")
    if res["pdf"]:
        base = os.path.join(out_dir, os.path.splitext(os.path.basename(pdf))[0] + "_page")
        if shutil.which("pdftoppm") and time.time() < t_end:
            try:
                subprocess.run(["pdftoppm", "-png", "-r", "70", "-f", "1", "-l", "2", res["pdf"], base],
                               capture_output=True, timeout=left())
            except Exception as e:  # noqa
                res["attempts"].append(f"pdftoppm: {type(e).__name__}")
        pngs = sorted(f for f in os.listdir(out_dir) if f.startswith(os.path.basename(base)) and f.endswith(".png"))
        if not pngs:
            try:
                import fitz  # type: ignore
                doc = fitz.open(res["pdf"])
                for i in range(min(2, doc.page_count)):
                    doc[i].get_pixmap(dpi=70).save(f"{base}-{i+1}.png")
                pngs = sorted(f for f in os.listdir(out_dir) if f.startswith(os.path.basename(base)) and f.endswith(".png"))
            except Exception as e:  # noqa
                res["attempts"].append(f"pymupdf png: {type(e).__name__}")
        res["png"] = [os.path.join(out_dir, f) for f in pngs] or None
    return res
