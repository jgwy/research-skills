"""pf_layout: figure spec (JSON) -> layered, editable SVG. Standard library only.

Layout model: compartments are horizontal bands stacked top -> bottom in spec order (extracellular, membrane,
cytoplasm, nucleus, ...). Entities sit in their compartment band; x follows the upstream -> downstream rank
computed from the edges (feedback edges are detected and excluded from ranking). Membrane entities straddle the
membrane line. Every primitive is a plain SVG element (rect/ellipse/polygon/line/path/text, no markers, no
transforms, no gradients) so pf_export.py can re-read an edited SVG and re-export it without a third-party renderer.
"""
import html
import math

VERSION = "pathfig 1.0.1"
FONT = "Arial, Helvetica, 'Liberation Sans', 'DejaVu Sans', sans-serif"

# Interaction vocabulary: type -> drawing semantics. head: arrow | tbar | circle | open | none | dots
EDGE_STYLES = {
    "activation":        {"head": "arrow", "dash": "",    "badge": "",    "desc": "activation / stimulation"},
    "inhibition":        {"head": "tbar",  "dash": "",    "badge": "",    "desc": "inhibition / repression"},
    "binding":           {"head": "dots",  "dash": "",    "badge": "",    "desc": "binding / complex formation (no direction)"},
    "phosphorylation":   {"head": "arrow", "dash": "",    "badge": "+P",  "desc": "phosphorylation", "color": "#00786f"},
    "dephosphorylation": {"head": "open",  "dash": "",    "badge": "-P",  "desc": "dephosphorylation (removal, purple)", "color": "#5e3c99"},
    "ubiquitination":    {"head": "arrow", "dash": "",    "badge": "Ub",  "desc": "ubiquitination", "color": "#00786f"},
    "acetylation":       {"head": "arrow", "dash": "",    "badge": "Ac",  "desc": "acetylation", "color": "#00786f"},
    "methylation":       {"head": "arrow", "dash": "",    "badge": "Me",  "desc": "methylation", "color": "#00786f"},
    "hydroxylation":     {"head": "arrow", "dash": "",    "badge": "OH",  "desc": "hydroxylation", "color": "#00786f"},
    "glycosylation":     {"head": "arrow", "dash": "",    "badge": "Gly", "desc": "glycosylation", "color": "#00786f"},
    "palmitoylation":    {"head": "arrow", "dash": "",    "badge": "Palm", "desc": "palmitoylation / lipidation", "color": "#00786f"},
    "deubiquitination":  {"head": "open",  "dash": "",    "badge": "-Ub", "desc": "deubiquitination (removal, purple)", "color": "#5e3c99"},
    "sumoylation":       {"head": "arrow", "dash": "",    "badge": "SU",  "desc": "SUMOylation", "color": "#00786f"},
    "cleavage":          {"head": "arrow", "dash": "",    "badge": "cut", "desc": "proteolytic cleavage", "color": "#8c2d04"},
    "degradation":       {"head": "dbar",  "dash": "",    "badge": "deg", "desc": "degradation of the target", "color": "#8c2d04"},
    "translocation":     {"head": "open",  "dash": "8,5", "badge": "",    "desc": "translocation / transport"},
    "secretion":         {"head": "open",  "dash": "8,5", "badge": "",    "desc": "secretion / release"},
    "transcription":     {"head": "open",  "dash": "",    "badge": "tx",  "desc": "transcriptional activation"},
    "repression":        {"head": "tbar",  "dash": "",    "badge": "tx",  "desc": "transcriptional repression"},
    "translation":       {"head": "open",  "dash": "",    "badge": "tl",  "desc": "translation"},
    "catalysis":         {"head": "circle", "dash": "",   "badge": "",    "desc": "catalysis"},
    "conversion":        {"head": "arrow", "dash": "2,4", "badge": "",    "desc": "conversion / production"},
    "recruitment":       {"head": "arrow", "dash": "",    "badge": "rec", "desc": "recruitment"},
    "association":       {"head": "none",  "dash": "3,3", "badge": "",    "desc": "association, type unspecified"},
    "unknown":           {"head": "arrow", "dash": "3,3", "badge": "?",   "desc": "effect stated, mechanism/sign unknown"},
}
EDGE_ALIASES = {"activate": "activation", "activates": "activation", "stimulation": "activation", "promotes": "activation",
                "induction": "activation", "positive": "activation", "inhibit": "inhibition", "inhibits": "inhibition",
                "suppression": "inhibition", "negative": "inhibition", "binds": "binding", "complex": "binding",
                "interaction": "binding", "phospho": "phosphorylation", "ub": "ubiquitination", "transport": "translocation",
                "transloc": "translocation", "expression": "transcription", "transcriptional_activation": "transcription",
                "transcriptional_repression": "repression", "produces": "conversion", "catalyzes": "catalysis",
                "recruits": "recruitment", "hydroxylates": "hydroxylation", "deubiquitinates": "deubiquitination",
                "export": "translocation", "import": "translocation", "dimerization": "binding", "heterodimerization": "binding",
                "sequestration": "inhibition", "cleaves": "cleavage", "degrades": "degradation"}

NODE_TYPES = {
    "protein": "protein", "enzyme": "protein", "kinase": "protein", "tf": "protein", "transcription_factor": "protein",
    "adaptor": "protein", "receptor": "receptor", "channel": "receptor", "transporter": "receptor",
    "ligand": "ligand", "cytokine": "ligand", "hormone": "ligand", "gene": "gene", "dna": "gene", "promoter": "gene",
    "rna": "rna", "mrna": "rna", "mirna": "rna", "lncrna": "rna", "complex": "complex", "family": "family",
    "small_molecule": "small_molecule", "metabolite": "small_molecule", "ion": "small_molecule", "lipid": "small_molecule",
    "second_messenger": "small_molecule", "drug": "drug", "inhibitor": "drug", "compound": "drug",
    "process": "process", "phenotype": "process", "outcome": "process", "cell": "cell", "cell_type": "cell",
    "pathogen": "cell", "organelle": "process", "other": "protein",
}
NODE_DESC = {"protein": "protein", "receptor": "membrane receptor / channel", "ligand": "ligand (extracellular)",
             "gene": "gene / DNA (italic)", "rna": "RNA (italic)", "complex": "protein complex",
             "family": "family / paralog group", "small_molecule": "small molecule / ion", "drug": "drug / inhibitor",
             "process": "process / phenotype", "cell": "cell type"}
TYPE_FILL = {"protein": "#dbe9f6", "receptor": "#cfe8d5", "ligand": "#fde7c8", "gene": "#ffffff", "rna": "#f3e6f7",
             "complex": "#e6e1f4", "family": "#dbe9f6", "small_molecule": "#fff6bf", "drug": "#f8d7d7",
             "process": "#eeeeee", "cell": "#e3f1f1"}
COMPARTMENT_STYLE = {
    "extracellular": ("#f7fbff", "#9ecae1", ""), "membrane": ("#fff4e6", "#e6a157", ""),
    "cytoplasm": ("#fbfbf8", "#bdbdbd", ""), "cytosol": ("#fbfbf8", "#bdbdbd", ""),
    "nucleus": ("#f3eefa", "#8c6bb1", "double"), "mitochondrion": ("#fdf0ee", "#d6604d", ""),
    "er": ("#eef7ee", "#74c476", ""), "endosome": ("#f0f0ff", "#8080c0", ""), "lysosome": ("#fff0f5", "#c06090", ""),
    "golgi": ("#f5f5e8", "#a0a050", ""),
}
DIVERGING = ["#2166ac", "#67a9cf", "#d1e5f0", "#f7f7f7", "#fddbc7", "#ef8a62", "#b2182b"]  # RdBu, colour-blind safer
SEQUENTIAL = ["#f7fcf5", "#c7e9c0", "#74c476", "#31a354", "#006d2c"]


def esc(s):
    return html.escape(str(s), quote=True)


def edge_color(st):
    """Stroke colour of an interaction type: its own colour, red for bar heads, else dark grey."""
    return st.get("color") or ("#b2182b" if st["head"] in ("tbar", "dbar") else "#333333")


def wrap_text(s, size, maxw, max_lines=3):
    """Greedy word wrap by estimated width."""
    words, lines, cur = str(s).split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if cur and text_w(t, size) > maxw:
            lines.append(cur)
            cur = w
        else:
            cur = t
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines - 1] + [" ".join(lines[max_lines - 1:])]
    return lines or [""]


def norm_edge_type(t):
    t = (t or "unknown").strip().lower().replace("-", "_").replace(" ", "_")
    return t if t in EDGE_STYLES else EDGE_ALIASES.get(t, t if t in EDGE_STYLES else "unknown")


def norm_node_type(t):
    t = (t or "protein").strip().lower().replace("-", "_").replace(" ", "_")
    return NODE_TYPES.get(t, "protein")


def text_w(s, size):
    """Approximate rendered width of a sans-serif string (px)."""
    w = 0.0
    for ch in str(s):
        if ch in "il.,:;|!'()[]/ ":
            w += 0.30
        elif ch in "mwMW@%":
            w += 0.85
        elif ch.isupper() or ch.isdigit():
            w += 0.64
        elif ord(ch) > 0x2e80:
            w += 1.0
        else:
            w += 0.52
    return w * size


def lerp_hex(a, b, t):
    a = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(int(round(x + (y - x) * t)) for x, y in zip(a, b))


class Scale:
    """Value -> colour scale with discrete legend swatches (no gradients, so any renderer reproduces it)."""

    def __init__(self, enc):
        self.enc = enc or {}
        self.kind = self.enc.get("scale", "diverging")
        dom = self.enc.get("domain") or [-2, 0, 2]
        self.dom = [float(x) for x in dom]
        if self.kind == "diverging" and len(self.dom) == 2:
            self.dom = [self.dom[0], (self.dom[0] + self.dom[1]) / 2, self.dom[1]]
        self.pal = self.enc.get("palette") or (DIVERGING if self.kind == "diverging" else SEQUENTIAL)

    def color(self, v):
        if v is None:
            return None
        v = float(v)
        lo, hi = self.dom[0], self.dom[-1]
        t = 0.0 if hi == lo else (min(max(v, lo), hi) - lo) / (hi - lo)
        if self.kind == "diverging" and len(self.dom) == 3:
            mid = self.dom[1]
            t = 0.5 * (min(max(v, lo), mid) - lo) / ((mid - lo) or 1) if v <= mid else \
                0.5 + 0.5 * (min(v, hi) - mid) / ((hi - mid) or 1)
        pos = t * (len(self.pal) - 1)
        i = min(int(pos), len(self.pal) - 2)
        return lerp_hex(self.pal[i], self.pal[i + 1], pos - i)

    def ticks(self, n=None):
        lo, hi = self.dom[0], self.dom[-1]
        if self.kind == "diverging" and len(self.dom) == 3 and not n:
            mid = self.dom[1]
            return [lo + (mid - lo) * k / 3.0 for k in range(3)] + [mid + (hi - mid) * k / 3.0 for k in range(4)]
        n = n or len(self.pal)
        return [lo + (hi - lo) * k / (n - 1) for k in range(n)]


class SVG:
    def __init__(self, w, h):
        self.w, self.h = w, h
        self.layers = []  # (id, label, [elements])
        self.cur = None

    def layer(self, lid, label):
        self.cur = []
        self.layers.append((lid, label, self.cur))

    def add(self, s):
        self.cur.append(s)

    def rect(self, x, y, w, h, fill="none", stroke="#000", sw=1, rx=0, dash="", eid="", extra=""):
        self.add('<rect%s x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="%.1f" fill="%s" stroke="%s" stroke-width="%.2f"%s%s/>' % (
            ' id="%s"' % esc(eid) if eid else "", x, y, w, h, rx, fill, stroke, sw,
            ' stroke-dasharray="%s"' % dash if dash else "", extra))

    def ellipse(self, cx, cy, rx, ry, fill="none", stroke="#000", sw=1, eid=""):
        self.add('<ellipse%s cx="%.1f" cy="%.1f" rx="%.1f" ry="%.1f" fill="%s" stroke="%s" stroke-width="%.2f"/>' % (
            ' id="%s"' % esc(eid) if eid else "", cx, cy, rx, ry, fill, stroke, sw))

    def poly(self, pts, fill="none", stroke="#000", sw=1, closed=True, dash=""):
        tag = "polygon" if closed else "polyline"
        self.add('<%s points="%s" fill="%s" stroke="%s" stroke-width="%.2f"%s/>' % (
            tag, " ".join("%.1f,%.1f" % p for p in pts), fill, stroke, sw,
            ' stroke-dasharray="%s"' % dash if dash else ""))

    def line(self, x1, y1, x2, y2, stroke="#000", sw=1, dash=""):
        self.add('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="%s" stroke-width="%.2f"%s/>' % (
            x1, y1, x2, y2, stroke, sw, ' stroke-dasharray="%s"' % dash if dash else ""))

    def path(self, d, stroke="#000", sw=1, dash="", fill="none"):
        self.add('<path d="%s" fill="%s" stroke="%s" stroke-width="%.2f"%s/>' % (
            d, fill, stroke, sw, ' stroke-dasharray="%s"' % dash if dash else ""))

    def text(self, x, y, s, size=12, anchor="middle", italic=False, bold=False, fill="#111", eid=""):
        self.add('<text%s x="%.1f" y="%.1f" font-family="%s" font-size="%.1f" text-anchor="%s"%s%s fill="%s">%s</text>' % (
            ' id="%s"' % esc(eid) if eid else "", x, y, esc(FONT), size, anchor,
            ' font-style="italic"' if italic else "", ' font-weight="bold"' if bold else "", fill, esc(s)))

    def open_group(self, gid, attrs=""):
        self.add('<g id="%s"%s>' % (esc(gid), attrs))

    def close_group(self):
        self.add("</g>")

    def tostring(self, meta="", width_mm=None):
        if width_mm:
            size = 'width="%.1fmm" height="%.1fmm"' % (float(width_mm), float(width_mm) * self.h / self.w)
        else:
            size = 'width="%d" height="%d"' % (self.w, self.h)
        out = ['<?xml version="1.0" encoding="UTF-8"?>',
               '<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
               '%s viewBox="0 0 %d %d" version="1.1">' % (size, self.w, self.h)]
        if meta:
            out.append("<metadata>%s</metadata>" % esc(meta))
        out.append('<rect id="background" x="0" y="0" width="%d" height="%d" fill="#ffffff" stroke="none"/>' % (self.w, self.h))
        for lid, label, els in self.layers:
            out.append('<g id="%s" inkscape:groupmode="layer" inkscape:label="%s">' % (esc(lid), esc(label)))
            out.extend("  " + e for e in els)
            out.append("</g>")
        out.append("</svg>")
        return "\n".join(out) + "\n"


# ----------------------------------------------------------------------------- layout

def rank_nodes(ents, edges):
    """Longest-path rank on the DAG left after removing feedback (back) edges found by DFS. Returns rank, back-edge ids."""
    ids = [e["id"] for e in ents]
    succ = {i: [] for i in ids}
    for e in edges:
        if e["from"] in succ and e["to"] in succ and e["from"] != e["to"] and not e.get("_undirected"):
            succ[e["from"]].append((e["to"], e["id"]))
    back, state = set(), {}

    def dfs(u):
        state[u] = 1
        for v, eid in succ[u]:
            if state.get(v) == 1:
                back.add(eid)
            elif not state.get(v):
                dfs(v)
        state[u] = 2

    flagged = {e["id"] for e in edges if e.get("feedback")}
    for u in ids:
        succ[u] = [(v, eid) for v, eid in succ[u] if eid not in flagged]
    indeg = {i: 0 for i in ids}
    for u in ids:
        for v, _ in succ[u]:
            indeg[v] += 1
    for u in sorted(ids, key=lambda i: (indeg[i], ids.index(i))):
        if not state.get(u):
            dfs(u)
    back |= flagged
    rank = {i: 0 for i in ids}
    weak = [(e["from"], e["to"]) for e in edges if e.get("_undirected") and e["from"] in rank and e["to"] in rank]
    for _ in range(len(ids) + 1):
        changed = False
        for u in ids:
            for v, eid in succ[u]:
                if eid not in back and rank[v] < rank[u] + 1:
                    rank[v] = rank[u] + 1
                    changed = True
        for u, v in weak:  # binding partners: partner listed second sits at least level with the first
            if rank[v] < rank[u]:
                rank[v] = rank[u]
                changed = True
        if not changed:
            break
    # pure regulators (drugs, phosphatases, inhibitors: no incoming edge) sit one level above their first target
    has_in = {e["to"] for e in edges if e["id"] not in back and not e.get("_undirected")} | \
             {e["to"] for e in edges if e.get("_undirected")}
    for u in ids:
        outs = [v for v, eid in succ[u] if eid not in back]
        if u not in has_in and outs:
            rank[u] = max(rank[u], min(rank[v] for v in outs) - 1)
    # undirected (binding) partners: put them side by side at the same rank when unconstrained
    return rank, back


def seg_rect_hit(p, q, r, pad=4):
    """Does segment p-q pass through rectangle r=(x,y,w,h) (shrunk by pad)?"""
    x0, y0, x1, y1 = r[0] + pad, r[1] + pad, r[0] + r[2] - pad, r[1] + r[3] - pad
    for k in range(1, 20):
        t = k / 20.0
        x, y = p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t
        if x0 < x < x1 and y0 < y < y1:
            return True
    return False


def clip_to_box(cx, cy, tx, ty, box, gap=3):
    """Point where the ray from the box centre toward (tx,ty) leaves the box (+gap)."""
    x, y, w, h = box
    dx, dy = tx - cx, ty - cy
    if dx == 0 and dy == 0:
        return cx, cy
    sx = (w / 2 + gap) / abs(dx) if dx else 1e9
    sy = (h / 2 + gap) / abs(dy) if dy else 1e9
    s = min(sx, sy)
    return cx + dx * s, cy + dy * s


def place_horizontal(spec, ents, comps, is_mem, rank):
    """Rank -> global column (left to right); compartments are horizontal bands."""
    ncol = max(rank.values()) + 1 if rank else 1
    colw = [0.0] * ncol
    for e in ents:
        colw[rank[e["id"]]] = max(colw[rank[e["id"]]], e["_w"])
    gapx = float(spec.get("style", {}).get("col_gap", 60))
    colx, x = [], 150.0
    for c in range(ncol):
        colx.append(x + colw[c] / 2)
        x += colw[c] + gapx
    diagram_w = x - gapx + 30
    slots = {}
    for e in sorted(ents, key=lambda z: (rank[z["id"]], ents.index(z))):
        key = (e["compartment"], rank[e["id"]])
        e["_row"] = int(e["row"]) if "row" in e else slots.get(key, 0)
        slots[key] = max(slots.get(key, 0), e["_row"] + 1)
    band_y, y = {}, float(spec.get("_top", 70.0))
    for c in comps:
        cid = c["id"]
        members = [e for e in ents if e["compartment"] == cid]
        nrow = max([e["_row"] + 1 for e in members] or [1])
        rowh = max([e["_h"] for e in members] or [40]) + 34
        hgt = (max(rowh, 96) + (nrow - 1) * rowh) if is_mem[cid] else 40 + nrow * rowh
        band_y[cid] = (y, hgt, rowh)
        y += hgt + (10 if not is_mem[cid] else 4)
    for e in ents:
        by, bh, rowh = band_y[e["compartment"]]
        if is_mem[e["compartment"]]:
            cy = by + max(rowh, 96) / 2 + e["_row"] * rowh
        else:
            cy = by + 34 + rowh / 2 + e["_row"] * rowh - 6
        e["_c"] = (colx[rank[e["id"]]], cy)
    spec["_band_y"] = band_y
    return diagram_w, y, ncol


def place_vertical(spec, ents, edges, comps, is_mem, rank):
    """Signal flows top -> bottom: compartments are bands in spec order; inside a band, each distinct rank is a row,
    nodes of a row sit side by side, ordered by the mean x of their upstream partners (barycentre) to cut crossings."""
    gapx = float(spec.get("style", {}).get("col_gap", 44))
    rows_by_band = {}
    for c in comps:
        members = [e for e in ents if e["compartment"] == c["id"]]
        if is_mem[c["id"]]:
            levels = {0: members}
        else:
            ranks = sorted({int(e["row"]) if "row" in e else rank[e["id"]] for e in members})
            ri = {r: i for i, r in enumerate(ranks)}
            levels = {}
            for e in members:
                levels.setdefault(ri[int(e["row"]) if "row" in e else rank[e["id"]]], []).append(e)
            mpr = int(spec.get("style", {}).get("max_per_row", 5))
            wrapped, li = {}, 0
            for k_ in sorted(levels):
                row = levels[k_]
                for c0 in range(0, len(row), mpr):
                    wrapped[li] = row[c0:c0 + mpr]
                    li += 1
            levels = wrapped
        rows_by_band[c["id"]] = levels
    rowwidth = lambda row: sum(e["_w"] for e in row) + gapx * (len(row) - 1)  # noqa: E731
    inner_w = max([rowwidth(r) for lv in rows_by_band.values() for r in lv.values()] + [420])
    left = 150.0
    diagram_w = left + inner_w + 60
    cxm = left + inner_w / 2
    pred = {}
    for ed in edges:
        pred.setdefault(ed["to"], []).append(ed["from"])
        if ed.get("_undirected"):
            pred.setdefault(ed["from"], []).append(ed["to"])
    xpos = {}
    band_y, y = {}, float(spec.get("_top", 70.0))
    for c in comps:
        cid = c["id"]
        levels = rows_by_band[cid]
        nrow = len(levels) or 1
        rowh = max([e["_h"] for lv in levels.values() for e in lv] or [40]) + 36
        hgt = max(rowh, 100) if is_mem[cid] else 30 + nrow * rowh
        band_y[cid] = (y, hgt, rowh)
        for li in sorted(levels):
            row = levels[li]
            def bary(e):
                if "col" in e:
                    return float(e["col"]) * 1e4
                ps = [xpos[p] for p in pred.get(e["id"], []) if p in xpos]
                return sum(ps) / len(ps) if ps else cxm + ents.index(e) * 0.01
            row.sort(key=bary)
            if len(row) >= 3 and not any("col" in e for e in row):  # hub (most edges) goes to the middle of its row
                deg = {e["id"]: sum(1 for ed in edges if e["id"] in (ed["from"], ed["to"])) for e in row}
                hub = max(row, key=lambda e: deg[e["id"]])
                if deg[hub["id"]] >= 4:
                    row.remove(hub)
                    row.insert(len(row) // 2 + (len(row) % 2), hub)
            want = [bary(e) if "col" not in e else None for e in row]
            tot = rowwidth(row)
            x = cxm - tot / 2
            # shift the row toward its upstream partners when that stays inside the band
            known = [w for w, e in zip(want, row) if w is not None and pred.get(e["id"])]
            if known:
                shift = sum(known) / len(known) - cxm
                x = min(max(x + shift, left), left + inner_w - tot)
            for e in row:
                cy = y + hgt / 2 if is_mem[cid] else y + 28 + rowh / 2 + li * rowh
                e["_c"] = (x + e["_w"] / 2, cy)
                xpos[e["id"]] = x + e["_w"] / 2
                x += e["_w"] + gapx
        y += hgt + (12 if not is_mem[cid] else 6)
    spec["_band_y"] = band_y
    return diagram_w, y, max(len(lv) for lvs in rows_by_band.values() for lv in lvs.values()) if ents else 1


def assign_ports(edges, byid, back):
    """Spread the edge ends that meet one side of a node across that side (ordered by the other end's position), so
    converging arrows do not share one point. Returns {(edge id, 'from'|'to'|'to4'): (x, y)}."""
    sides = {}
    for e in edges:
        a, b = byid.get(e["from"]), byid.get(e["to"])
        if not a or not b or a is b or e["id"] in back:
            continue
        for end, n, o in (("from", a, b), ("to", b, a)):
            (cx, cy), (ox, oy) = n["_c"], o["_c"]
            w, h = n["_w"], n["_h"]
            dx, dy = ox - cx, oy - cy
            if abs(dy) * w >= abs(dx) * h:
                side = "bottom" if dy > 0 else "top"
                key = ox
            else:
                side = "right" if dx > 0 else "left"
                key = oy
            sides.setdefault((n["id"], side), []).append((key, e["id"], end))
    out = {}
    for (nid, side), lst in sides.items():
        n = byid[nid]
        x, y, w, h = n["_box"]
        lst.sort()
        k = len(lst)
        for i, (_, eid, end) in enumerate(lst):
            f = (i + 1) / (k + 1.0) - 0.5
            for gap, tag in ((3, end), (4, end + "4")):
                if side in ("top", "bottom"):
                    px = x + w / 2 + f * w * 0.8
                    py = y - gap if side == "top" else y + h + gap
                else:
                    py = y + h / 2 + f * h * 0.7
                    px = x - gap if side == "left" else x + w + gap
                out[(eid, tag)] = (px, py)
    for (eid, tag) in list(out):
        if tag == "to":
            out[(eid, "to")] = out[(eid, "to4")]
    return out


def build_svg(spec):
    """Return (svg_text, layout_report). With export.width_mm, picks legend placement and label size so entity
    labels reach >= 7 pt at the print width (unless style.font_size / style.legend are fixed by the spec)."""
    st = spec.get("style") or {}
    wmm = (spec.get("export") or {}).get("width_mm")
    fs = float(st.get("font_size", 13))
    legend = st.get("legend", "auto")
    if not wmm:
        return _build_svg(spec, fs, legend if legend != "auto" else "right")
    per_pos = {}
    for pos in ([legend] if legend != "auto" else ["right", "below"]):
        f, best = fs, None
        for _ in range(4):
            out = _build_svg(spec, f, pos)
            pt = out[1].get("label_font_pt_at_print", 99)
            if best is None or pt > best[1].get("label_font_pt_at_print", 0):
                best = out
            if pt >= 7 or f >= 24:
                break
            f = min(24.0, f * 7.2 / pt)
        per_pos[pos] = best
    # prefer the compact side legend when it keeps labels >= 6.3 pt; otherwise the larger labels
    r = per_pos.get("right")
    if r is not None and (len(per_pos) == 1 or r[1].get("label_font_pt_at_print", 0) >= 6.3):
        return r
    return max(per_pos.values(), key=lambda o: o[1].get("label_font_pt_at_print", 0))


def _build_svg(spec, fs, legend_pos):
    spec["_top"] = (76.0 if spec.get("subtitle") else 70.0) * max(1.0, fs / 13.0)
    ents = spec.get("entities", [])
    edges = spec.get("edges", [])
    for e in ents:
        e["_type"] = norm_node_type(e.get("type"))
    for i, e in enumerate(edges):
        e.setdefault("id", "e%d" % (i + 1))
        e["_type"] = norm_edge_type(e.get("type"))
        e["_undirected"] = e["_type"] in ("binding", "association")
    _types = {x["id"]: x["_type"] for x in ents}
    for e in edges:  # a component binding INTO a complex ranks above it (complex forms downstream of its parts)
        if e["_type"] == "binding" and _types.get(e["to"]) == "complex" and _types.get(e["from"]) != "complex":
            e["_undirected"] = False
    comps = list(spec.get("compartments") or [])
    known = {c["id"] for c in comps}
    for e in ents:
        c = e.get("compartment") or "cytoplasm"
        e["compartment"] = c
        if c not in known:
            comps.append({"id": c, "label": c.replace("_", " ").capitalize()})
            known.add(c)
    if not comps:
        comps = [{"id": "cytoplasm", "label": "Cytoplasm"}]
    is_mem = {c["id"]: (c.get("kind") == "membrane" or "membrane" in c["id"].lower()) for c in comps}

    rank, back = rank_nodes(ents, edges)
    if spec.get("style", {}).get("flow") == "horizontal":
        for e in ents:
            if "col" in e:
                rank[e["id"]] = int(e["col"])
    # node sizes
    for e in ents:
        lines = str(e.get("label", e["id"])).split("\n")
        tw = max(text_w(l, fs) for l in lines)
        t = e["_type"]
        w = max(64, tw + 22)
        h = 20 + fs * 1.25 * len(lines)
        if t == "receptor":
            h = max(h, 74); w = max(w, 58)
        if t in ("ligand", "small_molecule"):
            w, h = w + 10, h + 2
        if t == "complex":
            w += 10
        if e.get("states"):
            h += 6
        e["_w"], e["_h"], e["_lines"] = w, h, lines
    flow = spec.get("style", {}).get("flow", "vertical")
    if flow == "horizontal":
        diagram_w, diagram_h, ncol = place_horizontal(spec, ents, comps, is_mem, rank)
    else:
        diagram_w, diagram_h, ncol = place_vertical(spec, ents, edges, comps, is_mem, rank)
    band_y = spec["_band_y"]
    for e in ents:
        cx, cy = e["_c"]
        cx += float(e.get("dx", 0))
        cy += float(e.get("dy", 0))
        e["_c"] = (cx, cy)
        e["_box"] = (cx - e["_w"] / 2, cy - e["_h"] / 2, e["_w"], e["_h"])
    top_title = 70.0

    # data encoding
    enc = spec.get("data_encoding") or {}
    nf = enc.get("node_fill")
    scale = Scale(nf) if nf else None
    ew = enc.get("edge_width")

    g = max(1.0, fs / 13.0)  # legend/caption scale follows the label size
    legend_w = 330.0 * g
    panels = spec.get("panels") or []
    panel_w = 360.0 * max(1.0, fs / 13.0) if panels else 0.0
    below = legend_pos == "below"
    n_et = len({e["_type"] for e in edges}) + 2
    n_nt = len({e["_type"] for e in ents})
    if below:
        col1 = (50 + 22 * n_et) * g
        col2 = (50 + 22 * n_nt + (150 if scale else 0) + (60 if ew else 0)) * g
        legend_h_below = max(col1, col2) + 30
        diagram_w = max(diagram_w, 2 * legend_w + 40)
        W = int(diagram_w + 40)
        H = int(diagram_h + legend_h_below + 80 + len(panels) * (240 * g + 20))
    else:
        W = int(diagram_w + legend_w + 40)
        legend_h_est = (60 + 22 * (n_et + n_nt) + (180 if scale else 0) + 60) * g
        H = int(max(diagram_h + 70, top_title + legend_h_est + len(panels) * (240 * g + 20) + 40))
    W = int(max(W, text_w(spec.get("title", ""), 20 * g) + 60, text_w(spec.get("subtitle", ""), 12 * g) + 50,
                text_w(spec.get("footnote", ""), 10 * g) + 50))
    svg = SVG(W, H)
    rep = {"canvas_px": [W, H], "columns": ncol, "legend": legend_pos, "label_font_px": fs, "feedback_edges": sorted(back), "warnings": []}

    # title
    svg.layer("layer-title", "Title and caption")
    svg.text(20, 34 * g, spec.get("title", "Mechanism diagram"), size=20 * g, anchor="start", bold=True, eid="title")
    if spec.get("subtitle"):
        svg.text(20, 58 * g, spec["subtitle"], size=12 * g, anchor="start", fill="#444", eid="subtitle")
    foot = spec.get("footnote") or ("Generated with %s from %s; each element is traceable in content_map." % (
        VERSION, spec.get("source_label", "the case sources")))
    svg.text(20, H - 14, foot, size=10 * g, anchor="start", fill="#555", eid="footnote")

    # compartments
    svg.layer("layer-compartments", "Compartments")
    for c in comps:
        cid = c["id"]
        by, bh, _ = band_y[cid]
        fill, stroke, kind = COMPARTMENT_STYLE.get(cid.lower(), ("#fafafa", "#bbbbbb", ""))
        fill, stroke = c.get("fill", fill), c.get("stroke", stroke)
        lab = c.get("label") or cid.replace("_", " ").capitalize()
        svg.open_group("comp-" + cid, ' data-compartment="%s"' % esc(cid))
        if is_mem[cid]:
            mid = by + bh / 2
            svg.rect(20, mid - 9, diagram_w - 20, 18, fill=fill, stroke="none")
            svg.line(20, mid - 9, diagram_w, mid - 9, stroke=stroke, sw=2.2)
            svg.line(20, mid + 9, diagram_w, mid + 9, stroke=stroke, sw=2.2)
            svg.text(26, mid - 14, lab, size=g * 11, anchor="start", italic=True, fill="#8a5a1c")
        elif kind == "double" or c.get("kind") == "nucleus":
            svg.rect(30, by, diagram_w - 40, bh, fill=fill, stroke=stroke, sw=1.6, rx=26)
            svg.rect(35, by + 5, diagram_w - 50, bh - 10, fill="none", stroke=stroke, sw=1.0, rx=22)
            svg.text(48, by + 10 + 13 * g, lab, size=g * 12, anchor="start", italic=True, fill=stroke)
        else:
            svg.rect(20, by, diagram_w - 20, bh, fill=fill, stroke=stroke, sw=1.0, rx=8, dash="6,4")
            svg.text(28, by + 6 + 13 * g, lab, size=g * 12, anchor="start", italic=True, fill="#555")
        svg.close_group()

    # edges
    svg.layer("layer-interactions", "Interactions")
    byid = {e["id"]: e for e in ents}
    boxes = [(e["id"], e["_box"]) for e in ents]
    widths = {}
    if ew:
        vals = [float(e[ew.get("field", "weight")]) for e in edges if e.get(ew.get("field", "weight")) is not None]
        lo, hi = (min(vals), max(vals)) if vals else (0, 1)
        dom = ew.get("domain") or [lo, hi]
        rng = ew.get("range") or [1.2, 5.0]
        for e in edges:
            v = e.get(ew.get("field", "weight"))
            if v is not None:
                t = 0 if dom[1] == dom[0] else (min(max(float(v), dom[0]), dom[1]) - dom[0]) / (dom[1] - dom[0])
                widths[e["id"]] = rng[0] + t * (rng[1] - rng[0])
    pair_count = {}
    placed_labels = []
    ports = assign_ports(edges, byid, back)
    for e in edges:
        a, b = byid.get(e["from"]), byid.get(e["to"])
        if not a or not b:
            rep["warnings"].append("edge %s skipped: unknown endpoint" % e["id"])
            continue
        st = EDGE_STYLES[e["_type"]]
        dash = st["dash"]
        if (e.get("evidence") or "").lower() in ("hypothesis", "hypothesised", "proposed", "predicted", "uncertain", "indirect", "inferred"):
            dash = "4,4" if not dash else dash
        sw = widths.get(e["id"], 1.8)
        col = e.get("color") or edge_color(st)
        key = tuple(sorted((a["id"], b["id"])))
        k = pair_count.get(key, 0)
        pair_count[key] = k + 1
        start = None
        svg.open_group("edge-" + e["id"], ' data-type="%s" data-from="%s" data-to="%s"' % (
            e["_type"], esc(a["id"]), esc(b["id"])))
        (ax, ay), (bx, by_) = a["_c"], b["_c"]
        if a is b:
            x0, y0 = a["_box"][0] + a["_w"], ay
            d = "M %.1f %.1f C %.1f %.1f %.1f %.1f %.1f %.1f" % (x0, y0 - 6, x0 + 40, y0 - 40, x0 + 40, y0 + 40, x0, y0 + 6)
            svg.path(d, stroke=col, sw=sw, dash=dash)
            end, ang = (x0, y0 + 6), math.pi
            start = (x0, y0 - 6)
            mid = (x0 + 30, y0)
        else:
            others = [bx_ for i, bx_ in boxes if i not in (a["id"], b["id"])]
            curved = bool(e["id"] in back or k > 0 or e.get("curve"))
            p0 = ports.get((e["id"], "from")) or clip_to_box(ax, ay, bx, by_, a["_box"])
            p1 = ports.get((e["id"], "to")) or clip_to_box(bx, by_, ax, ay, b["_box"])
            if not curved and any(seg_rect_hit(p0, p1, r) for r in others):
                curved = True
            if e["id"] in back and not e.get("curve"):
                # feedback: route as an outer loop beside every node between source and target
                side = -1 if e.get("route") == "left" else 1
                y0_, y1_ = min(ay, by_), max(ay, by_)
                span = [r for _, r in boxes if r[1] + r[3] >= y0_ - 5 and r[1] <= y1_ + 5]
                if side > 0:
                    xr = max(r[0] + r[2] for r in span) + 30 + 18 * k
                    s0 = (a["_box"][0] + a["_w"] + 2, ay); s1 = (b["_box"][0] + b["_w"] + 6, by_)
                else:
                    xr = min(r[0] for r in span) - 30 - 18 * k
                    s0 = (a["_box"][0] - 2, ay); s1 = (b["_box"][0] - 6, by_)
                svg.path("M %.1f %.1f C %.1f %.1f %.1f %.1f %.1f %.1f" % (s0[0], s0[1], xr, s0[1], xr, s1[1], s1[0], s1[1]),
                         stroke=col, sw=sw, dash=dash)
                end, ang = s1, (math.pi if side > 0 else 0.0)
                start = s0
                mid = (0.75 * xr + 0.125 * (s0[0] + s1[0]), (s0[1] + s1[1]) / 2)
                curved = None
            if curved:
                off = float(e.get("curve", 0)) or None
                dx, dy = bx - ax, by_ - ay
                L = math.hypot(dx, dy) or 1
                nx, ny = -dy / L, dx / L
                cands = [off] if off else [60, -60, 110, -110, 170, -170]
                if e["id"] in back and not off:
                    cands = [90, -90, 150, -150, 210]
                if k > 0 and not off:
                    cands = [28 * k * (1 if k % 2 else -1)] + cands
                best = cands[0]
                for o in cands:
                    cx_, cy_ = (ax + bx) / 2 + nx * o, (ay + by_) / 2 + ny * o
                    q0 = clip_to_box(ax, ay, cx_, cy_, a["_box"])
                    q1 = clip_to_box(bx, by_, cx_, cy_, b["_box"])
                    pts = [(q0[0] * (1 - t) ** 2 + 2 * cx_ * t * (1 - t) + q1[0] * t * t,
                            q0[1] * (1 - t) ** 2 + 2 * cy_ * t * (1 - t) + q1[1] * t * t) for t in [i / 12 for i in range(13)]]
                    if not any(seg_rect_hit(pts[i], pts[i + 1], r, 2) for i in range(12) for r in others):
                        best = o
                        break
                cx_, cy_ = (ax + bx) / 2 + nx * best, (ay + by_) / 2 + ny * best
                q0 = ports.get((e["id"], "from")) or clip_to_box(ax, ay, cx_, cy_, a["_box"])
                q1 = ports.get((e["id"], "to4")) or clip_to_box(bx, by_, cx_, cy_, b["_box"], gap=4)
                svg.path("M %.1f %.1f Q %.1f %.1f %.1f %.1f" % (q0[0], q0[1], cx_, cy_, q1[0], q1[1]), stroke=col, sw=sw, dash=dash)
                end, ang = q1, math.atan2(q1[1] - cy_, q1[0] - cx_)
                start = q0
                mid = (0.25 * q0[0] + 0.5 * cx_ + 0.25 * q1[0], 0.25 * q0[1] + 0.5 * cy_ + 0.25 * q1[1])
            elif curved is not None:
                p1 = ports.get((e["id"], "to4")) or clip_to_box(bx, by_, ax, ay, b["_box"], gap=4)
                svg.line(p0[0], p0[1], p1[0], p1[1], stroke=col, sw=sw, dash=dash)
                end, ang = p1, math.atan2(p1[1] - p0[1], p1[0] - p0[0])
                start = p0
                mid = ((p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2)
            if st["head"] == "dots":
                svg.ellipse(start[0], start[1], 3.2, 3.2, fill=col, stroke=col, sw=0.5)
        draw_head(svg, st["head"], end, ang, col, sw)
        lab = (e.get("label") or "").strip()
        if st["badge"] and st["badge"] not in lab:  # keep the type badge visible next to a site label
            lab = (st["badge"] + " " + lab).strip()
        if lab:
            tw = text_w(lab, 10 * g) * 1.1 + 8
            allb = [bx_ for _, bx_ in boxes] + placed_labels
            hh = 15 * g

            def hits(m):
                return any(m[0] - tw / 2 < r[0] + r[2] + 2 and r[0] - 2 < m[0] + tw / 2 and m[1] - hh / 2 - 1 < r[1] + r[3]
                           and r[1] < m[1] + hh / 2 + 1 for r in allb)
            if hits(mid):
                s0 = start or mid
                cands = [(mid[0] + (s0[0] - mid[0]) * f, mid[1] + (s0[1] - mid[1]) * f) for f in (0.3, -0.3, 0.55, -0.55)]
                cands += [(mid[0] + d, mid[1]) for d in (tw / 2 + 10, -(tw / 2 + 10), tw + 20, -(tw + 20))]
                cands += [(mid[0], mid[1] + d) for d in (hh + 2, -(hh + 2))]
                cands += [(mid[0] + (s0[0] - mid[0]) * f, mid[1] + (s0[1] - mid[1]) * f) for f in (0.8, 0.95)]

                def overlap(m):
                    tot = 0.0
                    for r in allb:
                        ox = min(m[0] + tw / 2, r[0] + r[2]) - max(m[0] - tw / 2, r[0])
                        oy = min(m[1] + hh / 2, r[1] + r[3]) - max(m[1] - hh / 2, r[1])
                        if ox > 0 and oy > 0:
                            tot += ox * oy
                    return tot
                free = [c for c in cands if not hits(c)]
                mid = free[0] if free else min(cands + [mid], key=overlap)
            placed_labels.append((mid[0] - tw / 2, mid[1] - hh / 2, tw, hh))
            svg.rect(mid[0] - tw / 2, mid[1] - 8 * g, tw, 15 * g, fill="#ffffff", stroke=col, sw=0.8, rx=7)
            svg.text(mid[0], mid[1] + 3.5 * g, lab, size=10 * g, fill=col)
        svg.close_group()

    # nodes
    svg.layer("layer-entities", "Entities")
    for e in ents:
        draw_node(svg, e, scale, fs, nf)

    # legend
    svg.layer("layer-legend", "Legend")
    lx, ly = (20.0, diagram_h + 8) if below else (diagram_w + 20, spec["_top"])
    used_e = []
    for e in edges:
        if e["_type"] not in used_e:
            used_e.append(e["_type"])
    used_n = []
    for e in ents:
        if e["_type"] not in used_n:
            used_n.append(e["_type"])
    has_hyp = any((e.get("evidence") or "").lower() in ("hypothesis", "hypothesised", "proposed", "predicted", "uncertain", "indirect", "inferred") for e in edges)
    lh = (40 + 22 * (len(used_e) + len(used_n) + (1 if has_hyp else 0) + (1 if back else 0)) + 70 + (150 if scale else 0) + (60 if ew else 0)) * g
    if below:
        lh = legend_h_below
    svg.rect(lx, ly, (diagram_w - 20) if below else legend_w - 20, lh, fill="#ffffff", stroke="#999999", sw=0.8, rx=6, eid="legend-frame")
    lx0, ytop = lx, ly
    y = ly + 22 * g
    svg.text(lx + 12 * g, y, "Legend", size=13 * g, anchor="start", bold=True, eid="legend-title")
    y += 20 * g
    svg.text(lx + 12 * g, y, "Interactions", size=11 * g, anchor="start", bold=True)
    for t in used_e:
        y += 22 * g
        st = EDGE_STYLES[t]
        svg.open_group("legend-edge-" + t)
        lcol = edge_color(st)
        svg.line(lx + 14 * g, y - 4 * g, lx + 58 * g, y - 4 * g, stroke=lcol, sw=1.8, dash=st["dash"])
        if st["head"] == "dots":
            svg.ellipse(lx + 14 * g, y - 4 * g, 3.2, 3.2, fill="#333333", stroke="#333333", sw=0.5)
        draw_head(svg, st["head"], (lx + 62 * g, y - 4 * g), 0.0, lcol, 1.8)
        if st["badge"]:  # the same badge the canvas shows, so every legend row is visually distinct
            bw_ = text_w(st["badge"], 8.5 * g) * 1.1 + 6
            svg.rect(lx + 34 * g - bw_ / 2, y - 10.5 * g, bw_, 13 * g, fill="#ffffff", stroke=lcol, sw=0.7, rx=6)
            svg.text(lx + 34 * g, y - 1 * g, st["badge"], size=8.5 * g, fill=lcol)
        svg.text(lx + 72 * g, y, st["desc"], size=10.5 * g, anchor="start")
        svg.close_group()
    if has_hyp:
        y += 22 * g
        svg.line(lx + 14 * g, y - 4 * g, lx + 62 * g, y - 4 * g, stroke="#333333", sw=1.8, dash="4,4")
        svg.text(lx + 72 * g, y, "dashed: indirect / proposed (not direct evidence)", size=10.5 * g, anchor="start")
    if back:
        y += 22 * g
        svg.path("M %.1f %.1f Q %.1f %.1f %.1f %.1f" % (lx + 14 * g, y - 2 * g, lx + 38 * g, y - 18 * g, lx + 62 * g, y - 2 * g), stroke="#333333", sw=1.4)
        svg.text(lx + 72 * g, y, "curved: feedback edge (against main flow)", size=10.5 * g, anchor="start")
    y += 26 * g
    if below:
        ymax1 = y
        lx, y = lx0 + legend_w + 10, ytop + 42
    svg.text(lx + 12 * g, y, "Entities", size=11 * g, anchor="start", bold=True)
    for t in used_n:
        y += 22 * g
        demo = {"id": "legend-node-" + t, "_type": t, "label": "", "_lines": [""], "_w": 40 * g, "_h": 16 * g,
                "_c": (lx + 36 * g, y - 5 * g), "_box": (lx + 16 * g, y - 13 * g, 40 * g, 16 * g), "compartment": ""}
        draw_node(svg, demo, None, 9, None, legend=True)
        svg.text(lx + 72 * g, y, NODE_DESC.get(t, t), size=10.5 * g, anchor="start")
    if scale:
        y += 28 * g
        for i_, ln_ in enumerate(wrap_text(nf.get("label", nf.get("field", "value")), 11 * g, legend_w - 50 * g)):
            if i_:
                y += 14 * g
            svg.text(lx + 12 * g, y, ln_, size=11 * g, anchor="start", bold=True, eid="legend-scale-title" + ("-%d" % i_ if i_ else ""))
        y += 10 * g
        ticks = scale.ticks()
        sw_ = (legend_w - 60 * g) / len(ticks)
        for i, v in enumerate(ticks):
            svg.rect(lx + 14 * g + i * sw_, y, sw_, 16 * g, fill=scale.color(v), stroke="#666666", sw=0.5, eid="legend-swatch-%d" % i)
        for i in (0, len(ticks) // 2, len(ticks) - 1):
            svg.text(lx + 14 * g + (i + 0.5) * sw_, y + 30 * g, ("%g" % round(ticks[i], 3)), size=10 * g)
        y += 44 * g
        if nf.get("source"):
            svg.text(lx + 14 * g, y, "data: " + str(nf["source"])[:44], size=9.5 * g, anchor="start", fill="#555")
            y += 14 * g
        svg.rect(lx + 14 * g, y, 26 * g, 14 * g, fill="#ffffff", stroke="#666666", sw=0.8, dash="2,2")
        svg.text(lx + 48 * g, y + 11 * g, "no measured value (type colour)", size=10 * g, anchor="start")
        y += 18 * g
    if ew:
        y += 22 * g
        svg.text(lx + 12 * g, y, "Edge width: " + ew.get("label", ew.get("field", "weight")), size=11 * g, anchor="start", bold=True)
        rng = ew.get("range") or [1.2, 5.0]
        y += 18 * g
        svg.line(lx + 14 * g, y, lx + 60 * g, y, sw=rng[0])
        svg.line(lx + 120 * g, y, lx + 166 * g, y, sw=rng[1])
        dom = ew.get("domain") or ["min", "max"]
        svg.text(lx + 64 * g, y + 4 * g, str(dom[0]), size=10 * g, anchor="start")
        svg.text(lx + 170 * g, y + 4 * g, str(dom[1]), size=10 * g, anchor="start")
    y += 26 * g
    if below:
        y = max(y, ymax1)
        lx = lx0
    svg.text(lx + 12 * g, min(y, ly + lh - 8), "Gene symbols italic; proteins upright.", size=9.5 * g, anchor="start", fill="#555")
    if not below:  # shrink the legend frame to its content
        import re as _re
        for i, el in enumerate(svg.cur):
            if 'id="legend-frame"' in el:
                svg.cur[i] = _re.sub(r'height="[\d.]+"', 'height="%.1f"' % (y + 14 * g - ly), el, count=1)
    rep["legend_items"] = {"interactions": used_e, "entities": used_n, "color_scale": bool(scale), "edge_width": bool(ew),
                           "feedback_marker": bool(back), "evidence_dashes": has_hyp}

    if panels:
        import pf_chart
        svg.layer("layer-data-panels", "Data panels")
        px, py = (20.0, ly + lh + 20) if below else (lx0, y + 14 * g + 20)
        pw = (diagram_w - 20) if below else legend_w - 20
        if not below:  # side legend: put panels under whichever column ends higher
            est = len(panels) * (240 * g + 20)
            if diagram_h + est < (y + 14 * g + 20) + est and diagram_w - 20 >= 300:
                px, py, pw = 20.0, diagram_h + 10, diagram_w - 20
        for i, p in enumerate(panels):
            h = pf_chart.draw_panel(svg, p, px, py, pw, 220 * g, scale, rep, g)
            py += h + 20
    # trim unused canvas height (legend/panel estimates are upper bounds)
    bottom = max(diagram_h, (ly + lh) if below else (y + 14 * g), (py - 20) if panels else 0)
    for lyr in svg.layers:  # legend frame may have been shrunk; use the real legend bottom
        for el in lyr[2]:
            if 'id="legend-frame"' in el:
                import re as _re2
                m1 = _re2.search(r' y="([\d.]+)"', el)
                m2 = _re2.search(r'height="([\d.]+)"', el)
                if m1 and m2:
                    bottom = max(bottom, float(m1.group(1)) + float(m2.group(1)))
    newH = int(bottom + 34 * g)
    if newH < H:
        import re as _re
        svg.h = H = newH
        for lyr in svg.layers:
            for i, el in enumerate(lyr[2]):
                if 'id="footnote"' in el:
                    lyr[2][i] = _re.sub(r' y="[\d.]+"', ' y="%.1f"' % (H - 14), el, count=1)
        rep["canvas_px"] = [W, H]
    meta = "%s; spec=%s" % (VERSION, spec.get("_spec_sha", ""))
    # overlap check of node boxes
    for i in range(len(ents)):
        for j in range(i + 1, len(ents)):
            a, b = ents[i]["_box"], ents[j]["_box"]
            if a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]:
                rep["warnings"].append("node overlap: %s / %s" % (ents[i]["id"], ents[j]["id"]))
    rep["node_boxes"] = {e["id"]: [round(v, 1) for v in e["_box"]] for e in ents}
    wmm = (spec.get("export") or {}).get("width_mm")
    rep["min_font_px"] = 9.0 * g
    rep["label_font_px"] = fs
    if wmm:
        k = float(wmm) / 25.4 * 72.0 / W  # pt per user unit at the target print width
        rep["print_width_mm"] = float(wmm)
        rep["label_font_pt_at_print"] = round(fs * k, 2)
        rep["min_font_pt_at_print"] = round(9.0 * g * k, 2)
        if fs * k < 5:
            rep["warnings"].append("entity labels %.1f pt at %s mm print width (< 5 pt; already auto-fitted). Record it in "
                                   "exceptions; do not tune fonts. Only if time remains: fewer nodes per row "
                                   "(style.max_per_row 4) or shorter labels" % (fs * k, wmm))
    return svg.tostring(meta, wmm), rep


def draw_head(svg, head, end, ang, col, sw):
    x, y = end
    ca, sa = math.cos(ang), math.sin(ang)
    L, Wd = 10 + sw, 5 + sw * 0.8

    def P(u, v):
        return (x + u * ca - v * sa, y + u * sa + v * ca)
    if head == "arrow":
        svg.poly([P(0, 0), P(-L, Wd), P(-L, -Wd)], fill=col, stroke=col, sw=0.8)
    elif head == "open":
        svg.poly([P(0, 0), P(-L, Wd), P(-L, -Wd)], fill="#ffffff", stroke=col, sw=1.4)
    elif head == "dbar":  # degradation: two parallel bars
        for u in (0, -5):
            a, b = P(u, Wd + 3), P(u, -Wd - 3)
            svg.line(a[0], a[1], b[0], b[1], stroke=col, sw=sw + 0.8)
    elif head == "tbar":
        a, b = P(0, Wd + 3), P(0, -Wd - 3)
        svg.line(a[0], a[1], b[0], b[1], stroke=col, sw=sw + 1.4)
    elif head == "circle":
        c = P(-5, 0)
        svg.ellipse(c[0], c[1], 5, 5, fill="#ffffff", stroke=col, sw=1.4)
    elif head == "dots":
        svg.ellipse(x, y, 3.2, 3.2, fill=col, stroke=col, sw=0.5)


def draw_node(svg, e, scale, fs, nf, legend=False):
    t = e["_type"]
    x, y, w, h = e["_box"]
    cx, cy = e["_c"]
    fill = TYPE_FILL.get(t, "#eeeeee")
    stroke = "#333333"
    dash = ""
    if scale is not None and nf:
        v = e.get(nf.get("field", "value"))
        if isinstance(v, (int, float)):
            fill = scale.color(v)
        else:
            dash = "2,2"
    if e.get("uncertain"):
        dash = "4,3"
    extra = ""
    if not legend:
        src = e.get("source") or {}
        extra = ' data-type="%s" data-compartment="%s" data-source="%s"' % (
            t, esc(e.get("compartment", "")), esc((src.get("file", "") + " " + str(src.get("locator", ""))).strip()))
    svg.open_group(e["id"] if legend else "node-" + e["id"], extra)
    sw = 1.4
    if t == "receptor":
        svg.rect(x, y, w, h, fill=fill, stroke=stroke, sw=sw, rx=12, dash=dash)
    elif t in ("ligand", "small_molecule"):
        svg.ellipse(cx, cy, w / 2, h / 2, fill=fill, stroke=stroke, sw=sw)
    elif t == "gene":
        svg.rect(x, y, w, h, fill=fill, stroke=stroke, sw=sw, rx=0, dash=dash)
        svg.line(x + 4, y + h - 4, x + w - 4, y + h - 4, stroke="#666666", sw=1.0)
    elif t == "rna":
        svg.rect(x, y, w, h, fill=fill, stroke=stroke, sw=sw, rx=3, dash=dash)
        pts = [(x + 4 + i * (w - 8) / 12.0, y + h - 5 + (2 if i % 2 else -2)) for i in range(13)]
        svg.poly(pts, stroke="#7b4f8f", sw=1.0, closed=False)
    elif t == "complex":
        c = 9
        svg.poly([(x + c, y), (x + w - c, y), (x + w, y + c), (x + w, y + h - c), (x + w - c, y + h), (x + c, y + h),
                  (x, y + h - c), (x, y + c)], fill=fill, stroke=stroke, sw=sw + 0.4, dash=dash)
    elif t == "family":
        svg.rect(x + 4, y - 4, w, h, fill=fill, stroke=stroke, sw=1.0, rx=8)
        svg.rect(x, y, w, h, fill=fill, stroke=stroke, sw=sw, rx=8, dash=dash)
    elif t == "drug":
        svg.poly([(cx, y - 3), (x + w + 4, cy), (cx, y + h + 3), (x - 4, cy)], fill=fill, stroke=stroke, sw=sw, dash=dash)
    elif t == "process":
        c = min(12, h / 2)
        svg.poly([(x + c, y), (x + w - c, y), (x + w, cy), (x + w - c, y + h), (x + c, y + h), (x, cy)], fill=fill,
                 stroke=stroke, sw=sw, dash=dash)
    elif t == "cell":
        svg.ellipse(cx, cy, w / 2 + 6, h / 2 + 6, fill=fill, stroke=stroke, sw=sw)
        svg.ellipse(cx, cy - h / 4, 6, 5, fill="#b9d7d7", stroke="#5c8a8a", sw=0.8)
    else:
        svg.rect(x, y, w, h, fill=fill, stroke=stroke, sw=sw, rx=8, dash=dash)
    if not legend:
        italic = t in ("gene", "rna") or bool(e.get("italic"))
        lines = e["_lines"]
        n = len(lines)
        dark = fill in ("#2166ac", "#b2182b") or (fill.startswith("#") and sum(int(fill[i:i + 2], 16) for i in (1, 3, 5)) < 330)
        for i, ln in enumerate(lines):
            ty = cy + fs * 0.36 + (i - (n - 1) / 2) * fs * 1.2 - (3 if e.get("states") else 0)
            svg.text(cx, ty, ln, size=fs, italic=italic, bold=t in ("complex",), fill="#ffffff" if dark else "#111111",
                     eid="label-" + e["id"] if i == 0 else "label-%s-%d" % (e["id"], i))
        for j, s in enumerate(e.get("states") or []):
            sw_ = text_w(s, 9) + 8
            sx = x + 6 + j * (sw_ + 3)
            svg.rect(sx, y + h - 8, sw_, 13, fill="#ffffff", stroke="#555555", sw=0.8, rx=6)
            svg.text(sx + sw_ / 2, y + h + 2, s, size=9, fill="#333333")
    svg.close_group()
