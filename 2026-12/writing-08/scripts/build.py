"""Compile a filled worksheet into the seven terminology deliverables and check every link.

Usage: python3 build.py INPUT_JSON WORKSHEET OUTPUT_DIR [--model NAME] [--result RESULT_JSON]

Writes terms.json, pending.json, sources.json, evidence.json, changes.json, run-log.json, summary.md,
terms.csv and raw/ (worksheet + first automatic output) into OUTPUT_DIR. Never raises on content problems:
it prints a CHECK list (unanchored quotes, collected rows without evidence, unaccounted old IDs, unanswered
requests) and demotes unsupported collected rows to pending. Re-run after fixing the worksheet; raw/ keeps the
first automatic output. Standard library only.
"""
import csv
import json
import os
import re
import shutil
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scan import as_list, get, load, norm, resolve  # noqa: E402

FIELDS = ("term_id", "zh", "en", "subfield", "definition", "usage_boundary", "aliases", "evidence_ids",
          "status", "status_reason")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def dump(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def clean_choice(v, default):
    return default if (not isinstance(v, str) or "|" in v or not v.strip()) else v.strip()


def main():
    a = sys.argv[1:]
    model = a[a.index("--model") + 1] if "--model" in a else os.environ.get("DSH_MODEL") or os.environ.get("DEEPSEEK_MODEL") or "not recorded by the agent"
    result = Path(a[a.index("--result") + 1]) if "--result" in a else None
    pos = [x for i, x in enumerate(a) if not x.startswith("--") and (i == 0 or a[i - 1] not in ("--model", "--result"))]
    inp, out = Path(pos[0]).resolve(), Path(pos[2])
    ws_paths = [Path(x) for x in pos[1].split(",") if x.strip()]
    spec, ws = load(inp), {"rows": []}
    for wp in ws_paths:  # several part files are merged: rows concatenated, other keys combined
        part = load(wp)
        for k, v in part.items():
            if k in ("rows", "new_rows", "request_answers", "limitations") and isinstance(v, list):
                ws.setdefault(k, [])
                ws[k] = ws[k] + v
            elif v not in (None, "", []):
                ws[k] = v
    base = inp.parent
    roots = [base, base.parent, Path("/input")]
    sp = resolve(base, spec.get("source_index"), roots)
    sources = as_list(load(sp), ("sources", "items", "records")) if sp else []
    src_by = {get(s, ("source_id", "id")): s for s in sources}
    ex_by = {}
    for s in sources:
        for ex in as_list(s, ("excerpts", "quotes", "passages")):
            ex_by[(get(s, ("source_id", "id")), get(ex, ("excerpt_id", "id")))] = ex
    card_text = ""
    if sp:
        for f in sp.parent.rglob("*.md"):
            card_text += f.read_text(encoding="utf-8", errors="replace")
    material_text = norm(card_text + " ".join(json.dumps(s, ensure_ascii=False) for s in sources))
    lp = resolve(base, spec.get("existing_library"), roots)
    old_doc = load(lp) if lp else {}
    old = {t["term_id"]: t for t in as_list(old_doc, ("terms", "entries", "items"))}
    ep = resolve(base, spec.get("evidence_file"), roots)
    old_ev = {e.get("evidence_id"): e for e in as_list(load(ep), ("evidence", "items"))} if ep else {}
    verdicts = {}
    for k, e in old_ev.items():  # same verdicts as scan.py, recomputed so the worksheet need not carry them
        sid, xid, q = e.get("source_id"), e.get("excerpt_id"), e.get("quote", "")
        if not sid:
            verdicts[k] = "no_literature_source"
        elif (sid, xid) in ex_by and norm(q) and norm(q) in norm(get(ex_by[(sid, xid)], ("quote", "text"), "")):
            verdicts[k] = "verbatim"
        elif norm(q) and norm(q) in material_text:
            verdicts[k] = "verbatim_elsewhere"
        else:
            verdicts[k] = "not_in_materials"
    subfield = spec.get("subfield", "")
    checks, terms, pending, evidence, changes = [], [], [], [], []
    seen = set()
    rows, pos_of = [], {}
    for r in ws.get("rows", []) + [r for r in ws.get("new_rows", []) if isinstance(r, dict)]:
        if not isinstance(r, dict):
            continue
        k = r.get("term_id")
        if k in pos_of:  # a later part file corrects an earlier row with the same term_id
            rows[pos_of[k]] = {**rows[pos_of[k]], **r}
        else:
            pos_of[k] = len(rows)
            rows.append(r)
    answers_by = {}
    for r in ws.get("request_answers", []):
        answers_by[r.get("request_id")] = {**answers_by.get(r.get("request_id"), {}), **r}
    ws["request_answers"] = list(answers_by.values())
    for row in rows:
        tid = row.get("term_id")
        if not tid or "NEW ID" in str(tid):
            checks.append(f"row without a usable term_id skipped: {row.get('zh')}/{row.get('en')}")
            continue
        if tid in seen:
            checks.append(f"duplicate term_id {tid}: second row skipped")
            continue
        seen.add(tid)
        action = clean_choice(row.get("action"), "keep" if tid in old else "add")
        if action == "merge":
            target = row.get("merge_into")
            changes.append(dict(change_id=f"CH-{len(changes)+1:02d}", action="merge", term_id=tid,
                                merged_into=target, before={k: old.get(tid, {}).get(k) for k in FIELDS if k in old.get(tid, {})},
                                after={"redirect_to": target}, reason=row.get("status_reason") or "; ".join(map(str, row.get("issues_found", []))),
                                issues_found=row.get("issues_found", []),
                                request_ids=row.get("request_ids", []), actor="skill"))
            if not target:
                checks.append(f"{tid}: merge without merge_into")
            continue
        if not row.get("status_reason") and row.get("issues_found"):
            row["status_reason"] = "; ".join(map(str, row["issues_found"]))
        if not row.get("status_reason"):
            checks.append(f"{tid}: empty status_reason (say why collected/pending and what changed)")
        for al in row.get("aliases", []) or []:
            if norm(al) and norm(al) not in material_text:
                checks.append(f"{tid}: alias '{al}' not attested in the materials; drop it or put the explanation in usage_boundary")
        item = {"term_id": tid, "zh": row.get("zh", ""), "en": row.get("en", ""), "subfield": row.get("subfield") or subfield,
                "definition": row.get("definition", ""), "usage_boundary": row.get("usage_boundary", ""),
                "aliases": row.get("aliases", []), "evidence_ids": [],
                "status": clean_choice(row.get("status"), "pending"), "status_reason": row.get("status_reason", ""),
                "review_status": "not_reviewed"}
        langs, verified = set(), 0
        for n, sup in enumerate(row.get("supports", []), 1):
            if not isinstance(sup, dict):
                continue
            oid = sup.get("old_evidence_id")
            if oid:
                e = dict(old_ev.get(oid, {"evidence_id": oid}))
                e["term_id"] = tid
                e["verification"] = verdicts.get(oid, "carried_over_unchecked")
                e["work_id"] = e.get("work_id") or get(src_by.get(e.get("source_id"), {}), ("work_id",))
                e["concept_note"] = sup.get("concept_note") or e.get("concept_note", "")
                evidence.append(e)
                if e["verification"] in ("no_literature_source", "not_in_materials"):
                    # kept for the audit trail, but never counted as support for the entry
                    item.setdefault("rejected_evidence_ids", []).append(oid)
                    continue
                item["evidence_ids"].append(oid)
                if e["verification"] == "verbatim":
                    verified += 1
                    langs.add(get(src_by.get(e.get("source_id"), {}), ("language", "lang"), "?"))
                continue
            sid, xid = sup.get("source_id"), sup.get("excerpt_id")
            if not sid:
                continue
            ex = ex_by.get((sid, xid))
            if ex is None and sid in src_by:  # locate by quote
                for (s2, x2), e2 in ex_by.items():
                    if s2 == sid and sup.get("quote") and norm(sup["quote"]) in norm(get(e2, ("quote", "text"), "")):
                        ex, xid = e2, x2
                        break
            full = get(ex or {}, ("quote", "text"), "")
            quote = sup.get("quote") or full
            if ex is not None and norm(quote) in norm(full):
                ver = "verbatim"
            elif quote and norm(quote) in norm(card_text):
                ver = "verbatim_in_card"
            else:
                ver = "unanchored"
                checks.append(f"{tid}: quote not found verbatim in {sid}/{xid}: {quote[:60]}")
            eid = f"EV-{tid}-{n:02d}"
            evidence.append(dict(evidence_id=eid, term_id=tid, source_id=sid,
                                 work_id=get(src_by.get(sid, {}), ("work_id",)), excerpt_id=xid, quote=quote,
                                 locator=sup.get("locator") or get(ex or {}, ("locator", "location", "page"), ""),
                                 support_type=clean_choice(sup.get("support_type"), "term_usage"),
                                 concept_note=sup.get("concept_note", ""), verification=ver))
            item["evidence_ids"].append(eid)
            if ver != "unanchored":
                verified += 1
                langs.add(get(src_by.get(sid, {}), ("language", "lang"), "?"))
        if item["status"] == "collected":
            gaps = [k for k in ("zh", "en", "definition", "usage_boundary") if not item[k]]
            if not verified or gaps:
                item["status"] = "pending"
                item["status_reason"] = (item["status_reason"] + " " if item["status_reason"] else "") + \
                    f"[build.py] demoted: {'no verified evidence' if not verified else 'missing ' + ','.join(gaps)}."
                checks.append(f"{tid}: demoted to pending ({item['status_reason']})")
            elif not ({"zh", "en"} <= langs or any(e.get("support_type") == "bilingual_mapping" for e in evidence if e.get("term_id") == tid)):
                checks.append(f"{tid}: collected but evidence covers only {sorted(langs)}; state the bilingual basis in status_reason")
        (terms if item["status"] == "collected" else pending).append(item)
        before = old.get(tid)
        if before is None:
            ch_action = "add" if item["status"] == "collected" else "add_pending"
        elif item["status"] == "pending" and before.get("status") != "pending":
            ch_action = "move_to_pending"
        else:
            ch_action = "revise"
        if before is None:
            changes.append(dict(change_id=f"CH-{len(changes)+1:02d}", action=ch_action, term_id=tid, before=None,
                                after={k: item[k] for k in FIELDS}, reason=item["status_reason"],
                                request_ids=row.get("request_ids", []), evidence_ids=item["evidence_ids"], actor="skill"))
        else:
            diff = {k: (before.get(k), item.get(k)) for k in FIELDS if k != "subfield" and before.get(k) != item.get(k)}
            if diff:
                changes.append(dict(change_id=f"CH-{len(changes)+1:02d}", action=ch_action, term_id=tid,
                                    before={k: v[0] for k, v in diff.items()}, after={k: v[1] for k, v in diff.items()},
                                    reason=item["status_reason"], issues_found=row.get("issues_found", []),
                                    request_ids=row.get("request_ids", []), evidence_ids=item["evidence_ids"], actor="skill"))
    missing_ids = sorted(set(old) - seen)
    for m in missing_ids:
        checks.append(f"old ID {m} has no disposition (keep, revise, merge or to_pending)")
    targets = {c["merged_into"] for c in changes if c["action"] == "merge"}
    for t in targets:
        if t and t not in {x["term_id"] for x in terms + pending}:
            checks.append(f"merge target {t} is not in the new table")
    answers = ws.get("request_answers", [])
    for r in answers:
        if clean_choice(r.get("outcome"), "") == "" or not r.get("answer"):
            checks.append(f"change request {r.get('request_id')} has no outcome/answer")
    known = {e["evidence_id"] for e in evidence}
    for t in terms + pending:
        for eid in t["evidence_ids"]:
            if eid not in known:
                checks.append(f"{t['term_id']} cites unknown evidence {eid}")

    # ---------- write
    out.mkdir(parents=True, exist_ok=True)
    version = ws.get("library_version") or ("1.0" if not old else f"{old_doc.get('library_version', '1.0')}+rev1")
    dump(out / "terms.json", {"library_version": version, "case_id": spec.get("case_id"), "subfield": subfield,
                              "status_note": "collected = accepted by the compiler of this table; review_status is separate.",
                              "terms": terms})
    dump(out / "pending.json", {"library_version": version, "terms": pending})
    used = {}
    for e in evidence:
        used.setdefault(e.get("source_id"), set()).add(e.get("excerpt_id"))
    src_out = []
    for s in sources:
        d = dict(s)
        d["cited_excerpt_ids"] = sorted(x for x in used.get(get(s, ("source_id", "id")), set()) if x)
        src_out.append(d)
    works = {}
    for s in sources:
        works.setdefault(get(s, ("work_id",)) or get(s, ("source_id", "id")), []).append(get(s, ("source_id", "id")))
    dump(out / "sources.json", {"sources": src_out, "works": [{"work_id": k, "source_ids": v} for k, v in works.items()],
                                "independent_work_count": len(works)})
    dump(out / "evidence.json", {"evidence": evidence})
    cited_old = {e.get("evidence_id") for e in evidence}
    retired = [dict(evidence_id=k, term_id=v.get("term_id"), verification=verdicts.get(k, "not_checked"),
                    note="old evidence record not carried into the new version")
               for k, v in old_ev.items() if k not in cited_old]
    dump(out / "changes.json", {"from_version": old_doc.get("library_version") if old else None, "to_version": version,
                                "changes": changes, "retired_old_evidence": retired, "request_answers": answers})
    started = ws.get("started_at") or now()
    dump(out / "run-log.json", {
        "case_id": spec.get("case_id"), "mode": spec.get("mode"), "input": pos[0],
        "material_version": spec.get("material_version"), "model": model,
        "tools": ["shell", "python3 scripts/scan.py", "python3 scripts/build.py"], "network_used": False,
        "network_policy": spec.get("network_policy"), "started_at": started, "finished_at": now(),
        "human_revisions": [], "actor": "skill (automatic)",
        "counts": {"collected": len(terms), "pending": len(pending), "evidence": len(evidence),
                   "changes": len(changes), "independent_works": len(works),
                   "target_term_count": spec.get("target_term_count")},
        "checks_open": checks, "known_limitations": ws.get("limitations", []),
        "unfinished": [r.get("request_id") for r in answers if clean_choice(r.get("outcome"), "") != "done"]})
    lines = [f"# {spec.get('case_id')} {spec.get('title', '')} — summary", "",
             f"- Mode: {spec.get('mode')}; subfield: {subfield}; target {spec.get('target_term_count')} terms.",
             f"- Collected: {len(terms)}; pending: {len(pending)}; evidence records: {len(evidence)}; "
             f"independent works cited: {len({e.get('work_id') or e.get('source_id') for e in evidence})}.",
             f"- Network: not used (offline materials only). Model: {model}.", ""]
    if ws.get("summary_notes"):
        lines += [ws["summary_notes"], ""]
    lines += ["## Collected terms", "", "| ID | 中文 | English | 使用边界 | 证据 |", "|---|---|---|---|---|"]
    lines += [f"| {t['term_id']} | {t['zh']} | {t['en']} | {t['usage_boundary']} | {', '.join(t['evidence_ids'])} |" for t in terms]
    lines += ["", "## Pending", ""] + ([f"- {t['term_id']} {t['zh']}/{t['en']}: {t['status_reason']}" for t in pending] or ["- none"])
    if changes:
        lines += ["", "## Changes", ""]
        for c in changes:
            lines.append(f"- {c['change_id']} {c['action']} {c['term_id']}"
                         + (f" -> {c.get('merged_into')}" if c.get("merged_into") else "")
                         + (f" (requests {', '.join(c['request_ids'])})" if c.get("request_ids") else "")
                         + f": {c.get('reason', '')}")
    issue_rows = [r for r in rows if r.get("issues_found") and r.get("term_id") in old]
    if issue_rows:
        lines += ["", "## Issues found in the old table (per ID)", ""]
        for r in issue_rows:
            lines.append(f"- {r['term_id']} {r.get('zh', '')}/{r.get('en', '')}: " + "; ".join(map(str, r["issues_found"])))
    if answers:
        lines += ["", "## Requests", ""] + [f"- {r.get('request_id')} [{r.get('outcome')}]: {r.get('answer')}" for r in answers]
    lines += ["", "## Limitations and unfinished parts", ""] + ([f"- {x}" for x in ws.get("limitations", [])] or ["- none recorded"])
    if checks:
        lines += ["", "## Open checks", ""] + [f"- {c}" for c in checks]
    (out / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    with (out / "terms.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["term_id", "status", "zh", "en", "definition", "usage_boundary", "aliases", "evidence_id",
                    "source_id", "quote", "locator"])
        ev_by = {e["evidence_id"]: e for e in evidence}
        for t in terms + pending:
            for eid in t["evidence_ids"] or [""]:
                e = ev_by.get(eid, {})
                w.writerow([t["term_id"], t["status"], t["zh"], t["en"], t["definition"], t["usage_boundary"],
                            "; ".join(t["aliases"]), eid, e.get("source_id", ""), e.get("quote", ""), e.get("locator", "")])
    raw = out / "raw"
    raw.mkdir(exist_ok=True)
    dump(raw / "worksheet.json", ws)
    first = raw / "first-automatic-output"
    if not first.exists():
        first.mkdir()
        for f in ("terms.json", "pending.json", "evidence.json", "changes.json"):
            shutil.copy(out / f, first / f)
    if result:
        dump(result, {"case_id": spec.get("case_id"), "output_dir": str(out),
                      "output_files": sorted(str(p.relative_to(out)) for p in out.rglob("*") if p.is_file()),
                      "collected": len(terms), "pending": len(pending), "open_checks": len(checks)})
    print(f"WROTE {out}: collected={len(terms)} pending={len(pending)} evidence={len(evidence)} changes={len(changes)}")
    print("CHECKS: none" if not checks else "CHECKS (fix in the worksheet and re-run):\n  " + "\n  ".join(checks))


if __name__ == "__main__":
    main()
