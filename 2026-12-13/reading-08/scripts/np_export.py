"""Exports: nanopublications (TriG, N-Quads, JSON-LD from one quad list, re-parsed for validation), CSV tables,
Markdown/HTML report and result.json mapped onto the case's output_contract.

Part of npkit (see npkit.py for the command-line interface). Python 3 standard library only."""
import csv
import html
import io
import json
import os
import re
from urllib.parse import quote as urlquote

from np_util import VERSION, Paths, elapsed, has_cjk, now_iso, read_text, slug, write_json, write_text

NP = "http://www.nanopub.org/nschema#"
PROV = "http://www.w3.org/ns/prov#"
DCT = "http://purl.org/dc/terms/"
RDF = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
RDFS = "http://www.w3.org/2000/01/rdf-schema#"
XSD = "http://www.w3.org/2001/XMLSchema#"
SKOS = "http://www.w3.org/2004/02/skos/core#"
NPX = "http://purl.org/nanopub/temp/npkit/terms/"
REL = "http://purl.org/nanopub/temp/npkit/rel/"
PREFIXES = {"np": NP, "prov": PROV, "dct": DCT, "rdf": RDF, "rdfs": RDFS, "xsd": XSD, "skos": SKOS, "npx": NPX, "rel": REL}


def _iri(s):
    return urlquote(str(s), safe=":/#?&=%.-_~+@!$'()*,;")


def lit(v, dt=None, lang=None):
    return ("L", str(v), dt, lang)


def iri(s):
    return ("I", _iri(s))


def _term_nq(t):
    if t[0] == "I":
        return "<%s>" % t[1]
    s = t[1].replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
    if t[2]:
        return '"%s"^^<%s>' % (s, t[2])
    if t[3]:
        return '"%s"@%s' % (s, t[3])
    return '"%s"' % s


def _term_trig(t):
    if t[0] == "I":
        for pfx, ns in PREFIXES.items():
            if t[1].startswith(ns) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_\-]*", t[1][len(ns):] or "-"):
                return "%s:%s" % (pfx, t[1][len(ns):])
        return "<%s>" % t[1]
    return _term_nq(t)


NQ_LINE = re.compile(r'^<[^<>"\s]+> <[^<>"\s]+> (?:<[^<>"\s]+>|"(?:[^"\\]|\\.)*"(?:\^\^<[^<>"\s]+>|@[A-Za-z]+(?:-[A-Za-z0-9]+)*)?) <[^<>"\s]+> \.$')


def id_segment(value):
    # Encode an entire UTF-8 identifier as a single path segment. Distinct suffixes,
    # punctuation and non-Latin identifiers retain distinct named graphs.
    raw=str(value)
    if raw in (".",".."):return "%2E"*len(raw)
    return urlquote(raw, safe="-._~")


def source_info(meta):
    m = meta.get("metadata") or {}

    def v(k):
        x = m.get(k) or {}
        return x.get("value") if isinstance(x, dict) else x
    doi = v("doi")
    paper_iri = "https://doi.org/%s" % doi if doi else None
    if not paper_iri:
        u = v("url")
        paper_iri = u if isinstance(u, str) and u.startswith("http") else "http://purl.org/nanopub/temp/npkit/%s/paper" % id_segment(meta.get("case_id") or "case")
    return {"doi": doi, "paper_iri": paper_iri, "title": v("title") or v("title_guess"), "authors": v("authors_full") or v("authors"), "year": v("year"),
            "journal": v("journal"), "version": v("version"), "paper_id": v("paper_id"), "url": v("url")}


def _term_id(label):
    import hashlib
    lab = str(label or "")
    return "%s-%s" % (slug(lab, 50), hashlib.sha1(lab.strip().lower().encode("utf-8")).hexdigest()[:8])


def build_quads(A, meta, created):
    cid = id_segment(meta.get("case_id") or "case")
    base = "http://purl.org/nanopub/temp/npkit/%s/" % cid
    si = source_info(meta)
    paper = iri(si["paper_iri"])
    Q, records = [], []
    for a in A:
        npi = base + id_segment(a["id"])
        g_h, g_a, g_p, g_i = iri(npi + "#Head"), iri(npi + "#assertion"), iri(npi + "#provenance"), iri(npi + "#pubinfo")
        Q += [(iri(npi), iri(RDF + "type"), iri(NP + "Nanopublication"), g_h), (iri(npi), iri(DCT + "identifier"), lit(a["id"]), g_h), (iri(npi), iri(NP + "hasAssertion"), g_a, g_h),
              (iri(npi), iri(NP + "hasProvenance"), g_p, g_h), (iri(npi), iri(NP + "hasPublicationInfo"), g_i, g_h)]
        s_i, o_i = iri(base + "term/" + _term_id(a.get("subject"))), iri(base + "term/" + _term_id(a.get("object")))
        if a["predicate"] == "has_value":
            o_i = lit(a.get("object") or "")
        Q += [(s_i, iri(REL + (a["predicate"] or "related_to")), o_i, g_a),
              (s_i, iri(RDFS + "label"), lit(a.get("subject") or ""), g_a)]
        if o_i[0] == "I":
            Q.append((o_i, iri(RDFS + "label"), lit(a.get("object") or ""), g_a))
        Q += [(g_a, iri(NPX + "statement"), lit(a.get("statement") or ""), g_p), (g_a, iri(NPX + "claimType"), lit(a["claim_type"]), g_p),
              (g_a, iri(NPX + "polarity"), lit(a["polarity"]), g_p), (g_a, iri(NPX + "modality"), lit(a["modality"]), g_p),
              (g_a, iri(NPX + "confidence"), lit(a["_confidence"]["level"]), g_p),
              (g_a, iri(NPX + "confidenceBasis"), lit("; ".join(a["_confidence"]["basis"])), g_p),
              (g_a, iri(PROV + "wasQuotedFrom"), paper, g_p)]
        if a.get("gloss"):
            Q.append((g_a, iri(NPX + "gloss"), lit(a["gloss"]), g_p))
        for k, v in (a.get("qualifiers") or {}).items():
            if v not in (None, "", [], {}):
                Q.append((g_a, iri(NPX + "qualifier_" + slug(k, 30)), lit(v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)), g_p))
        for k, e in enumerate(a["evidence"], 1):
            if e.get("char_start") is None:
                continue
            ev = iri(npi + "#evidence%d" % k)
            Q += [(g_a, iri(PROV + "wasDerivedFrom"), ev, g_p), (ev, iri(RDF + "type"), iri(PROV + "Entity"), g_p),
                  (ev, iri(PROV + "value"), lit(e["exact_text"]), g_p), (ev, iri(NPX + "evidenceType"), lit(e["type"]), g_p),
                  (ev, iri(NPX + "paragraphId"), lit(e["paragraph_id"]), g_p),
                  (ev, iri(NPX + "charStart"), lit(e["char_start"], XSD + "integer"), g_p),
                  (ev, iri(NPX + "charEnd"), lit(e["char_end"], XSD + "integer"), g_p), (ev, iri(DCT + "isPartOf"), paper, g_p)]
            for key, pred in (("sentence", "sentence"), ("section", "section"), ("page", "page"), ("file", "file")):
                if e.get(key) not in (None, ""):
                    Q.append((ev, iri(NPX + pred), lit(e[key]), g_p))
        Q += [(iri(npi), iri(DCT + "created"), lit(created, XSD + "dateTime"), g_i),
              (iri(npi), iri(PROV + "wasGeneratedBy"), iri(base + "activity/npkit-build"), g_i),
              (iri(base + "activity/npkit-build"), iri(RDF + "type"), iri(PROV + "Activity"), g_i),
              (iri(base + "activity/npkit-build"), iri(RDFS + "label"), lit("npkit %s build (assertions written by the agent, verified by npkit)" % VERSION), g_i),
              (iri(npi), iri(DCT + "source"), paper, g_i), (iri(npi), iri(NPX + "caseId"), lit(meta.get("case_id") or ""), g_i)]
        for k in ("title", "authors", "year", "journal", "doi", "version"):
            if si.get(k):
                Q.append((paper, iri(NPX + "source_" + k), lit(si[k] if isinstance(si[k], str) else json.dumps(si[k], ensure_ascii=False)), g_i))
        records.append(npi)
    return Q, records


def serialise(Q):
    nq = "\n".join("%s %s %s %s ." % tuple(_term_nq(t) for t in q) for q in Q) + "\n"
    out = ["@prefix %s: <%s> ." % kv for kv in PREFIXES.items()] + [""]
    graphs = {}
    for s, p_, o, g in Q:
        graphs.setdefault(g, []).append((s, p_, o))
    for g, triples in graphs.items():
        out.append("%s {" % _term_trig(g))
        for s, p_, o in triples:
            out.append("  %s %s %s ." % (_term_trig(s), _term_trig(p_), _term_trig(o)))
        out.append("}")
        out.append("")
    trig = "\n".join(out)
    jl = {"@context": dict(PREFIXES), "@graph": []}
    for g, triples in graphs.items():
        nodes = {}
        for s, p_, o in triples:
            n = nodes.setdefault(s[1], {"@id": s[1]})
            val = {"@id": o[1]} if o[0] == "I" else ({"@value": o[1], "@type": o[2]} if o[2] else {"@value": o[1]})
            key = "@type" if p_[1] == RDF + "type" else p_[1]
            if key == "@type":
                val = o[1]
            n.setdefault(key, []).append(val)
        jl["@graph"].append({"@id": g[1], "@graph": list(nodes.values())})
    return trig, nq, jl


def validate(trig, nq, jl, n_quads):
    rep = {"nquads_lines": 0, "nquads_bad_lines": 0, "jsonld_named_graphs": len(jl["@graph"]), "rdflib": "not available"}
    for line in nq.splitlines():
        if line.strip():
            rep["nquads_lines"] += 1
            if not NQ_LINE.match(line):
                rep["nquads_bad_lines"] += 1
    try:
        import rdflib  # type: ignore
        ds = rdflib.Dataset()
        ds.parse(data=trig, format="trig")
        rep["rdflib"] = "TriG parsed: %d quads" % sum(1 for _ in ds.quads((None, None, None, None)))
    except ImportError:
        pass
    except Exception as exc:
        rep["rdflib"] = "TriG parse FAILED: %s" % exc
    rep["ok"] = rep["nquads_bad_lines"] == 0 and rep["nquads_lines"] == n_quads and "FAILED" not in rep["rdflib"]
    return rep


def _csv(rows, header):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    for r in rows:
        w.writerow(r)
    return buf.getvalue()


def allowed_status(contract):
    d = str((contract or {}).get("status") or "")
    vals = [x.strip() for x in d.split("|") if re.fullmatch(r"[a-z_]+", x.strip())]
    return vals or ["answered", "partial", "insufficient_evidence", "input_error"]


def skeleton_result(p, keys, case_id, meta, notes, n_blocks):
    res = {k: None for k in keys}
    res.update({"case_id": case_id, "status": "partial" if n_blocks else "input_error",
                "result": {"note": "skeleton written by npkit init before any assertion; replaced by check/build", "source_metadata": meta},
                "claims": [], "uncertainties": [{"item": "run in progress", "type": "partial"}] + [{"item": n, "type": "input_note"} for n in notes]})
    for k in keys:
        if res.get(k) is None:
            res[k] = {"status": "pending", "note": "filled by npkit build"}
    res["run_status"] = {"stage": "init", "kit": "npkit %s" % VERSION, "at": now_iso()}
    return res


def _user_meta(p):
    if os.path.exists(p.user_meta):
        try:
            from np_util import load_json_lenient
            d, _ = load_json_lenient(p.user_meta)
            if not isinstance(d, dict):
                return {}
            if not isinstance(d.get("metadata"), dict):
                d.pop("metadata", None)
            for k in ("uncertainties", "coverage_notes", "change_log"):
                if k in d and not isinstance(d[k], list):
                    d[k] = [d[k]]
            for k in ("summary", "status_reason"):
                if k in d and not isinstance(d[k], str):
                    d[k] = json.dumps(d[k], ensure_ascii=False)
            return d
        except Exception as exc:
            return {"_error": str(exc)}
    return {}


def _study_conditions(p, um):
    """Study-wide framing (assay, sample, setting) stated once with its located quote instead of on every assertion."""
    from np_check import locate, sentence_ids
    from np_util import load_index
    idx, out = load_index(p), []
    for sc in (um.get("study_conditions") or []) if isinstance(um, dict) else []:
        if not isinstance(sc, dict):
            continue
        pid, q = str(sc.get("paragraph_id") or ""), str(sc.get("quote") or "")
        rec = {"condition": sc.get("condition"), "paragraph_id": pid, "quote": q}
        b = idx.get(pid)
        if b and q:
            st, s0, s1, _sc = locate(q, b["text"])
            rec["verbatim_check"] = st
            if st not in ("absent", "empty", "cut"):
                rec.update({"quote": b["text"][s0:s1], "sentence": sentence_ids(b, s0, s1), "char_start": s0, "char_end": s1})
        else:
            rec["verbatim_check"] = "unknown_paragraph" if q else "no_quote"
        out.append(rec)
    return out


def _md_cell(s):
    return str(s if s is not None else "").replace("|", "\\|").replace("\n", " ")


def export_all(p, A, F, stats, extra, final=True):
    meta = json.load(open(p.meta, encoding="utf-8"))
    um = _user_meta(p)
    for k, v in (um.get("metadata") or {}).items():  # agent-confirmed metadata with origins
        if isinstance(v, dict) and v.get("value") not in (None, ""):
            meta["metadata"][k] = {"value": v["value"], "origin": v.get("origin") or "agent (origin not given)"}
    lang = meta.get("lang", "en")
    created = now_iso()
    for a in A:
        rc = a.get("_confidence_rule") or {"level": "low", "rule_reasons": []}
        given = str(a.get("confidence") or "").lower()
        levels = {"low": 1, "medium": 2, "high": 3}
        level = min((rc["level"], given), key=lambda x: levels[x]) if given in levels else rc["level"]
        basis = [a["confidence_basis"]] if a.get("confidence_basis") else []
        if given in levels and levels[rc["level"]] < levels[given]:
            basis.append("capped from %s to %s by the structural rule: %s" % (given, rc["level"], "; ".join(rc["rule_reasons"])))
        elif not basis:
            basis.append("structural rule: %s" % "; ".join(rc["rule_reasons"]))
        a["_confidence"] = {"level": level, "agent_level": given or None, "basis": basis, "rule": rc["rule_reasons"]}
    os.makedirs(p.out, exist_ok=True)
    Q, nps = build_quads(A, meta, created)
    trig, nq, jl = serialise(Q)
    val = validate(trig, nq, jl, len(Q))
    val["distinct_publication_iris"]=len(set(nps))
    val["expected_named_graphs"]=4*len(A)
    val["ok"]=val["ok"] and len(set(nps))==len(A) and val["jsonld_named_graphs"]==4*len(A)
    write_text(os.path.join(p.out, "nanopubs.trig"), trig)
    write_text(os.path.join(p.out, "nanopubs.nq"), nq)
    write_json(os.path.join(p.out, "nanopubs.jsonld"), jl)
    si = source_info(meta)
    source_id = si.get("paper_id") or si.get("doi") or meta.get("case_id")
    claims, arows, erows = [], [], []
    for a, npi in zip(A, nps):
        evs = []
        for k, e in enumerate(a["evidence"], 1):
            loc = {"paragraph_id": e["paragraph_id"], "sentence": e.get("sentence"), "char_start": e.get("char_start"),
                   "char_end": e.get("char_end"), "section": e.get("section"), "page": e.get("page"), "figure_table": e.get("figure_table")}
            evs.append({"evidence_id": "%s.e%d" % (a["id"], k), "quote": e.get("exact_text") or e["quote"], "type": e["type"],
                        "verbatim_check": e.get("match"), "location": {k2: v for k2, v in loc.items() if v not in (None, "")}})
            if e.get("_link"):
                evs[-1]["role"] = "body_restatement (whole sentence attached by link_evidence)"
            erows.append([a["id"], "%s.e%d" % (a["id"], k), e["paragraph_id"], e.get("section") or "", e.get("page") or "",
                          e.get("sentence") or "", e.get("char_start"), e.get("char_end"), e["type"], e.get("match"), e.get("exact_text") or e["quote"]])
        first = a["evidence"][0] if a["evidence"] else {}
        rec = {"id": a["id"], "nanopub_uri": npi, "kind": a["claim_type"], "statement": a.get("statement"),
               "subject": a.get("subject"), "predicate": a["predicate"], "predicate_uri": REL + a["predicate"], "object": a.get("object"),
               "qualifiers": a.get("qualifiers") or {}, "polarity": a["polarity"], "modality": a["modality"], "support": a["support"],
               "evidence": evs, "source_id": source_id,
               "location": "; ".join(sorted({"%s %s" % (e["paragraph_id"], e.get("sentence") or "") for e in a["evidence"]})).strip() or "not_found",
               "confidence": a["_confidence"]["level"], "confidence_basis": a["_confidence"]["basis"]}
        if a.get("gloss"):
            rec["gloss"] = a["gloss"]
        if a.get("split_from"):
            rec["split_from"] = a["split_from"]
        if a.get("uncertainty"):
            rec["uncertainty"] = a["uncertainty"]
        claims.append(rec)
        arows.append([a["id"], npi, a.get("statement"), a.get("gloss") or "", a.get("subject"), a["predicate"], a.get("object"),
                      json.dumps(a.get("qualifiers") or {}, ensure_ascii=False), a["polarity"], a["modality"], a["claim_type"],
                      a["_confidence"]["level"], first.get("paragraph_id", ""), first.get("sentence", "")])
    write_text(os.path.join(p.out, "assertions.csv"), _csv(arows, ["id", "nanopub_uri", "statement", "gloss", "subject", "predicate", "object",
                                                                  "qualifiers_json", "polarity", "modality", "claim_type", "confidence",
                                                                  "first_paragraph_id", "first_sentence"]))
    write_text(os.path.join(p.out, "evidence.csv"), _csv(erows, ["assertion_id", "evidence_id", "paragraph_id", "section", "page", "sentence",
                                                                "char_start", "char_end", "evidence_type", "verbatim_check", "exact_source_text"]))
    # uncertainties: agent's + automatic
    unc = []
    seen_u = set()
    for u in (extra.get("uncertainties") or []):
        key = json.dumps(u, ensure_ascii=False, sort_keys=True)
        if key in seen_u:
            continue
        seen_u.add(key)
        unc.append(u if isinstance(u, dict) else {"item": str(u), "type": "agent_note"})
    missing = [k for k in ("title", "authors", "year", "journal", "doi", "version")
               if isinstance(meta["metadata"].get(k), dict) and meta["metadata"][k].get("value") in (None, "")]
    if missing:
        words = {"title": ("title", "题名", "标题"), "authors": ("author", "作者"), "year": ("year", "年份", "年"),
                 "journal": ("journal", "期刊"), "doi": ("doi",), "version": ("version", "版本")}
        agent_txt = " ".join(json.dumps(u, ensure_ascii=False).lower() for u in unc)
        if not all(any(w in agent_txt for w in words[k]) for k in missing):
            unc.append({"item": "source metadata not stated in the supplied material: %s (left null, not guessed; "
                                "see result.source.origins)" % ", ".join(missing),
                        "type": "not_reported", "location": "case.json source block + material.json front matter"})
    for a in A:
        if a["support"] in ("not_found", "not_reported", "unsupported", "no_evidence"):
            unc.append({"item": "%s: %s" % (a["id"], a.get("statement")), "type": "not_found", "note": a.get("uncertainty") or "no supporting passage in the material"})
    for f in [f for f in F if f["code"].startswith("E-")][:30]:  # lint warnings stay in qc_report.json / result.qc_summary
        unc.append({"item": "%s %s: %s" % (f["code"], f["where"], f["msg"]), "type": "qc_error"})
    for n in meta.get("notes") or []:
        unc.append({"item": n, "type": "input_note"})
    # status
    allowed = allowed_status(meta.get("contract"))
    errors = stats.get("errors", 0)
    if not meta.get("n_blocks"):
        st = "input_error"
    elif not A and not errors:
        st = "insufficient_evidence"
    elif final and errors == 0 and not stats.get("required_missing"):
        st = "answered"
    else:
        st = "partial"
    if st not in allowed:
        st = {"answered": "complete", "insufficient_evidence": "cannot_determine"}.get(st, st)
        st = st if st in allowed else allowed[0 if st in ("complete",) else -1]
    if st == "input_error":
        auto = "no readable source text: " + ("; ".join(meta.get("notes") or []) or "no material files")
    elif st == "answered":
        auto = "every evidence span verified verbatim with offsets (0 QC errors); %d heuristic review flags in qc_report.json" % stats.get("warnings", 0)
    else:
        auto = "%d QC errors, %d required paragraphs uncovered, final=%s" % (errors, len(stats.get("required_missing") or []), final)
    reason = um.get("status_reason") or auto
    files = ["README.md", "nanopub_report.md", "nanopub_report.html", "nanopubs.trig", "nanopubs.nq", "nanopubs.jsonld", "assertions.csv", "evidence.csv", "qc_report.json", "result.json"]
    summary = um.get("summary") or ""
    n_ev = sum(len(a["evidence"]) for a in A)
    # counts are generated from the data, never taken from model-written text
    summary = re.sub(r"(?i)\b\d+\s+((?:atomic\s+|single\s+|verifiable\s+|scientific\s+|distinct\s+)*(?:assertions?|claims?|nanopub(?:lication)?s?))\b",
                     lambda m_: "%d %s" % (len(A), m_.group(1)), summary)
    summary = re.sub(r"(\d+)(\s*)条([^，。；;\d]{0,24}?(?:断言|声明|纳米出版物))", lambda m_: "%d%s条%s" % (len(A), m_.group(2), m_.group(3)), summary)
    req_n = stats.get("required_paragraphs") or 0
    gen = ("[自动统计：%d 条断言，%d 个逐字证据片段%s。]" if lang == "zh" else "[Generated counts: %d assertions, %d verbatim evidence spans%s.]") % (
        len(A), n_ev, ((("，必做段落覆盖 %d/%d" if lang == "zh" else ", %d of %d required paragraphs covered") % (
            req_n - len(stats.get("required_missing") or []), req_n)) if req_n else ""))
    summary = (summary.strip() + " " + gen).strip() if summary.strip() else "%d atomic assertions from %s, each bound to verbatim evidence with paragraph/sentence/character offsets. %s" % (
        len(A), si.get("title") or "the supplied paper", gen)
    pred_counts = {}
    for a in A:
        pred_counts[a["predicate"]] = pred_counts.get(a["predicate"], 0) + 1
    def _loc(e):
        L = e["location"]
        bits = [str(L.get("paragraph_id", ""))]
        if L.get("page") not in (None, ""):
            bits.insert(0, "p.%s" % L["page"])
        if L.get("sentence"):
            bits.append(L["sentence"])
        if L.get("char_start") is not None:
            bits.append("chars %s-%s" % (L["char_start"], L["char_end"]))
        if L.get("figure_table"):
            bits.append(str(L["figure_table"]))
        return " ".join(bits)
    readable = []
    for c in claims:
        r = {"id": c["id"], "statement": c["statement"]}
        if c.get("gloss"):
            r["gloss"] = c["gloss"]
        r["triple"] = "%s --%s--> %s" % (c["subject"], c["predicate"], c["object"])
        if c["qualifiers"]:
            r["qualifiers"] = c["qualifiers"]
        r["evidence"] = [{"quote": e["quote"], "locator": _loc(e), "type": e["type"], "verbatim_check": e["verbatim_check"]} for e in c["evidence"]] or "not_found"
        r["modality"] = c["modality"] if c["polarity"] == "positive" else "%s, negative finding" % c["modality"]
        r["confidence"] = "%s (%s)" % (c["confidence"], "; ".join(c["confidence_basis"])[:240])
        readable.append(r)
    m = meta["metadata"]
    source = {k: (m[k]["value"] if isinstance(m.get(k), dict) else None) for k in ("title", "authors_full", "authors", "year", "journal", "doi", "url", "version", "material_version", "license", "paper_id") if k in m}
    source["origins"] = {k: v.get("origin") for k, v in m.items() if isinstance(v, dict)}
    result = {"summary": summary, "source": source, "paper_iri": si["paper_iri"],
              "assertion_count": len(A), "assertions": readable,
              "predicate_counts": pred_counts, "study_conditions": _study_conditions(p, um), "coverage_notes": extra.get("coverage_notes") or [],
              "verification": "every quote is matched to the source text with exact character offsets (%d/%d verbatim); %d QC errors; %d review flags in qc_report.json; RDF re-parsed: %d N-Quads lines, %d malformed" % (
                  stats.get("exact_or_loose", 0) + stats.get("near", 0), stats.get("evidence_items", 0), stats.get("errors", 0), stats.get("warnings", 0),
                  val["nquads_lines"], val["nquads_bad_lines"]),
              "exports": "nanopubs.trig / nanopubs.nq / nanopubs.jsonld (one nanopublication per assertion: Head, assertion, provenance, pubinfo graphs), assertions.csv, evidence.csv, nanopub_report.md/.html, qc_report.json (all in /app/output)",
              "schema": "assertion = statement + subject/predicate/object (controlled vocabulary rel:) + qualifiers + polarity + modality; "
                        "evidence = exact source span (paragraph_id, sentence, char offsets); provenance = paper IRI + metadata with origins."}
    for c in claims:  # keep claims lean: derived URIs live in the RDF exports
        c.pop("predicate_uri", None)
        if c.get("support") == "supported":
            c.pop("support")
    res = {"case_id": meta.get("case_id"), "status": st, "status_reason": reason, "result": result, "claims": claims, "uncertainties": unc}
    keys = meta.get("contract_keys") or []
    for k in keys:
        if k in res:
            continue
        kl = k.lower()
        if re.search(r"assert|claim|nanopub|statement|triple", kl):
            res[k] = claims
        elif re.search(r"evid|quote|anchor|support|locat", kl):
            res[k] = [dict(e, assertion_id=c["id"]) for c in claims for e in c["evidence"]]
        elif re.search(r"prov|source|meta|cit|biblio|ref", kl):
            res[k] = {"source_id": source_id, "paper_iri": si["paper_iri"], "metadata": meta["metadata"]}
        elif re.search(r"uncert|gap|limit|unknown|conflict|issue", kl):
            res[k] = unc
        elif re.search(r"export|file|serial|format|output", kl):
            res[k] = result["exports"]
        elif re.search(r"qc|quality|check|valid|verif", kl):
            res[k] = {"stats": stats, "findings": [f for f in F if f["code"].startswith("E-")][:30], "serialisation_check": val}
        elif re.search(r"log|change|run", kl):
            res[k] = um.get("change_log") or [{"step": "npkit build", "at": created}]
        else:
            res[k] = result
    res["run_status"] = {"stage": "build" if final else "check (partial refresh)", "kit": "npkit %s" % VERSION, "at": created,
                         "seconds_since_init": int(elapsed(p) or 0), "qc_summary": stats, "serialisation_check": val,
                         "human_takeover": "review qc_report.json (rule findings) and uncertainties (content issues); rerun `npkit.py build` after edits"}
    res["change_log"] = um.get("change_log") or extra.get("change_log") or []
    write_json(os.path.join(p.out, "qc_report.json"), {"stats": stats, "findings": F, "serialisation_check": val,
                                                       "rules": "see skill reference/RULES.md (codes E-*, W-*)"})
    write_text(os.path.join(p.out, "nanopub_report.md"), report_md(meta, si, claims, F, stats, unc, val, st, reason, summary, lang))
    write_text(os.path.join(p.out, "nanopub_report.html"), md_to_html(read_text(os.path.join(p.out, "nanopub_report.md"))))
    write_text(p.result, json.dumps(res, ensure_ascii=False, indent=1))
    if final:
        _repro(p, meta, st, len(A))
    return res


def _repro(p, meta, st, n):
    """Copy the agent's inputs to the kit (assertion batches, np_meta.json) next to the outputs, plus a README."""
    import glob
    import shutil
    rd = os.path.join(p.out, "reproducibility")
    os.makedirs(os.path.join(rd, "assertions"), exist_ok=True)
    for f in sorted(glob.glob(os.path.join(p.adir, "*.json"))):
        shutil.copy(f, os.path.join(rd, "assertions", os.path.basename(f)))
    if os.path.exists(p.user_meta):
        shutil.copy(p.user_meta, os.path.join(rd, "np_meta.json"))
    if os.path.exists(p.index):
        shutil.copy(p.index, os.path.join(rd, "source_index.json"))
    write_text(os.path.join(p.out, "README.md"), "\n".join([
        "# Outputs for case %s (npkit %s, status %s, %d assertions)" % (meta.get("case_id"), VERSION, st, n), "",
        "- result.json: output_contract keys + claims (assertion, triple, qualifiers, evidence with paragraph/sentence/char offsets, confidence and basis) + uncertainties",
        "- nanopub_report.md / .html: human-readable tables (metadata with origins, assertions, evidence, confidence basis, uncertainties)",
        "- nanopubs.trig / nanopubs.nq / nanopubs.jsonld: the same quads; one nanopublication (Head, assertion, provenance, pubinfo graphs) per assertion",
        "- assertions.csv, evidence.csv: flat tables; qc_report.json: every rule finding (codes in the skill's reference/RULES.md)",
        "- reproducibility/: the assertion batches and np_meta.json given to the kit; rerun: `python3 npkit.py --input <case dir> --work <dir with assertions/> --out <dir> init && ... build`",
        "- Check an evidence span by hand: char_start/char_end index the block text in reproducibility/source_index.json (the material paragraph with leading/trailing whitespace stripped; PDF blocks are rebuilt from pdftotext).", ""]))


def report_md(meta, si, claims, F, stats, unc, val, st, reason, summary, lang):
    zh = lang == "zh"
    L = ["# %s: %s" % ("纳米出版物断言报告" if zh else "Nanopublication assertion report", meta.get("case_id")), "",
         "- %s: **%s** (%s)" % ("状态" if zh else "status", st, reason),
         "- %s: %s" % ("摘要" if zh else "summary", summary),
         "- %s: %d; %s: %d (%s %d); QC errors %d, warnings %d" % ("断言数" if zh else "assertions", stats["assertions"], "证据片段" if zh else "evidence items",
                                                              stats["evidence_items"], "逐字核验通过" if zh else "verbatim-verified", stats["exact_or_loose"] + stats["near"],
                                                              stats["errors"], stats["warnings"]),
         "- %s: N-Quads %d lines, %d malformed; rdflib: %s" % ("序列化校验" if zh else "serialisation check", val["nquads_lines"], val["nquads_bad_lines"], val["rdflib"]), "",
         "## %s" % ("来源元数据（每项注明出处；null = 材料未报告）" if zh else "Source metadata (origin of each value; null = not reported)"), "",
         "| field | value | origin |", "|---|---|---|"]
    for k, v in meta["metadata"].items():
        if isinstance(v, dict):
            L.append("| %s | %s | %s |" % (k, _md_cell(json.dumps(v.get("value"), ensure_ascii=False)[:300]), _md_cell(v.get("origin"))))
    L += ["", "## %s" % ("断言（主体—关系—客体，限定条件，模态，置信度）" if zh else "Assertions (subject - relation - object, qualifiers, modality, confidence)"), "",
          "| id | statement | subject | predicate | object | qualifiers | modality | confidence | location |", "|---|---|---|---|---|---|---|---|---|"]
    for c in claims:
        st_ = (c["statement"] or "") + ((" / " + str(c["gloss"])) if c.get("gloss") else "")
        L.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s |" % tuple(_md_cell(x) for x in (
            c["id"], st_, c["subject"], c["predicate"], c["object"], json.dumps(c["qualifiers"], ensure_ascii=False) if c["qualifiers"] else "",
            "%s/%s" % (c["polarity"], c["modality"]), c["confidence"], c["location"])))
    L += ["", "## %s" % ("证据（原文逐字片段与位置）" if zh else "Evidence (exact source spans and locations)"), "",
          "| evidence | type | paragraph | sentence | chars | check | quote |", "|---|---|---|---|---|---|---|"]
    for c in claims:
        for e in c["evidence"]:
            loc = e["location"]
            L.append("| %s | %s | %s | %s | %s-%s | %s | %s |" % tuple(_md_cell(x) for x in (
                e["evidence_id"], e["type"], loc.get("paragraph_id"), loc.get("sentence", ""), loc.get("char_start", ""), loc.get("char_end", ""),
                e["verbatim_check"], e["quote"])))
    L += ["", "## %s" % ("置信度依据" if zh else "Confidence basis"), ""]
    for c in claims:
        L.append("- %s: %s - %s" % (c["id"], c["confidence"], "; ".join(c["confidence_basis"])))
    L += ["", "## %s" % ("不确定项、未报告与人工复核" if zh else "Uncertainties, not reported, human review"), ""]
    L += ["- [%s] %s%s" % (u.get("type", ""), u.get("item", ""), (" (" + str(u.get("note") or u.get("location")) + ")") if (u.get("note") or u.get("location")) else "") for u in unc] or ["- none"]
    L += ["", "## %s" % ("质量检查规则" if zh else "Quality checks"), "",
          "Verbatim span + char offsets (E-QUOTE/W-QUOTE-NEAR), paragraph id (E-PARA), vocabulary (E-PREDICATE), numbers in quote (E-NUM/W-NUM-QUOTE), "
          "atomicity (W-COMPOUND), hedge kept (W-HEDGE), negation (W-NEGATION), causal vs associative (W-CAUSAL), secondary citation (W-SECONDARY), "
          "support overlap (W-SUPPORT), subject present (W-SUBJECT), duplicates (W-DUPLICATE), required scope (W-SCOPE). Open findings: %d." % (
              stats["errors"] + stats["warnings"]), "",
          "## %s" % ("文件与解析方式" if zh else "Files and how to parse them"), "",
          "- `nanopubs.trig` (TriG, one Head/assertion/provenance/pubinfo graph set per assertion), `nanopubs.nq` (N-Quads, same quads), "
          "`nanopubs.jsonld` (JSON-LD named graphs): e.g. `rdflib.Dataset().parse('nanopubs.trig', format='trig')`.",
          "- `assertions.csv`, `evidence.csv`: flat tables (pandas.read_csv). `qc_report.json`: every finding with its rule code.",
          "- Temporary nanopub URIs use `http://purl.org/nanopub/temp/` (not yet published or signed); publish/sign with nanopub tooling before use as trusty URIs."]
    return "\n".join(L) + "\n"


def md_to_html(md):
    out, in_table = ["<!doctype html><html><head><meta charset='utf-8'><title>Nanopublication report</title><style>"
                     "body{font-family:sans-serif;max-width:1200px;margin:2em auto;line-height:1.4}table{border-collapse:collapse;font-size:13px}"
                     "td,th{border:1px solid #bbb;padding:3px 6px;vertical-align:top}</style></head><body>"], False
    for line in md.splitlines():
        if line.startswith("|"):
            cells = [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", line.strip())[1:-1]]
            if all(re.fullmatch(r"-+", c) for c in cells):
                continue
            if not in_table:
                out.append("<table>")
                in_table = True
                out.append("<tr>" + "".join("<th>%s</th>" % html.escape(c) for c in cells) + "</tr>")
            else:
                out.append("<tr>" + "".join("<td>%s</td>" % html.escape(c) for c in cells) + "</tr>")
            continue
        if in_table:
            out.append("</table>")
            in_table = False
        if line.startswith("#"):
            n = len(line) - len(line.lstrip("#"))
            out.append("<h%d>%s</h%d>" % (n, html.escape(line[n:].strip()), n))
        elif line.startswith("- "):
            out.append("<li>%s</li>" % html.escape(line[2:]))
        elif line.strip():
            out.append("<p>%s</p>" % html.escape(line))
    if in_table:
        out.append("</table>")
    return "\n".join(out) + "</body></html>\n"


def _fallback(p, A, F, stats, exc):
    meta = json.load(open(p.meta, encoding="utf-8")) if os.path.exists(p.meta) else {}
    claims = [{"id": a.get("id"), "kind": a.get("claim_type"), "statement": a.get("statement"), "subject": a.get("subject"),
               "predicate": a.get("predicate"), "object": a.get("object"),
               "evidence": [{"quote": e.get("exact_text") or e.get("quote"), "paragraph_id": e.get("paragraph_id"),
                             "char_start": e.get("char_start"), "char_end": e.get("char_end")} for e in a.get("evidence") or []],
               "source_id": (meta.get("metadata", {}).get("paper_id") or {}).get("value"),
               "location": "; ".join(e.get("paragraph_id") or "" for e in a.get("evidence") or [])} for a in A]
    res = {"case_id": meta.get("case_id"), "status": "partial", "status_reason": "export failed: %s" % exc,
           "result": {"source_metadata": meta.get("metadata"), "qc_summary": stats, "serialisation_check": {"nquads_lines": 0, "nquads_bad_lines": 0, "rdflib": "export failed"}},
           "claims": claims, "uncertainties": [{"item": "kit export failed (%s); claims written without RDF exports" % exc, "type": "run_error"}]}
    for k in meta.get("contract_keys") or []:
        res.setdefault(k, res["result"])
    write_json(p.result, res)
    return res


def cmd_build(a):
    from np_check import check_all, print_findings
    p = Paths(a)
    A, F, stats, extra = check_all(p)
    write_json(os.path.join(p.np, "qc.json"), {"stats": stats, "findings": F})
    try:
        res = export_all(p, A, F, stats, extra, final=True)
    except Exception as exc:  # never leave the skeleton: write a minimal valid result
        import traceback
        traceback.print_exc(limit=2)
        res = _fallback(p, A, F, stats, exc)
    print_findings(F, stats, limit=15)
    v = res.get("run_status", {}).get("serialisation_check") or res["result"].get("serialisation_check")
    print("BUILD status=%s | %d nanopubs | N-Quads %d lines (%d malformed) | rdflib: %s" % (
        res["status"], len(A), v["nquads_lines"], v["nquads_bad_lines"], v["rdflib"]))
    print("WROTE %s/{result.json, nanopub_report.md/.html, nanopubs.trig/.nq/.jsonld, assertions.csv, evidence.csv, qc_report.json}" % p.out)
    if res["status"] != "answered" and stats["errors"]:
        print("Fix the ERRORs above (write a corrected batch with the same ids) and run build again.")
