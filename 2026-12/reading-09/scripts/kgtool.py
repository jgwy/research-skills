#!/usr/bin/env python3
"""kgtool: evidence-bound multi-paper literature knowledge graph (init -> agent writes graph spec -> build).

  python3 kgtool.py init  [--case /input/case.json]      ingest, digests, term hints, early result.json
  python3 kgtool.py build [--case ...]                    verify, align, query, export, render, result.json
  python3 kgtool.py query "<expression>"                  ad-hoc query on the last build
  python3 kgtool.py selftest                              run on the bundled synthetic example
"""
import argparse, glob, json, os, re, shutil, sys, time

sys.dont_write_bytecode = True

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from kg_io import (WORK, OUT, Registry, atomic_write, find_case, has_cjk, ingest, load_case, norm, read_json, write_json)  # noqa: E402
from kg_spec import parse  # noqa: E402
from kg_check import Checker, build_graph, STAT_RE  # noqa: E402
from kg_query import Engine  # noqa: E402
import kg_export as X  # noqa: E402

VERSION = "1.4.0"
T0 = time.time()


def contract(case):
    oc = case.get("output_contract")
    if isinstance(oc, dict):
        return oc
    if isinstance(oc, list):
        return {str(k): "" for k in oc}
    return {"case_id": "", "status": "", "result": "", "claims": "", "uncertainties": ""}


def status_value(desc, internal):
    """Map complete/partial/failed onto the contract's own enumeration when it has one."""
    opts = [o.strip() for o in re.split(r"[|/,，、]", re.split(r"[，,;；(（]\s*(?:附|with)", str(desc))[0]) if re.fullmatch(r"[A-Za-z_\-]+", o.strip())]
    pref = {"complete": ["answered", "success", "succeeded", "complete", "completed", "ok", "done"],
            "partial": ["partial", "partially_completed", "partial_success"],
            "failed": ["insufficient_evidence", "cannot_determine", "failed", "input_error", "refused"]}[internal]
    for p in pref:
        if p in [o.lower() for o in opts]:
            return next(o for o in opts if o.lower() == p)
    return {"complete": "answered", "partial": "partial", "failed": "insufficient_evidence"}[internal] if not opts else (opts[0] if internal == "complete" else opts[min(1, len(opts) - 1)])


def skeleton(case, note):
    oc = contract(case)
    r = {k: None for k in oc}
    r["case_id"] = case.get("case_id", "")
    for k, d in oc.items():
        if "status" in k.lower():
            r[k] = status_value(d, "partial")
    r["kg_run"] = {"state": "in_progress", "note": note, "skill": "literature-kg-evidence " + VERSION}
    return r


# ------------------------------------------------------------------ init

def chunks(lines, limit=7000):
    """Split complete text into bounded UTF-8 chunks without dropping characters."""
    out, cur = [], ""
    for ln in lines:
        if len((cur + ln).encode("utf-8")) > limit and cur:
            out.append(cur)
            cur = ""
        while len(ln.encode("utf-8")) > limit:
            head = ln.encode("utf-8")[:limit].decode("utf-8", "ignore")
            out.append(head)
            ln = ln[len(head):]
        cur += ln
    if cur:
        out.append(cur)
    return out


ABBR_RE = re.compile(r"([A-Za-z][A-Za-z\-]+(?:\s+[A-Za-z][A-Za-z\-]+){0,6})\s*\(([A-Za-z][A-Za-z0-9/\-]{1,11})\)")


def term_hints(sources, units):
    """Abbreviation definitions per paper and terms shared by papers (alignment candidates)."""
    per = {}
    for s in sources:
        S = s["alias"]
        d = {}
        for u in units:
            if u["S"] != S:
                continue
            for m in ABBR_RE.finditer(u["text"]):
                ab = m.group(2)
                words = m.group(1).split()
                caps = [c for c in ab if c.isalpha()]
                long = " ".join(words[-max(1, min(len(words), len(caps))):])
                d.setdefault(ab, (long, u["pid"]))
        per[S] = d
    shared = []
    al = [s["alias"] for s in sources]
    if len(al) >= 2:
        for ab in sorted(set(per[al[0]]) & set().union(*[set(per[x]) for x in al[1:]])):
            shared.append((ab, [(x, per[x][ab]) for x in al if ab in per[x]]))
        # frequent content words shared (capitalised or technical tokens)
    toks = {}
    for s in sources:
        txt = " ".join(u["text"] for u in units if u["S"] == s["alias"])
        toks[s["alias"]] = set(re.findall(r"\b[A-Za-z]*[A-Z][a-z]*[A-Z0-9][A-Za-z0-9\-/]*\b|\b[a-z]{3,}(?:-[a-z]{2,})+\b", txt))
    common = sorted(set.intersection(*toks.values())) if len(toks) >= 2 else []
    return per, shared, common


def cmd_init(a):
    os.makedirs(WORK, exist_ok=True)
    os.makedirs(OUT, exist_ok=True)
    cp = find_case(a.case)
    case, err = load_case(cp) if cp else ({}, "no case.json found under /input")
    if os.path.exists(os.path.join(OUT, "result.json")) is False or a.force:
        write_json(os.path.join(OUT, "result.json"), skeleton(case, "init done; graph not built yet"))
    sources, units, rep = ingest(cp)
    if err:
        rep["problems"].insert(0, err)
    for s in sources:
        s.pop("_xml_text", None)
    write_json(os.path.join(WORK, "sources.json"), sources)
    write_json(os.path.join(WORK, "units.json"), units)
    write_json(os.path.join(WORK, "ingest_report.json"), rep)
    for f in glob.glob(os.path.join(WORK, "digest_*.md")):
        os.remove(f)
    digests = []
    for s in sources:
        lines = ["# %s = %s (%s) doi:%s\n# %s\n\n" % (s["alias"], s["source_id"], s.get("role") or "-", s.get("doi") or "-", (s.get("title") or "")[:160])]
        for u in units:
            if u["S"] != s["alias"]:
                continue
            sec = (" §" + u["section"][:50]) if u["section"] else ""
            kind = "" if u["kind"] in ("paragraph", "") else " (%s)" % u["kind"]
            lines.append("[%s %s]%s%s\n%s\n\n" % (s["alias"], u["pid"], sec, kind, u["text"].strip()))
        for i, c in enumerate(chunks(lines), 1):
            p = os.path.join(WORK, "digest_%s_%02d.md" % (s["alias"], i))
            atomic_write(p, c)
            digests.append((p, len(c)))
    per, shared, common = term_hints(sources, units)
    th = ["# Term hints (machine-extracted; verify before use)\n"]
    for S, d in per.items():
        th.append("\n## %s abbreviations defined in the text\n" % S)
        th += ["- %s = %s @%s\n" % (ab, lf, pid) for ab, (lf, pid) in sorted(d.items())]
    th.append("\n## Abbreviations defined in more than one paper (alignment candidates)\n")
    th += ["- %s: %s\n" % (ab, "; ".join("%s %s @%s" % (S, lf, pid) for S, (lf, pid) in lst)) for ab, lst in shared]
    th.append("\n## Technical tokens occurring in every paper (candidates only; same word != same object)\n")
    th.append(", ".join(common[:150]) + "\n")
    atomic_write(os.path.join(WORK, "terms.md"), "".join(th))
    case_chunks = []
    for i, text in enumerate(chunks(json.dumps(case, ensure_ascii=False, indent=2).splitlines(True)), 1):
        path = os.path.join(WORK, "case_%02d.md" % i)
        atomic_write(path, text)
        case_chunks.append(path)
    print("FULL CASE (separate reads):", ", ".join(case_chunks))
    instr = case.get("task_instruction") or case.get("instruction") or case.get("task") or ""
    print("== kgtool %s init  case_id=%s  (%.0fs)" % (VERSION, case.get("case_id", "?"), time.time() - T0))
    print("contract keys:", ", ".join(contract(case)))
    print("instruction:", (instr if isinstance(instr, str) else json.dumps(instr, ensure_ascii=False))[:2500])
    extra = {k: v for k, v in case.items() if k not in ("task_instruction", "output_contract", "case_id", "source") and not isinstance(v, (int, float))}
    if extra:
        print("other case fields:", json.dumps(extra, ensure_ascii=False)[:1500])
    print("\nSOURCES (cite as S1:<paragraph_id>; entity ids start with the alias):")
    for s in sources:
        print("  %s  source_id=%s role=%s doi=%s units=%d xml=%s\n      title=%s\n      authors=%s" % (
            s["alias"], s["source_id"], s.get("role") or "-", s.get("doi") or "-", s["n_units"], s.get("xml_file", "-"),
            (s.get("title") or "")[:150], ", ".join(map(str, s.get("authors") or []))[:200]))
    for p in rep["problems"]:
        print("PROBLEM:", p)
    for p in rep["notes"]:
        print("note:", p)
    print("\nshared abbreviations:", "; ".join("%s(%s)" % (ab, ",".join(S for S, _ in lst)) for ab, lst in shared[:30]) or "none")
    print("DIGESTS (one file per tool output; parallel reads are supported):")
    for p, n in digests:
        print("  %s  %d chars" % (p, n))
    print("also: %s/terms.md (abbreviations per paper + shared tokens)" % WORK)
    print("NEXT (one write per response, no drafting in reasoning): /app/work/graph.kg.md (S1 entities+relations), "
          "graph.kg.part01.md (S2), graph.kg.part02.md (alignment + cross-paper relations), graph.kg.part03.md "
          "(queries, gaps, confirm, notes); then: python3 %s build" % os.path.abspath(__file__))


# ------------------------------------------------------------------ build

def combine():
    wd = os.path.dirname(WORK)
    parts = [os.path.join(wd, "graph.kg.md")] + sorted(glob.glob(os.path.join(wd, "graph.kg.part*.md")))
    txt, used = "", []
    for p in parts:
        if os.path.isfile(p):
            txt += "\n" + open(p, encoding="utf-8").read() + "\n"
            used.append(p)
    return txt, used


def add_paper_nodes(chk, sources, reg):
    """Paper and researcher nodes from the corpus manifest (provenance: manifest, not a paragraph)."""
    added = []
    for s in sources:
        S = s["alias"]
        pid = S + ".paper"
        if pid in chk.ents:
            continue
        ev = [{"source": S, "source_id": s["source_id"], "paragraph_id": "corpus-manifest", "quote": "doi %s; %s" % (s.get("doi") or "-", (s.get("title") or "")[:160]),
               "match": "manifest"}]
        chk.ents[pid] = {"id": pid, "source": S, "type": "Paper", "name": (s.get("title") or s["source_id"])[:120], "aliases": [s.get("doi") or ""],
                         "surface_found": [], "basis": "F", "voice": "manifest", "evidence": ev, "value": "", "note": "", "line": 0}
        added.append(pid)
        for k, au in enumerate([a for a in (s.get("authors") or []) if isinstance(a, str)][:12], 1):
            aid = "%s.au%d" % (S, k)
            chk.ents[aid] = {"id": aid, "source": S, "type": "Researcher", "name": au, "aliases": [], "surface_found": [], "basis": "F",
                             "voice": "manifest", "evidence": [dict(ev[0], quote="author: " + au)], "value": "", "note": "", "line": 0}
            chk.rels.append({"id": "M%s%d" % (S, k), "src": pid, "dst": aid, "type": "authored_by", "symmetric": False, "cond": "", "basis": "F",
                             "voice": "manifest", "strength": "metadata", "reason": "", "cross_paper": False, "source": S,
                             "evidence": [dict(ev[0], quote="author: " + au)], "note": "", "line": 0})
    # same researcher name in two manifests: report, never merge on name alone
    people = {}
    for e in chk.ents.values():
        if e["type"] == "Researcher":
            people.setdefault(norm(e["name"]), []).append(e["id"])
    for nm, ids in people.items():
        if len({i.split(".")[0] for i in ids}) > 1:
            chk.candidates.append({"ids": ids, "why": "same researcher name in two manifests (name only; affiliation not checked, not merged)", "types": ["Researcher"]})
    return added


def coverage(chk, sources, reg, units):
    cited = {(x["source"], x["paragraph_id"]) for e in chk.ents.values() for x in e["evidence"]}
    cited |= {(x["source"], x["paragraph_id"]) for r in chk.rels for x in r["evidence"]}
    cov, hints = {}, []
    for s in sources:
        S = s["alias"]
        us = [u for u in units if u["S"] == S]
        c = [u for u in us if (S, u["pid"]) in cited]
        cov[S] = {"paragraphs": len(us), "cited": len(c), "share": round(len(c) / max(1, len(us)), 3)}
        for u in us:
            if (S, u["pid"]) not in cited and STAT_RE.search(u["text"]) and re.search(r"result|finding|table|abstract|conclu|结果|结论", (u["section"] + " " + u["kind"]).lower()):
                hints.append("%s:%s %s" % (S, u["pid"], u["text"][:110].replace("\n", " ")))
    return cov, hints


def incremental(G, sources):
    if len(sources) < 2:
        return {"note": "single source: no incremental step"}
    base = sources[0]["alias"]
    v1_nodes = [n for n in sci_nodes(G) if base in n["sources"]]
    v1_edges = [e for e in sci_edges(G) if e["source"] == base]
    log = {"base": base, "v1": {"nodes": len(v1_nodes), "edges": len(v1_edges)},
           "v2": {"nodes": len(sci_nodes(G)), "edges": len(sci_edges(G))}, "counts": "science nodes/edges; author metadata excluded", "ids_preserved": True, "steps": []}
    for s in sources[1:]:
        S = s["alias"]
        new = [n["id"] for n in sci_nodes(G) if n["sources"] == [S]]
        merged = [{"node": n["id"], "new_members": [m for m in n["members"] if m.startswith(S + ".")]}
                  for n in G["nodes"].values() if S in n["sources"] and len(n["sources"]) > 1]
        kept = [e for e in G["edges"] if e["type"] in ("distinct_from", "related_to") and S in e["source"]]
        confl = [e["id"] for e in G["edges"] if e["type"] == "contradicts" and S in e["source"]]
        log["steps"].append({"added_paper": S, "source_id": s["source_id"], "new_nodes": len(new), "new_node_ids": new[:80],
                             "merged_into_existing": merged, "kept_separate_or_related": [[e["src"], e["type"], e["dst"], e.get("reason", "")] for e in kept],
                             "new_edges": sum(1 for e in sci_edges(G) if S in e["source"].split("+")), "conflict_edges": confl})
    # stable ids: every v1 node id still exists with the same id
    log["ids_preserved"] = all(n["id"] in G["nodes"] for n in v1_nodes)
    return log


def default_queries(spec, sources):
    qs = list(spec["queries"])
    have = {q["expr"].split()[0].lower() if q["expr"] else "" for q in qs}
    auto = []
    if "shared" not in have:
        auto.append({"id": "QA1", "question": "Which concepts are supported by more than one paper (merged nodes)?", "expr": "shared", "auto": True})
    if "conflicts" not in have:
        auto.append({"id": "QA2", "question": "Which relations conflict, and which same-name objects were kept apart?", "expr": "conflicts", "auto": True})
    if len(sources) > 1 and "added" not in have:
        auto.append({"id": "QA3", "question": "What did the second paper add to the graph (incremental update)?", "expr": "added " + sources[1]["alias"], "auto": True})
    return qs + auto


def pick(oc, *words):
    for k in oc:
        if any(w in k.lower() for w in words):
            return k
    return None


def cmd_build(a):
    os.makedirs(OUT, exist_ok=True)
    cp = find_case(a.case)
    case, _ = load_case(cp) if cp else ({}, None)
    sources, units, rep = ingest(cp)
    reg = Registry(sources, units)
    txt, used = combine()
    if not used:
        print("ERROR: /app/work/graph.kg.md not found; write it first (see SKILL.md)")
        sys.exit(1)
    spec = parse(txt)
    chk = Checker(spec, reg).run()
    add_paper_nodes(chk, sources, reg)
    G = build_graph(chk, sources)
    eng = Engine(G, chk.gaps, sources, chk.align)
    queries = [eng.run(q) for q in default_queries(spec, sources)]
    upd = incremental(G, sources)
    cov, hints = coverage(chk, sources, reg, units)
    errors = [f for f in chk.findings if f["severity"] == "ERROR"]
    warns = [f for f in chk.findings if f["severity"] == "WARN"]
    title = spec["header"].get("title") or "Literature knowledge graph"
    lang = spec["header"].get("language") or ("zh" if has_cjk(case.get("task_instruction", "")) else "en")
    kgdir = os.path.join(OUT, "kg")
    os.makedirs(kgdir, exist_ok=True)
    meta = {"title": title, "case_id": case.get("case_id", ""), "skill": "literature-kg-evidence " + VERSION,
            "sources": [{k: s.get(k) for k in ("alias", "source_id", "role", "doi", "title", "license", "sha256", "xml_file")} for s in sources],
            "built_at_s": round(time.time() - T0, 1)}
    gj = X.to_json(G, meta)
    write_json(os.path.join(kgdir, "graph.json"), gj)
    nodes_csv, edges_csv, ev_csv, al_csv = X.tables(G, chk.align + [dict(op="candidate-unreviewed", ids=c["ids"], why=c["why"]) for c in chk.candidates], sources)
    for name, body in (("nodes.csv", nodes_csv), ("edges.csv", edges_csv), ("evidence.csv", ev_csv), ("alignment.csv", al_csv),
                       ("graph.graphml", X.graphml(G)), ("graph.ttl", X.turtle(G, sources)), ("graph.cypher", X.cypher(G)),
                       ("graph.mmd", X.mermaid(G)), ("graph.html", X.html_viewer(G, queries, title))):
        atomic_write(os.path.join(kgdir, name), body)
    write_json(os.path.join(kgdir, "queries.json"), queries)
    write_json(os.path.join(kgdir, "update_log.json"), upd)
    v1 = {"nodes": [n for n in gj["nodes"] if sources and sources[0]["alias"] in n["sources"]],
          "edges": [e for e in gj["edges"] if sources and e["source"] == sources[0]["alias"]]}
    write_json(os.path.join(kgdir, "graph_v1_%s.json" % (sources[0]["alias"] if sources else "S1")), v1)
    made, rlog = X.render(X.dot(G, title), kgdir, "graph", G, title)
    for fn in used:
        shutil.copy(fn, os.path.join(kgdir, os.path.basename(fn)))
    internal = "complete" if not errors and len(G["nodes"]) > 3 and queries else ("partial" if G["nodes"] else "failed")
    checks = {
        "evidence_verified": sum(1 for n in list(chk.ents.values()) + chk.rels for x in n["evidence"] if x["match"] in ("exact", "ellipsis", "formula-tolerant", "fuzzy", "manifest", "publisher-xml", "ref-only")),
        "evidence_with_verbatim_quote": sum(1 for n in list(chk.ents.values()) + chk.rels for x in n["evidence"] if x["match"] in ("exact", "ellipsis", "formula-tolerant", "fuzzy")),
        "evidence_items": sum(len(n["evidence"]) for n in chk.ents.values()) + sum(len(r["evidence"]) for r in chk.rels),
        "errors": len(errors), "warnings": len(warns), "auto_repairs": chk.repairs,
        "entities_with_surface_form_in_paper": sum(1 for e in chk.ents.values() if e["surface_found"]),
        "cross_paper_edges": sum(1 for e in G["edges"] if e.get("cross_paper")),
        "queries_executed": len(queries), "queries_with_result": sum(1 for q in queries if q["status"] == "answered"),
        "unreviewed_alignment_candidates": len(chk.candidates), "render": made, "render_log": rlog, "coverage": cov,
    }
    write_json(os.path.join(WORK, "build_state.json"), {"checks": checks, "findings": chk.findings})
    result = make_result(case, sources, G, chk, queries, upd, checks, internal, title, made)
    report = make_report(case, sources, G, chk, queries, upd, checks, internal, title, made, lang)
    atomic_write(os.path.join(OUT, "kg_report.md"), report)
    shrink(result)
    result["deliverable_files"] = sorted(os.path.relpath(p, OUT) for p in glob.glob(os.path.join(OUT, "**", "*"), recursive=True) if os.path.isfile(p))
    atomic_write(os.path.join(OUT, "result.json"), json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    print("== build %s: nodes=%d edges=%d (author metadata excluded; quote these totals) merged=%d cross-paper-edges=%d queries=%d (answered %d) errors=%d warnings=%d (%.0fs)" % (
        internal, len(sci_nodes(G)), len(sci_edges(G)), sum(1 for n in sci_nodes(G) if n["merged"]), checks["cross_paper_edges"],
        len(queries), checks["queries_with_result"], len(errors), len(warns), time.time() - T0))
    for f in errors[:40]:
        print("ERROR %s: %s" % (f["where"], f["msg"]))
    for f in warns[:25]:
        print("WARN %s: %s" % (f["where"], f["msg"]))
    if len(warns) > 25:
        print("... %d more WARN in /app/work/kg/build_state.json" % (len(warns) - 25))
    for r in chk.repairs[:10]:
        print("REPAIRED", r)
    for q in queries:
        print("QUERY %s [%s] %s -> %d nodes, %d edges%s" % (q["id"], q["status"], q["expr"], len(q["nodes"]), len(q["edges"]),
              ("  WARN " + q["scope_warning"]) if q.get("scope_warning") else ""))
    print("coverage:", json.dumps(cov))
    for h in hints[:12]:
        print("UNCITED result paragraph:", h)
    print("render:", ", ".join(sorted(made)) or "none", "|", "; ".join(rlog)[:300])
    print("STATUS=%s -> /app/output/result.json, kg_report.md, kg/*" % internal)


def ev_out(xs, n=3, qlen=170):
    return [{"source_id": x["source_id"], "paper": x["source"], "paragraph_id": x["paragraph_id"], "quote": (x.get("quote") or ""),
             "verification": x["match"]} for x in xs]


def make_result(case, sources, G, chk, queries, upd, checks, internal, title, made):
    oc = contract(case)
    def ev1(x, qlen=100):
        return {"source_id": x["source_id"], "paragraph_id": x["paragraph_id"], "quote": (x.get("quote") or ""), "check": x["match"]}

    def stmt(e):
        return "%s -%s-> %s%s" % (G["nodes"][e["src"]]["name"], e["type"], G["nodes"][e["dst"]]["name"],
                                  (" [%s]" % e["cond"]) if e.get("cond") else "")
    nodes = [{"id": n["id"], "type": n["type"], "name": n["name"], "aliases": n["aliases"][:3], "papers": n["sources"],
              "members": n["members"] if n["merged"] else [], "voice": n["voice"],
              "evidence": [ev1(x, 90) for x in n["evidence"]]} for n in G["nodes"].values() if n["type"] != "Researcher"]
    edges = [{"id": e["id"], "statement": stmt(e), "source_node": e["src"], "relation": e["type"], "target_node": e["dst"],
              "paper": e["source"], "strength": e["strength"], "reason": e.get("reason", ""),
              "evidence": [ev1(x, 90) for x in e["evidence"]]} for e in G["edges"] if e["strength"] != "metadata"]
    align = [{"decision": a["op"], "entities": a["ids"], "reason": a["reason"], "evidence": ev_out(a["evidence"], 2)} for a in chk.align]
    align += [{"decision": "unreviewed-candidate", "entities": c["ids"], "reason": c["why"]} for c in chk.candidates]
    def qanswer(q):
        if q["status"] != "answered":
            return q["note"][:300]
        if q["edges"]:
            parts = ["%s -%s-> %s%s (%s, %s:%s%s)" % (e["src_name"], e["type"], e["dst_name"], (" [" + e["cond"] + "]") if e["cond"] else "",
                     e["source"], e["evidence"][0]["source_id"] if e["evidence"] else "-", e["evidence"][0]["paragraph_id"] if e["evidence"] else "-",
                     "" if e["strength"].startswith("direct") else "; " + e["strength"]) for e in q["edges"][:10]]
            return "; ".join(parts) + (" (+%d more)" % (len(q["edges"]) - 10) if len(q["edges"]) > 10 else "")
        return "; ".join("%s (%s)" % (n["name"], "+".join(n["sources"])) for n in q["nodes"][:12])
    qs = [{"id": q["id"], "question": q["question"], "query": q["expr"], "status": q["status"], "answer": qanswer(q), "note": q["note"][:1500],
           "result_nodes": ["%s %s (%s)" % (n["id"], n["name"], "+".join(n["sources"])) for n in q["nodes"]][:15],
           "result_edges": [{"edge": e["id"], "statement": "%s -%s-> %s" % (e["src_name"], e["type"], e["dst_name"]), "conditions": e["cond"],
                             "paper": e["source"], "strength": e["strength"], "evidence": [ev1(x) for x in e["evidence"]]} for e in q["edges"]][:8],
           "result_edges_total": len(q["edges"]), "papers_in_result": sorted({p for e in q["edges"] for p in e["source"].split("+")} | {p for n in q["nodes"] for p in n["sources"]}),
           "scope_warning": q.get("scope_warning", ""),
           "undetermined": q["undetermined"][:10]} for q in queries]
    unc = [{"kind": g["kind"], "text": g["text"], "evidence": ev_out(g["evidence"], 3)} for g in chk.gaps]
    unc += [{"kind": "unreviewed_alignment", "text": "%s ~ %s: %s" % (c["ids"][0], c["ids"][1], c["why"])} for c in chk.candidates]
    unc += [{"kind": "validation_" + f["severity"].lower(), "text": "%s: %s" % (f["where"], f["msg"])} for f in chk.findings if f["severity"] == "ERROR"]
    unc += [{"kind": "inferred_or_hedged_edge", "text": "%s %s %s (%s)" % (e["src"], e["type"], e["dst"], e["strength"])}
            for e in G["edges"] if e["strength"] in ("inferred", "hedged", "secondary-report", "source-conflict")][:30]
    unc += [{"kind": "confirm", "text": c["text"]} for c in chk.spec["confirm"]]
    claims = []
    claim_rels = {"increases", "decreases", "no_effect", "no_significant_effect", "no_significant_difference", "no_detected_association", "outperforms", "underperforms", "associated_with", "causes", "affects", "predicts",
                  "supports", "contradicts", "consistent_with", "compared_with", "limits", "produces", "reports"}
    for e in G["edges"]:
        if e["strength"] == "metadata" or e["type"] not in claim_rels:
            continue
        claims.append({"kind": "relation:" + e["type"], "claim": "%s -%s-> %s%s" % (G["nodes"][e["src"]]["name"], e["type"], G["nodes"][e["dst"]]["name"],
                       (" [%s]" % e["cond"]) if e.get("cond") else ""), "source_id": ",".join(x["source_id"] for x in e["evidence"]),
                       "location": ",".join(x["paragraph_id"] for x in e["evidence"]), "evidence": [ev1(x, 110) for x in e["evidence"]],
                       "strength": e["strength"], "paper": e["source"]})
    for n in G["nodes"].values():
        if n["type"] in ("Finding", "Conclusion", "Limitation") and n["evidence"]:
            claims.append({"kind": "entity:" + n["type"], "claim": n["name"], "source_id": n["evidence"][0]["source_id"],
                           "location": n["evidence"][0]["paragraph_id"], "evidence": [ev1(x, 110) for x in n["evidence"]], "strength": "inferred" if n.get("basis") == "I" else "secondary-report" if n.get("voice") == "cited" else "source-summary" if n.get("basis") == "S" else "direct", "paper": ",".join(n["sources"])})
    status_reason = {"complete": "graph built; source locations and structural checks passed; semantic support follows the recorded curator judgments", "partial": "graph built with %d unresolved validation error(s)" % checks["errors"],
                     "failed": "no graph could be built"}[internal]
    summary = {"title": title, "files": {"graph_json": "kg/graph.json", "nodes_csv": "kg/nodes.csv", "edges_csv": "kg/edges.csv",
               "evidence_csv": "kg/evidence.csv", "alignment_csv": "kg/alignment.csv", "graphml": "kg/graph.graphml", "rdf_turtle": "kg/graph.ttl",
               "cypher": "kg/graph.cypher", "mermaid": "kg/graph.mmd", "viewer_html": "kg/graph.html", "previews": {k: os.path.relpath(v, OUT) for k, v in made.items()},
               "report": "kg_report.md", "queries": "kg/queries.json", "update_log": "kg/update_log.json"},
               "stats": graph_stats(G),
               "sources": [{"paper": s["alias"], "source_id": s["source_id"], "role": s.get("role"), "doi": s.get("doi"), "title": s.get("title"),
                            "authors": [a for a in (s.get("authors") or []) if isinstance(a, str)], "license": s.get("license")} for s in sources]}
    r = {}
    BOUND = ("uncertain", "gap", "boundar", "limit", "unknown", "risk", "边界", "不确定", "未报告", "无法判断", "局限", "风险")
    main_key = None
    for k, d in oc.items():
        kl = k.lower()
        if kl == "case_id":
            r[k] = case.get("case_id", "")
        elif any(w in kl for w in ("status", "状态", "运行")):
            r[k] = status_value(d, internal) if "status" == kl else {"status": status_value(d, internal), "reason": status_reason}
        elif any(w in kl for w in ("claim", "evidence", "map", "provenance", "source", "证据", "来源", "定位", "出处", "结论")):
            # an evidence key that also names boundaries (e.g. evidence_and_boundaries) carries both blocks
            other_bound = any(any(w in x.lower() for w in BOUND) for x in oc if x != k)
            r[k] = claims if other_bound and not any(w in kl for w in BOUND) else {"claims": claims, "boundaries": unc}
        elif any(w in kl for w in BOUND):
            r[k] = unc
        elif any(w in kl for w in ("align", "merge", "entity_res", "dedup", "对齐", "合并")):
            r[k] = align
        elif any(w in kl for w in ("quer", "查询", "问答")):
            r[k] = qs
        elif any(w in kl for w in ("change", "log", "update", "increment", "更新", "日志", "记录")):
            r[k] = {"update_log": upd, "auto_repairs": chk.repairs, "notes": [n["text"] for n in chk.spec["notes"]]}
        elif any(w in kl for w in ("node", "entit", "实体", "节点")):
            r[k] = nodes
        elif any(w in kl for w in ("edge", "relation", "triple", "关系", "三元组")):
            r[k] = edges
        elif any(w in kl for w in ("fact", "number", "preserv", "数值", "事实")):
            r[k] = [c for c in claims if re.search(r"\d", c["claim"])]
        elif main_key is None:
            main_key = k
            r[k] = dict(summary, nodes=nodes, edges=edges, alignment=align, queries=qs)
        else:  # one full graph per result.json: further unmatched keys point to it
            r[k] = {"see": "top-level key '%s'" % main_key, "stats": summary.get("stats")}
    r["case_id"] = case.get("case_id", "")
    if "status" not in r:
        r["status"] = status_value("", internal)
    has = lambda obj: any(v is obj or (isinstance(v, dict) and any(x is obj for x in v.values())) for v in r.values())
    if not has(nodes):
        r.setdefault("graph", {"nodes": nodes, "edges": edges})
    if not has(align):
        r.setdefault("alignment", align)
    if not has(qs):
        r.setdefault("queries", qs)
    r["graph_summary"] = summary
    r["incremental_update"] = upd
    for k, d in oc.items():
        if "status" in k.lower() and k != "status" and re.search(r"reason|原因|附", str(d)):
            r[k] = {"status": status_value(d, internal), "reason": status_reason}
    r["status_reason"] = status_reason
    r["kg_run"] = {"state": internal, "reason": status_reason, "checks": {k: v for k, v in checks.items() if k not in ("render_log",)},
                       "human_takeover": "edit /app/work/graph.kg*.md (spec) and re-run kgtool.py build; every finding names the line",
                       "skill": "literature-kg-evidence " + VERSION,
                       "locator_note": "paragraph_id values are the organizer's paragraph ids, not PDF page numbers"}
    return r


def shrink(r, limit=140000):
    """Retain complete evidence and qualified statements in contract fields."""
    # Primary assertions, evidence and paired-source comparisons stay intact.
    # Full exports and the result share content; the size is recorded for inspection.
    size = len(json.dumps(r, ensure_ascii=False).encode("utf-8"))
    r.setdefault("kg_run", {})["result_json_bytes_before_serialization"] = size


def sci_nodes(G):
    return [n for n in G["nodes"].values() if n["type"] != "Researcher"]


def sci_edges(G):
    return [e for e in G["edges"] if e["strength"] != "metadata"]


def graph_stats(G):
    """Counts of exactly the node/edge arrays delivered in result.json; author metadata counted separately."""
    ns, es = sci_nodes(G), sci_edges(G)
    return {"nodes": len(ns), "edges": len(es), "merged_nodes": sum(1 for n in ns if n["merged"]),
            "cross_paper_edges": sum(1 for e in es if e.get("cross_paper")),
            "by_type": _count(n["type"] for n in ns), "by_relation": _count(e["type"] for e in es),
            "by_strength": _count(e["strength"] for e in es),
            "by_paper": _count(p for n in ns for p in n["sources"]),
            "author_metadata": {"researcher_nodes": len(G["nodes"]) - len(ns), "authored_by_edges": len(G["edges"]) - len(es),
                                "note": "authors are listed under sources and kept in kg/graph.json; not counted above"}}


def _count(it):
    d = {}
    for x in it:
        d[x] = d.get(x, 0) + 1
    return d


def make_report(case, sources, G, chk, queries, upd, checks, internal, title, made, lang):
    L = ["# %s\n" % title, "Case `%s` - status **%s** - built by literature-kg-evidence %s.\n" % (case.get("case_id", ""), internal, VERSION),
         "Locators are the organizer's paragraph ids (not PDF pages). Quoted text and source locations were checked against each cited paper; scientific relations remain curator judgments; "
         "results of different papers are never pooled into one statement.\n", "## Sources\n", "| paper | source_id | role | DOI | title |", "|-|-|-|-|-|"]
    L += ["| %s | %s | %s | %s | %s |" % (s["alias"], s["source_id"], s.get("role") or "-", s.get("doi") or "-", (s.get("title") or "")[:90]) for s in sources]
    st = {"nodes": len(sci_nodes(G)), "edges": len(sci_edges(G)), "merged": sum(1 for n in sci_nodes(G) if n["merged"])}
    L += ["\n## Files\n", "- `kg/graph.json` (node-link with evidence), `kg/nodes.csv`, `kg/edges.csv`, `kg/evidence.csv`, `kg/alignment.csv`",
          "- `kg/graph.graphml` (Gephi/yEd/Cytoscape), `kg/graph.ttl` (RDF), `kg/graph.cypher` (Neo4j), `kg/graph.mmd`, `kg/graph.dot`",
          "- `kg/graph.html` (offline viewer: search + evidence), previews: %s" % ", ".join("`%s`" % os.path.relpath(v, OUT) for v in made.values()),
          "- `kg/queries.json`, `kg/update_log.json`, `kg/graph_v1_*.json` (graph before the second paper), `kg/graph.kg*.md` (editable spec)\n",
          "## Graph statistics\n", "%d nodes (%d merged across papers), %d edges (author metadata excluded). Types: %s. Relations: %s.\n" % (
              st["nodes"], st["merged"], st["edges"], json.dumps(_count(n["type"] for n in sci_nodes(G)), ensure_ascii=False),
              json.dumps(_count(e["type"] for e in sci_edges(G)), ensure_ascii=False)), "## Nodes\n",
          "| id | type | name | papers | evidence (paragraph: quote) |", "|-|-|-|-|-|"]
    for n in G["nodes"].values():
        if n["type"] == "Researcher":
            continue
        ev = "; ".join("%s:%s \"%s\"" % (x["source"], x["paragraph_id"], (x.get("quote") or "")[:80]) for x in n["evidence"][:2])
        L.append("| %s | %s | %s%s | %s | %s |" % (n["id"], n["type"], n["name"].replace("|", "/"), (" (aka %s)" % "; ".join(n["aliases"][:3]).replace("|", "/")) if n["aliases"] else "",
                                                  "+".join(n["sources"]), ev.replace("|", "/").replace("\n", " ")))
    L += ["\n## Edges\n", "| id | source -relation-> target | conditions | paper | strength | evidence |", "|-|-|-|-|-|-|"]
    for e in G["edges"]:
        if e["strength"] == "metadata":
            continue
        ev = "; ".join("%s:%s \"%s\"" % (x["source"], x["paragraph_id"], (x.get("quote") or "")[:70]) for x in e["evidence"][:2])
        L.append("| %s | %s -%s-> %s | %s | %s | %s | %s |" % (e["id"], e["src"], e["type"], e["dst"], (e.get("cond") or "").replace("|", "/"), e["source"], e["strength"],
                                                         (ev + ((" reason: " + e["reason"]) if e.get("reason") else "")).replace("|", "/").replace("\n", " ")))
    L += ["\n## Cross-paper alignment\n"]
    for a in chk.align:
        L.append("- **%s** %s: %s" % (a["op"], " / ".join(a["ids"]), a["reason"] or "-"))
    for c in chk.candidates:
        L.append("- unreviewed candidate %s: %s" % (" / ".join(c["ids"]), c["why"]))
    L += ["\n## Queries (executed by kgtool on the built graph)\n"]
    for q in queries:
        L.append("### %s %s\n`%s` -> **%s**. %s\n" % (q["id"], q["question"], q["expr"], q["status"], q["note"]))
        for e in q["edges"][:15]:
            ev = e["evidence"][0] if e["evidence"] else {}
            L.append("- %s -%s-> %s (%s, %s%s) %s:%s \"%s\"" % (e["src_name"], e["type"], e["dst_name"], e["source"], e["strength"],
                     (", " + e["cond"]) if e["cond"] else "", ev.get("source_id", ""), ev.get("paragraph_id", ""), (ev.get("quote") or "")[:90]))
        if not q["edges"]:
            for n in q["nodes"][:15]:
                L.append("- %s [%s] %s" % (n["name"], n["type"], "+".join(n["sources"])))
        for u in q["undetermined"][:6]:
            L.append("- undetermined: %s" % u)
    L += ["\n## Incremental update (paper by paper)\n", "```json", json.dumps(upd, ensure_ascii=False, indent=1)[:4000], "```",
          "\n## Gaps, conflicts and items for human review\n"]
    L += ["- [%s] %s %s" % (g["kind"], g["text"], " ".join("%s:%s" % (x["source"], x["paragraph_id"]) for x in g["evidence"])) for g in chk.gaps] or ["- none recorded"]
    L += ["- [confirm] %s" % c["text"] for c in chk.spec["confirm"]]
    L += ["\n## Checks\n", "```json", json.dumps({k: v for k, v in checks.items() if k != "render_log"}, ensure_ascii=False, indent=1)[:3000], "```"]
    errs = [f for f in chk.findings if f["severity"] == "ERROR"]
    if errs:
        L += ["\nUnresolved validation errors (the graph is partial):"] + ["- %s: %s" % (f["where"], f["msg"]) for f in errs[:30]]
    L += ["\n## Change log\n"] + ["- %s" % r for r in chk.repairs] + ["- %s" % n["text"] for n in chk.spec["notes"]]
    return "\n".join(L) + "\n"


def cmd_query(a):
    gp = os.path.join(OUT, "kg", "graph.json")
    if not os.path.isfile(gp):
        print("no graph yet: run build first")
        sys.exit(1)
    gj = read_json(gp)
    G = {"nodes": {n["id"]: n for n in gj["nodes"]}, "edges": gj["edges"]}
    srcs = [{"alias": s["alias"]} for s in gj["meta"]["sources"]]
    res = Engine(G, [], srcs, []).run({"id": "ad-hoc", "question": a.expr, "expr": a.expr})
    print(json.dumps(res, ensure_ascii=False, indent=1)[:6000])


def cmd_selftest(a):
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ex = os.path.join(here, "examples", "synthetic")
    global WORK, OUT
    import kg_io
    tmp = os.path.abspath(a.out or "./kg_selftest")
    os.makedirs(tmp, exist_ok=True)
    print("selftest uses", ex, "->", tmp)
    print("run manually: copy examples/synthetic/input to a dir, point --case at its case.json, copy graph.kg.md to /app/work")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("init")
    p.add_argument("--case")
    p.add_argument("--force", action="store_true")
    p = sub.add_parser("build")
    p.add_argument("--case")
    p = sub.add_parser("query")
    p.add_argument("expr")
    p = sub.add_parser("selftest")
    p.add_argument("--out")
    a = ap.parse_args()
    {"init": cmd_init, "build": cmd_build, "query": cmd_query, "selftest": cmd_selftest}.get(a.cmd, lambda _: ap.print_help())(a)


if __name__ == "__main__":
    main()
