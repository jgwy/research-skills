"""srclib: shared stdlib helpers for source-bound literature search skills.

Reads whatever the case supplies under /input (Crossref / EuropePMC / OpenAlex / Semantic Scholar / PubMed-style
JSON responses, RIS, BibTeX, CSV, JATS/XML, PDF, text) and normalises bibliographic records so that matching,
deduplication, query checks and coverage counts are computed by code, not by eye.

Paths can be overridden for local testing: SK_INPUT (default /input), SK_WORK (/app/work), SK_OUTPUT (/app/output).
"""
import csv
import difflib
import io
import json
import os
import re
import subprocess
import sys
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import runlog as RL  # noqa: E402

INPUT = os.environ.get("SK_INPUT", "/input")
WORK = os.environ.get("SK_WORK", "/app/work")
OUTPUT = os.environ.get("SK_OUTPUT", "/app/output")
KIT_VERSION = "srclib 1.1.0"


# ----------------------------------------------------------------------------- io
def load_json(path, default=None):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, obj):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def read_text(path, limit=None):
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            with open(path, encoding=enc) as f:
                return f.read(limit) if limit else f.read()
        except UnicodeDecodeError:
            continue
        except Exception:
            return ""
    return ""


def has_mojibake(s):
    return bool(s) and ("�" in s or re.search(r"Ã.|â€|Â\s", s) is not None)


def case_json():
    return load_json(os.path.join(INPUT, "case.json"), {}) or {}


def rel(path):
    try:
        return os.path.relpath(path, INPUT) if path.startswith(INPUT) else path
    except Exception:
        return path


def list_input():
    out = []
    for root, dirs, files in os.walk(INPUT):
        dirs.sort()
        for fn in sorted(files):
            p = os.path.join(root, fn)
            try:
                size = os.path.getsize(p)
            except OSError:
                size = -1
            out.append((p, size))
    return out


# ----------------------------------------------------------------------------- normalisation
_TRANS = {"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-", "−": "-", " ": " ",
          "ﬁ": "fi", "ﬂ": "fl", "­": ""}


def norm_ws(s):
    s = unicodedata.normalize("NFKC", str(s or ""))
    for a, b in _TRANS.items():
        s = s.replace(a, b)
    return re.sub(r"\s+", " ", s).strip()


def strip_tags(s):
    return norm_ws(re.sub(r"<[^>]+>", " ", str(s or "")))


def fold(s):
    """lowercase, strip accents (keeps CJK), collapse punctuation -> single spaces."""
    s = unicodedata.normalize("NFKD", norm_ws(s).lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^0-9a-z぀-ヿ一-鿿가-힯]+", " ", s).strip()


def norm_title(s):
    return fold(strip_tags(s))


def norm_doi(s):
    if not s:
        return ""
    s = str(s).strip().lower()
    s = re.sub(r"^(https?://)?(dx\.)?doi\.org/", "", s)
    s = re.sub(r"^doi:\s*", "", s)
    s = s.strip().rstrip(".,;")
    while s and s[-1] in ")]" and s.count(s[-1]) > s.count("(" if s[-1] == ")" else "["):
        s = s[:-1].rstrip(".,;")
    return s if re.match(r"^10\.\d{4,9}/\S+$", s) else ""


def doi_is_malformed(s):
    return bool(s) and not norm_doi(s)


def first_int(s):
    m = re.search(r"(1[6-9]\d\d|20\d\d)", str(s or ""))
    return int(m.group(1)) if m else None


def title_sim(a, b):
    a, b = norm_title(a), norm_title(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    ta, tb = set(a.split()), set(b.split())
    jac = len(ta & tb) / max(1, len(ta | tb))
    seq = difflib.SequenceMatcher(None, a, b).ratio()
    return round(max(jac, seq), 3)


def family(name):
    name = norm_ws(name)
    if not name:
        return ""
    if "," in name:
        return fold(name.split(",")[0])
    parts = name.split()
    # "Smith J" / "Smith JA" (EuropePMC authorString) -> Smith ; "John Smith" -> Smith
    if len(parts) >= 2 and re.fullmatch(r"[A-Z]{1,3}\.?", parts[-1]):
        return fold(parts[0])
    return fold(parts[-1])


# ----------------------------------------------------------------------------- record extraction
def _jats(s):
    return strip_tags(s) if s else ""


def _year_from_parts(obj):
    for k in ("issued", "published", "published-print", "published-online", "created"):
        dp = (obj.get(k) or {}).get("date-parts") if isinstance(obj.get(k), dict) else None
        if dp and dp[0] and dp[0][0]:
            try:
                return int(dp[0][0])
            except Exception:
                pass
    return None


def rec_crossref(m):
    title = m.get("title")
    title = title[0] if isinstance(title, list) and title else (title or "")
    authors = []
    for a in m.get("author") or []:
        if isinstance(a, dict):
            authors.append(norm_ws(" ".join(x for x in (a.get("given"), a.get("family")) if x) or a.get("name", "")))
    ct = m.get("container-title")
    ct = ct[0] if isinstance(ct, list) and ct else (ct or "")
    upd = []
    for u in m.get("update-to") or []:
        upd.append({"type": u.get("type"), "doi": norm_doi(u.get("DOI"))})
    rel_ = {}
    for k, v in (m.get("relation") or {}).items():
        rel_[k] = [norm_doi(x.get("id")) or x.get("id") for x in v if isinstance(x, dict)]
    return {
        "doi": norm_doi(m.get("DOI")), "doi_raw": m.get("DOI") or "", "title": norm_ws(strip_tags(title)),
        "subtitle": norm_ws(" ".join(m.get("subtitle") or [])) if isinstance(m.get("subtitle"), list) else "",
        "authors": authors, "year": _year_from_parts(m), "venue": norm_ws(ct), "abstract": _jats(m.get("abstract")),
        "type": m.get("type") or "", "language": m.get("language") or "", "publisher": m.get("publisher") or "",
        "keywords": m.get("subject") or [], "update_to": upd, "relation": rel_,
        "is_referenced_by_count": m.get("is-referenced-by-count"), "n_references": m.get("references-count"),
        "references": m.get("reference") or [], "source_db": "crossref",
    }


def rec_crossref_ref(r):
    return {
        "doi": norm_doi(r.get("DOI")), "doi_raw": r.get("DOI") or "",
        "title": norm_ws(r.get("article-title") or r.get("volume-title") or ""),
        "authors": [r.get("author")] if r.get("author") else [], "year": first_int(r.get("year")),
        "venue": norm_ws(r.get("journal-title") or r.get("series-title") or ""), "abstract": "",
        "unstructured": norm_ws(r.get("unstructured") or ""), "ref_key": r.get("key") or "",
        "source_db": "crossref-reference",
    }


def rec_epmc(r):
    venue = r.get("journalTitle") or ((r.get("journalInfo") or {}).get("journal") or {}).get("title") or ""
    au = r.get("authorString") or ""
    authors = [norm_ws(x) for x in re.split(r",\s*", au.rstrip(".")) if x.strip()] if au else []
    if not authors and isinstance(r.get("authorList"), dict):
        authors = [a.get("fullName", "") for a in r["authorList"].get("author", []) if isinstance(a, dict)]
    kw = r.get("keywordList", {}).get("keyword", []) if isinstance(r.get("keywordList"), dict) else []
    mesh = []
    if isinstance(r.get("meshHeadingList"), dict):
        mesh = [x.get("descriptorName", "") for x in r["meshHeadingList"].get("meshHeading", []) if isinstance(x, dict)]
    ptypes = r.get("pubTypeList", {}).get("pubType", []) if isinstance(r.get("pubTypeList"), dict) else []
    return {
        "doi": norm_doi(r.get("doi")), "doi_raw": r.get("doi") or "", "pmid": str(r.get("pmid") or ""),
        "pmcid": str(r.get("pmcid") or ""), "epmc_id": f"{r.get('source', '')}:{r.get('id', '')}",
        "title": norm_ws(strip_tags(r.get("title") or "")), "authors": authors,
        "year": first_int(r.get("pubYear") or r.get("firstPublicationDate")), "venue": norm_ws(venue),
        "abstract": _jats(r.get("abstractText")), "language": r.get("language") or "",
        "type": ";".join(ptypes) if isinstance(ptypes, list) else str(ptypes), "keywords": kw + mesh,
        "source_db": "europepmc", "epmc_source": r.get("source") or "",
    }


def rec_openalex(r):
    inv = r.get("abstract_inverted_index") or {}
    abstract = ""
    if isinstance(inv, dict) and inv:
        pos = []
        for w, idx in inv.items():
            for i in idx:
                pos.append((i, w))
        abstract = " ".join(w for _, w in sorted(pos))
    authors = [((a.get("author") or {}).get("display_name") or "") for a in r.get("authorships") or []]
    venue = ((r.get("primary_location") or {}).get("source") or {}).get("display_name") or ""
    return {"doi": norm_doi(r.get("doi")), "doi_raw": r.get("doi") or "", "openalex_id": r.get("id") or "",
            "title": norm_ws(r.get("title") or r.get("display_name") or ""), "authors": authors,
            "year": r.get("publication_year"), "venue": venue, "abstract": abstract, "type": r.get("type") or "",
            "language": r.get("language") or "", "source_db": "openalex"}


_TITLE_KEYS = ("title", "Title", "TI", "T1", "article-title", "articleTitle", "display_name", "ArticleTitle",
               "paper_title", "name_title", "标题", "题名")


def rec_generic(d):
    def g(*keys):
        for k in keys:
            if k in d and d[k] not in (None, "", []):
                return d[k]
        return None
    title = g(*_TITLE_KEYS) or ""
    if isinstance(title, list):
        title = title[0] if title else ""
    authors = g("authors", "author", "AU", "Authors", "authorString", "creators", "作者") or []
    if isinstance(authors, str):
        authors = [a.strip() for a in re.split(r";|\band\b|,\s(?=[A-Z][a-z])", authors) if a.strip()]
    elif isinstance(authors, list):
        authors = [a if isinstance(a, str) else norm_ws(" ".join(str(a.get(k, "")) for k in ("given", "family", "name")))
                   for a in authors]
    ids = d.get("ids") or d.get("identifiers") or {}
    doi = g("doi", "DOI", "DO") or (ids.get("doi") if isinstance(ids, dict) else None) or ""
    return {"doi": norm_doi(doi), "doi_raw": doi if isinstance(doi, str) else "",
            "pmid": str(g("pmid", "PMID") or (ids.get("pmid") if isinstance(ids, dict) else "") or ""),
            "title": norm_ws(strip_tags(str(title))), "authors": [norm_ws(a) for a in authors if a],
            "year": first_int(g("year", "Year", "PY", "pubYear", "publication_year", "date", "issued", "年份")),
            "venue": norm_ws(str(g("journal", "venue", "container_title", "journalTitle", "JO", "T2", "source") or "")),
            "abstract": norm_ws(strip_tags(str(g("abstract", "Abstract", "AB", "abstractText", "摘要") or ""))),
            "language": str(g("language", "lang", "LA") or ""), "type": str(g("type", "TY", "publication_type") or ""),
            "keywords": g("keywords", "KW", "subject") or [], "source_db": str(g("database", "db", "source_db") or ""),
            "native_id": str(g("id", "record_id", "rec_id", "ID", "key", "uid", "item_id") or ""),
            "note": norm_ws(str(g("note", "notes", "comment", "comments", "remark", "status_note", "备注") or ""))}


def _detect_json(obj):
    if isinstance(obj, dict):
        if obj.get("message-type") in ("work", "work-list") or ("message" in obj and isinstance(obj["message"], dict)
                                                               and ("DOI" in obj["message"] or "items" in obj["message"])):
            return "crossref"
        if "resultList" in obj or "hitCount" in obj:
            return "europepmc"
        if "results" in obj and isinstance(obj["results"], list) and obj["results"] and isinstance(obj["results"][0], dict) \
                and ("openalex" in str(obj["results"][0].get("id", "")) or "authorships" in obj["results"][0]):
            return "openalex"
        if "authorships" in obj or "openalex.org" in str(obj.get("id", "")):
            return "openalex-single"
        if "DOI" in obj and ("title" in obj and isinstance(obj.get("title"), list)):
            return "crossref-bare"
    return "generic"


def query_info(obj, fmt):
    """What query produced this response (if the response says)."""
    info = {}
    if fmt == "crossref" and isinstance(obj.get("message"), dict):
        m = obj["message"]
        q = m.get("query") or {}
        info = {"query": q.get("search-terms"), "total": m.get("total-results"), "start": q.get("start-index"),
                "rows": m.get("items-per-page")}
    elif fmt == "europepmc":
        rq = obj.get("request") or {}
        info = {"query": rq.get("queryString") or rq.get("query"), "total": obj.get("hitCount"),
                "page_size": rq.get("pageSize"), "result_type": rq.get("resultType"),
                "next_cursor": obj.get("nextCursorMark")}
    elif fmt == "openalex":
        meta = obj.get("meta") or {}
        info = {"total": meta.get("count")}
    for k in ("query", "query_string", "search_query", "q", "filter", "filters", "date", "retrieved", "retrieved_at",
              "fetched_at", "source", "database", "endpoint", "url", "request_url", "status", "http_status", "error",
              "iteration", "round", "fields"):
        if isinstance(obj, dict) and k in obj and k not in info and not isinstance(obj[k], (list,)) and k != "message":
            v = obj[k]
            if isinstance(v, (str, int, float)) or (isinstance(v, dict) and len(json.dumps(v)) < 600):
                info[k] = v
    return {k: v for k, v in info.items() if v not in (None, "", {})}


def _walk_generic(obj, path, out, depth=0):
    if depth > 6:
        return
    if isinstance(obj, dict):
        tk = next((k for k in _TITLE_KEYS if isinstance(obj.get(k), (str, list)) and obj.get(k)), None)
        if tk and any(k in obj for k in ("doi", "DOI", "year", "authors", "author", "pmid", "abstract", "journal",
                                          "pubYear", "AU", "PY", "venue", "id", "record_id")):
            out.append((path, obj))
            return
        for k, v in obj.items():
            _walk_generic(v, f"{path}.{k}", out, depth + 1)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _walk_generic(v, f"{path}[{i}]", out, depth + 1)


_WRAP_KEYS = ("response", "body", "data", "payload", "result", "content", "raw", "json")


def _url_info(url):
    """source / query / page size / sort from a saved request URL."""
    from urllib.parse import urlparse, parse_qs
    try:
        u = urlparse(str(url))
    except Exception:
        return {}
    host, qs = u.netloc.lower(), parse_qs(u.query)
    src = ("europepmc" if "europepmc" in host or "ebi.ac.uk" in host else "crossref" if "crossref" in host else
           "openalex" if "openalex" in host else "semanticscholar" if "semanticscholar" in host else
           "pubmed" if "ncbi" in host else host)
    info = {"source": src, "url": str(url)}
    for k in ("query", "query.bibliographic", "query.title", "query.author", "search", "term", "q", "filter"):
        if k in qs:
            info.setdefault("query", qs[k][0])
            info["query_param"] = k
            break
    for k in ("pageSize", "rows", "per-page", "per_page", "retmax", "limit"):
        if k in qs:
            info["page_size"] = qs[k][0]
    for k in ("sort", "sort_by", "order"):
        if k in qs:
            info["sort"] = qs[k][0]
    for k in ("filter", "from-pub-date", "until-pub-date", "mindate", "maxdate"):
        if k in qs and k != info.get("query_param"):
            info["filter"] = qs[k][0]
    return info


def unwrap(obj):
    """saved HTTP response kept inside another JSON object -> (inner, wrapper_info)."""
    if not isinstance(obj, dict) or _detect_json(obj) != "generic":
        return obj, {}
    for k in _WRAP_KEYS:
        v = obj.get(k)
        if isinstance(v, str) and v.strip().startswith(("{", "[")):
            try:
                v = json.loads(v)
            except Exception:
                pass
        if isinstance(v, (dict, list)) and (_detect_json(v) != "generic" or k == "response"):
            info = {}
            rq = obj.get("request") if isinstance(obj.get("request"), dict) else {}
            url = rq.get("url") or obj.get("url") or obj.get("request_url")
            if url:
                info.update(_url_info(url))
            for kk in ("retrieved_at", "fetched_at", "retrieved", "date", "method"):
                if rq.get(kk) or obj.get(kk):
                    info[kk] = rq.get(kk) or obj.get(kk)
            for kk in ("http_status", "status", "error"):
                if obj.get(kk) not in (None, ""):
                    info[kk] = obj.get(kk)
            return v, dict(info, wrapper_key=k)
    rq = obj.get("request") if isinstance(obj.get("request"), dict) else {}
    if rq.get("url") or obj.get("url"):   # wrapper without a usable body (timeout / error)
        info = _url_info(rq.get("url") or obj.get("url"))
        for kk in ("http_status", "status", "error", "retrieved_at"):
            if obj.get(kk) not in (None, "") or rq.get(kk):
                info[kk] = obj.get(kk) if obj.get(kk) not in (None, "") else rq.get(kk)
        info["no_body"] = True
        return {}, info
    return obj, {}


def records_from_json(path, obj):
    """-> (fmt, query_info, [record])  every record carries source_file + locator (JSON path). A response
    stored inside another object is unwrapped; a saved request URL gives source and query."""
    inner, winfo = unwrap(obj)
    if winfo:
        fmt, qi, recs = records_from_json(path, inner) if inner else ("generic", {}, [])
        pre = winfo.get("wrapper_key", "")
        for r in recs:
            r["locator"] = f"{pre}.{r['locator']}" if pre and r.get("locator") and r["locator"] != "$" else (pre or r.get("locator"))
            if r.get("source_db") in (None, "", "generic") and winfo.get("source"):
                r["source_db"] = winfo["source"]
        merged = dict(winfo)
        merged.update({k: v for k, v in qi.items() if v not in (None, "")})
        if winfo.get("query"):
            merged["query"] = winfo["query"]   # the query actually sent (URL) wins over the echo
        merged.pop("wrapper_key", None)
        return (fmt if fmt != "generic" else (winfo.get("source") or "generic")), merged, recs
    fmt = _detect_json(obj)
    recs = []
    if fmt == "crossref":
        m = obj["message"]
        if "items" in m:
            for i, it in enumerate(m.get("items") or []):
                r = rec_crossref(it)
                r["locator"] = f"message.items[{i}]"
                r["rank"] = i + 1
                recs.append(r)
        else:
            r = rec_crossref(m)
            r["locator"] = "message"
            recs.append(r)
    elif fmt == "crossref-bare":
        r = rec_crossref(obj)
        r["locator"] = "$"
        recs.append(r)
    elif fmt == "europepmc":
        res = ((obj.get("resultList") or {}).get("result")) or []
        if not res and obj.get("result"):
            res = [obj["result"]] if isinstance(obj["result"], dict) else obj["result"]
        for i, it in enumerate(res):
            r = rec_epmc(it)
            r["locator"] = f"resultList.result[{i}]"
            r["rank"] = i + 1
            recs.append(r)
    elif fmt in ("openalex", "openalex-single"):
        items = obj["results"] if fmt == "openalex" else [obj]
        for i, it in enumerate(items):
            r = rec_openalex(it)
            r["locator"] = f"results[{i}]" if fmt == "openalex" else "$"
            r["rank"] = i + 1
            recs.append(r)
    else:
        found = []
        _walk_generic(obj, "$", found)
        for i, (p, d) in enumerate(found):
            r = rec_generic(d)
            r["locator"] = p
            r["raw_keys"] = sorted(d.keys())[:25]
            recs.append(r)
    for r in recs:
        r["source_file"] = rel(path)
    return fmt, query_info(obj, fmt), recs


def parse_ris(text, path):
    recs, cur = [], {}
    for line in text.splitlines():
        m = re.match(r"^([A-Z][A-Z0-9])  - ?(.*)$", line)
        if not m:
            continue
        tag, val = m.group(1), m.group(2).strip()
        if tag == "ER":
            if cur:
                recs.append(cur)
            cur = {}
            continue
        cur.setdefault(tag, []).append(val)
    if cur:
        recs.append(cur)
    out = []
    for i, c in enumerate(recs):
        g = lambda *ks: next((c[k][0] for k in ks if c.get(k)), "")
        out.append({"doi": norm_doi(g("DO")), "doi_raw": g("DO"), "title": norm_ws(g("TI", "T1")),
                    "authors": c.get("AU", []) + c.get("A1", []), "year": first_int(g("PY", "Y1", "DA")),
                    "venue": norm_ws(g("JO", "T2", "JF")), "abstract": norm_ws(g("AB", "N2")),
                    "language": g("LA"), "type": g("TY"), "keywords": c.get("KW", []), "pmid": g("AN") if "pubmed" in g("DB").lower() else "",
                    "native_id": g("ID", "AN"), "source_db": g("DB") or "ris", "source_file": rel(path),
                    "locator": f"ris record {i + 1}"})
    return out


def parse_bib(text, path):
    out = []
    for i, m in enumerate(re.finditer(r"@(\w+)\s*\{\s*([^,]*),(.*?)\n\}", text, re.S)):
        body = m.group(3)
        f = {k.lower(): norm_ws(v.strip("{}\" ")) for k, v in re.findall(r"(\w+)\s*=\s*(\{(?:[^{}]|\{[^{}]*\})*\}|\"[^\"]*\"|\d+)", body)}
        out.append({"doi": norm_doi(f.get("doi")), "doi_raw": f.get("doi", ""), "title": f.get("title", "").replace("{", "").replace("}", ""),
                    "authors": [a.strip() for a in f.get("author", "").split(" and ") if a.strip()],
                    "year": first_int(f.get("year")), "venue": f.get("journal", f.get("booktitle", "")),
                    "abstract": f.get("abstract", ""), "language": f.get("language", ""), "type": m.group(1),
                    "native_id": m.group(2).strip(), "source_db": "bibtex", "source_file": rel(path),
                    "locator": f"bib entry {m.group(2).strip()}"})
    return out


def parse_csv(text, path):
    try:
        dialect = csv.Sniffer().sniff(text[:4000], delimiters=",\t;")
    except Exception:
        dialect = csv.excel
    rows = list(csv.DictReader(io.StringIO(text), dialect=dialect))
    out = []
    if not rows or not any(k and k.strip().lower() in [t.lower() for t in _TITLE_KEYS] for k in rows[0].keys()):
        return out
    for i, row in enumerate(rows):
        row = {(k or "").strip(): v for k, v in row.items()}
        r = rec_generic(row)
        r.update({"source_file": rel(path), "locator": f"row {i + 2}"})
        out.append(r)
    return out


def _words_to_text(words, width):
    """words: [(x0, y0, x1, y1, text)] of one page -> reading-order text. Two-column pages (patent facsimiles,
    journal pages) are read left column then right column; gutter line numbers (5, 10, 15 ...) are dropped and a
    word that fuses a gutter number with column text (e.g. "157" = gutter line 15 + claim "7") is split."""
    if not words:
        return ""
    mid = width / 2.0
    gut = width * 0.03
    fixed = []
    for (x0, y0, x1, y1, t) in words:
        if x0 < mid < x1 and re.fullmatch(r"\d{2,4}", t):
            m = re.match(r"^(5|10|15|20|25|30|35|40|45|50|55|60|65)(\d+)$", t)
            if m:   # fused gutter number + right-column token
                fixed.append((mid + 1, y0, x1, y1, m.group(2)))
                continue
        if re.fullmatch(r"(5|10|15|20|25|30|35|40|45|50|55|60|65)", t) and abs((x0 + x1) / 2 - mid) < gut:
            nxt = [w for w in words if abs(w[1] - y0) < 3 and 0 <= w[0] - x1 < 14]
            if not any(w[4].startswith(".") for w in nxt):
                continue  # gutter line number (a claim number is followed by ".")
        fixed.append((x0, y0, x1, y1, t))
    straddle = sum(1 for w in fixed if w[0] < mid - 2 and w[2] > mid + 2)
    left = sum(1 for w in fixed if w[2] <= mid + 2)
    right = sum(1 for w in fixed if w[0] >= mid - 2)
    two_col = left > 20 and right > 20 and straddle <= max(2, 0.04 * len(fixed))
    cols = [[w for w in fixed if (w[0] + w[2]) / 2 < mid], [w for w in fixed if (w[0] + w[2]) / 2 >= mid]] if two_col else [fixed]
    out = []
    for col in cols:
        col = sorted(col, key=lambda w: (round(w[1] / 4.0), w[0]))
        lines, cur, cy = [], [], None
        for w in sorted(col, key=lambda w: (w[1], w[0])):
            h = max(4.0, (w[3] - w[1]) * 0.6)
            if cy is None or abs(w[1] - cy) > h:
                if cur:
                    lines.append(cur)
                cur, cy = [w], w[1]
            else:
                cur.append(w)
        if cur:
            lines.append(cur)
        for ln in lines:
            out.append(" ".join(w[4] for w in sorted(ln, key=lambda w: w[0])))
        out.append("")
    return tidy_tokens("\n".join(out))


def tidy_tokens(t):
    """re-join tokenised OCR text: '( 1 ) Word . 2 / 3' -> '(1) Word. 2/3'."""
    t = re.sub(r"\(\s+", "(", t)
    t = re.sub(r"\s+\)", ")", t)
    t = re.sub(r"[ \t]+([,.;:])", r"\1", t)
    t = re.sub(r"(\d)[ \t]*([/,.])[ \t]*(?=\d)", r"\1\2", t)
    t = re.sub(r"(\w)[ \t]+-[ \t]+(\w)", r"\1-\2", t)
    return t


def _bbox_pages(path, max_pages):
    import html as _h
    r = subprocess.run(["pdftotext", "-l", str(max_pages), "-bbox", path, "-"], capture_output=True, text=True, timeout=50)
    pages = []
    for pm in re.finditer(r'<page width="([\d.]+)" height="([\d.]+)">(.*?)</page>', r.stdout, re.S):
        ws = [(float(a), float(b), float(c), float(d), _h.unescape(t)) for a, b, c, d, t in
              re.findall(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">(.*?)</word>', pm.group(3))]
        pages.append(_words_to_text(ws, float(pm.group(1))))
    return pages


def pdf_pages(path, max_pages=80):
    """-> list of page texts in reading order (column-aware: pdftotext -bbox words, else PyMuPDF words, else plain
    pdftotext); [] if no extractor is available. Image-only pages come back empty (use ocr_pdf_pages)."""
    try:
        pages = _bbox_pages(path, max_pages)
        if pages:
            return pages
    except Exception:
        pass
    try:
        import fitz  # optional
        doc = fitz.open(path)
        res = []
        for i in range(min(len(doc), max_pages)):
            pg = doc[i]
            res.append(_words_to_text([(w[0], w[1], w[2], w[3], w[4]) for w in pg.get_text("words")], pg.rect.width))
        return res
    except Exception:
        pass
    try:
        info = subprocess.run(["pdfinfo", path], capture_output=True, text=True, timeout=30).stdout
        m = re.search(r"Pages:\s+(\d+)", info)
        n = int(m.group(1)) if m else 0
        return [subprocess.run(["pdftotext", "-f", str(p), "-l", str(p), path, "-"], capture_output=True, text=True,
                               timeout=40).stdout for p in range(1, min(n, max_pages) + 1)]
    except Exception:
        return []


def _file_key(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:12]


def ocr_cached(path, pages):
    """pages already OCR'd (by the background worker or an earlier call) -> ({page: text}, [pages not done])."""
    tmp = os.path.join(WORK, "_ocr")
    key = _file_key(path)
    done = {}
    for p in pages:
        c = os.path.join(tmp, f"{key}_p{p}.txt")
        if os.path.exists(c):
            done[p] = read_text(c)
    return done, [p for p in pages if p not in done]


def ocr_pdf_pages(path, pages, budget_s=40.0, lang="eng", dpi=250):
    """OCR the given 1-based pages of a PDF in parallel (pdftoppm + tesseract), cached under WORK/_ocr/<sha>_p<n>.txt
    so a re-run continues where a time-limited run stopped. -> ({page: text}, [pages not done])."""
    import time
    from concurrent.futures import ThreadPoolExecutor, wait
    tmp = os.path.join(WORK, "_ocr")
    os.makedirs(tmp, exist_ok=True)
    key = _file_key(path)
    done, todo = {}, []
    for p in pages:
        c = os.path.join(tmp, f"{key}_p{p}.txt")
        if os.path.exists(c):
            done[p] = read_text(c)
        else:
            todo.append(p)
    todo.sort(key=lambda p: (p != 1, -p))   # front page first, then from the end (claims) backwards

    def one(p):
        base = os.path.join(tmp, f"{key}_img{p}")
        subprocess.run(["pdftoppm", "-f", str(p), "-l", str(p), "-r", str(dpi), "-gray", "-png", "-singlefile", path, base],
                       capture_output=True, timeout=60)
        img = base + ".png"
        if not os.path.exists(img):
            return p, None
        env = dict(os.environ, OMP_THREAD_LIMIT="1")     # one thread per tesseract: parallel pages, no OpenMP oversubscription
        tsv = subprocess.run(["tesseract", img, "-", "-l", lang, "--psm", "3", "tsv"], capture_output=True, text=True, timeout=90, env=env).stdout
        out = _tsv_to_text(tsv)
        if not out.strip():
            out = subprocess.run(["tesseract", img, "-", "-l", lang, "--psm", "3"], capture_output=True, text=True, timeout=90, env=env).stdout
        try:
            os.remove(img)
        except OSError:
            pass
        dst = os.path.join(tmp, f"{key}_p{p}.txt")
        with open(dst + ".part", "w", encoding="utf-8") as f:
            f.write(out)
        os.replace(dst + ".part", dst)      # atomic: a reader never sees a half-written page
        return p, out

    if todo and not (shutil_which("pdftoppm") and shutil_which("tesseract")):
        return done, todo
    t0 = time.time()
    ex = ThreadPoolExecutor(max_workers=max(2, min(4, (os.cpu_count() or 2))))
    futs = [ex.submit(one, p) for p in todo]
    fin, _ = wait(futs, timeout=max(1.0, budget_s - (time.time() - t0)))
    for f in fin:
        try:
            p, out = f.result()
            if out is not None:
                done[p] = out
        except Exception:
            pass
    ex.shutdown(wait=False, cancel_futures=True)
    return done, [p for p in pages if p not in done]


def _tsv_to_text(tsv):
    """tesseract TSV (word boxes) -> column-aware reading-order text (same rules as for PDF text layers)."""
    words, width = [], 0.0
    for ln in tsv.splitlines()[1:]:
        c = ln.split("\t")
        if len(c) < 12:
            continue
        try:
            lvl, x, y, w, h, conf = int(c[0]), float(c[6]), float(c[7]), float(c[8]), float(c[9]), float(c[10])
        except ValueError:
            continue
        if lvl == 1:
            width = max(width, w)
        if lvl == 5 and c[11].strip() and conf > -1:
            words.append((x, y, x + w, y + h, c[11].strip()))
    return _words_to_text(words, width) if words and width else ""


def shutil_which(cmd):
    import shutil
    return shutil.which(cmd)


def ocr_pdf_page(path, page, lang="eng"):
    d, _ = ocr_pdf_pages(path, [page], budget_s=55, lang=lang)
    return d.get(page, "")


def xml_text(text):
    """JATS / publisher XML / HTML -> plain text with section markers."""
    t = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", text)
    t = re.sub(r"(?i)<(title|h[1-6])[^>]*>", "\n## ", t)
    t = re.sub(r"(?i)</?(p|sec|div|abstract|title|h[1-6]|br|li|tr|caption|ref)[^>]*>", "\n", t)
    t = re.sub(r"<[^>]+>", " ", t)
    import html as _h
    t = _h.unescape(t)
    return "\n".join(norm_ws(x) for x in t.splitlines() if norm_ws(x))


# ----------------------------------------------------------------------------- language detection (stdlib)
_STOP = {
    "en": "the of and in to is for with that by on are was from this were as be an or which at we",
    "pt": "de da do das dos em para com uma um que os as por na no são foi não mais entre pela pelo ao à",
    "es": "de la el los las en para con una un que por del se es al lo como más entre fue sobre",
    "fr": "de la le les des en pour avec une un que par du est au dans sur et sont été entre ces",
    "de": "der die das und in den von mit für ist im dem nicht ein eine zu auf bei werden wurde des sich",
    "it": "di il la le dei in per con una un che da del della è al nel sono stato tra gli",
}
_STOPSETS = {k: set(v.split()) for k, v in _STOP.items()}


def detect_lang(text):
    """-> (code, confidence, evidence). Script-based for CJK, stopword profile for Latin languages."""
    t = norm_ws(text)
    if not t:
        return "und", 0.0, "empty"
    n = len(t)
    cjk = len(re.findall(r"[一-鿿]", t))
    kana = len(re.findall(r"[぀-ヿ]", t))
    hang = len(re.findall(r"[가-힯]", t))
    cyr = len(re.findall(r"[Ѐ-ӿ]", t))
    if kana > 3 and kana / n > 0.03:
        return "ja", 0.9, f"kana chars {kana}"
    if hang / n > 0.1:
        return "ko", 0.9, f"hangul chars {hang}"
    if cjk / n > 0.15:
        return "zh", 0.9, f"han chars {cjk}"
    if cyr / n > 0.2:
        return "ru", 0.7, f"cyrillic chars {cyr}"
    words = re.findall(r"[a-zà-ÿ]+", t.lower())
    if len(words) < 3:
        return "und", 0.2, "too few words"
    scores = {k: sum(1 for w in words if w in s) for k, s in _STOPSETS.items()}
    # diacritic hints
    if re.search(r"[ãõç]", t.lower()):
        scores["pt"] += 3
    if re.search(r"[ñ¿¡]", t.lower()):
        scores["es"] += 3
    if re.search(r"[äöüß]", t.lower()):
        scores["de"] += 3
    best = sorted(scores.items(), key=lambda x: -x[1])
    (l1, s1), (l2, s2) = best[0], best[1]
    if s1 == 0:
        return "und", 0.1, "no stopwords"
    conf = round(min(0.99, (s1 - s2) / max(1, s1) + min(1.0, len(words) / 40) * 0.3), 2)
    return l1, conf, f"stopword hits {l1}={s1}, {l2}={s2} of {len(words)} words"


# ----------------------------------------------------------------------------- record matching
def match_records(a, b):
    """-> (level, score, reason) ; level in exact_id / title_year / probable / conflict / none."""
    da, db_ = a.get("doi"), b.get("doi")
    sim = title_sim(a.get("title"), b.get("title"))
    ya, yb = a.get("year"), b.get("year")
    year_ok = (ya is None or yb is None or abs(int(ya) - int(yb)) <= 1)
    fa = family(a["authors"][0]) if a.get("authors") else ""
    fb = family(b["authors"][0]) if b.get("authors") else ""
    au_ok = bool(fa and fb and (fa == fb or fa in fb or fb in fa))
    if da and db_ and da == db_:
        if a.get("title") and b.get("title") and sim < 0.5:
            return "conflict", sim, f"same DOI {da} but titles differ (sim {sim})"
        return "exact_id", 1.0, f"DOI {da}"
    for k in ("pmid", "pmcid"):
        if a.get(k) and b.get(k) and a[k] == b[k]:
            return "exact_id", 1.0, f"{k} {a[k]}"
    if sim >= 0.92 and year_ok:
        why = f"title sim {sim}, year {ya}/{yb}" + (f", first author {fa}" if au_ok else "")
        if da and db_ and da != db_:
            return "probable", sim, why + f"; DIFFERENT DOIs {da} vs {db_} (version/preprint/translation? adjudicate)"
        return "title_year", sim, why
    if sim >= 0.75 and year_ok and au_ok:
        return "probable", sim, f"title sim {sim}, first author {fa}, year {ya}/{yb}: adjudicate"
    if a.get("unstructured") or b.get("unstructured"):
        u = a.get("unstructured") or b.get("unstructured")
        other = b if a.get("unstructured") else a
        if other.get("title") and norm_title(other["title"])[:60] and norm_title(other["title"])[:60] in norm_title(u):
            return "title_year", 0.9, "title found inside unstructured reference string"
    return "none", sim, ""


def short(r, n=90):
    t = r.get("title") or r.get("unstructured") or ""
    return (t[:n] + "...") if len(t) > n else t


# ----------------------------------------------------------------------------- boolean query evaluator
FIELD_MAP = {
    "title": ["title"], "ti": ["title"], "tit": ["title"], "article-title": ["title"],
    "abstract": ["abstract"], "ab": ["abstract"], "abs": ["abstract"],
    "tiab": ["title", "abstract"], "title-abstract": ["title", "abstract"], "title_abs": ["title", "abstract"],
    "tak": ["title", "abstract", "keywords"], "kw": ["keywords"], "keyword": ["keywords"], "keywords": ["keywords"],
    "mesh": ["keywords"], "mh": ["keywords"], "subject": ["keywords"],
    "au": ["authors"], "auth": ["authors"], "author": ["authors"],
    "journal": ["venue"], "jo": ["venue"], "ta": ["venue"], "venue": ["venue"],
    "pub_year": ["year"], "year": ["year"], "py": ["year"], "dp": ["year"], "pubyear": ["year"],
    "doi": ["doi"], "lang": ["language"], "la": ["language"], "language": ["language"],
    "all": ["title", "abstract", "keywords", "venue", "authors"], "text": ["title", "abstract", "keywords"],
    "bibliographic": ["title", "venue", "authors", "year"],
}
DEFAULT_FIELDS = ["title", "abstract", "keywords"]

_TOK = re.compile(r'\s*(\(|\)|"[^"]*"|\[[^\]]*\]|[^\s()"]+)')


def _tokens(q):
    toks, pos = [], 0
    q = q.replace("“", '"').replace("”", '"')
    while pos < len(q):
        m = _TOK.match(q, pos)
        if not m:
            break
        toks.append(m.group(1))
        pos = m.end()
    # glue  FIELD: "phrase" / FIELD:[a TO b] / term[tiab]
    out, i = [], 0
    while i < len(toks):
        t = toks[i]
        if t.endswith(":") and i + 1 < len(toks):
            if toks[i + 1] == "(":
                out.append(t + "("); i += 2; continue
            out.append(t + toks[i + 1]); i += 2; continue
        if re.match(r"^[A-Za-z_\-]+:\($", t):
            out.append(t); i += 1; continue
        if re.match(r"^[^\[]+$", t) and i + 1 < len(toks) and re.match(r"^\[[A-Za-z_ /:-]+\]$", toks[i + 1]) and \
                not re.search(r"\d", toks[i + 1]):
            out.append(t + toks[i + 1]); i += 2; continue
        if t.endswith(":[") or (":" in t and t.split(":", 1)[1].startswith("[") and not t.endswith("]")):
            j = i
            buf = t
            while not buf.endswith("]") and j + 1 < len(toks):
                j += 1; buf += " " + toks[j]
            out.append(buf); i = j + 1; continue
        out.append(t); i += 1
    return out


class _P:
    def __init__(self, toks):
        self.t, self.i = toks, 0

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else None

    def eat(self):
        t = self.peek(); self.i += 1; return t

    def expr(self):
        node = self.term()
        while self.peek() and self.peek().upper() == "OR":
            self.eat(); node = ("OR", node, self.term())
        return node

    def term(self):
        node = self.factor()
        while self.peek() and self.peek() != ")" and self.peek().upper() != "OR":
            if self.peek().upper() in ("AND", "&&"):
                self.eat(); node = ("AND", node, self.factor())
            elif self.peek().upper() == "NOT":
                self.eat(); node = ("AND", node, ("NOT", self.factor()))
            else:
                node = ("AND", node, self.factor())
        return node

    def factor(self):
        t = self.eat()
        if t is None:
            return ("TRUE",)
        if t == "(":
            n = self.expr()
            if self.peek() == ")":
                self.eat()
            return n
        m = re.match(r"^([A-Za-z_\-]+):\($", t)
        if m:
            n = self.expr()
            if self.peek() == ")":
                self.eat()
            return ("FIELD", m.group(1).lower(), n)
        if t.upper() == "NOT":
            return ("NOT", self.factor())
        return ("LEAF", t)


def parse_query(q):
    q = norm_ws(q)
    if not q:
        return ("TRUE",)
    return _P(_tokens(q)).expr()


def _leaf_parts(tok):
    field = None
    m = re.match(r'^(.*?)\[([A-Za-z_ /:-]+)\]$', tok)
    if m and not re.search(r"\d", m.group(2)):
        tok, field = m.group(1), m.group(2).strip().lower().replace(" ", "")
    m = re.match(r'^([A-Za-z_\-]+):(.+)$', tok)
    if m and m.group(1).lower() in FIELD_MAP:
        field, tok = m.group(1).lower(), m.group(2)
    return field, tok.strip('"')


def _rec_field_text(rec, f):
    v = rec.get(f)
    if f == "keywords":
        return " ".join(str(x) for x in (v or []))
    if f == "authors":
        return " ".join(v or [])
    return str(v or "")


def _leaf_match(rec, tok, default_fields):
    field, term = _leaf_parts(tok)
    fields = FIELD_MAP.get(field, default_fields) if field else default_fields
    rm = re.match(r"^\[\s*(\d{4})\s+TO\s+(\d{4})\s*\]$", term, re.I)
    if rm or (field and FIELD_MAP.get(field) == ["year"]):
        y = rec.get("year")
        if rm:
            lo, hi = int(rm.group(1)), int(rm.group(2))
            return (y is not None and lo <= int(y) <= hi), fields, f"year {y} in [{lo},{hi}]"
        return (str(y) == term), fields, f"year {y} == {term}"
    wild = term.rstrip().endswith("*") or term.rstrip().endswith("$")
    parts = [fold(x) for x in re.split(r"[*$?]", term)]
    t = "\\w*".join(re.escape(x).replace(r"\ ", r"\s+") for x in parts)
    if not t.strip("\\w*"):
        return True, fields, "empty term"
    pat = r"\b" + t + (r"" if wild else r"\b")
    for f in fields:
        if re.search(pat, fold(_rec_field_text(rec, f))):
            return True, fields, f"'{term}' found in {f}"
    return False, fields, f"'{term}' absent from {'/'.join(fields)}"


def eval_query(node, rec, default_fields=None, trace=None):
    default_fields = default_fields or DEFAULT_FIELDS
    k = node[0]
    if k == "TRUE":
        return True
    if k == "LEAF":
        ok, fields, why = _leaf_match(rec, node[1], default_fields)
        if trace is not None:
            trace.append({"term": node[1], "fields": fields, "hit": ok, "why": why})
        return ok
    if k == "FIELD":
        return eval_query(node[2], rec, FIELD_MAP.get(node[1], default_fields), trace)
    if k == "NOT":
        sub = []
        r = not eval_query(node[1], rec, default_fields, sub)
        if trace is not None:
            for s in sub:
                s = dict(s); s["negated"] = True; trace.append(s)
        return r
    a = eval_query(node[1], rec, default_fields, trace)
    b = eval_query(node[2], rec, default_fields, trace)
    return (a and b) if k == "AND" else (a or b)


def is_boolean(q):
    return bool(re.search(r"\b(AND|OR|NOT)\b|[()]|\w:\S|\[\w+\]", q or ""))


def blocking_leaves(node, rec, default_fields=None):
    """leaves that make a FALSE (sub)query false: AND -> its false children; OR -> all children; NOT -> none."""
    default_fields = default_fields or DEFAULT_FIELDS
    k = node[0]
    if k == "LEAF":
        ok, fields, why = _leaf_match(rec, node[1], default_fields)
        return [] if ok else [{"term": node[1], "fields": fields, "hit": False, "why": why}]
    if k == "FIELD":
        return blocking_leaves(node[2], rec, FIELD_MAP.get(node[1], default_fields))
    if k in ("TRUE", "NOT"):
        return []
    a_ok = eval_query(node[1], rec, default_fields)
    b_ok = eval_query(node[2], rec, default_fields)
    if k == "AND":
        return ([] if a_ok else blocking_leaves(node[1], rec, default_fields)) + ([] if b_ok else blocking_leaves(node[2], rec, default_fields))
    if a_ok or b_ok:
        return []
    return blocking_leaves(node[1], rec, default_fields) + blocking_leaves(node[2], rec, default_fields)


def explain_query(q, rec, default_fields=None, year_from=None, year_to=None, logic=None):
    """Which clause of query q blocks this record? -> dict with hit flag, failing terms, date-window verdict.
    logic: 'boolean' (Europe PMC / PubMed style) or 'relevance' (Crossref / OpenAlex free text: a record is
    considered matchable when at least half of the terms occur). Default: boolean if the query has operators."""
    q = re.sub(r"^query(\.\w+)?=", "", (q or "").strip())
    q = re.sub(r"^[\w.]*search:\s*", "", q)          # OpenAlex title.search: / search:
    logic = logic or ("boolean" if is_boolean(q) else "relevance")
    node = parse_query(q)
    tr = []
    hit = eval_query(node, rec, default_fields, tr)
    y = rec.get("year")
    date_block = None
    if y is not None and ((year_from and int(y) < int(year_from)) or (year_to and int(y) > int(year_to))):
        date_block = f"year {y} outside window {year_from or '-'}..{year_to or '-'}"
    for t in tr:
        if not t["hit"] and t["fields"] == ["year"] and not t.get("negated"):
            date_block = date_block or f"year {y} fails query clause {t['term']}"
    if logic == "relevance":
        leaves = [t for t in tr if not t.get("negated")]
        found = sum(1 for t in leaves if t["hit"])
        hit = bool(leaves) and found * 2 >= len(leaves)
    if logic == "boolean":
        missing = [t for t in blocking_leaves(node, rec, default_fields) if t["fields"] != ["year"]]
    else:
        missing = [t for t in tr if not t["hit"] and not t.get("negated") and t["fields"] != ["year"]]
    # field-restriction test: would the failing terms match if searched in title+abstract+keywords?
    widened = []
    for t in missing:
        if t["fields"] == ["year"]:
            continue
        _, term = _leaf_parts(t["term"])
        ok, _, why = _leaf_match(rec, term, ["title", "abstract", "keywords"])
        if ok and t["fields"] != ["title", "abstract", "keywords"]:
            widened.append({"term": t["term"], "restricted_to": t["fields"], "found_when_widened": why})
    negated_hits = [t for t in tr if t.get("negated") and t["hit"]]
    if date_block and not missing and logic == "boolean":
        hit = True  # only the date clause fails: report as time window
    return {"query": q, "logic": logic, "hit": bool(hit) and not date_block, "boolean_hit": bool(hit), "date_block": date_block,
            "failing_terms": missing, "field_restriction": widened, "excluded_by_NOT": negated_hits}


def query_terms(q):
    out = []
    def walk(n):
        if n[0] == "LEAF":
            out.append(_leaf_parts(n[1]))
        elif n[0] in ("AND", "OR"):
            walk(n[1]); walk(n[2])
        elif n[0] == "NOT":
            walk(n[1])
    walk(parse_query(q))
    return out


# ----------------------------------------------------------------------------- output contract
def contract_keys(case):
    oc = case.get("output_contract") or case.get("output_schema") or case.get("outputs") or {}
    if isinstance(oc, dict):
        keys = list(oc.keys())
        if "properties" in oc and isinstance(oc["properties"], dict):
            keys = list(oc["properties"].keys())
        if "required" in oc and isinstance(oc["required"], list):
            keys = list(dict.fromkeys(list(oc["required"]) + [k for k in keys if k not in ("required", "properties", "type")]))
        return [k for k in keys if k not in ("type",)], oc
    if isinstance(oc, list):
        return [x if isinstance(x, str) else (x.get("name") or x.get("key") or x.get("field")) for x in oc], oc
    return [], oc


_ROUTES = [
    ("case_id", ("case_id", "caseid")),
    ("status", ("status", "状态", "run_status", "运行", "exception", "异常")),
    ("uncertainties", ("uncertain", "不确定", "limitation", "局限", "risk", "风险")),
    ("evidence", ("evidence", "证据", "trace", "record", "记录", "provenance", "依据", "log", "日志", "audit", "审计")),
    ("results", ("result", "结果", "candidate", "候选", "retriev", "检索", "search", "hits", "命中", "literature", "文献")),
]


def route_key(key, description=""):
    s = (str(key) + " " + str(description)).lower()
    k = str(key).lower()
    for target, pats in _ROUTES:
        if any(p in k for p in pats):
            return target
    for target, pats in _ROUTES[1:]:
        if any(p in s for p in pats):
            return target
    return None


def source_rows(used=None):
    """run-record rows of the input files, from the ingest inventory (used: {file: what the run took from it})"""
    infos = {}
    for e in load_json(os.path.join(WORK, "sources.json"), []) or []:
        if not isinstance(e, dict) or not e.get("file"):
            continue
        qi = e.get("query_info") or {}
        probs = [str(p) for p in e.get("problems") or []]
        unread = any("not read" in p or "could not be parsed" in p or "read error" in p for p in probs)
        infos[e["file"]] = {
            "role": ("JSON records" if e.get("n_records") else "JSON file (no record list; state, protocol or other data)")
            if e.get("kind") == "json" and e.get("format") in ("", "generic") else
            {"json": "saved response", "export": "reference export", "table": "table", "document": "document",
             "other": "other file"}.get(e.get("kind"), str(e.get("kind"))) + (" (%s)" % e["format"] if e.get("format") else ""),
            "doc_id": e.get("doc_id"), "query": qi.get("query") if isinstance(qi.get("query"), (str, int)) else None,
            "retrieved": qi.get("retrieved_at") or qi.get("retrieved") or qi.get("fetched_at"),
            "records": e.get("n_records") if e.get("n_records") or e.get("kind") != "document" else None, "total_stated": qi.get("total"),
            "state": ("not parsed by the kit" if unread else "no text could be extracted" if any("no text extracted" in p for p in probs) else "parsed") + ("; " + "; ".join(probs)[:110] if probs else ""),
            "used_for": (used or {}).get(e["file"])}
    return RL.register(INPUT, infos)


def add_run_records(sections, kit_rows, used=None, uncertain=(), budgets=(3200, 12000, 3600)):
    """put the run records (sources, uncertainties, change_records) into the sections; full lists: run_records.json"""
    unc = list(sections.get("uncertainties") or []) + list(uncertain)
    sections.update(RL.build(WORK, OUTPUT, lambda: source_rows(used), unc, kit_rows, budgets, case_id=case_json().get("case_id")))


def write_result(sections, extra=None, path=None, routes=None):
    """sections: dict with keys results / evidence / status / uncertainties (+ any named blocks the task produces).
    Every output_contract key of the case gets a value: an exact-name block if the task produced one, else the
    routed section, else the whole summary. Extra named sections are kept too."""
    case = case_json()
    keys, oc = contract_keys(case)
    out = {"case_id": case.get("case_id") or case.get("id") or "unknown"}
    named = dict(extra or {})
    for k in keys:
        if not k or k == "case_id":
            continue
        desc = oc.get(k) if isinstance(oc, dict) else ""
        if k in named:
            out[k] = named[k]
            continue
        kl, dl = str(k).lower(), str(desc).lower()
        hit = sections.get(RL.contract_alias(k))             # 0. a key that asks for the run records by name
        for pats, val in routes or []:                       # 1. task routes by key name
            if hit is None and any(p in kl for p in pats):
                hit = val
                break
        if hit is None:                                       # 2. generic routes by key name
            for target, pats in _ROUTES[1:]:
                if any(p in kl for p in pats) and target in sections:
                    hit = sections[target]
                    break
        if hit is None:                                       # 3. task routes by description
            for pats, val in routes or []:
                if any(p in dl for p in pats):
                    hit = val
                    break
        if hit is None:                                       # 4. generic routes by description
            for target, pats in _ROUTES[1:]:
                if any(p in dl for p in pats) and target in sections:
                    hit = sections[target]
                    break
        if hit is not None:
            out[k] = hit
        else:
            out[k] = {"note": f"contract field '{k}' ({str(desc)[:120]}) is answered by the sections below",
                      "summary": sections.get("summary"), "results": sections.get("results")}
    for k, v in sections.items():
        if k not in out:
            out[k] = v
        elif k in ("sources", "change_records") and out[k] is not v:
            out["kit_" + k] = v                              # the contract key keeps the agent's own content
    for k, v in named.items():
        if k not in out:
            out[k] = v
    out["contract_fields_present"] = [k for k in keys if k in out]
    path = path or os.path.join(OUTPUT, "result.json")
    save_json(path, out)
    cap_result(path)
    return out, keys


RESULT_CAP = 120000
FULL_COPY = os.path.join(OUTPUT, "result_full.json")   # delivered with the outputs, so every truncation pointer resolves


def _jsize(o):
    return len(json.dumps(o, ensure_ascii=False, indent=1).encode("utf-8"))


def _save_capped(path, obj):
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)      # indent 1: the run records fit without extra cuts
    os.replace(path + ".tmp", path)


PROTECT_KEYS = {"queries", "analyst_notes", "analyst", "conclusion"}   # the analyst's own answers: never shortened by the size cap


def _trim(x, max_list, max_str, ptr, protect=True):
    if isinstance(x, dict):
        return {k: (v if protect and k in PROTECT_KEYS else _trim(v, max_list, max_str, ptr, protect)) for k, v in x.items()}
    if isinstance(x, list):
        keep = [_trim(v, max_list, max_str, ptr, protect) for v in x[:max_list]]
        if len(x) > max_list:
            keep.append({"truncated": f"{len(x) - max_list} more of {len(x)} items not shown here; full table in {ptr}"})
        return keep
    if isinstance(x, str) and len(x) > max_str:
        return x[:max_str] + f" ...[truncated; full text in {ptr}]"
    return x


def cap_result(path=None, limit=None, pointer=None):
    """Hard size cap for result.json (default 120 KB). The untrimmed version is kept in /app/output/result_full.json;
    the other output files (CSV / Markdown) hold the full tables. Keeps case_id and every output_contract key;
    shortens long lists and strings with an explicit 'truncated, full table in <file>' note, trimming the named
    extra sections before the contract keys."""
    path = path or os.path.join(OUTPUT, "result.json")
    limit = limit or RESULT_CAP
    d = load_json(path)
    if not isinstance(d, dict):
        return d
    if _jsize(d) <= limit:
        _save_capped(path, d)
        if os.path.exists(FULL_COPY) and "size_note" not in d:   # a copy left by an earlier, larger build would be stale
            os.remove(FULL_COPY)
        return d
    cap_kb, limit = limit // 1000, limit - 900  # room for the size note and the size row of change_records
    save_json(FULL_COPY, d)
    others = sorted(f for f in os.listdir(os.path.dirname(path)) if f not in ("result.json", "run_records.json", "result_full.json") and not f.endswith(".tmp")) if os.path.isdir(os.path.dirname(path)) else []
    ptr = pointer or ("/app/output/result_full.json; tables: " + ", ".join(others[:4]) if others else "/app/output/result_full.json")
    keys, _ = contract_keys(case_json())
    keep = ["case_id"] + [k for k in keys if k and k != "case_id"]
    safe = set(RL.KEYS) | {"kit_sources", "kit_change_records"}      # run records carry their own byte budget: never cut here
    for k in RL.KEYS:
        if k in d and _jsize(d[k]) > 6000:
            safe.discard(k)                     # a contract value of the case, or an unbounded list
    if "status" in d and _jsize(d["status"]) <= 1500:
        safe.add("status")
    extra = [k for k in d if k not in keep and k not in safe]
    levels = [(60, 2000), (30, 1000), (15, 600), (8, 300), (4, 200), (2, 120)]
    out = d
    for ml, ms in levels:                       # 1. trim the extra (non-contract) sections first
        out = dict(d)
        for k in extra:
            out[k] = d[k] if k in PROTECT_KEYS else _trim(d[k], ml, ms, ptr)
        if _jsize(out) <= limit:
            break
    if _jsize(out) > limit:                     # 2. replace extra sections by a pointer (summary / notes last)
        has_q = any('"queries"' in json.dumps(out.get(k), ensure_ascii=False) for k in keep if k != "case_id")
        for group in ([k for k in extra if k not in ("summary", "analyst_notes", "contract_fields_present") and (has_q or '"queries"' not in json.dumps(out.get(k), ensure_ascii=False))], ["summary"]):
            for k in group:
                if k in out:
                    out[k] = f"truncated for size; full section in {ptr}" if k != "status" or not isinstance(d[k], dict) else \
                        {"status": d[k].get("status"), "note": f"truncated for size; full section in {ptr}"}
            if _jsize(out) <= limit:
                break
    if _jsize(out) > limit:                     # 3. trim the contract keys
        base = dict(out)
        for ml, ms in levels:
            out = dict(base)
            for k in keep:
                if k in d and k != "case_id" and k not in safe:
                    out[k] = _trim(d[k], ml, ms, ptr)
            if _jsize(out) <= limit:
                break
    if _jsize(out) > limit:                     # 4. answers longer than the cap: shorten their strings too (lists kept)
        base = dict(out)
        for ms in (3000, 2000, 1200, 800):
            out = dict(base)
            for k in keep:
                if k in d and k != "case_id" and k not in safe:
                    out[k] = _trim(d[k], 60, ms, ptr, protect=False)
            if _jsize(out) <= limit:
                break
    if _jsize(out) > limit:                     # 5. last resort: each contract value as a short string
        for k in keep:
            if k in out and k != "case_id" and k not in safe:
                out[k] = json.dumps(out[k], ensure_ascii=False)[: max(200, (limit - 2000) // max(1, len(keep)) - 200)] + f" ...[truncated; full in {ptr}]"
    for k in ("summary", "analyst_notes", "uncertainties", "status"):   # refill short versions of key extras if room is left
        if k in d and k in extra and "truncated for size" in str(out.get(k)) and _jsize(out[k]) < 400:
            for ml, ms in levels:
                trial = dict(out)
                trial[k] = _trim(d[k], ml, ms, ptr)
                if _jsize(trial) <= limit - 1000:
                    out = trial
                    break
    out["size_note"] = f"result.json capped at {cap_kb} KB; untrimmed result in /app/output/result_full.json; full tables in the other /app/output files"
    cut = [k for k in d if out.get(k) != d[k]]
    rec = RL.row("size_cut", "sections shortened: " + ", ".join(cut), before="%d KB" % (_jsize(d) // 1000),
                 after="capped at %d KB" % cap_kb, reason="result.json size cap; full content in /app/output/result_full.json")
    rr = load_json(os.path.join(OUTPUT, "run_records.json"))
    if isinstance(rr, dict):
        rec = dict({"id": "C%02d" % (len(rr.get("change_records") or []) + 1)}, **rec)
        save_json(os.path.join(OUTPUT, "run_records.json"), dict(rr, change_records=(rr.get("change_records") or []) + [rec]))
    for k in ("kit_change_records", "change_records"):
        if isinstance(out.get(k), list) and k in safe:
            out[k] = out[k] + [rec]
            break
    _save_capped(path, out)
    return out
