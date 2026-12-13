"""Case intake and source text: inventory /input, read case/material/work order, extract PDF/DOCX/MD text per page,
list figure/table captions and PDF images, inspect template and starting deck. Stdlib first; PyMuPDF optional."""
import glob
import json
import os
import re
import shutil
import subprocess
import zipfile

from common import (IN, OUT, WORK, load_json, dump_json, wpath, opath, sha256, norm, case_dict, contract_names,
                    find_contract, SKILL_VERSION)
import ooxml

CAP_RE = re.compile(r"^[ \t]*((?:Figure|Fig\.|FIGURE|Table|TABLE|Supplementary (?:Figure|Table)|图|表)\s*S?\d+(?:\.\d+)?[a-z]?)"
                    r"(?:\s*[:.|]|\s+(?=[A-Z(])|\s*$)", re.M)


def run(cmd, timeout=50):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout, r.stderr
    except FileNotFoundError:
        return 127, "", "not found"
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"


def pdf_pages(path):
    """List of page texts. pdftotext first, PyMuPDF second, pdfplumber third."""
    rc, out, _ = run(["pdftotext", "-enc", "UTF-8", path, "-"])
    if rc == 0 and out.strip():
        pages = out.split("\f")
        if pages and not pages[-1].strip():
            pages = pages[:-1]
        return pages, "pdftotext"
    try:
        import fitz  # type: ignore
        doc = fitz.open(path)
        return [p.get_text() for p in doc], "pymupdf"
    except Exception:
        pass
    try:
        import pdfplumber  # type: ignore
        with pdfplumber.open(path) as pdf:
            return [(p.extract_text() or "") for p in pdf.pages], "pdfplumber"
    except Exception:
        pass
    return [], "none"


def docx_text(path):
    try:
        x = zipfile.ZipFile(path).read("word/document.xml").decode("utf-8", "replace")
    except Exception:
        return ""
    x = re.sub(r"</w:p>", "\n", x)
    return re.sub(r"<[^>]+>", "", x)


def json_texts(obj, path="material"):
    """Yield (locator, text) for long string leaves of a JSON material file."""
    if isinstance(obj, dict):
        lab = obj.get("section") or obj.get("heading") or obj.get("title") or obj.get("id")
        for k, v in obj.items():
            yield from json_texts(v, f"{path}.{k}" if not lab else f"{path}[{str(lab)[:40]}].{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from json_texts(v, f"{path}[{i}]")
    elif isinstance(obj, str) and len(obj) >= 40:
        yield path, obj


def classify_pptx(rel, workorder_text):
    n = rel.lower()
    if "template" in n or "master" in n or "母版" in n or "模板" in n:
        return "template"
    if any(k in n for k in ("start", "deck", "draft", "original", "input", "old", "v0", "初稿", "原")):
        return "starting_deck"
    return "pptx"


def inventory():
    files = []
    for root, dirs, names in os.walk(IN):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for n in names:
            p = os.path.join(root, n)
            try:
                files.append({"path": p, "rel": os.path.relpath(p, IN), "bytes": os.path.getsize(p),
                              "ext": os.path.splitext(n)[1].lower()})
            except OSError:
                pass
    return sorted(files, key=lambda f: f["rel"])


def find_workorder(files):
    best = None
    for f in files:
        if f["ext"] != ".json" or f["bytes"] > 2_000_000:
            continue
        n = f["rel"].lower()
        if "workorder" in n or "work-order" in n or "work_order" in n or "slide-" in n:
            return f["path"]
        if best is None and n not in ("case.json",) and "material" not in n:
            try:
                d = load_json(f["path"])
                if isinstance(d, dict) and any(k in d for k in ("total_slides", "slide_count", "mode", "slides")):
                    best = f["path"]
            except Exception:
                pass
    return best


def deep_get(obj, keys):
    """First value for any key in keys, searched recursively (dicts and lists)."""
    if isinstance(obj, dict):
        for k in keys:
            if k in obj and obj[k] not in (None, ""):
                return obj[k]
        for v in obj.values():
            r = deep_get(v, keys)
            if r is not None:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = deep_get(v, keys)
            if r is not None:
                return r
    return None


def resolve(ref, files):
    if not isinstance(ref, str):
        return None
    for cand in (ref, os.path.join(IN, ref), os.path.join(IN, ref.lstrip("/"))):
        if os.path.isfile(cand):
            return cand
    base = os.path.basename(ref)
    for f in files:
        if os.path.basename(f["rel"]) == base:
            return f["path"]
    return None


def pdf_images(path):
    """Per page: image bboxes (points) and caption positions, via PyMuPDF when present, else pdfimages -list."""
    out = {}
    try:
        import fitz  # type: ignore
        doc = fitz.open(path)
        for i, page in enumerate(doc, 1):
            imgs = []
            for info in page.get_image_info():
                b = info.get("bbox")
                if b and (b[2] - b[0]) > 40 and (b[3] - b[1]) > 40:
                    imgs.append([round(v, 1) for v in b])
            ndraw = len(page.get_drawings())
            if imgs or ndraw > 20:
                out[i] = {"raster": imgs, "vector_paths": ndraw}
        return out, "pymupdf"
    except Exception:
        pass
    rc, txt, _ = run(["pdfimages", "-list", path])
    if rc == 0:
        for line in txt.splitlines()[2:]:
            parts = line.split()
            if len(parts) > 4 and parts[0].isdigit():
                pg = int(parts[0])
                out.setdefault(pg, {"raster": [], "vector_paths": None})["raster"].append(
                    f"{parts[3]}x{parts[4]} px")
        return out, "pdfimages"
    return out, "none"


def intake(argv):
    files = inventory()
    case_path = os.path.join(IN, "case.json")
    case = case_dict(load_json(case_path)) if os.path.isfile(case_path) else {}
    wo_path = find_workorder(files)
    wo = load_json(wo_path) if wo_path else {}
    mat_path = resolve(case.get("material") if isinstance(case.get("material"), str) else "material.json", files)
    mat = load_json(mat_path) if mat_path and mat_path.endswith(".json") else {}
    case_id = case.get("case_id") or deep_get(wo, ["case_id"]) or deep_get(mat, ["case_id"]) or "UNKNOWN"
    contract = contract_names(find_contract(case, wo if isinstance(wo, dict) else {}) or deep_get(wo, ["output_contract"])) or \
        ["case_id", "status", "editable_source", "export_artifact", "content_map", "compliance_checks", "exceptions"]
    units, src_files, exceptions = [], [], []
    caps = []
    figinfo = {}
    for f in files:
        p, ext = f["path"], f["ext"]
        if f["rel"] in ("case.json", "task.md") or (wo_path and p == wo_path):
            continue
        if ext == ".pdf":
            pages, tool = pdf_pages(p)
            if not any(x.strip() for x in pages):
                exceptions.append({"type": "material_unreadable", "detail": f"{f['rel']}: no text layer ({tool});"
                                   " OCR needed (tesseract) or treat as image-only", "handling": "pending"})
            for i, t in enumerate(pages, 1):
                units.append({"loc": f"{f['rel']} p{i}", "file": f["rel"], "page": i, "text": t})
                for m in CAP_RE.finditer(t):
                    line = t[m.start():].split("\n", 1)[0].strip()
                    caps.append({"ref": m.group(1), "loc": f"{f['rel']} p{i}", "caption": line[:160]})
            imgs, itool = pdf_images(p)
            figinfo[f["rel"]] = {"pages_with_graphics": imgs, "tool": itool}
            src_files.append({"file": f["rel"], "kind": "pdf", "pages": len(pages), "text_tool": tool,
                              "chars": sum(len(x) for x in pages), "sha256": sha256(p)[:16]})
        elif ext in (".md", ".txt", ".tex", ".csv") and f["bytes"] < 3_000_000:
            t = open(p, encoding="utf-8", errors="replace").read()
            units.append({"loc": f["rel"], "file": f["rel"], "page": None, "text": t})
            src_files.append({"file": f["rel"], "kind": ext[1:], "chars": len(t)})
        elif ext == ".docx":
            t = docx_text(p)
            units.append({"loc": f["rel"], "file": f["rel"], "page": None, "text": t})
            src_files.append({"file": f["rel"], "kind": "docx", "chars": len(t)})
        elif ext == ".json" and f["bytes"] < 5_000_000 and f["rel"] != "case.json":
            try:
                d = load_json(p)
            except Exception:
                continue
            n0 = len(units)
            for loc, t in json_texts(d, f["rel"]):
                units.append({"loc": loc, "file": f["rel"], "page": None, "text": t})
            if len(units) > n0:
                src_files.append({"file": f["rel"], "kind": "json-text", "units": len(units) - n0})
    # pptx files
    template, start = None, None
    tref = deep_get(wo, ["template", "target_template", "template_file", "template_path"])
    sref = deep_get(wo, ["starting_deck", "start_deck", "starting_deck_file", "source_deck", "base_deck"])
    tpath = resolve(tref, files) if isinstance(tref, str) else None
    spath = resolve(sref, files) if isinstance(sref, str) else None
    for f in files:
        if f["ext"] != ".pptx":
            continue
        kind = classify_pptx(f["rel"], json.dumps(wo))
        if tpath is None and kind == "template":
            tpath = f["path"]
        elif spath is None and kind == "starting_deck":
            spath = f["path"]
    pptx_files = [f["path"] for f in files if f["ext"] == ".pptx"]
    if tpath is None and len(pptx_files) == 1 and spath is None:
        tpath = pptx_files[0]
    for f in pptx_files:
        if f not in (tpath, spath):
            exceptions.append({"type": "unclassified_input", "detail": f"{os.path.relpath(f, IN)} not identified as "
                               "template or starting deck", "handling": "inspect manually"})
    if tpath:
        try:
            template = ooxml.read_pptx(tpath)
        except Exception as e:
            exceptions.append({"type": "template_unreadable", "detail": f"{tpath}: {e}", "handling": "pending"})
    else:
        exceptions.append({"type": "template_missing", "detail": "no target template .pptx found in /input",
                           "handling": "use starting deck master if present, else python-pptx default; report"})
    if spath:
        try:
            start = ooxml.read_pptx(spath)
            for s in start["slides"]:
                t = "\n".join([s["title"]] + s["body"] + s["other_text"] + (["[notes] " + s["notes"]] if s["notes"] else []))
                units.append({"loc": f"deck s{s['n']}", "file": os.path.relpath(spath, IN), "page": s["n"], "text": t})
        except Exception as e:
            exceptions.append({"type": "starting_deck_unreadable", "detail": f"{spath}: {e}", "handling": "pending"})
    mode = str(deep_get(wo, ["mode", "task_mode", "operation"]) or deep_get(case, ["mode"]) or "").lower()
    if not mode:
        mode = "edit" if spath and not tpath else ("adapt" if spath else "generate")
    total = deep_get(wo, ["total_slides", "slide_count", "n_slides", "num_slides", "slides_total", "page_count"])
    intake_obj = {
        "skill": SKILL_VERSION, "case_id": case_id, "output_contract": contract, "mode": mode,
        "total_slides": total, "audience": deep_get(wo, ["audience"]),
        "duration_minutes": deep_get(wo, ["duration_minutes", "time_minutes", "duration", "talk_minutes", "time"]),
        "language": deep_get(wo, ["language", "lang"]), "workorder_path": wo_path, "workorder": wo,
        "case": {k: v for k, v in case.items() if k != "output_contract"}, "material_path": mat_path,
        "template_path": tpath, "starting_deck_path": spath, "template": template, "starting_deck": start,
        "sources": src_files, "captions": caps, "graphics": figinfo, "exceptions": exceptions,
        "inputs": [{"rel": f["rel"], "bytes": f["bytes"]} for f in files],
    }
    dump_json(intake_obj, wpath("intake.json"))
    dump_json(units, wpath("source_units.json"))
    with open(wpath("source.txt"), "w", encoding="utf-8") as fh:
        for u in units:
            fh.write(f"\n[[{u['loc']}]]\n{u['text']}\n")
    write_initial_result(intake_obj)
    print_summary(intake_obj, units)


def write_initial_result(it):
    rp = opath("result.json")
    if os.path.exists(rp):
        return
    res = {k: None for k in it["output_contract"]}
    res.update({"case_id": it["case_id"], "status": "in_progress",
                "editable_source": None, "export_artifact": None, "content_map": [],
                "compliance_checks": [{"check": "intake", "result": "pass", "detail": "inputs inventoried"}],
                "exceptions": it["exceptions"] or [],
                "note": "Placeholder written at intake; replaced by build.py when the deck is built."})
    dump_json(res, rp)


def _lay_line(l):
    phs = ",".join(f"{p['type']}#{p['idx']}" for p in l["placeholders"] if p["type"] not in ("dt", "ftr", "sldNum"))
    return f"  [{l['index']}] {l['name']}: {phs}"


def print_summary(it, units):
    p = print
    p(f"case_id={it['case_id']} mode={it['mode']} total_slides={it['total_slides']} "
      f"duration_min={it['duration_minutes']} language={it['language']}")
    p(f"audience: {it['audience']}")
    p(f"output_contract: {it['output_contract']}")
    p(f"workorder: {it['workorder_path']}")
    wo = json.dumps(it["workorder"], ensure_ascii=False)
    p(wo if len(wo) < 2200 else wo[:2200] + f" ...[{len(wo)} chars; cat the file for the rest]")
    t = it["template"]
    if t:
        th = t["theme"]
        p(f"TEMPLATE {os.path.relpath(it['template_path'], IN)}: {t['aspect']} {t['slide_size_in']} in; fonts "
          f"major={th.get('major_font')} minor={th.get('minor_font')} ea={th.get('ea_major_font')}; "
          f"accent1={th.get('colors', {}).get('accent1')}; sizes={t['masters'][0].get('text_sizes_pt') if t['masters'] else ''}")
        for m in t["masters"]:
            if m["shapes"]:
                p("  master decor: " + "; ".join(f"{s['ph'] or 'shape'}:{s['text']}" for s in m["shapes"][:6]))
        p("  layouts:")
        for l in t["layouts"]:
            p(_lay_line(l))
        if t["slides"]:
            p(f"  template contains {len(t['slides'])} slide(s): " +
              " | ".join(f"s{s['n']} {s['title'][:50]}" for s in t["slides"][:8]))
    s = it["starting_deck"]
    if s:
        p(f"STARTING DECK {os.path.relpath(it['starting_deck_path'], IN)}: {len(s['slides'])} slides, {s['aspect']}")
        for x in s["slides"]:
            body = " / ".join(x["body"])[:110]
            extra = f" pic={x['pictures']} chart={x['charts']} table={x['tables']}" if (x['pictures'] or x['charts'] or x['tables']) else ""
            p(f"  s{x['n']} [{x['layout']}] {x['title'][:70]} :: {body}{extra} notes={len(x['notes'])}c")
    p("SOURCES: " + "; ".join(f"{x['file']} ({x.get('kind')}, {x.get('pages', '')}p {x.get('chars', x.get('units', ''))})"
                               for x in it["sources"]))
    if it["captions"]:
        p("CAPTIONS: " + " | ".join(f"{c['ref']} @{c['loc'].split(' ')[-1]}: {c['caption'][len(c['ref']):70]}"
                                    for c in it["captions"][:24]))
    for f, g in it["graphics"].items():
        pg = g["pages_with_graphics"]
        if pg:
            p(f"GRAPHICS {f}: " + "; ".join(f"p{k}: {len(v['raster'])} raster, {v['vector_paths']} vector paths"
                                            for k, v in list(pg.items())[:15]))
    if it["exceptions"]:
        p("EXCEPTIONS: " + json.dumps(it["exceptions"], ensure_ascii=False)[:800])
    nchar = sum(len(u["text"]) for u in units)
    p(f"source text: {len(units)} units, {nchar} chars -> /app/work/deck/source.txt (read with: deck.py text --pages A-B)")
    p("initial /app/output/result.json written (status in_progress). Next: read the source, then write plan.json.")


def cmd_text(argv):
    """deck.py text [--pages 1-3] [--file substr] [--max N]: print source units with locators."""
    import argparse
    ap = argparse.ArgumentParser(prog="deck.py text")
    ap.add_argument("--pages", default="")
    ap.add_argument("--file", default="")
    ap.add_argument("--max", type=int, default=7000)
    ap.add_argument("--layout", action="store_true", help="pdftotext -layout (keeps table columns aligned)")
    a = ap.parse_args(argv)
    if a.layout:
        it = load_json(wpath("intake.json"))
        lo, hi = (a.pages.split("-") + [a.pages.split("-")[0]])[:2] if a.pages else ("1", "999")
        buf = []
        for s in it["sources"]:
            if s.get("kind") != "pdf" or (a.file and a.file not in s["file"]):
                continue
            rc, out, _ = run(["pdftotext", "-layout", "-f", lo, "-l", str(min(int(hi), s["pages"])),
                              os.path.join(IN, s["file"]), "-"])
            for i, pg in enumerate(out.split("\f")):
                if pg.strip():
                    buf.append(f"[[{s['file']} p{int(lo) + i}]]\n" + re.sub(r"\n{3,}", "\n\n", pg.rstrip()))
        s2 = "\n".join(buf)
        print(s2[:a.max] + (f"\n...[truncated at {a.max} of {len(s2)} chars]" if len(s2) > a.max else ""))
        return
    units = load_json(wpath("source_units.json"))
    lo, hi = 1, 10 ** 6
    if a.pages:
        parts = a.pages.split("-")
        lo = int(parts[0]); hi = int(parts[-1])
    buf = []
    for u in units:
        if a.file and a.file not in u["file"] and a.file not in u["loc"]:
            continue
        if u["page"] is not None and not (lo <= u["page"] <= hi):
            continue
        if u["page"] is None and a.pages and lo > 1:
            continue
        body = re.sub(r"[ \t]+", " ", u["text"]).strip()
        buf.append("[[" + u["loc"] + "]]\n" + body + "\n")
    s = "\n".join(buf)
    if len(s) > a.max:
        print(s[:a.max] + f"\n...[truncated at {a.max} of {len(s)} chars: narrow --pages or raise --max (<=7000 is safe)]")
    else:
        print(s)


def cmd_find(argv):
    """deck.py find "regex" [more regexes]: matches with locator and context (case-insensitive)."""
    units = load_json(wpath("source_units.json"))
    for pat in argv:
        rx = re.compile(pat, re.I)
        n = 0
        for u in units:
            t = re.sub(r"\s+", " ", u["text"])
            for m in rx.finditer(t):
                n += 1
                if n > 12:
                    break
                a, b = max(0, m.start() - 110), min(len(t), m.end() + 110)
                print(f"[{u['loc']}] ...{t[a:b]}...")
        print(f"-- {pat!r}: {n} match(es)")
