#!/usr/bin/env python3
"""Cross-language known-item search over a finite set of document views (stdlib only).

  xlang.py views                    one row per view (file or record): body / title / abstract language, version
                                    cues (translation, abstract-only, duplicate), DOIs; groups views into works
  xlang.py terms                    verify /app/work/glossary.json: each term counted in each view (is the term
                                    really used by the paper text in that language?)
  xlang.py run                      evaluate /app/work/queries.json per language against every view, aggregate
                                    hits to works (dedup), verify aligned evidence pairs, write deliverables and
                                    /app/output/result.json
  xlang.py grep --view V1 'regex'   sentences of one view with ids (V1-s12)
  xlang.py show --view V1 --sid V1-s12 [--ctx 2]
"""
import argparse
import csv
import hashlib
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import srclib as S  # noqa: E402

VIEWS = os.path.join(S.WORK, "views.json")
GLOSS = os.path.join(S.WORK, "glossary.json")
QUERIES = os.path.join(S.WORK, "queries.json")
LANGNAME = {"en": "English", "pt": "Portuguese", "es": "Spanish", "fr": "French", "de": "German", "it": "Italian",
            "zh": "Chinese", "ja": "Japanese", "ko": "Korean", "ru": "Russian", "und": "undetermined"}
TRANSL_RX = re.compile(r"translat|tradu[cç][aã]o|traduzid|vers[aã]o (em|original)|original (article|version|language)|"
                       r"(first|originally) published|published originally|published in (portuguese|spanish|french|german|italian|chinese|japanese|korean|russian)|english version|this is a translation|"
                       r"versi[oó]n (en|original)|traduc", re.I)
REFS_RX = re.compile(r"(?im)^(?:## )?\s*(references|refer[eê]ncias( bibliogr[aá]ficas)?|referencias( bibliogr[aá]ficas)?|"
                     r"bibliograf[ií]a|bibliography|literatur(verzeichnis)?|r[eé]f[eé]rences|参考文献|引用文献)\s*$")
ABSTRACT_ONLY_RX = re.compile(r"abstract only|only the abstract|full text (is )?(not available|in (portuguese|spanish|french|german|italian|chinese|japanese|korean|russian))|"
                              r"texto completo (dispon[ií]vel )?(somente|apenas) em|resumo em ingl[eê]s", re.I)


def sents_of(text):
    out = []
    for p in re.split(r"\n\s*\n|\n", text):
        p = S.norm_ws(p)
        if not p:
            continue
        for s in re.split(r"(?<=[.!?。])\s+(?=[A-ZÀ-Ý0-9(\"“一-鿿])", p):
            if len(s.strip()) > 1:
                out.append(s.strip())
    return out


def numbers(text):
    return {n.replace(",", ".") for n in re.findall(r"\b\d+(?:[.,]\d+)?\b", text) if len(n) >= 2 and not re.fullmatch(r"(19|20)\d\d", n)}


def cmd_views():
    srcs = S.load_json(os.path.join(S.WORK, "sources.json"), []) or []
    recs = S.load_json(os.path.join(S.WORK, "records.json"), []) or []
    views = []
    for e in srcs:
        if not e.get("doc_id"):
            continue
        t = S.read_text(os.path.join(S.WORK, "docs", e["doc_id"] + ".txt"))
        t = re.sub(r"^# D\d+ source: .*\n", "", t)
        t = re.sub(r"\n=== page \d+ ===\n", "\n", t)
        jm = e.get("jats") or {}
        meta = {k: jm.get(k) for k in ("doi", "title", "article_type", "journal", "trans_titles") if jm.get(k)}
        views.append({"file": e["file"], "kind": "document", "text": t, "meta_language": jm.get("xml_lang", ""),
                      "meta": meta, "jats": jm})
    for r in recs:
        if r.get("source_db") == "crossref-reference":
            continue
        t = (r.get("title") or "") + "\n\n" + (r.get("abstract") or "")
        if len(t.strip()) < 20:
            continue
        views.append({"file": r.get("source_file"), "kind": f"record {r['rec_id']} ({r.get('source_db')})", "text": t,
                      "meta_language": r.get("language", ""), "meta": {k: r.get(k) for k in ("doi", "title", "year", "venue", "authors", "relation", "type")},
                      "record": r["rec_id"]})
    out = []
    for i, v in enumerate(views):
        vid = f"V{i + 1}"
        ss = sents_of(v["text"])
        title = (v["meta"].get("title") or next((s for s in ss if len(s) > 15), ""))[:200]
        head = " ".join(ss[:6])
        body = " ".join(ss[6:])
        lt = S.detect_lang(title)
        lh = S.detect_lang(head)
        lb = S.detect_lang(body) if len(body) > 200 else (lh[0], lh[1], "short text: body language = head language")
        # own DOIs only: a document's reference list (cited works) must never link two views into one work
        own_txt = v["text"]
        cited = 0
        if v["kind"] == "document":
            rh = None
            for mm in REFS_RX.finditer(own_txt):
                if mm.start() > len(own_txt) * 0.3:
                    rh = mm
                    break
            if rh:
                cited = len(set(re.findall(r"10\.\d{4,9}/[^\s\"<>,;]+", own_txt[rh.start():])))
                own_txt = own_txt[:rh.start()]
            if v["meta"].get("doi"):   # JATS article-id: the view's own DOI; DOIs in the body are citations
                cited += len(set(re.findall(r"10\.\d{4,9}/[^\s\"<>,;]+", own_txt)))
                own_txt = ""
            cited += (v.get("jats") or {}).get("reference_dois", 0)
        dois = sorted({S.norm_doi(m) for m in re.findall(r"10\.\d{4,9}/[^\s\"<>,;]+", own_txt)} | ({S.norm_doi(v["meta"].get("doi"))} if v["meta"].get("doi") else set()))
        dois = [d for d in dois if d]
        cues = []
        for s in ss[:400]:
            if TRANSL_RX.search(s):
                cues.append(("translation_cue", s[:220]))
            if ABSTRACT_ONLY_RX.search(s):
                cues.append(("abstract_only_cue", s[:220]))
        jm = v.get("jats") or {}
        if jm.get("article_type") in ("translation", "translated-article"):
            cues.insert(0, ("translation_cue", "JATS article-type=\"%s\" xml:lang=\"%s\"" % (jm["article_type"], jm.get("xml_lang", "?"))))
        h = hashlib.sha256(S.fold(v["text"]).encode()).hexdigest()[:16]
        out.append({"view": vid, "file": v["file"], "kind": v["kind"], "record": v.get("record"), "chars": len(v["text"]), "n_sentences": len(ss),
                    "title": title, "lang_title": lt[0], "lang_head": lh[0], "lang_body": lb[0], "lang_evidence": f"title {lt[2]}; head {lh[2]}; body {lb[2]}",
                    "meta_language": v["meta_language"], "dois": dois, "cited_dois_ignored": cited, "cues": cues[:6],
                    "jats": {k: jm[k] for k in ("article_type", "xml_lang", "journal", "trans_titles") if jm.get(k)},
                    "abstract_languages": sorted((jm.get("abstracts") or {}).keys()), "hash": h, "numbers": sorted(numbers(v["text"]))[:200],
                    "has_body": v["kind"] == "document" and (len(body) > 1500 or bool(re.search(r"\b(methods?|results?|m[eé]todos|resultados|discuss|conclus)", v["text"], re.I))), "sentences": [{"sid": f"{vid}-s{k + 1}", "text": s} for k, s in enumerate(ss)]})
    # group into works
    parent = {v["view"]: v["view"] for v in out}

    def find(x):
        while parent[x] != x:
            x = parent[x]
        return x
    links = []
    for i, a in enumerate(out):
        for b in out[i + 1:]:
            why = None
            if a["hash"] == b["hash"]:
                why = "exact duplicate (identical normalised text)"
            elif set(a["dois"]) & set(b["dois"]):
                why = f"shared DOI {sorted(set(a['dois']) & set(b['dois']))[0]}"
            else:
                na, nb = set(a["numbers"]), set(b["numbers"])
                jac = len(na & nb) / max(1, min(len(na), len(nb)))
                if (len(na & nb) >= 4 and jac >= 0.5) or (len(na & nb) >= 3 and jac >= 0.75):
                    why = f"shared numeric content ({len(na & nb)} numbers, overlap {jac:.2f}) -> same study, likely translation/version"
            if why:
                links.append({"a": a["view"], "b": b["view"], "why": why})
                parent[find(b["view"])] = find(a["view"])
    works = {}
    for v in out:
        works.setdefault(find(v["view"]), []).append(v["view"])
    wl = []
    byv = {v["view"]: v for v in out}
    for k, (root, vs) in enumerate(sorted(works.items(), key=lambda x: int(x[0][1:]))):
        wid = f"W{k + 1}"
        roles = {}
        hashes = {}
        for x in sorted(vs, key=lambda y: (bool(re.search(r"copy|dup|mirror|replica", byv[y]["file"], re.I)), int(y[1:]))):
            v = byv[x]
            if v["hash"] in hashes:
                roles[x] = f"exact_duplicate_of_{hashes[v['hash']]}"
            else:
                hashes[v["hash"]] = x
        for x in vs:
            v = byv[x]
            v["work"] = wid
            if x in roles:
                continue
            if not v["has_body"]:
                roles[x] = f"abstract_or_metadata_only ({LANGNAME.get(v['lang_head'], v['lang_head'])})"
            elif any(c[0] == "translation_cue" for c in v["cues"]):
                roles[x] = "candidate_translation (translation cue in text: confirm)"
            else:
                roles[x] = "candidate_original_or_sole_full_text (confirm)"
        for x in vs:
            byv[x]["role_guess"] = roles[x]
        wl.append({"work": wid, "views": vs, "roles_guess": roles, "titles": {x: byv[x]["title"][:150] for x in vs},
                   "languages": {x: byv[x]["lang_body"] if byv[x]["has_body"] else byv[x]["lang_head"] for x in vs},
                   "dois": sorted({d for x in vs for d in byv[x]["dois"]})})
    S.save_json(VIEWS, {"views": out, "works": wl, "links": links})
    print(f"[views] {len(out)} views -> {len(wl)} works (grouping by identical text, shared DOI, shared numeric content)")
    for v in out:
        print(f"  {v['view']} {v['file'][-38:]} [{v['kind'][:28]}] chars={v['chars']} lang title/head/body={v['lang_title']}/{v['lang_head']}/{v['lang_body']} "
              f"meta={v['meta_language'] or '-'} dois={','.join(v['dois'])[:60]} work={v['work']} role={v['role_guess'][:40]}")
        print(f"      title: {v['title'][:130]}")
        for c in v["cues"][:2]:
            print(f"      cue {c[0]}: {c[1][:150]}")
    for l in links:
        print(f"  link {l['a']}-{l['b']}: {l['why']}")
    print("Confirm roles in /app/work/version_labels.json (see SKILL.md), then build glossary.json and queries.json.")
    if not os.path.exists(os.path.join(S.OUTPUT, "result.json")):
        cmd_run(quiet=True)


def load_views():
    return S.load_json(VIEWS, {"views": [], "works": [], "links": []})


def count_term(term, text):
    t = S.fold(term)
    if not t:
        return 0
    pat = r"\b" + re.escape(t).replace(r"\ ", r"\s+") + r"\w{0,3}\b"
    return len(re.findall(pat, S.fold(text)))


def cmd_terms(quiet=False):
    V = load_views()
    g = S.load_json(GLOSS, {"terms": []}) or {"terms": []}
    rows = []
    for c in g.get("terms", []):
        for lang, terms in (c.get("forms") or {}).items():
            for term in terms if isinstance(terms, list) else [terms]:
                counts = {}
                for v in V["views"]:
                    n = count_term(term, " ".join(s["text"] for s in v["sentences"]))
                    if n:
                        counts[v["view"]] = n
                same_lang = [v["view"] for v in V["views"] if (v["lang_body"] if v["has_body"] else v["lang_head"]) == lang]
                found_in_lang = {k: n for k, n in counts.items() if k in same_lang}
                status = "attested" if found_in_lang else ("attested_other_language_only" if counts else
                                                           ("no_view_in_this_language (query-side term)" if not same_lang else "not_attested"))
                rows.append({"concept": c.get("concept"), "language": lang, "term": term, "type": c.get("type", ""), "status": status,
                             "occurrences": counts, "source": c.get("source", "")})
    if not quiet:
        for r in rows:
            print(f"  {r['concept'][:30]:30} {r['language']} {r['term'][:40]:40} {r['status']:28} {json.dumps(r['occurrences'])[:80]}")
        bad = [r for r in rows if r["status"] == "not_attested"]
        print(f"[terms] {len(rows)} forms; {len(bad)} not attested in any view (keep only if needed for recall and say so)")
    return rows


def view_rec(v):
    ss = [s["text"] for s in v["sentences"]]
    return {"title": v["title"], "abstract": " ".join(ss[:8]), "body": " ".join(ss), "keywords": [], "year": None}


def cmd_run(quiet=False):
    V = load_views()
    byv = {v["view"]: v for v in V["views"]}
    labels = S.load_json(os.path.join(S.WORK, "version_labels.json"), {}) or {}
    qs = S.load_json(QUERIES, {"questions": []}) or {"questions": []}
    terms = cmd_terms(quiet=True) if os.path.exists(GLOSS) else []
    errors, warns = [], []
    results = []
    if not quiet:
        S.RL.observe(S.WORK, "xlang run", [GLOSS, QUERIES, os.path.join(S.WORK, "version_labels.json"), os.path.join(S.WORK, "notes.json")])

    def run_query(qtext):
        node = S.parse_query(qtext or "")
        hits = []
        for v in V["views"]:
            rec = view_rec(v)
            tr = []
            if S.eval_query(node, rec, ["title", "abstract", "body"], tr):
                score = sum(count_term(S._leaf_parts(t["term"])[1], rec["body"]) for t in tr if t["hit"])
                hits.append({"view": v["view"], "work": v["work"], "score": score})
        hits.sort(key=lambda h: -h["score"])
        works = []
        for h in hits:
            if h["work"] not in works:
                works.append(h["work"])
        return hits, works

    def vlang(v):
        return v["lang_body"] if v["has_body"] else v["lang_head"]
    for q in qs.get("questions", []):
        runs = []
        for lq in q.get("queries", []):
            hits, works = run_query(lq.get("query", ""))
            runs.append({"language": lq.get("language"), "query": lq.get("query"), "from_terms": lq.get("from_terms", []),
                         "view_hits": hits, "work_hits": works, "n_view_hits": len(hits), "n_work_hits": len(works)})
        # evidence pairs
        pairs = []
        for p in q.get("evidence_pairs", []):
            chk = {}
            for side in ("source", "target"):
                x = p.get(side) or {}
                v = byv.get(x.get("view"))
                quote = S.norm_ws(x.get("quote", ""))
                ok = bool(v) and bool(quote) and all(part.strip().lower() in S.norm_ws(" ".join(s["text"] for s in v["sentences"])).lower()
                                                     for part in quote.split("...") if part.strip())
                chk[side] = ok
                if not ok:
                    errors.append(f"{q.get('id')}: evidence {side} quote not verbatim in {x.get('view')}: '{quote[:70]}'")
            pairs.append(dict(p, verified=chk))
        ans = q.get("answer", {}) or {}
        w = ans.get("work")
        if w and not any(x["work"] == w for x in V["works"]):
            errors.append(f"{q.get('id')}: answer work {w} unknown")
        found_by = [r["language"] for r in runs if w and w in r["work_hits"]]
        if w and not found_by:
            warns.append(f"{q.get('id')}: answer {w} is not retrieved by any of its queries (fix the queries or explain)")
        # literal (word-by-word) translation baseline vs the glossary-controlled queries
        base = []
        for lb in q.get("literal_baseline", []) or []:
            if not isinstance(lb, dict) or not lb.get("query"):
                continue
            bh, bw = run_query(lb["query"])
            ctrl = next((r for r in runs if r["language"] == lb.get("language")), None)
            base.append({"language": lb.get("language"), "literal_query": lb["query"], "work_hits": bw,
                         "answer_found": bool(w) and w in bw,
                         "controlled_query": ctrl["query"] if ctrl else None,
                         "controlled_work_hits": ctrl["work_hits"] if ctrl else None,
                         "controlled_answer_found": (bool(w) and w in ctrl["work_hits"]) if ctrl else None,
                         "verdict": ("literal translation misses the answer; controlled query finds it" if ctrl and w and
                                     w not in bw and w in ctrl["work_hits"] else
                                     "literal translation adds off-target works" if ctrl and len(set(bw) - set(ctrl["work_hits"])) else
                                     "no difference on this material")})
        # target-language coverage: is there material in each declared language, and did that language's query hit it?
        cov = []
        for tl in q.get("target_languages") or []:
            nv = [v["view"] for v in V["views"] if vlang(v) == tl]
            rr = [r for r in runs if r["language"] == tl]
            cov.append({"language": tl, "views_in_language": nv, "queries": len(rr),
                        "views_hit": sorted({h["view"] for r in rr for h in r["view_hits"]} & set(nv)),
                        "status": ("no view in this language in the material" if not nv else
                                   "no query in this language" if not rr else
                                   "hit" if {h["view"] for r in rr for h in r["view_hits"]} & set(nv) else
                                   "query returned no view in this language")})
            if nv and not rr:
                warns.append(f"{q.get('id')}: target language {tl} has views {nv} but no query")
        # off-answer hits must be reviewed as possible false positives (same words, other meaning)
        rev = {str(x.get("view")) for x in q.get("false_positive_review", []) if isinstance(x, dict)} | \
              {str(x.get("work")) for x in q.get("false_positive_review", []) if isinstance(x, dict)}
        off = sorted({(h["view"], h["work"]) for r in runs for h in r["view_hits"] if w and h["work"] != w})
        unrev = [f"{vv} ({ww})" for vv, ww in off if vv not in rev and ww not in rev]
        if unrev:
            warns.append(f"{q.get('id')}: off-answer hits not reviewed in false_positive_review: {', '.join(unrev[:8])}")
        results.append({"id": q.get("id"), "question": q.get("question"), "question_language": q.get("question_language"),
                        "target_languages": q.get("target_languages"), "runs": runs, "answer": ans, "retrieved_by_languages": found_by,
                        "evidence_pairs": pairs, "false_positive_review": q.get("false_positive_review", []), "notes": q.get("notes", ""),
                        "literal_translation_baseline": base, "target_language_coverage": cov,
                        "off_answer_hits": [{"view": vv, "work": ww, "reviewed": vv in rev or ww in rev} for vv, ww in off]})
    works_out = []
    for w in V["works"]:
        lab = labels.get(w["work"], {}) if isinstance(labels, dict) else {}
        vv = []
        for x in w["views"]:
            v = byv[x]
            L = (lab.get("views") or {}).get(x, {})
            vv.append({"view": x, "file": v["file"], "kind": v["kind"], "dois": v["dois"], "title": v["title"][:200],
                       "body_language": L.get("body_language") or (v["lang_body"] if v["has_body"] else None),
                       "title_language": v["lang_title"], "abstract_language": v["lang_head"], "metadata_language": v["meta_language"],
                       "version": L.get("version") or v["role_guess"], "version_evidence": L.get("evidence") or [c[1] for c in v["cues"][:2]],
                       "language_evidence": v["lang_evidence"], "attribution": L.get("attribution", "")})
        uniq = [x for x in vv if not str(x["version"]).startswith("exact_duplicate")]
        works_out.append({"work": w["work"], "dois": w["dois"], "views": vv, "n_views": len(vv), "n_counted_once": 1,
                          "duplicates_collapsed": [x["view"] for x in vv if str(x["version"]).startswith("exact_duplicate")],
                          "label_status": "confirmed by agent" if lab else "script guess (unconfirmed)", "note": lab.get("note", "")})
        if not lab:
            warns.append(f"{w['work']}: version labels not confirmed (version_labels.json)")
    if not qs.get("questions"):
        warns.append("no queries.json yet: retrieval not run")
    write(V, works_out, results, terms, errors, warns, quiet)


def change_rows(byv, works_out, results):
    """change records of this run: duplicates collapsed, version labels changed from the script's guess, reviewed hits"""
    R = S.RL.row
    rows = []
    for w in works_out:
        for x in w["views"]:
            g = byv[x["view"]]["role_guess"]
            same = {"candidate_original": ("original",), "candidate_translation": ("publisher_translation", "author_translation"),
                    "abstract_or_metadata_only": ("abstract_only", "metadata_record")}.get(
                next((p for p in ("candidate_original", "candidate_translation", "abstract_or_metadata_only") if str(g).startswith(p)), ""), ())
            if w["label_status"].startswith("confirmed") and str(x["version"]) != str(g) and x["version"] not in same:
                rows.append(R("decision_vs_kit", f"{x['view']} version label", before=f"script guess: {g}", after=f"agent: {x['version']}", by="agent"))
        if w["duplicates_collapsed"]:
            kit = [v_ for v_ in w["duplicates_collapsed"] if str(byv[v_]["role_guess"]).startswith("exact_duplicate")]
            for vs_, why, who in ((kit, "exact duplicate by text hash", "kit rule"),
                                  ([v_ for v_ in w["duplicates_collapsed"] if v_ not in kit], "labelled an exact duplicate in version_labels.json", "agent")):
                if vs_:
                    rows.append(R("merge", f"{w['work']}: {', '.join(vs_)}", before=f"{w['n_views']} views", after="counted as one work", reason=why, by=who))
    for r in results:
        for x in r["false_positive_review"]:
            if isinstance(x, dict):
                rows.append(R("arbitration", f"{r['id']}: hit {x.get('view') or x.get('work')}", before="retrieved by a query",
                              after=str(x.get("verdict") or x.get("decision") or "reviewed by the agent"),
                              reason=x.get("reason") or x.get("why_not_relevant") or x.get("why") or x.get("note"), by="agent"))
    return rows


def write(V, works_out, results, terms, errors, warns, quiet):
    os.makedirs(S.OUTPUT, exist_ok=True)
    with open(os.path.join(S.OUTPUT, "glossary.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["concept", "language", "term", "type", "status", "occurrences", "source"])
        for r in terms:
            w.writerow([r["concept"], r["language"], r["term"], r["type"], r["status"], json.dumps(r["occurrences"]), r["source"]])
    with open(os.path.join(S.OUTPUT, "queries_and_hits.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["question", "language", "query", "view_hits", "work_hits", "answer_work", "answer_found"])
        for r in results:
            for run in r["runs"]:
                w.writerow([r["id"], run["language"], run["query"], ";".join(h["view"] for h in run["view_hits"]), ";".join(run["work_hits"]),
                            (r["answer"] or {}).get("work", ""), (r["answer"] or {}).get("work") in run["work_hits"]])
    with open(os.path.join(S.OUTPUT, "versions.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["work", "view", "file", "dois", "body_language", "title_language", "abstract_language", "metadata_language", "version", "version_evidence"])
        for wk in works_out:
            for v in wk["views"]:
                w.writerow([wk["work"], v["view"], v["file"], ";".join(v["dois"]), v["body_language"], v["title_language"], v["abstract_language"],
                            v["metadata_language"], v["version"], " | ".join(v["version_evidence"])[:300]])
    md = ["# Cross-language known-item search report\n", f"{len(V['views'])} views -> {len(works_out)} works (each work counted once).\n", "## Works and versions\n"]
    for wk in works_out:
        md.append(f"- **{wk['work']}** DOIs {', '.join(wk['dois']) or '-'} ({wk['label_status']}): " + "; ".join(
            f"{v['view']} {v['version']} body={v['body_language']}" for v in wk["views"]))
    md.append("\n## Questions\n")
    for r in results:
        md.append(f"### {r['id']}: {r['question']}\n")
        for run in r["runs"]:
            md.append(f"- [{run['language']}] `{run['query']}` -> works {run['work_hits']} (views {[h['view'] for h in run['view_hits']]})")
        md.append(f"- answer: {json.dumps(r['answer'], ensure_ascii=False)[:400]}; retrieved by {r['retrieved_by_languages']}")
        for b in r.get("literal_translation_baseline") or []:
            md.append(f"- literal-translation baseline [{b['language']}] `{b['literal_query']}` -> works {b['work_hits']} "
                      f"(answer found: {b['answer_found']}) vs controlled `{b['controlled_query']}` -> {b['controlled_work_hits']}: {b['verdict']}")
        for c in r.get("target_language_coverage") or []:
            md.append(f"- target language {c['language']}: views {c['views_in_language']}, hit {c['views_hit']} ({c['status']})")
        for p in r["evidence_pairs"]:
            md.append(f"- aligned evidence: {p.get('source', {}).get('view')} \"{p.get('source', {}).get('quote', '')[:120]}\" <-> {p.get('target', {}).get('view')} \"{p.get('target', {}).get('quote', '')[:120]}\" verified={p['verified']}")
    md += ["\n## Errors\n"] + [f"- {e}" for e in errors] + ["\n## Warnings\n"] + [f"- {x}" for x in warns]
    with open(os.path.join(S.OUTPUT, "crosslang_report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    notes = S.load_json(os.path.join(S.WORK, "notes.json"), {}) or {}
    status = "complete" if results and not errors else ("partial" if not results else "complete_with_errors")
    sections = {
        "summary": {"views": len(V["views"]), "works": len(works_out), "questions": len(results),
                    "answers": {r["id"]: (r["answer"] or {}).get("work") for r in results},
                    "dedup_rule": "views grouped by identical normalised text, shared DOI, or shared numeric content; exact duplicates counted once; translations are versions of one work"},
        "results": {"questions": results, "works": works_out},
        "evidence": {"glossary": {"n_forms": len(terms), "by_status": {st_: sum(1 for t in terms if t["status"] == st_) for st_ in sorted({t["status"] for t in terms})},
                                  "full_table": "glossary.csv and the term/query section of this file"}, "view_language_detection": [{k: v[k] for k in ("view", "file", "lang_title", "lang_head", "lang_body", "meta_language", "lang_evidence")} for v in V["views"]],
                     "grouping_links": V["links"], "translation_service": "none: terms and queries were produced by the agent's own controlled translation and checked against the paper text (glossary status); no external translation API",
                     "recompute": "python3 /skills/weekly-skill/scripts/xlang.py run (inputs: /app/work/{glossary,queries,version_labels}.json + /input)"},
        "status": {"status": status, "errors": errors, "warnings": warns,
                   "scope_note": "finite supplied views only; no live multilingual search, no claim about unseen languages or other studies"},
        "uncertainties": warns + [f"term not attested in text: {t['language']} '{t['term']}' ({t['concept']})" for t in terms if t["status"] == "not_attested"],
    }
    vc = []
    byv_ = {v["view"]: v for v in V["views"]}
    for c in notes.get("version_conflicts") or []:
        if not isinstance(c, dict):
            continue
        vs_ = [x for x in (c.get("views") or []) if x in byv_]
        txt_ = {x: S.norm_ws(" ".join(s_["text"] for s_ in byv_[x]["sentences"])).lower() for x in vs_}
        chk = {}
        for side in ("original", "other"):
            q_ = S.norm_ws(str(c.get(side) or "")).lower()
            chk[side] = bool(q_) and any(q_ in t_ for t_ in txt_.values())
        vc.append(dict(c, quotes_verified=chk))
    sections["status"]["version_conflicts"] = vc or "none recorded in notes.json"
    for r in results:
        for p_ in r["evidence_pairs"]:
            v0_ = (p_.get("source") or {}).get("view")
            langs_ = {(byv_[x]["lang_body"] if byv_[x]["has_body"] else byv_[x]["lang_head"]) for x in byv_
                      if v0_ in byv_ and byv_[x].get("work") == byv_[v0_].get("work")}
            if v0_ and v0_ == (p_.get("target") or {}).get("view") and len(langs_) > 1:
                warns.append(f"{r['id']}: evidence pair inside one view ({p_['source']['view']}); pair two different views/languages")
    if notes:
        sections["analyst_notes"] = {k_: v_ for k_, v_ in notes.items() if k_ != "contract_overrides"}
    tcompact = [dict({k: t[k] for k in ("concept", "language", "term", "type", "status", "source")}, views=sorted(t["occurrences"])) for t in terms]
    routes = [(("term", "glossar", "quer", "translat", "术语", "查询", "翻译"), {"glossary": tcompact, "queries": [{"id": r["id"], "runs": [{k: x[k] for k in ("language", "query", "from_terms", "work_hits", "n_view_hits", "n_work_hits")} for x in r["runs"]]} for r in results],
                                                                         "translation_method": sections["evidence"]["translation_service"],
                                                                         "literal_translation_baseline": {r["id"]: r.get("literal_translation_baseline") for r in results},
                                                                         "target_language_coverage": {r["id"]: r.get("target_language_coverage") for r in results}}),
              (("align", "pair", "对齐", "parallel"), {"evidence_pairs": {r["id"]: r["evidence_pairs"] for r in results}, "versions": works_out}),
              (("version", "版本", "language", "语种", "dedup", "去重"), {"works": works_out, "dedup_rule": sections["summary"]["dedup_rule"]})]
    S.add_run_records(sections, lambda: change_rows(byv_, works_out, results), uncertain=warns,
                      used={f_: "; ".join(f"view {v_['view']} of {v_['work']}" for v_ in V["views"] if v_["file"] == f_) for f_ in {v_["file"] for v_ in V["views"]}})
    res, keys = S.write_result(sections, extra=notes.get("contract_overrides"), routes=routes)
    if not quiet:
        print(f"[run] views={len(V['views'])} works={len(works_out)} questions={len(results)} errors={len(errors)} warnings={len(warns)}")
        for r in results:
            print(f"  {r['id']}: answer={(r['answer'] or {}).get('work')} retrieved_by={r['retrieved_by_languages']} " +
                  " | ".join(f"{x['language']}:{x['work_hits']}" for x in r["runs"]))
        for e in errors[:15]:
            print("  ERROR", e[:200])
        for x in warns[:10]:
            print("  WARN", x[:200])
        print(f"[result] {status}; contract keys {keys}; files result.json crosslang_report.md versions.csv glossary.csv queries_and_hits.csv")


def cmd_grep(a):
    V = load_views()
    rx = re.compile(a.pattern, re.I)
    n = 0
    for v in V["views"]:
        if a.view and v["view"] != a.view:
            continue
        for s in v["sentences"]:
            if rx.search(s["text"]) and n < 30:
                print(f"{s['sid']} ({v['work']}): {s['text'][:260]}"); n += 1
    print(f"-- {n} hits")


def cmd_show(a):
    V = load_views()
    for v in V["views"]:
        ids = [s["sid"] for s in v["sentences"]]
        for sid in a.sid:
            if sid in ids:
                i = ids.index(sid)
                for s in v["sentences"][max(0, i - a.ctx): i + a.ctx + 1]:
                    print(f"{'>' if s['sid'] == sid else ' '} {s['sid']} {s['text'][:500]}")
        if a.view == v["view"] and not a.sid:
            for s in v["sentences"][a.frm:a.frm + a.n]:
                print(f"{s['sid']} {s['text'][:300]}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["views", "terms", "run", "grep", "show"])
    ap.add_argument("pattern", nargs="*")
    ap.add_argument("--view")
    ap.add_argument("--sid", nargs="*", default=[])
    ap.add_argument("--ctx", type=int, default=1)
    ap.add_argument("--from", dest="frm", type=int, default=0)
    ap.add_argument("--n", type=int, default=25)
    a = ap.parse_intermixed_args()
    a.pattern = " ".join(a.pattern)
    {"views": cmd_views, "terms": cmd_terms, "run": cmd_run, "grep": lambda: cmd_grep(a), "show": lambda: cmd_show(a)}[a.cmd]()


if __name__ == "__main__":
    main()
