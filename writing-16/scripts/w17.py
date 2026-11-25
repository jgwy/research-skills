#!/usr/bin/env python3
"""w17 ledgered research-translation toolkit (stdlib only).

  python3 w17.py init   [--case /input/case.json] [--work /app/work/w17] [--out /app/output]
  python3 w17.py show   [--ids S1-P001..S1-P020] [--kinds table,figure_caption] [--max 1500]
  python3 w17.py audit  [--draft PATH]      # check the tagged draft; prints PASS/FAIL lines
  python3 w17.py build  [--draft PATH]      # audit + docx/html/pdf/png + side-by-side + result.json
  python3 w17.py check                      # validate /app/output/result.json against the case contract

Files: WORK/source_index.json, source_digest.md, facts.json, brief_guess.json, plan.prefill.json (template), plan.json (you write),
draft_tagged.md (you write), audit.json, audit_history.json. OUT/result.json is written by init (skeleton) and build.
"""
import argparse
import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from w17lib import audit as A  # noqa: E402
from w17lib import compile as C  # noqa: E402
from w17lib import facts as F  # noqa: E402
from w17lib import ingest as I  # noqa: E402
from w17lib.textutil import read_json, write_json, write_text  # noqa: E402

SKILL_ROOT = os.path.dirname(HERE)
DEF_WORK = os.environ.get("W17_WORK", "/app/work/w17")
DEF_OUT = os.environ.get("W17_OUT", "/app/output")


def _paths(a):
    work = os.path.abspath(a.work)
    out = os.path.abspath(a.out)
    return work, out


def _load(work):
    st = read_json(os.path.join(work, "state.json"), {})
    case = read_json(st.get("case_path") or "", {}) or {}
    paras = read_json(os.path.join(work, "source_index.json"), [])
    return st, case, paras


def _organizer_text(case, files):
    parts = []
    for k, v in case.items():
        if k.startswith("organizer") or k in ("constraints", "requirements", "audience", "genre", "target"):
            parts.append(json.dumps(v, ensure_ascii=False))
    for f in files:
        b = os.path.basename(f["path"]).lower()
        if f.get("role", "").startswith("organizer"):
            try:
                parts.append(open(f["path"], encoding="utf-8").read()[:20000])
            except Exception:
                pass
    return "\n".join(parts)


def cmd_init(a):
    t0 = time.time()
    work, out = _paths(a)
    os.makedirs(work, exist_ok=True)
    os.makedirs(out, exist_ok=True)
    case_path = I.find_case(a.case)
    case = read_json(case_path, {}) if case_path else {}
    if not case_path or not isinstance(case, dict):
        print("FAIL case.json not found or unreadable (looked in /input). Write result.json with status input_error.")
        case = {}
    paras, inv = I.build_index(case_path, case)
    org = _organizer_text(case, inv["files"])
    brief = F.guess_brief(case, org)
    atoms = F.ledger(paras)
    facts = {"atoms": atoms, "abbreviations": F.abbreviations(paras), "abstract_vs_body": F.abstract_vs_body(paras),
             "figure_labels": sorted(f"{k} {n}" for k, n in F.figure_labels(paras))}
    write_json(os.path.join(work, "source_index.json"), paras)
    write_json(os.path.join(work, "facts.json"), facts)
    write_json(os.path.join(work, "brief_guess.json"), brief)
    write_json(os.path.join(work, "inventory.json"), inv)
    write_json(os.path.join(work, "state.json"), {"case_path": case_path, "work": work, "out": out, "t0": t0})
    if org:
        write_text(os.path.join(work, "organizer_block.txt"), org)

    # pre-filled plan template; the agent writes plan.json as a NEW file from it (a write tool may refuse
    # to overwrite a file it has not read, so init never creates plan.json itself)
    plan_path = os.path.join(work, "plan.prefill.json")
    if not os.path.exists(plan_path):
        tpl = read_json(os.path.join(SKILL_ROOT, "templates", "plan.template.json"), {})
        tpl["case_id"] = case.get("case_id")
        tpl.setdefault("brief", {})
        tpl["brief"]["length"] = brief.get("length")
        tpl["brief"]["language"] = brief.get("language_guess")
        tpl["brief"]["required_sections"] = brief.get("required_sections") or []
        tpl["term_lock"] = [{"source": f"{x['long']} ({x['abbr']})" if x.get("long") else x["abbr"], "target": "",
                             "first_use_gloss": "", "avoid": []} for x in facts["abbreviations"][:8]] + tpl.get("term_lock", [])[:0]
        write_json(plan_path, tpl)

    # result.json skeleton immediately (every contract key + case_id)
    contract = case.get("output_contract") or {"case_id": "", "deliverable": "", "preserved_facts": "",
                                                 "evidence_map": "", "change_log": ""}
    res_path = os.path.join(out, "result.json")
    if not os.path.exists(res_path):
        skel = {k: None for k in contract}
        skel.update({"case_id": case.get("case_id"), "status": "partial",
                     "deliverable": {"text": "", "note": "in progress: skeleton written at init"},
                     "preserved_facts": {"summary": "ledger built; draft not yet written",
                                         "source_fact_atoms": len(atoms)},
                     "evidence_map": [], "change_log": {"unresolved": ["draft not yet written"]},
                     "uncertainty": {"limits": ["run in progress"]}})
        for k in contract:
            if skel.get(k) is None:
                skel[k] = "pending"
        write_json(res_path, skel)

    # paged digest for the model: priority material first, each page < PAGE chars (tool output is pruned at 8192)
    head = [f"# Source digest for case {case.get('case_id')}",
            f"paragraphs: {len(paras)}; fact atoms: {len(atoms)} (priority-1: {sum(1 for x in atoms if x['priority'] == 1)})",
            "material files: " + "; ".join(f"{os.path.basename(f['path'])}{' [used]' if f.get('used') else ''}"
                                            f"{' (' + f['role'] + ')' if f.get('role') else ''}" for f in inv["files"]),
            "brief guess (verify, then fix plan.json.brief): " + json.dumps({k: v for k, v in brief.items() if k != "instruction_excerpt"}, ensure_ascii=False)]
    if facts["abstract_vs_body"]:
        head.append("abstract numbers not found in body (possible inconsistency): " +
                    "; ".join(f"{x['source_id']}: {x['value']}" for x in facts["abstract_vs_body"][:10]))
    head.append("abbreviations (expand at first use for lay readers): " +
                "; ".join(f"{x['abbr']}={x.get('long') or '?'}" for x in facts["abbreviations"][:20]))
    pages = _paginate(paras, head, a.page_chars)
    write_json(os.path.join(work, "digest_pages.json"), pages)
    write_text(os.path.join(work, "source_digest.md"), "\n\n".join(pages))
    print(f"OK init case_id={case.get('case_id')} paragraphs={len(paras)} atoms={len(atoms)} "
          f"skeleton={res_path}")
    print(f"brief_guess={json.dumps({k: brief[k] for k in ('genre_candidates', 'audience_candidates', 'language_guess', 'length', 'flags', 'required_sections')}, ensure_ascii=False)}")
    tgt = _length_target(brief.get("length") or {})
    if tgt:
        print(f"LENGTH TARGET: write the first draft at about {tgt} (window {(brief.get('length') or {}).get('min')}-"
              f"{(brief.get('length') or {}).get('max')} {(brief.get('length') or {}).get('unit')}); first drafts run 10-20% long, "
              "this target already allows for it.")
    print(f"digest pages: {len(pages)}. Read ALL pages now, ideally as parallel tool calls in ONE turn: "
          f"python3 {os.path.abspath(__file__)} read --page N   (N = 1..{len(pages)})")
    if org:
        print(f"organizer block: {work}/organizer_block.txt (read it: it fixes audience/genre/length/sections)")
    print(f"then write {work}/draft.md (the finished piece, your own words) and {work}/notes.json "
          f"(conflicts, human_checks, material_gaps, edits), then run build. Do not write plan.json or draft_tagged.md.")
    if not paras:
        print("FAIL no source text found: material missing or unreadable. Do NOT write from memory; "
              "deliver status insufficient_evidence with the gap listed.")


PRIORITY_RX = r"abstract|摘要|summary|conclusion|结论|discussion|讨论|result|结果|title|highlight"


def _paginate(paras, head, limit):
    """Priority paragraphs (title, abstract, results, discussion, tables, captions) first, then the rest in order."""
    import re as _re
    def pri(p):
        sec = (p.get("section") or "") + " " + (p.get("kind") or "")
        return 0 if _re.search(PRIORITY_RX, sec, _re.I) or (p.get("kind") or "") in ("table", "figure_caption", "title") else 1
    body = [p for p in paras if not (p.get("kind") or "").startswith("ref")]
    refs = [p["id"] for p in paras if (p.get("kind") or "").startswith("ref")]
    ordered = [p for p in body if pri(p) == 0] + [p for p in body if pri(p) == 1]
    pages, cur = [], "\n".join(head) + "\n\n## Paragraphs: priority (title/abstract/results/discussion/tables/captions) first, then the rest\n"
    for p in ordered:
        txt = p["text"] if len(p["text"]) <= 3000 else p["text"][:3000] + f" ...[truncated; show --ids {p['id']}]"
        line = f"[{p['id']}] ({(p.get('section') or '')[:40]} | {p.get('kind')}) {txt}\n"
        if len(cur) + len(line) > limit and cur.strip():
            pages.append(cur)
            cur = ""
        cur += line
    if refs:
        cur += f"\nReference entries (not shown): {refs[0]} .. {refs[-1]} ({len(refs)})\n"
    pages.append(cur)
    return [f"=== digest page {i}/{len(pages)} ===\n" + pg for i, pg in enumerate(pages, 1)]


def cmd_read(a):
    work, out = _paths(a)
    pages = read_json(os.path.join(work, "digest_pages.json"), []) or []
    if not pages:
        print("FAIL no digest; run init first")
        return
    n = max(1, min(a.page, len(pages)))
    print(pages[n - 1])


def cmd_show(a):
    work, out = _paths(a)
    _, _, paras = _load(work)
    want_ids = set()
    if a.ids:
        ids = [p["id"] for p in paras]
        sm = A.make_suffix_map(ids)
        for tok in a.ids.split(","):
            want_ids.update(A.resolve_id(tok, ids, sm))
    kinds = set(a.kinds.split(",")) if a.kinds else None
    for p in paras:
        if want_ids and p["id"] not in want_ids:
            continue
        if kinds and (p.get("kind") or "") not in kinds:
            continue
        print(f"[{p['id']}] ({p.get('section') or ''} | {p.get('kind')}) {p['text'][: a.max]}")


def _audit(a, quiet=False):
    work, out = _paths(a)
    st, case, paras = _load(work)
    draft_path = a.draft or os.path.join(work, "draft_tagged.md")
    plain = os.path.join(work, "draft.md")
    align_stats = None
    if not a.draft and os.path.exists(plain):
        # v2: the model wrote its own draft; attach source ids automatically, then audit as usual
        from w17lib.align import autotag
        _, _, paras0 = _load(work)
        tagged, align_stats = autotag(open(plain, encoding="utf-8").read(), paras0)
        write_text(draft_path, tagged)
        if not quiet:
            print(f"ALIGN sentences={align_stats['sentences']} by_numbers={align_stats['by_numbers']} "
                  f"by_wording={align_stats['by_wording']} unlinked={align_stats['untagged']} "
                  f"(own tags kept: {align_stats['pre_tagged']})")
    md = open(draft_path, encoding="utf-8").read() if os.path.exists(draft_path) else ""
    if not md.strip() and not quiet:
        print(f"FAIL no draft at {draft_path}: nothing was audited. Write the tagged draft first.")
    plan = (read_json(os.path.join(work, "plan.json"), {}) or read_json(os.path.join(work, "notes.json"), {})
            or read_json(os.path.join(work, "plan.prefill.json"), {}) or {})
    if read_json(os.path.join(work, "notes.json"), {}) and read_json(os.path.join(work, "plan.json"), {}):
        plan = {**plan, **read_json(os.path.join(work, "notes.json"), {})}
    if not plan.get("brief") or not (plan.get("brief") or {}).get("length"):
        pre = read_json(os.path.join(work, "plan.prefill.json"), {}) or {}
        plan = {**pre, **plan, "brief": {**(pre.get("brief") or {}), **(plan.get("brief") or {})}}
    brief = read_json(os.path.join(work, "brief_guess.json"), {}) or {}
    res = A.run_audit(md, paras, plan, brief)
    slim = {k: v for k, v in res.items() if k != "blocks"}
    write_json(os.path.join(work, "audit.json"), slim)
    hist = read_json(os.path.join(work, "audit_history.json"), []) or []
    hist.append({"round": len(hist) + 1, "at_s": round(time.time() - st.get("t0", time.time()), 1),
                 "errors": res["stats"].get("errors"), "warnings": res["stats"].get("warnings"),
                 "numbers_exact": res["stats"].get("numbers_exact"), "numbers_checked": res["stats"].get("numbers_checked")})
    write_json(os.path.join(work, "audit_history.json"), hist)
    if not quiet:
        s = res["stats"]
        print(f"AUDIT round {len(hist)}: errors={s.get('errors')} warnings={s.get('warnings')} "
              f"numbers exact {s.get('numbers_exact')}/{s.get('numbers_checked')} tagged_sentences={s.get('tagged_sentences')} "
              f"cited_paragraphs={s.get('cited_paragraphs')} length={s.get('length')}")
        checks = [("numbers traced to source", not any(i["code"] == "number_not_in_source" for i in res["issues"])),
                  ("source ids valid", not any(i["code"] == "unknown_source_id" for i in res["issues"])),
                  ("figure/table refs exist", not any(i["code"] == "unknown_figure_ref" for i in res["issues"])),
                  ("length within limit", not any(i["code"] in ("too_long", "too_short") and i["severity"] == "ERROR" for i in res["issues"])),
                  ("limitations/boundaries stated", not any(i["code"] == "no_limitation" for i in res["issues"])),
                  ("must-keep items cited", not any(i["code"] == "must_keep_missing" for i in res["issues"])),
                  ("term lock respected", not any(i["code"] == "term_variant" for i in res["issues"])),
                  ("no placeholders", not any(i["code"] == "placeholder" for i in res["issues"])),
                  ("required sections present", not any(i["code"] == "section_missing" for i in res["issues"]))]
        for name, ok in checks:
            print(f"{'PASS' if ok else 'FAIL'} {name}")
        order = {"ERROR": 0, "WARN": 1, "INFO": 2}
        content = {"false_conflict": -1, "model_mix": -1, "unsupported_advice": -1, "key_result_missing": 0, "no_comparator": 1, "unglossed_term": 2}
        shown = sorted(res["issues"], key=lambda i: (order[i["severity"]], content.get(i["code"], 9)))
        for i in shown[: a.limit]:
            print(f"{i['severity']} {i['code']} {i.get('where') or ''}: {i['message'][:200]}")
        if len(shown) > a.limit:
            print(f"... {len(shown) - a.limit} more in {work}/audit.json")
        if any(i["severity"] == "WARN" for i in shown):
            print("NOTE WARN/INFO are heuristics and can be false positives: fix the real ones with a targeted edit, "
                  "leave the rest (they go to change_log.unresolved). Never read the skill's scripts to debug a check.")
    return res, st, case, paras, plan, brief, md, hist


def cmd_audit(a):
    _audit(a)


def cmd_build(a):
    res, st, case, paras, plan, brief, md, hist = _audit(a)
    work, out = _paths(a)
    ids = [p["id"] for p in paras]
    sm = A.make_suffix_map(ids)
    resolver = lambda tok: A.resolve_id(tok, ids, sm)  # noqa: E731
    title = (plan.get("brief") or {}).get("title") or "deliverable"
    files = C.write_outputs(md, out, title)
    sbs = C.side_by_side(paras, res, plan, resolver)
    files["side_by_side_md"] = os.path.join(out, "side_by_side.md")
    write_text(files["side_by_side_md"], sbs)
    from w17lib.render import md_to_html
    files["side_by_side_html"] = os.path.join(out, "side_by_side.html")
    write_text(files["side_by_side_html"], md_to_html(sbs, "Paragraph comparison"))
    previews = {"html": files["html"], "pdf": None, "png": None}
    inv = read_json(os.path.join(work, "inventory.json"), {}) or {}
    facts = read_json(os.path.join(work, "facts.json"), {}) or {}
    # result.json first (a slow or hanging renderer must never cost the result), previews after, then rewrite
    _write_result(case, st, paras, plan, res, facts, brief, inv, work, out, hist, previews, files, resolver)
    if not a.no_render and files.get("docx"):
        previews.update(C.render_previews(files["docx"], files["html"], out))
    result = _write_result(case, st, paras, plan, res, facts, brief, inv, work, out, hist, previews, files, resolver)
    write_json(os.path.join(out, "audit_report.json"), {k: v for k, v in res.items() if k not in ("blocks",)})
    print(f"BUILD status={result['status']} files={[os.path.basename(v) for k, v in files.items() if isinstance(v, str) and k != 'clean_text']} "
          f"pdf={bool(previews.get('pdf'))} png={bool(previews.get('png'))} render={previews.get('method')}")
    left = [x for x in result["preserved_facts"].get("source_conclusions_and_limits_not_linked") or []
            if x["kind"] == "limitation" and "no reason" in x["treatment"]]
    for x in left[:4]:
        print(f"INFO source limitation not linked: {x['source_id']} \"{x['sentence'][:110]}\"")
    if left:
        print("     for review: if the draft states it, add its [[id]] to that sentence; if it was left out on purpose, add a `drop` row "
              "with the reason to notes.json; otherwise leave it, it is listed in result.json.")
    cmd_check(a)
    el = round(time.time() - st.get("t0", time.time()))
    if el > 560 or len(hist) >= 3:
        print(f"TIME {el} s since init, build round {len(hist)}: STOP NOW. The outputs above are final; reply with a "
              "3-line summary. No further edits or builds.")
    else:
        print(f"TIME {el} s since init (hard kill at ~880 s). Fix only real ERRORs, then build once more and stop.")


def _write_result(case, st, paras, plan, res, facts, brief, inv, work, out, hist, previews, files, resolver):
    result = C.build_result(case, st.get("case_path"), paras, plan, res, facts, brief, inv, work, out, hist,
                            previews, files, resolver)
    result["run_report"] = {"elapsed_s_since_init": round(time.time() - st.get("t0", time.time()), 1),
                            "audit_rounds": len(hist), "audit_trend": [(h["errors"], h["warnings"]) for h in hist],
                            "checks_executed": ["number trace", "source-id validity", "figure/table ref existence",
                                                "qualifier/hedge retention", "causal-upgrade", "overclaim lexicon",
                                                "abbreviation first-use", "term lock", "length window",
                                                "limitation present", "must-keep coverage", "paragraph accounting",
                                                "verbatim quote = substring of cited paragraph"],
                            "quote_verification": _verify_quotes(result, paras)}
    write_json(os.path.join(out, "result.json"), result)
    return result


def _verify_quotes(result, paras):
    by_id = {p["id"]: p["text"] for p in paras}
    ok = bad = 0
    for e in result.get("evidence_map", []):
        q, sid = e.get("verbatim_quote"), e.get("quote_source_id")
        if q and sid and not q.startswith("(same quote as "):
            if q[:400] in by_id.get(sid, ""):
                ok += 1
            else:
                bad += 1
    return {"verified_substring": ok, "failed": bad}


def cmd_check(a):
    work, out = _paths(a)
    st, case, _ = _load(work)
    r = read_json(os.path.join(out, "result.json"))
    if r is None:
        print("FAIL result.json missing or invalid JSON")
        return
    contract = case.get("output_contract") or {}
    missing = [k for k in contract if k not in r or r[k] in (None, "", [], {}, "pending")]
    print(f"{'PASS' if not missing else 'FAIL'} contract fields present: {list(contract) or '(no contract in case)'}"
          + (f" missing/empty={missing}" if missing else ""))
    print(f"{'PASS' if r.get('case_id') == case.get('case_id') else 'FAIL'} case_id={r.get('case_id')!r}")
    d = r.get("deliverable") or {}
    txt = d.get("text", "") if isinstance(d, dict) else str(d)
    print(f"{'PASS' if len(txt) > 200 else 'FAIL'} deliverable text inline ({len(txt)} chars)")
    for k in ("markdown", "docx", "html"):
        p = (d.get("files") or {}).get(k) if isinstance(d, dict) else None
        print(f"{'PASS' if p and os.path.exists(p) else 'FAIL'} file {k}: {p}")
    pv = d.get("preview") or {} if isinstance(d, dict) else {}
    print(f"{'PASS' if pv.get('pdf') else 'WARN'} rendered preview pdf={pv.get('pdf')} png={pv.get('png')}")
    print(f"status={r.get('status')}")


def _length_target(lim):
    lo, hi = lim.get("min"), lim.get("max")
    if hi and lo:
        return int(round(lo + 0.5 * (hi - lo), -1))
    if hi:
        return int(round(0.8 * hi, -1))
    return None


def cmd_count(a):
    """Length of draft.md against the window (same counter as the audit), per ## section."""
    import re
    from w17lib.textutil import count_length
    work, out = _paths(a)
    path = a.draft or os.path.join(work, "draft.md")
    if not os.path.exists(path):
        print(f"FAIL no draft at {path}")
        return
    md = open(path, encoding="utf-8").read()
    plan = read_json(os.path.join(work, "notes.json"), {}) or {}
    pre = read_json(os.path.join(work, "plan.prefill.json"), {}) or {}
    lim = (plan.get("brief") or {}).get("length") or (pre.get("brief") or {}).get("length") or \
        (read_json(os.path.join(work, "brief_guess.json"), {}) or {}).get("length") or {}
    zh = len(re.findall(r"[\u4e00-\u9fff]", md)) > 50
    unit = lim.get("unit") or ("han_chars" if zh else "latin_words")
    n = count_length(md).get(unit)
    lo, hi = lim.get("min"), lim.get("max")
    verdict = "OK" if (not lo or n >= lo) and (not hi or n <= hi) else ("TOO_LONG" if hi and n > hi else "TOO_SHORT")
    tgt = _length_target(lim)
    print(f"{verdict} length={n} {unit} window={lo}-{hi}" + (f" target~{tgt}" if tgt else "") + (f" (cut ~{n - hi + 20})" if verdict == "TOO_LONG" else "")
          + (f" (add ~{lo - n + 20})" if verdict == "TOO_SHORT" else ""))
    for part in re.split(r"(?m)^(?=#{1,3} )", md):
        if part.strip():
            print(f"  {count_length(part).get(unit):>5}  {part.strip().splitlines()[0][:50]}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["init", "read", "show", "audit", "build", "check", "count"])
    ap.add_argument("--case")
    ap.add_argument("--work", default=DEF_WORK)
    ap.add_argument("--out", default=DEF_OUT)
    ap.add_argument("--draft")
    ap.add_argument("--ids")
    ap.add_argument("--kinds")
    ap.add_argument("--max", type=int, default=1500)
    ap.add_argument("--limit", type=int, default=28)
    ap.add_argument("--page", type=int, default=1)
    ap.add_argument("--page-chars", type=int, default=7600)
    ap.add_argument("--no-render", action="store_true")
    a = ap.parse_args()
    {"init": cmd_init, "read": cmd_read, "show": cmd_show, "audit": cmd_audit, "build": cmd_build, "check": cmd_check, "count": cmd_count}[a.cmd](a)


if __name__ == "__main__":
    main()
