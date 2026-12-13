#!/usr/bin/env python3
"""Execute the review's search strings against public database APIs once, as a reproducibility record.

Reads /app/work/synthesis.json (search_strings) and corpus.json (supplied records). For each string whose database
has a public API (Europe PMC, PubMed, arXiv, OpenAlex, Crossref, DBLP, Semantic Scholar) it sends the string,
records the URL, UTC time, HTTP status, hit count and which supplied records (DOI / arXiv id / PMID / title) appear in
the first page of results. Live results are never used as evidence and never added to the screened set: they only
show whether the string runs and how its yield compares with the supplied records. No network, a timeout, an HTTP
error or an unsupported database is recorded as such (never as zero hits). Writes /app/work/live_search.json.
Stdlib only; total time capped (--budget seconds, default 50).

Case gate: before any request the script reads the case's own instructions and constraints (/input/case.json, and
/input/task.md when present). When they forbid live search, web or network use, external retrieval, or restrict
searching to the supplied materials, no request is sent: every string is recorded as
"not_run: the case forbids live search (<matched phrase>)".
"""
import argparse
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

UA = {"User-Agent": "systematic-review-protocol-kit/1.1 (search-string reproducibility check)"}


def plain_terms(q):
    q = re.sub(r"\[[^\]]*\]|\b[A-Za-z_][A-Za-z_.\-]{0,30}\s*[:=]", " ", q)
    q = re.sub(r"\b(AND|OR|NOT|ANDNOT)\b|[()&|]", " ", q)
    q = re.sub(r"\b\d{4}(-\d\d(-\d\d)?)?\b|\bTO\b|[<>=*\[\]]", " ", q)
    return re.sub(r"\s+", " ", q.replace('"', " ")).strip()


def endpoint(db, q, n):
    d = (db or "").lower()
    e = urllib.parse.quote
    if "europe" in d and "pmc" in d:
        return "europepmc", f"https://www.ebi.ac.uk/europepmc/webservices/rest/search?query={e(q)}&format=json&pageSize={n}&resultType=lite"
    if "pubmed" in d or "medline" in d:
        return "pubmed", f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?db=pubmed&retmode=json&retmax={n}&term={e(q)}"
    if "arxiv" in d:
        return "arxiv", f"http://export.arxiv.org/api/query?search_query={e(q)}&start=0&max_results={n}"
    if "openalex" in d:
        return "openalex", f"https://api.openalex.org/works?search={e(plain_terms(q) if ':' in q else q)}&per-page={min(n, 200)}"
    if "crossref" in d:
        return "crossref", f"https://api.crossref.org/works?query.bibliographic={e(plain_terms(q))}&rows={n}&select=DOI,title"
    if "dblp" in d:
        return "dblp", f"https://dblp.org/search/publ/api?q={e(plain_terms(q))}&format=json&h={n}"
    if "semantic" in d:
        return "s2", f"https://api.semanticscholar.org/graph/v1/paper/search?query={e(plain_terms(q))}&limit={min(n, 100)}&fields=externalIds,title"
    return None, None


def parse(kind, body):
    """-> (total hits, list of identifier strings in the first page)"""
    ids = []
    if kind == "arxiv":
        tot = re.search(r"<opensearch:totalResults[^>]*>(\d+)<", body)
        ids = re.findall(r"<id>https?://arxiv.org/abs/([^<v]+)", body) + re.findall(r"<title>([^<]+)</title>", body)
        return (int(tot.group(1)) if tot else None), ids
    j = json.loads(body)
    if kind == "europepmc":
        for r in j.get("resultList", {}).get("result", []):
            ids += [str(r.get(k)) for k in ("doi", "pmid", "title") if r.get(k)]
        return j.get("hitCount"), ids
    if kind == "pubmed":
        r = j.get("esearchresult", {})
        return int(r.get("count", 0)), list(r.get("idlist", []))
    if kind == "openalex":
        for r in j.get("results", []):
            ids += [str(r.get("doi") or ""), str(r.get("title") or "")]
        return j.get("meta", {}).get("count"), ids
    if kind == "crossref":
        m = j.get("message", {})
        for r in m.get("items", []):
            ids += [str(r.get("DOI") or "")] + [str(t) for t in r.get("title", [])[:1]]
        return m.get("total-results"), ids
    if kind == "dblp":
        h = j.get("result", {}).get("hits", {})
        for r in h.get("hit", []) or []:
            info = r.get("info", {})
            ids += [str(info.get("doi") or ""), str(info.get("title") or ""), str(info.get("ee") or "")]
        return int(h.get("@total", 0)), ids
    if kind == "s2":
        for r in j.get("data", []):
            ids += [str(v) for v in (r.get("externalIds") or {}).values()] + [str(r.get("title") or "")]
        return j.get("total"), ids
    return None, ids


def open_url(req, timeout):
    """urlopen; on a missing local CA bundle retry with certifi when it is installed."""
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.URLError as e:
        if "CERTIFICATE_VERIFY_FAILED" not in str(e):
            raise
        import ssl
        try:
            import certifi
        except ImportError:
            raise e
        return urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context(cafile=certifi.where()))


# Phrases in a case's instructions that forbid live/network search. Only instruction-like fields are scanned (record
# lists, abstracts and full texts are skipped) so that topic words such as "neural network" never trigger the gate.
_SEARCHY = r"\b(search\w*|retriev\w*|quer\w*|look-?ups?|brows\w*|access\w*|apis?|databases?|web|internet|network|online|external\w*)"
_NET = (r"(web|internet|online|live\s+(search\w*|quer\w*|retriev\w*)|network(?![- ]?meta)(?!\s+(analys|pharmacolog|model))|"
        r"external\s+(search\w*|sources?|databases?|resources?|retriev\w*|apis?|websites?|tools?|look-?ups?)|apis?|"
        r"outside\s+sources?)")
FORBID = [
    r"\b(do not|don't|must not|mustn't|should not|shouldn't|never|may not|cannot|can't|not allowed to|not permitted to)\b"
    r"[^.;\n]{0,40}\b(search\w*|brows\w*|quer\w*|access\w*|use|call|connect\w*|retriev\w*|fetch\w*|download\w*)\b"
    r"[^.;\n]{0,40}\b" + _NET + r"\b",
    r"\b(no|without)\s+(live|online|web|internet|external)\s+" + _SEARCHY,
    r"\b(no|without)\s+(network|internet|web)\s+(access|connection|connectivity|search\w*|use)\b",
    r"\b(no|without)\s+(network|internet)\b(?![- ]?meta)(?!\s+(analys|pharmacolog|model|data))",
    r"\boffline[- ]only\b|\boffline\s+(mode|run|setting|environment)\b|\bonly\s+offline\b|\bwork\s+offline\b",
    r"\b(live|online|web|internet|network|external)\s+(search\w*|retriev\w*|access|quer\w*|use)\s+(is\s+|are\s+)?"
    r"(not\s+allowed|not\s+permitted|forbidden|prohibited|disallowed|disabled|out\s+of\s+scope|unavailable)",
    r"(不得|不要|不能|不允许|不准|禁止|勿|无需|不需要|不可|严禁)[^。；;\n]{0,12}(联网|上网|网络检索|网络搜索|访问网络|网络访问|"
    r"在线检索|在线搜索|在线数据库|网页|外部检索|外部数据库|外部资源|外部接口|实时检索|互联网|API|接口)",
    r"(离线完成|离线运行|离线环境|断网|无网络|不联网|不可联网)",
]
# "only the supplied records/materials" forbids live search only when the same sentence is about searching.
ONLY_SUPPLIED = (r"\bonly\b[^.;\n]{0,30}\b(supplied|provided|given|attached|included)\b[^.;\n]{0,30}"
                 r"\b(records|materials|sources|inputs?|files|corpus|documents)\b",
                 r"(仅|只)(能|可)?(使用|基于|限于|依据|在)[^。；;\n]{0,12}(提供|给定|所给|附带|输入|现有)的?(材料|题录|记录|文献|数据|语料)")
SKIP_KEYS = re.compile(r"record|abstract|item|result|material|reference|corpus|fulltext|full_text|content|body|"
                       r"passage|paragraph|excerpt|^text$|^title$|authors?|doi|data$", re.I)


def instruction_texts(node, key="", out=None):
    """Collect short strings from instruction-like parts of the case (skips record lists and text bodies)."""
    out = [] if out is None else out
    if key and SKIP_KEYS.search(key) and not re.search(r"instruction|constraint|rule|polic|permission|note", key, re.I):
        return out
    if isinstance(node, dict):
        for k, v in node.items():
            instruction_texts(v, str(k), out)
    elif isinstance(node, list):
        for v in node[:200]:
            instruction_texts(v, key, out)
    elif isinstance(node, str) and len(node) <= 4000:
        out.append(node)
    return out


def case_forbids_live(case_path, task_path=None):
    """-> matched phrase when the case forbids live/network search, else None."""
    texts = []
    try:
        texts = instruction_texts(json.loads(Path(case_path).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    if task_path:
        try:
            t = Path(task_path)
            if t.is_file() and t.stat().st_size < 300_000:
                texts.append(t.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            pass
    for text in texts:
        for sent in re.split(r"(?<=[.;!?。；！？])\s*|\n+", text):
            for pat in FORBID:
                m = re.search(pat, sent, re.I)
                if m:
                    return m.group(0)[:120]
            for pat in ONLY_SUPPLIED:
                m = re.search(pat, sent, re.I)
                if m and re.search(_SEARCHY + r"|检索|搜索|查询|联网|网络|外部", sent, re.I):
                    return sent.strip()[:120]
    return None


def norm(t):
    return re.sub(r"[^a-z0-9]+", "", str(t).lower())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--budget", type=float, default=50.0)
    ap.add_argument("--timeout", type=float, default=12.0)
    ap.add_argument("--rows", type=int, default=100)
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--task-md", default="/input/task.md")
    a = ap.parse_args()
    work = Path(a.work)
    forbid = case_forbids_live(a.case, a.task_md)
    try:
        syn = json.loads((work / "synthesis.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"live search skipped: synthesis.json unreadable ({e})")
        return
    strings = [s for s in (syn.get("search_strings") or []) if isinstance(s, dict)]
    try:
        recs = json.loads((work / "corpus.json").read_text(encoding="utf-8")).get("records", [])
    except (OSError, ValueError):
        recs = []
    keys = []
    for r in recs:
        k = [norm(x) for x in (r.get("doi"), r.get("pmid"), r.get("title")) if x and len(norm(x)) > 5]
        k += [norm(re.sub(r"(?i)^arxiv:|v\d+$", "", str(r.get("pmid") or "")))] if "arxiv" in str(r.get("pmid") or "").lower() else []
        keys.append((r.get("rid"), [x for x in k if x]))
    t0, out, net_down = time.time(), [], None
    for s in strings:
        db, q = s.get("database"), s.get("string") or s.get("query") or ""
        kind, url = endpoint(db, q, a.rows)
        row = {"database": db, "url": url, "run_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        if forbid:
            row["status"] = f"not_run: the case forbids live search ({forbid})"
            row.pop("run_at_utc", None)
        elif not kind:
            row["status"] = "not_run: no public API for this database (string kept for manual execution)"
        elif net_down:
            row["status"] = f"not_run: network unavailable ({net_down})"
        elif time.time() - t0 > a.budget:
            row["status"] = "not_run: time budget of this check used up"
        else:
            try:
                req = urllib.request.Request(url, headers=UA)
                with open_url(req, a.timeout) as resp:
                    body = resp.read(4_000_000).decode("utf-8", "replace")
                    row["http"] = resp.status
                tot, ids = parse(kind, body)
                got = {norm(x) for x in ids if x}
                found = [rid for rid, ks in keys if any(k in got or any(k == g[-len(k):] for g in got if len(g) >= len(k)) for k in ks)]
                row.update({"status": "executed" if tot else "executed: zero hits (string too narrow or syntax not accepted)",
                            "hits": tot, "supplied_records_in_first_page": f"{len(found)}/{len(keys)}", "found": found})
                if kind in ("crossref", "dblp", "s2") or (kind == "openalex" and ":" in q):
                    row["note"] = "this API has no boolean syntax: the string's terms were sent as a keyword query"
            except Exception as e:  # noqa: BLE001  network errors of every kind are recorded, never raised
                msg = f"{type(e).__name__}: {str(e)[:120]}"
                if isinstance(e, ValueError) and not isinstance(e, UnicodeError):
                    msg = "non-JSON response (rate limit, bot block or maintenance page): " + msg[:60]
                row["status"] = f"failed: {msg}"
                if re.search(r"Name or service|nodename|Temporary failure|Network is unreachable|getaddrinfo|"
                             r"Network is unreachable|No route to host", msg):
                    net_down = msg[:80]
        out.append(row)
        print(f"{db}: {row['status']}" + (f" | hits {row.get('hits')} | supplied in first page {row.get('supplied_records_in_first_page')}"
                                          if row.get("hits") is not None else ""))
    if forbid:
        rec = {"method": "not executed: the case's instructions forbid live/network search, so no request was sent; "
                         "the strings are kept for manual execution and tested offline by rk_query.py",
               "case_gate": forbid, "elapsed_s": 0.0, "runs": out}
        (work / "live_search.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"live search: not run, the case forbids it ({forbid}) -> /app/work/live_search.json")
        return
    rec = {"method": "each string sent once to the database's public API; results are a reproducibility record only, "
                     "not evidence (the screened set stays the supplied records)",
           "elapsed_s": round(time.time() - t0, 1), "runs": out}
    (work / "live_search.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"live search: {sum(1 for r in out if str(r['status']).startswith('executed'))}/{len(out)} strings executed "
          f"in {rec['elapsed_s']} s -> /app/work/live_search.json")


if __name__ == "__main__":
    main()
