#!/usr/bin/env python3
"""Reference-set coverage, per-miss attribution and supplementary-search gain (stdlib only).

  coverage.py init                 draft /app/work/plan.json from the ingested inventory (edit it, then run)
  coverage.py run                  compute everything, write deliverables + /app/output/result.json
  coverage.py local --query Q [--from 2003 --to 2011 --fields title,abstract]
                                   evaluate a query against the LOCAL snapshot (all ingested records) and show which
                                   reference items it would retrieve (labelled as a snapshot simulation, not a live search)
  coverage.py explain --ref K06 --run R2   why reference K06 was / was not retrieved by run R2

Denominator = the frozen reference set (never the search results). Match rules, in order: DOI/PMID exact ->
normalised title + year (+-1) -> probable (title >= 0.75 + first author + year; needs adjudication) -> none.
"""
import argparse
import csv
import hashlib
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import srclib as S  # noqa: E402

PLAN = os.path.join(S.WORK, "plan.json")
MISS_CLASSES = {
    "time_window": "record year outside the run's date window",
    "field_restriction": "query terms present in the record but outside the searched field(s)",
    "vocabulary_gap": "a required query term (or all synonyms of a concept) absent from title/abstract/keywords",
    "excluded_by_not": "a NOT clause removed the record",
    "ranking_or_page_cutoff": "query logic matches the record but the source returned only the top N of a larger total",
    "source_not_indexed": "the record does not appear in any response from that source, although the query matches it",
    "identifier_anomaly": "missing/malformed/conflicting DOI or version mismatch prevented an exact match",
    "unresolvable_reference": "reference has no title, DOI or citation string at all",
    "metadata_not_in_material": "reference is identified (DOI) but no title/abstract exists in the material: the run did not return it, the exact clause cannot be named",
    "query_not_recorded": "the run's query text is not in the material, so the clause cannot be named",
    "source_error": "the run's response is an error/timeout/empty page",
}


def map_fields(spec):
    """plan field names (title, tiab, bibliographic, abstract ...) -> record keys; None = title/abstract/keywords."""
    out = []
    for f in (spec or "").replace(";", ",").replace("+", ",").split(","):
        f = f.strip().lower()
        if f:
            out += S.FIELD_MAP.get(f, [f] if f in ("title", "abstract", "keywords", "authors", "venue", "year") else [])
    return list(dict.fromkeys(out)) or None


def is_lookup(r):
    """DOI / id lookups are metadata look-ups, not search results."""
    return bool(re.search(r"lookup|by_doi|doi_|metadata|resolve", r.get("source_file", ""), re.I))


def load_recs():
    return S.load_json(os.path.join(S.WORK, "records.json"), []) or []


def load_refgraph(rid):
    g = S.load_json(os.path.join(S.WORK, "refgraph", rid + ".json"))
    return g["references"] if g else []


def select(selectors, recs):
    out = []
    idx = {r["rec_id"]: r for r in recs}
    for sel in selectors or []:
        kind, _, val = str(sel).partition(":")
        if kind == "refgraph":
            out += load_refgraph(val)
        elif kind == "file":
            out += [r for r in recs if val and val in r.get("source_file", "")]
        elif kind in ("rec", "recs"):
            out += [idx[x.strip()] for x in val.split(",") if x.strip() in idx]
        elif kind == "doi":
            out += [r for r in recs if r.get("doi") == S.norm_doi(val)][:1]
    return out


RUN_ID_RXS = [re.compile(r"(?<![A-Za-z0-9])([QSR]\d{1,3}[a-z]?)(?![0-9])", re.I),
              re.compile(r"(?<![A-Za-z0-9])(?:run|search)[_-]?([A-Za-z0-9]{1,3})(?=[_.\-])", re.I)]


def run_id_from(name):
    for rx in RUN_ID_RXS:
        m = rx.search(name)
        if m:
            return m.group(1).upper()
    return None


def _protocol_lines():
    """lines of protocol / log / workflow documents (markdown tables, text, CSV) for run hints."""
    out = []
    for e in S.load_json(os.path.join(S.WORK, "sources.json"), []) or []:
        if e.get("doc_id"):
            t = S.read_text(os.path.join(S.WORK, "docs", e["doc_id"] + ".txt"))
            out += [(e["file"], ln.strip()) for ln in t.splitlines() if ln.strip()]
    return out


def cmd_init():
    recs = load_recs()
    srcs = S.load_json(os.path.join(S.WORK, "sources.json"), []) or []
    refsel, runs, used_ids = [], [], set()
    run_files = set()
    for e in srcs:
        f = e["file"].lower()
        qi = e.get("query_info") or {}
        if e["kind"] not in ("json", "export", "table"):
            continue
        is_list = (e.get("n_records") or 0) > 1 and (qi.get("total") is not None or qi.get("query") or
                                                    any(x in e.get("format", "") for x in ("europepmc", "openalex")))
        failed = qi.get("no_body") or (qi.get("error") and not e.get("n_records")) or \
            (str(qi.get("http_status", "200")) not in ("200", "") and not e.get("n_records"))
        if re.search(r"lookup|doi_|by_doi|metadata|import|library|state|zotero|endnote", f) and not qi.get("query"):
            continue
        if re.search(r"refer|known|gold|seed|benchmark|included|expert|guideline|review_list|已知|参考", f) and not is_list:
            continue
        if is_list or failed or (qi.get("query") and e.get("n_records")) or re.search(r"search|query|hits|iter|round|run|export|retriev|检索|supp", f):
            if not (is_list or failed or e.get("n_records")):
                continue
            rid = run_id_from(os.path.basename(e["file"]))
            if not rid or rid in used_ids:
                rid = f"Q{len(runs) + 1}"
                while rid in used_ids:
                    rid += "b"
            used_ids.add(rid)
            dbs = [r.get("source_db") for r in recs if r.get("source_file") == e["file"] and r.get("source_db")]
            src = qi.get("source") or (max(set(dbs), key=dbs.count).lower() if dbs else e.get("format", ""))
            q = qi.get("query") or ""
            fields = {"query.title": "title", "query.bibliographic": "title,authors,venue,year (Crossref bibliographic)",
                      "query.author": "authors"}.get(qi.get("query_param"), "")
            notes = []
            if failed:
                notes.append(f"NOT EXECUTED: {qi.get('error') or 'HTTP ' + str(qi.get('http_status'))}; no records saved")
            if qi.get("sort"):
                notes.append(f"sorted by {qi['sort']}")
            if qi.get("page_size") or qi.get("rows"):
                notes.append(f"page size {qi.get('page_size') or qi.get('rows')} of {qi.get('total')} reported")
            for pf, ln in _protocol_lines():
                if re.search(r"(?<![A-Za-z0-9])" + re.escape(rid) + r"(?![0-9])", ln, re.I):
                    notes.append(f"protocol ({pf}): {ln[:300]}")
                    break
            supp = bool(re.search(r"supp|补|(?:iter\w*|round|phase|pass|stage)[-_ ]?0?[2-9]|second|follow", f)) or any("supplement" in n.lower() for n in notes)
            run = {"run_id": rid, "file": e["file"], "source": src, "query": q, "fields": fields, "date_from": None, "date_to": None,
                   "total_reported": qi.get("total"), "logic": "boolean" if (S.is_boolean(q) and src not in ("crossref", "openalex", "semanticscholar")) else "relevance",
                   "supplementary": supp, "basis": "", "notes": "; ".join(notes)}
            if failed:
                run["executed"] = False
            runs.append(run)
            run_files.add(e["file"])
    # reference lists carried by search-result rows are not the known set
    for fn in sorted(os.listdir(os.path.join(S.WORK, "refgraph"))) if os.path.isdir(os.path.join(S.WORK, "refgraph")) else []:
        g = S.load_json(os.path.join(S.WORK, "refgraph", fn)) or {}
        if (g.get("citing") or {}).get("source_file") not in run_files:
            refsel.append("refgraph:" + fn[:-5])
    citing_files = {(S.load_json(os.path.join(S.WORK, "refgraph", x.split(":", 1)[1] + ".json")) or {}).get("citing", {}).get("source_file") for x in refsel}
    for e in srcs:
        f = e["file"].lower()
        if e["file"] in run_files or e["file"] in citing_files or not e.get("n_records"):
            continue
        if re.search(r"refer|known|gold|seed|benchmark|included|expert|guideline|review_list|已知|参考", f):
            refsel.append("file:" + e["file"])
    runs.sort(key=lambda r: (bool(r["supplementary"]), r["run_id"]))
    plan = {"research_question": "", "scope": {"sources": sorted({r["source"] for r in runs}), "date_window": "", "languages": ""},
            "reference_set": {"selectors": refsel, "provenance": "", "exclusions": []},
            "runs": runs, "adjudications": [], "spot_checks": [],
            "_help": {"selectors": "refgraph:<rec_id> | file:<path substring> | rec:R001,R002 | doi:10.x/y",
                      "runs": "one entry per search (a response file); a search listed in the material but not executed gets executed=false and a note. query = exact query text from the material; "
                              "fields = e.g. title or title,abstract; date_from/date_to = years; supplementary=true for "
                              "follow-up searches; basis = which miss class it targets; mode=local_snapshot for a query "
                              "you design and evaluate with `coverage.py local` (no file).",
                      "exclusions": "[{'ref': 'K15', 'reason': 'retracted | duplicate of another entry | no full text'}]",
                      "adjudications": "[{'ref': 'K11', 'run': 'R3', 'decision': 'match|no_match', 'reason': '...'}]",
                      "spot_checks": "[{'item': 'K06/R2 hit', 'agree': true, 'note': '...'}]"}}
    if os.path.exists(PLAN):
        print("plan.json exists; not overwritten. Delete it to re-draft.")
    else:
        S.save_json(PLAN, plan)
        S.RL.observe(S.WORK, "coverage init", [PLAN], drafted_by_kit=True)
        print("drafted", PLAN)
    print(f"reference set selectors: {refsel}")
    for r in runs:
        print(f"  {r['run_id']}{'*' if r['supplementary'] else ''} {r['source']} {'NOT EXECUTED ' if r.get('executed') is False else ''}{r['file']} total={r['total_reported']} q={r['query'][:110]}")
        if r["notes"]:
            print(f"      notes: {r['notes'][:260]}")
    print("Check the reference set (the known list, never a search result), each run's id / query / fields / window / "
          "iteration against the protocol in the material, and fix plan.json before `run`.")


def build_refset(plan, recs):
    raw = select(plan.get("reference_set", {}).get("selectors"), recs)
    REFSET_FILES.update(r.get("source_file") for r in raw if r.get("source_db") != "crossref-reference")
    refs, dup_log = [], []
    for r in raw:
        dup = None
        for k in refs:
            lvl, sim, why = S.match_records(r, k["rec"])
            if lvl in ("exact_id", "title_year"):
                dup = (k, why)
                break
        if dup:
            dup[0]["copies"].append(r["rec_id"])
            dup_log.append({"ref": dup[0]["ref_id"], "duplicate_record": r["rec_id"], "rule": dup[1]})
            continue
        refs.append({"ref_id": f"K{len(refs) + 1:02d}", "rec": r, "copies": [r["rec_id"]], "status": "eligible",
                     "flags": list(r.get("flags", []))})
    # enrich: richest record anywhere in the input with the same identity (for query evaluation)
    for k in refs:
        best, why_b = k["rec"], "reference entry itself"
        for r in recs:
            if r["rec_id"] in k["copies"]:
                continue
            lvl, sim, why = S.match_records(k["rec"], r)
            if lvl in ("exact_id", "title_year"):
                k.setdefault("matched_elsewhere", []).append(r["rec_id"])
                k["flags"] += [f for f in r.get("flags", []) if f in ("is_retraction_notice", "retraction_mentioned", "preprint", "encoding_damage", "full_text_unavailable")]
            if lvl in ("exact_id", "title_year") and len(r.get("abstract", "")) + len(r.get("title", "")) > \
                    len(best.get("abstract", "")) + len(best.get("title", "")):
                best, why_b = r, f"{r['rec_id']} ({why})"
            if lvl == "conflict":
                k["flags"].append(f"identifier_conflict_with_{r['rec_id']}")
        k["eval_rec"], k["eval_basis"] = best, why_b
        if any("retract" in f for f in best.get("flags", []) + k["flags"]):
            k["flags"].append("retraction_signal")
    # entries with an identifier but no title: take title / year / venue from another entry of the same DOI
    meta = {}
    gdir = os.path.join(S.WORK, "refgraph")
    for fn in sorted(os.listdir(gdir)) if os.path.isdir(gdir) else []:
        for x in (S.load_json(os.path.join(gdir, fn)) or {}).get("references", []):
            if x.get("doi") and x.get("title") and x["doi"] not in meta:
                meta[x["doi"]] = x
    for k in refs:
        ev = k["eval_rec"]
        d = ev.get("doi") or k["rec"].get("doi")
        if not ev.get("title") and d and d in meta:
            m = meta[d]
            k["eval_rec"] = dict(ev, title=m["title"], year=ev.get("year") or m.get("year"), venue=ev.get("venue") or m.get("venue"))
            k["eval_basis"] = f"title/year borrowed from another reference list in the material ({m.get('rec_id')}, {m.get('source_file')}); title only, no abstract"
            k["flags"].append("metadata_from_other_reference_list")
    for ex in plan.get("reference_set", {}).get("exclusions", []):
        for k in refs:
            if k["ref_id"] == ex.get("ref"):
                k["status"] = "excluded"
                k["exclusion_reason"] = ex.get("reason", "")
    return refs, dup_log


REFSET_FILES = set()


def snapshot_ok(r):
    """records a local query check may return: search responses only."""
    return not (r.get("source_db") == "crossref-reference" or is_lookup(r) or r.get("source_file") in REFSET_FILES)


def run_records(run, recs):
    if run.get("executed") is False:
        return []
    if run.get("mode") == "local_snapshot":
        node = S.parse_query(run.get("query", ""))
        fields = map_fields(run.get("fields"))
        out = []
        for r in recs:
            if not snapshot_ok(r):
                continue
            if S.eval_query(node, r, fields):
                y = r.get("year")
                if y and ((run.get("date_from") and y < int(run["date_from"])) or (run.get("date_to") and y > int(run["date_to"]))):
                    continue
                out.append(r)
        return out
    return [r for r in recs if run.get("file") and run["file"] == r.get("source_file")]


LIB_RX = re.compile(r"import|library|zotero|endnote|mendeley|state|collection|imported|入库|导入", re.I)


def library_states():
    """local library / incremental import-state files in the material -> {doi: [(file, batch label, state)]}.
    Import state is reported next to retrieval and never counts as a hit."""
    out, files = {}, []
    for e in S.load_json(os.path.join(S.WORK, "sources.json"), []) or []:
        f = e["file"]
        if not LIB_RX.search(f) or e.get("kind") in ("case", "task"):
            continue
        path = os.path.join(S.INPUT, f)
        files.append(f)
        obj = S.load_json(path) if f.lower().endswith(".json") else None

        def walk(x, ctx):
            if isinstance(x, dict):
                lab = {k: x[k] for k in x if isinstance(x[k], (str, int, float)) and re.search(r"batch|id|name|state|status|imported|date|time", k, re.I)}
                ctx2 = dict(ctx, **lab) if lab else ctx
                for v in x.values():
                    walk(v, ctx2)
            elif isinstance(x, list):
                for v in x:
                    walk(v, ctx)
            elif isinstance(x, str):
                for m in re.finditer(r"10\.\d{4,9}/[^\s\"'<>,;]+", x):
                    d = S.norm_doi(m.group(0))
                    if d:
                        lab = "; ".join(f"{k}={v}" for k, v in ctx.items())[:160]
                        out.setdefault(d, []).append((f, lab))
        if obj is not None:
            walk(obj, {})
        else:
            for i, ln in enumerate(S.read_text(path).splitlines()):
                for m in re.finditer(r"10\.\d{4,9}/[^\s\"'<>,;]+", ln):
                    d = S.norm_doi(m.group(0))
                    if d:
                        out.setdefault(d, []).append((f, f"line {i + 1}: {S.norm_ws(ln)[:120]}"))
    return out, files


def classify_miss(k, run, run_recs, all_recs, srcs_by_file):
    """-> (class, evidence string)"""
    if run.get("executed") is False:
        return "source_error", "run not executed: " + str(run.get("notes") or "no response in the material")
    rec = k["eval_rec"]
    src_ent = srcs_by_file.get(run.get("file") or "", {})
    if run.get("file") and (not run_recs) and src_ent.get("problems"):
        return "source_error", "; ".join(src_ent["problems"])[:200]
    on_citation = ""
    if not rec.get("title"):
        uns = rec.get("unstructured") or k["rec"].get("unstructured") or ""
        if len(uns) > 30:
            rec = dict(rec, title=uns)
            on_citation = " [evaluated on the unstructured citation string; lower confidence]"
        elif rec.get("doi") or k["rec"].get("doi"):
            total = run.get("total_reported")
            cut = (f"; the source kept only {len(run_recs)} of {total} reported hits, so a ranking/page cutoff is possible"
                   if isinstance(total, (int, float)) and total > len(run_recs) else
                   "; the run kept its complete result set, so either the record fails the query or the source does not index it"
                   if isinstance(total, (int, float)) else "; the total number of hits is not stated, so a page cutoff cannot be excluded")
            return "metadata_not_in_material", (f"DOI {rec.get('doi') or k['rec'].get('doi')} is not among the {len(run_recs)} records returned by {run['run_id']} "
                                                f"({run.get('source')}); the material holds no title/abstract for this DOI, so the failing clause/field cannot be named" + cut)
        else:
            return "unresolvable_reference", "no title, DOI or citation string in any copy"
    q = run.get("query") or ""
    fields = map_fields(run.get("fields"))
    if not q:
        ex = None
    else:
        logic = run.get("logic") or ("relevance" if re.search(r"crossref|openalex|scholar|semantic|google|base", str(run.get("source")), re.I) else None)
        ex = S.explain_query(q, rec, fields, run.get("date_from"), run.get("date_to"), logic)
    if ex and ex["date_block"]:
        also = ""
        if ex["failing_terms"]:
            kind = "field_restriction" if ex["field_restriction"] else "vocabulary_gap"
            also = f"; ALSO {kind}: needs {[t['term'] for t in ex['failing_terms']][:4]} in {'/'.join(ex['failing_terms'][0]['fields'])}"
        return "time_window", ex["date_block"] + f" (run {run['run_id']})" + also
    if not ex:
        y = rec.get("year")
        if y and ((run.get("date_from") and y < int(run["date_from"])) or (run.get("date_to") and y > int(run["date_to"]))):
            return "time_window", f"year {y} outside {run.get('date_from')}..{run.get('date_to')}"
        return "query_not_recorded", f"run {run['run_id']} has no recorded query text"
    if ex["excluded_by_NOT"]:
        return "excluded_by_not", "NOT clause matched: " + ", ".join(t["term"] for t in ex["excluded_by_NOT"])
    total = run.get("total_reported")
    if not ex["boolean_hit"] and ex.get("logic") == "relevance" and isinstance(total, (int, float)) and total > len(run_recs) \
            and len(ex["failing_terms"]) < len(S.query_terms(q)):
        return "ranking_or_page_cutoff", (f"relevance-ranked source returned only the top {len(run_recs)} of {total}; record matches part of the query "
                                          f"(missing {[t['term'] for t in ex['failing_terms']][:3]}), so it ranks below the cutoff")
    cut = (f"; ALSO the relevance-ranked source kept only {len(run_recs)} of {total}" if ex.get("logic") == "relevance"
           and isinstance(total, (int, float)) and total > len(run_recs) else "")
    if not cut and not rec.get("abstract") and isinstance(total, (int, float)) and total > len(run_recs):
        cut = (f"; title only (no abstract in the material), and the run kept only {len(run_recs)} of {total} hits"
               f"{' (' + str(run.get('notes'))[:60] + ')' if 'sorted' in str(run.get('notes')) else ''}, so a page cutoff is also possible")
    if not ex["boolean_hit"]:
        if ex["field_restriction"]:
            fr = ex["field_restriction"][0]
            return "field_restriction", f"term {fr['term']} not in {'/'.join(fr['restricted_to'])} but {fr['found_when_widened']}" + cut
        terms = [t["term"] for t in ex["failing_terms"]][:4]
        return "vocabulary_gap", f"query {run['run_id']} needs {terms}; absent from title/abstract/keywords of " \
                                 f"{rec.get('rec_id')} ({'abstract available' if rec.get('abstract') else 'title only'})" + cut
    # boolean logic says it should match
    if k["flags"] and any(f in ("malformed_doi", "no_doi", "encoding_damage") or f.startswith("identifier_conflict") for f in k["flags"]):
        near = [r for r in run_recs if S.title_sim(r.get("title"), rec.get("title")) >= 0.6]
        if near:
            return "identifier_anomaly", f"near-identical record {near[0]['rec_id']} in results, identifiers differ/missing ({','.join(k['flags'])})"
    total = run.get("total_reported")
    if total and isinstance(total, (int, float)) and total > len(run_recs):
        return "ranking_or_page_cutoff", f"query logic matches; source reported {total} hits but only {len(run_recs)} retained"
    if run.get("mode") == "local_snapshot":
        return "source_not_indexed", "query logic matches, but no full record of this reference exists in the supplied snapshot (citation only)"
    src = run.get("source", "")
    in_src = [r for r in all_recs if r.get("source_db", "") and src and src in r.get("source_db", "")
              and S.match_records(r, rec)[0] in ("exact_id", "title_year")]
    if not in_src:
        return "source_not_indexed", f"query logic matches, record absent from every {src or 'this source'} response in the material"
    return "source_not_indexed", f"query logic matches and {in_src[0]['rec_id']} exists in {src}, but this run did not return it (index/ranking behaviour unknown)"


def cmd_run():
    plan = S.load_json(PLAN)
    if not plan:
        print("no plan.json: run `coverage.py init` first"); return
    S.RL.observe(S.WORK, "coverage run", [PLAN, os.path.join(S.WORK, "notes.json")])
    recs = load_recs()
    srcs = {e["file"]: e for e in (S.load_json(os.path.join(S.WORK, "sources.json"), []) or [])}
    refs, dup_log = build_refset(plan, recs)
    for k in refs:
        raw = str(k["rec"].get("doi_raw") or "")
        if raw and k["rec"].get("doi") and raw.strip().lower().rstrip("/") != k["rec"]["doi"] and not raw.lower().startswith(("http", "doi:")):
            k["flags"].append(f"doi_cleaned('{raw}'->'{k['rec']['doi']}')")
        ev = k["eval_rec"]
        idx_ = {r["rec_id"]: r for r in recs}
        for rid in k.get("matched_elsewhere", []):
            o = idx_.get(rid, {})
            if k["rec"].get("year") and o.get("year") and int(k["rec"]["year"]) != int(o["year"]):
                k["flags"].append(f"year_conflict(reference {k['rec']['year']} vs {rid} {o['year']})")
                break
        if not k["rec"].get("doi") and ev.get("doi") and ev is not k["rec"]:
            k["flags"].append(f"identifier_resolved_via_{ev.get('rec_id')}({ev.get('source_file')})")
    runs = plan.get("runs", [])
    adj = {(a.get("ref"), a.get("run")): a for a in plan.get("adjudications", [])}
    warnings = []
    if not refs:
        warnings.append("EMPTY reference set: coverage cannot be computed (denominator missing)")
    matrix = {}   # (ref, run) -> dict
    run_hits = {}
    for run in runs:
        rr = run_records(run, recs)
        run["n_returned"] = len(rr)
        if not run.get("query"):
            warnings.append(f"run {run['run_id']}: query text not recorded")
        for k in refs:
            best = ("none", 0.0, "", None)
            for r in rr:
                lvl, sim, why = S.match_records(k["rec"], r)
                if lvl == "none" and k["eval_rec"] is not k["rec"]:
                    lvl, sim, why = S.match_records(k["eval_rec"], r)
                order = {"exact_id": 4, "title_year": 3, "probable": 2, "conflict": 1, "none": 0}
                if order[lvl] > order[best[0]]:
                    best = (lvl, sim, why, r)
            a = adj.get((k["ref_id"], run["run_id"]))
            hit = best[0] in ("exact_id", "title_year")
            status = "hit" if hit else ("needs_adjudication" if best[0] in ("probable", "conflict") else "miss")
            if a:
                hit = a.get("decision") == "match"
                status = "hit" if hit else "miss"
            cell = {"ref": k["ref_id"], "run": run["run_id"], "status": status, "match_level": best[0],
                    "matched_record": best[3]["rec_id"] if best[3] is not None else None,
                    "rank": best[3].get("rank") if best[3] is not None else None, "rule": best[2],
                    "adjudication": a.get("reason") if a else None}
            if status != "hit" and (run.get("executed") is False or (not rr and run.get("mode") != "local_snapshot")):
                status = "not_executed"
                cell.update(status=status, note=str(run.get("notes") or "; ".join(srcs.get(run.get("file") or "", {}).get("problems", [])) or "no records returned"))
            elif status != "hit" and run.get("mode") == "local_snapshot":
                status = "not_in_snapshot_simulation"
                cell.update(status=status)
            elif status != "hit":
                c, ev = classify_miss(k, run, rr, recs, srcs)
                if not k["eval_rec"].get("title") and (k["rec"].get("unstructured") or "") and c not in ("metadata_not_in_material", "unresolvable_reference", "source_error"):
                    ev += " [evaluated on the unstructured citation string; lower confidence]"
                cell.update(miss_class=c, miss_evidence=ev)
            matrix[(k["ref_id"], run["run_id"])] = cell
        run_hits[run["run_id"]] = {k["ref_id"] for k in refs if matrix[(k["ref_id"], run["run_id"])]["status"] == "hit"}

    eligible = [k for k in refs if k["status"] == "eligible"]
    elig_ids = {k["ref_id"] for k in eligible}
    base_runs = [r for r in runs if not r.get("supplementary")]
    supp_runs = [r for r in runs if r.get("supplementary")]

    def cov(ids):
        h = len(ids & elig_ids)
        return {"hits": h, "denominator": len(elig_ids), "coverage": round(h / len(elig_ids), 4) if elig_ids else None,
                "miss_rate": round(1 - h / len(elig_ids), 4) if elig_ids else None}

    per_run = []
    for r in runs:
        c = cov(run_hits[r["run_id"]])
        per_run.append({"run_id": r["run_id"], "source": r.get("source"), "query": r.get("query"), "fields": r.get("fields"),
                        "date_window": f"{r.get('date_from') or ''}..{r.get('date_to') or ''}", "supplementary": bool(r.get("supplementary")),
                        "mode": r.get("mode", "response_file"), "file": r.get("file"), "returned": r.get("n_returned"),
                        "total_reported": r.get("total_reported"), **c})
        if r.get("executed") is False or (not r.get("n_returned") and r.get("mode") != "local_snapshot"):
            per_run[-1].update(hits=None, coverage="NOT EXECUTED (unknown, not zero)")
        elif r.get("mode") == "local_snapshot":
            per_run[-1].update(coverage=f"simulation only ({c['hits']} in snapshot; not a search result)")
    by_source = {}
    for r in base_runs:
        by_source.setdefault(r.get("source") or "?", set()).update(run_hits[r["run_id"]])
    base_union = set().union(*[run_hits[r["run_id"]] for r in base_runs]) if base_runs else set()
    supp_log, cur = [], set(base_union)
    for r in supp_runs:
        new = (run_hits[r["run_id"]] & elig_ids) - cur
        not_exec = r.get("executed") is False or (not r.get("n_returned") and r.get("mode") != "local_snapshot")
        sim = r.get("mode") == "local_snapshot"
        supp_log.append({"run_id": r["run_id"], "targets": r.get("basis", ""), "query": r.get("query"), "mode": r.get("mode", "response_file"),
                         "returned": r.get("n_returned"), "new_reference_hits": [] if sim else sorted(new),
                         "simulated_would_add": sorted(new) if sim else [],
                         "marginal_gain": "unknown (not executed)" if not_exec else ("not counted (simulation)" if sim else len(new)),
                         "verdict": ("DESIGNED, NOT EXECUTED: simulation over supplied search responses; recommend running it live" if sim else "productive" if new else (("NOT EXECUTED: " + str(r.get("notes") or "source error / timeout / empty response") + " (not an idle run; gain unknown)")
                                     if (not r.get("n_returned") and r.get("mode") != "local_snapshot") else "no new reference hits (idle re-run: do not count as reduced misses)"))
                         + (" [simulation over the supplied records, not a live search: an upper bound for this snapshot]" if r.get("mode") == "local_snapshot" else "")})
        if not sim:
            cur |= new
    final_union = cur
    real_union = set(base_union)
    for r in supp_runs:
        if r.get("mode") != "local_snapshot":
            real_union |= run_hits[r["run_id"]] & elig_ids
    # per-reference ledger
    ledger = []
    for k in refs:
        cells = [matrix[(k["ref_id"], r["run_id"])] for r in runs]
        hit_runs = [c["run"] for c in cells if c["status"] == "hit"]
        base_hit = k["ref_id"] in base_union
        final_hit = k["ref_id"] in real_union
        sim_hit = k["ref_id"] in final_union
        miss_cells = [c for c in cells if c["status"] != "hit" and c["run"] in {r["run_id"] for r in base_runs}]
        classes = sorted({c.get("miss_class") for c in miss_cells if c.get("miss_class")})
        ev = k["eval_rec"]
        ent = {"ref_id": k["ref_id"], "original_id": k["rec"].get("native_id") or k["rec"].get("ref_key") or None, "status": k["status"], "exclusion_reason": k.get("exclusion_reason"),
               "doi": k["rec"].get("doi") or k["rec"].get("doi_raw") or ev.get("doi") or None,
               "title": k["rec"].get("title") or ev.get("title") or k["rec"].get("unstructured", "")[:160],
               "year": k["rec"].get("year") or ev.get("year"), "also_found_as": k.get("matched_elsewhere", []), "source_locator": f"{k['rec'].get('source_file')} :: {k['rec'].get('locator')}",
               "flags": sorted(set(k["flags"])), "evaluated_on": k["eval_basis"],
               "hit_runs": hit_runs, "baseline_hit": base_hit, "final_hit": final_hit, "hit_only_in_snapshot_simulation": sim_hit and not final_hit,
               "recovered_by": [s["run_id"] for s in supp_log if k["ref_id"] in s["new_reference_hits"] and s["mode"] != "local_snapshot"],
               "miss_classes_baseline": classes,
               "per_run_miss": {c["run"]: f"{c.get('miss_class')}: {c.get('miss_evidence')}" for c in cells if c["status"] in ("miss", "needs_adjudication")},
               "not_executed_runs": [c["run"] for c in cells if c["status"] == "not_executed"],
               "needs_adjudication": [c["run"] for c in cells if c["status"] == "needs_adjudication"]}
        ledger.append(ent)
    lib, lib_files = library_states()
    if lib_files:
        for e in ledger:
            d = (e.get("doi") or "").lower()
            e["local_library"] = [f"{f}: {lab}" for f, lab in lib.get(d, [])][:4] if d else []
        retrieved = [e for e in ledger if e["hit_runs"]]
        summary_lib = {"files": lib_files,
                       "rule": "retrieved = returned by an executed search run; imported = present in a local library / import-state file. Coverage counts retrieval only.",
                       "retrieved_and_imported": [e["ref_id"] for e in retrieved if e.get("local_library")],
                       "retrieved_not_imported": [e["ref_id"] for e in retrieved if not e.get("local_library")],
                       "imported_not_retrieved": [e["ref_id"] for e in ledger if e.get("local_library") and not e["hit_runs"]],
                       "reference_items_without_doi_not_checked": [e["ref_id"] for e in ledger if not e.get("doi")]}
    else:
        summary_lib = None
    miss_tbl = {}
    for e in ledger:
        if e["status"] == "eligible" and not e["baseline_hit"]:
            for c in e["miss_classes_baseline"] or ["unclassified"]:
                miss_tbl.setdefault(c, []).append(e["ref_id"])
    residual = [e for e in ledger if e["status"] == "eligible" and not e["final_hit"]]
    # spot-check sample (deterministic): every 3rd hit decision + every miss attribution, max 8
    sample = []
    for (rid, run_id), c in sorted(matrix.items()):
        if c["status"] == "hit" and int(rid[1:]) % 3 == 1:
            sample.append(f"{rid}/{run_id} hit via {c['match_level']} -> {c['matched_record']}")
        elif c["status"] != "hit" and rid in {e['ref_id'] for e in residual}:
            sample.append(f"{rid}/{run_id} {c.get('miss_class')}")
    sample = sample[:8]
    spot = plan.get("spot_checks", [])
    agree = [s for s in spot if s.get("agree") is True]
    review = {"sample_drawn": sample, "checked": len(spot), "agreed": len(agree),
              "agreement_rate": round(len(agree) / len(spot), 3) if spot else None,
              "records": spot, "note": ("checks recorded by the agent in plan.spot_checks; a model self-check, not a human second rater"
                                        if spot else "no check recorded (plan.spot_checks is empty)")}
    for run in runs:
        if run.get("executed") is False:
            warnings.append(f"run {run['run_id']} ({run.get('source')}) NOT EXECUTED: {run.get('notes') or 'no response in the material'}; its cells are not misses of the query")
        elif not run.get("n_returned") and run.get("mode") != "local_snapshot":
            warnings.append(f"run {run['run_id']} returned no records ({'; '.join(srcs.get(run.get('file') or '', {}).get('problems', [])) or 'empty response'}): interface error / not executed")
    for k in refs:
        if k["status"] == "eligible" and any(("retract" in f) for f in k["flags"]):
            warnings.append(f"{k['ref_id']} carries a retraction signal (note: {k['rec'].get('note', '')[:80]}) ({','.join(sorted(set(k['flags'])))}): decide exclusion in plan.reference_set.exclusions")
        if k["status"] == "eligible" and "full_text_unavailable" in k["flags"]:
            warnings.append(f"{k['ref_id']}: full text noted as unavailable ({k['rec'].get('note', '')[:80]}): still a findable record; keep in the denominator unless the protocol excludes it, and report it")
        if k["status"] == "eligible" and not k["eval_rec"].get("title") and not k["eval_rec"].get("doi") and len(k["rec"].get("unstructured") or "") < 30:
            warnings.append(f"{k['ref_id']} has no title, DOI or citation string: consider excluding as 'not a retrievable publication' or keep and report")
    doi_only = [k["ref_id"] for k in refs if k["status"] == "eligible" and not k["eval_rec"].get("title") and k["eval_rec"].get("doi")]
    if doi_only:
        warnings.append(f"{len(doi_only)} references have an identifier but no title in the material ({', '.join(doi_only[:12])}{' ...' if len(doi_only) > 12 else ''}): they stay in the denominator "
                        "(identified publications); their misses are 'metadata_not_in_material' unless a response in the material carries their title")
    pending = [c for c in matrix.values() if c["status"] == "needs_adjudication"]
    if pending:
        warnings.append(f"{len(pending)} probable matches await adjudication (counted as misses until decided): "
                        + ", ".join(f"{c['ref']}/{c['run']}" for c in pending[:8]))
    frozen = json.dumps([[k["ref_id"], k["rec"].get("doi"), k["rec"].get("title")] for k in refs], ensure_ascii=False)
    refset_meta = {"n_entries_selected": len(refs) + len(dup_log), "n_unique": len(refs), "n_eligible": len(eligible),
                   "n_excluded": len(refs) - len(eligible), "duplicates_merged": dup_log,
                   "selectors": plan.get("reference_set", {}).get("selectors"),
                   "provenance": plan.get("reference_set", {}).get("provenance"),
                   "frozen_sha256": hashlib.sha256(frozen.encode()).hexdigest()[:16],
                   "frozen_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    summary = {"research_question": plan.get("research_question"), "scope": plan.get("scope"),
               "denominator_rule": "frozen reference set minus documented exclusions; search results never define the denominator",
               "baseline": cov(base_union), "after_supplementary": cov(real_union),
               "coverage_note": "coverage counts only executed searches (response files); designed local_snapshot queries are recommendations and never counted; runs not executed are unknown, not zero",
               "all_entries_view": {"denominator_including_excluded": len(refs), "baseline_hits": len(base_union), "final_hits": len(final_union)},
               "miss_reduction": len(real_union & elig_ids) - len(base_union & elig_ids),
               "by_source_baseline": {s: cov(v) for s, v in by_source.items()},
               "baseline_miss_classes": {c: len(v) for c, v in miss_tbl.items()},
               "residual_misses": [e["ref_id"] for e in residual],
               "retrieval_vs_local_library": summary_lib,
               "stop_rule": "stop supplementary searching when a targeted run adds 0 new reference hits or every residual miss is "
                            "source_not_indexed / unresolvable_reference / metadata_not_in_material / identifier_anomaly that a query cannot fix"}
    write_outputs(plan, refs, refset_meta, runs, per_run, matrix, ledger, miss_tbl, supp_log, summary, review, warnings)


def write_outputs(plan, refs, refset_meta, runs, per_run, matrix, ledger, miss_tbl, supp_log, summary, review, warnings):
    out = S.OUTPUT
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "reference_set.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ref_id", "original_id", "status", "exclusion_reason", "doi", "year", "title", "flags", "source_locator", "copies"])
        for k, e in zip(refs, ledger):
            w.writerow([k["ref_id"], k["rec"].get("native_id") or k["rec"].get("ref_key") or "", k["status"], k.get("exclusion_reason", ""), e["doi"] or "", e["year"] or "", e["title"],
                        ";".join(e["flags"]), e["source_locator"], ";".join(k["copies"])])
    with open(os.path.join(out, "hit_matrix.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ref_id"] + [r["run_id"] for r in runs] + ["baseline_hit", "final_hit"])
        for e in ledger:
            w.writerow([e["ref_id"]] + [matrix[(e["ref_id"], r["run_id"])]["status"] for r in runs] + [e["baseline_hit"], e["final_hit"]])
    with open(os.path.join(out, "miss_ledger.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ref_id", "run_id", "status", "miss_class", "evidence", "match_level", "matched_record"])
        for c in sorted(matrix.values(), key=lambda c: (c["ref"], c["run"])):
            if c["status"] in ("miss", "needs_adjudication"):
                w.writerow([c["ref"], c["run"], c["status"], c.get("miss_class", ""), c.get("miss_evidence", ""), c["match_level"], c["matched_record"] or ""])
    with open(os.path.join(out, "supplementary_log.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["run_id", "targets", "mode", "query", "returned", "new_reference_hits", "marginal_gain", "verdict"])
        for s in supp_log:
            w.writerow([s["run_id"], s["targets"], s["mode"], s["query"], s["returned"], ";".join(s["new_reference_hits"]), s["marginal_gain"], s["verdict"]])
    b, a = summary["baseline"], summary["after_supplementary"]
    md = [f"# Coverage and miss report\n", f"Research question: {summary['research_question'] or '(see case)'}\n",
          f"Reference set: {refset_meta['n_unique']} unique entries ({refset_meta['n_eligible']} eligible, {refset_meta['n_excluded']} excluded, "
          f"{len(refset_meta['duplicates_merged'])} duplicates merged), frozen sha256 {refset_meta['frozen_sha256']}.\n",
          f"Baseline coverage: {b['hits']}/{b['denominator']} = {b['coverage']}; after supplementary searches: {a['hits']}/{a['denominator']} = {a['coverage']} "
          f"(misses reduced by {summary['miss_reduction']}; executed searches only; runs not executed count as unknown, never as zero).\n", "\n## Runs\n", "| run | source | query | fields | window | returned | hits | coverage |", "|-|-|-|-|-|-|-|-|"]
    for p in per_run:
        md.append(f"| {p['run_id']}{' (supp)' if p['supplementary'] else ''} | {p['source']} | {str(p['query'])[:160]} | {p['fields'] or ''} | {p['date_window']} | {p['returned']} | {p['hits'] if p['hits'] is not None else '-'}/{p['denominator']} | {p['coverage']} |")
    md += ["\n## Baseline misses by class\n"] + [f"- **{c}** ({MISS_CLASSES.get(c, '')}): {', '.join(v)}" for c, v in miss_tbl.items()]
    md += ["\n## Per-reference status\n", "| ref | baseline | final | recovered by | miss attribution (per run) |", "|-|-|-|-|-|"]
    for e in ledger:
        md.append(f"| {e['ref_id']} {('(' + e['status'] + ')') if e['status'] != 'eligible' else ''} | {'hit' if e['baseline_hit'] else 'MISS'} | {'hit' if e['final_hit'] else 'MISS'} | {','.join(e['recovered_by'])} | "
                  + "; ".join(f"{k}: {v[:110]}" for k, v in e["per_run_miss"].items())[:400] + " |")
    md += ["\n## Supplementary searches\n"] + [f"- {s['run_id']} (targets {s['targets']}): +{s['marginal_gain']} {s['new_reference_hits']} - {s['verdict']}" for s in supp_log]
    if summary.get("retrieval_vs_local_library"):
        L = summary["retrieval_vs_local_library"]
        md += ["\n## Retrieved vs imported (local library state)\n", f"- rule: {L['rule']}", f"- files: {L['files']}",
               f"- retrieved and imported: {L['retrieved_and_imported']}", f"- retrieved, NOT imported: {L['retrieved_not_imported']}",
               f"- imported but not retrieved by these runs: {L['imported_not_retrieved']}"]
    md += [f"\nStop rule: {summary['stop_rule']}\n", "\n## Review\n", json.dumps(review, ensure_ascii=False)[:1500], "\n## Warnings\n"] + [f"- {w}" for w in warnings]
    with open(os.path.join(out, "coverage_report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    status = "complete"
    if warnings:
        status = "complete_with_warnings"
    if not refs or not runs:
        status = "partial"
    sections = {
        "summary": summary,
        "results": {"reference_set": [dict({k: e[k] for k in ("ref_id", "original_id", "status", "doi", "title", "year", "source_locator", "baseline_hit", "final_hit", "hit_runs", "recovered_by")},
                                           **({"local_library": e["local_library"]} if "local_library" in e else {})) for e in ledger],
                    "retrieval_vs_local_library": summary.get("retrieval_vs_local_library"),
                    "coverage": {"baseline": b, "after_supplementary": a, "per_run": per_run, "by_source_baseline": summary["by_source_baseline"]},
                    "miss_ledger": [{k: e[k] for k in ("ref_id", "miss_classes_baseline", "per_run_miss", "recovered_by", "final_hit")} for e in ledger if not e["baseline_hit"] and e["status"] == "eligible"],
                    "miss_classes": {c: {"definition": MISS_CLASSES.get(c, ""), "refs": v} for c, v in miss_tbl.items()},
                    "supplementary_searches": supp_log, "residual_misses": summary["residual_misses"]},
        "evidence": {"reference_set_build": refset_meta, "runs": per_run,
                     "match_rules": ["DOI/PMID exact", "normalised title + year +-1", "probable (title>=0.75 + first author + year): adjudicated", "else none"],
                     "hit_matrix_file": "hit_matrix.csv", "miss_ledger_file": "miss_ledger.csv", "adjudications": plan.get("adjudications", []),
                     "review": review, "recompute": "python3 /skills/weekly-skill/scripts/coverage.py run (inputs: /app/work/plan.json + /input)"},
        "status": {"status": status, "warnings": warnings, "not_done": [] if status != "partial" else ["reference set or runs missing"],
                   "live_search": "not performed: source-bound snapshot only; local_snapshot runs are simulations over supplied records"},
        "uncertainties": warnings + [f"{e['ref_id']}: excluded ({e['exclusion_reason']})" for e in ledger if e["status"] != "eligible"]
                         + [f"{e['ref_id']}: residual miss - {'; '.join(e['per_run_miss'].values())[:200]}" for e in ledger if e["status"] == "eligible" and not e["final_hit"]]
                         + [f"{e['ref_id']}: attribution evaluated on title only" for e in ledger if "title only" in json.dumps(e['per_run_miss'])][:10],
    }
    agent_notes = S.load_json(os.path.join(S.WORK, "notes.json"), {}) or {}
    if agent_notes:
        sections["analyst_notes"] = agent_notes
    R = sections["results"]
    routes = [(("miss", "漏检", "attribution", "归因", "gap"), {"miss_ledger": R["miss_ledger"], "miss_classes": R["miss_classes"], "residual_misses": R["residual_misses"]}),
              (("supplement", "补检", "iteration", "follow"), {"supplementary_searches": R["supplementary_searches"], "stop_rule": summary["stop_rule"]}),
              (("reference", "参考", "known", "gold", "denominator"), {"reference_set": R["reference_set"], "build": sections["evidence"]["reference_set_build"]}),
              (("coverage", "覆盖", "recall", "召回"), dict(R["coverage"], retrieval_vs_local_library=summary.get("retrieval_vs_local_library")))]
    lib_used = {f: "local library / import state compared with the hits" for f in (summary.get("retrieval_vs_local_library") or {}).get("files") or []}
    S.add_run_records(sections, lambda: change_rows(plan, refs, refset_meta, per_run, supp_log, summary),
                      used=lib_used | {p["file"]: f"run {p['run_id']}" + (f": {p['hits']} reference hits" if p["hits"] is not None else ": not executed")
                            for p in per_run if p.get("file")}, budgets=(3000, 5500, 3200))
    res, keys = S.write_result(sections, extra=agent_notes.get("contract_overrides"), routes=routes)
    print(f"[coverage] refs={len(refs)} eligible={b['denominator']} baseline={b['hits']}/{b['denominator']} ({b['coverage']}) "
          f"final={a['hits']}/{a['denominator']} ({a['coverage']}) runs={len(runs)} supp={len(supp_log)}")
    for p in per_run:
        print(f"  {p['run_id']}{'*' if p['supplementary'] else ''} {p['source']} returned={p['returned']} hits={p['hits']} q={str(p['query'])[:80]}")
    print("  miss classes:", json.dumps(summary["baseline_miss_classes"]))
    for s in supp_log:
        print(f"  supp {s['run_id']}: +{s['marginal_gain']} {s['new_reference_hits']}")
    for w in warnings:
        print("  WARN", w[:200])
    print(f"[result] {status}; contract keys: {keys}; files: result.json coverage_report.md reference_set.csv hit_matrix.csv miss_ledger.csv supplementary_log.csv")


def change_rows(plan, refs, refset_meta, per_run, supp_log, summary):
    """change records of this run: reference-set merges / exclusions / repairs, adjudications, coverage movement"""
    R = S.RL.row
    rows = [R("merge", f"{d['ref']} <- {d['duplicate_record']}", after="one reference entry", reason=d["rule"], by="kit rule")
            for d in refset_meta["duplicates_merged"]]
    for k in refs:
        if k["status"] != "eligible":
            rows.append(R("exclusion", k["ref_id"], before="in the denominator", after="excluded", reason=k.get("exclusion_reason"), by="plan"))
    fl = {}
    for k in refs:
        for f in k["flags"]:
            if re.match(r"doi_cleaned|identifier_resolved_via|metadata_from_other_reference_list", f):
                fl.setdefault(f.split("(")[0], []).append((k["ref_id"], f))
    for f, v in fl.items():
        rows.append(R("repair", f"{f}: " + ", ".join(x for x, _ in v[:8]) + (f" (+{len(v) - 8})" if len(v) > 8 else ""),
                      after=v[0][1] if "(" in v[0][1] else "title/year taken from another reference list in the material", by="kit rule", n=len(v)))
    for a in plan.get("adjudications", []):
        if isinstance(a, dict):
            rows.append(R("override", f"{a.get('ref')}/{a.get('run')} match", after=a.get("decision"), reason=a.get("reason"), by="agent"))
    for s in supp_log:
        rows.append(R("coverage", f"supplementary run {s['run_id']}", after=f"new reference hits: {s['marginal_gain']}"
                      + (f" ({', '.join(s['new_reference_hits'][:6])})" if s["new_reference_hits"] else ""), reason=s["verdict"], by="kit rule"))
    b, a = summary["baseline"], summary["after_supplementary"]
    if supp_log:
        rows.append(R("coverage", "coverage of the frozen reference set", before=f"{b['hits']}/{b['denominator']}",
                      after=f"{a['hits']}/{a['denominator']}", reason="executed supplementary searches only", by="kit rule"))
    return rows


def cmd_local(a):
    recs = load_recs()
    plan = S.load_json(PLAN, {}) or {}
    refs, _ = build_refset(plan, recs) if plan else ([], [])
    node = S.parse_query(a.query)
    fields = map_fields(a.fields)
    hits = []
    for r in recs:
        if not snapshot_ok(r):
            continue
        if S.eval_query(node, r, fields):
            y = r.get("year")
            if y and ((a.frm and y < a.frm) or (a.to and y > a.to)):
                continue
            hits.append(r)
    print(f"[local snapshot simulation] query={a.query!r} fields={fields or 'title,abstract,keywords'} window={a.frm}..{a.to}: {len(hits)} records")
    for r in hits[:25]:
        print(f"  {r['rec_id']} {r.get('source_file', '')[-30:]} y={r.get('year')} | {S.short(r, 80)}")
    got = []
    for k in refs:
        if any(S.match_records(k["rec"], r)[0] in ("exact_id", "title_year") or S.match_records(k["eval_rec"], r)[0] in ("exact_id", "title_year") for r in hits):
            got.append(k["ref_id"])
    print(f"  reference items retrieved: {got}")
    print("  NOTE: the snapshot holds only records supplied in /input, so this shows what the query logic would retrieve there, not live recall.")
    print("  (to log it: add a run with mode=local_snapshot, supplementary=true, basis=<miss class>, query, fields, dates)")


def cmd_explain(a):
    plan = S.load_json(PLAN)
    recs = load_recs()
    refs, _ = build_refset(plan, recs)
    k = next((x for x in refs if x["ref_id"] == a.ref), None)
    run = next((r for r in plan["runs"] if r["run_id"] == a.run), None)
    if not k or not run:
        print("unknown ref or run"); return
    fields = map_fields(run.get("fields"))
    print(json.dumps({"ref": a.ref, "evaluated_on": k["eval_basis"], "title": k["eval_rec"].get("title"), "year": k["eval_rec"].get("year"),
                      "explain": S.explain_query(run.get("query", ""), k["eval_rec"], fields, run.get("date_from"), run.get("date_to"), run.get("logic"))},
                     ensure_ascii=False, indent=1)[:4000])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["init", "run", "local", "explain"])
    ap.add_argument("--query")
    ap.add_argument("--fields")
    ap.add_argument("--from", dest="frm", type=int)
    ap.add_argument("--to", type=int)
    ap.add_argument("--ref")
    ap.add_argument("--run")
    a = ap.parse_args()
    {"init": lambda: cmd_init(), "run": lambda: cmd_run(), "local": lambda: cmd_local(a), "explain": lambda: cmd_explain(a)}[a.cmd]()


if __name__ == "__main__":
    main()
