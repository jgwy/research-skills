#!/usr/bin/env python3
"""Step 4: audit a Results/Discussion draft against the fact base and the findings ledger.

Usage: python3 rd_check.py [--draft /app/work/draft.md] [--work /app/work] [--quiet]
Writes work/check_report.json and appends a summary line to work/check_history.jsonl. Exit code 0 always.

Draft conventions: Markdown; a heading containing Results/结果 and one containing Discussion/讨论 (a combined
"Results and Discussion" heading is allowed, then subsections are used); a Limitations/局限 heading or paragraph.
Anchors [[R1]], [[D2]], [[L1]], [[F00012]] after a sentence link it to ledger ids or fact ids; rd_finalize.py turns
anchors into the evidence map and removes them from the clean deliverable.

Codes (E = must fix, W = fix or justify in the change log):
 E-NUM-UNTRACED   number not found in the materials (after rounding / % conversion) and not a logged derivation
 W-NUM-DERIVED    number equals a difference/ratio/percent change of anchored values: keep, and say it is computed
 E-SIG-UNSUPPORTED 'significant/显著' for a finding whose tier is not SIG-* and no p/CI in the sentence
 E-NS-AS-EFFECT   an NS finding written as a difference without 'not significant'/'未达显著'
 E-CAUSAL-ASSOC   causal verb attached to a SIG-OBS / NS / NO-TEST finding
 W-RESULTS-CAUSAL causal verb in the Results section
 W-RESULTS-INTERP interpretation word in Results (suggests, indicates, may, 表明, 提示...) -> move to Discussion
 W-RESULTS-CITE   literature citation inside Results
 E-CITE-UNKNOWN   citation not in the material reference list
 W-DISC-UNANCHORED Discussion paragraph with neither an anchor nor a citation
 W-SPECULATION    mechanism language in Discussion without a hedge
 W-OVERCLAIM      prove/first/remarkable/dramatic/证实/首次/突破...
 W-ERRBAR         draft names SD/SEM/CI differently from the caption, or names it when the caption does not
 W-FIG-MISSING    a figure/table in the materials is never referred to in Results
 W-NEG-MISSING    an NS finding from the ledger is never anchored (negative results must be reported)
 W-NO-ANCHOR      sentence with numbers but no anchor
 W-NUM-OFFANCHOR  number found in the materials but not among the anchored finding's values
 E-UNIT-UNSOURCED a unit written after a number that appears nowhere in the materials (a unit the materials never give)
 W-LIMITS         no limitations, < 2 specific categories, or only generic wording
 W-TREND          'trend/趋势' for an NS finding without the p value
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rd_common import DEFAULT_WORK, elapsed_note, norm_text, now, parse_numbers, read_json, read_text, values_match  # noqa: E402

CAUSAL = re.compile(r"\b(caus(?:e|es|ed|ing)|led to|lead(?:s)? to|result(?:s|ed)? in|induc(?:e|es|ed)|driv(?:e|es|en)|"
                    r"due to|because of|attributable to|is responsible for|determin(?:es|ed) by|mediat(?:es|ed)|"
                    r"triggers?|triggered|promot(?:es|ed)|enhanc(?:es|ed))\b|"
                    r"导致|引起|造成|促使|促进了|由于|因为|归因于|决定了|介导", re.I)
INTERP = re.compile(r"\b(suggest(?:s|ing|ed)?|indicat(?:e|es|ing)|impl(?:y|ies)|likely|possibly|may reflect|might|"
                    r"we (?:propose|speculate|hypothesi[sz]e)|consistent with|in line with|"
                    r"this (?:is|was) because|explain(?:s|ed)?)\b|表明|提示|(?<![未没不])说明|可能|推测|机制",
                    re.I)
SIGW = re.compile(r"\bsignifican(?:t|tly|ce)\b|显著|统计学意义|统计学差异", re.I)
NEGATION = re.compile(r"\b(not|no|did not|was not|were not|failed to|neither|nor|non-?significant|n\.s\.)\b|"
                      r"未|无|没有|不显著|未达", re.I)
DIFFW = re.compile(r"\b(increas|decreas|higher|lower|greater|smaller|improv|reduc|elevat|enhanc|declin|rose|fell|more|less)\w*|"
                   r"升高|降低|增加|减少|高于|低于|改善|增强|减弱", re.I)
TREND = re.compile(r"\btrend(?:ed|s)?\b|\btend(?:ed|s)? to\b|趋势", re.I)
PVAL = re.compile(r"(?<![A-Za-z])[pP]\s*[<>=≤≥]|\bCI\b|置信区间")
MECH = re.compile(r"\b(mechanism|pathway|mediat\w+|via|through (?:the )?(?:activation|inhibition|regulation)|signal(?:l)?ing)\b|"
                  r"机制|通路|介导|信号", re.I)
HEDGE = re.compile(r"\b(may|might|could|possibly|potentially|likely|we (?:speculate|hypothesi[sz]e|propose)|"
                   r"remains? to be (?:tested|determined|confirmed)|one (?:possible|plausible) explanation|speculat\w*|"
                   r"hypothes\w+|unclear|unknown)\b|可能|推测|假设|有待|尚不清楚|或许|推测性", re.I)
OVER = re.compile(r"\b(prove[sd]?|proof|conclusively|undoubtedly|clearly demonstrat\w*|for the first time|unprecedented|"
                  r"remarkabl[ey]|dramatic(?:ally)?|striking(?:ly)?|breakthrough|definitive(?:ly)?|robustly confirm\w*)\b|"
                  r"证实|证明|首次|突破|显著优于所有|充分说明|毫无疑问", re.I)
ERRB = {"SD": re.compile(r"\bS\.?D\.?\b|standard deviation|标准差"),
        "SEM": re.compile(r"\bS\.?E\.?M\.?\b|\bSE\b|standard error|标准误"),
        "95% CI": re.compile(r"\b95\s*%\s*CI\b|confidence interval|置信区间")}
ANCHOR = re.compile(r"\[\[([^\[\]]+)\]\]")
CITE_NUM = re.compile(r"\[(\d{1,3}(?:\s*[-,–]\s*\d{1,3})*)\]")
CITE_AY = re.compile(r"\(([A-Z][A-Za-z\-']+(?: et al\.?| and [A-Z][A-Za-z\-']+)?),?\s+((?:19|20)\d{2})[a-z]?\)")
FIGREF = re.compile(r"(?:Fig(?:ure)?s?\.?|Table|Supplementary\s+(?:Fig(?:ure)?|Table)\.?|图|表|附图|附表)\s*S?(\d+)\s*([A-Ha-h](?:[-–,]\s*[A-Ha-h])*)?", re.I)
GENERIC_LIM = re.compile(r"\b(small sample size|further (?:research|studies) (?:is|are) needed|has (?:some|several) limitations)\b|"
                         r"样本量较小|有待进一步研究|存在一定局限", re.I)
LIM_CATS = {
    "sample": r"sample|cohort|participants?|patients?|mice|animals?|\bn\s*=|single[- ]cent|selection|样本|受试|动物|病例",
    "measurement": r"measur|assay|instrument|resolution|detection limit|self-report|bias|calibrat|测量|检测|仪器|分辨",
    "method/design": r"design|cross-section|in vitro|model|follow-up|duration|dose|control group|randomi|设计|模型|随访|剂量|对照",
    "statistics": r"power|multiple comparison|correct|confound|adjust|effect size|variance|statistic|p-?hack|效能|多重比较|混杂|校正|统计",
    "generalizability": r"generali[sz]|extrapolat|external validity|other (?:populations|species|settings)|推广|外推|普适",
}


def split_sections(md):
    """Return list of (section_kind, heading, text_block) with kind in results/discussion/limitations/other."""
    out = []
    cur_kind, cur_head, buf = "other", "", []
    for line in md.splitlines():
        h = re.match(r"^\s{0,3}#{1,6}\s+(.*)$", line) or re.match(r"^\s*\*\*(.{2,60})\*\*\s*$", line)
        if h:
            if buf:
                out.append((cur_kind, cur_head, "\n".join(buf)))
            buf = []
            cur_head = h.group(1).strip()
            low = cur_head.lower()
            lvl = len(re.match(r"^\s*(#*)", line).group(1))
            if lvl >= 3 and cur_kind in ("results", "discussion") and not re.search(
                    r"limitation|局限|^(?:\d+(?:\.\d+)*\s*)?(?:results?|结果)\b|^(?:\d+(?:\.\d+)*\s*)?(?:discussion|讨论)", low):
                continue  # a subsection inherits its parent section (e.g. "Principal finding" under Discussion)
            if lvl >= 3 and cur_kind == "limitations" and not re.search(r"limitation|局限", low):
                cur_kind = "discussion"  # e.g. "### Conclusions" after "### Limitations"
                continue
            if re.search(r"limitation|局限", low):
                cur_kind = "limitations"
            elif re.search(r"results? and discussion|结果与讨论|结果和讨论", low):
                cur_kind = "results"  # combined; subsections refine
            elif re.search(r"discussion|讨论|conclusion|结论", low):
                cur_kind = "discussion"
            elif re.search(r"result|结果|finding", low):
                cur_kind = "results"
            continue
        buf.append(line)
    if buf:
        out.append((cur_kind, cur_head, "\n".join(buf)))
    return out


SENT_END = re.compile(r"(?:[\u3002\uff01\uff1f]|[.!?](?=\s|$|\[\[))((?:\s*\[\[[^\]]+\]\])*)")
PCT_COL = re.compile(r"pct|percent|proportion|\(%\)|_%|\[%\]|百分|比例", re.I)
UNIT_AFTER = re.compile(r"(?<![A-Za-z])(\d+(?:\.\d+)?)\s*(mm³|cm³|μm³|mm\^?3|cm\^?3|mm²|cm²|[munkμµ]?(?:mol/L|g/L|g/kg|g|L|l|M|m|s|Pa|N|J|W|Hz)"
                        r"|°C|℃|kDa|bp)(?![A-Za-z0-9])")
THRESH = {0.05, 0.01, 0.001, 0.0001, 0.1}
ABBREV = re.compile(r"(?:\bFigs?|\bal|\be\.g|\bi\.e|\bvs|\bNo|\bEq|\bRef|\bapprox|\bca|\bcf|\bresp)\.$", re.I)


def sentences(text):
    """Split into sentences; [[anchors]] that follow the terminator stay with their sentence."""
    text = re.sub(r"\s+", " ", text).strip()
    out, start = [], 0
    for m in SENT_END.finditer(text):
        if m.start() < start:
            continue
        if text[m.start()] in ".!?":
            rest = text[m.end():].lstrip()
            if rest and not re.match(r"[A-Z\u4e00-\u9fff(\[\"\u201c]", rest):
                continue
            if ABBREV.search(text[max(start, m.start() - 8):m.start() + 1]):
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


def fact_match(n, fx):
    """Draft number n matches fact fx. Percent-aware: a draft '83%' matches only a percent fact, a computed
    pct_vs_ref, or a fraction (0.83); a plain draft number never matches through x100 or /100 unless the fact
    is a percent written as a fraction-less value."""
    v, dec, src = n["value"], n["decimals"], fx.get("value")
    if not isinstance(src, (int, float)):
        return False
    half = 0.5 * (10 ** (-dec)) + 1e-12
    kinds = fx.get("kinds") or []
    src_pct = (fx.get("unit") == "%" or "percent" in kinds or "pct_vs_ref" in kinds
               or bool(PCT_COL.search(fx.get("loc", "") + " " + fx.get("context", "")[:80])))
    if n["pct"]:
        if src_pct and abs(abs(v) - abs(src)) <= half:
            return True
        return (not src_pct) and abs(src) <= 1.0 and abs(abs(v) - abs(src) * 100.0) <= half
    if abs(v - src) <= half or abs(v - abs(src)) <= half:
        return True
    # plain fraction in the draft (0.83) for a percent fact (83%)
    return src_pct and abs(v) <= 1.0 and abs(v * 100.0 - src) <= 0.5 * (10 ** (-max(0, dec - 2))) + 1e-12


def masked_numbers(sent):
    """Numbers in a sentence excluding figure labels, citations, anchors, years in author-year cites, list markers."""
    s = norm_text(sent)
    mask = [False] * len(s)
    for rx in (ANCHOR, CITE_NUM, CITE_AY, FIGREF):
        for m in rx.finditer(s):
            for i in range(m.start(), m.end()):
                mask[i] = True
    for m in re.finditer(r"(?:^|\s)\d+[.)]\s", s[:6]):
        for i in range(m.start(), m.end()):
            mask[i] = True
    for m in re.finditer(r"\b(?:19|20)\d{2}\b(?=\s*[)\]]|\s*;)", s):
        for i in range(m.start(), m.end()):
            mask[i] = True
    for m in re.finditer(r"\b[A-Za-z]{1,8}-\d+[A-Za-z]?\b", s):  # IL-6, COVID-19, CD-31
        for i in range(m.start(), m.end()):
            mask[i] = True
    for m in re.finditer(r"(?i)\b(?:\d+)(?:st|nd|rd|th)\b|\b(?:one|two|three)-way\b|\b[A-Za-z]+\d+[A-Za-z0-9]*\b|\b\d+[A-Za-z]+\d+\w*", s):
        for i in range(m.start(), m.end()):
            mask[i] = True
    return [n for n in parse_numbers(s) if not mask[n["start"]]]


def load_facts(work):
    facts = []
    try:
        with open(os.path.join(work, "facts.jsonl"), encoding="utf-8") as f:
            for line in f:
                x = json.loads(line)
                if x.get("src_kind") != "draft":  # the draft under revision is not evidence
                    facts.append(x)
    except OSError:
        pass
    return facts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default=DEFAULT_WORK)
    ap.add_argument("--draft", default=None)
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()
    work = a.work
    if not a.draft:
        from rd_finalize import assemble
        assemble(work)
    draft_path = a.draft or os.path.join(work, "draft.md")
    md = read_text(draft_path)
    if not md.strip():
        print(f"ERROR: draft {draft_path} is empty or missing")
        sys.exit(0)
    facts = load_facts(work)
    fact_by_id = {f["fid"]: f for f in facts}
    ledger = read_json(os.path.join(work, "ledger.json"), {}) or {}
    findings = {f["id"]: f for f in ledger.get("findings", [])}
    dpoints = {d.get("id"): d for d in ledger.get("discussion_points", []) or []}
    refs = read_json(os.path.join(work, "refs.json"), []) or []
    ref_ids = {str(r.get("rid")) for r in refs if r.get("rid")}
    ref_text = " ".join(r.get("text", "") for r in refs).lower()
    figures = read_json(os.path.join(work, "figures.json"), []) or []
    issues = []
    numbers = []
    anchored = set()

    def add(code, sec, sent, msg):
        issues.append({"code": code, "section": sec, "sentence": sent[:300], "msg": msg})

    sections = split_sections(md)
    has_results = any(k == "results" for k, _, _ in sections)
    has_disc = any(k == "discussion" for k, _, _ in sections)
    has_lim = any(k == "limitations" for k, _, _ in sections) or bool(re.search(r"limitation|局限", md, re.I))
    if not has_results:
        add("W-STRUCTURE", "-", "", "no Results/结果 heading found")
    if not has_disc:
        add("W-STRUCTURE", "-", "", "no Discussion/讨论 heading found")
    results_text = ""
    lim_text = ""
    for kind, head, block in sections:
        if kind == "results":
            results_text += "\n" + block
        if kind == "limitations":
            lim_text += "\n" + block
        paras = [p for p in re.split(r"\n\s*\n", block) if p.strip()]
        for para in paras:
            if re.match(r"^\s*\|", para):  # markdown table: check numbers only
                pass
            para_has_support = bool(ANCHOR.search(para) or CITE_NUM.search(para) or CITE_AY.search(para))
            if kind == "discussion" and not para_has_support and len(para) > 120:
                add("W-DISC-UNANCHORED", kind, para, "Discussion paragraph without anchors or citations")
            for s in sentences(para):
                ids = [x.strip() for m in ANCHOR.finditer(s) for x in m.group(1).split(",")]
                anchored.update(ids)
                fnd = [findings[i] for i in ids if i in findings]
                tiers = {f["tier"] for f in fnd}
                clean = ANCHOR.sub("", s)
                # ---- numbers
                nums = masked_numbers(clean)
                pool_ids = set()
                for f in fnd:
                    for v in f.get("values", []) or []:
                        if isinstance(v, dict) and v.get("fid"):
                            pool_ids.add(v["fid"])
                pool_ids.update(i for i in ids if i in fact_by_id)
                pool = [fact_by_id[i]["value"] for i in pool_ids if i in fact_by_id]
                for f in fnd:
                    for v in f.get("values", []) or []:
                        t = v.get("text", "") if isinstance(v, dict) else str(v)
                        pool += [n["value"] for n in parse_numbers(t)]
                for n in nums:
                    hit = None
                    for fid in pool_ids:
                        fx = fact_by_id.get(fid)
                        if fx and fact_match(n, fx):
                            hit = fx
                            break
                    in_pool = hit is not None or any(values_match(n["value"], n["decimals"], x) for x in pool
                                                     if isinstance(x, (int, float)) and not n["pct"])
                    if hit is None:
                        for fx in facts:
                            if fact_match(n, fx):
                                hit = fx
                                break
                    rec = {"raw": n["raw"], "value": n["value"], "section": kind, "sentence": clean[:200]}
                    if hit is not None:
                        rec.update({"status": "traced", "fid": hit["fid"], "loc": hit["loc"], "context": hit["context"][:160]})
                        if (pool_ids and not in_pool and n["decimals"] > 0 and abs(n["value"]) not in THRESH
                                and not re.match(r"\s*%?\s*(?:CI|置信)", clean[n["end"]:n["end"] + 6])):
                            rec["status"] = "traced-elsewhere"
                            add("W-NUM-OFFANCHOR", kind, clean, f"{n['raw']} matches {hit['fid']} ({hit['loc']}) but not "
                                f"the anchored finding/facts {sorted(ids)}: check it is the right value or fix the anchor")
                    else:
                        der = derived(n, pool)
                        if der:
                            rec.update({"status": "derived", "formula": der})
                            add("W-NUM-DERIVED", kind, clean, f"{n['raw']} = {der}: state it is computed, keep in change log")
                        elif n["value"] == int(n["value"]) and 0 <= n["value"] <= 10 and not n["pct"] and n["decimals"] == 0:
                            rec.update({"status": "small-int-unverified"})
                        else:
                            rec.update({"status": "UNTRACED"})
                            add("E-NUM-UNTRACED", kind, clean, f"number {n['raw']} not found in materials: correct it to the source value, delete it, or (if "
                                f"you computed it) add {{\"text\": \"{n['raw']}\", \"derived\": \"<formula>\"}} to the finding's values")
                    numbers.append(rec)
                if nums and not ids and kind in ("results", "discussion"):
                    add("W-NO-ANCHOR", kind, clean, "sentence with numbers has no [[anchor]]")
                # ---- claim strength
                if SIGW.search(clean) and not NEGATION.search(clean):
                    if fnd and not (tiers & {"SIG-EXP", "SIG-OBS"}) and not PVAL.search(clean):
                        add("E-SIG-UNSUPPORTED", kind, clean, f"'significant' but anchored tier(s) {sorted(tiers)}")
                    elif not fnd and not PVAL.search(clean) and kind == "results":
                        add("E-SIG-UNSUPPORTED", kind, clean, "'significant' with no anchored finding and no p/CI")
                if "NS" in tiers and DIFFW.search(clean) and not NEGATION.search(clean):
                    add("E-NS-AS-EFFECT", kind, clean, "NS finding described as a difference without 'not significant'")
                if "NS" in tiers and TREND.search(clean) and not PVAL.search(clean):
                    add("W-TREND", kind, clean, "trend wording for an NS finding needs the p value and 'not significant'")
                if CAUSAL.search(clean) and not NEGATION.search(clean[:max(0, CAUSAL.search(clean).start())][-25:]):
                    if tiers & {"SIG-OBS", "NS", "NO-TEST", "FIG-ONLY"} and not HEDGE.search(clean):
                        add("E-CAUSAL-ASSOC", kind, clean, f"causal verb '{CAUSAL.search(clean).group(0)}' for tier(s) {sorted(tiers)}")
                    elif kind == "results":
                        add("W-RESULTS-CAUSAL", kind, clean, f"causal verb '{CAUSAL.search(clean).group(0)}' in Results")
                if kind == "results":
                    m = INTERP.search(clean)
                    if m and re.search(r"(?:arrows?|arrowheads?|asterisks?|symbols?|lines?|bars?|colou?rs?|box(?:es)?|"
                                       r"箭头|星号)\W{0,3}$", clean[:m.start()].rstrip()[-14:], re.I):
                        m = None  # "the arrow indicates ..." is a legend, not an interpretation
                    if m:
                        add("W-RESULTS-INTERP", kind, clean, f"interpretive '{m.group(0)}' in Results; move to Discussion")
                    if CITE_AY.search(clean) or (CITE_NUM.search(clean) and ref_ids):
                        add("W-RESULTS-CITE", kind, clean, "literature citation in Results; comparison belongs in Discussion")
                if kind == "discussion" and MECH.search(clean) and not HEDGE.search(clean):
                    add("W-SPECULATION", kind, clean, f"mechanism term '{MECH.search(clean).group(0)}' without hedge")
                m = OVER.search(clean)
                if m and not re.search(r"不等于|并非|不能|无法|未|not|cannot|does not|no ", clean[max(0, m.start() - 8):m.start()], re.I):
                    add("W-OVERCLAIM", kind, clean, f"overclaiming word '{m.group(0)}'")
                # ---- citations
                for m in CITE_NUM.finditer(clean):
                    for part in re.split(r"[,\s]+", m.group(1)):
                        rng = re.split(r"[-–]", part)
                        try:
                            ids_c = range(int(rng[0]), int(rng[-1]) + 1) if len(rng) == 2 else [int(rng[0])]
                        except ValueError:
                            continue
                        for c in ids_c:
                            if not ref_ids or str(c) not in ref_ids:
                                add("E-CITE-UNKNOWN", kind, clean, f"citation [{c}] not in the materials' reference list")
                for m in CITE_AY.finditer(clean):
                    surname = m.group(1).split()[0].lower()
                    if surname not in ref_text or m.group(2) not in ref_text:
                        add("E-CITE-UNKNOWN", kind, clean, f"citation ({m.group(1)}, {m.group(2)}) not in the reference list")
                # ---- error bar naming
                for fr in FIGREF.finditer(clean):
                    lab = ("Table " if fr.group(0).lower().startswith(("tab", "表")) else "Fig ") + fr.group(1)
                    cap = next((e for e in figures if re.sub(r"\D", "", e["label"]) == fr.group(1)
                                and e.get("is_table") == lab.startswith("Table")), None)
                    if not cap:
                        continue
                    for nm, rx in ERRB.items():
                        if NEGATION.search(clean):  # e.g. "the caption does not state SD or SEM"
                            continue
                        if rx.search(clean) and cap.get("errbar") and nm not in cap["errbar"]:
                            add("W-ERRBAR", kind, clean, f"draft says {nm} but {cap['label']} caption says {cap['errbar']}")
                        elif rx.search(clean) and cap.get("errbar_mentioned_undefined"):
                            add("W-ERRBAR", kind, clean, f"draft names {nm} but {cap['label']} caption leaves the spread undefined")
    # ---- units must come from the materials
    mat_text = ""
    try:
        with open(os.path.join(work, "units.jsonl"), encoding="utf-8") as fh:
            for line in fh:
                u = json.loads(line)
                if not re.search(r"draft|初稿|草稿", u.get("file", ""), re.I) and not u.get("kind", "").startswith("case:"):
                    mat_text += " " + u.get("text", "")
    except OSError:
        mat_text = ""
    if mat_text:
        norm = lambda x: x.replace("^3", "³").replace("mm3", "mm³").replace("cm3", "cm³").replace("^2", "²").replace("µ", "μ")
        mt = norm(mat_text)
        seen_u = set()
        for kind, head, block in sections:
            for m in UNIT_AFTER.finditer(ANCHOR.sub("", block)):
                unit = norm(m.group(2))
                if unit in seen_u:
                    continue
                if not re.search(r"(?<![A-Za-z])" + re.escape(unit) + r"(?![A-Za-z])", mt):
                    seen_u.add(unit)
                    add("E-UNIT-UNSOURCED", kind, m.group(0), f"unit '{unit}' appears nowhere in the materials; "
                        "write the number without a unit and say the unit is not given")
    # ---- coverage
    mentioned = {(m.group(0).lower().startswith(("tab", "表")), m.group(1)) for m in FIGREF.finditer(results_text + md)}
    _scope = (read_json(os.path.join(work, "consistency.json"), {}) or {}).get("scope") or []
    for e in figures:
        if _scope and e.get("label") not in _scope:
            continue  # only figures/tables the instruction puts in scope must be referred to
        num = re.sub(r"\D", "", e["label"].split()[-1] if e["label"].split() else "")
        if "S" in e["label"].upper().replace("FIG", "").replace("SUPPLEMENTARY", "") and "s" in e["label"].lower()[-3:]:
            continue
        if num and (e.get("is_table", False), num) not in mentioned:
            add("W-FIG-MISSING", "results", "", f"{e['label']} is in the materials but never referred to")
    for fid, f in findings.items():
        if f["tier"] == "NS" and fid not in anchored:
            add("W-NEG-MISSING", "-", "", f"negative finding {fid} ({f.get('statement', '')[:80]}) not reported")
        if fid not in anchored and f.get("priority", "primary") == "primary":
            add("W-FINDING-UNUSED", "-", "", f"primary finding {fid} never anchored in the draft")
    # ---- limitations
    lim_scope = lim_text or "\n".join(p for p in re.split(r"\n\s*\n", md) if re.search(r"limitation|局限", p, re.I))
    if not has_lim:
        add("W-LIMITS", "limitations", "", "no limitations paragraph")
    else:
        cats = [c for c, rx in LIM_CATS.items() if re.search(rx, lim_scope, re.I)]
        if len(cats) < 2:
            add("W-LIMITS", "limitations", lim_scope[:200], f"limitations cover {cats}; need >= 2 specific categories")
        if GENERIC_LIM.search(lim_scope) and not re.search(r"\d", lim_scope):
            add("W-LIMITS", "limitations", lim_scope[:200], "generic limitation wording without study-specific detail")
    n_e = sum(1 for i in issues if i["code"].startswith("E"))
    n_w = len(issues) - n_e
    counts = {}
    for i in issues:
        counts[i["code"]] = counts.get(i["code"], 0) + 1
    traced = sum(1 for n in numbers if n["status"] in ("traced", "traced-elsewhere"))
    report = {"draft": draft_path, "time": now(), "errors": n_e, "warnings": n_w, "counts": counts,
              "numbers_total": len(numbers), "numbers_traced": traced,
              "numbers_derived": sum(1 for n in numbers if n["status"] == "derived"),
              "numbers_untraced": sum(1 for n in numbers if n["status"] == "UNTRACED"),
              "issues": issues, "numbers": numbers}
    with open(os.path.join(work, "check_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    with open(os.path.join(work, "check_history.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({k: report[k] for k in ("time", "errors", "warnings", "counts", "numbers_total",
                                                    "numbers_traced", "numbers_untraced")}) + "\n")
    print(f"rd_check: {n_e} errors, {n_w} warnings; numbers traced {traced}/{len(numbers)}, "
          f"derived {report['numbers_derived']}, untraced {report['numbers_untraced']}. {elapsed_note(work, hint=not a.quiet)}")
    if not a.quiet:
        for i in sorted(issues, key=lambda x: (not x["code"].startswith("E"), x["code"]))[:60]:
            print(f"{i['code']:18} [{i['section']}] {i['msg']}" + (f" :: {i['sentence'][:140]}" if i["sentence"] else ""))
        if len(issues) > 60:
            print(f"... {len(issues) - 60} more in check_report.json")


def derived(n, pool):
    v = n["value"]
    half = 0.5 * 10 ** (-n["decimals"]) + 1e-9
    vals = [x for x in pool if isinstance(x, (int, float))][:30]
    for i, a in enumerate(vals):
        for j, b in enumerate(vals):
            if i == j:
                continue
            cands = {"a-b": a - b, "a/b": a / b if b else None, "(a-b)/b*100": (a - b) / b * 100 if b else None,
                     "a+b": a + b}
            for name, c in cands.items():
                if c is None:
                    continue
                if abs(abs(c) - abs(v)) <= max(half, 1e-9) or (n["pct"] and abs(abs(c) - abs(v)) <= max(half, 0.5)):
                    return f"{name} with a={a:g}, b={b:g}"
    return None


if __name__ == "__main__":
    main()
