"""Deterministic layout + renderers (SVG, draw.io, DOT, matplotlib PNG/PDF) for route-figure.

Coordinates are in points (1/72 in) of the design canvas; the physical size is set from the workorder width.
Every drawn primitive carries the id of the spec element it belongs to and a layer name, so the SVG keeps
one <g> per element inside named layers (Inkscape/Illustrator layers) and the draw.io file keeps one cell per element.
"""
import math
import re
from xml.sax.saxutils import escape

from rf_spec import NODE_TYPES, EDGE_TYPES

FS_NODE, FS_EDGE, FS_STAGE, FS_TITLE, FS_LEGEND = 9.0, 7.5, 9.5, 12.0, 8.0


def cw(ch, fs):
    o = ord(ch)
    if 0x2E80 <= o <= 0x9FFF or 0xFF00 <= o <= 0xFFEF or 0x3000 <= o <= 0x303F:
        return fs * 1.0
    if ch == " ":
        return fs * 0.28
    if ch in "il.,:;|'!()[]{}`":
        return fs * 0.30
    if ch.isupper() or ch in "mwMW@%":
        return fs * 0.68
    if ch.isdigit():
        return fs * 0.56
    return fs * 0.53


def tw(s, fs):
    return sum(cw(c, fs) for c in s)


def wrap(text, fs, maxw):
    """Wrap on spaces for Latin text and between characters for CJK; honour explicit '\\n'."""
    out = []
    for para in text.replace("\\n", "\n").split("\n"):
        tokens = re.findall(r"[⺀-鿿＀-￯　-〿]|[^\s⺀-鿿＀-￯　-〿]+|\s+",
                            para)
        line = ""
        for t in tokens:
            if t.isspace():
                if line:
                    line += " "
                continue
            cand = line + t
            if tw(cand, fs) <= maxw or not line.strip():
                line = cand
            else:
                out.append(line.rstrip())
                line = t
            while tw(line, fs) > maxw * 1.15 and len(line) > 4:  # very long token
                k = len(line)
                while k > 1 and tw(line[:k], fs) > maxw:
                    k -= 1
                out.append(line[:k])
                line = line[k:]
        if line.strip():
            out.append(line.rstrip())
    return out or [""]


class Fig:
    def __init__(self):
        self.lr = None
        self.drawn = False
        self.bands = {}
        self.prims = []  # dicts with layer, owner, kind, ...
        self.boxes = {}  # node id -> (x, y, w, h)
        self.W = self.H = 0

    def add(self, layer, owner, kind, **kw):
        kw.update(layer=layer, owner=owner, kind=kind)
        self.prims.append(kw)


def node_size(n, maxw):
    shape = NODE_TYPES[n["type"]][0]
    label = n["label"]
    lines = wrap(label, FS_NODE, maxw - 14)
    sub = n["attrs"].get("value") or n["attrs"].get("cond") or n["attrs"].get("param") or ""
    sublines = wrap(sub, FS_NODE - 1.5, maxw - 14) if sub else []
    w = max([tw(l, FS_NODE) for l in lines] + [tw(l, FS_NODE - 1.5) for l in sublines]) + 18
    h = len(lines) * FS_NODE * 1.22 + len(sublines) * (FS_NODE - 1.5) * 1.22 + 14
    w, h = max(w, 64), max(h, 28)
    if shape == "diamond":
        w, h = w * 1.45, h * 1.55
    elif shape == "hexagon":
        w += 18
    elif shape == "para":
        w += 14
    elif shape == "stadium":
        w += 10
    elif shape == "vessel":
        h += 8
    if n["attrs"].get("step"):
        w += 6
    return w, h, lines, sublines


PHYSICAL = ("material", "gas", "energy", "waste", "sequence")


def back_edges(nodes, edges, physical_first=True):
    """Edges excluded from ranking: recycle edges, then cycle breakers. With physical_first, cycles are broken on
    signal/control/dependency edges rather than on the physical chain (material, gas, energy, waste, step order),
    so the chain the text describes runs forward and stays compact."""
    ids = [n["id"] for n in nodes]
    valid = [e for e in edges if e["src"] in ids and e["dst"] in ids and e["src"] != e["dst"]]
    back = {e["id"] for e in valid if e["type"] == "recycle"}
    groups = [[e for e in valid if e["type"] in PHYSICAL and e["id"] not in back],
              [e for e in valid if e["type"] not in PHYSICAL and e["id"] not in back]] if physical_first else \
        [[e for e in valid if e["id"] not in back]]
    fwd = {i: set() for i in ids}

    def reach(a, b):  # is b reachable from a over accepted forward edges
        seen, st = {a}, [a]
        while st:
            u = st.pop()
            if u == b:
                return True
            for v in fwd[u]:
                if v not in seen:
                    seen.add(v)
                    st.append(v)
        return False
    for grp in groups:
        for e in grp:
            if reach(e["dst"], e["src"]):
                back.add(e["id"])
            else:
                fwd[e["src"]].add(e["dst"])
    return back


def longest_path_rank(ids, edges, back):
    rank = {i: 0 for i in ids}
    fwd = [e for e in edges if e["id"] not in back and e["src"] in rank and e["dst"] in rank and e["src"] != e["dst"]]
    for _ in range(len(ids) + 1):
        changed = False
        for e in fwd:
            if rank[e["dst"]] < rank[e["src"]] + 1:
                rank[e["dst"]] = rank[e["src"]] + 1
                changed = True
        if not changed:
            break
    # pull pure sources (no forward in-edge) next to their earliest successor
    has_in = {e["dst"] for e in fwd}
    for i in ids:
        succ = [rank[e["dst"]] for e in fwd if e["src"] == i]
        if i not in has_in and succ:
            rank[i] = max(rank[i], min(succ) - 1)
    return rank


def order_columns(cols, edges, sweeps=6, variant=0):
    """Barycentric ordering of node ids inside columns (list of lists). variant 1/2 change the start order."""
    deg = {}
    for e in edges:
        deg[e["src"]] = deg.get(e["src"], 0) + 1
        deg[e["dst"]] = deg.get(e["dst"], 0) + 1
    if variant == 1:
        cols = [list(reversed(c)) for c in cols]
    elif variant in (3, 4):  # deterministic shuffles (seeded by variant)
        import random
        rnd = random.Random(variant * 7919)
        cols = [sorted(c, key=lambda i: rnd.random()) for c in cols]
    elif variant == 2:
        cols = [sorted(c, key=lambda i: -deg.get(i, 0)) for c in cols]
    pos = {}
    for c in cols:
        for k, i in enumerate(c):
            pos[i] = k
    nb = {}
    for e in edges:
        nb.setdefault(e["dst"], []).append(e["src"])
        nb.setdefault(e["src"], []).append(e["dst"])
    for s in range(sweeps):
        rng = range(1, len(cols)) if s % 2 == 0 else range(len(cols) - 2, -1, -1)
        for ci in rng:
            ref = set(cols[ci - 1] if s % 2 == 0 else cols[ci + 1])
            def bc(i):
                ps = [pos[j] for j in nb.get(i, []) if j in ref]
                return sum(ps) / len(ps) if ps else pos[i]
            cols[ci].sort(key=lambda i: (bc(i), pos[i]))
            for k, i in enumerate(cols[ci]):
                pos[i] = k
    return cols


def layout(spec, legend=True, title=True):
    h = spec["header"]
    fig = Fig()
    nodes = spec["nodes"]
    node_by = {n["id"]: n for n in nodes}
    edges = [e for e in spec["edges"] if e["src"] in node_by and e["dst"] in node_by and e["src"] != e["dst"]]
    maxw = float(h.get("max_node_width", 0) or 0) or (120 if h["direction"] == "LR" else 104)
    size = {n["id"]: node_size(n, maxw) for n in nodes}
    back = back_edges(nodes, edges, physical_first=not h.get("_plain_cycles"))
    stages = spec["stages"]
    stage_of = {n["id"]: n["attrs"].get("stage") for n in nodes}
    stage_ids = [s["id"] for s in stages]
    if any(stage_of[i] not in stage_ids for i in stage_of) and stages:
        stages = stages + [{"id": "_other", "label": "Other", "sub": "", "refs": [], "quote": ""}]
        for i in stage_of:
            if stage_of[i] not in stage_ids:
                stage_of[i] = "_other"
        stage_ids.append("_other")
    title_h = 26 if h.get("title") and title else 6
    margin = 14
    elabel = {e["id"]: wrap(e["label"], FS_EDGE, 84) if e["label"] else [] for e in edges}
    elw = {k: (max(tw(l, FS_EDGE) for l in v) + 8 if v else 0) for k, v in elabel.items()}

    if h["direction"] == "TB" and stages:
        # ---- route mode: one horizontal band per stage, nodes left->right inside a band ----
        label_w = 84
        band_gap_base = 24
        Wt = float(h.get("_target_w", 0) or 0) or 1e9
        cross_all = [e for e in edges if stage_of[e["src"]] != stage_of[e["dst"]]]
        back_lanes = [e for e in cross_all if e["id"] in back or
                      stage_ids.index(stage_of[e["src"]]) > stage_ids.index(stage_of[e["dst"]])]
        for e in back_lanes:
            if e["label"]:
                elabel[e["id"]] = wrap(e["label"], FS_EDGE, 56)
                elw[e["id"]] = max(tw(l, FS_EDGE) for l in elabel[e["id"]]) + 8
        right_lane = 18 + 8 * len(back_lanes)
        subs = []
        for s in stages:
            ids = [n["id"] for n in nodes if stage_of[n["id"]] == s["id"]]
            ein = [e for e in edges if e["src"] in ids and e["dst"] in ids]
            sub = {"header": {"direction": "LR", "mode": "process", "max_node_width": maxw,
                              "_variant": h.get("_variant", 0),
                              "_target_w": max(260, Wt - label_w - 24 - right_lane)},
                   "stages": [], "nodes": [node_by[i] for i in ids], "edges": ein, "legend": spec["legend"]}
            sf, sb = layout(sub, legend=False, title=False) if ids else (Fig(), set())
            back |= sb
            if ids:
                x0_, y0_, x1_, y1_ = bounds(sf)
            else:
                x0_, y0_, x1_, y1_ = 0, 0, 120, 30
            subs.append((s, sf, (x0_, y0_, x1_, y1_)))
        content_w = max([b_[2] - b_[0] for _, _, b_ in subs] + [260])
        x0 = margin + label_w + 16
        y = margin + title_h
        band_y = []
        gap = 0
        for bi, (s, sf, (bx0, by0, bx1, by1)) in enumerate(subs):
            pad = 10
            sl = wrap(s["label"], FS_STAGE, label_w - 14)
            sub_l = wrap(s.get("sub", ""), FS_STAGE - 2, label_w - 14) if s.get("sub") else []
            lab_h = len(sl) * FS_STAGE * 1.25 + len(sub_l) * (FS_STAGE - 2) * 1.25 + 16
            bh = max(by1 - by0, lab_h)
            band_y.append((y, bh + 2 * pad))
            fig.bands[s["id"]] = (y, bh + 2 * pad)
            dx = x0 + (content_w - (bx1 - bx0)) / 2 - bx0
            dy = y + pad + (bh - (by1 - by0)) / 2 - by0
            for q in sf.prims:
                q = dict(q)
                for k in ("x", "cx"):
                    if k in q:
                        q[k] += dx
                for k in ("y", "cy"):
                    if k in q:
                        q[k] += dy
                if "pts" in q:
                    q["pts"] = [(a_ + dx, b_ + dy) for a_, b_ in q["pts"]]
                fig.prims.append(q)
            for k, v in sf.boxes.items():
                fig.boxes[k] = (v[0] + dx, v[1] + dy, v[2], v[3])
            cross = [e for e in cross_all if stage_of[e["src"]] == s["id"] and e["id"] not in back and
                     stage_ids.index(stage_of[e["dst"]]) > bi]
            gap = band_gap_base + (11 if any(elabel[e["id"]] for e in cross) else 5) * min(len(cross), 4) + \
                (FS_EDGE * 1.3 * max([len(elabel[e["id"]]) for e in cross] + [0]))
            y += bh + 2 * pad + gap
        total_w = x0 + content_w + right_lane + margin
        fig.W = total_w
        y_end = y - gap + 8
        fig.drawn = True
        edges_outer = cross_all
        # stage band backgrounds + label column + stage progression arrows
        for bi, (s, (by, bh)) in enumerate(zip(stages, band_y)):
            fig.add("stages", s["id"], "rect", x=margin, y=by, w=total_w - 2 * margin, h=bh, rx=6,
                    fill="#F6F8FB" if bi % 2 == 0 else "#FBFBF6", stroke="#B8C2CF", sw=0.8, dash="")
            fig.add("stages", s["id"], "rect", x=margin, y=by, w=label_w, h=bh, rx=6, fill="#2F4B6E",
                    stroke="#2F4B6E", sw=0.8, dash="")
            sl = wrap(s["label"], FS_STAGE, label_w - 16)
            sub = wrap(s.get("sub", ""), FS_STAGE - 2, label_w - 16) if s.get("sub") else []
            th = len(sl) * FS_STAGE * 1.25 + len(sub) * (FS_STAGE - 2) * 1.25
            ty = by + (bh - th) / 2 + FS_STAGE
            fig.add("stages", s["id"], "text", x=margin + label_w / 2, y=ty, lines=sl, fs=FS_STAGE, color="#FFFFFF",
                    weight="bold", anchor="middle")
            if sub:
                fig.add("stages", s["id"], "text", x=margin + label_w / 2, y=ty + len(sl) * FS_STAGE * 1.25,
                        lines=sub, fs=FS_STAGE - 2, color="#DDE6F0", weight="normal", anchor="middle")
            if bi + 1 < len(band_y):
                ny = band_y[bi + 1][0]
                cx = margin + label_w / 2
                fig.add("stages", f"{s['id']}->next", "line", pts=[(cx, by + bh), (cx, ny - 1)], color="#2F4B6E",
                        sw=2.2, dash="", arrow=True)
        H_nodes = y_end
    else:
        # ---- LR layered (apparatus / process), optional stage groups as column blocks ----
        ids = [n["id"] for n in nodes]
        tb_layer = bool(h.get("_tb_layer"))
        if tb_layer:  # lay out in transposed space (ranks become rows), transpose back after routing
            size = {k: (v[1], v[0], v[2], v[3]) for k, v in size.items()}
            elw = {k: FS_EDGE * 1.3 * len(elabel[k]) + 6 if elabel[k] else 0 for k in elw}
        r = longest_path_rank(ids, edges, back)
        if stages:
            off = 0
            rr = {}
            for s in stage_ids:
                mem = [i for i in ids if stage_of[i] == s]
                if not mem:
                    continue
                base = min(r[i] for i in mem)
                for i in mem:
                    rr[i] = r[i] - base + off
                off = max(rr[i] for i in mem) + 1
            for i in ids:
                rr.setdefault(i, r[i])
            r = rr
        ncol = max(r.values()) + 1 if r else 0
        cols = order_columns([[i for i in ids if r[i] == c] for c in range(ncol)],
                             [e for e in edges if e["id"] not in back], variant=int(h.get("_variant", 0)))
        colw = [max(size[i][0] for i in col) if col else 0 for col in cols]
        colh = [sum(size[i][1] for i in col) + 22 * (len(col) - 1) if col else 0 for col in cols]
        gaps = []
        for c in range(ncol - 1):
            lw = [elw[e["id"]] for e in edges if r.get(e["src"]) == c and r.get(e["dst"]) == c + 1 and e["id"] not in back]
            gaps.append(max([40] + [x + 14 for x in lw]))
        top = margin + title_h + (18 if stages else 0)
        # wrap columns into rows so the drawing fits the target width (fonts stay legible)
        Wt = float(h.get("_target_w", 0) or 0) or 1e9
        if tb_layer:
            Wt = 1e9
        rows, cur, cw_ = [], [], 0
        for c in range(ncol):
            add = colw[c] + (gaps[c - 1] if cur else 0)
            if cur and cw_ + add > Wt - 2 * margin - 16:
                rows.append(cur)
                cur, cw_ = [], 0
                add = colw[c]
            cur.append(c)
            cw_ += add
        if cur:
            rows.append(cur)

        def roww(cs_):
            return sum(colw[c] for c in cs_) + sum(gaps[c] for c in cs_[:-1])
        if len(rows) > 1 and roww(rows[-1]) < 0.3 * Wt and roww(rows[-2] + rows[-1]) <= 1.25 * (Wt - 2 * margin):
            rows[-2:] = [rows[-2] + rows[-1]]  # no orphan last row: accept slightly smaller text instead
        row_of_col = {c: r for r, cs in enumerate(rows) for c in cs}
        rown = {i: row_of_col[r[i]] for i in ids}
        # classify edges, count lanes per row gap (lane under row r)
        kinds, lanes = {}, {r: [] for r in range(-1, len(rows))}
        n_up = 0
        for e in edges:
            cs, cd = r[e["src"]], r[e["dst"]]
            rs, rd = rown[e["src"]], rown[e["dst"]]
            if rs == rd and cd == cs + 1 and e["id"] not in back:
                kinds[e["id"]] = "adj"
            elif rs == rd and cd == cs - 1:
                kinds[e["id"]] = "adjback"
            elif rs == rd and cd == cs and e["id"] not in back:
                kinds[e["id"]] = "vert"
            elif rd < rs:
                kinds[e["id"]] = "up"
                lanes[rs].append(e["id"])
                lanes[rd - 1].append(e["id"])
                n_up += 1
            else:
                kinds[e["id"]] = "lane"
                lanes[rs].append(e["id"])
        left_extra = 10 * n_up
        if lanes[-1]:
            top += 12 + 9 * len(lanes[-1])
        row_y, y = [], top
        x_left = {}
        x_right = {}
        for ri, cs in enumerate(rows):
            Hc = max([colh[c] for c in cs] + [40])
            x = margin + 8 + left_extra
            for c in cs:
                yy = y + (Hc - colh[c]) / 2
                for i in cols[c]:
                    w, hh = size[i][0], size[i][1]
                    fig.boxes[i] = (x + (colw[c] - w) / 2, yy, w, hh)
                    yy += hh + 16
                x_left[c], x_right[c] = x, x + colw[c]
                x += colw[c] + (gaps[c] if c < len(gaps) else 0)
            fig.W = max(fig.W, x + margin + 8)
            nl = len(lanes[ri])
            nlab = sum(1 for eid in lanes[ri] if elabel[eid])
            row_y.append((y, Hc))
            y += Hc + 14 + 9 * nl + FS_EDGE * 1.3 * min(nlab, 3) + (18 if ri + 1 < len(rows) else 0)
        fig.W = max(fig.W, 200)
        H_nodes = y + 4
        fig.lr = {"rows": rows, "row_y": row_y, "rank": r, "rown": rown, "x_left": x_left, "x_right": x_right,
                  "gaps": gaps, "kinds": kinds, "lanes": lanes, "row_of_col": row_of_col, "x_margin": margin + 4}
        if stages:
            for bi, s in enumerate(stages):
                mem = [i for i in ids if stage_of[i] == s["id"]]
                for ri in sorted({rown[i] for i in mem}):
                    mm = [i for i in mem if rown[i] == ri]
                    bx0 = min(fig.boxes[i][0] for i in mm) - 8
                    bx1 = max(fig.boxes[i][0] + fig.boxes[i][2] for i in mm) + 8
                    ry, rh = row_y[ri]
                    fig.add("stages", s["id"], "rect", x=bx0, y=ry - 22, w=bx1 - bx0, h=rh + 30, rx=6,
                            fill="#F6F8FB" if bi % 2 == 0 else "#FBFBF6", stroke="#B8C2CF", sw=0.8, dash="4 3")
                    fig.add("stages", s["id"], "text", x=(bx0 + bx1) / 2, y=ry - 10,
                            lines=wrap(s["label"], FS_STAGE - 0.5, bx1 - bx0 - 6)[:1], fs=FS_STAGE - 0.5,
                            color="#2F4B6E", weight="bold", anchor="middle")
    if getattr(fig, "lr", None):
        route_lr(fig, edges, back, elabel)
        if h.get("_tb_layer") and not spec["stages"]:
            transpose(fig, title_h + 14)
            H_nodes = max(b[1] + b[3] for b in fig.boxes.values()) + 12 if fig.boxes else H_nodes
            size = {k: (v[1], v[0], v[2], v[3]) for k, v in size.items()}
    elif getattr(fig, "drawn", False):
        route_tb(fig, spec, edges_outer, elabel, stage_of, stage_ids)
    else:
        route_edges(fig, spec, edges, back, elabel, H_nodes)
    nudge_labels(fig)
    bottom = max(H_nodes, fig_bottom(fig))
    legend_y = draw_legend(fig, spec, edges, bottom + 10) if legend else bottom
    if h.get("title") and title:
        fig.add("annotations", "title", "text", x=fig.W / 2, y=margin + FS_TITLE, lines=wrap(h["title"], FS_TITLE,
                fig.W - 2 * margin)[:2], fs=FS_TITLE, color="#111111", weight="bold", anchor="middle")
    if not getattr(fig, "drawn", False):
        for n in nodes:
            draw_node(fig, n, size[n["id"]])
    fig.H = legend_y + margin
    return fig, back


def fig_bottom(fig):
    ys = []
    for p in fig.prims:
        if p["kind"] == "line":
            ys += [pt[1] for pt in p["pts"]]
        elif p["kind"] == "rect":
            ys.append(p["y"] + p["h"])
    ys += [b[1] + b[3] for b in fig.boxes.values()]
    return max(ys) if ys else 0


def draw_node(fig, n, sz):
    x, y, w, h = fig.boxes[n["id"]]
    shape, fill, stroke, _ = NODE_TYPES[n["type"]]
    oid = n["id"]
    dash = "4 3" if n["type"] == "waste" or n.get("basis") == "I" else ""
    if shape in ("rect", "round", "stadium"):
        rx = {"rect": 3, "round": 9, "stadium": h / 2}[shape]
        fig.add("nodes", oid, "rect", x=x, y=y, w=w, h=h, rx=rx, fill=fill, stroke=stroke, sw=1.2, dash=dash)
    elif shape == "vessel":
        fig.add("nodes", oid, "rect", x=x, y=y, w=w, h=h, rx=w * 0.12 if w < 90 else 10, fill=fill, stroke=stroke,
                sw=1.2, dash=dash)
        fig.add("nodes", oid, "line", pts=[(x + 4, y + 8), (x + w - 4, y + 8)], color=stroke, sw=0.7, dash="",
                arrow=False)
    else:
        if shape == "diamond":
            pts = [(x + w / 2, y), (x + w, y + h / 2), (x + w / 2, y + h), (x, y + h / 2)]
        elif shape == "hexagon":
            d = 10
            pts = [(x + d, y), (x + w - d, y), (x + w, y + h / 2), (x + w - d, y + h), (x + d, y + h), (x, y + h / 2)]
        else:  # parallelogram
            d = 9
            pts = [(x + d, y), (x + w, y), (x + w - d, y + h), (x, y + h)]
        fig.add("nodes", oid, "poly", pts=pts, fill=fill, stroke=stroke, sw=1.2, dash=dash)
    _, _, lines, sublines = sz
    th = len(lines) * FS_NODE * 1.22 + len(sublines) * (FS_NODE - 1.5) * 1.22
    ty = y + (h - th) / 2 + FS_NODE * 0.95
    cx = x + w / 2 + (3 if n["attrs"].get("step") else 0)
    fig.add("nodes", oid, "text", x=cx, y=ty, lines=lines, fs=FS_NODE, color="#111111", weight="normal",
            anchor="middle")
    if sublines:
        fig.add("nodes", oid, "text", x=cx, y=ty + len(lines) * FS_NODE * 1.22, lines=sublines, fs=FS_NODE - 1.5,
                color="#444444", weight="normal", anchor="middle", italic=True)
    st = n["attrs"].get("step")
    if st:
        r = 7.5 if len(str(st)) < 3 else 9
        if shape == "diamond":
            x, y = x + w * 0.22, y + h * 0.18
        fig.add("labels", oid, "circle", cx=x + 2, cy=y + 2, r=r, fill="#111111", stroke="#FFFFFF", sw=0.8)
        fig.add("labels", oid, "text", x=x + 2, y=y + 2 + 2.6, lines=[str(st)], fs=7.5, color="#FFFFFF",
                weight="bold", anchor="middle")


def route_edges(fig, spec, edges, back, elabel, H_nodes):
    B = fig.boxes
    TB = spec["header"]["direction"] == "TB" and spec["stages"]
    stage_of = {n["id"]: n["attrs"].get("stage") for n in spec["nodes"]}
    sids = [s["id"] for s in spec["stages"]]

    def band(i):
        return sids.index(stage_of[i]) if stage_of.get(i) in sids else len(sids)
    # port assignment: per (node, side) sort by other end coordinate
    ports = {}

    def want(e):
        s, d = e["src"], e["dst"]
        if e["id"] in back:
            return ("bottom", "bottom") if not TB else ("right", "right")
        if TB and band(s) != band(d):
            return ("bottom", "top") if band(s) < band(d) else ("right", "right")
        sx, dx = B[s][0], B[d][0]
        if abs(sx - dx) < 1 and not TB:
            return ("bottom", "top") if B[s][1] < B[d][1] else ("top", "bottom")
        if TB and abs(sx - dx) < 1:
            return ("bottom", "top") if B[s][1] < B[d][1] else ("top", "bottom")
        return ("right", "left") if sx < dx else ("left", "right")
    sides = {e["id"]: want(e) for e in edges}
    for e in edges:
        a, b = sides[e["id"]]
        ports.setdefault((e["src"], a), []).append((e, e["dst"]))
        ports.setdefault((e["dst"], b), []).append((e, e["src"]))
    pt = {}
    for (nid, side), lst in ports.items():
        x, y, w, h = B[nid]
        if side in ("left", "right"):
            lst.sort(key=lambda t: B[t[1]][1] + B[t[1]][3] / 2)
        else:
            lst.sort(key=lambda t: B[t[1]][0] + B[t[1]][2] / 2)
        k = len(lst)
        for j, (e, other) in enumerate(lst):
            f = (j + 1) / (k + 1)
            if side == "left":
                p = (x, y + h * f)
            elif side == "right":
                p = (x + w, y + h * f)
            elif side == "top":
                p = (x + w * f, y)
            else:
                p = (x + w * f, y + h)
            pt[(e["id"], nid, side)] = p
    lane = 0
    right_x = max(b[0] + b[2] for b in B.values()) if B else 0
    gap_used = {}
    for e in edges:
        s, d = e["src"], e["dst"]
        a, b = sides[e["id"]]
        p0, p1 = pt[(e["id"], s, a)], pt[(e["id"], d, b)]
        lab = elabel[e["id"]]
        if a == "right" and b == "left":
            if abs(p0[1] - p1[1]) < 0.5:
                pts = [p0, p1]
                lp = ((p0[0] + p1[0]) / 2, p0[1] - 3 - FS_EDGE * 1.25 * (len(lab) - 1))
            else:
                key = round(p0[0])
                k = gap_used.get(key, 0)
                gap_used[key] = k + 1
                mx = min(p0[0] + 14 + 7 * k, (p0[0] + p1[0]) / 2) if TB else (p0[0] + p1[0]) / 2 + (k % 3 - 1) * 6
                pts = [p0, (mx, p0[1]), (mx, p1[1]), p1]
                lp = ((mx + p1[0]) / 2, p1[1] - 3 - FS_EDGE * 1.25 * (len(lab) - 1))
        elif a == "left" and b == "right":
            mx = (p0[0] + p1[0]) / 2
            pts = [p0, (mx, p0[1]), (mx, p1[1]), p1]
            lp = (mx, (p0[1] + p1[1]) / 2)
        elif a == "bottom" and b == "top":
            my = (p0[1] + p1[1]) / 2 if not TB else \
                fig.bands.get(stage_of.get(d), (p1[1] - 12, 0))[0] - 9 - 5 * (lane % 3)
            if TB:
                lane += 1
            pts = [p0, (p0[0], my), (p1[0], my), p1] if abs(p0[0] - p1[0]) > 0.5 else [p0, p1]
            lp = ((p0[0] + p1[0]) / 2 + 4, my - 3 - FS_EDGE * 1.25 * (len(lab) - 1)) if abs(p0[0] - p1[0]) > 30 \
                else (p0[0] + 6, (p0[1] + my) / 2)
        elif a == "top" and b == "bottom":
            my = (p0[1] + p1[1]) / 2
            pts = [p0, (p0[0], my), (p1[0], my), p1]
            lp = (p0[0] + 6, my)
        elif a == "bottom" and b == "bottom":  # back edge below the drawing (LR)
            lane += 1
            ly = H_nodes - 6 - 12 * (lane - 1)
            pts = [p0, (p0[0], ly), (p1[0], ly), p1]
            lp = ((p0[0] + p1[0]) / 2, ly - 3)
        else:  # right -> right: return lane on the right margin (TB)
            lane += 1
            lx = right_x + 16 + 10 * lane
            pts = [p0, (lx, p0[1]), (lx, p1[1]), p1]
            lp = (lx + 4, (p0[1] + p1[1]) / 2)
        color, sw, dash, _ = EDGE_TYPES[e["type"]]
        fig.add("edges", e["id"], "line", pts=pts, color=color, sw=sw, dash=dash or ("3 2" if e.get("basis") == "I" else ""), arrow=True, both=e["both"])
        if lab:
            anchor = "start" if (a, b) in (("right", "right"),) or (a == "bottom" and b == "top" and
                                                                     abs(p0[0] - p1[0]) <= 30) or \
                (a == "top" and b == "bottom") else "middle"
            w = max(tw(l, FS_EDGE) for l in lab) + 4
            hh = len(lab) * FS_EDGE * 1.25 + 2
            bx = lp[0] - (w / 2 if anchor == "middle" else 2)
            fig.add("edges", e["id"], "rect", x=bx, y=lp[1] - FS_EDGE - 1, w=w, h=hh, rx=1.5, fill="#FFFFFF",
                    stroke="none", sw=0, dash="", opacity=0.92)
            fig.add("edges", e["id"], "text", x=lp[0] if anchor == "middle" else lp[0], y=lp[1], lines=lab,
                    fs=FS_EDGE, color=color if color != "#8C8C8C" else "#555555", weight="normal", anchor=anchor,
                    italic=False)
            if lp[0] + w > fig.W - 6:
                fig.W = lp[0] + w + 10


def draw_legend(fig, spec, edges, y0):
    used_n = []
    for n in spec["nodes"]:
        if n["type"] not in used_n:
            used_n.append(n["type"])
    used_e = []
    for e in edges:
        if e["type"] not in used_e:
            used_e.append(e["type"])
    items = []
    for t in used_n:
        items.append(("node", t, spec["legend"].get(t) or NODE_TYPES[t][3]))
    for t in used_e:
        items.append(("edge", t, spec["legend"].get(t) or EDGE_TYPES[t][3]))
    if any(n["attrs"].get("step") for n in spec["nodes"]):
        items.append(("badge", "step", spec["legend"].get("step") or "Step number (order in the source text)"))
    if any(n.get("basis") == "I" for n in spec["nodes"] + spec["edges"]):
        items.append(("node", "inferred", "Dashed outline / short-dash line: inferred, see content map"))
    x, y = 18, y0 + 12
    fig.add("legend", "legend", "text", x=x, y=y, lines=["Legend"], fs=FS_LEGEND, color="#111111", weight="bold",
            anchor="start")
    x0 = x + 44
    x = x0
    rowh = 16
    for kind, t, text in items:
        w = 30 + tw(text, FS_LEGEND) + 16
        if x + w > fig.W - 12 and x > x0:
            x = x0
            y += rowh
        oid = f"legend-{kind}-{t}"
        if kind == "node":
            if t == "inferred":
                fig.add("legend", oid, "rect", x=x, y=y - 8, w=22, h=11, rx=2, fill="#FFFFFF", stroke="#555555",
                        sw=1.0, dash="4 3")
            else:
                _, fill, stroke, _ = NODE_TYPES[t]
                fig.add("legend", oid, "rect", x=x, y=y - 8, w=22, h=11, rx=2, fill=fill, stroke=stroke, sw=1.0,
                        dash="")
        elif kind == "edge":
            color, sw, dash, _ = EDGE_TYPES[t]
            fig.add("legend", oid, "line", pts=[(x, y - 2.5), (x + 22, y - 2.5)], color=color, sw=sw, dash=dash,
                    arrow=True)
        else:
            fig.add("legend", oid, "circle", cx=x + 11, cy=y - 2.5, r=6, fill="#111111", stroke="#FFFFFF", sw=0.8)
            fig.add("legend", oid, "text", x=x + 11, y=y, lines=["n"], fs=7.5, color="#FFFFFF", weight="bold",
                    anchor="middle")
        fig.add("legend", oid, "text", x=x + 28, y=y, lines=[text], fs=FS_LEGEND, color="#222222", weight="normal",
                anchor="start")
        x += w
    return y + 8


# ------------------------------------------------------------------ geometry helpers

def arrow_head(p_prev, p_end, size=6.5):
    dx, dy = p_end[0] - p_prev[0], p_end[1] - p_prev[1]
    L = math.hypot(dx, dy) or 1
    ux, uy = dx / L, dy / L
    bx, by = p_end[0] - ux * size, p_end[1] - uy * size
    return [p_end, (bx - uy * size * 0.42, by + ux * size * 0.42), (bx + uy * size * 0.42, by - ux * size * 0.42)]


def shorten(pts, d):
    (x0, y0), (x1, y1) = pts[-2], pts[-1]
    L = math.hypot(x1 - x0, y1 - y0) or 1
    return pts[:-1] + [(x1 - (x1 - x0) / L * d, y1 - (y1 - y0) / L * d)]


def bounds(fig):
    xs, ys = [], []
    for p in fig.prims:
        k = p["kind"]
        if k in ("line", "poly"):
            xs += [q[0] for q in p["pts"]]
            ys += [q[1] for q in p["pts"]]
        elif k == "rect":
            xs += [p["x"], p["x"] + p["w"]]
            ys += [p["y"], p["y"] + p["h"]]
        elif k == "circle":
            xs += [p["cx"] - p["r"], p["cx"] + p["r"]]
            ys += [p["cy"] - p["r"], p["cy"] + p["r"]]
        elif k == "text":
            wmax = max(tw(l, p["fs"]) for l in p["lines"])
            x0 = p["x"] - (wmax / 2 if p["anchor"] == "middle" else (wmax if p["anchor"] == "end" else 0))
            xs += [x0, x0 + wmax]
            ys += [p["y"] - p["fs"], p["y"] + p["fs"] * 1.25 * (len(p["lines"]) - 1) + 3]
    return min(xs), min(ys), max(xs), max(ys)


# ------------------------------------------------------------------ SVG

def svg(fig, spec, meta, font_family):
    W, H = fig.W, fig.H
    wmm, hmm = meta["width_mm"], meta["height_mm"]
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
           f'width="{wmm:.1f}mm" height="{hmm:.1f}mm" viewBox="0 0 {W:.1f} {H:.1f}" '
           f'font-family="{escape(font_family)}">',
           f'<title>{escape(spec["header"].get("title", "figure"))}</title>',
           f'<desc>Generated by route-figure from {escape(meta["spec_file"])} (spec sha256 {meta["spec_sha"][:12]}). '
           f'Edit the spec and re-run build, or edit text/colours here directly: one group per element, '
           f'ids match the content map.</desc>',
           f'<rect id="background" x="0" y="0" width="{W:.1f}" height="{H:.1f}" fill="#FFFFFF"/>']
    layer_order = ["stages", "edges", "nodes", "labels", "legend", "annotations"]
    for layer in layer_order:
        prims = [p for p in fig.prims if p["layer"] == layer]
        if not prims:
            continue
        out.append(f'<g id="layer-{layer}" inkscape:groupmode="layer" inkscape:label="{layer}">')
        cur = None
        for p in prims:
            if p["owner"] != cur:
                if cur is not None:
                    out.append("</g>")
                cur = p["owner"]
                gid = f"{layer[:-1] if layer.endswith('s') else layer}-{cur}"
                extra = meta["attrs"].get(cur, "") if layer in ("nodes", "edges", "stages") else ""
                out.append(f'<g id="{escape(gid)}"{extra}>')
            out.append(svg_prim(p))
        if cur is not None:
            out.append("</g>")
        out.append("</g>")
    out.append("</svg>")
    # font on every <text> too: several SVG converters ignore a font set only on the root element
    ff = escape(font_family).replace('"', "'")
    return "\n".join(out).replace("<text ", f'<text font-family="{ff}" ') + "\n"


def f1(v):
    return f"{v:.2f}".rstrip("0").rstrip(".")


def svg_prim(p):
    k = p["kind"]
    if k == "rect":
        st = f' stroke="{p["stroke"]}" stroke-width="{f1(p["sw"])}"' if p["stroke"] != "none" else ' stroke="none"'
        da = f' stroke-dasharray="{p["dash"]}"' if p.get("dash") else ""
        op = f' fill-opacity="{p["opacity"]}"' if p.get("opacity") else ""
        return (f'<rect x="{f1(p["x"])}" y="{f1(p["y"])}" width="{f1(p["w"])}" height="{f1(p["h"])}" '
                f'rx="{f1(p.get("rx", 0))}" fill="{p["fill"]}"{op}{st}{da}/>')
    if k == "poly":
        pts = " ".join(f"{f1(a)},{f1(b)}" for a, b in p["pts"])
        da = f' stroke-dasharray="{p["dash"]}"' if p.get("dash") else ""
        return f'<polygon points="{pts}" fill="{p["fill"]}" stroke="{p["stroke"]}" stroke-width="{f1(p["sw"])}"{da}/>'
    if k == "circle":
        return (f'<circle cx="{f1(p["cx"])}" cy="{f1(p["cy"])}" r="{f1(p["r"])}" fill="{p["fill"]}" '
                f'stroke="{p["stroke"]}" stroke-width="{f1(p["sw"])}"/>')
    if k == "line":
        pts = p["pts"]
        body = shorten(pts, 5) if p.get("arrow") else pts
        if p.get("both"):
            body = list(reversed(shorten(list(reversed(body)), 5)))
        d = "M" + " L".join(f"{f1(a)},{f1(b)}" for a, b in body)
        da = f' stroke-dasharray="{p["dash"]}"' if p.get("dash") else ""
        s = (f'<path d="{d}" fill="none" stroke="{p["color"]}" stroke-width="{f1(p["sw"])}"{da} '
             f'stroke-linejoin="round"/>')
        if p.get("arrow"):
            hd = arrow_head(pts[-2], pts[-1], 5 + p["sw"] * 1.2)
            s += f'<polygon class="arrowhead" points="{" ".join(f"{f1(a)},{f1(b)}" for a, b in hd)}" fill="{p["color"]}"/>'
            if p.get("both"):
                hd = arrow_head(pts[1], pts[0], 5 + p["sw"] * 1.2)
                s += f'<polygon class="arrowhead" points="{" ".join(f"{f1(a)},{f1(b)}" for a, b in hd)}" fill="{p["color"]}"/>'
        return s
    if k == "text":
        style = ""
        if p.get("weight") == "bold":
            style += ' font-weight="bold"'
        if p.get("italic"):
            style += ' font-style="italic"'
        lines = p["lines"]
        if len(lines) == 1:
            return (f'<text x="{f1(p["x"])}" y="{f1(p["y"])}" font-size="{f1(p["fs"])}" fill="{p["color"]}" '
                    f'text-anchor="{p["anchor"]}"{style}>{escape(lines[0])}</text>')
        sp = "".join(f'<tspan x="{f1(p["x"])}" dy="{0 if i == 0 else f1(p["fs"] * 1.22)}">{escape(l)}</tspan>'
                     for i, l in enumerate(lines))
        return (f'<text x="{f1(p["x"])}" y="{f1(p["y"])}" font-size="{f1(p["fs"])}" fill="{p["color"]}" '
                f'text-anchor="{p["anchor"]}"{style}>{sp}</text>')
    return ""


# ------------------------------------------------------------------ draw.io (diagrams.net) and DOT

def drawio(fig, spec):
    cells = ['<mxCell id="0"/>', '<mxCell id="1" parent="0"/>']
    shp = {"rect": "rounded=0;", "round": "rounded=1;arcSize=20;", "stadium": "rounded=1;arcSize=50;",
           "vessel": "shape=cylinder3;boundedLbl=1;size=6;", "diamond": "rhombus;", "hexagon": "shape=hexagon;perimeter=hexagonPerimeter2;size=0.12;",
           "para": "shape=parallelogram;perimeter=parallelogramPerimeter;size=0.1;"}
    for s in spec["stages"]:
        rs = [p for p in fig.prims if p["layer"] == "stages" and p["owner"] == s["id"] and p["kind"] == "rect"]
        if rs:
            r = rs[0]
            cells.append(f'<mxCell id="stage-{escape(s["id"])}" value="{escape(s["label"])}" style="rounded=1;arcSize=4;'
                         f'fillColor={r["fill"]};strokeColor=#B8C2CF;verticalAlign=top;align=left;spacingLeft=6;'
                         f'fontStyle=1;" vertex="1" parent="1"><mxGeometry x="{f1(r["x"])}" y="{f1(r["y"])}" '
                         f'width="{f1(r["w"])}" height="{f1(r["h"])}" as="geometry"/></mxCell>')
    for n in spec["nodes"]:
        if n["id"] not in fig.boxes:
            continue
        x, y, w, h = fig.boxes[n["id"]]
        shape, fill, stroke, _ = NODE_TYPES[n["type"]]
        lab = n["label"] + (f' ({n["attrs"]["step"]})' if n["attrs"].get("step") else "")
        cells.append(f'<mxCell id="node-{escape(n["id"])}" value="{escape(lab)}" style="{shp[shape]}whiteSpace=wrap;html=1;'
                     f'fillColor={fill};strokeColor={stroke};fontSize=9;" vertex="1" parent="1">'
                     f'<mxGeometry x="{f1(x)}" y="{f1(y)}" width="{f1(w)}" height="{f1(h)}" as="geometry"/></mxCell>')
    for e in spec["edges"]:
        lines = [p for p in fig.prims if p["layer"] == "edges" and p["owner"] == e["id"] and p["kind"] == "line"]
        if not lines:
            continue
        color, sw, dash, _ = EDGE_TYPES[e["type"]]
        pts = lines[0]["pts"][1:-1]
        wp = "".join(f'<mxPoint x="{f1(a)}" y="{f1(b)}"/>' for a, b in pts)
        cells.append(f'<mxCell id="edge-{escape(e["id"])}" value="{escape(e["label"])}" style="edgeStyle=orthogonalEdgeStyle;'
                     f'rounded=0;html=1;strokeColor={color};strokeWidth={sw};{"dashed=1;" if dash else ""}'
                     f'{"startArrow=block;" if e["both"] else ""}endArrow=block;fontSize=8;" edge="1" parent="1" '
                     f'source="node-{escape(e["src"])}" target="node-{escape(e["dst"])}"><mxGeometry relative="1" '
                     f'as="geometry"><Array as="points">{wp}</Array></mxGeometry></mxCell>')
    return ('<mxfile host="route-figure"><diagram id="fig" name="figure"><mxGraphModel dx="800" dy="600" grid="1" '
            f'gridSize="10" page="1" pageWidth="{int(fig.W)}" pageHeight="{int(fig.H)}"><root>' + "".join(cells) +
            "</root></mxGraphModel></diagram></mxfile>\n")


def dot(spec):
    rd = "TB" if spec["header"]["direction"] == "TB" else "LR"
    out = [f'digraph figure {{ rankdir={rd}; node [fontname="Helvetica", fontsize=10]; edge [fontsize=8];']
    gshape = {"rect": "box", "round": "box", "stadium": "box", "vessel": "cylinder", "diamond": "diamond",
              "hexagon": "hexagon", "para": "parallelogram"}
    for s in spec["stages"]:
        out.append(f'subgraph "cluster_{s["id"]}" {{ label="{s["label"]}"; style=rounded;')
        for n in spec["nodes"]:
            if n["attrs"].get("stage") == s["id"]:
                out.append(f'"{n["id"]}";')
        out.append("}")
    for n in spec["nodes"]:
        shape, fill, stroke, _ = NODE_TYPES[n["type"]]
        out.append(f'"{n["id"]}" [label="{n["label"].replace(chr(34), chr(39))}", shape={gshape[shape]}, '
                   f'style="filled{",rounded" if shape in ("round", "stadium") else ""}", fillcolor="{fill}", color="{stroke}"];')
    for e in spec["edges"]:
        color, sw, dash, _ = EDGE_TYPES[e["type"]]
        out.append(f'"{e["src"]}" -> "{e["dst"]}" [label="{e["label"].replace(chr(34), chr(39))}", color="{color}"'
                   f'{", style=dashed" if dash else ""}{", dir=both" if e["both"] else ""}];')
    out.append("}")
    return "\n".join(out) + "\n"


# ------------------------------------------------------------------ matplotlib (PNG + PDF)

def render_mpl(fig, meta, png_path, pdf_path, font_path=None, dpi=300):
    """Draw the same primitives with matplotlib. Returns (ok, info dict)."""
    import warnings
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import FancyBboxPatch, Polygon, Circle, Rectangle
    from matplotlib import font_manager
    info = {"renderer": "matplotlib " + matplotlib.__version__, "warnings": []}
    fp = None
    if font_path:
        try:
            font_manager.fontManager.addfont(font_path)
            fp = font_manager.FontProperties(fname=font_path)
            info["font"] = fp.get_name() + " (" + font_path + ")"
        except Exception as e:
            info["warnings"].append(f"font load failed: {e}")
    if fp is None:
        fp = font_manager.FontProperties(family="DejaVu Sans")
        info["font"] = "DejaVu Sans (matplotlib bundled)"
    W, H = fig.W, fig.H
    s = meta["scale"]
    win, hin = meta["width_mm"] / 25.4, meta["height_mm"] / 25.4
    results = {}
    for fonttype in (42, 3):
        matplotlib.rcParams["pdf.fonttype"] = fonttype
        matplotlib.rcParams["svg.fonttype"] = "none"
        f = plt.figure(figsize=(win, hin))
        ax = f.add_axes([0, 0, 1, 1])
        ax.set_xlim(0, W)
        ax.set_ylim(H, 0)
        ax.axis("off")
        ax.add_patch(Rectangle((0, 0), W, H, facecolor="white", edgecolor="none", zorder=0))
        z = {"stages": 1, "edges": 2, "nodes": 3, "labels": 4, "legend": 4, "annotations": 4}

        def ls(d):
            if not d:
                return "solid"
            seq = [float(v) for v in d.split()]
            return (0, tuple(v * s / max(s, 1e-6) for v in seq))
        for p in fig.prims:
            k, zz = p["kind"], z[p["layer"]]
            if k == "rect":
                bs = f"round,pad=0,rounding_size={max(p.get('rx', 0), 0.01)}"
                ax.add_patch(FancyBboxPatch((p["x"], p["y"]), p["w"], p["h"], boxstyle=bs, facecolor=p["fill"],
                                            alpha=p.get("opacity") or None,
                                            edgecolor=p["stroke"] if p["stroke"] != "none" else "none",
                                            linewidth=p["sw"] * s, linestyle=ls(p.get("dash")), zorder=zz,
                                            mutation_aspect=1))
            elif k == "poly":
                ax.add_patch(Polygon(p["pts"], closed=True, facecolor=p["fill"], edgecolor=p["stroke"],
                                     linewidth=p["sw"] * s, linestyle=ls(p.get("dash")), zorder=zz))
            elif k == "circle":
                ax.add_patch(Circle((p["cx"], p["cy"]), p["r"], facecolor=p["fill"], edgecolor=p["stroke"],
                                    linewidth=p["sw"] * s, zorder=zz + 0.5))
            elif k == "line":
                pts = p["pts"]
                body = shorten(pts, 5) if p.get("arrow") else pts
                if p.get("both"):
                    body = list(reversed(shorten(list(reversed(body)), 5)))
                ax.plot([q[0] for q in body], [q[1] for q in body], color=p["color"], linewidth=p["sw"] * s,
                        linestyle=ls(p.get("dash")), solid_joinstyle="round", zorder=zz)
                if p.get("arrow"):
                    ax.add_patch(Polygon(arrow_head(pts[-2], pts[-1], 5 + p["sw"] * 1.2), closed=True,
                                         facecolor=p["color"], edgecolor="none", zorder=zz))
                    if p.get("both"):
                        ax.add_patch(Polygon(arrow_head(pts[1], pts[0], 5 + p["sw"] * 1.2), closed=True,
                                             facecolor=p["color"], edgecolor="none", zorder=zz))
            elif k == "text":
                ha = {"middle": "center", "start": "left", "end": "right"}[p["anchor"]]
                for i, l in enumerate(p["lines"]):
                    ax.text(p["x"], p["y"] + i * p["fs"] * 1.22, l, fontproperties=fp, fontsize=p["fs"] * s,
                            color=p["color"], ha=ha, va="baseline", zorder=zz + 1,
                            fontweight=p.get("weight", "normal"), fontstyle="italic" if p.get("italic") else "normal")
        try:
            with warnings.catch_warnings(record=True) as wl:
                warnings.simplefilter("always")
                f.savefig(png_path, dpi=dpi, facecolor="white")
                f.savefig(pdf_path, facecolor="white")
            miss = [str(w.message) for w in wl if "missing" in str(w.message).lower() or "glyph" in str(w.message).lower()]
            info["missing_glyph_warnings"] = miss[:5]
            info["pdf_fonttype"] = fonttype
            plt.close(f)
            results["ok"] = True
            break
        except Exception as e:
            info["warnings"].append(f"save with fonttype {fonttype} failed: {e}")
            plt.close(f)
    return bool(results.get("ok")), info


def compose(figs, panels, merged, gap=18):
    """Stack panel figures vertically (panel letters A, B, ...) and add one shared legend + title."""
    out = Fig()
    h = merged["header"]
    W = max(f.W for f in figs)
    y = 34 if h.get("title") else 8
    for f, p in zip(figs, panels):
        dx = (W - f.W) / 2
        for q in f.prims:
            q = dict(q)
            for k in ("x", "cx"):
                if k in q:
                    q[k] += dx
            for k in ("y", "cy"):
                if k in q:
                    q[k] += y
            if "pts" in q:
                q["pts"] = [(a + dx, b + y) for a, b in q["pts"]]
            out.prims.append(q)
        for k, v in f.boxes.items():
            out.boxes[k] = (v[0] + dx, v[1] + y, v[2], v[3])
        letter = p["letter"]
        out.add("annotations", f"panel-{letter}", "text", x=10, y=y + 12, lines=[letter], fs=13, color="#111111",
                weight="bold", anchor="start")
        if p.get("title"):
            out.add("annotations", f"panel-{letter}", "text", x=28, y=y + 12, lines=[p["title"]], fs=9.5,
                    color="#333333", weight="bold", anchor="start")
        y += f.H + gap
    out.W = W
    edges = [e for e in merged["edges"]]
    legend_y = draw_legend(out, merged, edges, y - gap + 4)
    if h.get("title"):
        out.add("annotations", "title", "text", x=W / 2, y=14 + FS_TITLE, lines=wrap(h["title"], FS_TITLE, W - 28)[:2],
                fs=FS_TITLE, color="#111111", weight="bold", anchor="middle")
    out.H = legend_y + 14
    return out


def route_lr(fig, edges, back, elabel):
    """Edge routing for the row-wrapped LR layout: adjacent columns get an elbow in the column gap; every other
    edge leaves its source to the right, runs in a horizontal lane under a row, and enters its target from the left,
    so no segment crosses a node."""
    B, L = fig.boxes, fig.lr
    side_lists = {}
    for e in edges:
        k = L["kinds"][e["id"]]
        if k == "vert":
            a, b = ("bottom", "top") if B[e["src"]][1] < B[e["dst"]][1] else ("top", "bottom")
        elif k == "adjback":
            a, b = "left", "right"
        else:
            a, b = "right", "left"
        e["_sides"] = (a, b)
        side_lists.setdefault((e["src"], a), []).append((e, e["dst"]))
        side_lists.setdefault((e["dst"], b), []).append((e, e["src"]))
    pt = {}
    for (nid, side), lst in side_lists.items():
        x, y, w, h = B[nid]
        if side in ("left", "right"):
            lst.sort(key=lambda t: (B[t[1]][1] + B[t[1]][3] / 2, t[0]["id"]))
        else:
            lst.sort(key=lambda t: B[t[1]][0])
        for j, (e, other) in enumerate(lst):
            f = (j + 1) / (len(lst) + 1)
            pt[(e["id"], nid)] = {"left": (x, y + h * f), "right": (x + w, y + h * f), "top": (x + w * f, y),
                                  "bottom": (x + w * f, y + h)}[side]
    gap_off = {}
    lane_idx = {}
    for r_, ids_ in L["lanes"].items():
        for k, eid in enumerate(ids_):
            lane_idx[(r_, eid)] = k

    def lane_y(r_, eid):
        k = lane_idx[(r_, eid)]
        if r_ < 0:
            return L["row_y"][0][0] - 10 - 9 * k
        ry, rh = L["row_y"][r_]
        lab = any(elabel[x] for x in L["lanes"][r_])
        return ry + rh + 12 + 9 * k + (FS_EDGE * 1.3 * min(k, 3) if lab else 0)
    up_k = [0]

    def gx_after(c, key):
        n = gap_off.get(("a", c), 0)
        gap_off[("a", c)] = n + 1
        g = L["gaps"][c] if c < len(L["gaps"]) else 24
        return L["x_right"][c] + min(10 + 6 * n, g / 2)

    def gx_before(c):
        n = gap_off.get(("b", c), 0)
        gap_off[("b", c)] = n + 1
        row = L["rows"][L["row_of_col"][c]]
        g = L["gaps"][c - 1] if row[0] != c else 22
        return L["x_left"][c] - min(10 + 6 * n, g / 2)
    for e in edges:
        s_, d_ = e["src"], e["dst"]
        p0, p1 = pt[(e["id"], s_)], pt[(e["id"], d_)]
        k = L["kinds"][e["id"]]
        lab = elabel[e["id"]]
        if k == "adj":
            if abs(p0[1] - p1[1]) < 0.5:
                pts = [p0, p1]
                lp = ((p0[0] + p1[0]) / 2, p0[1] - 3 - FS_EDGE * 1.25 * (len(lab) - 1))
            else:
                mx = gx_after(L["rank"][s_], e["id"])
                pts = [p0, (mx, p0[1]), (mx, p1[1]), p1]
                lp = ((mx + p1[0]) / 2, p1[1] - 3 - FS_EDGE * 1.25 * (len(lab) - 1))
            anchor = "middle"
        elif k == "vert":
            pts = [p0, p1]
            lp = (p0[0] + 5, (p0[1] + p1[1]) / 2 + 3)
            anchor = "start"
        elif k == "adjback":  # return to the neighbouring column: short elbow in the same gap, no long lane
            if abs(p0[1] - p1[1]) < 0.5:
                pts = [p0, p1]
            else:
                mx = gx_after(L["rank"][d_], e["id"])
                pts = [p0, (mx, p0[1]), (mx, p1[1]), p1]
            lp = ((p0[0] + p1[0]) / 2, max(p0[1], p1[1]) + FS_EDGE + 3)
            anchor = "middle"
        elif k == "up":
            rs, rd = L["rown"][s_], L["rown"][d_]
            ly1, ly2 = lane_y(rs, e["id"]), lane_y(rd - 1, e["id"])
            gs = gx_after(L["rank"][s_], e["id"])
            gd = gx_before(L["rank"][d_])
            xm = L["x_margin"] + 6 * up_k[0]
            up_k[0] += 1
            pts = [p0, (gs, p0[1]), (gs, ly1), (xm, ly1), (xm, ly2), (gd, ly2), (gd, p1[1]), p1]
            lp = ((gs + xm) / 2, ly1 - 2.5)
            anchor = "middle"
        else:
            rs = L["rown"][s_]
            gd = gx_before(L["rank"][d_])
            direct = None
            if rs == L["rown"][d_] and L["rank"][d_] > L["rank"][s_]:
                # skip edge in one row: go straight if the corridor at the source height is free of nodes
                def free(x0, y0, x1, y1):
                    xa, xb, ya, yb = min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1)
                    return not any(k not in (s_, d_) and bx < xb - 0.5 and xa < bx + bw - 0.5 and
                                   by - 3 < yb and ya < by + bh + 3 for k, (bx, by, bw, bh) in B.items())
                for yy in (p0[1], p1[1]):
                    if free(p0[0] + 1, yy, gd, yy) and free(gd, min(yy, p1[1]), gd, max(yy, p1[1])) and \
                            free(p0[0] + 1, p0[1], p0[0] + 1, yy):
                        direct = yy
                        break
            if direct is not None:
                if abs(direct - p0[1]) < 0.5:
                    pts = [p0, (gd, p0[1]), (gd, p1[1]), p1] if abs(p0[1] - p1[1]) > 0.5 else [p0, p1]
                else:
                    gs = gx_after(L["rank"][s_], e["id"])
                    pts = [p0, (gs, p0[1]), (gs, direct), (p1[0], direct)] if abs(direct - p1[1]) < 0.5 else \
                        [p0, (gs, p0[1]), (gs, direct), (gd, direct), (gd, p1[1]), p1]
                lp = ((p0[0] + gd) / 2, direct - 3)
            else:
                ly = lane_y(rs, e["id"])
                gs = gx_after(L["rank"][s_], e["id"])
                pts = [p0, (gs, p0[1]), (gs, ly), (gd, ly), (gd, p1[1]), p1]
                lp = ((gs + gd) / 2, ly - 2.5)
            anchor = "middle"
        color, sw, dash, _ = EDGE_TYPES[e["type"]]
        fig.add("edges", e["id"], "line", pts=pts, color=color, sw=sw, dash=dash or ("3 2" if e.get("basis") == "I" else ""), arrow=True, both=e["both"])
        if lab:
            w = max(tw(l, FS_EDGE) for l in lab) + 4
            hh = len(lab) * FS_EDGE * 1.25 + 2
            bx = lp[0] - (w / 2 if anchor == "middle" else 2)
            fig.add("edges", e["id"], "rect", x=bx, y=lp[1] - FS_EDGE - 1, w=w, h=hh, rx=1.5, fill="#FFFFFF",
                    stroke="none", sw=0, dash="", opacity=0.92)
            fig.add("edges", e["id"], "text", x=lp[0], y=lp[1], lines=lab, fs=FS_EDGE,
                    color=color if color != "#8C8C8C" else "#555555", weight="normal", anchor=anchor, italic=False)


def route_tb(fig, spec, edges, elabel, stage_of, stage_ids):
    """Stage-to-stage edges in route mode. Forward: leave the source downwards (or sideways when another node of
    its band sits below it), cross in the gap above the target band, enter the target from the top (or from the
    left when a node of its band sits above it). Backward (feedback to an earlier stage): leave right, run up a
    lane on the right margin, then enter the target the same way."""
    B = fig.boxes
    right_x = max(b[0] + b[2] for b in B.values()) + 14 if B else 0

    def overl(a, b):
        return a[0] < b[0] + b[2] and b[0] < a[0] + a[2]

    def blocked(nid, below):
        x, y, w, h = B[nid]
        for k, b in B.items():
            if k == nid or stage_of.get(k) != stage_of.get(nid):
                continue
            if overl((x + 4, y, w - 8, h), b) and ((b[1] > y) if below else (b[1] < y)):
                return True
        return False
    ins, outs = {}, {}
    for e in edges:
        ins.setdefault(e["dst"], []).append(e)
        outs.setdefault(e["src"], []).append(e)
    for d in (ins, outs):
        for k in d:
            d[k].sort(key=lambda e: B[e["src"] if d is ins else e["dst"]][0])
    lane_n, side_n, gap_n = [0], {}, {}
    for e in edges:
        s_, d_ = e["src"], e["dst"]
        bs, bd = stage_ids.index(stage_of[s_]), stage_ids.index(stage_of[d_])
        sx, sy, sw, sh = B[s_]
        dx, dy, dw, dh = B[d_]
        band_top = fig.bands[stage_of[d_]][0]
        gk = stage_of[d_]
        gap_n[gk] = gap_n.get(gk, 0) + 1
        labs = any(elabel[x["id"]] for x in edges if stage_of[x["dst"]] == gk)
        gy = band_top - 8 - (11 if labs else 5) * ((gap_n[gk] - 1) % 4)
        j_in = ins[d_].index(e)
        j_out = outs[s_].index(e)
        forward = bd > bs
        if forward and not blocked(s_, True):
            f = (j_out + 1) / (len(outs[s_]) + 1)
            start = [(sx + sw * f, sy + sh)]
        else:
            k = side_n.get(s_, 0)
            side_n[s_] = k + 1
            cy = sy + sh * (0.5 + 0.15 * k)
            if forward:
                start = [(sx + sw, cy), (sx + sw + 8 + 5 * k, cy)]
            else:
                lane_n[0] += 1
                start = [(sx + sw, cy), (right_x + 8 * lane_n[0], cy)]
        if not blocked(d_, False):
            f = (j_in + 1) / (len(ins[d_]) + 1)
            ex = dx + dw * f
            end = [(ex, gy), (ex, dy)]
        else:
            lx = dx - 10 - 5 * j_in
            end = [(lx, gy), (lx, dy + dh / 2), (dx, dy + dh / 2)]
        pts = start + [(start[-1][0], gy)] + end
        clean = [pts[0]]
        for q in pts[1:]:
            if abs(q[0] - clean[-1][0]) > 0.01 or abs(q[1] - clean[-1][1]) > 0.01:
                clean.append(q)
        color, sw_, dash, _ = EDGE_TYPES[e["type"]]
        fig.add("edges", e["id"], "line", pts=clean, color=color, sw=sw_, dash=dash or ("3 2" if e.get("basis") == "I" else ""), arrow=True, both=e["both"])
        lab = elabel[e["id"]]
        if lab:
            if forward:
                lp = ((start[-1][0] + end[0][0]) / 2, gy - 2.5) if abs(start[-1][0] - end[0][0]) > 40 else \
                    (start[-1][0] + 4, (start[-1][1] + gy) / 2)
                anchor = "middle" if abs(start[-1][0] - end[0][0]) > 40 else "start"
            else:
                lp, anchor = (start[-1][0] - 4, (start[-1][1] + gy) / 2), "end"
            w = max(tw(l, FS_EDGE) for l in lab) + 4
            hh = len(lab) * FS_EDGE * 1.25 + 2
            bx = lp[0] - (w / 2 if anchor == "middle" else (w - 2 if anchor == "end" else 2))
            fig.add("edges", e["id"], "rect", x=bx, y=lp[1] - FS_EDGE - 1, w=w, h=hh, rx=1.5, fill="#FFFFFF",
                    stroke="none", sw=0, dash="", opacity=0.92)
            fig.add("edges", e["id"], "text", x=lp[0], y=lp[1], lines=lab, fs=FS_EDGE,
                    color=color if color != "#8C8C8C" else "#555555", weight="normal", anchor=anchor, italic=False)
            if bx + w > fig.W - 4:
                fig.W = bx + w + 10


def nudge_labels(fig):
    """Move edge labels that overlap another label or a node box (up first, then down)."""
    taken = [(b[0], b[1], b[0] + b[2], b[1] + b[3]) for b in fig.boxes.values()]
    pr = fig.prims
    for i, p in enumerate(pr):
        if p["layer"] != "edges" or p["kind"] != "rect" or p.get("opacity") is None:
            continue
        t = pr[i + 1] if i + 1 < len(pr) and pr[i + 1]["kind"] == "text" and pr[i + 1]["owner"] == p["owner"] else None
        box = (p["x"], p["y"], p["x"] + p["w"], p["y"] + p["h"])

        def hit(b):
            return any(b[0] < q[2] - 0.5 and q[0] < b[2] - 0.5 and b[1] < q[3] - 0.5 and q[1] < b[3] - 0.5 for q in taken)
        best = 0.0
        if hit(box):
            for k in (1, -1, 2, -2, 3, -3):
                dy = -k * (p["h"] + 1)
                b2 = (box[0], box[1] + dy, box[2], box[3] + dy)
                if not hit(b2):
                    best = dy
                    break
        if best:
            p["y"] += best
            if t:
                t["y"] += best
        taken.append((p["x"], p["y"], p["x"] + p["w"], p["y"] + p["h"]))


def crossings(fig):
    """Count crossings between orthogonal segments of different edges (shared endpoints excluded)."""
    segs = []
    for p in fig.prims:
        if p["layer"] == "edges" and p["kind"] == "line":
            for a, b in zip(p["pts"], p["pts"][1:]):
                segs.append((p["owner"], a, b))
    n = 0
    for i in range(len(segs)):
        oi, a1, b1 = segs[i]
        h1 = abs(a1[1] - b1[1]) < 0.5
        for j in range(i + 1, len(segs)):
            oj, a2, b2 = segs[j]
            if oi == oj:
                continue
            h2 = abs(a2[1] - b2[1]) < 0.5
            if h1 == h2:
                continue
            hs, vs = ((a1, b1), (a2, b2)) if h1 else ((a2, b2), (a1, b1))
            y = hs[0][1]
            x = vs[0][0]
            if min(hs[0][0], hs[1][0]) + 1 < x < max(hs[0][0], hs[1][0]) - 1 and \
                    min(vs[0][1], vs[1][1]) + 1 < y < max(vs[0][1], vs[1][1]) - 1:
                n += 1
    return n


def transpose(fig, top):
    """Swap x and y of every routed primitive and node box (LR layered -> TB layered). Text keeps its orientation:
    label boxes are re-centred on the transposed anchor."""
    def T(pt):
        return (pt[1] - top + 14 + 8, pt[0] + top - 22)
    newp = []
    for p in fig.prims:
        q = dict(p)
        if q["kind"] == "line" or q["kind"] == "poly":
            q["pts"] = [T(a) for a in q["pts"]]
        elif q["kind"] == "rect":
            if q["layer"] == "edges":  # label background: keep size, move centre
                cx, cy = T((q["x"] + q["w"] / 2, q["y"] + q["h"] / 2))
                q["x"], q["y"] = cx + 4, cy - q["h"] / 2
            else:
                x, y = T((q["x"], q["y"]))
                q["x"], q["y"], q["w"], q["h"] = x, y, q["h"], q["w"]
        elif q["kind"] == "text":
            if q["layer"] == "edges":
                prev = newp[-1] if newp and newp[-1]["kind"] == "rect" and newp[-1]["owner"] == q["owner"] else None
                if prev:
                    q["anchor"] = "start"
                    q["x"] = prev["x"] + 2
                    q["y"] = prev["y"] + FS_EDGE + 1
                else:
                    q["x"], q["y"] = T((q["x"], q["y"]))
            else:
                q["x"], q["y"] = T((q["x"], q["y"]))
        elif q["kind"] == "circle":
            q["cx"], q["cy"] = T((q["cx"], q["cy"]))
        newp.append(q)
    fig.prims = newp
    fig.boxes = {k: (T((v[0], v[1]))[0], T((v[0], v[1]))[1], v[3], v[2]) for k, v in fig.boxes.items()}
    xs = [b[0] + b[2] for b in fig.boxes.values()] + [q[0] for p in fig.prims if p["kind"] == "line" for q in p["pts"]]
    xs += [p["x"] + p["w"] for p in fig.prims if p["kind"] == "rect"]
    fig.W = max(xs + [200]) + 20
