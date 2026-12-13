"""Exports of the canonical graph: JSON (node-link), CSV tables, GraphML, RDF Turtle, Cypher, Mermaid, DOT,
a self-contained interactive HTML viewer, and rendered SVG/PNG/PDF previews (graphviz when present, else
a built-in layered SVG + matplotlib renderer)."""
import csv, html, io, json, math, os, re, shutil, subprocess
from xml.sax.saxutils import escape as xesc

TYPE_COLOR = {"Researcher": "#9e9e9e", "Organization": "#bdbdbd", "Paper": "#607d8b", "Material": "#8d6e63", "Sample": "#a1887f",
              "Population": "#ff8a65", "Method": "#42a5f5", "Intervention": "#1e88e5", "Model": "#5c6bc0", "Dataset": "#26a69a",
              "Instrument": "#78909c", "Task": "#ab47bc", "Metric": "#66bb6a", "Property": "#9ccc65", "Condition": "#ffca28",
              "Finding": "#ef5350", "Conclusion": "#d81b60", "Limitation": "#ffa726", "Hypothesis": "#ce93d8", "Concept": "#90a4ae"}
REL_STYLE = {"contradicts": "#d32f2f", "distinct_from": "#d32f2f", "related_to": "#9e9e9e", "consistent_with": "#2e7d32",
             "no_effect": "#757575", "increases": "#1565c0", "decreases": "#6a1b9a", "outperforms": "#1565c0"}


def q(s):
    return (s or "").replace("\n", " ")


def to_json(G, meta):
    nodes = [dict(n) for n in G["nodes"].values()]
    return {"meta": meta, "nodes": nodes, "edges": G["edges"]}


def csv_text(header, rows):
    b = io.StringIO()
    w = csv.writer(b)
    w.writerow(header)
    for r in rows:
        w.writerow(r)
    return b.getvalue()


def tables(G, align, sources):
    sid = {s["alias"]: s["source_id"] for s in sources}
    nodes = csv_text(["node_id", "type", "name", "aliases", "sources", "source_ids", "members", "merged", "voice", "basis", "first_paragraph", "first_quote"],
                     [[n["id"], n["type"], n["name"], "; ".join(n["aliases"]), ",".join(n["sources"]),
                       ",".join(sid.get(s, s) for s in n["sources"]), ",".join(n["members"]), n["merged"], n["voice"], n["basis"],
                       (n["evidence"][0]["paragraph_id"] if n["evidence"] else ""), q(n["evidence"][0]["quote"] if n["evidence"] else "")]
                      for n in G["nodes"].values()])
    edges = csv_text(["edge_id", "source_node", "relation", "target_node", "conditions", "paper", "strength", "basis", "voice", "reason", "paragraph_ids", "quote"],
                     [[e["id"], e["src"], e["type"], e["dst"], q(e.get("cond")), e["source"], e["strength"], e["basis"], e.get("voice", ""),
                       q(e.get("reason")), ";".join("%s:%s" % (x["source"], x["paragraph_id"]) for x in e["evidence"]),
                       q(" || ".join(x["quote"] for x in e["evidence"] if x.get("quote")))] for e in G["edges"]])
    ev = []
    for n in G["nodes"].values():
        for x in n["evidence"]:
            ev.append(["node", n["id"], x.get("member", n["id"]), x["source"], x["source_id"], x["paragraph_id"], q(x.get("quote")), x["match"]])
    for e in G["edges"]:
        for x in e["evidence"]:
            ev.append(["edge", e["id"], "%s-%s->%s" % (e["src"], e["type"], e["dst"]), x["source"], x["source_id"], x["paragraph_id"], q(x.get("quote")), x["match"]])
    evid = csv_text(["item_kind", "item_id", "item", "paper", "source_id", "paragraph_id", "quote", "verification"], ev)
    al = csv_text(["decision", "entities", "papers", "reason", "evidence"],
                  [[a["op"], " ".join(a["ids"]), ",".join(a.get("sources", [])), q(a.get("reason") or a.get("why")),
                    "; ".join("%s:%s" % (x["source"], x["paragraph_id"]) for x in a.get("evidence", []))] for a in align])
    return nodes, edges, evid, al


def graphml(G):
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">']
    for k, f in (("type", "node"), ("name", "node"), ("sources", "node"), ("aliases", "node"), ("evidence", "node"),
                 ("relation", "edge"), ("conditions", "edge"), ("paper", "edge"), ("strength", "edge"), ("evidence", "edge")):
        out.append('<key id="%s_%s" for="%s" attr.name="%s" attr.type="string"/>' % (f[0], k, f, k))
    out.append('<graph id="G" edgedefault="directed">')
    for n in G["nodes"].values():
        ev = " || ".join("%s:%s %s" % (x["source"], x["paragraph_id"], x.get("quote", "")) for x in n["evidence"][:4])
        out.append('<node id="%s"><data key="n_type">%s</data><data key="n_name">%s</data><data key="n_sources">%s</data>'
                   '<data key="n_aliases">%s</data><data key="n_evidence">%s</data></node>'
                   % (xesc(n["id"]), xesc(n["type"]), xesc(n["name"]), xesc(",".join(n["sources"])), xesc("; ".join(n["aliases"])), xesc(ev)))
    for e in G["edges"]:
        ev = " || ".join("%s:%s %s" % (x["source"], x["paragraph_id"], x.get("quote", "")) for x in e["evidence"][:4])
        out.append('<edge id="%s" source="%s" target="%s"><data key="e_relation">%s</data><data key="e_conditions">%s</data>'
                   '<data key="e_paper">%s</data><data key="e_strength">%s</data><data key="e_evidence">%s</data></edge>'
                   % (xesc(e["id"]), xesc(e["src"]), xesc(e["dst"]), xesc(e["type"]), xesc(e.get("cond", "")), xesc(e["source"]),
                      xesc(e["strength"]), xesc(ev)))
    out.append("</graph></graphml>")
    return "\n".join(out)


def _lit(s):
    return '"' + (s or "").replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ") + '"'


def turtle(G, sources):
    L = ["@prefix kg: <urn:kg:> .", "@prefix rel: <urn:kg:rel:> .", "@prefix prov: <http://www.w3.org/ns/prov#> .",
         "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .", ""]
    def iri(i):
        return "kg:" + re.sub(r"[^A-Za-z0-9_\-]", "_", i)
    for s in sources:
        L.append("%s a kg:Paper ; rdfs:label %s ; kg:doi %s ." % (iri("paper_" + s["alias"]), _lit(s.get("title")), _lit(s.get("doi"))))
    for n in G["nodes"].values():
        L.append("%s a kg:%s ; rdfs:label %s%s ." % (iri(n["id"]), n["type"], _lit(n["name"]),
                 "".join(" ; prov:wasDerivedFrom %s" % iri("paper_" + s) for s in n["sources"])))
    for e in G["edges"]:
        st = iri("stmt_" + e["id"])
        predicate = "rel:" + re.sub(r"\W", "_", e["type"])
        L.append("%s rdf:subject %s ; rdf:predicate %s ; rdf:object %s ." %
                 (st, iri(e["src"]), predicate, iri(e["dst"])))
        for n, item in enumerate(e["evidence"], 1):
            ev = iri("ev_" + e["id"] + "_" + str(n))
            L.append("%s prov:wasDerivedFrom %s ." % (st, ev))
            L.append("%s a prov:Entity ; kg:sourceId %s ; kg:paragraph %s ; rdf:value %s ; kg:match %s ." %
                     (ev, _lit(item["source_id"]), _lit(item["paragraph_id"]), _lit(item.get("quote")),
                      _lit(item.get("match"))))
        L.append("%s rel:%s %s ." % (iri(e["src"]), re.sub(r"\W", "_", e["type"]), iri(e["dst"])))
        L.append("%s a rdf:Statement ; kg:subject %s ; kg:predicate %s ; kg:object %s ; kg:strength %s ; kg:conditions %s%s ."
                 % (st, iri(e["src"]), _lit(e["type"]), iri(e["dst"]), _lit(e["strength"]), _lit(e.get("cond")),
                    "".join(" ; kg:evidence %s" % _lit("%s:%s %s" % (x["source_id"], x["paragraph_id"], x.get("quote", ""))) for x in e["evidence"][:3])))
    L.insert(0, "@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .")
    return "\n".join(L) + "\n"


def cypher(G):
    L = ["// Load into Neo4j: cypher-shell < graph.cypher"]
    for n in G["nodes"].values():
        L.append("MERGE (n:%s {id:%s}) SET n.name=%s, n.sources=%s;" % (n["type"], json.dumps(n["id"]), json.dumps(n["name"], ensure_ascii=False),
                                                                     json.dumps(n["sources"])))
    for e in G["edges"]:
        L.append("MATCH (a {id:%s}),(b {id:%s}) MERGE (a)-[:%s {id:%s, paper:%s, strength:%s, conditions:%s}]->(b);" % (
            json.dumps(e["src"]), json.dumps(e["dst"]), re.sub(r"\W", "_", e["type"]).upper(), json.dumps(e["id"]),
            json.dumps(e["source"]), json.dumps(e["strength"]), json.dumps(e.get("cond", ""), ensure_ascii=False)))
    return "\n".join(L) + "\n"


def short(s, n=34):
    s = q(s)
    return s if len(s) <= n else s[:n - 1] + "\u2026"


def mermaid(G):
    L = ["flowchart LR"]
    for n in G["nodes"].values():
        if n["type"] in ("Researcher", "Organization"):
            continue
        L.append('  %s["%s<br/><small>%s · %s</small>"]' % (re.sub(r"\W", "_", n["id"]), short(n["name"]).replace('"', "'"), n["type"], "+".join(n["sources"])))
    for e in G["edges"]:
        if G["nodes"][e["src"]]["type"] in ("Researcher",) or G["nodes"][e["dst"]]["type"] in ("Researcher",):
            continue
        arrow = "-.->" if e["strength"] in ("inferred", "hedged", "alignment-decision", "cross-paper-comparison") else "-->"
        L.append('  %s %s|%s| %s' % (re.sub(r"\W", "_", e["src"]), arrow, e["type"], re.sub(r"\W", "_", e["dst"])))
    return "\n".join(L) + "\n"


def dot(G, title, include_people=False):
    L = ['digraph KG {', '  graph [rankdir=LR, fontsize=12, labelloc=t, label="%s", fontname="Noto Sans CJK SC"];' % title.replace('"', "'"),
         '  node [shape=box, style="rounded,filled", fontsize=10, fontname="Noto Sans CJK SC"];',
         '  edge [fontsize=8, fontname="Noto Sans CJK SC"];']
    groups = {}
    for n in G["nodes"].values():
        if not include_people and n["type"] in ("Researcher", "Organization"):
            continue
        key = "shared" if len(n["sources"]) > 1 else n["sources"][0]
        groups.setdefault(key, []).append(n)
    for key, ns in sorted(groups.items()):
        L.append('  subgraph "cluster_%s" { label="%s"; style=dashed; color="#999999";' % (key, "shared (merged across papers)" if key == "shared" else "paper " + key))
        for n in ns:
            L.append('    "%s" [label="%s\\n[%s] %s", fillcolor="%s"%s];' % (n["id"], short(n["name"], 40).replace('"', "'"), n["type"], n["id"],
                     TYPE_COLOR.get(n["type"], "#cfd8dc") + "66", ', penwidth=2.5' if n["merged"] else ""))
        L.append("  }")
    shown = {n["id"] for ns in groups.values() for n in ns}
    for e in G["edges"]:
        if e["src"] not in shown or e["dst"] not in shown:
            continue
        style = "dashed" if e["strength"] in ("inferred", "hedged", "alignment-decision", "cross-paper-comparison", "secondary-report") else "solid"
        L.append('  "%s" -> "%s" [label="%s", style=%s, color="%s"%s];' % (e["src"], e["dst"], e["type"], style, REL_STYLE.get(e["type"], "#455a64"),
                 ", dir=both" if e.get("symmetric") else ""))
    L.append("}")
    return "\n".join(L) + "\n"


def render(dot_text, outdir, stem, G, title):
    """Return dict of produced files and the method used."""
    os.makedirs(outdir, exist_ok=True)
    made, log = {}, []
    dotp = os.path.join(outdir, stem + ".dot")
    with open(dotp, "w", encoding="utf-8") as f:
        f.write(dot_text)
    if shutil.which("dot"):
        for fmt in ("svg", "png", "pdf"):
            p = os.path.join(outdir, "%s.%s" % (stem, fmt))
            try:
                r = subprocess.run(["dot", "-T" + fmt, "-Gdpi=110", dotp, "-o", p], capture_output=True, timeout=60)
                if r.returncode == 0 and os.path.getsize(p) > 200:
                    made[fmt] = p
                else:
                    log.append("dot -T%s failed: %s" % (fmt, r.stderr[:200]))
            except Exception as ex:
                log.append("dot -T%s error: %s" % (fmt, ex))
    if len(made) < 3:
        try:
            made.update(render_mpl(G, outdir, stem, title, skip=set(made)))
            log.append("matplotlib renderer used for %s" % ",".join(f for f in ("svg", "png", "pdf") if f in made))
        except Exception as ex:
            log.append("matplotlib render failed: %s" % ex)
    return made, log


def _layout(G):
    ns = [n for n in G["nodes"].values() if n["type"] not in ("Researcher", "Organization")]
    cols = {}
    for n in ns:
        key = 1 if len(n["sources"]) > 1 else (0 if n["sources"][0] == "S1" else 2)
        cols.setdefault(key, []).append(n)
    order = list(TYPE_COLOR)
    pos = {}
    for c, lst in cols.items():
        lst.sort(key=lambda n: (order.index(n["type"]) if n["type"] in order else 99, n["id"]))
        for i, n in enumerate(lst):
            pos[n["id"]] = (c, i, len(lst))
    return ns, pos


def render_mpl(G, outdir, stem, title, skip=()):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    for fam in ("Noto Sans CJK SC", "Noto Sans CJK JP", "WenQuanYi Zen Hei", "Source Han Sans SC", "SimHei", "Arial Unicode MS"):
        if any(fam == f.name for f in font_manager.fontManager.ttflist):
            plt.rcParams["font.family"] = fam
            break
    ns, pos = _layout(G)
    rows = max([p[2] for p in pos.values()] + [1])
    fig, ax = plt.subplots(figsize=(16, max(6, rows * 0.42)))
    xy = {}
    for nid, (c, i, k) in pos.items():
        xy[nid] = (c * 1.0, 1 - (i + 0.5) / max(k, 1))
    for e in G["edges"]:
        if e["src"] in xy and e["dst"] in xy:
            (x1, y1), (x2, y2) = xy[e["src"]], xy[e["dst"]]
            if x1 == x2:
                x1 += 0.02
            ax.annotate("", xy=(x2, y2), xytext=(x1, y1), arrowprops=dict(arrowstyle="->", color=REL_STYLE.get(e["type"], "#78909c"),
                        lw=0.7, alpha=0.6, linestyle="--" if e["strength"] in ("inferred", "hedged", "alignment-decision", "cross-paper-comparison") else "-",
                        connectionstyle="arc3,rad=0.15" if x1 == x2 or abs(x1 - x2) < 0.05 else "arc3,rad=0.05"))
            ax.text((x1 + x2) / 2, (y1 + y2) / 2, e["type"], fontsize=5, color="#455a64", alpha=0.8, ha="center")
    for n in ns:
        x, y = xy[n["id"]]
        ax.text(x, y, "%s\n[%s] %s" % (short(n["name"], 38), n["type"], n["id"]), fontsize=6.5, ha="center", va="center",
                bbox=dict(boxstyle="round,pad=0.3", fc=TYPE_COLOR.get(n["type"], "#cfd8dc"), alpha=0.35, lw=2 if n["merged"] else 0.5))
    for c, lab in ((0, "paper S1 only"), (1, "shared (merged across papers)"), (2, "paper S2 / others")):
        ax.text(c, 1.02, lab, ha="center", fontsize=10, weight="bold")
    ax.set_xlim(-0.45, 2.45)
    ax.set_ylim(-0.03, 1.05)
    ax.axis("off")
    ax.set_title(title, fontsize=12)
    made = {}
    for fmt in ("svg", "png", "pdf"):
        if fmt in skip:
            continue
        p = os.path.join(outdir, "%s.%s" % (stem, fmt))
        fig.savefig(p, dpi=150 if fmt == "png" else None, bbox_inches="tight")
        made[fmt] = p
    plt.close(fig)
    return made


HTML = """<!doctype html><html><head><meta charset="utf-8"><title>%(title)s</title>
<style>body{font-family:system-ui,'Noto Sans CJK SC',sans-serif;margin:0;display:flex;height:100vh}#l{width:38%%;overflow:auto;border-right:1px solid #ccc;padding:8px}
#r{flex:1;overflow:auto;padding:8px}input{width:95%%;padding:4px}li{cursor:pointer;margin:2px 0}.t{color:#666;font-size:12px}.q{background:#f5f5f5;padding:4px;margin:3px 0;font-size:13px}
.e{border-left:3px solid #1976d2;padding-left:6px;margin:6px 0}.w{color:#b71c1c}</style></head><body>
<div id="l"><h3>%(title)s</h3><p class="t">Example viewer generated by the skill from graph.json. Search names, aliases, quotes; click a node.</p>
<input id="s" placeholder="search..."><ul id="n"></ul></div><div id="r"><div id="d"></div><h4>Executed queries</h4><div id="qq"></div></div>
<script>const G=%(data)s;const Q=%(queries)s;
const byId={};G.nodes.forEach(n=>byId[n.id]=n);
function ev(a){return (a||[]).map(x=>'<div class="q"><b>'+x.source_id+' '+x.paragraph_id+'</b> ['+x.match+'] '+esc(x.quote||'')+'</div>').join('')}
function esc(s){return String(s).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]))}
function show(id){const n=byId[id];let h='<h3>'+esc(n.name)+' <span class="t">['+n.type+'] '+n.id+' · papers '+n.sources.join('+')+'</span></h3>';
if(n.aliases.length)h+='<p class="t">aliases: '+esc(n.aliases.join('; '))+'</p>';if(n.members.length>1)h+='<p class="t">merged members: '+n.members.join(', ')+'</p>';
h+=ev(n.evidence);G.edges.filter(e=>e.src==id||e.dst==id).forEach(e=>{h+='<div class="e"><b>'+esc(byId[e.src].name)+'</b> —'+e.type+'→ <b>'+esc(byId[e.dst].name)+'</b> <span class="t">'+e.source+' · '+e.strength+(e.cond?' · '+esc(e.cond):'')+(e.reason?' · reason: '+esc(e.reason):'')+'</span>'+ev(e.evidence)+'</div>'});
document.getElementById('d').innerHTML=h}
function list(f){const u=document.getElementById('n');u.innerHTML='';G.nodes.filter(n=>!f||JSON.stringify([n.name,n.aliases,n.evidence.map(x=>x.quote)]).toLowerCase().includes(f)).forEach(n=>{const li=document.createElement('li');li.innerHTML=esc(n.name)+' <span class="t">'+n.type+' '+n.sources.join('+')+'</span>';li.onclick=()=>show(n.id);u.appendChild(li)})}
document.getElementById('s').oninput=e=>list(e.target.value.toLowerCase());list('');
document.getElementById('qq').innerHTML=Q.map(q=>'<div class="e"><b>'+q.id+' '+esc(q.question)+'</b> <span class="t">'+esc(q.expr)+' → '+q.status+'</span><br>'+q.edges.map(e=>esc(e.src_name)+' —'+e.type+'→ '+esc(e.dst_name)+' <span class="t">('+e.source+')</span>').join('<br>')+(q.nodes.length&&!q.edges.length?q.nodes.map(n=>esc(n.name)).join(', '):'')+(q.note?'<br><span class="t">'+esc(q.note)+'</span>':'')+'</div>').join('');
</script></body></html>"""


def html_viewer(G, queries, title):
    data = {"nodes": list(G["nodes"].values()), "edges": G["edges"]}
    js = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    qs = json.dumps(queries, ensure_ascii=False).replace("</", "<\\/")
    return HTML % {"title": html.escape(title), "data": js, "queries": qs}
