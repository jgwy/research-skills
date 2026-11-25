#!/usr/bin/env python3
"""btcore: segmentation, invariant extraction and per-segment checks for bilingual academic text.

Stdlib only (Python >= 3.8). Used by bt.py; importable on its own for reuse:
    from btcore import split_sentences, extract_invariants, check_pair
Languages: 'en' and 'zh'. Every check is deterministic and explainable; nothing here calls a model.
"""
import re
import unicodedata
from decimal import Decimal, InvalidOperation

CJK_RE = re.compile(r"[㐀-䶿一-鿿豈-﫿]")
LATIN_WORD_RE = re.compile(r"[A-Za-z][A-Za-z\-']*")


# ---------------------------------------------------------------- language

def detect_lang(text):
    """'zh' if CJK characters dominate letters, 'en' if Latin dominates, else 'mixed'/'unknown'."""
    cjk = len(CJK_RE.findall(text))
    latin = sum(len(w) for w in LATIN_WORD_RE.findall(text))
    if cjk == 0 and latin == 0:
        return "unknown"
    # one CJK char carries roughly as much as 2.5 Latin letters
    zh_w, en_w = cjk * 2.5, latin
    if zh_w > 2 * en_w:
        return "zh"
    if en_w > 2 * zh_w:
        return "en"
    return "mixed"


def norm(text):
    """NFKC + unify minus/dash variants used inside numbers; keeps CJK punctuation meaning."""
    t = unicodedata.normalize("NFKC", text)
    return t.replace("−", "-").replace("‒", "-")


# ---------------------------------------------------------------- sentences

EN_ABBR = {
    "et al", "al", "e.g", "eg", "i.e", "ie", "fig", "figs", "eq", "eqs", "ref", "refs", "vs", "approx", "ca", "no",
    "nos", "dr", "prof", "mr", "ms", "st", "cf", "resp", "suppl", "tab", "sect", "sec", "ch", "vol", "pp", "p",
    "inc", "ltd", "co", "jr", "etc", "u.s", "u.k", "e.u", "min", "max", "avg", "std", "var", "spp", "sp", "var",
    "temp", "conc", "dept", "univ", "est", "ed", "eds", "viz", "op", "cit", "ibid", "mol", "wt", "aq", "exp",
}
_EN_BOUNDARY = re.compile(r"([.!?])([\"'”’)\]]*)(\s+)(?=[\"'“‘(\[]?[A-Z0-9Α-Ω])")
_ZH_BOUNDARY = re.compile(r"([。！？!?])([”’」』）)]*)")


def split_sentences(text, lang):
    text = text.strip()
    if not text:
        return []
    if lang == "zh":
        out, start = [], 0
        for m in _ZH_BOUNDARY.finditer(text):
            end = m.end()
            seg = text[start:end].strip()
            if seg:
                out.append(seg)
            start = end
        rest = text[start:].strip()
        if rest:
            out.append(rest)
        return _merge_fragments(out, "zh")
    out, start = [], 0
    for m in _EN_BOUNDARY.finditer(text):
        before = text[start:m.start()]
        tok = re.search(r"([A-Za-z][A-Za-z.]*)$", before)
        word = tok.group(1).lower().rstrip(".") if tok else ""
        if m.group(1) == "." and tok:
            if word in EN_ABBR or (len(word) == 1 and word.isalpha()):
                continue  # abbreviation or initial
        # decimal inside a number never reaches here (needs whitespace after the dot)
        end = m.end(2)
        seg = text[start:end].strip()
        if seg:
            out.append(seg)
        start = m.end()
    rest = text[start:].strip()
    if rest:
        out.append(rest)
    return _merge_fragments(out, "en")


# a caption/section label that ends with a period but is not a sentence: "Fig 1.", "Table 2.", "S3 Fig.", "图1."
LABEL_RE = re.compile(r"^(?:(?:supplementary|supporting|extended\s+data)\s+)?(?:fig(?:ure)?s?|tab(?:le)?|scheme|chart|box|"
                      r"eq(?:uation)?|appendix|section|S\d+\s+(?:fig|table)|图|表)\.?\s*[S]?\d+[A-Za-z]?[.:：]?$|"
                      r"^S\d+\s+(?:Fig|Table|File|Text|Appendix)\.?$|^[A-Z]\.$|^[IVX]+\.$|^\(?[a-z0-9]\)$", re.I)


def _is_fragment(s, lang):
    """True for pieces that are not sentences on their own: labels, '(n = 3).', lone punctuation."""
    s = s.strip()
    if LABEL_RE.match(s):
        return True
    if lang == "zh":
        return len(CJK_RE.findall(s)) < 2 and len(LATIN_WORD_RE.findall(s)) < 2
    words = LATIN_WORD_RE.findall(s)
    # '(n = 3).', '[12].', 'p < 0.05.' are fragments; 'The end.' (two words, capitalised) is a sentence
    return len(words) < 2 or not re.match(r"[\"'“‘(\[]?[A-Z0-9Α-Ω]", s) and len(s) < 12


def _merge_fragments(sents, lang):
    """Glue non-sentence fragments to a neighbour: leading labels forward ('Fig 1.' + caption), others backward."""
    out, carry = [], ""
    sep = "" if lang == "zh" else " "
    for s in sents:
        if carry:
            s = carry + sep + s
            carry = ""
        if _is_fragment(s, lang):
            if out and not LABEL_RE.match(s.strip()):
                out[-1] = out[-1] + (sep if re.match(r"[A-Za-z0-9(\[]", s) else "") + s
            else:
                carry = s  # label at the start (or first piece): attach to what follows
            continue
        out.append(s)
    if carry:
        if out:
            out[-1] = out[-1] + sep + carry
        else:
            out.append(carry)
    return out


# ---------------------------------------------------------------- unit typing

HEADING_RE = re.compile(
    r"^(?:(?:\d+(?:\.\d+)*\.?|[IVX]+\.|[A-Z]\.|[一二三四五六七八九十]+[、.])\s*)?"
    r"(?:abstract|introduction|background|methods?|materials and methods|results?(?: and discussion)?|discussion|"
    r"conclusions?|references|acknowledg(?:e)?ments?|supporting information|supplementary|author contributions|"
    r"funding|data availability|competing interests|keywords?|摘要|引言|前言|方法|"
    r"结果|讨论|结论|参考文献|致谢|关键词)\b",
    re.I)
CAPTION_RE = re.compile(
    r"^(?:supplementary\s+|supporting\s+|extended\s+data\s+)?(?:fig(?:ure)?s?\.?|tab(?:le)?\.?|scheme|chart|box|"
    r"S\d+\s+(?:fig|table)|图|表)\s*[S]?\d+[A-Za-z]?\b", re.I)
CAPTION_VERB_RE = re.compile(
    r"^\S+\s*\S*?\d+[A-Za-z]?\s+(?:and\s+\S+\s+)?(shows?|presents?|illustrates?|indicates?|demonstrates?|lists?|"
    r"summari[sz]es?|compares?|gives?|depicts?|reveals?|displays?|reports?|plots?|takes|provides?|confirms?|"
    r"suggests?|contains?|describes?|is|are|was|were|also|further)\b", re.I)
REF_ENTRY_RE = re.compile(r"^\s*(?:\[\d+\]|\d+\.\s|\d+\s+[A-Z][a-z]+,?\s+[A-Z]|[A-Z][A-Za-z'\-]+,\s+(?:[A-Z]\.\s?)+)")
MATH_CHARS = set("=+−-×÷∑∫∂√∞≈≤≥±∝∈∀∃λμσθαβγδεπΩωΔ^_{}\\")


def classify_unit(text, section_hint=None, kind_hint=None):
    """Return one of heading/caption/equation/table/reference/meta/para."""
    t = text.strip()
    kh = (kind_hint or "").lower()
    sh = (section_hint or "").lower()
    if kh:
        for key, val in (("title", "heading"), ("heading", "heading"), ("caption", "caption"), ("table", "table"),
                         ("equation", "equation"), ("formula", "equation"), ("ref", "reference"),
                         ("footnote", "para"), ("figure", "caption")):
            if key in kh:
                return val
        if re.search(r"para|body|text|abstract", kh) and len(t) > 80:  # material says prose: do not retype it
            return "para"
    if re.search(r"\b(references?|bibliography)\b|参考文献", sh) and REF_ENTRY_RE.match(t):
        return "reference"
    if CAPTION_RE.match(t) and not CAPTION_VERB_RE.match(t):  # 'Fig N compares ...' is prose, not a caption
        return "caption"
    if t.startswith("$$") or t.startswith("\\begin{equation") or t.startswith("\\["):
        return "equation"
    words = LATIN_WORD_RE.findall(t)
    nonspace = [c for c in t if not c.isspace()]
    if nonspace:
        mathy = sum(1 for c in nonspace if c in MATH_CHARS) / len(nonspace)
        if mathy > 0.12 and len(words) < 8 and not CJK_RE.search(t):
            return "equation"
    if t.count("|") >= 4 or t.count("\t") >= 4:
        return "table"
    nums = re.findall(r"\d+(?:\.\d+)?", t)
    # many numbers and few Latin words looks like a flattened table, but running prose full of statistics (any
    # Chinese sentence, or several English sentences) is a paragraph
    if len(nums) >= 8 and len(words) < len(nums) * 1.2 and len(t) > 40 \
            and not re.search(r"[\u3002\uff01\uff1f]", t) and len(re.findall(r"[A-Za-z)][.!?](?:\s|$)", t)) < 2:
        return "table"
    if len(t) < 120 and not re.search(r"[.!?。！？;:]$", t) and (HEADING_RE.match(t) or len(words) <= 12):
        if not re.search(r"[,，]\s*\S+\s*[,，]", t) and not CJK_RE.search(t) or len(t) < 40:
            return "heading"
    if re.search(r"(doi:|https?://|@[\w.-]+\.\w+|©|copyright|received:|accepted:|published:)", t, re.I) and len(t) < 300:
        return "meta"
    return "para"


# ---------------------------------------------------------------- numbers

SCALE_EN = {"thousand": Decimal(10) ** 3, "million": Decimal(10) ** 6, "billion": Decimal(10) ** 9,
            "trillion": Decimal(10) ** 12}
SCALE_ZH = {"千": Decimal(10) ** 3, "万": Decimal(10) ** 4, "十万": Decimal(10) ** 5,
            "百万": Decimal(10) ** 6, "千万": Decimal(10) ** 7, "亿": Decimal(10) ** 8,
            "十亿": Decimal(10) ** 9, "百亿": Decimal(10) ** 10, "千亿": Decimal(10) ** 11,
            "万亿": Decimal(10) ** 12}
NUM_RE = re.compile(
    r"(?<![A-Za-z0-9_.])(?P<sign>[-−–](?=\d))?(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    r"(?:\s*(?P<sci>[x×✕*]\s*10\s*(?:\^|\*\*)?\s*\(?(?P<exp>[-−]?\d+)\)?|[eE](?P<eexp>[-+−]?\d+)))?"
    r"(?:\s*(?P<scale>thousand|million|billion|trillion|十万|百万|千万|十亿|"
    r"百亿|千亿|万亿|万|亿|千)(?![a-z]))?")

EN_WORD_NUM = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
               "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
               "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30,
               "forty": 40, "fifty": 50, "hundred": 100, "thousand": 1000, "once": 1, "twice": 2, "single": 1,
               "double": 2, "triple": 3, "half": 0.5, "dozen": 12, "first": 1, "second": 2, "third": 3,
               "fourth": 4, "fifth": 5}
ZH_DIGIT = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
            "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def _zh_numeral_values(text):
    """Values of simple Chinese numerals (三, 十二, 二十五, 两倍...)."""
    vals = []
    for m in re.finditer(r"[零〇一二两三四五六七八九十百]+", text):
        s = m.group(0)
        total, cur = 0, 0
        ok = True
        for ch in s:
            if ch in ZH_DIGIT:
                cur = ZH_DIGIT[ch]
            elif ch == "十":
                total += (cur or 1) * 10
                cur = 0
            elif ch == "百":
                total += (cur or 1) * 100
                cur = 0
            else:
                ok = False
        if ok:
            vals.append(Decimal(total + cur))
    vals.append(Decimal("0.5")) if "半" in text else None
    return vals


def extract_numbers(text):
    """List of dicts {raw, value(Decimal, scale applied), digits(str as written, normalized), neg}."""
    t = norm(text)
    out = []
    for m in NUM_RE.finditer(t):
        if re.match(r"[234]-?D(?![A-Za-z])", t[m.start():m.start() + 4]) and not m.group("scale"):
            continue  # '3D imaging' is a name, not a quantity (三维 is a valid rendering)
        raw = m.group(0).strip()
        num = m.group("num").replace(",", "")
        try:
            val = Decimal(num)
        except InvalidOperation:
            continue
        exp = m.group("exp") or m.group("eexp")
        if exp:
            val = val * (Decimal(10) ** int(exp.replace("−", "-")))
        sc = m.group("scale")
        if sc:
            val = val * (SCALE_EN.get(sc) or SCALE_ZH.get(sc) or 1)
        neg = bool(m.group("sign")) and m.group("sign") in "-−"
        if neg:
            # a dash right after a digit/letter is a range separator, not a sign
            i = m.start()
            if i > 0 and (t[i - 1].isalnum() or t[i - 1] in ")]"):
                neg = False
        out.append({"raw": raw, "digits": num, "value": -val if neg else val, "neg": neg,
                    "sci": bool(exp), "scale": sc or ""})
    return out


def _value_keys(nums):
    keys = set()
    for n in nums:
        keys.add(n["value"].normalize())
        keys.add(abs(n["value"]).normalize())
        try:
            keys.add(Decimal(n["digits"]).normalize())
        except InvalidOperation:
            pass
    return keys


def compare_numbers(src, tgt, src_lang, tgt_lang):
    """Return issues for numbers in src missing/changed in tgt (and extra numbers in tgt)."""
    issues = []
    s_nums, t_nums = extract_numbers(src), extract_numbers(tgt)
    t_keys = _value_keys(t_nums)
    t_digits = [n["digits"] for n in t_nums]
    words = set()
    if tgt_lang == "en":
        for w in re.findall(r"[A-Za-z]+", tgt.lower()):
            if w in EN_WORD_NUM:
                words.add(Decimal(str(EN_WORD_NUM[w])).normalize())
    else:
        words.update(v.normalize() for v in _zh_numeral_values(tgt))
    used = []
    for n in s_nums:
        v = n["value"].normalize()
        if n["digits"] in t_digits:
            t_digits.remove(n["digits"])
            used.append(n["digits"])
            if n["neg"] and not any(x["neg"] and x["digits"] == n["digits"] for x in t_nums) \
                    and not re.search(r"(负|零下|minus|negative)", tgt):
                issues.append(("number_sign", "error", "sign of %s may be lost" % n["raw"]))
            continue
        if v in t_keys or abs(v) in t_keys:
            # same value, different notation (scale words, significant digits)
            same_sig = any(x["value"].normalize() == v and _sig(x["digits"]) == _sig(n["digits"]) for x in t_nums)
            if not same_sig and n["scale"] == "" and not n["sci"]:
                issues.append(("number_format", "warn", "%s re-expressed; check significant figures" % n["raw"]))
            continue
        if v in words:
            continue
        # rounding detector: a target number close but not equal
        close = [x for x in t_nums if x["value"] != 0 and v != 0 and
                 abs((x["value"] - v) / v) < Decimal("0.05")]
        if close:
            issues.append(("number_changed", "error", "%s appears as %s (rounded or altered?)" %
                           (n["raw"], close[0]["raw"])))
        else:
            issues.append(("number_missing", "error", "%s not found in target" % n["raw"]))
    s_keys = _value_keys(s_nums)
    s_words = set()
    if src_lang == "en":
        for w in re.findall(r"[A-Za-z]+", src.lower()):
            if w in EN_WORD_NUM:
                s_words.add(Decimal(str(EN_WORD_NUM[w])).normalize())
    else:
        s_words.update(v.normalize() for v in _zh_numeral_values(src))
    for x in t_nums:
        v = x["value"].normalize()
        if x["digits"] in used:
            used.remove(x["digits"])
            continue
        if v in s_keys or abs(v) in s_keys or v in s_words:
            continue
        issues.append(("number_added", "warn", "%s in target has no source counterpart" % x["raw"]))
    return issues


def _sig(digits):
    d = digits.replace(".", "").lstrip("0")
    return len(d) if d else 1


# ---------------------------------------------------------------- units

UNIT_EQUIV = {
    "%": ["%", "％", "百分之", "percent", "per cent"],
    "°C": ["°C", "℃", "摄氏度", "degrees Celsius"],
    "h": ["h", "小时", "hours", "hour", "hr"],
    "min": ["min", "分钟", "minutes", "minute"],
    "s": ["s", "秒", "seconds", "second"],
    "d": ["d", "天", "日", "days", "day"],
    "mm": ["mm", "毫米"], "cm": ["cm", "厘米"], "m": ["m", "米"], "km": ["km", "公里", "千米"],
    "nm": ["nm", "纳米"], "μm": ["μm", "µm", "um", "微米"],
    "g": ["g", "克"], "kg": ["kg", "千克", "公斤"], "mg": ["mg", "毫克"],
    "L": ["L", "升"], "mL": ["mL", "ml", "毫升"], "μL": ["μL", "µL", "uL", "微升"],
    "MPa": ["MPa", "兆帕"], "GPa": ["GPa", "吉帕"], "kPa": ["kPa", "千帕"], "Pa": ["Pa", "帕"],
    "N": ["N", "牛"], "kN": ["kN", "千牛"], "J": ["J", "焦"], "kJ": ["kJ", "千焦"],
    "W": ["W", "瓦"], "kW": ["kW", "千瓦"], "V": ["V", "伏"], "Hz": ["Hz", "赫兹"],
    "K": ["K", "开尔文"], "M": ["M", "mol/L", "mol·L"], "mM": ["mM", "mmol/L"],
    "μM": ["μM", "µM", "μmol/L", "uM"], "years": ["years", "year", "年", "岁"],
    "months": ["months", "month", "个月", "月"], "weeks": ["weeks", "week", "周"],
}
UNIT_TOKENS = sorted({u for v in UNIT_EQUIV.values() for u in v if re.match(r"^[A-Za-z°μµ%]", u)} |
                     {"eV", "meV", "keV", "MeV", "kDa", "Da", "bp", "kb", "rpm", "ppm", "ppb", "wt%", "vol%", "at%",
                      "mmol", "μmol", "mol", "ng", "μg", "pg", "mA", "μA", "A", "mV", "mW", "Ω",
                      "dB", "lx", "T", "mT", "psi", "mmHg", "cd", "GHz", "MHz", "kHz", "ms", "μs", "ns",
                      "mm/s", "mm/min", "m/s", "g/cm3", "kg/m3", "°", "x g", "× g"}, key=len, reverse=True)
_UNIT_RE = re.compile(r"(?<=\d)\s?(" + "|".join(re.escape(u) for u in UNIT_TOKENS) + r")(?![A-Za-z])")


def extract_units(text):
    return [m.group(1) for m in _UNIT_RE.finditer(norm(text))]


def compare_units(src, tgt):
    issues = []
    t = norm(tgt)
    for u in sorted(set(extract_units(src))):
        alts = [u]
        for k, v in UNIT_EQUIV.items():
            if u in v:
                alts = v
                break
        if not any(a in t for a in alts):
            issues.append(("unit_missing", "warn", "unit '%s' not found in target" % u))
    return issues


# ---------------------------------------------------------------- citations

CITE_NUM_RE = re.compile(r"\[(\s*\d+(?:\s*[-–—,;]\s*\d+)*\s*)\]")
CITE_SUP_RE = re.compile(r"[⁰¹²³⁴-⁹]+(?:[,–-][⁰¹²³⁴-⁹]+)*")
AUTHOR_YEAR_RE = re.compile(
    r"(?P<name>[A-Z][A-Za-z'À-ſ\-]+)(?:\s+et\s+al\.?|\s+(?:and|&)\s+[A-Z][A-Za-z'À-ſ\-]+)?"
    r"(?:,\s*|\s+\(|\s+)(?P<year>(?:19|20)\d{2}[a-z]?)\)?")


def expand_cite(s):
    nums = set()
    for part in re.split(r"[,;]", s):
        part = part.strip()
        m = re.match(r"(\d+)\s*[-–—]\s*(\d+)$", part)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if 0 < b - a < 200:
                nums.update(range(a, b + 1))
                continue
        if part.isdigit():
            nums.add(int(part))
    return nums


def extract_citations(text):
    t = norm(text)
    nums = set()
    for m in CITE_NUM_RE.finditer(t):
        nums |= expand_cite(m.group(1))
    ay = []
    for m in re.finditer(r"\(([^()]{3,200})\)", t):
        inner = m.group(1)
        for a in AUTHOR_YEAR_RE.finditer(inner):
            ay.append((a.group("name"), a.group("year")))
    for a in re.finditer(r"(?P<name>[A-Z][A-Za-z'\-]+)\s+(?:et\s+al\.?\s*|and\s+[A-Z][A-Za-z'\-]+\s+)\((?P<year>(?:19|20)\d{2}[a-z]?)\)", t):
        ay.append((a.group("name"), a.group("year")))
    return {"numeric": nums, "author_year": sorted(set(ay))}


def compare_citations(src, tgt):
    issues = []
    s, t = extract_citations(src), extract_citations(tgt)
    tn = norm(tgt)
    miss = s["numeric"] - t["numeric"]
    if miss:
        issues.append(("citation_missing", "error", "reference number(s) %s missing in target" %
                       ",".join(str(x) for x in sorted(miss))))
    extra = t["numeric"] - s["numeric"]
    if extra:
        issues.append(("citation_added", "error", "reference number(s) %s added in target" %
                       ",".join(str(x) for x in sorted(extra))))
    for name, year in s["author_year"]:
        if name not in tn or year not in tn:
            issues.append(("citation_author_year", "error", "citation %s %s not preserved verbatim" % (name, year)))
    return issues


# ---------------------------------------------------------------- comparators / math

CMP_RE = re.compile(r"(?<![A-Za-z])([A-Za-z]{1,3}\d?)\s*([<>≤≥=≈±])\s*(\d)")


def compare_math(src, tgt):
    issues = []
    s, t = norm(src), norm(tgt)
    for m in CMP_RE.finditer(s):
        sym = m.group(2)
        alts = {"<": ["<", "＜", "小于", "less than"], ">": [">", "＞", "大于", "greater than"],
                "≤": ["≤", "<=", "不大于", "不超过"],
                "≥": ["≥", ">=", "不小于", "至少"],
                "=": ["=", "＝"], "≈": ["≈", "~", "约"], "±": ["±", "+/-"]}.get(sym, [sym])
        if not any(a in t for a in alts):
            issues.append(("math_symbol", "error", "comparison '%s' not preserved" % m.group(0)))
    for tex in re.findall(r"\$[^$]+\$|\\\([^)]*\\\)", src):
        if tex not in tgt:
            issues.append(("math_tex", "error", "inline formula %s altered or missing" % tex[:40]))
    return issues


# ---------------------------------------------------------------- semantic boundary markers

HEDGE = {
    "en": r"\b(?:may|might|could|possibly|possible|probably|likely|unlikely|perhaps|suggests?|suggested|suggesting|"
          r"appears?|appeared|seems?|seemed|approximately|roughly|nearly|almost|putative(?:ly)?|presumably|"
          r"potential(?:ly)?|tends?\s+to|to\s+some\s+extent|partially|partly|relatively|somewhat|moderately|"
          r"preliminary|speculate|hypothesi[sz]e)\b|\babout\s+\d|\baround\s+\d|\b~\s?\d",
    "zh": r"可能|或许|也许|大概|似乎|看来|提示|推测|"
          r"约|大约|将近|左右|几乎|潜在|倾向|一定程度|"
          r"部分地|在一定程度上|相对而言|相对较|或可|有望|初步|估计|近似|可期|"
          r"假设|较为|略|不太|预计",
}
NEG = {
    "en": r"\b(?:not|no|never|neither|nor|none|without|cannot|can't|don't|doesn't|didn't|isn't|aren't|wasn't|"
          r"weren't|won't|lack(?:s|ed|ing)?|absence|absent|fail(?:s|ed)?\s+to|unable|nothing|nobody|non-?significant|"
          r"insignificant|unaffected|unchanged)\b",
    "zh": r"不|未|无|没|非|否|缺乏|缺少|难以|并非|毫无|勿",
}
# Chinese compounds containing a negation character but not negating anything
ZH_NEG_FALSE = ["不同", "不断", "无论", "不仅", "非常", "并非常",
                "无需赘述", "不少", "无线", "非线性", "不管",
                "否则", "是否", "与否", "能否", "可否", "不外乎",
                "无机", "非晶", "毫不", "不锈钢", "不过", "非得", "无与伦比", "未来", "无论如何"]
EN_NEG_FALSE = [r"\bno\.\s*\d", r"\bnot only\b", r"\bnon-(?:linear|woven|destructive|uniform|isotropic|zero)"]
CAUSAL_STRONG = {
    "en": r"\b(?:caus(?:e|es|ed|ing)|lead(?:s)?\s+to|led\s+to|result(?:s|ed)?\s+in|due\s+to|because|drive[sn]?|drove|"
          r"induc(?:e|es|ed)|determin(?:e|es|ed)|responsible\s+for|attribut(?:e|ed|able)|owing\s+to|consequently|"
          r"therefore|prove[sdn]?|demonstrat(?:e|es|ed))\b",
    "zh": r"导致|引起|造成|致使|决定|诱导|由于|归因|"
          r"因此|所以|证明|证实|使得|促使|驱动",
}
CAUSAL_WEAK = {
    "en": r"\b(?:associat(?:ed|ion|ions)|correlat(?:e|es|ed|ion|ions)|link(?:ed)?|related|relationship|consistent\s+with|"
          r"accompan(?:ied|ies)|coincid(?:e|es|ed))\b",
    "zh": r"相关|关联|联系|有关|一致|伴随|关系",
}
SIGNIF = {"en": r"\bsignifican(?:t|tly|ce)\b", "zh": r"显著"}


def _count(pattern, text, lang, kind=None):
    t = text if lang == "zh" else text.lower()
    if kind == "neg":
        if lang == "zh":
            for f in ZH_NEG_FALSE:
                t = t.replace(f, "")
        else:
            for f in EN_NEG_FALSE:
                t = re.sub(f, " ", t)
    return len(re.findall(pattern, t, flags=re.I))


def compare_boundaries(src, tgt, src_lang, tgt_lang):
    issues = []
    if src_lang not in HEDGE or tgt_lang not in HEDGE:
        return issues
    hs, ht = _count(HEDGE[src_lang], src, src_lang), _count(HEDGE[tgt_lang], tgt, tgt_lang)
    if hs > 0 and ht == 0:
        weak_only = not re.search(HEDGE[src_lang].replace(r"could|", "").replace(r"suggests?|suggested|", ""),
                                  src if src_lang == "zh" else src.lower(), re.I)
        modal_kept = tgt_lang == "zh" and re.search(r"可以|能够|能|建议|推荐|或", tgt)
        sev = "warn" if (weak_only and modal_kept) else "error"  # 'could be stored' = ability, 'suggested by' = advice
        issues.append(("hedge_dropped", sev, "source hedges (%d) have no counterpart in target" % hs))
    elif hs >= 3 and ht < hs - 2:
        issues.append(("hedge_weakened", "warn", "fewer hedges in target (%d vs %d)" % (ht, hs)))
    if hs == 0 and ht > 0 and src_lang != tgt_lang and not (src_lang == "en" and re.search(r"\bcan\b", src, re.I)):
        strong = [w for w in re.findall(HEDGE[tgt_lang], tgt, flags=re.I) if len(w) > 1]
        if strong:
            issues.append(("hedge_added", "warn", "target adds hedging (%s) absent from source" % strong[0]))
    ns, nt = _count(NEG[src_lang], src, src_lang, "neg"), _count(NEG[tgt_lang], tgt, tgt_lang, "neg")
    if ns > 0 and nt == 0:
        issues.append(("negation_dropped", "error", "source negation (%d) not found in target" % ns))
    elif ns == 0 and nt > 0 and src_lang != tgt_lang and not (
            src_lang == "en" and re.search(r"\b(?:un|in|im|non|dis|ir|il)-?[a-z]{4,}|\brather\s+than\b|\binstead\s+of\b|"
                                           r"\beliminat|\bavoid|\bprevent|\bexclud|\bfree\b|\bless\b|\bonly\b|\btoo\s+\w+\s+to\b|\bbeyond\b", src, re.I)):
        # implicit negation in English (unamended, rather than, avoids the step) is rendered with 未/非/无 in Chinese
        issues.append(("negation_added", "warn", "target contains negation absent from source; check polarity"))
    cs, ct = _count(CAUSAL_STRONG[src_lang], src, src_lang), _count(CAUSAL_STRONG[tgt_lang], tgt, tgt_lang)
    ws = _count(CAUSAL_WEAK[src_lang], src, src_lang)
    if cs == 0 and ct > 0 and ws > 0:
        issues.append(("causal_upgraded", "error", "association in source rendered with causal wording in target"))
    elif cs > 0 and ct == 0 and _count(CAUSAL_WEAK[tgt_lang], tgt, tgt_lang) > 0:
        issues.append(("causal_downgraded", "warn", "causal wording in source rendered as association"))
    ss, st = _count(SIGNIF[src_lang], src, src_lang), _count(SIGNIF[tgt_lang], tgt, tgt_lang)
    if ss > 0 and st == 0:
        issues.append(("significance_dropped", "warn", "'significant' in source has no counterpart"))
    elif ss == 0 and st > 0 and src_lang != tgt_lang:
        issues.append(("significance_added", "warn", "target claims significance not stated in source"))
    elif src_lang == "zh" and tgt_lang == "en" and ss > 0:
        issues.append(("significance_confirm", "info",
                       "显著 rendered as 'significant': confirm the source means statistical significance"))
    return issues


# ---------------------------------------------------------------- glossary

def term_pattern(term, lang):
    if lang == "zh" or CJK_RE.search(term):
        return re.compile(re.escape(term))
    words = [re.escape(w) for w in term.split()]
    body = r"[\s\-]+".join(words)
    if term.isupper() or re.search(r"[A-Z].*[A-Z]", term):
        return re.compile(r"(?<![A-Za-z0-9])" + body + r"s?(?![A-Za-z0-9])")
    return re.compile(r"(?<![A-Za-z0-9])" + body + r"(?:s|es)?(?![A-Za-z0-9])", re.I)


def compare_glossary(src, tgt, glossary, src_lang):
    """glossary: list of {source, targets:[...], keep:bool}. Longest source terms are matched first and masked."""
    issues, hits = [], []
    masked = src
    for g in sorted(glossary, key=lambda g: -len(g["source"])):
        pat = g.get("_pat") or term_pattern(g["source"], src_lang)
        g["_pat"] = pat
        if not pat.search(masked):
            continue
        masked = pat.sub(" █ ", masked)
        alts = [a for a in g["targets"] if a]
        if g.get("keep"):
            alts = alts + [g["source"]]
        ok = any(a.lower() in tgt.lower() for a in alts) if alts else True
        hits.append((g["source"], ok))
        if not ok:
            issues.append(("glossary", "error", "term '%s' must be rendered as '%s' unless the source uses the word in "
                           "another sense or inside a compound with its own term (then keep yours and waive)" %
                           (g["source"], " | ".join(alts))))
    return issues, hits


# ---------------------------------------------------------------- residue / length

def compare_residue(src, tgt, src_lang, tgt_lang, allowed=()):
    issues = []
    if tgt_lang == "zh":
        t = tgt
        for a in allowed:
            if a:
                t = t.replace(a, " ")
        t = re.sub(r"\[[^\]]*\]|\([^)]*\)|（[^）]*）", " ", t)
        runs = re.findall(r"(?:\b[a-z][a-z\-']{2,}\b[\s,]+){4,}", t)
        if runs:
            issues.append(("untranslated", "error", "English run left untranslated: '%s...'" % runs[0][:50]))
    elif tgt_lang == "en":
        cjk = CJK_RE.findall(tgt)
        if cjk:
            issues.append(("untranslated", "error", "Chinese characters remain in English target: '%s'" %
                           "".join(cjk[:12])))
    return issues


def compare_punct(tgt, tgt_lang):
    """Chinese target: half-width quotes/commas/semicolons/colons between CJK characters (should be full-width)."""
    if tgt_lang != "zh":
        return []
    bad = re.findall(r"(?<=[\u4e00-\u9fff])[,;:?!](?=[\u4e00-\u9fff])|\"", tgt)
    if bad:
        return [("punctuation", "warn", "half-width %s in Chinese text: use full-width ，；：？！ and “”" %
                 " ".join(sorted(set(bad))))]
    return []


def compare_length(src, tgt, src_lang, tgt_lang):
    if src_lang == tgt_lang:
        a, b = len(src), len(tgt)
        if a > 80 and (b < 0.6 * a or b > 1.6 * a):
            return [("length", "warn", "revised length %d vs %d chars: check for omission/addition" % (b, a))]
        return []
    if src_lang == "en" and tgt_lang == "zh":
        words = len(LATIN_WORD_RE.findall(src))
        # Latin words, numbers and symbols kept in the Chinese target count as about 1.5 characters each
        chars = len(CJK_RE.findall(tgt)) + 1.5 * len(re.findall(r"[A-Za-z]+|\d+(?:\.\d+)?|[σεθαβγδλμπΩ]", tgt))
        if words >= 10:
            r = chars / words
            if r < 0.8:
                return [("length_short", "error", "target looks short (%.2f zh chars per en word): possible omission" % r)]
            if r > 3.4:
                return [("length_long", "warn", "target looks long (%.2f zh chars per en word): possible addition" % r)]
    if src_lang == "zh" and tgt_lang == "en":
        chars = len(CJK_RE.findall(src))
        words = len(LATIN_WORD_RE.findall(tgt))
        if chars >= 15:
            r = words / chars
            if r < 0.28:
                return [("length_short", "error", "target looks short (%.2f en words per zh char): possible omission" % r)]
            if r > 1.2:
                return [("length_long", "warn", "target looks long (%.2f en words per zh char): possible addition" % r)]
    return []


MARKER_RE = re.compile(r"\[(?:SRC|SOURCE|TGT|TODO|TBD|NOTE|\?+|sic|ref|REF|citation needed|\.\.\.|…|原文|待定|待确认|注)\]"
                       r"|<<[^<>]{0,20}>>|\{\{[^{}]{0,20}\}\}", re.I)


def compare_markers(src, tgt):
    """Working markers ([SRC], [TODO], [?], <<...>>, {{...}}) that the source does not contain must not reach the
    deliverable: doubts belong on a '%% note:' line, not inside the target text."""
    bad = [m.group(0) for m in MARKER_RE.finditer(tgt) if m.group(0) not in src]
    if bad:
        return [("marker_residue", "error", "working marker %s in the target text: remove it and put the doubt on a "
                 "'%%%% note:' line" % " ".join(sorted(set(bad))))]
    return []


# ---------------------------------------------------------------- one pair

def check_pair(src, tgt, src_lang, tgt_lang, glossary=(), allowed_latin=()):
    """All checks for one aligned source/target pair. Returns (issues, glossary_hits)."""
    if not tgt.strip():
        return [("empty", "error", "no translation")], []
    issues = []
    issues += compare_numbers(src, tgt, src_lang, tgt_lang)
    issues += compare_units(src, tgt)
    issues += compare_citations(src, tgt)
    issues += compare_math(src, tgt)
    issues += compare_boundaries(src, tgt, src_lang, tgt_lang)
    gi, hits = compare_glossary(src, tgt, list(glossary), src_lang)
    issues += gi
    if src_lang != tgt_lang:
        issues += compare_residue(src, tgt, src_lang, tgt_lang, allowed_latin)
    issues += compare_length(src, tgt, src_lang, tgt_lang)
    issues += compare_markers(src, tgt)
    if src_lang != tgt_lang:
        issues += compare_punct(tgt, tgt_lang)
    return issues, hits


# ---------------------------------------------------------------- term candidates

STOP = set("""a an the of and or in on at to for with by from as is are was were be been being this that these those
which who whom whose it its their our we they he she his her than then thus also such into onto over under between
among within without via per each both all any some more most less least other only not no can could may might
will would should must shall do does did done using used use based study studies result results method methods
figure fig table data analysis paper work new different high low large small two one three first second however
here there when where while after before during because since although et al""".split())


def _acronym_expansion(words, ab):
    """Shortest tail of `words` whose content-word initials spell the acronym (case-insensitive, allows a
    word to contribute 2 letters, e.g. 'Electroencephalography' -> EEG when no tail matches). None when nothing fits."""
    letters = [c.lower() for c in ab if c.isalpha()]
    if not letters:
        return None
    for k in range(1, min(len(words), len(letters) + 3) + 1):
        tail = words[-k:]
        if tail[0].lower() in STOP:
            continue
        initials = [w[0].lower() for w in tail if w.lower() not in STOP]
        # hyphenated words contribute each part's initial too (e.g. 'X-ray Diffraction' -> XRD)
        initials2 = [p[0].lower() for w in tail if w.lower() not in STOP for p in w.split("-") if p]
        if initials == letters or initials2 == letters:
            return " ".join(tail)
    last = words[-1] if words else ""
    if last and last[0].lower() == letters[0] and len(last) >= len(letters) + 3 and last.lower() not in STOP:
        return last  # single compound word (Electroencephalography -> EEG)
    return None


_ZH_EDGE = set("的了在和与及或为是对等中下上于以其该此这那各每并而但从由将被把所之也又则即可能会已")


def _zh_repeated_terms(units, have, max_n=40):
    """Chinese source: maximal CJK strings of 3-8 characters that recur (>= 2 times) and do not start or end with a
    function character: the recurring noun phrases a glossary should lock (抗压强度, 热导率 ...)."""
    from collections import Counter
    cnt, first = Counter(), {}
    for u in units:
        for run in re.findall(r"[\u4e00-\u9fff]{3,}", u["text"]):
            seen = set()
            for n in range(3, min(8, len(run)) + 1):
                for i in range(len(run) - n + 1):
                    g = run[i:i + n]
                    if g[0] in _ZH_EDGE or g[-1] in _ZH_EDGE or g in seen:
                        continue
                    seen.add(g)
                    cnt[g] += 1
                    first.setdefault(g, u["id"])
    rep = {g: c for g, c in cnt.items() if c >= 2}
    keep = []
    for g, c in sorted(rep.items(), key=lambda x: (-len(x[0]), -x[1])):
        if any(g in k and rep[k] >= c for k in keep):
            continue  # contained in a longer string that recurs as often
        keep.append(g)
    keep = [g for g in keep if g not in have]
    keep.sort(key=lambda g: (-rep[g], -len(g)))
    return [{"term": g, "count": rep[g], "first": first[g], "kind": "recurring"} for g in keep[:max_n]]


def term_candidates(units, lang, max_n=120):
    """Acronym definitions, capitalised multiword names and repeated noun-like n-grams from source units."""
    from collections import Counter, OrderedDict
    first = OrderedDict()
    acr = OrderedDict()
    grams = Counter()
    if lang != "en":
        # Chinese: repeated 2-6 char CJK sequences bounded by punctuation are weak signals; collect bracketed
        # English glosses and acronyms instead, which Chinese academic text uses to define terms.
        for u in units:
            for m in re.finditer(r"([一-鿿]{2,12})\s*[（(]\s*([A-Za-z][A-Za-z0-9\- ,;]{1,60})\s*[）)]",
                                 u["text"]):
                key = m.group(1)
                acr.setdefault(key, {"term": key, "gloss": m.group(2), "first": u["id"], "kind": "defined"})
            for m in re.finditer(r"\b([A-Z][A-Z0-9\-]{1,9}s?)\b", u["text"]):
                first.setdefault(m.group(1), u["id"])
                grams[m.group(1)] += 1
        out = list(acr.values())
        out += [{"term": k, "count": c, "first": first[k], "kind": "acronym"} for k, c in grams.most_common(max_n)]
        out += _zh_repeated_terms(units, {o["term"] for o in out})
        return out[:max_n]
    for u in units:
        t = u["text"]
        for m in re.finditer(r"((?:[A-Za-z][A-Za-z\-]+\s+){0,5}[A-Za-z][A-Za-z\-]+)\s*\(([A-Z][A-Za-z0-9\-]{1,9}s?)\)", t):
            ab = m.group(2).rstrip("s") if m.group(2).endswith("s") and m.group(2)[:-1].isupper() else m.group(2)
            if ab in UNIT_TOKENS or ab.lower() in {"s", "n", "ns"}:
                continue  # "Strength (MPa)" is a unit, not a definition
            best = _acronym_expansion(m.group(1).split(), ab)
            if best:
                acr.setdefault(ab, {"term": best, "abbr": ab, "first": u["id"], "kind": "acronym"})
        for m in re.finditer(r"\b([A-Z][A-Z0-9\-]{1,9})s?\b", t):
            if m.group(1) not in acr:
                grams[m.group(1)] += 1
                first.setdefault(m.group(1), u["id"])
        words = [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z\-]+", t)]
        for n in (2, 3, 4):
            for i in range(len(words) - n + 1):
                g = words[i:i + n]
                if g[0] in STOP or g[-1] in STOP or any(len(w) < 3 for w in g):
                    continue
                if sum(1 for w in g if w in STOP) > (1 if n >= 3 else 0):
                    continue
                key = " ".join(g)
                grams[key] += 1
                first.setdefault(key, u["id"])
        if u.get("type") in ("heading", "caption"):
            for w in re.findall(r"[A-Za-z][A-Za-z\-]{5,}", t):
                lw = w.lower()
                if lw not in STOP:
                    grams[lw] += 1
                    first.setdefault(lw, u["id"])
    out = list(acr.values())
    seen = {a["term"].lower() for a in out} | {a.get("abbr", "") for a in out}
    picked = []
    for k, c in grams.most_common():
        if c < 2 or k in seen:
            continue
        # drop n-grams fully contained in an already-picked longer gram with the same count
        if any(k in p and grams[p] == c for p in picked):
            continue
        picked.append(k)
        out.append({"term": k, "count": c, "first": first[k], "kind": "ngram" if " " in k else "word"})
        if len(out) >= max_n:
            break
    return out


TECH_SUFFIX_RE = re.compile(r"(?:ity|ities|tion|tions|sion|sions|ance|ence|ism|metry|graphy|scopy|scope|meter|meters|"
                            r"ite|ites|ide|ides|ase|ases|pore|pores|osis|ysis|yses|ogen|omer|omers|ivity|ization|"
                            r"isation|ane|ene|ol|ate|ates|ics|um|ae|on)$")
COMMON_TECH = set("""action condition conditions position function functions direction section sections portion
question solution information relation relations attention application applications region regions time content
evidence reference references difference differences performance experience presence absence importance instance
instances distance sequence sequences science sciences activity quality quantity majority minority community capacity
ability possibility probability reality university city variety society property properties""".split())


GENERIC_MOD = set("""higher lower greater weaker stronger larger smaller original practical important certain same
different similar various several many much more most main major minor good better best poor new novel further other
overall total general specific typical common usual whole entire initial final previous following present current
first second third last next long short""".split())
JUNK_IN_TERM = set("during have has shown show shows that which while than when where same also".split())


def domain_terms(units, lang, known=(), max_n=40):
    """Single-occurrence domain terms that the frequency-based candidates miss: hyphenated compounds (cross-linking),
    capitalised names inside a sentence (Debye length) and 'modifier + technical noun' bigrams (thermal conductivity,
    grain boundary). Suggestions for the glossary only; the model decides."""
    if lang != "en":
        return []
    from collections import Counter, OrderedDict
    known = {k.lower() for k in known}
    found, first = Counter(), OrderedDict()

    def add(term, uid):
        t = term.strip(" -").lower() if not re.match(r"[A-Z][a-z]", term) else term.strip(" -")
        if len(t) < 5 or t.lower() in known or t.lower() in STOP:
            return
        found[t] += 1
        first.setdefault(t, uid)
    for u in units:
        t = u["text"]
        for m in re.finditer(r"\b([a-z]+-[a-z]+(?:-[a-z]+)?)(?:\s+([a-z]{4,}))?", t):
            if m.group(1).split("-")[0] in ("non", "well", "so", "self") and not m.group(2):
                continue
            add(m.group(1) + (" " + m.group(2) if m.group(2) and m.group(2) not in STOP else ""), u["id"])
        for m in re.finditer(r"(?<=[a-z,;] )([A-Z][a-z]{3,}(?:[ -][A-Z][a-z]+)?)\s+([a-z]{4,})", t):
            if m.group(2) not in STOP:
                add(m.group(1) + " " + m.group(2), u["id"])
        words = re.findall(r"[A-Za-z][A-Za-z\-]+", t)
        for i in range(len(words) - 1):
            a, b = words[i].lower(), words[i + 1].lower()
            if a in STOP or b in STOP or len(a) < 4 or len(b) < 4 or "-" in a + b:
                continue
            if TECH_SUFFIX_RE.search(b) and b not in COMMON_TECH and a not in GENERIC_MOD \
                    and not re.search(r"(?:ed|es|ly)$", a):
                add(a + " " + b, u["id"])
    out = []
    for k, c in found.most_common():
        if any(k != o and k in o for o in found):
            continue  # keep the longer form
        out.append({"term": k, "count": c, "first": first[k], "kind": "domain"})
        if len(out) >= max_n:
            break
    return out
