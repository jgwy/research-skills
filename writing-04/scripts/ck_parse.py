"""ck_parse: bibliographic record parsers (BibTeX, RIS, EndNote tagged, RefWorks/CNKI, NoteExpress, CSL-JSON, CSV
and free-text reference strings in Vancouver / APA / GB/T 7714 / IEEE / Chinese GB/T styles). Stdlib only.

Every parser returns a list of record dicts with the same keys (see blank()). Fields that cannot be found stay ""
and are listed in rec["missing"] later; nothing is invented.
"""
import csv
import io
import re

from ck_util import find_doi, norm_doi, CJK_RE

FIELDS = ("type", "title", "container", "year", "volume", "issue", "pages", "doi", "url", "publisher", "place",
          "edition", "arxiv", "pmid", "accessed", "note", "key", "lang", "raw")


def blank():
    r = {k: "" for k in FIELDS}
    r["authors"] = []          # list of {"family","given"} or {"literal"}
    r["et_al"] = False         # source list was truncated (et al. / 等)
    return r


def clean(s):
    s = (s or "").replace("\u00a0", " ")
    return re.sub(r"\s+", " ", s).strip().strip(",;").strip()


LATEX_ACC = {r"\"a": "ä", r"\"o": "ö", r"\"u": "ü", r"\"A": "Ä", r"\"O": "Ö", r"\"U": "Ü", r"'e": "é", r"'a": "á",
             r"'i": "í", r"'o": "ó", r"'u": "ú", r"`e": "è", r"`a": "à", r"^e": "ê", r"~n": "ñ", r"cc": "ç", r"ss": "ß"}


def delatex(s):
    s = s or ""
    for k, v in LATEX_ACC.items():
        s = re.sub(r"\{\\%s\}|\\%s|\{\\%s\{(\w)\}\}" % (re.escape(k), re.escape(k), re.escape(k[0])), v, s)
    s = re.sub(r"\\(textit|textbf|emph|mathrm|text)\{([^{}]*)\}", r"\2", s)
    s = s.replace("\\&", "&").replace("--", "–").replace("\\%", "%")
    return clean(s.replace("{", "").replace("}", ""))


def split_name(name):
    """'Smith, John A.' / 'John A. Smith' / 'Smith JA' / '张三' -> {'family','given'} or {'literal'}."""
    name = clean(name)
    if not name:
        return None
    if name.startswith("{") and name.endswith("}"):
        return {"literal": name.strip("{}")}
    if CJK_RE.search(name):
        n = re.sub(r"\s+", "", name)
        if len(n) <= 4:
            return {"family": n[:1] if len(n) <= 3 else n[:2], "given": n[1:] if len(n) <= 3 else n[2:], "cjk": True}
        return {"literal": n}
    if "," in name:
        fam, giv = name.split(",", 1)
        return {"family": clean(fam), "given": clean(giv)}
    parts = name.split()
    if len(parts) == 1:
        return {"literal": parts[0]}
    # Vancouver 'Smith JA' / 'Van der Berg JA' / GB/T 'SMITH J A'; messy exports with odd particle or initial order
    if len(parts) >= 3 and parts[-1].lower() in ("van", "von", "de", "der", "den", "da", "di", "la", "le", "du") and re.fullmatch(r"[A-Z]{1,3}", parts[-2]):
        return {"family": parts[-1] + " " + " ".join(parts[:-2]), "given": parts[-2]}
    if len(parts) >= 3 and re.fullmatch(r"[a-z]", parts[-1]) and re.fullmatch(r"[A-Z]{1,3}", parts[-2]):
        return {"family": " ".join(parts[:-2]), "given": parts[-2] + parts[-1].upper()}
    k = len(parts)
    while k > 1 and re.fullmatch(r"[A-Z]{1,3}\.?|[A-Z]\.?-[A-Z]\.?", parts[k - 1]):
        k -= 1
    if k < len(parts):
        return {"family": " ".join(parts[:k]), "given": " ".join(parts[k:])}
    if re.fullmatch(r"[A-Z]{1,3}", parts[-1]) or re.fullmatch(r"(?:[A-Z]\.?\s?){1,3}", " ".join(parts[1:])):
        if re.fullmatch(r"[A-Z]{1,3}", parts[-1]):
            return {"family": " ".join(parts[:-1]), "given": parts[-1]}
        return {"family": parts[0], "given": " ".join(parts[1:])}
    if re.fullmatch(r"(?:[A-Z]\.\s?){1,3}", parts[0] + " ") or re.fullmatch(r"(?:[A-Z]\.){1,3}", parts[0]):
        # 'J. A. Smith' (IEEE)
        k = 0
        while k < len(parts) - 1 and re.fullmatch(r"(?:[A-Z]\.)+(?:-[A-Z]\.)?", parts[k]):
            k += 1
        return {"family": " ".join(parts[k:]), "given": " ".join(parts[:k])}
    # 'John Albert Smith' natural order
    lowers = [i for i, p in enumerate(parts) if p.lower() in ("van", "von", "de", "der", "den", "la", "le", "da", "di")]
    cut = lowers[0] if lowers else len(parts) - 1
    return {"family": " ".join(parts[cut:]), "given": " ".join(parts[:cut])}


def split_authors(s, style="auto"):
    s = clean(s)
    et_al = False
    if re.search(r"(,?\s*et\s*al\.?|,?\s*等\.?|,?\s*…)$", s):
        et_al = True
        s = re.sub(r"(,?\s*et\s*al\.?|,?\s*等\.?|,?\s*…)$", "", s)
    s = re.sub(r",?\s*(&|\band\b)\s+", ", ", s)
    if CJK_RE.search(s):
        names = [n for n in re.split(r"[,，;；、]\s*", s) if n.strip()]
    elif re.search(r"[A-Za-z\-']+,\s(?:[A-Z]\.\s?)+(?:-[A-Z]\.)?", s):
        # APA: 'Smith, J. A., Jones, B.' -> pair up
        names = re.findall(r"([^,]+,\s*(?:[A-Z][a-z]?\.?\s?-?)+)(?:,|$)", s)
        if not names:
            names = [n for n in s.split(",") if n.strip()]
    elif ";" in s:
        names = [n for n in s.split(";") if n.strip()]
    else:
        names = [n for n in s.split(",") if n.strip()]
    out = [split_name(n) for n in names]
    return [a for a in out if a], et_al


# ---------------------------------------------------------------- structured formats

def parse_bibtex(text, src="library.bib"):
    recs = []
    i = 0
    for m in re.finditer(r"@(\w+)\s*\{", text):
        if m.start() < i:
            continue
        etype = m.group(1).lower()
        if etype in ("comment", "preamble", "string"):
            continue
        j, depth = m.end(), 1
        while j < len(text) and depth:
            if text[j] == "{":
                depth += 1
            elif text[j] == "}":
                depth -= 1
            j += 1
        body = text[m.end(): j - 1]
        i = j
        line = text.count("\n", 0, m.start()) + 1
        key, _, rest = body.partition(",")
        fields, k = {}, 0
        while k < len(rest):
            fm = re.compile(r"\s*([\w\-]+)\s*=\s*").match(rest, k)
            if not fm:
                k += 1
                continue
            name, k = fm.group(1).lower(), fm.end()
            val = ""
            if k < len(rest) and rest[k] == "{":
                d, s0 = 1, k + 1
                k += 1
                while k < len(rest) and d:
                    d += {"{": 1, "}": -1}.get(rest[k], 0)
                    k += 1
                val = rest[s0:k - 1]
            elif k < len(rest) and rest[k] == '"':
                e = k + 1
                while e < len(rest) and not (rest[e] == '"' and rest[e - 1] != "\\"):
                    e += 1
                val, k = rest[k + 1:e], e + 1
            else:
                vm = re.compile(r"[^,\n]+").match(rest, k)
                val = vm.group(0) if vm else ""
                k = vm.end() if vm else k + 1
            fields[name] = val
        r = blank()
        r["key"] = clean(key)
        r["raw"] = ("@%s{%s" % (etype, body))[:600]
        r["src"], r["loc"] = src, "line %d" % line
        typemap = {"article": "journal", "inproceedings": "conference", "conference": "conference",
                   "proceedings": "conference", "book": "book", "incollection": "chapter", "inbook": "chapter",
                   "phdthesis": "thesis", "mastersthesis": "thesis", "techreport": "report", "misc": "other",
                   "online": "web", "electronic": "web", "patent": "patent", "standard": "standard",
                   "unpublished": "other", "dataset": "dataset"}
        r["type"] = typemap.get(etype, "other")
        g = lambda *ks: next((delatex(fields[x]) for x in ks if fields.get(x)), "")
        r["title"] = g("title")
        r["container"] = g("journal", "journaltitle", "booktitle", "series")
        r["year"] = (re.search(r"\d{4}", g("year", "date")) or [""])[0] if g("year", "date") else ""
        r["volume"], r["issue"], r["pages"] = g("volume"), g("number", "issue"), g("pages").replace("--", "–")
        r["doi"] = norm_doi(g("doi"))
        r["url"], r["publisher"], r["place"] = g("url"), g("publisher", "school", "institution"), g("address", "location")
        r["edition"], r["note"], r["accessed"] = g("edition"), g("note"), g("urldate")
        r["pmid"] = g("pmid")
        ep = g("eprint")
        if ep and ("arxiv" in g("archiveprefix", "eprinttype").lower() or re.match(r"\d{4}\.\d{4,5}", ep)):
            r["arxiv"] = ep
        if r["type"] in ("other", "web") and (r["arxiv"] or re.search(r"arxiv|biorxiv|medrxiv|preprint", r["container"] + r["note"] + r["url"], re.I)):
            r["type"] = "preprint"
        authors = fields.get("author", "")
        if authors:
            r["authors"] = [a for a in ({"literal": delatex(x)} if x.strip().startswith("{") and x.strip().endswith("}") else split_name(delatex(x))
                                        for x in re.split(r"\s+and\s+", authors.strip())) if a]
            if any(a.get("literal", "").lower() == "others" for a in r["authors"]):
                r["authors"] = [a for a in r["authors"] if a.get("literal", "").lower() != "others"]
                r["et_al"] = True
        r["lang"] = "zh" if CJK_RE.search(r["title"]) else "en"
        r["fields_present"] = sorted(fields)
        recs.append(r)
    return recs


RIS_TYPES = {"JOUR": "journal", "JFULL": "journal", "EJOUR": "journal", "MGZN": "journal", "CONF": "conference",
             "CPAPER": "conference", "BOOK": "book", "CHAP": "chapter", "THES": "thesis", "RPRT": "report",
             "STAND": "standard", "PAT": "patent", "ELEC": "web", "WEB": "web", "DATA": "dataset", "UNPB": "preprint",
             "GEN": "other", "NEWS": "newspaper"}


def _finish_tagged(r, f, src, line, tagmap):
    get = lambda ks: next((clean(" ".join(f[x])) for x in ks if f.get(x)), "")
    r["title"] = get(tagmap["title"])
    r["container"] = get(tagmap["container"])
    yr = get(tagmap["year"])
    r["year"] = (re.search(r"\d{4}", yr) or [""])[0] if yr else ""
    r["volume"], r["issue"] = get(tagmap["volume"]), get(tagmap["issue"])
    sp, ep = get(tagmap["sp"]), get(tagmap.get("ep", []))
    r["pages"] = sp + ("–" + ep if ep and ep != sp else "") if sp else ""
    r["doi"] = norm_doi(get(tagmap["doi"])) or find_doi(" ".join(sum(f.values(), [])))
    r["url"], r["publisher"], r["place"] = get(tagmap["url"]), get(tagmap["publisher"]), get(tagmap["place"])
    names = sum((f.get(x, []) for x in tagmap["authors"]), [])
    if len(names) == 1 and re.search(r"[;；]", names[0]):
        names = [n for n in re.split(r"[;；]", names[0]) if n.strip()]
    r["authors"] = [a for a in (split_name(n) for n in names) if a]
    r["lang"] = "zh" if CJK_RE.search(r["title"]) else "en"
    r["src"], r["loc"] = src, "line %d" % line
    r["fields_present"] = sorted(f)
    if r["type"] in ("other", "web", "journal") and re.search(r"arxiv|biorxiv|medrxiv|preprint", r["container"] + r["url"], re.I):
        r["type"] = "preprint"
    return r


def parse_ris(text, src="library.ris"):
    recs, f, start, ty = [], {}, 1, ""
    tagmap = {"title": ["TI", "T1", "CT"], "container": ["JF", "JO", "T2", "JA", "J2", "BT", "T3"],
              "year": ["PY", "Y1", "DA"], "volume": ["VL"], "issue": ["IS"], "sp": ["SP"], "ep": ["EP"],
              "doi": ["DO"], "url": ["UR", "L2"], "publisher": ["PB"], "place": ["CY"], "authors": ["AU", "A1"]}
    for n, ln in enumerate(text.splitlines(), 1):
        m = re.match(r"^([A-Z][A-Z0-9])\s{1,2}-\s?(.*)$", ln.rstrip())
        if not m:
            if f and ln.strip() and recs is not None:
                last = list(f)[-1]
                f[last][-1] += " " + ln.strip()
            continue
        tag, val = m.group(1), m.group(2)
        if tag == "TY":
            f, start, ty = {}, n, val.strip()
            continue
        if tag == "ER":
            r = blank()
            r["type"] = RIS_TYPES.get(ty.upper(), "other")
            r["raw"] = "TY  - %s ..." % ty
            recs.append(_finish_tagged(r, f, src, start, tagmap))
            f = {}
            continue
        f.setdefault(tag, []).append(val.strip())
    return recs


def parse_endnote(text, src="library.enw"):
    recs, f, start, ty = [], {}, 1, ""
    tagmap = {"title": ["%T"], "container": ["%J", "%B"], "year": ["%D"], "volume": ["%V"], "issue": ["%N"],
              "sp": ["%P"], "doi": ["%R"], "url": ["%U"], "publisher": ["%I"], "place": ["%C"], "authors": ["%A"]}
    tymap = {"journal article": "journal", "conference paper": "conference", "conference proceedings": "conference",
             "book": "book", "book section": "chapter", "thesis": "thesis", "report": "report", "patent": "patent",
             "web page": "web", "standard": "standard", "electronic article": "journal", "newspaper article": "newspaper"}

    def flush():
        if f:
            r = blank()
            r["type"] = tymap.get(ty.lower(), "other")
            if re.search(r"学位论文|博士|硕士", ty):
                r["type"] = "thesis"
            elif re.search(r"期刊", ty):
                r["type"] = "journal"
            elif re.search(r"会议", ty):
                r["type"] = "conference"
            recs.append(_finish_tagged(r, f, src, start, tagmap))
    for n, ln in enumerate(text.splitlines(), 1):
        m = re.match(r"^(%[A-Z0-9@!#$&()*+,\-.<=>?\[\]^~])\s(.*)$", ln.rstrip())
        if not m:
            if not ln.strip():
                flush()
                f, ty = {}, ""
            continue
        tag, val = m.group(1), m.group(2)
        if tag == "%0":
            flush()
            f, ty, start = {}, val.strip(), n
            continue
        f.setdefault(tag, []).append(val.strip())
    flush()
    return recs


def parse_refworks(text, src="library.txt"):
    """RefWorks tagged (CNKI 'RT Journal Article / A1 / T1 / JF / YR / VO / IS / SP / OP / DO') and NoteExpress
    ('{Reference Type}: Journal Article / {Title}: ...')."""
    recs = []
    if "{Reference Type}" in text or "{Title}" in text:
        blocks = re.split(r"\n\s*\n|(?=\{Reference Type\})", text)
        tagmap = {"title": ["Title"], "container": ["Journal", "Secondary Title", "Book Title"], "year": ["Year"],
                  "volume": ["Volume"], "issue": ["Issue"], "sp": ["Pages"], "doi": ["DOI"], "url": ["URL"],
                  "publisher": ["Publisher"], "place": ["Place Published"], "authors": ["Author"]}
        line = 1
        for b in blocks:
            f = {}
            for m in re.finditer(r"^\{([^}]+)\}:\s*(.*)$", b, re.M):
                f.setdefault(m.group(1).strip(), []).append(m.group(2).strip())
            if f.get("Title"):
                r = blank()
                ty = " ".join(f.get("Reference Type", [""]))
                r["type"] = "thesis" if re.search(r"Thesis|学位", ty) else "conference" if re.search(r"Conference|会议", ty) else "book" if re.search(r"^Book", ty) else "journal"
                recs.append(_finish_tagged(r, f, src, line, tagmap))
            line += b.count("\n") + 2
        return recs
    tagmap = {"title": ["T1"], "container": ["JF", "JO", "T2"], "year": ["YR", "FD"], "volume": ["VO"],
              "issue": ["IS"], "sp": ["SP"], "ep": ["OP"], "doi": ["DO"], "url": ["UL", "LK"], "publisher": ["PB"],
              "place": ["PP"], "authors": ["A1", "AU"]}
    f, start, ty = {}, 1, ""

    def flush():
        if f:
            r = blank()
            r["type"] = "thesis" if re.search(r"Thesis|Dissertation", ty) else "conference" if "Conference" in ty else "book" if ty.startswith("Book") else "journal"
            recs.append(_finish_tagged(r, f, src, start, tagmap))
    for n, ln in enumerate(text.splitlines(), 1):
        m = re.match(r"^([A-Z][A-Z0-9])\s(.*)$", ln.rstrip())
        if not m:
            continue
        tag, val = m.group(1), m.group(2)
        if tag == "RT":
            flush()
            f, ty, start = {}, val.strip(), n
            continue
        f.setdefault(tag, []).append(val.strip())
    flush()
    return recs


def parse_csl(items, src="library.json"):
    recs = []
    tymap = {"article-journal": "journal", "paper-conference": "conference", "book": "book", "chapter": "chapter",
             "thesis": "thesis", "report": "report", "webpage": "web", "post": "web", "dataset": "dataset",
             "patent": "patent", "standard": "standard", "article": "preprint", "manuscript": "other"}
    for i, it in enumerate(items, 1):
        if not isinstance(it, dict):
            continue
        r = blank()
        g = lambda *ks: next((clean(str(it[k] if not isinstance(it[k], list) else (it[k][0] if it[k] else ""))) for k in ks if it.get(k)), "")
        r["type"] = tymap.get(str(it.get("type", "")).lower(), str(it.get("type", "")) or "other")
        if r["type"] not in ("journal", "conference", "book", "chapter", "thesis", "report", "web", "dataset",
                             "patent", "standard", "preprint", "other", "newspaper"):
            r["type"] = {"article": "journal", "inproceedings": "conference"}.get(r["type"], "other")
        r["title"] = g("title")
        r["container"] = g("container-title", "journal", "container_title", "venue", "booktitle")
        iss = it.get("issued") or {}
        yr = ""
        if isinstance(iss, dict) and iss.get("date-parts"):
            yr = str(iss["date-parts"][0][0])
        r["year"] = yr or (re.search(r"\d{4}", g("year", "date", "issued")) or [""])[0] if (yr or g("year", "date", "issued")) else ""
        r["volume"], r["issue"], r["pages"] = g("volume"), g("issue", "number"), g("page", "pages")
        r["doi"], r["url"], r["publisher"] = norm_doi(g("DOI", "doi")), g("URL", "url"), g("publisher")
        r["key"] = g("id", "key", "citation-key", "citekey")
        au = it.get("author") or it.get("authors") or []
        if isinstance(au, str):
            r["authors"], r["et_al"] = split_authors(au)
        else:
            for a in au:
                if isinstance(a, dict):
                    if a.get("family"):
                        r["authors"].append({"family": a["family"], "given": a.get("given", "")})
                    elif a.get("literal") or a.get("name"):
                        r["authors"].append(split_name(a.get("literal") or a.get("name")))
                elif isinstance(a, str):
                    nm = split_name(a)
                    if nm:
                        r["authors"].append(nm)
        r["lang"] = "zh" if CJK_RE.search(r["title"]) else "en"
        r["src"], r["loc"] = src, "item %d" % i
        r["raw"] = str(it)[:400]
        if not r["title"] and (it.get("text") or it.get("raw") or it.get("reference")):
            continue
        recs.append(r)
    return recs


def parse_csv(text, src="library.csv"):
    rows = list(csv.DictReader(io.StringIO(text)))
    items = []
    for row in rows:
        low = {k.strip().lower(): v for k, v in row.items() if k}
        items.append({"title": low.get("title") or low.get("题名") or "", "author": low.get("author") or low.get("authors") or low.get("作者") or "",
                      "container-title": low.get("journal") or low.get("container") or low.get("source") or low.get("刊名") or "",
                      "year": low.get("year") or low.get("年") or "", "volume": low.get("volume") or "", "issue": low.get("issue") or "",
                      "page": low.get("pages") or low.get("page") or "", "DOI": low.get("doi") or "", "URL": low.get("url") or "",
                      "type": low.get("type") or "journal"})
    return parse_csl(items, src)


# ---------------------------------------------------------------- free-text reference strings

GBT_CODE = re.compile(r"\[(J|M|C|D|R|S|P|N|G|Z|A|CP|DB|DS|EB|EB/OL|J/OL|M/OL|C/OL|D/OL|R/OL|N/OL|DB/OL|Z/OL|S/OL)\]")
GBT_TYPES = {"J": "journal", "M": "book", "C": "conference", "D": "thesis", "R": "report", "S": "standard",
             "P": "patent", "N": "newspaper", "EB": "web", "DB": "dataset", "DS": "dataset", "Z": "other", "A": "chapter",
             "G": "book", "CP": "other"}
NUM_LEAD = re.compile(r"^\s*(?:\[(\d{1,4})\]|(\d{1,4})[.)]\s|(\d{1,4})\s+(?=[A-Z\u3400-\u9fff]))")


def parse_string(text, src="", loc="", n=None):
    raw = clean(text)
    r = blank()
    r["raw"], r["src"], r["loc"] = raw, src, loc
    m = NUM_LEAD.match(raw)
    if m:
        r["n"] = int(next(g for g in m.groups() if g))
        s = raw[m.end():].strip()
    else:
        s = raw
        if n is not None:
            r["n"] = n
    r["doi"] = find_doi(s)
    um = re.search(r"https?://\S+", s)
    if um and "doi.org" not in um.group(0):
        r["url"] = um.group(0).rstrip(".,;")
    am = re.search(r"arXiv[:\s]*(\d{4}\.\d{4,5}(?:v\d+)?)|arxiv\.org/abs/(\d{4}\.\d{4,5})", s, re.I)
    if am:
        r["arxiv"] = am.group(1) or am.group(2)
    pm = re.search(r"\bPMID:?\s*(\d{6,9})\b", s) or re.search(r"(?<=\s)(\d{7,9})\s*$", s.split("doi")[-1] if "doi" in s.lower() else "")
    if pm:
        r["pmid"] = pm.group(1)
    acc = re.search(r"(?:accessed|cited|引用日期)\s*[:：]?\s*([^\]\)]+)", s, re.I)
    if acc:
        r["accessed"] = clean(acc.group(1))
    core = re.sub(r"\s*(?:doi|DOI)[:：]?\s*10\.\S+.*$", "", s)
    core = re.sub(r"\s*https?://\S+", "", core)
    core = re.sub(r"\s*(?:PMID|PMCID)[:\s]*\S+", "", core).strip()
    core = re.sub(r"(?<=\.)\s*\d{7,9}\s*$", "", core).strip()
    gm = GBT_CODE.search(core)
    if gm:
        _parse_gbt(r, core, gm)
    elif re.search(r"\(\s*(\d{4}[a-z]?|n\.d\.)(?:,\s*[A-Za-z]+(?:\s\d{1,2})?)?\s*\)\.?", core[:400]):
        _parse_apa(r, core)
    elif re.search(r"[\"“][^\"”]{8,}[,，]?[\"”]", core):
        _parse_ieee(r, core)
    else:
        _parse_vancouver(r, core)
    _guess_type(r, s)
    if r["type"] in ("journal", "other") and (not r["volume"] or r["volume"] == r["year"]) and re.search(r"(?:^|[.\s])(?:In|见)\s*[:：]\s*\S", s):
        # "Title. In: Book title. Place: Publisher, Year: pages" = a chapter in an edited book, not a journal
        inm = re.search(r"(?:In|见)\s*[:：]\s*(.+?)\.\s*([^.:]{2,40})\s*[:：]\s*([^,，.]{2,60})[,，]", s)
        if inm:
            r["type"] = "chapter"
            if r["volume"] == r["year"]:
                r["volume"] = ""
            r["container"], r["place"], r["publisher"] = clean(inm.group(1)), clean(inm.group(2)), clean(inm.group(3))
    r["lang"] = "zh" if CJK_RE.search(r["title"] or raw) else "en"
    return r


def _vol_pages(r, seg):
    m = re.search(r"(\d{4})?\s*[A-Za-z]{0,3}\s*\d{0,2}\s*[;,]\s*(\d+(?:[-–]\d+)?)\s*(?:\(([^)]+)\))?\s*[:：]\s*([A-Za-z]?\d+[A-Za-z]?(?:\s*[-–—~]\s*[A-Za-z]?\d+)?|e\d+)", seg)
    if m:
        if m.group(1) and not r["year"]:
            r["year"] = m.group(1)
        r["volume"], r["issue"], r["pages"] = m.group(2), m.group(3) or "", re.sub(r"\s*[-—~]\s*", "–", m.group(4))
        return True
    m = re.search(r"(\d+)\s*\(([^)]+)\)\s*[:：,]\s*([A-Za-z]?\d+(?:\s*[-–—]\s*[A-Za-z]?\d+)?)", seg)
    if m:
        r["volume"], r["issue"], r["pages"] = m.group(1), m.group(2), re.sub(r"\s*[-—]\s*", "–", m.group(3))
        return True
    m = re.search(r"(?:19|20)\d{2}\s*;\s*(\d+)\s*(?:\(([^)]+)\))?\s*[:：]\s*([A-Za-z]{1,6}\d{2,8})\b", seg)
    if m:  # article number / e-locator, e.g. "<year>;<vol>: e<number>"
        r["volume"], r["issue"], r["pages"] = m.group(1), m.group(2) or "", m.group(3)
        return True
    m = re.search(r"(\d+)\s*[:：]\s*(\d+(?:\s*[-–—]\s*\d+)?)", seg)
    if m:
        r["volume"], r["pages"] = m.group(1), re.sub(r"\s*[-—]\s*", "–", m.group(2))
        return True
    m = re.search(r"(?:19|20)\d{2}\s*;\s*(\d+\s*[-–—]\s*\d+)\s*(?:\.|$)", seg)
    if m:  # pages without volume, e.g. "<year>; <first>–<last>."
        r["pages"] = re.sub(r"\s*[-—]\s*", "–", m.group(1))
        return True
    m = re.search(r"(?:19|20)\d{2}[^;]{0,12};\s*(\d+)(?:\(([^)]+)\))?\s*\.?\s*$", seg.strip())
    if m:
        r["volume"], r["issue"] = m.group(1), m.group(2) or ""
        return True
    m = re.search(r"\b(?:vol\.?|volume)\s*(\d+)", seg, re.I)
    if m:
        r["volume"] = m.group(1)
        n = re.search(r"\b(?:no\.?|issue)\s*(\w+)", seg, re.I)
        p = re.search(r"\bpp?\.?\s*(\d+(?:\s*[-–—]\s*\d+)?)", seg)
        r["issue"] = n.group(1) if n else ""
        r["pages"] = re.sub(r"\s*[-—]\s*", "–", p.group(1)) if p else ""
        return True
    return False


def _year(r, s):
    if not r["year"]:
        ys = re.findall(r"(?<!\d)(1[89]\d{2}|20\d{2})(?!\d)", s)
        if ys:
            r["year"] = ys[0]


def _parse_gbt(r, core, gm):
    head, tail = core[:gm.start()], core[gm.end():]
    code = gm.group(1).split("/")[0]
    r["type"] = GBT_TYPES.get(code, "other")
    if "/OL" in gm.group(1) and code == "EB":
        r["type"] = "web"
    # head = 'AUTHORS. Title' ; Chinese full stop allowed
    hm = re.match(r"^(.*?[^A-Z\s][.．。]|.*?\b[A-Z]{1,3}[.．。])\s*(.+)$", head)
    if hm:
        au, title = hm.group(1).rstrip(".．。"), hm.group(2)
    else:
        au, title = "", head
    if "//" in title:
        title = title.split("//")[0]
    r["title"] = clean(title.rstrip(".．。"))
    r["authors"], r["et_al"] = split_authors(au) if au else ([], False)
    tail = tail.lstrip(".．。 ")
    if code == "C" and "//" in core[gm.end():]:
        tail = tail.split("//", 1)[1]
    cm = re.match(r"^([^,，0-9]+?)\s*[,，]\s*(.*)$", tail)
    if cm:
        r["container"], rest = clean(cm.group(1)), cm.group(2)
    else:
        rest = tail
    if code in ("M", "D", "R", "S") and ":" in tail:
        pm = re.match(r"^([^:：]+)[:：]\s*([^,，]+)[,，]\s*(\d{4})", tail)
        if pm:
            r["place"], r["publisher"], r["year"] = clean(pm.group(1)), clean(pm.group(2)), pm.group(3)
            r["container"] = ""
    ym = re.match(r"\s*(\d{4})\s*[,，]?\s*(.*)$", rest)
    if ym:
        r["year"] = r["year"] or ym.group(1)
        seg = ym.group(2)
        m = re.match(r"(\d+)?\s*(?:\(([^)]+)\))?\s*[:：]?\s*([A-Za-z]?\d+(?:\s*[-–—~]\s*[A-Za-z]?\d+)?)?", seg)
        if m:
            r["volume"], r["issue"] = m.group(1) or "", m.group(2) or ""
            r["pages"] = re.sub(r"\s*[-—~]\s*", "–", m.group(3) or "")
    _year(r, core)


def _parse_apa(r, core):
    m = re.search(r"\(\s*(\d{4}[a-z]?|n\.d\.)(?:,\s*[A-Za-z]+(?:\s\d{1,2})?)?\s*\)\.?", core)
    au, rest = core[:m.start()], core[m.end():].strip()
    r["year"] = m.group(1)[:4] if m.group(1)[0].isdigit() else ""
    r["authors"], r["et_al"] = split_authors(au)
    tm = re.match(r"^(.+?[.?!])\s+(?=[A-Z\u3400-\u9fff])(.*)$", rest)
    if tm:
        r["title"], rest = clean(tm.group(1).rstrip(".")), tm.group(2)
    else:
        r["title"], rest = clean(rest.rstrip(".")), ""
    if rest:
        cm = re.match(r"^([^,]+?)(?:,\s*(.*))?$", rest)
        if cm:
            r["container"] = clean(cm.group(1).rstrip("."))
            seg = cm.group(2) or ""
            vm = re.match(r"(\d+)\s*(?:\(([^)]+)\))?\s*,?\s*(?:pp?\.\s*)?([A-Za-z]?\d+(?:\s*[-–—]\s*[A-Za-z]?\d+)?)?", seg)
            if vm:
                r["volume"], r["issue"] = vm.group(1), vm.group(2) or ""
                r["pages"] = re.sub(r"\s*[-—]\s*", "–", vm.group(3) or "")
            if re.search(r"\bIn\b.*\(Eds?\.\)", rest):
                r["type"] = "chapter"


def _parse_ieee(r, core):
    m = re.search(r"[\"“]([^\"”]{8,}?)[,，]?[\"”]", core)
    r["authors"], r["et_al"] = split_authors(core[:m.start()].rstrip(", "))
    r["title"] = clean(m.group(1))
    rest = core[m.end():].strip(" ,")
    cm = re.match(r"^(?:in\s+)?([^,]+)", rest)
    if cm:
        r["container"] = clean(cm.group(1))
    _vol_pages(r, rest)
    _year(r, rest)


def _vsplit(core):
    out, last = [], 0
    for m in re.finditer(r"[.?!。]\s+|。", core):
        out.append(core[last:m.end()].strip())
        last = m.end()
    out.append(core[last:].strip())
    return [x for x in out if x]


def _parse_vancouver(r, core):
    segs = _vsplit(core)
    if not segs:
        return
    first = segs[0]
    looks_auth = bool(re.match(r"^((?:[a-z]+\s)*[A-Z\u00c0-\u024f][\w'’\-\u00c0-\u024f]+(?:\s[\w'’\-\u00c0-\u024f]+)*\s[A-Za-z]{1,3}(?:,\s|\.?$|,?\s*et al))", first)) or \
        bool(re.match(r"^[\u3400-\u9fff]{2,4}(?:[,，、]|\.|$)", first))
    corp = (not looks_auth and len(segs) >= 3 and len(first.rstrip(".").split()) <= 5 and not re.search(r"\d", first)
            and all(w[:1].isupper() or w in ("of", "and", "&", "for", "the") for w in first.rstrip(".").split()))
    if corp:
        r["authors"] = [{"literal": first.rstrip(".")}]
        segs = segs[1:]
        first = segs[0]
        r["title"] = clean(first.rstrip(".。"))
        rest = segs[1:]
    elif looks_auth and len(segs) >= 2:
        r["authors"], r["et_al"] = split_authors(first.rstrip(".。"))
        r["title"] = clean(segs[1].rstrip(".。"))
        rest = segs[2:]
    else:
        r["title"] = clean(first.rstrip(".。"))
        rest = segs[1:]
    joined = " ".join(rest)
    cont = []
    for sg in rest:
        if re.match(r"^(?:19|20)\d{2}\b", sg) or re.search(r"\d+\s*\(|\d+\s*[:;]|\bvol\.|\bpp\.", sg):
            head = re.split(r"[.;,]?\s*(?:19|20)\d{2}\b|\s\d+\s*\(|\s\d+\s*[:;]", sg)[0].strip()
            if head and not re.match(r"^(?:19|20)\d{2}", sg):
                cont.append(head.rstrip("."))
            break
        cont.append(sg.rstrip("."))
        if len(cont) >= 3:
            break
    jl = lambda x: len(x.split()) <= 8 and all(w[:1].isupper() or w.lower() in ("of", "and", "&", "the", "in", "for", "de", "la") for w in x.split() if w)
    if len(cont) >= 2 and jl(cont[-1]) and not jl(cont[0]) and not cont[0].startswith("In:"):
        r["title"] = clean(r["title"] + ". " + " ".join(cont[:-1]))
        cont = cont[-1:]
    r["container"] = clean(" ".join(cont)) if cont else ""
    pm = re.search(r"(?:^|\.\s)([A-Z][^.:;]{1,60}?):\s*([^;:.]{2,90});\s*((?:19|20)\d{2})", joined)
    if pm and not re.search(r"\d+\s*\(|;\s*\d+\s*:", joined[:pm.start() + 1]):
        r["place"], r["publisher"], r["year"] = clean(pm.group(1)), clean(pm.group(2)), pm.group(3)
        inm = re.search(r"In:\s*(.+?)(?:,?\s*(?:editors?|eds?)\.)\s*(.+?)\.\s", joined)
        if inm:
            r["editors"], r["container"], r["type"] = clean(inm.group(1)), clean(inm.group(2)), "chapter"
        elif r["container"] and (r["container"] in pm.group(0) or pm.group(1) in r["container"]):
            r["container"] = ""
        if r.get("type") != "chapter":
            r["type"] = "book" if re.search(r"Press|Springer|Wiley|Elsevier|Publish|出版社", r["publisher"]) else "report"
        pg = re.search(r"\bp{1,2}\.\s*(\d+\s*[-–]\s*\d+)", joined)
        if pg:
            r["pages"] = re.sub(r"\s*[-–]\s*", "–", pg.group(1))
        _year(r, joined)
        return
    _vol_pages(r, joined)
    _year(r, joined or core)
    if r["container"] and re.match(r"^(?:19|20)\d{2}", r["container"]):
        r["container"] = ""


def _guess_type(r, s):
    if r["type"] and r["type"] != "other":
        return
    if r["arxiv"] or re.search(r"rxiv\b|\b(SSRN|Research Square|preprint|Preprints)\b|预印本", s, re.I):
        r["type"] = "preprint"
    elif re.search(r"Proceedings|Proc\.|Conference|Symposium|Workshop|Congress|会议|论文集", s):
        r["type"] = "conference"
    elif re.search(r"\b(?:Ph\.?D\.?|Master'?s?)\b.*(?:thesis|dissertation)|Thesis|Dissertation|学位论文|博士|硕士", s, re.I):
        r["type"] = "thesis"
    elif re.search(r"\b(?:ASTM|ISO|IEC|GB/T|GB|DIN|EN)\s?[A-Z]?\d", s) or re.search(r"Standard (?:Test|Practice|Specification)", s):
        r["type"] = "standard"
    elif re.search(r"\bPatent\b|专利", s):
        r["type"] = "patent"
    elif r["volume"] or r["pages"] and r["container"] or (r["container"] and r["doi"] and not r["publisher"]
                                                             and not re.search(r"\[Internet\]|Available", s)):
        r["type"] = "journal"
    elif re.search(r"\[Internet\]|Available(?: from)?:|Retrieved from|\[EB/OL\]|accessed", s, re.I) or r["url"]:
        r["type"] = "web"
    elif re.search(r"Press|Publishers?|Springer|Wiley|Elsevier|出版社|\bed\.|\bEds?\.", s) and not r["volume"]:
        r["type"] = "book"
    elif re.search(r"\bReport\b|Technical (?:Note|Report)|White Paper|报告", s, re.I):
        r["type"] = "report"
    else:
        r["type"] = "other"


def parse_reference_block(text, src, loc_prefix="line"):
    """A plain text file / paragraph holding a numbered or line-separated reference list."""
    lines = [ln for ln in text.splitlines()]
    items, cur, start = [], [], 1
    for i, ln in enumerate(lines, 1):
        if not ln.strip():
            if cur:
                items.append((start, " ".join(cur)))
                cur = []
            continue
        if NUM_LEAD.match(ln) and cur:
            items.append((start, " ".join(cur)))
            cur = []
        if not cur:
            start = i
        cur.append(ln.strip())
    if cur:
        items.append((start, " ".join(cur)))
    recs = []
    for k, (ln, s) in enumerate(items, 1):
        if len(s) < 15:
            continue
        recs.append(parse_string(s, src, "%s %d" % (loc_prefix, ln)))
    return recs


def sniff_and_parse(text, src):
    """Pick the right parser for a library file's content. Returns (format, records)."""
    t = text.lstrip("\ufeff")
    if re.search(r"^\s*@\w+\s*\{", t, re.M):
        return "bibtex", parse_bibtex(t, src)
    if re.search(r"^TY\s{1,2}-", t, re.M):
        return "ris", parse_ris(t, src)
    if re.search(r"^%0\s", t, re.M):
        return "endnote", parse_endnote(t, src)
    if re.search(r"^RT\s", t, re.M) or "{Reference Type}" in t:
        return "refworks", parse_refworks(t, src)
    return "text", parse_reference_block(t, src)
