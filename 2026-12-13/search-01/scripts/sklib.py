"""sklib: offline literature-search kit library (stdlib only).

Parses saved API responses (Crossref, Europe PMC, OpenAlex, Semantic Scholar, PubMed E-utilities, arXiv Atom,
generic JSON/CSV record lists) and local documents into normalised records, clusters duplicates into works with
explainable merge evidence, builds a citation graph from retained references, and offers a transparent scorer.
Every record keeps a locator `file::$.path` back to the raw response.
"""
import csv
import io
import glob
import html
import json
import math
import os
import re
import subprocess
import unicodedata
import xml.etree.ElementTree as ET

VERSION = "1.5.4"
DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s\"'<>\]\[{}|\\^`]+)", re.I)
PMID_RE = re.compile(r"\bPMID[:\s]*([0-9]{5,9})\b", re.I)
ARXIV_RE = re.compile(r"\b(?:arxiv[:\s/]*|abs/)(\d{4}\.\d{4,5})(v\d+)?", re.I)
DB_PRIORITY = ["crossref", "europepmc", "pubmed", "openalex", "semanticscholar", "arxiv", "publisher",
               "local_document", "generic", "table", "export", "crossref_reference"]


# ----------------------------------------------------------------------------------------------- normalisers
def norm_doi(x):
    if not x or not isinstance(x, str):
        return ""
    x = x.strip()
    x = re.sub(r"^(https?://)?(dx\.)?doi\.org/", "", x, flags=re.I)
    x = re.sub(r"^doi:\s*", "", x, flags=re.I)
    x = x.rstrip(".,;)")
    return x.lower() if x.startswith("10.") else ""


def norm_arxiv(x):
    if not x:
        return ""
    m = re.search(r"(\d{4}\.\d{4,5})", str(x))
    return m.group(1) if m else ""


def strip_tags(s):
    if not s:
        return ""
    s = html.unescape(str(s))
    s = re.sub(r"</?(scp|i|b|sub|sup|em|strong|italic|bold|u|span|mml:[a-z]+)[^>]*>", "", s, flags=re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def title_key(t):
    t = unicodedata.normalize("NFKD", strip_tags(t or "")).lower()
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = re.sub(r"[^a-z0-9一-鿿]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


STOP = set("a an the of and or in on for to with by from at as is are be was were this that these those via using "
           "based study analysis its their into between within under over than not".split())


def tokens(t):
    return [w for w in title_key(t).split() if w not in STOP and len(w) > 1]


def jaccard(a, b):
    A, B = set(tokens(a)), set(tokens(b))
    if not A or not B:
        return 0.0
    return len(A & B) / len(A | B)


def fam(name):
    """family-name key of an author string ('Doe, J.' / 'J. Doe' / 'Doe J')."""
    if not name or name.startswith("[group]"):
        return ""
    name = unicodedata.normalize("NFKD", name)
    name = "".join(c for c in name if not unicodedata.combining(c)).strip()
    if "," in name:
        f = name.split(",")[0]
    else:
        parts = name.split()
        if len(parts) >= 2 and re.fullmatch(r"[A-Z]{1,3}\.?", parts[-1]):
            f = parts[0]          # 'Doe JA'
        else:
            f = parts[-1] if parts else ""
    return re.sub(r"[^a-z]", "", f.lower())


def year_of(x):
    if x is None:
        return None
    m = re.search(r"(1[89]\d\d|20\d\d)", str(x))
    return int(m.group(1)) if m else None


# ----------------------------------------------------------------------------------------------- record model
def new_record(db, file, loc, **kw):
    r = {"db": db, "file": file, "locator": "%s::%s" % (file, loc), "doi": "", "pmid": "", "pmcid": "",
         "arxiv": "", "openalex": "", "s2": "", "other_ids": {}, "title": "", "authors": [], "year": None,
         "date": "", "venue": "", "type": "", "abstract": "", "cited_by": None, "references": [],
         "relations": [], "flags": [], "dates": {}, "query": "", "rank": None, "url": "", "volume": "",
         "issue": "", "pages": "", "publisher": "", "missing": []}
    r.update({k: v for k, v in kw.items() if v not in (None, "")})
    return r


def finish(r):
    r["doi"] = norm_doi(r.get("doi"))
    r["arxiv"] = norm_arxiv(r.get("arxiv")) if r.get("arxiv") else ""
    if not r["arxiv"] and r["doi"].startswith("10.48550/arxiv."):
        r["arxiv"] = norm_arxiv(r["doi"])
    r["pmid"] = str(r.get("pmid") or "").strip()
    r["pmcid"] = str(r.get("pmcid") or "").strip().upper()
    r["title"] = strip_tags(r.get("title"))
    r["abstract"] = strip_tags(r.get("abstract"))[:3000]
    if r.get("year") is None:
        r["year"] = year_of(r.get("date"))
    if r.get("year") is None and r["arxiv"]:
        r["year"] = 2000 + int(r["arxiv"][:2])
    tl = r["title"].lower()
    if re.match(r"^(retracted|retraction)\b|^retraction note|^notice of retraction", tl):
        r["flags"].append("retraction_notice_or_retracted_title")
    if re.match(r"^(erratum|correction|corrigendum)\b", tl):
        r["flags"].append("correction_notice")
    if r["type"] and re.search(r"retract", str(r["type"]), re.I):
        r["flags"].append("retraction_type")
    if r["type"] and re.search(r"preprint|posted-content", str(r["type"]), re.I):
        r["flags"].append("preprint")
    if r["doi"].startswith(("10.1101/", "10.48550/", "10.21203/", "10.20944/", "10.2139/ssrn", "10.26434/")):
        if "preprint" not in r["flags"]:
            r["flags"].append("preprint")
    if re.search(r"component|supplement", str(r.get("type") or ""), re.I) or re.search(r"\.s\d{3}$", r["doi"]):
        r["flags"].append("supplementary_component")
        pd = re.sub(r"\.s\d{3}$", "", r["doi"])
        if pd != r["doi"]:
            r["relations"].append({"type": "component-of", "id": pd, "id_type": "doi"})
    ven = str(r.get("venue") or "")
    if re.search(r"\bdata (journal|descriptor)s?\b", ven, re.I) or \
            re.search(r"\bdata[ -](descriptor|paper|article)\b", str(r.get("type") or ""), re.I):
        r["flags"].append("data_paper")
    if re.search(r"\b(conference|meeting|congress|symposium)\b.*\babstracts?\b", ven, re.I) or \
            re.search(r"\b(meeting abstract|conference abstract|poster)\b", str(r.get("type") or ""), re.I):
        r["flags"].append("conference_abstract")
    if re.search(r"dissertation|thesis", str(r.get("type") or ""), re.I) or \
            re.search(r"\b(thesis|theses|dissertation|repository)\b", ven, re.I):
        r["flags"].append("thesis_or_repository")
    for f in ("title", "authors", "year", "venue", "doi"):
        if not r.get(f):
            r["missing"].append(f)
    r["flags"] = sorted(set(r["flags"]))
    return r


# ----------------------------------------------------------------------------------------------- parsers
def _date_parts(d):
    try:
        p = d["date-parts"][0]
        if p and p[0]:
            return "-".join("%02d" % x if i else str(x) for i, x in enumerate(p) if x)
    except Exception:
        pass
    return ""


def parse_crossref_item(it, file, loc, query=""):
    authors, groups = [], []
    for a in it.get("author") or []:
        if isinstance(a, dict):
            n = ", ".join(x for x in [a.get("family", ""), a.get("given", "")] if x)
            if n:
                authors.append(n)
            elif a.get("name"):          # organisation / group author: not a person, never the first-author key
                groups.append(a["name"])
    for g in dict.fromkeys(groups):
        authors.append("[group] " + g)
    dates = {}
    for k in ("published-print", "published-online", "published", "issued", "posted", "created", "deposited",
              "indexed", "accepted"):
        v = it.get(k)
        if isinstance(v, dict):
            dates[k] = (v.get("date-time") or _date_parts(v) or "")[:19]
    date = dates.get("published") or dates.get("issued") or dates.get("published-print") or \
        dates.get("published-online") or dates.get("posted") or ""
    t = it.get("title")
    t = t[0] if isinstance(t, list) and t else (t if isinstance(t, str) else "")
    sub = it.get("subtitle")
    if isinstance(sub, list) and sub and sub[0]:
        t = t + ": " + sub[0]
    ct = it.get("container-title")
    ct = ct[0] if isinstance(ct, list) and ct else (ct if isinstance(ct, str) else "")
    if not ct:
        inst = it.get("institution")
        if isinstance(inst, list) and inst and isinstance(inst[0], dict):
            ct = inst[0].get("name", "")
    refs = []
    for i, ref in enumerate(it.get("reference") or []):
        if not isinstance(ref, dict):
            continue
        refs.append({"doi": norm_doi(ref.get("DOI")), "key": ref.get("key", ""),
                     "text": (ref.get("unstructured") or " ".join(str(ref.get(k, "")) for k in
                              ("author", "year", "article-title", "journal-title") if ref.get(k)))[:240],
                     "loc": "%s::%s.reference[%d]" % (file, loc, i)})
    rels = []
    for k, vals in (it.get("relation") or {}).items():
        for v in (vals if isinstance(vals, list) else [vals]):
            if isinstance(v, dict):
                rels.append({"type": k, "id": v.get("id", ""), "id_type": v.get("id-type", "")})
    for k in ("update-to", "updated-by"):
        for u in it.get(k) or []:
            if isinstance(u, dict):
                rels.append({"type": k + ":" + str(u.get("type", "")), "id": u.get("DOI", ""), "id_type": "doi",
                             "date": _date_parts(u.get("updated") or {})})
    r = new_record("crossref", file, loc, doi=it.get("DOI", ""), title=t, authors=authors, date=date,
                   year=year_of(date), venue=ct, type=it.get("type", "") + ("/" + it["subtype"] if it.get("subtype") else ""),
                   abstract=it.get("abstract", ""), cited_by=it.get("is-referenced-by-count"), references=refs,
                   relations=rels, dates=dates, query=query, url=it.get("URL", ""), volume=it.get("volume", ""),
                   issue=it.get("issue", ""), pages=it.get("page", ""), publisher=it.get("publisher", ""))
    r["reference_count"] = it.get("reference-count", it.get("references-count"))
    for rel in rels:
        if rel["type"].startswith("update-to:retraction"):
            r["flags"].append("retraction_notice_for:" + norm_doi(rel["id"]))
        if rel["type"].startswith("updated-by:retraction"):
            r["flags"].append("retracted")
        if rel["type"].startswith(("update-to:correction", "update-to:erratum", "update-to:corrigendum")):
            r["flags"].append("correction_for:" + norm_doi(rel["id"]))
    return finish(r)


def parse_reference_entry(ref, file, loc):
    if not isinstance(ref, dict):
        return None
    un = ref.get("unstructured") or ""
    title = ref.get("article-title") or ref.get("volume-title") or ""
    how = "article-title" if title else ""
    if not title and un:
        title = title_from_reference_text(un, ref.get("journal-title") or "")
        how = "parsed from reference text" if title else ""
    if not (title or ref.get("DOI")):
        return None
    r = new_record("crossref_reference", file, loc, doi=ref.get("DOI", ""), title=title,
                   authors=[ref["author"]] if ref.get("author") else [], year=year_of(ref.get("year")),
                   venue=ref.get("journal-title", "") or ref.get("series-title", ""), volume=ref.get("volume", ""),
                   pages=ref.get("first-page", ""), type="cited reference (deposited reference list)")
    r["flags"].append("reference_entry")
    r["other_ids"]["reference_text"] = un[:300]
    if how:
        r["other_ids"]["title_source"] = how
    return finish(r)


def title_from_reference_text(un, jt=""):
    body = re.sub(r"\s+", " ", un).strip()
    cut = -1
    if jt:
        key = jt.lower()[:max(4, min(len(jt), 8))]
        cut = body.lower().rfind(" " + key)
    if cut > 15:
        body = body[:cut]
    else:
        body = re.sub(r"[.,]?\s*[A-Z][\w.&\s-]{1,70}\s\d+[,:]\s*[\w–-]+\s*\(\d{4}\)\.?\s*$", "", body)
    m = re.search(r"\bet al\.?,?\s*", body[:250])
    if m:
        body = body[m.end():]
    else:
        ms = [x for x in re.finditer(r"\b[A-Z][a-z]?\.(?:\s?-?[A-Z][a-z]?\.)*\s", body[:250])
              if re.search(r",|&| and ", body[:x.start()] or "")]
        if ms:
            body = body[ms[-1].end():]
    body = re.sub(r"^\(?\d{4}\)?[.,:]?\s*", "", body)
    t = body.strip(" .,;:")
    return t if 10 <= len(t) <= 400 else ""


def parse_epmc_item(it, file, loc, query=""):
    authors = []
    al = (it.get("authorList") or {}).get("author") or []
    for a in al:
        if isinstance(a, dict):
            n = ", ".join(x for x in [a.get("lastName", ""), a.get("firstName", "") or a.get("initials", "")] if x) \
                or a.get("fullName", "") or a.get("collectiveName", "")
            if n:
                authors.append(n)
    if not authors and it.get("authorString"):
        authors = [x.strip().rstrip(".") for x in it["authorString"].split(",") if x.strip()]
    ji = it.get("journalInfo") or {}
    venue = (ji.get("journal") or {}).get("title") or it.get("journalTitle") or it.get("journalAbbreviation") or \
        (it.get("bookOrReportDetails") or {}).get("publisher", "") or it.get("bookOrReportDetails", {}).get("publisher", "")
    if not venue and it.get("source") == "PPR":
        venue = (it.get("bookOrReportDetails") or {}).get("publisher", "") or "preprint server"
    ptypes = (it.get("pubTypeList") or {}).get("pubType") or it.get("pubType") or []
    if isinstance(ptypes, str):
        ptypes = [ptypes]
    dates = {k: it.get(k) for k in ("firstPublicationDate", "firstIndexDate", "electronicPublicationDate",
                                    "dateOfCreation", "dateOfRevision", "dateOfCompletion") if it.get(k)}
    rels = []
    for c in ((it.get("commentCorrectionList") or {}).get("commentCorrection") or []):
        if isinstance(c, dict):
            rels.append({"type": "epmc:" + c.get("type", ""), "id": c.get("id", ""), "id_type": c.get("source", "")})
    src = it.get("source", "")
    r = new_record("europepmc", file, loc, doi=it.get("doi", ""), pmid=it.get("pmid", ""),
                   pmcid=it.get("pmcid", ""), title=it.get("title", ""), authors=authors,
                   year=year_of(it.get("pubYear")), date=it.get("firstPublicationDate", "") or str(it.get("pubYear", "")),
                   venue=venue, type="; ".join(ptypes), abstract=it.get("abstractText", ""),
                   cited_by=it.get("citedByCount"), relations=rels, dates=dates, query=query,
                   volume=str(ji.get("volume") or it.get("journalVolume") or ""),
                   issue=str(ji.get("issue") or it.get("issue") or ""), pages=str(it.get("pageInfo") or ""))
    r["other_ids"]["epmc"] = "%s:%s" % (src, it.get("id", ""))
    if src == "PPR":
        r["flags"].append("preprint")
    for t in ptypes:
        if re.search(r"retract", t, re.I):
            r["flags"].append("retraction_type")
        if re.search(r"erratum|correction", t, re.I):
            r["flags"].append("correction_notice")
    for rel in rels:
        if re.search(r"retraction in", rel["type"], re.I):
            r["flags"].append("retracted")
        if re.search(r"retraction of", rel["type"], re.I):
            r["flags"].append("retraction_notice_for:" + rel["id"])
    return finish(r)


def parse_openalex_item(it, file, loc, query=""):
    authors = []
    for a in it.get("authorships") or []:
        n = ((a or {}).get("author") or {}).get("display_name") or (a or {}).get("raw_author_name")
        if n:
            authors.append(n)
    ids = it.get("ids") or {}
    src = ((it.get("primary_location") or {}).get("source") or {}) or (it.get("host_venue") or {})
    abstract = ""
    inv = it.get("abstract_inverted_index")
    if isinstance(inv, dict):
        pos = []
        for w, ps in inv.items():
            for p in ps:
                pos.append((p, w))
        abstract = " ".join(w for _, w in sorted(pos))
    refs = [{"doi": "", "key": x, "text": "", "loc": "%s::%s.referenced_works" % (file, loc)}
            for x in (it.get("referenced_works") or [])]
    r = new_record("openalex", file, loc, doi=it.get("doi") or ids.get("doi", ""), pmid=str(ids.get("pmid", "")).split("/")[-1],
                   pmcid=str(ids.get("pmcid", "")).split("/")[-1], openalex=str(it.get("id", "")).split("/")[-1],
                   title=it.get("title") or it.get("display_name", ""), authors=authors,
                   year=it.get("publication_year"), date=it.get("publication_date", ""),
                   venue=src.get("display_name", "") if isinstance(src, dict) else "", type=it.get("type", ""),
                   abstract=abstract, cited_by=it.get("cited_by_count"), references=refs,
                   dates={k: it.get(k) for k in ("publication_date", "created_date", "updated_date") if it.get(k)},
                   query=query, volume=str((it.get("biblio") or {}).get("volume") or ""),
                   issue=str((it.get("biblio") or {}).get("issue") or ""),
                   pages="-".join(str(x) for x in ((it.get("biblio") or {}).get("first_page"),
                                                   (it.get("biblio") or {}).get("last_page")) if x))
    if it.get("is_retracted"):
        r["flags"].append("retracted")
    return finish(r)


def parse_s2_item(it, file, loc, query=""):
    ext = it.get("externalIds") or {}
    authors = [a.get("name", "") for a in (it.get("authors") or []) if isinstance(a, dict) and a.get("name")]
    r = new_record("semanticscholar", file, loc, doi=ext.get("DOI", ""), pmid=str(ext.get("PubMed", "") or ""),
                   arxiv=ext.get("ArXiv", ""), s2=it.get("paperId", ""), title=it.get("title", ""),
                   authors=authors, year=it.get("year"), date=it.get("publicationDate", "") or "",
                   venue=it.get("venue", "") or ((it.get("journal") or {}).get("name", "")),
                   type=", ".join(it.get("publicationTypes") or []), abstract=it.get("abstract", "") or "",
                   cited_by=it.get("citationCount"), query=query)
    return finish(r)


def parse_pubmed_summary(uid, it, file, loc, query=""):
    ids = {a.get("idtype"): a.get("value") for a in it.get("articleids") or [] if isinstance(a, dict)}
    authors = [a.get("name", "") for a in it.get("authors") or [] if isinstance(a, dict) and a.get("name")]
    ptypes = it.get("pubtype") or []
    r = new_record("pubmed", file, loc, pmid=uid, doi=ids.get("doi", ""), pmcid=ids.get("pmc", ""),
                   title=it.get("title", ""), authors=authors, date=it.get("sortpubdate", "") or it.get("pubdate", ""),
                   year=year_of(it.get("pubdate")), venue=it.get("fulljournalname", "") or it.get("source", ""),
                   type="; ".join(ptypes), volume=it.get("volume", ""), issue=it.get("issue", ""),
                   pages=it.get("pages", ""), query=query,
                   dates={k: it.get(k) for k in ("epubdate", "pubdate", "sortpubdate") if it.get(k)})
    for t in ptypes:
        if re.search(r"retract", t, re.I):
            r["flags"].append("retraction_type")
    return finish(r)


def parse_generic_item(it, file, loc, db="generic", query=""):
    g = {k.lower().replace("-", "_").replace(" ", "_"): v for k, v in it.items()}

    def pick(*ks):
        for k in ks:
            v = g.get(k)
            if v not in (None, "", []):
                return v
        return ""
    au = pick("authors", "author", "author_list", "authorstring", "creators", "first_author")
    if isinstance(au, str):
        au = [x.strip() for x in re.split(r";|, (?=[A-Z][a-z])| and ", au) if x.strip()]
    elif isinstance(au, list):
        au = [a if isinstance(a, str) else (a.get("name") or a.get("full_name") or
              ", ".join(x for x in [a.get("family", ""), a.get("given", "")] if x)) for a in au if a]
    t = pick("title", "article_title", "display_name", "name")
    if isinstance(t, list):
        t = t[0] if t else ""
    v = pick("venue", "journal", "container_title", "journal_title", "source", "publication")
    if isinstance(v, list):
        v = v[0] if v else ""
    if isinstance(v, dict):
        v = v.get("title") or v.get("name") or ""
    refs = pick("references", "cited_dois", "reference_dois", "referenced_works")
    refl = []
    if isinstance(refs, list):
        for x in refs:
            if isinstance(x, str):
                refl.append({"doi": norm_doi(x), "key": x, "text": "", "loc": file + "::" + loc + ".references"})
            elif isinstance(x, dict):
                refl.append({"doi": norm_doi(x.get("doi") or x.get("DOI")), "key": x.get("id", ""),
                             "text": str(x.get("title") or x.get("unstructured") or "")[:200], "loc": file + "::" + loc + ".references"})
    date = pick("date", "publication_date", "published", "pub_date", "first_publication_date", "posted")
    r = new_record(db, file, loc, doi=str(pick("doi") or ""), pmid=str(pick("pmid") or ""),
                   pmcid=str(pick("pmcid") or ""), arxiv=str(pick("arxiv", "arxiv_id") or ""), title=str(t),
                   authors=au or [], year=year_of(pick("year", "pub_year", "publication_year") or date),
                   date=str(date) if not isinstance(date, dict) else "", venue=str(v or ""),
                   type=str(pick("type", "doc_type", "pub_type", "publication_type") or ""),
                   abstract=str(pick("abstract", "abstract_text", "summary") or ""),
                   cited_by=pick("cited_by", "citation_count", "cited_by_count", "citedbycount") or None,
                   references=refl, query=query)
    for k in ("status", "retracted", "is_retracted", "version", "update_type", "notice"):
        if g.get(k) not in (None, "", False):
            r["other_ids"][k] = g.get(k)
            if re.search(r"retract", str(g.get(k)), re.I) or (k in ("retracted", "is_retracted") and g.get(k) is True):
                r["flags"].append("retracted")
    if pick("id") and not any([r["doi"], r["pmid"]]):
        r["other_ids"]["id"] = str(pick("id"))
    return finish(r)


def looks_like_record(d):
    if not isinstance(d, dict):
        return False
    keys = {k.lower() for k in d}
    has_title = bool(keys & {"title", "article_title", "display_name"})
    has_id = bool(keys & {"doi", "pmid", "pmcid", "id", "paperid", "arxiv", "url"})
    return has_title and (has_id or bool(keys & {"authors", "author", "year", "pubyear", "journal"}))


# ----------------------------------------------------------------------------------------------- responses
def _req_meta(d):
    meta = {}
    for k in ("request", "query", "params", "url", "status", "status_code", "http_status", "error", "errors",
              "fetched_at", "retrieved_at", "timestamp", "endpoint", "source", "database", "note", "message_type"):
        if isinstance(d, dict) and k in d and not isinstance(d[k], (list,)) and k != "message":
            v = d[k]
            if isinstance(v, dict):
                v = {kk: vv for kk, vv in v.items() if not isinstance(vv, (dict, list))}
            meta[k] = v
    return meta


def parse_response(obj, file):
    """Return (db, records, edges, meta). Unknown structures fall back to a record-like walker."""
    recs, edges, meta = [], [], {"file": file}
    db = "unknown"
    o = obj
    # unwrap {"request":..., "response": {...}} wrappers
    for _ in range(3):
        if isinstance(o, dict):
            meta.update({("wrapper_" + k): v for k, v in _req_meta(o).items()})
            inner = None
            for k in ("response", "body", "json", "payload", "raw", "content"):
                if k in o and isinstance(o[k], (dict, list)):
                    inner = o[k]
                    meta["unwrapped"] = (meta.get("unwrapped", "$") + "." + k)
                    break
                if k in o and isinstance(o[k], str) and o[k].strip()[:1] in "{[":
                    try:
                        inner = json.loads(o[k])
                        meta["unwrapped"] = (meta.get("unwrapped", "$") + "." + k)
                        break
                    except Exception:
                        pass
            if inner is None:
                break
            o = inner
    base = meta.get("unwrapped", "$")
    if isinstance(o, dict) and "message" in o and ("message-type" in o or "status" in o):
        db = "crossref"
        meta["status"] = o.get("status")
        meta["message_type"] = o.get("message-type")
        m = o["message"]
        if isinstance(m, dict) and "items" in m:
            q = m.get("query") or {}
            meta["query"] = q.get("search-terms") if isinstance(q, dict) else q
            meta["total"] = m.get("total-results")
            meta["returned"] = len(m.get("items") or [])
            meta["next_cursor"] = m.get("next-cursor")
            for i, it in enumerate(m.get("items") or []):
                r = parse_crossref_item(it, file, "%s.message.items[%d]" % (base, i), meta.get("query") or "")
                r["rank"] = i + 1
                recs.append(r)
        elif isinstance(m, dict) and (m.get("DOI") or m.get("title")):
            meta["returned"] = 1
            recs.append(parse_crossref_item(m, file, base + ".message"))
            # the deposited reference list of a single work: each entry becomes a (thin) record of the cited work
            nref = 0
            for i, ref in enumerate(m.get("reference") or []):
                rr = parse_reference_entry(ref, file, "%s.message.reference[%d]" % (base, i))
                if rr:
                    recs.append(rr)
                    nref += 1
            meta["reference_entries"] = nref
        else:
            meta["returned"] = 0
            meta["error"] = m if isinstance(m, (str, list)) else json.dumps(m)[:300]
    elif isinstance(o, dict) and ("resultList" in o or "citationList" in o or "referenceList" in o or
                                  ("hitCount" in o and "request" in o)):
        db = "europepmc"
        req = o.get("request") or {}
        meta["query"] = req.get("queryString") or req.get("query") or ""
        meta["total"] = o.get("hitCount")
        meta["next_cursor"] = o.get("nextCursorMark")
        if "resultList" in o:
            items = (o.get("resultList") or {}).get("result") or []
            meta["returned"] = len(items)
            for i, it in enumerate(items):
                r = parse_epmc_item(it, file, "%s.resultList.result[%d]" % (base, i), meta["query"])
                r["rank"] = i + 1
                recs.append(r)
        for lk, ik, kind in (("citationList", "citation", "citations"), ("referenceList", "reference", "references")):
            if lk in o:
                items = (o.get(lk) or {}).get(ik) or []
                meta["returned"] = len(items)
                seed = "%s:%s" % (req.get("source", ""), req.get("id", "")) if req.get("id") else ""
                meta["seed"] = seed
                meta["kind"] = kind
                for i, it in enumerate(items):
                    r = parse_epmc_item(it, file, "%s.%s.%s[%d]" % (base, lk, ik, i))
                    if not r["title"] and not r["doi"] and not r["pmid"]:
                        r["title"] = strip_tags(it.get("title") or it.get("unstructured", "") or "")
                    recs.append(r)
                    edges.append({"kind": kind, "seed": seed, "other": r, "loc": r["locator"]})
    elif isinstance(o, dict) and "esearchresult" in o:
        db = "pubmed"
        es = o["esearchresult"]
        meta["query"] = es.get("querytranslation") or es.get("query", "")
        meta["total"] = es.get("count")
        meta["returned"] = len(es.get("idlist") or [])
        meta["pmids_only"] = es.get("idlist") or []
    elif isinstance(o, dict) and "result" in o and isinstance(o["result"], dict) and "uids" in o["result"]:
        db = "pubmed"
        uids = o["result"].get("uids") or []
        meta["returned"] = len(uids)
        for i, u in enumerate(uids):
            it = o["result"].get(u) or {}
            recs.append(parse_pubmed_summary(u, it, file, "%s.result['%s']" % (base, u)))
    elif isinstance(o, dict) and "results" in o and isinstance(o["results"], list) and \
            (o.get("meta") is not None or any(isinstance(x, dict) and "authorships" in x for x in o["results"][:3])):
        db = "openalex"
        meta["total"] = (o.get("meta") or {}).get("count")
        meta["returned"] = len(o["results"])
        for i, it in enumerate(o["results"]):
            r = parse_openalex_item(it, file, "%s.results[%d]" % (base, i))
            r["rank"] = i + 1
            recs.append(r)
    elif isinstance(o, dict) and ("authorships" in o or str(o.get("id", "")).startswith("https://openalex.org/")):
        db = "openalex"
        meta["returned"] = 1
        recs.append(parse_openalex_item(o, file, base))
    elif isinstance(o, dict) and "data" in o and isinstance(o["data"], list) and \
            any(isinstance(x, dict) and ("paperId" in x or "citingPaper" in x or "citedPaper" in x) for x in o["data"][:3]):
        db = "semanticscholar"
        meta["total"] = o.get("total")
        meta["returned"] = len(o["data"])
        for i, it in enumerate(o["data"]):
            kind = "citations" if "citingPaper" in it else ("references" if "citedPaper" in it else "")
            p = it.get("citingPaper") or it.get("citedPaper") or it
            r = parse_s2_item(p, file, "%s.data[%d]" % (base, i))
            r["rank"] = i + 1
            recs.append(r)
            if kind:
                edges.append({"kind": kind, "seed": "", "other": r, "loc": r["locator"]})
    elif isinstance(o, dict) and "paperId" in o:
        db = "semanticscholar"
        recs.append(parse_s2_item(o, file, base))
    else:
        db = "generic"
        _walk(o, file, base, recs, meta)
    if isinstance(o, dict):
        meta.update({k: v for k, v in _req_meta(o).items() if k not in meta})
    if not meta.get("query"):
        url = ""
        for k in ("wrapper_request", "wrapper_url", "request", "url"):
            v = meta.get(k)
            if isinstance(v, dict):
                v = v.get("url") or v.get("queryString") or ""
            if isinstance(v, str) and v:
                url = v
                break
        if url:
            from urllib.parse import urlparse, parse_qsl
            u = urlparse(url)
            qs = [(k, v) for k, v in parse_qsl(u.query) if re.search(r"^(query|search|term|q|filter|bibliographic)", k)]
            meta["query"] = "; ".join("%s=%s" % kv for kv in qs) or u.path
            meta["endpoint"] = "%s://%s%s" % (u.scheme, u.netloc, u.path)
            if db in ("generic", "unknown"):
                for pat, name in (("crossref", "crossref"), ("ebi.ac.uk|europepmc", "europepmc"), ("openalex", "openalex"),
                                  ("semanticscholar", "semanticscholar"), ("ncbi.nlm.nih.gov", "pubmed"), ("arxiv", "arxiv")):
                    if re.search(pat, u.netloc):
                        db = name
                        break
    if db == "semanticscholar" and any(not e.get("seed") for e in edges):
        # seed of a saved /paper/<id>/citations|references response comes from the request URL
        url = ""
        for k in ("wrapper_request", "wrapper_url", "request", "url", "endpoint"):
            v = meta.get(k)
            if isinstance(v, dict):
                v = v.get("url") or ""
            if isinstance(v, str) and "/paper/" in v:
                url = v
                break
        m = re.search(r"/paper/(.+?)/(citations|references)(?:[/?#]|$)", url)
        if m:
            from urllib.parse import unquote
            pid = unquote(m.group(1))
            seed = (pid[4:] if pid.upper().startswith("DOI:") else
                    "PMID:" + pid[5:] if pid.upper().startswith("PMID:") else
                    "arxiv:" + pid[6:] if pid.upper().startswith("ARXIV:") else pid)
            meta["seed"], meta["kind"] = seed, m.group(2)
            for e in edges:
                if not e.get("seed"):
                    e["seed"] = seed
    notes = []
    _notice_walk(obj, notes, 0)
    blob = " | ".join(notes)
    m = re.search(r".{0,80}(elided|not authori[sz]ed|forbidden|access denied|permission|paywall|subscription required|"
                  r"rate limit|too many requests|quota|temporarily unavailable|timed? ?out|license restrict).{0,120}", blob, re.I)
    if m:
        meta["access_note"] = m.group(0).strip()[:220]
    for k in ("wrapper_http_status", "wrapper_status_code", "http_status", "status_code"):
        try:
            code = int(meta.get(k))
        except Exception:
            continue
        if code >= 400 and not meta.get("error"):
            meta["error"] = "HTTP %d%s" % (code, (": " + meta["access_note"][:120]) if meta.get("access_note") else "")
    meta["db"] = db
    for r in recs:
        if not r.get("query") and meta.get("query") and not str(meta["query"]).startswith("/"):
            r["query"] = str(meta["query"])[:200]
    meta.setdefault("returned", len(recs))
    if meta.get("returned") == 0 and "error" not in meta:
        meta["empty"] = True
    return db, recs, edges, meta


NOTICE_KEYS = re.compile(r"^(disclaimer|notice|warning|warnings|error|errors|message|status|detail|reason|note)$", re.I)


def _notice_walk(o, out, depth):
    """collect short strings under notice-like keys outside bibliographic records"""
    if depth > 5 or len(out) > 20:
        return
    if isinstance(o, dict):
        for k, v in o.items():
            if isinstance(v, str) and NOTICE_KEYS.match(str(k)) and len(v) < 2000:
                out.append(v)
            elif isinstance(v, (dict, list)) and k not in ("items", "result", "results", "data", "citation", "reference"):
                _notice_walk(v, out, depth + 1)
            elif isinstance(v, dict):
                _notice_walk(v, out, depth + 1)
    elif isinstance(o, list):
        for x in o[:5]:
            _notice_walk(x, out, depth + 1)


def _walk(o, file, path, recs, meta, depth=0):
    if depth > 6:
        return
    if isinstance(o, list):
        n = 0
        for i, x in enumerate(o):
            if looks_like_record(x):
                recs.append(parse_generic_item(x, file, "%s[%d]" % (path, i)))
                n += 1
            elif isinstance(x, (dict, list)):
                _walk(x, file, "%s[%d]" % (path, i), recs, meta, depth + 1)
    elif isinstance(o, dict):
        if looks_like_record(o) and depth > 0:
            recs.append(parse_generic_item(o, file, path))
            return
        for k, v in o.items():
            if isinstance(v, (dict, list)):
                _walk(v, file, "%s.%s" % (path, k), recs, meta, depth + 1)


def parse_arxiv_atom(text, file):
    recs = []
    try:
        root = ET.fromstring(text)
    except Exception:
        return recs
    ns = {"a": "http://www.w3.org/2005/Atom", "x": "http://arxiv.org/schemas/atom"}
    for i, e in enumerate(root.findall("a:entry", ns)):
        g = lambda t: (e.findtext(t, default="", namespaces=ns) or "").strip()
        aid = g("a:id")
        r = new_record("arxiv", file, "$.feed.entry[%d]" % i, arxiv=aid, title=g("a:title"),
                       authors=[(a.findtext("a:name", default="", namespaces=ns) or "").strip()
                                for a in e.findall("a:author", ns)],
                       date=g("a:published")[:10], abstract=g("a:summary"), doi=g("x:doi"), venue="arXiv",
                       type="preprint", dates={"published": g("a:published"), "updated": g("a:updated")},
                       url=aid)
        r["other_ids"]["arxiv_version"] = (re.search(r"v(\d+)$", aid) or [None, ""])[1] if aid else ""
        recs.append(finish(r))
    return recs


# ----------------------------------------------------------------------------------------------- documents
def doc_text(path, max_pages=40):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        try:
            out = subprocess.run(["pdftotext", "-layout", "-l", str(max_pages), path, "-"], capture_output=True,
                                 timeout=40)
            if out.returncode == 0 and out.stdout.strip():
                return out.stdout.decode("utf-8", "replace"), "pdftotext"
        except Exception:
            pass
        try:
            import fitz  # optional
            d = fitz.open(path)
            return "\f".join(d[i].get_text() for i in range(min(len(d), max_pages))), "pymupdf"
        except Exception:
            return "", "unreadable"
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read(), "text"
    except Exception:
        return "", "unreadable"


def parse_document(path, rel):
    text, how = doc_text(path)
    ext = os.path.splitext(path)[1].lower()
    title, doi, authors, year, venue = "", "", [], None, ""
    if ext in (".html", ".htm", ".xml", ".nxml"):
        def meta(name):
            m = re.search(r'<meta[^>]+name=["\']%s["\'][^>]+content=["\']([^"\']+)' % re.escape(name), text, re.I)
            return html.unescape(m.group(1)) if m else ""
        title = meta("citation_title") or meta("dc.title")
        doi = meta("citation_doi") or meta("dc.identifier")
        authors = re.findall(r'<meta[^>]+name=["\']citation_author["\'][^>]+content=["\']([^"\']+)', text, re.I)
        year = year_of(meta("citation_publication_date") or meta("citation_date"))
        venue = meta("citation_journal_title")
        if not title:
            m = re.search(r"<article-title[^>]*>(.*?)</article-title>", text, re.S) or \
                re.search(r"<title[^>]*>(.*?)</title>", text, re.S)
            title = strip_tags(m.group(1)) if m else ""
        if not doi:
            m = re.search(r'<article-id[^>]+pub-id-type="doi"[^>]*>([^<]+)<', text)
            doi = m.group(1) if m else ""
        plain = strip_tags(re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", text, flags=re.S | re.I))
    else:
        plain = text
    head = plain.lstrip()[:3000]
    pm = re.match(r"\d+\.\s+(.+?)\.\s+((?:19|20)\d\d)\b", head)
    if pm and not title:   # PubMed 'abstract' text export: citation line, blank line, title paragraph
        venue = venue or pm.group(1).strip()
        year = year or int(pm.group(2))
        paras = re.split(r"\n\s*\n", head)
        if len(paras) > 1:
            title = re.sub(r"\s+", " ", paras[1]).strip()
        am = re.search(r"Author information:.*?\n\s*\n(.*?)\n\s*\n", plain, re.S)
        if am:
            abstract_guess = re.sub(r"\s+", " ", am.group(1)).strip()
        else:
            abstract_guess = ""
        pmid_m = re.search(r"PMID:\s*(\d+)", plain)
        pmid_doc = pmid_m.group(1) if pmid_m else ""
    else:
        abstract_guess, pmid_doc = "", ""
    if not doi:
        m = DOI_RE.search(plain[:6000])
        doi = m.group(1) if m else ""
    if not title and ext == ".pdf":
        try:
            info = subprocess.run(["pdfinfo", path], capture_output=True, timeout=20).stdout.decode("utf-8", "replace")
            m = re.search(r"^Title:\s*(.+)$", info, re.M)
            t = m.group(1).strip() if m else ""
            if 15 <= len(t) <= 300 and not re.search(r"\.(docx?|pdf|tex|dvi)$|^untitled|^microsoft|^title$", t, re.I):
                title = t
        except Exception:
            pass
    if not title:
        for line in plain.splitlines()[:80]:
            s = re.sub(r"\s{2,}", " ", line.strip())
            if 15 <= len(s) <= 250 and not DOI_RE.search(s) and not re.search(
                    r"journal|vol\.|copyright|http|@|received|accepted|licen[cs]|permission|attribution|reproduce|"
                    r"arxiv|preprint|all rights|published|citation:|correspond|university|institute|department|"
                    r"^abstract|^\d", s, re.I) and len(s.split()) >= 3:
                title = s
                break
    am = ARXIV_RE.search(plain[:5000]) or re.search(r"arXiv:(\d{4}\.\d{4,5})(v\d+)?", plain[:20000])
    arxiv_doc = am.group(1) if am else ""
    all_dois = []
    for m in DOI_RE.finditer(plain):
        d = norm_doi(m.group(1))
        if d and d not in all_dois:
            all_dois.append(d)
    if not abstract_guess and ext not in (".xml", ".nxml"):
        am2 = re.search(r"\bA(?:BSTRACT|bstract)\b[\s.:—-]*(.{200,2500}?)(?:\n\s*\n\s*(?:\d\.?\s+)?(?:Introduction|INTRODUCTION|Keywords|KEYWORDS|1\s)|$)",
                        plain[:15000], re.S)
        if am2:
            abstract_guess = re.sub(r"\s+", " ", am2.group(1)).strip()[:2500]
    if not abstract_guess and ext in (".xml", ".nxml"):
        am = re.search(r"<abstract[^>]*>(.*?)</abstract>", text, re.S)
        abstract_guess = strip_tags(am.group(1)) if am else ""
    r = new_record("local_document", rel, "$", doi=doi, title=title, authors=authors, year=year, venue=venue,
                   type="document", pmid=pmid_doc, abstract=abstract_guess, arxiv=arxiv_doc)
    r["doc"] = {"path": rel, "extract": how, "chars": len(plain.strip()), "dois_in_text": all_dois[:400],
                "doi_source": "metadata/first-pages" if doi else ""}
    return finish(r), plain


# ----------------------------------------------------------------------------------------------- reference-manager exports
RIS_MAP = {"TI": "title", "T1": "title", "AU": "authors", "A1": "authors", "PY": "year", "Y1": "year", "DA": "date",
           "JO": "venue", "JF": "venue", "T2": "venue", "JA": "venue", "DO": "doi", "AB": "abstract", "N2": "abstract",
           "TY": "type", "UR": "url", "VL": "volume", "IS": "issue", "SP": "pages"}


def parse_ris(text, rel):
    """RIS (.ris / EndNote / Zotero export). One record per TY ... ER block; locator = rel::record[i]."""
    recs, cur, i = [], None, 0
    for line in text.splitlines():
        m = re.match(r"^([A-Z][A-Z0-9])  -\s?(.*)$", line)
        if not m:
            continue
        tag, val = m.group(1), m.group(2).strip()
        if tag == "TY":
            cur = {"authors": [], "an": []}
        if cur is None:
            continue
        if tag == "ER":
            i += 1
            pm = ""
            for a in cur["an"]:
                mm = re.search(r"(?:PMID|pmid)[:\s]*(\d{5,9})", a)
                pm = pm or (mm.group(1) if mm else "")
            r = new_record("export", rel, "record[%d]" % i, doi=cur.get("doi", ""), pmid=pm, title=cur.get("title", ""),
                           authors=cur["authors"], year=year_of(cur.get("year") or cur.get("date")), venue=cur.get("venue", ""),
                           type=("journal-article" if cur.get("type") == "JOUR" else cur.get("type", "")),
                           abstract=cur.get("abstract", ""), url=cur.get("url", ""))
            recs.append(finish(r))
            cur = None
            continue
        if tag in ("AN", "M1", "C1", "ID"):
            cur["an"].append(val)
        k = RIS_MAP.get(tag)
        if k == "authors":
            cur["authors"].append(val)
        elif k and k not in cur:
            cur[k] = val
    return recs


def parse_bibtex(text, rel):
    recs = []
    for i, m in enumerate(re.finditer(r"@(\w+)\s*\{\s*([^,]*),(.*?)\n\}", text, re.S)):
        body = m.group(3)
        f = {}
        for fm in re.finditer(r"(\w+)\s*=\s*(\{(?:[^{}]|\{[^{}]*\})*\}|\"[^\"]*\"|\d+)", body):
            f[fm.group(1).lower()] = fm.group(2).strip("{}\"").replace("{", "").replace("}", "")
        au = [a.strip() for a in re.split(r"\s+and\s+", f.get("author", "")) if a.strip()]
        r = new_record("export", rel, "entry[%d:%s]" % (i + 1, m.group(2).strip()), doi=f.get("doi", ""),
                       pmid=f.get("pmid", ""), title=f.get("title", ""), authors=au, year=year_of(f.get("year")),
                       venue=f.get("journal") or f.get("booktitle") or "",
                       type="journal-article" if m.group(1).lower() == "article" else m.group(1).lower(),
                       abstract=f.get("abstract", ""), url=f.get("url", ""))
        recs.append(finish(r))
    return recs


def parse_medline(text, rel):
    """PubMed MEDLINE / .nbib export: blocks separated by blank lines, tags 'PMID- ', 'TI  - ' ..."""
    recs = []
    for i, blk in enumerate(re.split(r"\n\s*\n(?=PMID-)", text.strip())):
        f, last = {}, None
        for line in blk.splitlines():
            m = re.match(r"^([A-Z]{2,4})\s*-\s(.*)$", line)
            if m:
                last = m.group(1)
                f.setdefault(last, []).append(m.group(2).strip())
            elif last and line.startswith("      "):
                f[last][-1] += " " + line.strip()
        if not f.get("PMID"):
            continue
        doi = ""
        for x in f.get("LID", []) + f.get("AID", []):
            if "[doi]" in x:
                doi = x.replace("[doi]", "").strip()
                break
        r = new_record("export", rel, "record[%d]" % (i + 1), pmid=f["PMID"][0], doi=doi,
                       title=" ".join(f.get("TI", [])), authors=f.get("AU", []) or f.get("FAU", []),
                       year=year_of((f.get("DP") or [""])[0]), venue=(f.get("JT") or f.get("TA") or [""])[0],
                       type="; ".join(f.get("PT", [])), abstract=" ".join(f.get("AB", [])))
        recs.append(finish(r))
    return recs


EXPORT_EXT = (".ris", ".enw", ".nbib", ".bib", ".medline")
CASE_TEXT_NAME = re.compile(r"protocol|criteria|criterion|standard|guideline|guide|readme|instruction|codebook|rubric|"
                            r"question|scope|query|queries|search_?log|note|标准|协议|说明|指南|规则|问题", re.I)
ANNOT_COL = re.compile(r"review|screen|opinion|vote|annotat|rater|judge|assessor|decision|verdict|label|意见|标注|判定|筛选", re.I)
RANK_COL = re.compile(r"(^|_)rank|position|order|score|排序|位次|名次", re.I)


def strip_comment_lines(raw):
    """leading '#' lines of a CSV are a note (e.g. 'SYNTHETIC INPUT FIXTURE ...'); returns (note, rest)"""
    lines = raw.splitlines(True)
    note = []
    while lines and lines[0].lstrip().lstrip('"').startswith("#"):
        note.append(lines.pop(0).strip().strip('"').lstrip("#").strip().strip(",").strip('"'))
    return " ".join(note), "".join(lines)


def is_case_text(rel, text):
    """a plain-text/markdown file that states the case (protocol, criteria, notes), not a paper"""
    ext = os.path.splitext(rel)[1].lower()
    if ext not in (".md", ".txt", ".markdown", ".rst"):
        return False
    head = text[:4000]
    paperish = bool(re.search(r"PMID:\s*\d|\bdoi:\s*10\.|Author information|^\s*Abstract\b", head, re.I | re.M))
    if CASE_TEXT_NAME.search(os.path.basename(rel)) and not paperish:
        return True
    return ext in (".md", ".markdown") and not paperish


# ----------------------------------------------------------------------------------------------- inventory
DOC_EXT = (".pdf", ".txt", ".md", ".html", ".htm", ".xml", ".nxml", ".tex")


def _export_sig(p):
    with open(p, encoding="utf-8", errors="replace") as f:
        h = f.read(4000)
    return bool(re.search(r"^TY  - |^PMID- |^@article\s*\{", h, re.M))


def load_inputs(inp):
    """Walk the input dir. Returns dict with records, edges, responses, documents, other_files, errors."""
    out = {"records": [], "edges": [], "responses": [], "documents": [], "other": [], "errors": [], "texts": {},
           "tables": [], "case_texts": [], "annotations": [], "configs": []}
    files = []
    for dp, dn, fn in os.walk(inp):
        dn.sort()
        for f in sorted(fn):
            files.append(os.path.join(dp, f))
    for p in files:
        rel = os.path.relpath(p, inp)
        if rel in ("case.json", "task.md"):
            continue
        ext = os.path.splitext(p)[1].lower()
        size = os.path.getsize(p)
        try:
            if ext == ".json" or ext == ".jsonl" or ext == ".ndjson":
                objs = []
                with open(p, encoding="utf-8", errors="replace") as f:
                    raw = f.read()
                try:
                    objs = [json.loads(raw)]
                except Exception:
                    for ln, line in enumerate(raw.splitlines()):
                        line = line.strip()
                        if line:
                            try:
                                objs.append(json.loads(line))
                            except Exception:
                                out["errors"].append({"file": rel, "line": ln + 1, "error": "json parse"})
                for k, obj in enumerate(objs):
                    fname = rel if len(objs) == 1 else "%s#L%d" % (rel, k + 1)
                    db, recs, edges, meta = parse_response(obj, fname)
                    edge_like = _edge_list(obj, fname)
                    if edge_like:
                        out["edges"].extend(edge_like)
                        meta["edge_rows"] = len(edge_like)
                    meta["size"] = size
                    if not recs and not edges and not edge_like and size < 8000 and not (meta.get("error") or meta.get("wrapper_error")) \
                            and db in ("generic", "unknown"):
                        out["configs"].append({"file": fname, "text": json.dumps(obj, ensure_ascii=False)[:3000]})
                    out["responses"].append(meta)
                    out["records"].extend(recs)
                    out["edges"].extend(edges)
            elif ext in EXPORT_EXT or (ext == ".txt" and size < 5e6 and _export_sig(p)):
                with open(p, encoding="utf-8", errors="replace") as f:
                    raw = f.read()
                note, raw = strip_comment_lines(raw)
                if re.search(r"^PMID-", raw, re.M):
                    recs, fmt = parse_medline(raw, rel), "medline"
                elif re.search(r"^@\w+\s*\{", raw, re.M):
                    recs, fmt = parse_bibtex(raw, rel), "bibtex"
                else:
                    recs, fmt = parse_ris(raw, rel), "ris"
                out["records"].extend(recs)
                out["responses"].append({"file": rel, "db": "export", "format": fmt, "returned": len(recs), "size": size,
                                         "note": note[:300], "empty": not recs})
            elif ext in (".csv", ".tsv"):
                with open(p, encoding="utf-8", errors="replace", newline="") as f:
                    note, raw = strip_comment_lines(f.read())
                rows = list(csv.DictReader(io.StringIO(raw), delimiter="\t" if ext == ".tsv" else ","))
                rows = [{(k or "").strip(): v for k, v in r_.items() if k} for r_ in rows]
                cols = [c.lower() for c in (rows[0].keys() if rows else [])]
                el = _edge_list(rows, rel)
                n_annot = sum(1 for c in cols if ANNOT_COL.search(c))
                has_title = any(c in cols for c in ("title", "article_title"))
                if n_annot and (not has_title or n_annot >= 2) and not RANK_COL.search(" ".join(cols)):
                    out["annotations"].append({"file": rel, "note": note[:300], "columns": list(rows[0].keys()) if rows else [],
                                               "rows": rows[:300], "n_rows": len(rows)})
                    continue
                if has_title and any(RANK_COL.search(c) for c in cols):
                    out["tables"].append({"file": rel, "columns": cols[:20], "rows": len(rows), "note": note[:300],
                                          "kind": "input_ranking", "data": rows[:300]})
                if el:
                    out["edges"].extend(el)
                    out["responses"].append({"file": rel, "db": "edge_table", "returned": len(el), "size": size})
                elif any(c in cols for c in ("title", "doi")):
                    n0 = len(out["records"])
                    for i, row in enumerate(rows):
                        if looks_like_record({k: v for k, v in row.items() if k}) or row.get("doi") or row.get("DOI"):
                            out["records"].append(parse_generic_item({k: v for k, v in row.items() if k}, rel,
                                                                     "row[%d]" % (i + 2), db="table"))
                    out["responses"].append({"file": rel, "db": "table", "returned": len(out["records"]) - n0,
                                             "size": size, "columns": cols[:20]})
                else:
                    out["tables"].append({"file": rel, "columns": cols[:20], "rows": len(rows)})
            elif ext == ".xml" and size < 5e6:
                with open(p, encoding="utf-8", errors="replace") as f:
                    t = f.read()
                if "<feed" in t[:500] and "arxiv" in t[:3000].lower():
                    recs = parse_arxiv_atom(t, rel)
                    out["records"].extend(recs)
                    tm = re.search(r"<opensearch:totalResults[^>]*>(\d+)<", t)
                    qm = re.search(r"<title[^>]*>\s*arXiv Query:\s*(.*?)</title>", t, re.S)
                    out["responses"].append({"file": rel, "db": "arxiv", "returned": len(recs), "size": size,
                                             "total": int(tm.group(1)) if tm else None,
                                             "query": html.unescape(qm.group(1)).strip()[:200] if qm else ""})
                    for r in recs:
                        r["query"] = r.get("query") or (html.unescape(qm.group(1)).strip()[:200] if qm else "")
                else:
                    r, plain = parse_document(p, rel)
                    out["documents"].append(r)
                    out["texts"][rel] = plain
            elif ext in DOC_EXT:
                if ext in (".md", ".txt", ".markdown", ".rst") and size < 2e5:
                    with open(p, encoding="utf-8", errors="replace") as f:
                        t0 = f.read()
                    if is_case_text(rel, t0):
                        out["case_texts"].append({"file": rel, "text": t0, "chars": len(t0)})
                        continue
                r, plain = parse_document(p, rel)
                out["documents"].append(r)
                out["texts"][rel] = plain
            else:
                out["other"].append({"file": rel, "size": size})
        except Exception as e:  # never die on one file
            out["errors"].append({"file": rel, "error": "%s: %s" % (type(e).__name__, str(e)[:200])})
    return out


def _edge_list(obj, file):
    """Generic citation-edge tables: rows with citing/cited or source/target (DOIs or ids)."""
    rows = obj if isinstance(obj, list) else None
    if isinstance(obj, dict):
        for k in ("edges", "links", "citations", "reference_graph", "graph", "citation_edges"):
            v = obj.get(k)
            if isinstance(v, list):
                rows = v
                break
            if isinstance(v, dict) and isinstance(v.get("edges"), list):
                rows = v["edges"]
                break
    if not rows or not isinstance(rows[0], dict):
        return []
    pairs = [("citing", "cited"), ("source", "target"), ("from", "to"), ("citing_doi", "cited_doi"),
             ("src", "dst"), ("paper", "reference")]
    keys = {k.lower(): k for k in rows[0].keys()}
    for a, b in pairs:
        if a in keys and b in keys:
            out = []
            for i, row in enumerate(rows):
                if not isinstance(row, dict):
                    continue
                out.append({"kind": "edge_table", "citing": str(row.get(keys[a], "")).strip(),
                            "cited": str(row.get(keys[b], "")).strip(), "loc": "%s::$[%d]" % (file, i),
                            "attrs": {k: v for k, v in row.items() if k not in (keys[a], keys[b]) and
                                      not isinstance(v, (dict, list))}})
            return out
    return []


# ----------------------------------------------------------------------------------------------- clustering
class UF:
    def __init__(self, n):
        self.p = list(range(n))

    def f(self, x):
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def u(self, a, b):
        a, b = self.f(a), self.f(b)
        if a != b:
            self.p[max(a, b)] = min(a, b)


def id_keys(r):
    ks = []
    if r.get("doi"):
        ks.append("doi:" + r["doi"])
    if r.get("pmid"):
        ks.append("pmid:" + r["pmid"])
    if r.get("pmcid"):
        ks.append("pmcid:" + r["pmcid"])
    if r.get("arxiv"):
        ks.append("arxiv:" + r["arxiv"])
    if r.get("openalex"):
        ks.append("openalex:" + r["openalex"].lower())
    if r.get("s2"):
        ks.append("s2:" + r["s2"])
    if r.get("doi") and re.search(r"\.s\d{3}$", r["doi"]):
        ks.append("doi:" + re.sub(r"\.s\d{3}$", "", r["doi"]))   # supplementary component -> its article
    return ks


def cluster(records, merge_versions=True):
    """Cluster records into works. Same-work evidence: shared identifier; or identical normalised title + year
    within 1 + same first-author family. Versions (preprint <-> published) linked by Crossref relations or by an
    identical normalised title with a preprint flag become one work with a version list when merge_versions."""
    n = len(records)
    uf = UF(n)
    why = {}
    by_key = {}
    for i, r in enumerate(records):
        for k in id_keys(r):
            if k in by_key:
                uf.u(by_key[k], i)
                why.setdefault(uf.f(i), set()).add("shared_id " + k)
            else:
                by_key[k] = i
    by_title = {}
    for i, r in enumerate(records):
        tk = title_key(r.get("title"))
        if len(tk) < 12:
            continue
        by_title.setdefault(tk, []).append(i)
    version_links = []
    for tk, idx in by_title.items():
        for a in idx[:1] if len(idx) > 6 else idx:
            for b in idx:
                if a >= b or uf.f(a) == uf.f(b):
                    continue
                ra, rb = records[a], records[b]
                ya, yb = ra.get("year"), rb.get("year")
                fa = fam(ra["authors"][0]) if ra.get("authors") else ""
                fb = fam(rb["authors"][0]) if rb.get("authors") else ""
                author_ok = (not fa or not fb or fa == fb)
                ids_conflict = ra.get("doi") and rb.get("doi") and ra["doi"] != rb["doi"]
                year_ok = (ya is None or yb is None or abs(ya - yb) <= 1)
                if not author_ok:
                    continue
                if ids_conflict:
                    pre = ("preprint" in ra["flags"]) != ("preprint" in rb["flags"])
                    if merge_versions and pre and (ya is None or yb is None or abs(ya - yb) <= 3):
                        version_links.append((a, b, "same normalised title, one preprint, different DOIs"))
                    else:
                        version_links.append((a, b, "same normalised title, different DOIs (review: version, "
                                                    "erratum or same-title different paper)"))
                    continue
                if year_ok:
                    uf.u(a, b)
                    why.setdefault(uf.f(a), set()).add("title+year+first_author match")
    # explicit Crossref/EPMC version relations
    for i, r in enumerate(records):
        for rel in r.get("relations") or []:
            t = rel.get("type", "")
            if re.search(r"preprint|is-version-of|has-version|is-same-as|component-of", t):
                k = "doi:" + norm_doi(rel.get("id", "")) if rel.get("id_type", "doi") == "doi" else ""
                if k in by_key:
                    version_links.append((i, by_key[k], "relation " + t))
    if merge_versions:
        for a, b, w in version_links:
            if w.startswith("relation") or "one preprint" in w:
                uf.u(a, b)
                why.setdefault(uf.f(a), set()).add("version link: " + w)
    groups = {}
    for i in range(n):
        groups.setdefault(uf.f(i), []).append(i)
    works = []
    for root, idx in groups.items():
        w = merge_work([records[i] for i in idx])
        ev = set()
        if len(idx) > 1:
            for a_ in idx:
                for b_ in idx:
                    if a_ < b_:
                        for k in set(id_keys(records[a_])) & set(id_keys(records[b_])):
                            ev.add("shared_id " + k)
            ev |= {x for x in why.get(root, set()) if not x.startswith("shared_id")}
            if not ev:
                ev = set(why.get(root, set()))
        w["merge_evidence"] = sorted(ev)
        works.append(w)
    # possible duplicates kept apart (for human review): high title similarity, different works
    possible = []
    tk_list = [(w, title_key(w["title"])) for w in works]
    by_first = {}
    for w, tk in tk_list:
        toks = tokens(w["title"])
        if toks:
            by_first.setdefault(toks[0], []).append(w)
    seen = set()
    for _, ws in by_first.items():
        if len(ws) > 60:
            ws = ws[:60]
        for i in range(len(ws)):
            for j in range(i + 1, len(ws)):
                a, b = ws[i], ws[j]
                s = jaccard(a["title"], b["title"])
                if s >= 0.75:
                    key = tuple(sorted([id(a), id(b)]))
                    if key not in seen:
                        seen.add(key)
                        possible.append((a, b, round(s, 2)))
    unmerged = [(records[a], records[b], w) for a, b, w in version_links if uf.f(a) != uf.f(b)]
    return works, possible, unmerged


def merge_work(recs):
    recs = sorted(recs, key=lambda r: (DB_PRIORITY.index(r["db"]) if r["db"] in DB_PRIORITY else 99,
                                       "supplementary_component" in r["flags"], "preprint" in r["flags"], r["locator"]))
    w = {"records": [r["locator"] for r in recs], "dbs": sorted(set(r["db"] for r in recs)),
         "field_source": {}, "conflicts": [], "flags": sorted(set(f for r in recs for f in r["flags"])),
         "versions": [], "queries": sorted(set(r["query"] for r in recs if r.get("query")))}
    pub = [r for r in recs if "preprint" not in r["flags"] and "supplementary_component" not in r["flags"]] or recs
    for f in ("title", "authors", "year", "venue", "doi", "pmid", "pmcid", "arxiv", "openalex", "s2", "type",
              "abstract", "date", "volume", "issue", "pages", "url"):
        val, src = "", ""
        for r in (pub + [x for x in recs if x not in pub]):
            if r.get(f) not in (None, "", []):
                val, src = r[f], r["locator"]
                break
        w[f] = val
        if src:
            w["field_source"][f] = src
    w["cited_by"] = max([r["cited_by"] for r in recs if isinstance(r.get("cited_by"), (int, float))], default=None)
    # conflicts across sources
    ys = sorted(set(r["year"] for r in recs if r.get("year")))
    if len(ys) > 1:
        w["conflicts"].append({"field": "year", "values": {r["locator"]: r["year"] for r in recs if r.get("year")}})
    dois = sorted(set(r["doi"] for r in recs if r.get("doi")))
    if len(dois) > 1:
        w["conflicts"].append({"field": "doi", "values": {r["locator"]: r["doi"] for r in recs if r.get("doi")}})
    tks = set(title_key(r["title"]) for r in recs if r.get("title"))
    if len(tks) > 1:
        w["conflicts"].append({"field": "title", "values": {r["locator"]: r["title"][:120] for r in recs if r.get("title")}})
    vks = set(title_key(re.sub(r"^\s*the\s+", "", r["venue"].replace("&", " and "), flags=re.I))
              for r in recs if r.get("venue") and r["db"] != "crossref_reference")
    if len(vks) > 1:
        w["conflicts"].append({"field": "venue", "values": {r["locator"]: r["venue"] for r in recs if r.get("venue")},
                               "note": "often abbreviation vs full name"})
    npers = lambda r: len([a for a in r["authors"] if not str(a).startswith("[group]")])
    ac = set(npers(r) for r in recs if r.get("authors") and r["db"] not in ("europepmc", "crossref_reference"))
    if len(ac) > 1:
        w["conflicts"].append({"field": "author_count", "values": {r["locator"]: npers(r) for r in recs
                                                                   if r.get("authors") and r["db"] != "crossref_reference"}})
    for c in w["conflicts"]:          # how each conflict was resolved (kept value + rule)
        f = c["field"]
        if f == "author_count":
            c["kept"] = len(w.get("authors") or [])
            c["kept_from"] = w["field_source"].get("authors", "")
        else:
            c["kept"] = w.get(f)
            c["kept_from"] = w["field_source"].get(f, "")
        c["rule"] = "precedence %s; published version before preprint" % " > ".join(
            d for d in DB_PRIORITY if d in w["dbs"])
        if f == "year":
            c["note"] = ("years differ between sources: usually online-first vs issue date, or a preprint/reference "
                         "year; the kept year is the publication year of the highest-precedence record")
    if any("preprint" in r["flags"] for r in recs) and any("preprint" not in r["flags"] for r in recs):
        w["versions"] = [{"locator": r["locator"], "doi": r.get("doi"), "preprint": "preprint" in r["flags"],
                          "year": r.get("year")} for r in recs]
    refs = []
    for r in recs:
        refs.extend(r.get("references") or [])
    w["references"] = refs
    w["dates"] = {}
    for r in recs:
        for k, v in (r.get("dates") or {}).items():
            w["dates"].setdefault("%s.%s" % (r["db"], k), v)
    w["other_ids"] = {}
    for r in recs:
        for k, v in (r.get("other_ids") or {}).items():
            w["other_ids"].setdefault(k, v)
    w["record_dates"] = {r["locator"]: {"%s.%s" % (r["db"], k): v for k, v in (r.get("dates") or {}).items()}
                         for r in recs if r.get("dates")}
    w["missing"] = [f for f in ("title", "authors", "year", "venue", "doi") if not w.get(f)]
    w["ranks"] = {r["locator"]: r["rank"] for r in recs if r.get("rank")}
    return w


def work_label(w):
    a = fam(w["authors"][0]).capitalize() if w.get("authors") else "?"
    return "%s %s | %s" % (a, w.get("year") or "n.d.", (w.get("title") or "(no title)")[:90])


# ----------------------------------------------------------------------------------------------- scoring
def score_work(w, crit, texts=None):
    """Transparent relevance score. crit: {facets:[{name, terms:[..], weight, required}], exclude_terms:[..],
    year_min, year_max, types_exclude:[..]}. Title hits weigh 2, abstract/doc text 1 (capped)."""
    title = (w.get("title") or "").lower()
    abstract = (w.get("abstract") or "").lower()
    extra = (texts or "").lower()
    total, hits, missing_req = 0.0, {}, []
    for fct in crit.get("facets") or []:
        terms = [t.lower() for t in fct.get("terms") or [] if t]
        wt = float(fct.get("weight", 1))
        best, matched = 0.0, []
        for t in terms:
            s = 0
            pat = r"(?<![a-z0-9])" + re.escape(t)
            if re.search(pat, title):
                s = 2
            elif re.search(pat, abstract):
                s = 1
            elif extra and re.search(pat, extra):
                s = 0.5
            if s:
                matched.append(t + ("@title" if s == 2 else "@abstract" if s == 1 else "@doctext"))
            best = max(best, s)
        total += wt * best
        if matched:
            hits[fct.get("name", "facet")] = matched[:6]
        elif fct.get("required"):
            missing_req.append(fct.get("name", "facet"))
    excl = []
    for t in crit.get("exclude_terms") or []:
        if t and re.search(r"(?<![a-z0-9])" + re.escape(t.lower()), title + " " + abstract):
            excl.append(t)
    reasons = []
    y = w.get("year")
    if y and crit.get("year_min") and y < int(crit["year_min"]):
        reasons.append("before year_min %s" % crit["year_min"])
    if y and crit.get("year_max") and y > int(crit["year_max"]):
        reasons.append("after year_max %s" % crit["year_max"])
    for t in crit.get("types_exclude") or []:
        if t and re.search(re.escape(t.lower()), (w.get("type") or "").lower()):
            reasons.append("type %s excluded" % t)
    if re.search(r"peer-review", str(w.get("type") or "")) or re.match(r"(review for|decision letter for|author response)",
                                                                         (w.get("title") or "").lower()):
        reasons.append("peer-review report / decision letter, not a paper")
    if "supplementary_component" in (w.get("flags") or []) and len(w.get("records") or []) == 1:
        reasons.append("supplementary file record (component), not a paper")
    if any(f.startswith(("retraction", "retracted")) or f == "retraction_type" for f in w.get("flags", [])):
        reasons.append("retraction flag")
    bonus = 0.0
    if w.get("abstract"):
        bonus += 0.2
    if len(w.get("dbs") or []) > 1:
        bonus += 0.2
    if isinstance(w.get("cited_by"), (int, float)) and w["cited_by"] > 0:
        bonus += min(0.5, math.log10(1 + w["cited_by"]) / 6)
    score = round(total + bonus, 3)
    if reasons or excl:
        label = "exclude"
    elif missing_req:
        label = "maybe" if total > 0 else "exclude"
    else:
        maxs = sum(2 * float(f.get("weight", 1)) for f in crit.get("facets") or []) or 1
        label = "include" if total >= 0.5 * maxs else "maybe"
    return {"score": score, "label": label, "hits": hits, "missing_required": missing_req,
            "exclude_hits": excl, "rule_reasons": reasons, "bonus": round(bonus, 3)}


def evidence_snippet(w, terms, width=160):
    txt = (w.get("abstract") or "")
    low = txt.lower()
    for t in terms:
        i = low.find(t.lower())
        if i >= 0:
            a = max(0, i - width // 2)
            return txt[a:a + width].strip()
    return ""


# ----------------------------------------------------------------------------------------------- field crosswalk
# unified field -> raw path per database, as parsed by this module (the semantics notes are part of the output)
FIELD_MAP = {
    "crossref": {
        "doi": "DOI", "title": "title[0] (+ ': ' + subtitle[0])",
        "authors": "author[].family, given (author[].name = group/organisation author, listed last as '[group] ...')",
        "year": "year of date", "date": "published > issued > published-print > published-online > posted "
        "(Crossref 'published' = earliest of print and online)",
        "venue": "container-title[0] (institution[0].name for reports)", "type": "type (/subtype)",
        "abstract": "abstract (JATS tags stripped)", "cited_by": "is-referenced-by-count (citations known to Crossref only)",
        "volume/issue/pages": "volume, issue, page", "references": "reference[].DOI / unstructured",
        "versions": "relation.has-preprint / is-preprint-of / update-to / updated-by",
        "index_date": "created (first deposit); indexed = last re-index, not first appearance"},
    "crossref_reference": {
        "doi": "reference[i].DOI (often absent)", "title": "reference[i].article-title, else parsed from unstructured",
        "authors": "reference[i].author (first author only)", "year": "reference[i].year",
        "venue": "reference[i].journal-title", "type": "not given (a cited reference, not a database record)"},
    "europepmc": {
        "doi": "doi", "pmid": "pmid", "pmcid": "pmcid", "title": "title",
        "authors": "authorList.author[].lastName, firstName|initials (collectiveName); fallback authorString",
        "year": "pubYear", "date": "firstPublicationDate (earliest of print/electronic)",
        "venue": "journalInfo.journal.title | journalTitle; preprints: bookOrReportDetails.publisher",
        "volume/issue/pages": "journalInfo.volume, journalInfo.issue, pageInfo",
        "type": "pubTypeList.pubType[] (PubMed publication types)", "abstract": "abstractText (resultType=core only)",
        "cited_by": "citedByCount (citations from Europe PMC-indexed papers only)",
        "versions": "source=PPR marks a preprint; commentCorrectionList for errata/retractions",
        "index_date": "firstIndexDate"},
    "pubmed": {
        "pmid": "esummary uid", "doi": "articleids[idtype=doi]", "pmcid": "articleids[idtype=pmc]", "title": "title",
        "authors": "authors[].name ('Family AB')", "year": "pubdate", "date": "sortpubdate | pubdate",
        "venue": "fulljournalname | source (ISO abbreviation)", "type": "pubtype[]",
        "volume/issue/pages": "volume, issue, pages", "abstract": "not in esummary"},
    "openalex": {
        "openalex": "id", "doi": "doi | ids.doi", "pmid": "ids.pmid", "pmcid": "ids.pmcid",
        "title": "title | display_name", "authors": "authorships[].author.display_name (raw_author_name fallback)",
        "year": "publication_year", "date": "publication_date (earliest known)",
        "venue": "primary_location.source.display_name (may be a repository, not the journal)",
        "type": "type (OpenAlex vocabulary: article, review, preprint, ...)",
        "abstract": "abstract_inverted_index (reconstructed word order)", "cited_by": "cited_by_count (OpenAlex graph)",
        "volume/issue/pages": "biblio.volume, biblio.issue, biblio.first_page-last_page",
        "references": "referenced_works (OpenAlex ids, not DOIs)", "versions": "is_retracted",
        "index_date": "created_date"},
    "semanticscholar": {
        "s2": "paperId", "doi": "externalIds.DOI", "pmid": "externalIds.PubMed", "arxiv": "externalIds.ArXiv",
        "title": "title", "authors": "authors[].name", "year": "year", "date": "publicationDate",
        "venue": "venue | journal.name", "type": "publicationTypes[]", "abstract": "abstract (may be elided)",
        "cited_by": "citationCount (Semantic Scholar graph)"},
    "arxiv": {
        "arxiv": "entry.id (version suffix vN kept apart)", "doi": "arxiv:doi (journal DOI when the author added it)",
        "title": "entry.title", "authors": "entry.author[].name", "date": "entry.published (v1 submission); "
        "entry.updated = latest version", "venue": "'arXiv' (preprint)", "type": "preprint",
        "abstract": "entry.summary"},
    "local_document": {
        "title": "PDF/XML metadata or first long line", "doi": "first DOI printed in the document",
        "references": "DOIs printed in the text (weak edges)"},
    "generic": {"any": "common key names (title, authors, year, doi, journal/venue, pmid, ...) matched case-insensitively"},
}
UNIFIED_RULES = [
    "missing = the database record has no value for the field; unknown = the field cannot be determined from any "
    "retained record (e.g. failed source); not_applicable = the field does not exist for that database",
    "precedence per field: " + " > ".join(DB_PRIORITY) + "; the published version before its preprint",
    "year/date: publication date, not index date; index dates (created, firstIndexDate, created_date) are kept "
    "separately and used only for incremental tracking",
    "citation counts are per-database graph counts and are never summed or compared across databases",
    "identifiers are normalised: DOI lower-case without resolver prefix; PMCID upper-case; arXiv id without version",
]
FILL_FIELDS = ("doi", "title", "authors", "year", "date", "venue", "type", "abstract", "pmid", "volume", "pages",
               "cited_by")


def field_fill(records):
    """record-level fill counts per database; a field present in < 20 % of a database's records (>= 3 records) is
    'systematically missing' for that database"""
    out = {}
    for r in records:
        d = out.setdefault(r["db"], {"records": 0, "n": {f: 0 for f in FILL_FIELDS}})
        d["records"] += 1
        for f in FILL_FIELDS:
            v = r.get(f)
            if v not in (None, "", [], {}):
                d["n"][f] += 1
    res = {}
    for db, d in out.items():
        n = d["records"]
        res[db] = {"records": n, "fill": {f: "%d/%d" % (d["n"][f], n) for f in FILL_FIELDS},
                   "systematically_missing": [f for f in FILL_FIELDS if n >= 3 and d["n"][f] < 0.2 * n]}
    return res


def field_mapping(dbs):
    return {"databases": {d: FIELD_MAP.get(d, FIELD_MAP["generic"]) for d in dbs}, "rules": UNIFIED_RULES}


def load_json(p, default=None):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def dump_json(p, obj):
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)
