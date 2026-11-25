#!/usr/bin/env python3
"""btrender: write editable outputs without third-party packages.

- write_docx(path, blocks): minimal valid .docx (headings, paragraphs, tables, tracked insertions/deletions).
  blocks: list of ("h1"|"h2"|"p"|"pmono"|"table"|"tracked", payload).
- render_previews(paths, outdir): .docx/.html -> .pdf via LibreOffice (soffice) or headless Chromium, first page
  -> .png via pdftoppm. Returns a list of {file, preview, tool} or {file, error}; never raises.
- word_diff(a, b, lang): token-level diff ops for tracked changes.
"""
import difflib
import html
import re
import shutil
import subprocess
import time
import zipfile
from pathlib import Path

_CT = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
</Types>"""
_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""
_DOCRELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"""
_STYLES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="SimSun"/>
<w:sz w:val="21"/><w:lang w:val="en-US" w:eastAsia="zh-CN"/></w:rPr></w:rPrDefault>
<w:pPrDefault><w:pPr><w:spacing w:after="80" w:line="300" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>
<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/>
<w:pPr><w:keepNext/><w:spacing w:before="240" w:after="120"/><w:outlineLvl w:val="0"/></w:pPr><w:rPr><w:b/><w:sz w:val="32"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/>
<w:pPr><w:keepNext/><w:spacing w:before="200" w:after="100"/><w:outlineLvl w:val="1"/></w:pPr><w:rPr><w:b/><w:sz w:val="26"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Caption"><w:name w:val="caption"/><w:basedOn w:val="Normal"/><w:rPr><w:i/><w:sz w:val="19"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Small"><w:name w:val="Small"/><w:basedOn w:val="Normal"/><w:rPr><w:sz w:val="17"/><w:color w:val="555555"/></w:rPr></w:style>
<w:style w:type="table" w:styleId="Grid"><w:name w:val="Table Grid"/><w:tblPr><w:tblBorders>
<w:top w:val="single" w:sz="4" w:color="999999"/><w:left w:val="single" w:sz="4" w:color="999999"/>
<w:bottom w:val="single" w:sz="4" w:color="999999"/><w:right w:val="single" w:sz="4" w:color="999999"/>
<w:insideH w:val="single" w:sz="4" w:color="999999"/><w:insideV w:val="single" w:sz="4" w:color="999999"/>
</w:tblBorders></w:tblPr></w:style>
</w:styles>"""

_INVALID_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _esc(s):
    return html.escape(_INVALID_XML.sub("", s or ""), quote=False)


def _run(text, bold=False, italic=False, color=None, highlight=None):
    rpr = ""
    if bold or italic or color or highlight:
        rpr = "<w:rPr>%s%s%s%s</w:rPr>" % ("<w:b/>" if bold else "", "<w:i/>" if italic else "",
                                          '<w:color w:val="%s"/>' % color if color else "",
                                          '<w:highlight w:val="%s"/>' % highlight if highlight else "")
    parts = (text or "").split("\n")
    out = []
    for i, p in enumerate(parts):
        if i:
            out.append("<w:r>%s<w:br/></w:r>" % rpr)
        out.append('<w:r>%s<w:t xml:space="preserve">%s</w:t></w:r>' % (rpr, _esc(p)))
    return "".join(out)


def _para(text, style=None, runs=None):
    ppr = '<w:pPr><w:pStyle w:val="%s"/></w:pPr>' % style if style else ""
    return "<w:p>%s%s</w:p>" % (ppr, runs if runs is not None else _run(text))


def _cell(content_xml, width, shade=None):
    sh = '<w:shd w:val="clear" w:color="auto" w:fill="%s"/>' % shade if shade else ""
    return '<w:tc><w:tcPr><w:tcW w:w="%d" w:type="dxa"/>%s</w:tcPr>%s</w:tc>' % (width, sh, content_xml or "<w:p/>")


def _table(rows, widths, header=True):
    grid = "".join('<w:gridCol w:w="%d"/>' % w for w in widths)
    xml = ['<w:tbl><w:tblPr><w:tblStyle w:val="Grid"/><w:tblW w:w="%d" w:type="dxa"/><w:tblLayout w:type="fixed"/>'
           '</w:tblPr><w:tblGrid>%s</w:tblGrid>' % (sum(widths), grid)]
    for i, row in enumerate(rows):
        hdr = header and i == 0
        tr = '<w:tr>%s' % ('<w:trPr><w:tblHeader/></w:trPr>' if hdr else "")
        for j, c in enumerate(row):
            if isinstance(c, tuple) and c and c[0] == "xml":
                content = c[1]
            else:
                content = _para(None, runs=_run(str(c), bold=hdr))
            tr += _cell(content, widths[j], "E8EEF4" if hdr else None)
        xml.append(tr + "</w:tr>")
    xml.append("</w:tbl>")
    return "".join(xml) + "<w:p/>"


_REV_ID = [1000]


def tracked_runs(ops, author="bt-translation-skill", date=None):
    """ops: list of (op, text) with op in '=', '+', '-'. Returns run XML with real Word revisions."""
    date = date or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    out = []

    def nid():
        _REV_ID[0] += 1  # unique across the whole document (Word requires distinct w:id)
        return _REV_ID[0]

    for op, text in ops:
        if not text:
            continue
        if op == "=":
            out.append(_run(text))
        elif op == "+":
            out.append('<w:ins w:id="%d" w:author="%s" w:date="%s">%s</w:ins>' % (nid(), author, date, _run(text)))
        else:
            out.append('<w:del w:id="%d" w:author="%s" w:date="%s"><w:r><w:delText xml:space="preserve">%s'
                       '</w:delText></w:r></w:del>' % (nid(), author, date, _esc(text)))
    return "".join(out)


def tokens(s, lang):
    if lang == "zh":
        return re.findall(r"[一-鿿]|[A-Za-z0-9.%\-]+|\s+|.", s)
    return re.findall(r"\s+|[A-Za-z0-9.%\-']+|.", s)


def word_diff(a, b, lang):
    ta, tb = tokens(a, lang), tokens(b, lang)
    ops = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, ta, tb, autojunk=False).get_opcodes():
        if tag == "equal":
            ops.append(("=", "".join(ta[i1:i2])))
        else:
            if i2 > i1:
                ops.append(("-", "".join(ta[i1:i2])))
            if j2 > j1:
                ops.append(("+", "".join(tb[j1:j2])))
    return ops


def write_docx(path, blocks, landscape=False):
    body = []
    for kind, payload in blocks:
        if kind == "h1":
            body.append(_para(payload, "Heading1"))
        elif kind == "h2":
            body.append(_para(payload, "Heading2"))
        elif kind == "caption":
            body.append(_para(payload, "Caption"))
        elif kind == "small":
            body.append(_para(payload, "Small"))
        elif kind == "p":
            body.append(_para(payload))
        elif kind == "tracked":
            body.append(_para(None, runs=tracked_runs(payload)))
        elif kind == "table":
            rows, widths = payload
            body.append(_table(rows, widths))
        elif kind == "rawxml":
            body.append(payload)
    if landscape:
        sect = ('<w:sectPr><w:pgSz w:w="16838" w:h="11906" w:orient="landscape"/>'
                '<w:pgMar w:top="1000" w:right="900" w:bottom="1000" w:left="900" w:header="600" w:footer="600" w:gutter="0"/></w:sectPr>')
    else:
        sect = ('<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
                '<w:pgMar w:top="1200" w:right="1100" w:bottom="1200" w:left="1100" w:header="700" w:footer="700" w:gutter="0"/></w:sectPr>')
    doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
           'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><w:body>%s%s</w:body></w:document>'
           % ("".join(body), sect))
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _CT)
        z.writestr("_rels/.rels", _RELS)
        z.writestr("word/_rels/document.xml.rels", _DOCRELS)
        z.writestr("word/styles.xml", _STYLES)
        z.writestr("word/document.xml", doc)
    return path


def cell_xml(paragraph_runs_list):
    """Several paragraphs inside one table cell; each item is run XML."""
    return ("xml", "".join(_para(None, runs=r) for r in paragraph_runs_list))


def run_xml(text, **kw):
    return _run(text, **kw)


# ---------------------------------------------------------------- previews

def _soffice():
    for name in ("soffice", "libreoffice", "/usr/bin/soffice", "/usr/lib/libreoffice/program/soffice",
                 "/Applications/LibreOffice.app/Contents/MacOS/soffice"):
        p = shutil.which(name) or (name if Path(name).exists() else None)
        if p:
            return p
    return None


def _chromium():
    for name in ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable", "chrome"):
        p = shutil.which(name)
        if p:
            return p
    return None


def _run_capped(cmd, deadline, env=None):
    """Run cmd in its own process group; kill the whole group at `deadline` (time.time()). True if it finished."""
    import os
    import signal
    left = deadline - time.time()
    if left < 2:
        return False
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env,
                             start_new_session=True)
    except OSError:
        return False
    try:
        p.wait(timeout=left)
        return True
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
        try:
            p.wait(timeout=3)
        except Exception:  # noqa: BLE001
            pass
        return False


def _fitz_html_to_pdf(html_path, pdf_path, landscape=False):
    """Fallback renderer when LibreOffice is missing: PyMuPDF Story (HTML subset, built-in CJK fallback font),
    fonts subset so the PDF stays small. Writes first-page PNG too. Returns png name or None; raises on failure."""
    import fitz  # PyMuPDF
    src = Path(html_path).read_text(encoding="utf-8")
    # Story tables size columns by content: fold the narrow id column into the source cell
    src = re.sub(r"<th>ID</th>", "", src)
    src = re.sub(r"<td class='id'>(.*?)</td><td class='s([^']*)'>", r"<td class='s\2'><i>\1</i><br>", src)
    css = ("body{font-family:sans-serif;font-size:9px} td,th{border:1px solid #999;padding:2px;vertical-align:top}"
           "h1,h2{font-size:13px} i{color:#666;font-size:7px}")
    story = fitz.Story(html=src, user_css=css)
    tmp = str(pdf_path) + ".raw"
    w = fitz.DocumentWriter(tmp)
    mb = fitz.paper_rect("a4-l" if landscape else "a4")
    where = mb + (36, 36, -36, -36)
    more, pages = 1, 0
    while more and pages < 400:
        dev = w.begin_page(mb)
        more, _ = story.place(where)
        story.draw(dev)
        w.end_page()
        pages += 1
    w.close()
    d = fitz.open(tmp)
    try:
        d.subset_fonts()
    except Exception:  # noqa: BLE001
        pass
    d.save(str(pdf_path), garbage=4, deflate=True)
    png = Path(str(pdf_path)[:-4] + "_p1.png")
    d[0].get_pixmap(dpi=70).save(str(png))
    d.close()
    Path(tmp).unlink()
    return png.name


def render_previews(paths, outdir, cap_s=40):
    """PDF (+ first-page PNG) previews within cap_s seconds in total (bash calls may end at 60 s).
    Order: the main translation first, so the most useful preview lands even when time runs out."""
    outdir = Path(outdir)
    deadline = time.time() + cap_s
    results = []
    so = _soffice()
    ch = _chromium()
    docx = [str(p) for p in paths if str(p).endswith(".docx")]
    htmls = [str(p) for p in paths if str(p).endswith(".html")]
    env = _lo_env()
    groups = [docx[:1], docx[1:]] if docx else []  # main document alone first, the rest in one launch
    for grp in groups:
        if not grp:
            continue
        if not so:
            for d in grp:
                sib = Path(d).with_suffix(".html")
                pdf = outdir / (Path(d).stem + ".pdf")
                if not sib.exists():
                    results.append({"file": Path(d).name, "error": "no LibreOffice found; open the .docx directly"})
                    continue
                try:
                    png = _fitz_html_to_pdf(sib, pdf, landscape="bilingual" in Path(d).name)
                    results.append({"file": Path(d).name, "preview": pdf.name, "png": png,
                                    "tool": "PyMuPDF from %s (no LibreOffice found)" % sib.name})
                except Exception as e:  # noqa: BLE001
                    results.append({"file": Path(d).name, "error": "no LibreOffice; PyMuPDF fallback failed: %s"
                                    % str(e)[:120]})
            continue
        for d in grp:
            pdf = outdir / (Path(d).stem + ".pdf")
            if pdf.exists():
                pdf.unlink()
        finished = _run_capped([so, "--headless", "--norestore", "--convert-to", "pdf", "--outdir", str(outdir)] + grp,
                               deadline, env)
        for d in grp:
            pdf = outdir / (Path(d).stem + ".pdf")
            if pdf.exists():
                results.append({"file": Path(d).name, "preview": pdf.name, "tool": "LibreOffice"})
            else:
                results.append({"file": Path(d).name, "error": "LibreOffice produced no PDF" if finished else
                                "skipped: %ds preview time cap reached (run `bt.py render` to retry)" % cap_s})
    for h in htmls:
        name = Path(h).name
        if not ch or (outdir / (Path(h).stem + ".pdf")).exists():
            continue  # the docx previews cover the same content
        pdf = outdir / (Path(h).stem + ".pdf")
        finished = _run_capped([ch, "--headless", "--no-sandbox", "--disable-gpu", "--print-to-pdf=%s" % pdf,
                                "file://" + str(Path(h).resolve())], deadline)
        if pdf.exists():
            results.append({"file": name, "preview": pdf.name, "tool": "Chromium"})
        elif not finished:
            results.append({"file": name, "error": "skipped: preview time cap reached"})
    # first-page PNG for every PDF preview
    if shutil.which("pdftoppm"):
        for r in results:
            if r.get("preview") and not r.get("png"):
                pdf = outdir / r["preview"]
                stem = outdir / (pdf.stem + "_p1")
                _run_capped(["pdftoppm", "-png", "-r", "70", "-f", "1", "-l", "1", "-singlefile", str(pdf), str(stem)],
                            deadline)
                if Path(str(stem) + ".png").exists():
                    r["png"] = Path(str(stem) + ".png").name
    return results


def _lo_env():
    import os
    env = dict(os.environ)
    home = env.get("HOME") or "/tmp"
    if not Path(home).exists() or not os.access(home, os.W_OK):
        env["HOME"] = "/tmp"
    return env
