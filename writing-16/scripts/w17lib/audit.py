"""Deterministic audit of a tagged draft against the source paragraphs and plan.json.

Severity: ERROR = must fix before delivery (fact drift, unknown source, placeholder, missing must-keep item,
length out of window, no limitation statement); WARN = review (rounding, dropped qualifier, causal upgrade,
possible overclaim, unexplained abbreviation); INFO = bookkeeping.
"""
import re

from .facts import CAUSAL_EN, CAUSAL_ZH, FIGREF, FIGREF_ZH, HEDGE_EN, HEDGE_ZH, figure_labels, source_number_set
from .textutil import TAG, count_length, is_cjk_text, numbers_in, split_heading_blocks, split_sentences

OVERCLAIM_ZH = ["证明了", "证实了", "彻底", "完全解决", "革命性", "颠覆", "首次", "世界领先", "国际领先", "国内领先", "突破性",
                "必将", "一定会", "根治", "治愈", "零风险", "绝对", "取代", "远超", "全面超越", "毫无疑问", "确保", "保证",
                "填补空白", "填补了", "唯一", "最好的", "完美"]
OVERCLAIM_EN = [r"\bprove[sdn]?\b", r"\bbreakthrough", r"\brevolution", r"\bfirst[- ]ever\b", r"\bguarantee", r"\balways\b",
                r"\bnever\b", r"\beliminat", r"\bcure[sd]?\b", r"\bcompletely\b", r"\bwill replace\b", r"\bgame[- ]chang",
                r"\bunprecedented\b", r"\bworld[- ]leading\b", r"\bperfect", r"\bdefinitive"]
OVERCLAIM_SRC_ROOT = {"证明了": r"prov|demonstrat|shown|show", "证实了": r"confirm|verif|demonstrat", "首次": r"first|novel",
                      "突破性": r"breakthrough", "取代": r"replac|substitut", "彻底": r"complete|entire",
                      "保证": r"guarantee|ensure", "确保": r"ensure|guarantee"}
LIMIT_MARK_ZH = (r"局限|限制|不足|尚需|仍需|有待|尚未|前提|条件下|仅在|仅限|只在|并不意味|不能直接|不等于|需要进一步|还需|待验证|适用范围|边界|"
                 r"不能(?:说|得出|证明|断定|推断|确定|下结论|据此)|无法(?:判断|确定|区分|分开|检验|证明|推断|得出)|不代表|未(?:测量|报告|评估|检验)|"
                 r"没有(?:测量|报告|评估|检验|对照|回答)|混杂|横断面|不确定|还不能|未经同行评审|预印本")
LIMIT_MARK_EN = (r"limitation|limited|caveat|only (in|under|for)|does not (mean|imply)|not yet|further (work|study|testing)|remain|"
                 r"under (these|the) (test )?conditions|boundary|preliminary|cannot (show|prove|tell|conclude|separate|say)|"
                 r"(did|was|were) not (measure|test|assess|report)|confound|cross-sectional|uncertain|not peer[- ]reviewed|preprint")
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
PLACEHOLDER = r"TODO|TBD|XXX|\?\?\?|【待补充】|\[待补充\]|（待补充）|此处插入|\[insert|lorem ipsum|【待定】|（待定）"
# DOIs, URLs and ISBN-like ids are identifiers, not numbers to trace
IDENT = re.compile(r"(?:doi\s*[:：]?\s*)?10\.\d{4,9}/\S+|https?://\S+|www\.\S+", re.I)
REL_TOL = 0.01


COMPARE = re.compile(r"compared (to|with)|than|relative to|versus|\bvs\.?|increase|improve|higher|lower|reduc|elevated|"
                     r"相比|高于|低于|提高|降低|增加|减少", re.I)


def _comparison_context(raw, texts):
    """Source clause around a percentage, if it is stated as a comparison (None otherwise)."""
    for t in texts:
        for m in re.finditer(r"(?<![\d.])" + re.escape(raw) + r"\s*%", t):
            near = t[max(0, m.start() - 90): m.end() + 60]
            if COMPARE.search(near):
                return re.sub(r"\s+", " ", t[max(0, m.start() - 90): m.end() + 90]).strip()
    return None


def _table_rows(paras):
    """(table label, header cells, row label, values) for every pipe/tab table row in the source."""
    rows = []
    for p in paras:
        lines = [l for l in p.get("text", "").splitlines() if l.count("|") >= 2 or l.count("\t") >= 2]
        if len(lines) < 2:
            continue
        label = p.get("text", "").splitlines()[0][:40]
        sep = "|" if lines[0].count("|") >= 2 else "\t"
        header = [c.strip() for c in lines[0].split(sep)]
        # columns must be samples/groups, not quantities with units (e.g. "Peak load (kN)")
        if sum(1 for c in header[1:] if re.search(r"\((MPa|GPa|%|mm|N|kg|g|s|min)\b|\[\d+\]", c)) >= 2:
            continue
        for l in lines[1:]:
            cells = [c.strip() for c in l.split(sep)]
            vals = []
            for c in cells[1:]:
                try:
                    vals.append(float(c.replace(",", "")))
                except ValueError:
                    vals.append(None)
            rows.append((label, header, cells[0], vals))
    return rows


def _reproduce_pct(x, raw, rows, limit=3):
    """Table value pairs (b vs a) in one row whose relative change b/a-1 rounds to x percent."""
    dec = len(raw.split(".")[1]) if "." in raw else 0
    tol = 0.5 * 10 ** (-dec) + 1e-9
    hits = []
    for label, header, rowname, vals in rows:
        for i, a in enumerate(vals):
            for j, b in enumerate(vals):
                if i == j or not a or b is None or a <= 0:
                    continue
                ch = (b / a - 1) * 100
                if abs(abs(ch) - x) <= tol:
                    ca = header[i + 1] if i + 1 < len(header) else f"col{i+1}"
                    cb = header[j + 1] if j + 1 < len(header) else f"col{j+1}"
                    hits.append(f"{label} / {rowname[:30]}: '{cb[:28]}' {b:g} vs '{ca[:28]}' {a:g}")
    return hits[:limit]


def _section_counts(blocks, unit):
    """Length per '##' section, so the writer knows where to cut or add."""
    parts, cur, acc = [], "(top)", []
    for b in blocks:
        if b["heading"]:
            if acc:
                parts.append((cur, count_length("\n".join(acc)).get(unit, 0)))
            cur, acc = b["clean"].lstrip("# ").strip()[:12], []
        else:
            acc.append(b["clean"])
    if acc:
        parts.append((cur, count_length("\n".join(acc)).get(unit, 0)))
    return "per section: " + ", ".join(f"{h} {n}" for h, n in parts)


def resolve_id(tok, ids, suffix_map):
    tok = tok.strip()
    if tok in ids:
        return [tok]
    if tok in suffix_map:
        return [suffix_map[tok]]
    m = re.match(r"^(.+?)\s*(?:\.\.|–|—|~)\s*(.+)$", tok)
    if m:
        a = resolve_id(m.group(1), ids, suffix_map)
        b = resolve_id(m.group(2), ids, suffix_map)
        if a and b:
            order = list(ids)
            i, j = order.index(a[0]), order.index(b[0])
            if i <= j:
                return order[i:j + 1]
    return []


def make_suffix_map(ids):
    sm = {}
    for i in ids:
        for cut in re.finditer(r"[-_#.:]", i):
            sm.setdefault(i[cut.end():], i)
        sm.setdefault(i.lower(), i)
    return sm


def parse_tag(body, ids, suffix_map):
    """[[S1-P041]] / [[P041, P042]] / [[P041|indicative]] / [[calc: ...]] / [[plan]] / [[gap]]."""
    parts = body.split("|")
    level = parts[1].strip() if len(parts) > 1 else None
    head = parts[0].strip()
    if re.match(r"^(calc|derived|plan|gap|note|editor|author)\b", head, re.I):
        return {"special": head.split(":")[0].lower(), "text": head, "ids": [], "bad": [], "level": level}
    got, bad = [], []
    for tok in re.split(r"[,;，；\s]+", head):
        if not tok:
            continue
        r = resolve_id(tok, ids, suffix_map)
        (got.extend(r) if r else bad.append(tok))
    return {"special": None, "ids": got, "bad": bad, "level": level}


def parse_draft(md, ids):
    """Blocks -> sentences with their resolved tags."""
    suffix_map = make_suffix_map(ids)
    md = split_heading_blocks(md)
    blocks = []
    for bi, raw in enumerate([b for b in re.split(r"\n\s*\n", md) if b.strip()]):
        is_heading = raw.lstrip().startswith("#")
        sents = []
        for s in (split_sentences(raw) if not is_heading else [raw.strip()]):
            tags = [parse_tag(m.group(1), ids, suffix_map) for m in TAG.finditer(s)]
            clean = TAG.sub("", s).strip()
            sents.append({"raw": s, "clean": clean, "tags": tags,
                          "ids": sorted({i for t in tags for i in t["ids"]}, key=list(ids).index),
                          "special": [t for t in tags if t["special"]]})
        blocks.append({"index": bi + 1, "heading": is_heading, "raw": raw, "clean": TAG.sub("", raw).strip(),
                       "sentences": sents})
    return blocks


def latin_tokens(s):
    return {w.lower() for w in re.findall(r"[A-Za-z][A-Za-z\-]{2,}", s)}


BRIDGE = {"可能": "may might could possibly", "提示": "suggest suggests indicate", "表明": "show shows indicate",
          "局限": "limitation limited", "限制": "limitation limited", "未": "not", "没有": "not", "户外": "outdoor field",
          "寿命": "life lifetime service", "成本": "cost costs", "强度": "strength", "刚度": "stiffness modulus",
          "重量": "weight mass", "质量": "mass quality", "风险": "risk", "样本": "sample samples", "样品": "sample samples",
          "测试": "test tested testing", "试验": "test trial experiment", "参与者": "participants", "患者": "patients",
          "随访": "follow-up follow", "相关": "associated association correlated", "关联": "associated association",
          "因果": "causal causality", "增加": "increase increased elevated", "降低": "decrease reduced lower",
          "提高": "increase improve improved", "温度": "temperature", "时间": "time duration", "未来": "future",
          "进一步": "further", "研究": "study research", "方法": "method technique", "结果": "results", "材料": "material materials",
          "样本量": "sample size", "对照组": "control group controls", "部件": "components parts",
          "应用": "application applications", "理论": "theoretical theoretically", "加速": "accelerated",
          "厚度": "thickness", "影响": "affect effect influence", "设计": "design", "模型": "model", "数据": "data",
          "对照": "control controls", "比较": "compared comparison", "最高": "up maximum", "可达": "up to"}


def _table_quote_units(text):
    """A table is quoted by caption + header + one data row (the row whose values the sentence uses), not whole."""
    rows = [r for r in (text or "").split("\n") if r.strip()]
    if len(rows) < 3:
        return [text]
    head = rows[0] + " ... " + rows[1]
    return [head + " ... " + r for r in rows[2:]]


def best_source_sentence(draft_sent, cited_paras, term_pairs):
    """Pick the verbatim source sentence that best supports a draft sentence."""
    dn = {round(v, 6) for v, _, _ in numbers_in(draft_sent)}
    dt = latin_tokens(draft_sent)
    for src_term, tgt in term_pairs:
        if tgt and tgt in draft_sent:
            dt |= latin_tokens(src_term)
    for zh, en in BRIDGE.items():
        if zh in draft_sent:
            dt |= set(en.split())
    d_hedge = bool(re.search(HEDGE_ZH, draft_sent) or re.search(HEDGE_EN, draft_sent, re.I))
    best, best_score = None, -1.0
    for p in cited_paras:
        if (p.get("kind") or "") == "table":
            cands = _table_quote_units(p["text"])
            if len(cands) > 1 and dn:
                rows = [c for c in cands if dn & {round(v, 6) for v, _, _ in numbers_in(c.split(" ... ")[-1])}]
                if len(rows) > 1:
                    cands.append(rows[0].rsplit(" ... ", 1)[0] + " ... " + " ... ".join(r.split(" ... ")[-1] for r in rows[:6]))
        else:
            cands = split_sentences(p["text"])
        for s in cands:
            sn = {round(v, 6) for v, _, _ in numbers_in(s)}
            st = latin_tokens(s)
            score = 3.0 * len(dn & sn) + len(dt & st) * 0.6 + (len(dt & st) / (1 + len(dt | st))) * 4
            if d_hedge and re.search(r"\b(may|might|could|suggest\w*|possibl\w*|not)\b", s, re.I):
                score += 0.8
            if score > best_score:
                best, best_score = (p["id"], s), score
    return best, best_score


def _close(v, pool, pct=False):
    for u in pool:
        if u == 0:
            continue
        if abs(v - u) / abs(u) <= REL_TOL:
            return u
        if pct and (abs(v * 100 - u) / abs(u) <= 1e-6 or abs(v - u * 100) / abs(u * 100) <= 1e-6):
            return u
    return None


def run_audit(md, paras, plan, brief_guess=None):
    ids = [p["id"] for p in paras]
    by_id = {p["id"]: p for p in paras}
    issues = []

    def add(sev, code, msg, where=None):
        if any(i["code"] == code and i["message"] == msg and i["where"] == where for i in issues):
            return
        issues.append({"severity": sev, "code": code, "message": msg, "where": where})

    if not md.strip():
        add("ERROR", "empty_draft", "draft is empty")
        return {"issues": issues, "blocks": [], "stats": {}}

    blocks = parse_draft(md, ids)
    src_nums = source_number_set(paras)
    month_src = {}
    for p_ in paras:
        for mi, mname in enumerate(MONTHS, 1):
            if re.search(r"\b" + mname + r"(?:[a-z]*)\b", p_.get("text") or ""):
                month_src.setdefault(mi, []).append(p_["id"])
    labels = figure_labels(paras)
    term_lock = plan.get("term_lock") or []
    term_pairs = [(t.get("source", ""), t.get("target", "")) for t in term_lock if isinstance(t, dict)]
    derived = []
    for d in plan.get("derived_numbers") or []:
        for v, _, _ in numbers_in(str(d.get("value", ""))):
            derived.append(round(v, 6))
    clean_all = "\n\n".join(b["clean"] for b in blocks)
    zh = is_cjk_text(clean_all)
    cited = set()
    evidence = []
    number_records = []
    baseline_seen = set()
    table_rows = _table_rows(paras)

    for b in blocks:
        para_ids = sorted({i for s in b["sentences"] for i in s["ids"]}, key=ids.index)
        for si, s in enumerate(b["sentences"]):
            where = f"D{b['index']}.{si+1}"
            for t in s["tags"]:
                for bad in t["bad"]:
                    add("ERROR", "unknown_source_id", f"tag id '{bad}' does not exist in the source index", where)
            cited.update(s["ids"])
            if not b["heading"] and re.search(PLACEHOLDER, s["clean"], re.I):
                add("ERROR", "placeholder", f"placeholder text left in draft: {s['clean'][:80]}", where)
            use_ids = s["ids"] or para_ids
            nums = numbers_in(FIGREF_ZH.sub(" ", FIGREF.sub(" ", IDENT.sub(" ", s["clean"]))))
            if nums and not s["ids"] and not s["special"] and not b["heading"]:
                add("WARN" if not para_ids else "INFO", "untagged_numbers",
                    f"sentence with numbers has no [[source]] tag: {s['clean'][:90]}", where)
            months = set()
            for mm in re.finditer(r"(\d{1,2})\s*(?:月份?\s*)?(?:[到至\-–—~]\s*(\d{1,2})\s*)?月", s["clean"]):
                months |= {int(g) for g in mm.groups() if g}
            for v, raw, unit in nums:
                key = round(v, 6)
                if raw in ("95", "90", "99") and unit in ("%", "％") and re.search(r"置信|可信区间|\bCI\b|confidence|credible", s["clean"], re.I):
                    continue  # the interval's confidence level, not a result
                if not unit and v == int(v) and int(v) in months and month_src.get(int(v)):
                    number_records.append({"value": raw, "draft_location": where, "draft_sentence": s["clean"][:300],
                                           "treatment": "exact (month name in source)",
                                           "source_ids": month_src[int(v)][:3]})
                    continue
                rec = {"value": raw + unit, "draft_location": where, "draft_sentence": s["clean"][:300]}
                cited_hits = [i for i in src_nums.get(key, ()) if i in use_ids]
                if cited_hits:
                    rec.update(treatment="exact", source_ids=cited_hits)
                    if unit == "%" and len(baseline_seen) < 8 and key not in baseline_seen:
                        ctx = _comparison_context(raw, [by_id[i]["text"] for i in cited_hits if i in by_id])
                        if ctx and table_rows and "." in raw and v >= 1 and not re.search(r"\b(HR|OR|RR|CI|risk|odds|hazard)\b", ctx, re.I):
                            baseline_seen.add(key)
                            rep = _reproduce_pct(v, raw, table_rows)
                            how = ("the source is CONSISTENT: these table pairs give it exactly: " + "; ".join(rep)
                                   + ". Use that pair's control group; do not report this number as a conflict") if rep else \
                                ("no table pair gives it (it may come from a figure or other work; if a table holds "
                                 "both values, recompute and record a conflict)")
                            add("WARN", "baseline_check", f"{raw}%: {how}. Source: \"{ctx[:150]}\". "
                                "The draft must name that same baseline.", where)
                elif key in src_nums:
                    rec.update(treatment="exact_but_miscited", source_ids=sorted(src_nums[key])[:5])
                    if use_ids and (unit or v > 10 or v != int(v)):
                        add("WARN", "miscited_number", f"{raw}{unit} not in cited {use_ids[:3]} but found in {sorted(src_nums[key])[:3]}", where)
                    elif unit or v > 10 or v != int(v):
                        add("WARN", "untagged_number", f"{raw}{unit} found in {sorted(src_nums[key])[:3]}; add a tag", where)
                elif key in derived or any(s_["special"] in ("calc", "derived") for s_ in s["special"]):
                    rec.update(treatment="derived", source_ids=use_ids)
                elif b["heading"] and v < 20 and not unit:
                    continue
                else:
                    near = _close(v, list(src_nums.keys()), pct=(unit == "%" or v < 1))
                    if near is not None:
                        rec.update(treatment="rounded_or_converted", source_value=near, source_ids=sorted(src_nums[near])[:5])
                        add("WARN", "rounded_number", f"{raw}{unit} differs from source value {near:g}; keep exact or declare in derived_numbers", where)
                    else:
                        rec.update(treatment="NOT_IN_SOURCE", source_ids=[])
                        add("ERROR", "number_not_in_source", f"{raw}{unit} does not occur in the source (declare as derived with formula, or remove)", where)
                number_records.append(rec)
            # figure/table references must exist
            for m in list(FIGREF.finditer(s["clean"])) + list(FIGREF_ZH.finditer(s["clean"])):
                kind = m.group(1).lower()
                k = "table" if kind.startswith(("tab", "表")) else "eq" if kind.startswith(("eq", "公式", "式")) else "fig"
                for n in re.findall(r"[0-9]+", m.group(2)):
                    if labels and (k, n) not in labels:
                        add("ERROR", "unknown_figure_ref", f"{m.group(0)} does not exist in the source", where)
            # claim strength checks against the best supporting source sentence
            if s["ids"] and not b["heading"]:
                best, score = best_source_sentence(s["clean"], [by_id[i] for i in s["ids"] if i in by_id], term_pairs)
                ev = {"draft_location": where, "draft_sentence": s["clean"], "source_ids": s["ids"],
                      "quote": best[1][:400] if best else None, "quote_source_id": best[0] if best else None,
                      "match_score": round(score, 2), "weak_match": score < 1.5, "level": next((t["level"] for t in s["tags"] if t["level"]), None)}
                if best:
                    src_s = best[1]
                    src_hedged = re.search(r"\b(up to|may|might|could|suggest\w*(?!\s+by)|approximately|about|theoretical\w*|estimated|potential\w*|preliminary)\b", src_s, re.I)
                    d_hedged = re.search(HEDGE_ZH, s["clean"]) or re.search(HEDGE_EN, s["clean"], re.I) or re.search(r"最高|最多|可达|高达|理论|估算|潜在", s["clean"])
                    if src_hedged and not d_hedged and score >= 3 and "|" not in src_s:
                        add("WARN", "qualifier_dropped", f"source says '{src_hedged.group(0)}' (\"{src_s[:120]}\") but draft sentence has no qualifier", where)
                    d_causal = re.search(CAUSAL_ZH, s["clean"]) or re.search(CAUSAL_EN, s["clean"], re.I)
                    cited_txt = " ".join(by_id[i]["text"] for i in s["ids"] if i in by_id)
                    if d_causal and not re.search(CAUSAL_EN + r"|\bso\b(?! that)|\bsince\b|\bas a result\b", cited_txt, re.I) \
                            and not re.search(CAUSAL_ZH, cited_txt):
                        ev["causal_note"] = "draft uses causal wording; source sentence does not"
                        add("WARN", "causal_upgrade", f"causal wording '{d_causal.group(0)}' not in source sentence \"{src_s[:100]}\"", where)
                evidence.append(ev)
            # overclaim lexicon
            src_text = " ".join(by_id[i]["text"] for i in use_ids if i in by_id)
            for w in OVERCLAIM_ZH:
                if w in s["clean"]:
                    root = OVERCLAIM_SRC_ROOT.get(w)
                    if not root or not re.search(root, src_text, re.I):
                        add("WARN", "possible_overclaim", f"'{w}' is stronger than the cited source supports? \"{s['clean'][:80]}\"", where)
            for pat in OVERCLAIM_EN:
                m = re.search(pat, s["clean"], re.I)
                if m and not re.search(pat, src_text, re.I):
                    add("WARN", "possible_overclaim", f"'{m.group(0)}' not used by the cited source: \"{s['clean'][:80]}\"", where)

    # term lock
    low = clean_all.lower()
    for t in term_lock:
        if not isinstance(t, dict):
            continue
        tgt = t.get("target") or ""
        for av in t.get("avoid") or []:
            if av and av.lower() in low and av.lower() not in tgt.lower():
                add("ERROR", "term_variant", f"locked term '{tgt}' has forbidden variant '{av}' in draft")
        core = re.sub(r"[（(].*?[)）]", "", tgt).strip()
        if core and core.lower() not in low:
            add("INFO", "term_unused", f"locked term '{core}' not used in draft")

    # abbreviations: first occurrence must be explained for non-expert audiences
    aud = " ".join(str(x) for x in [plan.get("brief", {}).get("audience", ""), (brief_guess or {}).get("audience_candidates", "")])
    lay = bool(re.search(r"public|公众|大众|lay|policy|决策|学生|student|investor|投资|非专业|管理", aud, re.I))
    seen = set()
    glossed = " ".join((t.get("target", "") + " " + t.get("first_use_gloss", "")) for t in term_lock if isinstance(t, dict))
    for m in re.finditer(r"(?<![A-Za-z0-9])([A-Z][A-Za-z0-9\-]*[A-Z0-9])(?![A-Za-z0-9])", clean_all):
        a = m.group(1)
        if a in seen or sum(c.isupper() for c in a) < 2 or a in {"3D", "2D", "DNA", "RNA", "AI"}:
            continue
        seen.add(a)
        ctx = clean_all[max(0, m.start() - 40): m.end() + 40]
        explained = re.search(r"[（(][^）)]{0,60}\b" + re.escape(a) + r"\b", clean_all[:m.end() + 5]) or \
            re.search(r"[（(]\s*" + re.escape(a) + r"|" + re.escape(a) + r"\s*[（(]", ctx) or \
            re.search(re.escape(a) + r"\s*(（|\(|，即|, i\.e\.|是指|指的是|即)", ctx)
        if not explained:
            add("WARN" if lay else "INFO", "abbr_unexplained", f"abbreviation '{a}' first used without expansion/explanation")

    # length window
    length = count_length(clean_all)
    lim = (plan.get("brief") or {}).get("length") or (brief_guess or {}).get("length")
    if isinstance(lim, dict) and (lim.get("max") or lim.get("min")):
        unit = lim.get("unit") or ("han_chars" if zh else "latin_words")
        n = length.get(unit, length["nonspace_chars"])
        if lim.get("max") and n > lim["max"]:
            add("ERROR" if n > lim["max"] * 1.02 else "WARN", "too_long",
                f"{n} {unit} > max {lim['max']}: cut about {n - lim['max'] + 20} ({_section_counts(blocks, unit)})")
        if lim.get("min") and n < lim["min"]:
            add("ERROR" if n < lim["min"] * 0.95 else "WARN", "too_short",
                f"{n} {unit} < min {lim['min']}: add about {lim['min'] - n + 20} ({_section_counts(blocks, unit)})")
    else:
        add("INFO", "no_length_limit", "no length limit found in plan.brief.length; record the assumption in change_log")

    # required sections (organizer block or plan.brief.required_sections)
    # organizer sections (from init) cannot be edited away in plan.json; plan may only add more
    req = list((brief_guess or {}).get("required_sections") or [])
    for t in (plan.get("brief") or {}).get("required_sections") or []:
        if t not in req:
            req.append(t)
    heads = [b["clean"].lstrip("# ").strip() for b in blocks if b["heading"]]
    for t in req:
        core = re.sub(r"[（(].*?[)）]", "", str(t)).strip()
        if core and not any(core in h for h in heads):
            add("ERROR", "section_missing", f"required section '{t}' has no matching heading")

    # internal identifiers (paper/paragraph ids of the case files) never belong in the reader-facing text
    prefixes = {i.rsplit("-P", 1)[0] for i in ids if "-P" in i}
    for pre in sorted(prefixes)[:5]:
        m_id = re.search(re.escape(pre) + r"(?:-[A-Z0-9]+)?", TAG.sub("", clean_all))
        if pre and len(pre) >= 3 and m_id:
            add("ERROR", "internal_id_in_text", f"'{m_id.group(0)}' is a file/paragraph id, not something the reader knows: "
                "name the source by its title (or say 'the paper') instead")
            break

    # boundaries / limitations kept
    if not (re.search(LIMIT_MARK_ZH, clean_all) or re.search(LIMIT_MARK_EN, clean_all, re.I)):
        add("ERROR", "no_limitation", "draft states no limitation/boundary/test condition; add the source's qualifiers")

    # must-keep coverage and accounting of source paragraphs
    suffix_map = make_suffix_map(ids)
    def ids_of(entry):
        out = []
        raw = entry.get("source_ids") or entry.get("source_id") or []
        for tok in ([raw] if isinstance(raw, str) else raw):
            out.extend(resolve_id(str(tok), ids, suffix_map))
        return out
    for k in plan.get("keep") or []:
        if isinstance(k, dict):
            for i in ids_of(k):
                if i not in cited:
                    add("WARN", "must_keep_missing", f"plan.keep {i} ({k.get('what', '')[:60]}) is not cited in the draft")
    accounted = set(cited)
    for sect in ("compress", "drop"):
        for e in plan.get(sect) or []:
            if isinstance(e, dict):
                accounted.update(ids_of(e))
    unaccounted = [p["id"] for p in paras if p["id"] not in accounted
                   and not (p.get("kind") or "").startswith(("ref", "title"))]
    if unaccounted:
        add("WARN" if len(unaccounted) > 3 and (plan.get("drop") or plan.get("compress")) else "INFO", "unaccounted_paragraphs",
            f"{len(unaccounted)} source paragraphs neither cited nor listed in plan.compress/drop with a reason: "
            + ", ".join(unaccounted[:25]) + (" ..." if len(unaccounted) > 25 else ""))

    # false conflicts: a percentage the writer calls inconsistent although a table pair reproduces it exactly
    claims = [str(c) for c in (plan.get("conflicts") or []) + (plan.get("human_checks") or [])]
    claims += [s["clean"] for b in blocks for s in b["sentences"] if INCONS.search(s["clean"])]
    flagged = set()
    for c in claims:
        for m in re.finditer(r"(?<![\d.])(\d+\.\d+)\s*[%％]", c):
            raw = m.group(1)
            if raw in flagged or not table_rows or round(float(raw), 6) not in src_nums:
                continue
            win = c[max(0, m.start() - 40): m.end() + 40]
            if not INCONS.search(win) or re.search(r"(?<!不)一致|(?<!in)consistent", c[m.end(): m.end() + 20]):
                continue
            rep = _reproduce_pct(float(raw), raw, table_rows)
            if rep:
                flagged.add(raw)
                add("WARN", "false_conflict", f"{raw}% is called inconsistent/unverifiable, but it is reproduced exactly by "
                    f"{'; '.join(rep[:2])}. Check the baseline: if that is the source's comparison, the source is right; "
                    "remove the conflict from notes and the article and state that control group.")

    _model_mix(add, paras, clean_all)
    if lay and re.search(r"health|健康|卫健|医|患者|patient|public|公众", aud, re.I):
        for m in re.finditer(r"不必[^。，；]{0,14}(?:担心|恐慌|焦虑)|无需[^。，；]{0,14}(?:担心|恐慌)|可以放心|"
                             r"(?:建议|应当|应该)(?:大家|读者|您|你|公众)[^。]{0,6}(?:减少|控制|避免|多|少)", clean_all):
            add("WARN", "unsupported_advice", f"advice/reassurance '{m.group(0)}' goes beyond a research summary: keep it "
                "only if the material itself says so (then attribute it to the authors), else remove it")
            break

    excused = set()
    for sect in ("compress", "drop"):
        for e in plan.get(sect) or []:
            if isinstance(e, dict):
                excused.update(ids_of(e))
    # coverage/gloss checks (_content_checks) are not run: they push density

    stats = {
        "blocks": len(blocks), "sentences": sum(len(b["sentences"]) for b in blocks),
        "tagged_sentences": sum(1 for b in blocks for s in b["sentences"] if s["ids"]),
        "numbers_checked": len(number_records),
        "numbers_exact": sum(1 for r in number_records if r["treatment"] == "exact"),
        "cited_paragraphs": len(cited), "source_paragraphs": len(paras),
        "length": length, "language": "zh" if zh else "en",
        "errors": sum(1 for i in issues if i["severity"] == "ERROR"),
        "warnings": sum(1 for i in issues if i["severity"] == "WARN"),
    }
    return {"issues": issues, "blocks": blocks, "evidence": evidence, "numbers": number_records,
            "cited": sorted(cited, key=ids.index), "unaccounted": unaccounted, "stats": stats}


# ---------------------------------------------------------------- content checks (v2.2)
KEY_SECTION = re.compile(r"abstract|summary|conclusion|摘要|结论|总结|概要", re.I)
COMPARATOR = re.compile(r"比|相比|相较|较|对照|参照|基准|基线|对比|高出|低于|高于|多出|少于|[从由][^。；]{0,40}(?:到|升至|降至|提高到|增至)|对\s*\d|"
                        r"vs\.?|versus|than|compared|relative to|reference|baseline|control", re.I)
CHANGE = re.compile(r"(?:提高|提升|增加|增强|降低|减少|下降|上升|增幅|降幅|higher|lower|increase|decrease|improv|reduc)"
                    r"[^。，；,;]{0,12}\d|\d[^。，；,;]{0,8}(?:%|％|倍)[^。，；,;]{0,8}(?:提高|提升|增加|增强|降低|减少|下降|上升)|"
                    r"\b(?:HR|OR|RR)\b|风险比|\d\s*倍|fold", re.I)
STAT_TERMS = [r"MPa", r"GPa", r"kPa", r"psi", r"N·m", r"N\s*m\b", r"kN", r"[Pp]\s*[<>=＜＞]\s*0?\.\d",
              r"[Pp]\s*值", r"95%\s*CI", r"\bCI\b", r"置信区间", r"风险比", r"\bHR\b", r"\bOR\b", r"比值比", r"\bRR\b",
              r"Cox", r"标准差", r"\bSD\b", r"统计学(?:上)?显著", r"交互作用|交互显著", r"中位数", r"弹性模量|模量",
              r"四分位", r"敏感性分析", r"亚组分析", r"趋势检验", r"非线性检验",
              r"(?:残余|残留)混杂|混杂因素", r"统计(?:功效|效能)", r"剂量[-—–]?反应"]
GLOSS_AFTER = re.compile(r"^.{0,6}?(?:[（(]|即|指|是指|意思是|也就是|相当于|表示|代表|——|：|，也就是)")
GLOSS_BEFORE = re.compile(r"(?:叫做?|称为|即|也就是|用来衡量|衡量|单位)[^。]{0,12}$")


def _is_trivial(v, raw, unit):
    if 1900 <= v <= 2100 and "." not in raw and not unit:
        return True
    return v <= 10 and "." not in raw and unit not in ("%", "％")


RANGE = re.compile(r"(?<![\d.])(\d+\.\d+)\s*(?:–|—|-|~|～|至|到|to)\s*(\d+\.\d+)(?![\d.])")
INCONS = re.compile(r"不一致|对不上|无法[^。；]{0,10}(?:复算|复现|核对|算出)|矛盾|不符|inconsistent|does not match|"
                    r"cannot be reproduced|conflict", re.I)
METHOD_SECTION = re.compile(r"method|material|statistic|design|participant|方法|材料与|统计", re.I)
STRONG_EFFECT = re.compile(r"\b(?:HR|OR|RR|aHR|aOR)\s*[=:：]|95\s*%\s*CI|[Pp]\s*[<=>]\s*0?\.\d", re.I)
RESULT_SECTION = re.compile(r"result|finding|结果|发现", re.I)
EFFECT_MARK = re.compile(r"\b(?:HR|OR|RR|CI)\b|95%|置信|风险比|\d\s*(?:%|％)|increase|decrease|improv|reduc|higher|lower|"
                         r"提高|降低|增加|减少", re.I)


def _content_checks(add, blocks, paras, clean_all, lay, zh, excused=frozenset()):
    """Pre-finalize content checks: key-result coverage, comparators on effect numbers, plain-language glosses."""
    draft_vals = []
    for v, raw, unit in numbers_in(clean_all):
        dec = len(raw.split(".")[1]) if "." in raw else 0
        draft_vals.append((v, 0.5 * 10 ** (-dec) + 1e-9 if dec else max(0.5, 0.006 * abs(v))))

    draft_ranges = {(float(a), float(b)) for a, b in RANGE.findall(clean_all)}

    def present(v):
        # a draft number counts when it is this value rounded to the draft's precision (or x100 / /100)
        return any(abs(v * k - d) <= tol * (1 if k == 1 else 1) for d, tol in draft_vals for k in (1, 100, 0.01))
    key = [p for p in paras if KEY_SECTION.search(str(p.get("section") or "")) and not str(p.get("kind") or "").startswith("ref")]
    if not key:
        key = [p for p in paras if not str(p.get("kind") or "").startswith(("title", "ref"))
               and numbers_in(p.get("text", ""))][:2]
    key_ids = {p["id"] for p in key}
    key += [p for p in paras if p["id"] not in key_ids
            and not str(p.get("kind") or "").startswith(("ref", "table", "fig", "caption"))
            and not re.match(r"\s*(?:Fig(?:ure)?\.?|图|Table|表)\s*\d", p.get("text", ""))
            and not METHOD_SECTION.search(str(p.get("section") or ""))
            and ((RESULT_SECTION.search(str(p.get("section") or "")) and EFFECT_MARK.search(p.get("text", "")))
                 or STRONG_EFFECT.search(p.get("text", "")))]
    missing = []
    for p in key:
        if p["id"] in excused:
            continue
        t = p.get("text", "")
        nums = [(v, raw, unit) for v, raw, unit in numbers_in(t) if not _is_trivial(v, raw, unit)]
        gone = [(raw, unit) for v, raw, unit in nums if not present(v)]
        # intervals (CIs, ranges) count as one item and must appear as a pair: a lone matching endpoint is not enough
        for a, b in RANGE.findall(t):
            if (float(a), float(b)) not in draft_ranges and not any(
                    abs(float(a) - x) < 0.006 and abs(float(b) - y) < 0.006 for x, y in draft_ranges):
                nums.append((float(a), f"{a}-{b}", ""))
                gone.append((f"{a}-{b}", ""))
        if nums and len(gone) == len(nums):
            missing.append(f"{p['id']} (none of its {len(nums)} numbers used: {t[:90]}...)")
        elif gone and (p["id"] in key_ids or (len(gone) >= 3 and len(gone) * 2 >= len(nums))
                       or sum(1 for r, _ in gone if "-" in r) >= 2):
            rg = [r for r, _ in gone if "-" in r]
            missing.append(f"{p['id']}: {', '.join((rg + [r + u for r, u in gone if '-' not in r])[:5])}")
    if missing:
        add("WARN", "key_result_missing",
            f"{len(missing)} abstract/conclusion/result paragraphs have results absent from the draft. Report each "
            "result the reader needs with its number and comparison, or list the paragraph in notes.json "
            "`compress`/`drop` with a reason (that clears this warning): " + " | ".join(missing[:8]))
    for b in blocks:
        if b["heading"]:
            continue
        for si, s in enumerate(b["sentences"]):
            c = s["clean"]
            if numbers_in(c) and CHANGE.search(c) and not COMPARATOR.search(c):
                add("WARN", "no_comparator", f"effect number without its comparison group/baseline in the same "
                    f"sentence: \"{c[:90]}\"", f"D{b['index']}.{si + 1}")
    if not lay:
        return
    seen = set()
    for pat in STAT_TERMS:
        m = re.search(pat, clean_all)
        if not m or pat in seen:
            continue
        seen.add(pat)
        after = clean_all[m.end(): m.end() + 24]
        before = clean_all[max(0, m.start() - 24): m.start()]
        if GLOSS_AFTER.search(after) or GLOSS_BEFORE.search(before) or re.search(r"[（(][^）)]{0,30}$", before):
            continue
        add("WARN", "unglossed_term", f"'{m.group(0)}' is used for a lay reader without a plain-language gloss at "
            f"first use (add a short explanation in brackets or a clause): ...{before[-20:]}{m.group(0)}{after[:20]}...")


def _model_mix(add, paras, clean_all):
    """Intervals quoted from one table block must come from one model/column."""
    dr = {(float(a), float(b)) for a, b in RANGE.findall(clean_all)}
    if not dr:
        return
    for p in paras:
        lines = [l for l in p.get("text", "").splitlines() if l.count("|") >= 2]
        if len(lines) < 3:
            continue
        header = [c.strip() for c in lines[0].split("|")]
        block, blocks = [], []
        for l in lines[1:]:
            cells = [c.strip() for c in l.split("|")]
            if not any(RANGE.search(c) for c in cells[1:]):
                if block:
                    blocks.append(block)
                block = []
                continue
            block.append(cells)
        if block:
            blocks.append(block)
        for blk in blocks:
            used = []
            for cells in blk:
                for ci, c in enumerate(cells[1:], 1):
                    for a, b in RANGE.findall(c):
                        if (float(a), float(b)) in dr:
                            used.append((cells[0], ci, f"{a}-{b}"))
            if len(used) < 2:
                continue
            by_row = {}
            for row, ci, r in used:
                by_row.setdefault(row, set()).add(ci)
            common = set.intersection(*by_row.values())
            if not common:
                names = {ci: (header[ci] if ci < len(header) and header[ci] else f"column {ci}") for _, ci, _ in used}
                detail = "; ".join(f"{row[:20]} -> {', '.join(names[c] for c in sorted(cs))}" for row, cs in by_row.items())
                add("WARN", "model_mix", f"intervals from {p['id']} come from different columns/models: {detail}. "
                    "Quote one column (normally the fully adjusted model) for every row of this block, and name it once.")
