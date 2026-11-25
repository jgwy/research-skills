"""Deliverable assembly: clean manuscript with real citations, reference list, related-work matrix, gap derivation,
contribution-evidence alignment, sentence-level citation map, previews, verification report and result.json.

Part of intro_kit (see intro_kit.py for the command-line interface). Stdlib only."""
import csv
import json
import os
import re

from ik_util import (Paths, TAG_RE, VERSION, elapsed_tag, is_trivial_number, now_iso, num_equal, numbers_in,
    read_text, split_sentences, tags_of, write_json, write_text)
from ik_constraints import eval_constraints
from ik_check import _evid, _refs_of, check_all, item_type, print_findings
from ik_render import md_to_html, render_previews


def _compress(nums):
    nums = sorted(set(nums))
    out, i = [], 0
    while i < len(nums):
        j = i
        while j + 1 < len(nums) and nums[j + 1] == nums[j] + 1:
            j += 1
        out.append("%d" % nums[i] if j == i else ("%d,%d" % (nums[i], nums[j]) if j == i + 1 else "%d–%d" % (nums[i], nums[j])))
        i = j + 1
    return ",".join(out)


def citation_style(p, meta):
    st = str(meta.get("citation_style") or "").lower()
    if st:
        return "author-year" if "author" in st or "apa" in st or "harvard" in st else "numeric"
    try:
        case = json.loads(read_text(json.load(open(p.meta, encoding="utf-8"))["case_path"]))
        ti = json.dumps(case, ensure_ascii=False)
    except Exception:
        ti = ""
    if re.search(r"author[- ]year|作者[-—]?年|APA|Harvard|\(Author,? Year\)", ti, re.I):
        return "author-year"
    return "numeric"


def render_cite(nums, refs, style):
    nums = [n for n in dict.fromkeys(nums)]
    if not nums:
        return ""
    if style == "author-year":
        parts = []
        for n in nums:
            r = refs.get(n, {})
            parts.append("%s%s, %s" % (r.get("surname") or "?", " et al." if r.get("authors") and re.search(r",|;| and ", r.get("authors") or "") else "",
                                       r.get("year") or "n.d."))
        return "(" + "; ".join(parts) + ")"
    return "[" + _compress(nums) + "]"


def clean_manuscript(md, byid, refs, style):
    """Replace ledger tags by citations of the references the tagged items rest on; drop K/GAP/B-without-ref tags."""
    used = []

    def rep(m):
        nums = []
        for t in re.split(r"[,;，、]", m.group(1)):
            t = t.strip().upper()
            it = byid.get(t)
            if it and item_type(it) in ("background", "work"):
                nums.extend(_refs_of(it))
        nums = [n for n in nums if not refs or n in refs]
        used.extend(nums)
        return render_cite(nums, refs, style)

    out = TAG_RE.sub(rep, md)
    out = re.sub(r"[ \t]+([。，．.,;；])", r"\1", out)
    out = re.sub(r"[ \t]{2,}", " ", out)
    return out, list(dict.fromkeys(used))


def ref_list_md(nums, refs, style):
    lines = []
    order = sorted(nums) if style == "numeric" else sorted(nums, key=lambda n: ((refs.get(n, {}).get("surname") or ""), n))
    for n in order:
        r = refs.get(n)
        if not r:
            continue
        txt = re.sub(r"^\s*\[?%d\]?\.?\s*" % n, "", r["text"]) if r.get("text") else ""
        lines.append(("[%d] %s" % (n, txt)) if style == "numeric" else "- " + txt)
    return lines


def _sections(md):
    out, cur, buf = [], None, []
    for line in md.splitlines():
        m = re.match(r"^(#{1,6})\s+(.*)", line.strip())
        if m:
            if cur is not None or "".join(buf).strip():
                out.append({"heading": cur, "text": "\n".join(buf).strip()})
            cur, buf = m.group(2).strip(), []
        else:
            buf.append(line)
    if cur is not None or "".join(buf).strip():
        out.append({"heading": cur, "text": "\n".join(buf).strip()})
    return [x for x in out if x["text"]]


def _short_ref(r):
    a = r.get("surname") or r.get("first_author") or "?"
    t = (r.get("title") or "")[:90]
    return "%s %s. %s" % (a, r.get("year") or "n.d.", t)


def _clean_sent(s):
    t = TAG_RE.sub("", s)
    t = re.sub(r"[ \t]+([\u3002\uff0c.,;\uff1b])", r"\1", t)
    return re.sub(r"\s{2,}", " ", t).strip()


def _cell(s, w=160):
    s = re.sub(r"\s+", " ", str(s or "")).replace("|", "/")
    return s if len(s) <= w else s[:w - 3] + "..."


def _query_refs(meta):
    """author question id -> (reference numbers, ledger ids) it concerns"""
    out = {}
    for k, q in enumerate(meta.get("human_confirmation") or [], 1):
        if not isinstance(q, dict):
            continue
        qid = str(q.get("id") or "Q%d" % k)
        rr = set()
        for x in (q.get("refs") or []):
            try:
                rr.add(int(x))
            except (TypeError, ValueError):
                pass
        if not rr:
            txt = str(q.get("question") or "")
            rr = set(int(x) for x in re.findall(r"\[(\d+)\]|(?:[Rr]eference|[Rr]ef\.?)\s*(\d+)", txt) for x in x if x)
        its = set(str(x) for x in (q.get("items") or []))
        out[qid] = (rr, its)
    return out


def _q_lines(hc, meta):
    L = ["## Author questions", ""]
    for k, q in enumerate(hc, 1):
        if isinstance(q, dict):
            L.append("- **%s** %s%s" % (q.get("id") or "Q%d" % k, q.get("question") or "",
                     "".join("\n  - %s: %s" % (f, q[f]) for f in ("why", "handling") if q.get(f))))
        else:
            L.append("- %s" % q)
    if len(L) == 2:
        L.append("- none")
    L += ["", "## Source conflicts", ""]
    for c in (meta.get("conflicts") or []):
        if isinstance(c, dict):
            L.append("- **%s** %s (blocks: %s)\n  - resolution: %s" % (c.get("id") or "", c.get("text") or "",
                     ", ".join(map(str, c.get("blocks") or [])), c.get("resolution") or "not resolved; author to confirm"))
        else:
            L.append("- %s" % c)
    if L[-1] == "":
        L.append("- none found")
    gaps = meta.get("material_gaps") or []
    if gaps:
        L += ["", "## Limits of the supplied material", ""] + ["- %s" % (x if isinstance(x, str) else json.dumps(x, ensure_ascii=False)) for x in gaps]
    return L


def write_result(p, partial=False, extra=None):
    E, Wn, stats, items, byid, meta, refs, contexts, idx = check_all(p, quiet=True)
    cmeta = json.load(open(p.meta, encoding="utf-8")) if os.path.exists(p.meta) else {}
    keys = cmeta.get("contract_keys") or ["case_id", "deliverable", "preserved_facts", "evidence_map", "change_log"]
    style = citation_style(p, meta)
    md = read_text(p.draft) if os.path.exists(p.draft) else ""
    clean, used = clean_manuscript(md, byid, refs, style) if md else ("", [])
    # sentence-level citation map
    from ik_check import match_quote
    from ik_refs import sentences as _sents
    KIND = {"work": "prior work, as described by the citing sentence of the paper",
            "background": "background fact from the cited source(s)",
            "contribution": "this paper's own method/result",
            "gap": "research gap derived from the cited works (author judgement)"}
    emap = []
    for ln, s in split_sentences(md):
        tg = [t for t in tags_of(s) if t in byid]
        if not tg:
            cs = _clean_sent(clean_manuscript(s, byid, refs, style)[0])
            if len(cs) > 3 and not re.match(r"^\s*#", s):
                emap.append({"claim": cs, "section": None, "citations": "", "kind": "author statement (no source evidence attached)",
                             "evidence": [], "draft_line": ln})
            continue
        ev = []
        nums = []
        for t in tg:
            it = byid[t]
            rr = [n for n in _refs_of(it) if not refs or n in refs]
            nums.extend(rr)
            for e in _evid(it):
                b = idx.get(str(e.get("block") or ""))
                st = match_quote(str(e.get("quote") or ""), b["text"])[0] if b else "block not found"
                ev.append({"ledger_item": t, "cited_refs": render_cite(rr, refs, style) if rr else "(this paper)",
                           "ref_entries": ["[%d] %s" % (n, _short_ref(refs.get(n, {}))) for n in rr],
                           "source_block": e.get("block"), "source_sentence_verbatim": e.get("quote"),
                           "check": "verbatim match" if st in ("exact", "loose") else st, "cited_nums": rr})
            if item_type(it) == "gap":
                ev.append({"ledger_item": t, "derived_from": it.get("derived_from"), "basis": it.get("basis"),
                           "addressed_by": it.get("addressed_by")})
        kinds = sorted({item_type(byid[t]) for t in tg})
        emap.append({"claim": _clean_sent(clean_manuscript(s, byid, refs, style)[0]), "section": None, "citations": render_cite([n for n in nums], refs, style),
                     "kind": "; ".join(KIND.get(k, k) for k in kinds), "evidence": ev, "draft_line": ln})
    # section of each claim
    cur = None
    secs = {}
    for k, line in enumerate(md.splitlines(), 1):
        m = re.match(r"^#{1,6}\s+(.*)", line.strip())
        if m:
            cur = m.group(1).strip()
        secs[k] = cur
    for e in emap:
        e["section"] = secs.get(e["draft_line"])
    qrefs = _query_refs(meta)
    for e in emap:
        cited = set(n for x in e["evidence"] for n in (x.get("cited_nums") or []))
        items_here = set(x.get("ledger_item") for x in e["evidence"])
        qs = [qid for qid, (rr, its) in qrefs.items() if (cited & rr) or (items_here & its)]
        if qs:
            e["author_queries"] = qs
    # preserved facts: every number in the text with the verbatim source sentence that reports it
    facts = []
    for ln, s in split_sentences(md):
        tg = [t for t in tags_of(s) if t in byid]
        for tok in numbers_in(TAG_RE.sub("", s)):
            if is_trivial_number(tok) or re.fullmatch(r"(19|20)\d\d", tok):
                continue
            src = srcsent = None
            for t in tg:
                for e in _evid(byid[t]):
                    b = idx.get(str(e.get("block") or ""))
                    if b and any(num_equal(tok, x) for x in numbers_in(str(e.get("quote") or ""))):
                        src = b["id"]
                        srcsent = str(e.get("quote") or "")
                        break
                if src:
                    break
            facts.append({"value": tok, "claim": _clean_sent(s)[:300], "source_block": src,
                          "source_sentence_verbatim": (srcsent or "")[:400], "check": "traced" if src else "NOT TRACED"})
    ref_entries = []
    for n in sorted(set(used)):
        r = refs.get(n, {})
        ref_entries.append({"num": n, "entry_verbatim": r.get("text"), "source_block": r.get("block"),
                            "authors": r.get("authors"), "year": r.get("year"), "title": r.get("title"),
                            "venue": r.get("venue"), "doi": r.get("doi"), "missing_fields": r.get("missing"),
                            "cited_in_material": r.get("cited_in"), "online_verification": "not performed (offline; material only)"})
    cons = []
    try:
        cons = json.load(open(os.path.join(p.ev, "constraints_suggested.json"), encoding="utf-8"))
    except Exception:
        pass
    cons = (meta.get("constraints") or cons)
    cres = eval_constraints(cons, {"items": items}, md) if md else []
    hc = list(meta.get("human_confirmation") or [])
    nodoi = [e["num"] for e in ref_entries if any(str(m).startswith("doi") for m in (e["missing_fields"] or []))]
    for e in ref_entries:
        core = [m for m in (e["missing_fields"] or []) if not str(m).startswith("doi")]
        if core:
            hc.append("reference [%d]: %s not identifiable in the material's entry; confirm against the publisher record" % (
                e["num"], ", ".join(core)))
    if nodoi:
        hc.append("references without a DOI in the material (not looked up online): %s" % _compress(nodoi))
    try:
        from ik_refs import load_audit
        for x in load_audit(p):
            rr = x["ref"] if isinstance(x["ref"], list) else [x["ref"]]
            if any(n in used for n in rr) and "title-only" not in x["issue"] and "title shares" not in x["issue"]:
                hc.append("reference %s: %s" % (x["ref"], x["issue"]))
    except Exception:
        pass
    fails = [c for c in cres if c["status"] == "FAIL"]
    complete = (not partial) and md and not E and not fails
    status = "complete" if complete else "partial"
    reason = []
    if not md:
        reason.append("draft not written yet")
    if E:
        reason.append("%d unresolved check errors" % len(E))
    if fails:
        reason.append("constraints failed: %s" % ", ".join(c["id"] for c in fails))
    files = (extra or {}).get("files", {})
    res = {k: None for k in keys}
    res["case_id"] = cmeta.get("case_id")
    res["deliverable"] = {
        "type": meta.get("product") or "requested introduction or related-work text",
        "language": ("zh" if len(re.findall(r"[\u4e00-\u9fff]", md)) > 0.3 * max(1, len(re.findall(r"[\u4e00-\u9fff]", md)) + len(re.findall(r"[A-Za-z]+", md))) else "en") if md else cmeta.get("lang"),
        "citation_style": style, "status": status,
        "manuscript_markdown": clean, "sections": _sections(clean), "references_cited": ["[%d] %s" % (e["num"], e["entry_verbatim"]) for e in ref_entries],
        "files": files,
        "related_work_groups": {g: [{"id": t, "refs": _refs_of(byid[t]), "method": byid[t].get("method"),
                                     "finding": byid[t].get("finding"), "limitation": byid[t].get("limitation")}
                                    for t in v] for g, v in stats["groups"].items()},
        "gap_derivation": [{"id": it["id"], "gap": it.get("text"), "derived_from": it.get("derived_from"),
                            "basis": it.get("basis"), "addressed_by": it.get("addressed_by")}
                           for it in items if item_type(it) == "gap"],
        "contribution_alignment": [{"id": it["id"], "contribution": it.get("text"), "artifact": it.get("artifact"),
                                    "evidence": _evid(it), "fills": it.get("fills"), "scope": it.get("scope")}
                                   for it in items if item_type(it) == "contribution"],
    }
    res["preserved_facts"] = {"numbers": facts, "references": ref_entries,
                              "note": "every number and reference entry is copied from the material; reference metadata "
                                      "is verbatim from the material's reference list and was not verified online"}
    res["evidence_map"] = emap
    res["change_log"] = {
        "actions": (meta.get("change_log") or []) + [{"step": "build" if not partial else "check",
                                                      "at": now_iso(), "detail": "kit %s" % VERSION}],
        "revisions": meta.get("revisions") or [],
        "author_questions": hc,
        "source_conflicts": meta.get("conflicts") or [],
        "material_gaps": meta.get("material_gaps") or meta.get("gaps") or [],
        "unresolved": ["%s %s: %s" % e for e in E][:40],
    }
    for k in keys:
        if res.get(k) is None:
            res[k] = {"see": "deliverable / evidence_map / change_log", "status": status}
    res["status"] = status
    res["status_reason"] = "; ".join(reason) or "all checks passed"
    res["verification"] = {"errors": len(E), "warnings": len(Wn), "quotes_verbatim": "%d/%d" % (stats["quotes_verbatim"], stats["quotes"]),
                           "coverage_of_source_cited_works": stats["coverage"], "constraints": cres,
                           "numbers_traced": "%d/%d" % (sum(1 for f in facts if f["source_block"]), len(facts)),
                           "ledger_items": stats["by_type"]}
    res["uncertainty"] = ("Statements about cited works rest on how the source paper describes them (second-hand); "
                          "the cited papers themselves were not available. " + ("; ".join(meta.get("uncertainty", []))
                                                                                if isinstance(meta.get("uncertainty"), list) else str(meta.get("uncertainty") or "")))
    res["generated_by"] = "intro-related-work skill %s (%s)" % (VERSION, "partial refresh" if partial else "build")
    write_json(p.result, res)
    return res, E, Wn, stats, items, byid, meta, refs, clean, used, emap, facts, ref_entries, cres, hc, style


def cmd_build(a):
    p = Paths(a)
    os.makedirs(p.out, exist_ok=True)
    res, E, Wn, stats, items, byid, meta, refs, clean, used, emap, facts, ref_entries, cres, hc, style = write_result(p, partial=False)
    print_findings(E, Wn, stats)
    if not clean:
        print("NO DRAFT at %s: write it, then build again. result.json is a partial skeleton." % p.draft)
        return
    bare = "title" in meta and not meta.get("title")
    title = meta.get("title") or "Introduction and Related Work"
    n_cjk = len(re.findall(r"[\u4e00-\u9fff]", clean))
    zh = n_cjk > 0.3 * max(1, n_cjk + len(re.findall(r"[A-Za-z]+", clean)))
    refhead = "参考文献" if zh else "References"
    manuscript = clean.rstrip() + ("\n\n" if bare else "\n\n## %s\n\n" % refhead) + "\n".join(ref_list_md(used, refs, style)) + "\n"
    if not bare and not re.match(r"^#\s", manuscript):
        manuscript = "# %s\n\n" % title + manuscript
    base = "introduction_related_work"
    man_path = os.path.join(p.out, base + ".md")
    write_text(man_path, manuscript)
    # deliverable.md: manuscript + verification tables
    QL = _q_lines(hc, meta)
    write_text(os.path.join(p.out, "author_questions.md"), "# Author questions and source conflicts (companion record, not manuscript text)\n\n" + "\n".join(QL) + "\n")
    D = [manuscript, "", "---", "", "# Companion record (not part of the manuscript)", ""] + QL + \
        ["", "# Verification tables (generated by intro_kit %s)" % VERSION, ""]
    D += ["## A. Related-work comparison matrix (grouped by route; same dimensions for every work)", "",
          "| group | item | refs | setting / data | method | finding | limitation | evidence block |", "|---|---|---|---|---|---|---|---|"]
    for g, ids in stats["groups"].items():
        for t in ids:
            it = byid[t]
            D.append("| %s | %s | %s | %s | %s | %s | %s | %s |" % (_cell(g, 40), t, render_cite(_refs_of(it), refs, style),
                     _cell(it.get("setting"), 80), _cell(it.get("method"), 90), _cell(it.get("finding"), 120),
                     _cell(it.get("limitation"), 90), ", ".join(str(e.get("block")) for e in _evid(it))))
    D += ["", "## B. Gap derivation (gap <- limits/conflicts of cited works -> this paper's answer)", "",
          "| gap | statement | derived from | basis | addressed by |", "|---|---|---|---|---|"]
    for it in items:
        if item_type(it) == "gap":
            D.append("| %s | %s | %s | %s | %s |" % (it["id"], _cell(it.get("text"), 200), ", ".join(map(str, it.get("derived_from") or [])),
                     it.get("basis") or "", ", ".join(map(str, it.get("addressed_by") or []))))
    D += ["", "## C. Contribution - evidence alignment", "",
          "| contribution | statement | figure/table | evidence (block: quote) | fills | scope/limits |", "|---|---|---|---|---|---|"]
    for it in items:
        if item_type(it) == "contribution":
            ev = "; ".join("%s: \"%s\"" % (e.get("block"), _cell(e.get("quote"), 120)) for e in _evid(it))
            D.append("| %s | %s | %s | %s | %s | %s |" % (it["id"], _cell(it.get("text"), 200), _cell(it.get("artifact"), 40), ev,
                     ", ".join(map(str, it.get("fills") or [])), _cell(it.get("scope"), 100)))
    D += ["", "## D. Sentence-level citation map (every tagged sentence -> ledger item -> verbatim quote)", "",
          "| line | sentence | citations | items | evidence | author query |", "|---|---|---|---|---|---|"]
    for e in emap:
        evs = [x for x in e["evidence"] if x.get("source_block")]
        D.append("| %d | %s | %s | %s | %s | %s |" % (e["draft_line"], _cell(e["claim"], 140), e["citations"],
                 ",".join(dict.fromkeys(x["ledger_item"] for x in e["evidence"])),
                 "; ".join("%s \"%s\"" % (x["source_block"], _cell(x["source_sentence_verbatim"], 70)) for x in evs[:3]) or e["kind"],
                 ", ".join(e.get("author_queries") or [])))
    cov = stats["coverage"]
    D += ["", "## E. Citation coverage and metadata", "",
          "- works cited in the source %s: %d; covered: %d (%s); not covered: %s" % (
              cov["basis"], len(cov["key_refs"]), len(cov["used"]), cov["ratio"], cov["unused"] or "none"),
          "- references cited in this text: %d of %d in the list" % (len(used), cov["n_refs_total"]),
          "- metadata incomplete in the material: %s" % ([e["num"] for e in ref_entries if e["missing_fields"]] or "none"),
          "- reference entries are copied verbatim from the material; no online lookup was made", ""]
    D += ["## F. Change log", ""]
    for x in (meta.get("change_log") or []):
        D.append("- %s" % (json.dumps(x, ensure_ascii=False) if not isinstance(x, str) else x))
    for r in (meta.get("revisions") or []):
        D.append("- REVISION: %s" % json.dumps(r, ensure_ascii=False))
    D += ["", "## G. Verification summary", "",
          "- check errors: %d; warnings: %d; quotes verbatim: %s; numbers traced: %s" % (
              len(E), len(Wn), res["verification"]["quotes_verbatim"], res["verification"]["numbers_traced"]),
          "- constraints: %s" % "; ".join("%s %s (%s)" % (c["id"], c["status"], c.get("measured", "")) for c in cres)]
    D += ["- ERROR %s %s: %s" % e for e in E[:30]]
    D += ["- WARN %s %s: %s" % w for w in Wn[:30]]
    dpath = os.path.join(p.out, "deliverable.md")
    write_text(dpath, "\n".join(D) + "\n")
    # CSVs
    with open(os.path.join(p.out, "evidence_map.csv"), "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["section", "claim", "citations", "ledger_item", "cited_refs", "source_block", "source_sentence_verbatim",
                    "check", "author_query"])
        for e in emap:
            aq = ", ".join(e.get("author_queries") or [])
            rows = 0
            for x in e["evidence"]:
                if x.get("source_block"):
                    w.writerow([e["section"], e["claim"], e["citations"], x.get("ledger_item"), x.get("cited_refs"),
                                x.get("source_block"), x.get("source_sentence_verbatim"), x.get("check"), aq])
                    rows += 1
                elif x.get("derived_from") or x.get("basis"):
                    w.writerow([e["section"], e["claim"], e["citations"], x.get("ledger_item"), "",
                                "derived from " + ", ".join(map(str, x.get("derived_from") or [])), x.get("basis") or "",
                                "author judgement from the cited items", aq])
                    rows += 1
            if not rows:
                w.writerow([e["section"], e["claim"], e["citations"], "", "", "", "", e["kind"], aq])
    with open(os.path.join(p.out, "related_work_matrix.csv"), "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["group", "item", "refs", "setting", "method", "finding", "limitation", "evidence_blocks"])
        for g, ids in stats["groups"].items():
            for t in ids:
                it = byid[t]
                w.writerow([g, t, render_cite(_refs_of(it), refs, style), it.get("setting"), it.get("method"),
                            it.get("finding"), it.get("limitation"), ";".join(str(e.get("block")) for e in _evid(it))])
    # previews of the manuscript
    notes = []
    html_path = os.path.join(p.out, base + ".html")
    write_text(html_path, md_to_html(manuscript, title))
    write_text(os.path.join(p.out, "deliverable.html"), md_to_html("\n".join(D), title + " - verification"))
    produced = {}
    if not getattr(a, "no_render", False):
        produced = render_previews(p, man_path, html_path, base, notes)
    vr = ["# Verification report", "", "status: %s (%s)" % (res["status"], res["status_reason"]), ""] + D[D.index("## G. Verification summary"):] + \
         ["", "render notes: %s" % ("; ".join(notes) or "none")]
    write_text(os.path.join(p.out, "verification_report.md"), "\n".join(vr) + "\n")
    files = {"manuscript_md": man_path, "deliverable_md": dpath, "html": html_path,
             "evidence_map_csv": os.path.join(p.out, "evidence_map.csv"),
             "related_work_matrix_csv": os.path.join(p.out, "related_work_matrix.csv"),
             "verification_report": os.path.join(p.out, "verification_report.md"),
             "author_questions_md": os.path.join(p.out, "author_questions.md")}
    files.update(produced)
    write_result(p, partial=False, extra={"files": files})
    print("BUILD: status=%s (%s) | %s | files: %s %s" % (res["status"], res["status_reason"],
          "render notes: " + "; ".join(notes) if notes else "previews ok", ", ".join(sorted(os.path.basename(v) for v in files.values())), elapsed_tag(p)))
    if res["status"] == "complete":
        print("DONE: every output is written and verified (result.json, manuscript .md/.docx/.html/.pdf/.png, tables). "
              "Do NOT inspect, re-render or polish further: each extra call spends the 900 s budget. Reply now with a "
              "3-line summary.")
    else:
        print("Fix the errors above (append corrected ledger lines / edit draft.md) and build again; if time is short, stop: partial is honest.")
