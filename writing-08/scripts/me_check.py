#!/usr/bin/env python3
"""Audit the Methods & Experiments draft against the sources and the element ledger (called by me_finalize.py).

Usage: python3 -B me_check.py [--work /app/work] [--draft work/draft_full.md] [--quiet]
Writes work/check_report.json and appends to work/check_history.jsonl.

Codes (E = must fix, W = fix or accept):
 E-NUM-UNTRACED    a number that appears in no source (after rounding) and in no ledger value: an invented value
 E-DRAFT-VALUE     revise mode: a number kept from the supplied draft that the materials do not support
 E-UNIT-UNSOURCED  a unit after a number that appears nowhere in the materials
 E-COVERAGE        one of the six required elements has no section/heading and no content
 W-NUM-OFFANCHOR   a number found in the materials but not in the sources of the sentence's anchors
 W-NO-ANCHOR       a sentence with numbers but no [[anchor]]
 W-ANCHOR-UNKNOWN  an [[anchor]] that is neither a ledger id nor a source locator
 W-NO-CONFIRM-MARK ledger has conflict/missing items but the prose never marks anything for confirmation
 W-LIMIT-GENERIC   limitation sentences without a concrete scenario
 W-COMPRESSED      a procedure paragraph that packs many actions into one sentence
"""
import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from me_common import DEFAULT_WORK, elapsed_note, norm_text, now, parse_numbers, read_json, read_text  # noqa: E402

ANCHOR = re.compile(r"\[\[([^\[\]]+)\]\]")
CITE_NUM = re.compile(r"\[(\d{1,3}(?:\s*[-,–]\s*\d{1,3})*)\]")
FIGREF = re.compile(r"(?:Fig(?:ure)?s?\.?|Table|Eq\.?|Step|S|Supplementary\s+(?:Fig(?:ure)?|Table)\.?|图|表|式|步骤|附表)\s*S?(\d+)", re.I)
CONFIRM = re.compile(r"待(?:作者)?确认|需(?:作者)?确认|作者确认|未报告|材料未|to be confirmed|to confirm|not reported|"
                     r"author (?:to )?confirm|unclear|unknown|not stated|not specified|not given|TBC|\[TO CONFIRM", re.I)
CATS = {
    "steps": r"procedure|protocol|steps?|workflow|pipeline|intervention|method(?:s)? (?:overview|steps)|training procedure|流程|步骤|干预|操作|方法概述|实验流程|技术路线",
    "setup": r"setup|set-up|setting|environment|hardware|software|implementation|runs?|seed|repetition|设置|环境|实现|硬件|软件|重复|种子",
    "parameters": r"parameter|hyperparameter|configuration|参数|超参",
    "data": r"data|dataset|sample|participant|patient|subject|split|材料|数据|样本|受试|患者|划分",
    "controls": r"control|baseline|comparison|metric|statistic|evaluation|outcome|对照|基线|比较|指标|统计|评价|结局",
    "repro_limits": r"reproduc|availability|limitation|scope|threat|复现|获取|局限|限制|适用范围",
}
UNIT_AFTER = re.compile(r"(?<![A-Za-z])(\d+(?:\.\d+)?)\s*(mm³|cm³|μm³|mm²|cm²|[munkμµ]?(?:mol/L|g/L|g/kg|g|L|l|M|m|s|Pa|N|J|W|Hz|V|A)"
                        r"|°C|℃|kDa|bp|kV|mA|rpm|GB|MB|h|min)(?![A-Za-z0-9])")
GENERIC_LIM = re.compile(r"small sample size|further (?:research|studies) (?:is|are) needed|has (?:some|several) limitations|"
                         r"样本量较小|有待进一步研究|存在一定局限", re.I)
DRAFT_WORD = re.compile(r"draft|初稿|草稿|原稿|原文写|written as|was given as", re.I)
ABBREV = re.compile(r"(?:\bFigs?|\bal|\be\.g|\bi\.e|\bvs|\bNo|\bEq|\bRef|\bapprox|\bca|\bcf|\bresp|\bv)\.$", re.I)
PARAM_KW = [
    ("lr", r"learning[ -]?rates?|\blr\b|学习率"), ("batch", r"batch[ -]?sizes?|批大小|批量"),
    ("epoch", r"epochs?|轮次|训练轮|\d\s*轮"), ("step", r"(?:training|warm-?up|max|total) steps|steps?\b|步数"),
    ("warmup", r"warm-?up|预热"), ("seed", r"seeds?|种子"), ("dropout", r"dropout"), ("decay", r"weight[ -]?decay|衰减"),
    ("rank", r"\brank\b|秩"), ("threshold", r"thresholds?|阈值|significan|p-?values?|\bP\s*[<≤]|α|alpha|显著|cut-?off|截断"), ("layer", r"layers?|层"),
    ("repeat", r"repeat|replicat|runs?\b|重复|次实验"), ("temp", r"°C|℃|temperature|温度"),
    ("time", r"minutes?|\bmin\b|hours?|\bh\b|seconds?|分钟|小时|秒"), ("week", r"weeks?|周"),
    ("session", r"sessions?|次/周|次透析|节"), ("conc", r"\bmM\b|µM|μM|mg/mL|mg/kg|concentration|浓度"),
    ("speed", r"rpm|×\s*g|\bkV\b|\bmA\b|电压|电流"), ("size", r"participants|patients|samples|subjects|受试者|患者|例|样本"),
    ("percent", r"%|percent|百分"), ("ratio", r"ratio|split|比例|划分"),
]
PARAM_KW_RX = [(k, re.compile(rx, re.I)) for k, rx in PARAM_KW]
KW_GROUP = {"epoch": "sched", "step": "sched", "warmup": "sched", "repeat": "sched", "time": "sched", "week": "sched",
            "session": "sched", "size": "count", "percent": "count", "ratio": "count"}
CLAUSE = re.compile(r"[，,；;。:：、()（）|\[\]【】]")


def kw_near(text, start, end):
    """Parameter keywords in the same clause as a number (used to demand a source about the same quantity)."""
    before = CLAUSE.split(text[max(0, start - 40):start])[-1]
    after = CLAUSE.split(text[end:end + 25])[0]
    return {k for k, rx in PARAM_KW_RX if rx.search(before + " " + after)}


def kw_ok(kws, ctx):
    groups = {KW_GROUP.get(k, k) for k in kws}
    return any(rx.search(ctx) for k, rx in PARAM_KW_RX if k in kws or KW_GROUP.get(k, k) in groups)


SENT_END = re.compile(r"(?:[。！？]|[.!?](?=\s|$|\[\[))((?:\s*\[\[[^\]]+\]\])*)")


def split_sections(md):
    out, head, buf = [], "", []
    for line in md.splitlines():
        h = re.match(r"^\s{0,3}#{1,6}\s+(.*)$", line)
        if h:
            if buf:
                out.append((head, "\n".join(buf)))
            head, buf = h.group(1).strip(), []
            continue
        buf.append(line)
    if buf:
        out.append((head, "\n".join(buf)))
    return out


def sentences(text):
    text = re.sub(r"[ \t]+", " ", text).strip()
    out, start = [], 0
    for m in SENT_END.finditer(text):
        if m.start() < start:
            continue
        if text[m.start()] in ".!?":
            rest = text[m.end():].lstrip()
            if rest and not re.match(r"[A-Z一-鿿(\[\"“*`\-]", rest):
                continue
            if ABBREV.search(text[max(start, m.start() - 8):m.start() + 1]):
                continue
            if re.search(r"\d$", text[max(0, m.start() - 1):m.start()]) and re.match(r"\d", text[m.start() + 1:m.start() + 2] or ""):
                continue
        seg = text[start:m.end()].strip()
        if seg:
            out.append(seg)
        start = m.end()
    tail = text[start:].strip()
    if tail:
        if out and re.fullmatch(r"(?:\[\[[^\]]+\]\]\s*)+", tail):
            out[-1] += " " + tail
        else:
            out.append(tail)
    return out


def masked_numbers(sent):
    s = norm_text(sent)
    mask = [False] * len(s)
    for rx in (ANCHOR, CITE_NUM, FIGREF):
        for m in rx.finditer(s):
            for i in range(m.start(), m.end()):
                mask[i] = True
    for rx in (r"^\s*(?:[-*]|\d+[.)、])\s", r"\b[A-Za-z]{1,8}-\d+[A-Za-z]?\b", r"\b[A-Za-z]+\d+[A-Za-z0-9]*\b",
               r"\b\d+[A-Za-z]+\d+\w*", r"https?://\S+", r"\b10\.\d{4,9}/\S+", r"\bL\d+\b", r"\b[A-Z]\d{1,3}-P\d{2,4}\b",
               r"(?i)\b(?:\d+)(?:st|nd|rd|th)\b", r"\b(?:19|20)\d{2}\b(?=\s*[)\]]|\s*;)"):
        for m in re.finditer(rx, s):
            for i in range(m.start(), m.end()):
                mask[i] = True
    return [n for n in parse_numbers(s) if not mask[n["start"]]]


def fact_match(n, fx):
    v, dec, src = n["value"], n["decimals"], fx.get("value")
    if not isinstance(src, (int, float)):
        return False
    half = 0.5 * (10 ** (-dec)) + 1e-12
    if abs(v - src) <= half or abs(v - abs(src)) <= half:
        return True
    if src != 0 and abs(v - src) <= 1e-9 * abs(src):
        return True
    if n["pct"] and abs(src) <= 1.0 and abs(v - src * 100) <= half:
        return True
    if not n["pct"] and fx.get("unit") == "%" and abs(v) <= 1 and abs(v * 100 - src) <= 0.5 * 10 ** (-max(0, dec - 2)):
        return True
    return False


def load_jsonl(path):
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    out.append(json.loads(line))
    except OSError:
        pass
    return out


def ledger_index(ledger):
    idx = {}
    for sec, items in ledger.items():
        if sec.startswith("_") or not isinstance(items, list):
            continue
        for it in items:
            if isinstance(it, dict) and it.get("id"):
                idx[str(it["id"])] = dict(it, _sec=sec)
    return idx


def run(work, draft_path=None, quiet=False):
    draft_path = draft_path or os.path.join(work, "draft_full.md")
    md = read_text(draft_path)
    if not md.strip():
        return {"errors": 1, "warnings": 0, "issues": [{"code": "E-EMPTY", "section": "-", "sentence": "", "msg": "no draft"}],
                "numbers": [], "numbers_total": 0, "numbers_traced": 0, "numbers_untraced": 0, "coverage": {}}
    facts = [f for f in load_jsonl(os.path.join(work, "facts.jsonl")) if f.get("src_kind") != "draft"]
    units = {u["loc"]: u for u in load_jsonl(os.path.join(work, "units.jsonl"))}
    ledger = read_json(os.path.join(work, "ledger.json"), {}) or {}
    idx = ledger_index(ledger)
    state = read_json(os.path.join(work, "me_state.json"), {}) or {}
    draft_text = " ".join(u["text"] for u in units.values() if u.get("kind") == "draft")
    draft_nums = {n["raw"] for n in parse_numbers(draft_text)}
    issues, numbers = [], []

    def add(code, sec, sent, msg):
        issues.append({"code": code, "section": sec, "sentence": sent[:300], "msg": msg})

    secs = split_sections(md)
    for head, block in secs:
        q_sec = bool(re.search(r"confirm|question|open item|确认|追问|待定|问题", head, re.I))
        for para in [p for p in re.split(r"\n\s*\n", block) if p.strip()]:
            is_table = para.lstrip().startswith("|")
            para_a = re.sub(r"(?m)^\s*(?:\d+[.)\u3001]|[-*+])\s+", "", para)
            sents = [ln for ln in para.splitlines() if ln.strip().startswith("|")] if is_table else sentences(para_a)
            if not is_table and len(re.findall(r"[,，;；]", para)) > 14 and len(sentences(para)) <= 2 and \
                    re.search(r"step|procedure|步骤|流程|操作", head, re.I):
                add("W-COMPRESSED", head, para, "many actions packed into 1-2 sentences: split into ordered steps")
            for s in sents:
                ids = [x.strip() for m in ANCHOR.finditer(s) for x in re.split(r"[,;]", m.group(1)) if x.strip()]
                clean = ANCHOR.sub("", s)
                if is_table and re.match(r"^\|\s*[-:| ]+\|?\s*$", clean.strip()):
                    continue
                pool_locs = set()
                for i in ids:
                    if i in idx:
                        for r in idx[i].get("_sources", []):
                            if r.get("loc"):
                                pool_locs.add(r["loc"])
                    elif i in units:
                        pool_locs.add(i)
                    else:
                        add("W-ANCHOR-UNKNOWN", head, clean, f"anchor [[{i}]] is not a ledger id or a source locator")
                pool_text = " ".join(units[l]["text"] for l in pool_locs if l in units)
                ledger_vals = " ".join(str(idx[i].get(k, "")) for i in ids if i in idx for k in ("value", "size", "split", "version"))
                nums = masked_numbers(clean)
                for n in nums:
                    rec = {"raw": n["raw"], "value": n["value"], "section": head, "sentence": clean[:200], "anchors": ids}
                    hit = None
                    local = [f for f in facts if f["loc"] in pool_locs]
                    hit = next((f for f in local if fact_match(n, f)), None)
                    if hit is None and any(fact_match(n, {"value": m["value"], "unit": ""}) for m in parse_numbers(ledger_vals)):
                        rec.update({"status": "traced", "loc": "ledger " + ",".join(ids)})
                        numbers.append(rec)
                        continue
                    if hit is not None:
                        rec.update({"status": "traced", "fid": hit["fid"], "loc": hit["loc"]})
                    else:
                        kws = kw_near(norm_text(clean), n["start"], n["end"])
                        cands = [f for f in facts if fact_match(n, f)]
                        quoting = is_table or q_sec or (n["raw"] in draft_nums and DRAFT_WORD.search(clean))
                        if kws and not quoting:  # a parameter-like number must come from a source about the same quantity
                            ok = [f for f in cands if kw_ok(kws, f.get("context", ""))]
                            if cands and not ok and not (n["value"] == int(n["value"]) and n["value"] <= 3 and n["decimals"] == 0):
                                rec.update({"status": "UNSUPPORTED", "fid": cands[0]["fid"], "loc": cands[0]["loc"]})
                                add("E-PARAM-UNSUPPORTED", head, clean, f"'{n['raw']}' is used as {'/'.join(sorted(kws))} here, but "
                                    f"the materials have this number only in an unrelated context ({cands[0]['loc']}). Fix: if a "
                                    "source gives this quantity, add that source's [[locator]] after the sentence; otherwise "
                                    "replace the number with a [to be confirmed] mark. (Do not read the scripts.)")
                                numbers.append(rec)
                                continue
                            cands = ok or cands
                        hit = cands[0] if cands else None
                        if hit is not None:
                            rec.update({"status": "traced-elsewhere", "fid": hit["fid"], "loc": hit["loc"]})
                            if ids and (n["decimals"] > 0 or n["value"] > 12):
                                add("W-NUM-OFFANCHOR", head, clean, f"{n['raw']} found at {hit['loc']}, not in the anchors' sources {sorted(pool_locs)[:4]}")
                        elif n["value"] == int(n["value"]) and 0 <= n["value"] <= 12 and not n["pct"] and n["decimals"] == 0:
                            rec.update({"status": "small-int-unverified"})
                        else:
                            rec.update({"status": "UNTRACED"})
                            code = "E-DRAFT-VALUE" if n["raw"] in draft_nums else "E-NUM-UNTRACED"
                            if code == "E-DRAFT-VALUE" and (q_sec or DRAFT_WORD.search(clean)):
                                code = "W-DRAFT-QUOTED"  # the draft value is quoted to explain a correction
                            add(code, head, clean, f"number {n['raw']} is in no source: replace it with the source value (and its "
                                "[[locator]]), delete it, or write a [to be confirmed] mark without a number. (Do not read the scripts.)")
                    numbers.append(rec)
                if nums and not ids and not is_table:
                    add("W-NO-ANCHOR", head, clean, "sentence with numbers has no [[anchor]]")
    # units
    mat = " ".join(u["text"] for u in units.values() if u.get("kind") not in ("draft",))
    normu = lambda x: x.replace("^3", "³").replace("mm3", "mm³").replace("cm3", "cm³").replace("^2", "²").replace("µ", "μ")
    mt = normu(mat)
    seen = set()
    for head, block in secs:
        for m in UNIT_AFTER.finditer(ANCHOR.sub("", block)):
            u = normu(m.group(2))
            if u in seen or u in ("h", "min", "s", "m", "l", "A", "M", "N", "W", "V", "g", "L"):
                continue
            if not re.search(r"(?<![A-Za-z])" + re.escape(u) + r"(?![A-Za-z])", mt):
                seen.add(u)
                add("E-UNIT-UNSOURCED", head, m.group(0), f"unit '{u}' appears nowhere in the materials")
    # coverage of the six elements: headings first, body text as fallback
    heads = " | ".join(h for h, _ in secs)
    coverage = {}
    for cat, rx in CATS.items():
        if re.search(rx, heads, re.I):
            coverage[cat] = "heading"
        elif len(re.findall(rx, md, re.I)) >= 3:
            coverage[cat] = "body"
        else:
            coverage[cat] = "MISSING"
            add("E-COVERAGE", "-", "", f"element '{cat}' has no section and almost no content: add a subsection")
    pending = [i for i in idx.values() if str(i.get("status", "")).lower() in ("conflict", "missing", "author-confirm")]
    if pending and not CONFIRM.search(ANCHOR.sub("", md)):
        add("W-NO-CONFIRM-MARK", "-", "", f"{len(pending)} ledger items are conflict/missing but the text marks nothing "
            "as 'to be confirmed': mark them where they occur")
    lim_text = "\n".join(b for h, b in secs if re.search(r"limitation|局限|限制|threat", h, re.I))
    if lim_text and GENERIC_LIM.search(lim_text) and not re.search(r"\d|when|if|under|当|若|如果|在.{0,12}时", lim_text):
        add("W-LIMIT-GENERIC", "limitations", lim_text[:200], "generic limitation wording: name the failure scenario")
    ne = sum(1 for i in issues if i["code"].startswith("E"))
    counts = {}
    for i in issues:
        counts[i["code"]] = counts.get(i["code"], 0) + 1
    traced = sum(1 for n in numbers if n["status"] in ("traced", "traced-elsewhere"))
    rep = {"draft": draft_path, "time": now(), "errors": ne, "warnings": len(issues) - ne, "counts": counts,
           "numbers_total": len(numbers), "numbers_traced": traced,
           "numbers_small_int": sum(1 for n in numbers if n["status"] == "small-int-unverified"),
           "numbers_untraced": sum(1 for n in numbers if n["status"] == "UNTRACED"), "coverage": coverage,
           "confirm_marks": len(CONFIRM.findall(ANCHOR.sub("", md))), "issues": issues, "numbers": numbers}
    with open(os.path.join(work, "check_report.json"), "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)
    with open(os.path.join(work, "check_history.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({k: rep[k] for k in ("time", "errors", "warnings", "counts", "numbers_total", "numbers_traced",
                                                 "numbers_untraced")}) + "\n")
    if not quiet:
        print(f"me_check: {ne} errors, {len(issues) - ne} warnings; numbers traced {traced}/{len(numbers)}, untraced "
              f"{rep['numbers_untraced']}; coverage {coverage}. {elapsed_note(work)}")
        for i in sorted(issues, key=lambda x: not x["code"].startswith("E"))[:40]:
            print(f"{i['code']:18} [{i['section'][:30]}] {i['msg']}" + (f" :: {i['sentence'][:140]}" if i["sentence"] else ""))
    return rep


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default=DEFAULT_WORK)
    ap.add_argument("--draft", default=None)
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()
    run(a.work, a.draft, a.quiet)


if __name__ == "__main__":
    main()
