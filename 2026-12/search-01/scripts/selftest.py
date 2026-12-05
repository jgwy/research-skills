#!/usr/bin/env python3
"""Contract-shape self-test for sk.py (stdlib only; uses the invented placeholder records of examples/minimal).

Runs prepare -> rank -> graph -> finalize on the minimal example under many output_contract shapes and checks
that every run exits 0, writes result.json with case_id, status and every contract key, and leaves no
"moved to" placeholder. Usage:  python3 scripts/selftest.py [--sk PATH_TO_sk.py] [--keep DIR]
Prints one line per shape and a final PASS/FAIL count. Examples and inputs are EXAMPLES, not case data.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
EXAMPLE = os.path.join(os.path.dirname(HERE), "examples", "minimal", "input")

# every kit section a contract key can be filled from, plus key spellings that map onto each one
SECTIONS = ["results", "excluded", "evidence_record", "status_notes", "uncertainties", "database_coverage",
            "field_mapping", "all_works", "dedup_record", "citation_graph", "incremental_tracking", "plan",
            "summary", "question", "screening", "human_review_items", "ranking_method", "citation_edge_list",
            "forward_citation_list", "backward_reference_list"]
ALIASES = {
    "results": ["ordered_papers", "retrieved_papers", "candidate_list", "new_records", "shortlist"],
    "excluded": ["excluded_records", "suppressed_records", "exclusions"],
    "evidence_record": ["provenance", "query_log", "retrieval_log", "source_trace", "query_history", "evidence"],
    "status_notes": ["status_report", "exceptions", "error_notes"],
    "uncertainties": ["known_gaps", "missing_sources", "limitations", "missing_items"],
    "database_coverage": ["coverage", "coverage_summary", "source_comparison"],
    "field_mapping": ["schema_mapping", "field_crosswalk"],
    "all_works": ["combined_records", "deduplicated_set", "record_set"],
    "dedup_record": ["dedup_report", "duplicate_groups", "merge_log"],
    "citation_graph": ["citation_links", "citation_paths", "reference_graph"],
    "incremental_tracking": ["tracking_state", "watermark_state", "snapshot_comparison"],
    "plan": ["sub_question_list", "search_plan"],
    "summary": ["answer_summary"],
    "question": ["research_scope"],
    "screening": ["triage_table", "judged_records"],
    "human_review_items": ["manual_followups", "pending_items"],
    "ranking_method": ["scoring_method", "tie_break_rule"],
    "citation_edge_list": ["edge_table"],
    "forward_citation_list": ["citing_works"],
    "backward_reference_list": ["reference_sources"],
}


# routing assertions on the minimal example (no graph/delta sections): contract key -> kit section, None = not
# filled by the kit (the agent writes it); generic key spellings
ROUTES = {
    "alerts": "results", "new_alerts": "results", "alert_items": "results",
    "literature_review": "results", "ranked_reviews": "results", "review_articles": None,
    "manual_followups": "human_review_items", "pending_items": "human_review_items",
    "matched_records": "results", "match_groups": "dedup_record", "identity_links": "dedup_record",
}


def run_routes(sk, base):
    d = os.path.join(base, "routes")
    errs = run_shape(sk, "routes", list(ROUTES), base)
    res = json.load(open(os.path.join(d, "out", "result.json"), encoding="utf-8"))
    cm = res.get("contract_mapping") or {}
    for k, want in ROUTES.items():
        got = cm.get(k, "")
        sec = got.split("'")[1] if "from its '" in got else None
        if sec != want:
            errs.append("ROUTE %s -> %s (expected %s)" % (k, sec, want))
    return errs


def shapes():
    out = [("all-section-names", SECTIONS)]
    for sec, al in ALIASES.items():
        out.append(("aliases-of-" + sec, al))                       # several keys onto one section
        out.append(("alias+name-" + sec, [al[0], sec]))              # a mapped key next to the section's own name
    out.append(("every-alias", [a for al in ALIASES.values() for a in al]))
    out.append(("run-record-names", ["sources", "uncertainties", "change_records"]))
    out.append(("run-record-aliases", ["source_list", "change_log", "revision_history", "limitations", "来源清单", "变更记录"]))
    out.append(("unknown-keys", ["foo_bar", "custom_field_x"]))
    out.append(("chinese-keys", ["检索结果", "证据记录", "状态说明", "遗漏说明"]))
    return out


def run_shape(sk, name, keys, base):
    d = os.path.join(base, name)
    inp, work, out = os.path.join(d, "input"), os.path.join(d, "work"), os.path.join(d, "out")
    shutil.copytree(EXAMPLE, inp)
    case = json.load(open(os.path.join(inp, "case.json"), encoding="utf-8"))
    case["output_contract"] = {"case_id": "same id", "status": "done|partial|nothing_found|bad_input"}
    case["output_contract"].update({k: "EXAMPLE field" for k in keys})
    json.dump(case, open(os.path.join(inp, "case.json"), "w", encoding="utf-8"), ensure_ascii=False)
    env = dict(os.environ, SK_INPUT=inp, SK_WORK=work, SK_OUT=out)
    os.makedirs(work, exist_ok=True)
    errs = []

    def call(*args):
        p = subprocess.run([sys.executable, sk] + list(args), env=env, capture_output=True, text=True, timeout=120)
        if p.returncode != 0 or "Traceback" in p.stderr:
            errs.append("CRASH %s exit %d: %s" % (args[0], p.returncode, (p.stderr.strip().splitlines() or [""])[-1][:160]))
    call("prepare")
    json.dump({"facets": [{"name": "method", "terms": ["placeholder method x"], "weight": 2, "required": True}]},
              open(os.path.join(work, "criteria.json"), "w"))
    json.dump({"decisions": [{"work": "W001", "label": "include", "tier": "core", "reason": "EXAMPLE reason",
                              "evidence": "title"}], "order": ["W001"], "summary": "EXAMPLE summary",
               "uncertainties": ["EXAMPLE uncertainty"]}, open(os.path.join(work, "decisions.json"), "w"))
    call("rank")
    call("graph")
    call("finalize")
    try:
        res = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
        miss = [k for k in case["output_contract"] if k not in res]
        if miss:
            errs.append("contract keys missing: %s" % miss)
        ph = [k for k, v in res.items() if isinstance(v, str) and v.startswith("moved to")]
        cph = [k for k in ph if k in case["output_contract"]]
        if cph:
            errs.append("CONTRACT KEY EMPTY (holds a 'moved to' pointer): %s" % cph)
        if [k for k in ph if k not in cph]:
            errs.append("placeholder sections: %s" % [k for k in ph if k not in cph])
        if res.get("case_id") != case["case_id"]:
            errs.append("case_id mismatch")
        for k in ("sources", "uncertainties", "change_records"):      # run records: always top-level, non-empty lists here
            if not isinstance(res.get(k), list) or not res[k]:
                errs.append("run record %s missing or empty" % k)
        if not any(isinstance(x, dict) and x.get("source") == "case.json" and x.get("sha256_16") for x in res.get("sources") or []):
            errs.append("sources: no hashed row for case.json")
    except Exception as e:
        errs.append("result.json unreadable: %s" % e)
    return errs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sk", default=os.path.join(HERE, "sk.py"))
    ap.add_argument("--keep", default="")
    a = ap.parse_args()
    base = a.keep or tempfile.mkdtemp(prefix="sk_selftest_")
    os.makedirs(base, exist_ok=True)
    n_fail = 0
    for name, keys in shapes():
        errs = run_shape(os.path.abspath(a.sk), name, keys, base)
        n_fail += bool(errs)
        print("%-26s %s" % (name, "ok" if not errs else "FAIL " + " | ".join(errs)))
    errs = run_routes(os.path.abspath(a.sk), base)
    n_fail += bool(errs)
    print("%-26s %s" % ("routing-assertions", "ok" if not errs else "FAIL " + " | ".join(errs)))
    print("%s: %d shapes, %d failed" % ("PASS" if not n_fail else "FAIL", len(shapes()) + 1, n_fail))
    if not a.keep:
        shutil.rmtree(base, ignore_errors=True)
    sys.exit(1 if n_fail else 0)


if __name__ == "__main__":
    main()
