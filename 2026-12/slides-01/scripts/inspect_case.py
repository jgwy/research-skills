#!/usr/bin/env python3
"""Step 1: inventory the case, digest the paper, inventory the template, write a skeleton result.json.

Usage: inspect_case.py [/input/case.json]
Writes /app/work/case_summary.json, /app/work/template_inventory.json, /app/work/paper/* (via paper_digest.py) and a
contract-complete skeleton /app/output/result.json (status "in_progress"). Prints a compact summary (< 4 KB).
Stdlib only (template inventory reads the OOXML directly, so it works without python-pptx).
"""
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
WORK, OUT = os.environ.get("SLIDE_WORK", "/app/work"), os.environ.get("SLIDE_OUT", "/app/output")
NS = {"p": "http://schemas.openxmlformats.org/presentationml/2006/main",
      "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}
EMU_IN = 914400.0


def walk_files(root):
    out = []
    for d, _, fs in os.walk(root):
        for f in fs:
            p = os.path.join(d, f)
            try:
                out.append((p, os.path.getsize(p)))
            except OSError:
                pass
    return sorted(out)


def flatten_text(obj, depth=0):
    if isinstance(obj, dict):
        return " ".join("%s: %s" % (k, flatten_text(v, depth + 1)) for k, v in obj.items())
    if isinstance(obj, list):
        return " ".join(flatten_text(v, depth + 1) for v in obj)
    return str(obj)


def contract_keys(case):
    from fitlib import contract_names
    return contract_names(case.get("output_contract"))


def detect_constraints(text):
    c = {}
    m = re.search(r"(?i)(?:exactly|total(?:\s+of)?|max(?:imum)?|at most|no more than|up to|共|总计|不超过|最多)?\s*(\d{1,2})\s*"
                  r"(?:-|to|~)?\s*(?:\d{1,2}\s*)?(?:slides|slide|pages of slides|页|张幻灯片|张)", text)
    if m:
        c["slide_count_hint"] = m.group(0).strip()
    m = re.search(r"(?i)(\d{1,3})\s*(?:-|to|~)?\s*(?:\d{1,3}\s*)?(?:min\b|mins|minutes|分钟)", text)
    if m:
        c["duration_hint"] = m.group(0).strip()
    for k, pat in (("audience_hint", r"(?i)(audience|听众|受众|对象)\W{0,3}([^\n,;。]{2,80})"),
                   ("language_hint", r"(?i)(language|语言)\W{0,3}([^\n,;。]{2,40})")):
        m = re.search(pat, text)
        if m:
            c[k] = m.group(2).strip()
    if re.search(r"[一-鿿]{6,}", text):
        c["case_text_has_chinese"] = True
    return c


def emu_box(off, ext):
    if off is None or ext is None:
        return None
    return [round(int(off.get("x")) / EMU_IN, 2), round(int(off.get("y")) / EMU_IN, 2),
            round(int(ext.get("cx")) / EMU_IN, 2), round(int(ext.get("cy")) / EMU_IN, 2)]


def shapes_info(root):
    import xml.etree.ElementTree as ET  # noqa: F401
    res = []
    for sp in root.iter("{%s}sp" % NS["p"]):
        ph = sp.find(".//p:nvPr/p:ph", NS)
        off = sp.find("./p:spPr/a:xfrm/a:off", NS)
        ext = sp.find("./p:spPr/a:xfrm/a:ext", NS)
        txt = "".join(t.text or "" for t in sp.iter("{%s}t" % NS["a"])).strip()
        cnv = sp.find(".//p:cNvPr", NS)
        sz = [int(r.get("sz")) / 100 for r in sp.iter("{%s}defRPr" % NS["a"]) if r.get("sz")]
        sz += [int(r.get("sz")) / 100 for r in sp.iter("{%s}rPr" % NS["a"]) if r.get("sz")]
        res.append({"ph_type": (ph.get("type") or "body") if ph is not None else None,
                    "ph_idx": ph.get("idx") if ph is not None else None,
                    "name": cnv.get("name") if cnv is not None else "", "box_in": emu_box(off, ext),
                    "text": txt[:80], "font_pt": sorted(set(sz))[:4]})
    return res


def template_inventory(path):
    import xml.etree.ElementTree as ET
    inv = {"path": path, "problems": []}
    try:
        z = zipfile.ZipFile(path)
    except Exception as e:  # noqa: BLE001
        return {"path": path, "problems": ["cannot open as OOXML zip: %s" % e]}
    names = z.namelist()
    ct = z.read("[Content_Types].xml").decode("utf-8", "replace")
    inv["is_potx"] = "template.main+xml" in ct
    pres = ET.fromstring(z.read("ppt/presentation.xml"))
    sz = pres.find("p:sldSz", NS)
    if sz is not None:
        w, h = int(sz.get("cx")), int(sz.get("cy"))
        inv["slide_size_in"] = [round(w / EMU_IN, 2), round(h / EMU_IN, 2)]
        inv["aspect"] = "16:9" if abs(w / h - 16 / 9) < 0.02 else ("4:3" if abs(w / h - 4 / 3) < 0.02 else "%.3f" % (w / h))
    th = [n for n in names if re.match(r"ppt/theme/theme\d+\.xml$", n)]
    if th:
        t = ET.fromstring(z.read(sorted(th)[0]))
        maj = t.find(".//a:majorFont/a:latin", NS)
        mnr = t.find(".//a:minorFont/a:latin", NS)
        majea = t.find(".//a:majorFont/a:ea", NS)
        mnrea = t.find(".//a:minorFont/a:ea", NS)
        inv["theme_fonts"] = {"major_latin": maj.get("typeface") if maj is not None else None,
                              "minor_latin": mnr.get("typeface") if mnr is not None else None,
                              "major_ea": majea.get("typeface") if majea is not None else None,
                              "minor_ea": mnrea.get("typeface") if mnrea is not None else None}
        cs = t.find(".//a:clrScheme", NS)
        if cs is not None:
            inv["theme_colors"] = {}
            for c in cs:
                tag = c.tag.split("}")[1]
                v = c.find("a:srgbClr", NS)
                s = c.find("a:sysClr", NS)
                inv["theme_colors"][tag] = v.get("val") if v is not None else (s.get("lastClr") if s is not None else "")
    masters = sorted(n for n in names if re.match(r"ppt/slideMasters/slideMaster\d+\.xml$", n))
    inv["masters"] = []
    for m in masters:
        r = ET.fromstring(z.read(m))
        inv["masters"].append({"part": m, "shapes": [s for s in shapes_info(r) if s["ph_type"] in (None, "ftr", "sldNum", "dt", "title", "body")]})
    lays = sorted((n for n in names if re.match(r"ppt/slideLayouts/slideLayout\d+\.xml$", n)),
                  key=lambda n: int(re.findall(r"\d+", n)[-1]))
    inv["layouts"] = []
    mbox = {}
    for m in inv["masters"][:1]:
        for s in m["shapes"]:
            if s["ph_type"]:
                mbox[s["ph_type"]] = s["box_in"]
    for i, ln in enumerate(lays):
        r = ET.fromstring(z.read(ln))
        cs = r.find("p:cSld", NS)
        phs = []
        for s in shapes_info(r):
            if not s["ph_type"]:
                continue
            d = {k: v for k, v in s.items() if k in ("ph_type", "ph_idx", "box_in", "text")}
            if d["box_in"] is None:  # inherited from the master placeholder of the same kind
                kind = {"ctrTitle": "title", "subTitle": "body", "obj": "body"}.get(d["ph_type"], d["ph_type"])
                d["box_in"] = mbox.get(kind)
                d["inherited"] = True
            if not d.get("text"):
                d.pop("text", None)
            phs.append(d)
        inv["layouts"].append({"index": i, "part": ln, "name": cs.get("name") if cs is not None else "",
                               "placeholders": phs})
    # existing slides (template sample slides or a starting deck)
    sl = sorted((n for n in names if re.match(r"ppt/slides/slide\d+\.xml$", n)), key=lambda n: int(re.findall(r"\d+", n)[-1]))
    inv["existing_slides"] = []
    for n in sl:
        r = ET.fromstring(z.read(n))
        txt = [s["text"] for s in shapes_info(r) if s["text"]]
        rel = "ppt/slides/_rels/%s.rels" % os.path.basename(n)
        layout = ""
        if rel in names:
            m = re.search(r'Target="\.\./slideLayouts/(slideLayout\d+\.xml)"', z.read(rel).decode())
            layout = m.group(1) if m else ""
        inv["existing_slides"].append({"part": n, "layout_part": layout, "texts": txt[:4]})
    return inv


def font_check(fonts):
    res = {}
    if not shutil.which("fc-match"):
        return {"note": "fc-match not available; font substitution unknown"}
    for f in sorted(set(x for x in fonts if x and not x.startswith("+"))):
        try:
            out = subprocess.run(["fc-match", f], capture_output=True, text=True, timeout=10).stdout.strip()
        except Exception:  # noqa: BLE001
            out = ""
        res[f] = {"fc_match": out, "installed": f.lower().replace(" ", "") in out.lower().replace(" ", "")}
    try:
        cjk = subprocess.run(["fc-list", ":lang=zh", "family"], capture_output=True, text=True, timeout=10).stdout
        res["_cjk_fonts_available"] = sorted(set(x.split(",")[0].strip() for x in cjk.splitlines() if x.strip()))[:6]
    except Exception:  # noqa: BLE001
        pass
    return res


def main():
    case_path = sys.argv[1] if len(sys.argv) > 1 else "/input/case.json"
    os.makedirs(WORK, exist_ok=True)
    os.makedirs(OUT, exist_ok=True)
    t0p = os.path.join(WORK, "t0.txt")
    if not os.path.exists(t0p):
        import time
        open(t0p, "w").write("%d\n" % int(time.time()))
    root = os.path.dirname(case_path) or "/input"
    problems = []
    try:
        case = json.load(open(case_path, encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        case = {}
        problems.append("case.json unreadable: %s" % e)
    files = walk_files(root)
    side_json = {}
    for p, _ in files:
        if p.endswith(".json") and os.path.abspath(p) != os.path.abspath(case_path):
            try:
                side_json[p] = json.load(open(p, encoding="utf-8"))
            except Exception as e:  # noqa: BLE001
                problems.append("unreadable JSON %s: %s" % (p, e))
    all_text = flatten_text(case) + " " + " ".join(flatten_text(v) for v in side_json.values())
    pdfs = [p for p, _ in files if p.lower().endswith(".pdf")]
    decks = [p for p, _ in files if p.lower().endswith((".pptx", ".potx", ".ppt", ".odp"))]
    papers = [p for p in pdfs if not re.search(r"(?i)template|deck|export|slides?\b|render", os.path.basename(p))] or pdfs
    templ = [p for p in decks if re.search(r"(?i)templ|master|potx|模板", os.path.basename(p))]
    start = [p for p in decks if p not in templ]
    for p in decks:
        if p.lower().endswith((".ppt", ".odp")):
            problems.append("%s is not OOXML; convert with soffice --headless --convert-to pptx before use" % p)
    digests = []
    for i, p in enumerate(papers[:3]):
        out = os.path.join(WORK, "paper" if i == 0 else "paper_%d" % (i + 1))
        try:
            r = subprocess.run([sys.executable, os.path.join(HERE, "paper_digest.py"), p, "--out", out],
                               capture_output=True, text=True, timeout=55)
            line = (r.stdout.strip().splitlines() or ["(no output)"])[-1]
        except Exception as e:  # noqa: BLE001
            line = "digest failed: %s" % e
        digests.append({"pdf": p, "out": out, "summary": line[:400]})
    invs = []
    for p in decks:
        if p.lower().endswith((".pptx", ".potx")):
            invs.append(template_inventory(p))
    fonts = []
    for inv in invs:
        fonts += list((inv.get("theme_fonts") or {}).values())
    fchk = font_check(fonts)
    json.dump({"templates": invs, "font_check": fchk}, open(os.path.join(WORK, "template_inventory.json"), "w"),
              indent=1, ensure_ascii=False)
    keys = contract_keys(case)
    cid = case.get("case_id", "UNKNOWN")
    summary = {"case_id": cid, "contract_keys": keys, "files": [[p, s] for p, s in files], "papers": papers,
               "templates": templ, "starting_or_other_decks": start, "side_json": list(side_json),
               "constraints_detected": detect_constraints(all_text), "problems": problems, "digests": digests}
    json.dump(summary, open(os.path.join(WORK, "case_summary.json"), "w"), indent=1, ensure_ascii=False)
    res_path = os.path.join(OUT, "result.json")
    if not os.path.exists(res_path):
        skel = {"case_id": cid, "status": "in_progress"}
        for k in keys:
            skel.setdefault(k, "pending: deck not built yet")
        skel["status"] = "in_progress"
        json.dump(skel, open(res_path, "w"), indent=1, ensure_ascii=False)
    # compact print
    print("case_id:", cid)
    print("contract keys:", keys)
    instr = case.get("task_instruction") or case.get("instruction") or ""
    print("task_instruction (first 900 chars):", re.sub(r"\s+", " ", str(instr))[:900])
    other = {k: v for k, v in case.items() if k not in ("task_instruction", "instruction", "output_contract", "case_id")}
    if other:
        print("other case fields:", json.dumps(other, ensure_ascii=False)[:900])
    for p, v in side_json.items():
        print("side JSON %s: %s" % (p, json.dumps(v, ensure_ascii=False)[:700]))
    print("files:", ", ".join("%s (%dKB)" % (p, s // 1024) for p, s in files)[:700])
    print("constraints detected (verify against the text):", summary["constraints_detected"])
    for d in digests:
        print("paper:", d["pdf"], "->", d["summary"])
    for inv in invs:
        print("deck/template:", inv["path"], "| size", inv.get("slide_size_in"), inv.get("aspect"), "| fonts",
              inv.get("theme_fonts"), "| layouts:", "; ".join("%d %s" % (l["index"], l["name"]) for l in inv.get("layouts", [])),
              "| existing slides:", len(inv.get("existing_slides", [])), [s["texts"][:1] for s in inv.get("existing_slides", [])][:6])
    if not invs:
        print("NO TEMPLATE PPTX FOUND: build_deck.py will use a plain 16:9 default; record this in exceptions.")
    print("font check:", json.dumps(fchk, ensure_ascii=False)[:500])
    if problems:
        print("PROBLEMS:", problems)
    print("details: /app/work/case_summary.json, /app/work/template_inventory.json; skeleton /app/output/result.json written")


if __name__ == "__main__":
    main()
