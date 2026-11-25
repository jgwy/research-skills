#!/usr/bin/env python3
"""gp_build.py - check + render the proposal written in the skill's source format (stdlib only).

Reads   <work>/proposal_src*.md (all files, sorted by name, concatenated: e.g. proposal_src_1_plan.md then
        proposal_src_2_text.md), <work>/constraints.json, <work>/sources.jsonl, the case json.
Checks  quote anchoring, numbers, superlatives, applicant-vs-author attribution, completed-vs-planned,
        goal/WP/milestone/metric alignment, months, planning units, risks, confirmations, size.
Writes  <out>/proposal.md (annotated), proposal_clean.md, proposal.html, proposal.docx, proposal.pdf + PNG
        (with --final or when no ERROR), evidence_map.csv, plan_matrix.csv, check_report.md/json,
        change_log.md and result.json (every output_contract field + case_id).

Usage   python3 gp_build.py [--work /app/work/gp] [--out /app/output] [--case /input/case.json] [--final]
Exit    0 = no ERROR, 2 = ERRORs remain (outputs are still written, status "partial").
"""
import argparse
import glob
import json
import os
import re
import sys
import time

sys.dont_write_bytecode = True  # skill dir may be read-only; keep it text-only
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gp_lib as L  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default=os.environ.get("GP_WORK", "/app/work/gp"))
    ap.add_argument("--out", default=os.environ.get("GP_OUT", "/app/output"))
    ap.add_argument("--case", default=os.environ.get("GP_CASE", "/input/case.json"))
    ap.add_argument("--final", action="store_true", help="always render PDF/PNG previews")
    ap.add_argument("--no-pdf", action="store_true")
    ap.add_argument("--render-budget", type=float, default=40.0, help="total seconds for PDF+PNG previews")
    ap.add_argument("--max-print", type=int, default=40)
    a = ap.parse_args()
    t0 = time.time()
    os.makedirs(a.out, exist_ok=True)
    case = L.read_json(a.case, {}) or {}
    cons = L.read_json(os.path.join(a.work, "constraints.json"))
    if not cons:
        wo = case.get("organizer_workorder") or {}
        cons = L.derive_constraints(case, wo)
    files = sorted(glob.glob(os.path.join(a.work, "proposal_src*.md")))
    if not files:
        print(f"[gp_build] no {a.work}/proposal_src*.md found - write it first (see templates/proposal_src.md)")
        sys.exit(3)
    text = "\n".join(open(f, encoding="utf-8").read() for f in files)
    doc = L.parse_source(text, cons)
    src = L.Sources(a.work)
    src.case_text = json.dumps(case, ensure_ascii=False)
    rep, stats = L.check(doc, cons, src)
    n_err, n_warn = rep.count("ERROR"), rep.count("WARN")

    # ---- history / change log ----
    hist_p = os.path.join(a.work, "build_history.jsonl")
    hist = []
    if os.path.exists(hist_p):
        hist = [json.loads(x) for x in open(hist_p, encoding="utf-8") if x.strip()]
    entry = {"build": len(hist) + 1, "time": time.strftime("%Y-%m-%dT%H:%M:%S"), "errors": n_err, "warnings": n_warn,
             "codes": sorted({i["code"] for i in rep.items if i["severity"] == "ERROR"}), "han_or_words": stats["total"]}
    with open(hist_p, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    hist.append(entry)
    clock = L.read_json(os.path.join(a.work, "clock.json"), {}) or {}
    elapsed = time.time() - clock.get("prep_started", t0)

    # ---- render ----
    md = L.build_markdown(doc, cons, src, stats, rep, case, annotated=True)
    clean = L.build_markdown(doc, cons, src, stats, rep, case, annotated=False)
    P = lambda n: os.path.join(a.out, n)  # noqa: E731
    open(P("proposal.md"), "w", encoding="utf-8").write(md)
    open(P("proposal_clean.md"), "w", encoding="utf-8").write(clean)
    title = doc["meta"].get("title") or "proposal"
    open(P("proposal.html"), "w", encoding="utf-8").write(L.md_to_html(md, title))
    L.write_docx(md, P("proposal.docx"))
    ev = L.evidence_rows(doc, cons, src)
    L.write_csv(P("evidence_map.csv"), ev, ["section", "paragraph", "claim", "kind", "status", "statement", "source_file",
                                             "page", "source_block", "quote", "verification"])
    mat = L.plan_tables(doc)
    L.write_csv(P("plan_matrix.csv"), mat, ["goal", "goal_text", "wp", "wp_content", "months", "units", "method", "input",
                                             "output", "milestones", "metrics"])
    # check report
    cr = [f"# Check report (build {entry['build']}, {entry['time']})", "",
          f"- ERROR: {n_err}  WARN: {n_warn}",
          f"- body size: {stats['total']} {stats['unit']} (required {cons['size_min']}-{cons['size_max']})",
          f"- cited source claims verified verbatim: {stats['claims_verified']}/{stats['claims']} "
          f"(defined {stats['claims_defined']}; inference/plan {stats['claims_inference_or_plan']}, no quote by design; unused {stats['claims_unused']})",
          f"- planning units: {L.fmt_num(stats['units_sum'])} (cap {cons['unit_cap']}), months <= {cons['months']}, goals {len(doc['goal'])}/{cons['n_goals']}",
          "", "| severity | code | where | message |", "|---|---|---|---|"]
    for i in rep.items:
        cr.append(f"| {i['severity']} | {i['code']} | {i['where']} | {L.md_escape_cell(i['message'])} |")
    cr += ["", "## Build history"] + [f"- build {h['build']} {h['time']}: ERROR={h['errors']} WARN={h['warnings']} {h['codes']}" for h in hist]
    open(P("check_report.md"), "w", encoding="utf-8").write("\n".join(cr))
    json.dump({"stats": stats, "items": rep.items, "history": hist}, open(P("check_report.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)

    # previews are rendered AFTER result.json is saved (only with --final, capped at --render-budget seconds)
    pdf, png = None, None
    plog = ["pending: rendered after result.json" if (a.final and not a.no_pdf) else "skipped (previews render only with --final)"]

    # ---- change log ----
    changes = [{"step": "prep", "action": "extracted source blocks and work-order constraints (gp_prep.py)",
                "reason": "every claim must be anchored to a block id + verbatim quote"}]
    for c in doc["change"].values():
        changes.append({"step": c.get("id"), "action": c.get("action", ""), "reason": c.get("reason", "")})
    for h in hist:
        changes.append({"step": f"build {h['build']}", "action": f"automatic check: ERROR={h['errors']} WARN={h['warnings']}",
                        "reason": "fixed in next revision" if h is not hist[-1] and h["errors"] else ("final state" if h is hist[-1] else "-"),
                        "codes": h["codes"]})
    open(P("change_log.md"), "w", encoding="utf-8").write(
        "# Change log\n\n" + "\n".join(f"- {c['step']}: {c['action']} — {c.get('reason','')}" for c in changes)
        + "\n\n## Human confirmation items\n" + "\n".join(f"- {h['id']}: {h.get('item','')} ({h.get('reason','')})" for h in doc["confirm"].values())
        + "\n\n## Material gaps\n" + "\n".join(f"- {x['id']}: {x.get('item','')} — {x.get('impact','')}" for x in doc["gap"].values())
        + "\n\n## Unresolved check findings\n" + "\n".join(f"- {i['severity']} {i['code']} {i['where']}: {i['message']}" for i in rep.items))

    # ---- result.json ----
    recs = L.para_records(doc, cons)
    facts = []
    for cid, c in doc["claim"].items():
        if c.get("kind") in ("published", "cited", "workorder"):
            b = src.by_id.get(c.get("verified_source") or "", {})
            facts.append({"claim_id": cid, "kind": c.get("kind"), "statement": c.get("statement", ""),
                          "quote": c.get("quote", ""), "source_block": c.get("verified_source") or c.get("source"),
                          "source_file": os.path.basename(b.get("file", "")) if b else c.get("verified_source"),
                          "page": b.get("page") if b else None,
                          "verified_verbatim": c.get("verification") in ("exact-hint", "relocated", "case"),
                          "numbers": sorted(L.numbers_in(c.get("quote", "")))})
    status = "completed" if n_err == 0 else "partial"
    unc = [f"{x['id']}: {x.get('item','')}" for x in doc["gap"].values()]
    unc += [f"{c['id']} (inference, needs confirmation): {c.get('statement','')}" for c in doc["claim"].values() if c.get("kind") == "inference"]
    if n_err:
        unc.append(f"{n_err} automatic check ERRORs unresolved - see check_report.md")
    result = {
        "case_id": case.get("case_id", "UNKNOWN"),
        "status": status,
        "deliverable": {
            "type": "七要素基金申请书章节草稿（源材料限定，可编辑）",
            "title": title,
            "language": cons["language"],
            "files": {k: v for k, v in {
                "annotated_markdown": "proposal.md", "clean_markdown": "proposal_clean.md", "word": "proposal.docx",
                "html_preview": "proposal.html", "pdf_preview": os.path.basename(pdf) if pdf else None,
                "png_preview": os.path.basename(png) if png else None, "evidence_map": "evidence_map.csv",
                "plan_matrix": "plan_matrix.csv", "check_report": "check_report.md", "change_log": "change_log.md"}.items() if v},
            "body_size": {"value": stats["total"], "unit": stats["unit"], "required": [cons["size_min"], cons["size_max"]]},
            "sections": [{"id": s["id"], "title": s["title"],
                          "size": (L.han_count if stats["unit"] == "han_chars" else L.word_count)(L.strip_marks(" ".join(doc["sections"].get(s["id"], [])))),
                          "paragraphs": [{"pid": r["pid"], "text": r["text"], "marks": r["marks"]} for r in recs if r["section"] == s["id"]]}
                         for s in cons["sections"]],
            "plan_matrix": mat,
            "planning_units": {"items": [{"wp": w["id"], "goal": w.get("goal"), "months": w.get("months"), "units": w.get("units")} for w in doc["wp"].values()],
                               "total": stats["units_sum"], "cap": cons["unit_cap"], "meaning": cons.get("unit_meaning")},
            "risks": [{"id": r["id"], "link": r.get("wp", r.get("goal", "")), "risk": r.get("risk"), "fallback": r.get("fallback")} for r in doc["risk"].values()],
            "markdown_clean": clean,
        },
        "preserved_facts": facts,
        "evidence_map": ev,
        "change_log": {"entries": changes,
                       "human_confirmations": [{"id": h["id"], "item": h.get("item"), "reason": h.get("reason"), "owner": h.get("owner", "申请人")} for h in doc["confirm"].values()],
                       "material_gaps": [{"id": x["id"], "item": x.get("item"), "impact": x.get("impact")} for x in doc["gap"].values()],
                       "unresolved_issues": [i for i in rep.items if i["severity"] == "ERROR"],
                       "warnings": [i for i in rep.items if i["severity"] == "WARN"]},
        "uncertainty": unc,
        "checks": {"errors": n_err, "warnings": n_warn, "claims_verified": stats["claims_verified"], "claims": stats["claims"],
                   "builds": len(hist), "preview_log": plog},
        "boundaries": {"applicant_evidence_supplied": cons.get("applicant_evidence_supplied"),
                       "funder_notice_supplied": cons.get("funder_notice_supplied"),
                       "note": "Published results belong to the source authors; all goals, work packages, milestones, metrics and planning units are proposed (拟开展), not executed."},
        "runtime": {"elapsed_s_since_prep": round(elapsed, 1), "generated_by": L.VERSION},
    }
    for k in L.contract_keys(case):
        result.setdefault(k, None)
    json.dump(result, open(P("result.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    if a.final and not a.no_pdf:  # result.json is already on disk; a slow or hung renderer cannot cost it
        t_r = time.time()
        pdf, plog = L.render_pdf(a.out, P("proposal.docx"), P("proposal.html"), P("proposal.md"), budget=a.render_budget)
        png = L.render_png(pdf, a.out, timeout=max(3, a.render_budget - (time.time() - t_r)))
        files = result["deliverable"]["files"]
        if pdf:
            files["pdf_preview"] = os.path.basename(pdf)
        if png:
            files["png_preview"] = os.path.basename(png)
        result["checks"]["preview_log"] = plog
        if not pdf:
            result["uncertainty"].append("PDF preview not produced: " + "; ".join(plog))
        json.dump(result, open(P("result.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    # ---- console summary ----
    print(f"[gp_build] build {entry['build']}: ERROR={n_err} WARN={n_warn} size={stats['total']} {stats['unit']} "
          f"(need {cons['size_min']}-{cons['size_max']}) claims_verified={stats['claims_verified']}/{stats['claims']} "
          f"units={L.fmt_num(stats['units_sum'])}/{cons['unit_cap']} elapsed={elapsed:.0f}s status={status}")
    shown = 0
    for sev in ("ERROR", "WARN"):
        for i in rep.items:
            if i["severity"] == sev and shown < a.max_print:
                print(f"  {sev} {i['code']} @{i['where']}: {i['message']}")
                shown += 1
    print(f"  preview: {'; '.join(plog)}")
    print(f"  outputs in {a.out}: result.json proposal.md proposal_clean.md proposal.docx evidence_map.csv plan_matrix.csv check_report.md")
    if a.final:
        print("NEXT: final build done. Reply with the 3-line summary now; do not run more builds or edit outputs.")
    elif n_err == 0:
        print("NEXT: ERROR=0. Run `gp_build.py --final` NOW and finish. WARNs are optional: do not spend requests on them.")
    elif elapsed > 600:
        print("NEXT: time guard (>600 s). Run `gp_build.py --final` NOW; remaining ERRORs are listed honestly.")
    else:
        print(f"NEXT: fix the {n_err} ERROR(s) above in the src files, then rebuild (max 3 fix rounds).")
    sys.exit(0 if n_err == 0 else 2)


if __name__ == "__main__":
    main()
