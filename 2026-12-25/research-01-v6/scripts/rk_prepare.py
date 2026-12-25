#!/usr/bin/env python3
"""Step 1 of the research kit: case brief, source inventory, bibliographic records, anchors, digests, draft output.

python3 rk_prepare.py --profile deep|review|sr|trend|novelty [--input /input] [--work /app/work] [--out /app/output]

Reads /input/case.json and every other file under /input (task.md excluded):
  * bibliographic record sets (Crossref `message.items` / single work, EuropePMC `resultList.result`, any JSON list
    of dicts with title + doi/year/pmid, CSV with a title column, BibTeX, RIS)  -> records
  * documents (PDF, Markdown/TXT, HTML/XML, DOCX, JSON with paragraphs, or texts embedded in case.json) -> sources
Every source paragraph gets a stable anchor (its own id, PDF p<page>.<n>, text L<line>), every record an id (the
case's own id when it has one, else R1..Rn). Records are linked to sources (DOI, PMID or title match), duplicates are
grouped (same DOI/PMID/normalised title, or preprint/journal pairs), and records without full text are flagged.
Writes under --work:
  case_brief.md            question, protocol, criteria, constraints, output_contract keys (everything in case.json)
  corpus.json              sources + records index (ids, files, titles, years, DOIs, links, flags) + warnings
  docs/<SID>.units.json    paragraph units; docs/<SID>.digest.md (<= 6.5 KB reading digest); docs/<SID>.full.md
  records.csv              one row per record (id, year, doi, title, journal, type, linked source, flags)
  *.template.json          shapes of the files the agent writes (screening, evidence, synthesis)
  tool_log.json            every kit call with its parameters and a result summary (appended by each script)
and a contract-complete draft result.json under --out (status in_progress), so a deliverable exists from call one.
Prints a summary below ~6 KB.
"""
import argparse
import csv
import io
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rk_lib as L  # noqa: E402

# files named like a solution are not study material and are not ingested
SKIP = re.compile(r"(whiteboard|answer[-_ ]?key|expected[-_ ]?output|gold|ground[-_ ]?truth)", re.I)
ID_KEYS = ("source_id", "record_id", "document_id", "doc_id", "paper_id", "material_id", "ref_id", "id", "key")
FILE_KEYS = ("file", "path", "filename", "file_name", "files", "source_file", "fulltext", "full_text_file",
             "fulltext_path", "pdf", "location", "uri", "material")
DOC_EXT = re.compile(r"\.(json|pdf|md|txt|docx|markdown|tex|html|htm|xml|csv|bib|ris)$", re.I)
PREPRINT = re.compile(r"(preprint|posted[-_ ]content|biorxiv|medrxiv|arxiv|chemrxiv|ssrn|research square)", re.I)
RETRACT = re.compile(r"(retract|withdrawn|expression of concern|erratum|correction to)", re.I)


def log_call(work, tool, args, summary):
    p = Path(work) / "tool_log.json"
    try:
        rows = json.loads(p.read_text()) if p.is_file() else []
    except Exception:
        rows = []
    rows.append({"step": len(rows) + 1, "time_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                 "tool": tool, "args": args, "result": summary})
    p.write_text(json.dumps(rows, ensure_ascii=False, indent=1))


def find_case(inp):
    for c in (Path(inp) / "case.json", Path("/input/case.json")):
        if c.is_file():
            return c
    hits = sorted(Path(inp).rglob("case*.json")) if Path(inp).is_dir() else []
    return hits[0] if hits else None


def s(x):
    if isinstance(x, list):
        x = x[0] if x and isinstance(x[0], str) else (" ".join(map(str, x)) if x else "")
    return str(x).strip() if x is not None else ""


def norm_title(t):
    t = L.norm(re.sub(r"<[^>]+>", "", t or ""))
    return re.sub(r"[^a-z0-9一-鿿]+", " ", t).strip()


def norm_doi(d):
    d = s(d).lower().strip()
    d = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:\s*)", "", d)
    return d.rstrip(".")


def year_of(d):
    for k in ("pubYear", "year", "publication_year", "pub_year", "published_year", "date", "publication_date",
              "firstPublicationDate", "pubdate", "issued", "published-print", "published-online", "published",
              "created", "posted"):
        v = d.get(k)
        if isinstance(v, dict):
            dp = v.get("date-parts")
            if dp and dp[0] and dp[0][0]:
                return int(dp[0][0])
            v = v.get("date-time") or v.get("year")
        if isinstance(v, (int, float)) and 1800 < v < 2100:
            return int(v)
        if isinstance(v, str):
            m = re.search(r"(19|20)\d\d", v)
            if m:
                return int(m.group(0))
    return None


def authors_of(d):
    a = d.get("authorString") or d.get("authors") or d.get("author") or d.get("creators")
    if not a and isinstance(d.get("authorships"), list):  # OpenAlex
        a = [((x.get("author") or {}).get("display_name") or x.get("raw_author_name") or "") for x in d["authorships"]
             if isinstance(x, dict)]
        a = [x for x in a if x]
    if isinstance(a, str):
        return a[:200]
    if isinstance(a, list):
        out = []
        for x in a[:8]:
            if isinstance(x, dict):
                out.append(" ".join(s(x.get(k)) for k in ("family", "given") if x.get(k)) or s(x.get("name") or x.get("fullName")))
            else:
                out.append(s(x))
        return "; ".join(o for o in out if o)[:200] + ("; et al." if len(a) > 8 else "")
    return ""


def record_from(d, origin, native=False):
    """Normalise one bibliographic dict (Crossref / EuropePMC / OpenAlex / generic). None if not a record."""
    title = s(d.get("title") or d.get("display_name") or d.get("articleTitle") or d.get("name"))
    ids = d.get("ids") if isinstance(d.get("ids"), dict) else {}
    doi = norm_doi(d.get("DOI") or d.get("doi") or ids.get("doi"))
    pmid = s(d.get("pmid") or d.get("PMID"))
    # other stable identifiers (arXiv API, OpenAlex, PMC, Semantic Scholar); used when no DOI/PMID exists
    alt_id = s(d.get("arxiv_id") or d.get("arxivId") or d.get("arXiv") or d.get("eprint") or d.get("pmcid") or
               d.get("PMCID") or ids.get("arxiv") or ids.get("pmcid") or ids.get("openalex") or
               d.get("paperId") or d.get("openalex_id") or "")
    yr = year_of(d)
    if not title or not (doi or pmid or alt_id or yr or d.get("journal") or d.get("container-title") or d.get("journalTitle")):
        return None
    ji = d.get("journalInfo") if isinstance(d.get("journalInfo"), dict) else {}
    jour = s(d.get("container-title") or d.get("journalTitle") or d.get("journal") or d.get("venue") or
             d.get("journal_ref") or d.get("journal-ref") or (d.get("host_venue") if isinstance(d.get("host_venue"), str) else
             ((d.get("host_venue") or {}).get("display_name") if isinstance(d.get("host_venue"), dict) else "")) or
             (((d.get("primary_location") or {}).get("source") or {}).get("display_name") if isinstance(d.get("primary_location"), dict) else "") or
             (ji.get("journal") or {}).get("title") or "")
    typ = s(d.get("type") or d.get("pubType") or d.get("publication_type") or d.get("source") or "")
    abstract = s(d.get("abstractText") or d.get("abstract") or d.get("abstract_text") or d.get("summary") or
                 d.get("description") or "")
    inv = d.get("abstract_inverted_index")
    if not abstract and isinstance(inv, dict):  # OpenAlex: word -> positions
        pos = sorted((p, w) for w, ps in inv.items() if isinstance(ps, list) for p in ps if isinstance(p, int))
        abstract = " ".join(w for _, w in pos)
    abstract = re.sub(r"<[^>]+>", " ", abstract).strip()
    rid = next((s(d[k]) for k in (("record_id", "source_id", "ref_id") if native else ("record_id", "source_id", "ref_id", "id", "key")) if d.get(k) and
                re.fullmatch(r"[\w.:\-]{1,40}", s(d[k]))), None)
    if rid and re.fullmatch(r"\d{6,}", rid) and pmid == rid:
        rid = None  # EuropePMC numeric ids are PMIDs, not case ids
    if rid and doi and rid.lower() == doi:
        rid = None
    rel = json.dumps({k: d.get(k) for k in ("relation", "update-to", "subtype", "pubTypeList", "status", "note",
                                             "notes", "version", "is_preprint", "retraction") if d.get(k)},
                     ensure_ascii=False)[:400]
    fulltext = next((s(d[k]) for k in FILE_KEYS if isinstance(d.get(k), str) and DOC_EXT.search(s(d[k]))), "")
    if alt_id and not pmid and not doi:
        pmid = alt_id if re.match(r"(?i)(pmc|w)\d", alt_id) else ("arXiv:" + alt_id if re.match(r"\d{4}\.\d{4,5}", alt_id) else alt_id)
        if pmid.startswith("arXiv:") and not jour:
            typ = typ or "preprint (arXiv)"
    return {"_ids": {k: v for k, v in ids.items() if isinstance(v, str)}, "rid": rid, "title": title[:300], "doi": doi, "pmid": pmid, "year": yr, "journal": jour[:120],
            "type": typ[:60], "authors": authors_of(d), "abstract": abstract[:4000], "origin": origin,
            "fulltext_hint": fulltext, "relation": rel if rel != "{}" else "",
            "citations": d.get("is-referenced-by-count") or d.get("citedByCount") or d.get("cited_by_count")}


def records_in_json(obj, origin):
    """Return list of records if this JSON is a bibliographic response/list, else []."""
    cands = None
    if isinstance(obj, dict):
        msg = obj.get("message")
        if isinstance(msg, dict) and isinstance(msg.get("items"), list):
            cands = msg["items"]
        elif isinstance(msg, dict) and (msg.get("DOI") or msg.get("title")):
            cands = [msg]
        elif isinstance(obj.get("resultList"), dict):
            cands = obj["resultList"].get("result") or []
        elif isinstance(obj.get("results"), list):
            cands = obj["results"]
        else:
            for k in ("records", "items", "references", "bibliography", "works", "hits", "papers", "articles",
                      "search_results", "data"):
                if isinstance(obj.get(k), list) and obj[k] and isinstance(obj[k][0], dict):
                    cands = obj[k]
                    break
            if cands is None and (obj.get("DOI") or obj.get("doi")) and obj.get("title") and not paragraphs_like(obj):
                cands = [obj]
    elif isinstance(obj, list) and obj and isinstance(obj[0], dict):
        cands = obj
    if not cands:
        return []
    native = isinstance(obj, dict) and (isinstance(obj.get("message"), dict) or isinstance(obj.get("resultList"), dict))
    recs = [record_from(d, f"{origin}[{i}]", native) for i, d in enumerate(cands) if isinstance(d, dict)]
    recs = [r for r in recs if r]
    return recs if len(recs) >= max(1, len(cands) // 2) else []


def paragraphs_like(obj):
    for k in ("paragraphs", "sections", "body", "full_text", "fulltext", "content", "text", "pages", "blocks"):
        v = obj.get(k)
        if isinstance(v, list) and len(v) >= 2:
            return True
        if isinstance(v, str) and len(v) > 1500:
            return True
    return False


def records_in_csv(path, origin):
    txt = L.read_text_file(path)
    try:
        rows = list(csv.DictReader(io.StringIO(txt)))
    except Exception:
        return []
    if not rows or not any(re.search(r"title", k or "", re.I) for k in rows[0]):
        return []
    out = []
    for i, r in enumerate(rows):
        d = {(k or "").strip().lower(): v for k, v in r.items()}
        tk = next((k for k in d if "title" in k and "journal" not in k), None)
        if tk:
            d["title"] = d[tk]
        rec = record_from(d, f"{origin}#row{i + 2}")
        if rec:
            out.append(rec)
    return out


def records_in_bib(path, origin):
    txt = L.read_text_file(path)
    out = []
    if path.suffix.lower() == ".ris" or re.search(r"^TY  - ", txt, re.M):
        for i, blk in enumerate(re.split(r"\nER  -.*", txt)):
            d = {}
            for m in re.finditer(r"^([A-Z][A-Z0-9])  - (.*)$", blk, re.M):
                d.setdefault(m.group(1), m.group(2).strip())
            if d.get("TI") or d.get("T1"):
                rec = record_from({"title": d.get("TI") or d.get("T1"), "doi": d.get("DO"), "year": d.get("PY") or d.get("Y1"),
                                   "journal": d.get("JO") or d.get("T2"), "type": d.get("TY"), "abstract": d.get("AB"),
                                   "id": d.get("ID")}, f"{origin}#{i + 1}")
                if rec:
                    out.append(rec)
        return out
    for m in re.finditer(r"@(\w+)\s*\{\s*([^,]+),(.*?)\n\}", txt, re.S):
        d = {"type": m.group(1), "id": m.group(2).strip()}
        for f in re.finditer(r"(\w+)\s*=\s*[{\"](.*?)[}\"]\s*,?\s*$", m.group(3), re.M):
            d[f.group(1).lower()] = f.group(2)
        rec = record_from(d, f"{origin}#{d['id']}")
        if rec:
            out.append(rec)
    return out


def load_doc(f, rel, warnings):
    ext = f.suffix.lower()
    if ext == ".json":
        u, r = L.units_from_json(L.load_json(f), rel)
        return "json", u, r, {}
    if ext == ".pdf":
        u, r, info = L.units_from_pdf(str(f), rel, warnings)
        return "pdf", u, r, info
    if ext in (".md", ".txt", ".tex", ".markdown"):
        u, r = L.units_from_text(f, rel)
        return "text", u, r, {}
    if ext == ".docx":
        u, r = L.units_from_docx(f, rel)
        return "docx", u, r, {}
    if ext in (".html", ".htm", ".xml"):
        raw = L.read_text_file(f)
        raw = re.sub(r"(?is)<(script|style|nav|header|footer|button|noscript|svg)\b[^>]*>.*?</\1>", " ", raw)
        # MathML: keep one readable form (the TeX alttext), not the visible glyphs plus the annotation twice
        raw = re.sub(r"(?is)<math\b[^>]*?\balttext=\"([^\"]*)\"[^>]*>.*?</math>", lambda m: " " + m.group(1) + " ", raw)
        raw = re.sub(r"(?is)<annotation(-xml)?\b[^>]*>.*?</annotation(-xml)?>", " ", raw)
        # headings become Markdown headings so paragraphs keep their section
        raw = re.sub(r"(?is)<h([1-6])\b[^>]*>(.*?)</h\1>",
                     lambda m: "\n\n" + "#" * int(m.group(1)) + " " + " ".join(re.sub(r"<[^>]+>", " ", m.group(2)).split()) + "\n\n", raw)
        txt = re.sub(r"(?i)</?(p|div|li|tr|sec|section|title|abstract|caption|figcaption|table|blockquote|br)\b[^>]*>", "\n\n", raw)
        txt = re.sub(r"<[^>]+>", " ", txt)
        import html as _html
        txt = _html.unescape(txt).replace("\u200b", "").replace("\xa0", " ")
        txt = "\n".join(" ".join(ln.split()) if not ln.lstrip().startswith("#") else ln.strip() for ln in txt.split("\n"))
        tmp = Path("/tmp") / f"rk_{os.getpid()}_{f.stem}.txt"
        try:
            tmp.write_text(txt, encoding="utf-8")
            u, r = L.units_from_text(tmp, rel)
        finally:
            try:
                tmp.unlink(missing_ok=True)
            except Exception:
                pass
        return "text", u, r, {}
    return None, [], [], {}


def walk_dicts(o):
    if isinstance(o, dict):
        yield o
        for v in o.values():
            yield from walk_dicts(v)
    elif isinstance(o, list):
        for v in o:
            yield from walk_dicts(v)


def case_file_map(case):
    """{file basename -> (id, title, dict)} from any dict in case.json pairing an id with a file name."""
    fmap = {}
    for d in walk_dicts(case):
        did = next((s(d[k]) for k in ID_KEYS if isinstance(d.get(k), (str, int)) and s(d[k])), None)
        files = []
        for k in FILE_KEYS:
            v = d.get(k)
            if isinstance(v, str):
                files.append(v)
            elif isinstance(v, list):
                files += [x for x in v if isinstance(x, str)]
        for f in files:
            if DOC_EXT.search(f) and did:
                fmap[f.split("/")[-1]] = (did, s(d.get("title")), d)
    return fmap


def inline_sources(case):
    """Texts embedded in case.json (list of dicts with id + long text)."""
    out = []
    for k, v in case.items():
        if k in ("output_contract",) or not isinstance(v, list):
            continue
        for i, d in enumerate(v):
            if not isinstance(d, dict):
                continue
            txt = None
            for tk in ("full_text", "fulltext", "text", "content", "body", "paragraphs", "excerpt", "excerpts",
                       "passages", "sections"):
                if isinstance(d.get(tk), str) and len(d[tk]) > 200:
                    txt = d[tk]
                    break
                if isinstance(d.get(tk), list) and d[tk]:
                    txt = d[tk]
                    break
            if txt is None:
                continue
            sid = next((s(d[x]) for x in ID_KEYS if d.get(x)), f"{k}[{i}]")
            out.append((sid, d, txt, f"case.json:{k}[{i}]"))
    return out


def brief_lines(case, limit=5200):
    """Compact readable dump of case.json (long texts cut, lists summarised)."""
    out = []

    def rec(o, path, depth):
        if len("\n".join(out)) > limit:
            return
        if isinstance(o, dict):
            for k, v in o.items():
                if isinstance(v, (dict, list)) and depth < 4:
                    if isinstance(v, list) and v and all(isinstance(x, dict) for x in v) and len(v) > 12:
                        out.append(f"{path}{k}: list of {len(v)} objects, keys {sorted(v[0].keys())[:12]}")
                        for x in v[:2]:
                            rec(x, f"{path}{k}[]." , depth + 1)
                        continue
                    if isinstance(v, list) and all(isinstance(x, str) for x in v):
                        out.append(f"{path}{k}: " + " | ".join(x[:300] for x in v)[:1200])
                        continue
                    rec(v, f"{path}{k}.", depth + 1)
                else:
                    t = json.dumps(v, ensure_ascii=False) if not isinstance(v, str) else v
                    t = re.sub(r"\s+", " ", t)
                    out.append(f"{path}{k}: {t[:700]}{' ...' if len(t) > 700 else ''}")
        elif isinstance(o, list):
            for i, x in enumerate(o[:40]):
                rec(x, f"{path}[{i}].", depth + 1) if isinstance(x, (dict, list)) else out.append(f"{path}[{i}]: {str(x)[:400]}")
    rec(case, "", 0)
    return out


def make_digest(sid, title, units, terms, budget=6500):
    head = (f"# {sid} | {title or '(title not found)'}\n{len(units)} units. Line format: [anchor|page|section] text. "
            "Cite the anchor exactly as shown.\n\n")
    body = [u for u in units if u["kind"] != "heading"]
    full = sum(len(u["text"]) + 30 for u in body)

    def loc(u):
        return u["id"] + (f"|p.{u['page']}" if u.get("page") else "") + (f"|{u['section'][:26]}" if u.get("section") else "")
    if full + len(head) <= budget:
        return head + "(complete text)\n" + "".join(f"[{loc(u)}] {u['text']}\n" for u in body), True
    stems = sorted({t[:6] for t in terms if len(t) >= 4})
    sents = []
    for i, u in enumerate(body):
        sec = (u.get("section") or "").lower()
        if re.search(r"refer|acknowledg|funding|bibliograph|author contrib|competing", sec):
            continue
        for k, snt in enumerate(L.sentences(u["text"]) or [u["text"]]):
            t = snt.lower()
            sc = 3 * min(3, sum(1 for st in stems if st in t))
            sc += 3 if re.search(r"abstract|summary|result|conclu|discussion|limitation|摘要|结果|结论", sec) or i < 2 else 0
            sc += 3 if (L.CUE_RE["limitation"].search(snt) or L.CUE_RE["conclusion"].search(snt)) else 0
            sc += 2 if L.CUE_RE["result"].search(snt) else 0
            sc += 2 if L.CUE_RE["data"].search(snt) or L.CUE_RE["method"].search(snt) else 0
            sc += 2 if re.search(r"(in contrast|however|whereas|contrary|inconsistent|did not|no significant|"
                                 r"conflict|disagree|unlike)", t) else 0
            sc += 1 if u["kind"] in ("caption", "table") else 0
            sents.append((sc, i, k, snt))
    keep, used = {}, len(head) + 200
    for sc, i, k, snt in sorted(sents, key=lambda x: (-x[0], x[1], x[2])):
        if sc < 3:
            break
        add = len(snt) + (40 if i not in keep else 1)
        if used + add > budget:
            continue
        keep.setdefault(i, []).append((k, snt[:600]))
        used += add
    txt = head + (f"(key sentences from {len(keep)} of {len(body)} paragraphs; '...' = omitted sentences; full "
                  "paragraphs: rk_find.py --show SID:anchor; search: rk_find.py \"regex\")\n")
    for i in sorted(keep):
        parts, last = [], -1
        for k, snt in sorted(keep[i]):
            parts.append(("... " if k != last + 1 else "") + snt)
            last = k
        txt += f"[{loc(body[i])}] " + " ".join(parts) + "\n"
    return txt, False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", default="deep", choices=["deep", "review", "sr", "trend", "novelty"])
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    a = ap.parse_args()
    inp, work, out = Path(a.input), Path(a.work), Path(a.out)
    (work / "docs").mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    warnings = []
    case_path = find_case(inp)
    case = {}
    if case_path:
        try:
            case = L.load_json(case_path)
        except Exception as e:
            warnings.append(f"case.json unreadable ({e})")
    else:
        warnings.append("case.json not found")
    if not isinstance(case, dict):
        case = {"case": case}
    fmap = case_file_map(case)

    files = []
    for p in sorted(inp.rglob("*")) if inp.is_dir() else []:
        if not p.is_file() or p.name == "task.md" or (case_path and p.resolve() == case_path.resolve()):
            continue
        if SKIP.search(p.name) or p.name.startswith("."):
            continue
        files.append(p)

    records, sources, inventory, catalog_meta = [], {}, [], []
    for f in files:
        rel = str(f.relative_to(inp))
        item = {"file": rel, "bytes": f.stat().st_size}
        ext = f.suffix.lower()
        try:
            recs = []
            if ext == ".json":
                obj = L.load_json(f)
                recs = records_in_json(obj, rel)
                if not recs and isinstance(obj, dict) and not paragraphs_like(obj) and len(json.dumps(obj)) < 1500:
                    item["role"] = "metadata"
            elif ext == ".csv":
                recs = records_in_csv(f, rel)
                if not recs:
                    try:
                        crows = list(csv.DictReader(io.StringIO(L.read_text_file(f))))
                        if crows and any(re.search(r"doi|url|arxiv|year|record", k or "", re.I) for k in crows[0]):
                            for ri, crow in enumerate(crows):
                                cl = {(k or "").strip().lower(): s(v) for k, v in crow.items()}
                                cdoi = norm_doi(cl.get("doi") or "")
                                if cdoi or cl.get("record") or cl.get("id") or cl.get("path"):
                                    catalog_meta.append({"row": ri + 2, "origin": rel,
                                                         "id": cl.get("record") or cl.get("id") or cl.get("source") or "",
                                                         "doi": cdoi, "year": year_of(cl), "venue": cl.get("venue") or cl.get("journal") or "",
                                                         "url": cl.get("url") or "", "path": cl.get("path") or ""})
                    except Exception:
                        pass
            elif ext in (".bib", ".ris"):
                recs = records_in_bib(f, rel)
            if recs:
                item["role"] = f"records x{len(recs)}"
                records += recs
                inventory.append(item)
                continue
            if item.get("role") == "metadata":
                inventory.append(item)
                continue
            kind, units, refs, info = load_doc(f, rel, warnings)
            if kind is None and ext == ".csv":
                kind, units = "table", [{"id": f"row{i + 1}", "text": line, "kind": "table", "section": None, "src": rel}
                                        for i, line in enumerate(L.read_text_file(f).splitlines()) if line.strip()]
                refs, info = [], {}
        except Exception as e:
            item["error"] = f"{type(e).__name__}: {e}"[:200]
            warnings.append(f"{rel}: could not be parsed ({item['error']}) -> record as extraction_failed")
            kind, units, refs, info = "failed", [], [], {}
        if kind is None:
            item["role"] = "skipped (unsupported type)"
            inventory.append(item)
            continue
        cid = fmap.get(f.name)
        sid = cid[0] if cid else re.sub(r"[-_.](full|text|fulltext|paper|main|v\d+)$", "", f.stem, flags=re.I)
        sid = re.sub(r"[^\w.\-]", "_", sid)[:40]
        item.update(role="source", sid=sid, kind=kind, units=len(units), pages=info.get("pages"))
        inventory.append(item)
        prev = sources.get(sid)
        chars = sum(len(u["text"]) for u in units)
        if prev and prev["chars"] >= chars:
            prev["files"].append(rel)
            continue
        sources[sid] = {"sid": sid, "files": [rel] + (prev["files"] if prev else []), "kind": kind, "units": units,
                        "refs": refs, "chars": chars, "pages": info.get("pages"), "ocr": info.get("ocr"),
                        "case_title": cid[1] if cid else "", "case_meta": cid[2] if cid else {}}
    for sid, d, txt, origin in inline_sources(case):
        if sid in sources:
            continue
        if isinstance(txt, str):
            safe_sid = re.sub(r"[^\w]", "_", sid)
            tmp = Path("/tmp") / f"rk_{os.getpid()}_{safe_sid}.txt"
            try:
                tmp.write_text(txt, encoding="utf-8")
                units, _ = L.units_from_text(tmp, origin)
            finally:
                try:
                    tmp.unlink(missing_ok=True)
                except Exception:
                    pass
        else:
            units, _ = L.units_from_json(txt, origin)
        sources[sid] = {"sid": sid, "files": [origin], "kind": "inline", "units": units, "refs": [],
                        "chars": sum(len(u["text"]) for u in units), "pages": None, "case_title": s(d.get("title")),
                        "case_meta": d}
        r = record_from(d, origin)
        if r and not any(x.get("rid") == sid for x in records):
            r["rid"] = r["rid"] or sid
            records.append(r)
    # records embedded in case.json (record lists without long text)
    for k, v in case.items():
        if k == "output_contract" or not isinstance(v, (list, dict)):
            continue
        for r in records_in_json(v, f"case.json:{k}"):
            if not any((r["doi"] and r["doi"] == x["doi"]) or norm_title(r["title"]) == norm_title(x["title"]) and
                       r.get("rid") == x.get("rid") for x in records):
                records.append(r)

    # record ids
    used = set()
    for i, r in enumerate(records):
        rid = r.get("rid")
        if not rid or rid in used:
            rid = f"R{i + 1}"
            while rid in used:
                rid += "b"
        r["rid"] = rid
        used.add(rid)

    # source titles / metadata
    for sid, S in sources.items():
        units = S["units"]
        title = S["case_title"]
        if not title:
            h = [u["text"] for u in units[:4] if 12 < len(u["text"]) < 240 and not re.match(
                r"^\s*(abstract|摘要|summary|\d+\.?\s|introduction|doi|https?:)", u["text"], re.I) and not u["text"].endswith(".")]
            title = h[0] if h else ""
        S["title"] = re.sub(r"^#+\s*", "", title)[:240]
        head = " ".join(u["text"] for u in units[:12])[:6000]
        m = re.search(r"\b(10\.\d{4,9}/[^\s\"<>;,]+[^\s\"<>;,.)\]])", head)
        S["doi"] = norm_doi(m.group(1)) if m else norm_doi((S["case_meta"] or {}).get("doi") or (S["case_meta"] or {}).get("DOI"))
        S["year"] = year_of(S["case_meta"] or {})
        if not S["year"]:
            m = re.search(r"(?:published|received|accepted|©|\(c\)|copyright|year[:\s])\D{0,25}((?:19|20)\d\d)", head, re.I)
            S["year"] = int(m.group(1)) if m else None
        if not S["year"]:
            m = re.search(r"\(((?:19|20)\d\d)\)|\b((?:19|20)\d\d)\.\s*(?:DOI|doi)", " ".join(u["text"] for u in units[:3]))
            S["year"] = int(m.group(1) or m.group(2)) if m else None
            S["year_from_text"] = bool(S["year"])
        S["status"] = "parsed" if S["chars"] > 300 else ("extraction_failed" if S["chars"] == 0 else "very_short")
        if S.get("ocr"):
            S["status"] = "ocr_text"
        if S["status"] != "parsed":
            warnings.append(f"source {sid}: {S['status']} ({S['chars']} chars) -> record the limit; do not invent content")
    # enrich source metadata from catalog CSV rows (when no title-bearing records exist)
    for cm in catalog_meta:
        cid_ = cm["id"]
        cpath = cm["path"].split("/")[-1] if cm["path"] else ""
        target = next((sid for sid, S in sources.items()
                       if (cid_ and sid.lower() == cid_.lower()) or (cpath and any(cpath == f.split("/")[-1] for f in S["files"]))), None)
        if target:
            if cm["doi"] and not sources[target]["doi"]:
                sources[target]["doi"] = cm["doi"]
            if cm["year"] and not sources[target]["year"]:
                sources[target]["year"] = cm["year"]
            if cm["venue"]:
                sources[target]["venue"] = cm["venue"]

    # link records <-> sources
    for r in records:
        r["source"] = ""
        nt = norm_title(r["title"])
        for sid, S in sources.items():
            fh = r.get("fulltext_hint", "").split("/")[-1]
            if fh and any(fh == f.split("/")[-1] for f in S["files"]):
                r["source"] = sid
                break
            if r["rid"] == sid or (r["doi"] and r["doi"] == S.get("doi")):
                r["source"] = sid
                break
        if not r["source"] and nt:
            for sid, S in sources.items():
                st = norm_title(S["title"])
                body = L.norm(" ".join(u["text"] for u in S["units"][:6]))
                body = re.sub(r"[^a-z0-9一-鿿]+", " ", body)
                if (st and (st == nt or (len(nt) > 25 and (nt in st or st in nt)))) or (len(nt) > 30 and nt in body) or \
                        (r["doi"] and r["doi"] in L.norm(" ".join(u["text"] for u in S["units"][:15]))):
                    r["source"] = sid
                    break
    # second pass: fuzzy title / arXiv-id match for records still unlinked (hyphenation, PDF title lines, versions)
    def toks(t):
        return set(re.sub(r"[^a-z0-9一-鿿]+", " ", L.norm(re.sub(r"(?<=\w)-(?=\w)", "", t or ""))).split())
    taken = {r["source"] for r in records if r["source"]}
    for r in records:
        if r["source"]:
            continue
        tt = {w for w in toks(r["title"]) if len(w) > 2}
        ax = re.search(r"(\d{4}\.\d{4,5})", " ".join([r.get("doi") or "", r.get("pmid") or "", r.get("relation") or "",
                                                     json.dumps(r.get("_ids") or {})]))
        best, bs = None, 0.0
        for sid, S in sources.items():
            if sid in taken:
                continue
            head = " ".join(u["text"] for u in S["units"][:30])
            hv = toks(head) | toks(S["title"])
            sc = len(tt & hv) / len(tt) if len(tt) >= 5 else 0.0
            if ax and ax.group(1) in head:
                sc = max(sc, 0.95)
            if sc > bs:
                best, bs = sid, sc
        if best and bs >= 0.85:
            r["source"] = best
            r["link_basis"] = "fuzzy title/arXiv id match (%.2f)" % bs
            taken.add(best)
    linked = {r["source"] for r in records if r["source"]}
    for sid, S in sources.items():
        S["records"] = [r["rid"] for r in records if r["source"] == sid]
        if records and sid not in linked:
            S["flags"] = S.get("flags", []) + ["no_record"]
        rec = next((r for r in records if r["source"] == sid), None)
        if rec and S.get("kind") != "record_abstract":
            head = " ".join(u["text"] for u in S["units"][:40])[:20000]
            m = re.search(r"arXiv:\s?(\d{4}\.\d{4,5})(v\d+)?", head)
            if m and rec.get("doi") and "arxiv" not in rec["doi"] and not PREPRINT.search(rec.get("journal") or ""):
                S["flags"] = S.get("flags", []) + ["fulltext_is_preprint(arXiv:%s%s; record = %s)" % (
                    m.group(1), m.group(2) or "", rec.get("journal") or rec["doi"])]
        if rec:
            S["year"] = S["year"] or rec["year"]
            S["doi"] = S["doi"] or rec["doi"]
            if not S["title"] or len(S["title"]) < 15 or (not S["case_title"] and rec["title"] and
                                                         norm_title(rec["title"]) != norm_title(S["title"])):
                S["title"] = rec["title"]  # the record's title beats a guessed first PDF line (often an author line)

    # duplicates and flags
    groups = {}
    for r in records:
        keys = [k for k in (("doi:" + r["doi"]) if r["doi"] else "", ("pmid:" + r["pmid"]) if r["pmid"] else "",
                            ("t:" + norm_title(r["title"])) if len(norm_title(r["title"])) > 20 else "") if k]
        g = next((groups[k] for k in keys if k in groups), None)
        g = g if g is not None else len(set(groups.values()))
        for k in keys:
            groups[k] = g
        r["_g"] = g
    by_g = {}
    for r in records:
        by_g.setdefault(r["_g"], []).append(r["rid"])
    for r in records:
        r["flags"] = []
        sib = [x for x in by_g[r["_g"]] if x != r["rid"]]
        if sib:
            r["flags"].append("duplicate_of:" + ",".join(sib))
        if not r["source"]:
            r["flags"].append("no_fulltext" + ("(abstract_only)" if r["abstract"] else "(metadata_only)"))
        if not r["year"]:
            ys = sources.get(r["source"], {}).get("year") if r["source"] else None
            r["flags"].append("year_missing" + (f"(source text says {ys})" if ys else ""))
        if not r["doi"] and not r["pmid"]:
            r["flags"].append("no_identifier")
        if PREPRINT.search(" ".join([r["type"], r["journal"], r["doi"]])) or "is-preprint-of" in r["relation"]:
            r["flags"].append("preprint")
        if RETRACT.search(" ".join([r["title"], r["type"], r["relation"]])):
            r["flags"].append("retraction_or_correction_notice")
        del r["_g"]
        r.pop("_ids", None)
    # preprint/journal pairs with near-identical titles but different DOIs
    for i, x in enumerate(records):
        for y in records[i + 1:]:
            tx, ty = set(norm_title(x["title"]).split()), set(norm_title(y["title"]).split())
            if tx and ty and len(tx & ty) / max(1, len(tx | ty)) > 0.75 and not any(f.startswith("duplicate_of") for f in x["flags"]):
                x["flags"].append(f"possible_version_of:{y['rid']}")
                y["flags"].append(f"possible_version_of:{x['rid']}")
    for x in records:
        for m in re.finditer(r"10\.\d{4,9}/[^\s\"',}\]]+", x["relation"]):
            y = next((r for r in records if r["doi"] and r["doi"] == norm_doi(m.group(0)) and r is not x), None)
            if y:
                for a_, b_ in ((x, y), (y, x)):
                    if f"possible_version_of:{b_['rid']}" not in a_["flags"]:
                        a_["flags"].append(f"possible_version_of:{b_['rid']}")
    # abstract-only records become citable pseudo-sources (anchor ABS)
    for r in records:
        if not r["source"] and r["abstract"] and len(r["abstract"]) > 80:
            sid = r["rid"] if r["rid"] not in sources else r["rid"] + "-abs"
            sources[sid] = {"sid": sid, "files": [r["origin"]], "kind": "record_abstract", "chars": len(r["abstract"]),
                            "units": [{"id": "TITLE", "text": r["title"], "kind": "heading", "section": "record"},
                                      {"id": "ABS", "text": r["abstract"], "kind": "paragraph", "section": "abstract"}],
                            "refs": [], "title": r["title"], "doi": r["doi"], "year": r["year"], "status": "abstract_only",
                            "records": [r["rid"]], "pages": None}
            r["abstract_source"] = sid

    # topic terms for digests
    qtxt = " ".join(L.norm(x) for x in brief_lines(case, 3000))
    terms = {}
    for w in re.findall(r"[a-z][a-z0-9\-]{3,}", qtxt):
        if w not in ("case", "task", "output", "contract", "source", "sources", "record", "records", "json", "input",
                     "field", "fields", "must", "should", "with", "from", "that", "this", "each", "every", "required"):
            terms[w] = terms.get(w, 0) + 1
    terms = [w for w, _ in sorted(terms.items(), key=lambda x: -x[1])][:50]

    docs_index = []
    for sid, S in sources.items():
        units = S["units"]
        for u in units:
            u["doc"] = sid
        (work / "docs" / f"{sid}.units.json").write_text(json.dumps(units, ensure_ascii=False, indent=0))
        (work / "docs" / f"{sid}.full.md").write_text(
            "".join(f"[{u['id']}{'|p.' + str(u['page']) if u.get('page') else ''}] {u['text']}\n" for u in units), encoding="utf-8")
        complete = None
        if units:
            dg, complete = make_digest(sid, S.get("title"), units, terms)
            (work / "docs" / f"{sid}.digest.md").write_text(dg, encoding="utf-8")
        topic_hits = sum(1 for t in terms[:30] if t in L.norm(" ".join(u["text"] for u in units)))
        rec_auth = next((r.get("authors") for r in records if (r.get("source") == sid or r.get("abstract_source") == sid)
                         and r.get("authors")), "")
        first = re.split(r"[;,]| and ", rec_auth)[0].strip() if rec_auth else ""
        if first and " " in first and not re.search(r",", rec_auth.split(";")[0]):
            first = first.split()[-1]  # "Given Family" -> "Family"
        cite_as = (first + (" et al." if re.search(r"[;,]| and ", rec_auth.strip().rstrip(";")) else "")) if first else ""
        docs_index.append({"doc_id": sid, "title": S.get("title"), "authors": rec_auth[:200], "cite_as": cite_as,
                           "files": S["files"], "kind": S["kind"],
                           "paragraphs": len(units), "chars": S["chars"], "pages": S.get("pages"),
                           "parse_status": S.get("status"), "year": S.get("year"), "doi": S.get("doi"),
                           "records": S.get("records", []), "flags": S.get("flags", []),
                           "digest_complete": complete, "topic_term_hits": topic_hits})
    hits = sorted(d["topic_term_hits"] for d in docs_index if d["kind"] != "record_abstract")
    med = hits[len(hits) // 2] if hits else 0
    for d in docs_index:
        if med >= 5 and d["topic_term_hits"] < 0.4 * med and d["kind"] != "record_abstract":
            d["flags"].append("few_topic_terms")
            warnings.append(f"{d['doc_id']}: few topic terms ({d['topic_term_hits']} vs median {med}) - check relevance")
    # near-duplicate full texts
    sh = {d["doc_id"]: set() for d in docs_index}
    for d in docs_index:
        w = re.findall(r"\w+", L.norm(" ".join(u["text"] for u in sources[d["doc_id"]]["units"])))[:4000]
        sh[d["doc_id"]] = {" ".join(w[i:i + 5]) for i in range(max(0, len(w) - 4))}
    ids = list(sh)
    for i in range(len(ids)):
        for j in range(i + 1, len(ids)):
            A, B = sh[ids[i]], sh[ids[j]]
            if A and B and len(A & B) / max(1, min(len(A), len(B))) > 0.4:
                warnings.append(f"{ids[i]} and {ids[j]} share {len(A & B) / max(1, min(len(A), len(B))):.0%} of their text: "
                                "versions of one study? count it once and say which version you used")
                for d in docs_index:
                    if d["doc_id"] in (ids[i], ids[j]):
                        d["flags"].append("text_overlap:" + (ids[j] if d["doc_id"] == ids[i] else ids[i]))
    for d in docs_index:
        for f in d["flags"]:
            if f.startswith("text_overlap:"):
                other = next((x for x in docs_index if x["doc_id"] == f.split(":", 1)[1]), None)
                for r1 in d["records"]:
                    for r2 in (other or {}).get("records", []):
                        rr = next((r for r in records if r["rid"] == r1), None)
                        if rr is not None and f"possible_version_of:{r2}" not in rr["flags"]:
                            rr["flags"].append(f"possible_version_of:{r2}")
    # cross-source DOI / arXiv duplicate & version pairs (works even without Crossref/EuropePMC records)
    dup_pairs = []
    seen_pairs = set()
    by_doi = {}
    by_ax = {}
    for d in docs_index:
        if d["kind"] == "record_abstract":
            continue
        if d.get("doi"):
            by_doi.setdefault(norm_doi(d["doi"]), []).append(d["doc_id"])
        txt_head = " ".join(u["text"] for u in sources[d["doc_id"]]["units"][:12])[:8000]
        m_ax = re.search(r"arXiv:\s*(\d{4}\.\d{4,5})", txt_head, re.I)
        if m_ax:
            by_ax.setdefault(m_ax.group(1), []).append(d["doc_id"])
    for kind_tag, grp_map in (("same_doi", by_doi), ("same_arxiv", by_ax)):
        for ident, sids in grp_map.items():
            if len(sids) < 2:
                continue
            for i in range(len(sids)):
                for j in range(i + 1, len(sids)):
                    pair = tuple(sorted((sids[i], sids[j])))
                    if pair in seen_pairs:
                        continue
                    seen_pairs.add(pair)
                    dup_pairs.append({"pair": list(pair), "basis": f"{kind_tag}:{ident}"})
                    for d in docs_index:
                        if d["doc_id"] in pair:
                            other_id = pair[1] if d["doc_id"] == pair[0] else pair[0]
                            fl_ = f"duplicate_or_version:{other_id}({ident})"
                            if fl_ not in d["flags"]:
                                d["flags"].append(fl_)
    for d in docs_index:
        for f in d["flags"]:
            if f.startswith("text_overlap:"):
                other_id = f.split(":", 1)[1]
                pair = tuple(sorted((d["doc_id"], other_id)))
                if pair not in seen_pairs:
                    seen_pairs.add(pair)
                    dup_pairs.append({"pair": list(pair), "basis": "text_overlap"})
    if dup_pairs:
        warnings.append("duplicate/version source pairs detected: " + "; ".join(f"{p['pair'][0]}~{p['pair'][1]} ({p['basis']})" for p in dup_pairs[:6]))
    # collect all identifiers present in /input so fabrication guard can validate references
    all_raw = " ".join(
        [json.dumps(case, ensure_ascii=False)] +
        [json.dumps(records, ensure_ascii=False)] +
        [json.dumps(catalog_meta, ensure_ascii=False)] +
        [" ".join(u["text"] for u in sources[d["doc_id"]]["units"]) for d in docs_index]
    )
    known_dois = sorted({norm_doi(m.group(1)) for m in re.finditer(r"\b(10\.\d{4,9}/[^\s\"'<>;,)\]]+)", all_raw)})
    known_arxiv = sorted({m.group(1) for m in re.finditer(r"\b(\d{4}\.\d{4,5})(?:v\d+)?\b", all_raw)})
    # detect mode hint (default closed/offline corpus)
    case_str = json.dumps(case, ensure_ascii=False).lower()
    mode_hint = "hybrid_live" if re.search(r"live[_ ]search|web[_ ]search|api[_ ]endpoint|external[_ ]search\s*[:=]\s*(?:true|allowed|required)", case_str) and not re.search(r"no external|offline|frozen packet|only this", case_str) else "offline_corpus"
    corpus = {"case_id": case.get("case_id") or case.get("id"), "profile": a.profile, "mode": mode_hint,
              "docs": docs_index, "records": records, "catalog_meta": catalog_meta, "duplicate_pairs": dup_pairs,
              "known_dois": known_dois, "known_arxiv": known_arxiv,
              "inventory": inventory, "warnings": warnings, "terms": terms[:30], "started_epoch": time.time()}
    (work / "corpus.json").write_text(json.dumps(corpus, ensure_ascii=False, indent=1))
    (work / "source_catalog.json").write_text(json.dumps({
        "case_id": corpus["case_id"], "mode": mode_hint, "docs": docs_index,
        "records_count": len(records), "catalog_meta_count": len(catalog_meta),
        "duplicate_pairs": dup_pairs, "known_dois": known_dois, "known_arxiv": known_arxiv
    }, ensure_ascii=False, indent=1))
    # combined compact digest bundle so the agent reads small corpora in 1-2 tool calls
    bundle_parts = [f"# ALL DIGESTS ({len(docs_index)} sources, mode={mode_hint})\n"
                    "Cite exact anchors inside [...] before the first |. Never invent missing text.\n"]
    per_budget = max(900, min(2800, 13000 // max(1, len(docs_index))))
    for d in docs_index:
        sid = d["doc_id"]
        dg_p = work / "docs" / f"{sid}.digest.md"
        if dg_p.is_file():
            txt_d = dg_p.read_text(encoding="utf-8")
            if len(txt_d) > per_budget:
                txt_d = txt_d[:per_budget].rsplit("\n", 1)[0] + f"\n... [truncated; full digest: cat /app/work/docs/{sid}.digest.md]\n"
            bundle_parts.append(txt_d)
    (work / "all_digests.md").write_text("\n---\n".join(bundle_parts), encoding="utf-8")
    # Compact cross-corpus index of table/caption/numeric/revision lines missed by truncated digests
    all_dg_norm = L.norm("\n".join(bundle_parts))
    rev_re = re.compile(r"\b(?:errat(?:um|a)|corrigend(?:um|a)|retract(?:ed|ion)|supersed(?:ed|es)|withdrawn|addend(?:um|a))\b|(?:published|editorial|author)\s+correction\b|correction\s*[:\-]", re.I)
    tbl_re = re.compile(r"\b(?:table\s*\d+|supplementary\s+table)\b", re.I)
    stat_re = re.compile(r"(?:±|\+/-|\bp\s*[<=>]\s*0?\.\d+|95\s*%\s*CI|\bIQR\b|\bOR\s*[=:]\s*[\d.]|\bRR\s*[=:]\s*[\d.]|\bHR\s*[=:]\s*[\d.])", re.I)
    num_re = re.compile(r"[-+]?\d+(?:\.\d+)?")
    ti_rev, ti_by_src = [], {}
    for d in docs_index:
        sid = d["doc_id"]
        src_tbl, src_stat = [], []
        for u in sources[sid]["units"]:
            ut = " ".join((u.get("text") or "").split())
            if not ut:
                continue
            un = L.norm(ut)
            snippet_probe = un[:80] if len(un) > 80 else un
            in_dg = bool(snippet_probe and snippet_probe in all_dg_norm)
            is_rev = bool(rev_re.search(ut))
            is_tbl = bool(tbl_re.search(ut) or ut.count("|") >= 2)
            is_stat = bool(stat_re.search(ut))
            if is_rev:
                line = f"[{sid} {u['id']}] (REV) {ut[:240]}"
                if line not in ti_rev:
                    ti_rev.append(line)
            elif not in_dg and is_tbl:
                src_tbl.append((len(num_re.findall(ut)), f"[{sid} {u['id']}] (TBL) {ut[:220]}"))
            elif not in_dg and is_stat:
                src_stat.append((len(num_re.findall(ut)), f"[{sid} {u['id']}] (NUM) {ut[:200]}"))
        src_tbl.sort(key=lambda x: -x[0])
        src_stat.sort(key=lambda x: -x[0])
        ti_by_src[sid] = ([x[1] for x in src_tbl], [x[1] for x in src_stat])
    TI_CAP = 5800
    ti_lines = [f"# TABLE & REVISION INDEX ({len(docs_index)} sources; lines omitted from all_digests.md)",
                "Verify full anchor with rk_find.py --show SID:anchor before citing numbers."]
    ti_used = sum(len(x) + 1 for x in ti_lines)
    # 1) Highest priority: errata/retraction/correction lines across all sources
    for ln in ti_rev:
        if ti_used + len(ln) + 1 <= TI_CAP - 400:
            ti_lines.append(ln)
            ti_used += len(ln) + 1
    # 2) Round-robin table/caption lines not in all_digests.md
    sids_ti = [d["doc_id"] for d in docs_index]
    ti_dropped = 0
    for idx_pass in range(2):
        round_idx = 0
        while True:
            added_any = False
            for sid in sids_ti:
                lst = ti_by_src[sid][idx_pass]
                if round_idx < len(lst):
                    ln = lst[round_idx]
                    if ti_used + len(ln) + 1 <= TI_CAP - 120:
                        ti_lines.append(ln)
                        ti_used += len(ln) + 1
                        added_any = True
                    else:
                        ti_dropped += 1
            round_idx += 1
            if not added_any:
                break
    if ti_dropped:
        ti_lines.append(f"... [{ti_dropped} extra indexed lines omitted; use rk_find.py --plan or --show]")
    if len(ti_lines) == 2:
        ti_lines.append("(all table/stat/revision lines already visible in all_digests.md)")
    (work / "table_index.md").write_text("\n".join(ti_lines) + "\n", encoding="utf-8")
    (work / "case.json").write_text(json.dumps(case, ensure_ascii=False, indent=1))
    with open(work / "records.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["record_id", "year", "doi", "pmid", "title", "journal", "type", "linked_source", "flags", "origin"])
        for r in records:
            w.writerow([r["rid"], r["year"] or "", r["doi"], r["pmid"], r["title"], r["journal"], r["type"],
                        r["source"] or r.get("abstract_source", ""), ";".join(r["flags"]), r["origin"]])
    bl = brief_lines(case, 12000)
    (work / "case_brief.md").write_text("# case.json (compact; long values cut at 700 chars)\n" + "\n".join(bl), encoding="utf-8")

    # screening prefill: criteria found in case.json + one row per record/source with kit suggestions
    crit = []
    for d in walk_dicts(case):
        for k, v in d.items():
            kl = k.lower()
            if not isinstance(v, list) or not re.search(r"inclu|exclu|criteri|eligib", kl):
                continue
            typ = "exclude" if "exclu" in kl else ("include" if "inclu" in kl else "")
            for i, x in enumerate(v):
                if isinstance(x, str):
                    m = re.match(r"^\s*([A-Za-z]{1,6}[-_]?\d{1,3}[a-z]?)\s*[:.)\-]\s*(.*)$", x)
                    cid_, txt = (m.group(1), m.group(2)) if m else ((("EC" if typ == "exclude" else "IC") + str(i + 1)), x)
                    crit.append({"id": cid_, "type": typ or ("exclude" if re.match(r"(?i)e|x", cid_) else "include"),
                                 "text": txt, "basis": f"case.json {k}[{i}]"})
                elif isinstance(x, dict) and (x.get("text") or x.get("criterion") or x.get("description")):
                    cid_ = s(x.get("id") or x.get("code") or f"C{i + 1}")
                    crit.append({"id": cid_, "type": s(x.get("type")) or typ or ("exclude" if re.match(r"(?i)(e|x)", cid_) else "include"),
                                 "text": s(x.get("text") or x.get("criterion") or x.get("description")), "basis": f"case.json {k}[{i}]"})
    if not any(c["id"] == "EC-DUP" for c in crit):
        crit.append({"id": "EC-DUP", "type": "exclude", "text": "repeat or other version of a record already kept",
                     "basis": "kit standard rule"})
    rows = []
    for r in records:
        sug = ""
        if any(f.startswith("duplicate_of") or f.startswith("possible_version_of") for f in r["flags"]):
            sug = "check versions: keep the peer-reviewed/most complete one, the other is duplicate (EC-DUP)"
        elif not r["source"]:
            sug = "no full text: abstract-level evidence or not_retrievable"
        rows.append({"id": r["rid"], "source": r["source"] or r.get("abstract_source", ""), "stage1": "", "stage2": "",
                     "criterion": "", "reason": "", "kit_hint": sug + (f" flags: {','.join(r['flags'])}" if r["flags"] else "")})
    for d in docs_index:
        if not d["records"] and d["kind"] != "record_abstract":
            rows.append({"id": d["doc_id"], "source": d["doc_id"], "stage1": "", "stage2": "", "criterion": "", "reason": "",
                         "kit_hint": "source without a record" + (f"; flags: {','.join(d['flags'])}" if d["flags"] else "")})
    (work / "screening.prefill.json").write_text(json.dumps({"criteria": crit, "decisions": rows}, ensure_ascii=False, indent=1),
                                                 encoding="utf-8")
    sd = Path(__file__).resolve().parent.parent / "templates"
    for n in sorted(sd.glob("*.template.json")) if sd.is_dir() else []:
        if n.name.startswith(("common", a.profile)):
            (work / n.name.replace(a.profile + ".", "").replace("common.", "")).write_text(n.read_text(encoding="utf-8"), encoding="utf-8")
    fin = Path(__file__).resolve().parent / "rk_finalize.py"
    r = subprocess.run([sys.executable, str(fin), "--profile", a.profile, "--work", str(work), "--out", str(out),
                        "--draft", "--quiet"], capture_output=True, text=True, timeout=50)
    draft = "draft result.json written" if r.returncode == 0 else f"draft FAILED: {r.stderr[-300:]}"

    contract = case.get("output_contract")
    ck = list(contract.keys()) if isinstance(contract, dict) else (contract if isinstance(contract, list) else [])
    ti_sz = (work / "table_index.md").stat().st_size
    dg_sz = (work / "all_digests.md").stat().st_size
    lines = [f"case_id={corpus['case_id']} | profile={a.profile} | mode={mode_hint} | {len(docs_index)} sources | {len(records)} records | {draft}",
             f"digests: all_digests.md ({dg_sz} B) | table_index.md ({ti_sz} B, REV/TBL/NUM leads) — read BOTH in separate calls",
             "output_contract keys: " + json.dumps(ck, ensure_ascii=False)[:600],
             "--- case.json (compact; full: cat /app/work/case_brief.md) ---"]
    btxt = "\n".join(bl)
    lines.append(btxt[:2600] + ("\n...[cut: cat /app/work/case_brief.md]" if len(btxt) > 2600 else ""))
    lines.append("--- sources (SID | kind/status | paras | chars | year | doi | records | flags | cite as (from the record) | title) ---")
    for d in docs_index:
        lines.append(f"{d['doc_id']} | {d['kind']}/{d['parse_status']} | {d['paragraphs']} | {d['chars']} | {d['year'] or '-'} | "
                     f"{d['doi'] or '-'} | {','.join(d['records']) or '-'} | {','.join(d['flags']) or '-'} | "
                     f"{d.get('cite_as') or '-'} | {(d['title'] or '')[:60]}")
    if records:
        lines.append("--- records (RID | year | doi | source | flags | title) ---")
        for r in records:
            lines.append(f"{r['rid']} | {r['year'] or '-'} | {r['doi'] or r['pmid'] or '-'} | {r['source'] or r.get('abstract_source') or '-'} | "
                         f"{','.join(r['flags']) or '-'} | {r['title'][:60]}")
    yc, seen_g = {}, set()
    for r in records:
        grp = tuple(sorted([r["rid"]] + [x for f in r["flags"] if f.startswith(("duplicate_of:", "possible_version_of:"))
                                         for x in f.split(":", 1)[1].split(",")]))
        if grp in seen_g:
            continue
        seen_g.add(grp)
        y = r["year"] or (sources.get(r["source"], {}).get("year") if r["source"] else None) or "no_year"
        yc[y] = yc.get(y, 0) + 1
    if yc:
        lines.append("record years (one per study, versions/duplicates merged; before screening): " +
                     ", ".join(f"{y}:{n}" for y, n in sorted(yc.items(), key=lambda x: str(x[0]))))
    for wmsg in warnings[:10]:
        lines.append("WARNING: " + wmsg[:220])
    if dup_pairs:
        lines.append("duplicate/version pairs: " + "; ".join(f"{p['pair'][0]}~{p['pair'][1]} ({p['basis']})" for p in dup_pairs[:6]))
    lines.append("next: read /app/work/table_index.md and /app/work/all_digests.md (separate calls); rk_find.py --plan; rk_calc.py for math")
    txt = "\n".join(lines)
    print(txt[:6500] + ("\n...[summary cut; tables in /app/work/corpus.json and records.csv]" if len(txt) > 6500 else ""))
    log_call(work, "rk_prepare.py", {"profile": a.profile, "input": str(inp)},
             f"{len(docs_index)} sources, {len(records)} records, {len(warnings)} warnings, {draft}")


if __name__ == "__main__":
    main()
