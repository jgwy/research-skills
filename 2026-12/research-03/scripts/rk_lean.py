#!/usr/bin/env python3
"""Compact output stage of the research kit (called by rk_finalize.py).

Each fact is written once: conclusions, stages, gaps, uncertainty, screening decisions and evidence rows (verbatim
quote + anchor) in result.json; bibliography and theme assignment per source in sources.csv; the year x theme table in
year_counts.csv; checks, absence-search hits and re-run notes in report.md. Result blocks are not cut: a part that does not fit
moves whole to another delivered file and is listed under `omitted`.
"""
import csv
import json
import re

RESULT_TARGET = 20000  # bytes; above it whole parts move to another delivered file
QUOTES_LIMIT = 22000   # the verbatim quotes are the last part to move


def drop_empty(d):
    return {k: v for k, v in d.items() if v not in (None, "", [], {}, "n/a")}


def dumps(o):
    def one(v):
        return json.dumps(v, ensure_ascii=False, separators=(", ", ": "))

    def val(v, ind):
        pad = " " * ind
        if isinstance(v, dict) and v and ind <= 2 and len(one(v)) > 120:
            return "{\n" + ",\n".join("%s %s: %s" % (pad, one(k), val(x, ind + 1)) for k, x in v.items()) + "}"
        if isinstance(v, list) and v and len(one(v)) > 120 and any(isinstance(x, (dict, list)) for x in v):
            return "[\n" + ",\n".join("%s %s" % (pad, one(x)) for x in v) + "]"
        return one(v)
    return "{\n" + ",\n".join(" %s: %s" % (one(k), val(v, 1)) for k, v in o.items()) + "\n}\n"


RULES = [
    ("status", r"^(run_?)?status$|status_?reason|run_state"),
    ("summary", r"^summary$|^摘要$|^总结$"),
    ("gaps", r"gap|空白|open_?(problem|question)"),
    ("conflicts", r"conflict|contradict|冲突|争议"),
    ("uncertainty", r"uncertain|bias|limit|boundar|unknown|cannot|risk|caveat|不确定|偏倚|局限|边界"),
    ("evidence", r"evidence|matrix|citation|locat|provenance|traceab|证据|回链"),
    ("screening", r"screen|inclusion|exclusion|eligib|prisma|selection|纳排|筛选"),
    ("representative", r"representative|landmark|key_?(paper|work)|代表"),
    ("stages", r"theme|topic|cluster|stage|phase|evolution|主题|阶段|演化"),
    ("trend", r"trend|year|time|temporal|annual|count|distribution|frontier|趋势|年度|时间|前沿"),
    ("search", r"search|query|retriev|strateg|tool|log|trace|step|replay|rerun|reproduc|检索|复跑|调用|日志"),
    ("claims", r"product|result|review|synthesis|conclusion|finding|assessment|answer|report|output|deliverable|"
               r"recommend|研究产物|结论|结果"),
]


def section_of(key, desc):
    for text in (str(key).lower(), str(desc or "").lower()):
        for name, rx in RULES:
            if re.search(rx, text) and not (text != str(key).lower() and name in ("status", "summary")):
                return name
    return "claims"


def build(x):
    """x: dict prepared by rk_finalize.py. Writes result.json, sources.csv (evidence_matrix.csv when needed).
    Returns (result, omitted list, extra report sections)."""
    ev, prof, C, syn = x["ev"], x["prof"], x["C"], x["syn"]
    out = x["out"]
    rows = []
    for e in ev.values():
        r = drop_empty({k: e.get(k) for k in ("id", "source", "pid", "quote", "field", "value", "answers", "direction",
                                              "strength", "note")})
        if not e.get("verified"):
            r["verified"] = False
        rows.append(r)
    claims = []
    for c in x["claims"]:
        r = {k: v for k, v in c.items() if k != "evidence_verified"}
        bad = [i for i in x["ids_of"](c.get("evidence")) if i not in (c.get("evidence_verified") or [])]
        if bad:
            r["unverified_evidence"] = bad
        claims.append(drop_empty(r))
    gaps = []
    for g in x["gaps"]:
        ab = g.get("absence_check")
        drop = ("absence_check", "searched", "hits_explained") if ab else ("absence_check",)
        r = {k: v for k, v in g.items() if k not in drop}
        if ab:
            r["absence_search"] = "%d hit(s) in %d sources (regex and reading: report.md)" % (ab["hits"], ab[
                "sources_searched"])
        gaps.append(drop_empty(r))
    stages = [drop_empty(s) if isinstance(s, dict) else s for s in prof.get("stages") or []]
    evolution = [drop_empty(s) if isinstance(s, dict) else s for s in prof.get("evolution") or []]
    t = prof.get("trend") or {}
    trend = drop_empty({k: t.get(k) for k in ("unit_of_count", "year_basis", "span", "studies_with_year", "missing_year",
                                              "excluded_by_screening", "duplicates_not_counted", "small_n_warning")})
    if t.get("year_table"):
        trend["years"] = [{"year": r["year"], "studies": r["studies"], "cumulative": r["cumulative"], "ids": r["ids"]}
                          for r in t["year_table"]]
        trend["by_theme"] = "year_counts.csv"
    sb = t.get("date_basis_sensitivity") or {}
    if sb.get("rows"):
        trend["date_basis_sensitivity"] = {"note": sb.get("note"), "bases": sb.get("bases"),
                                           "shifted": sb.get("shifted"), "table": "year_counts_sensitivity.csv"}
    if t.get("windows"):
        trend["windows"] = [{"window": w["window"], "studies": w["studies"], "studies_per_year": w["per_year"],
                             "theme_share_pct": {k: v["share_pct"] for k, v in w["themes"].items() if v["n"]},
                             "emerging": w["emerging"], "absent_after_presence": w["absent_after_presence"]}
                            for w in t["windows"]]
    decisions = [drop_empty({"id": d.get("id") or d.get("record"), "source": d.get("source"), "stage1": d.get("stage1"),
                             "final": d.get("stage2") or d.get("final") or d.get("decision"),
                             "criterion": ", ".join(x["ids_of"](d.get("criterion") or d.get("criteria"))),
                             "reason": d.get("reason") or d.get("rationale"), "pid": d.get("pid")})
                 for d in x["decisions"]]
    for d in decisions:
        if d.get("final") and d.get("stage1") == d["final"]:
            d.pop("stage1")
    unc = x["unc"]
    calls = x["tool_log"]
    blocks = {
        "claims": claims,
        "stages": drop_empty({"stages": stages, "evolution": evolution}),
        "trend": trend,
        "representative": None,
        "conflicts": [drop_empty(k) for k in x["conflicts"]],
        "gaps": gaps,
        "uncertainty": drop_empty({"items": unc["uncertainty"], "cannot_determine": unc["cannot_determine"],
                                   "exceptions": unc["exceptions"], "human_review": unc["human_review"]}),
        "evidence": rows,
        "screening": drop_empty({"criteria": x["crit"], "decisions": decisions, "flow": x["flow"]}),
        "search": drop_empty({"plan": syn.get("search_plan") or syn.get("search_strings"),
                              "calls_logged": len(calls), "tools": sorted({str(c.get("tool")) for c in calls
                                                                           if isinstance(c, dict)}),
                              "detail": "report.md (kit calls)"}),
    }
    keys = [(k, d) for k, d in x["contract"] if k != "case_id"]
    secs = {k: section_of(k, d) for k, d in keys}
    if "screening" not in secs.values():  # every decision with its reason is in sources.csv; here the non-included ones
        inc = [d["id"] for d in decisions if re.search(r"inclu", str(d.get("final"))) and not re.search(
            r"exclu", str(d.get("final")))]
        blocks["screening"] = drop_empty({"criteria": x["crit"], "included": inc, "not_included": [
            d for d in decisions if d["id"] not in inc], "flow": x["flow"]})
    if "representative" in secs.values():
        reps = []
        for s in stages:
            for r in x["as_list"](s.get("representative"), "items"):
                reps.append(dict(r, stage=s.get("id")) if isinstance(r, dict) else {"source": r, "stage": s.get("id")})
            s.pop("representative", None)
        blocks["representative"] = reps
    if "conflicts" not in secs.values() and not blocks["conflicts"]:
        blocks.pop("conflicts")
    custom = syn.get("contract") if isinstance(syn.get("contract"), dict) else {}
    omitted = [{"what": "title, DOI, parse status, theme assignment, screening decision and reason per source", "where": "sources.csv"},
               *([{"what": "studies per year and theme", "where": "year_counts.csv"}] if "year_counts.csv" in x["files"]
                 else []),
               {"what": "open check messages (up to 80), anchor repairs, absence-search hit anchors (first 12), kit calls (shortened)", "where": "report.md"},
               {"what": "report as PDF/HTML and figures", "where": "not produced (text deliverables only)"}]
    repeated = [k for k, _ in keys if custom.get(k) and section_of(k, "") != "claims" and blocks.get(secs[k])]
    if repeated:
        omitted.append({"what": "free-text notes for keys a block already covers (%s)" % ", ".join(repeated),
                        "where": "run workspace synthesis.json only"})
    files, sections = ["result.json", "report.md", "sources.csv"] + x["files"], []

    def assemble():
        res = {"case_id": x["case_id"], "status": x["status"], "status_reason": x["status_reason"],
               "summary": x["summary"]}
        owner = {}
        for k, _ in keys:
            sec = secs[k]
            if sec == "status":
                if k not in res:
                    res[k] = x["status_reason"] if "reason" in str(k).lower() else x["status"]
                continue
            if sec == "summary":
                res[k] = x["summary"]
                continue
            val = blocks.get(sec)
            note = custom.get(k) if section_of(k, "") == "claims" or val in (None, [], {}) else None
            if val in (None, [], {}):
                res[k] = note or ("none recorded" if sec in ("conflicts", "gaps") else {"see": "claims"})
            elif sec in owner:
                res[k] = drop_empty({"see": owner[sec], "note": note})
            else:
                owner[sec] = k
                res[k] = val if not note else (dict(val, note=note) if isinstance(val, dict) else
                                               {"items": val, "note": note})
        for b, v in blocks.items():
            if b not in owner and v not in (None, [], {}):
                res[b if b not in res else "kit_" + b] = v
        res["question"] = syn.get("question")
        res["verification"] = {k: x["ver"].get(k) for k in ("evidence_rows", "evidence_verified", "claims",
                                                            "claims_with_verified_evidence", "sources", "records",
                                                            "screened", "errors", "warnings")}
        res["omitted"] = omitted
        res["artifacts"] = files
        return res

    def review_moved():
        u = blocks["uncertainty"]
        lines = []
        for k in ("exceptions", "human_review"):
            for it in u.pop(k, []) or []:
                lines.append("- %s: %s" % (k, "; ".join("%s: %s" % kv for kv in it.items()) if isinstance(it, dict)
                                          else it))
        if lines:
            sections.append(("Exceptions and items for human review", lines))
            omitted.append({"what": "exceptions and human-review items", "where": "report.md"})

    COLS = ["id", "source", "pid", "quote", "field", "value", "answers", "direction", "strength", "note", "verified"]

    def matrix_csv(cols):
        with open(out / "evidence_matrix.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
            w.writeheader()
            for r in rows:
                w.writerow(dict(r, verified=r.get("verified", True)))
        if "evidence_matrix.csv" not in files:
            files.append("evidence_matrix.csv")

    def fields_moved():
        matrix_csv(["id", "source", "field", "value", "answers", "direction", "strength", "note"])
        blocks["evidence"] = [drop_empty({k: r.get(k) for k in ("id", "source", "pid", "quote", "verified")})
                              for r in rows]
        omitted.append({"what": "comparison fields per evidence row (field, value, direction, strength, note)",
                        "where": "evidence_matrix.csv"})

    def evidence_moved():
        matrix_csv(COLS)
        blocks["evidence"] = {"see": "evidence_matrix.csv", "rows": len(rows), "ids_by_source": {
            s: [r["id"] for r in rows if r["source"] == s] for s in dict.fromkeys(r["source"] for r in rows)},
            "note": "each row there: source, paragraph anchor, verbatim quote, field, value, direction, strength"}
        omitted[-1] = {"what": "evidence rows (quotes and comparison fields)", "where": "evidence_matrix.csv"}

    for p in ("evidence_matrix.csv", "screening_log.csv", "verification.json", "tool_log.json"):
        if (out / p).exists():
            (out / p).unlink()
    for st in (None, review_moved, fields_moved, evidence_moved):
        if st:
            st()
        res = assemble()
        if len(dumps(res).encode("utf-8")) <= RESULT_TARGET:
            break
        if st is fields_moved and len(dumps(res).encode("utf-8")) <= QUOTES_LIMIT:
            break
    theme = {}
    for a in t.get("theme_assignment") or []:
        sid = C.key(a.get("source") or a.get("id"))
        if sid in theme:  # another record of the same source
            continue
        th = a.get("themes") or a.get("theme")
        theme[sid] = ("; ".join(th) if isinstance(th, list) else str(th or ""), a.get("basis", ""))
    dec = {}
    for d in x["decisions"]:
        for k in x["ids_of"](d.get("source")) + x["ids_of"](d.get("id")):
            v = [str(d.get("id") or ""), str(d.get("stage2") or d.get("final") or d.get("decision") or d.get("stage1") or ""),
                 ", ".join(x["ids_of"](d.get("criterion") or d.get("criteria"))), d.get("reason") or d.get("rationale") or ""]
            if v not in dec.setdefault(C.key(k), []):
                dec[C.key(k)].append(v)

    def dcols(keys):
        vs = []
        for k in keys:
            vs += [v for v in dec.get(C.key(k), []) if v not in vs]
        return [" | ".join("%s: %s" % (v[0], v[n]) if len(vs) > 1 else v[n] for v in vs) for n in (1, 2, 3)]
    with open(out / "sources.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["source", "records", "title", "year", "doi", "parse_status", "themes", "theme_basis", "evidence_ids",
                    "decision", "criterion", "reason"])
        seen = set()
        for r in x["rows"]:
            seen.update([r["source"]] + list(r["records"]))
            th = theme.get(r["source"], ("", ""))
            w.writerow([r["source"], ";".join(r["records"]), r["title"], r["year"], r["doi"], r["parse_status"], th[0],
                        th[1], " ".join(r["evidence_ids"])] + dcols([r["source"]] + list(r["records"])))
        for rec in C.meta.get("records", []):
            if rec["rid"] not in seen:
                w.writerow(["", rec["rid"], rec.get("title"), rec.get("year"), rec.get("doi"), "record only", "", "", ""] +
                           dcols([rec["rid"]]))
    (out / "result.json").write_text(dumps(res), encoding="utf-8")
    return res, omitted, sections


def report(x, res, omitted, sections):
    ver, t = x["ver"], x["prof"].get("trend") or {}
    L = ["# %s\n" % (x["syn"].get("title") or x["syn"].get("question") or "Evidence-linked research report")]
    L.append("case_id: %s | status: **%s** | %s profile `%s`\n" % (x["case_id"], x["status"], ver["kit"], ver["profile"]))
    L.append("## Summary\n\n%s\n" % (x["summary"] or ""))
    L.append("## Where things are\n")
    L.append("- `result.json`: conclusions, stages, gaps, uncertainty, screening and evidence rows (keys: %s). Claims cite "
             "E ids; an E row gives source, paragraph anchor and verbatim quote." % ", ".join(
                 "`%s`" % k for k in res if k not in ("case_id", "status", "status_reason", "summary", "verification",
                                                     "omitted", "artifacts", "question")))
    L.append("- `sources.csv`: bibliography, parse status, themes and their basis, evidence ids, screening decision and reason per source.")
    if "year_counts.csv" in x["files"]:
        L.append("- `year_counts.csv`: studies per year, cumulative and per theme.")
    if "year_counts_sensitivity.csv" in x["files"]:
        L.append("- `year_counts_sensitivity.csv`: the same studies counted by record year, online-first date, earliest version and per record (versions not merged).")
    if "window_themes.csv" in x["files"]:
        L.append("- `window_themes.csv`: studies, studies per year and theme counts/shares per time window.")
    L.append("")
    if t.get("year_table"):
        th = t["themes"]
        L.append("## Studies per year and theme (computed)\n")
        L.append("| year | studies | " + " | ".join(th) + " |\n|" + "-|" * (2 + len(th)))
        for r in t["year_table"]:
            L.append("| %s | %s | %s |" % (r["year"], r["studies"], " | ".join(str(r.get(k, 0)) for k in th)))
        L.append("")
    sb = t.get("date_basis_sensitivity") or {}
    if sb.get("rows"):
        L.append("## Date-basis sensitivity (computed)\n")
        L.append("| year | record year (versions merged) | online-first | earliest version | all records |\n|-|-|-|-|-|")
        for r in sb["rows"]:
            L.append("| %s | %s | %s | %s | %s |" % (r["year"], r["record_year"], r["online_first"],
                                                   r["earliest_version"], r["all_versions"]))
        L.append("\n%s\n" % sb.get("note", ""))
    if t.get("windows"):
        th = t.get("themes") or []
        L.append("## Time windows and theme shares (computed)\n")
        L.append("| window | studies | per year | " + " | ".join(th) + " |\n|" + "-|" * (3 + len(th)))
        for w in t["windows"]:
            L.append("| %s | %s | %s | %s |" % (w["window"], w["studies"], w["per_year"], " | ".join(
                "%d (%s%%)" % (w["themes"][k]["n"], w["themes"][k]["share_pct"]) for k in th)))
        L.append("")
    if ver["absence_checks"]:
        L.append("## Absence searches behind the gaps (regex re-run over every source)\n")
        for a in ver["absence_checks"]:
            L.append("- %s `%s`: %d hit(s) in %d sources%s" % (a["gap"], a["regex"], a["hits"], a["sources_searched"], (
                (" (first 12)" if a["hits"] > 12 else "") + ": " + ", ".join(a["hit_anchors"])) if a["hits"] else ""))
            why = [g.get("hits_explained") or g.get("note") for g in x["gaps"] if g.get("id") == a["gap"]]
            if why and why[0]:
                L.append("  - why they do not close the gap: %s" % why[0])
        L.append("")
    for title, lines in sections:
        L += ["## " + title + "\n"] + lines + [""]
    L.append("## Verification\n")
    L.append("Quotes verified verbatim %s/%s; claims linked to verified evidence %s/%s; errors %s, warnings %s." % (
        ver["evidence_verified"], ver["evidence_rows"], ver["claims_with_verified_evidence"], ver["claims"], ver["errors"],
        ver["warnings"]))
    for i in ver["issues"]:
        if i.get("severity") in ("error", "warn"):
            L.append("- %s [%s] %s: %s" % (i["severity"], i["check"], i["where"], i["problem"]))
    for r in ver["anchor_repairs"]:
        L.append("- repaired: %s" % r)
    L.append("\n## Kit calls and re-run\n")
    for c in x["tool_log"]:
        if isinstance(c, dict):
            a = c.get("args")
            L.append("- %s %s -> %s" % (c.get("tool"), json.dumps(a, ensure_ascii=False) if a else "", str(
                c.get("result", ""))[:160]))
    L.append("\nRe-run: rk_prepare.py (inventory, anchors) -> screening.json, evidence.json, synthesis.json -> "
             "rk_finalize.py. Check one quote: `rk_find.py --show SOURCE:ANCHOR`.")
    L.append("\n## Not delivered or moved\n")
    L += ["- %s: %s" % (o["what"], o["where"]) for o in omitted]
    return "\n".join(L) + "\n"
