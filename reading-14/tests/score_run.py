#!/usr/bin/env python3
"""Score one knowledge-graph run (skill or baseline) with structural, evidence and discipline checks.

    python3 score_run.py OUTPUT_DIR [CASE_DIR]

OUTPUT_DIR is the run's /app/output (must hold result.json). CASE_DIR (the mounted /input) enables the independent
quote re-check: every quote in kg/evidence.csv (or result.json) is searched in the cited paragraph of the cited
source. Works on baseline outputs too (only the checks that apply). Prints one JSON object. This is the scorer used
for docs/EVIDENCE.md; it measures grounding and contract completeness, not scientific completeness.
"""
import csv, glob, json, os, re, sys, unicodedata


def norm(s):
    s = unicodedata.normalize("NFKC", s or "").lower()
    s = re.sub(r"[‐-―−]", "-", s)
    return re.sub(r"\s+", " ", s).strip()


def paragraphs(case_dir):
    out = {}
    for f in glob.glob(os.path.join(case_dir, "*.json")):
        try:
            obj = json.load(open(f, encoding="utf-8"))
        except Exception:
            continue

        def walk(o, src=None):
            if isinstance(o, dict):
                src = o.get("source_id", src) if isinstance(o.get("source_id"), str) else src
                if isinstance(o.get("text"), str) and o.get("paragraph_id"):
                    out[(o.get("source_id") or src, o["paragraph_id"])] = o["text"]
                for v in o.values():
                    walk(v, src)
            elif isinstance(o, list):
                for v in o:
                    walk(v, src)
        walk(obj)
    return out


def main():
    od = sys.argv[1]
    cd = sys.argv[2] if len(sys.argv) > 2 else None
    rep = {"output_dir": od}
    rp = os.path.join(od, "result.json")
    if not os.path.isfile(rp):
        rep["result_json"] = "missing"
        print(json.dumps(rep, indent=1))
        return
    r = json.load(open(rp, encoding="utf-8"))
    rep["result_json_bytes"] = os.path.getsize(rp)
    if cd and os.path.isfile(os.path.join(cd, "case.json")):
        case = json.load(open(os.path.join(cd, "case.json"), encoding="utf-8"))
        oc = case.get("output_contract") or {}
        rep["contract_keys_missing"] = [k for k in oc if k not in r or r[k] in (None, "", [], {})]
        rep["case_id_ok"] = r.get("case_id") == case.get("case_id")
    gp = os.path.join(od, "kg", "graph.json")
    if os.path.isfile(gp):
        g = json.load(open(gp, encoding="utf-8"))
        nodes, edges = g["nodes"], g["edges"]
        rep["nodes"] = len(nodes)
        rep["edges"] = len(edges)
        rep["merged_nodes"] = sum(1 for n in nodes if n.get("merged"))
        rep["papers_with_nodes"] = sorted({s for n in nodes for s in n.get("sources", [])})
        rep["nodes_without_evidence"] = sum(1 for n in nodes if not n.get("evidence"))
        rep["edges_without_evidence"] = sum(1 for e in edges if not e.get("evidence"))
        fused = [e["id"] for e in edges if e.get("cross_paper") and e["type"] not in
                 ("compared_with", "consistent_with", "contradicts", "related_to", "extends", "cites", "is_a", "distinct_from")]
        rep["cross_paper_fusion_edges"] = fused
        rep["relation_types"] = sorted({e["type"] for e in edges})
    qp = os.path.join(od, "kg", "queries.json")
    if os.path.isfile(qp):
        q = json.load(open(qp, encoding="utf-8"))
        rep["queries"] = len(q)
        rep["queries_answered"] = sum(1 for x in q if x.get("status") == "answered")
    ep = os.path.join(od, "kg", "evidence.csv")
    if cd and os.path.isfile(ep):
        paras = paragraphs(cd)
        ok = bad = 0
        bad_rows = []
        for row in csv.DictReader(open(ep, encoding="utf-8")):
            qt = row.get("quote", "")
            if not qt or row.get("paragraph_id") == "corpus-manifest":
                continue
            txt = paras.get((row.get("source_id"), row.get("paragraph_id")), "")
            segs = [s for s in re.split(r"\.\.\.|…", norm(qt)) if len(s.strip()) >= 4]
            if txt and all(s.strip() in norm(txt) for s in segs):
                ok += 1
            elif txt and re.sub(r"[^0-9a-z]", "", norm(qt)) in re.sub(r"[^0-9a-z]", "", norm(txt)):
                ok += 1
            else:
                bad += 1
                bad_rows.append("%s %s: %s" % (row.get("source_id"), row.get("paragraph_id"), qt[:60]))
        rep["independent_quote_check"] = {"verified": ok, "failed": bad, "failed_examples": bad_rows[:5]}
    print(json.dumps(rep, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
