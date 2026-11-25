#!/usr/bin/env python3
"""Step 4: verify the anchored draft against the material index before rendering.

    python3 /skills/weekly-skill/scripts/check.py [--quiet]

Checks (E = must fix, W = fix or record as a human-review item, I = info):
  W-REANCHORED     number not in the anchored units but in another unit: auto-anchored there (no fix needed)
  E-NUM-UNSOURCED  number in no material unit and not a verified {{calc}}
  E-ANCHOR-ID      anchor id that is not a material unit
  E-CITE-ID        [@Rn] that is not in index/references.json
  E-CALC           {{calc}} expression does not evaluate to the stated result, or an operand is unsourced
  E-SECTION        required section (plan.json) missing or near-empty
  E-PLACEHOLDER    TODO/XXX/lorem/??? left outside a {{gap}}
  E-DOI            DOI written in the draft that is not in the materials
  E-UNIT           same value as the anchored source but with a different unit
  E-TABLE          "Table N" caption with no table rows after it
  E-CAPTION        figure/table cited in the text with no caption paragraph and no {{gap}} declaring it missing
  W-ROUNDED        number is a rounding of the source value
  W-UNIT           unit of the number does not occur in the anchored source
  W-CITE-UNATTESTED cited reference not cited in the anchored source paragraph (possible mis-citation)
  W-UNANCHORED     factual-looking span (number, citation or Results/Methods text) without an anchor
  W-CAUSAL         causal wording in Results/Abstract spans (check the source supports causality)
  W-HYPE           novelty/superlative claim not present in the anchored source
  W-ABSTRACT-NUM   number in Abstract/Conclusions that the body never states
  W-LENGTH         body length (paragraphs; captions, tables, references excluded) outside plan.json range
  W-ACRONYM        acronym used before (or without) its definition
  I-UNCITED-REF    reference in the material never cited (fine; listed for the change log)
Writes work/check_report.json and prints a summary. Always exits 0.
"""
import json
import os
import re
import sys
from fractions import Fraction

sys.dont_write_bytecode = True  # never leave __pycache__ in the skill directory
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402
import draftlib as D  # noqa: E402

PLACEHOLDER_RE = re.compile(r"\bTODO\b|\bTBD\b|XXX+|lorem ipsum|\?\?\?|【\s*】|\[\s*\]|待定(?!义)|此处插入", re.I)
CAUSAL_RE = re.compile(r"\b(caus(e|es|ed|ing)|leads? to|led to|results? in|due to|because of|drives?|attributable to|"
                       r"determin(es|ed) by)\b|导致|引起|造成|使得|归因于|决定了", re.I)
HYPE_RE = re.compile(r"\b(first|novel|unprecedented|breakthrough|state-of-the-art|world-leading|best|superior|"
                     r"significantly)\b|首次|首创|国际领先|国内领先|突破性|填补.{0,4}空白|显著", re.I)
ACRO_RE = re.compile(r"\b([A-Z][A-Z0-9]{1,7}s?)\b")
COMMON_ACRO = {"DNA", "RNA", "USA", "UK", "PDF", "ID", "OK", "II", "III", "IV", "CI", "SD", "SE", "SEM", "PhD",
               "Fig", "ISO", "ASTM", "DOI", "URL", "UTC", "AND", "OR", "NOT", "PLOS", "ONE", "CAD", "MPa", "GPa"}


def safe_eval(expr):
    """Evaluate + - * / ( ) and numbers exactly (Fractions)."""
    e = C.norm_text(expr).replace("×", "*").replace("÷", "/").replace("^", "**").replace(",", "")
    if not re.fullmatch(r"[\d.\s+\-*/()%e]+", e):
        raise ValueError("unsupported characters")
    e = e.replace("%", "/100")
    tokens = re.findall(r"\d+\.?\d*(?:e[-+]?\d+)?|[+\-*/()]|\*\*", e)
    py = "".join("Fraction('%s')" % t if re.match(r"\d", t) else t for t in tokens)
    return eval(py, {"__builtins__": {}}, {"Fraction": Fraction})  # noqa: S307 - tokens whitelisted


def main(argv):
    quiet = "--quiet" in argv
    units = {u["id"]: u for u in C.load_units() if u.get("kind") != "original_draft"}
    if not units:
        print("No material index: run intake.py first.")
        return 0
    refs = {r["rid"]: r for r in C.load_refs()}
    plan = C.load_plan()
    lang = plan.get("language", "en")
    unit_nums = {uid: C.extract_numbers(u["text"]) for uid, u in units.items()}
    all_src_text = "\n".join(u["text"] for u in units.values())
    material_dois = set(d.rstrip(".").lower() for d in C.DOI_RE.findall(C.norm_text(all_src_text)))
    parsed = D.parse()
    spans, blocks = parsed["spans"], parsed["blocks"]
    issues = []

    def add(code, sid, msg, section=""):
        issues.append({"code": code, "sev": code[0], "span": sid, "section": section, "msg": msg})

    if not spans:
        add("E-SECTION", "-", "Draft is empty: write work/draft/*.md first.")

    # ------------------------------------------------ per-span checks
    calc_values = []
    for s in spans:
        sec = s["section"]
        plain = D.span_plain(s["text"])
        anchors = s["anchors"]
        src_ids, types = [], set()
        for a in anchors:
            types.add(a["type"])
            for i in a.get("ids", []):
                if i in units:
                    src_ids.append(i)
                elif a["type"] in ("source", "calc", "inference", "plan", "task"):
                    add("E-ANCHOR-ID", s["sid"], "anchor id '%s' is not a material unit (see index/units*.md)" % i, sec)
            if a["type"] == "task":
                src_ids.extend([k for k in units if k.startswith("CASE-")])
            if a["type"] == "calc":
                try:
                    lhs, _, rhs = a["expr"].partition("=")
                    val = safe_eval(lhs)
                    stated = C.extract_numbers(rhs, skip_structural=False)
                    if not stated:
                        raise ValueError("no stated result after '='")
                    sv = stated[0]
                    dec = sv["decimals"] if sv["decimals"] is not None else 6
                    if round(float(val), dec) != round(sv["value"], dec):
                        add("E-CALC", s["sid"], "calc '%s' evaluates to %.6g, not %s" % (a["expr"], float(val), sv["raw"]), sec)
                    calc_values.append(sv)
                    # operands must be sourced
                    pool = [n for i in a.get("ids", []) if i in unit_nums for n in unit_nums[i]]
                    for op in C.extract_numbers(lhs, skip_structural=False):
                        kind, _ = C.number_matches(op, pool)
                        if not kind and op["value"] not in (100, 1000, 2, 1):
                            add("E-CALC", s["sid"], "calc operand %s not found in %s" % (op["raw"], a.get("ids")), sec)
                except Exception as e:  # noqa: BLE001
                    add("E-CALC", s["sid"], "calc '%s' cannot be evaluated: %s" % (a.get("expr"), e), sec)
        s["src_ids"] = src_ids
        s["types"] = sorted(types)
        # numbers
        nums = C.extract_numbers(plain)
        pool = [n for i in src_ids for n in unit_nums.get(i, [])]
        s["numbers"] = []
        for n in nums:
            rec = {"raw": n["raw"], "unit": n["unit"], "status": "unchecked"}
            calc_ok = any(abs(cv["value"] - n["value"]) < 1e-12 for cv in calc_values) and "calc" in types
            kind, hit = C.number_matches(n, pool)
            if kind:
                rec["status"] = kind
                if kind == "rounded":
                    add("W-ROUNDED", s["sid"], "%s is a rounding of source %s" % (n["raw"], hit["raw"]), sec)
                if n["unit"] and hit["unit"] and n["unit"] != hit["unit"] and not \
                        any(C.number_matches(n, [x])[0] and x["unit"] == n["unit"] for x in pool):
                    add("E-UNIT", s["sid"], "%s %s: source has unit '%s' (keep the source unit)" % (n["raw"], n["unit"], hit["unit"]), sec)
                    rec["status"] = "unit_mismatch"
                if n["unit"] and len(n["unit"]) > 1 and rec["status"] != "unit_mismatch" and src_ids and not any(
                        re.search(r"(?<![A-Za-z])%s(?![A-Za-z])" % re.escape(n["unit"]), C.norm_text(units[i]["text"])) for i in src_ids):
                    add("W-UNIT", s["sid"], "unit '%s' of %s does not occur in the anchored source" % (n["unit"], n["raw"]), sec)
                    rec["status"] = "unit_unverified"
            elif calc_ok:
                rec["status"] = "calc_verified"
            else:
                elsewhere = [uid for uid, nl in unit_nums.items() if C.number_matches(n, nl)[0] == "exact"]
                small = n["value"] == int(n["value"]) and 0 <= n["value"] <= 10 and not n["unit"]
                if "plan" in types and any(k.startswith("CASE-") for k in elsewhere):
                    rec["status"] = "task_number"
                elif elsewhere:
                    if small:
                        continue
                    # Bookkeeping is the script's job, not the model's: re-anchor automatically to the unit that
                    # shares most numbers with this span, and record it for the human reviewer (no fix round).
                    raws = {x["raw"] for x in nums}
                    best = max(elsewhere, key=lambda uid: sum(1 for x in unit_nums[uid] if x["raw"] in raws))
                    src_ids.append(best)
                    pool.extend(unit_nums.get(best, []))
                    rec["status"] = "auto_reanchored"
                    add("W-REANCHORED", s["sid"], "'%s%s' was not in anchors; auto-anchored to %s" % (n["raw"], n["unit"], best), sec)
                elif "plan" in types:
                    rec["status"] = "planned_value"
                    add("W-UNANCHORED", s["sid"], "planned value %s%s is not from the task; make sure it is labelled as a proposal" % (n["raw"], n["unit"]), sec)
                else:
                    rec["status"] = "unsourced"
                    if small:
                        continue
                    add("E-NUM-UNSOURCED", s["sid"], "'%s%s' appears in no material unit: remove, source it, or use {{calc}}" % (n["raw"], n["unit"]), sec)
            s["numbers"].append(rec)
        # citations
        for rid in s["cites"]:
            if rid not in refs:
                add("E-CITE-ID", s["sid"], "citation %s not in the material reference list" % rid, sec)
                continue
            num = refs[rid].get("num")
            src_marks = set()
            for i in src_ids:
                src_marks |= C.source_citation_numbers(units[i]["text"])
            if rid == "R0" or refs[rid].get("unit") in src_ids:
                continue  # anchored to the reference entry itself (e.g. abstract-only material): attested
            if src_marks and num not in src_marks:
                add("W-CITE-UNATTESTED", s["sid"], "%s is not cited in anchored source %s (it cites %s)" % (
                    rid, src_ids, sorted(src_marks)[:12]), sec)
            elif not src_ids:
                add("W-CITE-UNATTESTED", s["sid"], "%s cited without a source anchor: cannot verify support" % rid, sec)
        src_all = set()
        for i in src_ids:
            src_all |= C.source_citation_numbers(units[i]["text"])
        if len(set(s["cites"])) > 4 and not all(refs.get(r, {}).get("num") in src_all for r in set(s["cites"])):
            add("W-CITE-UNATTESTED", s["sid"], "%d references on one claim: check for decorative over-citation" % len(set(s["cites"])), sec)
        # unanchored
        if not anchors and s["block_kind"] != "heading":
            factual = bool(nums) or bool(s["cites"]) or re.search(r"result|method|结果|方法|abstract|摘要", sec, re.I)
            if factual and len(plain) > 25:
                add("W-UNANCHORED", s["sid"], "no anchor: '%s'" % plain[:90], sec)
        # wording
        if re.search(r"result|abstract|结果|摘要", sec, re.I) and CAUSAL_RE.search(plain) and "inference" not in types:
            src_has = any(CAUSAL_RE.search(units[i]["text"]) for i in src_ids)
            if not src_has:
                add("W-CAUSAL", s["sid"], "causal wording '%s' not used by the anchored source" % CAUSAL_RE.search(plain).group(0), sec)
        hm = HYPE_RE.search(plain)
        if hm and not any(re.search(re.escape(hm.group(0)), units[i]["text"], re.I) for i in src_ids):
            add("W-HYPE", s["sid"], "'%s' not supported by the anchored source wording" % hm.group(0), sec)
        if PLACEHOLDER_RE.search(plain):
            add("E-PLACEHOLDER", s["sid"], "placeholder text: '%s'" % PLACEHOLDER_RE.search(plain).group(0), sec)
        for d in C.DOI_RE.findall(C.norm_text(plain)):
            if d.rstrip(".").lower() not in material_dois:
                add("E-DOI", s["sid"], "DOI %s is not in the materials" % d, sec)

    # ------------------------------------------------ section completeness
    full = D.read_draft()
    heads = [b for b in blocks if b["kind"] == "heading"]
    sec_text = {}
    for b in blocks:
        if b["kind"] in ("para", "caption", "table"):
            sec_text.setdefault(b["section"], []).append(b["text"])
    present = []
    for req in plan.get("required_sections", []):
        title = req.get("title") if isinstance(req, dict) else str(req)
        aliases = [title] + (req.get("aliases", []) if isinstance(req, dict) else [])
        if isinstance(req, dict) and req.get("id"):
            aliases.append(str(req["id"]))
        hit = None
        for h in heads:
            ht = h["text"].lower()
            if any(a and (a.lower() in ht or ht in a.lower()) for a in aliases):
                hit = h
                break
        if title.lower() in ("title", "标题", "题目"):
            if any(h["level"] == 1 for h in heads):
                present.append(title)
                continue
        if title.lower() in ("references", "参考文献", "reference list"):
            present.append(title)  # rendered automatically by build.py
            continue
        if not hit:
            add("E-SECTION", "-", "required section '%s' has no heading in the draft" % title, title)
            continue
        body = ""
        if hit["level"] <= 2:  # the heading's own text plus all its subsections, up to the next same-level heading
            i0 = blocks.index(hit)
            parts = []
            for b in blocks[i0 + 1:]:
                if b["kind"] == "heading" and b["level"] <= hit["level"]:
                    break
                if b["kind"] in ("para", "caption", "table"):
                    parts.append(b["text"])
            body = "\n".join(parts)
        if hit["level"] <= 2 and len(D.strip_markup(body, keep_gap=False).strip()) < 40:
            if "{{gap" in body.replace(" ", "").lower():
                add("W-SECTION-GAP", "-", "required section '%s' holds only a material-gap placeholder (author must supply it)" % title, title)
            else:
                add("E-SECTION", "-", "required section '%s' is (nearly) empty" % title, title)
        present.append(title)

    # ------------------------------------------------ length
    clean_body = D.strip_markup("\n".join(b["text"] for b in blocks if b["kind"] == "para"), lang=lang)
    clean_body = D.CITE_RE.sub("", clean_body)
    length = {"cjk_chars": C.cjk_count(clean_body), "words": C.word_count(clean_body)}
    rng = plan.get("length") or {}
    if rng.get("unit") in length:
        v = length[rng["unit"]]
        if (rng.get("min") and v < rng["min"]) or (rng.get("max") and v > rng["max"]):
            add("W-LENGTH", "-", "body has %d %s; required %s-%s" % (v, rng["unit"], rng.get("min"), rng.get("max")))

    # ------------------------------------------------ figures/tables cited without a caption in the draft
    def _nums(pat, txt):
        out = set()
        for m in re.finditer(pat + r"\s*(\d+)((?:\s*(?:,|and|&|[-–]|、|和|至)\s*\d+)*)", txt):
            ns = [int(m.group(1))] + [int(x) for x in re.findall(r"\d+", m.group(2))]
            if re.search(r"[-–至]", m.group(2)) and len(ns) == 2:
                ns = list(range(ns[0], ns[1] + 1))
            out.update(n for n in ns if n < 60)
        return out
    para_txt = "\n".join(b["text"] for b in blocks if b["kind"] == "para")
    cap_txt = [b["text"] for b in blocks if b["kind"] in ("caption", "table")]
    for label, pat in (("Fig", r"(?:\bFig(?:ure)?s?\.?|图)"), ("Table", r"(?:\bTables?|表)")):
        cited = _nums(pat, para_txt)
        captioned = set()
        for t in cap_txt:
            m = re.match(r"\s*(?:\*\*)?" + pat + r"\s*(\d+)", t)
            if m:
                captioned.add(int(m.group(1)))
        gap_txt = " ".join(a.get("text", "") for sp in spans for a in sp["anchors"] if a["type"] == "gap")
        for n in sorted(cited - captioned):
            if re.search(r"(?:Fig(?:ure)?\.?|图|Table|表)\s*%d\b" % n, gap_txt):
                continue  # declared missing in a {{gap}}
            add("E-CAPTION", "-", "%s %d is cited in the text but has no caption paragraph in the draft "
                "(add one from the material, translated, or a {{gap}} if the material has none)" % (label, n))

    # ------------------------------------------------ a "Table N" caption must be followed by the table itself
    for bi, b in enumerate(blocks):
        if b["kind"] == "caption" and re.match(r"\s*(?:\*\*)?(?:Table|表)\s*\d+", b["text"], re.I):
            nxt = next((x for x in blocks[bi + 1:] if x["kind"] != "note"), None)
            gap_here = "{{gap" in b["text"].replace(" ", "").lower()
            if not gap_here and (nxt is None or nxt["kind"] != "table"):
                add("E-TABLE", "-", "'%s' has a caption but no table rows after it: reproduce the table from the "
                    "material as a markdown table (values verbatim, headers translated) or mark it {{gap}}" % b["text"][:40])

    # ------------------------------------------------ abstract numbers vs body
    def nums_in(secpat):
        out = set()
        for s in spans:
            if re.search(secpat, s["section"], re.I):
                out |= {n["raw"] for n in C.extract_numbers(D.span_plain(s["text"]))}
        return out
    abs_nums = nums_in(r"abstract|摘要|conclusion|结论")
    body_nums = set()
    for s in spans:
        if not re.search(r"abstract|摘要|conclusion|结论|title|标题", s["section"], re.I):
            body_nums |= {n["raw"] for n in C.extract_numbers(D.span_plain(s["text"]))}
    for n in sorted(abs_nums - body_nums):
        try:
            if float(n.replace(",", "")) <= 10 and "." not in n:
                continue
        except ValueError:
            pass
        add("W-ABSTRACT-NUM", "-", "Abstract/Conclusion states %s but the body never does (abstract-body consistency)" % n)

    # ------------------------------------------------ acronyms
    seen_def = set()
    flagged = set()
    text_for_acro = D.CITE_RE.sub("", D.strip_markup(full, keep_gap=False, lang=lang))
    for m in ACRO_RE.finditer(text_for_acro):
        a = m.group(1).rstrip("s")
        if a in COMMON_ACRO or a in seen_def or a in flagged or len(a) < 2 or a.isdigit():
            continue
        if re.search(r"\d", a) or re.match(r"[-‐–]\d", text_for_acro[m.end():m.end() + 2]):
            continue  # product/standard codes (e.g. ASTM-style or catalogue codes) are names, not acronyms to define
        win = text_for_acro[max(0, m.start() - 3):m.end() + 2]
        if "(" in win or "（" in win:
            seen_def.add(a)
            continue
        after = text_for_acro[m.end():m.end() + 2]
        before = text_for_acro[max(0, m.start() - 160):m.start()]
        if re.match(r"\s*[)）]", after) and max(before.rfind("("), before.rfind("（")) > max(before.rfind(")"), before.rfind("）")):
            seen_def.add(a)  # "（scanning electron microscopy, SEM）" style definition
            continue
        if not re.search(r"[A-Za-z]", a[1:]) and not a[0].isalpha():
            continue
        ctx_before = text_for_acro[:m.start()]
        if re.search(r"\(\s*%s\s*\)|（\s*%s\s*）" % (re.escape(a), re.escape(a)), ctx_before):
            seen_def.add(a)
            continue
        flagged.add(a)
        add("W-ACRONYM", "-", "acronym %s used without a prior '(…%s)' definition" % (a, a))

    cited = {rid for s in spans for rid in s["cites"]}
    for rid in refs:
        if rid not in cited and rid != "R0":
            issues.append({"code": "I-UNCITED-REF", "sev": "I", "span": "-", "section": "", "msg": rid})

    counts = {}
    for i in issues:
        counts[i["code"]] = counts.get(i["code"], 0) + 1
    n_nums = sum(len(s.get("numbers", [])) for s in spans)
    n_ok = sum(1 for s in spans for n in s.get("numbers", []) if n["status"] in ("exact", "rounded", "scaled", "calc_verified", "task_number", "auto_reanchored"))
    anchored = sum(1 for s in spans if s["anchors"])
    report = {
        "summary": {
            "errors": sum(1 for i in issues if i["sev"] == "E"), "warnings": sum(1 for i in issues if i["sev"] == "W"),
            "spans": len(spans), "anchored_spans": anchored, "numbers": n_nums, "numbers_verified": n_ok,
            "citations": sum(len(s["cites"]) for s in spans), "sections_present": present,
            "length": length, "codes": counts,
        },
        "issues": issues,
        "spans": spans,
    }
    C.write_json(os.path.join(C.WORK, "check_report.json"), report)
    import time
    with open(os.path.join(C.WORK, "check_history.jsonl"), "a", encoding="utf-8") as hf:
        hf.write(json.dumps({"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "errors": report["summary"]["errors"],
                             "warnings": report["summary"]["warnings"], "codes": counts}, ensure_ascii=False) + "\n")
    sm = report["summary"]
    print("check: %d errors, %d warnings | spans %d (anchored %d) | numbers %d (verified %d) | citations %d | length %s" % (
        sm["errors"], sm["warnings"], sm["spans"], anchored, n_nums, n_ok, sm["citations"], length))
    top_of = {}
    cur_top = None
    for b in blocks:
        if b["kind"] == "heading" and b["level"] <= 2:
            cur_top = b["text"].strip()
        top_of[id(b)] = cur_top

    def in_section(b, title):
        t = (top_of.get(id(b)) or "").lower()
        return bool(title) and (title.lower() in t or (t and t in title.lower()))

    # coverage: numeric Results/Discussion paragraphs of the material that no sentence anchors (key results left out?)
    used = {i for sp in spans for i in sp.get("src_ids", [])}
    uncovered = [uid for uid, u in units.items() if u.get("primary") and u.get("kind") == "para"
                 and not re.search(r"intro|background|related|abstract|front|title|refer|acknowl|funding|引言|前言|背景|摘要|致谢|参考",
                                   u.get("section") or "-", re.I)
                 and len(C.extract_numbers(u["text"])) >= 2 and uid not in used
                 and not uid.startswith("CASE-") and not uid.endswith("-ocr")]
    req_titles = " ".join(str(x.get("title") if isinstance(x, dict) else x) for x in plan.get("required_sections") or [])
    if not re.search(r"result|结果", req_titles, re.I):
        uncovered = []  # e.g. an Introduction-only task: unused result paragraphs are out of scope
    else:
        uncovered = [uid for uid in uncovered if re.search(r"result|discussion|结果|讨论|finding", units[uid].get("section") or "", re.I)]
    if uncovered:
        print("coverage: %d numeric paragraphs of the material (outside the introduction) are not used: %s (include their key "
              "findings unless deliberately out of scope)" % (len(uncovered), ", ".join(uncovered[:20])))

    rng = plan.get("length") or {}
    if rng.get("unit") in length and rng.get("max"):
        v = length[rng["unit"]]
        verdict = "OK" if rng["min"] <= v <= rng["max"] else ("TOO LONG by %d: shorten" % (v - rng["max"]) if v > rng["max"]
                                                              else "TOO SHORT by %d: expand" % (rng["min"] - v))
        per = []
        for sec in plan.get("required_sections") or []:
            body = D.strip_markup("\n".join(b["text"] for b in blocks if b["kind"] == "para"
                                             and in_section(b, sec.get("title"))), lang=lang)
            n = C.cjk_count(body) if rng["unit"] == "cjk_chars" else C.word_count(body)
            if sec.get("budget") or n:
                per.append("%s %d/%s" % (sec.get("title"), n, sec.get("budget", "-")))
        print("length: %d %s, required %s-%s -> %s | per section (actual/budget): %s" % (
            v, rng["unit"], rng["min"], rng["max"], verdict, ", ".join(per)))
        if v > rng["max"] or v < rng["min"]:
            # Proportional fix: move the total to 5% inside the range, spread over the sections furthest from budget.
            goal = rng["max"] - 0.05 * (rng["max"] - rng["min"]) if v > rng["max"] else rng["min"] + 0.1 * (rng["max"] - rng["min"])
            need = goal - v  # negative = cut
            rows = []
            for sec in plan.get("required_sections") or []:
                bud = sec.get("budget") or 0
                body = D.strip_markup("\n".join(b["text"] for b in blocks if b["kind"] == "para"
                                                 and in_section(b, sec.get("title"))), lang=lang)
                n = C.cjk_count(body) if rng["unit"] == "cjk_chars" else C.word_count(body)
                dev = (n - bud) if need < 0 else (bud - n)
                if bud and dev > 0:
                    rows.append((sec.get("title"), dev))
            tot = sum(d for _, d in rows) or 1
            fix = ["%s %+d" % (t, int(round(need * d / tot))) for t, d in rows if abs(need * d / tot) >= 5]
            print("LENGTH FIX (one round, total %+d %s): apply these changes as ONE python edit script (or at most two whole-file "
                  "rewrites per response), then build.py once: %s" % (int(need), rng["unit"], ", ".join(fix) or
                                                                       "adjust the longest sections"))
    if not quiet:
        shown = [i for i in issues if i["sev"] == "E"][:15]
        for i in shown:
            print("  %s [%s] %s: %s" % (i["code"], i["span"], i["section"][:24], i["msg"][:220]))
        more = len([i for i in issues if i["sev"] == "E"]) - len(shown)
        if more > 0:
            print("  ... %d more errors in work/check_report.json" % more)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
