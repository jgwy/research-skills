#!/usr/bin/env python3
"""evidence-mindmap CLI.

  python3 mmtool.py init  [--case /input/case.json] [--material PATH ...] [--work /app/work] [--out /app/output]
  python3 mmtool.py build [--outline /app/work/map.outline.md] [--work /app/work] [--out /app/output] [--final]
  python3 mmtool.py demo  OUT_DIR          # runs the bundled minimal example end to end (example, not a test case)

init  : writes result.json skeleton at once, ingests every material file into locator-addressed units,
        writes the reading digest (chunks <= 7000 chars), a fact/number ledger and an outline template.
build : parses the outline, verifies every quote/number against the material (auto re-anchors misplaced quotes),
        lints structure, renders SVG/PNG/PDF, exports .md/.opml/.mm/.xmind/.mmd/.dot/.drawio/.csv/.json,
        writes mindmap_report.md and the contract-complete result.json, prints a short fix list.
"""
import argparse, glob, json, os, re, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from mm_io import (atomic_write, write_json, read_json, find_case, load_case, ingest, has_cjk, norm)  # noqa: E402
import mm_outline  # noqa: E402
from mm_verify import Checker, numbers_in  # noqa: E402
import mm_render  # noqa: E402
import mm_export  # noqa: E402

VERSION = "1.0.0"
DIGEST_CHUNK = 7000


def lang_of(case):
    txt = (case.get("task_instruction") or "") + json.dumps(case.get("output_contract") or {}, ensure_ascii=False)
    return "zh" if has_cjk(txt) else "en"


def contract_keys(case):
    oc = case.get("output_contract")
    keys = list(oc.keys()) if isinstance(oc, dict) else (list(oc) if isinstance(oc, list) else [])
    if "case_id" not in keys:
        keys = ["case_id"] + keys
    return keys, (oc if isinstance(oc, dict) else {})


def organizer_blocks(case):
    return {k: v for k, v in case.items() if isinstance(v, (dict, list)) and k not in ("output_contract", "source")
            and (k.startswith("organizer") or k in ("constraints", "requirements", "workorder", "scope", "format",
                                                    "deliverable_spec", "task_card"))}


def guess_mode(case):
    t = json.dumps(case, ensure_ascii=False).lower()
    rules = [("meeting", ["会议", "纪要", "meeting", "minutes", "决策"]), ("project", ["项目", "里程碑", "milestone", "project plan", "负责人"]),
             ("experiment", ["实验方案", "实验设计", "experimental design", "protocol", "对照", "判定标准"]),
             ("review", ["综述", "多篇", "review", "survey", "文献综述"]), ("concept", ["概念", "知识体系", "concept", "ontology"])]
    for mode, kws in rules:
        if sum(t.count(k) for k in kws) >= 2:
            return mode
    return "paper"


# ------------------------------------------------------------------------------------------------ init

def skeleton(case, keys, oc, status_note):
    cid = case.get("case_id", "UNKNOWN")
    r = {}
    for k in keys:
        if k == "case_id":
            r[k] = cid
        elif k == "status":
            r[k] = "partial"
        elif k in ("evidence_map", "claims", "preserved_facts", "uncertainties", "change_log"):
            r[k] = []
        else:
            r[k] = {"state": "in_progress", "note": status_note}
    r["case_id"] = cid
    r["run_status"] = {"state": "in_progress", "note": status_note, "skill": f"evidence-mindmap {VERSION}"}
    return r


REF_HEAD = re.compile(r"^\s*(references|bibliography|literature cited|works cited|参考文献)\b", re.I)


def mark_references(units):
    """Flag reference-list units (u['ref']=True): explicit type/section, or every PDF/text unit of a file after a
    'References' heading. They stay addressable but leave the digest, the number ledger and coverage."""
    n, after = 0, set()
    for u in units:
        f = u.get("file") or ""
        t = (u.get("type") or "").lower()
        sec = u.get("section") or ""
        if t in ("reference", "references", "bibliography") or REF_HEAD.match(sec.split(">")[-1]):
            u["ref"] = True
        elif u.get("type") in ("pdf-paragraph", "text", "docx-paragraph"):
            if f in after or REF_HEAD.match(u.get("text") or ""):
                after.add(f)
                u["ref"] = True
        n += bool(u.get("ref"))
    return n


def write_pdf_tables(layout_files, units, mmw, chunk=7000):
    """Cut every 'Table N.' block (to its doi .t00N footer or the page end, max 60 lines) out of the PDF layout
    text so the agent reads table cells in columns once instead of re-extracting them with scripts."""
    blocks = []
    for lf in layout_files:
        pages = open(lf, encoding="utf-8", errors="replace").read().split("\f")
        for pi, pg in enumerate(pages, 1):
            lines = pg.splitlines()
            for i, ln in enumerate(lines):
                m = re.match(r"^\s*(Table|TABLE|表)\s*(\d+)[.:．]", ln)
                if not m:
                    continue
                k = m.group(2)
                out = []
                for ln2 in lines[i:i + 60]:
                    out.append(re.sub(r" {4,}", "   ", ln2.rstrip()))
                    if re.search(r"\.t0*%s\b" % k, ln2) and len(out) > 2:
                        break
                pu = [u for u in units if u.get("page") == pi]
                st = next((j for j, u in enumerate(pu) if f"Table {k}." in (u.get("text") or "")), None)
                ids = []
                if st is not None:
                    for u in pu[st:st + 8]:
                        ids.append(u["id"])
                        if re.search(r"\.t0*%s\b" % k, u.get("text") or ""):
                            break
                uid = ",".join(ids) or f"p{pi}.1"
                blocks.append(f"## Table {k} (page {pi}; cite as @{uid} with basis (S) and no quote; numbers must match these cells)\n" + "\n".join(out).strip() + "\n")
    if not blocks:
        return []
    for f in os.listdir(mmw):
        if f.startswith("tables_"):
            os.remove(os.path.join(mmw, f))
    paths, cur = [], ""
    for b in blocks:
        if cur and len(cur) + len(b) > chunk:
            paths.append(cur)
            cur = ""
        cur += b + "\n"
    if cur:
        paths.append(cur)
    res = []
    for i, c in enumerate(paths, 1):
        pth = os.path.join(mmw, f"tables_{i:02d}.md")
        atomic_write(pth, c[:chunk + 2000])
        res.append(pth)
    return res


def cmd_init(a):
    t0 = time.time()
    os.makedirs(a.work, exist_ok=True)
    os.makedirs(a.out, exist_ok=True)
    mmw = os.path.join(a.work, "mm")
    os.makedirs(mmw, exist_ok=True)
    cpath = find_case(a.case)
    problems = []
    if not cpath:
        case = {"case_id": "UNKNOWN"}
        problems.append("input_error: /input/case.json not found")
    else:
        case, err = load_case(cpath)
        if err:
            problems.append("input_error: " + err)
    keys, oc = contract_keys(case)
    res_path = os.path.join(a.out, "result.json")
    if not os.path.exists(res_path) or a.force:
        write_json(res_path, skeleton(case, keys, oc, "skeleton written at start; the mind map is being built"))
    units, rep = ingest(case, cpath, a.material or [], exclude=(a.work, a.out))
    nref = mark_references(units)
    problems += rep.get("problems", [])
    lang = lang_of(case)
    mode = guess_mode(case)
    obs_hits = sum(len(re.findall(r"cross-sectional|observational|cohort study|case-control|横断面|观察性研究",
                                  u.get("text") or "", re.I)) for u in units if not u.get("ref"))
    design = "observational" if obs_hits >= 3 else None
    state = {"t0": t0, "case_path": cpath, "lang": lang, "mode": mode, "contract_keys": keys, "builds": 0, "design": design,
             "problems": problems, "files": rep["files"], "notes": rep.get("notes", [])}
    write_json(os.path.join(mmw, "state.json"), state)
    write_json(os.path.join(mmw, "material_index.json"), units)
    # digest in chunks that agent tools will not prune (tool output > 8192 chars may be truncated)
    prim = [u for u in units if u.get("type") != "pdf-paragraph"] or units
    refs = [u for u in prim if u.get("ref")]
    prim = [u for u in prim if not u.get("ref")] or prim
    if refs:  # reference lists: optional reading, never in the required digest
        atomic_write(os.path.join(mmw, "references.md"),
                     "\n".join(f"[{u['id']}] {re.sub(r'[ \t\n]+', ' ', u['text']).strip()}" for u in refs) + "\n")
    lines, sec = [], None
    for u in prim:
        if u.get("section") != sec:
            sec = u.get("section")
            lines.append(f"\n## {sec}")
        tag = "" if u.get("type") in (None, "paragraph", "pdf-paragraph", "text") else f" ({u['type']})"
        body = re.sub(r"\s+", " ", u["text"]).strip()
        lines.append(f"[{u['id']}]{tag} {body}")
    chunks, cur = [], ""
    for ln in lines:
        if len(cur) + len(ln) + 1 > DIGEST_CHUNK and cur:
            chunks.append(cur)
            cur = ""
        while len(ln) > DIGEST_CHUNK:
            chunks.append(ln[:DIGEST_CHUNK])
            ln = ln[DIGEST_CHUNK:]
        cur += ln + "\n"
    if cur.strip():
        chunks.append(cur)
    for f in os.listdir(mmw):
        if f.startswith("digest_"):
            os.remove(os.path.join(mmw, f))
    dpaths = []
    for i, c in enumerate(chunks, 1):
        p = os.path.join(mmw, f"digest_{i:02d}.md")
        atomic_write(p, c)
        dpaths.append(p)
    # number ledger
    led = []
    for u in prim:
        nums = numbers_in(u["text"])
        if nums:
            led.append(f"{u['id']}\t{u.get('section') or ''}\t{', '.join(nums[:25])}")
    atomic_write(os.path.join(mmw, "number_ledger.tsv"), "source_id\tsection\tnumbers\n" + "\n".join(led) + "\n")
    # outline template
    # The template goes to mm/ so the agent CREATES map.outline.md as a new file: write tools may refuse to
    # overwrite a file the agent has not read.
    op = os.path.join(a.work, "map.outline.md")
    tp = os.path.join(mmw, "outline_template.md")
    if True:
        src = case.get("source") or {}
        title = (src.get("title") if isinstance(src, dict) else None) or case.get("topic_title") or "Mind map"
        tpl = open(os.path.join(HERE, "..", "templates", f"outline_{mode}.md"), encoding="utf-8").read() \
            if os.path.exists(os.path.join(HERE, "..", "templates", f"outline_{mode}.md")) else ""
        head = f"title: {title}\npurpose: \naudience: \nlanguage: {lang}\nmode: {mode}\nmax_nodes: 90\n\n"
        atomic_write(tp, head + tpl)
    # ------- printed briefing (kept short; the model reads it once)
    print(f"[evidence-mindmap {VERSION}] init done in {time.time() - t0:.1f}s")
    print(f"case_id: {case.get('case_id')} | language: {lang} | suggested mode: {mode}")
    print(f"result.json skeleton: {res_path} (keys: {', '.join(keys)})")
    print("task_instruction: " + (case.get("task_instruction") or "(none)")[:900])
    ob = organizer_blocks(case)
    if ob:
        s = json.dumps(ob, ensure_ascii=False)
        print(f"ORGANIZER BLOCK(S) ({len(s)} chars) - copy every requirement into '## requirements':")
        print(s[:2500] + (" ...[truncated: read /input/case.json]" if len(s) > 2500 else ""))
    print("material files:")
    for f in rep["files"]:
        print("  - " + json.dumps(f, ensure_ascii=False))
    secs = []
    for u in prim:
        s = u.get("section") or ""
        if not secs or secs[-1][0] != s:
            secs.append([s, u["id"], u["id"]])
        else:
            secs[-1][2] = u["id"]
    print(f"units: {len(prim)} primary ({len(units)} incl. secondary). Sections:")
    for s, a1, a2 in secs[:40]:
        print(f"  {a1}..{a2}  {s[:60]}")
    if problems:
        print("PROBLEMS: " + " | ".join(problems))
    lay = []
    if shutil.which("pdftotext"):
        for f in rep["files"]:
            if str(f.get("kind", "")).startswith("pdf") and f.get("units"):
                srcp = os.path.join(os.path.dirname(cpath) if cpath else "/input", f["file"])
                dst = os.path.join(mmw, os.path.splitext(os.path.basename(f["file"]))[0] + ".layout.txt")
                try:
                    subprocess.run(["pdftotext", "-layout", srcp, dst], timeout=120, capture_output=True)
                    if os.path.exists(dst):
                        lay.append(dst)
                except Exception:
                    pass
    tpaths = write_pdf_tables(lay, units, mmw)
    if lay:
        print("full PDF layout text (columns kept): " + " ".join(lay))
    if tpaths:
        dpaths += tpaths
        print(f"PDF tables extracted with their columns into {len(tpaths)} file(s) (added to READ NEXT; cite the unit id "
              "shown in each table header, do not re-extract cells with scripts)")
    if refs:
        print(f"reference list: {len(refs)} units moved to {os.path.join(mmw, 'references.md')} (optional; not needed for the map)")
    if design:
        print(f"DESIGN NOTE: the material describes an observational / cross-sectional design ({obs_hits} mentions): "
              "use associated_with / no_effect edges, never increases / decreases / causes, and no causal wording in labels.")
    print("READ NEXT (all in ONE turn, parallel reads): " + " ".join(dpaths))
    extra = "" if (os.path.abspath(a.work), os.path.abspath(a.out)) == ("/app/work", "/app/output") else f" --work {a.work} --out {a.out}"
    print(f"then CREATE the outline as three NEW files, one per response (each response is capped at 16K tokens incl. "
          f"reasoning): {op} (header+root+question/method/setup), {op[:-3]}.part01.md (results/conclusions/limits/使用要点), "
          f"{op[:-3]}.part02.md (## relations/gaps/confirm/requirements/notes); format reminder in {tp} (no need to read it). "
          f"Then run: python3 {os.path.abspath(__file__)} build{extra}")


# ------------------------------------------------------------------------------------------------ build

def check_requirements(model, nodes_by):
    out = []
    for r in model.get("requirements", []):
        found = [t for t in r["targets"] if t in nodes_by]
        missing = [t for t in r["targets"] if t not in nodes_by]
        ok = len(found) >= r["min"]
        out.append({"requirement": r["text"], "nodes": found, "missing_ids": missing, "min": r["min"],
                    "result": "PASS" if ok else "FAIL"})
    return out


def build_checklist(summary, cov, files, reqs, model, render_info):
    nodes = model["nodes"]
    content = [n for n in nodes if n.get("role") not in ("S", "ROOT")]
    unsup = [n for n in content if not n.get("evidence") and n.get("basis") != "I"]
    unver = [n for n in nodes if n.get("basis") == "F" and not n.get("verified")]
    items = [
        ("every content node cites a source location", not unsup, f"{len(content) - len(unsup)}/{len(content)}"),
        ("every (F) fact has a verbatim quote verified against the material", not unver, f"{len(unver)} unverified"),
        ("no number in a label is missing from its cited source", not any(f["code"] == "number_unsupported" for f in summary["_findings"]), ""),
        ("no duplicate nodes", not any(f["code"] == "duplicate" for f in summary["_findings"]), ""),
        ("every cross-link has a type and evidence or an inference reason",
         not any(f["code"] in ("relation_no_evidence", "relation_endpoint") for f in summary["_findings"]), f"{summary['relations']} relations"),
        ("node count within budget", summary["nodes"] <= summary["_max_nodes"], f"{summary['nodes']} nodes, depth {summary['depth']}"),
        ("rendered PNG preview exists", bool(files.get("png")), render_info.get("png_by") or ""),
        ("rendered PDF preview exists", bool(files.get("pdf")), render_info.get("pdf_by") or ""),
        ("editable sources written (.xmind .mm .opml .md .mmd .dot .drawio)", all(files.get(k) for k in ("xmind", "mm", "opml", "md")), ""),
    ]
    out = [{"check": c, "result": "PASS" if ok else "FAIL", "detail": d} for c, ok, d in items]
    for r in reqs:
        out.append({"check": "case requirement: " + r["requirement"], "result": r["result"],
                    "detail": f"nodes {','.join(r['nodes']) or '-'} (min {r['min']})" + (f"; unknown ids {','.join(r['missing_ids'])}" if r["missing_ids"] else "")})
    return out


def combine_outline(path):
    """Main outline + optional map.outline.partNN.md files next to it (for writing large maps over several responses).
    Tree lines of the parts follow the main tree; their ## sections follow the main sections."""
    def split(text):
        lines = text.splitlines()
        for i, ln in enumerate(lines):
            if mm_outline.SECTION_RE.match(ln):
                return "\n".join(lines[:i]), "\n".join(lines[i:])
        return text, ""
    main = open(path, encoding="utf-8").read() if os.path.exists(path) else ""
    stem = os.path.splitext(path)[0]
    parts = sorted(glob.glob(stem + ".part*.md"))
    if not parts:
        return main, []
    tree, secs = split(main)
    trees, sects = [tree], [secs]
    for pp in parts:
        t, sc = split(open(pp, encoding="utf-8").read())
        trees.append(t)
        sects.append(sc)
    return "\n".join(trees) + "\n" + "\n".join(x for x in sects if x.strip()) + "\n", parts


def cmd_build(a):
    t0 = time.time()
    mmw = os.path.join(a.work, "mm")
    st_path = os.path.join(mmw, "state.json")
    if not os.path.exists(st_path):
        print("no init state found: running init with default inputs first")
        cmd_init(argparse.Namespace(case="/input/case.json", material=[], work=a.work, out=a.out, force=False))
    st = read_json(st_path)
    st["builds"] = st.get("builds", 0) + 1
    case = {}
    if st.get("case_path"):
        case, _ = load_case(st["case_path"])
    units = read_json(os.path.join(mmw, "material_index.json"))
    ubid = {u["id"]: u for u in units}
    if not os.path.exists(a.outline):
        tp = os.path.join(mmw, "outline_template.md")
        print(f"WARNING: {a.outline} does not exist yet; building from the empty template so result.json stays valid")
        a.outline = tp if os.path.exists(tp) else a.outline
    src, parts = combine_outline(a.outline)
    if parts:
        print(f"outline parts merged: {', '.join(os.path.basename(x) for x in parts)}")
    model = mm_outline.parse(src)
    hdr = model["header"]
    lang = hdr.get("language", st["lang"]) or st["lang"]
    lang = "zh" if lang.lower().startswith(("zh", "cn", "chi", "中")) else "en"
    mode = ((hdr.get("mode") or st["mode"]).lower().split() or ["paper"])[0]
    if mode not in ("paper", "review", "experiment", "project", "meeting", "concept"):
        mode = st["mode"]
    max_nodes = int(re.sub(r"\D", "", hdr.get("max_nodes", "") or "") or 90)
    if not model["nodes"]:
        print("ERROR: outline has no '- node' lines")
        sys.exit(1)
    chk = Checker(model, units, mode=mode, max_nodes=max_nodes)
    summary = chk.run()
    if st.get("design") == "observational":
        for r in model["relations"]:
            if r.get("valid") and r["type"] in ("increases", "decreases", "causes"):
                chk.f("WARN", "causal_edge_observational",
                      f"'{r['type']}' edge in an observational/cross-sectional study: use associated_with (or no_effect)",
                      f"relation line {r['line']} '{r['a'][:20]} -> {r['b'][:20]}'")
    cov = chk.coverage()
    by = {n["id"]: n for n in model["nodes"]}
    reqs = check_requirements(model, by)
    title = hdr.get("title") or model["nodes"][0]["label"]
    out = a.out
    os.makedirs(out, exist_ok=True)
    files, log = {}, []
    # ---------------- layout + previews
    lay = mm_render.Layout(model, lang=lang)
    svg = mm_render.to_svg(lay, model, title=title, lang=lang)
    p = lambda f: os.path.join(out, f)
    atomic_write(p("mindmap.svg"), svg)
    files["svg"] = "mindmap.svg"
    extra = []
    big = len(model["nodes"]) > 45
    if big:
        ov = mm_render.Layout(model, lang=lang, max_depth=2)
        atomic_write(p("mindmap_overview.svg"), mm_render.to_svg(ov, model, title=title + (" — 总览" if lang == "zh" else " — overview"), lang=lang))
        files["overview_svg"] = "mindmap_overview.svg"
        root = next(n for n in model["nodes"] if n["parent"] is None)
        extra.append((ov, title + (" — 总览(两层)" if lang == "zh" else " — overview (2 levels)")))
        for c in root["children"]:
            extra.append((mm_render.Layout(model, lang=lang, only_branch=c), f"{title} — {by[c]['label']}"))
    render_info = {}
    try:
        info = mm_render.render_matplotlib(lay, model, p("mindmap.png"), p("mindmap.pdf"), title=title, lang=lang, extra_pages=extra)
        render_info.update({"png_by": "matplotlib", "pdf_by": "matplotlib", "font": info.get("font")})
        if info.get("warning"):
            log.append(info["warning"])
        if big:
            mm_render.render_matplotlib(extra[0][0], model, p("mindmap_overview.png"), None, title=extra[0][1], lang=lang)
            files["overview_png"] = "mindmap_overview.png"
    except Exception as ex:
        log.append(f"matplotlib render failed ({type(ex).__name__}: {str(ex)[:120]}); trying SVG converters")
        done = mm_render.svg_fallback(p("mindmap.svg"), p("mindmap.png"), p("mindmap.pdf"), log)
        render_info.update({"png_by": done["png"] or None, "pdf_by": done["pdf"] or None})
    for k, f in (("png", "mindmap.png"), ("pdf", "mindmap.pdf")):
        if os.path.exists(p(f)) and os.path.getsize(p(f)) > 500:
            files[k] = f
    # ---------------- editable exports
    atomic_write(p("mindmap.md"), mm_export.to_markdown(model, lang, title)); files["md"] = "mindmap.md"
    atomic_write(p("mindmap.opml"), mm_export.to_opml(model, lang, title)); files["opml"] = "mindmap.opml"
    atomic_write(p("mindmap.mm"), mm_export.to_freemind(model, lang, lay)); files["mm"] = "mindmap.mm"
    try:
        mm_export.to_xmind(model, lang, title, p("mindmap.xmind")); files["xmind"] = "mindmap.xmind"
    except Exception as ex:
        log.append(f"xmind export failed: {ex}")
    atomic_write(p("mindmap.mmd"), mm_export.to_mermaid(model, lang)); files["mermaid"] = "mindmap.mmd"
    atomic_write(p("mindmap.dot"), mm_export.to_dot(model, lang, title)); files["dot"] = "mindmap.dot"
    atomic_write(p("mindmap.drawio"), mm_export.to_drawio(model, lang, lay, title)); files["drawio"] = "mindmap.drawio"
    if not files.get("png"):
        if mm_render.render_graphviz(p("mindmap.dot"), p("mindmap.png"), log):
            files["png"] = "mindmap.png"; render_info["png_by"] = "graphviz"
    rows = mm_export.evidence_rows(model, ubid, lang)
    atomic_write(p("evidence_map.csv"), mm_export.to_csv(rows)); files["evidence_csv"] = "evidence_map.csv"
    atomic_write(p("map.outline.md"), src); files["outline_source"] = "map.outline.md"
    clean = lambda n: {k: v for k, v in n.items() if not k.startswith("_")}
    write_json(p("mindmap.json"), {"title": title, "header": hdr, "nodes": [clean(n) for n in model["nodes"]],
                                   "relations": model["relations"], "gaps": model["gaps"], "confirm": model["confirms"],
                                   "requirements": reqs})
    files["json"] = "mindmap.json"
    summary["_findings"] = chk.findings
    summary["_max_nodes"] = max_nodes
    checklist = build_checklist(summary, cov, files, reqs, model, render_info)
    errors = [f for f in chk.findings if f["severity"] == "ERROR"]
    status = "completed" if (not errors and files.get("png") and all(c["result"] == "PASS" for c in checklist)) else "partial"
    if a.final and status != "completed":
        status = "partial"
    elapsed = time.time() - st["t0"]
    run_report = {"skill": f"evidence-mindmap {VERSION}", "builds": st["builds"], "elapsed_s_since_init": round(elapsed, 1),
                  "build_s": round(time.time() - t0, 1), "renderers": render_info, "render_log": log,
                  "checks_executed": ["quote substring verification", "quote re-anchoring", "number-in-source audit",
                                      "evidence presence", "duplicate/near-duplicate labels", "depth/width lint",
                                      "role coverage for mode " + mode, "relation endpoint/type/evidence",
                                      "case requirement mapping", "material coverage"],
                  "material_files": st.get("files"), "input_problems": st.get("problems")}
    report_md = make_report(model, title, hdr, lang, mode, summary, cov, checklist, chk, files, rows, run_report, case, status)
    atomic_write(p("mindmap_report.md"), report_md); files["report"] = "mindmap_report.md"
    docx_ok = write_docx(report_md, p("mindmap_report.docx"))
    if docx_ok:
        files["report_docx"] = "mindmap_report.docx"
    result = make_result(case, st, model, title, hdr, lang, summary, cov, checklist, chk, files, rows, run_report, status, report_md)
    write_json(p("result.json"), result)
    write_json(st_path, st)
    # ---------------- terminal summary for the agent
    print(f"BUILD #{st['builds']} status={status} | nodes {summary['nodes']} (content {summary['content_nodes']}), depth {summary['depth']}, "
          f"branches {summary['main_branches']}, relations {summary['relations']} | verified-quote nodes {summary['nodes_with_verified_quote']}/{summary['content_nodes']} "
          f"| errors {summary['errors']} warnings {summary['warnings']} | {time.time() - t0:.1f}s, {elapsed:.0f}s since init")
    print("files: " + ", ".join(f"{v}" for v in files.values()))
    for c in checklist:
        if c["result"] == "FAIL":
            print(f"FAIL: {c['check']} {c['detail']}")
    shown = 0
    for sev in ("ERROR", "WARN"):
        for f in chk.findings:
            if f["severity"] == sev and shown < 28:
                print(f"{sev} [{f['code']}] {f.get('where') or ''}: {f['message']}")
                shown += 1
    if cov["uncited_numeric_units"]:
        print("UNCITED number-rich units (check you did not miss key results/tables): " +
              "; ".join(f"{u['id']}({u['numbers']} nums, {(u['section'] or '')[:25]})" for u in cov["uncited_numeric_units"][:8]))
    if cov["sections_uncited"]:
        print("sections with no cited unit: " + "; ".join(s[:30] for s in cov["sections_uncited"][:12]))
    for r in chk.repairs[:6]:
        print(f"AUTO-REPAIR: {r['where']}: quote re-anchored {','.join(r['from'])} -> {r['to']}")
    if render_info.get("png_by") is None:
        print("WARNING: no PNG preview could be rendered; see run_report.render_log in result.json")
    if elapsed > 600:
        print(f"TIME GUARD: {elapsed:.0f}s of 900s used. result.json and all files are valid now. STOP: reply with a "
              f"5-line summary; at most one more quick fix of a listed ERROR if it takes a single edit.")
    elif errors:
        print("Fix ERRORs in the outline and run build again (1-2 rounds max).")
    elif status == "completed":
        print(f"DONE: status=completed ({elapsed:.0f}s used of 900s). If you have not yet done the one audit pass "
              f"(SKILL.md step 6: direction words vs signs, n/% vs tables, covariates vs footnotes, 'no difference' vs "
              f"numbers, abstract vs methods, captions vs text), do it now and rebuild once; otherwise STOP and reply. "
              f"Restructuring or polishing WARN lines is not needed.")
    else:
        print("No errors, but some checks FAIL (see above): fix only those, rebuild once, then stop.")


def make_report(model, title, hdr, lang, mode, s, cov, checklist, chk, files, rows, run_report, case, status):
    zh = lang == "zh"
    by = {n["id"]: n for n in model["nodes"]}
    L = []
    L.append(f"# {title}\n")
    L.append(("> 本文件为思维导图的说明与核验报告；导图本体见下方“文件”表。所有节点均标注来源段落与依据类型（事实/概括/推断）。\n" if zh else
              "> Companion report of the mind map: files, legend, evidence, gaps and checks. Every node carries its source locator and basis (fact/summary/inference).\n"))
    L.append(("## 1. 用途与范围\n" if zh else "## 1. Purpose and scope\n"))
    src = case.get("source") if isinstance(case.get("source"), dict) else {}
    L.append(f"- {'用途' if zh else 'Purpose'}: {hdr.get('purpose') or '-'}")
    L.append(f"- {'目标读者' if zh else 'Audience'}: {hdr.get('audience') or '-'}")
    L.append(f"- {'导图类型' if zh else 'Map type'}: {mode}")
    L.append(f"- {'材料' if zh else 'Material'}: {src.get('title') or '-'} {('DOI ' + src['doi']) if src.get('doi') else ''} (case {case.get('case_id', '-')})")
    L.append(f"- {'状态' if zh else 'Status'}: **{status}**\n")
    L.append("## 2. " + ("文件（可编辑源 + 渲染预览）" if zh else "Files (editable sources + rendered previews)") + "\n")
    desc = {"xmind": "XMind (含节点备注、来源标签、关系线)" if zh else "XMind (notes, source labels, relationships)",
            "mm": "FreeMind/Freeplane (属性、备注、带标签的关系箭头)" if zh else "FreeMind/Freeplane (attributes, notes, labelled arrowlinks)",
            "opml": "OPML 大纲 (幕布/OmniOutliner/Workflowy 等可导入)" if zh else "OPML outline (outliner apps)",
            "md": "Markdown 大纲 (markmap 可直接渲染)" if zh else "Markdown outline (markmap-ready)",
            "mermaid": "Mermaid mindmap 源码" if zh else "Mermaid mindmap source", "dot": "Graphviz DOT (含跨分支关系)" if zh else "Graphviz DOT (with cross-links)",
            "drawio": "draw.io (保留布局, 可拖拽编辑)" if zh else "draw.io (keeps layout, editable)",
            "svg": "矢量预览" if zh else "vector preview", "png": "位图预览" if zh else "raster preview", "pdf": "PDF 预览" + ("(多页: 全图+总览+分支)" if files.get("overview_svg") else "") if zh else "PDF preview",
            "overview_png": "两层总览" if zh else "2-level overview", "overview_svg": "两层总览(矢量)" if zh else "overview (vector)",
            "evidence_csv": "证据映射表 (节点/关系→段落→原文引文→核验结果)" if zh else "evidence map table",
            "json": "规范化模型 (节点/关系/证据/检查)" if zh else "canonical model", "outline_source": "导图源文本 (单一事实源; 改它后重建)" if zh else "outline source (single source of truth; edit and rebuild)",
            "report": "本报告" if zh else "this report", "report_docx": "本报告 Word 版" if zh else "this report as Word"}
    L.append("| file | " + ("说明" if zh else "what") + " |\n|---|---|")
    for k, f in files.items():
        L.append(f"| {f} | {desc.get(k, '')} |")
    L.append("")
    L.append("## 3. " + ("图例与定义" if zh else "Legend and definitions") + "\n")
    L.append(("- 依据类型: **事实(F)** = 原文逐字引文已由脚本核验; **概括(S)** = 对所引段落的归纳; **推断(I)** = 制图者推理, 虚线框, 附理由; **导航(N)** = 分类标题。\n"
              "- 角标 `P012 · 事实` = 来源段落 id · 依据类型; 红框 (!) = 引文未通过核验。\n"
              "- 跨分支关系为虚线箭头, 方向 A→B, 类型见下表; 点状虚线 = 推断关系。\n") if zh else
             ("- Basis: **F fact** = verbatim quote verified by script; **S summary** of cited passages; **I inference** (dashed, with reason); **N** navigation heading.\n"
              "- Badge `P012 · fact` = source id · basis; red border (!) = quote failed verification.\n- Cross-links are dashed arrows A→B; dotted = inferred.\n"))
    L.append("## 4. " + ("导图大纲（含来源）" if zh else "Map outline (with sources)") + "\n")
    L.append(mm_export.to_markdown(model, lang, title).split("---", 2)[-1].replace("\n# ", "\n### ").replace("\n## ", "\n#### "))
    L.append("## 5. " + ("证据映射" if zh else "Evidence map") + "\n")
    L.append("| " + " | ".join(["node/relation", "basis", "source", "quote (verbatim)", "check"]) + " |\n|---|---|---|---|---|")
    for r in rows:
        if r["item"] == "node" and r["basis"] == "N" and not r["source_id"]:
            continue
        q = (r["quote"] or "").replace("|", "/")
        q = q if len(q) < 160 else q[:157] + "..."
        L.append(f"| {r['label'].replace('|', '/')[:60]} | {r['basis']} | {r['source_id'] or '-'} | {q or '-'} | {r['verification']} |")
    L.append("")
    L.append("## 6. " + ("材料缺口、冲突与人工确认" if zh else "Gaps, conflicts and human confirmation") + "\n")
    if model["gaps"]:
        for g in model["gaps"]:
            L.append(f"- [{g['kind']}] {g['text']}" + (f" ({', '.join(e['source_id'] for e in g.get('evidence', []) if e.get('source_id'))})" if g.get("evidence") else ""))
    else:
        L.append("- " + ("（未记录缺口）" if zh else "(no gaps recorded)"))
    for c in model["confirms"]:
        L.append(("- [需人工确认] " if zh else "- [confirm] ") + c["text"])
    infer = [n for n in model["nodes"] if n.get("basis") == "I"]
    if infer:
        L.append(("- 推断节点（非原文陈述，需读者判断）: " if zh else "- Inference nodes (not stated in the source): ") + "; ".join(f"{n['label']}" for n in infer))
    L.append("")
    L.append("## 7. " + ("自动核验结果" if zh else "Automatic checks") + "\n")
    L.append("| check | result | detail |\n|---|---|---|")
    for c in checklist:
        L.append(f"| {c['check']} | {c['result']} | {c['detail']} |")
    L.append(f"\n- {'统计' if zh else 'Stats'}: {s['nodes']} nodes / {s['content_nodes']} content / depth {s['depth']} / {s['main_branches']} branches / {s['relations']} relations; "
             f"basis F={s['basis_counts']['F']} S={s['basis_counts']['S']} I={s['basis_counts']['I']} N={s['basis_counts']['N']}; "
             f"{'已核验引文节点' if zh else 'verified-quote nodes'} {s['nodes_with_verified_quote']}/{s['content_nodes']}; auto-repairs {s['auto_repairs']}")
    L.append(f"- {'材料覆盖' if zh else 'Material coverage'}: {cov['units_cited']}/{cov['units_total']} units cited; "
             f"{'未引用的章节' if zh else 'uncited sections'}: {', '.join(cov['sections_uncited'][:10]) or '-'}")
    rem = [f for f in chk.findings if f["severity"] in ("ERROR", "WARN")]
    if rem:
        L.append(f"- {'遗留问题' if zh else 'Open findings'} ({len(rem)}):")
        for f in rem[:30]:
            L.append(f"  - {f['severity']} [{f['code']}] {f.get('where') or ''} {f['message']}")
    L.append("\n## 8. " + ("修改记录" if zh else "Change log") + "\n")
    L.append(f"- build #{run_report['builds']}, {run_report['elapsed_s_since_init']} s since init; renderers {run_report['renderers']}")
    for r in chk.repairs:
        L.append(f"- auto-repair: {r['where']}: quote re-anchored from {','.join(r['from'])} to {r['to']}")
    for n in model["notes"]:
        L.append(f"- {n['text']}")
    for x in run_report["render_log"]:
        L.append(f"- render: {x}")
    L.append("\n## 9. " + ("如何继续编辑" if zh else "How to keep editing") + "\n")
    L.append(("修改 `map.outline.md`（每行一个节点: `- 标签 [角色](依据) {id} @来源 \"原文引文\"`），再运行 "
              "`python3 <skill>/scripts/mmtool.py build` 即可重新核验并重新生成全部格式；也可直接在 XMind/Freeplane/draw.io 中打开对应文件修改。" if zh else
              "Edit `map.outline.md` (one node per line: `- label [ROLE](BASIS) {id} @SOURCE \"quote\"`) and re-run `python3 <skill>/scripts/mmtool.py build`; or open the .xmind/.mm/.drawio directly."))
    return "\n".join(L) + "\n"


def write_docx(md, path):
    try:
        import docx
    except Exception:
        return False
    try:
        d = docx.Document()
        for ln in md.splitlines():
            if ln.startswith("|---"):
                continue
            m = re.match(r"^(#{1,4})\s+(.*)", ln)
            if m:
                d.add_heading(m.group(2), level=min(4, len(m.group(1))))
            elif ln.strip().startswith(("- ", "* ")):
                d.add_paragraph(ln.strip()[2:], style="List Bullet")
            elif ln.strip():
                d.add_paragraph(ln)
        d.save(path)
        return True
    except Exception:
        return False


def make_result(case, st, model, title, hdr, lang, s, cov, checklist, chk, files, rows, run_report, status, report_md):
    keys, oc = contract_keys(case)
    zh = lang == "zh"
    by = {n["id"]: n for n in model["nodes"]}
    outline_md = mm_export.to_markdown(model, lang, title)
    deliverable = {
        "type": "evidence-anchored mind map",
        "title": title, "purpose": hdr.get("purpose"), "audience": hdr.get("audience"), "map_type": hdr.get("mode") or st["mode"],
        "status": status,
        "editable_files": {k: f"/app/output/{v}" for k, v in files.items() if k in ("xmind", "mm", "opml", "md", "mermaid", "dot", "drawio", "outline_source", "json")},
        "previews": {k: f"/app/output/{v}" for k, v in files.items() if k in ("png", "pdf", "svg", "overview_png", "overview_svg")},
        "report": f"/app/output/{files.get('report')}",
        "stats": {k: v for k, v in s.items() if not k.startswith("_")},
        "outline_markdown": outline_md,
        "relations": [f"{by[r['a_id']]['label']} -[{r['type']}]-> {by[r['b_id']]['label']} ({','.join(e['source_id'] for e in r.get('evidence', []) if e.get('source_id')) or r.get('basis')})"
                      for r in model["relations"] if r.get("valid")],
        "legend": "basis F=verbatim-verified fact, S=summary of cited passages, I=inference (with reason), N=navigation heading; badge = source id",
    }
    facts = []
    for n in model["nodes"]:
        nums = numbers_in(n["label"])
        if nums or n.get("role") in ("K", "R", "D"):
            ev = [e for e in n.get("evidence", []) if e.get("source_id")]
            facts.append({"node_id": n["id"], "fact": n["label"], "numbers": nums, "role": n.get("role"),
                          "source_id": ev[0]["source_id"] if ev else None, "quote": ev[0].get("quote") if ev else None,
                          "verification": ev[0].get("match") if ev else "no_evidence",
                          "number_check": "FAIL" if any(f["code"] == "number_unsupported" and f"{{{n['id']}}}" in (f.get("where") or "") for f in chk.findings) else "PASS"})
    evmap = rows
    changes = [{"action": "built mind map from outline", "detail": f"build #{run_report['builds']}: {s['nodes']} nodes, {s['relations']} relations; status {status}"}]
    for r in chk.repairs:
        changes.append({"action": "auto re-anchored evidence", "detail": f"{r['where']}: {','.join(r['from'])} -> {r['to']}", "reason": "quote text found verbatim in another paragraph"})
    for n in model["notes"]:
        changes.append({"action": "note", "detail": n["text"]})
    confirm = [{"item": c["text"], "sources": [e["source_id"] for e in c.get("evidence", []) if e.get("source_id")]} for c in model["confirms"]]
    gaps = [{"kind": g["kind"], "item": g["text"], "sources": [e["source_id"] for e in g.get("evidence", []) if e.get("source_id")]} for g in model["gaps"]]
    open_f = [f"{f['severity']} [{f['code']}] {f.get('where') or ''} {f['message']}" for f in chk.findings if f["severity"] in ("ERROR", "WARN")]
    infer = [{"node_id": n["id"], "label": n["label"], "reason": n.get("note")} for n in model["nodes"] if n.get("basis") == "I"]
    uncertainty = {"material_gaps_and_conflicts": gaps, "human_confirmation": confirm, "inferences": infer,
                   "open_findings": open_f, "input_problems": st.get("problems")}
    changelog = {"changes": changes, "human_confirmation": confirm, "material_gaps_and_conflicts": gaps,
                 "unresolved": open_f, "inferences": infer}
    claims = [{"kind": {"F": "source_fact", "S": "summary", "I": "inference", "N": "structure"}.get(r["basis"], r["basis"]),
               "claim": r["label"], "evidence": r["quote"], "source_id": r["source_id"], "location": r["section"] or r["page"],
               "verification": r["verification"]} for r in rows if r["basis"] != "N"]
    res = {}
    for k in keys:
        kl = k.lower()
        if k == "case_id":
            res[k] = case.get("case_id", "UNKNOWN")
        elif kl == "status":
            spec = str(oc.get(k, ""))
            opts = re.findall(r"[a-z_]+", spec)
            want = "answered" if status == "completed" else "partial"
            res[k] = want if (not opts or want in opts) else (status if status in opts else opts[0])
        elif "deliverable" in kl or kl in ("result", "output", "product", "main_result") or "产物" in k:
            res[k] = deliverable
        elif "fact" in kl or "preserv" in kl:
            res[k] = facts
        elif "evidence" in kl or "source" in kl or "map" in kl:
            res[k] = evmap
        elif "claim" in kl:
            res[k] = claims
        elif "change" in kl or "log" in kl or "version" in kl or "edit" in kl:
            res[k] = changelog
        elif "uncert" in kl or "gap" in kl or "risk" in kl or "limit" in kl:
            res[k] = uncertainty
        else:
            res[k] = {"note": f"field '{k}' ({oc.get(k)}) is covered by the deliverable, evidence map and change log of this result",
                      "deliverable_ref": deliverable["report"]}
    res["case_id"] = case.get("case_id", "UNKNOWN")
    res["run_status"] = {"state": status, "skill": f"evidence-mindmap {VERSION}",
                         "note": ("all checks passed" if status == "completed" else "partial: see checks and uncertainty")}
    res["checks"] = checklist
    res["coverage"] = cov
    res["uncertainty"] = res.get("uncertainty") or uncertainty
    res["run_report"] = run_report
    return res


# ------------------------------------------------------------------------------------------------ demo

def cmd_demo(a):
    ex = os.path.join(HERE, "..", "examples", "synthetic")
    outd = os.path.abspath(a.dir)
    work, out = os.path.join(outd, "work"), os.path.join(outd, "output")
    ns = argparse.Namespace(case=os.path.join(ex, "case.json"), material=[], work=work, out=out, force=True)
    cmd_init(ns)
    import shutil
    shutil.copy(os.path.join(ex, "map.outline.md"), os.path.join(work, "map.outline.md"))
    cmd_build(argparse.Namespace(outline=os.path.join(work, "map.outline.md"), work=work, out=out, final=True))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    i = sp.add_parser("init")
    i.add_argument("--case", default="/input/case.json")
    i.add_argument("--material", action="append", help="extra material file/dir (default: case.json's folder)")
    i.add_argument("--work", default="/app/work")
    i.add_argument("--out", default="/app/output")
    i.add_argument("--force", action="store_true", help="overwrite an existing result.json skeleton")
    b = sp.add_parser("build")
    b.add_argument("--outline", default=None)
    b.add_argument("--work", default="/app/work")
    b.add_argument("--out", default="/app/output")
    b.add_argument("--final", action="store_true")
    d = sp.add_parser("demo")
    d.add_argument("dir")
    a = ap.parse_args()
    if a.cmd == "init":
        cmd_init(a)
    elif a.cmd == "build":
        a.outline = a.outline or os.path.join(a.work, "map.outline.md")
        cmd_build(a)
    else:
        cmd_demo(a)


if __name__ == "__main__":
    main()
