#!/usr/bin/env python3
"""route-figure CLI: source-traceable apparatus / process-flow / technical-route figures.

  rf.py init                      ingest /input, print task + workorder + material index, write skeleton result.json
  rf.py build [--spec F]          verify spec against material, lay out, write SVG/drawio/DOT/PNG/PDF, run checks,
                                  write /app/output/result.json
  rf.py edit --reason R --op OP   source-preserving edit of the built figure (new version + element-level diff)
  rf.py svgedit --in F --set "old=>new" [--fill ID=#hex]   edit a GIVEN input SVG in place-preserving mode
  rf.py ocr --pdf F --page N | --image F                   OCR a figure page/image into citable units
Docs: SKILL.md, docs/SPEC_FORMAT.md, docs/METHOD.md.
"""
import argparse
import csv
import glob
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rf_ingest  # noqa: E402
import rf_spec  # noqa: E402
import rf_draw  # noqa: E402

VERSION = "route-figure 1.6.0"
OUT = os.environ.get("RF_OUT", "/app/output")
WORKDIR = os.environ.get("RF_WORKDIR", "/app/work")
WORK = rf_ingest.WORK
DEFAULT_SPEC = os.path.join(WORKDIR, "figure.spec.md")
T0 = time.time()


def sha(path_or_bytes):
    h = hashlib.sha256()
    if isinstance(path_or_bytes, (bytes, bytearray)):
        h.update(path_or_bytes)
    else:
        with open(path_or_bytes, "rb") as f:
            h.update(f.read())
    return h.hexdigest()


def load_case():
    p = rf_ingest.find_case()
    if not p:
        return None, {}
    try:
        return p, json.load(open(p, encoding="utf8"))
    except Exception as e:
        return p, {"_error": str(e)}


def contract_keys(case):
    oc = case.get("output_contract")
    if isinstance(oc, dict):
        keys = list(oc.keys())
    elif isinstance(oc, list):
        keys = [k if isinstance(k, str) else (k.get("name") or k.get("key") or str(k)) for k in oc]
    elif isinstance(oc, str):
        keys = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", oc)
    else:
        keys = []
    if "case_id" not in keys:
        keys.insert(0, "case_id")
    return keys


def find_workorder():
    c = sorted(glob.glob(rf_ingest.INPUT + "/**/*workorder*.json", recursive=True)) + \
        sorted(glob.glob(rf_ingest.INPUT + "/**/*figure*.json", recursive=True)) + sorted(glob.glob(rf_ingest.INPUT + "/**/*order*.json",
                                                                                          recursive=True))
    for p in c:
        try:
            return p, json.load(open(p, encoding="utf8"))
        except Exception:
            continue
    return None, None


def walk(obj, path=""):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from walk(v, f"{path}.{k}" if path else k)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from walk(v, f"{path}[{i}]")
    else:
        yield path, obj


def workorder_targets(wo, header):
    """Physical width (mm), dpi and formats from the spec header first, then the workorder."""
    t = {"width_mm": None, "dpi": None, "formats": [], "sources": {}}
    for k in ("width_mm", "dpi"):
        if header.get(k):
            try:
                t[k] = float(re.findall(r"[\d.]+", header[k])[0])
                t["sources"][k] = "spec header"
            except Exception:
                pass
    if wo:
        for path, v in walk(wo):
            lk = path.lower()
            sv = str(v)
            if t["dpi"] is None and re.search(r"dpi|resolution|ppi", lk):
                m = re.findall(r"\d{2,4}", sv)
                if m:
                    t["dpi"] = float(m[0])
                    t["sources"]["dpi"] = f"workorder {path}"
            if t["width_mm"] is None and re.search(r"width|size|canvas|column", lk):
                m = re.search(r"(\d{2,3}(?:\.\d+)?)\s*mm", sv)
                if m:
                    t["width_mm"] = float(m.group(1))
                    t["sources"]["width_mm"] = f"workorder {path}"
                elif re.search(r"width_mm|widthmm", lk) and re.findall(r"[\d.]+", sv):
                    t["width_mm"] = float(re.findall(r"[\d.]+", sv)[0])
                    t["sources"]["width_mm"] = f"workorder {path}"
            if re.search(r"format|export|deliver|output", lk):
                for f in re.findall(r"\b(svg|png|pdf|tiff?|eps|drawio|pptx)\b", sv.lower()):
                    if f not in t["formats"]:
                        t["formats"].append(f)
    if t["width_mm"] is None:
        t["width_mm"], t["sources"]["width_mm"] = 180.0, "default (double-column journal width)"
    if t["dpi"] is None:
        t["dpi"], t["sources"]["dpi"] = 300.0, "default (print raster)"
    t["dpi"] = max(150.0, min(t["dpi"], 1200.0))
    return t


def fc_font(cjk):
    """(family, file) for the text; CJK text needs a CJK-capable font (else boxes)."""
    if cjk and shutil.which("fc-list"):
        rc, out, _ = rf_ingest.run(["fc-list", ":lang=zh", "family", "file", "style"], 20)
        best = None
        for line in out.splitlines():
            if ":" not in line:
                continue
            f, rest = line.split(":", 1)
            fam = rest.split(":")[0].split(",")[0].strip()
            score = 0
            score += 5 if "Sans" in fam else 0
            score += 4 if "SC" in fam or "CN" in fam or "GB" in fam else 0
            score += 3 if re.search(r"Regular|Normal|style=Book", line) else 0
            score -= 6 if re.search(r"Bold|Black|Light|Thin|Medium|Mono", line + fam) else 0
            score += 1 if f.lower().endswith((".ttf", ".otf")) else 0
            if best is None or score > best[0]:
                best = (score, fam, f.strip())
        if best:
            return best[1], best[2]
    if cjk:
        for f in glob.glob("/usr/share/fonts/**/*CJK*", recursive=True) + glob.glob("/System/Library/Fonts/*.ttc"):
            return os.path.basename(f).split(".")[0], f
    try:
        import matplotlib
        p = os.path.join(os.path.dirname(matplotlib.__file__), "mpl-data", "fonts", "ttf", "DejaVuSans.ttf")
        if os.path.exists(p):
            return "DejaVu Sans", p
    except Exception:
        pass
    return "Arial", None


def has_cjk(s):
    return bool(re.search(r"[⺀-鿿＀-￯]", s))


def render_svg_chain(svg_path, png_path, pdf_path, dpi):
    """Fallback renderers for an SVG file. Returns list of (format, tool, ok, msg)."""
    log = []
    try:
        import cairosvg
        cairosvg.svg2png(url=svg_path, write_to=png_path, dpi=dpi, scale=dpi / 96.0)
        cairosvg.svg2pdf(url=svg_path, write_to=pdf_path)
        return [("png+pdf", "cairosvg", True, "")]
    except Exception as e:
        log.append(("png+pdf", "cairosvg", False, str(e)[:120]))
    if shutil.which("rsvg-convert"):
        r1 = rf_ingest.run(["rsvg-convert", "-d", str(int(dpi)), "-p", str(int(dpi)), "-o", png_path, svg_path])[0]
        r2 = rf_ingest.run(["rsvg-convert", "-f", "pdf", "-o", pdf_path, svg_path])[0]
        log.append(("png+pdf", "rsvg-convert", r1 == 0 and r2 == 0, ""))
        if r1 == 0 and r2 == 0:
            return log
    if shutil.which("inkscape"):
        r1 = rf_ingest.run(["inkscape", svg_path, "--export-type=png", f"--export-dpi={int(dpi)}",
                            f"--export-filename={png_path}"], 55)[0]
        r2 = rf_ingest.run(["inkscape", svg_path, "--export-type=pdf", f"--export-filename={pdf_path}"], 55)[0]
        log.append(("png+pdf", "inkscape", r1 == 0 and r2 == 0, ""))
        if r1 == 0 and r2 == 0:
            return log
    for b in ("chromium", "chromium-browser", "google-chrome", "chrome"):
        if shutil.which(b):
            r2 = rf_ingest.run([b, "--headless", "--disable-gpu", "--no-sandbox", f"--print-to-pdf={pdf_path}",
                                "--no-pdf-header-footer", "file://" + os.path.abspath(svg_path)], 55)[0]
            log.append(("pdf", b, r2 == 0, ""))
            if r2 == 0 and shutil.which("pdftoppm"):
                stem = png_path[:-4]
                r1 = rf_ingest.run(["pdftoppm", "-r", str(int(dpi)), "-png", "-singlefile", pdf_path, stem], 55)[0]
                log.append(("png", "pdftoppm", r1 == 0, ""))
                if r1 == 0:
                    return log
            break
    if shutil.which("soffice"):
        d = os.path.dirname(pdf_path)
        r = rf_ingest.run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", d, svg_path], 58)[0]
        made = os.path.splitext(os.path.join(d, os.path.basename(svg_path)))[0] + ".pdf"
        if r == 0 and os.path.exists(made):
            if made != pdf_path:
                shutil.move(made, pdf_path)
            log.append(("pdf", "soffice", True, ""))
            if shutil.which("pdftoppm"):
                r1 = rf_ingest.run(["pdftoppm", "-r", str(int(dpi)), "-png", "-singlefile", pdf_path, png_path[:-4]])[0]
                log.append(("png", "pdftoppm", r1 == 0, ""))
            return log
        log.append(("pdf", "soffice", False, ""))
    return log


# ------------------------------------------------------------------ checks on the exported files

def inspect_png(path, colors, expect_wh):
    res = {"exists": os.path.exists(path)}
    if not res["exists"]:
        return res
    data = open(path, "rb").read()
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        import struct
        res["width_px"], res["height_px"] = struct.unpack(">II", data[16:24])
        m = data.find(b"pHYs")
        if m > 0:
            ppx, ppy, unit = struct.unpack(">IIB", data[m + 4:m + 13])
            if unit == 1:
                res["dpi"] = round(ppx * 0.0254)
    res["expected_px"] = expect_wh
    try:
        from PIL import Image
        im = Image.open(path).convert("RGB")
        w, h = im.size
        k = max(1, max(w, h) // 1400)
        small = im.resize((max(1, w // k), max(1, h // k)), Image.NEAREST)  # NEAREST keeps exact colours
        px = list(small.get_flattened_data() if hasattr(small, 'get_flattened_data') else small.getdata())
        nonwhite = [i for i, p in enumerate(px) if sum(p) < 735]
        res["nonwhite_fraction"] = round(len(nonwhite) / max(1, len(px)), 4)
        sw = small.size[0]
        if nonwhite:
            xs = [i % sw for i in nonwhite]
            ys = [i // sw for i in nonwhite]
            res["content_bbox_frac"] = [round(min(xs) / sw, 3), round(min(ys) / small.size[1], 3),
                                        round((max(xs) + 1) / sw, 3), round((max(ys) + 1) / small.size[1], 3)]
        from collections import Counter
        hist = Counter(px)
        found = {}
        for name, hexc in colors.items():
            c = tuple(int(hexc[i:i + 2], 16) for i in (1, 3, 5))
            found[name] = sum(n for p, n in hist.items() if abs(p[0] - c[0]) + abs(p[1] - c[1]) + abs(p[2] - c[2]) < 24)
        res["legend_colour_pixels"] = found
        res["pixel_backend"] = "PIL"
    except Exception as e:
        res["pixel_backend"] = f"header-only ({str(e)[:60]})"
    return res


def inspect_pdf(path, labels):
    res = {"exists": os.path.exists(path)}
    if not res["exists"]:
        return res
    res["bytes"] = os.path.getsize(path)
    if shutil.which("pdffonts"):
        rc, out, _ = rf_ingest.run(["pdffonts", path], 20)
        rows = [l for l in out.splitlines()[2:] if l.strip()]
        fonts = []
        for r in rows:
            parts = r.split()
            # name type encoding emb sub uni object ID: emb is the 3rd-from-last-but-2 yes/no column
            yn = [p for p in parts if p in ("yes", "no")]
            fonts.append({"name": parts[0], "embedded": yn[0] == "yes" if yn else None})
        res["fonts"] = fonts
        res["all_fonts_embedded"] = all(f["embedded"] for f in fonts) if fonts else None
    else:
        raw = open(path, "rb").read()
        res["fonts_embedded_heuristic"] = bool(re.search(rb"/FontFile[23]?|/CharProcs", raw))
    if shutil.which("pdftotext"):
        rc, out, _ = rf_ingest.run(["pdftotext", "-enc", "UTF-8", path, "-"], 20)
        flat = rf_spec.norm(out)
        miss = [l for l in labels if rf_spec.norm(l) and rf_spec.norm(l) not in flat]
        # wrapped labels are split across lines: test word by word
        miss2 = []
        for l in miss:
            words = [w for w in re.split(r"\s+", l) if rf_spec.norm(w)]
            if not all(rf_spec.norm(w) in flat for w in words):
                miss2.append(l)
        res["labels_extractable"] = f"{len(labels) - len(miss2)}/{len(labels)}"
        res["labels_not_extractable"] = miss2[:8]
        if any(has_cjk(l) for l in labels):
            res["cjk_text_extractable"] = bool(re.search(r"[一-鿿]", out))
    if shutil.which("pdfinfo"):
        rc, out, _ = rf_ingest.run(["pdfinfo", path], 20)
        m = re.search(r"Page size:\s+([\d.]+) x ([\d.]+) pts", out)
        if m:
            res["page_mm"] = [round(float(m.group(1)) / 72 * 25.4, 1), round(float(m.group(2)) / 72 * 25.4, 1)]
    return res


def geometry_checks(fig, spec):
    out = {}
    B = fig.boxes
    ids = list(B)
    ov = []
    for i in range(len(ids)):
        for j in range(i + 1, len(ids)):
            a, b = B[ids[i]], B[ids[j]]
            if a[0] < b[0] + b[2] - 1 and b[0] < a[0] + a[2] - 1 and a[1] < b[1] + b[3] - 1 and b[1] < a[1] + a[3] - 1:
                ov.append((ids[i], ids[j]))
    out["node_overlaps"] = ov
    cross = []
    for p in fig.prims:
        if p["layer"] != "edges" or p["kind"] != "line":
            continue
        e = next((e for e in spec["edges"] if e["id"] == p["owner"]), None)
        for nid, (x, y, w, h) in B.items():
            if e and nid in (e["src"], e["dst"]):
                continue
            for (x0, y0), (x1, y1) in zip(p["pts"], p["pts"][1:]):
                if abs(y0 - y1) < 0.5 and y + 1 < y0 < y + h - 1 and min(x0, x1) < x + w - 1 and max(x0, x1) > x + 1:
                    cross.append((p["owner"], nid))
                    break
                if abs(x0 - x1) < 0.5 and x + 1 < x0 < x + w - 1 and min(y0, y1) < y + h - 1 and max(y0, y1) > y + 1:
                    cross.append((p["owner"], nid))
                    break
    out["edges_through_nodes"] = sorted(set(cross))
    out["edge_crossings"] = rf_draw.crossings(fig)
    x0, y0, x1, y1 = rf_draw.bounds(fig)
    out["content_bounds"] = [round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1)]
    out["canvas"] = [round(fig.W, 1), round(fig.H, 1)]
    out["overflow"] = x0 < -0.5 or y0 < -0.5 or x1 > fig.W + 0.5 or y1 > fig.H + 0.5
    return out


# ------------------------------------------------------------------ build

MAX_PART_LINES, MAX_PART_BYTES = 32, 6500
ELEM_RE = re.compile(r"^\s*[\w\-.]+\s*(\||:\s*[\w\-.]+\s*(->|<->)|(->|<->))")


def part_size(p):
    t = open(p, encoding="utf8").read()
    return sum(1 for l in t.splitlines() if ELEM_RE.match(l)), len(t.encode("utf8"))


def split_spec(path=DEFAULT_SPEC, max_lines=26):
    """Re-chunk the agent's spec (main file + parts) into files of <= max_lines element lines, cut at line
    boundaries; a chunk that starts inside a section repeats that section header. Order and content unchanged."""
    text, parts = read_spec(path)
    chunks, cur, n, section = [], [], 0, None
    for line in text.splitlines():
        st = line.strip()
        if st.startswith("##") or rf_spec.PANEL_RE.match(st):
            section = st if st.startswith("##") else None
        if ELEM_RE.match(line) and (n >= max_lines or sum(len(x.encode("utf8")) + 1 for x in cur) > 5600):
            chunks.append(cur)
            cur, n = ([section] if section else []), 0
        cur.append(line)
        if ELEM_RE.match(line):
            n += 1
    chunks.append(cur)
    for p in parts:
        os.remove(p)
    base = os.path.splitext(path)[0]
    out = []
    for i, c in enumerate(chunks):
        p = path if i == 0 else f"{base}.part{i:02d}.md"
        open(p, "w", encoding="utf8").write("\n".join(c) + "\n")
        out.append(p)
    print(f"SPLIT {len(parts)} file(s) -> {len(out)} file(s) of <= {max_lines} element lines: "
          + ", ".join(os.path.basename(x) for x in out) + ". Content unchanged; now run rf.py build.")


def read_spec(path):
    parts = [path] + sorted(glob.glob(os.path.splitext(path)[0] + ".part*.md"))
    text = ""
    for p in parts:
        if os.path.exists(p):
            text += open(p, encoding="utf8").read().rstrip("\n") + "\n"
    return text, [p for p in parts if os.path.exists(p)]


def make_figure(text, units, idx, wmm, max_hmm=240.0, force=None):
    """Search font factor x ordering variant; prefer layouts that fit the page height, then fewest edge crossings
    and edges through nodes, then larger fonts. Deterministic."""
    if force:  # edits keep the layout candidate of the version they edit, so unrelated elements do not move
        r = make_figure_once(text, units, idx, wmm, *force)
        r[2].choice = tuple(force)
        return r
    best = None
    t_start = time.time()
    for fi, f in enumerate((0.92, 0.84, 0.76)):
        if best is not None and (not best[0][1] or time.time() - t_start > 14):
            break  # a page-fitting layout at larger text exists (or time guard): smaller text cannot win
        for tb in (0, 1):
            for var, cm in ((0, 0), (1, 0), (2, 0), (0, 1), (1, 1), (2, 1)):
                r = make_figure_once(text, units, idx, wmm, f, var, tb, cm)
                fig = r[2]
                hmm = fig.H * r[7] / 72 * 25.4
                minf = min(p["fs"] for p in fig.prims if p["kind"] == "text") * r[7]
                geo = geometry_checks(fig, r[0])
                cross = rf_draw.crossings(fig)
                over = max(0.0, hmm - max_hmm)
                key = (minf < 5.0, over > 0, round(over / 20), cross + 5 * len(geo["edges_through_nodes"]) +
                       8 * len(geo["node_overlaps"]) + 3 * fi, fi, tb, var)
                if best is None or key < best[0]:
                    best = (key, r)
                    r[2].choice = (f, var, tb, cm)
    return best[1]


_CHECK_CACHE = {}


def cached_check(spec, units, idx, key):
    """Source/structure checks do not depend on the layout candidate: compute once per spec text."""
    import copy
    if key not in _CHECK_CACHE:
        _CHECK_CACHE[key] = rf_spec.check(spec, units, idx)
    return copy.deepcopy(_CHECK_CACHE[key])


def make_figure_once(text, units, idx, wmm, factor, variant=0, tb=0, cm=0):
    """Parse (multi-panel aware), check, lay out and scale. Deterministic for a given spec text."""
    spec, panels = rf_spec.parse_multi(text)
    tw_ = wmm / 25.4 * 72 / factor
    for sp_ in [spec] + panels:
        sp_["header"]["_target_w"] = tw_
        sp_["header"]["_variant"] = variant
        sp_["header"]["_plain_cycles"] = cm
        if sp_["header"].get("mode") != "route":
            sp_["header"]["_tb_layer"] = tb
    if panels:
        ver, msgs = {}, []
        step_report = {"numbered": 0, "contiguous": True, "source_order": True, "issues": []}
        allids = [n["id"] for p in panels for n in p["nodes"]]
        dup = sorted({i for i in allids if allids.count(i) > 1})
        if dup:
            msgs.append(("ERROR", f"node ids repeated across panels {dup}: ids must be unique in the figure"))
        for p in panels:
            reqs, p["requirements"] = p["requirements"], []
            v, sr, m = cached_check(p, units, idx, text + "#" + p["letter"])
            p["requirements"] = reqs
            ver.update(v)
            msgs += [(l, f"panel {p['letter']}: {t}") for l, t in m]
            step_report["numbered"] += sr["numbered"]
            step_report["contiguous"] &= sr["contiguous"]
            step_report["source_order"] &= sr["source_order"]
            step_report["issues"] += [f"panel {p['letter']}: {x}" for x in sr["issues"]]
        figs, back = [], set()
        for p in panels:
            f, b = rf_draw.layout(p, legend=False, title=False)
            figs.append(f)
            back |= b
        fig = rf_draw.compose(figs, panels, spec)
        allid = set(allids) | {s_["id"] for s_ in spec["stages"]} | {e["id"] for e in spec["edges"]}
        for rq in spec["requirements"]:
            miss = [i for i in rq["ids"] if i not in allid and i.lower() not in ("legend", "gap", "export", "edit")]
            if miss:
                msgs.append(("WARN", f"requirement '{rq['text'][:40]}' points at unknown ids {miss}"))
    else:
        ver, step_report, msgs = cached_check(spec, units, idx, text)
        fig, back = rf_draw.layout(spec)
    scale = wmm / 25.4 * 72 / fig.W
    if scale > 1.5:  # small drawing: pad the canvas instead of blowing up the fonts
        pad = (fig.W * scale / 1.5 - fig.W) / 2
        for p in fig.prims:
            for k in ("x", "cx"):
                if k in p:
                    p[k] += pad
            if "pts" in p:
                p["pts"] = [(a + pad, b) for a, b in p["pts"]]
        fig.boxes = {k: (v[0] + pad, v[1], v[2], v[3]) for k, v in fig.boxes.items()}
        fig.W += 2 * pad
        scale = wmm / 25.4 * 72 / fig.W
    return spec, panels, fig, back, ver, step_report, msgs, scale


def build(spec_path=DEFAULT_SPEC, stem=None, edit_record=None, quiet=False, sub=False, force=None):
    os.makedirs(OUT, exist_ok=True)
    case_path, case = load_case()
    text, parts = read_spec(spec_path)
    if not text.strip():
        print(f"ERROR no spec at {spec_path}: write it first (docs/SPEC_FORMAT.md)")
        return None
    if os.path.basename(spec_path).startswith("figure.spec") and not sub and edit_record is None:
        big = [(p, *part_size(p)) for p in parts]
        big = [b for b in big if b[1] > MAX_PART_LINES or b[2] > MAX_PART_BYTES]
        if big:
            print("REFUSED: spec file(s) too large for one reply: " + "; ".join(
                f"{os.path.basename(p)} has {n} element lines / {b} bytes" for p, n, b in big) +
                f" (limit {MAX_PART_LINES} lines / {MAX_PART_BYTES} bytes per file). A reply that writes more risks the "
                f"16K-token cut and the 900 s budget. Do NOT rewrite it: run `python3 {os.path.abspath(__file__)} "
                f"split` (re-chunks the files, content unchanged), then build again. Next time write one file per "
                f"panel section (nodes, then edges) and build after each.")
            return None
    upath = os.path.join(WORK, "units.json")
    if not os.path.exists(upath):
        rf_ingest.ingest(case_path)
    units, idx = rf_spec.load_units(upath)
    wo_path, wo = find_workorder()
    spec0, _ = rf_spec.parse_multi(text)
    tgt = workorder_targets(wo, spec0["header"])
    wmm = tgt["width_mm"]
    max_h = float(re.findall(r"[\d.]+", spec0["header"].get("height_mm", "240"))[0])
    spec, panels, fig, back, ver, step_report, msgs, scale = make_figure(text, units, idx, wmm, max_h, force)
    fig_id = re.sub(r"[^\w\-]+", "_", spec["header"].get("figure_id") or (wo or {}).get("figure_id", "") or "figure")
    stem = stem or fig_id
    hmm = fig.H * scale / 72 * 25.4
    min_font_pt = round(min(p["fs"] for p in fig.prims if p["kind"] == "text") * scale, 2)
    labels = [n["label"] for n in spec["nodes"]] + [s["label"] for s in spec["stages"]] + \
             [e["label"] for e in spec["edges"] if e["label"]]
    cjk = any(has_cjk(l) for l in labels) or has_cjk(spec["header"].get("title", ""))
    family, font_file = fc_font(cjk)
    font_family = f"'{family}', 'Noto Sans CJK SC', 'Source Han Sans SC', 'Microsoft YaHei', 'DejaVu Sans', Arial, " \
                  f"sans-serif" if cjk else f"'{family}', 'DejaVu Sans', Arial, Helvetica, sans-serif"
    spec_copy = os.path.join(OUT, f"{stem}.spec.md")
    open(spec_copy, "w", encoding="utf8").write(text)
    attrs = {}
    for it in spec["nodes"] + spec["edges"] + spec["stages"]:
        v = ver.get(it["id"], {})
        a = f' data-type="{it.get("type", "stage")}" data-source="{",".join(v.get("refs", []))}" ' \
            f'data-verification="{v.get("status", "")}"'
        if it.get("attrs", {}).get("step"):
            a += f' data-step="{it["attrs"]["step"]}"'
        attrs[it["id"]] = a
    meta = {"width_mm": wmm, "height_mm": hmm, "scale": scale, "spec_file": os.path.basename(spec_copy),
            "spec_sha": sha(text.encode("utf8")), "attrs": attrs}
    svg_text = rf_draw.svg(fig, spec, meta, font_family)
    svg_path = os.path.join(OUT, f"{stem}.svg")
    open(svg_path, "w", encoding="utf8").write(svg_text)
    # reproducibility: an independent second layout pass from the saved spec must give the same SVG bytes
    f_, v_, t_, c_ = getattr(fig, "choice", (0.92, 0, 0, 0))
    spec2, _, fig2, _, _, _, _, _ = make_figure_once(open(spec_copy, encoding="utf8").read(), units, idx, wmm, f_, v_, t_,
                                                     c_)
    svg2 = rf_draw.svg(fig2, spec2, meta, font_family)
    reproducible = sha(svg2.encode("utf8")) == sha(svg_text.encode("utf8"))
    drawio_path = os.path.join(OUT, f"{stem}.drawio")
    open(drawio_path, "w", encoding="utf8").write(rf_draw.drawio(fig, spec))
    dot_path = os.path.join(OUT, f"{stem}.dot")
    open(dot_path, "w", encoding="utf8").write(rf_draw.dot(spec))
    png_path, pdf_path = os.path.join(OUT, f"{stem}.png"), os.path.join(OUT, f"{stem}.pdf")
    export_log = []
    mpl_info = {}
    try:
        ok, mpl_info = rf_draw.render_mpl(fig, meta, png_path, pdf_path, font_file, int(tgt["dpi"]))
        export_log.append(("png+pdf", mpl_info.get("renderer", "matplotlib"), ok, "; ".join(mpl_info.get("warnings",
                                                                                                          []))))
    except Exception as e:
        ok = False
        export_log.append(("png+pdf", "matplotlib", False, str(e)[:160]))
    if not ok or not (os.path.exists(png_path) and os.path.exists(pdf_path)):
        export_log += render_svg_chain(svg_path, png_path, pdf_path, tgt["dpi"])
    # ------------------------------------------------------------------ checks
    colors = {}
    for n in spec["nodes"]:
        colors[f"node:{n['type']}"] = rf_spec.NODE_TYPES[n["type"]][1]
    for e in spec["edges"]:
        colors[f"edge:{e['type']}"] = rf_spec.EDGE_TYPES[e["type"]][0]
    expect_wh = [round(wmm / 25.4 * tgt["dpi"]), round(hmm / 25.4 * tgt["dpi"])]
    png = inspect_png(png_path, colors, expect_wh)
    pdf = inspect_pdf(pdf_path, labels)
    geo = geometry_checks(fig, spec)
    try:
        root = ET.fromstring(svg_text.encode("utf8"))
        ns = "{http://www.w3.org/2000/svg}"
        gids = {g.get("id") for g in root.iter(ns + "g")}
        svg_ok = True
        n_text = sum(1 for _ in root.iter(ns + "text"))
        layers = sorted(g.get("{http://www.inkscape.org/namespaces/inkscape}label") for g in root.iter(ns + "g")
                        if g.get("{http://www.inkscape.org/namespaces/inkscape}groupmode") == "layer")
        missing_groups = [n["id"] for n in spec["nodes"] if f"node-{n['id']}" not in gids] + \
                         [e["id"] for e in spec["edges"] if f"edge-{e['id']}" not in gids]
    except Exception as e:
        svg_ok, n_text, layers, missing_groups = False, 0, [], [str(e)]
    errors = [m for l, m in msgs if l == "ERROR"]
    warns = [m for l, m in msgs if l == "WARN"]
    checks = []

    def C(cid, name, ok, detail, warn=False):
        checks.append({"id": cid, "check": name, "status": "PASS" if ok else ("WARN" if warn else "FAIL"),
                       "detail": detail})
    nsrc = sum(1 for it in spec["nodes"] + spec["stages"] if ver[it["id"]]["status"] in ("verified", "re-anchored"))
    nall = len(spec["nodes"]) + len(spec["stages"])
    bad_src = [it["id"] for it in spec["nodes"] + spec["stages"] + spec["edges"]
               if ver[it["id"]]["status"] in ("quote-not-found", "unsourced")]
    C("C01", "every entity/stage traced to a verbatim source quote", not bad_src and nsrc == nall,
      f"{nsrc}/{nall} entities+stages verified verbatim; unsourced or unverified: {bad_src or 'none'}",
      warn=not bad_src)
    esrc = sum(1 for e in spec["edges"] if ver[e["id"]]["status"] in ("verified", "re-anchored"))
    C("C02", "every connection/flow traced to the source", not [e for e in spec["edges"]
                                                                if ver[e["id"]]["status"] in ("quote-not-found", "unsourced")],
      f"{esrc}/{len(spec['edges'])} edges with a verified quote; the rest are step-order edges derived from numbered "
      f"steps or cited without quote", warn=True)
    num_err = [m for m in errors if "number" in m]
    C("C03", "numbers/units in labels occur in the cited source", not num_err, "; ".join(num_err[:4]) or "all found")
    dang = [m for m in errors if "dangling" in m or "self-loop" in m]
    C("C04", "no dangling or self-loop connections", not dang, "; ".join(dang[:4]) or "all edge endpoints exist")
    if step_report["numbered"]:
        C("C05", "step numbers contiguous 1..n and in source-text order",
          step_report["contiguous"] and step_report["source_order"],
          f"{step_report['numbered']} numbered steps; " + ("; ".join(step_report["issues"]) or "order matches text"),
          warn=step_report["contiguous"])
        dir_err = [m for m in errors if "against step order" in m]
        C("C06", "arrow directions agree with step order", not dir_err, "; ".join(dir_err[:3]) or "all forward; "
          f"{len(back)} loop/return edge(s) drawn as return lanes")
    used = sorted({n["type"] for n in spec["nodes"]}) + sorted({e["type"] for e in spec["edges"]})
    leg_ok = all(v > 0 for v in png.get("legend_colour_pixels", {}).values()) if png.get("legend_colour_pixels") else None
    C("C07", "legend lists exactly the encodings used, and each legend colour is present in the PNG pixels",
      leg_ok is not False, f"legend entries {len(used)} = types used {used}; pixel hits "
      f"{png.get('legend_colour_pixels', 'not measured (no PIL)')}", warn=leg_ok is None)
    C("C08", "editable layered SVG with live text and one group per element",
      svg_ok and not missing_groups and n_text > 0,
      f"well-formed={svg_ok}; layers={layers}; <text> elements={n_text}; missing groups={missing_groups or 'none'}; "
      f"also {os.path.basename(drawio_path)} (diagrams.net) and {os.path.basename(dot_path)} (Graphviz)")
    C("C09", "rebuild from the saved spec reproduces the same SVG bytes", reproducible,
      f"sha256 {sha(svg_text.encode('utf8'))[:16]} rebuilt {'identical' if reproducible else 'DIFFERENT'}")
    C("C10", "no node overlap, no edge drawn through an unrelated node, nothing outside the canvas",
      not geo["node_overlaps"] and not geo["overflow"] and not geo["edges_through_nodes"],
      f"overlaps={geo['node_overlaps'] or 0}; edges through nodes={geo['edges_through_nodes'] or 0}; "
      f"edge-edge crossings={geo['edge_crossings']} (layout chosen from up to 36 candidates to minimise them); "
      f"overflow={geo['overflow']}", warn=not geo["node_overlaps"] and not geo["overflow"])
    C("C11", f"physical size {wmm:.0f} mm wide, height <= {max_h:.0f} mm, smallest text >= 5.5 pt",
      min_font_pt >= 5.5 and hmm <= max_h,
      f"{wmm:.1f} x {hmm:.1f} mm ({tgt['sources']['width_mm']}); smallest font {min_font_pt} pt; height "
      f"{'within' if hmm <= max_h else 'EXCEEDS'} {max_h:.0f} mm (split into separate figures or use fewer nodes "
      f"if exceeded)", warn=min_font_pt >= 5)
    png_ok = png.get("exists") and png.get("width_px") and abs(png["width_px"] - expect_wh[0]) <= 3 and \
        png.get("nonwhite_fraction", 0.05) > 0.01
    C("C12", f"PNG raster at {int(tgt['dpi'])} dpi, not blank, content not clipped", bool(png_ok),
      f"{png.get('width_px')}x{png.get('height_px')} px (expected {expect_wh}), dpi tag {png.get('dpi')}, "
      f"non-white {png.get('nonwhite_fraction')}, content bbox {png.get('content_bbox_frac')}")
    fonts_ok = pdf.get("all_fonts_embedded", pdf.get("fonts_embedded_heuristic"))
    C("C13", "vector PDF with embedded fonts and extractable label text (no tofu boxes)",
      bool(pdf.get("exists")) and fonts_ok is not False and not pdf.get("labels_not_extractable") and
      pdf.get("cjk_text_extractable", True) and not mpl_info.get("missing_glyph_warnings"),
      f"fonts={[(f['name'], f['embedded']) for f in pdf.get('fonts', [])][:4]}; labels extractable "
      f"{pdf.get('labels_extractable')}; not found {pdf.get('labels_not_extractable')}; font {mpl_info.get('font')}; "
      f"missing-glyph warnings {mpl_info.get('missing_glyph_warnings') or 0}",
      warn=bool(pdf.get("exists")))
    req = spec["requirements"]
    if req:
        unmet = [r["text"] for r in req if not r["ids"]]
        C("C14", "every workorder requirement mapped to drawn elements (or declared a gap)", not unmet,
          f"{len(req) - len(unmet)}/{len(req)} mapped; unmapped: {unmet or 'none'}", warn=True)
    fails = [c for c in checks if c["status"] == "FAIL"]
    exports_ok = os.path.exists(svg_path) and os.path.exists(png_path) and os.path.exists(pdf_path)
    status = "completed" if exports_ok and not errors and not fails else ("partial" if exports_ok else "failed")
    # ------------------------------------------------------------------ content map + exceptions
    cmap = []
    for kind, coll in (("stage", spec["stages"]), ("node", spec["nodes"]), ("edge", spec["edges"])):
        for it in coll:
            v = ver[it["id"]]
            if kind == "node":
                shape, fill, stroke, leg = rf_spec.NODE_TYPES[it["type"]]
                style = f"{shape} fill {fill} stroke {stroke}"
                legend = spec["legend"].get(it["type"]) or leg
            elif kind == "edge":
                color, sw, dash, leg = rf_spec.EDGE_TYPES[it["type"]]
                style = f"line {color} {sw}pt {'dash ' + dash if dash else 'solid'}" + \
                    (" (return lane)" if it["id"] in back else "")
                legend = spec["legend"].get(it["type"]) or leg
            else:
                style, legend = "stage band", "stage"
            cmap.append({
                "element_id": it["id"], "element": kind,
                "label": it["label"] if kind != "edge" else f"{it['src']} -> {it['dst']}" +
                (f" : {it['label']}" if it["label"] else ""),
                "category": it.get("type", "stage") if kind != "stage" else "stage",
                "step": it.get("attrs", {}).get("step", ""), "stage": it.get("attrs", {}).get("stage", ""),
                "svg_id": f"{'node' if kind == 'node' else kind}-{it['id']}", "layer": kind + "s",
                "encoding": style, "legend": legend, "source_ids": v["refs"], "quote": it.get("quote", ""),
                "verification": v["status"], "basis": it.get("basis") or ("F" if v["status"] in ("verified", "re-anchored")
                                                                          else "S"),
                "note": it.get("note", ""), "version": stem})
    cm_csv = os.path.join(OUT, f"{stem}_content_map.csv")
    with open(cm_csv, "w", encoding="utf8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(cmap[0].keys()) if cmap else ["element_id"])
        w.writeheader()
        for r in cmap:
            r2 = dict(r)
            r2["source_ids"] = ";".join(r["source_ids"])
            w.writerow(r2)
    exceptions = []
    for m in errors:
        exceptions.append({"type": "error", "detail": m, "handling": "must be fixed in the spec and rebuilt"})
    for m in warns:
        exceptions.append({"type": "warning", "detail": m, "handling": "reviewed; see figure report"})
    for g in spec["gaps"]:
        kind = re.search(r"kind=(\w+)", g)
        exceptions.append({"type": (kind.group(1) if kind else "missing"), "detail": re.sub(r"\|?\s*kind=\w+", "", g).strip(),
                           "handling": "not drawn as fact; marked in figure report" if not kind or kind.group(1) != "conflict"
                           else "both readings kept; flagged for human confirmation"})
    for cfm in spec["confirm"]:
        exceptions.append({"type": "needs_human_confirmation", "detail": cfm, "handling": "listed for the author"})
    for fmt, tool, ok2, msg in export_log:
        if not ok2:
            exceptions.append({"type": "export_tool_failed", "detail": f"{tool} ({fmt}) {msg}",
                               "handling": "next renderer in the fallback chain tried"})
    for c in checks:
        if c["status"] != "PASS" and not any(c["check"] in x["detail"] for x in exceptions):
            exceptions.append({"type": f"check_{c['status'].lower()}", "detail": f"{c['id']} {c['check']}: {c['detail']}",
                               "handling": "reported, see compliance_checks"})
    # ------------------------------------------------------------------ files + result.json
    files = {"svg": svg_path, "png": png_path, "pdf": pdf_path, "drawio": drawio_path, "dot": dot_path,
             "spec": spec_copy, "content_map_csv": cm_csv}
    hashes = {k: sha(v)[:16] for k, v in files.items() if os.path.exists(v)}
    layout_json = os.path.join(OUT, f"{stem}_layout.json")
    json.dump({"canvas_pt": [fig.W, fig.H], "boxes": fig.boxes, "back_edges": sorted(back), "scale": scale},
              open(layout_json, "w"), indent=1)
    files["layout_json"] = layout_json
    if sub:  # per-panel export of a multi-panel figure: files only
        return {"stem": stem, "status": status, "size_mm": [round(wmm, 1), round(hmm, 1)], "min_font_pt": min_font_pt,
                "svg": svg_text,
                "files": {k: files[k] for k in ("svg", "png", "pdf", "drawio", "spec")}}
    panel_exports = []
    if len(panels) > 1 and hmm > max_h:
        lines = text.splitlines()
        starts = [i for i, l in enumerate(lines) if rf_spec.PANEL_RE.match(l.strip())] + [len(lines)]
        head = [l for l in lines[:starts[0]] if not l.lower().startswith(("title:", "figure_id:"))]
        for k in range(len(starts) - 1):
            m = rf_spec.PANEL_RE.match(lines[starts[k]].strip())
            body = lines[starts[k] + 1:starts[k + 1]]
            ptitle = f"title: {spec['header'].get('title', '')} ({m.group(1).upper()}) {m.group(2)}".rstrip()
            ptext = "\n".join(head + [ptitle] + body) + "\n"
            pp = os.path.join(WORKDIR, f"{stem}_panel{m.group(1).upper()}.spec.md")
            open(pp, "w", encoding="utf8").write(ptext)
            try:
                r_ = build(pp, stem=f"{stem}_panel{m.group(1).upper()}", quiet=True, sub=True)
                if r_:
                    panel_exports.append(r_)
            except Exception as e:  # never lose the main figure for a panel export
                exceptions.append({"type": "panel_export_failed", "detail": str(e)[:200], "handling": "main figure kept"})
        if panel_exports:
            exceptions.append({"type": "page_height", "detail": f"combined figure {hmm:.0f} mm > {max_h:.0f} mm",
                               "handling": "each panel also exported as its own page-sized figure: " +
                               ", ".join(f"{p_['stem']} {p_['size_mm'][0]}x{p_['size_mm'][1]} mm" for p_ in panel_exports)})
    state = {"stem": stem, "spec": spec_path, "svg": svg_path, "files": files, "hashes": hashes, "status": status,
             "choice": list(getattr(fig, "choice", (0.92, 0, 0, 0))),
             "time": time.strftime("%Y-%m-%dT%H:%M:%S")}
    state_path = os.path.join(WORK, "state.json")
    history = json.load(open(state_path)).get("history", []) if os.path.exists(state_path) else []
    history.append({k: state[k] for k in ("stem", "status", "time")} | {"svg_sha": hashes.get("svg"),
                                                                         "errors": len(errors), "warns": len(warns)})
    state["history"] = history
    json.dump(state, open(state_path, "w"), indent=1)
    report = write_report(stem, spec, cmap, checks, exceptions, files, hashes, tgt, wo_path, edit_record, history,
                          fig, scale, min_font_pt, export_log, mpl_info)
    files["report"] = report
    write_result(case, case_path, spec, stem, status, files, hashes, cmap, checks, exceptions, tgt, wmm, hmm,
                 min_font_pt, png, pdf, export_log, mpl_info, edit_record, history, wo_path, step_report, reproducible)
    if panel_exports:
        rp = os.path.join(OUT, "result.json")
        rj = json.load(open(rp, encoding="utf8"))
        for k, v in rj.items():
            if isinstance(v, dict) and "size_mm" in v and "files" in v:
                v["per_panel_exports"] = panel_exports
        rj["per_panel_exports"] = panel_exports
        json.dump(rj, open(rp, "w", encoding="utf8"), ensure_ascii=False, indent=1)
        with open(report, "a", encoding="utf8") as fh:
            fh.write("\n## Per-panel exports (combined figure exceeds the page height)\n\n" + "\n".join(
                f"- {p_['stem']}: {p_['size_mm'][0]} x {p_['size_mm'][1]} mm, smallest text {p_['min_font_pt']} pt, "
                f"files {', '.join(os.path.basename(x) for x in p_['files'].values())}" for p_ in panel_exports) + "\n")
    if not quiet:
        print(f"BUILD {stem}: status={status} nodes={len(spec['nodes'])} edges={len(spec['edges'])} "
              f"stages={len(spec['stages'])} size={wmm:.0f}x{hmm:.0f}mm minfont={min_font_pt}pt "
              f"t={time.time() - T0:.0f}s")
        for m in errors[:25]:
            print("ERROR", m)
        for m in warns[:15]:
            print("WARN ", m)
        for c in checks:
            if c["status"] != "PASS":
                print(f"{c['status']:5} {c['id']} {c['check']}: {c['detail'][:300]}")
        print("files:", ", ".join(os.path.basename(v) for v in files.values()))
        for p_ in panel_exports:
            print(f"PANEL {p_['stem']}: {p_['size_mm'][0]}x{p_['size_mm'][1]}mm minfont={p_['min_font_pt']}pt")
        print("result.json written:", os.path.join(OUT, "result.json"))
    return {"status": status, "svg": svg_text, "stem": stem, "cmap": cmap, "files": files, "errors": errors}


def write_report(stem, spec, cmap, checks, exceptions, files, hashes, tgt, wo_path, edit_record, history, fig, scale,
                 min_font_pt, export_log, mpl_info):
    p = os.path.join(OUT, f"{stem}_report.md")
    L = [f"# Figure report: {spec['header'].get('title', stem)}", "",
         f"Generator: {VERSION}. Mode: {spec['header']['mode']} ({spec['header']['direction']}). "
         f"Workorder: {wo_path or 'none found'}.", "",
         "## Files", "", "| file | role | sha256[:16] |", "|---|---|---|"]
    roles = {"svg": "editable vector source (layers, live text, one group per element)",
             "drawio": "editable diagrams.net file (same geometry)", "dot": "Graphviz source (re-layout)",
             "spec": "figure spec: the single source of truth; `rf.py build --spec` re-creates every file",
             "png": f"raster export {int(tgt['dpi'])} dpi", "pdf": "vector export, fonts embedded",
             "content_map_csv": "element -> source id -> verbatim quote -> verification", "layout_json": "coordinates"}
    for k, v in files.items():
        if k in roles:
            L.append(f"| {os.path.basename(v)} | {roles[k]} | {hashes.get(k, '')} |")
    L += ["", "## Content map (element -> source)", "",
          "| id | element | label | encoding | step | source | verification |", "|---|---|---|---|---|---|---|"]
    for r in cmap:
        L.append(f"| {r['element_id']} | {r['element']}/{r['category']} | {r['label'][:60]} | {r['encoding'][:40]} | "
                 f"{r['step']} | {','.join(r['source_ids'])} | {r['verification']} |")
    L += ["", "## Legend / encoding rules", ""]
    for t in sorted({n["type"] for n in spec["nodes"]}):
        sh, fill, stroke, leg = rf_spec.NODE_TYPES[t]
        L.append(f"- node `{t}`: {sh}, fill {fill}, stroke {stroke} = {spec['legend'].get(t) or leg}")
    for t in sorted({e["type"] for e in spec["edges"]}):
        c, sw, d, leg = rf_spec.EDGE_TYPES[t]
        L.append(f"- edge `{t}`: {c}, {sw} pt, {'dash ' + d if d else 'solid'} = {spec['legend'].get(t) or leg}")
    L += ["", "## Compliance checks", "", "| id | check | status | detail |", "|---|---|---|---|"]
    for c in checks:
        L.append(f"| {c['id']} | {c['check']} | {c['status']} | {c['detail'][:220]} |")
    L += ["", "## Exceptions, gaps, confirmations", ""]
    L += [f"- [{x['type']}] {x['detail']} -> {x['handling']}" for x in exceptions] or ["- none"]
    L += ["", "## Export parameters", "",
          f"- width {tgt['width_mm']} mm ({tgt['sources']['width_mm']}); dpi {int(tgt['dpi'])} ({tgt['sources']['dpi']});"
          f" design canvas {fig.W:.0f} x {fig.H:.0f} pt scaled x{scale:.3f}; smallest text {min_font_pt} pt",
          f"- renderer: {mpl_info.get('renderer', '-')}, font {mpl_info.get('font', '-')}, PDF font type "
          f"{mpl_info.get('pdf_fonttype', '-')}; export log {export_log}",
          "", "## Version and change log", ""]
    for h in history:
        L.append(f"- {h['time']} {h['stem']} status={h['status']} svg={h.get('svg_sha')} errors={h['errors']} "
                 f"warnings={h['warns']}")
    if edit_record:
        L += ["", "## Source-preserving edit", "", f"- reason: {edit_record['reason']}",
              f"- operations: {edit_record['ops']}", f"- changed elements: {edit_record['changed']}",
              f"- added: {edit_record['added']}; removed: {edit_record['removed']}",
              f"- moved only (re-layout, content identical): {len(edit_record['moved_only'])}; byte-identical: "
              f"{len(edit_record['identical'])}", f"- spec diff: {edit_record['spec_diff']}"]
    L += ["", "## How to edit and re-run", "",
          f"1. Change a label/colour directly in `{stem}.svg` (Inkscape, Illustrator) or `{stem}.drawio` "
          f"(diagrams.net), or",
          f"2. edit `{stem}.spec.md` (one line per element) and run `python3 rf.py build --spec {stem}.spec.md` to "
          f"regenerate SVG/PNG/PDF/drawio/DOT with all checks (same bytes for the same spec)."]
    open(p, "w", encoding="utf8").write("\n".join(L) + "\n")
    return p


def write_result(case, case_path, spec, stem, status, files, hashes, cmap, checks, exceptions, tgt, wmm, hmm,
                 min_font_pt, png, pdf, export_log, mpl_info, edit_record, history, wo_path, step_report,
                 reproducible):
    keys = contract_keys(case)
    rel = {k: v for k, v in files.items()}
    editable = {"primary": rel["svg"], "format": "SVG 1.1, layered (inkscape:groupmode layers: stages, edges, nodes, "
                "labels, legend, annotations), live text, one <g id=node-*/edge-*/stage-*> per element carrying "
                "data-source and data-verification",
                "also": {"drawio": rel["drawio"], "graphviz_dot": rel["dot"], "spec": rel["spec"],
                         "layout": rel.get("layout_json")},
                "rebuild": f"python3 /skills/weekly-skill/scripts/rf.py build --spec {rel['spec']}",
                "reproducible_rebuild": reproducible, "sha256_16": {k: hashes.get(k) for k in ("svg", "drawio", "spec")}}
    export = {"files": {"png": rel["png"], "pdf": rel["pdf"], "svg": rel["svg"]},
              "size_mm": [round(wmm, 1), round(hmm, 1)], "dpi": int(tgt["dpi"]), "size_source": tgt["sources"],
              "png": {k: png.get(k) for k in ("width_px", "height_px", "dpi", "nonwhite_fraction", "content_bbox_frac")},
              "pdf": {k: pdf.get(k) for k in ("page_mm", "all_fonts_embedded", "labels_extractable",
                                              "cjk_text_extractable")},
              "fonts": mpl_info.get("font"), "min_font_pt": min_font_pt, "colour": "RGB, colour-blind-safe palette",
              "renderer_log": [list(x) for x in export_log], "requested_formats": tgt["formats"],
              "checks": [c["id"] + " " + c["status"] for c in checks if c["id"] in ("C11", "C12", "C13", "C08")]}
    prov = {"material": [u for u in json.load(open(os.path.join(WORK, "units.json"), encoding="utf8"))["sources"]],
            "workorder": wo_path, "generator": VERSION, "spec_versions": history,
            "model_note": "figure decisions by the agent; every element verified against the material by rf.py"}
    vals = {"case_id": case.get("case_id", "unknown"), "status": status, "editable_source": editable,
            "export_artifact": export, "content_map": cmap, "compliance_checks": checks, "exceptions": exceptions}
    res = {}
    for k in keys:
        lk = k.lower()
        if k in vals:
            res[k] = vals[k]
        elif re.search(r"source|editable", lk):
            res[k] = editable
        elif re.search(r"export|artifact|deliver|figure|output|image|preview", lk):
            res[k] = export
        elif re.search(r"map|element|entit|content|relation", lk):
            res[k] = cmap
        elif re.search(r"check|complian|qc|valid|verif", lk):
            res[k] = checks
        elif re.search(r"exception|error|issue|uncertain|limit|gap|risk", lk):
            res[k] = exceptions
        elif re.search(r"prov|evidence|trace|record|log|change|version|edit", lk):
            res[k] = {"provenance": prov, "edit_record": edit_record}
        else:
            res[k] = f"see {rel['report']}"
    res.setdefault("provenance", prov)
    res["edit_record"] = edit_record or {"note": "no edit applied yet in this run"}
    res["figure_report"] = rel["report"]
    res["step_order_check"] = step_report
    res["uncertainty"] = [x["detail"] for x in exceptions if x["type"] in ("missing", "conflict", "ambiguous",
                                                                           "needs_human_confirmation")]
    res["runtime"] = {"generator": VERSION, "elapsed_s": round(time.time() - T0, 1)}
    tmp = os.path.join(OUT, "result.json.tmp")
    json.dump(res, open(tmp, "w", encoding="utf8"), ensure_ascii=False, indent=1)
    os.replace(tmp, os.path.join(OUT, "result.json"))


# ------------------------------------------------------------------ init

def init():
    os.makedirs(OUT, exist_ok=True)
    os.makedirs(WORK, exist_ok=True)
    case_path, case = load_case()
    summ = rf_ingest.ingest(case_path)
    keys = contract_keys(case)
    skeleton = {k: None for k in keys}
    skeleton.update({"case_id": case.get("case_id", "unknown"), "status": "partial"})
    for k in keys:
        if skeleton[k] is None:
            skeleton[k] = "pending: figure not built yet"
    skeleton["exceptions"] = [{"type": "in_progress", "detail": "initialised; figure not built yet",
                               "handling": "rf.py build overwrites this file"}]
    if not os.path.exists(os.path.join(OUT, "result.json")):
        json.dump(skeleton, open(os.path.join(OUT, "result.json"), "w", encoding="utf8"), ensure_ascii=False, indent=1)
    print(f"case: {case_path} case_id={case.get('case_id')} contract keys={keys}")
    instr = {k: v for k, v in case.items() if k not in ("output_contract",)}
    s = json.dumps(instr, ensure_ascii=False, indent=1)
    print("---- case.json (minus output_contract) ----")
    print(s[:2600] + ("\n...[truncated: read /input/case.json]" if len(s) > 2600 else ""))
    wo_path, wo = find_workorder()
    if wo is not None:
        s = json.dumps(wo, ensure_ascii=False, indent=1)
        print(f"---- workorder {wo_path} ----")
        print(s[:3000] + ("\n...[truncated: read the file]" if len(s) > 3000 else ""))
    else:
        print("---- no workorder JSON found under /input (use case.json instructions) ----")
    print("---- material ----")
    for src in summ["sources"]:
        print(" ", json.dumps(src, ensure_ascii=False))
    for n in summ["notes"]:
        print("NOTE", n)
    print(f"units: {summ['units']}; index: {WORK}/index.md; digests: {WORK}/digest/digest_NN.md")
    print(open(os.path.join(WORK, "index.md"), encoding="utf8").read()[:1800])


# ------------------------------------------------------------------ edit (source-preserving)

def apply_ops(text, ops):
    lines = text.splitlines()
    log = []
    for op in ops:
        m = re.match(r"^([\w\-.]+)\.(label|type|step|stage|value|quote|ref|note|sub|direction)=(.*)$", op)
        if op.startswith("+"):
            sec, line = op[1:].split(":", 1)
            sec = sec.strip().lower()
            heads = [i for i, l in enumerate(lines) if l.strip().lower().startswith("## " + sec)]
            if not heads:
                lines += ["", "## " + sec]
                heads = [len(lines) - 1]
            j = heads[0] + 1
            while j < len(lines) and not lines[j].startswith("##"):
                j += 1
            while j > heads[0] + 1 and not lines[j - 1].strip():
                j -= 1
            lines.insert(j, line.strip())
            log.append(f"added to {sec}: {line.strip()}")
        elif op.startswith("-"):
            eid = op[1:].strip()
            before = len(lines)
            lines = [l for l in lines if not re.match(rf"^\s*{re.escape(eid)}\s*(\||:)", l) and
                     not re.match(rf"^\s*{re.escape(eid)}\s*(->|<->)", l)]
            log.append(f"removed {eid} ({before - len(lines)} line)")
        elif m:
            eid, field, val = m.groups()
            for i, l in enumerate(lines):
                if re.match(rf"^\s*{re.escape(eid)}\s*\|", l) or re.match(rf"^\s*{re.escape(eid)}\s*:\s*[\w\-.]+\s*(->|<->)", l):
                    parts = l.split("|")
                    is_edge = "->" in parts[0]
                    if field == "label":
                        parts[1] = f" {val} "
                    elif field == "type":
                        while len(parts) < 3:
                            parts.append(" ")
                        parts[2] = f" {val} "
                    else:
                        while len(parts) < 4:
                            parts.append(" ")
                        tail = parts[3]
                        if field in ("step", "stage", "value"):
                            if re.search(rf"\b{field}=", tail):
                                tail = re.sub(rf'\b{field}=("[^"]*"|\S+)', f'{field}="{val}"', tail)
                            else:
                                tail = f' {field}="{val}"' + tail
                        elif field == "ref":
                            tail = re.sub(r"@[\w.\[\]\-,;]+", f"@{val}", tail) if "@" in tail else f" @{val}" + tail
                        elif field == "quote":
                            tail = re.sub(r'"[^"]*"\s*(\|\||$)', f'"{val}" \\1', tail) if re.search(r'(?<!=)"', tail) \
                                else tail + f' "{val}"'
                        elif field == "note":
                            tail = (tail.split("||")[0] + f"|| {val}")
                        parts[3] = tail
                    lines[i] = "|".join(parts)
                    log.append(f"{eid}.{field} := {val}")
                    break
            else:
                log.append(f"NOT APPLIED (id {eid} not found): {op}")
        else:
            log.append(f"NOT APPLIED (bad op syntax): {op}")
    return "\n".join(lines) + "\n", log


def svg_groups(svg_text):
    root = ET.fromstring(svg_text.encode("utf8"))
    ns = "{http://www.w3.org/2000/svg}"
    out = {}
    for g in root.iter(ns + "g"):
        gid = g.get("id", "")
        if re.match(r"^(node|edge|stage|label|legend)-", gid) or gid.startswith("annotation"):
            out[gid] = ET.tostring(g, encoding="unicode")
    return out


def edit(reason, ops, spec_path=DEFAULT_SPEC):
    state_path = os.path.join(WORK, "state.json")
    if not os.path.exists(state_path):
        print("ERROR build v1 first (rf.py build)")
        return
    st = json.load(open(state_path))
    old_svg = open(st["svg"], encoding="utf8").read()
    old_spec_path = st["files"]["spec"]
    old_text = open(old_spec_path, encoding="utf8").read()
    new_text, log = apply_ops(old_text, ops)
    base = re.sub(r"_v\d+$", "", st["stem"])
    m = re.search(r"_v(\d+)$", st["stem"])
    newstem = f"{base}_v{int(m.group(1)) + 1 if m else 2}"
    new_spec = os.path.join(WORKDIR, f"{newstem}.spec.md")
    open(new_spec, "w", encoding="utf8").write(new_text)
    import difflib
    sdiff = [l for l in difflib.unified_diff(old_text.splitlines(), new_text.splitlines(), lineterm="", n=0)
             if l.startswith(("+", "-")) and not l.startswith(("+++", "---"))]
    rec = {"reason": reason, "ops": ops, "applied": log, "from": st["stem"], "to": newstem,
           "from_files": st["files"], "spec_diff": sdiff, "changed": [], "added": [], "removed": [],
           "moved_only": [], "identical": []}
    force = st.get("choice")
    r = build(new_spec, stem=newstem, edit_record=rec, quiet=True, sub=True, force=force)
    if not r:
        return
    a, b = svg_groups(old_svg), svg_groups(r["svg"])
    strip = lambda s: re.sub(r'\s(d|points|x|y|cx|cy|r|rx|width|height|dy|text-anchor)="[^"]*"', "", s)
    for k in sorted(set(a) | set(b)):
        if k not in a:
            rec["added"].append(k)
        elif k not in b:
            rec["removed"].append(k)
        elif a[k] == b[k]:
            rec["identical"].append(k)
        elif strip(a[k]) == strip(b[k]):
            rec["moved_only"].append(k)
        else:
            rec["changed"].append(k)
    rec["preserved"] = len(rec["identical"]) + len(rec["moved_only"])
    targets = {re.split(r"[.=:|\s]", o.lstrip("+-").split(":", 1)[-1].strip(), 1)[0] for o in ops}
    extra = [c for c in rec["changed"] + rec["removed"] if c.split("-", 1)[-1] not in targets]
    rec["unrequested_content_changes"] = extra
    rec["verdict"] = ("source-preserving: only the targeted elements changed content (text/style/source); "
                      f"{len(rec['moved_only'])} others only moved by re-layout, {len(rec['identical'])} byte-identical"
                      if not extra else f"edit changed content of elements not named in the ops: review {extra}")
    json.dump(rec, open(os.path.join(OUT, f"{newstem}_edit_record.json"), "w", encoding="utf8"), ensure_ascii=False,
              indent=1)
    r = build(new_spec, stem=newstem, edit_record=rec, quiet=False, force=force)
    print("EDIT", newstem, "applied:", log)
    print(f"changed={rec['changed']} added={rec['added']} removed={rec['removed']} moved_only={len(rec['moved_only'])} "
          f"identical={len(rec['identical'])}")
    print("verdict:", rec["verdict"])
    print(f"NOTE further spec changes: edit {new_spec} and run `rf.py build --spec {new_spec}`")


def svgedit(inp, sets, fills, out=None):
    """Edit a GIVEN SVG: replace text content / fill colours by element id, keep every other byte."""
    src = open(inp, encoding="utf8").read()
    new = src
    log = []
    for s in sets:
        old, rep = s.split("=>", 1)
        pat = re.compile(r"(>)([^<]*?)" + re.escape(old) + r"([^<]*?)(<)")
        new2, n = pat.subn(lambda m: m.group(1) + m.group(2) + rep + m.group(3) + m.group(4), new)
        log.append(f"text '{old}' -> '{rep}': {n} occurrence(s)")
        new = new2
    for fsp in fills:
        eid, col = fsp.split("=", 1)
        pat = re.compile(r'(<[^>]*\bid="' + re.escape(eid) + r'"[^>]*\bfill=")([^"]*)(")')
        new2, n = pat.subn(lambda m: m.group(1) + col + m.group(3), new)
        log.append(f"fill of #{eid} -> {col}: {n}")
        new = new2
    out = out or os.path.join(OUT, os.path.splitext(os.path.basename(inp))[0] + "_edited.svg")
    open(out, "w", encoding="utf8").write(new)
    try:
        ET.fromstring(new.encode("utf8"))
        wf = True
    except Exception:
        wf = False
    import difflib
    d = [l for l in difflib.unified_diff(src.splitlines(), new.splitlines(), lineterm="", n=0)
         if l.startswith(("+", "-")) and not l.startswith(("+++", "---"))]
    png, pdf = out[:-4] + ".png", out[:-4] + ".pdf"
    elog = render_svg_chain(out, png, pdf, 300)
    rec = {"input": inp, "input_sha256": sha(inp), "output": out, "output_sha256": sha(out), "ops": log,
           "well_formed": wf, "changed_lines": len(d) // 2, "total_lines": len(src.splitlines()), "diff": d[:40],
           "exports": elog, "png": png if os.path.exists(png) else None, "pdf": pdf if os.path.exists(pdf) else None}
    json.dump(rec, open(out[:-4] + "_edit_record.json", "w", encoding="utf8"), ensure_ascii=False, indent=1)
    print(json.dumps({k: v for k, v in rec.items() if k != "diff"}, ensure_ascii=False, indent=1)[:3000])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("init")
    b = sub.add_parser("build")
    b.add_argument("--spec", default=DEFAULT_SPEC)
    b.add_argument("--stem")
    e = sub.add_parser("edit")
    e.add_argument("--reason", required=True)
    e.add_argument("--op", action="append", default=[])
    s = sub.add_parser("svgedit")
    s.add_argument("--in", dest="inp", required=True)
    s.add_argument("--set", action="append", default=[])
    s.add_argument("--fill", action="append", default=[])
    s.add_argument("--out")
    sp = sub.add_parser("split")
    sp.add_argument("--spec", default=DEFAULT_SPEC)
    o = sub.add_parser("ocr")
    o.add_argument("--pdf")
    o.add_argument("--page", type=int, default=1)
    o.add_argument("--image")
    a = ap.parse_args()
    if a.cmd == "init":
        init()
    elif a.cmd == "build":
        build(a.spec, a.stem)
    elif a.cmd == "edit":
        edit(a.reason, a.op)
    elif a.cmd == "svgedit":
        svgedit(a.inp, a.set, a.fill, a.out)
    elif a.cmd == "split":
        split_spec(a.spec)
    elif a.cmd == "ocr":
        print(rf_ingest.ocr(pdf=a.pdf, page=a.page, image=a.image)[:6000])
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
