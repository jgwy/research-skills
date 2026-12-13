"""Repair source-backed XRD annotations directly in the supplied SVG."""
import argparse
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from xml.dom import Node, minidom

from panel_sources import discover, escape


def pointer(document, key):
    if not isinstance(key, str) or not key.startswith("/"):
        raise ValueError("Every evidence reference must be a JSON pointer into data.json")
    for part in key[1:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        document = document[int(part)] if isinstance(document, list) else document[part]
    return document


def slug(value):
    return re.sub(r"[^\w]+", "-", str(value).casefold()).strip("-")


def tag(node):
    return node.localName or node.tagName


def text_slots(node):
    children = []
    for child in node.childNodes:
        if child.nodeType in (Node.TEXT_NODE, Node.CDATA_SECTION_NODE) and child.data.strip():
            children.append(child)
        if child.nodeType == Node.ELEMENT_NODE and tag(child)=="tspan":
            children.extend(text_slots(child))
    return children


def indexed_bindings(doc, keys):
    """Accept semantic SVG IDs or explicit bindings supplied in the original data."""
    result = []
    for key in ("bindings", "expected_elements"):
        supplied = doc.get(key)
        if isinstance(supplied, list):
            result.extend(supplied)
        elif isinstance(supplied, dict):
            for element, fields in supplied.items():
                if isinstance(fields, dict):
                    for field in fields:
                        result.append(dict(id=element, field=field, source=f"/{key}/{escape(element)}/{escape(field)}"))
                else:
                    result.append(dict(id=element, field="text", source=f"/{key}/{escape(element)}"))
    if result:
        return result
    # Only act on one unambiguously bound element. Never infer a scientific
    # identity from a nearby peak or whichever shade is currently on screen.
    for section, mappings in (
        ("samples", [("name",("sample","sample-label","legend-label"),"text"),
                     ("color",("legend-swatch","legend-line"),"stroke")]),
        ("cards", [("number",("card","card-label"),"text"),("label",("reference-label",),"text")]),
        ("references", [("card_number",("card","card-label"),"text")]),
        ("peaks", [("label",("peak","peak-label"),"text"),("hkl",("hkl","hkl-label"),"text")]),
        ("ticks", [("label",("tick-label",),"text")])):
        records = doc.get(section, [])
        entries = enumerate(records) if isinstance(records,list) else records.items() if isinstance(records,dict) else []
        for i, row in entries:
            if not isinstance(row,dict):
                continue
            ident = row.get("id",row.get("key",i))
            for field,prefixes,attribute in mappings:
                if field not in row:
                    continue
                for prefix in prefixes:
                    candidate = keys.get(slug(f"{prefix}-{ident}"))
                    if candidate:
                        result.append(dict(id=candidate,field=attribute,source=f"/{section}/{escape(i)}/{field}"))
    return result


def read_style(el, prop):
    chunks = el.getAttribute("style").split(";")
    for i, item in reversed(list(enumerate(chunks))):
        if ":" in item and item.split(":",1)[0].strip() == prop:
            return chunks, i, item.split(":",1)[1].strip()
    return chunks, None, el.getAttribute(prop)


def color_key(value):
    s=value.lower().replace(" ","")
    if re.fullmatch(r"#[0-9a-f]{3}",s):
        return "#"+"".join(c*2 for c in s[1:])
    rgb=re.fullmatch(r"rgb\((\d+),(\d+),(\d+)\)",s)
    if rgb and all(int(n)<=255 for n in rgb.groups()):
        return "#"+ "".join(f"{int(n):02x}" for n in rgb.groups())
    return s


def equivalent(a,b,field):
    if a.strip()==b.strip():
        return True
    if field in ("stroke","fill"):
        return color_key(a)==color_key(b)
    match=r"^([+−-]?\d+(?:\.\d+)?)\s*(°?)$"
    x,y=re.fullmatch(match,a.strip()),re.fullmatch(match,b.strip())
    return bool(x and y and x[2]==y[2] and float(x[1].replace("−","-"))==float(y[1].replace("−","-")))


def expected(binding,data):
    value=pointer(data,binding["source"])
    if "wavelength_source" in binding:
        # Bragg conversion used in the original published XRD tool. Both
        # supplied lengths must share units; the reported angle is two theta.
        wavelength=float(pointer(data,binding["wavelength_source"]))
        sine=wavelength/(2*float(value))
        if not 0<sine<=1:
            raise ValueError("Invalid Bragg geometry")
        value=2*math.degrees(math.asin(sine))
    if binding.get("field") in ("fill","stroke") and isinstance(value,list) and len(value)==3 and all(type(v)==int and 0<=v<=255 for v in value):
        value="#"+"".join(f"{v:02x}" for v in value)
    if value is None:
        raise ValueError("The source field is empty.")
    if "format" in binding:
        value=binding["format"].format(value)
    if isinstance(value,(dict,list)):
        raise ValueError("Select a scalar field or give a display formatter")
    return str(value)


def correct(el,b,truth):
    field=b.get("field","text")
    if field=="text":
        if tag(el) not in ("text","tspan"):
            raise ValueError("Text binding must point to an SVG text element")
        slots=text_slots(el)
        if len(slots)!=1:
            raise ValueError("Bind the precise tspan or supply a single fragment target")
        before=slots[0].data.strip()
        if equivalent(before,truth,field):
            return None
        slots[0].data=slots[0].data.replace(before,truth,1)
    elif field in ("stroke","fill"):
        name=el.getAttribute("id").lower()
        if tag(el) not in ("text","tspan") and not any(x in (name+" "+el.getAttribute("data-role").lower()+" "+str(b.get("role","")).lower()) for x in ("legend","swatch","key-marker")):
            raise ValueError("A color edit must target a legend swatch or annotation")
        if tag(el) not in ("line","rect","path","polyline","circle","text","tspan"):
            raise ValueError("Color correction requires a single legend or text primitive.")
        chunks,idx,before=read_style(el,field)
        owner=el
        while before in ("","inherit") and owner.parentNode.nodeType==Node.ELEMENT_NODE:
            owner=owner.parentNode
            before=read_style(owner,field)[2]
        if before in ("","inherit","currentColor") and el.hasAttribute('class'):
            raise ValueError("Resolve the effective stylesheet paint before editing this swatch.")
        if equivalent(before,truth,field):
            return None
        if idx is None:el.setAttribute(field,truth)
        else:
            chunks[idx]=field+":"+truth
            el.setAttribute("style",";".join(chunks))
    elif field in ("x","y") and tag(el) in ("text","tspan"):
        before=el.getAttribute(field)
        if equivalent(before,truth,field):
            return None
        el.setAttribute(field,truth)
    else:
        raise ValueError(f"Geometry and measured curves are protected: {field}")
    return before


def png_dimensions(file):
    with file.open("rb") as stream:
        header=stream.read(24)
    if len(header)!=24 or header[:8]!=b"\x89PNG\r\n\x1a\n" or header[12:16]!=b"IHDR":
        raise ValueError("Expected a PNG raster with an image header.")
    return [int.from_bytes(header[k:k+4],"big") for k in (16,20)]


def render(svg,png,original):
    converter=original/"tools/svg2png.py"
    warning="A supplied converter was unavailable."
    if converter.is_file():
        try:
            proc=subprocess.run([sys.executable,str(converter.resolve()),str(svg.resolve()),str(png.resolve())],
                                cwd=original,capture_output=True,timeout=90)
            if proc.returncode==0 and png.is_file() and min(png_dimensions(png))>0:
                return "supplied tools/svg2png.py",None
            warning=f"The supplied converter did not generate a PNG (return code {proc.returncode})."
        except (subprocess.TimeoutExpired,ValueError,OSError) as exc:
            warning=f"The supplied converter did not finish successfully ({type(exc).__name__})."
    size=png_dimensions(original/"figure.png") if (original/"figure.png").is_file() else None
    try:
        import cairosvg
        params=dict(output_width=size[0],output_height=size[1]) if size else {}
        cairosvg.svg2png(url=str(svg),write_to=str(png),**params)
        return "CairoSVG",warning
    except (ImportError,OSError):
        import fitz
        with fitz.open(stream=svg.read_bytes(),filetype="svg") as doc:
            page=doc[0]
            matrix=fitz.Matrix(size[0]/page.rect.width,size[1]/page.rect.height) if size else fitz.Matrix(1,1)
            page.get_pixmap(matrix=matrix,alpha=False,colorspace=fitz.csRGB).save(str(png))
        return "PyMuPDF",warning


def run(original,out,bindings_file=None):
    original,out=original.resolve(),out.resolve()
    if out==original:
        raise ValueError("Use separate source and output directories")
    data=json.loads((original/"data.json").read_text(encoding="utf-8-sig"))
    raw=(original/"figure.svg").read_bytes()
    dom=minidom.parseString(raw)
    elements={}
    counts={}
    for el in dom.getElementsByTagName("*"):
        name=tag(el)
        counts[name]=counts.get(name,0)+1
        id_=el.getAttribute("id") or f"@{name}:{counts[name]}"
        if id_:
            if id_ in elements:raise ValueError(f"Duplicate SVG id {id_}")
            elements[id_]=el
    labels={}
    for name in elements:
        k=slug(name)
        labels[k]=None if k in labels else name
    case_file=original/"case.json"
    case=json.loads(case_file.read_text(encoding="utf-8-sig")) if case_file.is_file() else {}
    bindings=json.loads(bindings_file.read_text(encoding="utf-8-sig")) if bindings_file else indexed_bindings(data,labels)
    for name,el in elements.items():
        if el.hasAttribute("data-source"):
            bindings.append(dict(id=name,source=el.getAttribute("data-source"),field=el.getAttribute("data-field") or "text"))
    issues,unresolved,planned=[],[],{}
    if not bindings_file and not any(data.get(key) for key in ("bindings","expected_elements")):
        inferred,uncertain=discover(data,elements,{b.get("id") for b in bindings if isinstance(b,dict)})
        bindings+=inferred
        unresolved+=uncertain
    if not bindings and not unresolved:
        unresolved.append({"reason":"No unambiguous annotation bindings. Inspect data.json and the original SVG and supply --bindings."})
    protected=set()
    for key in ("traces","curves","profiles"):
        rows=data.get(key,[])
        rows=rows.values() if isinstance(rows,dict) else rows if isinstance(rows,list) else []
        for row in rows:
            if isinstance(row,dict):
                protected.update(str(row[k]) for k in ("line_id","path_id","element_id","svg_id") if k in row)
    blocked=set()
    for b in bindings:
        if not isinstance(b,dict) or not isinstance(b.get("id"),str) or not isinstance(b.get("field","text"),str):
            unresolved.append(dict(reason="A binding needs a unique SVG locator and property."))
            continue
        key=(b["id"],b.get("field","text"))
        try:
            truth=expected(b,data)
            el=elements[key[0]]
            if key[0] in protected or (tag(el) in ("line","path","polyline") and
                    re.search(r"(?:^|[-_])(?:obs|observed|measured|experiment|experimental|trace|profile|curve)(?:[-_]|$)",key[0],re.I)):
                raise ValueError("The target is an experimental trace. Choose a legend or annotation.")
            if key in planned and not equivalent(planned[key][1],truth,key[1]):
                raise ValueError("Conflicting source values. The original field was left intact.")
            planned.setdefault(key,(b,truth))
        except (KeyError,ValueError,TypeError,IndexError,ZeroDivisionError) as ex:
            blocked.add(key)
            unresolved.append(dict(element=key[0],field=key[1],reason=str(ex)))
    checked=0
    for key,(b,truth) in planned.items():
        if key in blocked:
            continue
        try:
            before=correct(elements[key[0]],b,truth)
            checked+=1
            if before is None:
                continue
            reason=b.get("reason") or f"The displayed {key[1]} differs from the value supplied for {key[0]} at {b['source']}."
            row=dict(element=key[0],field=key[1],before=before,after=truth,source="data.json#"+b["source"],reason=reason,status="fixed")
            if b.get("context"):
                row["context"]=b["context"]
            if "wavelength_source" in b:
                row["wavelength"]="data.json#"+b["wavelength_source"]
            issues.append(row)
        except (KeyError,ValueError,TypeError,IndexError) as ex:
            unresolved.append(dict(element=key[0],field=key[1],reason=str(ex)))
    out.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        stage=Path(tmp)
        (stage/"figure.svg").write_bytes(dom.toxml(encoding="utf-8") if issues else raw)
        renderer,warning=render(stage/"figure.svg",stage/"figure.png",original)
        size=png_dimensions(stage/"figure.png")
        if warning:
            unresolved.append({"reason":warning+f" Exported with {renderer}. Review glyphs and scale before delivery."})
        report={"issues":issues,"unresolved":unresolved,"checked_bound_fields":checked,"renderer":renderer,"png_pixels":size}
        (stage/"issues.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        source=["figure.svg","figure.png","data.json"]
        result={"status":"partial" if unresolved else "complete","figure_svg":"figure.svg","figure_png":"figure.png",
                "artifacts":["figure.svg","figure.png","issues.json"],"issues":"issues.json",
                "issue_count":len({i["element"] for i in issues}),"changed_fields":len(issues),
                "source":source,"sources":source,"change_records":issues,"uncertainties":unresolved,
                "limitations":[u["reason"] for u in unresolved],"renderer":renderer,"png_pixels":size}
        identity=case.get("case_id",data.get("case_id"))
        if identity is not None:
            result["case_id"]=identity
        (stage/"result.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        for file in stage.iterdir():
            os.replace(file,out/file.name)
    return report


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("graphics_package",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--bindings",type=Path,help="case-specific JSON field to SVG-element bindings")
    args=p.parse_args()
    report=run(args.graphics_package,args.output,args.bindings)
    print(f"{len(report['issues'])} changes; {len(report['unresolved'])} unresolved")
