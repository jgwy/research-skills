#!/usr/bin/env python3
"""Step 6: assemble /app/output/result.json (every output_contract key + case_id) and the reviewable
companion records: deck_plan.md, evidence_map.csv, speaker_script.md, qa_prep.md, change_log.md.
Safe to run at any stage: missing pieces are reported as exceptions and status becomes "partial".

Usage: python3 finalize.py [--case /input/case.json] [--work /app/work] [--out /app/output] [--pptx presentation.pptx]
"""
import csv, datetime, json, re, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402


def main():
    args = C.parse_args([("--pptx", {"default": "presentation.pptx"})])
    work, out = Path(args.work), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    case = C.load_json(args.case, {}) or {}
    insp = C.load_json(work / "inspect.json", {}) or {}
    plan = C.load_json(work / "plan.json", {}) or {}
    qa = C.load_json(work / "qa.json", {}) or {}
    pc = C.load_json(work / "plan_check.json", {}) or {}
    bl = C.load_json(work / "build_log.json", {}) or {}
    rc = C.load_json(work / "render_check.json", {}) or {}
    meta = plan.get("meta", {})
    slides = plan.get("slides", [])
    qs = qa.get("questions") or plan.get("qa") or []
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    pptx = out / args.pptx
    pdf = Path(rc.get("pdf", "")) if rc.get("pdf") else None
    ver = {}
    for v in pc.get("verified", []):
        if "slide" in v:
            ver[(v["slide"], v["evidence"])] = v

    # ------------------------------------------------ content map / evidence map
    content_map, rows = [], []
    for i, s in enumerate(slides, 1):
        evs = []
        for j, e in enumerate(s.get("evidence") or [], 1):
            v = ver.get((i, j), {})
            evs.append({"source": e.get("source"), "location": e.get("loc"), "quote": e.get("quote"),
                        "verified_in_source": v.get("found"), "verified_page": v.get("found_page"),
                        "supports": e.get("supports") or "slide claim"})
            rows.append([i, s.get("role"), s.get("title"), e.get("supports") or "slide claim", e.get("source"), e.get("loc"),
                         v.get("found_page"), "yes" if v.get("found") else ("no" if v else "not checked"), e.get("quote"), s.get("strength")])
        fig = s.get("figure") or {}
        fig_log = next((f for f in bl.get("figures", []) if f.get("slide") == s.get("no")), {})
        content_map.append({
            "slide": i, "role": s.get("role"), "claim": s.get("title"), "bullets": s.get("bullets") or [],
            "figure": ({"ref": fig.get("ref"), "source": fig.get("source"), "page": fig.get("page"),
                        "embedded": bool(fig_log.get("ok") or fig_log.get("method") == "provided file"),
                        "crop": fig_log.get("bbox_pt"), "error": fig_log.get("error") or fig_log.get("reason")} if fig and fig.get("ref") not in (None, "", "none") else None),
            "evidence": evs, "evidence_strength": s.get("strength"), "seconds": s.get("seconds"),
            "speaker_notes": s.get("notes"), "change": s.get("change"), "base_slide": s.get("base_slide")})
    with open(out / "evidence_map.csv", "w", newline="", encoding="utf8") as f:
        w = csv.writer(f)
        w.writerow(["slide", "role", "slide_claim", "supports", "source", "claimed_location", "verified_page", "quote_verified", "verbatim_quote", "strength"])
        w.writerows(rows)

    # ------------------------------------------------ markdown records
    lang_zh = str(meta.get("language", "")).lower().startswith("zh") or C.is_cjk(meta.get("audience", ""))
    tsum, cum = 0, []
    for s in slides:
        tsum += float(s.get("seconds") or 0)
        cum.append(tsum)
    md = [f"# Talk plan: {meta.get('title', '')}", "",
          f"- Case: {case.get('case_id')}  ", f"- Occasion / mode: {meta.get('occasion', '')} / {bl.get('mode', meta.get('base', 'generate'))}  ",
          f"- Audience: {meta.get('audience', '')}  ", f"- Audience needs: {meta.get('audience_needs', '')}  ",
          f"- Duration: {meta.get('duration_min')} min; slides: {len(slides)} (required {meta.get('slide_count_required')})  ",
          f"- Goal: {meta.get('goal', '')}", ""]
    if meta.get("goal_checks"):
        md += ["## Goal checks (how we know the talk achieved its goal)"] + [f"- {g}" for g in meta["goal_checks"]] + [""]
    if meta.get("storyline"):
        st = meta["storyline"]
        md += ["## Storyline", ("\n".join(f"{k + 1}. {x}" for k, x in enumerate(st)) if isinstance(st, list) else str(st)), ""]
    md += ["## Slide-by-slide (time budget)", "| # | role | headline claim | evidence strength | s | cum. |", "|---|---|---|---|---|---|"]
    for i, s in enumerate(slides, 1):
        md.append(f"| {i} | {s.get('role', '')} | {str(s.get('title', '')).replace('|', '/')} | {s.get('strength', '')} | {s.get('seconds', '')} | {int(cum[i - 1]) if cum else ''} |")
    if plan.get("omitted"):
        md += ["", "## Left out of the talk (and why)"] + [f"- {o.get('content', o) if isinstance(o, dict) else o}: {o.get('reason', '') if isinstance(o, dict) else ''}" for o in plan["omitted"]]
    (out / "deck_plan.md").write_text("\n".join(md) + "\n", encoding="utf8")
    sp = [f"# Speaker script — {meta.get('title', '')}", ""]
    for i, s in enumerate(slides, 1):
        sp += [f"## Slide {i} ({s.get('seconds', '?')} s) — {s.get('title', '')}", s.get("notes", ""), ""]
        if s.get("transition"):
            sp += [f"_Transition:_ {s['transition']}", ""]
    (out / "speaker_script.md").write_text("\n".join(sp), encoding="utf8")
    qm = [f"# Q&A preparation — {meta.get('title', '')}", ""]
    for k, q in enumerate(qs, 1):
        qm += [f"## Q{k} [{q.get('type', '')}] {q.get('q') or q.get('question', '')}", f"Answer: {q.get('answer', '')}",
               f"Refer to slide(s): {q.get('slides', [])}" + (f"; backup: {q.get('backup')}" if q.get("backup") else "")]
        for e in q.get("evidence") or []:
            qm.append(f"- Evidence: {e.get('source', '')} {e.get('loc', '')}: \"{e.get('quote', '')}\"")
        qm.append("")
    (out / "qa_prep.md").write_text("\n".join(qm), encoding="utf8")

    # ------------------------------------------------ exceptions
    exceptions = []
    for e in bl.get("exceptions", []):
        exceptions.append({"type": e.get("type"), "slide": e.get("slide"), "detail": e.get("detail"), "handling": "recorded; see slide placeholder / notes"})
    for e in rc.get("exceptions", []):
        exceptions.append({"type": e.get("type"), "detail": e.get("detail"), "handling": "recorded"})
    for e in pc.get("errors", []):
        exceptions.append({"type": "plan_check_error_unresolved", "detail": e})
    for v in pc.get("verified", []):
        if not v.get("found"):
            exceptions.append({"type": "unverified_quote", "detail": f"slide {v.get('slide', 'QA ' + str(v.get('qa')))}: quote not found verbatim in source text", "handling": "treat claim as unverified"})
    for s in insp.get("sources", []):
        if s.get("warning"):
            exceptions.append({"type": "source_extraction", "detail": f"{s['source_id']}: {s['warning']}"})
    for u in plan.get("uncertainties", []) or []:
        exceptions.append({"type": "uncertainty", "detail": u if isinstance(u, str) else json.dumps(u, ensure_ascii=False)})
    if not insp.get("templates"):
        exceptions.append({"type": "template_missing", "detail": "no target template file detected in /input"})

    # ------------------------------------------------ compliance
    checks = list(rc.get("checks", []))
    checks.insert(0, {"check": "plan_check (counts, timing, evidence, numbers, notes, QA)", "result": "pass" if pc and not pc.get("errors") else ("fail" if pc else "not_checked"),
                      "detail": f"{len(pc.get('errors', []))} errors, {len(pc.get('warnings', []))} warnings; quotes verified {pc.get('n_quotes_found')}/{pc.get('n_quotes')}; total {pc.get('seconds')} s"})
    checks.append({"check": "qa_preparation", "result": "pass" if len(qs) >= 5 else "fail", "detail": f"{len(qs)} prepared questions with slide references"})

    # ------------------------------------------------ change log
    ch = [f"# Change and version log — {case.get('case_id')}", "", f"- {now} finalize.py assembled result.json",
          f"- Base file: {bl.get('base_file')} (mode {bl.get('mode')}, engine {bl.get('engine')})",
          f"- Deck: {pptx} ({bl.get('n_slides')} slides); export: {rc.get('pdf')}", ""]
    ch += ["## Per-slide actions"]
    for s in bl.get("slides", []):
        ch.append("- " + json.dumps(s, ensure_ascii=False))
    for s in slides:
        if s.get("change"):
            ch.append(f"- slide {s.get('no')}: {s['change']}")
    for c in plan.get("changes", []) or []:
        ch.append("- " + (c if isinstance(c, str) else json.dumps(c, ensure_ascii=False)))
    if bl.get("font_size_adjustments"):
        ch += ["", "## Font-size fits (face/colour inherited from template; size only)"] + ["- " + json.dumps(a) for a in bl["font_size_adjustments"]]
    (out / "change_log.md").write_text("\n".join(ch) + "\n", encoding="utf8")
    # re-run kit: scripts + plan inputs, so a reviewer can rebuild the deck and records
    try:
        import shutil
        rb = out / "rebuild"
        (rb / "scripts").mkdir(parents=True, exist_ok=True)
        for f in Path(__file__).resolve().parent.glob("*.py"):
            shutil.copy(f, rb / "scripts" / f.name)
        for n in ("plan.json", "qa.json", "evidence_pool.json", "plan_check.json"):
            if (work / n).exists():
                shutil.copy(work / n, rb / n)
        (rb / "README.md").write_text(
            "# Rebuild this deck\n\nInputs: the original case directory (case.json, sources, template).\n\n```\n"
            "W=/tmp/talk_work; O=/tmp/talk_out; mkdir -p $W $O\n"
            "python3 scripts/inspect_case.py --case CASE_DIR/case.json --work $W --out $O\n"
            "cp plan.json qa.json evidence_pool.json $W/\n"
            "python3 scripts/check_plan.py --case CASE_DIR/case.json --work $W   # verbatim-quote, number, timing, coverage checks\n"
            "python3 scripts/build_deck.py --case CASE_DIR/case.json --work $W --out $O\n"
            "python3 scripts/render_check.py --case CASE_DIR/case.json --work $W --out $O   # LibreOffice PDF + PNG + checks\n"
            "python3 scripts/finalize.py --case CASE_DIR/case.json --work $W --out $O\n```\n"
            "Edit plan.json (claims, bullets, tables, figures, notes) and rerun the last four commands to revise the deck.\n", encoding="utf8")
    except Exception as e:
        print("rebuild kit not written:", e)

    complete = pptx.exists() and pdf is not None and pdf.exists() and pc and not pc.get("errors")
    status = "complete" if complete else "partial"
    reasons = []
    if not pptx.exists():
        reasons.append("no PPTX built")
    if not (pdf and pdf.exists()):
        reasons.append("no PDF export")
    if pc.get("errors"):
        reasons.append(f"{len(pc['errors'])} unresolved plan-check errors")
    editable = {"path": str(pptx) if pptx.exists() else None, "format": "pptx (native, editable; speaker notes in notes pane)",
                "slides": bl.get("n_slides"), "template_base": bl.get("base_file"), "mode": bl.get("mode"),
                "layouts_used": sorted({s.get("layout") for s in bl.get("slides", []) if s.get("layout")}),
                "speaker_notes": "every slide (notes pane) + speaker_script.md", "engine": bl.get("engine"),
                "companions": [str(out / n) for n in ("deck_plan.md", "evidence_map.csv", "speaker_script.md", "qa_prep.md", "change_log.md", "rebuild/README.md")]}
    export = {"pdf": str(pdf) if pdf and pdf.exists() else None, "previews": rc.get("previews", []), "contact_sheet": rc.get("contact_sheet"),
              "renderer": "LibreOffice headless (soffice --convert-to pdf)", "fonts": rc.get("fonts"),
              "status": "exported" if pdf and pdf.exists() else "not exported"}
    plan_summary = {"title": meta.get("title"), "goal": meta.get("goal"), "goal_checks": meta.get("goal_checks"), "audience": meta.get("audience"),
                    "audience_needs": meta.get("audience_needs"), "duration_min": meta.get("duration_min"), "slide_count": len(slides),
                    "storyline": meta.get("storyline"), "time_budget_s": [s.get("seconds") for s in slides], "omitted": plan.get("omitted"),
                    "record": str(out / "deck_plan.md")}
    qa_list = [{"question": q.get("q") or q.get("question"), "type": q.get("type"), "answer": q.get("answer"), "slides": q.get("slides"),
                "backup": q.get("backup"), "evidence": q.get("evidence")} for q in qs]
    change_records = {"log": str(out / "change_log.md"), "build_actions": bl.get("slides"), "plan_changes": plan.get("changes"), "generated_at": now}
    facts = []
    for i, s in enumerate(slides, 1):
        for b in [s.get("title", "")] + list(s.get("bullets") or []):
            if re.search(r"\d", str(b)):
                facts.append({"slide": i, "text": b, "evidence": [e.get("loc") for e in s.get("evidence") or []]})
    res = {}
    for k in C.contract_keys(case):
        kl = k.lower()
        if k == "case_id":
            v = case.get("case_id")
        elif kl == "status":
            v = status
        elif re.search(r"editable|source_file|deliverable|presentation|pptx|deck", kl):
            v = editable
        elif re.search(r"export|render|pdf|preview", kl):
            v = export
        elif re.search(r"content_map|evidence|claim|mapping|map|page", kl):
            v = content_map
        elif re.search(r"compliance|check|validation|verif", kl):
            v = checks
        elif re.search(r"exception|uncertain|issue|limit|error|risk", kl):
            v = exceptions
        elif re.search(r"change|version|log|record|history", kl):
            v = change_records
        elif re.search(r"plan|story|narrative|outline|structure|goal|audience", kl):
            v = plan_summary
        elif re.search(r"q&a|qa|question", kl):
            v = qa_list
        elif re.search(r"note|script", kl):
            v = [{"slide": i, "notes": s.get("notes")} for i, s in enumerate(slides, 1)]
        elif re.search(r"fact|number|preserv", kl):
            v = facts
        elif re.search(r"^sources?$|material", kl):
            v = [{k2: s.get(k2) for k2 in ("source_id", "path", "title", "pages", "extract")} for s in insp.get("sources", [])]
        else:
            v = {"summary": f"{len(slides)}-slide talk for {meta.get('audience')}", "editable_source": editable["path"], "export": export["pdf"],
                 "content_map": "see content_map / evidence_map.csv", "plan": plan_summary}
        res[k] = v
    res.setdefault("status", status)
    res["status_detail"] = "all steps completed; see compliance checks" if complete else "partial: " + "; ".join(reasons)
    if "plan" not in res:
        res["talk_plan"] = plan_summary
    if not any(re.search(r"q&a|qa|question", k.lower()) for k in res):
        res["qa_preparation"] = qa_list
    if not any(re.search(r"change|version|log|record", k.lower()) for k in res):
        res["change_records"] = change_records
    if not any(re.search(r"exception|uncertain", k.lower()) for k in res):
        res["exceptions"] = exceptions
    (out / "result.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf8")
    print(f"result.json written: status={status} keys={list(res.keys())}")
    if reasons:
        print("PARTIAL because:", "; ".join(reasons))
    print(f"content_map slides={len(content_map)} evidence rows={len(rows)} qa={len(qs)} exceptions={len(exceptions)}")


if __name__ == "__main__":
    try:
        main()
    finally:
        _n = C.elapsed_note(__import__("os").environ.get("TALK_WORK", "/app/work"))
        if _n:
            print(_n)
