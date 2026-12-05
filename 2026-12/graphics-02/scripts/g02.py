#!/usr/bin/env python3
"""Arrow correction + vertical/horizontal reflow of a raster relationship diagram.

  g02.py run    --case /input/case.json [--out /app/output] [--work /app/work] [--orient auto|vertical|horizontal]
  g02.py render --plan /app/work/plan.json [--out /app/output]     (re-render after editing the plan)

`run` = inspect (node boxes, OCR text, terminators drawn in the original) -> layered layout -> orthogonal routing
-> figure.png + figure.svg -> pixel re-check of every terminator -> changes.md draft -> result.json.
Needs Pillow + numpy; scipy and the tesseract CLI are optional (weaker inspection without them).
"""
import argparse, base64, difflib, heapq, io, json, math, re, shutil, subprocess, sys
import xml.etree.ElementTree as ET
from itertools import count
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

try:
    from scipy import ndimage
except Exception:  # pragma: no cover
    ndimage = None

INH = re.compile(r"inhib|repress|suppress|block|antagon|negative|decrease|reduce|down-?reg|⊣|抑制|阻断|降低|减少|负调", re.I)
BIDI = re.compile(r"bidirect|mutual|reciprocal|双向|相互", re.I)
FEED = re.compile(r"feedback|反馈|loop|回路", re.I)
DASH = re.compile(r"dash|dott|uncertain|hypothe|propos|putative|虚线|推测|假设", re.I)

# ----------------------------------------------------------------------------------------------------- input
def load_json(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))

def find_first(d, keys):
    for k in keys:
        if isinstance(d, dict) and k in d and d[k] not in (None, ""):
            return d[k]
    return None

def as_box(v):
    if isinstance(v, dict):
        if all(k in v for k in ("x", "y", "w", "h")):
            return [v["x"], v["y"], v["x"] + v["w"], v["y"] + v["h"]]
        if all(k in v for k in ("x", "y", "width", "height")):
            return [v["x"], v["y"], v["x"] + v["width"], v["y"] + v["height"]]
        if all(k in v for k in ("left", "top", "right", "bottom")):
            return [v["left"], v["top"], v["right"], v["bottom"]]
        return None
    if isinstance(v, (list, tuple)) and len(v) == 4 and all(isinstance(x, (int, float)) for x in v):
        return [float(x) for x in v]
    return None

def node_box(n):
    for k, v in n.items():
        if re.search(r"bbox|box|rect|bounds|region|position", k, re.I):
            b = as_box(v)
            if b:
                return b
    return as_box(n)

def walk_lists(obj, path=""):
    if isinstance(obj, list):
        yield path, obj
        for i, x in enumerate(obj):
            yield from walk_lists(x, f"{path}[{i}]")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield from walk_lists(v, f"{path}.{k}")

SRC_KEYS = ["source", "from", "src", "tail", "start", "cause", "upstream", "regulator", "subject"]
DST_KEYS = ["target", "to", "dst", "head", "end", "effect", "downstream", "regulated", "object"]

def normalise(rel):
    """Return (nodes, edges, meta) from a relations.json of unknown but reasonable shape."""
    nodes, edges = {}, []
    lists = list(walk_lists(rel))
    for path, lst in lists:
        if lst and all(isinstance(x, dict) for x in lst) and any(find_first(x, ["id", "node_id", "key", "name", "label"]) is not None for x in lst) \
                and not any(find_first(x, SRC_KEYS) is not None for x in lst):
            if re.search(r"node|entit|element|box|component|节点", path, re.I) or not nodes:
                for x in lst:
                    nid = str(find_first(x, ["id", "node_id", "key", "name", "label"]))
                    nodes[nid] = {"id": nid, "label": str(find_first(x, ["label", "text", "name", "title", "display", "id"])),
                                  "bbox": node_box(x), "raw": x}
    for path, lst in lists:
        if lst and all(isinstance(x, dict) for x in lst) and all(find_first(x, SRC_KEYS) is not None and find_first(x, DST_KEYS) is not None for x in lst):
            if re.search(r"wrong|incorrect|original|as_drawn|drawn|error|错误|原图", path, re.I) and not re.search(r"correct(ed)?_|expected|target", path, re.I):
                continue
            for x in lst:
                s, t = str(find_first(x, SRC_KEYS)), str(find_first(x, DST_KEYS))
                typ = str(find_first(x, ["type", "relation", "kind", "effect", "sign", "interaction", "polarity", "meaning"]) or "")
                style = " ".join(str(x.get(k, "")) for k in x if re.search(r"line|style|dash|certain|evidence|status", k, re.I))
                edges.append({"source": s, "target": t, "type": typ, "label": find_first(x, ["label", "text", "annotation", "caption"]),
                              "end": "bar" if INH.search(typ) or str(x.get("arrowhead", x.get("terminator", ""))).lower() in ("bar", "tee", "t") else "arrow",
                              "start": "arrow" if BIDI.search(typ) or x.get("bidirectional") is True else "none",
                              "dashed": bool(DASH.search(style)) or x.get("dashed") is True,
                              "feedback": bool(FEED.search(typ + " " + str(x.get("label", "")))),
                              "raw": x})
            if edges:
                break
    # endpoints given as labels instead of ids
    by_label = {re.sub(r"\W+", "", v["label"].lower()): k for k, v in nodes.items()}
    for e in edges:
        for k in ("source", "target"):
            if e[k] not in nodes:
                key = re.sub(r"\W+", "", e[k].lower())
                if key in by_label:
                    e[k] = by_label[key]
                else:
                    nodes[e[k]] = {"id": e[k], "label": e[k], "bbox": None, "raw": {}}
    blob = json.dumps(rel, ensure_ascii=False).lower()
    if re.search(r"xywh|x,\s*y,\s*w(idth)?,\s*h(eight)?|\[x, y, w, h\]|left, top, width, height", blob):
        xywh = True
    else:
        xywh = False
    for n in nodes.values():
        b = n["bbox"]
        raw_dict_box = isinstance(n["raw"], dict) and any(isinstance(v, dict) and as_box(v) for v in n["raw"].values())
        if b and not raw_dict_box and (xywh or b[2] <= b[0] or b[3] <= b[1]):
            n["bbox"] = [b[0], b[1], b[0] + b[2], b[1] + b[3]]
    meta = {k: v for k, v in rel.items() if isinstance(v, (str, int, float))} if isinstance(rel, dict) else {}
    return nodes, edges, meta

# ----------------------------------------------------------------------------------------------- pixels
def background_model(a):
    """Per-row background colour from the left/right image margins (handles vertical gradients)."""
    h, w, _ = a.shape
    m = max(4, w // 80)
    side = np.concatenate([a[:, :m], a[:, -m:]], axis=1).astype(float)
    row = np.median(side, axis=1)
    k = max(1, h // 60)
    row = np.array([np.median(row[max(0, i - k):i + k + 1], axis=0) for i in range(h)])
    return row  # (h, 3)

def ink_mask(a, bg, tol=38):
    d = np.abs(a.astype(float) - bg[:, None, :]).sum(axis=2)
    return d > tol

def components(mask):
    if ndimage is not None:
        lab, n = ndimage.label(mask)
        return lab, n
    # tiny fallback: BFS labelling (slow but fine for bands)
    lab = np.zeros(mask.shape, int); n = 0
    for y, x in zip(*np.nonzero(mask)):
        if lab[y, x]:
            continue
        n += 1; st = [(y, x)]; lab[y, x] = n
        while st:
            cy, cx = st.pop()
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                ny, nx = cy + dy, cx + dx
                if 0 <= ny < mask.shape[0] and 0 <= nx < mask.shape[1] and mask[ny, nx] and not lab[ny, nx]:
                    lab[ny, nx] = n; st.append((ny, nx))
    return lab, n

def run_ocr(img_path, work):
    exe = shutil.which("tesseract")
    if not exe:
        return [], "tesseract not found"
    langs = subprocess.run([exe, "--list-langs"], capture_output=True, text=True).stdout + subprocess.run([exe, "--list-langs"], capture_output=True, text=True).stderr
    lang = "eng+chi_sim" if "chi_sim" in langs else "eng"
    try:
        out = subprocess.run([exe, str(img_path), "stdout", "-l", lang, "--psm", "11", "tsv"], capture_output=True, text=True, timeout=120).stdout
    except Exception as ex:
        return [], f"tesseract failed: {ex}"
    words = []
    for line in out.splitlines()[1:]:
        p = line.split("\t")
        if len(p) < 12 or not p[11].strip():
            continue
        try:
            conf = float(p[10])
        except ValueError:
            continue
        if conf < 30:
            continue
        l, t, w, h = map(int, p[6:10])
        words.append({"text": p[11].strip(), "conf": conf, "box": [l, t, l + w, t + h], "blk": int(p[2]), "par": int(p[3]), "ln": int(p[4])})
    (Path(work) / "ocr_words.json").write_text(json.dumps(words, ensure_ascii=False))
    return words, f"tesseract {lang}, {len(words)} words"

def norm_txt(s):
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", s.lower())

def ocr_lines(words):
    ws = sorted(words, key=lambda w: w["box"][0])
    lines = []
    for w in ws:
        h = w["box"][3] - w["box"][1]; cy = (w["box"][1] + w["box"][3]) / 2
        for ln in lines:
            lb = ln["box"]; lh = lb[3] - lb[1]; g = 2.0 * max(h, lh)
            if abs(cy - (lb[1] + lb[3]) / 2) < 0.5 * max(h, lh) and (lb[0] - g <= w["box"][0] <= lb[2] + g):
                ln["words"].append(w); ln["words"].sort(key=lambda z: z["box"][0])
                ln["box"] = [min(lb[0], w["box"][0]), min(lb[1], w["box"][1]), max(lb[2], w["box"][2]), max(lb[3], w["box"][3])]
                break
        else:
            lines.append({"words": [w], "box": list(w["box"])})
    return lines

def label_candidates(label, lines):
    """OCR windows (part of one line, optionally plus the wrapped line below) ranked by similarity to the label."""
    target = norm_txt(label)
    if not target:
        return []
    cands = []
    for i, ln in enumerate(lines):
        ws = ln["words"]
        for a in range(len(ws)):
            for b in range(a + 1, len(ws) + 1):
                cands.append(ws[a:b])
                lh = ln["box"][3] - ln["box"][1]
                l0, r0 = ws[a]["box"][0], ws[b - 1]["box"][2]
                for j, nx in enumerate(lines):
                    nb = nx["box"]
                    if j != i and b == len(ws) and 0 <= nb[1] - ln["box"][3] < 1.3 * lh and nb[0] < r0 + lh and nb[2] > l0 - lh:
                        for c in range(1, len(nx["words"]) + 1):
                            cands.append(ws[a:b] + nx["words"][:c])
    out = []
    for group in cands:
        txt = norm_txt("".join(w["text"] for w in group))
        if not txt or len(txt) > 2.2 * len(target) + 4:
            continue
        r = difflib.SequenceMatcher(None, target, txt).ratio()
        box = [min(w["box"][0] for w in group), min(w["box"][1] for w in group), max(w["box"][2] for w in group), max(w["box"][3] for w in group)]
        out.append((r, box))
    out.sort(key=lambda x: -x[0])
    return out

def box_plausibility(a, bg, box, text_box):
    """How much the box looks like a node: border/fill differs from background along its perimeter."""
    h, w, _ = a.shape
    l, t, r, b = box
    if r - l < 1.2 * (text_box[2] - text_box[0]) or b - t < 1.5 * (text_box[3] - text_box[1]) or (r - l) * (b - t) > 0.3 * h * w:
        return 0.0
    ink = ink_mask(a, bg)
    l2, t2, r2, b2 = l + 3, t + 3, r - 4, b - 4
    per = np.concatenate([ink[t2, l:r], ink[b2, l:r], ink[t:b, l2], ink[t:b, r2]])
    return float(per.mean())

def locate_label(label, lines, taken, a=None, bg=None):
    best = (0, None, None)
    cands = label_candidates(label, lines)
    if not cands:
        return None, 0, None
    top = cands[0][0]
    for r, box in cands[:12]:
        if r < max(0.6, top - 0.08):
            break
        if any(not (box[2] <= t[0] or box[0] >= t[2] or box[3] <= t[1] or box[1] >= t[3]) for t in taken):
            continue
        gb = grow_box(a, bg, box) if a is not None else None
        pl = box_plausibility(a, bg, gb, box) if gb else 0
        sc = r + 0.3 * pl
        if best[1] is None or sc > best[0]:
            best = (sc, box, gb)
    if best[1] is None:
        return None, top, None
    return best[1], best[0], best[2]

def grow_box(a, bg, seed, max_frac=0.3):
    """From a text box inside a node, find the node's enclosing box (fill flood, then border scan)."""
    h, w, _ = a.shape
    l, t, r, b = [int(v) for v in seed]
    th = max(4, (b - t) // 3)
    ring = np.concatenate([a[max(0, t - th):max(0, t - 3), l:r].reshape(-1, 3), a[min(h, b + 3):min(h, b + th), l:r].reshape(-1, 3),
                           a[t:b, max(0, l - th):max(0, l - 3)].reshape(-1, 3), a[t:b, min(w, r + 3):min(w, r + th)].reshape(-1, 3)])
    if ring.size == 0:
        ring = a[t:b, l:r].reshape(-1, 3)
    px = (ring // 8).astype(int)
    keys, cnt = np.unique(px[:, 0] * 1024 + px[:, 1] * 32 + px[:, 2], return_counts=True)
    kk = keys[cnt.argmax()]
    fill = np.array([kk // 1024, (kk // 32) % 32, kk % 32]) * 8 + 4
    box = None
    if ndimage is not None:
        sim = np.abs(a.astype(float) - fill).sum(axis=2) < 30
        lab, _ = ndimage.label(sim)
        ids = lab[t:b, l:r].ravel()
        ids = ids[ids > 0]
        if ids.size:
            k = np.bincount(ids).argmax()
            ys, xs = np.nonzero(lab == k)
            if ys.size < max_frac * h * w:
                box = [xs.min(), ys.min(), xs.max() + 1, ys.max() + 1]
    if box is None:  # border scan
        ink = ink_mask(a, bg)
        def scan(pos, step, lo, hi, axis):
            p = pos
            for _ in range(400):
                p += step
                if p < 0 or p >= (h if axis == 0 else w):
                    return p - step
                seg = ink[p, lo:hi] if axis == 0 else ink[lo:hi, p]
                if seg.size and seg.mean() > 0.6:
                    return p
            return pos
        t2 = scan(t, -1, l, r, 0); b2 = scan(b, 1, l, r, 0)
        l2 = scan(l, -1, t2, b2, 1); r2 = scan(r, 1, t2, b2, 1)
        box = [l2, t2, r2 + 1, b2 + 1]
    # extend over border strokes / header bands that differ from the background
    ink = ink_mask(a, bg)
    l, t, r, b = box
    for _ in range(40):
        moved = False
        if t > 0 and ink[t - 1, l:r].mean() > 0.5: t -= 1; moved = True
        if b < h and ink[b, l:r].mean() > 0.5: b += 1; moved = True
        if l > 0 and ink[t:b, l - 1].mean() > 0.5: l -= 1; moved = True
        if r < w and ink[t:b, r].mean() > 0.5: r += 1; moved = True
        if not moved:
            break
    return [int(l), int(t), int(r), int(b)]

def refine_box(a, bg, box, slack=24):
    """Snap a given (possibly loose) box to the outer edge of its border/fill, within +-slack px."""
    h, w, _ = a.shape
    ink = ink_mask(a, bg)
    l, t, r, b = [int(round(v)) for v in box]
    l, t, r, b = max(0, l), max(0, t), min(w, r), min(h, b)
    def strong(line):
        return line.size and line.mean() > 0.55
    # shrink if loose (rows/cols of mostly background at the edges)
    for _ in range(slack):
        if b - t > 20 and not strong(ink[t, l:r]) and ink[t, l:r].mean() < 0.2: t += 1
        if b - t > 20 and not strong(ink[b - 1, l:r]) and ink[b - 1, l:r].mean() < 0.2: b -= 1
        if r - l > 20 and not strong(ink[t:b, l]) and ink[t:b, l].mean() < 0.2: l += 1
        if r - l > 20 and not strong(ink[t:b, r - 1]) and ink[t:b, r - 1].mean() < 0.2: r -= 1
    for _ in range(slack):
        moved = False
        if t > 0 and strong(ink[t - 1, l:r]): t -= 1; moved = True
        if b < h and strong(ink[b, l:r]): b += 1; moved = True
        if l > 0 and strong(ink[t:b, l - 1]): l -= 1; moved = True
        if r < w and strong(ink[t:b, r]): r += 1; moved = True
        if not moved:
            break
    return [l, t, r, b]

def line_width(mask, boxes):
    """Typical connector stroke width: modal short run length of connector ink outside nodes."""
    runs = []
    h, w = mask.shape
    for y in range(0, h, max(1, h // 120)):
        row = mask[y]; x = 0
        while x < w:
            if row[x]:
                s = x
                while x < w and row[x]: x += 1
                if 2 <= x - s <= 16: runs.append(x - s)
            x += 1
    if not runs:
        return 4
    return int(np.bincount(runs).argmax())

def terminators(a, bg, boxes, lw=None, band=None, exclude=()):
    """For every node side, list connector ends touching it: kind in arrow/bar/none, plus colour."""
    h, w, _ = a.shape
    ink = ink_mask(a, bg)
    out_mask = ink.copy()
    for l, t, r, b in list(boxes.values()) + list(exclude):
        out_mask[max(0, int(t) - 1):int(b) + 1, max(0, int(l) - 1):int(r) + 1] = False
    if lw is None:
        _, lw = terminators(a, bg, boxes, lw=-1, band=70, exclude=exclude)
    if lw == -1:
        bases = []
    band = band or int(max(30, 9 * max(lw, 1)))
    res = {}
    for nid, (l, t, r, b) in boxes.items():
        l, t, r, b = int(l), int(t), int(r), int(b)
        for side in "NSEW":
            if side == "N": reg = out_mask[max(0, t - band):t, l:r][::-1]; arr = a[max(0, t - band):t, l:r][::-1]
            elif side == "S": reg = out_mask[b:min(h, b + band), l:r]; arr = a[b:min(h, b + band), l:r]
            elif side == "W": reg = out_mask[t:b, max(0, l - band):l][:, ::-1].T; arr = a[t:b, max(0, l - band):l][:, ::-1].transpose(1, 0, 2)
            else: reg = out_mask[t:b, r:min(w, r + band)].T; arr = a[t:b, r:min(w, r + band)].transpose(1, 0, 2)
            if reg.shape[0] < 4 or reg.shape[1] < 4:
                continue
            # reg: rows = depth from the side (0 = touching), cols = position along the side
            lab, n = components(reg)
            for k in range(1, n + 1):
                ys, xs = np.nonzero(lab == k)
                if ys.min() > max(4, lw + 2):
                    continue  # does not touch the node side
                if ys.size < lw * 6:
                    continue
                prof = np.array([np.count_nonzero(ys == d) for d in range(reg.shape[0])])
                far = prof[min(len(prof) - 1, int(band * 0.85)):]
                base = np.median(far[far > 0]) if np.any(far > 0) else max(lw, 3)
                if lw == -1:
                    if np.any(far > 0): bases.append(base)
                    continue
                thick = np.nonzero(prof > max(2.2 * base, base + 2 * lw))[0]
                if thick.size == 0 or prof.max() > 8 * base:
                    kind = "none"  # plain line end, or a line running parallel to the side
                elif thick.min() <= max(6, lw + 3) and (thick.max() - thick.min()) <= max(6, 1.8 * lw):
                    kind = "bar"
                else:
                    kind = "arrow"
                pos = float(np.median(xs)) / max(1, reg.shape[1])
                col = np.median(arr[ys, xs].reshape(-1, 3), axis=0)
                if ys.max() < band * 0.5 and kind == "none":
                    continue  # tiny speck / text fragment
                res.setdefault(nid, []).append({"side": side, "pos": round(pos, 2), "kind": kind,
                                                "color": "#%02x%02x%02x" % tuple(int(c) for c in col)})
    if lw == -1:
        return {}, int(round(np.median(bases))) if bases else 4
    return res, lw

# ---------------------------------------------------------------------------------------------- layout
def layering(nodes, edges):
    ids = list(nodes)
    succ = {i: [] for i in ids}
    for k, e in enumerate(edges):
        succ[e["source"]].append((e["target"], k))
    back = set(k for k, e in enumerate(edges) if e["feedback"])
    # DFS to find remaining cycle edges
    state = {}
    indeg = {i: 0 for i in ids}
    for k, e in enumerate(edges):
        if k not in back: indeg[e["target"]] += 1
    order = sorted(ids, key=lambda i: (indeg[i] > 0, ids.index(i)))
    def dfs(u):
        state[u] = 1
        for v, k in succ[u]:
            if k in back: continue
            if state.get(v) == 1: back.add(k)
            elif v not in state: dfs(v)
        state[u] = 2
    for i in order:
        if i not in state: dfs(i)
    layer = {i: 0 for i in ids}
    for _ in range(len(ids)):
        for k, e in enumerate(edges):
            if k not in back and layer[e["target"]] < layer[e["source"]] + 1:
                layer[e["target"]] = layer[e["source"]] + 1
    # pull pure sources down next to their first consumer (keeps short edges), except layer-0 groups feeding a hub
    for i in ids:
        outs = [layer[e["target"]] for k, e in enumerate(edges) if e["source"] == i and k not in back]
        ins = [1 for k, e in enumerate(edges) if e["target"] == i and k not in back]
        if outs and not ins and min(outs) - 1 > layer[i]:
            layer[i] = min(outs) - 1
    return layer, back

def plan_layout(nodes, edges, layer, back, orient, max_per_row, gap, scale, orig_pos, extras, title_h):
    L = max(layer.values()) + 1
    rows = [[i for i in nodes if layer[i] == k] for k in range(L)]
    # order: first layer by original reading order, others by barycentre of predecessors
    rows[0].sort(key=lambda i: orig_pos.get(i, (0, 0)))
    pos_rank = {i: n for n, i in enumerate(rows[0])}
    for k in range(1, L):
        def bary(i):
            preds = [pos_rank[e["source"]] for e in edges if e["target"] == i and e["source"] in pos_rank]
            return (sum(preds) / len(preds)) if preds else 1e3 + (orig_pos.get(i, (0, 0))[0])
        rows[k].sort(key=bary)
        for n, i in enumerate(rows[k]): pos_rank[i] = n - (len(rows[k]) - 1) / 2 + (len(rows[0]) - 1) / 2
    # wrap wide layers into sub-rows
    grid = []
    for r in rows:
        nrow = max(1, math.ceil(len(r) / max_per_row)) if r else 0
        per = math.ceil(len(r) / nrow) if r else 0
        chunks = [r[j:j + per] for j in range(0, len(r), per)] if r else []
        grid.extend(chunks)
    size = {i: (nodes[i]["w"] * scale, nodes[i]["h"] * scale) for i in nodes}
    rects = {}
    gap, vgap = gap
    if orient == "vertical":
        widths = [sum(size[i][0] for i in row) + gap * (len(row) - 1) for row in grid]
        W = max(widths + [max((e["w"] for e in extras), default=0)]) + 2 * max(gap, 60)
        y = 60 + title_h
        for row, rw in zip(grid, widths):
            rh = max(size[i][1] for i in row)
            x = (W - rw) / 2
            for i in row:
                rects[i] = [round(x), round(y + (rh - size[i][1]) / 2), round(x + size[i][0]), round(y + (rh + size[i][1]) / 2)]
                x += size[i][0] + gap
            y += rh + vgap
        H = y - vgap + gap
    else:  # horizontal: layers become columns
        heights = [sum(size[i][1] for i in row) + gap * (len(row) - 1) for row in grid]
        H = max(heights) + 2 * gap + title_h
        x = gap
        for row, rh in zip(grid, heights):
            cw = max(size[i][0] for i in row)
            y = title_h + (H - title_h - rh) / 2
            for i in row:
                rects[i] = [round(x + (cw - size[i][0]) / 2), round(y), round(x + (cw + size[i][0]) / 2), round(y + size[i][1])]
                y += size[i][1] + gap
            x += cw + vgap
        W = x - vgap + gap
    return rects, int(W), int(H), grid

def assign_ports(edges, rects, back, orient):
    ports = {}
    attach = {}
    for k, e in enumerate(edges):
        s, t = rects[e["source"]], rects[e["target"]]
        if orient == "vertical":
            if k in back or s[1] >= t[3]:   # upward: go around the right side
                ss, ts = "E", "E"
            elif s[3] <= t[1]:
                ss, ts = "S", "N"
            else:
                ss, ts = ("E", "W") if s[0] < t[0] else ("W", "E")
        else:
            if k in back or s[0] >= t[2]:
                ss, ts = "S", "S"
            elif s[2] <= t[0]:
                ss, ts = "E", "W"
            else:
                ss, ts = ("S", "N") if s[1] < t[1] else ("N", "S")
        ports[k] = [ss, ts]
        attach.setdefault((e["source"], ss), []).append((k, 0))
        attach.setdefault((e["target"], ts), []).append((k, 1))
    frac = {}
    for (nid, side), lst in attach.items():
        def key(item):
            k, end = item
            other = rects[edges[k]["target"] if end == 0 else edges[k]["source"]]
            return (other[0] + other[2]) / 2 if side in "NS" else (other[1] + other[3]) / 2
        lst.sort(key=key)
        n = len(lst)
        for j, item in enumerate(lst):
            frac[item] = 0.5 if n == 1 else 0.22 + 0.56 * j / (n - 1)
    return {k: (ports[k][0], frac[(k, 0)], ports[k][1], frac[(k, 1)]) for k in ports}

# --------------------------------------------------------------------------------------------- routing
NORMAL = {"N": (0, -1), "E": (1, 0), "S": (0, 1), "W": (-1, 0)}

def port_xy(rect, side, f):
    a, b, c, d = rect
    x = a + (c - a) * f; y = b + (d - b) * f
    return {"N": (x, b), "S": (x, d), "W": (a, y), "E": (c, y)}[side]

def ext(p, side, pad):
    i, j = NORMAL[side]
    return (p[0] + i * pad, p[1] + j * pad)

def clear(p, q, blocks):
    x, y = p; u, v = q
    if y == v:
        return all(not (b < y < d and max(min(x, u), a) < min(max(x, u), c)) for a, b, c, d in blocks)
    if x == u:
        return all(not (a < x < c and max(min(y, v), b) < min(max(y, v), d)) for a, b, c, d in blocks)
    return False

def route(p, q, boxes, bounds, previous):
    xs = sorted({p[0], q[0], *(z for a, b, c, d in boxes for z in (a, c)), bounds[0] - 2})
    ys = sorted({p[1], q[1], *(z for a, b, c, d in boxes for z in (b, d)), bounds[1] - 2})
    xs = [x for x in xs if 0 <= x <= bounds[0]]; ys = [y for y in ys if 0 <= y <= bounds[1]]
    xi = {x: i for i, x in enumerate(xs)}; yi = {y: i for i, y in enumerate(ys)}
    serial = count(); heap = [(0, next(serial), p, "", None)]; back = {}
    while heap:
        cost, _, v, axis, parent = heapq.heappop(heap)
        key = (v, axis)
        if key in back: continue
        back[key] = parent
        if v == q:
            line = []
            while key is not None:
                line.append(key[0]); key = back[key]
            return list(reversed(line))
        i = xi[v[0]]; j = yi[v[1]]
        for dx, dy, ax in ((0, 1, "v"), (0, -1, "v"), (1, 0, "h"), (-1, 0, "h")):
            if not (0 <= i + dx < len(xs) and 0 <= j + dy < len(ys)): continue
            w = (xs[i + dx], ys[j + dy])
            if (w, ax) in back or not clear(v, w, boxes): continue
            extra = 0
            for s, t in previous:
                if ax == "v" and s[1] == t[1] and min(s[0], t[0]) < v[0] < max(s[0], t[0]) and min(v[1], w[1]) < s[1] < max(v[1], w[1]): extra += 60
                elif ax == "h" and s[0] == t[0] and min(s[1], t[1]) < v[1] < max(s[1], t[1]) and min(v[0], w[0]) < s[0] < max(v[0], w[0]): extra += 60
                elif ax == "h" and abs(s[1] - v[1]) < 6 and s[1] == t[1]: extra += 3 * max(0, min(max(s[0], t[0]), max(v[0], w[0])) - max(min(s[0], t[0]), min(v[0], w[0])))
                elif ax == "v" and abs(s[0] - v[0]) < 6 and s[0] == t[0]: extra += 3 * max(0, min(max(s[1], t[1]), max(v[1], w[1])) - max(min(s[1], t[1]), min(v[1], w[1])))
            heapq.heappush(heap, (cost + math.dist(w, v) + extra + (30 if axis and axis != ax else 0), next(serial), w, ax, key))
    return None

def simplify(pts):
    line = []
    for p in pts:
        p = (round(p[0], 1), round(p[1], 1))
        if line and p == line[-1]: continue
        while len(line) >= 2:
            a, b = line[-2:]
            if (a[0] == b[0] == p[0]) or (a[1] == b[1] == p[1]):
                line.pop()
            else: break
        line.append(p)
    return line

def lane_route(a, ss, b, ts, lane):
    """Explicit detour for feedback edges: out of the side, along a free lane, back in."""
    pa, pb = ext(a, ss, lane[1]), ext(b, ts, lane[1])
    if ss in "EW":
        x = lane[0]
        return [a, (x, a[1]), (x, b[1]), b]
    y = lane[0]
    return [a, (a[0], y), (b[0], y), b]

# ---------------------------------------------------------------------------------------------- drawing
def get_font(size, bold=False):
    cands = (["DejaVuSans-Bold.ttf", "NotoSansCJK-Bold.ttc"] if bold else []) + ["DejaVuSans.ttf", "NotoSansCJK-Regular.ttc", "wqy-microhei.ttc"]
    for root in ("/usr/share/fonts", "/usr/local/share/fonts", "/System/Library/Fonts", "/Library/Fonts"):
        for c in cands:
            for p in Path(root).rglob(c) if Path(root).exists() else []:
                try:
                    return ImageFont.truetype(str(p), size)
                except Exception:
                    pass
    try:
        import matplotlib
        return ImageFont.truetype(str(Path(matplotlib.get_data_path()) / "fonts/ttf" / ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")), size)
    except Exception:
        return ImageFont.load_default()

def draw_term(d, tail, tip, color, size, kind, lw):
    x, y = tip; dx, dy = x - tail[0], y - tail[1]; n = math.hypot(dx, dy) or 1
    dx, dy = dx / n, dy / n; wx, wy = -dy * size * .45, dx * size * .45
    if kind == "bar":
        d.line([(x + wx * 1.2, y + wy * 1.2), (x - wx * 1.2, y - wy * 1.2)], fill=color, width=max(3, int(lw * 1.2)))
        return None
    if kind == "arrow":
        poly = [(x, y), (x - dx * size + wx, y - dy * size + wy), (x - dx * size - wx, y - dy * size - wy)]
        d.polygon(poly, fill=color)
        return poly

def draw_poly(d, pts, color, lw, dashed):
    if not dashed:
        d.line(pts, fill=color, width=lw, joint="curve"); return
    on, off = 4 * lw, 2.5 * lw
    for u, v in zip(pts, pts[1:]):
        L = math.dist(u, v); s = 0
        while s < L:
            e = min(L, s + on)
            d.line([(u[0] + (v[0] - u[0]) * s / L, u[1] + (v[1] - u[1]) * s / L), (u[0] + (v[0] - u[0]) * e / L, u[1] + (v[1] - u[1]) * e / L)], fill=color, width=lw)
            s += on + off

def clean_edges(crop, bgcol, k):
    """Remove foreign marks (old arrow tips / bars) that overlap the node outline: only pixel runs that start at the
    crop edge, differ from the outline colour of their line and from the background are repainted."""
    a = np.asarray(crop).astype(float).copy()
    h, w, _ = a.shape
    k = int(max(3, min(k, h // 6, w // 6)))
    def fix(band):  # band[j] = j-th line parallel to the side, j = 0 at the outer edge
        meds = np.median(band, axis=1)
        bad = (np.abs(band - meds[:, None, :]).sum(axis=2) > 90) & (np.abs(band - bgcol).sum(axis=2) > 90)
        run = np.cumprod(bad, axis=0).astype(bool)  # edge-connected only
        if run.any(axis=0).mean() < 0.4:
            for j in range(band.shape[0]):
                band[j][run[j]] = meds[j]
        return band
    a[:k] = fix(a[:k].copy())
    a[h - k:] = fix(a[h - k:][::-1].copy())[::-1]
    a[:, :k] = fix(a[:, :k].transpose(1, 0, 2).copy()).transpose(1, 0, 2)
    a[:, w - k:] = fix(a[:, w - k:].transpose(1, 0, 2)[::-1].copy())[::-1].transpose(1, 0, 2)
    return Image.fromarray(a.clip(0, 255).astype(np.uint8))

def png_uri(im):
    b = io.BytesIO(); im.save(b, format="PNG")
    return "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()

def render(plan, out_dir):
    out_dir = Path(out_dir); out_dir.mkdir(parents=True, exist_ok=True)
    src = Image.open(plan["original"]).convert("RGB")
    W, H = plan["size"]
    canvas = Image.new("RGB", (W, H), plan.get("background", "#ffffff"))
    d = ImageDraw.Draw(canvas)
    ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
    svg = ET.Element("svg", {"xmlns": "http://www.w3.org/2000/svg", "width": str(W), "height": str(H), "viewBox": f"0 0 {W} {H}"})
    ET.SubElement(svg, "rect", {"width": "100%", "height": "100%", "fill": plan.get("background", "#ffffff")})
    lw = plan["line_width"]; head = plan["head_size"]
    blocks = [n["rect"] for n in plan["nodes"]] + [x["rect"] for x in plan.get("extras", [])]
    rects = {n["id"]: n["rect"] for n in plan["nodes"]}
    previous, routes, labels_to_draw = [], [], []
    pad = plan.get("clearance", max(30, int(1.5 * head)))
    for k, e in enumerate(plan["edges"]):
        s, t = rects[e["source"]], rects[e["target"]]
        ss, sf, ts, tf = e["ports"]
        a = port_xy(s, ss, sf); b = port_xy(t, ts, tf)
        sgap = 4 + lw if e["start"] == "bar" else 0; egap = 4 + lw if e["end"] == "bar" else 0
        a = ext(a, ss, sgap); b = ext(b, ts, egap)
        if e.get("via"):
            stops = [tuple(v) for v in e["via"]]
            pts = [a, ext(a, ss, pad)] + stops + [ext(b, ts, pad), b]
            pts = simplify(pts)
        elif e.get("lane") is not None:
            pts = simplify(lane_route(a, ss, b, ts, (e["lane"], pad)))
        else:
            boxes = [(l - pad, tt - pad, r + pad, bb + pad) for l, tt, r, bb in blocks]
            p1, p2 = ext(a, ss, pad + 1), ext(b, ts, pad + 1)
            mid = route(p1, p2, boxes, (W, H), previous)
            pts = simplify([a] + (mid or [p1, (p1[0], p2[1]), p2]) + [b])
        color = e.get("color", "#333a45")
        draw_poly(d, pts, color, lw, e.get("dashed"))
        draw_term(d, pts[-2], pts[-1], color, head if e["end"] == "arrow" else head * 0.9, e["end"], lw)
        draw_term(d, pts[1], pts[0], color, head if e["start"] == "arrow" else head * 0.9, e["start"], lw)
        g = ET.SubElement(svg, "g", {"id": f"link-{k+1}", "data-source": e["source"], "data-target": e["target"],
                                     "data-start": e["start"], "data-end": e["end"]})
        ET.SubElement(g, "title").text = f'{e["source"]} -> {e["target"]} ({e.get("type") or e["end"]})'
        at = {"points": " ".join(f"{x},{y}" for x, y in pts), "stroke": color, "stroke-width": str(lw), "fill": "none"}
        if e.get("dashed"): at["stroke-dasharray"] = f"{4*lw} {2.5*lw}"
        ET.SubElement(g, "polyline", at)
        for tail, tip, kind in ((pts[-2], pts[-1], e["end"]), (pts[1], pts[0], e["start"])):
            x, y = tip; dx, dy = x - tail[0], y - tail[1]; n = math.hypot(dx, dy) or 1; dx, dy = dx / n, dy / n
            wx, wy = -dy * head * .45, dx * head * .45
            if kind == "arrow":
                ET.SubElement(g, "polygon", {"points": f"{x},{y} {x-dx*head+wx},{y-dy*head+wy} {x-dx*head-wx},{y-dy*head-wy}", "fill": color})
            elif kind == "bar":
                ET.SubElement(g, "line", {"x1": str(x + wx * 1.2), "y1": str(y + wy * 1.2), "x2": str(x - wx * 1.2), "y2": str(y - wy * 1.2), "stroke": color, "stroke-width": str(max(3, int(lw * 1.2)))})
        if e.get("label"):
            fl = get_font(plan.get("label_font", 26)); tw = d.textlength(str(e["label"]), font=fl) + 30
            segs = sorted(zip(pts, pts[1:]), key=lambda uv: -(math.dist(*uv) + (1e5 if uv[0][1] == uv[1][1] and math.dist(*uv) >= tw else 0)))
            labels_to_draw.append((e["label"], segs[0], color, g))
        previous.extend(zip(pts, pts[1:]))
        routes.append({"source": e["source"], "target": e["target"], "end": e["end"], "start": e["start"], "points": pts})
    src_bg = background_model(np.asarray(src))
    for n in plan["nodes"]:
        l, t, r, b = n["rect"]
        crop = None
        if n.get("crop"):
            c = [int(v) for v in n["crop"]]
            crop = src.crop(tuple(c))
            if n.get("clean_edges", True):
                crop = clean_edges(crop, src_bg[min(len(src_bg) - 1, (c[1] + c[3]) // 2)], lw + 2)
            crop = crop.resize((r - l, b - t), Image.Resampling.LANCZOS)
        if crop is not None:
            canvas.paste(crop, (l, t))
            gg = ET.SubElement(svg, "g", {"data-node": n["id"]}); ET.SubElement(gg, "title").text = n["label"]
            ET.SubElement(gg, "image", {"x": str(l), "y": str(t), "width": str(r - l), "height": str(b - t), "{http://www.w3.org/1999/xlink}href": png_uri(crop)})
        else:  # redraw fallback when the node could not be located in the original
            fill = n.get("fill", "#eef2f7"); edge = n.get("edge", "#4a5568")
            d.rounded_rectangle([l, t, r, b], radius=18, fill=fill, outline=edge, width=max(3, lw))
            f = get_font(n.get("font", 30), True)
            lines = wrap_text(d, n["label"], f, r - l - 30)
            ty = (t + b) / 2 - len(lines) * (f.size + 6) / 2
            for ln in lines:
                d.text(((l + r) / 2, ty + f.size / 2), ln, font=f, fill="#151a22", anchor="mm"); ty += f.size + 6
            gg = ET.SubElement(svg, "g", {"data-node": n["id"]})
            ET.SubElement(gg, "rect", {"x": str(l), "y": str(t), "width": str(r - l), "height": str(b - t), "rx": "18", "fill": fill, "stroke": edge})
            ET.SubElement(gg, "text", {"x": str((l + r) / 2), "y": str((t + b) / 2), "text-anchor": "middle", "font-size": str(f.size)}).text = n["label"]
    for x in plan.get("extras", []):
        l, t, r, b = x["rect"]
        crop = src.crop(tuple(x["crop"]))
        if x.get("keep_only"):  # free text: keep only the word boxes, blank stray connector pieces
            m = Image.new("L", crop.size, 0); dm = ImageDraw.Draw(m)
            for kb in x["keep_only"]:
                dm.rectangle([kb[0] - x["crop"][0], kb[1] - x["crop"][1], kb[2] - x["crop"][0], kb[3] - x["crop"][1]], fill=255)
            c = x["crop"]
            ca = np.asarray(crop).astype(float)
            soft = np.clip((np.abs(ca - src_bg[c[1]:c[3]][:, None, :]).sum(axis=2) - 15) / 60, 0, 1)  # text strokes only
            m = Image.fromarray((np.asarray(m) / 255 * soft * 255).astype(np.uint8))
            crop = Image.composite(crop, Image.new("RGB", crop.size, plan.get("background", "#ffffff")), m)
        crop = crop.resize((r - l, b - t), Image.Resampling.LANCZOS)
        canvas.paste(crop, (l, t))
        gg = ET.SubElement(svg, "g", {"data-extra": x["id"]})
        ET.SubElement(gg, "image", {"x": str(l), "y": str(t), "width": str(r - l), "height": str(b - t), "{http://www.w3.org/1999/xlink}href": png_uri(crop)})
    fsz = plan.get("label_font", 26)
    f = get_font(fsz)
    for text, (u, v), color, g in labels_to_draw:
        cx, cy = (u[0] + v[0]) / 2, (u[1] + v[1]) / 2
        tw = d.textlength(text, font=f)
        if u[1] == v[1]: box = [cx - tw / 2 - 8, cy - fsz - 14, cx + tw / 2 + 8, cy - 6]
        else: box = [cx + 10, cy - fsz / 2 - 6, cx + tw + 26, cy + fsz / 2 + 6]
        if box[2] > W - 4: box = [box[0] - (box[2] - (W - 4)), box[1], W - 4, box[3]] if u[1] == v[1] else [cx - tw - 26, box[1], cx - 10, box[3]]
        if box[0] < 4: box = [4, box[1], 4 + box[2] - box[0], box[3]]
        if box[1] < 4: box = [box[0], 4, box[2], 4 + box[3] - box[1]]
        d.rectangle(box, fill=plan.get("background", "#ffffff"))
        d.text(((box[0] + box[2]) / 2, (box[1] + box[3]) / 2), text, font=f, fill=color, anchor="mm")
        ET.SubElement(g, "text", {"x": str((box[0] + box[2]) / 2), "y": str((box[1] + box[3]) / 2 + fsz / 3), "text-anchor": "middle", "font-size": str(fsz), "fill": color}).text = text
    fig = out_dir / plan.get("figure_name", "figure.png")
    canvas.save(fig)
    ET.ElementTree(svg).write(out_dir / (Path(fig).stem + ".svg"), encoding="utf-8", xml_declaration=True)
    return fig, routes

def wrap_text(d, text, f, width):
    out, line = [], ""
    for w in re.split(r"(\s+)", text):
        t = line + w
        if d.textlength(t.strip(), font=f) <= width or not line.strip():
            line = t
        else:
            out.append(line.strip()); line = w
    if line.strip(): out.append(line.strip())
    return out

# ---------------------------------------------------------------------------------------------- verify
def probe_end(a, pts, at_end, color, head, lw, rects=()):
    """Classify the terminator actually drawn at one end of a routed connector: arrow, bar or none."""
    h, w, _ = a.shape
    col = np.array([int(color[i:i + 2], 16) for i in (1, 3, 5)], float)
    tip, tail = (pts[-1], pts[-2]) if at_end else (pts[0], pts[1])
    dx, dy = tip[0] - tail[0], tip[1] - tail[1]; n = math.hypot(dx, dy) or 1; dx, dy = dx / n, dy / n
    px, py = -dy, dx
    def inked(s, o):
        x, y = tip[0] - dx * s + px * o, tip[1] - dy * s + py * o
        xi, yi = int(round(x)), int(round(y))
        if any(l - 2 <= xi <= r + 2 and t - 2 <= yi <= b + 2 for l, t, r, b in rects):
            return False  # node artwork, not connector ink
        win = a[max(0, yi - 1):min(h, yi + 2), max(0, xi - 1):min(w, xi + 2)].reshape(-1, 3).astype(float)
        return win.size > 0 and bool((np.abs(win - col).sum(axis=1) < 120).any())
    o_head = max(0.22 * head, lw * 0.5 + 3)
    arrow = inked(0.7 * head, o_head) and inked(0.7 * head, -o_head)
    bar = inked(0, 0.4 * head) and inked(0, -0.4 * head) and not arrow
    return "arrow" if arrow else ("bar" if bar else "none")

def verify(plan, fig_path, routes):
    a = np.asarray(Image.open(fig_path).convert("RGB"))
    lw, head = plan["line_width"], plan["head_size"]
    colors = {(e["source"], e["target"]): e.get("color", "#333a45") for e in plan["edges"]}
    per_edge = []
    rects = [n["rect"] for n in plan["nodes"]] + [x["rect"] for x in plan.get("extras", [])]
    for r, e in zip(routes, plan["edges"]):
        c = colors[(e["source"], e["target"])]
        got_t = probe_end(a, r["points"], True, c, head if e["end"] == "arrow" else head * 0.9, lw, rects)
        got_s = probe_end(a, r["points"], False, c, head if e["start"] == "arrow" else head * 0.9, lw, rects)
        per_edge.append({"edge": f'{e["source"]}->{e["target"]}', "target_end": {"expected": e["end"], "found": got_t},
                         "source_end": {"expected": e["start"], "found": got_s}, "ok": got_t == e["end"] and got_s == e["start"]})
    # independent scan of every node side (informational: neighbouring connectors can merge and undercount)
    bg = np.tile(np.array([[255, 255, 255]], float), (a.shape[0], 1))
    boxes = {n["id"]: n["rect"] for n in plan["nodes"]}
    found, _ = terminators(a, bg, boxes, lw=lw, band=int(head * 1.15) + 2, exclude=[x["rect"] for x in plan.get("extras", [])])
    expect = {}
    for e in plan["edges"]:
        expect.setdefault(e["target"], []).append(e["end"])
        if e["start"] != "none": expect.setdefault(e["source"], []).append(e["start"])
    scan = []
    for nid in boxes:
        want = sorted(k for k in expect.get(nid, []) if k != "none")
        got = sorted(t["kind"] for t in found.get(nid, []) if t["kind"] != "none")
        scan.append({"node": nid, "expected_terminators": want, "found_terminators": got, "ok": want == got})
    geo = []
    for r in routes:
        bad = []
        for nid, (l, t, rr, b) in boxes.items():
            if nid in (r["source"], r["target"]): continue
            for (x1, y1), (x2, y2) in zip(r["points"], r["points"][1:]):
                if max(min(x1, x2), l) < min(max(x1, x2), rr) + (1 if x1 == x2 else 0) and max(min(y1, y2), t) < min(max(y1, y2), b) + (1 if y1 == y2 else 0):
                    bad.append(nid)
        geo.append({"edge": f'{r["source"]}->{r["target"]}', "crosses_nodes": sorted(set(bad))})
    W, H = plan["size"]
    return {"per_edge": per_edge, "all_terminators_ok": all(x["ok"] for x in per_edge),
            "node_side_scan": scan, "node_side_scan_agrees": all(c["ok"] for c in scan),
            "routes": geo, "no_route_crosses_a_node": all(not g["crosses_nodes"] for g in geo),
            "size": [W, H], "portrait": H > W, "orientation_requested": plan["orientation"]}

# ---------------------------------------------------------------------------------------------- report
def has_cjk(s):
    return bool(re.search(r"[一-鿿]", s or ""))

def draft_changes(case, plan, insp, ver, zh):
    L = lambda en, cn: cn if zh else en
    lab = {n["id"]: n["label"] for n in plan["nodes"]}
    lines = [f"# {L('Change log', '修改说明')}: {case.get('case_id','')} {case.get('title','')}".strip(), ""]
    lines += [f"## 1. {L('Relations corrected (relations.json is the reference)', '关系方向校正（以 relations.json 为准）')}", ""]
    lines += [L("| # | relation (source -> target) | type | in the original figure | now |", "| # | 关系（源 -> 目标） | 类型 | 原图中的画法 | 现在 |"), "|---|---|---|---|---|"]
    for k, e in enumerate(plan["edges"], 1):
        ev = e.get("original_evidence", "")
        sym = {"arrow": L("arrowhead", "箭头"), "bar": L("flat bar (inhibition)", "平头横杠（抑制）")}[e["end"]]
        now = L(f"{sym} at {lab[e['target']]}", f"{sym}落在 {lab[e['target']]} 一侧")
        if e["start"] != "none": now += L(" and at the source (bidirectional)", "，源端同样有箭头（双向）")
        if e.get("dashed"): now += L(", dashed line kept", "，保留虚线")
        lines.append(f"| {k} | {lab[e['source']]} -> {lab[e['target']]} | {e.get('type') or e['end']} | {ev} | {now} |")
    lines += ["", f"## 2. {L('Layout', '版面调整')}", ""]
    ow, oh = insp["original_size"]; W, H = plan["size"]
    lines.append(L(f"- Original canvas {ow} x {oh} px; new canvas {W} x {H} px ({'portrait' if H > W else 'landscape'}), {plan['orientation']} reading order.",
                   f"- 原图 {ow} x {oh} 像素；新图 {W} x {H} 像素（{'纵向' if H > W else '横向'}画幅），{'自上而下' if plan['orientation']=='vertical' else '自左向右'}阅读。"))
    for n, row in enumerate(plan["rows"], 1):
        lines.append(L(f"- Row {n}: " if plan['orientation'] == 'vertical' else f"- Column {n}: ", f"- 第 {n} {'行' if plan['orientation']=='vertical' else '列'}：") + ", ".join(lab[i] for i in row))
    lines.append(L("- Every node is the original artwork cropped from original.png and pasted unchanged (scale "
                   f"{plan['scale']:.2f}); only connectors were redrawn, so no old arrow survives.",
                   f"- 每个节点都是从 original.png 原样裁出的图块（缩放 {plan['scale']:.2f}），文字、配色和图标未改；所有连线重新绘制，旧箭头不会残留。"))
    for x in plan.get("extras", []):
        lines.append(L(f"- Kept element '{x['id']}' (cropped from the original) at the {x['where']}.", f"- 保留原图元素“{x['id']}”（原样裁切），放在{ {'top':'顶部','bottom':'底部'}.get(x['where'], x['where']) }。"))
    lines += ["", f"## 3. {L('Checks on the produced figure', '成图自检')}", ""]
    lines.append(L(f"- Terminator at both ends of every connector, read back from the pixels of figure.png: {'all match relations.json' if ver['all_terminators_ok'] else 'MISMATCH, see below'}.",
                   f"- 逐条连线从 figure.png 像素读回两端的终端符号（箭头/横杠/无）：{'与 relations.json 全部一致' if ver['all_terminators_ok'] else '存在不一致，见下'}。"))
    for x in ver["per_edge"]:
        if not x["ok"]:
            lines.append(f"  - {x['edge']}: target {x['target_end']}, source {x['source_end']}")
    lines.append(L(f"- Connectors crossing a node: {'none' if ver['no_route_crosses_a_node'] else 'present'}.", f"- 连线穿过节点：{'无' if ver['no_route_crosses_a_node'] else '有'}。"))
    lines += ["", f"## 4. {L('For the author to confirm', '需作者确认')}", ""]
    for q in plan.get("open_points", []):
        lines.append(f"- {q}")
    return "\n".join(lines) + "\n"

# ------------------------------------------------------------------------------------------------- main
def cmd_run(args):
    case_path = Path(args.case); case = load_json(case_path); inp = case_path.parent
    out = Path(args.out); work = Path(args.work); out.mkdir(parents=True, exist_ok=True); work.mkdir(parents=True, exist_ok=True)
    files = [Path(f["path"]) if Path(f["path"]).exists() else inp / Path(f["path"]).name for f in case.get("input_files", [])]
    if not files:
        files = list(inp.iterdir())
    imgs = [f for f in files if f.suffix.lower() in (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp")]
    img_path = next((f for f in imgs if re.search(r"orig|source|input|before|figure", f.name, re.I)), imgs[0] if imgs else None)
    rel_path = next((f for f in files if f.suffix == ".json" and re.search(r"relat|edge|graph|link|topolog", f.name, re.I)), None)
    if rel_path is None:
        rel_path = next(f for f in files if f.suffix == ".json" and "scope" not in f.name and f.name != "case.json")
    task_txt = ""
    tf = case.get("task_file")
    for p in ([Path(tf), inp / Path(tf).name] if tf else []) + [inp / "task.md"]:
        if p.exists(): task_txt = p.read_text(encoding="utf-8"); break
    rel = load_json(rel_path)
    nodes, edges, meta = normalise(rel)
    im = Image.open(img_path).convert("RGB"); a = np.asarray(im)
    bg = background_model(a)
    words, ocr_note = run_ocr(img_path, work)
    lines = ocr_lines(words); taken = []; notes = []
    zh = has_cjk(task_txt)
    T = lambda en, cn: cn if zh else en
    H0, W0 = a.shape[:2]
    for n in nodes.values():
        b = n["bbox"]
        if b and max(b) <= 1.5:  # normalised coordinates
            n["bbox"] = [b[0] * W0, b[1] * H0, b[2] * W0, b[3] * H0]
    for nid, n in nodes.items():
        if n["bbox"]:
            n["box"] = refine_box(a, bg, n["bbox"]); n["box_source"] = "relations.json bbox, snapped to border"
        else:
            tb, sc, gb = locate_label(n["label"], lines, taken, a, bg)
            if tb:
                taken.append(tb)
                n["box"] = gb; n["box_source"] = f"OCR label match ({sc:.2f}) + region growing"
                n["label_box"] = tb
            else:
                n["box"] = None; n["box_source"] = "not found: redrawn as a labelled box"
                notes.append(T(f"Node '{n['label']}' was not located in the original; it is redrawn as a plain labelled box.", f"节点“{n['label']}”未能在原图中定位，已按标签重绘为简单方框，请核对其外观。"))
    boxes = {k: n["box"] for k, n in nodes.items() if n["box"]}
    # sanity: overlapping/huge boxes
    H0, W0 = a.shape[:2]
    for k in list(boxes):
        l, t, r, b = boxes[k]
        if (r - l) * (b - t) > 0.35 * W0 * H0 or r - l < 20 or b - t < 12:
            notes.append(T(f"Box for '{nodes[k]['label']}' looked implausible {boxes[k]}; redrawn instead.", f"节点“{nodes[k]['label']}”的定位框异常 {boxes[k]}，已改为重绘，请核对。"))
            nodes[k]["box"] = None; del boxes[k]
    for k in list(boxes):
        l, t, r, b = boxes[k]
        others = [j for j in boxes if j != k and nodes[j].get("label_box") and l <= nodes[j]["label_box"][0] and nodes[j]["label_box"][2] <= r and t <= nodes[j]["label_box"][1] and nodes[j]["label_box"][3] <= b]
        if others:
            notes.append(T(f"Box for '{nodes[k]['label']}' also contains another node label; redrawn instead.", f"节点“{nodes[k]['label']}”的定位框包含了其他节点文字，已改为重绘，请核对。"))
            nodes[k]["box"] = None; del boxes[k]
    terms, lw = terminators(a, bg, boxes)
    # original evidence per relation
    zh = has_cjk(task_txt)
    def heads(nid): return [t for t in terms.get(nid, []) if t["kind"] != "none"]
    def expected(nid): return sum(1 for x in edges if x["target"] == nid) + sum(1 for x in edges if x["source"] == nid and x["start"] != "none")
    surplus = {nid: len(heads(nid)) - expected(nid) for nid in boxes}
    outdeg = {nid: sum(1 for x in edges if x["source"] == nid) for nid in nodes}
    for e in edges:
        s_, t_ = e["source"], e["target"]
        if s_ not in boxes or t_ not in boxes:
            e["original_evidence"] = "n/a (node not located)" if not zh else "无法判断（节点未定位）"
        elif surplus.get(s_, 0) > 0:
            from collections import Counter
            exp_k = Counter([x["end"] for x in edges if x["target"] == s_] + [x["start"] for x in edges if x["source"] == s_ and x["start"] != "none"])
            kinds = sorted((Counter(t["kind"] for t in heads(s_)) - exp_k).keys()) or ["arrow"]
            sure = surplus[s_] >= outdeg[s_]
            e["original_evidence"] = (f"{'/'.join(kinds)} drawn at the source end: direction reversed" if sure else "extra terminator at the source: probably reversed") if not zh else \
                (f"终端符号（{'/'.join({'arrow':'箭头','bar':'横杠'}[k] for k in kinds)}）画在源端：方向画反" if sure else "源端有多余终端符号：很可能画反")
            e["reversed_in_original"] = True
    for e in edges:
        if "original_evidence" in e:
            continue
        t_ = e["target"]
        n_in = sum(1 for x in edges if x["target"] == t_ and not x.get("reversed_in_original"))
        got = sum(1 for t in heads(t_) if t["kind"] == e["end"])
        e["original_evidence"] = ("correct direction" if not zh else "方向正确") if got >= 1 and len(heads(t_)) >= n_in else \
            ("terminator at the target not detected" if not zh else "目标端未检测到终端符号")
    # orientation
    want = args.orient
    blob = task_txt + json.dumps(rel, ensure_ascii=False)
    if want == "auto":
        if re.search(r"竖排|纵向|竖版|竖向|自上而下|top-to-bottom|vertical|portrait|单栏", blob, re.I): want = "vertical"
        elif re.search(r"横排|横向|自左向右|left-to-right|horizontal|landscape", blob, re.I): want = "horizontal"
        else: want = "vertical" if W0 >= H0 else "horizontal"
    # sizes
    for k, n in nodes.items():
        if n["box"]:
            n["w"], n["h"] = n["box"][2] - n["box"][0], n["box"][3] - n["box"][1]
        else:
            n["w"], n["h"] = 420, 160
    med_w = float(np.median([n["w"] for n in nodes.values()]))
    scale = min(1.0, 620 / med_w) if med_w > 0 else 1.0
    # extras: title / legend / footnote clusters outside nodes and not edge labels
    extras = find_extras(a, bg, boxes, words, edges, nodes)
    layer, back = layering(nodes, edges)
    orig_pos = {k: ((n["box"][1] + n["box"][3]) / 2, (n["box"][0] + n["box"][2]) / 2) if want == "vertical" else ((n["box"][0] + n["box"][2]) / 2, (n["box"][1] + n["box"][3]) / 2)
                for k, n in nodes.items() if n["box"]}
    med_h = float(np.median([n["h"] for n in nodes.values()]))
    gap = int(max(60, 0.16 * med_w * scale, 3.4 * 4.6 * max(3, lw) + 6 * max(3, lw)))
    max_in = max([sum(1 for e in edges if e["target"] == i) for i in nodes] + [1])
    vgap = int(max(150, 0.5 * med_h * scale + 30 * max_in))
    max_per_row = args.max_per_row or (3 if want == "vertical" else 4)
    top = [x for x in extras if x["where"] == "top"]; bottom = [x for x in extras if x["where"] != "top"]
    title_h = sum(x["h"] * scale + 30 for x in top)
    rects, W, H, grid = plan_layout(nodes, edges, layer, back, want, max_per_row, (gap, vgap), scale, orig_pos,
                                    [{"w": x["w"] * scale} for x in extras], title_h)
    if back and want == "vertical":
        W += int(max(80, gap) + 3 * max(3, lw) * len(back))  # free lane on the right for feedback/upward edges
        for i in rects:
            rects[i][1] += int(max(60, 0.45 * vgap)); rects[i][3] += int(max(60, 0.45 * vgap))
        H += int(max(60, 0.45 * vgap))
    ylim = H
    placed_extras = []
    y = 24
    for x in top:
        w, h = int(x["w"] * scale), int(x["h"] * scale)
        placed_extras.append({"id": x["id"], "where": "top", "crop": x["box"], "keep_only": x.get("keep_only"), "rect": [int((W - w) / 2), y, int((W - w) / 2) + w, y + h]}); y += h + 30
    y = ylim + 10
    for x in bottom:
        w, h = int(x["w"] * scale), int(x["h"] * scale)
        placed_extras.append({"id": x["id"], "where": "bottom", "crop": x["box"], "keep_only": x.get("keep_only"), "rect": [int((W - w) / 2), int(y), int((W - w) / 2) + w, int(y) + h]}); y += h + 30
    H = int(max(H, y + 20))
    if want == "vertical" and H <= W:
        notes.append(T("The stacked rows came out wider than tall, so the vertical spacing between rows was increased to give a portrait canvas.", "按行堆叠后画面宽大于高，已加大行间距以得到纵向画幅。"))
        extra = int(W * 1.15 - H) + 1; L_ = len(grid)
        for idx, row in enumerate(grid):
            for i in row:
                rects[i][1] += int(extra * idx / max(1, L_)); rects[i][3] += int(extra * idx / max(1, L_))
        for x in placed_extras:
            if x["where"] == "bottom": x["rect"][1] += extra; x["rect"][3] += extra
        H += extra
    ports = assign_ports(edges, rects, back, want)
    term_colors = {}
    for lst in terms.values():
        for t in lst:
            if t["kind"] != "none": term_colors.setdefault(t["kind"], []).append(t["color"])
    def pick_color(e):
        rc = e["raw"].get("color") or e["raw"].get("colour")
        if isinstance(rc, str) and re.match(r"^#[0-9a-fA-F]{6}$", rc): return rc
        cs = term_colors.get(e["end"]) or sum(term_colors.values(), [])
        if not cs: return "#333a45"
        rgb = np.median([[int(c[i:i + 2], 16) for i in (1, 3, 5)] for c in cs], axis=0)
        return "#%02x%02x%02x" % tuple(int(v) for v in rgb)
    lane_x = max(r[2] for r in rects.values()) + max(40, gap * 0.5)
    row_of = {i: n for n, row in enumerate(grid) for i in row}
    plan_edges = []
    for k, e in enumerate(edges):
        pe = {kk: e[kk] for kk in ("source", "target", "type", "label", "end", "start", "dashed", "feedback")}
        pe["ports"] = list(ports[k]); pe["color"] = pick_color(e); pe["original_evidence"] = e.get("original_evidence", "")
        if k in back and want == "vertical":
            off = 3 * max(3, lw) * sum(1 for j in back if j < k)
            s_r, t_r = rects[e["source"]], rects[e["target"]]
            x = lane_x + off; sy = (s_r[1] + s_r[3]) / 2
            same_row = [rects[i] for i in grid[row_of[e["target"]]]]
            if t_r[2] >= max(r[2] for r in same_row):
                pe["ports"] = ["E", 0.5, "E", 0.5]; ty = (t_r[1] + t_r[3]) / 2
                pe["via"] = [[x, sy], [x, ty]]
            else:
                pe["ports"] = ["E", 0.5, "N", 0.5]; tx = (t_r[0] + t_r[2]) / 2
                cy = min(r[1] for r in same_row) - max(36, 0.45 * vgap) + off
                pe["via"] = [[x, sy], [x, cy], [tx, cy]]
        plan_edges.append(pe)
    open_points = list(notes)
    for e in edges:
        if e.get("original_evidence", "").startswith(("terminator at the target not", "目标端未检测", "n/a", "无法")):
            open_points.append(("Original drawing of " if not zh else "原图中 ") + f"{nodes[e['source']]['label']} -> {nodes[e['target']]['label']}" + (" could not be read reliably; direction set from relations.json." if not zh else " 的画法无法可靠识别，方向按 relations.json 设定。"))
    if not open_points:
        open_points.append("No open issues detected by the automatic checks; please confirm node order within each row." if not zh else "自动检查未发现遗留问题；请确认每一行内节点的左右顺序是否符合习惯。")
    plan = {"original": str(img_path), "size": [int(W), int(H)], "orientation": want, "background": "#ffffff",
            "line_width": int(max(3, lw)), "head_size": int(max(14, 4.6 * max(3, lw))), "scale": scale,
            "label_font": int(max(20, min(34, np.median([w["box"][3] - w["box"][1] for w in words]) * 1.0))) if words else 26,
            "rows": grid,
            "nodes": [{"id": k, "label": n["label"], "crop": n["box"], "rect": rects[k], "box_source": n["box_source"]} for k, n in nodes.items()],
            "edges": plan_edges, "extras": placed_extras, "open_points": open_points}
    (work / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1))
    insp = {"image": str(img_path), "original_size": [W0, H0], "relations_file": str(rel_path), "ocr": ocr_note,
            "nodes": {k: {"label": n["label"], "box": n["box"], "box_source": n["box_source"]} for k, n in nodes.items()},
            "terminators_in_original": terms, "line_width": lw, "edges": [{kk: e[kk] for kk in ("source", "target", "type", "end", "start", "dashed", "feedback", "label")} | {"original_evidence": e.get("original_evidence")} for e in edges],
            "feedback_or_cycle_edges": sorted(back), "orientation": want, "extras_found": [{"id": x["id"], "box": x["box"], "where": x["where"], "text": x["text"]} for x in extras], "notes": notes}
    (work / "inspect.json").write_text(json.dumps(insp, ensure_ascii=False, indent=1))
    finish(plan, out, work, case, insp, zh, args.no_changes)

def find_extras(a, bg, boxes, words, edges, nodes):
    """Title, legend, footnotes and other free text outside the nodes (edge labels excluded), as crop boxes."""
    if not words:
        return []
    h, w, _ = a.shape
    ink = ink_mask(a, bg, tol=90)  # strokes and borders only, not pale fills on tinted backgrounds
    good = [x for x in words if x["conf"] >= 50 and len(re.findall(r"[0-9A-Za-z\u4e00-\u9fff]", x["text"])) >= 2]
    def inside_node(bx):
        cx, cy = (bx[0] + bx[2]) / 2, (bx[1] + bx[3]) / 2
        return any(l - 4 <= cx <= r + 4 and t - 4 <= cy <= b + 4 for l, t, r, b in boxes.values())
    free = [x for x in good if not inside_node(x["box"])]
    lines = ocr_lines(free)
    labels = [norm_txt(str(e.get("label") or "")) for e in edges if e.get("label")]
    keep = []
    for ln in lines:
        t = norm_txt(" ".join(x["text"] for x in ln["words"]))
        if any(lb and (difflib.SequenceMatcher(None, t, lb).ratio() > 0.6 or t in lb) for lb in labels):
            continue
        keep.append(ln)
    # merge lines into blocks
    blocks = []
    for ln in sorted(keep, key=lambda z: z["box"][1]):
        lh = ln["box"][3] - ln["box"][1]
        for bl in blocks:
            bb = bl["box"]
            lh = max(lh, max(x["box"][3] - x["box"][1] for x in bl["lines"]))
            if 0 <= ln["box"][1] - bb[3] < 2.0 * lh and ln["box"][0] < bb[2] + 3 * lh and ln["box"][2] > bb[0] - 6 * lh:
                bl["lines"].append(ln); bl["box"] = [min(bb[0], ln["box"][0]), min(bb[1], ln["box"][1]), max(bb[2], ln["box"][2]), max(bb[3], ln["box"][3])]
                break
        else:
            blocks.append({"lines": [ln], "box": list(ln["box"])})
    top_nodes = min((b[1] for b in boxes.values()), default=h); bot_nodes = max((b[3] for b in boxes.values()), default=0)
    out = []
    for bl in blocks:
        l, t, r, b = bl["box"]; lh = max(10, min(x["box"][3] - x["box"][1] for x in bl["lines"]))
        # enclosing frame (legend box)?
        def scan(pos, step, lo, hi, axis, lim):
            p = pos
            for _ in range(lim):
                p += step
                if p < 0 or p >= (h if axis == 0 else w): return None
                seg = ink[p, lo:hi] if axis == 0 else ink[lo:hi, p]
                if seg.size and seg.mean() > 0.7: return p
            return None
        ft = scan(t, -1, l, r, 0, int(3 * lh)); fb = scan(b, 1, l, r, 0, int(3 * lh))
        frame = None; keep_boxes = None
        if ft is not None and fb is not None:
            fl = scan(l, -1, ft + 2, fb - 1, 1, int(20 * lh)); fr = scan(r, 1, ft + 2, fb - 1, 1, int(20 * lh))
            if fl is not None and fr is not None:
                # re-scan top/bottom across the whole frame width: a legend sample line can mimic a border
                ft2 = scan(t, -1, fl + 2, fr - 1, 0, int(6 * lh)); fb2 = scan(b, 1, fl + 2, fr - 1, 0, int(6 * lh))
                ft, fb = (ft2 if ft2 is not None else ft), (fb2 if fb2 is not None else fb)
                frame = [fl - 2, ft - 2, fr + 3, fb + 3]
        if frame is None:  # include sample glyphs left of the text (unframed legend)
            pad = int(0.3 * lh)
            box = [max(0, l - pad), max(0, t - pad), min(w, r + pad), min(h, b + pad)]
            band = ink[box[1]:box[3], :box[0]]
            cols = np.nonzero(band.any(axis=0))[0]
            if cols.size and len(bl["lines"]) >= 2:
                run = box[0]
                for c in cols[::-1]:
                    if run - c > 2 * lh: break
                    run = c
                box[0] = max(0, run - pad)
            frame = box
            if len(bl["lines"]) <= 2:
                p2 = int(0.3 * lh)
                keep_boxes = [[x["box"][0] - p2, x["box"][1] - p2, x["box"][2] + p2, x["box"][3] + p2] for x in words
                              if box[0] <= (x["box"][0] + x["box"][2]) / 2 <= box[2] and box[1] <= (x["box"][1] + x["box"][3]) / 2 <= box[3]]
        frame = [int(max(0, frame[0])), int(max(0, frame[1])), int(min(w, frame[2])), int(min(h, frame[3]))]
        if any(not (frame[2] <= bl_[0] or frame[0] >= bl_[2] or frame[3] <= bl_[1] or frame[1] >= bl_[3]) for bl_ in boxes.values()):
            continue
        text = " / ".join(" ".join(x["text"] for x in ln["words"]) for ln in bl["lines"])
        if len(re.findall(r"[0-9A-Za-z\u4e00-\u9fff]", text)) < 4:
            continue
        tl = text.lower(); nlines = len(bl["lines"])
        where = "top" if frame[3] <= top_nodes + 5 else "bottom"
        if where == "top" and not any(x["id"] == "title" for x in out) and frame[1] < 0.2 * h: ident = "title"
        elif nlines >= 2 and re.search(r"legend|图例|activat|inhibi|link|line|arrow|promot|established|propos|solid|dash", tl): ident = "legend"
        elif frame[1] >= bot_nodes - 5 and nlines <= 2: ident = "footnote"
        else: ident = "annotation"
        if any(x["id"] == ident for x in out): ident = f"{ident}-{len(out)+1}"
        item = {"id": ident, "box": frame, "where": where, "text": text[:160], "w": frame[2] - frame[0], "h": frame[3] - frame[1]}
        if keep_boxes:
            item["keep_only"] = [[int(v) for v in kb] for kb in keep_boxes]
        out.append(item)
    return out

def finish(plan, out, work, case, insp, zh, no_changes=False):
    fig, routes = render(plan, out)
    ver = verify(plan, fig, routes)
    (work / "routes.json").write_text(json.dumps(routes, ensure_ascii=False))
    (work / "verify.json").write_text(json.dumps(ver, ensure_ascii=False, indent=1))
    # reproducibility record next to the deliverables
    rec = {"plan": plan, "verify": ver}
    (out / "reflow_record.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1))
    if not no_changes:
        (out / "changes.md").write_text(draft_changes(case, plan, insp, ver, zh), encoding="utf-8")
    res = {"case_id": case.get("case_id")}
    for k, spec in (case.get("output_contract") or {}).items():
        v = spec.get("value") if isinstance(spec, dict) else None
        res[k] = v if v else (fig.name if k.startswith("fig") else "changes.md")
    rp = out / "result.json"
    old = load_json(rp) if rp.exists() else {}
    old.update({k: v for k, v in res.items() if k not in old or k == "case_id"})
    rp.write_text(json.dumps(old, ensure_ascii=False, indent=2))
    miss = [str(out / res[k]) for k in res if k != "case_id" and not (out / str(res[k])).exists()]
    print(json.dumps({"figure": str(fig), "size": plan["size"], "orientation": plan["orientation"], "rows": plan["rows"],
                      "all_terminators_ok": ver["all_terminators_ok"], "no_route_crosses_a_node": ver["no_route_crosses_a_node"],
                      "bad_edges": [x for x in ver["per_edge"] if not x["ok"]],
                      "node_side_scan_agrees": ver["node_side_scan_agrees"],
                      "relations": [f'{e["source"]}->{e["target"]} [{e["end"]}{",dashed" if e.get("dashed") else ""}] original: {e.get("original_evidence","")}' for e in plan["edges"]],
                      "extras": [(x["id"], x["where"]) for x in plan.get("extras", [])], "notes": insp.get("notes", []),
                      "missing_outputs": miss}, ensure_ascii=False, indent=1))

def cmd_render(args):
    plan = load_json(args.plan)
    work = Path(args.plan).parent
    insp = load_json(work / "inspect.json")
    case = load_json(args.case)
    task = ""
    tf = Path(case.get("task_file", "/input/task.md"))
    if tf.exists(): task = tf.read_text(encoding="utf-8")
    finish(plan, Path(args.out), work, case, insp, has_cjk(task), args.no_changes)

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run"); r.add_argument("--case", default="/input/case.json"); r.add_argument("--out", default="/app/output")
    r.add_argument("--work", default="/app/work"); r.add_argument("--orient", default="auto", choices=["auto", "vertical", "horizontal"])
    r.add_argument("--max-per-row", type=int, default=0); r.add_argument("--no-changes", action="store_true")
    q = sub.add_parser("render"); q.add_argument("--plan", default="/app/work/plan.json"); q.add_argument("--case", default="/input/case.json")
    q.add_argument("--out", default="/app/output"); q.add_argument("--no-changes", action="store_true")
    a = ap.parse_args()
    (cmd_run if a.cmd == "run" else cmd_render)(a)

if __name__ == "__main__":
    main()
