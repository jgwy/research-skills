"""Editable exports of one verified mind-map model: Markdown outline (markmap), OPML 2.0, FreeMind/Freeplane .mm,
XMind (zip, content.json), Mermaid mindmap, Graphviz DOT, draw.io, evidence CSV, canonical JSON. Standard library only."""
import csv, html, io, json, re, time, uuid, zipfile

from mm_render import rel_label, BASIS_ZH, BASIS_EN, PALETTE

esc = lambda s: html.escape(s or "", quote=True)


def _kids(model):
    by = {n["id"]: n for n in model["nodes"]}
    return by, next(n for n in model["nodes"] if n["parent"] is None)


def ev_short(n, with_quote=False, maxq=90):
    parts = []
    for e in n.get("evidence", []):
        if not e.get("source_id"):
            continue
        s = e["source_id"]
        if with_quote and e.get("quote"):
            q = e["quote"] if len(e["quote"]) <= maxq else e["quote"][:maxq] + "..."
            s += f' "{q}"'
        parts.append(s)
    return "; ".join(parts)


def node_note(n, lang):
    B = BASIS_ZH if lang == "zh" else BASIS_EN
    lines = [f"role={n.get('role')} basis={n.get('basis')} ({B.get(n.get('basis'), '')})"]
    for e in n.get("evidence", []):
        if e.get("source_id"):
            lines.append(f"[{e['source_id']}] {e.get('match')}: {e.get('quote') or '(paragraph reference, no quote)'}")
    if n.get("note"):
        lines.append(("说明: " if lang == "zh" else "note: ") + n["note"])
    return "\n".join(lines)


def to_markdown(model, lang, title):
    by, root = _kids(model)
    B = BASIS_ZH if lang == "zh" else BASIS_EN
    out = [f"---\ntitle: {title}\nmarkmap:\n  colorFreezeLevel: 2\n---", f"# {root['label']}"]

    def rec(n, d):
        for c in n["children"]:
            k = by[c]
            tag = []
            src = ",".join(e["source_id"] for e in k.get("evidence", []) if e.get("source_id"))
            if src:
                tag.append(src)
            if k.get("basis") in ("F", "S", "I"):
                tag.append(B[k["basis"]])
            suffix = f" `〔{' · '.join(tag)}〕`" if tag else ""
            if d == 1:
                out.append(f"\n## {k['label']}{suffix}")
            else:
                out.append("  " * (d - 2) + f"- {k['label']}{suffix}")
            rec(k, d + 1)
    rec(root, 1)
    rels = [r for r in model["relations"] if r.get("valid")]
    if rels:
        out.append("\n## " + ("跨分支关系" if lang == "zh" else "Cross-branch relations"))
        for r in rels:
            src = ",".join(e["source_id"] for e in r.get("evidence", []) if e.get("source_id"))
            out.append(f"- {by[r['a_id']]['label']} → **{rel_label(r, lang)}** → {by[r['b_id']]['label']}" + (f" `〔{src}〕`" if src else ""))
    return "\n".join(out) + "\n"


def to_opml(model, lang, title):
    by, root = _kids(model)

    def rec(n, ind):
        attrs = f'text="{esc(n["label"])}" _note="{esc(node_note(n, lang))}" _role="{esc(n.get("role"))}" _basis="{esc(n.get("basis"))}" _sources="{esc(ev_short(n))}" _id="{esc(n["id"])}"'
        if not n["children"]:
            return [f"{ind}<outline {attrs}/>"]
        out = [f"{ind}<outline {attrs}>"]
        for c in n["children"]:
            out += rec(by[c], ind + "  ")
        out.append(f"{ind}</outline>")
        return out
    body = rec(root, "    ")
    rels = [r for r in model["relations"] if r.get("valid")]
    if rels:
        body.append(f'    <outline text="{esc("跨分支关系 (cross-links)" if lang == "zh" else "Cross-branch relations")}" _role="S">')
        for r in rels:
            body.append(f'      <outline text="{esc(by[r["a_id"]]["label"] + " → " + rel_label(r, lang) + " → " + by[r["b_id"]]["label"])}" _from="{r["a_id"]}" _to="{r["b_id"]}" _type="{r["type"]}" _sources="{esc(ev_short(r))}"/>')
        body.append("    </outline>")
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<opml version="2.0">\n  <head>\n'
            f"    <title>{esc(title)}</title>\n    <dateCreated>{time.strftime('%a, %d %b %Y %H:%M:%S GMT', time.gmtime())}</dateCreated>\n"
            "  </head>\n  <body>\n" + "\n".join(body) + "\n  </body>\n</opml>\n")


def to_freemind(model, lang, layout=None):
    by, root = _kids(model)
    rels_from = {}
    for r in model["relations"]:
        if r.get("valid"):
            rels_from.setdefault(r["a_id"], []).append(r)

    def rec(n, ind, depth):
        pos = ""
        if depth == 1 and layout is not None and n["id"] in layout.boxes:
            pos = f' POSITION="{"left" if layout.boxes[n["id"]].get("side") == "left" else "right"}"'
        col = f' COLOR="{n.get("_color", "#000000")}"' if n.get("_color") else ""
        style = ' STYLE="bubble"' if depth <= 1 else ""
        out = [f'{ind}<node ID="ID_{esc(n["id"])}" TEXT="{esc(n["label"])}"{pos}{col}{style}>']
        if n.get("basis") == "I":
            out.append(f'{ind}  <edge STYLE="bezier" COLOR="#999999"/>')
        out.append(f'{ind}  <attribute NAME="role" VALUE="{esc(n.get("role"))}"/>')
        out.append(f'{ind}  <attribute NAME="basis" VALUE="{esc(n.get("basis"))}"/>')
        if ev_short(n):
            out.append(f'{ind}  <attribute NAME="source" VALUE="{esc(ev_short(n))}"/>')
        out.append(f'{ind}  <richcontent TYPE="NOTE"><html><head/><body><p>{"</p><p>".join(esc(x) for x in node_note(n, lang).splitlines())}</p></body></html></richcontent>')
        for r in rels_from.get(n["id"], []):
            out.append(f'{ind}  <arrowlink DESTINATION="ID_{esc(r["b_id"])}" COLOR="#c0392b" ENDARROW="Default" STARTARROW="{"Default" if r.get("symmetric") else "None"}" MIDDLE_LABEL="{esc(rel_label(r, lang))}"/>')
        for c in n["children"]:
            out += rec(by[c], ind + "  ", depth + 1)
        out.append(f"{ind}</node>")
        return out
    return '<map version="1.0.1">\n<!-- Opens in FreeMind 1.x and Freeplane; arrowlinks are the typed cross-branch relations -->\n' + "\n".join(rec(root, "", 0)) + "\n</map>\n"


def to_xmind(model, lang, title, path):
    by, root = _kids(model)
    ids = {n["id"]: uuid.uuid5(uuid.NAMESPACE_URL, "mm:" + n["id"]).hex[:26] for n in model["nodes"]}

    def rec(n):
        t = {"id": ids[n["id"]], "title": n["label"], "notes": {"plain": {"content": node_note(n, lang)}}}
        lab = []
        src = ev_short(n)
        if src:
            lab.append(src)
        if n.get("basis") in ("F", "S", "I"):
            lab.append((BASIS_ZH if lang == "zh" else BASIS_EN)[n["basis"]])
        if lab:
            t["labels"] = lab
        if n["children"]:
            t["children"] = {"attached": [rec(by[c]) for c in n["children"]]}
        return t
    rt = rec(root)
    rt["structureClass"] = "org.xmind.ui.map.unbalanced"
    sheet = {"id": uuid.uuid4().hex[:26], "class": "sheet", "title": title, "rootTopic": rt,
             "relationships": [{"id": uuid.uuid4().hex[:26], "end1Id": ids[r["a_id"]], "end2Id": ids[r["b_id"]],
                                "title": rel_label(r, lang)} for r in model["relations"] if r.get("valid")]}
    content = json.dumps([sheet], ensure_ascii=False)
    meta = json.dumps({"creator": {"name": "evidence-mindmap skill", "version": "1.0"}})
    manifest = json.dumps({"file-entries": {"content.json": {}, "metadata.json": {}}})
    # minimal legacy content.xml so XMind 8 also opens the file (topics only)
    def xrec(n):
        s = f'<topic id="{ids[n["id"]]}"><title>{esc(n["label"])}</title>'
        if n["children"]:
            s += '<children><topics type="attached">' + "".join(xrec(by[c]) for c in n["children"]) + "</topics></children>"
        return s + "</topic>"
    xml = ('<?xml version="1.0" encoding="UTF-8" standalone="no"?><xmap-content xmlns="urn:xmind:xmap:xmlns:content:2.0" version="2.0">'
           f'<sheet id="{sheet["id"]}"><title>{esc(title)}</title>' + xrec(root) + "</sheet></xmap-content>")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("content.json", content)
        z.writestr("metadata.json", meta)
        z.writestr("manifest.json", manifest)
        z.writestr("content.xml", xml)
        z.writestr("META-INF/manifest.xml", '<?xml version="1.0" encoding="UTF-8"?><manifest xmlns="urn:xmind:xmap:xmlns:manifest:1.0"><file-entry full-path="content.xml" media-type="text/xml"/><file-entry full-path="META-INF/" media-type=""/></manifest>')


def to_mermaid(model, lang):
    by, root = _kids(model)
    clean = lambda s: re.sub(r"[()\[\]{}<>\"`]", " ", s).strip() or "-"
    out = ["%% Mermaid mindmap (tree only; typed cross-links are listed below as comments and drawn in mindmap.svg/.png)",
           "mindmap", f"  root(({clean(root['label'])}))"]

    def rec(n, d):
        for c in n["children"]:
            k = by[c]
            src = ",".join(e["source_id"] for e in k.get("evidence", []) if e.get("source_id"))
            lab = clean(k["label"]) + (f" ·{src}" if src and d >= 2 else "")
            shape = f"[{lab}]" if d == 1 else f"({lab})" if k.get("basis") == "I" else lab
            out.append("  " * (d + 1) + shape)
            rec(k, d + 1)
    rec(root, 1)
    for r in model["relations"]:
        if r.get("valid"):
            out.append(f"%% {by[r['a_id']]['label']} --{r['type']}--> {by[r['b_id']]['label']}")
    return "\n".join(out) + "\n"


def to_dot(model, lang, title):
    by, root = _kids(model)
    out = ["digraph mindmap {", '  graph [rankdir=LR, splines=true, nodesep=0.25, ranksep=0.6, fontname="Noto Sans CJK SC", label="%s", labelloc=t];' % esc(title),
           '  node [shape=box, style="rounded,filled", fillcolor=white, fontname="Noto Sans CJK SC", fontsize=11];',
           '  edge [arrowhead=none, color="#888888"];']
    for n in model["nodes"]:
        src = ",".join(e["source_id"] for e in n.get("evidence", []) if e.get("source_id"))
        lab = n["label"] + (f"\\n[{src}]" if src else "")
        lab = lab.replace('"', "'")
        st = ', style="rounded,dashed"' if n.get("basis") == "I" else ""
        col = n.get("_color", "#333333")
        fill = f', fillcolor="{col}", fontcolor=white' if n["parent"] is None or (n["parent"] == root["id"]) else ""
        out.append(f'  "{n["id"]}" [label="{lab}", color="{col}"{st}{fill}];')
    for n in model["nodes"]:
        if n["parent"]:
            out.append(f'  "{n["parent"]}" -> "{n["id"]}";')
    for r in model["relations"]:
        if r.get("valid"):
            out.append(f'  "{r["a_id"]}" -> "{r["b_id"]}" [style=dashed, color="#c0392b", fontcolor="#c0392b", arrowhead=normal, constraint=false, label="{rel_label(r, lang)}"{", dir=both" if r.get("symmetric") else ""}];')
    out.append("}")
    return "\n".join(out) + "\n"


def to_drawio(model, lang, layout, title):
    by = layout.by
    x0, y0, _, _ = layout.bbox
    cells = ['<mxCell id="0"/>', '<mxCell id="1" parent="0"/>']
    for nid, b in layout.boxes.items():
        if "x" not in b:
            continue
        n = by[nid]
        d = b["depth"]
        col = n.get("_color", "#333333")
        fill = col if d <= 1 else "#ffffff"
        fc = "#ffffff" if d <= 1 else "#1b2631"
        dash = "dashed=1;" if n.get("basis") == "I" else ""
        val = esc(n["label"] + ("\n" + b["badge"] if b["badge"] else ""))
        cells.append(f'<mxCell id="v_{esc(nid)}" value="{val}" style="rounded=1;whiteSpace=wrap;html=0;fillColor={fill};strokeColor={col};fontColor={fc};fontSize={int(b["fs"])};{dash}" vertex="1" parent="1">'
                     f'<mxGeometry x="{b["x"] - b["w"] / 2 - x0:.0f}" y="{b["y"] - b["h"] / 2 - y0:.0f}" width="{b["w"]:.0f}" height="{b["h"]:.0f}" as="geometry"/></mxCell>')
    for nid, b in layout.boxes.items():
        n = by[nid]
        if n["parent"] and "x" in b:
            cells.append(f'<mxCell id="e_{esc(nid)}" style="edgeStyle=entityRelationEdgeStyle;curved=1;endArrow=none;strokeColor={n.get("_color", "#888")};strokeWidth=2;" edge="1" parent="1" source="v_{esc(n["parent"])}" target="v_{esc(nid)}"><mxGeometry relative="1" as="geometry"/></mxCell>')
    for i, r in enumerate(model["relations"]):
        if r.get("valid") and r["a_id"] in layout.boxes and r["b_id"] in layout.boxes:
            cells.append(f'<mxCell id="r_{i}" value="{esc(rel_label(r, lang))}" style="curved=1;dashed=1;strokeColor=#c0392b;fontColor=#c0392b;endArrow=classic;{"startArrow=classic;" if r.get("symmetric") else ""}" edge="1" parent="1" source="v_{esc(r["a_id"])}" target="v_{esc(r["b_id"])}"><mxGeometry relative="1" as="geometry"/></mxCell>')
    return (f'<mxfile host="evidence-mindmap"><diagram name="{esc(title)}" id="mm"><mxGraphModel grid="0" page="0"><root>'
            + "".join(cells) + "</root></mxGraphModel></diagram></mxfile>\n")


def evidence_rows(model, units_by_id, lang):
    by, root = _kids(model)
    paths = {}

    def rec(n, p):
        paths[n["id"]] = p + [n["label"]]
        for c in n["children"]:
            rec(by[c], paths[n["id"]])
    rec(root, [])
    rows = []
    for n in model["nodes"]:
        evs = [e for e in n.get("evidence", []) if e.get("source_id")] or [{}]
        for e in evs:
            rows.append({"item": "node", "id": n["id"], "label": n["label"], "path": " > ".join(paths[n["id"]]),
                         "role": n.get("role"), "basis": n.get("basis"), "source_id": e.get("source_id"),
                         "section": (units_by_id.get(e.get("source_id")) or {}).get("section"),
                         "page": (units_by_id.get(e.get("source_id")) or {}).get("page"),
                         "quote": e.get("quote"), "verification": e.get("match") or ("structural" if n.get("basis") == "N" else "no_evidence"),
                         "note": n.get("note") or ""})
    for r in model["relations"]:
        if not r.get("valid"):
            continue
        evs = [e for e in r.get("evidence", []) if e.get("source_id")] or [{}]
        for e in evs:
            rows.append({"item": "relation", "id": f"{r['a_id']}->{r['b_id']}",
                         "label": f"{by[r['a_id']]['label']} -[{r['type']}]-> {by[r['b_id']]['label']}", "path": "",
                         "role": r["type"], "basis": r.get("basis"), "source_id": e.get("source_id"),
                         "section": (units_by_id.get(e.get("source_id")) or {}).get("section"),
                         "page": (units_by_id.get(e.get("source_id")) or {}).get("page"),
                         "quote": e.get("quote"), "verification": e.get("match") or "no_evidence", "note": r.get("note") or ""})
    return rows


def to_csv(rows):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()) if rows else ["item"])
    w.writeheader()
    for r in rows:
        w.writerow(r)
    return "﻿" + buf.getvalue()
