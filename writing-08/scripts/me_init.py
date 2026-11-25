#!/usr/bin/env python3
"""Step 1 of the methods-experiments skill: inventory the case, extract every element source, align parameters across
configs/logs/notes/paper, scan coverage of the six method elements, save an early result.json, write the digest.

Usage: python3 -B me_init.py [--case /input/case.json] [--work /app/work] [--out /app/output]

Writes (under --work unless noted):
  me_state.json        start time, case id, language, mode, contract keys, gaps, warnings
  units.jsonl          every source unit with its locator: paragraph id (C01-P012), file:L<line>, file p<page>
  facts.jsonl          every number in the materials with locator and context (the number audit uses it)
  params.json          parameter candidates from configs, logs, code, notes and prose (name, value, scope, locator)
  align.json           cross-source CONFLICTS, agreements and prose values that match no config value
  coverage.json        six-element checklist: found (locators) / mentioned without value / NOT FOUND (+ question)
  elements_draft.json  starting point for work/elements.json (parameters pre-filled from configs/logs)
  digest.md (+ digest_02.md ...)  the briefing to read next (each part fits one read call)
  <out>/result.json    early honest placeholder (status in_progress) with case_id and every output_contract key
"""
import argparse
import csv
import io
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from me_common import (DEFAULT_CASE, DEFAULT_OUT, DEFAULT_WORK, SKILL_DIR, detect_language, elapsed_note,  # noqa: E402
                       norm_text, now, parse_numbers, read_json, read_text, write_json, write_text)
from me_extract import (IMG_EXT, discover_materials, extract_docx, extract_pdf, extract_xlsx, kind_of,  # noqa: E402
                        ocr_image, read_textfile, unit_after)
import me_params  # noqa: E402

CHUNK = 7000  # every digest part must fit one read (8192 chars)
METHOD_SEC = re.compile(r"method|material|experiment|procedure|protocol|setup|set-up|implementation|dataset|data set|"
                        r"data collection|statistic|analysis|participant|patient|subject|design|sample|measure|"
                        r"preprocess|training|evaluation|intervention|randomi|blind|eligib|criteria|ethic|regist|"
                        r"instrument|apparatus|simulation|model|hyperparameter|方法|材料|实验|数据|统计|样本|设计|测量|"
                        r"评价|干预|随机|伦理|仪器|模型|训练", re.I)
NON_METHOD_SEC = re.compile(r"^(abstract|introduction|background|related work|results?|discussion|conclusions?|"
                            r"acknowledg|references|author|funding|competing|摘要|引言|背景|结果|讨论|结论|致谢|参考文献)", re.I)
LINE_FILE = re.compile(r"\.(ya?ml|ini|cfg|toml|conf|env|json|py|sh|bash|r|m|jl|log|txt|md|csv|properties|ipynb)$", re.I)
DRAFT_RE = re.compile(r"draft|初稿|草稿|manuscript|methods?[-_ ]?(?:section|text)", re.I)


def write_chunked(path, text, limit=CHUNK):
    import glob
    stem, ext = os.path.splitext(path)
    for old in glob.glob(stem + "_[0-9][0-9]" + ext):
        os.remove(old)
    lines = []
    for ln in text.split("\n"):
        while len(ln) > limit - 300:
            lines.append(ln[:limit - 300])
            ln = ln[limit - 300:]
        lines.append(ln)
    parts, cur = [], ""
    for ln in lines:
        if cur and len(cur) + len(ln) + 1 > limit - 300:
            parts.append(cur)
            cur = ""
        cur += ln + "\n"
    if cur.strip() or not parts:
        parts.append(cur)
    names = [path] + [f"{stem}_{i:02d}{ext}" for i in range(2, len(parts) + 1)]
    for i, (nm, body) in enumerate(zip(names, parts)):
        if len(parts) > 1:
            body += (f"\n[part {i + 1}/{len(parts)}; CONTINUED in {os.path.basename(names[i + 1])}]\n"
                     if i + 1 < len(parts) else f"\n[part {i + 1}/{len(parts)}; end]\n")
        write_text(nm, body)
    return names


def clip(s, n):
    s = re.sub(r"\s+", " ", str(s))
    return s if len(s) <= n else s[:n] + " ..."


def detect_lang(case, instruction):
    lang = detect_language(instruction or json.dumps(case, ensure_ascii=False)[:4000])
    marks = [(m.start(), "en") for m in re.finditer(r"英文|英语|\bEnglish\b", instruction, re.I)]
    marks += [(m.start(), "zh") for m in re.finditer(r"中文|汉语|\bChinese\b", instruction, re.I)]
    if marks:
        lang = max(marks)[1]
    return lang


def length_target(instruction):
    m = re.search(r"(\d{3,5})\s*[-–~至到]\s*(\d{3,5})\s*(字|汉字|words?|词)", instruction, re.I)
    if m:
        return {"min": int(m.group(1)), "max": int(m.group(2)), "unit": "words" if re.match(r"word|词", m.group(3), re.I) else "zh_chars"}
    m = re.search(r"(?:约|大约|about|around|approximately|~)\s*(\d{3,5})\s*(字|汉字|words?|词)", instruction, re.I)
    if m:
        t = int(m.group(1))
        return {"min": int(t * 0.85), "max": int(t * 1.15), "unit": "words" if re.match(r"word|词", m.group(2), re.I) else "zh_chars"}
    return None


MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                       "september", "october", "november", "december"], 1)}
MON = r"(January|February|March|April|May|June|July|August|September|October|November|December)"
COUNT_RE = re.compile(r"(?<![\w.])(\d[\d,]*)\s+(?:[a-z-]+\s+){0,2}?(patients|participants|subjects|volunteers|samples|"
                      r"specimens|articles|documents|images|examples|instances|sentences|paragraphs|records|mice|rats|animals|"
                      r"cells|replicates|repetitions|runs|seeds|sessions|weeks|days|months|epochs|folds|languages|classes|"
                      r"cases|controls|sites|centers|centres|hospitals)\b|(\d[\d,]*)\s*(例|名|人|只|次|周|天|轮|组|个样本)", re.I)


def find_dates(text):
    """(iso, raw) for dates in prose: '14 June 2019', 'April 3, 2018', 'February 2 and April 3, 2018', ISO, Chinese."""
    out = []
    for m in re.finditer(r"\b(\d{1,2})\s+" + MON + r",?\s+((?:19|20)\d{2})", text, re.I):
        out.append((f"{m.group(3)}-{MONTHS[m.group(2).lower()]:02d}-{int(m.group(1)):02d}", m.group(0)))
    for m in re.finditer(MON + r"\s+(\d{1,2})(?:\s*(?:and|to|-|–)\s*" + MON + r"?\s*(\d{1,2}))?,?\s+((?:19|20)\d{2})", text, re.I):
        y = m.group(5)
        out.append((f"{y}-{MONTHS[m.group(1).lower()]:02d}-{int(m.group(2)):02d}", m.group(0)))
        if m.group(4):
            mon2 = m.group(3) or m.group(1)
            out.append((f"{y}-{MONTHS[mon2.lower()]:02d}-{int(m.group(4)):02d}", m.group(0)))
    for m in re.finditer(r"\b((?:19|20)\d{2})[-/.](\d{1,2})[-/.](\d{1,2})\b", text):
        out.append((f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}", m.group(0)))
    for m in re.finditer(r"((?:19|20)\d{2})\s*年\s*(\d{1,2})\s*月(?:\s*(\d{1,2})\s*日)?", text):
        out.append((f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3) or 1):02d}", m.group(0)))
    return out


def table_sums(units, facts):
    """Column sums of numeric table columns, compared with totals stated elsewhere (computed, for the agent to check)."""
    out = []
    for u in units:
        if u["kind"] != "table":
            continue
        rows = [r.split(" | ") for r in u["text"].split("\n") if " | " in r]
        if len(rows) < 4:
            continue
        label = re.match(r"^\s*((?:Table|表)\s*S?\d+)", u["text"], re.I)
        label = label.group(1) if label else u["loc"]
        width = max(len(r) for r in rows)
        numeric = lambda c: bool(re.fullmatch(r"[-+]?[\d,]+(?:\.\d+)?|N/?A|-", c.strip()))
        hdrs = []
        for r in rows[:3]:
            if sum(1 for c in r if numeric(c)) == 0:
                hdrs.append(r)
            else:
                break
        labels = [""] * width
        for h in hdrs:
            if len(h) == width:
                labels = [(labels[i] + " / " + h[i]).strip(" /") for i in range(width)]
            elif len(h) > 1 and (width - 1) % (len(h) - 1) == 0:
                span = (width - 1) // (len(h) - 1)
                for i in range(1, width):
                    labels[i] = (labels[i] + " / " + h[1 + (i - 1) // span]).strip(" /")
            elif len(h) == width - 1:
                for i in range(1, width):
                    labels[i] = (labels[i] + " / " + h[i - 1]).strip(" /")
        for ci in range(1, width):
            col = labels[ci] or f"col{ci + 1}"
            if re.search(r"average|mean|avg|median|ratio|rate|percent|%|\bSD\b|std|length|tokens|score|F1|accuracy|"
                         r"平均|均值|中位|比例|率|得分", col, re.I):
                continue
            vals, skip = [], False
            for r in rows[len(hdrs):]:
                if ci >= len(r) or re.search(r"total|overall|sum|合计|总计", r[0], re.I):
                    continue
                c = r[ci].strip().replace(",", "")
                if re.fullmatch(r"\d+", c):
                    vals.append(int(c))
                elif re.fullmatch(r"\d+\.\d+", c):
                    skip = True
            if skip or len(vals) < 3 or sum(vals) < 20:
                continue
            tot = sum(vals)
            totalish = re.compile(r"total|size|number|set|examples|samples|participants|patients|subjects|instances|sum|"
                                  r"n\s*=|合计|总|例|样本|数量", re.I)
            exact = [f["loc"] for f in facts if f.get("value") == tot and f["loc"] != u["loc"]][:3]
            near = sorted(((abs(f["value"] - tot), f) for f in facts if isinstance(f.get("value"), (int, float))
                           and f["loc"] != u["loc"] and 0 < abs(f["value"] - tot) <= 0.02 * tot and f["value"] >= 20
                           and f.get("decimals", 0) == 0 and totalish.search(f.get("context", ""))), key=lambda x: x[0])[:2]
            if not exact and not near:
                continue
            note = (f"matches the value stated at {', '.join(exact)}" if exact else
                    "; ".join(f"close to {f['raw']} at {f['loc']} (diff {f['value'] - tot:+g}) - CHECK" for _, f in near))
            out.append(f"{label} column '{col}' (n={len(vals)} rows) sums to {tot:,}: {note}")
    return out


def build(a):
    t0 = now()
    work, out = a.work, a.out
    for d in (work, out, os.path.join(work, "text"), os.path.join(work, "sections")):
        os.makedirs(d, exist_ok=True)
    warnings, gaps = [], []
    case = read_json(a.case, None)
    if case is None:
        warnings.append(f"case file {a.case} missing or not valid JSON; continuing with the files found")
        case = {}
    case_id = case.get("case_id") or case.get("id") or "UNKNOWN_CASE_ID"
    contract = case.get("output_contract") or {}
    if isinstance(contract, list):
        contract = {str(k): "" for k in contract}
    if not isinstance(contract, dict):
        contract = {}
    instruction = "\n".join(str(case.get(k)) for k in ("task_instruction", "instruction", "task", "prompt", "requirements",
                                                         "audience", "style", "format", "constraints") if case.get(k))
    lang = detect_lang(case, instruction)
    # early placeholder result.json
    early = {"case_id": case_id}
    for k in contract:
        if k != "case_id":
            early[k] = "PENDING: run in progress; see status"
    early.update({"status": "in_progress", "uncertainty": ["Run started; deliverable not yet written."],
                  "note": "Placeholder written by me_init.py so that a result exists even if the run is cut short."})
    rp = os.path.join(out, "result.json")
    if not os.path.exists(rp) or (read_json(rp, {}) or {}).get("status") in (None, "in_progress"):
        write_json(rp, early)

    files = discover_materials(a.case, case)
    units, params, inventory, file_texts = [], [], [], {}

    def add_unit(fname, loc, text, kind, section=None, pid=None):
        units.append({"uid": f"U{len(units) + 1:05d}", "file": fname, "loc": loc, "text": norm_text(text), "kind": kind,
                      "section": section or "", "pid": pid})

    # paragraph-segmented material via caseio (material.json style)
    json_done = set()
    organizer = {}
    try:
        import caseio
        cobj = caseio.Case(a.case)
        for pid in cobj.paragraph_order:
            para = cobj.paragraphs[pid]
            kind = str(para.get("kind") or "text").lower()
            if re.search(r"referen|bibliog", str(para.get("path") or "") + kind, re.I):
                kind = "reference"
            kind = ("reference" if "ref" in kind else "table" if "table" in kind else
                    "caption" if ("fig" in kind or "caption" in kind) else "text")
            add_unit(para.get("file", "material.json"), pid, para["text"], kind, para.get("section"), pid)
            json_done.add(os.path.basename(para.get("file", "")))
        for h in cobj.hash_checks:
            if h.get("status") != "ok":
                warnings.append(f"sha256 check {h.get('file')}: {h.get('status')}")
        for mref in cobj.missing_refs:
            if re.search(r"evaluat|scor|grad|anchor|rubric", str(mref.get("field")) + str(mref.get("ref")), re.I):
                continue
            gaps.append(f"MISSING FILE: case.json names '{mref.get('ref')}' ({mref.get('field')}) but it is not in the "
                        "input: say so in the text and list it for the author; do not reconstruct its content.")
        organizer = cobj.organizer or {}
    except Exception as e:  # noqa: BLE001
        warnings.append(f"caseio material loading failed: {e}")
    mode = "write"
    draft_files = []
    for p in files:
        fname = os.path.basename(p)
        ext = os.path.splitext(p)[1].lower()
        if fname.lower() in ("task.md", "task_md.md", "instruction.md") and not re.search(re.escape(fname), json.dumps(case, ensure_ascii=False)):
            continue  # the task statement, not case material (the instruction is already in the digest)
        entry = {"file": fname, "bytes": os.path.getsize(p), "type": ext or "?"}
        if fname in json_done:
            entry["method"] = "paragraph ids"
            entry["units"] = sum(1 for u in units if u["file"] == fname)
            inventory.append(entry)
            continue
        try:
            if ext == ".pdf":
                pages, _t = extract_pdf(p, work, warnings)
                buf = []
                for pg, blocks in pages:
                    for bi, b in enumerate(blocks, 1):
                        add_unit(fname, f"{fname} p{pg} b{bi}", b, "text")
                    buf.append(f"=== page {pg} ===\n" + "\n\n".join(blocks))
                write_text(os.path.join(work, "text", fname + ".txt"), "\n\n".join(buf))
                entry["pages"] = len(pages)
            elif ext == ".docx":
                paras = extract_docx(p)
                for i, b in enumerate(paras, 1):
                    add_unit(fname, f"{fname} ¶{i}", b, "draft" if DRAFT_RE.search(fname) else "text")
                file_texts[fname] = "\n".join(f"[{fname} ¶{i}] {b}" for i, b in enumerate(paras, 1))
                entry["paragraphs"] = len(paras)
            elif ext in (".xlsx", ".xlsm"):
                for sname, rows in extract_xlsx(p, work):
                    for ri, r in enumerate(rows, 1):
                        add_unit(fname, f"{fname}[{sname}]:R{ri}", " | ".join(r), "table-row")
                    file_texts[f"{fname}[{sname}]"] = "\n".join(f"R{ri}: " + " | ".join(r) for ri, r in enumerate(rows[:60], 1))
            elif ext in IMG_EXT:
                txt = ocr_image(p)
                entry["ocr_chars"] = len(txt)
                if txt.strip():
                    add_unit(fname, f"{fname} (OCR)", txt, "ocr")
                warnings.append(f"{fname}: image; only OCR text ({len(txt)} chars) is available. Values visible only in "
                                "the image must be marked 'from figure, to be confirmed'.")
            elif ext == ".ipynb":
                nb = read_json(p, {}) or {}
                lines = []
                for ci, cell in enumerate(nb.get("cells", []), 1):
                    src = "".join(cell.get("source", [])) if isinstance(cell.get("source"), list) else str(cell.get("source", ""))
                    for li, ln in enumerate(src.splitlines(), 1):
                        if ln.strip():
                            add_unit(fname, f"{fname}:c{ci}L{li}", ln, "code")
                            lines.append(f"c{ci}L{li}: {ln}")
                    params.extend(me_params.extract_params(fname, src, "code"))
                file_texts[fname] = "\n".join(lines)
            elif LINE_FILE.search(fname) or os.path.getsize(p) < 1_000_000:
                txt = read_textfile(p)
                is_draft = bool(DRAFT_RE.search(fname))
                if is_draft:
                    draft_files.append(fname)
                    mode = "revise"
                if ext in (".csv", ".tsv"):
                    rows = list(csv.reader(io.StringIO(txt), delimiter="\t" if ext == ".tsv" else ","))
                    for ri, r in enumerate(rows, 1):
                        add_unit(fname, f"{fname}:R{ri}", " | ".join(r), "table-row")
                    file_texts[fname] = "\n".join(f"R{ri}: " + " | ".join(r) for ri, r in enumerate(rows[:60], 1)) + \
                        (f"\n... {len(rows) - 60} more rows" if len(rows) > 60 else "")
                    entry["rows"] = len(rows)
                else:
                    kind = "draft" if is_draft else ("config" if re.search(r"\.(ya?ml|ini|cfg|toml|conf|env|json)$", fname, re.I)
                                                     else "code" if re.search(r"\.(py|sh|bash|r|m|jl)$", fname, re.I) else "note")
                    numbered = []
                    for li, ln in enumerate(txt.splitlines(), 1):
                        if ln.strip():
                            add_unit(fname, f"{fname}:L{li}", ln, kind)
                            numbered.append(f"L{li}: {ln}")
                    file_texts[fname] = "\n".join(numbered)
                    if not is_draft:
                        params.extend(me_params.extract_params(fname, txt))
                    entry["lines"] = len(numbered)
                    entry["kind"] = kind
            else:
                entry["skipped"] = "binary/unknown type"
        except Exception as e:  # noqa: BLE001
            entry["error"] = str(e)
            warnings.append(f"{fname}: extraction error {e}")
        inventory.append(entry)
    if re.search(r"(改写|修改|润色|修订|revise|rewrite|edit)[^。.]{0,30}(初稿|草稿|draft)|(初稿|草稿|draft)[^。.]{0,30}(改写|修改|revis)",
                 instruction, re.I):
        mode = "revise"
    # prose parameters from paper paragraphs
    for u in units:
        if u["pid"] and u["kind"] in ("text", "table") and not NON_METHOD_SEC.match(u["section"] or ""):
            params.extend(me_params.extract_text(u["file"], u["text"], pid=u["pid"]))
    conflicts, agreements, unmatched = me_params.align(params)

    # facts (numbers with locators) for the number audit
    facts = []
    label_num = re.compile(r"(?:Fig(?:ure)?s?\.?|Table|Eq\.?|Ref\.?|图|表|式|文献)\s*S?$", re.I)
    for u in units:
        if u["kind"] in ("reference", "draft"):
            continue
        t = u["text"]
        seen_n = set()
        glued = re.sub(r"(?<=[A-Za-z\[\]{}=])(?=\d)", " ", t)  # formulas: 'x2.500g/cm3=a[1234ABC]'
        for n in parse_numbers(t) + (parse_numbers(glued) if glued != t else []):
            if (n["raw"], n["value"]) in seen_n:
                continue
            seen_n.add((n["raw"], n["value"]))
            if label_num.search(t[max(0, n["start"] - 10):n["start"]].rstrip()):
                continue
            facts.append({"fid": f"F{len(facts) + 1:05d}", "raw": n["raw"], "value": n["value"], "decimals": n["decimals"],
                          "unit": "%" if n["pct"] else unit_after(t, n["end"]), "kinds": kind_of(t, n), "loc": u["loc"],
                          "uid": u["uid"], "src_kind": u["kind"],
                          "context": t[max(0, n["start"] - 90):n["end"] + 60].replace("\n", " ")})
    for jp, val in flatten_case(case):
        for n in parse_numbers(val):
            facts.append({"fid": f"F{len(facts) + 1:05d}", "raw": n["raw"], "value": n["value"], "decimals": n["decimals"],
                          "unit": "", "kinds": [], "loc": "case.json " + jp, "uid": None, "src_kind": "case",
                          "context": val[max(0, n["start"] - 60):n["end"] + 40]})
    with open(os.path.join(work, "facts.jsonl"), "w", encoding="utf-8") as f:
        for x in facts:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
    with open(os.path.join(work, "units.jsonl"), "w", encoding="utf-8") as f:
        for u in units:
            f.write(json.dumps(u, ensure_ascii=False) + "\n")
    write_json(os.path.join(work, "params.json"), params)
    write_json(os.path.join(work, "align.json"), {"conflicts": conflicts, "agreements": agreements, "unmatched_prose": unmatched})

    # coverage of the six elements
    ck = read_json(os.path.join(SKILL_DIR, "templates", "checklists.json"), {}) or {}
    src_units = [u for u in units if u["kind"] not in ("reference", "draft")]
    method_units = [u for u in src_units if (u["pid"] and METHOD_SEC.search(u["section"] or "") and not NON_METHOD_SEC.match(u["section"] or ""))
                    or not u["pid"]]
    alltext = "\n".join(u["text"] for u in src_units)
    profiles = ["general"]
    for prof, rx in (ck.get("profile_triggers") or {}).items():
        if len(re.findall(rx, alltext, re.I)) >= 4:
            profiles.append(prof)
    coverage = []
    for it in ck.get("items", []):
        if it.get("profile") not in profiles:
            continue
        rx = re.compile(it["regex"], re.I)
        hits = [u for u in method_units if rx.search(u["text"])] or [u for u in src_units if rx.search(u["text"])]
        status = "found" if hits else "NOT FOUND"
        if hits and it.get("value_regex"):
            vr = re.compile(it["value_regex"], re.I)
            if not any(vr.search(u["text"]) for u in hits):
                status = "mentioned, no value"
        coverage.append({"id": it["id"], "category": it["category"], "item": it["zh"] if lang == "zh" else it["en"],
                         "status": status, "locs": [u["loc"] for u in hits[:4]],
                         "question": it["q_zh"] if lang == "zh" else it["q_en"]})
    write_json(os.path.join(work, "coverage.json"), {"profiles": profiles, "items": coverage,
                                                      "categories": ck.get("categories", {})})
    for c in conflicts:
        gaps.append(f"CONFLICT {c['param']}: {c['a_value']} ({c['a_loc']}; {c['a_scope']}) vs {c['b_value']} ({c['b_loc']}; "
                    f"{c['b_scope']}). Do not pick one silently: state both with sources and ask the author.")
    for u in unmatched:
        gaps.append(f"CHECK {u['param']}: prose value {u['value']} ({u['loc']}) matches no config/log value "
                    f"{u['structured_values']}.")
    for c in coverage:
        if c["status"] != "found":
            gaps.append(f"{c['status']}: {c['item']} -> ask: {c['question']}")
    if not files and len(units) <= 3:
        gaps.append("No material files besides case.json: only what case.json states can be used.")

    # elements_draft.json: parameters pre-filled from structured sources (the writer edits, merges and completes)
    pdraft, seen = [], set()
    for p in params:
        if p["src_kind"] == "text" or p["norm"] in ("seed_index",) or p["value"] is None and len(p["raw"]) > 40:
            continue
        key = (p["norm"], p["raw"], p["scope"].split(" seed")[0] if p["src_kind"] == "log" else p["scope"])
        if key in seen or len(pdraft) >= 60:
            continue
        seen.add(key)
        pdraft.append({"id": f"P{len(pdraft) + 1}", "name": p["norm"].replace("_", " "), "value": p["raw"], "unit": "",
                       "applies_to": p["scope"], "src": [p["loc"]], "status": "sourced"})
    write_json(os.path.join(work, "elements_draft.json"),
               {"steps": [], "setup": [], "parameters": pdraft, "datasets": [], "controls": [], "reproducibility": [],
                "limitations": [], "questions": [], "changes": []})

    state = {"t0": t0, "case_id": case_id, "lang": lang, "mode": mode, "contract_keys": list(contract.keys()),
             "case_path": os.path.abspath(a.case), "work": os.path.abspath(work), "out": os.path.abspath(out),
             "files": [i["file"] for i in inventory], "draft_files": draft_files, "n_units": len(units),
             "n_facts": len(facts), "n_params": len(params), "n_conflicts": len(conflicts), "n_agreements": len(agreements),
             "profiles": profiles, "length": length_target(instruction), "warnings": warnings, "gaps": gaps}
    prev = read_json(os.path.join(work, "me_state.json"), {}) or {}
    if prev.get("t0") and prev.get("case_id") == case_id and now() - prev["t0"] < 900:
        state["t0"] = prev["t0"]
    write_json(os.path.join(work, "me_state.json"), state)
    start_watchdog(work, out)

    # ------------------------------------------------------------------ digest
    D = []
    D.append(f"# Digest for case {case_id} (language: {lang}; mode: {mode}; profiles: {', '.join(profiles)})\n")
    D.append("## Task instruction (verbatim)\n" + (instruction or "(none in case.json; follow task.md)"))
    if state["length"]:
        L = state["length"]
        D.append(f"\nLength target: {L['min']}-{L['max']} {L['unit']} for the prose (tables excluded).")
    D.append("\nOutput contract keys: " + ", ".join(contract.keys()))
    if organizer:
        D.append("\n## Organizer block\n" + clip(json.dumps(organizer, ensure_ascii=False), 3000))
    D.append("\n## Files\n" + "\n".join(f"- {i['file']} ({i.get('type')}, {i['bytes']} B"
                                         + (f", {i['units']} paragraphs" if i.get('units') else "")
                                         + (f", {i['lines']} lines, {i.get('kind')}" if i.get('lines') else "")
                                         + (f", ERROR {i['error']}" if i.get('error') else "") + ")" for i in inventory))
    if warnings:
        D.append("\nWarnings: " + " | ".join(warnings[:8]))
    D.append("\n## Cross-source checks (configs / logs / notes / paper)\n")
    D.append(f"{len(params)} parameter mentions; {len(agreements)} cross-source agreements; {len(conflicts)} CONFLICTS.")
    for c in conflicts:
        D.append(f"- CONFLICT {c['param']}: {c['a_value']} [{c['a_loc']}] ({c['a_scope']}) vs {c['b_value']} [{c['b_loc']}] "
                 f"({c['b_scope']})" + (f"; also {', '.join(c['also'][:4])}" if c.get("also") else ""))
    for u in unmatched[:10]:
        D.append(f"- CHECK {u['param']}: prose {u['value']} [{u['loc']}] vs structured {u['structured_values']}")
    D.append("\n## Coverage scan of the six elements (found = locators; otherwise ask the author)\n")
    for c in coverage:
        D.append(f"- [{c['category']}] {c['item']}: {c['status']}" + (f" ({', '.join(c['locs'])})" if c["locs"] else "")
                 + ("" if c["status"] == "found" else f" -> Q: {c['question']}"))
    # timeline and counts: dates and sample/run counts side by side, so order and arithmetic can be checked
    tl, cnt = [], []
    for u in units:
        if u["kind"] in ("reference",) or (u["pid"] and NON_METHOD_SEC.match(u["section"] or "") and
                                             not re.match(r"abstract|摘要", u["section"] or "", re.I)):
            continue
        for iso, raw in find_dates(u["text"]):
            i0 = u["text"].find(raw)
            before = u["text"][max(0, i0 - 160):i0].lower()
            role, best = "", -1
            for r, rx in (("registration", r"regist|注册"), ("ethics", r"ethic|approv|伦理|批准"),
                          ("start", r"conducted|between|commenc|began|started|recruit|enrol|from|开展|开始|招募|期间")):
                for m in re.finditer(rx, before):
                    if m.start() > best:
                        role, best = r, m.start()
            tl.append((iso, u["loc"], (f"({role}) " if role else "") + clip(u["text"][max(0, i0 - 70):i0 + len(raw) + 30], 150)))
        for m in COUNT_RE.finditer(u["text"]):
            cnt.append((u["loc"], clip(u["text"][max(0, m.start() - 50):m.end() + 30], 120)))
    reg = [(iso, loc) for iso, loc, ctx in tl if ctx.startswith("(registration)")]
    starts = [(iso, loc) for iso, loc, ctx in tl if ctx.startswith("(start)")]
    prosp = any(re.search(r"prospectively regist|前瞻性注册", u["text"], re.I) for u in units)
    if reg and starts and min(reg)[0] > min(starts)[0]:
        g = (f"CONFLICT timeline: registration {min(reg)[0]} [{min(reg)[1]}] is after the study start {min(starts)[0]} "
             f"[{min(starts)[1]}]" + (" although the text calls the registration prospective" if prosp else "")
             + ". Report both dates and ask the author.")
        gaps.insert(0, g)
        D.append("\n- " + g)
    if tl:
        D.append("\n## Timeline (dates found, sorted; check order: approval, registration, start, end)\n")
        seen_tl = set()
        for iso, loc, ctx in sorted(tl):
            if (iso, loc) not in seen_tl:
                seen_tl.add((iso, loc))
                D.append(f"- {iso} [{loc}] ... {ctx}")
    sums = table_sums(units, facts)
    if sums:
        D.append("\n## Table column sums (computed by me_init.py; a CHECK means a stated total differs slightly)\n")
        D += [f"- {x}" for x in sums[:30]]
        gaps += [f"CHECK table arithmetic: {x}" for x in sums if "CHECK" in x][:6]
    if cnt:
        D.append("\n## Counts (sizes, groups, runs, sessions; check that they add up across sources)\n")
        for loc, ctx in cnt[:45]:
            D.append(f"- [{loc}] ... {ctx}")
    for fname, txt in file_texts.items():
        D.append(f"\n## Supplied file {fname} (line locators: {fname}:L<n>)\n")
        D.append(txt if len(txt) <= 9000 else txt[:6000] + f"\n... [{len(txt) - 8000} chars omitted; grep {fname}] ...\n" + txt[-2000:])
    D.append("\n## Method-relevant paragraphs of the material (full text)\n")
    last = None
    shown = set()
    mchars = 0
    for u in units:
        if not u["pid"] or u["kind"] == "reference":
            continue
        sec = u["section"] or ""
        is_m = bool(METHOD_SEC.search(sec)) and not NON_METHOD_SEC.match(sec)
        if is_m or u["kind"] == "table" and not NON_METHOD_SEC.match(sec):
            if mchars > 60000:
                break
            if sec != last:
                D.append(f"\n### {sec}")
                last = sec
            D.append(f"[{u['pid']}] ({u['kind']}) {u['text']}")
            mchars += len(u["text"])
            shown.add(u["uid"])
    D.append("\n## Other paragraphs (headline index; grep work/material.md for the full text)\n")
    for u in units:
        if u["pid"] and u["uid"] not in shown and u["kind"] != "reference":
            D.append(f"[{u['pid']}] {clip(u['section'], 40)} :: {clip(u['text'], 110)}")
    # full material for targeted greps
    write_text(os.path.join(work, "material.md"), "\n".join(f"[{u['loc']}] ({u['kind']}; {u['section']}) {u['text']}"
                                                         for u in units))
    parts = write_chunked(os.path.join(work, "digest.md"), "\n".join(D))
    write_json(os.path.join(work, "me_state.json"), state)
    print(f"me_init: case_id={case_id} lang={lang} mode={mode} profiles={profiles} files={len(files)} units={len(units)} "
          f"facts={len(facts)} params={len(params)} conflicts={len(conflicts)} agreements={len(agreements)} "
          f"coverage gaps={sum(1 for c in coverage if c['status'] != 'found')} ({now() - t0:.1f}s)")
    print("Next (ONE step, all reads in parallel): read " + ", ".join(parts))
    print("Then write work/elements.json (start from work/elements_draft.json; schema in "
          f"{os.path.join(SKILL_DIR, 'templates', 'elements_schema.md')}) and run me_ledger.py in the same bash call. "
          + elapsed_note(work))


def flatten_case(o, path="$"):
    if isinstance(o, dict):
        for k, v in o.items():
            if k in ("output_contract", "case_id"):
                continue
            yield from flatten_case(v, f"{path}.{k}")
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield from flatten_case(v, f"{path}[{i}]")
    elif isinstance(o, str) and o.strip():
        yield path, o


def start_watchdog(work, out):
    pidf = os.path.join(work, "watchdog.pid")
    try:
        pid = int(read_text(pidf).strip() or 0)
        if pid:
            os.kill(pid, 0)
            return
    except (ValueError, OSError):
        pass
    if os.environ.get("ME_NO_WATCHDOG"):
        return
    try:
        p = subprocess.Popen([sys.executable, "-B", os.path.join(HERE, "me_watchdog.py"), "--work", work, "--out", out],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True, close_fds=True)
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
