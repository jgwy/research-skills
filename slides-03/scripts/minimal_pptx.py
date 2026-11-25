"""Stdlib fallback PPTX writer, used only when python-pptx is unavailable.
Writes a plain 16:9 deck (title + bullets + notes text appended as a small text box is NOT done; notes go to
speaker_script.md). The case template is NOT inherited in this mode; build_deck.py records that as an exception.
"""
import zipfile
from xml.sax.saxutils import escape

NS = ('xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
      'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"')
W, H = 12192000, 6858000

THEME = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="Fallback">'
         '<a:themeElements><a:clrScheme name="F"><a:dk1><a:srgbClr val="000000"/></a:dk1><a:lt1><a:srgbClr val="FFFFFF"/></a:lt1>'
         '<a:dk2><a:srgbClr val="1F3A68"/></a:dk2><a:lt2><a:srgbClr val="EEEEEE"/></a:lt2>'
         + "".join(f'<a:accent{i}><a:srgbClr val="{c}"/></a:accent{i}>' for i, c in enumerate(["1F3A68", "C0504D", "9BBB59", "8064A2", "4BACC6", "F79646"], 1))
         + '<a:hlink><a:srgbClr val="0000FF"/></a:hlink><a:folHlink><a:srgbClr val="800080"/></a:folHlink></a:clrScheme>'
         '<a:fontScheme name="F"><a:majorFont><a:latin typeface="Arial"/><a:ea typeface=""/><a:cs typeface=""/></a:majorFont>'
         '<a:minorFont><a:latin typeface="Arial"/><a:ea typeface=""/><a:cs typeface=""/></a:minorFont></a:fontScheme>'
         '<a:fmtScheme name="F"><a:fillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:fillStyleLst>'
         '<a:lnStyleLst><a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln><a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln><a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln></a:lnStyleLst>'
         '<a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle><a:effectStyle><a:effectLst/></a:effectStyle><a:effectStyle><a:effectLst/></a:effectStyle></a:effectStyleLst>'
         '<a:bgFillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:bgFillStyleLst></a:fmtScheme>'
         '</a:themeElements></a:theme>')


def _sp(i, name, x, y, w, h, paras, size):
    ps = "".join(f'<a:p><a:r><a:rPr lang="en-US" sz="{size * 100}" dirty="0"/><a:t>{escape(t)}</a:t></a:r></a:p>' for t in paras) or "<a:p/>"
    return (f'<p:sp><p:nvSpPr><p:cNvPr id="{i}" name="{name}"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>'
            f'<p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{w}" cy="{h}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
            f'<p:txBody><a:bodyPr wrap="square"><a:normAutofit/></a:bodyPr><a:lstStyle/>{ps}</p:txBody></p:sp>')


def _tree(shapes):
    return ('<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
            '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
            + shapes + '</p:spTree></p:cSld>')


def build(plan, path):
    slides = plan.get("slides", [])
    n = len(slides)
    hdr = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    rel = 'xmlns="http://schemas.openxmlformats.org/package/2006/relationships"'
    R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        ct = (hdr + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
              '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
              '<Default Extension="xml" ContentType="application/xml"/>'
              '<Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>'
              '<Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>'
              '<Override PartName="/ppt/slideLayouts/slideLayout1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>'
              '<Override PartName="/ppt/theme/theme1.xml" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>'
              + "".join(f'<Override PartName="/ppt/slides/slide{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>' for i in range(1, n + 1))
              + '</Types>')
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", hdr + f'<Relationships {rel}><Relationship Id="rId1" Type="{R}officeDocument" Target="ppt/presentation.xml"/></Relationships>')
        pr = (hdr + f'<p:presentation {NS}><p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst><p:sldIdLst>'
              + "".join(f'<p:sldId id="{255 + i}" r:id="rId{i + 2}"/>' for i in range(1, n + 1))
              + f'</p:sldIdLst><p:sldSz cx="{W}" cy="{H}"/><p:notesSz cx="6858000" cy="9144000"/></p:presentation>')
        z.writestr("ppt/presentation.xml", pr)
        z.writestr("ppt/_rels/presentation.xml.rels", hdr + f'<Relationships {rel}><Relationship Id="rId1" Type="{R}slideMaster" Target="slideMasters/slideMaster1.xml"/>'
                   + f'<Relationship Id="rId2" Type="{R}theme" Target="theme/theme1.xml"/>'.replace("rId2", f"rId{n + 2}")
                   + "".join(f'<Relationship Id="rId{i + 2}" Type="{R}slide" Target="slides/slide{i}.xml"/>' for i in range(1, n + 1)) + "</Relationships>")
        z.writestr("ppt/theme/theme1.xml", THEME)
        z.writestr("ppt/slideMasters/slideMaster1.xml", hdr + f'<p:sldMaster {NS}>' + _tree("")
                   + '<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/>'
                   + '<p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst></p:sldMaster>')
        z.writestr("ppt/slideMasters/_rels/slideMaster1.xml.rels", hdr + f'<Relationships {rel}><Relationship Id="rId1" Type="{R}slideLayout" Target="../slideLayouts/slideLayout1.xml"/>'
                   + f'<Relationship Id="rId2" Type="{R}theme" Target="../theme/theme1.xml"/></Relationships>')
        z.writestr("ppt/slideLayouts/slideLayout1.xml", hdr + f'<p:sldLayout {NS} type="blank">' + _tree("") + '<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sldLayout>')
        z.writestr("ppt/slideLayouts/_rels/slideLayout1.xml.rels", hdr + f'<Relationships {rel}><Relationship Id="rId1" Type="{R}slideMaster" Target="../slideMasters/slideMaster1.xml"/></Relationships>')
        for i, s in enumerate(slides, 1):
            body = [str(b) for b in (s.get("bullets") or [])]
            foot = "Evidence: " + str(s.get("strength", "")) + " | " + "; ".join(f"{e.get('source', '')} {e.get('loc', '')}" for e in s.get("evidence") or [])
            shapes = (_sp(2, "Title", int(W * .05), int(H * .05), int(W * .9), int(H * .17), [s.get("title", "")], 30)
                      + _sp(3, "Body", int(W * .06), int(H * .25), int(W * .88), int(H * .62), ["• " + b for b in body], 20)
                      + _sp(4, "evidence-footer", int(W * .4), int(H * .92), int(W * .58), int(H * .06), [foot[:150]], 9))
            z.writestr(f"ppt/slides/slide{i}.xml", hdr + f'<p:sld {NS}>' + _tree(shapes) + '<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>')
            z.writestr(f"ppt/slides/_rels/slide{i}.xml.rels", hdr + f'<Relationships {rel}><Relationship Id="rId1" Type="{R}slideLayout" Target="../slideLayouts/slideLayout1.xml"/></Relationships>')
    return n
