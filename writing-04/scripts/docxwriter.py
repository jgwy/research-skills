"""Minimal, dependency-free .docx writer for the manuscript (headings, paragraphs, bold/italic, superscript,
yellow highlight for open items, pipe tables, captions, PNG/JPEG figures). Word and LibreOffice open it as a normal
editable document with real Heading 1-3 styles, so the outline/navigation pane works.

    from docxwriter import write_docx
    write_docx(blocks, "/app/output/manuscript.docx", lang="zh")
blocks: list of dicts {kind: title|heading|para|caption|table|image|refs, level, text, path}
Inline markup inside text: **bold**, *italic*, ^sup^, ==highlight==.
"""
import os
import re
import struct
import zipfile
from xml.sax.saxutils import escape

CT = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Default Extension="png" ContentType="image/png"/>
<Default Extension="jpeg" ContentType="image/jpeg"/>
<Default Extension="jpg" ContentType="image/jpeg"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
</Types>"""

RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
</Relationships>"""

CORE = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
<dc:title>%s</dc:title><dc:creator>evidence-locked-paper-writer (draft for author revision)</dc:creator>
</cp:coreProperties>"""


def _styles(east_asia_font):
    def st(sid, name, size, bold=False, based="Normal", outline=None, spacing_before=0, center=False, italic=False):
        ppr = '<w:pPr><w:keepNext/><w:spacing w:before="%d" w:after="120"/>%s%s</w:pPr>' % (
            spacing_before, '<w:jc w:val="center"/>' if center else "",
            '<w:outlineLvl w:val="%d"/>' % outline if outline is not None else "")
        rpr = '<w:rPr>%s%s<w:sz w:val="%d"/></w:rPr>' % ("<w:b/>" if bold else "", "<w:i/>" if italic else "", size)
        return ('<w:style w:type="paragraph" w:styleId="%s"><w:name w:val="%s"/><w:basedOn w:val="%s"/>'
                '<w:next w:val="Normal"/><w:qFormat/>%s%s</w:style>') % (sid, name, based, ppr, rpr)
    return ("""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="%s" w:cs="Times New Roman"/><w:sz w:val="22"/><w:lang w:val="en-US" w:eastAsia="zh-CN"/></w:rPr></w:rPrDefault>
<w:pPrDefault><w:pPr><w:spacing w:after="120" w:line="300" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>
%s%s%s%s%s
<w:style w:type="table" w:styleId="TableGrid"><w:name w:val="Table Grid"/><w:tblPr><w:tblBorders>
<w:top w:val="single" w:sz="4" w:space="0" w:color="808080"/><w:left w:val="single" w:sz="4" w:space="0" w:color="808080"/>
<w:bottom w:val="single" w:sz="4" w:space="0" w:color="808080"/><w:right w:val="single" w:sz="4" w:space="0" w:color="808080"/>
<w:insideH w:val="single" w:sz="4" w:space="0" w:color="808080"/><w:insideV w:val="single" w:sz="4" w:space="0" w:color="808080"/>
</w:tblBorders></w:tblPr></w:style>
</w:styles>""" % (east_asia_font,
                  st("Title", "Title", 32, True, outline=None, center=True, spacing_before=0),
                  st("Heading1", "heading 1", 28, True, outline=0, spacing_before=240),
                  st("Heading2", "heading 2", 24, True, outline=1, spacing_before=200),
                  st("Heading3", "heading 3", 22, True, outline=2, spacing_before=160),
                  st("Caption", "caption", 20, False, italic=False)))


INLINE_RE = re.compile(r"(\*\*[^*]+\*\*|\*[^*\s][^*]*\*|\^[^^\s]+\^|==[^=]+==)")


def _runs(text):
    out = []
    for part in INLINE_RE.split(text):
        if not part:
            continue
        rpr = ""
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            part, rpr = part[2:-2], "<w:b/>"
        elif part.startswith("==") and part.endswith("==") and len(part) > 4:
            part, rpr = part[2:-2], '<w:highlight w:val="yellow"/>'
        elif part.startswith("^") and part.endswith("^") and len(part) > 2:
            part, rpr = part[1:-1], '<w:vertAlign w:val="superscript"/>'
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            part, rpr = part[1:-1], "<w:i/>"
        lines = part.split("\n")
        for i, ln in enumerate(lines):
            if i:
                out.append("<w:r><w:br/></w:r>")
            out.append('<w:r>%s<w:t xml:space="preserve">%s</w:t></w:r>' % (
                "<w:rPr>%s</w:rPr>" % rpr if rpr else "", escape(ln)))
    return "".join(out)


def _para(text, style=None, center=False):
    ppr = ""
    if style or center:
        ppr = "<w:pPr>%s%s</w:pPr>" % ('<w:pStyle w:val="%s"/>' % style if style else "",
                                       '<w:jc w:val="center"/>' if center else "")
    return "<w:p>%s%s</w:p>" % (ppr, _runs(text))


def _table(text):
    rows = []
    for ln in text.strip().split("\n"):
        ln = ln.strip()
        if not ln.startswith("|"):
            continue
        cells = [c.strip() for c in ln.strip("|").split("|")]
        if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
            continue
        rows.append(cells)
    if not rows:
        return _para(text)
    ncol = max(len(r) for r in rows)
    xml = ['<w:tbl><w:tblPr><w:tblStyle w:val="TableGrid"/><w:tblW w:w="0" w:type="auto"/></w:tblPr><w:tblGrid>']
    xml += ['<w:gridCol w:w="%d"/>' % int(9000 / ncol)] * ncol
    xml.append("</w:tblGrid>")
    for ri, r in enumerate(rows):
        xml.append("<w:tr>")
        for ci in range(ncol):
            c = r[ci] if ci < len(r) else ""
            if ri == 0:
                c = "**%s**" % c if c else c
            xml.append('<w:tc><w:tcPr><w:tcW w:w="%d" w:type="dxa"/></w:tcPr>%s</w:tc>' % (int(9000 / ncol), _para(c)))
        xml.append("</w:tr>")
    xml.append("</w:tbl>")
    return "".join(xml) + _para("")


def _img_size(path):
    with open(path, "rb") as f:
        head = f.read(26)
        if head[:8] == b"\x89PNG\r\n\x1a\n":
            w, h = struct.unpack(">II", head[16:24])
            return w, h, "png"
        f.seek(0)
        data = f.read()
    if data[:2] == b"\xff\xd8":
        i = 2
        while i < len(data):
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xC0, 0xC1, 0xC2):
                h, w = struct.unpack(">HH", data[i + 5:i + 9])
                return w, h, "jpeg"
            seg = struct.unpack(">H", data[i + 2:i + 4])[0]
            i += 2 + seg
    return None


def _image(rid, idx, w, h):
    max_w = 5.8 * 914400
    cx = int(max_w)
    cy = int(max_w * h / max(w, 1))
    if cy > 7.5 * 914400:
        cy = int(7.5 * 914400)
        cx = int(cy * w / max(h, 1))
    return ('<w:p><w:pPr><w:jc w:val="center"/></w:pPr><w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0">'
            '<wp:extent cx="%d" cy="%d"/><wp:docPr id="%d" name="Figure %d"/>'
            '<a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
            '<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
            '<pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">'
            '<pic:nvPicPr><pic:cNvPr id="%d" name="img%d"/><pic:cNvPicPr/></pic:nvPicPr>'
            '<pic:blipFill><a:blip r:embed="%s"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
            '<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="%d" cy="%d"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
            '</pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>') % (
        cx, cy, idx, idx, idx, idx, rid, cx, cy)


def write_docx(blocks, path, lang="en", title="Manuscript"):
    body, rels, media = [], [], []
    for b in blocks:
        k = b["kind"]
        if k == "title":
            body.append(_para(b["text"], "Title"))
        elif k == "heading":
            body.append(_para(b["text"], "Heading%d" % min(max(b.get("level", 1), 1), 3)))
        elif k == "caption":
            body.append(_para(b["text"], "Caption"))
        elif k == "table":
            body.append(_table(b["text"]))
        elif k == "image":
            p = b.get("path")
            info = _img_size(p) if p and os.path.exists(p) else None
            if info:
                n = len(media) + 1
                rid = "rIdImg%d" % n
                name = "image%d.%s" % (n, info[2])
                media.append((name, p))
                rels.append('<Relationship Id="%s" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/%s"/>' % (rid, name))
                body.append(_image(rid, n, info[0], info[1]))
            else:
                body.append(_para("==[Figure file not available: %s]==" % (p or b.get("text", ""))))
        else:
            body.append(_para(b["text"]))
    doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
           'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
           'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing">'
           '<w:body>%s<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1440" w:right="1300" '
           'w:bottom="1440" w:left="1300" w:header="708" w:footer="708" w:gutter="0"/></w:sectPr></w:body></w:document>') % "".join(body)
    doc_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rIdStyles" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
                '%s</Relationships>') % "".join(rels)
    font = "SimSun" if lang.startswith("zh") else "Times New Roman"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CT)
        z.writestr("_rels/.rels", RELS)
        z.writestr("docProps/core.xml", CORE % escape(title[:200]))
        z.writestr("word/document.xml", doc)
        z.writestr("word/_rels/document.xml.rels", doc_rels)
        z.writestr("word/styles.xml", _styles(font))
        for name, p in media:
            z.write(p, "word/media/" + name)
    return path
