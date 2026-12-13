#!/usr/bin/env python3
"""Write /app/output/result.json with every output_contract key + case_id, from whatever exists so far.

    python3 /skills/weekly-skill/scripts/finalize.py            # called automatically by intake.py and build.py

Never invents content: fields that are not produced yet say so explicitly ("pending"), and `status` is honest:
  in_progress  intake done, no rendered manuscript yet
  partial      manuscript rendered but checker errors remain, required sections missing, or a stage failed
  completed    manuscript rendered, no checker errors (warnings are listed as human-review items)
Keys the skill does not know are filled from work/result_extra.json if the agent wrote one, else with a pointer
to the artefacts. Unknown keys are never dropped.
"""
import json
import os
import sys
import time

sys.dont_write_bytecode = True  # never leave __pycache__ in the skill directory
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402


def _load(name, default=None):
    return C.read_json(os.path.join(C.WORK, name), default)


def write_result(stage="final", status_override=None):
    meta = C.read_json(os.path.join(C.IDX, "intake_meta.json"), {}) or {}
    case_id = meta.get("case_id")
    contract = meta.get("contract") or {}
    keys = list(meta.get("contract_keys") or ["case_id", "deliverable", "preserved_facts", "evidence_map", "change_log"])
    build = _load("build_meta.json", {}) or {}
    report = _load("check_report.json", {}) or {}
    summ = report.get("summary", {})
    extra = _load("result_extra.json", {}) or {}
    evid = C.read_json(os.path.join(C.OUTPUT, "evidence_map.json"), []) or []
    facts = C.read_json(os.path.join(C.OUTPUT, "preserved_facts.json"), []) or []
    # result.json stays compact (< ~56 KB): full tables live in evidence_map.csv/json and preserved_facts.json
    evid = [{"claim_id": e.get("claim_id"), "section": e.get("section"), "claim": (e.get("claim") or "")[:220],
             "source_units": e.get("source_units", [])[:4],
             "source_quote": ((e.get("sources") or [{}])[0].get("quote") or "")[:150],
             "numbers": e.get("numbers", [])[:8], "citations": [c[:80] for c in e.get("citations", [])[:3]],
             "verification": e.get("verification")} for e in evid]
    facts = [{"value": f.get("value"), "unit": f.get("unit"), "claim_id": f.get("claim_id"),
              "source_units": f.get("source_units", [])[:3], "status": f.get("status")} for f in facts]
    clog = C.read_json(os.path.join(C.OUTPUT, "change_log.json"), {}) or {}

    if stage == "intake" or not build.get("manuscript_md"):
        status = "in_progress"
    else:
        problems = []
        if summ.get("errors"):
            problems.append("%d checker errors remain" % summ["errors"])
        if build.get("failed_stages"):
            problems.append("failed stages: %s" % ", ".join(build["failed_stages"]))
        status = "partial" if problems else "completed"
        cl = clog.get("constraint_checklist")
        if status == "completed" and isinstance(cl, list) and any(isinstance(c, dict) and c.get("result") == "FAIL" for c in cl):
            status = "completed_with_open_items"  # honest: a requirement (e.g. the length range) is not met
    status = status_override or status

    files = build.get("files", {})
    deliverable = {
        "status": status,
        "summary": build.get("summary") or "pending: manuscript not rendered yet (run in progress or interrupted)",
        "language": build.get("language"),
        "files": files,
        "sections": build.get("sections", []),
        "constraint_checklist": clog.get("constraint_checklist", "pending"),
        "length": summ.get("length"),
        "manuscript_markdown": C.read_text(os.path.join(C.OUTPUT, "manuscript.md")) or None,  # full text, never cut
        "how_to_edit": "Edit manuscript.docx (Word) or manuscript.md; manuscript_annotated.md keeps every source anchor "
                       "next to its sentence; evidence_map.csv lists claim -> material paragraph -> quote.",
    }
    preserved = {
        "summary": "Every number in the manuscript was checked against the material paragraph it is anchored to "
                   "(exact / rounded / derived-with-formula). Statuses: %s" % (build.get("number_status_counts") or "pending"),
        "facts": facts if facts else "pending",
        "source": meta.get("source"),
    }
    evidence = {
        "summary": "%d claim spans, %d anchored to material units; full table in evidence_map.csv/json" % (
            summ.get("spans", 0), summ.get("anchored_spans", 0)) if summ else "pending",
        "entries": evid if evid else "pending",
    }
    change = clog if clog else {
        "actions": ["intake: material index built (%s units, %s references, %s numbers)" % (
            meta.get("units"), meta.get("refs"), meta.get("facts"))],
        "material_gaps": meta.get("gaps", []),
        "human_confirmation": ["pending: manuscript not finished at the time this file was written"],
        "unresolved": [],
    }
    known = {
        "case_id": case_id,
        "deliverable": deliverable, "result": deliverable, "draft": deliverable, "manuscript": deliverable,
        "preserved_facts": preserved, "facts": preserved,
        "evidence_map": evidence, "claims": evidence, "evidence": evidence,
        "change_log": change, "changes": change, "revision_log": change,
        "status": status,
        "uncertainties": {"material_gaps": change.get("material_gaps", []),
                          "human_confirmation": change.get("human_confirmation", []),
                          "unresolved": change.get("unresolved", [])},
    }
    result = {}
    for k in keys:
        if k in extra:
            result[k] = extra[k]
        elif k in known:
            result[k] = known[k]
        else:
            result[k] = {"note": "contract field '%s' (%s): see the artefacts listed in deliverable.files" % (k, contract.get(k, "")),
                         "files": files}
    result["case_id"] = case_id  # verbatim from case.json, always
    result["status"] = status
    result["run"] = {
        "stage": stage, "written_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "skill": "evidence-locked-paper-writer %s" % C.SKILL_VERSION,
        "checker": summ or "not run", "failed_stages": build.get("failed_stages", []),
    }
    for k, v in extra.items():
        result.setdefault(k, v)
    # size guard: result.json stays below ~56 KB as written (compact enough to read whole).
    # Shrink, in order: the embedded fact table, the embedded
    # evidence entries, long change-log lists, and only last the embedded manuscript text (files keep everything).
    def _size():
        return len(json.dumps(result, ensure_ascii=False, indent=2).encode("utf-8"))
    for _ in range(60):
        if _size() <= 56000:
            break
        done = False
        for obj, key, fname in ((preserved, "facts", "preserved_facts.json"), (evidence, "entries", "evidence_map.csv")):
            v = obj.get(key)
            if isinstance(v, list) and len(v) > 10:
                obj[key] = v[:max(10, int(len(v) * 0.8))]
                obj["truncated"] = "first %d shown; complete table in %s" % (len(obj[key]), fname)
                done = True
                break
        if done:
            continue
        for k in ("change_log", "changes", "revision_log"):
            if isinstance(result.get(k), dict):
                for kk in ("automated_consistency_notes", "actions", "references_not_cited"):
                    if isinstance(result[k].get(kk), list) and len(result[k][kk]) > 5:
                        result[k][kk] = result[k][kk][:5] + ["... (complete list in change_log.md)"]
                        done = True
        if done:
            continue
        ms = deliverable.get("manuscript_markdown")
        if isinstance(ms, str) and len(ms) > 3000:  # only a very long manuscript: never cut it, point to the file
            deliverable["manuscript_markdown"] = None
            deliverable["manuscript_note"] = ("manuscript too long to embed (%d characters): the complete text is in "
                                              "manuscript.md / manuscript.docx" % len(ms))
        else:
            break
    C.write_json(os.path.join(C.OUTPUT, "result.json"), result)
    return result


if __name__ == "__main__":
    r = write_result(stage=sys.argv[1] if len(sys.argv) > 1 else "final")
    print("result.json written: status=%s keys=%s" % (r["status"], list(r.keys())))
