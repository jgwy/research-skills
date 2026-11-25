#!/usr/bin/env python3
"""render: Markdown -> DOCX / HTML / PDF / PNG previews with fallbacks. Reports which route worked.

Routes (first success wins; each attempt is recorded in the returned log):
  DOCX: pandoc -> python-docx (own Markdown parser) -> stdlib OOXML writer (zip + XML, no dependency)
  HTML: stdlib (always works; a viewable preview even when nothing else is installed)
  PDF : pandoc + xelatex/lualatex/tectonic/wkhtmltopdf/weasyprint -> LibreOffice (docx->pdf) -> PyMuPDF text
        layout (built-in CJK font "china-s") -> matplotlib text pages (CJK font auto-detected)
  PNG : pdftoppm -> PyMuPDF -> matplotlib (first pages of the PDF)
Supported Markdown: # headings, paragraphs, - / * / 1. lists (2 levels), | tables |, ``` code ```, > quotes,
**bold**, *italic*, `code`, ![caption](image.png), --- rules.

CLI:
    python3 render.py draft.md --out-dir /app/output [--formats docx,html,pdf,png] [--title T]
Module:
    from render import render_all; log = render_all("draft.md", "/app/output")
"""
import html
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cli import tleft  # noqa: E402
from xml.sax.saxutils import escape as xesc

# ------------------------------------------------------------------ Markdown parsing
def parse_markdown(md):
    """Return a list of blocks: (kind, payload). kinds: h(level,text) p(text) ul/ol(list of (level,text))
    table(rows) code(text) quote(text) img(path, caption) hr()."""
    lines = md.replace("\r\n", "\n").split("\n")
    blocks, i = [], 0
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        if line.strip().startswith("```"):
            j = i + 1
            buf = []
            while j < len(lines) and not lines[j].strip().startswith("```"):
                buf.append(lines[j])
                j += 1
            blocks.append(("code", "\n".join(buf)))
            i = j + 1
            continue
        m = re.match(r"^(#{1,6})\s+(.*?)\s*#*\s*$", line)
        if m:
            blocks.append(("h", (len(m.group(1)), m.group(2))))
            i += 1
            continue
        if re.match(r"^\s*(-{3,}|\*{3,}|_{3,})\s*$", line):
            blocks.append(("hr", None))
            i += 1
            continue
        m = re.match(r"^\s*!\[(.*?)\]\((.*?)\)\s*$", line)
        if m:
            blocks.append(("img", (m.group(2).split(" ")[0], m.group(1))))
            i += 1
            continue
        if line.lstrip().startswith("|") and i + 1 < len(lines) and re.match(r"^\s*\|?\s*:?-{2,}", lines[i + 1]):
            rows = []
            j = i
            while j < len(lines) and lines[j].strip().startswith("|"):
                if not re.match(r"^\s*\|?[\s:\-|]+\|?\s*$", lines[j]):
                    cells = [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", lines[j].strip().strip("|"))]
                    rows.append(cells)
                j += 1
            blocks.append(("table", rows))
            i = j
            continue
        if re.match(r"^\s*([-*+]|\d+[.)])\s+", line):
            ordered = bool(re.match(r"^\s*\d+[.)]", line))
            items = []
            j = i
            while j < len(lines) and (re.match(r"^\s*([-*+]|\d+[.)])\s+", lines[j]) or
                                      (lines[j].startswith("   ") and lines[j].strip() and items)):
                mm = re.match(r"^(\s*)([-*+]|\d+[.)])\s+(.*)$", lines[j])
                if mm and not mm.group(1) and items and bool(re.match(r"\d", mm.group(2))) != ordered:
                    break  # a top-level switch between bullets and numbers starts a new list
                if mm:
                    lvl = 1 if len(mm.group(1).replace("\t", "    ")) >= 2 else 0
                    items.append((lvl, mm.group(3)))
                else:
                    items[-1] = (items[-1][0], items[-1][1] + " " + lines[j].strip())
                j += 1
            blocks.append(("ol" if ordered else "ul", items))
            i = j
            continue
        if line.startswith(">"):
            buf = []
            while i < len(lines) and lines[i].startswith(">"):
                buf.append(lines[i].lstrip(">").strip())
                i += 1
            blocks.append(("quote", " ".join(buf)))
            continue
        buf = [line.strip()]
        i += 1
        while i < len(lines) and lines[i].strip() and not re.match(
                r"^(#{1,6}\s|\s*([-*+]|\d+[.)])\s+|\s*\||```|>|\s*!\[)", lines[i]):
            buf.append(lines[i].strip())
            i += 1
        sep = "" if re.search(r"[\u4e00-\u9fff]$", buf[0]) else " "
        blocks.append(("p", sep.join(buf)))
    return blocks


INLINE_RE = re.compile(r"(\*\*[^*]+\*\*|__[^_]+__|\*[^*\s][^*]*\*|`[^`]+`)")


def inline_runs(text):
    """Split text into (text, bold, italic, code) runs."""
    runs = []
    for part in INLINE_RE.split(text):
        if not part:
            continue
        if (part.startswith("**") and part.endswith("**")) or (part.startswith("__") and part.endswith("__")):
            runs.append((part[2:-2], True, False, False))
        elif part.startswith("`") and part.endswith("`"):
            runs.append((part[1:-1], False, False, True))
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            runs.append((part[1:-1], False, True, False))
        else:
            runs.append((part, False, False, False))
    return runs


def strip_inline(text):
    return "".join(r[0] for r in inline_runs(text))


# ------------------------------------------------------------------ HTML
def to_html(blocks, title="Document", base_dir="."):
    out = ["<!doctype html><html><head><meta charset='utf-8'><title>%s</title><style>"
           "body{font-family:'Noto Sans CJK SC','PingFang SC','Microsoft YaHei',sans-serif;max-width:900px;margin:2em auto;"
           "line-height:1.6;padding:0 1em}table{border-collapse:collapse}td,th{border:1px solid #888;padding:4px 8px}"
           "code,pre{background:#f4f4f4}blockquote{border-left:3px solid #aaa;margin-left:0;padding-left:1em;color:#444}"
           "</style></head><body>" % html.escape(title)]

    def inl(t):
        s = ""
        for txt, b, it, c in inline_runs(t):
            e = html.escape(txt)
            s += "<code>%s</code>" % e if c else "<b>%s</b>" % e if b else "<i>%s</i>" % e if it else e
        return s

    for kind, p in blocks:
        if kind == "h":
            out.append("<h%d>%s</h%d>" % (p[0], inl(p[1]), p[0]))
        elif kind == "p":
            out.append("<p>%s</p>" % inl(p))
        elif kind in ("ul", "ol"):
            out.append("<%s>" % kind + "".join("<li style='margin-left:%dem'>%s</li>" % (lvl * 2, inl(t))
                                                for lvl, t in p) + "</%s>" % kind)
        elif kind == "table":
            rows = ["<tr>%s</tr>" % "".join(("<th>%s</th>" if r == 0 else "<td>%s</td>") % inl(c) for c in row)
                    for r, row in enumerate(p)]
            out.append("<table>%s</table>" % "".join(rows))
        elif kind == "code":
            out.append("<pre>%s</pre>" % html.escape(p))
        elif kind == "quote":
            out.append("<blockquote>%s</blockquote>" % inl(p))
        elif kind == "img":
            out.append("<figure><img src='%s' style='max-width:100%%'><figcaption>%s</figcaption></figure>" % (
                html.escape(p[0]), inl(p[1])))
        elif kind == "hr":
            out.append("<hr>")
    out.append("</body></html>")
    return "\n".join(out)


# ------------------------------------------------------------------ DOCX: python-docx
def docx_python_docx(blocks, out, base_dir):
    import docx
    from docx.shared import Inches
    d = docx.Document()
    for kind, p in blocks:
        if kind == "h":
            d.add_heading(strip_inline(p[1]), level=min(p[0], 9))
        elif kind in ("p", "quote"):
            para = d.add_paragraph(style="Quote" if kind == "quote" else None)
            for t, b, it, c in inline_runs(p):
                r = para.add_run(t)
                r.bold, r.italic = b, it
                if c:
                    r.font.name = "Courier New"
        elif kind in ("ul", "ol"):
            for lvl, t in p:
                style = ("List Bullet" if kind == "ul" else "List Number") + (" 2" if lvl else "")
                try:
                    para = d.add_paragraph(style=style)
                except KeyError:
                    para = d.add_paragraph()
                for tt, b, it, c in inline_runs(t):
                    r = para.add_run(tt)
                    r.bold, r.italic = b, it
        elif kind == "table":
            w = max(len(r) for r in p)
            t = d.add_table(rows=len(p), cols=w)
            try:
                t.style = "Table Grid"
            except Exception:
                pass
            for i, row in enumerate(p):
                for j in range(w):
                    cell = t.cell(i, j)
                    cell.text = strip_inline(row[j]) if j < len(row) else ""
                    if i == 0:
                        for r in cell.paragraphs[0].runs:
                            r.bold = True
        elif kind == "code":
            para = d.add_paragraph()
            r = para.add_run(p)
            r.font.name = "Courier New"
        elif kind == "img":
            ip = _resolve_img(p[0], base_dir)
            if ip:
                d.add_picture(str(ip), width=Inches(5.8))
            cap = d.add_paragraph(strip_inline(p[1]) if ip else "[missing image: %s] %s" % (p[0], strip_inline(p[1])))
            try:
                cap.style = "Caption"
            except KeyError:
                pass
        elif kind == "hr":
            d.add_paragraph("―" * 20)
    d.save(str(out))


def _resolve_img(path, base_dir):
    for cand in (Path(path), Path(base_dir) / path):
        if cand.is_file():
            return cand
    return None


# ------------------------------------------------------------------ DOCX: stdlib writer
_CT = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
       '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
       '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
       '<Default Extension="xml" ContentType="application/xml"/><Default Extension="png" ContentType="image/png"/>'
       '<Default Extension="jpeg" ContentType="image/jpeg"/><Default Extension="jpg" ContentType="image/jpeg"/>'
       '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
       '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
       '</Types>')
_RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
         '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
         '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
         '</Relationships>')
_NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
       'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
       'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
       'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
       'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"')


def _styles_xml():
    def h(n, size):
        return ('<w:style w:type="paragraph" w:styleId="Heading%d"><w:name w:val="heading %d"/><w:basedOn w:val="Normal"/>'
                '<w:next w:val="Normal"/><w:qFormat/><w:pPr><w:keepNext/><w:spacing w:before="240" w:after="120"/>'
                '<w:outlineLvl w:val="%d"/></w:pPr><w:rPr><w:b/><w:sz w:val="%d"/></w:rPr></w:style>' % (n, n, n - 1, size))
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles %s>'
            '<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:eastAsia="SimSun"/>'
            '<w:sz w:val="22"/></w:rPr></w:rPrDefault></w:docDefaults>'
            '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/>'
            '<w:pPr><w:spacing w:after="120" w:line="300" w:lineRule="auto"/></w:pPr></w:style>' % _NS +
            "".join(h(n, s) for n, s in ((1, 32), (2, 28), (3, 26), (4, 24), (5, 22), (6, 22))) +
            '<w:style w:type="paragraph" w:styleId="Caption"><w:name w:val="caption"/><w:basedOn w:val="Normal"/>'
            '<w:rPr><w:i/><w:sz w:val="20"/></w:rPr></w:style>'
            '<w:style w:type="paragraph" w:styleId="Quote"><w:name w:val="Quote"/><w:basedOn w:val="Normal"/>'
            '<w:pPr><w:ind w:left="567"/></w:pPr><w:rPr><w:i/></w:rPr></w:style>'
            '<w:style w:type="paragraph" w:styleId="ListParagraph"><w:name w:val="List Paragraph"/><w:basedOn w:val="Normal"/>'
            '<w:pPr><w:ind w:left="720"/></w:pPr></w:style>'
            '<w:style w:type="table" w:styleId="TableGrid"><w:name w:val="Table Grid"/><w:tblPr><w:tblBorders>'
            + "".join('<w:%s w:val="single" w:sz="4" w:space="0" w:color="808080"/>' % b
                      for b in ("top", "left", "bottom", "right", "insideH", "insideV")) +
            '</w:tblBorders></w:tblPr></w:style></w:styles>')


def _runs_xml(text, force_bold=False, mono=False):
    xs = []
    for t, b, it, c in inline_runs(text):
        rpr = ("<w:b/>" if b or force_bold else "") + ("<w:i/>" if it else "") + \
              ('<w:rFonts w:ascii="Courier New" w:hAnsi="Courier New"/>' if c or mono else "")
        xs.append('<w:r>%s<w:t xml:space="preserve">%s</w:t></w:r>' % ("<w:rPr>%s</w:rPr>" % rpr if rpr else "", xesc(t)))
    return "".join(xs)


def _png_size(path):
    import struct
    data = Path(path).read_bytes()[:32]
    if data.startswith(b"\x89PNG"):
        return struct.unpack(">II", data[16:24])
    try:
        from PIL import Image
        with Image.open(str(path)) as im:
            return im.size
    except Exception:
        return (800, 600)


def docx_stdlib(blocks, out, base_dir):
    body, rels, media = [], [], []
    for kind, p in blocks:
        if kind == "h":
            body.append('<w:p><w:pPr><w:pStyle w:val="Heading%d"/></w:pPr>%s</w:p>' % (min(p[0], 6), _runs_xml(p[1])))
        elif kind == "p":
            body.append("<w:p>%s</w:p>" % _runs_xml(p))
        elif kind == "quote":
            body.append('<w:p><w:pPr><w:pStyle w:val="Quote"/></w:pPr>%s</w:p>' % _runs_xml(p))
        elif kind in ("ul", "ol"):
            for n, (lvl, t) in enumerate(p, 1):
                mark = "• " if kind == "ul" else "%d. " % n
                body.append('<w:p><w:pPr><w:pStyle w:val="ListParagraph"/><w:ind w:left="%d" w:hanging="360"/></w:pPr>'
                            '<w:r><w:t xml:space="preserve">%s</w:t></w:r>%s</w:p>' % (720 + 360 * lvl, mark, _runs_xml(t)))
        elif kind == "table":
            w = max(len(r) for r in p)
            rows = []
            for i, row in enumerate(p):
                cells = "".join('<w:tc><w:tcPr><w:tcW w:w="0" w:type="auto"/></w:tcPr><w:p>%s</w:p></w:tc>' % _runs_xml(
                    row[j] if j < len(row) else "", force_bold=(i == 0)) for j in range(w))
                rows.append("<w:tr>%s</w:tr>" % cells)
            body.append('<w:tbl><w:tblPr><w:tblStyle w:val="TableGrid"/><w:tblW w:w="0" w:type="auto"/></w:tblPr>'
                        '<w:tblGrid>%s</w:tblGrid>%s</w:tbl><w:p/>' % ('<w:gridCol w:w="%d"/>' % (9000 // w) * w, "".join(rows)))
        elif kind == "code":
            for ln in p.split("\n"):
                body.append("<w:p>%s</w:p>" % _runs_xml("`%s`" % ln if ln else "", mono=True))
        elif kind == "img":
            ip = _resolve_img(p[0], base_dir)
            if ip:
                k = len(media) + 1
                ext = ip.suffix.lower().lstrip(".") or "png"
                media.append(("word/media/image%d.%s" % (k, ext), ip))
                rid = "rIdImg%d" % k
                rels.append('<Relationship Id="%s" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                            'relationships/image" Target="media/image%d.%s"/>' % (rid, k, ext))
                wpx, hpx = _png_size(ip)
                cx = 5486400  # 6 inch in EMU
                cy = int(cx * hpx / max(1, wpx))
                body.append(
                    '<w:p><w:r><w:drawing><wp:inline><wp:extent cx="%d" cy="%d"/><wp:docPr id="%d" name="Picture %d"/>'
                    '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
                    '<pic:pic><pic:nvPicPr><pic:cNvPr id="%d" name="image%d.%s"/><pic:cNvPicPr/></pic:nvPicPr>'
                    '<pic:blipFill><a:blip r:embed="%s"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
                    '<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="%d" cy="%d"/></a:xfrm><a:prstGeom prst="rect">'
                    '<a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing>'
                    '</w:r></w:p>' % (cx, cy, k, k, k, k, ext, rid, cx, cy))
            cap = p[1] if ip else "[missing image: %s] %s" % (p[0], p[1])
            body.append('<w:p><w:pPr><w:pStyle w:val="Caption"/></w:pPr>%s</w:p>' % _runs_xml(cap))
        elif kind == "hr":
            body.append('<w:p><w:pPr><w:pBdr><w:bottom w:val="single" w:sz="6" w:space="1" w:color="999999"/>'
                        '</w:pBdr></w:pPr></w:p>')
    doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document %s><w:body>%s'
           '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1440" w:right="1300" w:bottom="1440" '
           'w:left="1300" w:header="708" w:footer="708" w:gutter="0"/></w:sectPr></w:body></w:document>') % (_NS, "".join(body))
    doc_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships '
                'xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rIdStyles" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
                'styles" Target="styles.xml"/>%s</Relationships>') % "".join(rels)
    with zipfile.ZipFile(str(out), "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _CT)
        z.writestr("_rels/.rels", _RELS)
        z.writestr("word/document.xml", doc)
        z.writestr("word/styles.xml", _styles_xml())
        z.writestr("word/_rels/document.xml.rels", doc_rels)
        for name, src in media:
            z.write(str(src), name)


# ------------------------------------------------------------------ PDF routes
CJK_FONT_CANDIDATES = [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc", "/usr/share/fonts/google-noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc", "/usr/share/fonts/wqy-microhei/wqy-microhei.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
    "/usr/share/fonts/truetype/arphic/uming.ttc", "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Light.ttc", "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/Library/Fonts/Arial Unicode.ttf", "C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simsun.ttc",
]


def find_cjk_font():
    for p in CJK_FONT_CANDIDATES:
        if os.path.exists(p):
            return p
    if shutil.which("fc-list"):
        out = subprocess.run(["fc-list", ":lang=zh", "file"], capture_output=True, text=True, timeout=tleft(20)).stdout
        for line in out.splitlines():
            f = line.split(":")[0].strip()
            if f and os.path.exists(f):
                return f
    return None


def cjk_family():
    """Font family name usable by xelatex/fontspec for Chinese, via fc-list; None if unknown."""
    if not shutil.which("fc-list"):
        return None
    out = subprocess.run(["fc-list", ":lang=zh", "family"], capture_output=True, text=True, timeout=tleft(20)).stdout
    fams = [l.split(",")[0].strip() for l in out.splitlines() if l.strip()]
    for pref in ("Noto Sans CJK SC", "Noto Serif CJK SC", "Source Han Sans SC", "WenQuanYi Micro Hei", "WenQuanYi Zen Hei",
                 "Droid Sans Fallback", "AR PL UMing CN", "PingFang SC", "Heiti SC", "STHeiti", "Songti SC", "SimSun"):
        if pref in fams:
            return pref
    return fams[0] if fams else None


def has_cjk(text):
    return bool(re.search(r"[\u3000-\u9fff\uff00-\uffef]", text))


def pdf_pandoc(md_path, out, text):
    if not shutil.which("pandoc"):
        raise RuntimeError("pandoc not installed")
    engines = ["xelatex", "lualatex", "tectonic", "wkhtmltopdf", "weasyprint", "pdflatex"]
    errs = []
    for eng in engines:
        if not shutil.which(eng):
            continue
        if eng == "pdflatex" and has_cjk(text):
            continue
        cmd = ["pandoc", str(md_path), "-o", str(out), "--pdf-engine=" + eng, "--resource-path",
               str(Path(md_path).parent)]
        if eng in ("xelatex", "lualatex"):
            cmd += ["-V", "geometry:margin=2.2cm"]
            if has_cjk(text):
                fam = cjk_family()
                if not fam:
                    errs.append("%s: no CJK font family found" % eng)
                    continue
                cmd += ["-V", "CJKmainfont=" + fam]
        r = subprocess.run(cmd, capture_output=True, timeout=tleft(180))
        if r.returncode == 0 and Path(out).exists():
            return "pandoc+" + eng
        errs.append("%s: %s" % (eng, r.stderr.decode("utf-8", "replace")[-160:]))
    raise RuntimeError("no pandoc pdf engine worked: %s" % (errs or "none installed"))


def pdf_libreoffice(docx_path, out):
    exe = shutil.which("soffice") or shutil.which("libreoffice")
    if not exe:
        raise RuntimeError("LibreOffice not installed")
    outdir = tempfile.mkdtemp(prefix="lo_")
    r = subprocess.run([exe, "--headless", "--convert-to", "pdf", "--outdir", outdir, str(docx_path)],
                       capture_output=True, timeout=tleft(240))
    produced = Path(outdir) / (Path(docx_path).stem + ".pdf")
    if r.returncode != 0 or not produced.exists():
        raise RuntimeError("soffice failed: %s" % r.stderr.decode("utf-8", "replace")[-200:])
    shutil.move(str(produced), str(out))
    return "libreoffice"


def _wrap(text, width_fn, maxw):
    lines = []
    for para in text.split("\n"):
        tokens = re.findall(r"[\u3000-\u9fff\uff00-\uffef]|[^\s\u3000-\u9fff\uff00-\uffef]+\s*|\s+", para)
        cur = ""
        for tok in tokens:
            if width_fn(cur + tok) <= maxw or not cur:
                cur += tok
            else:
                lines.append(cur.rstrip())
                cur = tok.lstrip()
        lines.append(cur.rstrip())
    return lines


def _flat_lines(blocks):
    """(text, size, bold, indent, image) tuples for simple renderers."""
    out = []
    for kind, p in blocks:
        if kind == "h":
            out.append(("", 6, False, 0, None))
            out.append((strip_inline(p[1]), {1: 17, 2: 14.5, 3: 12.5}.get(p[0], 11.5), True, 0, None))
        elif kind in ("p", "quote"):
            out.append((strip_inline(p), 10.5, False, 18 if kind == "quote" else 0, None))
        elif kind in ("ul", "ol"):
            for n, (lvl, t) in enumerate(p, 1):
                out.append((("• " if kind == "ul" else "%d. " % n) + strip_inline(t), 10.5, False, 14 + 14 * lvl, None))
        elif kind == "table":
            w = max(len(r) for r in p)
            widths = [max(len(strip_inline(r[j])) if j < len(r) else 0 for r in p) for j in range(w)]
            for i, r in enumerate(p):
                cells = [strip_inline(r[j]) if j < len(r) else "" for j in range(w)]
                out.append((" | ".join(c.ljust(min(widths[j], 30)) for j, c in enumerate(cells)), 9, i == 0, 0, None))
        elif kind == "code":
            out.append((p, 9, False, 10, None))
        elif kind == "img":
            out.append(("", 10, False, 0, p[0]))
            out.append((strip_inline(p[1]), 9.5, False, 0, None))
        elif kind == "hr":
            out.append(("―" * 30, 9, False, 0, None))
        out.append(("", 4, False, 0, None))
    return out


_CJK_SPLIT = re.compile(r"([\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef\u3000-\u303f]+)")


def _fitz_segments(text, bold):
    """Split a line into (segment, fontname): CJK runs use the built-in china-s font, the rest Helvetica."""
    out = []
    for part in _CJK_SPLIT.split(text):
        if part:
            cjk = bool(_CJK_SPLIT.fullmatch(part))
            out.append((part, ("china-ss" if bold else "china-s") if cjk else ("hebo" if bold else "helv")))
    return out


def pdf_fitz(blocks, out, base_dir):
    """PyMuPDF layout: mixed Latin/CJK fonts, wrapped paragraphs, grid tables, images. No external fonts needed."""
    import fitz
    doc = fitz.open()
    W, H, M = 595, 842, 56
    st = {"page": None, "y": H}

    def newpage():
        st["page"] = doc.new_page(width=W, height=H)
        st["y"] = M

    def width(s, size, bold=False):
        return sum(fitz.get_text_length(seg, fontname=fn, fontsize=size) for seg, fn in _fitz_segments(s, bold))

    def draw(x, y, s, size, bold=False):
        for seg, fn in _fitz_segments(s, bold):
            st["page"].insert_text((x, y), seg, fontname=fn, fontsize=size)
            x += fitz.get_text_length(seg, fontname=fn, fontsize=size)

    def table(rows, size=8.5):
        ncol = max(len(r) for r in rows)
        rows = [[strip_inline(r[j]) if j < len(r) else "" for j in range(ncol)] for r in rows]
        avail = W - 2 * M
        need = [max(width(r[j], size, i == 0) for i, r in enumerate(rows)) + 8 for j in range(ncol)]
        tot = sum(need)
        cw = [avail * n / tot for n in need] if tot > avail else need
        for i, r in enumerate(rows):
            cells = [_wrap(c, lambda s: width(s, size, i == 0), cw[j] - 6) for j, c in enumerate(r)]
            h = max(len(c) for c in cells) * size * 1.3 + 5
            if st["y"] + h > H - M:
                newpage()
            x = M
            for j, c in enumerate(cells):
                st["page"].draw_rect(fitz.Rect(x, st["y"], x + cw[j], st["y"] + h), color=(0.45, 0.45, 0.45), width=0.5,
                                     fill=(0.92, 0.94, 0.97) if i == 0 else None)
                for k, ln in enumerate(c):
                    draw(x + 3, st["y"] + 3 + size + k * size * 1.3, ln, size, i == 0)
                x += cw[j]
            st["y"] += h
        st["y"] += 6

    newpage()
    for kind, p in blocks:
        if kind == "table":
            table(p)
            continue
        for text, size, bold, indent, img in _flat_lines([(kind, p)]):
            if img:
                ip = _resolve_img(img, base_dir)
                if ip:
                    wpx, hpx = _png_size(ip)
                    w = min(W - 2 * M, wpx * 0.75)
                    h = min(w * hpx / max(1, wpx), H - 2 * M)
                    if st["y"] + h > H - M:
                        newpage()
                    st["page"].insert_image(fitz.Rect(M, st["y"], M + w, st["y"] + h), filename=str(ip), keep_proportion=True)
                    st["y"] += h + 4
                else:
                    draw(M, st["y"] + 10, "[missing image: %s]" % img, 9)
                    st["y"] += 14
                continue
            lines = _wrap(text, lambda s: width(s, size, bold), W - 2 * M - indent)
            for ln in lines:
                if st["y"] + size * 1.45 > H - M:
                    newpage()
                if ln:
                    draw(M + indent, st["y"] + size, ln, size, bold)
                st["y"] += size * 1.45
    doc.save(str(out))
    return "pymupdf(helv+china-s)"


def pdf_matplotlib(blocks, out, base_dir):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    from matplotlib.backends.backend_pdf import PdfPages
    fp = find_cjk_font()
    props = font_manager.FontProperties(fname=fp) if fp else None
    lines = _flat_lines(blocks)
    W, H, M = 8.27, 11.69, 0.75
    with PdfPages(str(out)) as pdf:
        fig = plt.figure(figsize=(W, H))
        y = H - M
        for text, size, bold, indent, img in lines:
            if img:
                ip = _resolve_img(img, base_dir)
                if ip:
                    import matplotlib.image as mpimg
                    arr = mpimg.imread(str(ip))
                    h = min((W - 2 * M) * arr.shape[0] / arr.shape[1], H - 2 * M)
                    if y - h < M:
                        pdf.savefig(fig)
                        plt.close(fig)
                        fig = plt.figure(figsize=(W, H))
                        y = H - M
                    ax = fig.add_axes([M / W, (y - h) / H, (W - 2 * M) / W, h / H])
                    ax.imshow(arr)
                    ax.axis("off")
                    y -= h + 0.08
                continue
            cpl = int((W - 2 * M - indent / 72) * 72 / (size * 0.55))
            wrapped = _wrap(text, lambda s: sum(2 if has_cjk(c) else 1 for c in s), cpl)
            for ln in wrapped:
                if y - size * 1.45 / 72 < M:
                    pdf.savefig(fig)
                    plt.close(fig)
                    fig = plt.figure(figsize=(W, H))
                    y = H - M
                fig.text((M + indent / 72) / W, y / H, ln, fontsize=size, fontproperties=props,
                         fontweight="bold" if bold else "normal", va="top")
                y -= size * 1.45 / 72
        pdf.savefig(fig)
        plt.close(fig)
    return "matplotlib" + ("" if fp else "(no CJK font: Chinese glyphs may be missing)")


def pdf_to_png(pdf_path, out_prefix, dpi=100, max_pages=3):
    outs = []
    if shutil.which("pdftoppm"):
        r = subprocess.run(["pdftoppm", "-png", "-r", str(dpi), "-f", "1", "-l", str(max_pages), str(pdf_path),
                            str(out_prefix)], capture_output=True, timeout=tleft(180))
        if r.returncode == 0:
            outs = sorted(Path(out_prefix).parent.glob(Path(out_prefix).name + "*.png"))
            if outs:
                return outs, "pdftoppm"
    try:
        import fitz
        doc = fitz.open(str(pdf_path))
        for i in range(min(max_pages, len(doc))):
            p = Path("%s-%d.png" % (out_prefix, i + 1))
            doc[i].get_pixmap(dpi=dpi).save(str(p))
            outs.append(p)
        return outs, "pymupdf"
    except Exception as e:
        return [], "none (%s)" % e


# ------------------------------------------------------------------ orchestration
def render_all(md_path, out_dir, formats=("docx", "html", "pdf", "png"), stem=None, title=None):
    md_path = Path(md_path)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = stem or md_path.stem
    text = md_path.read_text(encoding="utf-8")
    blocks = parse_markdown(text)
    base = md_path.parent
    log = {"source": str(md_path), "outputs": {}, "attempts": []}

    def attempt(fmt, name, fn):
        try:
            res = fn()
            log["attempts"].append({"format": fmt, "route": name, "ok": True})
            return res or name
        except Exception as e:
            log["attempts"].append({"format": fmt, "route": name, "ok": False, "error": str(e)[:300]})
            return None

    docx_out = out_dir / (stem + ".docx")
    if "docx" in formats or "pdf" in formats:
        ok = None
        if shutil.which("pandoc"):
            def _pd():
                r = subprocess.run(["pandoc", str(md_path), "-o", str(docx_out), "--resource-path", str(base)],
                                   capture_output=True, timeout=tleft(180))
                if r.returncode != 0:
                    raise RuntimeError(r.stderr.decode("utf-8", "replace")[-200:])
                return "pandoc"
            ok = attempt("docx", "pandoc", _pd)
        if not ok:
            ok = attempt("docx", "python-docx", lambda: docx_python_docx(blocks, docx_out, base))
        if not ok:
            ok = attempt("docx", "stdlib-ooxml", lambda: docx_stdlib(blocks, docx_out, base))
        if ok:
            log["outputs"]["docx"] = str(docx_out)
    if "html" in formats:
        hp = out_dir / (stem + ".html")
        hp.write_text(to_html(blocks, title or stem), encoding="utf-8")
        log["outputs"]["html"] = str(hp)
    if "pdf" in formats or "png" in formats:
        pdf_out = out_dir / (stem + ".pdf")
        ok = attempt("pdf", "pandoc", lambda: pdf_pandoc(md_path, pdf_out, text))
        if not ok and docx_out.exists():
            ok = attempt("pdf", "libreoffice", lambda: pdf_libreoffice(docx_out, pdf_out))
        if not ok:
            ok = attempt("pdf", "pymupdf", lambda: pdf_fitz(blocks, pdf_out, base))
        if not ok:
            ok = attempt("pdf", "matplotlib", lambda: pdf_matplotlib(blocks, pdf_out, base))
        if ok:
            log["outputs"]["pdf"] = str(pdf_out)
            log["pdf_route"] = ok
            if "png" in formats:
                pngs, route = pdf_to_png(pdf_out, out_dir / (stem + "_preview"))
                log["outputs"]["png"] = [str(p) for p in pngs]
                log["attempts"].append({"format": "png", "route": route, "ok": bool(pngs)})
    return log


def main(argv):
    import argparse
    import json
    ap = argparse.ArgumentParser()
    ap.add_argument("markdown")
    ap.add_argument("--out-dir", default="/app/output")
    ap.add_argument("--formats", default="docx,html,pdf,png")
    ap.add_argument("--stem")
    ap.add_argument("--title")
    a = ap.parse_args(argv)
    log = render_all(a.markdown, a.out_dir, tuple(a.formats.split(",")), a.stem, a.title)
    from cli import emit
    emit(log, "render")
    return 0 if log["outputs"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
