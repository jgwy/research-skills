#!/usr/bin/env python3
"""Step 1 of the results-discussion skill: inventory the case, extract a source-locked fact base, save an early result.

Usage: python3 rd_init.py [--case /input/case.json] [--work /app/work] [--out /app/output]

Writes (all under --work unless noted):
  rd_state.json          start time, case id, language, mode, contract keys
  text/<file>.txt        full extracted text with page markers (grep these)
  units.jsonl            text units with locators (file, page, block, section)
  facts.jsonl            every number in the materials with locator, unit, context and kind (p, n, CI, SD/SEM ...)
  figures.json           figure/table captions with error-bar semantics, n, tests, panels, gaps
  figvec.json            approximate values read from vector-drawn charts (when the PDF has them)
  tables/*.csv           tables detected in PDFs (PyMuPDF find_tables)
  refs.json              reference list entries (citable literature)
  digest.md              compact briefing to read next (bounded size)
  <out>/result.json      early, honest placeholder with case_id and every output_contract key (status in_progress)
Stdlib only; uses PyMuPDF (fitz), pdftotext, tesseract when present and degrades gracefully otherwise.
"""
import argparse
import csv
import io
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rd_common import (DEFAULT_CASE, elapsed_note, DEFAULT_OUT, DEFAULT_WORK, detect_language, norm_text, now,  # noqa: E402
                       parse_numbers, read_json, read_text, write_json, write_text)

try:
    import fitz  # PyMuPDF
except Exception:  # pragma: no cover
    fitz = None

from rd_extract import (CAPTION_RE, IMG_EXT, OCR_BUDGET_S, OCR_SKIPPED, REF_START_RE, SECTION_RE,  # noqa: E402
                        STAT_LINE_RE, TEXT_EXT, caption_info, discover_materials, extract_docx, extract_pdf,
                        extract_xlsx, flatten_case, kind_of, label_key, ocr_image, read_textfile, unit_after)
from rd_digest import clip, draft_findings, make_digest, write_chunked  # noqa: E402,F401
import casecontract as cc  # noqa: E402


def build(args):
    t0 = now()
    work, out = args.work, args.out
    os.makedirs(work, exist_ok=True)
    os.makedirs(out, exist_ok=True)
    os.makedirs(os.path.join(work, "text"), exist_ok=True)
    warnings = []
    case = read_json(args.case, None)
    if case is None:
        warnings.append(f"case file {args.case} missing or not valid JSON; continuing with files only")
        case = {}
    # shape-tolerant: dict / list / list of dicts / JSON schema / comma string / nested contracts; caseId spellings
    _cid, _cid_key = cc.case_id_info(case)
    case_id = _cid if _cid not in (None, "") else "UNKNOWN_CASE_ID"
    contract = cc.contract_dict(case)
    instr_parts = [str(case.get(k)) for k in ("task_instruction", "instruction", "task", "prompt", "requirements",
                                               "audience", "style", "format", "constraints") if case.get(k)]
    instruction = "\n".join(instr_parts)
    lang = detect_language(instruction or json.dumps(case, ensure_ascii=False)[:4000])
    # explicit language requests win; when both are named, the last mention (the case-specific clause) decides
    marks = [(m.start(), "en") for m in re.finditer(r"英文|英语|\bEnglish\b", instruction, re.I)]
    marks += [(m.start(), "zh") for m in re.finditer(r"中文|汉语|\bChinese\b", instruction, re.I)]
    if marks:
        lang = max(marks)[1]
    mode = "write"
    if re.search(r"(revis|rewrite|re-write|edit|polish|proofread)\w*\s+(the|this|a)?\s*(supplied |attached |existing )?draft|"
                 r"(\u4fee\u6539|\u6539\u5199|\u6da6\u8272|\u6821\u5bf9|\u4fee\u8ba2)[^\u3002]{0,12}(\u521d\u7a3f|\u8349\u7a3f|\u7a3f\u4ef6|\u6bb5\u843d)|"
                 r"(\u521d\u7a3f|\u8349\u7a3f)[^\u3002]{0,20}(\u4fee\u6539|\u6539\u5199|\u6da6\u8272)", instruction, re.I):
        mode = "revise"
    # -- early honest placeholder result.json (overwritten by rd_finalize.py)
    early = {"case_id": case_id}
    for k in contract:
        if cc._is_id(k):
            early[k] = case_id
        elif k != "case_id":
            early[k] = "PENDING: run in progress; see status"
    early.update({"status": "in_progress", "uncertainty": ["Run started; deliverable not yet written."],
                  "note": "Placeholder written at start by rd_init.py so a result exists even if the run is cut short."})
    res_path = os.path.join(out, "result.json")
    if not os.path.exists(res_path) or (read_json(res_path, {}) or {}).get("status") in (None, "in_progress"):
        write_json(res_path, early)

    # -- materials
    files = discover_materials(args.case, case)
    units = []
    tables = []
    inventory = []

    def add_units(fname, page, blocks, kind="text", pid=None, section=None):
        for bi, b in enumerate(blocks, 1):
            units.append({"uid": f"U{len(units) + 1:05d}", "file": fname, "page": page, "block": bi,
                          "text": norm_text(b), "kind": kind, "pid": pid, "psection": section})

    # paragraph-segmented material (material.json style: ids like X01-P003) via caseio
    json_done = set()
    try:
        import caseio
        cobj = caseio.Case(args.case)
        for pid in cobj.paragraph_order:
            para = cobj.paragraphs[pid]
            kind = str(para.get("kind") or "text").lower()
            if re.search(r"referen|bibliog|citation", str(para.get("path") or ""), re.I):
                kind = "reference"
            kind = ("reference" if "ref" in kind else "table" if "table" in kind else
                    "caption" if ("fig" in kind or "caption" in kind) else "text")
            add_units(para.get("file", "material.json"), para.get("page"), [para["text"]], kind=kind, pid=pid,
                      section=para.get("section"))
            json_done.add(os.path.basename(para.get("file", "")))
        for h in cobj.hash_checks:
            if h.get("status") != "ok":
                warnings.append(f"sha256 check {h.get('file')}: {h.get('status')}")
        for mref in cobj.missing_refs:
            warnings.append(f"case.json references a file that is not present: {mref.get('ref')} ({mref.get('field')})")
        organizer = cobj.organizer
    except Exception as e:  # noqa: BLE001
        warnings.append(f"caseio material loading failed: {e}")
        organizer = {k: v for k, v in case.items() if k.startswith("organizer")}

    for jp, txt in flatten_case(case):
        if jp in ("$.case_id",) or jp.startswith("$.output_contract"):
            continue
        add_units("case.json", None, [txt], kind="case:" + jp)
    for p in files:
        fname = os.path.basename(p)
        ext = os.path.splitext(p)[1].lower()
        size = os.path.getsize(p)
        entry = {"file": fname, "path": p, "bytes": size, "type": ext or "?"}
        if fname in json_done:
            entry["method"] = "paragraph ids (caseio)"
            entry["paragraphs"] = sum(1 for u in units if u["file"] == fname)
            inventory.append(entry)
            continue
        try:
            if ext == ".pdf":
                pages, tbs = extract_pdf(p, work, warnings)
                tables.extend(tbs)
                entry["pages"] = len(pages)
                entry["method"] = "pymupdf" if fitz is not None else "pdftotext"
                buf = []
                for pg, blocks in pages:
                    add_units(fname, pg, blocks)
                    buf.append(f"=== page {pg} ===\n" + "\n\n".join(blocks))
                write_text(os.path.join(work, "text", fname + ".txt"), "\n\n".join(buf))
            elif ext == ".docx":
                paras = extract_docx(p)
                add_units(fname, None, paras)
                entry["paragraphs"] = len(paras)
                write_text(os.path.join(work, "text", fname + ".txt"), "\n\n".join(paras))
            elif ext in (".xlsx", ".xlsm"):
                sheets = extract_xlsx(p, work)
                for sname, rows in sheets:
                    name = f"{os.path.splitext(fname)[0]}_{sname.replace('.xml', '')}.csv"
                    os.makedirs(os.path.join(work, "tables"), exist_ok=True)
                    with open(os.path.join(work, "tables", name), "w", newline="", encoding="utf-8") as f:
                        csv.writer(f).writerows(rows)
                    tables.append({"file": fname, "sheet": sname, "csv": f"tables/{name}", "rows": len(rows),
                                   "cols": max([len(r) for r in rows] or [0]),
                                   "head": [[c[:30] for c in r] for r in rows[:3]]})
                    add_units(fname, sname, [" | ".join(r) for r in rows], kind="table-row")
                entry["sheets"] = len(sheets)
            elif ext in IMG_EXT:
                txt = ocr_image(p)
                entry["ocr_chars"] = len(txt)
                if txt.strip():
                    add_units(fname, None, [b for b in re.split(r"\n\s*\n", txt) if b.strip()], kind="ocr")
                    write_text(os.path.join(work, "text", fname + ".ocr.txt"), txt)
                warnings.append(f"{fname}: image file. The model cannot see pixels; only OCR text "
                                f"({len(txt)} chars, two OCR layouts already run) is available. Do not re-run OCR, crop or "
                                f"digitise it. Values only visible in this figure: describe qualitatively, mark "
                                f"'from figure, to be confirmed' and list them for human confirmation.")
            elif ext in TEXT_EXT or size < 2_000_000:
                txt = read_textfile(p)
                if ext in (".csv", ".tsv"):
                    rows = list(csv.reader(io.StringIO(txt), delimiter="\t" if ext == ".tsv" else ","))
                    tables.append({"file": fname, "csv": p, "rows": len(rows), "cols": max([len(r) for r in rows] or [0]),
                                   "head": [[c[:30] for c in r] for r in rows[:3]]})
                    add_units(fname, None, [" | ".join(r) for r in rows], kind="table-row")
                else:
                    blocks = []
                    for b in re.split(r"\n\s*\n", txt):
                        lines = [ln for ln in b.split("\n") if ln.strip()]
                        if len(lines) > 1 and sum(bool(CAPTION_RE.match(ln)) for ln in lines) >= 2:
                            blocks.extend(lines)
                        elif b.strip():
                            blocks.append(b)
                    add_units(fname, None, blocks)
                write_text(os.path.join(work, "text", fname + ".txt"), txt)
            else:
                entry["skipped"] = "binary/unknown type"
        except Exception as e:  # noqa: BLE001
            entry["error"] = str(e)
            warnings.append(f"{fname}: extraction error {e}")
        inventory.append(entry)

    # -- sections, captions, references
    section = {}
    figures = {}
    refs = []
    in_refs = {}
    for u in units:
        f = u["file"]
        first = u["text"].strip().split("\n", 1)[0]
        m = SECTION_RE.match(first) if len(first) < 60 else None
        if m:
            section[f] = m.group("h").strip().lower()
            in_refs[f] = bool(re.match(r"references|bibliography|参考文献", section[f], re.I))
        u["section"] = (u.get("psection") or section.get(f, "") or "")
        if u["kind"] == "reference" or re.match(r"references|bibliography|参考文献", u["section"], re.I):
            mm = re.match(r"^\s*\[?(\d{1,3})(?:[\].]\s*|(?=[A-Z\u4e00-\u9fff]))", u["text"])
            refs.append({"rid": mm.group(1) if mm else (u.get("pid") or ""), "pid": u.get("pid"),
                         "text": (u["text"][mm.end():] if mm else u["text"]).strip()[:300], "loc": u.get("pid") or f})
            u["kind"] = "reference"
            continue
        if re.search(r"参考文献|references?\s*[:：(（]", u["text"], re.I):
            for mm in re.finditer(r"\[(\d{1,3})\]\s*([A-Z\u4e00-\u9fff][^\[]{10,300})", u["text"]):
                refs.append({"rid": mm.group(1), "pid": u.get("pid"), "text": mm.group(2).strip()[:300],
                             "loc": u.get("pid") or f})
        if in_refs.get(f):
            for line in re.split(r"\n(?=\s*(?:\[\d{1,3}\]|\d{1,3}\.\s))", u["text"]):
                mm = REF_START_RE.match(line)
                if mm or (refs and len(line) > 40):
                    refs.append({"rid": (mm.group(1) or mm.group(2)) if mm else "", "text": line.strip()[:300],
                                 "loc": f"{f} p{u['page']}" if u["page"] else f})
            u["kind"] = "reference"
            continue
        cm = CAPTION_RE.match(u["text"])
        if cm and len(u["text"]) > 12 and (u["kind"] in ("caption", "table") or len(u["text"]) < 1500
                                            or not u.get("pid")):
            key = label_key(cm.group("label"))
            entry = figures.setdefault(key, {"label": key, "caption": "", "locs": []})
            if not entry["caption"] or len(u["text"]) > len(entry["caption"]):
                entry["caption"] = u["text"][:1500]
            entry["locs"].append(u.get("pid") or (f"{f} p{u['page']}" if u["page"] else f))
            if u["kind"] == "table" or entry["label"].lower().startswith("table"):
                rows = [r.split(" | ") for r in u["text"].split("\n") if " | " in r]
                if len(rows) >= 2:
                    name = re.sub(r"\W+", "_", entry["label"]) + ".csv"
                    os.makedirs(os.path.join(work, "tables"), exist_ok=True)
                    with open(os.path.join(work, "tables", name), "w", newline="", encoding="utf-8") as fh:
                        csv.writer(fh).writerows(rows)
                    tables.append({"file": f, "pid": u.get("pid"), "csv": f"tables/{name}", "rows": len(rows),
                                   "cols": max(len(r) for r in rows), "head": [[c[:30] for c in r] for r in rows[:3]]})
            u["kind"] = "caption" if u["kind"] != "table" else "table"
    for key, e in figures.items():
        e.update(caption_info(e["caption"]))
        e["is_table"] = key.lower().startswith("table") or key.startswith("表") or key.startswith("附表")

    # -- facts
    facts = []
    label_num_re = re.compile(r"(?:Fig(?:ure)?s?\.?|Table|Supplementary|Suppl\.?|Ref\.?|图|表|附图|附表|文献)\s*S?$", re.I)
    for u in units:
        if u["kind"] == "reference":
            continue
        t = u["text"]
        for num in parse_numbers(t):
            before = t[max(0, num["start"] - 12):num["start"]]
            if label_num_re.search(before.rstrip()):
                continue
            if re.match(r"^\[\d", t[max(0, num["start"] - 1):num["end"] + 1]) and "]" in t[num["end"]:num["end"] + 3]:
                continue  # citation number [12]
            loc = u["file"]
            if u.get("pid"):
                loc = u["pid"]
            elif u["page"] is not None:
                loc += f" p{u['page']}"
            if u["kind"].startswith("case:"):
                loc = "case.json " + u["kind"][5:]
            elif u.get("pid"):
                pass
            elif u["kind"] == "table-row":
                loc += f" row{u['block']}"
            else:
                loc += f" blk{u['block']}"
            ctx = t[max(0, num["start"] - 90):num["end"] + 60].replace("\n", " ")
            facts.append({"fid": f"F{len(facts) + 1:05d}", "raw": num["raw"], "value": num["value"],
                          "decimals": num["decimals"], "unit": "%" if num["pct"] else unit_after(t, num["end"]),
                          "kinds": kind_of(t, num), "loc": loc, "uid": u["uid"], "section": u["section"],
                          "src_kind": ("draft" if re.search(r"draft|\u521d\u7a3f|\u8349\u7a3f", u["file"], re.I)
                                       else u["kind"].split(":")[0]), "context": ctx})
    # -- recompute descriptive statistics from raw data tables; cross-check reported differences
    gaps = []
    recomputed_md, conflicts = [], []
    try:
        import rd_stats
        stat_texts = [(u.get("pid") or u["file"], u["text"]) for u in units if u["kind"] not in ("reference", "table-row")]
        for t in tables:
            src = t["csv"] if os.path.isabs(t["csv"]) else os.path.join(work, t["csv"])
            try:
                with open(src, encoding="utf-8", errors="replace") as fh:
                    rows = list(csv.reader(fh, delimiter="\t" if src.endswith(".tsv") else ","))
            except OSError:
                continue
            if len(rows) < 4 or t.get("pid"):
                continue  # literal paper tables hold summary values already; recompute raw data only
            d = rd_stats.describe(rows)
            if not d or not d["stats"]:
                continue
            recomputed_md.append(rd_stats.to_markdown(d, t["file"]))
            for st in d["stats"]:
                for g, dd in st["groups"].items():
                    for key in ("mean", "sd", "sem", "median", "n", "missing", "diff_vs_ref", "pct_vs_ref"):
                        v = dd.get(key)
                        if v is None:
                            continue
                        facts.append({"fid": f"F{len(facts) + 1:05d}", "raw": rd_stats.fmt(v), "value": v,
                                      "decimals": 6, "unit": "", "kinds": ["computed", key],
                                      "loc": f"computed:{t['file']}[{d['group_col']}={g}].{st['column']}.{key}",
                                      "uid": None, "section": "recomputed", "src_kind": "computed",
                                      "context": f"{key} of {st['column']} in group {g} recomputed from {t['file']} "
                                                 f"(n={dd['n']}, missing={dd['missing']})"})
            conflicts += rd_stats.cross_check(d, stat_texts)
            conflicts += rd_stats.cross_check_tests(d, stat_texts)
            for tst in d.get("tests", []) + [{"column": f"{c['a']} ~ {c['b']}" + (f" [{c['group']}]" if c.get("group") else ""), "test": "Pearson r", "stat": c["r"],
                                               "n": c["n"]} for c in d.get("correlations", [])]:
                facts.append({"fid": f"F{len(facts) + 1:05d}", "raw": rd_stats.fmt(tst["stat"]), "value": tst["stat"],
                              "decimals": 6, "unit": "", "kinds": ["computed", "stat"],
                              "loc": f"computed:{t['file']}.{tst['column']}.{tst['test']}", "uid": None,
                              "section": "recomputed", "src_kind": "computed",
                              "context": f"{tst['test']} for {tst['column']} recomputed from {t['file']} (n={tst['n']})"})
    except Exception as e:  # noqa: BLE001
        warnings.append(f"recomputation skipped: {e}")
    if recomputed_md:
        write_text(os.path.join(work, "recomputed_stats.md"), "\n\n".join(recomputed_md))
    for c in [c for c in conflicts if c.get("kind") == "test"]:
        gaps.append(f"CONFLICT {c['loc']}: {c['column']} {c['pair']} reported {c['reported']} but recomputed from the raw "
                    f"rows {c['recomputed']} (n={c['n_a']}). Report the reported value with its source, state the "
                    "discrepancy, do not base a conclusion on either value alone, list for author confirmation."
                    + (c.get("flip") or ""))
    for c in [c for c in conflicts if c.get("kind") != "test"]:
        gaps.append(f"CONFLICT {c['loc']}: {c['column']} {c['pair']} reported mean difference {c['reported']} but raw data "
                    f"give {c['recomputed']} (n={c['n_a']}/{c['n_b']}, missing={c['missing_a']}/{c['missing_b']}). "
                    "Report the reported value with its source, state the discrepancy, list for author confirmation.")
    write_json(os.path.join(work, "conflicts.json"), conflicts)
    with open(os.path.join(work, "facts.jsonl"), "w", encoding="utf-8") as f:
        for x in facts:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
    with open(os.path.join(work, "units.jsonl"), "w", encoding="utf-8") as f:
        for u in units:
            f.write(json.dumps(u, ensure_ascii=False) + "\n")

    # -- vector chart readout
    figvec = []
    try:
        from rd_figvec import read_pdf_charts
        for p in files:
            if p.lower().endswith(".pdf") and fitz is not None:
                figvec.extend(read_pdf_charts(p))
    except Exception as e:  # noqa: BLE001
        warnings.append(f"vector chart readout skipped: {e}")
    write_json(os.path.join(work, "figvec.json"), figvec)

    # full material with ids, one file the model can read in one call (references compacted at the end)
    mlines, last_sec = [], None
    for u in units:
        if u["kind"] == "reference" or u["kind"].startswith("case:"):
            continue
        if u["section"] != last_sec:
            mlines.append(f"\n## [{u['file']}] {u['section'] or ''}".rstrip())
            last_sec = u["section"]
        loc = u.get("pid") or (u["file"] + (f" p{u['page']}" if u["page"] is not None else "") + f" b{u['block']}")
        mlines.append(f"[{loc}] ({u['kind']}) {u['text']}")
    if refs:
        mlines.append("\n## References (citable)")
        mlines += [f"[{r['rid']}] ({r['loc']}) {clip(r['text'], 200)}" for r in refs]
    material_parts = write_chunked(os.path.join(work, "material.md"), "\n".join(mlines))
    write_json(os.path.join(work, "figures.json"), list(figures.values()))
    write_json(os.path.join(work, "refs.json"), refs)
    write_json(os.path.join(work, "tables.json"), tables)

    if OCR_SKIPPED:
        warnings.append(f"OCR time budget ({OCR_BUDGET_S:.0f} s) used up; not OCR'd: {', '.join(OCR_SKIPPED[:12])}. "
                        "Run tesseract on a specific file only if its text is needed.")
    # -- source-consistency scan (scope, missing captions, impossible/swapped statistics, n, duplicated rows)
    scope, checks = [], []
    try:
        import rd_consistency
        scope, checks = rd_consistency.scan(units, figures, instruction, case, os.path.dirname(os.path.abspath(args.case)))
    except Exception as e:  # noqa: BLE001
        warnings.append(f"consistency scan skipped: {e}")
    write_json(os.path.join(work, "consistency.json"), {"scope": scope, "issues": checks})
    for c in checks:
        gaps.append(f"CHECK {c['code']} [{c['loc']}]: {c['msg']}")
    # -- gaps (figure-level gaps only for the figures in scope, when the instruction names any)
    figs_scoped = [e for e in figures.values() if not scope or e["label"] in scope]
    undef = [e["label"] for e in figs_scoped if not e["is_table"] and e["errbar_mentioned_undefined"]]
    no_n = [e["label"] for e in figs_scoped if not e["is_table"] and not e["n"] and not e.get("caption_missing")]
    no_test = [e["label"] for e in figs_scoped if not e["is_table"] and not e["tests"] and not e["sig_markers"]
               and not e.get("caption_missing")]
    if undef:
        gaps.append(f"{', '.join(undef)}: caption mentions error bars/\u00b1 but does not say SD, SEM or CI -> do not name "
                    "the spread type in the text; list for author confirmation.")
    if no_n:
        gaps.append(f"{', '.join(no_n)}: no n in the caption -> take n from Methods/text (cite that paragraph) or flag.")
    if no_test:
        gaps.append(f"{', '.join(no_test)}: no statistical test or significance marker in the caption -> differences are "
                    "descriptive only unless a test is reported elsewhere (search the Methods/statistics paragraphs).")
    stat_units = [u for u in units if u["kind"] != "reference" and STAT_LINE_RE.search(u["text"])]
    if not stat_units:
        gaps.append("No statistical statements (p, CI, n, SD/SEM) found anywhere in the materials: every comparison must be "
                    "written as descriptive, and the absence of tests reported as a limitation.")
    if not files and len(units) <= 3:
        gaps.append("No material files found besides case.json: the deliverable can only use what case.json states.")

    state = {"t0": t0, "case_id": case_id, "lang": lang, "mode": mode, "contract_keys": list(contract.keys()),
             "case_path": os.path.abspath(args.case), "work": os.path.abspath(work), "out": os.path.abspath(out),
             "files": [i["file"] for i in inventory], "n_facts": len(facts), "n_units": len(units),
             "n_figures": len(figures), "n_refs": len(refs), "warnings": warnings, "gaps": gaps,
             "scope": scope, "checks": checks}
    prev = read_json(os.path.join(work, "rd_state.json"), {}) or {}
    if prev.get("t0") and prev.get("case_id") == case_id and now() - prev["t0"] < 900:
        state["t0"] = prev["t0"]  # a rerun keeps the original clock
    write_json(os.path.join(work, "rd_state.json"), state)
    start_watchdog(work, out)
    try:
        write_json(os.path.join(work, "findings_draft.json"),
                   {"design": "", "alpha": 0.05, "findings": draft_findings(units, figures),
                    "discussion_points": [], "limitations": [], "human_confirmation": []})
    except Exception as e:  # noqa: BLE001
        warnings.append(f"findings draft skipped: {e}")
    digest = make_digest(case, case_id, contract, instruction, lang, mode, inventory, figures, tables, figvec,
                         stat_units, refs, facts, warnings, gaps, units, work)
    digest_parts = write_chunked(os.path.join(work, "digest.md"), digest)
    print(f"rd_init: case_id={case_id} lang={lang} mode={mode} files={len(files)} units={len(units)} facts={len(facts)} "
          f"figures/tables={len(figures)} vector-charts={len(figvec)} refs={len(refs)} gaps={len(gaps)} "
          f"({now() - t0:.1f}s)")
    print("Next (ONE step, one read call per file, all in parallel): " + ", ".join(digest_parts))
    print(f"Full material with paragraph ids ({len(material_parts)} part(s)): do not read them all; at most one "
          f"targeted grep, e.g. grep -n 'KEYWORD' {os.path.join(work, 'material*.md')}")
    print("Then write work/findings.json and run rd_ledger.py in one bash call. " + elapsed_note(work))


def start_watchdog(work, out):
    """Launch rd_watchdog.py detached (once per work dir) so a deadline kill never leaves only a placeholder."""
    pidf = os.path.join(work, "watchdog.pid")
    try:
        pid = int(read_text(pidf).strip() or 0)
        if pid:
            os.kill(pid, 0)
            return
    except (ValueError, OSError):
        pass
    if os.environ.get("RD_NO_WATCHDOG"):
        return
    try:
        p = subprocess.Popen([sys.executable, "-B", os.path.join(os.path.dirname(os.path.abspath(__file__)), "rd_watchdog.py"),
                              "--work", work, "--out", out], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)
        write_text(pidf, str(p.pid))
    except OSError:
        pass



def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--case", default=DEFAULT_CASE)
    ap.add_argument("--work", default=DEFAULT_WORK)
    ap.add_argument("--out", default=DEFAULT_OUT)
    build(ap.parse_args())


if __name__ == "__main__":
    main()
