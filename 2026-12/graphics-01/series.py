"""Apply an explicitly authored series palette and icon registry to SVGs."""
import argparse
import copy
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

SVG = "http://www.w3.org/2000/svg"
XLINK = "http://www.w3.org/1999/xlink"
ET.register_namespace("", SVG)
ET.register_namespace("xlink", XLINK)
def tag(name):
    return "{" + SVG + "}" + name

def matches(el, spec):
    kind = el.tag.rsplit("}", 1)[-1]
    if spec.get("tag") and kind != spec["tag"]:
        return False
    if "text" in spec and "".join(el.itertext()).strip() != spec["text"]:
        return False
    return all(el.get(k) == v for k, v in spec.get("attrs", {}).items())

def restyle(el, changes):
    style = dict(part.split(":", 1) for part in el.get("style", "").split(";") if ":" in part)
    style = {k.strip(): v.strip() for k,v in style.items()}
    for key,value in changes.items():
        el.set(key, str(value))
        style[key] = str(value)
    if changes:
        el.set("style", ";".join(f"{k}:{v}" for k,v in style.items()))

def install_icon(root, base, spec, unique_id):
    source = ET.parse(base / spec["file"]).getroot()
    select = spec.get("element_id")
    body = [source] if select is None else [el for el in source.iter() if el.get("id") == select]
    if len(body) != 1:
        raise ValueError(f"Ambiguous or missing icon element: {select}")
    group = ET.Element(tag("g"), id=unique_id)
    viewbox = spec.get("viewBox") or source.attrib["viewBox"]
    if select:
        selected = body[0]
        parents = {child: parent for parent in source.iter() for child in parent}
        fragment = copy.deepcopy(selected)
        ancestor = parents.get(selected)
        while ancestor is not None and ancestor is not source:
            shell = ET.Element(ancestor.tag, dict(ancestor.attrib))
            shell.append(fragment)
            fragment = shell
            ancestor = parents.get(ancestor)
        for key in ("style", "class", "fill", "stroke", "color", "opacity", "transform"):
            if key in source.attrib:
                group.set(key, source.attrib[key])
        include = [n for n in source if n.tag in (tag("defs"), tag("style"))] + [fragment]
    else:
        include = list(source)
        for k,v in source.attrib.items():
            if k not in ("id","x","y","height","width","viewBox"):
                group.set(k,v)
    for el in include:
        group.append(copy.deepcopy(el))
    rename = {e.get("id"):unique_id+"_"+e.get("id") for e in group.iter() if e is not group and e.get("id")}
    for e in group.iter():
        if e is group:
            continue
        if e.get("id") in rename:
            e.set("id",rename[e.get("id")])
        for k,v in list(e.attrib.items()):
            if v.startswith("#") and k in ("href","{"+XLINK+"}href") and v[1:] in rename:
                e.set(k,"#"+rename[v[1:]])
            elif "url(" in v:
                e.set(k,re.sub(r"url\(#([^)]+)\)",lambda m:"url(#"+rename.get(m[1],m[1])+")",v))
    defs = root.find(tag("defs"))
    if defs is None:
        defs = ET.Element(tag("defs"))
        root.insert(0, defs)
    defs.append(group)
    return viewbox

def apply(plan, base, out, only=None):
    out.mkdir(parents=True,exist_ok=True)
    edits=[]
    figures=[f for f in plan["figures"] if only is None or f["output"]==only]
    if not figures: raise ValueError(f"No panel matches {only}")
    for fig in figures:
        root = ET.parse(base / fig["input"]).getroot()
        original=list(root.iter())
        parents={child:parent for parent in original for child in parent}
        installed={}
        for rule in fig["rules"]:
            target=rule["match"]
            if not target:
                raise ValueError("An explicit selector is required")
            hits=[el for el in original if matches(el,target)]
            if len(hits)!=rule["count"]:
                raise ValueError(f"Selector {target} expected {rule['count']}, found {len(hits)}")
            for el in hits:
                restyle(el,plan.get("styles",{}).get(rule.get("style"),{}))
                if "asset" in rule:
                    role=rule["asset"]
                    if role not in installed:
                        used={element.get("id") for element in root.iter()}
                        uid="series_"+str(len(installed)+1)
                        while uid in used: uid+="_"
                        viewbox=install_icon(root,base,plan["assets"][role],uid)
                        installed[role]=(uid,viewbox)
                    box=rule.get("box") or [el.attrib[k] for k in ("x","y","width","height")]
                    uid,viewbox=installed[role]
                    nested=ET.Element(tag("svg"),dict(zip(("x","y","width","height"),map(str,box))))
                    nested.set("viewBox",viewbox)
                    nested.set("data-series-asset",role)
                    nested.set("preserveAspectRatio","xMidYMid meet")
                    ET.SubElement(nested,tag("use"),{"{"+XLINK+"}href":"#"+uid})
                    for k in ("id","transform","opacity","clip-path","mask","class","style"):
                        if el.get(k) is not None: nested.set(k,el.get(k))
                    parent=parents[el]; idx=list(parent).index(el)
                    parent.remove(el);parent.insert(idx,nested)
            edits.append({"figure":fig["output"],"selector":target,"matched":len(hits),"role":rule.get("asset") or rule.get("style")})
        dest=out/fig["output"]
        dest.parent.mkdir(parents=True,exist_ok=True)
        ET.ElementTree(root).write(dest,encoding="utf-8",xml_declaration=True)
    return edits

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("plan",type=Path);p.add_argument("out",type=Path)
    p.add_argument("--only",help="Update only this panel output, using the same role registry")
    args=p.parse_args()
    print(json.dumps(apply(json.loads(args.plan.read_text()),args.plan.parent,args.out,args.only),ensure_ascii=False))
