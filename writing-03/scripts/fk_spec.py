"""Extract a checkable format specification from template files and requirement documents.

Every candidate value keeps its source location; candidates for the same canonical key with different
values are reported as conflicts and resolved by an explicit precedence rule (overridable in decisions.json).
"""
import json, os, re, zipfile
from fk_tex import strip_comments, split_doc, cmd_args

NUMW = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
        "ten": 10, "twenty": 20, "single": 1, "double": 2}
FONTS = ["Liberation Serif", "Liberation Sans", "Times New Roman", "Times", "Arial", "Helvetica", "Calibri",
         "Cambria", "Georgia", "Garamond", "Palatino", "Computer Modern", "Latin Modern", "TeX Gyre Termes",
         "Nimbus Roman", "DejaVu Serif", "Noto Serif", "SimSun", "宋体", "黑体", "SimHei", "楷体", "仿宋"]
PRI = {"case": 4, "override": 3, "requirements": 2, "template": 1, "default": 0, "superseded": -1}
KEYS_DOC = {
    "paper": "paper size", "columns": "number of text columns", "column_gap_mm": "column gap (mm)",
    "margin_top_mm": "top margin (mm)", "margin_bottom_mm": "bottom margin (mm)", "margin_left_mm": "left margin (mm)",
    "margin_right_mm": "right margin (mm)", "body_font": "body font family", "body_size_pt": "body font size (pt)",
    "line_spacing": "body line spacing (multiple)", "title_size_pt": "title size (pt)",
    "heading_numbering": "heading numbering scheme", "secnumdepth": "numbered heading depth",
    "table_caption": "table caption position", "figure_caption": "figure caption position",
    "table_rules": "table rule style", "ref_style": "reference citation style", "ref_author_limit": "max authors before et al.",
    "ref_keep_first": "authors kept when truncating", "header": "running header", "footer": "footer / page number",
    "toc": "table of contents required", "fonts_embedded": "PDF fonts embedded", "caption_size": "caption font size",
    "chapter_mode": "chapters (thesis) structure", "equation_numbering": "equation numbering", "figure_label": "figure label word",
    "table_label": "table label word", "footnote_size_pt": "footnote size (pt)", "abstract_max_words": "abstract word limit",
    "keywords_range": "number of keywords", "outputs": "required export formats"}


def cand(key, value, source, text, origin):
    return {"key": key, "value": value, "source": source, "text": text.strip()[:160], "origin": origin}


def _num(s):
    try:
        v = float(s)
        return int(v) if v == int(v) else v
    except Exception:
        return NUMW.get(str(s).lower())


def _mm(val, unit):
    v = float(val)
    unit = (unit or "mm").lower()
    f = {"mm": 1, "cm": 10, "in": 25.4, "pt": 0.3528, "bp": 0.3528}.get(unit, 1)
    r = round(v * f, 1)
    return int(r) if r == int(r) else r


# ---------------- LaTeX template ----------------

def from_tex_template(path, label):
    raw = open(path, encoding="utf-8", errors="replace").read()
    s = strip_comments(raw)
    pre, body, _ = split_doc(s)
    out = []

    def L(idx):
        return "%s:L%d" % (label, s.count("\n", 0, idx) + 1)
    dc = cmd_args(pre, "documentclass")
    if dc:
        st, en, opt, name, _ = dc[0]
        opts = [o.strip() for o in (opt or "").split(",")]
        out.append(cand("document_class", name, L(st), s[st:en], "template"))
        for o in opts:
            m = re.match(r"(\d+(?:\.\d+)?)pt$", o)
            if m:
                out.append(cand("body_size_pt", _num(m.group(1)), L(st), s[st:en], "template"))
            if o in ("a4paper", "letterpaper", "a5paper", "b5paper"):
                out.append(cand("paper", o.replace("paper", "").upper(), L(st), s[st:en], "template"))
            if o == "twocolumn":
                out.append(cand("columns", 2, L(st), s[st:en], "template"))
            if o == "onecolumn":
                out.append(cand("columns", 1, L(st), s[st:en], "template"))
        if name in ("report", "book", "ctexbook", "ctexrep", "memoir", "scrbook", "scrreprt"):
            out.append(cand("chapter_mode", True, L(st), s[st:en], "template"))
    for st, en, opt, arg, _ in cmd_args(pre, "usepackage"):
        pk = [p.strip() for p in arg.split(",")]
        if "geometry" in pk and opt:
            for kv in opt.split(","):
                m = re.match(r"\s*(top|bottom|left|right|inner|outer|margin|hmargin|vmargin|columnsep)\s*=\s*([\d.]+)\s*(mm|cm|in|pt)", kv)
                if m:
                    k = m.group(1)
                    v = _mm(m.group(2), m.group(3))
                    keys = {"top": ["margin_top_mm"], "bottom": ["margin_bottom_mm"], "left": ["margin_left_mm"],
                            "inner": ["margin_left_mm"], "right": ["margin_right_mm"], "outer": ["margin_right_mm"],
                            "margin": ["margin_top_mm", "margin_bottom_mm", "margin_left_mm", "margin_right_mm"],
                            "hmargin": ["margin_left_mm", "margin_right_mm"], "vmargin": ["margin_top_mm", "margin_bottom_mm"],
                            "columnsep": ["column_gap_mm"]}[k]
                    for kk in keys:
                        out.append(cand(kk, v, L(st), kv, "template"))
                if re.match(r"\s*(a4paper|letterpaper)", kv):
                    out.append(cand("paper", kv.strip().replace("paper", "").upper(), L(st), kv, "template"))
        for p in pk:
            if p in ("times", "mathptmx", "newtxtext", "txfonts", "tgtermes"):
                out.append(cand("body_font", "Times", L(st), s[st:en], "template"))
            if p == "booktabs":
                out.append(cand("table_rules", "three-line (booktabs)", L(st), s[st:en], "template"))
            if p == "caption" and opt:
                m = re.search(r"font=([a-z]+)", opt)
                if m:
                    out.append(cand("caption_size", m.group(1), L(st), opt, "template"))
            if p == "natbib" and opt:
                out.append(cand("ref_style", "natbib " + opt, L(st), opt, "template"))
            if p == "biblatex" and opt:
                out.append(cand("ref_style", "biblatex " + opt, L(st), opt, "template"))
    for st, en, opt, arg, _ in cmd_args(pre, "setmainfont"):
        out.append(cand("body_font", arg.strip(), L(st), s[st:en], "template"))
    for m in re.finditer(r"\\linespread\{([\d.]+)\}", pre):
        out.append(cand("line_spacing", "linespread %s" % m.group(1), L(m.start()), m.group(0), "template"))
    for m in re.finditer(r"\\setstretch\{([\d.]+)\}", pre):
        out.append(cand("line_spacing", _num(m.group(1)), L(m.start()), m.group(0), "template"))
    for m in re.finditer(r"\\(single|onehalf|double)spacing", pre):
        out.append(cand("line_spacing", {"single": 1, "onehalf": 1.5, "double": 2}[m.group(1)], L(m.start()), m.group(0), "template"))
    for m in re.finditer(r"\\captionsetup\[(table|figure)\]\{([^}]*)\}", pre):
        pm = re.search(r"position=(top|bottom|above|below)", m.group(2))
        if pm:
            pos = {"top": "above", "bottom": "below"}.get(pm.group(1), pm.group(1))
            out.append(cand(m.group(1) + "_caption", pos, L(m.start()), m.group(0), "template"))
        nm = re.search(r"name=([^,}]+)", m.group(2))
        if nm:
            out.append(cand(m.group(1) + "_label", nm.group(1).strip(), L(m.start()), m.group(0), "template"))
    for m in re.finditer(r"\\setcounter\{secnumdepth\}\{(-?\d+)\}", pre):
        out.append(cand("secnumdepth", int(m.group(1)), L(m.start()), m.group(0), "template"))
    for m in re.finditer(r"\\titleformat\{\\(\w+)\}(.*)", pre):
        out.append(cand("heading_" + m.group(1), m.group(2).strip()[:120], L(m.start()), m.group(0), "template"))
    for m in re.finditer(r"\\fancy(head|foot)\[([A-Z,]*)\]\{(.*)\}", pre):
        k = "header" if m.group(1) == "head" else "footer"
        out.append(cand(k, "%s: %s" % (m.group(2), m.group(3).strip()), L(m.start()), m.group(0), "template"))
    for m in re.finditer(r"\\bibliographystyle\{([^}]*)\}", s):
        out.append(cand("ref_style", "bibtex style " + m.group(1), L(m.start()), m.group(0), "template"))
    if re.search(r"\\tableofcontents", body):
        out.append(cand("toc", True, L(s.find("\\tableofcontents")), "\\tableofcontents", "template"))
    if re.search(r"\\numberwithin\{equation\}\{(\w+)\}", pre):
        m = re.search(r"\\numberwithin\{equation\}\{(\w+)\}", pre)
        out.append(cand("equation_numbering", "by " + m.group(1), L(m.start()), m.group(0), "template"))
    # comment lines carry rules (reference style etc.): parse them as requirement text
    for i, line in enumerate(raw.split("\n"), 1):
        mm = re.match(r"\s*%+\s*(.+)", line)
        if mm:
            for c in from_text_line(mm.group(1), "%s:L%d" % (label, i), "template"):
                out.append(c)
    # template body example floats: caption order
    from fk_tex import envs
    for st, en, name, content in envs(body, ("table", "table*", "figure", "figure*")):
        ci = content.find("\\caption")
        bi = max(content.find("\\begin{tabular"), content.find("\\includegraphics"))
        if ci >= 0 and bi >= 0:
            out.append(cand(name.rstrip("*") + "_caption", "above" if ci < bi else "below",
                            L(len(pre) + st), "example float in template body", "template"))
    return out


# ---------------- plain-text requirement lines ----------------

def _limit_from(t):
    for m in re.finditer(r"(?i)(?:first|up to|maximum of|max\.?|all)\s+(?:authors\s+up\s+to\s+)?(\w+)\s*(?:authors?)?[^.;]*?et al", t):
        v = _num(m.group(1))
        if isinstance(v, int) and 0 < v < 30:
            return v
    m = re.search(r"(?i)more than\s+(\w+)\s+authors", t)
    if m:
        return _num(m.group(1))
    return None


ZH_SIZES = {"初号": 42, "小初": 36, "一号": 26, "小一": 24, "二号": 22, "小二": 18, "三号": 16, "小三": 15,
            "四号": 14, "小四": 12, "五号": 10.5, "小五": 9, "六号": 7.5, "小六": 6.5}
ZH_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def _zh_size(t):
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:pt|磅|point)", t)
    if m:
        return _num(m.group(1))
    for k in sorted(ZH_SIZES, key=len, reverse=True):
        if k in t:
            return ZH_SIZES[k]
    return None


def from_text_line_zh(t, src, org):
    """Chinese format rules (thesis / journal guides)."""
    res = []
    if not re.search(r"[\u4e00-\u9fff]", t):
        return res
    if re.search(r"作废|废止|旧版|不再适用|已被.*取代", t):
        org = "superseded"
    elif re.search(r"以此为准|取代|替代|覆盖|优先|补充规定", t):
        org = "override"
    for side, zh in (("top", "上"), ("bottom", "下"), ("left", "左"), ("right", "右")):
        m = re.search(r"%s(?:边距|页边距|边)?\s*[:：为]?\s*(\d+(?:\.\d+)?)\s*(mm|cm|毫米|厘米)" % zh, t)
        if m and re.search(r"边距|页边|版心|页面", t):
            u = {"毫米": "mm", "厘米": "cm"}.get(m.group(2), m.group(2))
            res.append(cand("margin_%s_mm" % side, _mm(m.group(1), u), src, t, org))
    if "页边距" in t and not res:
        m = re.search(r"页边距[^0-9]{0,8}(\d+(?:\.\d+)?)\s*(mm|cm|毫米|厘米)", t)
        if m:
            u = {"毫米": "mm", "厘米": "cm"}.get(m.group(2), m.group(2))
            for side in ("top", "bottom", "left", "right"):
                res.append(cand("margin_%s_mm" % side, _mm(m.group(1), u), src, t, org))
    m = re.search(r"(A4|A5|B5|16开)", t)
    if m and re.search(r"纸|幅面|页面|开本", t):
        res.append(cand("paper", m.group(1).replace("16开", "B5"), src, t, org))
    m = re.search(r"栏间距\s*[:：为]?\s*(\d+(?:\.\d+)?)\s*(mm|cm|毫米|厘米)", t)
    if m:
        res.append(cand("column_gap_mm", _mm(m.group(1), {"毫米": "mm", "厘米": "cm"}.get(m.group(2), m.group(2))), src, t, org))
    if re.search(r"双栏|两栏|2\s*栏", t):
        res.append(cand("columns", 2, src, t, org))
    elif re.search(r"单栏|通栏", t):
        res.append(cand("columns", 1, src, t, org))
    if re.search(r"正文", t) and not re.search(r"标题|题注|脚注|页眉|页脚|参考文献", t[:6]):
        sz = _zh_size(t)
        if sz:
            res.append(cand("body_size_pt", sz, src, t, org))
        for f in FONTS:
            if f.lower() in t.lower():
                res.append(cand("body_font", f, src, t, org))
                break
    m = re.search(r"(\d+(?:\.\d+)?)\s*倍行距|行距[^0-9]{0,6}(\d+(?:\.\d+)?)\s*倍|(单倍|双倍)行距", t)
    if m:
        v = m.group(1) or m.group(2)
        res.append(cand("line_spacing", _num(v) if v else (1 if m.group(3) == "单倍" else 2), src, t, org))
    m = re.search(r"行距[^0-9]{0,6}(?:固定值)?\s*(\d+(?:\.\d+)?)\s*(?:磅|pt)", t)
    if m:
        res.append(cand("line_spacing", "exactly %s pt" % m.group(1), src, t, org))
    for sent in re.split(r"[，,；;。]", t):
        pos = "above" if re.search(r"上方|之上|上面|顶部", sent) else ("below" if re.search(r"下方|之下|下面|底部", sent) else None)
        if pos and re.search(r"题|标题|题注|名", sent):
            if re.search(r"表", sent) and not re.search(r"图", sent):
                res.append(cand("table_caption", pos, src, sent, org))
            elif re.search(r"图", sent) and not re.search(r"表", sent):
                res.append(cand("figure_caption", pos, src, sent, org))
    if "三线表" in t:
        res.append(cand("table_rules", "three-line (booktabs)", src, t, org))
    if re.search(r"顺序编码|按.*引用.*顺序|按.*出现.*顺序|GB/?T\s*7714", t):
        res.append(cand("ref_style", "numeric, order of citation" + (" (GB/T 7714)" if "7714" in t else ""), src, t, org))
    elif re.search(r"著者-?出版年|作者-?年", t):
        res.append(cand("ref_style", "author-year", src, t, org))
    m = re.search(r"(?:超过|多于|3\s*人以上|三人以上)\s*(\d+|[一二三四五六七八九十])?\s*(?:位|名|人)?[^。；;]{0,20}?(?:前\s*(\d+|[一二三四五六七八九十]))", t)
    if m and re.search(r"等|et al", t):
        k = m.group(2)
        res.append(cand("ref_author_limit", int(k) if k.isdigit() else ZH_NUM.get(k, 3), src, t, org))
    if re.search(r"目录", t) and re.search(r"须|应|需要|必须|包含", t):
        res.append(cand("toc", True, src, t, org))
    if re.search(r"字体.*嵌入|嵌入.*字体", t):
        res.append(cand("fonts_embedded", True, src, t, org))
    if re.search(r"页码", t) and re.search(r"居中|底部|页脚|下方|外侧", t):
        res.append(cand("footer", t.strip()[:120], src, t, org))
    if "页眉" in t:
        res.append(cand("header", t.strip()[:120], src, t, org))
    m = re.search(r"摘要[^。；;]{0,12}?(?:不超过|不多于|以内|≤)\s*(\d+)\s*(?:字|词|words)", t)
    if m:
        res.append(cand("abstract_max_words", int(m.group(1)), src, t, org))
    if re.search(r"(章|节)标题|一级标题|各级标题", t) and re.search(r"编号|\d\.\d|1\.1", t):
        res.append(cand("heading_numbering", "numbered (automatic)", src, t, org))
    m = re.search(r"首行缩进\s*(\d+)\s*(?:个)?(?:字符|字)", t)
    if m:
        res.append(cand("paragraph_indent", "%s char" % m.group(1), src, t, org))
    elif re.search(r"(不|无)首行缩进|首行不缩进", t):
        res.append(cand("paragraph_indent", "none", src, t, org))
    return res


def from_text_line(t, src, origin):
    res = from_text_line_zh(t, src, origin)
    low = t.lower()
    org = origin
    if re.search(r"(?i)superseded|obsolete|no longer (valid|applies)|previous (version|edition)|old (version|edition)|withdrawn|deprecated", t):
        org = "superseded"
    elif re.search(r"(?i)overrid|supersedes|replaces item|takes precedence|instead of", t):
        org = "override" if origin != "template" else origin
    for side in ("top", "bottom", "left", "right"):
        for m in re.finditer(r"(?i)\b%s\b[^0-9;,.]{0,22}?(\d+(?:\.\d+)?)\s*(mm|cm|in)\b" % side, t):
            res.append(cand("margin_%s_mm" % side, _mm(m.group(1), m.group(2)), src, t, org))
    for m in re.finditer(r"(?i)(\d+(?:\.\d+)?)\s*(mm|cm|in)\s+(?:at\s+(?:the\s+)?)?(top and bottom|left and right|top|bottom|left|right|inside|outside)\b", t):
        sides = {"top and bottom": ("top", "bottom"), "left and right": ("left", "right"), "inside": ("left",),
                 "outside": ("right",)}.get(m.group(3).lower(), (m.group(3).lower(),))
        for side in sides:
            if not any(c["key"] == "margin_%s_mm" % side for c in res):
                res.append(cand("margin_%s_mm" % side, _mm(m.group(1), m.group(2)), src, t, org))
    m = re.search(r"(?i)(?:column (?:gap|spacing|separation)|gutter)[^0-9;]{0,12}(\d+(?:\.\d+)?)\s*(mm|cm|in)|(\d+(?:\.\d+)?)\s*(mm|cm|in)\s+(?:column )?(?:gap|gutter|between columns)", t)
    if m:
        res.append(cand("column_gap_mm", _mm(m.group(1) or m.group(3), m.group(2) or m.group(4)), src, t, org))
    if not any(c["key"].startswith("margin_") for c in res):
        m = re.search(r"(?i)\bmargins?\b[^0-9;.]{0,25}?(\d+(?:\.\d+)?)\s*(mm|cm|in|inch|inches)\b", t)
        if m and not re.search(r"(?i)\b(top|bottom|left|right|inner|outer|binding)\b", t[m.start():m.end() + 25]):
            u = {"inch": "in", "inches": "in"}.get(m.group(2).lower(), m.group(2))
            for side in ("top", "bottom", "left", "right"):
                res.append(cand("margin_%s_mm" % side, _mm(m.group(1), u), src, t, org))
    m = re.search(r"(?i)\b(A4|A5|B5|US ?letter|letter)\b", t)
    if m and re.search(r"(?i)paper|page|size|format", t):
        res.append(cand("paper", m.group(1).upper().replace("US ", "").replace(" ", ""), src, t, org))
    for f in FONTS:
        if f.lower() in low and re.search(r"(?i)font|typeface|body|text|serif", t):
            res.append(cand("body_font", f, src, t, org))
            break
    if re.search(r"(?i)\b(body|main text|text font|normal text|正文)\b", t):
        m = re.search(r"(\d+(?:\.\d+)?)\s*(?:pt|point)", t)
        if m and "footnote" not in low:
            res.append(cand("body_size_pt", _num(m.group(1)), src, t, org))
    m = re.search(r"(?i)\b(single|double|one[- ]and[- ]a[- ]half)[- ](?:line[- ]?)?spac", t)
    if m:
        res.append(cand("line_spacing", {"single": 1, "double": 2}.get(m.group(1).lower(), 1.5), src, t, org))
        m = None
    else:
        m = re.search(r"(?i)line[ -]?spacing\b[^0-9;]{0,30}?(\d+(?:\.\d+)?(?!\s*(?:pt|mm|point))|single|double|one and a half)", t)
    if m:
        v = m.group(1).lower()
        v = {"single": 1, "double": 2, "one and a half": 1.5}.get(v, None) or _num(v)
        res.append(cand("line_spacing", v, src, t, org))
    if re.search(r"(?i)two[- ]column|2 columns|double[- ]column", t):
        res.append(cand("columns", 2, src, t, org))
    elif re.search(r"(?i)single[- ]column|one[- ]column|1 column", t):
        res.append(cand("columns", 1, src, t, org))
    m = re.search(r"(?i)\btitle\b[^0-9;]{0,15}?(\d+(?:\.\d+)?)\s*pt", t)
    if m and not re.search(r"(?i)heading|chapter|section|header|caption|table|figure", t):
        res.append(cand("title_size_pt", _num(m.group(1)), src, t, org))
    if re.search(r"(?i)head\w*\s+(are\s+)?numbered|numbered head", t):
        res.append(cand("heading_numbering", "numbered (automatic)", src, t, org))
    m = re.search(r"(?i)bibtex style\W{0,3}([A-Za-z0-9_-]+)|\\bibliographystyle\{([^}]+)\}", t)
    if m:
        res.append(cand("bib_style", m.group(1) or m.group(2), src, t, org))
    if re.search(r"(?i)horizontal rules only|no vertical (rules|lines)", t):
        res.append(cand("table_rules", "three-line (booktabs)", src, t, org))
    for sent in re.split(r"(?<=[.;,])\s+", t):
        sl = sent.lower()
        pos = "above" if re.search(r"\babove\b|\btop\b", sl) else ("below" if re.search(r"\bbelow\b|\bbottom\b|\bunder\b", sl) else None)
        if pos and "caption" in sl:
            if re.search(r"\btables?\b", sl) and not re.search(r"\bfigures?\b", sl):
                res.append(cand("table_caption", pos, src, sent, org))
            elif re.search(r"\bfig(ure)?s?\b", sl) and not re.search(r"\btables?\b", sl):
                res.append(cand("figure_caption", pos, src, sent, org))
        if re.search(r"three[- ]line|booktabs", sl):
            res.append(cand("table_rules", "three-line (booktabs)", src, sent, org))
    lim = _limit_from(t) if "et al" in low else None
    if lim:
        res.append(cand("ref_author_limit", lim, src, t, org))
    if re.search(r"(?i)numer(ic|ical|ed)|order of (first )?citation|square brackets", t) and re.search(r"(?i)referenc|citation", t):
        res.append(cand("ref_style", "numeric, order of citation", src, t, org))
    elif re.search(r"(?i)author[- ]year|harvard|apa\b", t) and re.search(r"(?i)referenc|citation", t):
        res.append(cand("ref_style", "author-year", src, t, org))
    if re.search(r"(?i)table of contents|\btoc\b", t) and re.search(r"(?i)required|must|include", t):
        res.append(cand("toc", True, src, t, org))
    if re.search(r"(?i)fonts? (are |must be )?embedded|embed(ded)? (all )?fonts|all fonts embedded", t):
        res.append(cand("fonts_embedded", True, src, t, org))
    if re.search(r"(?i)\bchapter\b", t) and re.search(r"(?i)heading|new page|numbered|title", t):
        res.append(cand("chapter_mode", True, src, t, org))
    if re.search(r"(?i)page numb", t) and re.search(r"(?i)bottom|footer|foot|cent|top|outer|inner", t):
        res.append(cand("footer", t.strip()[:120], src, t, org))
    if re.search(r"(?i)running head|page header|headers?\s*:|header (shows|contains|with|text|on)", t):
        res.append(cand("header", t.strip()[:120], src, t, org))
    m = re.search(r"(?i)equations?[^.]*numbered[^.]*?(by chapter|\(N-M\)|\(\d+\))", t)
    if m:
        res.append(cand("equation_numbering", m.group(1), src, t, org))
    if re.search(r"(?i)first[- ]line indent", t):
        neg = re.search(r"(?i)(no|not|without|NOT)\b[^.;]{0,30}first[- ]line indent|first[- ]line indent[^.;]{0,30}\b(is not|not|none|no)\b", t)
        m2 = re.search(r"(?i)first[- ]line indent[^0-9.;]{0,20}(\d+(?:\.\d+)?)\s*(mm|cm|pt|em|characters?|chars?)", t)
        if neg:
            res.append(cand("paragraph_indent", "none", src, t, org))
        elif m2:
            res.append(cand("paragraph_indent", "%s %s" % (m2.group(1), m2.group(2)), src, t, org))
    m = re.search(r"(?i)(?:separated by|space between paragraphs?|paragraph spacing|spacing between paragraphs)[^0-9;]{0,10}(\d+(?:\.\d+)?)\s*pt", t)
    if m:
        res.append(cand("paragraph_space_pt", _num(m.group(1)), src, t, org))
    m = re.search(r"(?i)footnotes?\s*(\d+(?:\.\d+)?)\s*pt", t)
    if m:
        res.append(cand("footnote_size_pt", _num(m.group(1)), src, t, org))
    m = re.search(r"(?i)abstract[^.]{0,30}?(?:max(?:imum)?\.?|at most|not exceed|<=?)\s*(\d+)\s*words", t)
    if m:
        res.append(cand("abstract_max_words", int(m.group(1)), src, t, org))
    return res


def from_text_file(path, label, origin="requirements"):
    out = []
    lines = open(path, encoding="utf-8", errors="replace").read().split("\n")
    in_override_section = False
    for i, line in enumerate(lines, 1):
        if re.match(r"\s*#", line):
            in_override_section = bool(re.search(r"(?i)supplement|amendment|override|revision|errat", line))
        o = origin
        cs = from_text_line(line, "%s:L%d" % (label, i), o)
        if in_override_section:
            for c in cs:
                c["origin"] = "override"
        out += cs
    return out


# ---------------- JSON requirements ----------------

def flatten(obj, prefix="$"):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from flatten(v, "%s.%s" % (prefix, k))
    elif isinstance(obj, list) and all(not isinstance(x, (dict, list)) for x in obj):
        yield prefix, ", ".join(str(x) for x in obj)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from flatten(v, "%s[%d]" % (prefix, i))
    else:
        yield prefix, obj


def from_json_file(path, label, origin="requirements"):
    out = []
    try:
        obj = json.load(open(path, encoding="utf-8"))
    except Exception:
        return from_text_file(path, label, origin)
    for p, v in flatten(obj):
        pl = p.lower()
        src = "%s:%s" % (label, p)
        sv = str(v)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            if "margin" in pl:
                for side in ("top", "bottom", "left", "right"):
                    if pl.endswith(side) or ("." + side) in pl:
                        out.append(cand("margin_%s_mm" % side, v, src, "%s = %s" % (p, v), origin))
            elif "column" in pl and ("gap" in pl or "sep" in pl):
                out.append(cand("column_gap_mm", v, src, "%s = %s" % (p, v), origin))
            elif pl.endswith("columns") or pl.endswith("column_count"):
                out.append(cand("columns", v, src, "%s = %s" % (p, v), origin))
            elif ("body" in pl or "font" in pl or "text" in pl) and "size" in pl and "title" not in pl and "foot" not in pl:
                out.append(cand("body_size_pt", v, src, "%s = %s" % (p, v), origin))
            elif "title" in pl and "size" in pl:
                out.append(cand("title_size_pt", v, src, "%s = %s" % (p, v), origin))
            elif "spacing" in pl:
                out.append(cand("line_spacing", v, src, "%s = %s" % (p, v), origin))
            elif "abstract" in pl and "word" in pl:
                out.append(cand("abstract_max_words", v, src, "%s = %s" % (p, v), origin))
            elif "level" in pl and "head" in pl:
                out.append(cand("secnumdepth", v, src, "%s = %s" % (p, v), origin))
            continue
        if isinstance(v, bool):
            if "toc" in pl or "contents" in pl:
                out.append(cand("toc", v, src, "%s = %s" % (p, v), origin))
            if "embed" in pl:
                out.append(cand("fonts_embedded", v, src, "%s = %s" % (p, v), origin))
            continue
        if v is None:
            continue
        if pl.endswith(".paper") or "paper_size" in pl or pl.endswith("page_size"):
            out.append(cand("paper", sv.upper().replace("PAPER", ""), src, "%s = %s" % (p, v), origin))
            continue
        if "family" in pl or pl.endswith(".font") or pl.endswith("font_name"):
            out.append(cand("body_font", sv, src, "%s = %s" % (p, v), origin))
            continue
        if "spacing" in pl:
            sm = re.search(r"(\d+(?:\.\d+)?)", sv)
            out.append(cand("line_spacing", _num(sm.group(1)) if sm else {"single": 1, "double": 2}.get(sv.lower(), sv),
                            src, "%s = %s" % (p, v), origin))
            continue
        line = "%s: %s" % (p.split(".")[-1].replace("_", " "), sv)
        # give the path context to the text parser (e.g. captions.table = "above")
        if "caption" in pl and ("table" in pl or "figure" in pl):
            pos = "above" if re.search(r"(?i)above|top", sv) else ("below" if re.search(r"(?i)below|bottom", sv) else None)
            if pos:
                out.append(cand("table_caption" if "table" in pl else "figure_caption", pos, src, line, origin))
            lm = re.search(r"['\"]([A-Za-z.]+)\s*N", sv)
            if lm:
                out.append(cand("table_label" if "table" in pl else "figure_label", lm.group(1), src, line, origin))
            continue
        if "reference" in pl or "citation" in pl or "bib" in pl:
            line = "references " + line
        last = pl.split(".")[-1]
        if "header" in last or last.startswith("head"):
            out.append(cand("header", "%s: %s" % (p.split(".")[-1], sv), src, line, origin))
            continue
        if "footer" in last or last.startswith("foot"):
            out.append(cand("footer", "%s: %s" % (p.split(".")[-1], sv), src, line, origin))
            continue
        if "numbering" in pl and "head" in pl:
            out.append(cand("heading_numbering", sv, src, line, origin))
            continue
        for c in from_text_line(line, src, origin):
            out.append(c)
        if "table" in pl and re.search(r"(?i)three-line|booktabs", sv):
            out.append(cand("table_rules", "three-line (booktabs)", src, line, origin))
    return out


# ---------------- DOCX template ----------------

def from_docx(path, label, origin="template"):
    out = []
    try:
        z = zipfile.ZipFile(path)
        doc = z.read("word/document.xml").decode("utf-8", "replace")
        sty = z.read("word/styles.xml").decode("utf-8", "replace") if "word/styles.xml" in z.namelist() else ""
    except Exception as ex:
        return [cand("docx_error", str(ex), label, "", origin)]
    tw = lambda v: round(int(v) / 56.6929, 1)
    sect = re.findall(r"<w:sectPr.*?</w:sectPr>", doc, re.S)
    if sect:
        sp = sect[-1]
        m = re.search(r'<w:pgSz[^>]*w:w="(\d+)"[^>]*w:h="(\d+)"', sp)
        if m:
            w, h = tw(m.group(1)), tw(m.group(2))
            paper = "A4" if abs(w - 210) < 3 and abs(h - 297) < 3 else ("LETTER" if abs(w - 215.9) < 3 else "%sx%s mm" % (w, h))
            out.append(cand("paper", paper, label + ":sectPr/pgSz", m.group(0), origin))
        m = re.search(r"<w:pgMar([^>]*)/>", sp)
        if m:
            for side in ("top", "bottom", "left", "right"):
                mm = re.search(r'w:%s="(-?\d+)"' % side, m.group(1))
                if mm:
                    out.append(cand("margin_%s_mm" % side, abs(tw(mm.group(1))), label + ":sectPr/pgMar", m.group(0)[:120], origin))
        m = re.search(r'<w:cols[^>]*w:num="(\d+)"', sp)
        out.append(cand("columns", int(m.group(1)) if m else 1, label + ":sectPr/cols", m.group(0) if m else "default 1", origin))
    if sty:
        def style_block(sid):
            m = re.search(r'<w:style [^>]*w:styleId="%s".*?</w:style>' % sid, sty, re.S)
            return m.group(0) if m else ""
        dd = re.search(r"<w:docDefaults>.*?</w:docDefaults>", sty, re.S)
        for name, blk in (("docDefaults", dd.group(0) if dd else ""), ("Normal", style_block("Normal"))):
            if not blk:
                continue
            f = re.search(r'<w:rFonts[^>]*w:ascii="([^"]+)"', blk)
            if f:
                out.append(cand("body_font", f.group(1), "%s:styles/%s" % (label, name), f.group(0), origin))
            sz = re.search(r'<w:sz w:val="(\d+)"', blk)
            if sz:
                out.append(cand("body_size_pt", int(sz.group(1)) / 2, "%s:styles/%s" % (label, name), sz.group(0), origin))
            ls = re.search(r'<w:spacing[^>]*w:line="(\d+)"[^>]*w:lineRule="auto"', blk) or re.search(r'<w:spacing[^>]*w:line="(\d+)"(?![^>]*lineRule)', blk)
            if ls:
                out.append(cand("line_spacing", round(int(ls.group(1)) / 240, 2), "%s:styles/%s" % (label, name), ls.group(0), origin))
        for lvl in (1, 2, 3):
            blk = style_block("Heading%d" % lvl) or style_block("heading%d" % lvl)
            if blk:
                sz = re.search(r'<w:sz w:val="(\d+)"', blk)
                b = "<w:b/>" in blk or "<w:b " in blk
                out.append(cand("heading_%d" % lvl, "%s pt%s" % (int(sz.group(1)) / 2 if sz else "?", " bold" if b else ""),
                                "%s:styles/Heading%d" % (label, lvl), "", origin))
        if 'w:styleId="Caption"' in sty:
            out.append(cand("caption_style", "Caption style present", label + ":styles/Caption", "", origin))
    return out


# ---------------- resolve ----------------

def resolve(cands, decisions=None):
    by = {}
    for c in cands:
        by.setdefault(c["key"], []).append(c)
    spec, conflicts = {}, []
    for k, cs in by.items():
        vals = []
        for c in cs:
            v = json.dumps(c["value"], ensure_ascii=False) if not isinstance(c["value"], str) else c["value"].strip().lower()
            if v not in vals:
                vals.append(v)
        best = sorted(cs, key=lambda c: (PRI.get(c["origin"], 1), cs.index(c)))[-1]
        spec[k] = {"value": best["value"], "source": best["source"], "origin": best["origin"],
                   "all_sources": [c["source"] for c in cs][:6]}
        if len(vals) > 1 and k not in ("header", "footer") and not k.startswith("heading_"):
            conflicts.append({"key": k, "candidates": [{"value": c["value"], "source": c["source"], "origin": c["origin"],
                                                         "text": c["text"]} for c in cs][:6],
                              "auto_choice": best["value"], "rule": "precedence case > override/supplement > requirements doc > template file"})
    if decisions:
        for k, v in (decisions.get("spec") or {}).items():
            if k in spec and spec[k]["value"] == v:
                continue
            spec[k] = {"value": v, "source": (decisions.get("reasons") or {}).get(k, "decisions.json"),
                       "origin": "decision", "all_sources": spec.get(k, {}).get("all_sources", [])}
    return spec, conflicts


def collect(files, root, case):
    """files: list of (abs path, role). role in template|requirements."""
    cands = []
    for p, role in files:
        label = os.path.relpath(p, root)
        ext = os.path.splitext(p)[1].lower()
        origin = "template" if role == "template" else "requirements"
        if ext in (".tex", ".cls", ".sty") and role == "template":
            if ext == ".tex":
                cands += from_tex_template(p, label)
            else:
                cands += from_text_file(p, label, "template")
        elif ext in (".docx", ".dotx"):
            cands += from_docx(p, label, origin)
        elif ext == ".json":
            cands += from_json_file(p, label, origin)
        else:
            cands += from_text_file(p, label, origin)
    # requirements embedded in case.json (anything but the instruction boilerplate)
    for k in ("format_requirements", "template_requirements", "layout_requirements", "organizer_workorder", "requirements", "target_template"):
        if isinstance(case.get(k), (dict, list)):
            tmp = os.path.join("/tmp", "fmtkit_case_%s.json" % k)
            try:
                json.dump(case[k], open(tmp, "w"), ensure_ascii=False)
                for c in from_json_file(tmp, "case.json:" + k, "case"):
                    c["source"] = c["source"].replace(tmp, "case.json")
                    cands.append(c)
            except Exception:
                pass
        elif isinstance(case.get(k), str):
            for c in from_text_line(case[k], "case.json:" + k, "case"):
                cands.append(c)
    return cands
