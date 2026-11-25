#!/usr/bin/env python3
"""Step 1 of the research-proposal skill: index every input file, extract planning constraints and write an
honest placeholder result.json immediately.

Usage:  python3 prep.py [path/to/case.json]
Writes (under $RP_WORK/rp, default /app/work/rp):
  sources.jsonl     one line per citable unit {id, file, locator, kind, text}
  digest.md         compact view of all units for the model to read (ids first)
  constraints.json  period / budget / staff / length / required sections, each with its source id
  case_summary.json case_id, output_contract keys, organizer block names
and $RP_OUTPUT/result.json (status "in_progress", every output_contract key present).
Stdlib only; uses pdftotext if present for PDFs.
"""
import json
import time
import os
import re
import shutil
import subprocess
import sys
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import (contract_dict, INPUT_DIR, OUTPUT_DIR, RP_DIR, SKILL_NAME, SKILL_VERSION, cjk_count, ensure_dirs,  # noqa: E402
                    find_case_path, numbers_in, read_json, sha256_file, write_json, write_text)

TEXT_KEYS = ("text", "content", "paragraph", "body", "value", "caption", "sentence", "raw")
ID_KEYS = ("paragraph_id", "id", "pid", "para_id", "source_id", "block_id", "uid")
MAX_FILE_BYTES = 60 * 1024 * 1024
DIGEST_PER_UNIT = 900      # characters per unit shown in digest.md (full text stays in sources.jsonl)
DIGEST_BUDGET = 70000      # total characters of digest.md before units are shortened further


def material_units(obj, fname, units, path="$"):
    """Collect id+text records from a material-like JSON of unknown schema."""
    if isinstance(obj, dict):
        uid = next((obj[k] for k in ID_KEYS if isinstance(obj.get(k), (str, int))), None)
        txt = next((obj[k] for k in TEXT_KEYS if isinstance(obj.get(k), str) and obj.get(k).strip()), None)
        if uid is not None and txt:
            extra = {k: obj[k] for k in ("type", "kind", "section", "heading", "title", "label", "page")
                     if isinstance(obj.get(k), (str, int))}
            units.append({"id": str(uid), "file": fname, "locator": path, "kind": "material", "meta": extra,
                          "text": txt.strip()})
        for k, v in obj.items():
            if isinstance(v, (dict, list)):
                material_units(v, fname, units, "%s.%s" % (path, k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            material_units(v, fname, units, "%s[%d]" % (path, i))


def flatten_json(obj, prefix, out):
    if isinstance(obj, dict):
        for k, v in obj.items():
            flatten_json(v, "%s.%s" % (prefix, k) if prefix else str(k), out)
    elif isinstance(obj, list):
        if all(isinstance(x, (str, int, float)) for x in obj) and len(json.dumps(obj, ensure_ascii=False)) < 1500:
            out.append((prefix, "; ".join(str(x) for x in obj)))
        else:
            for i, v in enumerate(obj):
                flatten_json(v, "%s[%d]" % (prefix, i), out)
    elif obj is not None:
        out.append((prefix, str(obj)))


def split_paragraphs(text):
    paras, cur = [], []
    for line in text.splitlines():
        if line.strip():
            cur.append(line.strip())
        elif cur:
            paras.append(" ".join(cur))
            cur = []
    if cur:
        paras.append(" ".join(cur))
    return [p for p in paras if len(p) > 1]


def pdf_units(path, rel, stem):
    units = []
    exe = shutil.which("pdftotext")
    if not exe:
        return units, "pdftotext not found; PDF not extracted"
    try:
        out = subprocess.run([exe, "-enc", "UTF-8", path, "-"], capture_output=True, timeout=120).stdout
        text = out.decode("utf-8", "replace")
    except Exception as e:  # noqa: BLE001
        return units, "pdftotext failed: %s" % e
    pages = text.split("\f")
    for pi, page in enumerate(pages, 1):
        for qi, para in enumerate(split_paragraphs(page), 1):
            units.append({"id": "%s:p%d.%d" % (stem, pi, qi), "file": rel, "locator": "page %d, block %d" % (pi, qi),
                          "kind": "pdf", "text": para})
    note = None if units else "PDF has no text layer (scanned?); OCR needed"
    return units, note


def docx_units(path, rel, stem):
    units = []
    try:
        with zipfile.ZipFile(path) as z:
            xml = z.read("word/document.xml").decode("utf-8", "replace")
    except Exception as e:  # noqa: BLE001
        return units, "docx unreadable: %s" % e
    for i, p in enumerate(re.findall(r"<w:p[ >].*?</w:p>", xml, flags=re.S), 1):
        t = "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", p)).strip()
        if t:
            units.append({"id": "%s:para%d" % (stem, i), "file": rel, "locator": "paragraph %d" % i, "kind": "docx",
                          "text": t})
    return units, None


def text_units(path, rel, stem):
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        text = f.read()
    units = []
    if path.lower().endswith((".csv", ".tsv")):
        for i, line in enumerate(text.splitlines(), 1):
            if line.strip():
                units.append({"id": "%s:row%d" % (stem, i), "file": rel, "locator": "row %d" % i, "kind": "table",
                              "text": line.strip()})
        return units
    line_no, cur, start = 0, [], 1
    for line_no, line in enumerate(text.splitlines(), 1):
        if line.strip():
            if not cur:
                start = line_no
            cur.append(line.rstrip())
        elif cur:
            units.append((start, line_no - 1, "\n".join(cur)))
            cur = []
    if cur:
        units.append((start, line_no, "\n".join(cur)))
    return [{"id": "%s:L%d" % (stem, a), "file": rel, "locator": "lines %d-%d" % (a, b), "kind": "text", "text": t}
            for a, b, t in units]


PAGE_CHARS = 7400
NUM_SENT = re.compile(r"\d")


def has_number(s):
    """True when a sentence carries a quantitative value (not just '3D', 'Fig 2', '[5]')."""
    t = re.sub(r"\[[\d,\s\u2013\u2014-]+\]", " ", s)
    t = re.sub(r"\b[23]-?D\b", " ", t)
    t = re.sub(r"\b(Fig|Figs|Figure|Table|Tables|Eq|Eqs|Equation|Section|Ref)\.?\s*\d+[A-Za-z]?", " ", t, flags=re.I)
    return re.search(r"\d", t) is not None


def sentences(text):
    parts = re.split(r"(?<=[.!?;。！？；])\s+(?=[A-Z0-9(\[\u4e00-\u9fff])|(?<=[。！？；])", text.replace("\n", " "))
    return [p.strip() for p in parts if p and p.strip()]


def compact(text, kind):
    t = text.replace("\n", " ").strip()
    if kind == "reference":
        return t[:160]
    if len(t) <= 520:
        return t
    ss = sentences(t)
    keep = [ss[0]] + [x for x in ss[1:] if has_number(x)]
    out = " … ".join(keep)
    if len(out) > 1100:
        out = out[:1100] + " …"
    return out


def write_pages(prefix, lines, label):
    pages, cur, size = [], [], 0
    for ln in lines:
        if len(ln) > PAGE_CHARS - 200:
            ln = ln[:PAGE_CHARS - 220] + " …"
        if size + len(ln) + 1 > PAGE_CHARS and cur:
            pages.append(cur)
            cur, size = [], 0
        cur.append(ln)
        size += len(ln) + 1
    if cur:
        pages.append(cur)
    names = []
    existing = len([f for f in os.listdir(RP_DIR) if f.startswith(prefix + "_")])
    for i, pg in enumerate(pages, existing + 1):
        name = "%s_%02d.md" % (prefix, i)
        write_text(os.path.join(RP_DIR, name), "\n".join(pg) + "\n")
        names.append(name)
    return names


CN_NUM = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def cn_to_int(s):
    if s.isdigit():
        return int(s)
    if s == "十":
        return 10
    if len(s) == 2 and s[0] == "十":
        return 10 + CN_NUM.get(s[1], 0)
    if len(s) == 2 and s[1] == "十":
        return CN_NUM.get(s[0], 0) * 10
    return CN_NUM.get(s)


def extract_constraints(case, case_units):
    """Planning constraints with the unit id they came from. Candidates only: the model confirms them."""
    c = {"period_months": [], "budget": [], "staff": [], "length": [], "counts": [], "sections": [],
         "required_files": [], "limits": [], "language": "zh" if cjk_count(json.dumps(case, ensure_ascii=False)) > 20
         else "en"}
    for uid, text in case_units:
        low = uid.lower()
        key = low.rsplit(".", 1)[-1]
        if re.search(r"(month|period|duration|周期)", key) and re.fullmatch(r"\s*\d+(\.\d+)?\s*", text):
            c["period_months"].append({"value": float(text), "source_id": uid})
        if re.search(r"(budget|cap|fund|unit|经费|预算)", key) and re.fullmatch(r"\s*\d+(\.\d+)?\s*", text):
            c["budget"].append({"value": float(text), "source_id": uid, "meaning": None})
        if re.search(r"(meaning|unit_meaning|currency)", key):
            c["budget"].append({"value": None, "source_id": uid, "meaning": text[:300]})
        if re.search(r"(staff|people|personnel|team|人员)", key):
            c["staff"].append({"text": text[:300], "source_id": uid})
        if re.search(r"(size|length|字数|篇幅)", key):
            c["length"].append({"text": text[:300], "source_id": uid})
        if re.search(r"(required|supporting|deliverable)", key) and "output_contract" not in low:
            c["required_files"].append({"text": text[:400], "source_id": uid})
        if re.search(r"(limit|constraint|forbid|rule)", key):
            c["limits"].append({"text": text[:400], "source_id": uid})
        if re.search(r"sections?\[\d+\]\.title$", low) or re.search(r"(elements|sections)$", key):
            c["sections"].append({"text": text[:200], "source_id": uid})
        # free-text patterns
        for m in re.finditer(r"(\d+|[一二两三四五六七八九十]{1,2})\s*(个月|月内|月|months?)\b", text):
            v = cn_to_int(m.group(1))
            if v and 1 <= v <= 120:
                c["period_months"].append({"value": v, "source_id": uid, "quote": text[max(0, m.start() - 20):m.end() + 10]})
        for m in re.finditer(r"(\d+|[一二两三四五六七八九十])\s*(年|years?)(?!代|份|度)", text):
            v = cn_to_int(m.group(1))
            if v and 1 <= v <= 10 and not re.match(r"\d{4}", m.group(1)):
                c["period_months"].append({"value": 12 * v, "source_id": uid, "quote": text[max(0, m.start() - 20):m.end() + 10]})
        for m in re.finditer(r"(\d+(?:\.\d+)?)\s*(万元|万|元|规划单位|planning units?|units?|CNY|RMB|USD|\$|k)", text):
            c["budget"].append({"value": float(m.group(1)), "unit": m.group(2), "source_id": uid,
                                "quote": text[max(0, m.start() - 20):m.end() + 10]})
        for m in re.finditer(r"(\d+)\s*[–\-~至到]\s*(\d+)\s*(汉字|字|words)", text):
            c["length"].append({"min": int(m.group(1)), "max": int(m.group(2)), "unit": m.group(3), "source_id": uid})
        for m in re.finditer(r"(\d+|[一二两三四五六七八九十])\s*(名|人|位)(?:研究生|学生|博士|硕士|成员|人员)?", text):
            v = cn_to_int(m.group(1))
            if v and v < 50:
                c["staff"].append({"value": v, "source_id": uid, "quote": text[max(0, m.start() - 15):m.end() + 10]})
        for m in re.finditer(r"\b(\d+|one|two|three|four|five|six)\s+(?:full[- ]time\s+|part[- ]time\s+)?(PhD|doctoral|master'?s?|graduate|undergraduate|students?|postdocs?|researchers?|people|persons|engineers?|technicians?|FTE)\b", text, flags=re.I):
            words = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
            v = int(m.group(1)) if m.group(1).isdigit() else words[m.group(1).lower()]
            if v < 50:
                c["staff"].append({"value": v, "source_id": uid, "quote": text[max(0, m.start() - 15):m.end() + 15]})
        for m in re.finditer(r"(?:\$|USD|EUR|€|£|CNY|RMB|¥)\s?(\d[\d,]*(?:\.\d+)?)\s*(k|K|thousand|million|M)?", text):
            c["budget"].append({"value": float(m.group(1).replace(",", "")), "unit": m.group(0)[:12], "source_id": uid,
                                "quote": text[max(0, m.start() - 20):m.end() + 10]})
        for m in re.finditer(r"(?:提出|设|列|给出|至少|不少于|不超过|最多)\s*(\d+|[一二两三四五六七八九十])\s*(?:个|项|条)\s*([^\s，。；,;]{1,12})", text):
            c["counts"].append({"value": cn_to_int(m.group(1)), "what": m.group(2), "source_id": uid})
    # explicit gaps in the brief: a period/budget/staff key that is empty, or a sentence saying it is not given
    c["missing"] = []
    for uid, text in case_units:
        key = uid.lower().rsplit(".", 1)[-1]
        t = text.strip().lower()
        for what, pat in (("budget", r"(budget|fund|经费|预算)"), ("period", r"(month|period|duration|周期)"),
                          ("staff", r"(staff|people|personnel|team|人员)")):
            if re.search(pat, key) and t in ("none", "null", "", "n/a", "na", "tbd", "unknown", "未知", "未定", "待定"):
                c["missing"].append({"what": what, "source_id": uid})
            if re.search(pat + r"[^。；;,.]{0,10}(未|没有|不详|未知|待定|not (?:given|specified|stated)|unknown|tbd)", text, re.I):
                c["missing"].append({"what": what, "source_id": uid, "quote": text[:160]})
    for what, k in (("period", "period_months"), ("budget", "budget"), ("staff", "staff")):
        if not any(x.get("value") or x.get("text") for x in c[k]):
            c["missing"].append({"what": what, "source_id": "no value found in the case or brief files"})
    uniq = {}
    for m in c["missing"]:
        uniq.setdefault(m["what"], m)
    c["missing"] = list(uniq.values())
    # key-based values (e.g. period_months: 3) before free-text matches (a duration quoted inside a requirement)
    for k in ("period_months", "budget"):
        c[k].sort(key=lambda x: 0 if "quote" not in x else 1)
    # de-duplicate
    for k, v in c.items():
        if isinstance(v, list):
            seen, keep = set(), []
            for item in v:
                key = json.dumps(item, sort_keys=True, ensure_ascii=False)
                if key not in seen:
                    seen.add(key)
                    keep.append(item)
            c[k] = keep
    return c


def utype(u):
    m = u.get("meta") or {}
    return str(m.get("type") or m.get("kind") or "")


def brief_audit(c):
    """The brief's resource envelope and what in it cannot be met."""
    out = ["## The brief: resources and feasibility (your plan must fit these, or say exactly why it cannot)"]
    per = next((x for x in c.get("period_months") or [] if x.get("value")), None)
    bud = next((x for x in c.get("budget") or [] if x.get("value")), None)
    stf = (c.get("staff") or [None])[0]
    out.append("- period: %s" % ("%g months [%s]" % (per["value"], per["source_id"]) if per else "NOT GIVEN"))
    out.append("- budget: %s" % ("%g %s [%s]" % (bud["value"], bud.get("unit") or "", bud["source_id"]) if bud else "NOT GIVEN"))
    out.append("- people: %s" % (("%s [%s]" % (stf.get("text") or stf.get("quote") or stf.get("value"), stf["source_id"])) if stf else "NOT GIVEN"))
    for m in c.get("missing") or []:
        out.append("- BRIEF GAP: %s not given [%s]. Do not invent it. Plan with a stated assumption and put the question "
                   "in the human-confirmation list." % (m["what"], m["source_id"]))
    pv = per["value"] if per else None
    for x in c.get("limits") or []:
        t = x["text"]
        longer = [int(v) for v in re.findall(r"(\d+)\s*(?:个月|months?)", t) if pv and int(v) > pv]
        if re.search(r"(\d+)\s*(?:个月|months?)", t) and pv and not longer and re.search(r"(随访|follow|后\s*(?:的|第)?\s*\d+\s*个?月|after)", t):
            longer = [0]
        if longer:
            out.append("- INFEASIBLE? [%s] \"%s\" may need more months than the period (%g). Keep the plan inside the period, "
                       "show it in the 约束核算 and list it for the requester." % (x["source_id"], t[:160], pv))
        if re.search(r"(不少于|至少|>=|≥|at least|minimum)\s*\d+", t):
            out.append("- CHECK [%s] \"%s\": compare this demand with the people, money and months available "
                       "(per-unit cost x count vs budget; recruitment or throughput per month x months)." % (x["source_id"], t[:160]))
    return out + [""]


def stats_audit(body):
    """Impossible or internally inconsistent statistics in the source."""
    out, seen = [], set()
    for u in body:
        t = u["text"]
        for m in re.finditer(r"\b[pP]\s*[=＝]\s*(\d+(?:\.\d+)?)", t):
            if float(m.group(1)) > 1 and (u["id"], m.group(0)) not in seen:
                seen.add((u["id"], m.group(0)))
                out.append("- IMPOSSIBLE STATISTIC [%s] \"%s\" (a p-value cannot exceed 1): look for the same test elsewhere "
                           "(table or results) and report the inconsistency; do not use the value." % (u["id"], t[max(0, m.start() - 60):m.end() + 20]))
        for m in re.finditer(r"(\d+(?:\.\d+)?)\s*%", t):
            if float(m.group(1)) > 100 and re.search(r"(of the|of all|participants|patients|samples|respondents|占|比例)", t[max(0, m.start() - 60):m.end() + 40]):
                out.append("- CHECK [%s] a share above 100%%: \"%s\"" % (u["id"], t[max(0, m.start() - 60):m.end() + 20]))
    abst = [u for u in body if utype(u) == "abstract"]
    rest = " ".join(u["text"] for u in body if utype(u) != "abstract")
    rest_t = re.sub(r"\s+", "", rest).replace("＝", "=").replace("−", "-")
    rows = [ln.replace("−", "-") for u in body if utype(u) != "abstract" for ln in re.split(r"\n|(?<=[.;])\s", u["text"])]
    for a in abst:
        for m in re.finditer(r"\b(t|F|r|z|χ2|X2|chi2)\s*(?:\([^)]*\))?\s*[=＝]\s*(-?\d+(?:\.\d+)?)\s*[,;，]\s*[pP]\s*[=＜<]\s*(\d*\.?\d+)", a["text"]):
            name, stat, pv = m.group(1), m.group(2).lstrip("-"), m.group(3)
            if "%s=%s" % (name, m.group(2)) in rest_t:
                continue
            order = None
            for line in rows:
                nums = [x.lstrip("-+") for x in numbers_in(line)]
                if stat in nums and pv in nums:
                    order = "same" if nums.index(stat) < nums.index(pv) else "swapped"
                    if order == "same":
                        break
            if order == "same":
                continue
            out.append("- ABSTRACT vs BODY [%s] \"%s\": %s; check the table for this test before using either value."
                       % (a["id"], m.group(0), "a body table row holds the two values the other way round (swapped?)" if order
                          else "this %s value is not found with this p in the body" % name))
    if out:
        out = ["## Statistics that look impossible or inconsistent in the source"] + out[:10] + [""]
    return out


def placeholder_value(key, desc):
    k = key.lower()
    if k == "status":
        return "partial"
    if any(s in k for s in ("map", "claims", "facts", "log", "uncertaint", "list")):
        return []
    return {"status": "pending", "note": "Proposal generation in progress; this field is replaced by finish.py.",
            "contract_description": desc}


def main():
    ensure_dirs()
    case_path = find_case_path(sys.argv[1] if len(sys.argv) > 1 else None)
    if not case_path:
        print("ERROR: no case.json found (looked in %s). Write result.json with status input_error." % INPUT_DIR)
        write_json(os.path.join(OUTPUT_DIR, "result.json"), {"case_id": None, "status": "input_error",
                                                              "error": "case.json not found"})
        sys.exit(2)
    case = read_json(case_path)
    if not isinstance(case, dict):
        print("ERROR: case.json is not valid JSON object")
        sys.exit(2)
    root = os.path.dirname(os.path.abspath(case_path))
    case_id = case.get("case_id")
    contract = contract_dict(case.get("output_contract"))

    # 1) early placeholder result.json (every contract key present)
    res_path = os.path.join(OUTPUT_DIR, "result.json")
    if not os.path.exists(res_path) or (read_json(res_path, {}) or {}).get("generated_by") == SKILL_NAME:
        early = {k: placeholder_value(k, v) for k, v in contract.items()}
        early["case_id"] = case_id
        early.setdefault("status", "partial")
        early["run_status"] = "in_progress"
        early["generated_by"] = SKILL_NAME
        write_json(res_path, early)

    # 2) index sources
    units, notes, files = [], [], []
    case_flat = []
    flatten_json(case, "", case_flat)
    case_units = [("CASE:" + k, v) for k, v in case_flat if str(v).strip()]
    for uid, t in case_units:
        units.append({"id": uid, "file": os.path.basename(case_path), "locator": uid[5:], "kind": "case", "text": t})
    seen_material = False
    scan_roots = [root]
    # paths mentioned in the case that live elsewhere
    for _, v in case_flat:
        if isinstance(v, str) and v.startswith("/") and os.path.exists(v) and not v.startswith(root):
            scan_roots.append(v if os.path.isdir(v) else os.path.dirname(v))
    visited = set()
    for sr in scan_roots:
        for dp, dns, fns in os.walk(sr):
            dns[:] = [d for d in dns if not d.startswith(".")]
            for fn in sorted(fns):
                p = os.path.join(dp, fn)
                rp = os.path.realpath(p)
                if rp in visited or os.path.abspath(p) == os.path.abspath(case_path):
                    continue
                visited.add(rp)
                rel = os.path.relpath(p, root)
                try:
                    size = os.path.getsize(p)
                except OSError:
                    continue
                entry = {"file": rel, "bytes": size, "sha256": sha256_file(p) if size < MAX_FILE_BYTES else None}
                files.append(entry)
                stem = re.sub(r"[^A-Za-z0-9_\-]", "_", os.path.splitext(fn)[0])[:40]
                low = fn.lower()
                try:
                    if low.endswith(".json"):
                        obj = read_json(p)
                        if any(obj == v for v in case.values() if isinstance(v, dict)):
                            entry["units"] = 0
                            entry["note"] = "identical to a block inside case.json; cited as CASE:*"
                            continue
                        mu = []
                        material_units(obj, rel, mu)
                        if len(mu) >= 3:
                            units.extend(mu)
                            seen_material = True
                            entry["units"] = len(mu)
                        else:
                            fl = []
                            flatten_json(obj, "", fl)
                            for k, v in fl:
                                if str(v).strip():
                                    units.append({"id": "%s:%s" % (stem, k), "file": rel, "locator": k, "kind": "json",
                                                  "text": str(v)})
                            entry["units"] = len(fl)
                    elif low.endswith(".pdf"):
                        pu, note = pdf_units(p, rel, stem)
                        units.extend(pu)
                        entry["units"] = len(pu)
                        if note:
                            notes.append("%s: %s" % (rel, note))
                    elif low.endswith(".docx"):
                        du, note = docx_units(p, rel, stem)
                        units.extend(du)
                        entry["units"] = len(du)
                        if note:
                            notes.append("%s: %s" % (rel, note))
                    elif low.endswith((".txt", ".md", ".csv", ".tsv", ".tex", ".bib", ".yaml", ".yml", ".xml", ".html")):
                        tu = text_units(p, rel, stem)
                        units.extend(tu)
                        entry["units"] = len(tu)
                    elif low.endswith((".png", ".jpg", ".jpeg", ".tif", ".tiff", ".gif", ".svg", ".bmp")):
                        entry["kind"] = "image"
                        units.append({"id": "FILE:%s" % rel, "file": rel, "locator": "whole image", "kind": "image",
                                      "text": "[image file %s, %d bytes, sha256 %s; content not extracted as text]"
                                              % (rel, size, (entry.get("sha256") or "")[:16])})
                    else:
                        entry["kind"] = "unsupported"
                        notes.append("%s: format not extracted (convert manually if it matters)" % rel)
                except Exception as e:  # noqa: BLE001
                    notes.append("%s: extraction error %s" % (rel, e))

    # unique ids
    seen = {}
    for u in units:
        if u["id"] in seen:
            seen[u["id"]] += 1
            u["id"] = "%s#%d" % (u["id"], seen[u["id"]])
        else:
            seen[u["id"]] = 1
    with open(os.path.join(RP_DIR, "sources.jsonl"), "w", encoding="utf-8") as f:
        for u in units:
            f.write(json.dumps(u, ensure_ascii=False) + "\n")

    # the brief can also come as a separate file (guide / work order JSON): its keys count like case.json keys
    brief_units = [(u["id"], u["text"]) for u in units if u["kind"] == "json"]
    for u in units:
        if u["kind"] == "json":
            u["brief"] = True
    null_keys = []

    def nulls(obj, prefix):
        if isinstance(obj, dict):
            for k, v in obj.items():
                kp = "%s.%s" % (prefix, k) if prefix and not prefix.endswith(":") else "%s%s" % (prefix, k)
                if v is None or (isinstance(v, str) and not v.strip()):
                    null_keys.append((kp, "null"))
                else:
                    nulls(v, kp)
    nulls(case, "CASE:")
    for f_ in files:
        if f_["file"].lower().endswith(".json") and f_.get("units") and f_.get("units") < 200:
            obj = read_json(os.path.join(root, f_["file"]))
            if isinstance(obj, dict) and not any(isinstance(v, list) and len(v) > 20 for v in obj.values()):
                nulls(obj, re.sub(r"[^A-Za-z0-9_\-]", "_", os.path.splitext(os.path.basename(f_["file"]))[0])[:40] + ":")
    constraints = extract_constraints(case, case_units + brief_units + null_keys)
    constraints["notes"] = notes
    write_json(os.path.join(RP_DIR, "constraints.json"), constraints)
    if not os.path.exists(os.path.join(RP_DIR, "started_at")):
        write_text(os.path.join(RP_DIR, "started_at"), "%.0f" % time.time())
    org_blocks = [k for k, v in case.items() if isinstance(v, dict) and k not in ("output_contract", "source")]
    summary = {"case_id": case_id, "case_path": case_path, "input_root": root, "contract_keys": list(contract.keys()),
               "organizer_blocks": org_blocks, "files": files, "n_units": len(units), "material_json": seen_material,
               "language": constraints["language"], "skill": SKILL_NAME, "skill_version": SKILL_VERSION, "notes": notes}
    write_json(os.path.join(RP_DIR, "case_summary.json"), summary)

    # digest pages for the model. Tool output is cut above ~8000 characters, so pages stay below PAGE_CHARS.
    for old in os.listdir(RP_DIR):
        if old.startswith(("digest_", "ledger_", "refs_")) and old.endswith(".md"):
            os.remove(os.path.join(RP_DIR, old))
    case_lines = ["# Case constraints (cite as CASE:<path>)"]
    for uid, t in case_units:
        if uid.startswith(("CASE:output_contract", "CASE:evaluation", "CASE:source.source_url")):
            continue
        case_lines.append("- [%s] %s" % (uid, t))
    body = [u for u in units if u["kind"] != "case"]
    if seen_material:
        body = [u for u in body if u["kind"] != "pdf"]
    dig_lines, ref_lines = [], []
    for u in body:
        if utype(u) in ("reference", "references", "ref", "bibliography"):
            ref_lines.append("- [%s] %s" % (u["id"], u["text"].replace("\n", " ")[:300]))
            continue
        meta = u.get("meta") or {}
        kind = meta.get("type") or meta.get("kind") or u["kind"]
        dig_lines.append("- [%s] (%s) %s" % (u["id"], kind, compact(u["text"], kind)))
    ledger = []
    for u in body:
        for s_ in sentences(u["text"]):
            if has_number(s_) and len(s_) < 600:
                ledger.append("- [%s] %s" % (u["id"], s_))
    pages = write_pages("digest", case_lines, "case + organizer constraints") + \
        write_pages("digest", ["# Material (compact: long paragraphs show their first and number-bearing sentences verbatim; "
                               "full text: grep sources.jsonl)"] + dig_lines, "material")
    if ref_lines:
        write_pages("refs", ["# Reference list of the source (cite only these; never invent references)"] + ref_lines, "refs")
    pages += \
        []
    # source audit page: where the writer is most likely to misread the material
    audit = ["# Source audit: check these BEFORE writing (record real problems in your draft's material-problems appendix)", ""]
    audit += brief_audit(constraints)
    audit += stats_audit(body)
    title = ""
    for u in body:
        if utype(u) == "title" or u["id"].endswith(":title"):
            title = u["text"][:200]
    dom = case.get("domain") or case.get("domain_label") or (case.get("topic") if isinstance(case.get("topic"), str) else "")
    src = case.get("source") if isinstance(case.get("source"), dict) else {}
    if dom:
        audit.append("- Case domain label: \"%s\"; material title: \"%s\". If they disagree, say so in the background and "
                     "in the material-problems appendix; follow the material." % (dom, src.get("title") or title))
    abst = [u for u in body if utype(u) == "abstract"]
    rest = [u for u in body if utype(u) != "abstract"]
    for a in abst:
        for v in sorted(set(numbers_in(a["text"])), key=lambda x: -len(x))[:10]:
            try:
                if abs(float(v)) <= 12:
                    continue
            except ValueError:
                continue
            where = [u["id"] for u in rest if v in numbers_in(u["text"])][:5]
            audit.append("- Abstract number %s (%s) recurs in: %s. Read those paragraphs: which test, sample, condition and "
                         "baseline does it belong to? Keep that qualifier." % (v, a["id"], ", ".join(where) or "nowhere else (unsupported in the body?)"))
    comp = re.compile(r"(more than (?:double|twice|triple)|doubl|twice|tripl|\b\d+(?:\.\d+)?\s?(?:-|\s)?fold|up to \d|as much as|significantly|"
                      r"翻倍|倍|最高|高达)", re.I)
    strong = re.compile(r"(double|twice|tripl|fold|翻倍|倍)", re.I)
    cands = []
    for u in rest:
        if utype(u) in ("literal_source_table", "table"):
            continue
        for s_ in sentences(u["text"]):
            if len(s_) < 400 and (strong.search(s_) or (comp.search(s_) and has_number(s_))):
                cands.append((0 if strong.search(s_) else 1, u["id"], s_.strip()))
    for _, uid, s_ in sorted(cands, key=lambda x: x[0])[:12]:
        audit.append("- [%s] comparative claim, verify against the table/figure it rests on: %s" % (uid, s_))
    lim = re.compile(r"((?:one|a|the|main|major|another) limitation (?:of|to)|limitations? of (?:this|our|the present) (?:stud|work|method)|not (?:been )?controlled|without controlling|did not (?:control|measure|test)|was not (?:measured|tested|logged)|"
                     r"remain(?:s|ed)? (?:unclear|unknown|to be)|(?:is|are|was|remains) unclear|(?:is|are) unknown|future (?:work|stud|research)|further (?:studies|research|investigation)s? (?:is|are)? ?(?:needed|required|warranted)|"
                     r"could not|cannot (?:rule out|distinguish|exclude)|confound|may (?:be|have been) (?:due|caused|explained)|might be|"
                     r"transient|not significant|no significant|only one|single (?:sampling|time point|site)|"
                     r"不足|局限|未控制|未测|尚不清楚|有待|仍不明确|未来工作|混杂)", re.I)
    lims = []
    for u in rest:
        if utype(u) in ("literal_source_table", "table", "reference", "figure_caption"):
            continue
        for s_ in sentences(u["text"]):
            if lim.search(s_) and 30 < len(s_) < 420:
                lims.append((u["id"], s_.strip()))
    if lims:
        audit.append("")
        audit.append("## The source's own stated limits, confounds and open questions")
        audit.append("Pick the gap from these (or from a conflict above), not from a generic field summary. Weigh 2-3 "
                     "candidates before choosing: what the source says, why it matters, whether it fits the period/budget.")
        for uid, s_ in lims[:14]:
            audit.append("- [%s] %s" % (uid, s_))
        audit.append("")
    tabs = [u["id"] for u in rest if utype(u) in ("literal_source_table", "table")]
    if tabs:
        audit.append("- Tables extracted from the PDF (%s) can be garbled (shifted digits, merged cells): cross-check any table "
                     "number against the text before use." % ", ".join(tabs[:8]))
    audit.append("- Notes vs paper: where group notes or the brief contradict the paper (years, replicates, counts), cite both, "
                 "do not decide which is right, add a human confirmation.")
    audit = [ln if len(ln) <= 330 else ln[:327] + "..." for ln in audit]
    part, parts_ = [], []
    for ln in audit:
        if sum(len(x) + 1 for x in part) + len(ln) > 7000 and part:
            parts_.append(part)
            part = []
        part.append(ln)
    parts_.append(part)
    for k, part in enumerate(parts_):
        name = "audit.md" if k == 0 else "audit_%d.md" % (k + 1)
        write_text(os.path.join(RP_DIR, name), "\n".join(part) + "\n")
        pages.append(name)
    write_text(os.path.join(RP_DIR, "ledger.md"), "# Number-bearing sentences, verbatim\n" + "\n".join(ledger) + "\n")
    if notes:
        write_text(os.path.join(RP_DIR, "digest_notes.md"), "\n".join("- " + n for n in notes) + "\n")
    summary["pages"] = pages
    write_json(os.path.join(RP_DIR, "case_summary.json"), summary)

    # console summary (short on purpose)
    print("case_id: %s | language: %s | contract keys: %s" % (case_id, constraints["language"], ", ".join(contract)))
    print("organizer blocks: %s" % (", ".join(org_blocks) or "none"))
    print("files: %d | citable units: %d | material.json: %s" % (len(files), len(units), seen_material))
    for m_ in constraints.get("missing") or []:
        print("BRIEF GAP: %s is not given (%s). Do not invent it: state an assumption, ask for it in the confirmation list." % (m_["what"], m_["source_id"]))
    for k in ("period_months", "budget", "staff", "length", "counts"):
        vals = constraints[k][:6]
        print("%s candidates: %s" % (k, json.dumps(vals, ensure_ascii=False)[:400] if vals else "NONE FOUND"))
    rng = [x for x in constraints.get("length") or [] if "min" in x]
    if rng:
        lo, hi = rng[0]["min"], rng[0]["max"]
        mid = lo + (hi - lo) * 35 // 100
        print("LENGTH TARGET: section bodies together ~%d %s (error above %d; headings count, generated tables go to an annex and do not). "
              "Per section about: background %d, problem %d, objectives %d, route %d, schedule %d, risks %d, outcomes %d."
              % (mid, rng[0].get("unit") or "", hi, mid * 20 // 100, mid * 14 // 100, mid * 13 // 100,
                 mid * 17 // 100, mid * 12 // 100, mid * 12 // 100, mid * 12 // 100))
    if notes:
        print("notes: " + " | ".join(notes)[:600])
    print("pages to read (each < %d chars): %s" % (PAGE_CHARS, " ".join(pages)))


if __name__ == "__main__":
    main()
