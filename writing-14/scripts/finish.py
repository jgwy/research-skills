#!/usr/bin/env python3
"""Draft-first mode: check and render a proposal the model wrote freely in Markdown.

Usage:  python3 finish.py [path/to/draft.md]      (default: $RP_WORK/rp/draft.md)
Reads   the draft, $RP_WORK/rp/sources.jsonl, constraints.json, case_summary.json
Writes  $RP_OUTPUT/: proposal.md, proposal.docx, (proposal.pdf + previews in the background), gantt.png/svg when the
        schedule table is parseable, evidence_map.json/csv, check_report.md/json, run_manifest.json, result.json
Prints  a short report: errors first (each with a fix), then a NEXT line.

The checks are a floor under the writer's own judgement. They verify what a script can verify: that citations
resolve, that numbers taken from the source sit in the cited paragraph, that quoted text is verbatim, that planned
work is not written as done, that the brief's sections, length, period and budget are respected. They do not judge
the research idea.
"""
import csv
import hashlib
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import (OUTPUT_DIR, RP_DIR, SKILL_NAME, SKILL_VERSION, cjk_count, contract_dict, ensure_dirs,  # noqa: E402
                    load_sources, numbers_in, num_variants, read_json, write_json, write_text)
import verify  # noqa: E402
from docx_writer import write_docx  # noqa: E402
import render  # noqa: E402  (preview worker, gantt, contract mapping)

OWN_LABEL = re.compile(r"^((RQ|Q|G|O|WP|M|MS|R|E|H|A|F|S|C|T|D|P|B|K|Ref)\d+[a-z]?|[A-Za-z]{1,3}-\d+[a-z]?)$", re.I)
REPORTS = re.compile(r"(原文|原作者|文献|报道|报告|研究表明|显示|表明|发现|作者|论文|纪要|材料中|reported|report|the authors|the paper|found|showed|observed)", re.I)
ELEMENTS = {
    "background": ["背景", "缺口", "background", "gap"],
    "problem": ["问题", "problem", "question"],
    "objectives": ["目标", "objective", "aim"],
    "route": ["路线", "方法", "route", "method", "approach"],
    "schedule": ["计划", "进度", "安排", "schedule", "timeline", "plan"],
    "risks": ["风险", "risk"],
    "outcomes": ["成果", "考核", "outcome", "deliverable", "assessment"],
}
TOOL_RESIDUE = (r"(finish\.py|prep\.py|build\.py|checks\.py|check_report|audit\.md|digest_\d+|sources\.jsonl|draft\.md|"
                r"case_summary|constraints\.json|run_manifest|weekly-skill|SKILL\.md|research-proposal-planner|自动校验|自动检查|校验脚本|脚本检查)")
APPENDIX = re.compile(r"(附录|附表|appendix|annex|参考文献|references|证据映射|evidence map)", re.I)


# ---------------------------------------------------------------- markdown -> blocks
def parse_md(text):
    blocks, para, table = [], [], []

    def flush_para():
        if para:
            blocks.append(("p", " ".join(x.strip() for x in para)))
            para.clear()

    def flush_table():
        if table:
            rows = [[c.strip() for c in r.strip().strip("|").split("|")] for r in table
                    if not re.match(r"^\s*\|?\s*:?-{2,}", r)]
            if rows:
                blocks.append(("table", rows))
            table.clear()

    for line in text.splitlines():
        s = line.rstrip()
        if s.strip().startswith("|"):
            flush_para()
            table.append(s)
            continue
        flush_table()
        m = re.match(r"^(#{1,4})\s+(.*)", s)
        if m:
            flush_para()
            lvl = len(m.group(1))
            blocks.append(({1: "title", 2: "h1", 3: "h2", 4: "h3"}[lvl], m.group(2).strip()))
        elif re.match(r"^\s*([-*•]|\d+[.)、])\s+", s):
            flush_para()
            blocks.append(("bullet", re.sub(r"^\s*([-*•]|\d+[.)、])\s+", "", s)))
        elif not s.strip():
            flush_para()
        else:
            para.append(s)
    flush_para()
    flush_table()
    return blocks


def body_and_appendix(blocks):
    start = 0
    for i, b in enumerate(blocks):
        if b[0] == "h1" and any(kw.lower() in b[1].lower() for kws in ELEMENTS.values() for kw in kws):
            start = i
            break
    for i, b in enumerate(blocks):
        if i > start and b[0] in ("h1",) and APPENDIX.search(b[1]):
            return blocks[start:i], blocks[i:]
    return blocks[start:], []


def block_text(b):
    if b[0] == "table":
        return "\n".join(" | ".join(r) for r in b[1])
    return str(b[1])


def units_of(blocks):
    """(section heading, text unit) pairs: sentences of paragraphs/bullets and table rows."""
    sec, out = "", []
    for b in blocks:
        if b[0] in ("h1", "title"):
            sec = b[1]
        if b[0] in ("p", "bullet"):
            for s_ in re.split(r"(?<=[。！？；!?;])|(?<=\.)\s+", b[1]):
                if s_.strip():
                    out.append((sec, s_.strip()))
        elif b[0] == "table":
            for r in b[1][1:]:
                out.append((sec, "\x00" + " | ".join(r)))
    return out


CITE = re.compile(r"[\[【(（]([^\]】)）]{1,160})[\]】)）]")


def cited_ids(s, sources):
    ids, unknown = [], []
    for grp in CITE.findall(s):
        for tok in re.split(r"[,;，；、\s]+", grp):
            tok = tok.strip()
            if not tok:
                continue
            if "–" in tok or "—" in tok or "~" in tok:
                continue
            if tok in sources:
                ids.append(tok)
            elif OWN_LABEL.match(tok) or not re.search(r"\d", tok) or re.match(r"^\d+([–-]\d+)?$", tok):
                continue
            elif re.match(r"^[A-Za-z][A-Za-z0-9_.:]*-?[A-Za-z]*\d+[A-Za-z0-9_.:\-]*$", tok) and re.search(r"[A-Za-z].*\d", tok) \
                    and re.search(r"[-:]", tok):
                unknown.append(tok)
    return ids, unknown


def issue(level, code, where, msg, fix=""):
    return {"level": level, "code": code, "where": where, "msg": msg, "fix": fix}


# ---------------------------------------------------------------- checks
def run_checks(blocks, sources, constraints, lang):
    body, appx = body_and_appendix(blocks)
    issues, evidence = [], []
    period = None
    for c in constraints.get("period_months") or []:
        if c.get("value"):
            period = int(c["value"])
            break
    case_nums = set()
    for k, u in sources.items():
        if k.startswith("CASE:") or u.get("brief"):
            for v in numbers_in(u["text"]):
                case_nums |= num_variants(v)
    src_index = {}
    for k, u in sources.items():
        if k.startswith("CASE:"):
            continue
        for v in numbers_in(u["text"]):
            for vv in num_variants(v):
                src_index.setdefault(vv, []).append(k)
    prefixes = sorted({re.match(r"^(.*?)(\d+)$", k).group(1) for k in sources if re.match(r"^(.*?)(\d+)$", k) and not k.startswith("CASE:")})
    for sec, s in units_of(body):
        is_row = s.startswith("\x00")
        s = s.lstrip("\x00")
        ids, unknown = cited_ids(s, sources)
        unknown = [t for t in unknown if any(t.startswith(p_) for p_ in prefixes if p_)]
        for t in unknown:
            issues.append(issue("error", "C1", sec[:20], "citation [%s] is not a source unit id" % t,
                                "use the ids shown in the digest pages, e.g. the paragraph id in brackets"))
        plain = CITE.sub(" ", s)
        cited_text = " ".join(sources[i]["text"] for i in ids)
        cited_nums = set()
        for v in numbers_in(cited_text):
            cited_nums |= num_variants(v)
        ok_nums = []
        for v in numbers_in(plain):
            vv = num_variants(v)
            try:
                fv = float(v)
            except ValueError:
                continue
            if abs(fv) <= max(12, period or 12) or vv & case_nums or (v in ("90", "95", "99") and re.search(v + r"\s*%\s*(置信|CI|confidence)", plain, re.I)):
                continue
            if vv & cited_nums:
                ok_nums.append(v)
                continue
            owners = sorted({o for x in vv for o in src_index.get(x, [])})
            if owners and ids and not is_row and REPORTS.search(plain):
                issues.append(issue("error", "N1", sec[:20], "number %s is not in the cited %s; it appears in %s: \"%s\""
                                    % (v, "/".join(ids), "/".join(owners[:3]), plain[:80]),
                                    "check you read the right paragraph (condition, baseline); cite the unit that carries it"))
            elif owners and not ids and REPORTS.search(plain):
                issues.append(issue("warn", "N2", sec[:20], "number %s from the source has no citation: \"%s\"" % (v, plain[:80]),
                                    "add [%s] (or the unit that carries it)" % owners[0]))
        for q in re.findall(r"[“\"「]([^”\"」]{12,300})[”\"」]", s):
            latin = len(re.findall(r"[A-Za-z]", q))
            if latin < 25 or latin < 0.6 * len(re.sub(r"\s", "", q)):
                continue  # a quoted Chinese term or the writer's own wording, not a source quotation
            pool = [sources[i]["text"] for i in ids] or [u["text"] for u in sources.values()]
            if not any(verify.verify_quote(q, t) for t in pool):
                issues.append(issue("error", "Q1", sec[:20], "quoted text is not verbatim in %s: \"%s\"" % ("/".join(ids) or "any source", q[:60]),
                                    "copy the exact words, or drop the quotation marks if you paraphrase"))
        unquoted = re.sub(r"[“\"「『][^”\"」』]{0,80}[”\"」』]", " ", plain)
        for pat in verify.DONE_PATTERNS:
            m_ = re.search(pat, unquoted, flags=re.I)
            ctx_ = unquoted[max(0, m_.start() - 14):m_.end() + 4] if m_ else ""
            if m_ and not verify.NEGATION.search(ctx_) and not re.search(r"(未包含|不含|不包含|误写|误作|写成|写为|表述为|冒充|不得|避免|禁止)", ctx_):
                issues.append(issue("error", "L1", sec[:20], "planned or source work written as the applicant's completed work: \"%s\"" % plain[:80],
                                    "attribute to the source authors (原作者报道…) or write it as planned (拟/将)"))
                break
        for pat in verify.HYPE_PATTERNS:
            if re.search(pat, plain, flags=re.I):
                issues.append(issue("warn", "L2", sec[:20], "unverifiable superlative: \"%s\"" % plain[:60], "use a bounded statement"))
                break
        if ids:
            evidence.append({"section": sec, "claim": plain.strip()[:300], "source_ids": ids,
                             "location": ["%s (%s)" % (sources[i].get("file"), sources[i].get("locator")) for i in ids],
                             "numbers_verified_in_source": ok_nums,
                             "source_excerpt": [sources[i]["text"][:300] for i in ids]})
    # elements and brief sections
    heads = [b[1] for b in body if b[0] in ("h1", "h2")]
    hjoin = " ".join(heads).lower()
    missing = [k for k, kws in ELEMENTS.items() if not any(kw.lower() in hjoin for kw in kws)]
    for k in missing:
        issues.append(issue("error", "S1", "structure", "no section heading for '%s'" % k, "add the section (use the brief's title)"))
    # length (body incl. tables, headings; citations removed)
    btxt = CITE.sub(" ", "\n".join(block_text(b) for b in body if b[0] != "title"))
    n = cjk_count(btxt) if lang == "zh" else len(re.findall(r"\w+", btxt))
    rng = [c for c in constraints.get("length") or [] if c.get("min") and c.get("max")]
    if rng:
        lo, hi = rng[0]["min"], rng[0]["max"]
        if n > hi:
            issues.append(issue("error", "L3", "body", "body is %d (headings and tables count), brief max %d" % (n, hi),
                                "cut about %d; move bulky tables to an appendix (附表) after the body" % (n - int(hi * 0.93))))
        elif n < lo * 0.9:
            issues.append(issue("error", "L3", "body", "body is %d, brief min %d" % (n, lo), "develop the thin sections"))
        elif n < lo:
            issues.append(issue("warn", "L4", "body", "body is %d, just under the brief's %d" % (n, lo), "develop the thinnest section a little"))
    # months inside the period
    if period:
        over = set()
        for sec, s in ((x, y.lstrip("\x00")) for x, y in units_of(body)):
            for a, b in re.findall(r"(?:M|第)\s?(\d{1,2})\s?(?:个月)?\s?(?:-|–|—|~|至|到)\s?(?:M|第)?\s?(\d{1,2})(?!\d|\s?(?:周|天|日|次|例|年|小时|分钟|h\b|min|week|day|year|hour|patient|sample|%))\s?(?:个)?月?", s):
                if int(b) > period:
                    over.add(int(b))
            for a in re.findall(r"第\s?(\d{1,2})\s?个?月", s):
                if int(a) > period:
                    over.add(int(a))
        if over:
            issues.append(issue("error", "P1", "schedule", "months %s exceed the %d-month period" % (sorted(over), period), "fit the plan into the period"))
    # budget total vs cap
    cap = None
    for c in constraints.get("budget") or []:
        if c.get("value"):
            cap = (float(c["value"]), str(c.get("unit") or ""))
            break
    if cap:
        def to_base(v, unit):
            return v * 10000 if "万" in unit else v
        capv = to_base(*cap)
        for sec, s in ((x, y.lstrip("\x00")) for x, y in units_of(body)):
            if re.search(r"(合计|总计|总额|total)", s, re.I):
                for m in re.finditer(r"(\d[\d,]*(?:\.\d+)?)\s*(万元|万|元|规划单位|单位|units?)", s):
                    v = to_base(float(m.group(1).replace(",", "")), m.group(2))
                    if v > capv * 1.0001 and (("万" in cap[1] or "元" in cap[1]) == ("元" in m.group(2) or "万" in m.group(2))):
                        issues.append(issue("error", "B1", sec[:20], "total %s%s exceeds the cap %g%s" % (m.group(1), m.group(2), cap[0], cap[1]),
                                            "cut lines so the total fits"))
    issues += structure_checks(blocks, body, constraints, lang)
    # tool residue: the proposal is for a human reader; it must not mention the scripts or files of this workflow
    full = "\n".join(block_text(b) for b in blocks)
    for m in sorted(set(re.findall(TOOL_RESIDUE, full, flags=re.I)))[:6]:
        issues.append(issue("error", "T2", "text", "the proposal mentions the workflow (\"%s\")" % m,
                            "remove it; the change log records content decisions only, not tools, checks or files"))
    for m in sorted(set(re.findall(r"20\d\d-\d\d-\d\d(?:[ T]\d\d:\d\d)?", full)))[:3]:
        if m not in " ".join(u["text"] for u in sources.values()):
            issues.append(issue("warn", "T3", "text", "date %s is not in the material" % m, "drop dates you do not know"))
    cites = sum(1 for e in evidence)
    if cites < 8:
        issues.append(issue("warn", "C2", "evidence", "only %d sentences cite a source unit" % cites,
                        "cite the paragraph id after each factual sentence"))
    return issues, evidence, n, period


def table_with(blocks, *groups):
    """Tables whose header row matches every regex group."""
    out = []
    for b in blocks:
        if b[0] == "table" and b[1]:
            head = " ".join(b[1][0])
            if all(re.search(g, head, re.I) for g in groups):
                out.append(b)
    return out


def section_text(blocks, pattern):
    out, on = [], False
    for b in blocks:
        if b[0] in ("h1", "h2"):
            on = bool(re.search(pattern, b[1], re.I))
            if on:
                out.append(b[1])
            continue
        if on:
            out.append(block_text(b))
    return "\n".join(out)


def structure_checks(blocks, body, constraints, lang):
    """What the task asks every proposal to show: the question-objective-route-milestone table, a risk table with
    trigger, fallback and decision time, a budget/resource account that fits the brief, and the brief's gaps asked."""
    iss = []
    if not table_with(blocks, r"(问题|RQ|question)", r"(里程碑|milestone)"):
        iss.append(issue("error", "A1", "alignment", "no question-objective-route-milestone table (header with 问题/RQ and 里程碑)",
                         "add one table: 研究问题 | 研究目标 | 技术路线步骤/工作包 | 里程碑(月) | 考核指标与判据"))
    risk = table_with(blocks, r"(触发|trigger|信号|signal)", r"(备选|预案|应对|fallback|alternative|mitigation)")
    if not risk:
        iss.append(issue("error", "R1", "risks", "no risk table with trigger signal and fallback columns",
                         "add: 风险类别 | 风险 | 触发信号 | 影响范围 | 备选方案 | 决策时点"))
    else:
        rt = " ".join(block_text(b) for b in risk)
        if not re.search(r"(决策|时点|decision|月|M\d|month|week|周)", " ".join(risk[0][1][0]) + rt, re.I):
            iss.append(issue("warn", "R2", "risks", "risk table has no decision time", "add a 决策时点 column (month)"))
        cats = {"data": r"(数据|样本|data|sample)", "method": r"(方法|技术|method|technical)", "schedule": r"(进度|时间|周期|schedule|delay)",
                "ethics": r"(伦理|合规|许可|ethic|complian|permit|consent)"}
        miss = [k for k, pat in cats.items() if not re.search(pat, rt, re.I)]
        if miss:
            iss.append(issue("warn", "R3", "risks", "risk categories not covered: %s" % ", ".join(miss),
                             "cover data, method, schedule and ethics/compliance (say why one does not apply)"))
    missing = {m["what"] for m in constraints.get("missing") or []}
    conf = section_text(blocks, r"(人工确认|待确认|需确认|确认事项|confirm|questions for)")
    need = {"budget": r"(经费|预算|费用|budget|fund|cost)", "period": r"(周期|期限|时间|月|period|duration|month)",
            "staff": r"(人员|人力|学生|团队|staff|people|personnel|team)"}
    for w in sorted(missing):
        if not re.search(need[w], conf, re.I):
            iss.append(issue("error", "F1", "confirmations", "the brief gives no %s, and the confirmation list does not ask for it" % w,
                             "add a human-confirmation item asking for the %s; plan with a stated assumption, never as a given fact" % w))
    has_budget = any(x.get("value") for x in constraints.get("budget") or [])
    btab = table_with(blocks, r"(经费|预算|费用|金额|budget|cost|units?|单位|元)")
    btxt = " ".join(block_text(b) for b in btab)
    if has_budget and not (btab and re.search(r"(合计|总计|小计|总额|total)", btxt, re.I)):
        iss.append(issue("error", "F2", "budget", "the brief sets a budget but the draft has no budget table with a total",
                         "add a budget table (item | WP | amount | basis) with a 合计 row that fits the cap"))
    if "budget" in missing:
        money = re.findall(r"\d[\d,]*(?:\.\d+)?\s*(?:万元|元|万|CNY|RMB|USD|yuan)", " ".join(block_text(b) for b in body), re.I)
        for b in body:
            if b[0] == "table" and b[1]:
                cols = [i for i, h in enumerate(b[1][0]) if re.search(r"(金额|元|费用|价|cost|amount|price|CNY|RMB)", h, re.I)]
                for r in b[1][1:]:
                    money += [r[i] for i in cols if i < len(r) and re.fullmatch(r"\s*[~约≈]?\s*\d[\d,]*(?:\.\d+)?\s*", r[i])
                              and float(re.sub(r"[^\d.]", "", r[i]) or 0) >= 50]
        if money:
            iss.append(issue("error", "F4", "budget", "the brief gives no budget, yet the body states amounts (%s)" % ", ".join(money[:3]),
                             "remove the amounts; list resource needs (items, quantities, hours) and ask for the budget"))
    if not conf.strip():
        iss.append(issue("error", "F3", "confirmations", "no human-confirmation section",
                         "add a 人工确认事项 appendix: what the material does not settle, who decides, by when"))
    return iss


def window(text, claim, width=460):
    """The part of a source paragraph around the first number the claim shares with it."""
    t = text.replace("\n", " ")
    if len(t) <= width:
        return t
    for v in numbers_in(claim):
        try:
            if abs(float(v)) < 2:
                continue
        except ValueError:
            continue
        i = t.find(v)
        if i >= 0:
            a = max(0, min(i - width // 2, len(t) - width))
            return ("..." if a else "") + t[a:a + width] + ("..." if a + width < len(t) else "")
    return t[:width] + "..."


def review_sheet(evidence, sources, limit=7000):
    """Claims most likely to misread their source, each next to the paragraph it cites."""
    risky = re.compile(r"(\d|仅|只|唯一|单一|一次|均|全部|所有|未|没有|无|从未|首次|更高|更低|提高|降低|增加|减少|翻倍|倍|显著|"
                       r"only|single|never|none|all|every|higher|lower|increase|decrease|double|fold|significant)", re.I)
    lines = ["# Claim-source review (read once, fix misreadings in draft.md, then run finish.py again)", "",
             "For each claim ask: same test, group, condition, time point and baseline as the paragraph? Same n? Same direction? "
             "Does the paragraph really say 'only/never/single/all'? Is a qualifier dropped? Fix only real misreadings.", ""]
    size = sum(len(x) for x in lines)
    k = 0
    for e in evidence:
        if e["section"] and APPENDIX.search(e["section"]):
            continue
        if not risky.search(e["claim"]):
            continue
        k += 1
        src = " / ".join("[%s] %s" % (i, window(sources[i]["text"], e["claim"])) for i in e["source_ids"][:2] if i in sources)
        item = "%d. CLAIM (%s): %s\n   SOURCE: %s\n" % (k, e["section"][:16], e["claim"][:240], src)
        if size + len(item) > limit:
            break
        lines.append(item)
        size += len(item)
    return "\n".join(lines) + "\n", k


# ---------------------------------------------------------------- gantt from a schedule table
def schedule_wps(blocks, period):
    wps = []
    for b in blocks:
        if b[0] != "table":
            continue
        for r in b[1][1:]:
            line = " ".join(r)
            mid = re.search(r"(WP\d+|S\d+|工作包\s?\d+)", line)
            sp = re.search(r"(?:M|第)?\s?(\d{1,2})\s?(?:个月)?\s?(?:-|–|—|~|至|到)\s?(?:M|第)?\s?(\d{1,2})(?!\d|\s?(?:周|天|日|次|例|年|小时|分钟|h\b|min|week|day|year|hour|patient|sample|%))", line)
            if mid and sp:
                s0, e0 = int(sp.group(1)), int(sp.group(2))
                if 1 <= s0 <= e0 <= 60 and mid.group(1) not in [w["id"] for w in wps]:
                    wps.append({"id": mid.group(1), "title": re.sub(r"\s+", " ", r[1] if len(r) > 1 else "")[:30],
                                "start_month": s0, "end_month": e0})
    return wps


# ---------------------------------------------------------------- main
def main():
    ensure_dirs()
    t0 = time.time()
    draft = sys.argv[1] if len(sys.argv) > 1 else os.path.join(RP_DIR, "draft.md")
    if not os.path.exists(draft):
        alt = os.path.join(OUTPUT_DIR, "proposal.md")
        draft = alt if os.path.exists(alt) else draft
    if not os.path.exists(draft):
        print("ERROR: no draft at %s. Write the proposal there first." % draft)
        return 1
    text = open(draft, encoding="utf-8").read()
    summary = read_json(os.path.join(RP_DIR, "case_summary.json"), {}) or {}
    constraints = read_json(os.path.join(RP_DIR, "constraints.json"), {}) or {}
    case = read_json(summary.get("case_path") or "", {}) or {}
    case_id = case.get("case_id", summary.get("case_id"))
    contract = contract_dict(case.get("output_contract"))
    lang = "zh" if str(constraints.get("language") or "zh").startswith("zh") else "en"
    sources = load_sources()
    blocks = parse_md(text)
    issues, evidence, body_len, period = run_checks(blocks, sources, constraints, lang)
    n_err = sum(1 for i in issues if i["level"] == "error")
    n_warn = sum(1 for i in issues if i["level"] == "warn")

    # outputs
    produced = []
    md_path = os.path.join(OUTPUT_DIR, "proposal.md")
    out_text = text
    has_map = any(b[0] in ("h1", "h2") and re.search(r"(证据|evidence|来源对照|出处)", b[1], re.I) for b in blocks)
    if evidence and not has_map:
        rows = ["", "## 附录 证据映射（论断—原文段落）" if lang == "zh" else
                "## Appendix: evidence map (claim to source paragraph)", "",
                "| # | 章节 | 论断（摘要） | 原文段落 | 位置 | 原文核验的数字 |" if lang == "zh" else
                "| # | Section | Claim (abridged) | Source unit | Location | Numbers verified in source |", "|---|---|---|---|---|---|"]
        for k, e in enumerate(evidence, 1):
            cell = lambda x: str(x).replace("|", "/").replace("\n", " ")
            rows.append("| %d | %s | %s | %s | %s | %s |" % (k, cell(e["section"])[:24], cell(e["claim"])[:90], ", ".join(e["source_ids"]),
                                                        cell("; ".join(e["location"]))[:60], ", ".join(e["numbers_verified_in_source"]) or "-"))
        out_text = text.rstrip() + "\n" + "\n".join(rows) + "\n"
        blocks = parse_md(out_text)
    write_text(md_path, out_text)
    produced.append(md_path)
    wps = schedule_wps(blocks, period)
    gantt_note = None
    if wps:
        lab = render.LABELS[lang]
        pseudo = {"work_packages": wps, "_critical_chain": []}
        span = max([period or 0] + [w["end_month"] for w in wps])
        render.gantt_svg(pseudo, span, os.path.join(OUTPUT_DIR, "gantt.svg"), lab)
        gantt_note = render.gantt_png(pseudo, span, os.path.join(OUTPUT_DIR, "gantt.png"), lab, lang)
        produced.append(os.path.join(OUTPUT_DIR, "gantt.svg"))
    dblocks = list(blocks)
    if os.path.exists(os.path.join(OUTPUT_DIR, "gantt.png")):
        for i, b in enumerate(dblocks):
            if b[0] == "h1" and re.search(r"(计划|进度|安排|schedule|timeline)", b[1], re.I):
                j = i + 1
                while j < len(dblocks) and dblocks[j][0] not in ("h1",) and dblocks[j][0] != "table":
                    j += 1
                if j < len(dblocks) and dblocks[j][0] == "table":
                    dblocks[j + 1:j + 1] = [("image", os.path.join(OUTPUT_DIR, "gantt.png"), 16),
                                            ("caption", "图 阶段计划甘特图（据正文进度表生成）" if lang == "zh" else "Figure: Gantt chart (from the schedule table)")]
                produced.append(os.path.join(OUTPUT_DIR, "gantt.png"))
                break
    title = next((b[1] for b in blocks if b[0] == "title"), "proposal")
    docx_path = os.path.join(OUTPUT_DIR, "proposal.docx")
    write_docx(docx_path, dblocks, title=title, lang="zh-CN" if lang == "zh" else "en-US")
    produced.append(docx_path)
    write_json(os.path.join(OUTPUT_DIR, "evidence_map.json"), evidence)
    with open(os.path.join(OUTPUT_DIR, "evidence_map.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["section", "claim", "source_ids", "location", "numbers_verified_in_source"])
        for e in evidence:
            w.writerow([e["section"], e["claim"], ";".join(e["source_ids"]), ";".join(e["location"]), ";".join(e["numbers_verified_in_source"])])
    produced += [os.path.join(OUTPUT_DIR, "evidence_map.json"), os.path.join(OUTPUT_DIR, "evidence_map.csv")]
    rep = {"errors": n_err, "warnings": n_warn, "issues": issues, "body_length": body_len, "cited_sentences": len(evidence),
           "scope": "The checks verify citations, source numbers in the cited paragraph, verbatim quotes, planned-vs-done wording, "
                    "required sections, length, months and budget total. They do not judge whether the research idea is good."}
    write_json(os.path.join(OUTPUT_DIR, "check_report.json"), rep)
    lines = ["# Automatic check report", "", "errors %d, warnings %d, body length %d, cited sentences %d" % (n_err, n_warn, body_len, len(evidence)),
             "", rep["scope"], ""]
    lines += ["- **%s %s** [%s] %s. Fix: %s" % (i["level"], i["code"], i["where"], i["msg"], i["fix"]) for i in issues]
    write_text(os.path.join(OUTPUT_DIR, "check_report.md"), "\n".join(lines) + "\n")
    produced += [os.path.join(OUTPUT_DIR, "check_report.json"), os.path.join(OUTPUT_DIR, "check_report.md")]

    hist_path = os.path.join(RP_DIR, "finish_history.json")
    hist = read_json(hist_path, []) or []
    sha = hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
    hist.append({"build": len(hist) + 1, "time": time.strftime("%Y-%m-%dT%H:%M:%S"), "draft_sha": sha, "errors": n_err, "warnings": n_warn,
                 "codes": sorted(set(i["code"] for i in issues if i["level"] == "error"))})
    write_json(hist_path, hist)

    # sections the writer labelled as confirmations / material issues / change log
    def section_lines(pattern):
        out, on = [], False
        for b in blocks:
            if b[0] in ("h1", "h2"):
                on = bool(re.search(pattern, b[1], re.I))
                continue
            if on:
                out.append(block_text(b))
        return out

    status = "complete" if n_err == 0 else "partial"
    uncertainty = {"human_confirmations": section_lines(r"(人工确认|待确认|需确认|confirm)"),
                   "material_issues": section_lines(r"(材料.*问题|冲突|矛盾|局限|边界|issues|conflict|limitation)"),
                   "brief_gaps": [m["what"] + " not given in the brief" for m in constraints.get("missing") or []],
                   "open_check_issues": [i for i in issues if i["level"] == "error"],
                   "warnings": [i for i in issues if i["level"] == "warn"][:30]}
    change_log = [{"action": x, "source": "writer"} for x in section_lines(r"(变更|修改记录|change log|changes)")] + \
                 [{"step": "finish %d" % h["build"], "action": "checked and rendered draft %s" % h["draft_sha"],
                   "reason": "automatic checks: %d errors, %d warnings %s" % (h["errors"], h["warnings"], ",".join(h["codes"]))} for h in hist]
    out_files = {os.path.basename(p): p for p in produced if os.path.exists(p)}
    deliverable = {"type": "research proposal (开题报告/研究计划书)", "language": lang, "title": title,
                   "editable_files": {"markdown": md_path, "docx": docx_path}, "files": out_files, "previews": [],
                   "sections": [b[1] for b in blocks if b[0] == "h1"], "body_length": body_len, "markdown": text}
    preserved = [{"claim": e["claim"], "source_ids": e["source_ids"], "location": e["location"],
                  "numbers_verified_in_source": e["numbers_verified_in_source"]} for e in evidence if e["numbers_verified_in_source"]]
    ctx = {"case_id": case_id, "deliverable": deliverable, "preserved_facts": preserved, "evidence_map": evidence,
           "change_log": change_log, "status": status, "uncertainty": uncertainty}
    result = {k: render.contract_value(k, v, ctx) for k, v in contract.items()}
    result["case_id"] = case_id
    result.setdefault("status", status)
    result["run_status"] = status
    result["uncertainty"] = uncertainty
    result["checks"] = {"errors": n_err, "warnings": n_warn, "report": os.path.join(OUTPUT_DIR, "check_report.md"), "plan_sha": sha}
    result["generated_by"] = SKILL_NAME
    result["skill_version"] = SKILL_VERSION
    write_json(os.path.join(OUTPUT_DIR, "result.json"), result)
    render.spawn_preview_worker(docx_path, md_path, sha)
    write_json(os.path.join(OUTPUT_DIR, "run_manifest.json"),
               {"skill": SKILL_NAME, "version": SKILL_VERSION, "mode": "draft-first", "case_id": case_id, "draft": draft, "draft_sha": sha,
                "inputs": summary.get("files"), "rerun": ["python3 <skill>/scripts/prep.py %s" % summary.get("case_path"),
                                                          "python3 <skill>/scripts/finish.py %s" % draft],
                "seconds": round(time.time() - t0, 1)})

    print("FINISH %d: status=%s errors=%d warnings=%d body_length=%d cited_sentences=%d gantt=%s"
          % (len(hist), status, n_err, n_warn, body_len, len(evidence), "yes" if wps else "no (no WP table with month spans)"))
    for i in [x for x in issues if x["level"] == "error"][:25]:
        print("ERROR %s [%s] %s -> %s" % (i["code"], i["where"], i["msg"], i["fix"]))
    w_ = [x for x in issues if x["level"] == "warn"]
    for i in w_[:8]:
        print("warn %s [%s] %s" % (i["code"], i["where"], i["msg"]))
    if gantt_note:
        print("note: " + str(gantt_note))
    el = render.elapsed_since_prep()
    if el is not None:
        print("elapsed since prep: %d s" % el)
    flag = os.path.join(RP_DIR, "review_shown")
    sheet, k = review_sheet(evidence, sources) if n_err == 0 and not os.path.exists(flag) else ("", 0)
    if n_err == 0 and k and (el is None or el < 480):
        write_text(os.path.join(RP_DIR, "review_sheet.md"), sheet)
        write_text(flag, "1")
        print("NEXT: errors=0. One last reading check: cat %s (%d claims next to the paragraphs they cite). Fix real "
              "misreadings in draft.md, run finish.py again, then reply. If nothing needs fixing, reply now. "
              "Never edit files in /app/output by hand; finish.py renders all of them." % (os.path.join(RP_DIR, "review_sheet.md"), k))
    elif n_err == 0:
        print("NEXT: done. result.json is final. Reply with the finish lines now; do not polish further, do not edit /app/output by hand.")
    elif el is not None and el > 520:
        print("NEXT: time is short. Stop and reply; result.json holds this check with status partial.")
    else:
        print("NEXT: fix the ERROR lines in draft.md (edit the file), then run finish.py again. Warnings are optional.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
