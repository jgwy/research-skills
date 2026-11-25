"""gp_lib.py - shared logic of the grant-proposal skill (stdlib only).

Sections: constraints, proposal-source parser, checks, renderers (md / html / docx / pdf), result.json.
The proposal source format is documented in ../templates/proposal_src.md and ../docs/METHOD.md.
"""
import csv
import html
import io
import json
import os
import re
import shutil
import subprocess
import time
import zipfile

VERSION = "grant-proposal-skill 1.4.0"

DEFAULT_SECTIONS = [
    ("background", "立项依据", "BG"),
    ("question", "科学问题", "SQ"),
    ("goals", "研究目标", "GO"),
    ("content", "研究内容", "RC"),
    ("innovation", "创新点", "IN"),
    ("route", "技术路线", "TR"),
    ("foundation", "研究基础与可行性", "FD"),
]
TITLE_ALIASES = {
    "立项依据": "background", "研究意义": "background", "背景": "background",
    "科学问题": "question", "关键科学问题": "question",
    "研究目标": "goals", "目标": "goals",
    "研究内容": "content",
    "创新点": "innovation", "特色与创新": "innovation", "特色与创新之处": "innovation",
    "技术路线": "route", "研究方案": "route", "研究方法与技术路线": "route",
    "研究基础与可行性": "foundation", "研究基础": "foundation", "可行性分析": "foundation", "可行性": "foundation",
}
CN_NUM = {"一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}

HYPE_ERR = ["首次", "首创", "国际领先", "国际先进", "世界领先", "国内领先", "领先水平", "国际一流", "填补空白",
            "填补了", "开创性", "突破性", "革命性", "颠覆性", "重大突破", "前所未有", "独一无二", "原创性突破",
            "first time", "world-leading", "world leading", "unprecedented", "groundbreaking", "revolutionary"]
CN_NUM_FACT = re.compile(r"(?<![一二两三四五六七八九十百千万零〇几数多])[一二两三四五六七八九十百千万零〇]+(?:点[一二三四五六七八九零〇]+)?(?:倍|成(?![不本功果为立员分熟型就])|个百分点)")
HYPE_WARN = ["唯一", "国际前沿", "显著提升", "大幅提升", "极大", "全面解决", "彻底解决", "novel", "breakthrough"]
GUARANTEE = ["确保", "保证", "必将", "一定能", "必然", "肯定能", "guarantee"]
SUBJECT = r"(我们|本团队|申请人|课题组|本课题组|项目组|我组|我团队|笔者|本组|we |our team)"
DONE = r"(已经|已完成|已建立|已具备|已掌握|已获得|已发表|已开发|已证明|已有|已取得|已开展|已积累|完成了|建立了|获得了|发表了|掌握了|开发了|证明了|取得了|积累了|具备|拥有|have (developed|shown|demonstrated|completed))"
NEGATION = r"(而非|并非|不是|不代表|不属于|不等同|不等于|非申请人|不能视为|不作为|rather than|not the applicant)"
GAP_TOKENS = r"(\[H\d+\]|\[X\d+\]|待确认|待申请人|需申请人|未提供|缺失|尚无|无法核实|未见|需人工|如申请人|若申请人|pending|not supplied)"
ATTRIB = ["原文", "原作者", "作者", "文献", "该研究", "该文", "已发表", "报道", "报告", "等人", "et al", "研究者",
          "论文", "该工作", "公开", "据", "显示", "表明", "测得"]

MARK_RE = re.compile(r"\[(C|G|WP|M|K|R|H|X|Q)(\d+)\]")
NUM_RE = re.compile(r"(?<![\d.])(\d+(?:,\d{3})*(?:\.\d+)?)")
LABEL_RE = re.compile(r"\b(?:C|G|WP|M|K|R|H|X|Q|BG|SQ|GO|RC|IN|TR|FD|S|P|Fig\.?|Table|表|图)\s?\d+(?:\.\d+)*", re.I)


# ----------------------------------------------------------------------------- utilities
def han_count(s):
    return len(re.findall(r"[一-鿿]", s))


def word_count(s):
    return len(re.findall(r"[A-Za-z]+(?:'[A-Za-z]+)?", s))


def strip_marks(s):
    s = MARK_RE.sub("", s)
    # markers usually sit after a space: drop the space left before CJK punctuation / line end
    return re.sub(r"[ \t]+(?=[，。；：！？、）」』,.;:!?)]|$)", "", s, flags=re.M)


ANY_MARK_RE = re.compile(r"\[(?:[A-Z]{1,3}\d+(?:\s*[,，、]\s*[A-Z]{1,3}\d+)*)\]")


def clean_text(s):
    """Paste-ready text: drop every bookkeeping marker ([C3], [WP2], also stray ones such as [Z9]) and the gap left."""
    s = ANY_MARK_RE.sub("", strip_marks(s or ""))
    s = re.sub(r"[ \t]+(?=[，。；：！？、）」』,.;:!?)]|$)", "", s, flags=re.M)
    s = re.sub(r"(?<=[\u4e00-\u9fff]) +(?=[\u4e00-\u9fff])", "", s)
    return re.sub(r"\s{2,}", " ", s).strip()


def norm(s):
    """aggressive normalisation for quote matching (case, spaces, hyphen line-breaks, ligatures, dashes)."""
    s = s.replace("ﬁ", "fi").replace("ﬂ", "fl").replace("ﬀ", "ff").replace("ﬃ", "ffi").replace("ﬄ", "ffl")
    s = s.lower()
    s = re.sub(r"[‐-‒–—−]", "-", s)
    s = re.sub(r"[“”\"'‘’`]", "", s)
    s = re.sub(r"[^0-9a-z一-鿿%.]+", "", s)
    return s


def numbers_in(s):
    s = strip_marks(s)
    s = LABEL_RE.sub(" ", s)
    out = set()
    for m in NUM_RE.finditer(s):
        v = m.group(1).replace(",", "")
        try:
            f = float(v)
        except ValueError:
            continue
        out.add(fmt_num(f))
    return out


def fmt_num(f):
    return str(int(f)) if f == int(f) else ("%g" % f)


def contract_keys(case):
    """output_contract may be a dict (keys), a list of names or of {key|name|field|id: ...} dicts, or a string."""
    oc = case.get("output_contract") or {}
    if isinstance(oc, dict):
        return [str(k) for k in oc]
    if isinstance(oc, str):
        return [oc]
    out = []
    for it in oc if isinstance(oc, list) else []:
        if isinstance(it, dict):
            k = next((it[f] for f in ("key", "name", "field", "id") if it.get(f)), None)
            if k:
                out.append(str(k))
        elif it is not None:
            out.append(str(it))
    return out


def read_json(p, default=None):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


# ----------------------------------------------------------------------------- constraints
def derive_constraints(case, wo):
    wo = wo or {}
    task = (case.get("task_instruction") or "") + " " + json.dumps(wo, ensure_ascii=False)
    lang = "zh" if han_count(task) > 20 else "en"
    sections = []
    for s in wo.get("sections") or []:
        sid = s.get("id") or TITLE_ALIASES.get(s.get("title", ""), "")
        abbr = next((d[2] for d in DEFAULT_SECTIONS if d[0] == sid), (sid[:2] or "SX").upper())
        sections.append({"id": sid, "title": s.get("title", sid), "abbr": abbr, "minimum": s.get("minimum", "")})
    if not sections:
        sections = [{"id": a, "title": b, "abbr": c, "minimum": ""} for a, b, c in DEFAULT_SECTIONS]
    size = str(wo.get("draft_size", ""))
    m = re.search(r"(\d{3,5})\s*[–\-~至到]\s*(\d{3,5})", size)
    smin, smax = (int(m.group(1)), int(m.group(2))) if m else ((1500, 2500) if lang == "zh" else (1200, 2000))
    unit = "han_chars" if (lang == "zh" or "汉字" in size or "字" in size) else "words"
    months = int(wo.get("planning_months") or 0) or None
    if not months:
        mm = re.search(r"(\d+)\s*(个)?月", task)
        months = int(mm.group(1)) if mm else 12
    cap = wo.get("planning_unit_cap")
    cap = float(cap) if cap not in (None, "") else None
    consistency = str(wo.get("consistency", ""))
    goals = sorted(set(re.findall(r"G(\d)", consistency)))
    n_goals = len(goals) if goals else None
    if not n_goals:
        mg = re.search(r"([1-9一二三四五六七八九])\s*个[^，。]{0,6}目标", consistency + task)
        n_goals = (int(mg.group(1)) if mg and mg.group(1).isdigit() else CN_NUM.get(mg.group(1), 3)) if mg else 3
    sb = wo.get("source_basis") or {}
    return {
        "language": lang,
        "sections": sections,
        "size_min": smin, "size_max": smax, "size_unit": unit,
        "months": months, "unit_cap": cap,
        "unit_meaning": wo.get("planning_unit_meaning", ""),
        "n_goals": n_goals,
        "min_risks": 3, "min_confirms": 2,
        "required_supporting_files": wo.get("required_supporting_files", []),
        "scientific_limits": wo.get("scientific_limits", []),
        "consistency": consistency,
        "external_authors": sb.get("external_authors", []),
        "applicant_evidence_supplied": bool(sb.get("applicant_owned_preliminary_results_supplied", False)),
        "funder_notice_supplied": bool(sb.get("actual_funder_notice_supplied", False)),
        "resource_evidence_supplied": bool(sb.get("resource_availability_evidence_supplied", False)),
        "workorder_id": wo.get("id", ""), "workorder_authority": wo.get("authority", ""),
        "workorder_task": wo.get("task", ""),
        "output_contract_fields": contract_keys(case),
    }


# ----------------------------------------------------------------------------- result.json skeleton
def write_skeleton_result(out_dir, case, cons, inventory, problems):
    r = {
        "case_id": case.get("case_id", "UNKNOWN"),
        "status": "in_progress",
        "deliverable": {"note": "draft not built yet; this skeleton is replaced by gp_build.py",
                        "planned_files": ["proposal.md", "proposal_clean.md", "proposal.docx", "proposal.pdf",
                                          "evidence_map.csv", "plan_matrix.csv", "check_report.md"]},
        "preserved_facts": [], "evidence_map": [],
        "change_log": [{"step": "prep", "action": "extracted sources and constraints", "time": time.strftime("%Y-%m-%dT%H:%M:%S")}],
        "material_inventory": inventory, "material_problems": problems,
        "uncertainty": ["draft not yet written"],
        "generated_by": VERSION,
    }
    for k in contract_keys(case):
        r.setdefault(k, None)
    json.dump(r, open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)


# ----------------------------------------------------------------------------- parser
BLOCK_RE = re.compile(r"^@(\w+)\s*(.*?)\s*$")
KV_RE = re.compile(r"^([a-z_]+)\s*[:：]\s*(.*)$")


def parse_source(text, cons):
    sec_ids = {s["id"] for s in cons["sections"]}
    title_to_id = {s["title"]: s["id"] for s in cons["sections"]}
    doc = {"meta": {}, "sections": {}, "order": [], "claim": {}, "goal": {}, "wp": {}, "milestone": {},
           "metric": {}, "risk": {}, "confirm": {}, "gap": {}, "change": {}, "question": {}, "parse_errors": []}
    cur = None
    for raw in text.replace("\r", "").split("\n"):
        line = raw.rstrip()
        m = BLOCK_RE.match(line.strip()) if line.strip().startswith("@") else None
        if m and m.group(1).lower() in ("meta", "section", "claim", "goal", "wp", "milestone", "metric", "risk",
                                        "confirm", "gap", "change", "question", "q"):
            kind = m.group(1).lower()
            kind = "question" if kind == "q" else kind
            arg = m.group(2).strip()
            if kind == "meta":
                cur = ("meta", None)
            elif kind == "section":
                key = arg.split()[0] if arg else ""
                sid = key if key in sec_ids else title_to_id.get(key) or TITLE_ALIASES.get(key) or key
                if sid not in sec_ids:
                    doc["parse_errors"].append(f"unknown section '{arg}' (expected one of {sorted(sec_ids)})")
                doc["sections"].setdefault(sid, [])
                if sid not in doc["order"]:
                    doc["order"].append(sid)
                cur = ("section", sid)
            else:
                bid = arg.split()[0] if arg else f"{kind}{len(doc[kind]) + 1}"
                bid = bid.strip("[]")
                if bid in doc[kind]:
                    doc["parse_errors"].append(f"duplicate @{kind} {bid}")
                doc[kind][bid] = {"id": bid, "_last": None}
                cur = (kind, bid)
            continue
        if cur is None or line.strip().startswith("#"):
            continue
        kind, bid = cur
        if kind == "section":
            doc["sections"][bid].append(line)
        else:
            tgt = doc["meta"] if kind == "meta" else doc[kind][bid]
            kv = KV_RE.match(line.strip())
            if kv:
                tgt[kv.group(1)] = kv.group(2).strip()
                tgt["_last"] = kv.group(1)
            elif line.strip() and tgt.get("_last"):
                tgt[tgt["_last"]] += " " + line.strip()
    # paragraphs
    for sid, lines in doc["sections"].items():
        paras, buf = [], []
        for ln in lines + [""]:
            if ln.strip() == "":
                if buf:
                    paras.append(" ".join(x.strip() for x in buf).strip())
                    buf = []
            else:
                if ln.strip().startswith("#"):
                    continue  # comments / headings inside a section are ignored
                buf.append(ln)
        doc["sections"][sid] = paras
    for k in ("claim", "goal", "wp", "milestone", "metric", "risk", "confirm", "gap", "change", "question"):
        for v in doc[k].values():
            v.pop("_last", None)
    doc["meta"].pop("_last", None)
    return doc


# ----------------------------------------------------------------------------- source index
class Sources:
    def __init__(self, work):
        self.blocks = []
        p = os.path.join(work, "sources.jsonl")
        if os.path.exists(p):
            for ln in open(p, encoding="utf-8"):
                try:
                    self.blocks.append(json.loads(ln))
                except Exception:  # noqa: BLE001
                    pass
        self.by_id = {b["id"]: b for b in self.blocks}
        self.norm = {b["id"]: norm(b["text"]) for b in self.blocks}
        self.case_text = ""

    def all_numbers(self):
        if not hasattr(self, "_nums"):
            self._nums = set()
            for b in self.blocks:
                self._nums |= numbers_in(b["text"])
            self._nums |= numbers_in(self.case_text)
        return self._nums

    def find(self, quote, hint=None):
        """return (block_id or None, how). how in exact-hint / relocated / case / not-found / empty"""
        q = norm(quote or "")
        if len(q) < 6:
            return None, "empty"
        if hint and hint in self.norm and q in self.norm[hint]:
            return hint, "exact-hint"
        # spans two consecutive blocks?
        ids = [b["id"] for b in self.blocks]
        if hint in self.by_id:
            i = ids.index(hint)
            for j in (i - 1, i):
                if 0 <= j < len(ids) - 1 and q in self.norm[ids[j]] + self.norm[ids[j + 1]]:
                    return hint, "exact-hint"
        for bid, t in self.norm.items():
            if q in t:
                return bid, "relocated"
        if self.case_text and q in norm(self.case_text):
            return "case.json", "case"
        return None, "not-found"


# ----------------------------------------------------------------------------- checks
class Report:
    def __init__(self):
        self.items = []

    def add(self, sev, code, where, msg):
        self.items.append({"severity": sev, "code": code, "where": where, "message": msg})

    def count(self, sev):
        return sum(1 for i in self.items if i["severity"] == sev)


def split_sentences(p):
    return [s for s in re.split(r"(?<=[。！？；!?;])|(?<=\.)\s+", p) if s and s.strip()]


def check(doc, cons, src):
    R = Report()
    for e in doc["parse_errors"]:
        R.add("ERROR", "PARSE", "source", e)
    authors = [a.split()[-1] for a in cons.get("external_authors", []) if a]
    attrib = ATTRIB + authors
    secs = cons["sections"]
    abbr = {s["id"]: s["abbr"] for s in secs}
    all_ids = {"C": doc["claim"], "G": doc["goal"], "WP": doc["wp"], "M": doc["milestone"], "K": doc["metric"],
               "R": doc["risk"], "H": doc["confirm"], "X": doc["gap"], "Q": doc["question"]}

    # ---- claims: anchor verification ----
    claim_ok = {}
    claim_nums = {}
    for cid, c in doc["claim"].items():
        kind = (c.get("kind") or "").lower()
        c["kind"] = kind
        if kind not in ("published", "cited", "workorder", "plan", "inference", "gap"):
            R.add("ERROR", "CLAIM_KIND", cid, f"kind '{kind}' must be published|cited|workorder|plan|inference|gap")
        st = c.get("statement", "")
        if not st:
            R.add("WARN", "CLAIM_STATEMENT", cid, "no statement")
        if kind in ("published", "cited", "workorder"):
            q = c.get("quote", "")
            bid, how = src.find(q, c.get("source"))
            c["verified_source"] = bid
            c["verification"] = how
            if how in ("not-found", "empty"):
                R.add("ERROR", "QUOTE_NOT_FOUND", cid,
                      f"quote not found verbatim in sources (source={c.get('source')}). Copy an exact substring (>=6 chars) of the block, or change kind")
                claim_ok[cid] = False
            else:
                if how == "relocated":
                    R.add("WARN", "SOURCE_RELOCATED", cid, f"quote found in {bid}, not in {c.get('source')}; map uses {bid}")
                claim_ok[cid] = True
                block_txt = src.by_id.get(bid, {}).get("text", "") if bid != "case.json" else src.case_text
                support = numbers_in(block_txt) | numbers_in(q)
                extra = numbers_in(st) - support
                if extra:
                    R.add("ERROR", "STATEMENT_NUMBER", cid,
                          f"numbers {sorted(extra)} in statement are not in the cited block/quote {bid}")
                claim_nums[cid] = numbers_in(st) & support | numbers_in(q)
        elif kind in ("plan", "inference", "gap"):
            claim_ok[cid] = True
            claim_nums[cid] = set()
            if kind == "inference" and not c.get("basis"):
                R.add("WARN", "INFERENCE_BASIS", cid, "inference without basis: list the claim ids it rests on")

    # ---- plan numbers ----
    plan_nums = set()
    for k in ("goal", "wp", "milestone", "metric", "risk", "confirm", "gap", "question"):
        for v in doc[k].values():
            for fv in v.values():
                if isinstance(fv, str):
                    plan_nums |= numbers_in(fv)
    plan_nums |= {fmt_num(float(x)) for x in (cons["months"], cons["unit_cap"] or 0, cons["n_goals"], len(secs))}
    small = {str(i) for i in range(0, 11)}

    # ---- sections ----
    total = 0
    unit = cons["size_unit"]
    referenced = {k: set() for k in all_ids}
    sec_marks = {}
    sec_n = {}
    for s in secs:
        sid = s["id"]
        paras = doc["sections"].get(sid)
        if not paras:
            R.add("ERROR", "SECTION_MISSING", sid, f"section {s['title']} missing or empty")
            sec_marks[sid] = set()
            continue
        txt = "\n".join(paras)
        n = han_count(strip_marks(txt)) if unit == "han_chars" else word_count(strip_marks(txt))
        total += n
        sec_n[sid] = n
        min_sec = max(30, round(0.35 * cons["size_min"] / max(1, len(secs))))
        if n < min_sec:
            R.add("ERROR", "SECTION_THIN", sid, f"{s['title']} has only {n} {unit}; needs substantive text (>= {min_sec})")
        marks = set()
        for pi, p in enumerate(paras, 1):
            pid = f"{abbr[sid]}{pi}"
            pm = MARK_RE.findall(p)
            if not pm:
                R.add("ERROR", "PARA_UNANCHORED", pid, "paragraph has no [C#]/[G#]/[WP#]/[H#]/[X#] marker; every paragraph must be traceable")
            for t, i in pm:
                key = f"{t}{i}"
                marks.add(key)
                referenced[t].add(key)
                if key not in all_ids[t]:
                    R.add("ERROR", "MARK_UNDEFINED", pid, f"[{key}] used but no @{ {'C':'claim','G':'goal','WP':'wp','M':'milestone','K':'metric','R':'risk','H':'confirm','X':'gap','Q':'question'}[t]} {key} block")
            for sent in split_sentences(p):
                plain = strip_marks(sent)
                for w in HYPE_ERR:
                    if w.lower() in plain.lower():
                        R.add("ERROR", "HYPE", pid, f"unverifiable superlative '{w}': state the concrete difference to a named prior work instead")
                for w in HYPE_WARN:
                    if w.lower() in plain.lower():
                        R.add("WARN", "HYPE_SOFT", pid, f"vague intensifier '{w}' - quantify or cite")
                for m in CN_NUM_FACT.finditer(plain):
                    R.add("ERROR", "CN_NUMERAL", pid,
                          f"'{m.group(0)}' writes a quantity in Chinese numerals, which the number check cannot verify: "
                          f"use Arabic digits exactly as the source gives them (e.g. 2倍, 15%)")
                if re.search(SUBJECT, plain) and re.search(DONE, plain) and not re.search(GAP_TOKENS, sent) and not re.search(NEGATION, plain):
                    sev = "WARN" if cons.get("applicant_evidence_supplied") else "ERROR"
                    R.add(sev, "APPLICANT_DONE_CLAIM", pid,
                          f"sentence presents applicant-owned completed work/resources without evidence: '{plain[:60]}...' -> attribute to the source authors, mark as 拟开展, or tag [H#]/[X#] 待申请人确认")
                cs = [f"C{i}" for t, i in MARK_RE.findall(sent) if t == "C"]
                if any(doc["claim"].get(c, {}).get("kind") == "published" for c in cs):
                    if not any(a.lower() in plain.lower() for a in attrib):
                        R.add("WARN", "ATTRIBUTION", pid, "sentence uses a published result without naming its source (原文作者/文献…): readers may take it as the applicant's own result")
            allowed = set(plan_nums) | small
            for t, i in pm:
                if t == "C":
                    allowed |= claim_nums.get(f"C{i}", set())
                    c = doc["claim"].get(f"C{i}")
                    if c and c.get("kind") in ("plan", "inference"):
                        allowed |= numbers_in(c.get("statement", ""))
            extra = numbers_in(p) - allowed
            if extra:
                anywhere = {x for x in extra if x in src.all_numbers()}
                if anywhere:
                    R.add("WARN", "NUMBER_UNCITED", pid,
                          f"numbers {sorted(anywhere)} exist in the material but not in the claims cited here: cite the claim that holds them")
                if extra - anywhere:
                    R.add("ERROR", "UNSOURCED_NUMBER", pid,
                          f"numbers {sorted(extra - anywhere)} appear nowhere in the material, the cited claims or the plan blocks")
        sec_marks[sid] = marks
    lo, hi = cons["size_min"], cons["size_max"]
    # keep a safety margin inside the work-order range: reviewers may count headings/markers differently
    s_lo, s_hi = int(lo * 1.03), int(hi * 0.96)
    if total < s_lo or total > s_hi:
        R.add("ERROR", "SIZE", "draft", f"seven-section body = {total} {unit}; work order {lo}-{hi}, "
              f"aim for {s_lo}-{s_hi} (margin, since other counters include headings): "
              f"{'cut' if total > s_hi else 'add'} about {abs(total - (s_hi if total > s_hi else s_lo)) + 40} {unit}"
              f"{' by deleting whole low-value sentences (repeats across sections, restated work-order text), keeping complete sentences, never keyword strings' if total > s_hi else ''}. "
              f"Edit EVERY section toward its target (now->target): "
              + ", ".join(f"{k} {v}->{round(v * ((s_hi - 120) if total > s_hi else (s_lo + 150)) / max(1, total))}"
                          for k, v in sec_n.items()))

    # ---- plan consistency ----
    goals, wps = doc["goal"], doc["wp"]
    if len(goals) != cons["n_goals"]:
        R.add("ERROR", "GOAL_COUNT", "plan", f"{len(goals)} goals defined, work order requires {cons['n_goals']}")
    tot_units = 0.0
    months = cons["months"]
    wp_range = {}
    for wid, w in wps.items():
        g = w.get("goal", "").strip("[] ")
        if g not in goals:
            R.add("ERROR", "WP_GOAL", wid, f"goal '{g}' of {wid} is not a defined goal")
        mo = re.findall(r"\d+", w.get("months", ""))
        if len(mo) >= 1:
            a, b = int(mo[0]), int(mo[-1])
            wp_range[wid] = (a, b)
            if a < 1 or b > months or a > b:
                R.add("ERROR", "WP_MONTHS", wid, f"months {w.get('months')} outside 1-{months}")
        else:
            R.add("ERROR", "WP_MONTHS", wid, "months missing (format: 1-4)")
        u = re.findall(r"\d+(?:\.\d+)?", w.get("units", ""))
        if u:
            tot_units += float(u[0])
        elif cons["unit_cap"] is not None:
            R.add("ERROR", "WP_UNITS", wid, "planning units missing")
        for f in ("content", "method", "output"):
            if not w.get(f):
                R.add("WARN", "WP_FIELD", wid, f"field '{f}' empty")
    if cons["unit_cap"] is not None and tot_units > cons["unit_cap"] + 1e-9:
        R.add("ERROR", "UNIT_CAP", "plan", f"planning units sum {fmt_num(tot_units)} > cap {fmt_num(cons['unit_cap'])}")
    for mid, m in doc["milestone"].items():
        w = m.get("wp", "").strip("[] ")
        mo = re.findall(r"\d+", m.get("month", ""))
        if w not in wps:
            R.add("ERROR", "MS_WP", mid, f"wp '{w}' undefined")
        if not mo or int(mo[-1]) > months or int(mo[-1]) < 1:
            R.add("ERROR", "MS_MONTH", mid, f"month '{m.get('month')}' must be within 1-{months}")
        elif w in wp_range and not (wp_range[w][0] <= int(mo[-1]) <= wp_range[w][1]):
            R.add("WARN", "MS_OUTSIDE_WP", mid, f"month {mo[-1]} outside {w} window {wp_range[w]}")
    for kid, k in doc["metric"].items():
        g = k.get("goal", "").strip("[] ")
        if g not in goals:
            R.add("ERROR", "METRIC_GOAL", kid, f"goal '{g}' undefined")
        txt = " ".join(str(v) for v in k.values())
        for w in GUARANTEE:
            if w in txt:
                R.add("WARN", "METRIC_GUARANTEE", kid, f"'{w}': metrics are evaluation plans, not promised results")
        if not (k.get("method") or k.get("test")):
            R.add("WARN", "METRIC_TEST", kid, "no test/method: how will the indicator be checked?")
        if not k.get("criterion"):
            R.add("ERROR", "METRIC_CRITERION", kid, "add `criterion:` = which observed result counts as support / "
                  "non-support (threshold or decision rule). Without it a metric is untestable")
    # goals and the question must be scientific, not about the writing discipline itself
    meta_re = re.compile(r"(可回溯|可追溯|溯源|证据链|证据映射|标注覆盖|可核验性|引用核验|写作规范|证据边界)")
    for gid, g in doc["goal"].items():
        mm = meta_re.search(g.get("text", g.get("title", "")))
        if mm:
            R.add("ERROR", "META_GOAL", gid, f"goal is about documentation ('{mm.group(1)}'), not science: traceability is "
                  "how this draft is written, not what the project researches. Rewrite as a research aim")
    for gid in goals:
        gw = [w for w, v in wps.items() if v.get("goal", "").strip("[] ") == gid]
        if not gw:
            R.add("ERROR", "GOAL_NO_WP", gid, "no work package serves this goal")
        if not any(m.get("wp", "").strip("[] ") in gw for m in doc["milestone"].values()):
            R.add("ERROR", "GOAL_NO_MS", gid, "no milestone for this goal's work packages")
        if not any(k.get("goal", "").strip("[] ") == gid for k in doc["metric"].values()):
            R.add("ERROR", "GOAL_NO_METRIC", gid, "no testable metric for this goal")
        for sid in ("goals", "content", "route"):
            if sid in sec_marks and gid not in sec_marks[sid]:
                R.add("ERROR", "GOAL_NOT_IN_SECTION", gid, f"[{gid}] not referenced in section '{sid}' (goal-content-route must align one-to-one)")
    for wid in wps:
        for sid in ("content", "route"):
            if sid in sec_marks and wid not in sec_marks[sid]:
                R.add("ERROR", "WP_NOT_IN_SECTION", wid, f"[{wid}] not referenced in section '{sid}'")
    # ---- risks / confirmations / gaps ----
    risks = doc["risk"]
    if len(risks) < cons["min_risks"]:
        R.add("ERROR", "RISKS", "plan", f"{len(risks)} risks; need >= {cons['min_risks']} with fallback")
    for rid, r in risks.items():
        if not r.get("fallback"):
            R.add("ERROR", "RISK_FALLBACK", rid, "risk without fallback/alternative")
    conf = doc["confirm"]
    if len(conf) < cons["min_confirms"]:
        R.add("ERROR", "CONFIRMS", "plan", f"{len(conf)} human-confirmation items; need >= {cons['min_confirms']}")
    ctext = " ".join(" ".join(str(x) for x in v.values()) for v in conf.values())
    if not cons.get("applicant_evidence_supplied") and not re.search(r"申请人|前期成果|自有|团队|applicant", ctext):
        R.add("ERROR", "CONFIRM_APPLICANT", "plan", "no confirmation item for the real applicant's own preliminary results/resources")
    if not cons.get("funder_notice_supplied") and not re.search(r"指南|资助|基金|申报要求|funder|guideline", ctext):
        R.add("ERROR", "CONFIRM_FUNDER", "plan", "no confirmation item for the real funder guideline/requirements")
    if not doc["gap"]:
        R.add("WARN", "GAPS", "plan", "no @gap block: list material gaps explicitly")
    # unreferenced claims
    for cid in doc["claim"]:
        if cid not in referenced["C"]:
            R.add("WARN", "CLAIM_UNUSED", cid, "claim defined but not cited in any paragraph")
    ok_v = ("exact-hint", "relocated", "case")
    # headline = source claims (need a quote) that the text actually cites; inference/plan/gap claims carry no quote
    quoted = [c for cid, c in doc["claim"].items()
              if c.get("kind") in ("published", "cited", "workorder") and cid in referenced["C"]]
    stats = {"total": total, "unit": unit, "units_sum": tot_units, "claims": len(quoted),
             "claims_verified": sum(1 for c in quoted if c.get("verification") in ok_v),
             "claims_defined": len(doc["claim"]),
             "claims_unused": sum(1 for cid in doc["claim"] if cid not in referenced["C"]),
             "claims_inference_or_plan": sum(1 for c in doc["claim"].values() if c.get("kind") in ("plan", "inference", "gap")),
             "paragraphs": sum(len(doc["sections"].get(s["id"], [])) for s in secs)}
    return R, stats


# ----------------------------------------------------------------------------- rendering helpers
def para_records(doc, cons):
    recs = []
    for s in cons["sections"]:
        for pi, p in enumerate(doc["sections"].get(s["id"], []), 1):
            recs.append({"section": s["id"], "title": s["title"], "pid": f"{s['abbr']}{pi}", "text": p,
                         "marks": [f"{t}{i}" for t, i in MARK_RE.findall(p)]})
    return recs


def evidence_rows(doc, cons, src):
    rows = []
    for r in para_records(doc, cons):
        for mk in dict.fromkeys(r["marks"]):
            if mk.startswith("C") and mk in doc["claim"]:
                c = doc["claim"][mk]
                b = src.by_id.get(c.get("verified_source") or "", {})
                rows.append({"section": r["title"], "paragraph": r["pid"], "claim": mk, "kind": c.get("kind", ""),
                             "statement": c.get("statement", ""),
                             "source_block": c.get("verified_source") or c.get("source", ""),
                             "source_file": os.path.basename(b.get("file", "")) if b else ("case.json" if c.get("verified_source") == "case.json" else ""),
                             "page": b.get("page", "") if b else "",
                             "quote": c.get("quote", ""),
                             "verification": c.get("verification", "n/a (plan/inference/gap)"),
                             "status": {"published": "已发表结果（归原作者）", "cited": "原文引用的他人文献",
                                        "workorder": "组织方工作单要求", "plan": "拟开展", "inference": "申请人推断（需确认）",
                                        "gap": "材料缺口"}.get(c.get("kind", ""), "")})
            elif mk[:1] in ("G", "W", "M", "K", "R", "H", "X", "Q"):
                rows.append({"section": r["title"], "paragraph": r["pid"], "claim": mk, "kind": "plan-ref",
                             "statement": "", "source_block": "plan blocks", "source_file": "", "page": "",
                             "quote": "", "verification": "n/a", "status": "拟开展/计划要素" if mk[0] in "GWMKQ" else ("人工确认项" if mk[0] == "H" else ("风险" if mk[0] == "R" else "材料缺口"))})
    return rows


def plan_tables(doc):
    mat = []
    for gid, g in doc["goal"].items():
        wps = [w for w in doc["wp"].values() if w.get("goal", "").strip("[] ") == gid]
        mets = [k for k in doc["metric"].values() if k.get("goal", "").strip("[] ") == gid]
        for w in wps or [{}]:
            mss = [m for m in doc["milestone"].values() if m.get("wp", "").strip("[] ") == w.get("id")]
            mat.append({"goal": gid, "goal_text": g.get("text", g.get("title", "")),
                        "wp": w.get("id", ""), "wp_content": w.get("content", ""), "months": w.get("months", ""),
                        "units": w.get("units", ""), "method": w.get("method", ""),
                        "input": w.get("input", ""), "output": w.get("output", ""),
                        "milestones": "; ".join(f"{m['id']}(第{m.get('month','?')}月): {m.get('check', m.get('deliverable', ''))}" for m in mss),
                        "metrics": "; ".join(f"{k['id']}: {k.get('indicator', k.get('text', ''))}（检验: {k.get('method', k.get('test', ''))}"
                                             + (f"；判据: {k['criterion']}" if k.get("criterion") else "") + "）" for k in mets)})
    return mat


# ----------------------------------------------------------------------------- markdown
def md_escape_cell(s):
    return str(s).replace("|", "/").replace("\n", " ")


def md_table(headers, rows):
    out = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    for r in rows:
        out.append("| " + " | ".join(md_escape_cell(x) for x in r) + " |")
    return "\n".join(out)


def build_markdown(doc, cons, src, stats, rep, case, annotated=True):
    title = doc["meta"].get("title") or "基金申请书章节草稿"
    L = [f"# {title}", ""]
    if annotated:
        L.append("> 状态：源材料限定草稿（source-bounded draft）。文中引用的实验结果均为所供公开论文原作者的已发表结果，"
                 "不代表申请人已完成工作；研究目标、内容、路线、指标与规划单位均为**拟开展**计划。"
                 "〔BG1〕等为段落编号，[C#] 为证据条目，[G#]/[WP#]/[K#] 为计划要素，[H#]/[X#] 为人工确认项/材料缺口。"
                 f" case_id: {case.get('case_id','')}")
        L.append("")
    for s in cons["sections"]:
        L.append(f"## {cons['sections'].index(s) + 1}. {s['title']}")
        L.append("")
        for pi, p in enumerate(doc["sections"].get(s["id"], []), 1):
            if annotated:
                L.append(f"〔{s['abbr']}{pi}〕{p}")
            else:
                L.append(clean_text(p))
            L.append("")
    if not annotated:
        # the text cites G#/WP#/M#/K#/R#/H#: define them here so the paste-ready draft stands alone
        L.append("## 附：计划要素一览（拟开展；附表，不计入正文七节篇幅）")
        L.append("")
        rows = []
        for gid in doc["goal"]:
            wps = [w for w in doc["wp"].values() if w.get("goal", "").strip("[] ") == gid]
            mss = [m for m in doc["milestone"].values() if m.get("wp", "").strip("[] ") in {w["id"] for w in wps}]
            mets = [k for k in doc["metric"].values() if k.get("goal", "").strip("[] ") == gid]
            rows.append([gid, "; ".join(f"{w['id']}（{w.get('months', '')}月；{w.get('units', '')}）" for w in wps),
                         "; ".join(f"{m['id']} 第{m.get('month', '?')}月" for m in mss),
                         "; ".join(f"{k['id']} {k.get('indicator', k.get('text', ''))}；判据：{k.get('criterion', '')}" for k in mets)])
        L.append(md_table(["目标", "工作包（月；规划单位）", "里程碑", "考核指标与判据"], rows))
        cap = cons["unit_cap"]
        L.append("")
        L.append(f"规划单位合计 {fmt_num(stats['units_sum'])}" + (f"（上限 {fmt_num(cap)}，非货币）" if cap is not None else "")
                 + f"；全部计划在 {cons['months']} 个月内。")
        L.append("")
        L.append(md_table(["风险", "内容", "备选/应对"], [[r["id"], clean_text(r.get("risk", "")), clean_text(r.get("fallback", ""))] for r in doc["risk"].values()]))
        L.append("")
        L.append(md_table(["待确认", "事项", "责任方"], [[h["id"], clean_text(h.get("item", "")), h.get("owner", "申请人")] for h in doc["confirm"].values()]))
        L.append("")
        return "\n".join(L)
    L.append("---")
    L.append("## 附表A 研究目标—工作包—里程碑—考核指标矩阵（拟开展）")
    L.append("")
    L.append(md_table(["目标", "工作包", "时间(月)", "规划单位", "内容/方法", "输入→输出", "里程碑", "考核指标(评估计划)"],
                      [[f"{r['goal']} {r['goal_text']}", r["wp"], r["months"], r["units"],
                        f"{r['wp_content']} / {r['method']}", f"{r['input']} → {r['output']}", r["milestones"], r["metrics"]]
                       for r in plan_tables(doc)]))
    L.append("")
    cap = cons["unit_cap"]
    L.append(f"## 附表B 规划单位分项与合计（{cons.get('unit_meaning') or '规划单位，非货币'}）")
    L.append("")
    rows = [[w["id"], w.get("goal", ""), w.get("months", ""), w.get("units", ""), w.get("content", "")] for w in doc["wp"].values()]
    rows.append(["合计", "", f"≤{cons['months']}月", fmt_num(stats["units_sum"]) + (f" / 上限 {fmt_num(cap)}" if cap is not None else ""), ""])
    L.append(md_table(["工作包", "目标", "时间", "规划单位", "内容"], rows))
    L.append("")
    L.append("## 附表C 风险与备选方案")
    L.append("")
    L.append(md_table(["编号", "关联", "风险", "备选/应对"], [[r["id"], r.get("wp", r.get("goal", "")), r.get("risk", ""), r.get("fallback", "")] for r in doc["risk"].values()]))
    L.append("")
    L.append("## 附表D 人工确认项与材料缺口")
    L.append("")
    L.append(md_table(["编号", "确认事项", "原因", "责任方"], [[h["id"], h.get("item", ""), h.get("reason", ""), h.get("owner", "申请人")] for h in doc["confirm"].values()]))
    L.append("")
    if doc["gap"]:
        L.append(md_table(["编号", "缺口", "影响/处置"], [[x["id"], x.get("item", ""), x.get("impact", "")] for x in doc["gap"].values()]))
        L.append("")
    L.append("## 附表E 段落—要素—证据三级对应（摘要，全表见 evidence_map.csv）")
    L.append("")
    L.append(md_table(["段落", "条目", "性质", "来源位置", "原文摘录", "核验"],
                      [[r["paragraph"], r["claim"], r["status"], (f"{r['source_file']} p{r['page']} [{r['source_block']}]" if r["page"] else f"{r['source_file']} [{r['source_block']}]") if r["source_file"] else r["source_block"],
                        (r["quote"][:120] + ("…" if len(r["quote"]) > 120 else "")), r["verification"]]
                       for r in evidence_rows(doc, cons, src) if r["kind"] != "plan-ref"]))
    L.append("")
    L.append(f"*自动核验：{stats['claims_verified']}/{stats['claims']} 条证据摘录在源文件中逐字找到；正文 {stats['total']} {'汉字' if stats['unit']=='han_chars' else 'words'}；"
             f"检查结果 ERROR={rep.count('ERROR')} WARN={rep.count('WARN')}（详见 check_report.md）。*")
    return "\n".join(L)


def md_to_html(md, title):
    out = [f"<!doctype html><html><head><meta charset='utf-8'><title>{html.escape(title)}</title>",
           "<style>body{font-family:'Noto Serif CJK SC','Songti SC','SimSun',serif;max-width:900px;margin:24px auto;line-height:1.7;font-size:14px}"
           "table{border-collapse:collapse;font-size:11px;margin:8px 0}td,th{border:1px solid #999;padding:3px 5px;vertical-align:top}"
           "blockquote{background:#f4f4f4;border-left:4px solid #888;margin:0;padding:6px 10px}h1{font-size:20px}h2{font-size:16px;margin-top:18px}"
           ".mk{color:#777;font-size:10px}</style></head><body>"]
    rows = []
    for line in md.split("\n") + [""]:
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if all(re.fullmatch(r"-+", c) for c in cells if c):
                continue
            rows.append(cells)
            continue
        if rows:
            out.append("<table>" + "".join("<tr>" + "".join(f"<{'th' if i == 0 else 'td'}>{inline(c)}</{'th' if i == 0 else 'td'}>" for c in r) + "</tr>" for i, r in enumerate(rows)) + "</table>")
            rows = []
        if line.startswith("# "):
            out.append(f"<h1>{inline(line[2:])}</h1>")
        elif line.startswith("## "):
            out.append(f"<h2>{inline(line[3:])}</h2>")
        elif line.startswith("> "):
            out.append(f"<blockquote>{inline(line[2:])}</blockquote>")
        elif line.strip() == "---":
            out.append("<hr>")
        elif line.strip():
            out.append(f"<p>{inline(line)}</p>")
    out.append("</body></html>")
    return "\n".join(out)


def inline(s):
    s = html.escape(s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"\*(.+?)\*", r"<i>\1</i>", s)
    s = re.sub(r"(\[(?:C|G|WP|M|K|R|H|X|Q)\d+\]|〔[A-Z]{2}\d+〕)", r"<span class='mk'>\1</span>", s)
    return s


# ----------------------------------------------------------------------------- docx (minimal, stdlib)
def _run(text, bold=False, size=None, color=None):
    rpr = "<w:rPr><w:rFonts w:ascii='Times New Roman' w:hAnsi='Times New Roman' w:eastAsia='SimSun'/>"
    if bold:
        rpr += "<w:b/>"
    if color:
        rpr += f"<w:color w:val='{color}'/>"
    if size:
        rpr += f"<w:sz w:val='{size}'/><w:szCs w:val='{size}'/>"
    rpr += "</w:rPr>"
    return f"<w:r>{rpr}<w:t xml:space='preserve'>{html.escape(text, quote=False)}</w:t></w:r>"


def _para(text, bold=False, size=None, mark_grey=True):
    parts = re.split(r"(\[(?:C|G|WP|M|K|R|H|X|Q)\d+\]|〔[A-Z]{2}\d+〕|\*\*.+?\*\*)", text)
    runs = []
    for p in parts:
        if not p:
            continue
        if mark_grey and re.fullmatch(r"\[(?:C|G|WP|M|K|R|H|X|Q)\d+\]|〔[A-Z]{2}\d+〕", p):
            runs.append(_run(p, size=16, color="808080"))
        elif p.startswith("**") and p.endswith("**"):
            runs.append(_run(p[2:-2], bold=True, size=size))
        else:
            runs.append(_run(p, bold=bold, size=size))
    return f"<w:p><w:pPr><w:spacing w:after='120' w:line='360' w:lineRule='auto'/></w:pPr>{''.join(runs)}</w:p>"


def _table(rows):
    x = ["<w:tbl><w:tblPr><w:tblW w:w='5000' w:type='pct'/><w:tblBorders>"
         + "".join(f"<w:{b} w:val='single' w:sz='4' w:color='999999'/>" for b in ("top", "left", "bottom", "right", "insideH", "insideV"))
         + "</w:tblBorders></w:tblPr>"]
    for ri, r in enumerate(rows):
        x.append("<w:tr>" + "".join(f"<w:tc><w:p>{_run(str(c), bold=(ri == 0), size=16)}</w:p></w:tc>" for c in r) + "</w:tr>")
    x.append("</w:tbl><w:p/>")
    return "".join(x)


def write_docx(md, path):
    body = []
    rows = []
    for line in md.split("\n") + [""]:
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if not all(re.fullmatch(r"-+", c) for c in cells if c):
                rows.append(cells)
            continue
        if rows:
            body.append(_table(rows))
            rows = []
        if line.startswith("# "):
            body.append(_para(line[2:], bold=True, size=32))
        elif line.startswith("## "):
            body.append(_para(line[3:], bold=True, size=26))
        elif line.startswith("> "):
            body.append(_para(line[2:], size=18))
        elif line.strip() and line.strip() != "---":
            body.append(_para(line.replace("*", "") if line.startswith("*") else line, size=21))
    doc = ("<?xml version='1.0' encoding='UTF-8' standalone='yes'?>"
           "<w:document xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'><w:body>"
           + "".join(body) + "<w:sectPr><w:pgSz w:w='11906' w:h='16838'/><w:pgMar w:top='1300' w:right='1200' w:bottom='1300' w:left='1200' w:header='720' w:footer='720' w:gutter='0'/></w:sectPr></w:body></w:document>")
    ct = ("<?xml version='1.0' encoding='UTF-8' standalone='yes'?><Types xmlns='http://schemas.openxmlformats.org/package/2006/content-types'>"
          "<Default Extension='rels' ContentType='application/vnd.openxmlformats-package.relationships+xml'/>"
          "<Default Extension='xml' ContentType='application/xml'/>"
          "<Override PartName='/word/document.xml' ContentType='application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml'/></Types>")
    rels = ("<?xml version='1.0' encoding='UTF-8' standalone='yes'?><Relationships xmlns='http://schemas.openxmlformats.org/package/2006/relationships'>"
            "<Relationship Id='rId1' Type='http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument' Target='word/document.xml'/></Relationships>")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", doc)


# ----------------------------------------------------------------------------- pdf preview
def _cjk_font():
    rc = shutil.which("fc-list")
    if not rc:
        return None
    try:
        out = subprocess.run(["fc-list", ":lang=zh", "family"], capture_output=True, timeout=5).stdout.decode("utf-8", "replace")
        fams = [f.split(",")[0].strip() for f in out.splitlines() if f.strip()]
        for pref in ("Noto Serif CJK SC", "Songti SC", "PingFang SC", "Noto Sans CJK SC", "Source Han Serif SC", "WenQuanYi Micro Hei", "SimSun", "AR PL UMing CN"):
            if pref in fams:
                return pref
        return fams[0] if fams else None
    except Exception:  # noqa: BLE001
        return None


def render_pdf(out_dir, docx_path, html_path, md_path, budget=40.0):
    """try LibreOffice -> chromium -> playwright -> pandoc/xelatex within a TOTAL time budget; returns (pdf or None, log)."""
    log = []
    deadline = time.time() + budget

    def left(need=3.0):
        r = deadline - time.time()
        return r if r >= need else 0
    pdf = os.path.join(out_dir, "proposal.pdf")
    for exe in ("soffice", "libreoffice"):
        if shutil.which(exe):
            try:
                tmp = os.path.join(out_dir, ".lo_tmp")
                os.makedirs(tmp, exist_ok=True)
                if not left():
                    break
                p = subprocess.run([exe, "--headless", "--convert-to", "pdf", "--outdir", tmp, docx_path],
                                   capture_output=True, timeout=left())
                cand = os.path.join(tmp, os.path.splitext(os.path.basename(docx_path))[0] + ".pdf")
                if os.path.exists(cand) and os.path.getsize(cand) > 1000:
                    shutil.move(cand, pdf)
                    shutil.rmtree(tmp, ignore_errors=True)
                    log.append(f"pdf via {exe} from docx")
                    return pdf, log
                shutil.rmtree(tmp, ignore_errors=True)
                log.append(f"{exe} failed rc={p.returncode}: {p.stderr.decode('utf-8','replace')[:200]}")
            except Exception as e:  # noqa: BLE001
                log.append(f"{exe} error: {e}")
            break
    for exe in ("chromium", "chromium-browser", "google-chrome", "chrome", "headless_shell"):
        if shutil.which(exe) and left():
            try:
                subprocess.run([exe, "--headless", "--no-sandbox", "--disable-gpu", f"--print-to-pdf={pdf}", "file://" + os.path.abspath(html_path)],
                               capture_output=True, timeout=left())
                if os.path.exists(pdf) and os.path.getsize(pdf) > 1000:
                    log.append(f"pdf via {exe} from html")
                    return pdf, log
            except Exception as e:  # noqa: BLE001
                log.append(f"{exe} error: {e}")
    try:  # playwright (browser-automation tool) if installed
        if not left(10):
            raise RuntimeError("render budget exhausted")
        from playwright.sync_api import sync_playwright  # type: ignore
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            pg = b.new_page()
            pg.set_default_timeout(max(1000, int(left(0) * 1000)))
            pg.goto("file://" + os.path.abspath(html_path))
            pg.pdf(path=pdf, format="A4", print_background=True)
            b.close()
        if os.path.exists(pdf) and os.path.getsize(pdf) > 1000:
            log.append("pdf via playwright chromium from html")
            return pdf, log
    except Exception as e:  # noqa: BLE001
        log.append(f"playwright unavailable: {str(e)[:120]}")
    if shutil.which("pandoc") and shutil.which("xelatex") and left():
        font = _cjk_font()
        cmd = ["pandoc", md_path, "-o", pdf, "--pdf-engine=xelatex", "-V", "geometry:margin=2cm"]
        if font:
            cmd += ["-V", f"CJKmainfont={font}"]
        try:
            p = subprocess.run(cmd, capture_output=True, timeout=left())
            if os.path.exists(pdf) and os.path.getsize(pdf) > 1000:
                log.append(f"pdf via pandoc+xelatex (CJK font {font})")
                return pdf, log
            log.append(f"pandoc failed: {p.stderr.decode('utf-8','replace')[:200]}")
        except Exception as e:  # noqa: BLE001
            log.append(f"pandoc error: {e}")
    log.append("no PDF renderer worked; proposal.html is the inspection preview")
    return None, log


def render_png(pdf, out_dir, timeout=20):
    if pdf and shutil.which("pdftoppm"):
        try:
            for n in os.listdir(out_dir):  # pdftoppm pads -1/-01 by page count: clear stale previews
                if n.startswith("proposal_page") and n.endswith(".png"):
                    os.remove(os.path.join(out_dir, n))
            subprocess.run(["pdftoppm", "-png", "-r", "70", "-f", "1", "-l", "1", "-singlefile", pdf,
                            os.path.join(out_dir, "proposal_page-1")], capture_output=True, timeout=max(3, min(20, timeout)))
            p = os.path.join(out_dir, "proposal_page-1.png")
            if os.path.exists(p):
                return p
        except Exception:  # noqa: BLE001
            pass
    return None


def write_csv(path, rows, headers):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=headers, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)
