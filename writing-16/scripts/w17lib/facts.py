"""Brief parsing (audience/genre/length) and the source fact ledger (numbers, abbreviations, hedges, figure refs)."""
import re

from .textutil import NUM, numbers_in, split_sentences, to_float

# ---------------------------------------------------------------- brief

GENRES = [
    ("public_article", r"科普|大众|公众|popular|general public|lay|新闻稿|press release|公众号|media|layperson"),
    ("project_application", r"申报|申请书|项目材料|立项|基金|grant|proposal|funding"),
    ("policy_brief", r"政策|决策|policy|brief|管理者|决策者|政府"),
    ("tech_report", r"技术报告|technical report|工程师|engineer|产业|industry|企业|转化|white paper|白皮书"),
    ("plain_summary", r"plain language|通俗摘要|简明摘要|lay summary|摘要|abstract|summary"),
    ("presentation", r"演讲|汇报|slides?|PPT|讲稿|talk|pitch|路演"),
    ("bilingual", r"双语|bilingual|中英|英文版|translation|翻译"),
]

AUDIENCES = [
    ("general_public", r"公众|大众|中学生|高中生|普通读者|非专业|general public|lay|non-?expert|students?"),
    ("policy_maker", r"决策者|管理者|政府|官员|policy ?makers?|officials?"),
    ("industry", r"企业|工程师|产业|投资|industry|engineers?|investors?|manufactur"),
    ("reviewer", r"评审|专家|审稿|reviewers?|panel|funding agency|基金委"),
    ("peer_other_field", r"跨学科|其他领域|interdisciplinary|other fields?"),
]


def parse_length(text):
    """Find a length window in the instruction. Returns dict or None."""
    t = text or ""
    unit_pat = r"(汉字|中文字|字|词|个词|words?|characters?|chars?)"
    m = re.search(r"(\d{2,5})\s*(?:[-–—~～至到]|to)\s*(\d{2,5})\s*" + unit_pat, t)
    if m:
        return {"min": int(m.group(1)), "max": int(m.group(2)), "unit": _unit(m.group(3)), "raw": m.group(0)}
    m = re.search(r"(?:不超过|不多于|少于|以内|至多|最多|上限|no more than|at most|under|within|≤|<=)\s*(\d{2,5})\s*" + unit_pat, t)
    if m:
        return {"min": None, "max": int(m.group(1)), "unit": _unit(m.group(2)), "raw": m.group(0)}
    m = re.search(r"(\d{2,5})\s*" + unit_pat + r"\s*(?:以内|以下|之内|左右)?", t)
    if m:
        n = int(m.group(1))
        near = "左右" in m.group(0) or "约" in t[max(0, m.start() - 2):m.start()]
        if "以内" in m.group(0) or "以下" in m.group(0) or "之内" in m.group(0):
            return {"min": None, "max": n, "unit": _unit(m.group(2)), "raw": m.group(0)}
        if near:
            return {"min": int(n * 0.85), "max": int(n * 1.15), "unit": _unit(m.group(2)), "raw": m.group(0)}
        return {"min": int(n * 0.8), "max": int(n * 1.2), "unit": _unit(m.group(2)), "raw": m.group(0),
                "note": "single target number; +-20% window assumed"}
    return None


def _unit(u):
    return "latin_words" if re.match(r"词|个词|words?", u) else "han_chars" if re.match(r"汉字|中文字|字", u) else "nonspace_chars"


def guess_brief(case, organizer_text=""):
    instr = " ".join(str(case.get(k, "")) for k in ("task_instruction", "topic_title", "instruction", "task", "requirements"))
    full = instr + " " + organizer_text
    genre = [g for g, pat in GENRES if re.search(pat, full, re.I)]
    aud = [a for a, pat in AUDIENCES if re.search(pat, full, re.I)]
    lang = "zh" if re.search(r"中文|汉字|字数|简体", full) or (re.search(r"[一-鿿]", instr) and not re.search(r"英文|English", full)) else "en"
    if re.search(r"英文稿|in English|English version|写成英文|英文写作", full):
        lang = "en"
    flags = []
    if re.search(r"未发表|保密|涉密|内部|confidential|unpublished|embargo", full, re.I):
        flags.append("confidential_or_unpublished")
    if re.search(r"不能联网|不得联网|仅依据|only.*(supplied|provided)|no web|offline", full, re.I):
        flags.append("no_web")
    sections = []
    for k, v in case.items():
        if k.startswith("organizer") and isinstance(v, dict):
            for sec in v.get("sections") or v.get("required_sections") or []:
                t = sec.get("title") if isinstance(sec, dict) else str(sec)
                if t:
                    sections.append(t)
    return {
        "required_sections": sections,
        "genre_candidates": genre or ["unspecified"],
        "audience_candidates": aud or ["unspecified"],
        "language_guess": lang,
        "length": parse_length(full),
        "flags": flags,
        "instruction_excerpt": instr[:1200],
    }


# ---------------------------------------------------------------- ledger

HEDGE_EN = r"\b(may|might|could|possibly|potential(ly)?|suggest(s|ed)?|indicat(e|es|ed)|likely|unlikely|preliminary|appears?|seems?|limitation|limited|however|only|not|further (work|study|research)|future|assum(e|ed|ing|ption)|approximately|about|up to|estimated|theoretical(ly)?|in (this|our) (study|test)|under)\b"
HEDGE_ZH = r"可能|或许|也许|初步|提示|表明|推测|估计|约|大约|至多|最高|最多|仅|只|但|不过|然而|局限|限制|尚未|尚需|仍需|有待|前提|条件下|理论上|假设|不能|并非|未"
CAUSAL_EN = r"\b(cause[sd]?|caus(ing|al)|lead(s)? to|led to|result(s|ed)? in|due to|because|therefore|thus|drive[sn]?|determine[sd]?)\b"
CAUSAL_ZH = r"导致|引起|造成|使得|决定了|因此|所以|由于|归因于|从而"
LIMIT_EN = r"\b(limitation|limited|drawback|disadvantage|however|cannot|can not|not (yet|able|suitable)|further (work|study|research)|future work|caveat|requires?|necessity|only)\b"

ABBR = re.compile(r"\b([A-Z][A-Za-z0-9\-]*[A-Z0-9])\b")
ABBR_DEF_1 = re.compile(r"([A-Za-z][A-Za-z\- ]{3,80}?)\s*\(([A-Z][A-Za-z0-9\-]{1,9})\)")  # long form (ABBR)
ABBR_DEF_2 = re.compile(r"\b([A-Z][A-Za-z0-9\-]{1,9})\s*\(([a-z][A-Za-z\- ]{3,80})\)")  # ABBR (long form)
COMMON_ABBR = {"3D", "2D", "DNA", "RNA", "PDF", "USA", "UK", "EU", "AI", "PH", "ID", "OK", "TV", "CO2", "II", "III", "IV"}

FIGREF = re.compile(r"\b(Fig(?:ure)?s?\.?|Tables?|Eqs?\.?|Equation|S\d? ?Fig|Supplementary (?:Fig(?:ure)?|Table))\s*([0-9]+[A-Za-z]?(?:\s*(?:,|and|&|–|-)\s*[0-9]+[A-Za-z]?)*)", re.I)
FIGREF_ZH = re.compile(r"(图|表|公式|式)\s*([0-9]+[A-Za-z]?)")


_UNITS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen "
                                       "fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_TENS = {w: 10 * i for i, w in enumerate("_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()) if i > 1}
_FRACS = {"half": 0.5, "a half": 0.5, "one half": 0.5, "a third": 1 / 3, "one third": 1 / 3, "two thirds": 2 / 3,
          "a quarter": 0.25, "one quarter": 0.25, "three quarters": 0.75}
_WORDNUM = re.compile(r"\b(?:(" + "|".join(_TENS) + r")(?:[- ](" + "|".join(k for k in _UNITS if _UNITS[k] < 10) + r"))?"
                      r"|(" + "|".join(sorted(_UNITS, key=len, reverse=True)) + r"))(?:\s+(hundred|thousand))?\b", re.I)


def word_numbers(text):
    """Values written as English words in the source ('Forty-one plots', 'nine weeks', 'two thirds'),
    so that a draft writing them as digits (41, 9, 67%) is traced to the right paragraph."""
    out = []
    for m in _WORDNUM.finditer(text or ""):
        tens, unit, single, mult = m.group(1), m.group(2), m.group(3), m.group(4)
        if tens:
            v = _TENS[tens.lower()] + (_UNITS[unit.lower()] if unit else 0)
        else:
            v = _UNITS[single.lower()]
        if mult:
            v *= 100 if mult.lower() == "hundred" else 1000
        if v >= 2 or mult:
            out.append(float(v))
    low = (text or "").lower()
    for k, v in _FRACS.items():
        if re.search(r"\b" + k + r"\b", low):
            out += [v, v * 100]
    return out


def source_number_set(paras):
    vals = {}
    for p in paras:
        for v in word_numbers(p["text"]):
            vals.setdefault(round(v, 6), set()).add(p["id"])
        for v, raw, unit in numbers_in(p["text"]):
            vals.setdefault(round(v, 6), set()).add(p["id"])
        # loose pass: digits glued to letters (x150mm, AB-1234)
        for raw in re.findall(r"\d+(?:\.\d+)?", p["text"]):
            v = to_float(raw)
            if v is not None:
                vals.setdefault(round(v, 6), set()).add(p["id"])
    return vals


def figure_labels(paras):
    labels = set()
    for p in paras:
        for m in FIGREF.finditer(p["text"]):
            kind = m.group(1).lower()
            k = "table" if kind.startswith("tab") else "eq" if kind.startswith("eq") else "fig"
            for n in re.findall(r"[0-9]+", m.group(2)):
                labels.add((k, n))
    return labels


def _trim_long(long, ab):
    """Keep the trailing words whose initials spell the abbreviation (e.g. 'a Zinc Rich Coating' -> ZRC)."""
    words = re.split(r"[\s\-]+", long.strip())
    letters = re.sub(r"[^A-Za-z]", "", ab).lower()
    for k in range(min(len(words), len(letters) + 2), 0, -1):
        tail = words[-k:]
        initials = "".join(w[0].lower() for w in tail if w)
        if initials == letters or (initials.startswith(letters[0]) and k == len(letters)):
            return " ".join(tail)
    return " ".join(words[-max(1, len(letters)):])


def abbreviations(paras):
    defs = {}
    for p in paras:
        for m in ABBR_DEF_1.finditer(p["text"]):
            long, ab = m.group(1).strip(), m.group(2)
            long = _trim_long(long, ab)
            defs.setdefault(ab, {"abbr": ab, "long": long, "source_id": p["id"]})
        for m in ABBR_DEF_2.finditer(p["text"]):
            defs.setdefault(m.group(1), {"abbr": m.group(1), "long": m.group(2).strip(), "source_id": p["id"]})
    counts = {}
    for p in paras:
        if p.get("kind", "").startswith("ref"):
            continue
        for m in ABBR.finditer(p["text"]):
            a = m.group(1)
            if sum(c.isupper() for c in a) >= 2 and a not in COMMON_ABBR and not re.fullmatch(r"[A-Z]\d+|\d+[A-Z]", a):
                counts[a] = counts.get(a, 0) + 1
    out = []
    for a, c in sorted(counts.items(), key=lambda x: -x[1]):
        d = defs.get(a, {"abbr": a, "long": None, "source_id": None})
        d["count"] = c
        out.append(d)
    return out[:60]


PRIORITY_SECTIONS = r"abstract|摘要|summary|conclusion|结论|discussion|讨论|result|结果|highlights?"


def ledger(paras, max_atoms=400):
    """Fact atoms: one per sentence carrying numbers, plus hedge/limitation sentences. Priority 1 = key evidence."""
    atoms = []
    for p in paras:
        kind = (p.get("kind") or "").lower()
        if kind.startswith("ref") or re.search(r"reference|acknowledg|funding|author contrib|competing", p.get("section") or "", re.I):
            continue
        sec = (p.get("section") or "") + " " + kind
        pri_sec = bool(re.search(PRIORITY_SECTIONS, sec, re.I)) or kind in ("table", "figure_caption", "title")
        for s in split_sentences(p["text"]) if kind != "table" else [p["text"]]:
            nums = [(raw + (unit or "")).strip() for v, raw, unit in numbers_in(s)]
            hedged = bool(re.search(HEDGE_EN, s, re.I) or re.search(HEDGE_ZH, s))
            limit = bool(re.search(LIMIT_EN, s, re.I) or re.search(r"局限|不足|有待|尚需|仍需|限制", s))
            figs = [f"{m.group(1)} {m.group(2)}" for m in FIGREF.finditer(s)] + [m.group(0) for m in FIGREF_ZH.finditer(s)]
            if not nums and not limit:
                continue
            pct = any("%" in n or "％" in n for n in nums)
            priority = 1 if (pri_sec and (nums or limit)) or pct or (limit and re.search(r"limitation|局限", s, re.I)) else 2
            atoms.append({
                "fact_id": f"F{len(atoms)+1:03d}",
                "source_id": p["id"],
                "section": p.get("section") or "",
                "kind": "limitation" if (limit and not nums) else "table" if kind == "table" else "number",
                "numbers": nums[:12],
                "hedged": hedged,
                "figure_refs": figs,
                "priority": priority,
                "sentence": s[:600],
            })
    atoms.sort(key=lambda a: (a["priority"], int(a["fact_id"][1:])))
    return atoms[:max_atoms]


def abstract_vs_body(paras):
    """Numbers stated in the abstract/summary that never appear elsewhere: candidate inconsistencies to check."""
    abs_ids = {p["id"] for p in paras if re.search(r"abstract|摘要|summary", (p.get("section") or "") + " " + (p.get("kind") or ""), re.I)}
    if not abs_ids:
        return []
    body_vals = set()
    for p in paras:
        if p["id"] not in abs_ids and not (p.get("kind") or "").startswith("ref"):
            for v, raw, unit in numbers_in(p["text"]):
                body_vals.add(round(v, 6))
            for raw in re.findall(r"\d+(?:\.\d+)?", p["text"]):
                body_vals.add(round(float(raw), 6))
    out = []
    for p in paras:
        if p["id"] in abs_ids:
            for v, raw, unit in numbers_in(p["text"]):
                if not unit and v == int(v) and 1900 <= v <= 2100:
                    continue  # a year (study period), not a result
                if round(v, 6) not in body_vals:
                    out.append({"source_id": p["id"], "value": raw + unit,
                                "note": "stated in abstract/summary but not found in body/tables; check before reuse"})
    return out
