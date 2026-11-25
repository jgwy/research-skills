"""Layout and layered-SVG rendering for a verified figure model (standard library only).

Coordinates are in pt (1 pt = 1/72 in); the SVG declares its physical width in mm so journal sizing is exact.
Arrowheads, T-bars and circles are drawn as explicit paths (no SVG <marker>), because several converters
(PyMuPDF, LibreOffice) silently drop markers.
"""
import html
import math
import re

MM = 72.0 / 25.4  # pt per mm
esc = lambda s: html.escape(str(s if s is not None else ""), quote=True)

# Okabe-Ito colour-blind-safe palette (fills are lightened tints, strokes full colour)
OKABE = ["#E69F00", "#56B4E9", "#009E73", "#F0E442", "#0072B2", "#D55E00", "#CC79A7", "#999999"]
TINT = {"#E69F00": "#FBE3B3", "#56B4E9": "#CCE8F8", "#009E73": "#B3E2D5", "#F0E442": "#FAF6C6",
        "#0072B2": "#B3D4E8", "#D55E00": "#F2CFB3", "#CC79A7": "#F0D7E5", "#999999": "#E0E0E0"}

# entity type -> (shape, palette index)
TYPE_STYLE = {
    "protein": ("roundrect", 1), "enzyme": ("roundrect", 1), "receptor": ("roundrect", 4), "kinase": ("roundrect", 1),
    "transcription_factor": ("roundrect", 6), "complex": ("doublerect", 4),
    "gene": ("rect", 2), "dna": ("rect", 2), "rna": ("rect", 2), "mirna": ("rect", 2), "promoter": ("rect", 2),
    "ligand": ("ellipse", 0), "small_molecule": ("ellipse", 0), "metabolite": ("ellipse", 0), "drug": ("ellipse", 5),
    "ion": ("ellipse", 0), "compound": ("ellipse", 0), "inhibitor": ("ellipse", 5),
    "process": ("hexagon", 7), "phenotype": ("hexagon", 5), "outcome": ("hexagon", 5), "disease": ("hexagon", 5),
    "cell": ("stadium", 2), "organelle": ("stadium", 2), "tissue": ("stadium", 2), "organism": ("stadium", 2),
    "structure": ("stadium", 2), "pathogen": ("stadium", 6),
    "step": ("rect", 7), "method": ("rect", 7), "sample": ("parallelogram", 3), "data": ("parallelogram", 3),
    "measurement": ("parallelogram", 3), "condition": ("parallelogram", 3), "concept": ("roundrect", 7),
    "component": ("roundrect", 7), "material": ("roundrect", 0), "device": ("rect", 7), "other": ("roundrect", 7),
}

# relation type -> (head, dash, colour, legend text)
REL_STYLE = {
    "activates": ("arrow", None, "#000000", "activates / promotes"),
    "inhibits": ("tbar", None, "#C0392B", "inhibits / represses"),
    "activates_indirect": ("arrow", "4,2.5", "#000000", "indirect activation"),
    "inhibits_indirect": ("tbar", "4,2.5", "#C0392B", "indirect inhibition"),
    "binds": ("none", None, "#555555", "binds / interacts"),
    "converts": ("arrow", None, "#0072B2", "converts to / produces"),
    "translocates": ("arrow", "1.5,2", "#0072B2", "translocates / moves"),
    "regulates": ("circle", None, "#000000", "regulates (sign not stated)"),
    "precedes": ("arrow", None, "#555555", "precedes (step order)"),
    "causes": ("arrow", None, "#000000", "causes / leads to"),
    "associated_with": ("none", "1,2", "#777777", "associated with (no causal claim)"),
    "feedback": ("arrow", "4,2.5", "#7B3294", "feedback"),
    "measures": ("arrow", "2,2", "#009E73", "measures / reads out"),
    "input_to": ("arrow", None, "#555555", "input to"),
}
REL_ALIASES = {
    "activate": "activates", "activation": "activates", "promotes": "activates", "promote": "activates",
    "increases": "activates", "upregulates": "activates", "induces": "activates", "stimulates": "activates",
    "enhances": "activates", "phosphorylates": "activates", "->": "activates",
    "inhibit": "inhibits", "inhibition": "inhibits", "represses": "inhibits", "suppresses": "inhibits",
    "decreases": "inhibits", "downregulates": "inhibits", "blocks": "inhibits", "reduces": "inhibits",
    "-|": "inhibits", "degrades": "inhibits",
    "interacts": "binds", "binding": "binds", "interacts_with": "binds", "complexes_with": "binds", "--": "binds",
    "produces": "converts", "conversion": "converts", "synthesizes": "converts", "yields": "converts",
    "translocation": "translocates", "moves": "translocates", "transports": "translocates", "secretes": "translocates",
    "regulation": "regulates", "modulates": "regulates", "affects": "regulates",
    "then": "precedes", "next": "precedes", "flows_to": "precedes", "step": "precedes",
    "leads_to": "causes", "results_in": "causes", "correlates": "associated_with", "associated": "associated_with",
    "correlated_with": "associated_with", "indirectly_activates": "activates_indirect",
    "indirectly_inhibits": "inhibits_indirect", "reads_out": "measures", "feeds": "input_to",
}
STRUCTURAL = {"part_of", "contains", "member_of", "located_in", "includes", "subunit_of", "inside"}


def canon_rel(t):
    t = (t or "").strip().lower().replace(" ", "_").replace("-", "_") if t not in ("->", "-|", "--") else t
    if t in REL_STYLE or t in STRUCTURAL:
        return t
    return REL_ALIASES.get(t, t)


def type_style(t):
    t = (t or "other").lower().replace(" ", "_").replace("-", "_")
    return TYPE_STYLE.get(t, TYPE_STYLE["other"])


def text_width(s, size):
    """Approximate rendered width of a sans-serif string in pt (Helvetica/Arial metrics, coarse)."""
    w = 0.0
    for ch in s:
        if ch in "iljtfI.,;:!|'' ":
            w += 0.30
        elif ch in "mwMW":
            w += 0.85
        elif ch.isupper() or ch.isdigit():
            w += 0.64
        elif ord(ch) > 0x2E80:
            w += 1.0
        else:
            w += 0.53
    return w * size


def wrap(label, size, max_w):
    words = re.split(r"(?<=[\s/])", label.strip())
    lines, cur = [], ""
    for w in words:
        if not cur or text_width(cur + w, size) <= max_w:
            cur += w
        else:
            lines.append(cur.strip())
            cur = w
    if cur.strip():
        lines.append(cur.strip())
    out = []
    for ln in lines:  # hard-split single long tokens
        while text_width(ln, size) > max_w * 1.35 and len(ln) > 6:
            k = max(4, int(len(ln) * max_w / max(text_width(ln, size), 1)))
            out.append(ln[:k] + "-")
            ln = ln[k:]
        out.append(ln)
    return out or [""]


# ----------------------------------------------------------------------------------------------- layout

def _ranks(ents, rels, LR):
    ids = [e["id"] for e in ents]
    idx = {i: k for k, i in enumerate(ids)}
    succ = {i: [] for i in ids}
    for r in rels:
        if r["type"] in ("binds", "associated_with") or r["src"] not in idx or r["dst"] not in idx:
            continue
        if r["src"] != r["dst"]:
            succ[r["src"]].append(r["dst"])
    # drop back edges (DFS) so cycles/feedback do not break ranking
    color, back = {}, set()

    def dfs(u):
        color[u] = 1
        for v in succ[u]:
            if color.get(v) == 1:
                back.add((u, v))
            elif not color.get(v):
                dfs(v)
        color[u] = 2
    indeg = {i: 0 for i in ids}
    for u in ids:
        for v in succ[u]:
            indeg[v] += 1
    # start from true sources (stimuli, ligands) so feedback edges, not the forward chain, become back edges
    for i in sorted(ids, key=lambda i: (indeg[i] > 0, idx[i])):
        if not color.get(i):
            dfs(i)
    rank = {i: 0 for i in ids}
    for _ in range(len(ids)):
        changed = False
        for u in ids:
            for v in succ[u]:
                if (u, v) not in back and rank[v] < rank[u] + 1:
                    rank[v] = rank[u] + 1
                    changed = True
        if not changed:
            break
    # binds: keep partners on the same rank where possible
    for r in rels:
        if r["type"] == "binds" and r["src"] in rank and r["dst"] in rank:
            m = max(rank[r["src"]], rank[r["dst"]])
            rank[r["src"]] = rank[r["dst"]] = m
    return rank


def layout(model, cfg):
    """Assign x, y, w, h (pt) to entities and boxes to groups. Mutates model; returns canvas (W, H)."""
    ents = [e for e in model["entities"] if not e.get("removed")]
    rels = [r for r in model["relations"] if not r.get("removed")]
    groups = {g["id"]: g for g in model["groups"] if not g.get("removed")}
    fs = cfg["font_size"]
    W = cfg["width_pt"]
    margin = 8.0
    mode = cfg.get("layout", "bands")
    LR = mode.endswith("LR")
    maxw = cfg.get("node_max_w", 92.0)
    # node sizes
    for e in ents:
        lines = wrap(e["label"], fs, maxw - 10)
        e["lines"] = lines
        tw = max(text_width(l, fs) for l in lines)
        shape = type_style(e.get("type"))[0]
        pad = 14 if shape in ("ellipse", "hexagon", "parallelogram") else 9
        e["w"] = max(36.0, min(maxw + 18, tw + 2 * pad))
        e["h"] = max(18.0, len(lines) * fs * 1.2 + 8)
    rank = _ranks(ents, rels, LR)
    # top-level band for each entity
    def top(gid):
        seen = set()
        while gid and gid in groups and groups[gid].get("parent") in groups and gid not in seen:
            seen.add(gid)
            gid = groups[gid]["parent"]
        return gid if gid in groups else None
    def branch(e):
        """The band's direct child group that holds e (nested groups stay together), else e itself."""
        g, seen = e.get("group"), set()
        while g in groups and g not in seen:
            seen.add(g)
            p = groups[g].get("parent")
            if p not in groups:
                return e["id"]  # e sits directly in a top-level group
            if groups[p].get("parent") not in groups:
                return g
            g = p
        return e["id"]

    kids = {}
    for g in groups.values():
        if g.get("parent") in groups:
            kids.setdefault(g["parent"], []).append(g["id"])

    def depth_below(gid, seen=()):
        if gid in seen:
            return 0
        return max([1 + depth_below(c, seen + (gid,)) for c in kids.get(gid, [])] or [0])
    hdr_h = fs * 1.4 + 6

    band_order = []
    if mode == "bands" and groups:
        tops = [g for g in model["groups"] if not g.get("removed") and not (g.get("parent") in groups)]
        tops.sort(key=lambda g: (g.get("order", 999), model["groups"].index(g)))
        band_order = [g["id"] for g in tops]
    for e in ents:
        if e.get("pos") and not band_order:
            rank[e["id"]] = max(e["pos"][0] - 1, 0)
    # fan-out inside one band (a hub with >= 2 targets in its own band): targets go to a sub-row below the hub
    fan_targets = set()
    if band_order:
        bandof = {e["id"]: top(e.get("group")) for e in ents}
        outs = {}
        for r in rels:
            if r["type"] in ("binds", "associated_with") or r["src"] not in bandof or r["dst"] not in bandof:
                continue
            if bandof[r["src"]] == bandof[r["dst"]] and r["src"] != r["dst"]:
                outs.setdefault(r["src"], []).append(r["dst"])
        hubs = [h for h, t in outs.items() if len(set(t)) >= 2]
        for h in hubs:
            fan_targets.update(t for t in outs[h] if t not in hubs)
    rows = {}  # (band, rank) -> list of entities
    for e in ents:
        b = top(e.get("group")) if band_order else None
        bi = band_order.index(b) if b in band_order else len(band_order)
        if band_order:  # one flow row per band (left->right by rank); explicit pos=r,c gives sub-rows
            key = (bi, max(e["pos"][0] - 1, 0) if e.get("pos") else (1 if e["id"] in fan_targets else 0))
        else:
            key = (0, rank[e["id"]])
        rows.setdefault(key, []).append(e)
    ordered = [(k, rows[k]) for k in sorted(rows)]
    # order within rows: explicit col, else barycentre of predecessors (two sweeps)
    pos_x = {}
    for it in range(3):
        for k, lst in ordered:
            def bc(e):
                if e.get("pos"):
                    return e["pos"][1] * 1000.0
                ps = [pos_x[r["src"]] for r in rels if r["dst"] == e["id"] and r["src"] in pos_x]
                ps += [pos_x[r["dst"]] for r in rels if r["src"] == e["id"] and r["dst"] in pos_x and it > 0]
                return sum(ps) / len(ps) if ps else model["entities"].index(e) * 0.01 + 500
            if band_order:  # keep members of a nested group contiguous so its box encloses only them
                def sub(e):
                    return branch(e)
                grank = {}
                for e in lst:
                    k = sub(e)
                    linked = any(e["id"] in (r["src"], r["dst"]) for r in rels)
                    v = e["pos"][1] if e.get("pos") else (rank[e["id"]] if linked else 1e6)
                    grank[k] = min(grank.get(k, 1e9), v)
                lnk = {e["id"]: any(e["id"] in (r["src"], r["dst"]) for r in rels) for e in lst}
                lst.sort(key=lambda e: (grank[sub(e)] if grank[sub(e)] < 1e6 else rank[e["id"]] + 0.5, sub(e),
                                        e["pos"][1] if e.get("pos") else (rank[e["id"]] if lnk[e["id"]] else 1e5), bc(e)))
            elif it == 0 and not any(e.get("pos") for e in lst):
                lst.sort(key=lambda e: (e.get("order", 999), model["entities"].index(e)))
            else:
                lst.sort(key=bc)
            n = len(lst)
            for i, e in enumerate(lst):
                pos_x[e["id"]] = (i + 1) / (n + 1) * 1000.0
    # geometry
    gap_x, gap_y = 14.0, cfg.get("row_gap", 30.0)
    usable0 = W - 2 * margin - 16
    split = []
    for k, lst in ordered:
        cur, wsum = [], 0.0
        for e in lst:
            if cur and wsum + e["w"] + gap_x * 2.2 > usable0:
                # break at the last nested-group boundary in this row, so a group's members stay on one row
                cut = max([i for i in range(1, len(cur)) if branch(cur[i]) != branch(cur[i - 1])] or [len(cur)])
                split.append((k, cur[:cut]))
                cur = cur[cut:]
                wsum = sum(x["w"] + gap_x * 2.2 for x in cur)
            cur.append(e)
            wsum += e["w"] + gap_x * 2.2
        if cur:
            split.append((k, cur))
    ordered = split
    # a subtitle that overflows even at its smallest size (0.85 x body) continues on extra lines (separate <text>s)
    sub_avail = W - 14 - (fs * 1.6 if cfg.get("panel") else 0)
    cfg["_sub_lines"] = []
    if cfg.get("subtitle") and text_width(cfg["subtitle"], fs * 0.85) > sub_avail:
        cfg["_sub_lines"] = wrap(cfg["subtitle"], fs * 0.85, sub_avail)
    # a title that does not fit even at the floor size (body size) continues on extra lines (separate <text>s)
    cfg["_title_lines"] = []
    if cfg.get("title") and text_width(cfg["title"], fs * 1.0) * 1.12 > sub_avail:
        cfg["_title_lines"] = wrap(cfg["title"], fs * 1.0 * 1.12, sub_avail)
    cfg["_title_extra"] = max(0, len(cfg["_title_lines"]) - 1) * fs * 1.2
    title_h = (fs * 1.7 + 6 if cfg.get("title") else 0) + (fs * 1.3 if cfg.get("subtitle") else 0) \
        + max(0, len(cfg["_sub_lines"]) - 1) * fs * 1.05 + cfg["_title_extra"]
    y = margin + title_h + cfg.get("panel_label_h", 0)
    band_extent = {}
    band_extra = {}
    seen_branches = set()
    prev_band = None
    usable = W - 2 * margin - 16
    for k, lst in ordered:
        band = k[0]
        if band_order and band != prev_band:
            y += (fs * 1.4 + 10) if prev_band is None else (fs * 1.4 + 18)
            if band < len(band_order) and depth_below(band_order[band]):
                ex = depth_below(band_order[band]) * (hdr_h + 2)  # room for nested group titles
                y += ex
                band_extra[band_order[band]] = ex
        elif band_order and band == prev_band:
            # a later row of the same band that opens nested groups needs their stacked title rows above it
            opened = {branch(e) for e in lst if branch(e) in groups} - seen_branches
            if opened:
                need = max((hdr_h + 2) * (1 + depth_below(g)) for g in opened) + 6
                y += max(0.0, need - gap_y)
        seen_branches.update(branch(e) for e in lst if branch(e) in groups)
        rh = max(e["h"] for e in lst)
        total = sum(e["w"] for e in lst) + gap_x * (len(lst) - 1)
        scale = 1.0
        if total > usable:  # shrink widths, then wrap more
            scale = usable / total
            for e in lst:
                e["w"] *= scale
                lines = wrap(e["label"], fs, e["w"] - 8)
                e["lines"] = lines
                e["h"] = max(e["h"], len(lines) * fs * 1.2 + 8)
            rh = max(e["h"] for e in lst)
            total = usable
        slot = usable / len(lst)
        cxs = [margin + 8 + slot * (i + 0.5) if len(lst) > 1 else W / 2 for i in range(len(lst))]
        # a labelled edge between row neighbours needs room for its label pill on the line itself:
        # if equal slots leave too little, widen that gap and take the room from the others
        if len(lst) > 1:
            need = []
            for i in range(len(lst) - 1):
                a_id, b_id = lst[i]["id"], lst[i + 1]["id"]
                tws = [text_width(r["label"], fs * 0.85) + 4 for r in rels
                       if r.get("label") and {r["src"], r["dst"]} == {a_id, b_id}]
                need.append(max([gap_x * 2.0] + [t + 16 for t in tws]))
            have = [cxs[i + 1] - cxs[i] - (lst[i]["w"] + lst[i + 1]["w"]) / 2 for i in range(len(lst) - 1)]
            if any(h < n - 0.5 for h, n in zip(have, need)):
                # push the two sides of each short gap apart (nodes stay near their slots), then fit the row
                c2 = list(cxs)
                for i in range(len(lst) - 1):
                    d = need[i] - (c2[i + 1] - c2[i] - (lst[i]["w"] + lst[i + 1]["w"]) / 2)
                    if d > 0:
                        c2 = [c - d / 2 if j <= i else c + d / 2 for j, c in enumerate(c2)]
                x0, x1 = margin + 8, margin + 8 + usable
                lo, hi = c2[0] - lst[0]["w"] / 2, c2[-1] + lst[-1]["w"] / 2
                if hi - lo <= x1 - x0:
                    sh = (x0 - lo) if lo < x0 else ((x1 - hi) if hi > x1 else 0.0)
                    cxs = [c + sh for c in c2]
        for i, e in enumerate(lst):
            cx = cxs[i]
            e["x"], e["y"] = cx - e["w"] / 2, y + (rh - e["h"]) / 2
        if band_order and band is not None and band < len(band_order):
            b = band_order[band]
            lo, hi = band_extent.get(b, (y, y + rh))
            band_extent[b] = (min(lo, y), max(hi, y + rh))
        y += rh + gap_y
        prev_band = band
    # group boxes: top-level bands span the width; nested groups wrap their members
    members = {}
    for e in ents:
        g = e.get("group")
        while g and g in groups:
            members.setdefault(g, []).append(e)
            g = groups[g].get("parent") if groups[g].get("parent") != g else None
    for gid, g in groups.items():
        mem = members.get(gid, [])
        if gid in band_extent:
            lo, hi = band_extent[gid]
            ex = band_extra.get(gid, 0)
            g["box"] = (margin, lo - fs * 1.4 - 6 - ex, W - 2 * margin, hi - lo + fs * 1.4 + 14 + ex)
        elif mem:
            dpt = depth_below(gid)
            x0 = min(e["x"] for e in mem) - 8 - 5 * dpt
            x1 = max(e["x"] + e["w"] for e in mem) + 8 + 5 * dpt
            y0 = min(e["y"] for e in mem) - hdr_h - (hdr_h + 2) * dpt
            y1 = max(e["y"] + e["h"] for e in mem) + 7 + 4 * dpt
            g["box"] = (x0, y0, x1 - x0, y1 - y0)
        else:
            g["box"] = None
    # outer boxes must enclose their descendants' boxes (nested padding can exceed the member extent)
    for _ in range(3):
        for g in groups.values():
            p = g.get("parent")
            if g.get("box") and p in groups and groups[p].get("box"):
                x, y0b, w, h = groups[p]["box"]
                cx0, cy0, cw, ch = g["box"]
                nx0, ny0 = min(x, cx0 - 5), min(y0b, cy0 - 5)
                nx1, ny1 = max(x + w, cx0 + cw + 5), max(y0b + h, cy0 + ch + 5)
                groups[p]["box"] = (nx0, ny0, nx1 - nx0, ny1 - ny0)
    H = y - gap_y + 14
    model["_content"] = (W, H)
    model["_fs"] = fs
    for g in groups.values():
        if g.get("box"):
            H = max(H, g["box"][1] + g["box"][3] + 6)
    return W, H


# ----------------------------------------------------------------------------------------------- geometry

def _border_point(e, tx, ty):
    cx, cy = e["x"] + e["w"] / 2, e["y"] + e["h"] / 2
    dx, dy = tx - cx, ty - cy
    if dx == 0 and dy == 0:
        return cx, cy
    shape = type_style(e.get("type"))[0]
    if shape == "ellipse":
        a, b = e["w"] / 2, e["h"] / 2
        t = 1.0 / math.sqrt((dx / a) ** 2 + (dy / b) ** 2)
        return cx + dx * t, cy + dy * t
    sx = (e["w"] / 2) / abs(dx) if dx else 1e9
    sy = (e["h"] / 2) / abs(dy) if dy else 1e9
    t = min(sx, sy)
    return cx + dx * t, cy + dy * t


def _seg_rect(x1, y1, x2, y2, r, pad=2.0):
    """Does segment (x1,y1)-(x2,y2) intersect rectangle r=(x,y,w,h)?"""
    rx0, ry0, rx1, ry1 = r[0] - pad, r[1] - pad, r[0] + r[2] + pad, r[1] + r[3] + pad
    t0, t1 = 0.0, 1.0
    dx, dy = x2 - x1, y2 - y1
    for p, q in ((-dx, x1 - rx0), (dx, rx1 - x1), (-dy, y1 - ry0), (dy, ry1 - y1)):
        if p == 0:
            if q < 0:
                return False
        else:
            t = q / p
            if p < 0:
                t0 = max(t0, t)
            else:
                t1 = min(t1, t)
            if t0 > t1:
                return False
    return True


def _bez_pts(p0, c, p1, n=16):
    return [((1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * c[0] + t * t * p1[0],
             (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * c[1] + t * t * p1[1]) for t in [i / n for i in range(n + 1)]]


def route(model):
    """Straight edges unless they cross another node; then a quadratic curve bent to the freer side."""
    ents = {e["id"]: e for e in model["entities"] if not e.get("removed")}
    pair_count = {}
    for r in model["relations"]:
        if r.get("removed") or r["src"] not in ents or r["dst"] not in ents:
            r["path"] = None
            continue
        a, b = ents[r["src"]], ents[r["dst"]]
        key = tuple(sorted((a["id"], b["id"])))
        pair_count[key] = pair_count.get(key, 0) + 1
        k = pair_count[key] - 1
        acx, acy = a["x"] + a["w"] / 2, a["y"] + a["h"] / 2
        bcx, bcy = b["x"] + b["w"] / 2, b["y"] + b["h"] / 2
        others = [(o["x"], o["y"], o["w"], o["h"]) for o in ents.values() if o["id"] not in (a["id"], b["id"])]
        fs = model.get("_fs", 7.0)
        titles = []  # group titles are soft obstacles: an edge through a title hides its text
        for g in model.get("groups", []):
            if g.get("box") and not g.get("removed"):
                gx, gy, gw, gh = g["box"]
                titles.append((gx + 4, gy + 2, 12 + text_width(g.get("label", ""), fs * 0.95), fs * 1.3))
        best = None
        L = math.hypot(bcx - acx, bcy - acy) or 1.0
        nx, ny = -(bcy - acy) / L, (bcx - acx) / L
        recip = sum(1 for r2 in model["relations"] if not r2.get("removed") and r2 is not r and
                    {r2["src"], r2["dst"]} == {a["id"], b["id"]})
        if recip:  # reciprocal pair: a positive offset bends A->B and B->A to opposite sides
            offsets = [0.18, 0.3, 0.45, 0.65]
        else:
            offsets = [0.0, 0.25, -0.25, 0.45, -0.45, 0.7, -0.7] if k == 0 else [0.22 * (1 if k % 2 else -1) * (1 + k // 2)]
        if a["id"] == b["id"]:
            offsets = [None]
        for off in offsets:
            if off is None:  # self loop
                x0, y0 = a["x"] + a["w"], a["y"] + a["h"] * 0.3
                pts = [(x0, y0), (x0 + 22, y0 - 10), (x0 + 22, y0 + a["h"] * 0.5), (x0, a["y"] + a["h"] * 0.7)]
                best = (0, pts, None, 0)
                break
            cx, cy = (acx + bcx) / 2 + nx * L * off, (acy + bcy) / 2 + ny * L * off
            p0 = _border_point(a, cx if off else bcx, cy if off else bcy)
            p1 = _border_point(b, cx if off else acx, cy if off else acy)
            pts = [p0, p1] if not off else _bez_pts(p0, (cx, cy), p1)
            hits = sum(1 for o in others if any(_seg_rect(*pts[i], *pts[i + 1], o) for i in range(len(pts) - 1)))
            nh = hits
            if off:  # straight edges stay straight; among bent candidates prefer the one clear of group titles
                hits += 0.09 * sum(1 for o in titles if any(_seg_rect(*pts[i], *pts[i + 1], o, 0.5) for i in range(len(pts) - 1)))
            CW, CH = model.get("_content", (1e9, 1e9))
            if any(px < 2 or py < 2 or px > CW - 2 or py > CH - 4 for px, py in pts):
                hits += 5
            if best is None or hits < best[0]:
                best = (hits, pts, (cx, cy) if off else None, nh)
            if hits == 0:
                break
            if off == offsets[-1] and best[0] >= 1 and len(offsets) < 12 and not recip and k == 0:
                offsets += [0.12, -0.12, 0.35, -0.35, 0.55, -0.55, 0.9, -0.9]  # finer bends before crossing a node
        _, r["path"], r["ctrl"], r["node_hits"] = best
    return model


def _head(r, pts, lw, color):
    head = REL_STYLE.get(r["type"], REL_STYLE["activates"])[0]
    (x1, y1), (x2, y2) = pts[-2], pts[-1]
    L = math.hypot(x2 - x1, y2 - y1) or 1.0
    ux, uy = (x2 - x1) / L, (y2 - y1) / L
    px, py = -uy, ux
    s = 4.2 + lw
    if head == "arrow":
        bx, by = x2 - ux * s * 1.5, y2 - uy * s * 1.5
        return (f'<path d="M{x2:.2f},{y2:.2f} L{bx + px * s * 0.6:.2f},{by + py * s * 0.6:.2f} '
                f'L{bx - px * s * 0.6:.2f},{by - py * s * 0.6:.2f} Z" fill="{color}" stroke="none"/>'), s * 1.3
    if head == "tbar":
        x2, y2 = x2 - ux * 2.5, y2 - uy * 2.5  # keep the bar clear of the target's fill
        return (f'<path d="M{x2 + px * s:.2f},{y2 + py * s:.2f} L{x2 - px * s:.2f},{y2 - py * s:.2f}" '
                f'stroke="{color}" stroke-width="{lw * 1.6:.2f}" fill="none"/>'), 2.5
    if head == "circle":
        cx, cy = x2 - ux * s * 0.55, y2 - uy * s * 0.55
        return f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="{s * 0.5:.2f}" fill="#FFFFFF" stroke="{color}" stroke-width="{lw:.2f}"/>', s
    return "", 0.0


def dash_d(pts, pattern):
    """Explicit dashed polyline as one path of sub-paths (renderer-independent; PyMuPDF ignores stroke-dasharray)."""
    pat = [float(x) for x in re.split(r"[ ,]+", pattern) if x]
    if not pat:
        return "M" + " L".join(f"{p:.2f},{q:.2f}" for p, q in pts)
    out, k, left, on = [], 0, pat[0], True
    for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
        L = math.hypot(x2 - x1, y2 - y1)
        pos = 0.0
        while pos < L - 1e-6:
            step = min(left, L - pos)
            a = (x1 + (x2 - x1) * pos / L, y1 + (y2 - y1) * pos / L)
            b = (x1 + (x2 - x1) * (pos + step) / L, y1 + (y2 - y1) * (pos + step) / L)
            if on:
                out.append(f"M{a[0]:.2f},{a[1]:.2f} L{b[0]:.2f},{b[1]:.2f}")
            pos += step
            left -= step
            if left <= 1e-6:
                k = (k + 1) % len(pat)
                left, on = pat[k], not on
    return " ".join(out)


def _label_pos(r, pts, model, fs):
    """Point on the relation path whose label box overlaps no entity and no placed label (else the midpoint)."""
    tw = text_width(r["label"], fs * 0.85) + 4
    placed = model.setdefault("_label_boxes", [])
    boxes = [(e["x"], e["y"], e["w"], e["h"]) for e in model["entities"] if not e.get("removed") and "x" in e] + placed
    for g in model.get("groups", []):  # keep relation labels off group titles
        if g.get("box") and not g.get("removed"):
            x, y, w, h = g["box"]
            boxes.append((x, y, text_width(g["label"], fs * 0.95) + 14 + (fs * 1.4 if g.get("panel") else 0), fs * 1.4 + 4))
    res = _label_pos0(r, pts, boxes, fs, tw)
    CW = model.get("_content", (1e9, 1e9))[0]  # keep the whole pill on the canvas
    res = (min(max(res[0], tw / 2 + 4), CW - tw / 2 - 4), res[1])
    placed.append((res[0] - tw / 2 - 1, res[1] - fs * 0.6 - 1, tw + 2, fs * 1.2 + 2))
    return res


def _label_pos0(r, pts, boxes, fs, tw):
    if len(pts) == 2:
        pts = [(pts[0][0] + (pts[1][0] - pts[0][0]) * t, pts[0][1] + (pts[1][1] - pts[0][1]) * t) for t in [i / 16 for i in range(17)]]
    n = len(pts) - 1
    order = sorted(range(2, n - 1), key=lambda i: abs(i - n / 2)) or [n // 2]
    for i in order:
        mx, my = pts[i]
        lb = (mx - tw / 2 - 1, my - fs * 0.6 - 1, tw + 2, fs * 1.2 + 2)
        if not any(lb[0] < b[0] + b[2] and b[0] < lb[0] + lb[2] and lb[1] < b[1] + b[3] and b[1] < lb[1] + lb[3] for b in boxes):
            return mx, my
    for dx in (tw / 2 + 6, -tw / 2 - 6):  # beside the midpoint
        mx, my = pts[n // 2][0] + dx, pts[n // 2][1]
        lb = (mx - tw / 2, my - fs * 0.6, tw, fs * 1.2)
        if not any(lb[0] < b[0] + b[2] and b[0] < lb[0] + lb[2] and lb[1] < b[1] + b[3] and b[1] < lb[1] + lb[3] for b in boxes):
            return mx, my
    r["label_overlap"] = True
    return pts[n // 2]


def _badge(e, fs, lw):
    """Small pill under the node for a stated modification / site / value (e.g. pS473, 2.5-fold)."""
    if not e.get("mod"):
        return ""
    t = e["mod"]
    bw = text_width(t, fs * 0.75) + 6
    bx, by = e["x"] + e["w"] / 2 - bw / 2, e["y"] + e["h"] - fs * 0.45
    return (f'<g id="badge-{esc(e["id"])}"><rect x="{bx:.2f}" y="{by:.2f}" width="{bw:.2f}" height="{fs * 0.95:.2f}" '
            f'rx="{fs * 0.47:.2f}" ry="{fs * 0.47:.2f}" fill="#FFFFFF" stroke="#666666" stroke-width="{lw * 0.6:.2f}"/>'
            f'<text x="{bx + bw / 2:.2f}" y="{by + fs * 0.72:.2f}" text-anchor="middle" font-size="{fs * 0.75:.2f}">{esc(t)}</text></g>')


def _shape(e, fill, stroke, lw):
    x, y, w, h = e["x"], e["y"], e["w"], e["h"]
    shape = type_style(e.get("type"))[0]
    a = f'fill="{fill}" stroke="{stroke}" stroke-width="{lw:.2f}"'
    if shape == "roundrect":
        rr = min(5.0, h / 2.5, w / 2.5)
        return f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" rx="{rr:.2f}" ry="{rr:.2f}" {a}/>'
    if shape == "rect":
        return f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" {a}/>'
    if shape == "doublerect":
        rr = min(5.0, h / 2.5, w / 2.5)
        return (f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" rx="{rr:.2f}" ry="{rr:.2f}" {a}/>'
                f'<rect x="{x + 2:.2f}" y="{y + 2:.2f}" width="{w - 4:.2f}" height="{h - 4:.2f}" rx="{max(rr - 1, 0):.2f}" ry="{max(rr - 1, 0):.2f}" '
                f'fill="none" stroke="{stroke}" stroke-width="{lw * 0.6:.2f}"/>')
    if shape == "ellipse":
        return f'<ellipse cx="{x + w / 2:.2f}" cy="{y + h / 2:.2f}" rx="{w / 2:.2f}" ry="{h / 2:.2f}" {a}/>'
    if shape == "stadium":
        return f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" rx="{h / 2:.2f}" ry="{h / 2:.2f}" {a}/>'
    if shape == "hexagon":
        k = min(8.0, w / 6)
        pts = [(x + k, y), (x + w - k, y), (x + w, y + h / 2), (x + w - k, y + h), (x + k, y + h), (x, y + h / 2)]
        return '<polygon points="' + " ".join(f"{p:.2f},{q:.2f}" for p, q in pts) + f'" {a}/>'
    if shape == "parallelogram":
        k = min(7.0, w / 7)
        pts = [(x + k, y), (x + w, y), (x + w - k, y + h), (x, y + h)]
        return '<polygon points="' + " ".join(f"{p:.2f},{q:.2f}" for p, q in pts) + f'" {a}/>'
    return f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" {a}/>'


def group_style(g, depth):
    """Compartment-aware look: membranes as lipid-bilayer bands, nucleus double-bordered, extracellular open."""
    t = ((g.get("kind") or "") + " " + g.get("label", "")).lower()
    if re.search(r"\bmembrane\b|bilayer", t) and not re.search(r"nuclear (envelope|membrane)", t):
        return {"fill": "#FDF3E7", "stroke": "#E08A2E", "style": "bilayer", "text": "#9A5A16"}
    if re.search(r"\bnucle(us|i|oplasm|olus)\b|nuclear (envelope|membrane|compartment)", t):
        return {"fill": "#F6F0FA", "stroke": "#8E6BB8", "style": "double", "text": "#6A4A94"}
    if "extracellular" in t or "outside" in t or "lumen" in t or "medium" in t:
        return {"fill": "#F4F9FE", "stroke": "#9CC3E6", "style": "dashed", "text": "#3F6E99"}
    if "cytoplasm" in t or "cytosol" in t:
        return {"fill": "#FBFAF4", "stroke": "#BDB8A6", "style": "dashed", "text": "#5E5A4C"}
    if "mitochond" in t or "chloroplast" in t or "endosome" in t or "lysosome" in t or "golgi" in t or "reticulum" in t \
            or "vesicle" in t or "organelle" in t:
        return {"fill": "#EFF8F2", "stroke": "#4E9A6A", "style": "double", "text": "#2F6B45"}
    return {"fill": ["#F4F6F8", "#FFFFFF", "#F9F9F9"][depth % 3], "stroke": "#8C8C8C", "style": "solid", "text": "#444444"}


def diverging(v, m):
    """Blue-white-red colour for value v on a symmetric scale [-m, m] (RdBu, colour-blind tolerant)."""
    stops = [(-1, (33, 102, 172)), (-0.5, (146, 197, 222)), (0, (247, 247, 247)), (0.5, (244, 165, 130)), (1, (178, 24, 43))]
    t = max(-1.0, min(1.0, v / m if m else 0.0))
    for (a, ca), (b, cb) in zip(stops, stops[1:]):
        if a <= t <= b:
            f = (t - a) / (b - a)
            return "#%02X%02X%02X" % tuple(int(round(ca[i] + (cb[i] - ca[i]) * f)) for i in range(3))
    return "#F7F7F7"


def entity_colors(model, cfg):
    """Fill/stroke per entity: data-driven category colours if a data mapping exists, else by entity type."""
    cmap = model.get("category_colors") or {}
    out = {}
    for e in model["entities"]:
        if e.get("color"):
            out[e["id"]] = (e["color"], "#333333")
            continue
        cont = model.get("continuous")
        if cont:
            if e.get("value") is not None:
                out[e["id"]] = (diverging(e["value"] - cont.get("center", 0), cont["m"]), "#444444")
            else:
                out[e["id"]] = ("#FFFFFF", "#888888")
            continue
        cat = e.get("category")
        if cmap and cat in cmap:
            c = cmap[cat]
            out[e["id"]] = (TINT.get(c, c), c)
        else:
            idx = type_style(e.get("type"))[1]
            c = OKABE[idx]
            # when data categories drive fills, entities outside the table stay neutral grey so no type tint can be
            # read as a data category (the legend shows grey shape swatches in that case)
            out[e["id"]] = (TINT[c], c) if not cmap else ("#F2F2F2", "#666666")
    return out


def legend_items(model):
    used_rel = []
    for r in model["relations"]:
        if not r.get("removed") and r["type"] in REL_STYLE and r["type"] not in used_rel:
            used_rel.append(r["type"])
    used_types = []
    for e in model["entities"]:
        t = (e.get("type") or "other").lower()
        if not e.get("removed") and t not in used_types:
            used_types.append(t)
    cats = list((model.get("category_colors") or {}).items())
    return used_rel, used_types, cats


def type_groups(model, used_types, cats):
    """Entity types grouped for the legend: by shape when data drive the fills (grey swatches), else by shape AND
    colour, so every swatch shows the exact fill/stroke the nodes of those types carry."""
    by_colour = not cats and not model.get("continuous")
    out = {}
    for t in used_types:
        sh, idx = type_style(t)
        out.setdefault((sh, idx) if by_colour else sh, []).append(t)
    return list(out.values())


def render_svg(model, cfg):
    """Return (svg_text, canvas info). Layers: background, groups, relations, entities, labels, legend, annotations."""
    W, H0 = layout(model, cfg)
    route(model)
    model["_label_boxes"] = []
    fs = cfg["font_size"]
    lw = cfg.get("line_width", 0.75)
    font = cfg["font_family"]
    colors = entity_colors(model, cfg)
    used_rel, used_types, cats = legend_items(model)
    # legend block height
    tgroups = type_groups(model, used_types, cats)
    kinds = ["hdr"] + ["rel"] * len(used_rel) + (["hdr", "cbar", "blank", "nodata"] if model.get("continuous") else []) \
        + (["hdr"] + ["cat"] * len(cats) if cats else []) + ["hdr"] + ["type"] * len(tgroups)
    longest = max([text_width(REL_STYLE[t][3], fs * 0.9) for t in used_rel]
                  + [text_width(", ".join(ts), fs * 0.9) for ts in tgroups] + [80])
    col_w = min(max(110.0, longest + 40), (W - 16))
    ncol = max(1, int((W - 16) // col_w))
    rows_per = max(1, math.ceil(len(kinds) / ncol))
    while True:  # a section header never ends a column (it moves to the top of the next one)
        slots, c, r = [], 0, 0
        for k in kinds:
            if r >= rows_per or (k == "hdr" and r == rows_per - 1 and r > 0):
                c, r = c + 1, 0
            slots.append((c, r))
            r += 1
        if c < ncol or rows_per >= len(kinds):
            break
        rows_per += 1
    leg_h = (rows_per + 1) * (fs * 1.45) + fs * 1.6 + 14 if cfg.get("legend", True) else 0
    chart_svg, chart_h = "", 0.0
    if model.get("chart_svg"):
        chart_svg, chart_h = model["chart_svg"](W, H0 + leg_h)
    H = H0 + leg_h + chart_h + (fs * 1.2 + 8 if cfg.get("footnote") else 0)
    if cfg.get("height_pt") and cfg["height_pt"] > H:
        H = cfg["height_pt"]
    model["canvas"] = {"width_pt": round(W, 2), "height_pt": round(H, 2), "width_mm": round(W / MM, 2),
                       "height_mm": round(H / MM, 2), "legend_y": round(H0, 2)}
    o = []
    o.append('<?xml version="1.0" encoding="UTF-8" standalone="no"?>')
    o.append(f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
             f'version="1.1" width="{W / MM:.2f}mm" height="{H / MM:.2f}mm" viewBox="0 0 {W:.2f} {H:.2f}" '
             f'font-family="{esc(font)}" font-size="{fs}">')
    o.append(f'<title>{esc(cfg.get("title") or model.get("title") or "figure")}</title>')
    o.append(f'<desc>Generated by sci-figure-forge from {esc(cfg.get("spec_path", "figure.spec.md"))} version '
             f'{esc(cfg.get("version", 1))}. Every element id maps to content_map.csv (source id + quote). '
             f'Edit the spec and rebuild, or edit text/attributes here (layers are Inkscape layers).</desc>')
    o.append('<g id="layer-background" inkscape:groupmode="layer" inkscape:label="Background">'
             f'<rect x="0" y="0" width="{W:.2f}" height="{H:.2f}" fill="#FFFFFF"/></g>')
    # title + panel label
    o.append('<g id="layer-annotations" inkscape:groupmode="layer" inkscape:label="Panel labels and title">')
    if any(g.get("panel") for g in model["groups"]):
        cfg = dict(cfg, panel=None)  # groups carry the panel letters
    if cfg.get("panel"):
        o.append(f'<text id="panel-label-{esc(cfg["panel"])}" x="4" y="{fs * 1.5 + 2:.2f}" font-size="{fs * 1.45:.2f}" '
                 f'font-weight="bold">{esc(cfg["panel"])}</text>')
    tx0 = 8 + (fs * 1.6 if cfg.get("panel") else 0)
    avail = W - tx0 - 6  # a title wider than the canvas is set smaller (one line, floor = body size), not cut off
    ts, ss = fs * 1.3, fs * 0.95
    if cfg.get("title") and text_width(cfg["title"], ts) * 1.08 > avail:
        ts = max(fs * 1.0, ts * avail / (text_width(cfg["title"], ts) * 1.08))
    if cfg.get("subtitle") and text_width(cfg["subtitle"], ss) > avail:
        ss = max(fs * 0.85, ss * avail / text_width(cfg["subtitle"], ss))
    if cfg.get("title"):
        if cfg.get("_title_lines"):
            ts = fs * 1.0
        for i, line in enumerate(cfg.get("_title_lines") or [cfg["title"]]):
            o.append(f'<text id="figure-title{"" if i == 0 else "-" + str(i + 1)}" x="{tx0:.2f}" '
                     f'y="{fs * 1.5 + 2 + i * fs * 1.2:.2f}" font-size="{ts:.2f}" font-weight="bold">{esc(line)}</text>')
    if cfg.get("subtitle"):
        for i, line in enumerate(cfg.get("_sub_lines") or [cfg["subtitle"]]):
            o.append(f'<text id="figure-subtitle{"" if i == 0 else "-" + str(i + 1)}" x="{tx0:.2f}" '
                     f'y="{fs * 1.5 + 4 + fs * 1.3 + cfg.get("_title_extra", 0) + i * fs * 1.05:.2f}" '
                     f'font-size="{ss:.2f}" fill="#555555">{esc(line)}</text>')
    o.append("</g>")
    # groups (outer first)
    o.append('<g id="layer-groups" inkscape:groupmode="layer" inkscape:label="Groups / compartments">')
    depth = {}
    gmap = {g["id"]: g for g in model["groups"]}
    for g in model["groups"]:
        d, p, seen = 0, g.get("parent"), set()
        while p in gmap and p not in seen:
            seen.add(p)
            d += 1
            p = gmap[p].get("parent")
        depth[g["id"]] = d
    shown_panels = set()
    for g in sorted(model["groups"], key=lambda g: (g["box"][1], g["box"][0]) if g.get("box") else (0, 0)):
        if g.get("panel") in shown_panels:  # each panel letter once, on its top-most group
            g["_panel_dup"] = True
        elif g.get("panel"):
            shown_panels.add(g["panel"])
    for g in sorted(model["groups"], key=lambda g: depth[g["id"]]):
        if g.get("removed") or not g.get("box"):
            continue
        x, y, w, h = g["box"]
        st = group_style(g, depth[g["id"]])
        if st["style"] == "bilayer":  # lipid bilayer band through the middle of the band, no box outline
            cyb = y + h / 2 + fs * 0.6
            shape = (f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" fill="#FFFFFF" stroke="none"/>'
                     f'<rect x="{x:.2f}" y="{cyb - 5:.2f}" width="{w:.2f}" height="10" fill="{st["fill"]}" stroke="none"/>'
                     f'<path d="{dash_d([(x, cyb - 5), (x + w, cyb - 5)], "1.2,1.2")}" stroke="{st["stroke"]}" stroke-width="1.6"/>'
                     f'<path d="{dash_d([(x, cyb + 5), (x + w, cyb + 5)], "1.2,1.2")}" stroke="{st["stroke"]}" stroke-width="1.6"/>')
        elif st["style"] == "double":
            shape = (f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" rx="9" ry="9" fill="{st["fill"]}" '
                     f'stroke="{st["stroke"]}" stroke-width="{lw * 1.4:.2f}"/>'
                     f'<rect x="{x + 3:.2f}" y="{y + 3:.2f}" width="{w - 6:.2f}" height="{h - 6:.2f}" rx="7" ry="7" fill="none" '
                     f'stroke="{st["stroke"]}" stroke-width="{lw * 0.8:.2f}"/>')
        elif st["style"] == "dashed":
            rr = 6
            pts = [(x + rr, y), (x + w - rr, y), (x + w, y + rr), (x + w, y + h - rr), (x + w - rr, y + h), (x + rr, y + h),
                   (x, y + h - rr), (x, y + rr), (x + rr, y)]
            shape = (f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" rx="6" ry="6" fill="{st["fill"]}" stroke="none"/>'
                     f'<path d="{dash_d(pts, "4,3")}" fill="none" stroke="{st["stroke"]}" stroke-width="{lw:.2f}"/>')
        else:
            shape = (f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" rx="6" ry="6" fill="{st["fill"]}" '
                     f'stroke="{st["stroke"]}" stroke-width="{lw:.2f}"/>')
        o.append(f'<g id="grp-{esc(g["id"])}" data-source="{esc(g.get("src_id", ""))}" data-style="{st["style"]}">' + shape
                 + (f'<text id="panel-label-{esc(g["panel"])}" x="{x + 5:.2f}" y="{y + fs * 1.3 + 3:.2f}" font-size="{fs * 1.4:.2f}" '
                    f'font-weight="bold">{esc(g["panel"])}</text>' if g.get("panel") and not g.get("_panel_dup") else "")
                 + f'<text x="{x + 6 + (fs * 1.4 if g.get("panel") and not g.get("_panel_dup") else 0):.2f}" y="{y + fs * 1.15 + 3:.2f}" font-size="{fs * 0.95:.2f}" font-style="italic" '
                 f'fill="{st["text"]}">{esc(g["label"])}</text></g>')
    o.append("</g>")
    # relations
    o.append('<g id="layer-relations" inkscape:groupmode="layer" inkscape:label="Relations (arrow grammar)">')
    labels = []
    for r in model["relations"]:
        if r.get("removed") or not r.get("path"):
            continue
        head, dash, color, _ = REL_STYLE.get(r["type"], REL_STYLE["activates"])
        pts = list(r["path"])
        hsvg, back = _head(r, pts, lw, color) if len(pts) >= 2 else ("", 0)
        if back and len(pts) >= 2:
            (x1, y1), (x2, y2) = pts[-2], pts[-1]
            L = math.hypot(x2 - x1, y2 - y1) or 1
            pts[-1] = (x2 - (x2 - x1) / L * back, y2 - (y2 - y1) / L * back)
        d = dash_d(pts, dash) if dash else "M" + " L".join(f"{p:.2f},{q:.2f}" for p, q in pts)
        da = f' data-dash="{dash}"' if dash else ""
        o.append(f'<g id="rel-{esc(r["id"])}" data-type="{esc(r["type"])}" data-from="{esc(r["src"])}" '
                 f'data-to="{esc(r["dst"])}" data-source="{esc(r.get("src_id", ""))}">'
                 f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{lw * 1.3:.2f}"{da}/>{hsvg}</g>')
        if r.get("label"):
            labels.append((r,) + _label_pos(r, pts, model, fs))
    o.append("</g>")
    # entities
    o.append('<g id="layer-entities" inkscape:groupmode="layer" inkscape:label="Entities (editable text)">')
    for e in model["entities"]:
        if e.get("removed"):
            continue
        fill, stroke = colors[e["id"]]
        lines = e["lines"]
        cy = e["y"] + e["h"] / 2 - (len(lines) - 1) * fs * 0.6 + fs * 0.35
        tx = "".join(f'<tspan x="{e["x"] + e["w"] / 2:.2f}" y="{cy + i * fs * 1.2:.2f}">{esc(l)}</tspan>'
                     for i, l in enumerate(lines))
        o.append(f'<g id="ent-{esc(e["id"])}" data-type="{esc(e.get("type", ""))}" data-source="{esc(e.get("src_id", ""))}"'
                 f'{" data-category=" + chr(34) + esc(e.get("category")) + chr(34) if e.get("category") else ""}>'
                 f'{_shape(e, fill, stroke, lw)}<text text-anchor="middle" font-size="{fs}">{tx}</text>'
                 + _badge(e, fs, lw) + '</g>')
    o.append("</g>")
    o.append('<g id="layer-relation-labels" inkscape:groupmode="layer" inkscape:label="Relation labels">')
    for r, mx, my in labels:
        tw = text_width(r["label"], fs * 0.85) + 4
        col = REL_STYLE.get(r["type"], REL_STYLE["activates"])[2]
        o.append(f'<g id="rlab-{esc(r["id"])}"><rect x="{mx - tw / 2 - 2:.2f}" y="{my - fs * 0.62:.2f}" width="{tw + 4:.2f}" '
                 f'height="{fs * 1.18:.2f}" rx="{fs * 0.59:.2f}" ry="{fs * 0.59:.2f}" fill="#FFFFFF" stroke="{col}" '
                 f'stroke-width="{lw * 0.5:.2f}"/>'
                 f'<text x="{mx:.2f}" y="{my + fs * 0.3:.2f}" text-anchor="middle" font-size="{fs * 0.85:.2f}" '
                 f'font-style="italic">{esc(r["label"])}</text></g>')
    o.append("</g>")
    # legend
    if cfg.get("legend", True):
        o.append('<g id="layer-legend" inkscape:groupmode="layer" inkscape:label="Legend (generated from used types/data)">')
        y0 = H0 + 4
        o.append(f'<rect id="legend-frame" x="6" y="{y0:.2f}" width="{W - 12:.2f}" height="{leg_h - 8:.2f}" rx="4" ry="4" '
                 f'fill="#FFFFFF" stroke="#BBBBBB" stroke-width="0.6"/>'
                 f'<text id="legend-title" x="12" y="{y0 + fs * 1.3:.2f}" font-size="{fs:.2f}" font-weight="bold">Legend</text>')
        y0 += fs * 1.6
        items = [("hdr", "Interactions")]
        for t in used_rel:
            items.append(("rel", t))
        cont = model.get("continuous")
        if cont:
            items.append(("hdr", cont.get("title") or f"{cont['col']} (from data)"))
            items.append(("cbar", cont))
            items.append(("blank", ""))
            items.append(("nodata", "no value in the data table"))
        if cats:
            items.append(("hdr", cfg.get("legend_cat_title") or "Category (from data)"))
            items += [("cat", c) for c in cats]
        items.append(("hdr", "Entity type (shape)" if cats or model.get("continuous") else "Entity type (shape, colour)"))
        items += [("type", ts) for ts in tgroups]
        for i, it in enumerate(items):
            cx = 10 + slots[i][0] * col_w
            cy = y0 + 8 + slots[i][1] * fs * 1.45 + fs * 0.6
            iid = f"leg-{i + 1}"
            if it[0] == "rel":
                head, dash, color, text = REL_STYLE[it[1]]
                fake = {"type": it[1]}
                hs, back = _head(fake, [(cx, cy), (cx + 24, cy)], lw, color)
                dd = dash_d([(cx, cy), (cx + 24 - back, cy)], dash) if dash else f"M{cx:.2f},{cy:.2f} L{cx + 24 - back:.2f},{cy:.2f}"
                o.append(f'<g id="{iid}" data-legend="relation:{it[1]}"><path d="{dd}" '
                         f'stroke="{color}" stroke-width="{lw * 1.3:.2f}" fill="none"/>{hs}'
                         f'<text x="{cx + 30:.2f}" y="{cy + fs * 0.35:.2f}" font-size="{fs * 0.9:.2f}">{esc(text)}</text></g>')
            elif it[0] == "cbar":
                c = it[1]
                n = 9
                sw = min(col_w - 30, 110.0) / n
                parts = []
                a0, a1 = (0.0, c["m"]) if c.get("seq") == 1 else ((-c["m"], 0.0) if c.get("seq") == -1 else (-c["m"], c["m"]))
                for k in range(n):
                    v = a0 + (a1 - a0) * (k + 0.5) / n
                    parts.append(f'<rect x="{cx + k * sw:.2f}" y="{cy - fs * 0.45:.2f}" width="{sw + 0.2:.2f}" height="{fs * 0.9:.2f}" '
                                 f'fill="{diverging(v, c["m"])}" stroke="none"/>')
                lo, hi = c.get("center", 0) + a0, c.get("center", 0) + a1
                parts.append(f'<rect x="{cx:.2f}" y="{cy - fs * 0.45:.2f}" width="{sw * n:.2f}" height="{fs * 0.9:.2f}" fill="none" stroke="#666666" stroke-width="0.4"/>')
                for xv, tv in ((cx, lo), (cx + sw * n / 2, round((lo + hi) / 2, 3)), (cx + sw * n, hi)):
                    parts.append(f'<text x="{xv:.2f}" y="{cy + fs * 1.35:.2f}" text-anchor="middle" font-size="{fs * 0.8:.2f}">{tv:g}</text>')
                o.append(f'<g id="{iid}" data-legend="colorbar:{esc(c["col"])}" data-min="{c["vmin"]:g}" data-max="{c["vmax"]:g}">' + "".join(parts) + "</g>")
            elif it[0] == "blank":
                pass
            elif it[0] == "nodata":
                o.append(f'<g id="{iid}" data-legend="nodata"><rect x="{cx:.2f}" y="{cy - fs * 0.45:.2f}" width="20" height="{fs * 0.9:.2f}" '
                         f'rx="2" fill="#FFFFFF" stroke="#888888" stroke-width="{lw:.2f}"/>'
                         f'<text x="{cx + 30:.2f}" y="{cy + fs * 0.35:.2f}" font-size="{fs * 0.9:.2f}">{esc(it[1])}</text></g>')
            elif it[0] == "hdr":
                o.append(f'<text id="{iid}" x="{cx:.2f}" y="{cy + fs * 0.35:.2f}" font-size="{fs * 0.9:.2f}" '
                         f'font-weight="bold">{esc(it[1])}</text>')
            elif it[0] == "cat":
                name, c = it[1]
                o.append(f'<g id="{iid}" data-legend="category:{esc(name)}"><rect x="{cx:.2f}" y="{cy - fs * 0.45:.2f}" width="20" '
                         f'height="{fs * 0.9:.2f}" rx="2" fill="{TINT.get(c, c)}" stroke="{c}" stroke-width="{lw:.2f}"/>'
                         f'<text x="{cx + 30:.2f}" y="{cy + fs * 0.35:.2f}" font-size="{fs * 0.9:.2f}">{esc(name)}</text></g>')
            else:
                ts = it[1]
                fake = {"x": cx, "y": cy - fs * 0.5, "w": 20, "h": fs, "type": ts[0]}
                c = OKABE[type_style(ts[0])[1]] if not cats and not model.get("continuous") else "#999999"
                o.append(f'<g id="{iid}" data-legend="type:{esc(",".join(ts))}">{_shape(fake, TINT[c], c, lw)}'
                         f'<text x="{cx + 30:.2f}" y="{cy + fs * 0.35:.2f}" font-size="{fs * 0.9:.2f}">'
                         f'{esc(", ".join(t.replace("_", " ") for t in ts))}</text></g>')
        o.append("</g>")
    if chart_svg:
        o.append('<g id="layer-chart" inkscape:groupmode="layer" inkscape:label="Data panel (from CSV)">')
        o.append(chart_svg)
        o.append("</g>")
    if cfg.get("footnote"):
        o.append(f'<g id="layer-footnote" inkscape:groupmode="layer" inkscape:label="Footnote"><text x="8" '
                 f'y="{H - 5:.2f}" font-size="{fs * 0.8:.2f}" fill="#555555">{esc(cfg["footnote"])}</text></g>')
    o.append("</svg>")
    svg = "\n".join(o) + "\n"
    # explicit font-family on every text element: PyMuPDF/LibreOffice do not inherit it from <svg>
    return svg.replace("<text ", f'<text font-family="{esc(font)}" ')


# ----------------------------------------------------------------------------------------------- data panel

def chart_builder(rows, spec, fs, lw, panel):
    """Grouped bar / line chart panel drawn from CSV rows. Returns callable(W, y0) -> (svg, height)."""
    x, y = spec.get("x"), spec.get("y")
    grp, err = spec.get("group"), spec.get("error")
    kind = spec.get("kind", "bar")

    def num(v):
        try:
            return float(str(v).strip())
        except ValueError:
            return None
    xs, gs = [], []
    for r in rows:
        if r.get(x) not in xs:
            xs.append(r.get(x))
        g = r.get(grp) if grp else (spec.get("series_name") or y)
        if g not in gs:
            gs.append(g)
    vals = {}
    for r in rows:
        g = r.get(grp) if grp else (spec.get("series_name") or y)
        vals[(r.get(x), g)] = (num(r.get(y)), num(r.get(err)) if err else None)

    def draw(W, y0):
        h = spec.get("height_pt", 150.0)
        left, right, top, bot = 46.0, 12.0, y0 + fs * 1.5 + 26, y0 + h - 30
        vmax = max([(v or 0) + (e or 0) for v, e in vals.values()] + [0])
        vmin = min([(v or 0) - (e or 0) for v, e in vals.values()] + [0])
        span = (vmax - vmin) or 1.0
        nice = 10 ** math.floor(math.log10(span))
        step = nice * (1 if span / nice <= 5 else 2)
        top_v = math.ceil(vmax / step) * step if vmax > 0 else 0
        bot_v = math.floor(vmin / step) * step if vmin < 0 else 0
        ys = lambda v: bot - (v - bot_v) / ((top_v - bot_v) or 1) * (bot - top)
        o = [f'<g id="chart-panel" data-source-file="{esc(spec.get("file", ""))}">']
        if panel:
            o.append(f'<text id="panel-label-{esc(panel)}" x="4" y="{y0 + fs * 1.5:.2f}" font-size="{fs * 1.45:.2f}" font-weight="bold">{esc(panel)}</text>')
        if spec.get("title"):
            o.append(f'<text x="{W / 2:.2f}" y="{y0 + fs * 1.5:.2f}" text-anchor="middle" font-weight="bold" font-size="{fs:.2f}">{esc(spec["title"])}</text>')
        o.append(f'<path id="chart-axes" d="M{left:.2f},{top:.2f} L{left:.2f},{bot:.2f} L{W - right:.2f},{bot:.2f}" stroke="#000" stroke-width="{lw:.2f}" fill="none"/>')
        t = bot_v
        while t <= top_v + 1e-9:
            yy = ys(t)
            o.append(f'<path d="M{left - 3:.2f},{yy:.2f} L{left:.2f},{yy:.2f}" stroke="#000" stroke-width="{lw:.2f}"/>'
                     f'<text x="{left - 5:.2f}" y="{yy + fs * 0.3:.2f}" text-anchor="end" font-size="{fs * 0.85:.2f}">{t:g}</text>')
            t += step
        if spec.get("ylabel"):
            cy = (top + bot) / 2
            o.append(f'<text id="chart-ylabel" transform="translate({12:.2f},{cy:.2f}) rotate(-90)" text-anchor="middle" font-size="{fs * 0.9:.2f}">{esc(spec["ylabel"])}</text>')
        if spec.get("xlabel"):
            o.append(f'<text id="chart-xlabel" x="{(left + W - right) / 2:.2f}" y="{bot + 26:.2f}" text-anchor="middle" font-size="{fs * 0.9:.2f}">{esc(spec["xlabel"])}</text>')
        n, m = len(xs), len(gs)
        slot = (W - right - left) / max(n, 1)
        bw = slot * 0.7 / max(m, 1)
        cols = {g: OKABE[i % len(OKABE)] for i, g in enumerate(gs)}
        for i, xv in enumerate(xs):
            cx0 = left + slot * i + slot * 0.15
            o.append(f'<text x="{left + slot * (i + 0.5):.2f}" y="{bot + fs * 1.3:.2f}" text-anchor="middle" font-size="{fs * 0.85:.2f}">{esc(xv)}</text>')
            for j, g in enumerate(gs):
                v, e = vals.get((xv, g), (None, None))
                if v is None:
                    continue
                bx = cx0 + j * bw
                if kind == "bar":
                    y1, y2 = ys(max(v, 0)), ys(min(v, 0))
                    o.append(f'<rect id="bar-{i}-{j}" data-x="{esc(xv)}" data-series="{esc(g)}" data-value="{v:g}" x="{bx:.2f}" y="{y1:.2f}" width="{bw * 0.92:.2f}" height="{max(y2 - y1, 0.3):.2f}" fill="{cols[g]}" stroke="#000" stroke-width="{lw * 0.6:.2f}"/>')
                else:
                    o.append(f'<circle id="pt-{i}-{j}" data-x="{esc(xv)}" data-series="{esc(g)}" data-value="{v:g}" cx="{bx + bw / 2:.2f}" cy="{ys(v):.2f}" r="2.4" fill="{cols[g]}" stroke="#000" stroke-width="{lw * 0.5:.2f}"/>')
                if e:
                    xm = bx + bw * 0.46
                    o.append(f'<path d="M{xm:.2f},{ys(v - e):.2f} L{xm:.2f},{ys(v + e):.2f} M{xm - 2:.2f},{ys(v + e):.2f} L{xm + 2:.2f},{ys(v + e):.2f} M{xm - 2:.2f},{ys(v - e):.2f} L{xm + 2:.2f},{ys(v - e):.2f}" stroke="#000" stroke-width="{lw * 0.8:.2f}" fill="none"/>')
        if m > 1 or grp:
            for j, g in enumerate(gs):
                lx = left + 6 + sum(text_width(str(x), fs * 0.85) + 26 for x in gs[:j])
                o.append(f'<g id="chart-legend-{j + 1}" data-legend="series:{esc(g)}"><rect x="{lx:.2f}" y="{top - 16:.2f}" width="9" height="7" fill="{cols[g]}" stroke="#000" stroke-width="0.4"/>'
                         f'<text x="{lx + 12:.2f}" y="{top - 10:.2f}" font-size="{fs * 0.85:.2f}">{esc(g)}</text></g>')
        o.append("</g>")
        return "\n".join(o), h
    meta = {"x_values": xs, "series": gs, "n_values": sum(1 for v in vals.values() if v[0] is not None)}
    return draw, meta
