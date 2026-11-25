"""ck_verify: source verification of reference records.
Offline: syntax and cross-source consistency (always). Online (optional, only when the case does not forbid it):
Crossref lookups by DOI and, for records without a DOI, a bibliographic title query. Every finding records its
source (file/line or Crossref) so a reviewer can re-check it. Time-boxed to stay under the 60 s tool limit."""
import json
import re
import socket
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

import ck_util as U
import ck_cite as C

UA = "citekit/%s (reference verification; mailto:citekit@example.org)" % U.VERSION
NO_NET = re.compile(r"不得联网|不能联网|禁止联网|不联网|无需联网|仅依据(包内)?材料|只能使用(所给|提供)|no (web|internet|online)|offline|do not (search|browse|use the (web|internet))|without (web|internet)", re.I)


def network_forbidden(instruction):
    return bool(NO_NET.search(instruction or ""))


def _get(url, timeout):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as f:
        return json.loads(f.read().decode("utf-8", "replace"))


def crossref_doi(doi, timeout=6):
    try:
        d = _get("https://api.crossref.org/works/" + urllib.parse.quote(doi, safe="/:;()"), timeout)
        return "ok", d.get("message", {})
    except urllib.error.HTTPError as e:
        return ("not_found" if e.code == 404 else "http_%d" % e.code), None
    except Exception as e:  # noqa: BLE001
        return "unreachable:" + type(e).__name__, None


def crossref_query(r, timeout=6):
    q = (r.get("title") or "")[:200]
    if C.surname(r):
        q += " " + C.surname(r)
    url = "https://api.crossref.org/works?rows=2&select=DOI,title,author,issued,container-title,volume,issue,page,type,score&query.bibliographic=" + urllib.parse.quote(q)
    try:
        d = _get(url, timeout)
        return "ok", (d.get("message", {}).get("items") or [])
    except Exception as e:  # noqa: BLE001
        return "unreachable:" + type(e).__name__, []


def _cr_fields(m):
    yr = ""
    for k in ("published-print", "issued", "published-online", "published"):
        dp = (m.get(k) or {}).get("date-parts")
        if dp and dp[0] and dp[0][0]:
            yr = str(dp[0][0])
            break
    au = m.get("author") or []
    fam = (au[0].get("family") or au[0].get("name") or "") if au else ""
    return {"title": " ".join(m.get("title") or []), "year": yr, "first_author": fam, "n_authors": len(au),
            "authors": [{"family": a.get("family", ""), "given": a.get("given", "")} if a.get("family") else {"literal": a.get("name", "")} for a in au[:25]],
            "container": " ".join(m.get("container-title") or []), "short_container": " ".join(m.get("short-container-title") or []),
            "volume": m.get("volume", ""), "issue": m.get("issue", ""), "pages": (m.get("page") or "").replace("-", "–"),
            "doi": (m.get("DOI") or "").lower(), "type": m.get("type", "")}


def compare_cr(r, cf):
    """Field-level comparison; returns (verdict, mismatches list)."""
    mm = []
    tsim = U.jaccard(U.tokens(r.get("title", "")), U.tokens(cf["title"]))
    if r.get("title") and cf["title"] and tsim < 0.6 and not U.is_zh(r.get("title")):
        mm.append("title (record %r vs Crossref %r, sim %.2f)" % (U.truncate(r["title"], 60), U.truncate(cf["title"], 60), tsim))
    if r.get("year") and cf["year"] and r["year"][:4] != cf["year"] and abs(int(r["year"][:4]) - int(cf["year"])) > 1:
        mm.append("year (%s vs %s)" % (r["year"], cf["year"]))
    elif r.get("year") and cf["year"] and r["year"][:4] != cf["year"]:
        mm.append("year off by one (%s vs %s; online-first vs print?)" % (r["year"], cf["year"]))
    fa = U.strip_accents(C.surname(r)).lower()
    cfa = U.strip_accents(cf["first_author"]).lower()
    if fa and cfa and fa.replace(" ", "") != cfa.replace(" ", "") and fa.split()[-1] != cfa.split()[-1] and not U.is_zh(fa):
        mm.append("first author (%s vs %s)" % (C.surname(r), cf["first_author"]))
    for f in ("volume", "issue"):
        if r.get(f) and cf[f] and r[f] != cf[f]:
            mm.append("%s (%s vs %s)" % (f, r[f], cf[f]))
    p1 = re.match(r"\D*(\d+)", r.get("pages") or "")
    p2 = re.match(r"\D*(\d+)", cf["pages"] or "")
    if p1 and p2 and p1.group(1) != p2.group(1):
        mm.append("pages (%s vs %s)" % (r["pages"], cf["pages"]))
    major = [m for m in mm if not m.startswith("year off by one")]
    if any(m.startswith("title") for m in mm) and any(m.startswith("first author") for m in mm):
        return "doi_points_to_other_work", mm
    return ("verified" if not major else "metadata_mismatch"), mm


def verify(state, online=True, budget_s=40, max_query=12):
    recs = state["records"]
    canon = {}
    for c, mem in state["clusters"].items():
        canon[c] = mem
    out = {}
    t0 = time.time()
    for r in recs:
        out[r["rid"]] = {"rid": r["rid"], "offline": [], "online": "not attempted", "mismatches": [], "crossref": None,
                         "suggest": {}}
        if r.get("doi") and not re.match(r"^10\.\d{4,9}/\S+$", r["doi"]):
            out[r["rid"]]["offline"].append("malformed DOI")
    net = "skipped (network not attempted)"
    socket.setdefaulttimeout(8)
    if online:
        ok, _ = crossref_doi("10.1038/nature12373", timeout=5)
        if ok.startswith("unreachable") or ok.startswith("http_5"):
            net = "unreachable (%s): online verification not possible in this run" % ok
            online = False
        else:
            net = "Crossref reachable"
    if not online:
        reason = "not verified online: " + ("network unavailable in this run" if net.startswith("unreachable") else "online check not run / not allowed")
        for v in out.values():
            v["online"] = reason
    if online:
        jobs = {}
        ex = ThreadPoolExecutor(max_workers=12)
        try:
            for r in recs:
                if r.get("doi"):
                    jobs[ex.submit(crossref_doi, r["doi"])] = (r, "doi")
            nq = 0
            for r in recs:
                if not r.get("doi") and r.get("title") and r.get("type") in ("journal", "conference", "preprint", "chapter", "other") \
                        and not U.is_zh(r.get("title")) and nq < max_query:
                    jobs[ex.submit(crossref_query, r)] = (r, "query")
                    nq += 1
            for fut in as_completed(jobs, timeout=max(5, budget_s - (time.time() - t0))):
                r, kind = jobs[fut]
                v = out[r["rid"]]
                try:
                    status, data = fut.result()
                except Exception as e:  # noqa: BLE001
                    v["online"] = "error: %s" % e
                    continue
                if kind == "doi":
                    if status == "ok" and data:
                        cf = _cr_fields(data)
                        verdict, mm = compare_cr(r, cf)
                        v.update(online=verdict, mismatches=mm, crossref=cf)
                        for f in ("volume", "issue", "pages"):
                            if not r.get(f) and cf.get(f):
                                v["suggest"][f] = cf[f]
                        if cf["container"] and cf["container"] != r.get("container"):
                            v["suggest"]["container_full"] = cf["container"]
                        if r.get("et_al") and cf["n_authors"] > len(r.get("authors") or []):
                            v["suggest"]["authors"] = cf["authors"]
                    elif status == "not_found":
                        v["online"] = "doi_not_found (DOI does not resolve in Crossref: typo, non-Crossref registrar (e.g. DataCite/CNKI) or fabricated)"
                    else:
                        v["online"] = "unchecked (%s)" % status
                else:
                    if status != "ok":
                        v["online"] = "unchecked (%s)" % status
                        continue
                    best = None
                    for it in data:
                        cf = _cr_fields(it)
                        sim = U.jaccard(U.tokens(r.get("title", "")), U.tokens(cf["title"]))
                        if sim >= 0.85 and (not cf["year"] or not r.get("year") or abs(int(cf["year"]) - int(r["year"][:4])) <= 1):
                            best = (sim, cf)
                            break
                    if best:
                        v["online"] = "found_by_title (Crossref title match %.2f)" % best[0]
                        v["crossref"] = best[1]
                        v["suggest"]["doi"] = best[1]["doi"]
                        for f in ("volume", "issue", "pages"):
                            if not r.get(f) and best[1].get(f):
                                v["suggest"][f] = best[1][f]
                    else:
                        v["online"] = "not_found_by_title (no Crossref record with a matching title: check existence manually; grey literature/books are often absent)"
        except Exception:  # noqa: BLE001  (time budget exhausted)
            for fut, (r, kind) in jobs.items():
                if not fut.done() and out[r["rid"]]["online"] == "not attempted":
                    out[r["rid"]]["online"] = "unchecked (time budget)"
        ex.shutdown(wait=False, cancel_futures=True)
    return {"network": net, "elapsed_s": round(time.time() - t0, 1), "records": out}
