#!/usr/bin/env python3
"""Step 4 (run after every batch and at the end): validate the review and write every deliverable.

Reads  /app/work/findings/*.json  (each: a list of findings, or {"findings": [...], "checks": {...},
                                   "case_items": {...}, "ledger": [...]})
       /app/work/checks.json      (optional: {"<check_id>": {"status": ..., "note": ..., "loc": ..., "quote": ...}})
Checks every quote verbatim at its paragraph (auto-corrects the paragraph id when the quote sits elsewhere), greps
`absent_terms` of absence findings across the manuscript, normalises nature / severity / status, fills every
checklist item (unmarked -> not_checked), and maps the products onto every output_contract key.
Writes /app/output/result.json, review_report.md, findings.csv, checklist.csv, review_checks.json.
Usage: python3 /skills/weekly-skill/scripts/finalize.py [--quiet]
"""
import csv
import json
import glob
import hashlib
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rvlib import contract_of, case_id_of  # noqa: E402
from rvlib import (INPUT, WORK, OUTPUT, CORPUS, FIND_DIR, SEVERITIES, SEV_ALIASES, NATURES, NAT_ALIASES,  # noqa: E402
                   CHECK_STATUSES, CHECK_ALIASES, load_json, save_json, norm_enum, norm_ws, locate, sentence_no,
                   load_profile, clip, pace_line)

QUIET = "--quiet" in sys.argv
KIT_VERSION = "review-kit 1.1.0"
SEV_DEF = {
    "critical": "invalidates or reverses a main conclusion, or is a serious integrity/ethics breach; cannot be fixed by rewording",
    "major": "weakens a main conclusion, its reproducibility or its compliance; fixable with added analysis, data, "
             "statements or substantially narrowed claims",
    "minor": "local reporting, consistency or clarity problem that does not change a conclusion; fixable by editing",
    "suggestion": "optional improvement; nothing is wrong as written",
}
NAT_DEF = {
    "factual_error": "a statement contradicted by the manuscript's own data/tables or by the cited/supplied source",
    "inconsistency": "two places in the material disagree (abstract vs results, text vs table, terms, n)",
    "insufficient_evidence": "a claim stronger than the evidence shown (overreach, causal from association, uncited "
                             "or mis-cited support)",
    "method_flaw": "the design/analysis itself cannot answer the question as done",
    "reporting_gap": "the method may be fine but a required item is not reported",
    "norm_issue": "academic-norm / compliance problem (declarations, ethics, consent, licensing, citation format, privacy)",
    "suggestion": "advisory improvement, not a defect",
}
ABSENCE_RX = re.compile(r"\b(not (reported|stated|provided|described|given|mentioned|specified|declared|included)|no "
                        r"(statement|mention|report|description|information)|missing|absent|lacks?|omit\w*|without)\b", re.I)


def load_findings():
    items, checks, case_items, ledger, bad = [], {}, {}, [], []
    for path in sorted(glob.glob(os.path.join(FIND_DIR, "*.json"))):
        obj = load_json(path)
        if obj is None:
            bad.append(os.path.basename(path))
            continue
        if isinstance(obj, list):
            items.extend((x, os.path.basename(path)) for x in obj if isinstance(x, dict))
        elif isinstance(obj, dict):
            if any(k in obj for k in ("quote", "pid", "location")) and "findings" not in obj:
                items.append((obj, os.path.basename(path)))
            for x in obj.get("findings") or []:
                if isinstance(x, dict):
                    items.append((x, os.path.basename(path)))
            if isinstance(obj.get("checks"), dict):
                checks.update(obj["checks"])
            if isinstance(obj.get("case_items"), dict):
                case_items.update(obj["case_items"])
            if isinstance(obj.get("ledger"), list):
                ledger.extend(x for x in obj["ledger"] if isinstance(x, dict))
    extra = load_json(os.path.join(WORK, "checks.json"))
    if isinstance(extra, dict):
        checks.update(extra.get("checks") if isinstance(extra.get("checks"), dict) else extra)
    return items, checks, case_items, ledger, bad


def verify_quote(pid, quote, idx, paras):
    """Return (pid, status, sentence, page, section, fixed_from)."""
    if not quote:
        return pid, "no_quote", None, None, None, None
    p = idx.get(pid)
    if p:
        st, a, _ = locate(quote, p["text"])
        if st != "not_found" and st != "empty":
            return pid, st, sentence_no(p["text"], a), p.get("page"), p.get("section"), None
    for q in paras:
        st, a, _ = locate(quote, q["text"])
        if st not in ("not_found", "empty"):
            return q["pid"], st, sentence_no(q["text"], a), q.get("page"), q.get("section"), pid
    return pid, "not_found", None, (p or {}).get("page"), (p or {}).get("section"), None


def check_cited_passage(cited, paragraphs, sources):
    """Keep the supplied edition and paragraph fixed, including the sign on a number."""
    data = dict(cited) if isinstance(cited, dict) else {}
    sid = str(data.get("source_id") or "")
    pid = str(data.get("pid") or "").split("#")[0]
    quote = norm_ws(str(data.get("quote") or ""))
    docs = [x for x in sources if x.get("source_id") == sid]
    matches = [p for p in paragraphs if p.get("source_id") == sid and p.get("pid") == pid]
    data["quote_check"] = "unresolved"
    if len(docs) != 1 or len(matches) != 1 or not quote:
        return data
    document, paragraph = docs[0], matches[0]
    data.update(file=document.get("file"), version=document.get("version"), page=paragraph.get("page"))
    start = norm_ws(paragraph["text"]).find(quote)
    if start >= 0:
        data.update(quote_check="matched", sentence=sentence_no(paragraph["text"], start))
    else:
        data["quote_check"] = "text_mismatch"
    return data


def write_citation_table(ledger):
    with open(os.path.join(OUTPUT, "citation_ledger.csv"), "w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["id", "manuscript_pid", "claim", "marker", "reference_entry", "support",
                         "source_id", "file", "version", "cited_pid", "cited_quote", "passage_check", "note"])
        for row in ledger:
            q = row.get("cited_passage", {})
            writer.writerow([row.get("id"), row.get("pid"), row.get("quote"), row.get("refs"),
                             row.get("reference_entry"), row.get("support") or row.get("support_level") or row.get("verdict"),
                             q.get("source_id"), q.get("file"), q.get("version"), q.get("pid"),
                             q.get("quote"), q.get("quote_check", "no_excerpt"), row.get("note")])


def pick_enum(spec, want):
    """Choose a value allowed by an output_contract enum string like 'answered|partial|input_error'."""
    if not isinstance(spec, str) or not re.search(r"[|/]", spec):
        return want
    opts = [o.strip() for o in re.split(r"[|/,]", spec) if o.strip()]
    pref = {"completed": ["completed", "complete", "answered", "done", "reviewed", "success", "ok", "issues_found"],
            "partial": ["partial", "incomplete", "partially_completed"],
            "input_error": ["input_error", "failed", "error", "insufficient_evidence"]}[want]
    for p in pref:
        for o in opts:
            if o.lower() == p:
                return o
    return want


def render(md_lines):
    """review_report.html (stdlib) + a PDF preview when LibreOffice or pandoc is available (bounded to 45 s)."""
    import html as _h
    import shutil
    import subprocess
    body = []
    for ln in md_lines:
        e = _h.escape(ln)
        if ln.startswith("### "):
            body.append(f"<h3>{e[4:]}</h3>")
        elif ln.startswith("## "):
            body.append(f"<h2>{e[3:]}</h2>")
        elif ln.startswith("# "):
            body.append(f"<h1>{e[2:]}</h1>")
        elif ln.startswith("|"):
            if set(ln.replace("|", "").strip()) <= set("-: "):
                continue
            cells = [c.strip() for c in ln.strip().strip("|").split("|")]
            body.append("<tr>" + "".join(f"<td>{_h.escape(c)}</td>" for c in cells) + "</tr>")
        elif ln.startswith("- "):
            body.append(f"<li>{e[2:]}</li>")
        elif ln.strip():
            body.append(f"<p>{e}</p>")
    out, rows = [], []
    for b in body:
        if b.startswith("<tr>"):
            rows.append(b)
            continue
        if rows:
            out.append("<table border=1 cellspacing=0 cellpadding=3>" + "".join(rows) + "</table>")
            rows = []
        out.append(b)
    if rows:
        out.append("<table border=1 cellspacing=0 cellpadding=3>" + "".join(rows) + "</table>")
    doc = ("<!doctype html><html><head><meta charset='utf-8'><title>Review report</title><style>body{font-family:"
           "'Noto Sans CJK SC',sans-serif;font-size:10pt;margin:1.5cm}td{font-size:8pt;vertical-align:top}</style></head><body>"
           + "\n".join(out) + "</body></html>")
    hp = os.path.join(OUTPUT, "review_report.html")
    with open(hp, "w", encoding="utf-8") as fh:
        fh.write(doc)
    msg = "html written"
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    try:
        if soffice:
            subprocess.run([soffice, "--headless", "--convert-to", "pdf", "--outdir", OUTPUT, hp], capture_output=True, timeout=45)
        elif shutil.which("pandoc") and shutil.which("wkhtmltopdf"):
            subprocess.run(["pandoc", hp, "-o", os.path.join(OUTPUT, "review_report.pdf"), "--pdf-engine=wkhtmltopdf"],
                           capture_output=True, timeout=45)
    except Exception as e:
        msg += f"; pdf conversion failed: {e}"
    msg += "; pdf " + ("written" if os.path.exists(os.path.join(OUTPUT, "review_report.pdf")) else "not available (html only)")
    print("render:", msg)


def template():
    prof = load_profile()
    checks = {c["id"]: {"status": "pass|issue|needs_review|not_applicable", "note": "", "loc": ""}
              for f in prof.get("facets", []) for c in f.get("checks", [])}
    print("Copy this into /app/work/findings/b1.json (fill it; remove placeholders):")
    print('{"findings": [{"facet": "", "check": "", "title": "", "pid": "", "quote": "", "nature": "", "severity": "", '
          '"reasoning": "", "revision": ""}],')
    print(' "checks": ' + json.dumps(checks, ensure_ascii=False) + "}")
    for f in prof.get("facets", []):
        print(f"  {f['id']} {f['name']}: " + "; ".join(f"{c['id']} {c['text']}" for c in f.get("checks", [])))


def main():
    if "--template" in sys.argv:
        template()
        return
    corpus = load_json(CORPUS, {}) or {}
    case = load_json(os.path.join(INPUT, "case.json"), {}) or {}
    prof = load_profile()
    paras_all = corpus.get("paragraphs", [])
    idx = {p["pid"]: p for p in paras_all}
    man_ids = {s["source_id"] for s in corpus.get("sources", []) if s.get("role") == "manuscript"} or \
        {s["source_id"] for s in corpus.get("sources", [])}
    man_paras = [p for p in paras_all if p["source_id"] in man_ids]
    raw, checks_in, case_items_in, ledger_in, bad_files = load_findings()
    errors, warns, fixes = [], [], []
    for b in bad_files:
        errors.append(f"{b}: invalid JSON (rewrite the file)")
    facets = prof.get("facets") or []
    facet_ids = {f["id"]: f for f in facets}
    facet_by_name = {f["name"].lower(): f["id"] for f in facets}
    check_ids = {c["id"]: (f["id"], c) for f in facets for c in f.get("checks", [])}

    findings, seen_ids = [], set()
    for n, (f, origin) in enumerate(raw, 1):
        g = dict(f)
        fid = str(g.get("id") or g.get("finding_id") or f"F{n:02d}")
        if fid in seen_ids:
            fid = f"{fid}-{n}"
        seen_ids.add(fid)
        g["id"] = fid
        fac = g.get("facet") or g.get("category") or g.get("dimension")
        if fac not in facet_ids:
            fac2 = facet_by_name.get(str(fac or "").lower())
            if not fac2 and g.get("check") in check_ids:
                fac2 = check_ids[g["check"]][0]
            if not fac2:
                for f_ in facets:
                    if fac and (str(fac).lower() in f_["name"].lower() or f_["id"].lower() == str(fac).lower()):
                        fac2 = f_["id"]
                        break
            if fac2:
                fac = fac2
            elif facets:
                warns.append(f"{fid}: facet '{fac}' is not one of {list(facet_ids)}; kept as given")
        g["facet"] = fac
        if not g.get("check") and facets:
            warns.append(f"{fid}: no check id; name the checklist item this finding answers (\"check\": \"...\")")
        nat = norm_enum(g.get("nature") or g.get("type") or g.get("issue_type"), NATURES, NAT_ALIASES)
        if not nat:
            warns.append(f"{fid}: nature missing/unknown -> set to 'suggestion'; choose one of {NATURES}")
            nat = "suggestion"
        g["nature"] = nat
        sev = norm_enum(g.get("severity"), SEVERITIES, SEV_ALIASES)
        if not sev:
            sev = "suggestion" if nat == "suggestion" else "minor"
            warns.append(f"{fid}: severity missing/unknown -> '{sev}'")
        if nat == "suggestion" and sev in ("critical", "major"):
            fixes.append(f"{fid}: a suggestion cannot be {sev}; severity set to suggestion")
            sev = "suggestion"
        g["severity"] = sev
        sb = str(g.get("severity_basis") or "") + " " + str(g.get("reasoning") or "")
        if sev in ("major", "critical") and re.search(r"(do(es)? not|doesn't|won't|unlikely to|not) (change|affect|alter|reverse)|"
                                                     r"conclusions? (is|are) (not|un)affected|no effect on the (main )?conclusion", sb, re.I):
            warns.append(f"{fid}: severity {sev} but the basis says the conclusion is unaffected -> use minor unless that is wrong")
        loc = g.get("location") if isinstance(g.get("location"), dict) else {}
        pid = str(g.get("pid") or loc.get("pid") or loc.get("paragraph_id") or "").split("#")[0]
        quote = g.get("quote") or loc.get("quote") or ""
        new_pid, st, sent, page, sec, fixed = verify_quote(pid, quote, idx, paras_all)
        if fixed:
            fixes.append(f"{fid}: quote found at {new_pid}, not {fixed}; paragraph id corrected")
        if st == "not_found":
            errors.append(f"{fid}: quote not found verbatim in {pid or 'any paragraph'}: \"{clip(quote, 90)}\" "
                          f"(copy it exactly from show.py output)")
        if not pid and not quote:
            errors.append(f"{fid}: no location (give pid + verbatim quote; for a missing item quote the place where it "
                          f"should be, e.g. the methods paragraph, and fill searched/absent_terms)")
        g["location"] = {"pid": new_pid or pid, "sentence": sent, "page": page, "section": sec,
                         "locator": (new_pid or pid) + (f"#s{sent}" if sent else "") + (f" p.{page}" if page else "")
                         + (f" §{sec}" if sec else "")}
        g["quote"] = quote
        g["quote_check"] = st
        g.pop("pid", None)
        ev_out = []
        for e in g.get("evidence") or []:
            if not isinstance(e, dict):
                continue
            ep = str(e.get("pid") or "").split("#")[0]
            np_, st2, s2, pg2, sec2, fx2 = verify_quote(ep, e.get("quote"), idx, paras_all)
            if fx2:
                fixes.append(f"{fid}: evidence quote found at {np_}, not {fx2}")
            if st2 == "not_found":
                errors.append(f"{fid}: evidence quote not found verbatim: \"{clip(e.get('quote'), 80)}\"")
            ev_out.append({**e, "pid": np_, "sentence": s2, "page": pg2, "quote_check": st2})
        g["evidence"] = ev_out
        text_all = " ".join(str(g.get(k) or "") for k in ("title", "problem", "reasoning", "issue"))
        terms = g.get("absent_terms") or []
        if isinstance(terms, str):
            terms = [terms]
        if nat in ("reporting_gap", "norm_issue") and ABSENCE_RX.search(text_all):
            if not terms and not g.get("searched"):
                warns.append(f"{fid}: absence finding without 'searched' / 'absent_terms' (say what you grepped)")
        hits = []
        for t in terms[:8]:
            try:
                rx = re.compile(t, re.I)
            except re.error:
                rx = re.compile(re.escape(t), re.I)
            for p in man_paras:
                if p.get("kind") == "reference":
                    continue
                m = rx.search(norm_ws(p["text"]))
                if m:
                    hits.append(f"'{t}' found at {p['pid']}: {clip(norm_ws(p['text'])[max(0, m.start() - 60):m.end() + 60], 140)}")
                    break
        if hits:
            warns.append(f"{fid}: absence claim, but " + "; ".join(hits[:3]) + " -> read it; downgrade or delete if it answers the point")
        g["absence_check"] = {"terms": terms, "hits": hits, "searched": g.get("searched")} if (terms or g.get("searched")) else None
        if not str(g.get("revision") or g.get("suggestion") or g.get("fix") or "").strip():
            warns.append(f"{fid}: no revision (say exactly what to add/change; give rewritten wording where possible)")
        rv = str(g.get("revision") or g.get("suggestion") or g.get("fix") or "")
        g["revision"] = rv
        conf = str(g.get("confidence") or "medium").lower()
        g["confidence"] = conf if conf in ("high", "medium", "low") else "medium"
        rs = str(g.get("status") or "").lower()
        if st == "not_found" or g["confidence"] == "low" or hits or rs in ("needs_review", "pending", "uncertain"):
            g["status"] = "needs_review"
        else:
            g["status"] = "confirmed"
        if not str(g.get("reasoning") or g.get("basis") or "").strip():
            warns.append(f"{fid}: no reasoning/basis")
        findings.append(g)

    # duplicates (same paragraph + same facet + similar title)
    for i, a in enumerate(findings):
        for b in findings[i + 1:]:
            if a["location"]["pid"] == b["location"]["pid"] and a["facet"] == b["facet"] and \
                    len(set(str(a.get("title")).lower().split()) & set(str(b.get("title")).lower().split())) >= 3:
                warns.append(f"possible duplicate: {a['id']} and {b['id']} (merge them)")

    # checklist
    checklist = []
    for f_ in facets:
        for c in f_.get("checks", []):
            got = checks_in.get(c["id"]) or {}
            if isinstance(got, str):
                got = {"status": got}
            st = norm_enum(got.get("status"), CHECK_STATUSES, CHECK_ALIASES)
            linked = [g["id"] for g in findings if g.get("check") == c["id"] or c["id"] in (g.get("checks") or [])]
            if not st and linked:
                st = "issue"
            if not st:
                st = "not_checked"
            if st == "pass" and linked:
                warns.append(f"check {c['id']} marked pass but finding(s) {linked} name it -> issue")
                st = "issue"
            if st == "pass" and not (got.get("note") or got.get("basis") or got.get("loc")):
                warns.append(f"check {c['id']} marked pass without a note/loc (say what you verified and where)")
            if st == "issue" and not linked and not got.get("findings"):
                warns.append(f"check {c['id']} marked issue but no finding names it (set \"check\": \"{c['id']}\" on the finding)")
            checklist.append({"check_id": c["id"], "facet": f_["id"], "facet_name": f_["name"], "item": c["text"], "status": st,
                              "findings": linked or got.get("findings") or [], "note": got.get("note") or got.get("basis") or "",
                              "loc": got.get("loc") or ""})
    unchecked = [c["check_id"] for c in checklist if c["status"] == "not_checked"]
    for k in checks_in:
        if k not in check_ids:
            warns.append(f"checks: unknown id {k} (ids are {list(check_ids)[:6]}...)")

    # case-specific review items
    case_items = []
    for i, it in enumerate(corpus.get("case_review_items") or [], 1):
        key = str(it.get("id") or i)
        got = case_items_in.get(key) or case_items_in.get(str(i)) or {}
        if isinstance(got, str):
            got = {"status": got}
        st = norm_enum(got.get("status"), CHECK_STATUSES, CHECK_ALIASES) or "not_checked"
        case_items.append({"item": key, "text": it["text"], "status": st, "findings": got.get("findings") or [],
                           "note": got.get("note") or ""})
    if case_items and any(c["status"] == "not_checked" for c in case_items):
        warns.append("case review items not addressed: " + ", ".join(c["item"] for c in case_items if c["status"] == "not_checked")[:200]
                     + " (write \"case_items\": {\"<item>\": {\"status\": ..., \"findings\": [...], \"note\": ...}})")

    ledger = []
    for i, e in enumerate(ledger_in, 1):
        ep = str(e.get("pid") or "").split("#")[0]
        np_, st2, s2, pg2, sec2, fx2 = verify_quote(ep, e.get("quote"), idx, paras_all)
        if st2 == "not_found":
            errors.append(f"ledger {e.get('id') or i}: quote not found verbatim: \"{clip(e.get('quote'), 80)}\"")
        if "cited_passage" in e:
            q = check_cited_passage(e["cited_passage"], paras_all, corpus.get("sources", []))
            e = dict(e, cited_passage=q)
            if q["quote_check"] != "matched":
                errors.append(f"ledger {e.get('id') or i}: check the cited source ID, paragraph and exact signed text")
                e.update(proposed_support=e.get("support"), support="undeterminable")
        ledger.append({**e, "id": e.get("id") or f"L{i:02d}", "pid": np_, "sentence": s2, "page": pg2, "quote_check": st2})

    # status
    if not paras_all:
        status, reason = "input_error", "no readable manuscript text was supplied or extracted"
    elif not findings and all(c["status"] == "not_checked" for c in checklist):
        status, reason = "partial", "skeleton only: review not yet recorded"
    elif unchecked or errors:
        status, reason = "partial", f"{len(unchecked)} checklist item(s) not checked; {len(errors)} validation error(s)"
    else:
        status, reason = "completed", "every checklist item has a status; every quote located verbatim"

    sev_rank = {s: i for i, s in enumerate(SEVERITIES)}
    findings.sort(key=lambda g: (sev_rank.get(g["severity"], 9), str(g["facet"]), g["id"]))
    counts = {"by_severity": {s: sum(1 for g in findings if g["severity"] == s) for s in SEVERITIES},
              "by_nature": {n: sum(1 for g in findings if g["nature"] == n) for n in NATURES},
              "by_facet": {f_["id"]: sum(1 for g in findings if g["facet"] == f_["id"]) for f_ in facets},
              "needs_review": sum(1 for g in findings if g["status"] == "needs_review"),
              "checklist": {s: sum(1 for c in checklist if c["status"] == s) for s in CHECK_STATUSES}}
    needs = [{"kind": "finding", "id": g["id"], "title": g.get("title"), "why": "low confidence / quote not verified / "
              "absence term found" if g["status"] == "needs_review" else "", "locator": g["location"]["locator"]}
             for g in findings if g["status"] == "needs_review"]
    needs += [{"kind": "check", "id": c["check_id"], "title": c["item"], "why": c["note"]} for c in checklist if c["status"] == "needs_review"]
    srcs = []
    for s in corpus.get("sources", []):
        fp = os.path.join(INPUT, s.get("file", ""))
        h = None
        try:
            with open(fp, "rb") as fh:
                h = hashlib.sha256(fh.read()).hexdigest()[:16]
        except Exception:
            pass
        srcs.append({k: s.get(k) for k in ("source_id", "role", "file", "title", "doi", "journal", "year", "version", "pages",
                                            "extraction", "n_paragraphs", "pages_without_text_layer", "error") if s.get(k) is not None}
                    | {"sha256_16": h})
    limits = []
    for s in corpus.get("sources", []):
        if s.get("pages_without_text_layer"):
            limits.append(f"{s['source_id']}: pages without text layer {s['pages_without_text_layer']} (OCR on {s.get('ocr_pages')})")
        if s.get("error"):
            limits.append(f"{s['source_id']}: {s['error']}")
    scan = load_json(os.path.join(WORK, "scan.json"), {}) or {}
    for a in ((scan.get("arith") or {}).get("flags") or []):
        if "formula" in a.get("issue", ""):
            limits.append(f"{a['loc']}: text ends where a formula/equation should follow; the formula is not in the "
                          f"supplied text, so calculations that depend on it were not verified")
    for p_ in man_paras:
        if p_.get("kind") in ("figure_caption", "caption") and re.match(r"(?i)fig", p_["text"].strip()):
            limits.append(f"{p_['pid']}: figure image not viewable; only its caption was reviewed: {clip(p_['text'], 80)}")
    for m in corpus.get("missing_sources") or []:
        limits.append(f"missing input: {m}")
    for sk in corpus.get("skipped_files") or []:
        if "image" in sk:
            limits.append(f"not inspected: {sk}")
    uncertainties = [{"type": "needs_review", **n} for n in needs] + \
        [{"type": "not_checked", "id": c, "why": "not reached within the run budget or not judged"} for c in unchecked] + \
        [{"type": "material_limit", "detail": x} for x in limits] + \
        [{"type": "scope", "detail": x} for x in prof.get("boundaries", [])]

    report = {
        "task": prof.get("title"), "scope": prof.get("scope"),
        "summary": {"findings": len(findings), **counts},
        "findings": [{k: g.get(k) for k in ("id", "facet", "check", "title", "nature", "severity", "severity_basis", "location",
                                            "quote", "quote_check", "evidence", "reasoning", "revision", "confidence", "status",
                                            "author_acknowledged", "absence_check") if g.get(k) not in (None, "", [])}
                     for g in findings],
        "severity_scale": SEV_DEF, "nature_scale": NAT_DEF,
    }
    result_status = {"overall": status, "reason": reason,
                     "pass": [c["check_id"] for c in checklist if c["status"] == "pass"],
                     "issue": [c["check_id"] for c in checklist if c["status"] == "issue"],
                     "needs_review": [c["check_id"] for c in checklist if c["status"] == "needs_review"],
                     "not_applicable": [c["check_id"] for c in checklist if c["status"] == "not_applicable"],
                     "not_checked": unchecked, "checklist": checklist}
    if case_items:
        result_status["case_items"] = case_items
    evidence = {"manuscript_version": srcs,
                "distinction": {"errors_and_inconsistencies": [g["id"] for g in findings if g["nature"] in ("factual_error", "inconsistency")],
                                "insufficient_evidence": [g["id"] for g in findings if g["nature"] == "insufficient_evidence"],
                                "method_and_reporting": [g["id"] for g in findings if g["nature"] in ("method_flaw", "reporting_gap")],
                                "norm_issues": [g["id"] for g in findings if g["nature"] == "norm_issue"],
                                "suggestions": [g["id"] for g in findings if g["nature"] == "suggestion"]},
                "evidence_index": [{"finding": g["id"], "locator": g["location"]["locator"], "quote": clip(g["quote"], 300),
                                    "quote_check": g["quote_check"]} for g in findings],
                "pending_review": needs, "material_limits": limits}
    if ledger:
        evidence[prof.get("ledger_name", "ledger")] = ledger
    run_record = {"kit": KIT_VERSION, "profile": prof.get("task_id"), "finalized_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                  "seconds_since_ingest": round(time.time() - corpus["started_at"]) if corpus.get("started_at") else None,
                  "validation": {"errors": errors, "warnings": warns, "auto_corrections": fixes},
                  "method": "ingest.py (located paragraphs) -> scan.py (deterministic candidates) -> agent reads the "
                            "manuscript and records findings/checks -> finalize.py (verbatim quote location, absence "
                            "grep, enum normalisation, checklist completion, contract mapping)"}

    oc = contract_of(case)
    id_key, id_val = case_id_of(case)
    if id_val is None:
        id_val = corpus.get("case_id")
    result = {"case_id": id_val}
    id_like = {"case_id", "caseid", "case id"}
    for k in list(oc) + [id_key]:
        if k.lower().replace("_", "") == "caseid" and k != "case_id":
            result[k] = id_val
    used = set()

    def put(k, v):
        result[k] = v
        used.add(k)
    for k, spec in oc.items():
        kl = k.lower()
        sp = str(spec)
        if k.lower().replace("_", "") in ("caseid",) or k.lower() in id_like:
            continue
        if re.search(r"status|状态", kl + sp[:0]) and not re.search(r"通过|待复核|未检查|pass|not_checked", sp):
            put(k, pick_enum(spec, status))
        elif re.search(r"status|状态", kl) or re.search(r"checklist|coverage|facet|覆盖|检查项", kl):
            put(k, result_status)
        elif re.search(r"uncertain|limit|pending|待复核|不确定|boundary_|gaps?$", kl):
            put(k, uncertainties)
        elif re.search(r"^claims?$|^findings?$|^issues?$|problems?|问题|条目", kl):
            put(k, [{"id": g["id"], "kind": g["nature"], "claim": g.get("title"), "severity": g["severity"],
                     "facet": g["facet"], "status": g["status"], "evidence": clip(g["quote"], 300),
                     "source_id": (idx.get(g["location"]["pid"]) or {}).get("source_id"),
                     "location": g["location"]["locator"], "revision": g["revision"]} for g in findings])
        elif re.search(r"evidence|basis|依据|边界|source|locat|trace|citation|ledger", kl):
            put(k, evidence)
        elif re.search(r"log|change|record|version|记录|日志", kl):
            put(k, run_record)
        else:
            put(k, report)
    defaults = {"status": status, "status_reason": reason, "review_report": report, "evidence_and_boundaries": evidence,
                "result_status": result_status, "uncertainties": uncertainties, "run_record": run_record}
    for k, v in defaults.items():
        if k not in result:
            if k in ("review_report", "evidence_and_boundaries", "result_status") and any(result.get(u) is v for u in used):
                result[k] = f"see key(s) {[u for u in used if result.get(u) is v]}"
            else:
                result[k] = v
    result["deliverables"] = {"report_markdown": "/app/output/review_report.md", "findings_csv": "/app/output/findings.csv",
                              "checklist_csv": "/app/output/checklist.csv", "validation": "/app/output/review_checks.json"}
    os.makedirs(OUTPUT, exist_ok=True)
    if ledger:
        write_citation_table(ledger)
        result["deliverables"]["citation_ledger_csv"] = "/app/output/citation_ledger.csv"
    save_json(os.path.join(OUTPUT, "result.json"), result)
    if os.path.getsize(os.path.join(OUTPUT, "result.json")) > 95000:
        for g in report["findings"]:
            for e in g.get("evidence") or []:
                e["quote"] = clip(e.get("quote"), 160)
        evidence["evidence_index"] = [{"finding": x["finding"], "locator": x["locator"]} for x in evidence["evidence_index"]]
        save_json(os.path.join(OUTPUT, "result.json"), result)
    save_json(os.path.join(OUTPUT, "review_checks.json"), run_record | {"summary": report["summary"]})
    with open(os.path.join(OUTPUT, "findings.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "facet", "check", "severity", "nature", "status", "confidence", "locator", "quote", "quote_check",
                    "title", "reasoning", "revision"])
        for g in findings:
            w.writerow([g["id"], g["facet"], g.get("check") or "", g["severity"], g["nature"], g["status"], g["confidence"],
                        g["location"]["locator"], g["quote"], g["quote_check"], g.get("title") or "",
                        g.get("reasoning") or g.get("basis") or "", g["revision"]])
    with open(os.path.join(OUTPUT, "checklist.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["check_id", "facet", "item", "status", "findings", "note", "loc"])
        for c in checklist:
            w.writerow([c["check_id"], c["facet_name"], c["item"], c["status"], " ".join(map(str, c["findings"])), c["note"], c["loc"]])
    md = [f"# {prof.get('title', 'Manuscript review')}: case {result['case_id']}", "",
          f"Status: **{status}** ({reason})", ""]
    for s in srcs:
        md.append(f"- Manuscript/source: {s.get('source_id')} [{s.get('role')}] {s.get('title') or s.get('file')} "
                  f"{('doi:' + s['doi']) if s.get('doi') else ''} (file {s.get('file')}, sha256 {s.get('sha256_16')})")
    md += ["", "Severity: " + "; ".join(f"**{k}** = {v}" for k, v in SEV_DEF.items()), "",
           f"Counts: {counts['by_severity']} | needs review: {counts['needs_review']} | checklist: {counts['checklist']}", "",
           "## Findings (most severe first)", ""]
    for g in findings:
        md.append(f"### {g['id']} [{g['severity']} | {g['nature']} | {g['facet']}{'/' + g['check'] if g.get('check') else ''}] "
                  f"{g.get('title') or ''}")
        md.append(f"- Location: {g['location']['locator']} ({g['quote_check']})")
        if g["quote"]:
            md.append(f"- Original text: \"{g['quote']}\"")
        for e in g["evidence"]:
            md.append(f"- Also: {e.get('pid')}#s{e.get('sentence')} ({e.get('role') or e.get('stance') or 'evidence'}): \"{e.get('quote')}\"")
        if g.get("reasoning") or g.get("basis"):
            md.append(f"- Basis: {g.get('reasoning') or g.get('basis')}")
        if g.get("severity_basis"):
            md.append(f"- Severity basis: {g['severity_basis']}")
        if g.get("absence_check"):
            md.append(f"- Absence check: {g['absence_check']}")
        md.append(f"- Revision: {g['revision']}")
        md.append(f"- Status: {g['status']} (confidence {g['confidence']})")
        md.append("")
    md += ["## Checklist", "", "| id | facet | item | status | findings | note |", "|---|---|---|---|---|---|"]
    for c in checklist:
        md.append(f"| {c['check_id']} | {c['facet_name']} | {c['item']} | {c['status']} | {' '.join(map(str, c['findings']))} | "
                  f"{str(c['note']).replace('|', '/')[:200]} |")
    if case_items:
        md += ["", "## Case review items", ""] + [f"- {c['item']}: {c['status']} {c['findings']} {c['note']}" for c in case_items]
    if ledger:
        md += ["", f"## {prof.get('ledger_name', 'Ledger')}", ""]
        for e in ledger:
            md.append(f"- {e['id']} {e.get('pid')}#s{e.get('sentence')}: \"{clip(e.get('quote'), 200)}\" -> "
                      f"**{e.get('support') or e.get('support_level') or e.get('judgement') or e.get('verdict') or e.get('level') or ''}** "
                      f"{('[' + str(e.get('claim_type')) + '] ') if e.get('claim_type') else ''}"
                      f"{('ref: ' + clip(str(e.get('reference_entry') or e.get('refs')), 120) + ' ') if (e.get('reference_entry') or e.get('refs')) else ''}"
                      f"{('evidence: ' + str(e.get('evidence'))[:120] + ' ') if e.get('evidence') else ''}{e.get('note') or ''}")
            if e.get("cited_passage"):
                q = e["cited_passage"]
                md.append(f"  - {q.get('source_id')} / {q.get('pid')} ({q['quote_check']}) — {q.get('quote')}")
    md += ["", "## Uncertainties and limits", ""] + [f"- {u}" for u in uncertainties]
    with open(os.path.join(OUTPUT, "review_report.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(md))
    if "--render" in sys.argv:
        render(md)
    if QUIET:
        return
    print(f"status={status} ({reason}); findings={len(findings)} {counts['by_severity']}; checklist {counts['checklist']}")
    for e in errors[:12]:
        print("ERROR:", e)
    for w_ in warns[:14]:
        print("WARN:", w_)
    for x in fixes[:6]:
        print("FIXED:", x)
    if unchecked:
        print("NOT CHECKED:", ", ".join(unchecked))
    if not errors and not warns and not unchecked:
        print("all checks passed")
    print(pace_line())


if __name__ == "__main__":
    main()
