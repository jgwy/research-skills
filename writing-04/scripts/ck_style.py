"""ck_style: reference-list formatters (GB/T 7714-2015 numeric and author-year, APA 7th, Vancouver/ICMJE, IEEE)
and exporters (BibTeX, RIS). Missing fields are never invented: they are left out and reported by the caller."""
import re

import ck_util as U

GBT_CODE = {"journal": "J", "book": "M", "chapter": "M", "conference": "C", "thesis": "D", "report": "R",
            "standard": "S", "patent": "P", "newspaper": "N", "web": "EB/OL", "dataset": "DS", "preprint": "J",
            "other": "Z"}
REQUIRED = {
    "journal": ["authors", "title", "container", "year", "volume", "pages"],
    "conference": ["authors", "title", "container", "year"],
    "book": ["authors", "title", "publisher", "year"],
    "chapter": ["authors", "title", "container", "publisher", "year"],
    "thesis": ["authors", "title", "publisher", "year"],
    "report": ["authors", "title", "publisher", "year"],
    "standard": ["title", "year"],
    "web": ["title", "url"],
    "preprint": ["authors", "title", "year"],
    "dataset": ["title", "year"],
    "patent": ["authors", "title", "year"],
    "newspaper": ["title", "container", "year"],
    "other": ["title", "year"],
}


def missing_fields(r):
    need = list(REQUIRED.get(r.get("type") or "other", ["title", "year"]))
    miss = [k for k in need if not r.get(k)]
    if r.get("type") == "journal" and "pages" in miss and r.get("doi"):
        miss.remove("pages")   # online-first / article number may be absent; DOI locates it
    if r.get("type") in ("journal", "conference", "preprint", "chapter") and not r.get("doi"):
        miss.append("doi (recommended)")
    return miss


def _initials(given, dots=False, space=False):
    parts = re.findall(r"[A-ZÀ-ɏ][a-zà-ɏ]*\.?|-", given or "")
    if not parts and given:
        parts = [given[0].upper()]
    out = []
    for p in parts:
        if p == "-":
            out.append("-")
            continue
        if len(p.rstrip(".")) > 1 and not p.rstrip(".").isupper():
            p = p[0]
        for ch in p.rstrip(".") if p.rstrip(".").isupper() else p[0]:
            out.append(ch + ("." if dots else ""))
    sep = " " if space else ""
    s = sep.join(out).replace(" - ", "-").replace(" -", "-").replace("- ", "-")
    return s


def _is_cjk_name(a):
    return a.get("cjk") or U.CJK_RE.search(a.get("family", "") + a.get("literal", ""))


def name_gbt(a, upper=True):
    if a.get("literal"):
        return a["literal"]
    if _is_cjk_name(a):
        return a["family"] + a.get("given", "")
    fam = a["family"].upper() if upper else a["family"]
    return (fam + " " + _initials(a.get("given"), dots=False, space=True)).strip()


def name_apa(a):
    if a.get("literal"):
        return a["literal"]
    if _is_cjk_name(a):
        return a["family"] + a.get("given", "")
    ini = _initials(a.get("given"), dots=True, space=True)
    return "%s, %s" % (a["family"], ini) if ini else a["family"]


def name_vancouver(a):
    if a.get("literal"):
        return a["literal"]
    if _is_cjk_name(a):
        return a["family"] + a.get("given", "")
    return (a["family"] + " " + _initials(a.get("given"))).strip()


def pages_gbt(p):
    return re.sub(r"\s*[–—~]\s*", "-", p or "")


def pages_apa(p):
    return re.sub(r"\s*[-—~]\s*", "–", p or "")


def gbt(r, upper=True, author_year=False):
    zh = U.is_zh(r.get("title", "")) or any(_is_cjk_name(a) for a in r.get("authors") or [])
    au = r.get("authors") or []
    names = [name_gbt(a, upper) for a in au[:3]]
    etal = len(au) > 3 or r.get("et_al")
    auth = ", ".join(names) + ((", 等" if zh else ", et al") if etal else "")
    typ = r.get("type") or "other"
    code = GBT_CODE.get(typ, "Z")
    if r.get("url") and typ in ("journal", "preprint") and not r.get("volume") and not r.get("doi") and typ == "preprint":
        code = "J/OL"
    if typ == "preprint" and (r.get("url") or r.get("arxiv")):
        code = "EB/OL"
    title = r.get("title") or r.get("raw", "")
    parts = []
    if auth and not author_year:
        parts.append(auth + ".")
    elif auth and author_year:
        parts.append(auth + ". " + (r.get("year") or "") + ".")
    t = title.rstrip(".") + "[%s]" % code
    cont = r.get("container", "")
    if typ == "conference" and cont:
        t += "//" + cont
        if r.get("place") or r.get("publisher"):
            t += ". %s: %s" % (r.get("place") or "[出版地不详]" if zh else r.get("place") or "[S.l.]", r.get("publisher") or "[s.n.]")
        t += ", " + (r.get("year") or "") if not author_year else ""
        if r.get("pages"):
            t += ": " + pages_gbt(r["pages"])
        parts.append(t + ".")
    elif typ in ("book", "thesis", "report", "standard") or (typ == "chapter"):
        if typ == "chapter" and cont:
            t += "//" + ((r["editors"] + ". ") if r.get("editors") else "") + cont
        pub = ""
        if r.get("place") or r.get("publisher"):
            pub = "%s: %s" % (r.get("place") or ("[出版地不详]" if zh else "[S.l.]"), r.get("publisher") or ("[出版者不详]" if zh else "[s.n.]"))
        tail = ", ".join(x for x in (pub, "" if author_year else r.get("year", "")) if x)
        if r.get("pages") and typ == "chapter":
            tail += ": " + pages_gbt(r["pages"])
        parts.append(t + "." + (" " + tail + "." if tail else ""))
    elif typ in ("web", "preprint", "dataset", "other") and not cont:
        acc = r.get("accessed", "")
        tail = "" if author_year else "(%s)" % r.get("year") if r.get("year") else ""
        if acc:
            tail += "[%s]" % acc
        parts.append(t + "." + (" " + tail + "." if tail else ""))
    else:
        seg = cont
        if not author_year and r.get("year"):
            seg += ", " + r["year"]
        if r.get("volume"):
            seg += ", " + r["volume"]
        if r.get("issue"):
            seg += "(%s)" % r["issue"]
        if r.get("pages"):
            seg += ": " + pages_gbt(r["pages"])
        parts.append(t + ". " + seg + ".")
    if r.get("url") and (code.endswith("OL") or not r.get("doi")) and typ in ("web", "preprint", "dataset", "other"):
        parts.append(r["url"] + ".")
    if r.get("doi"):
        parts.append("DOI:%s." % r["doi"])
    s = " ".join(p for p in parts if p).replace("..", ".")
    return re.sub(r"\s+", " ", re.sub(r"([?!])\.(\s|$)", r"\1\2", s)).strip()


def sentence_case(title, proper=frozenset()):
    """APA sentence case. Keeps acronyms, words with inner capitals, words after ':' and words found capitalised
    mid-sentence in the manuscript (proper nouns). Only applied to titles written in Title Case."""
    words = title.split()
    if not words:
        return title
    caps = sum(1 for w in words if w[:1].isupper())
    if caps < 0.6 * len(words) or U.is_zh(title):
        return title
    out, after_colon = [], True
    for w in words:
        core = re.sub(r"^[\"'“(\[]+|[\"'”)\].,:;?!]+$", "", w)
        keep = (after_colon or not core or core.isupper() and len(core) > 1 or re.search(r"[A-Z].*[A-Z]|\d", core[1:] if core else "")
                or core in proper or "-" in core and any(p in proper for p in core.split("-")))
        out.append(w if keep else w[:1].lower() + w[1:] if w[:1].isupper() else w)
        after_colon = w.endswith(":") or w.endswith("?")
    return " ".join(out)


def apa(r, proper=frozenset()):
    au = r.get("authors") or []
    names = [name_apa(a) for a in au]
    if len(names) > 20:
        auth = ", ".join(names[:19]) + ", . . . " + names[-1]
    elif len(names) >= 2:
        auth = ", ".join(names[:-1]) + ", & " + names[-1]
    else:
        auth = names[0] if names else ""
    if r.get("et_al") and names:
        auth = auth.replace(", & ", ", ") + ", et al."
    year = "(%s)." % (r.get("year") or "n.d.")
    title = sentence_case((r.get("title") or r.get("raw", "")).rstrip("."), proper)
    typ = r.get("type") or "other"
    cont = r.get("container", "")
    if typ in ("journal", "preprint") and cont:
        seg = "*%s*" % cont
        if r.get("volume"):
            seg += ", *%s*" % r["volume"]
        if r.get("issue"):
            seg += "(%s)" % r["issue"]
        if r.get("pages"):
            seg += ", " + pages_apa(r["pages"])
        body = "%s. %s." % (title, seg)
    elif typ in ("book", "report", "thesis", "standard"):
        body = "*%s*.%s" % (title, (" " + r["publisher"] + ".") if r.get("publisher") else "")
        if typ == "thesis":
            body = "*%s* [Doctoral dissertation/thesis].%s" % (title, (" " + r["publisher"] + ".") if r.get("publisher") else "")
    elif typ in ("conference", "chapter") and cont:
        body = "%s. In *%s*%s.%s" % (title, cont, (" (pp. %s)" % pages_apa(r["pages"])) if r.get("pages") else "",
                                     (" " + r["publisher"] + ".") if r.get("publisher") else "")
    else:
        body = "*%s*.%s" % (title, (" " + cont + ".") if cont else "")
    tail = " https://doi.org/%s" % r["doi"] if r.get("doi") else (" " + r["url"] if r.get("url") else "")
    s = ("%s %s %s%s" % (auth, year, body, tail)) if auth else ("%s %s%s%s" % (title + ".", year, " " + body.split(". ", 1)[-1] if ". " in body else "", tail))
    return re.sub(r"\s+", " ", s.replace("..", ".").replace("?.", "?").replace("!.", "!")).strip()


def vancouver(r):
    au = r.get("authors") or []
    names = [name_vancouver(a) for a in au[:6]]
    auth = ", ".join(names) + (", et al" if len(au) > 6 or r.get("et_al") else "")
    seg = r.get("container", "")
    date = r.get("year", "")
    vol = (r.get("volume") or "") + ("(%s)" % r["issue"] if r.get("issue") else "")
    s = "%s. %s. %s. %s" % (auth, (r.get("title") or r.get("raw", "")).rstrip("."), seg, date)
    if vol:
        s += ";" + vol
    if r.get("pages"):
        s += ":" + r["pages"]
    s += "."
    if r.get("doi"):
        s += " doi:%s" % r["doi"]
    return re.sub(r"\s+", " ", re.sub(r"([?!])\.(\s|$)", r"\1\2", s.replace(". . ", ". ").replace("..", "."))).strip()


def ieee(r):
    au = r.get("authors") or []
    names = []
    for a in au[:6]:
        if a.get("literal"):
            names.append(a["literal"])
        else:
            names.append((_initials(a.get("given"), dots=True, space=True) + " " + a["family"]).strip())
    auth = (", ".join(names[:-1]) + ", and " + names[-1]) if len(names) > 1 else (names[0] if names else "")
    if len(au) > 6 or r.get("et_al"):
        auth = names[0] + " et al."
    s = '%s, "%s," *%s*' % (auth, (r.get("title") or "").rstrip("."), r.get("container", ""))
    if r.get("volume"):
        s += ", vol. %s" % r["volume"]
    if r.get("issue"):
        s += ", no. %s" % r["issue"]
    if r.get("pages"):
        s += (", pp. %s" if r["pages"][:1].isdigit() else ", Art. no. %s") % pages_apa(r["pages"])
    s += ", %s." % r.get("year", "")
    if r.get("doi"):
        s += " doi: %s." % r["doi"]
    return re.sub(r"([?!])\.(\s|$)", r"\1\2", s)


STYLES = {"gbt7714": gbt, "apa7": apa, "vancouver": vancouver, "ieee": ieee}


def unsupported_style(text):
    m = re.search(r"\b(Chicago|MLA|Turabian|Nature|Science|ACS|AIP|Elsevier Harvard|Cell|Springer|AMA 11)\b(?:\s+(?:style|format|Manual))?", text or "")
    if m and not re.search(r"GB\s*/?\s*T\s*7714|\bAPA\b|Vancouver|IEEE", text or "", re.I):
        return m.group(1)
    return ""


_STYLE_WORD = re.compile(r"\b(?:MLA|Turabian|Elsevier Harvard|AMA 11)\b|(?<!University of )\bChicago\b|"
                         r"\b(?:Nature|Science|ACS|AIP|Cell|Springer)(?:\s+journal)?[\s-]*(?i:(?:reference\s+|citation\s+)?style\b|format\b|"
                         r"\u683c\u5f0f|\u6837\u5f0f|\u4f53\u4f8b|\u89c4\u8303)|"
                         r"(?i:style|format|\u683c\u5f0f|\u6837\u5f0f)\s*[:\uff1a=]\s*[\"\u201c]?(?:Nature|Science|ACS|AIP|Cell|Springer)\b")


def unsupported_style_request(text):
    """Like unsupported_style, but the name must stand next to a style word (a journal or publisher name alone is no
    request; Chicago and MLA always count). Used when decisions.json already names a style."""
    return unsupported_style(text) if _STYLE_WORD.search(text or "") else ""


def detect_style(text):
    t = text or ""
    if re.search(r"GB\s*/?\s*T\s*7714|国标|国家标准", t, re.I):
        sty = "gbt7714"
        if re.search(r"著者[-—–－]?出版年|author[- ]year", t, re.I):
            return sty, "author-year"
        return sty, "numeric"
    if re.search(r"\bAPA\b", t):
        return "apa7", "author-year"
    if re.search(r"Vancouver|ICMJE|NLM|AMA\b", t, re.I):
        return "vancouver", "numeric"
    if re.search(r"\bIEEE\b", t):
        return "ieee", "numeric"
    if re.search(r"著者[-—–－]?出版年|author[- ]year|Harvard", t, re.I):
        return "apa7", "author-year"
    if re.search(r"顺序编码|numeric|sequential", t, re.I):
        return "gbt7714" if U.is_zh(t) else "vancouver", "numeric"
    return "", ""


def intext_ay(r, style="apa7", narrative=False, suffix=""):
    au = r.get("authors") or []
    y = (r.get("year") or "n.d.") + suffix
    def nm(a):
        return a.get("family") or a.get("literal") or ""
    zh = any(_is_cjk_name(a) for a in au[:1])
    if not au:
        who = U.truncate(r.get("title", ""), 30)
    elif len(au) == 1 and not r.get("et_al"):
        who = nm(au[0])
    elif len(au) == 2 and not r.get("et_al"):
        who = (nm(au[0]) + ("和" if zh else (" and " if narrative else " & ")) + nm(au[1]))
    else:
        who = nm(au[0]) + ("等" if zh else " et al.")
    if style == "gbt7714" and not zh and au:
        who = who.replace(nm(au[0]), nm(au[0]).upper(), 1)
    if narrative:
        return "%s (%s)" % (who, y)
    return "%s, %s" % (who, y)


def compress(nums, ranged=True):
    nums = sorted(set(nums))
    out, i = [], 0
    while i < len(nums):
        j = i
        while j + 1 < len(nums) and nums[j + 1] == nums[j] + 1:
            j += 1
        if ranged and j - i >= 2:
            out.append("%d-%d" % (nums[i], nums[j]))
        else:
            out += [str(x) for x in nums[i:j + 1]]
        i = j + 1
    return ",".join(out)


# ------------------------------------------------------------------ exports

def _bibkey(r, used):
    base = re.sub(r"[^A-Za-z0-9]", "", U.strip_accents(surname_of(r)) or "ref") + (r.get("year") or "")
    tw = [w for w in U.tokens(r.get("title", "")) if w.isalpha()]
    base += tw[0] if tw else ""
    k, i = base, 1
    while k in used:
        i += 1
        k = base + chr(96 + i)
    used.add(k)
    return k


def surname_of(r):
    a = (r.get("authors") or [{}])[0]
    return a.get("family") or a.get("literal") or ""


def to_bibtex(recs):
    used, out = set(), []
    tmap = {"journal": "article", "conference": "inproceedings", "book": "book", "chapter": "incollection",
            "thesis": "phdthesis", "report": "techreport", "web": "online", "preprint": "misc", "standard": "misc",
            "dataset": "misc", "patent": "patent", "other": "misc", "newspaper": "article"}
    for r in recs:
        key = r.get("key") or _bibkey(r, used)
        used.add(key)
        f = []
        if r.get("authors"):
            f.append(("author", " and ".join(
                ("{%s}" % a["literal"]) if a.get("literal") else (a["family"] + ", " + a.get("given", "")).strip(", ")
                for a in r["authors"]) + (" and others" if r.get("et_al") else "")))
        for k, b in (("title", "title"), ("container", "booktitle" if r.get("type") in ("conference", "chapter") else "journal"),
                     ("year", "year"), ("volume", "volume"), ("issue", "number"), ("pages", "pages"),
                     ("publisher", "publisher"), ("place", "address"), ("doi", "doi"), ("url", "url")):
            if r.get(k):
                v = r[k].replace("–", "--") if k == "pages" else r[k]
                f.append((b, "{%s}" % v if k == "title" else v))
        if r.get("arxiv"):
            f += [("eprint", r["arxiv"]), ("archiveprefix", "arXiv")]
        body = ",\n".join("  %s = {%s}" % (k, v) for k, v in f)
        out.append("@%s{%s,\n%s\n}" % (tmap.get(r.get("type"), "misc"), key, body))
    return "\n\n".join(out) + "\n"


def to_ris(recs):
    tmap = {"journal": "JOUR", "conference": "CPAPER", "book": "BOOK", "chapter": "CHAP", "thesis": "THES",
            "report": "RPRT", "web": "ELEC", "preprint": "UNPB", "standard": "STAND", "dataset": "DATA",
            "patent": "PAT", "other": "GEN", "newspaper": "NEWS"}
    out = []
    for r in recs:
        L = ["TY  - " + tmap.get(r.get("type"), "GEN")]
        for a in r.get("authors") or []:
            L.append("AU  - " + (a.get("literal") or (a["family"] + ", " + a.get("given", "")).strip(", ")))
        for k, t in (("title", "TI"), ("container", "T2"), ("year", "PY"), ("volume", "VL"), ("issue", "IS"),
                     ("publisher", "PB"), ("place", "CY"), ("doi", "DO"), ("url", "UR")):
            if r.get(k):
                L.append("%s  - %s" % (t, r[k]))
        if r.get("pages"):
            sp, _, ep = r["pages"].replace("–", "-").partition("-")
            L.append("SP  - " + sp)
            if ep:
                L.append("EP  - " + ep)
        L.append("ER  - ")
        out.append("\n".join(L))
    return "\n\n".join(out) + "\n"
