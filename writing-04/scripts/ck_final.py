"""ck_final: orchestrates `build` - deliverable files under /app/output and result.json."""
import json
import re

import ck_util as U
import ck_cite as C
import ck_style as S
import ck_build as B
import ck_output as O

TOK = B.TOK


INTEGRITY_KINDS = {"doi_invalid_structure": "SUSPECTED FABRICATED/CORRUPTED ENTRY", "doi_year_conflict": "METADATA ERROR (year vs DOI)",
                   "doi_container_conflict": "MIS-CITED DOI", "doi_shared_by_different_titles": "MIS-CITED DOI",
                   "year_volume_conflict": "METADATA ERROR (year vs volume)"}


def build(st, dec, ver, quick=False):
    cfg = O.config(st, dec)
    log = []
    st = dict(st)
    draft = dec.get("draft")
    if draft:
        import os
        import ck_input as I
        path = draft if os.path.isabs(str(draft)) else str(U.DECISIONS.parent / str(draft))
        if os.path.exists(path):
            units, _ = I.units_from_text(U.read_text(path), "draft", "W")
            lr = [r for r in st["records"] if r.get("origin") == "manuscript_list"]
            lb = [r for r in st["records"] if r.get("origin") != "manuscript_list"]
            st["material_sentences"] = [x for x in st["sentences"] if x.get("kind") != "reference"]
            st["units"] = units
            st["sentences"] = C.build_sentences(units, lr, lb, rid_keys=True)
            st["draft_mode"] = path
            log.append({"action": "agent-written text", "where": path, "before": "(new text requested by the case)", "after": "%d paragraphs" % sum(1 for u in units if u["kind"] != "heading"), "reason": "case asks for written/revised text; citations given as record ids and resolved by the kit"})
        else:
            log.append({"action": "ERROR draft", "where": str(draft), "reason": "draft file not found"})
    C.KNOWN_KEYS.clear()
    C.KNOWN_KEYS.update(r["key"] for r in st["records"] if r.get("key"))
    if st.get("draft_mode"):
        C.KNOWN_KEYS.update(r["rid"] for r in st["records"])
    works, canon_of, merge_log = B.merged_records(st, dec, ver, log)
    recmap = {r["rid"]: r for r in st["records"]}
    sbu = {}
    for s in st["sentences"]:
        sbu.setdefault(s["unit"], []).append(s)
    tok = {u["id"]: B.tokenize_unit(u, sbu) for u in st["units"]}
    order, deleted = B.apply_edits(st["units"], tok, dec, recmap, log, cfg)
    scope = dec.get("scope") or []
    if isinstance(scope, str):
        scope = [scope]
    if scope:
        umap0 = {u["id"]: u for u in st["units"]}
        keep = [uid for uid in order if uid in scope or any(str(x).lower() in (umap0[uid].get("section") or "").lower() for x in scope if not str(x).startswith(tuple("0123456789")) and len(str(x)) > 3)]
        if keep:
            log.append({"action": "scope", "where": ", ".join(map(str, scope))[:200], "before": "%d paragraphs" % len(order), "after": "%d paragraphs in the product" % len(keep), "reason": "the case asks for this part only; numbering is computed over it"})
            order = keep
        else:
            log.append({"action": "ERROR scope", "where": str(scope)[:120], "reason": "no unit/section matched; whole text kept"})
    if (dec.get("draft") or scope) and not dec.get("uncited"):
        cfg["uncited"] = "drop"
    num, uncited = O.number_works(order, tok, canon_of, works, cfg, deleted)
    suf = O.ay_suffixes(works, list(num)) if cfg["system"] == "author-year" else {}
    umap = {u["id"]: u for u in st["units"]}
    problems, body, cmap, drows = [], [], [], []
    rendered = {}
    orig = {s["sid"]: s for s in st["sentences"]}
    checks = {}
    for cc in dec.get("claim_checks", []) or []:
        sids = [cc.get("sid")]
        if not cc.get("sid") and cc.get("text"):
            sids = [s["sid"] for s in st["sentences"] if cc["text"] in s["text"]][:1]
        for sid0 in sids:
            for r in (cc.get("refs") or [cc.get("ref")]):
                checks[(sid0, canon_of.get(r, r))] = cc
            checks.setdefault((sid0, "*"), cc)
            sv = cc.get("source") or cc.get("sources") or cc.get("material") or []
            checks.setdefault((sid0, "src"), []).extend([sv] if isinstance(sv, str) else list(sv))
    for uid in order:
        u = umap[uid]
        if u["kind"] == "heading":
            htxt = u["text"]
            hseg = " ".join(seg for _, seg in tok.get(uid, []) if isinstance(seg, str)).strip()
            if hseg and hseg != htxt and "\x00" not in hseg:
                htxt = re.sub(r"^#+\s*", "", hseg)  # an edit_text on a heading (e.g. renumbering after a move)
            body.append("#" * min(u.get("level", 2), 4) + " " + htxt)
            rendered[uid] = htxt
            continue
        segs = []
        for sid, seg in tok[uid]:
            r = O.render_seg(seg, cfg, canon_of, num, works, suf, problems, sid)
            segs.append(r)
            if st.get("draft_mode") and r.strip():
                groups = [[canon_of[x] for x in m.group(3).split(",") if x in canon_of and canon_of[x] in num] for m in TOK.finditer(seg)]
                drows.append({"sid": sid, "unit": uid, "text": re.sub(r"<sup>(.*?)</sup>", r"\1", re.sub(r"⟦[^⟧]*⟧", "", r)).strip(), "groups": [g for g in groups if g]})
            ids = []
            for m in TOK.finditer(seg):
                ids += [canon_of[x] for x in m.group(3).split(",") if x in canon_of and canon_of[x] in num]
            o = orig.get(sid)
            old = " ".join(m["raw"] for m in o["markers"]) if o else ""
            if ids or old:
                new = " ".join(x for x in (O.render_seg(m.group(0), cfg, canon_of, num, works, suf, [], sid).strip() for m in TOK.finditer(seg)) if x)
                plain = re.sub(r"<sup>(.*?)</sup>", r"\1", re.sub(r"⟦[^⟧]*⟧", "", r))
                for ck in dict.fromkeys(ids):
                    w = works[ck]
                    cc = checks.get((sid, ck)) or checks.get((sid, "*"))
                    ov = U.overlap_score(plain, (w.get("title") or "") + " " + (w.get("abstract") or ""))
                    grouped = 0
                    if cc:
                        verdict, why = cc.get("verdict", ""), cc.get("reason", "")
                        grouped = len([x for x in (cc.get("refs") or [cc.get("ref")]) if x]) if (len([x for x in (cc.get("refs") or [cc.get("ref")]) if x]) > 1 or not checks.get((sid, ck))) else 0
                    else:
                        verdict = "not reviewed by agent" if ov >= 0.12 else "weak title overlap - not reviewed by agent, confirm"
                        why = "title keyword overlap %.2f (heuristic only)" % ov
                    srcs = "; ".join("%s = %s %s%s" % (m, recmap[m].get("src", ""), recmap[m].get("loc", ""), (" (original no. %s)" % recmap[m]["n"]) if recmap[m].get("n") is not None and m.startswith("R") else "") for m in w["members"])
                    cmap.append({"sentence_id": sid, "unit": uid, "section": u["section"], "sentence": U.truncate(plain.strip(), 420), "source_record": srcs,
                                 "reviewed": bool(cc),
                                 "old_markers": old, "new_markers": new, "ref_no": num.get(ck, ""), "ref_ids": "+".join(w["members"]),
                                 "reference": C.label(w, 70), "doi": w.get("doi", ""), "verdict": verdict, "basis": why, "overlap": round(ov, 2), "grouped": grouped})
        txt = "".join(segs).strip()
        if u["kind"] in ("figure_caption", "table"):
            txt = "*%s*" % txt if u["kind"] == "figure_caption" else txt
        body.append(txt)
        rendered[uid] = txt
    proper = B.proper_nouns(st["units"])
    reflines, refkeys = O.format_list(cfg, works, num, suf, proper)
    md_body = "\n\n".join(body)
    cfg["text_lang"] = "zh" if U.is_zh(md_body) else "en"  # heading follows the product's language, not the instruction's
    head = "参考文献" if cfg["text_lang"] == "zh" else "References"
    suspect = {}
    for i in st["audit"]["issues"]:
        if i["kind"] in ("doi_invalid_structure", "doi_shared_by_different_titles", "doi_container_conflict"):
            for r in i["where"].split("+"):
                if r in canon_of:
                    suspect[canon_of[r]] = i["kind"]
    fixed_refs = {canon_of.get(f.get("ref")) for f in (dec.get("field_fixes") or []) if f.get("field") == "doi"}
    if suspect:
        zh = cfg["text_lang"] == "zh"
        notes = {"doi_invalid_structure": "（待核实：DOI 结构无法成立，疑似编造或错引）" if zh else
                 " (UNVERIFIED: DOI structure cannot be valid; suspected fabricated or mis-cited entry - see human_confirmation)",
                 "doi_shared_by_different_titles": "（待核实：同一 DOI 在另一条输入记录中对应不同题名）" if zh else
                 " (TO CONFIRM: the same DOI carries a different title in another input record - see human_confirmation)",
                 "doi_container_conflict": "（待核实：DOI 与期刊名不符）" if zh else
                 " (TO CONFIRM: DOI does not match the journal - see human_confirmation)"}
        reflines = [ln + notes.get(suspect[ck], "") if ck in suspect and ck not in fixed_refs else ln for ln, ck in zip(reflines, refkeys)]
    consistency = O.check_rendered(md_body, len(num), cfg, [k for k in uncited if k in num])
    title = "" if st.get("draft_mode") else (st.get("title") or "")
    if any(u["kind"] == "heading" and u.get("level") == 1 for u in st["units"]):
        title = ""
    md = ("# %s\n\n" % title if title else "") + md_body + "\n\n## %s\n\n" % head + "\n\n".join(reflines) + "\n"
    out = U.OUT
    U.write_text(out / "manuscript_revised.md", md)
    U.write_text(out / ("references_%s.md" % cfg["style"]), "# %s (%s, %s)\n\n" % (head, cfg["style"], cfg["system"]) + "\n\n".join(reflines) + "\n")
    ordered = [works[k] for k in refkeys]
    U.write_text(out / "references.bib", S.to_bibtex(ordered))
    U.write_text(out / "references.ris", S.to_ris(ordered))
    # renumber map
    ren = []
    for ck in refkeys:
        w = works[ck]
        olds = [recmap[m].get("n") for m in w["members"] if recmap[m].get("origin") == "manuscript_list"]
        ren.append({"new_no": num.get(ck, ""), "old_no": "+".join(str(x) for x in olds if x is not None) or "(library)",
                    "record_ids": "+".join(w["members"]), "reference": C.label(w, 70),
                    "status": "uncited (kept at end)" if ck in uncited else "cited"})
    for ck in uncited:
        if ck not in num:
            w = works[ck]
            ren.append({"new_no": "(dropped)", "old_no": "+".join(str(recmap[m].get("n")) for m in w["members"] if recmap[m].get("n")), "record_ids": "+".join(w["members"]), "reference": C.label(w, 70), "status": "not used in the new text (source material only)" if st.get("draft_mode") else "uncited: removed from the numbered list"})
    U.write_text(out / "renumber_map.csv", B.rows_csv(ren, ["new_no", "old_no", "record_ids", "reference", "status"]))
    U.write_text(out / "citation_map.csv", B.rows_csv(cmap, ["sentence_id", "unit", "section", "sentence", "old_markers", "new_markers", "ref_no", "ref_ids", "reference", "doi", "verdict", "basis"]))
    dl = []
    for p in merge_log:
        a, b = recmap.get(p["a"], {}), recmap.get(p["b"], {})
        dl.append({"record_a": "%s (%s %s)" % (p["a"], a.get("src", ""), a.get("loc", "")), "record_b": "%s (%s %s)" % (p["b"], b.get("src", ""), b.get("loc", "")),
                   "rule": p["rule"], "evidence": p["evidence"], "decision": p["final"], "label": C.label(a, 50)})
    U.write_text(out / "dedup_log.csv", B.rows_csv(dl, ["record_a", "record_b", "rule", "evidence", "decision", "label"]))
    vrec = (ver or {}).get("records", {})
    vrows, unverified = [], []
    for ck in (refkeys if st.get("draft_mode") else refkeys + [k for k in works if k not in num]):
        w = works[ck]
        st_on = [vrec.get(m, {}).get("online", "not verified online (verify not run)") for m in w["members"]]
        mm = sum((vrec.get(m, {}).get("mismatches", []) for m in w["members"]), [])
        best = next((x for x in st_on if x.startswith("verified")), None) or next((x for x in st_on if not x.startswith(("not attempted", "unchecked", "not verified"))), st_on[0] if st_on else "")
        miss = S.missing_fields(w)
        din = next((recmap.get(m, {}).get("doi") for m in w["members"] if recmap.get(m, {}).get("doi")), "")
        prov = w.get("provenance", {})
        fin = ("kept as in the material; external check differs (see human_confirmation)" if w.get("ext_diffs")
               else "input DOI did not match; DOI replaced from Crossref by title+author match - authors must confirm" if "doi" in prov and din and din != w.get("doi")
               else "verified (input metadata)" if best.startswith("verified") and not prov
               else "verified; some fields filled from Crossref (see filled_fields)" if best.startswith("verified")
               else "not verified: " + best)
        integ = sorted({i["kind"] for i in st["audit"]["issues"] if i["kind"] in INTEGRITY_KINDS and set(i["where"].split("+")) & set(w["members"])})
        if integ:
            fin = "OFFLINE CHECK FAILED (%s); %s" % (", ".join(integ), fin)
        vrows.append({"no": num.get(ck, "-"), "record_ids": "+".join(w["members"]), "reference": C.label(w, 60), "type": w.get("type"), "doi_in_input": din, "doi": w.get("doi", ""),
                      "final_status": fin, "online_check": best, "mismatches": "; ".join(mm), "missing_fields": ", ".join(miss),
                      "filled_fields": "; ".join("%s<-%s" % (k, v) for k, v in w.get("provenance", {}).items())})
        if not best.startswith("verified"):
            unverified.append("%s %s: %s" % (num.get(ck, ck), C.label(w, 40), best))
    U.write_text(out / "verification.csv", B.rows_csv(vrows, ["no", "record_ids", "reference", "type", "doi_in_input", "doi", "final_status", "online_check", "mismatches", "missing_fields", "filled_fields"]))
    # human confirmation
    hc = list(dec.get("human_confirmation", []) or [])
    for p in merge_log:
        if p["final"].startswith("candidate"):
            hc.append("Possible duplicate not merged: %s ~ %s (%s)" % (p["a"], p["b"], p["rule"]))
        elif p["final"] == "merged" and p["rule"].startswith("D3"):
            hc.append("Preprint merged into published version: %s + %s - confirm the published version is the one meant" % (p["a"], p["b"]))
    for i in st["audit"]["issues"]:
        if i["kind"] in ("metadata_conflict",):
            hc.append("Metadata conflict %s: %s" % (i["where"], i["detail"]))
        elif i["kind"] in INTEGRITY_KINDS:
            rids = i["where"].split("+")
            fixed = any(f.get("ref") in rids for f in (dec.get("field_fixes") or []))
            nos = ", ".join("[%s]" % num[canon_of[r]] for r in rids if r in canon_of and canon_of[r] in num) or "not in the final list"
            hc.append("%s %s (now %s): %s%s" % (INTEGRITY_KINDS[i["kind"]], i["where"], nos, i["detail"],
                                                " - a field fix was applied, confirm it" if fixed else " - kept as given; authors must check the original record"))
    for sid, what in problems:
        hc.append("%s: %s" % (sid, what))
    for ck in refkeys:  # material-only: external differences of cited works, kept verbatim in the list
        if works[ck].get("ext_diffs"):
            hc.append("[%s] %s kept as in the material; external check differs (authors to confirm): %s" % (
                num.get(ck, "?"), C.label(works[ck], 40), "; ".join(dict.fromkeys(works[ck]["ext_diffs"]))[:400]))
    if cfg["style"] == "apa7":
        ab = [C.label(works[k], 30) for k in num if works[k].get("container") and not works[k].get("container_full")
              and re.fullmatch(r"(?:[A-Z][a-z]{0,6}\.?\s?|[A-Z]+\s?|&\s?)+", works[k]["container"].strip())]
        if ab:
            hc.append("APA needs full journal titles; %d entries keep the abbreviated title from the input (not expanded without a source): %s" % (len(ab), "; ".join(ab[:8])))
    if (st.get("draft_mode") or scope) and uncited:
        hc.append("%d works of the source list are not cited in this product and are left out of its reference list (renumber_map.csv)" % len(uncited))
    for ck in ([] if (st.get("draft_mode") or scope) else uncited):
        hc.append("Uncited list entry %s (%s): %s" % (C.label(works[ck], 40), "+".join(works[ck]["members"]), "kept at the end of the list" if ck in num else "removed from the numbered list"))
    for e in log:
        if e["action"].startswith("ERROR"):
            hc.append("Edit not applied: %s %s (%s)" % (e["action"], e.get("where"), e.get("reason")))
    nlow = sum(1 for r in cmap if r["verdict"].startswith("weak title overlap"))
    low_partial = ["%s %s (%s; overlap %.2f)" % (r["sentence_id"], r["ref_ids"], r["reference"][:50], r["overlap"]) for r in cmap
                   if r["reviewed"] and r["verdict"].strip().lower() == "partial" and r["overlap"] < 0.12]
    low_partial += ["%s %s (%s; overlap %.2f): one verdict was given for several records - judge this record on its own" % (
                        r["sentence_id"], r["ref_ids"], r["reference"][:50], r["overlap"]) for r in cmap
                    if r["reviewed"] and r.get("grouped") and ((r["overlap"] < 0.12 and r["grouped"] <= 3) or r["verdict"].strip().lower() in ("mismatch", "partial", "unverifiable"))]
    rendered_units = [{"id": uid, "section": umap[uid]["section"], "kind": umap[uid]["kind"], "text": rendered.get(uid, umap[uid]["text"] if umap[uid]["kind"] == "heading" else "")} for uid in order]
    # change log (auto + agent)
    auto = []
    nren = sum(1 for r in ren if r["old_no"] not in ("(library)", "") and str(r["new_no"]) != r["old_no"])
    if nren and st.get("draft_mode"):
        auto.append({"action": "numbering", "where": "new text", "before": "material numbers", "after": "%d cited works numbered [1]-[%d] by first appearance (old -> new in renumber_map)" % (len(num), len(num)), "reason": "case asks for continuous numbering from [1]"})
    elif nren:
        auto.append({"action": "renumber", "where": "whole manuscript", "before": "old numbering", "after": "%d entries renumbered by first appearance (renumber_map.csv)" % nren, "reason": "sequential (order-of-first-citation) numbering after edits/merges"})
    nm = sum(1 for p in merge_log if p["final"] == "merged")
    if nm:
        auto.append({"action": "merge duplicates", "where": "reference list/library", "before": "%d records" % len(recmap), "after": "%d works" % len(works), "reason": "%d merge decisions with explicit rules (dedup_log.csv)" % nm})
    auto.append({"action": "format reference list", "where": "reference list", "before": "source formats", "after": "%s (%s)" % (cfg["style"], cfg["system"]), "reason": "target style"})
    for e in log:
        wh = e.get("where", "")
        if wh in canon_of and canon_of[wh] in num:
            e["where"] = "%s (now %s)" % (wh, num[canon_of[wh]] if cfg["system"] == "numeric" else C.label(works[canon_of[wh]], 25))
    changes = auto + log
    U.write_text(out / "change_log.md", "# Change log\n\n| # | action | where | before | after | reason |\n|---|---|---|---|---|---|\n" + "\n".join(
        "| %d | %s | %s | %s | %s | %s |" % (i + 1, e.get("action", ""), e.get("where", ""), _cell(e.get("before", "")), _cell(e.get("after", "")), _cell(e.get("reason", ""))) for i, e in enumerate(changes)) + "\n")
    ncite = len({r["sentence_id"] for r in cmap})
    status = "complete" if consistency["pass"] and not any(e["action"].startswith("ERROR") for e in log) else "partial"
    unres = consistency.get("unresolved", 0)
    if not st["records"] or not num:
        status = "partial"
        hc.insert(0, "No reference records could be read from the input (missing/empty/unparsed reference list or library): the reference list could not be produced; in-text citations are left unresolved.")
    elif cmap and unres and unres >= max(2, len({r["sentence_id"] for r in cmap}) // 3):
        status = "partial"
        hc.insert(0, "%d citations could not be matched to any record; the result is partial." % unres)
    if not st["units"] and not st.get("draft_mode") and not st["records"]:
        status = "failed"
        hc.insert(0, "No usable input material (no manuscript text and no reference records were found in /input).")
    instr = st.get("instruction", "")
    other = (S.unsupported_style_request(instr) if dec.get("style") else S.unsupported_style(instr)) or cfg.get("unknown_style")
    style_gap = ""
    if other:
        style_gap = "Target style '%s' is not implemented by the kit: the list was formatted in %s as the closest supported style and must be converted before submission." % (
            other, cfg["style"])
        status = "partial" if status == "complete" else status
        hc.insert(0, style_gap)
    summary = {"low_overlap_partial": low_partial, "style": cfg["style"], "system": cfg["system"], "marker": cfg["marker"], "units_out": len(order),
               "citing_sentences": ncite, "works_in_list": len(num), "records_in": len(recmap), "merged_records": len(recmap) - len(works),
               "uncited": len(uncited), "edits_applied": sum(1 for e in log if not e["action"].startswith(("ERROR", "field"))),
               "fields_fixed_or_filled": sum(1 for e in log if e["action"].startswith("field")),
               "edit_errors": sum(1 for e in log if e["action"].startswith("ERROR")), "claim_checks_by_agent": len(dec.get("claim_checks", []) or []),
               "citations_weak_overlap_unreviewed": nlow, "verified_online": sum(1 for v in vrows if v["online_check"].startswith("verified")),
               "network": (ver or {}).get("network", "verify not run"), "consistency": consistency}
    if style_gap:
        summary["style_gap"] = style_gap
    report = _report(st, cfg, summary, ren, dl, vrows, hc, changes, cmap)
    U.write_text(out / "report.md", report)
    files = ["manuscript_revised.md", "references_%s.md" % cfg["style"], "references.bib", "references.ris", "citation_map.csv",
             "renumber_map.csv", "dedup_log.csv", "verification.csv", "change_log.md", "report.md"]
    if not quick:
        try:
            from docxwriter import write_docx
            blocks = [{"kind": "title", "text": title}] if title else []
            for b in md.split("\n\n"):
                b = re.sub(r"<sup>(.*?)</sup>", r"^\1^", b.strip())
                if not b:
                    continue
                if b.startswith("## "):
                    blocks.append({"kind": "heading", "level": 1, "text": b[3:]})
                elif not b.startswith("# "):
                    blocks.append({"kind": "para", "text": b})
            write_docx(blocks, str(out / "manuscript_revised.docx"), lang=cfg["lang"], title=title or "Manuscript")
            files.append("manuscript_revised.docx")
            pdf, how, pngs = O.render_previews(str(out / "manuscript_revised.docx"), str(out / "manuscript_revised.md"), cfg["lang"])
            if pdf:
                files += ["manuscript_revised.pdf"] + [p.split("/")[-1] for p in pngs]
            summary["preview"] = how or "not rendered"
        except Exception as e:  # noqa: BLE001
            summary["preview"] = "failed: %s" % e
    summary["wording"] = wording_check(st, rendered, log)
    summary["dois_kept"] = "%d of %d listed works carry a DOI (none removed; added ones are marked in verification.csv)" % (
        sum(1 for k in num if works[k].get("doi")), len(num))
    fmt_by_ck = dict(zip(refkeys, reflines))
    if st.get("draft_mode"):
        erows, eflags = draft_evidence(st, drows, checks, canon_of, num, works, fmt_by_ck)
        summary["evidence_rows"], summary["evidence_flags"] = erows, eflags
        U.write_text(out / "evidence_map.md", _evidence_md(erows))
        files.append("evidence_map.md")
        for f in eflags:
            hc.append("Evidence check %s" % f)
    res = result_json(st, cfg, summary, status, files, reflines, cmap, ren, dl, vrows, hc, changes, rendered_units, fmt_by_ck, canon_of, works)
    U.write_json(out / "result.json", res)
    return summary, status, hc, log


NUM_RE = re.compile(r"(?<![A-Za-z\d.,])\d+(?:[.,]\d+)?")
MARK_RE = re.compile(r"\[[\d,\s\u2013\-]+\]|\^[^^]*\^")


def _nums(text):
    t = MARK_RE.sub(" ", text)
    return [n for n in NUM_RE.findall(t) if not re.fullmatch(r"(19|20)\d{2}", n)]


def draft_evidence(st, drows, checks, canon_of, num, works, fmt_by_ck):
    """One row per draft sentence: the sentence, its citations, the verbatim material sentence(s) that state it (with
    ids), and machine flags: material sentence does not cite the work / number not in the material / two numbers
    under one citation group / no material sentence located."""
    mats = st.get("material_sentences") or []
    msid = {m["sid"]: m for m in mats}
    def mrefs(m):
        out = set()
        for mk in m.get("markers", []) or []:
            for r in mk.get("rids", []) or []:
                if r in canon_of:
                    out.add(canon_of[r])
        for mt in m.get("mentions", []) or []:
            for r in (mt.get("rids", []) if isinstance(mt, dict) else []) or []:
                if r in canon_of:
                    out.add(canon_of[r])
        return out
    rows, flags = [], []
    for d in drows:
        cited = list(dict.fromkeys(ck for g in d["groups"] for ck in g))
        cc = checks.get((d["sid"], "*")) or {}
        src = list(dict.fromkeys(str(x) for x in (checks.get((d["sid"], "src")) or [])))
        chosen = []
        for x in src:
            x = str(x).strip()
            if x in msid:
                chosen.append(x)
            else:
                cand = [m for m in mats if m["unit"] == x or m["sid"].endswith("-" + x) or m["unit"].endswith("-" + x)]
                if cand:
                    chosen.append(max(cand, key=lambda m: U.overlap_score(d["text"], m["text"]))["sid"])
        located_by = "agent" if chosen else "kit (best word overlap among material sentences citing the same work)"
        if not chosen:
            for ck in cited:
                cand = [m for m in mats if ck in mrefs(m)]
                if cand:
                    best = max(cand, key=lambda m: U.overlap_score(d["text"], m["text"]))
                    if best["sid"] not in chosen:
                        chosen.append(best["sid"])
            if not chosen and mats:
                best = max(mats, key=lambda m: U.overlap_score(d["text"], m["text"]))
                if U.overlap_score(d["text"], best["text"]) >= 0.15:
                    chosen.append(best["sid"])
        chosen = list(dict.fromkeys(chosen))[:4]
        qn0 = set(n.replace(",", "") for n in _nums(" ".join(msid[x]["text"] for x in chosen)))
        miss0 = [n for n in _nums(d["text"]) if n.replace(",", "") not in qn0]
        if miss0:  # add the material sentence that states the missing numbers
            cand = [m for m in mats if m["sid"] not in chosen and sum(1 for n in miss0 if n.replace(",", "") in set(x.replace(",", "") for x in _nums(m["text"]))) > 0]
            if cand:
                best = max(cand, key=lambda m: (sum(1 for n in miss0 if n.replace(",", "") in set(x.replace(",", "") for x in _nums(m["text"]))), U.overlap_score(d["text"], m["text"])))
                chosen.append(best["sid"])
        quoted = " ".join(msid[x]["text"] for x in chosen)
        num_src = {}
        for x in chosen:
            mp = re.split(r"(\[[\d,\s\u2013\-]+\])", msid[x]["text"])
            for i in range(0, len(mp), 2):
                for n in _nums(mp[i]):
                    num_src.setdefault(n.replace(",", ""), mp[i + 1] if i + 1 < len(mp) else x)
        fl = []
        if cited and not chosen:
            fl.append("no material sentence located for this claim")
        for ck in cited:
            if chosen and not any(ck in mrefs(msid[x]) for x in chosen):
                fl.append("[%s] is not cited by the quoted material sentence: confirm that this work states the claim" % num.get(ck, "?"))
        if chosen:
            qn = set(n.replace(",", "") for n in _nums(quoted))
            miss = [n for n in _nums(d["text"]) if n.replace(",", "") not in qn]
            if miss:
                fl.append("number(s) %s not found in the quoted material sentence(s)" % ", ".join(dict.fromkeys(miss)))
        parts = re.split(r"(\[[\d,\s\u2013\-]+\])", d["text"])
        for i in range(1, len(parts), 2):
            nworks = sum((int(b) - int(a) + 1) if b else 1 for a, b in re.findall(r"(\d+)\s*(?:[\u2013\-]\s*(\d+))?", parts[i]))
            big = set(n for n in _nums(parts[i - 1]) if len(n.replace(",", "").split(".")[0]) >= 2)
            srcs = set(num_src.get(n.replace(",", ""), "?") for n in big)
            if nworks >= 2 and len(big) >= 2 and len(srcs) >= 2:
                fl.append("numbers %s share one citation group %s: give each number its own citation" % (", ".join(sorted(big)), parts[i]))
        nw = len(MARK_RE.sub(" ", d["text"]).split())
        if nw > 40:
            fl.append("long sentence (%d words): split into short sentences, one claim each" % nw)
        rows.append({"sentence_id": d["sid"], "sentence": d["text"],
                     "citations": ["[%s] %s" % (num.get(ck, "?"), C.label(works[ck], 60)) for ck in cited],
                     "material": [{"id": x, "text": msid[x]["text"]} for x in chosen], "located_by": located_by if chosen else "-",
                     "agent_verdict": ("%s: %s" % (cc.get("verdict", ""), cc.get("reason", ""))).strip(": ") or "-",
                     "check": "; ".join(fl) if fl else ("material sentence states the claim and cites the same work" if cited else "no citation (connective/summary sentence)")})
        flags += ["%s: %s" % (d["sid"], f) for f in fl]
    return rows, flags


def _evidence_md(rows):
    L = ["# Sentence-level evidence map", "", "One row per sentence of the new text: citation(s), the verbatim material sentence(s) with ids, and the check.", ""]
    for i, r in enumerate(rows, 1):
        L.append("%d. **%s**" % (i, r["sentence"]))
        L.append("   - citations: %s" % ("; ".join(r["citations"]) or "none"))
        for m in r["material"]:
            L.append("   - material %s: \"%s\"" % (m["id"], m["text"]))
        L.append("   - check: %s" % r["check"])
        L.append("")
    return "\n".join(L)


def _strip(text):
    out, last = [], 0
    for mk in C.find_markers(text, None):
        out.append(text[last:mk["start"]])
        last = mk["end"]
    out.append(text[last:])
    t = re.sub(r"<sup>.*?</sup>|==[^=]*==|\*", "", "".join(out))
    t = re.sub(r"\(\s*\)|\[\s*\]", "", t)
    return re.sub(r"\s+", "", t)


def wording_check(st, rendered, log):
    """Prose outside citation markers must be unchanged unless an edit_text/edit_sentence changed it."""
    edited = {e.get("where", "").split(".")[0] for e in log if e.get("action", "").startswith(("edit text", "edit sentence"))}
    umap = {u["id"]: u for u in st["units"]}
    changed = [uid for uid, txt in rendered.items() if uid in umap and umap[uid]["kind"] != "heading" and _strip(umap[uid]["text"]) != _strip(txt) and uid not in edited]
    return {"paragraphs_compared": len(rendered), "changed_outside_citations_without_edit": changed[:20],
            "verdict": "PASS: wording outside citation markers unchanged (except recorded edits)" if not changed else "CHECK: wording differs in %d paragraph(s) without a recorded edit" % len(changed)}


def _cell(s):
    return str(s).replace("|", "/").replace("\n", " ")[:300]


def _report(st, cfg, sm, ren, dl, vrows, hc, changes, cmap):
    L = ["# Reference and citation management report", "",
         "Case: %s | style: %s (%s, %s markers) | toolkit citekit %s" % (st["case_id"], cfg["style"], cfg["system"], cfg["marker"], U.VERSION), "",
         "## Summary (machine-checked)", ""]
    c = sm["consistency"]
    L += ["- Input: %d records (%d in the manuscript list, %d from libraries); %d citing sentences." % (
        sm["records_in"], st["audit"]["counts"]["list_entries"], st["audit"]["counts"]["library_records"], sm["citing_sentences"]),
        "- Output list: %d works; %d records merged as duplicates; %d uncited entries; %d edits applied (%d errors); %d reference fields fixed or filled." % (
        sm["works_in_list"], sm["merged_records"], sm["uncited"], sm["edits_applied"], sm["edit_errors"], sm["fields_fixed_or_filled"]),
        "- Consistency proof (rendered text re-parsed): %s - %s" % ("PASS" if c["pass"] else "FAIL", "; ".join(c["checks"])),
        "- Source verification: %s; %d of %d works verified against Crossref; details in verification.csv." % (sm["network"], sm["verified_online"], len(vrows)),
        "- Claim-citation checks: %d by the agent; %d citations with weak title overlap left for review." % (sm["claim_checks_by_agent"], sm["citations_weak_overlap_unreviewed"]), ""]
    L += ["## Audit findings at intake", ""]
    kinds = {}
    for i in st["audit"]["issues"]:
        kinds.setdefault(i["kind"], []).append(i)
    for k, v in kinds.items():
        L.append("- **%s** (%d): %s" % (k, len(v), "; ".join(U.truncate("%s: %s" % (x["where"], x["detail"]), 140) for x in v[:4]) + (" ..." if len(v) > 4 else "")))
    L += ["", "## Deduplication decisions", ""] + ["- %s + %s -> %s (%s; %s)" % (d["record_a"], d["record_b"], d["decision"], d["rule"], d["evidence"]) for d in dl[:40]]
    flagged = [r for r in cmap if r.get("reviewed") and r["verdict"] != "supported"]
    L += ["", "## Claim-level citation checks (non-default verdicts)", ""] + ["- %s [%s] %s -> %s: %s" % (r["sentence_id"], r["ref_no"], U.truncate(r["sentence"], 90), r["verdict"], r["basis"]) for r in flagged[:40]]
    L += ["", "## Items for human confirmation", ""] + ["- " + h for h in hc[:80]]
    L += ["", "## Files", "", "manuscript_revised.md/.docx/.pdf (editable text + preview), references_%s.md, references.bib, references.ris, citation_map.csv (sentence -> reference -> verdict), renumber_map.csv (old -> new number), dedup_log.csv (merge rule + evidence), verification.csv (field checks, Crossref), change_log.md." % cfg["style"]]
    return "\n".join(L) + "\n"


CONTRACT_HINTS = [
    (r"deliver|产物|成稿|稿件|manuscript|target|output|result|主结果|目标", "deliverable"),
    (r"evidence|source|映射|来源|mapping|citation|引用|溯源|trace", "evidence"),
    (r"change|修改|log|version|版本|边界|diff|revision|记录", "change"),
    (r"preserv|fact|事实|保留|数字", "preserved"),
    (r"dedup|duplicate|去重|合并|merge", "dedup"),
    (r"verif|核验|check|一致|consisten|校验", "verify"),
    (r"number|编号|renumber|order|序号", "renumber"),
    (r"format|style|格式|规范|bib", "format"),
    (r"uncertain|不确定|confirm|确认|gap|缺口|risk|limit|异常", "uncertain"),
    (r"status|状态", "status"),
]


def _compact_changes(changes):
    out, fills = [], {}
    for e in changes:
        if e.get("action") == "field completed":
            f = str(e.get("after", "")).split(":")[0]
            fills[f] = fills.get(f, 0) + 1
            continue
        out.append({k: e.get(k, "") for k in ("action", "where", "before", "after", "reason")})
    if fills:
        out.append({"action": "fields completed from Crossref (empty fields only)", "where": "reference list",
                    "before": "empty", "after": ", ".join("%s x%d" % kv for kv in sorted(fills.items())),
                    "reason": "per-record values and sources in verification.csv"})
    return out


def result_json(st, cfg, sm, status, files, reflines, cmap, ren, dl, vrows, hc, changes, units_out, fmt_by_ck, canon_of, works):
    audit, by_sid = [], {}
    for r in cmap:
        if r["sentence_id"] not in by_sid:
            by_sid[r["sentence_id"]] = {"sentence_id": r["sentence_id"], "sentence": r["sentence"], "citation": r["new_markers"], "references": []}
            audit.append(by_sid[r["sentence_id"]])
        by_sid[r["sentence_id"]]["references"].append(
            {"ref": ("[%s] " % r["ref_no"] if cfg["system"] == "numeric" else "") + r["reference"], "source_record": r["source_record"],
             "check": r["verdict"], **({"reason": r["basis"]} if r.get("reviewed") else {})})
    ref_audit = []
    for v in vrows:
        ck = canon_of.get(v["record_ids"].split("+")[0])
        w = works.get(ck, {})
        ref_audit.append({"no": v["no"], "reference": v["reference"],
                          "source_records": "; ".join("%s = %s %s" % (m, next((x.get("src", "") for x in st["records"] if x["rid"] == m), ""),
                                                                       next((x.get("loc", "") for x in st["records"] if x["rid"] == m), "")) for m in w.get("members", [])),
                          "verification": v["online_check"], "problems": "; ".join(x for x in (v["mismatches"], ("missing " + v["missing_fields"]) if v["missing_fields"] else "") if x),
                          "fields_filled": v["filled_fields"]})
    manuscript = [{"id": u["id"], "section": u["section"], "text": u["text"]} if u["kind"] != "heading" else {"id": u["id"], "heading": u["text"]} for u in units_out]
    head = "参考文献" if cfg.get("text_lang", cfg["lang"]) == "zh" else "References"
    deliverable = {"summary": "Revised manuscript with synchronised citations and a %s (%s) reference list of %d works; numbering/consistency proof %s; %d open items listed under human_confirmation." % (
                       cfg["style"], cfg["system"], len(reflines), "PASS" if sm["consistency"]["pass"] else "FAIL", len(hc)),
                   "manuscript": manuscript, "reference_list_heading": head, "reference_list": reflines, "files": ["/app/output/" + f for f in files]}
    pieces = {
        "deliverable": deliverable,
        "evidence": {"citation_audit": audit, "reference_audit": ref_audit,
                     "note": "citation_audit: every citing sentence -> its new marker -> the formatted reference -> the input record (file + paragraph/line) -> check. 'not reviewed by agent' = no claim-level judgement was made."},
        "change": dict({"changes": _compact_changes(changes), "human_confirmation": hc, "dedup_decisions": dl},
                       **({"renumber_map": ren} if cfg["system"] == "numeric" else {})),
        "preserved": {"rule": "Author names, titles, years, volumes, issues, pages and DOIs are copied from the input records; a field is changed only by a recorded field fix with its source, and empty fields are filled only from another input record or Crossref (listed per reference in reference_audit.fields_filled).",
                      "wording_check": sm.get("wording"), "dois": sm.get("dois_kept"), "consistency_proof": sm["consistency"]},
        "dedup": {"decisions": dl},
        "verify": {"network": sm["network"], "reference_audit": ref_audit, "consistency": sm["consistency"]},
        "renumber": {"map": ren},
        "format": {"style": cfg["style"], "system": cfg["system"], "reference_list": reflines},
        "uncertain": {"human_confirmation": hc},
        "status": status,
    }
    dm = bool(st.get("draft_mode"))
    if dm:
        erows = sm.get("evidence_rows") or []
        pieces["evidence"] = {"sentence_evidence": erows,
                              "references": [{"no": r.get("no"), "reference": r.get("reference"), "input_record": r.get("source_records"), "check": r.get("verification")} for r in ref_audit]}
        pieces["preserved"] = {"rule": "Every number, condition and claim in the new text is taken from the quoted material sentence (sentence_evidence); reference fields are copied verbatim from the material; external differences are open items.",
                               "dois": sm.get("dois_kept"), "consistency_proof": sm["consistency"]}
        deliverable["summary"] = "New text (%d paragraph(s), %d sentences) with %d cited works in %s numbering; every sentence is mapped to verbatim material sentence(s) in evidence_map; %d open item(s)." % (
            sum(1 for u in units_out if u["kind"] != "heading"), len(erows), len(reflines), cfg["style"], len(hc))
    from collections import Counter
    vc = Counter(x["check"] for a in audit for x in a["references"])
    kinds = Counter(i["kind"] for i in st["audit"]["issues"])
    rep = ["Product: %s; target style %s (%s); %d paragraphs, %d citing sentences, %d works in the reference list." % (
               "agent-written text" if st.get("draft_mode") else "revised manuscript", cfg["style"], cfg["system"],
               sum(1 for u in units_out if u["kind"] != "heading"), len(audit), len(reflines)),
           "Numbering/list consistency (rendered text re-parsed): %s. Wording outside citations: %s." % (
               "PASS" if sm["consistency"]["pass"] else "FAIL", (sm.get("wording") or {}).get("verdict", "-")),
           "Claim-citation checks: " + (", ".join("%s %d" % kv for kv in vc.most_common()) or "none") + ".",
           ("Problems found in the source material (context only; not carried into the new text): " if st.get("draft_mode") else "Problems found in the input: ")
           + (", ".join("%s %d" % kv for kv in kinds.most_common(10)) or "none") + ".",
           ("Duplicates: %d input records merged into %d works (rules in evidence/dedup decisions)." % (sm["records_in"], sm["records_in"] - sm["merged_records"])
            if sm["merged_records"] else "Duplicates: none found among %d input records." % sm["records_in"]),
           "Source verification: %s; %d works verified against Crossref." % (sm["network"], sm["verified_online"]),
           "Open items for the authors: %d (human_confirmation)." % len(hc)]
    if dm:
        nfl = len(sm.get("evidence_flags") or [])
        rep = ["Product: new text, %d paragraph(s), %d sentences, %d works cited, %s %s numbering." % (
                   sum(1 for u in units_out if u["kind"] != "heading"), len(sm.get("evidence_rows") or []), len(reflines), cfg["style"], cfg["system"]),
               "Text and reference list numbering re-parsed: %s." % ("consistent" if sm["consistency"]["pass"] else "INCONSISTENT"),
               "Sentence evidence: every cited sentence quoted against the material; %d flag(s) listed under human_confirmation." % nfl,
               "Reference metadata: copied verbatim from the material; external differences listed as open items.",
               "Open items for the authors: %d." % len(hc)]
    res = {"case_id": st["case_id"], "audit_report": rep}
    used = set()
    for k, desc in (st.get("contract") or {}).items():
        if k == "case_id":
            continue
        hay = "%s %s" % (k, desc if isinstance(desc, str) else "")
        kind = next((v for rx, v in CONTRACT_HINTS if re.search(rx, k, re.I)), None) or next((v for rx, v in CONTRACT_HINTS if re.search(rx, hay, re.I)), "deliverable")
        res[k] = pieces[kind]
        used.add(kind)
    if "deliverable" not in used:
        res["revised_manuscript"] = deliverable
    if "evidence" not in used:
        res["citation_audit"] = audit
    if "change" not in used:
        res["change_log"] = pieces["change"]
    res.setdefault("status", status)
    res["status_reason"] = ("numbering/list consistency proven on the rendered text and every edit applied; %d open item(s) listed under human_confirmation" % len(hc)) if status == "complete" else "consistency check failed or an edit was not applied: see summary.consistency and human_confirmation"
    if sm.get("style_gap") and status != "complete":
        failed = not sm["consistency"]["pass"] or sm.get("edit_errors") or sm["consistency"].get("unresolved")
        res["status_reason"] = sm["style_gap"] + (" Other open points: see summary.consistency and human_confirmation." if failed else "")
    res["summary"] = {k: v for k, v in sm.items() if k not in ("evidence_rows", "evidence_flags") and not (dm and k in ("wording", "records_in", "merged_records", "uncited", "edits_applied", "fields_fixed_or_filled", "citations_weak_overlap_unreviewed"))}
    res["human_confirmation"] = hc
    res["method"] = "citekit %s: parse manuscript + libraries -> audit -> rule-based dedup -> agent decisions (edits, claim checks) -> renumber by first appearance -> %s formatting -> re-parse proof" % (U.VERSION, cfg["style"])
    res["input_snapshot"] = {"case": st.get("case_path"), "files": st["files"]}
    _fit(res, st, deliverable, audit, ref_audit)
    return res


RESULT_LIMIT = 88000  # bytes; keep result.json compact


def _size(res):
    return len(json.dumps(res, ensure_ascii=False, indent=1).encode("utf-8"))


def _fit(res, st, deliverable, audit, ref_audit):
    """Keep result.json readable and under RESULT_LIMIT: full texts stay in the output files; result.json keeps every
    citation row, every reference row and as much of the revised text as fits. Each step is recorded in res['size_note']."""
    notes = []
    if _size(res) > RESULT_LIMIT:
        for a in audit:
            a["sentence"] = U.truncate(a["sentence"], 160)
        notes.append("citation_audit sentences shortened to 160 characters (full sentences in citation_map.csv)")
    if _size(res) > RESULT_LIMIT:
        for r in ref_audit:
            r["source_records"] = U.truncate(r.get("source_records", ""), 60)
        for a in audit:
            for x in a["references"]:
                x["ref"] = U.truncate(x["ref"], 60)
        notes.append("reference labels and source records shortened (full in citation_map.csv / verification.csv)")
    if _size(res) > RESULT_LIMIT:
        for a in audit:
            a["sentence"] = U.truncate(a["sentence"], 70)
        notes.append("citation_audit sentences shortened to 70 characters")
    if _size(res) > RESULT_LIMIT:
        for a in audit:  # supported rows keep their verdict; their reason text is in citation_map.csv
            for x in a["references"]:
                if str(x.get("check", "")).lower() == "supported":
                    x.pop("reason", None)
        notes.append("reasons of 'supported' verdicts only in citation_map.csv")
    if _size(res) > RESULT_LIMIT and deliverable.get("manuscript"):
        orig = {u["id"]: u["text"] for u in st["units"]}
        kept = [m for m in deliverable["manuscript"] if "heading" in m or m.get("text") != orig.get(m["id"])]
        if len(kept) < len(deliverable["manuscript"]):
            deliverable["manuscript"] = kept
            deliverable["manuscript_note"] = ("result.json lists headings and the %d paragraphs whose text changed (citation markers or edits); "
                                              "the complete revised manuscript is /app/output/manuscript_revised.md (+ .docx)" % sum(1 for m in kept if "text" in m))
            notes.append("deliverable.manuscript limited to changed paragraphs")
    while _size(res) > RESULT_LIMIT and sum(1 for m in deliverable.get("manuscript") or [] if "text" in m) > 0:
        ms = deliverable["manuscript"]
        last = max(i for i, m in enumerate(ms) if "text" in m)
        ms.pop(last)
        deliverable["manuscript_note"] = ("result.json lists the first %d changed paragraphs (size limit); the complete revised manuscript is "
                                          "/app/output/manuscript_revised.md (+ .docx)" % sum(1 for m in ms if "text" in m))
        if "deliverable.manuscript truncated to fit" not in notes:
            notes.append("deliverable.manuscript truncated to fit")
    if notes:
        res["size_note"] = "; ".join(notes)


def skeleton(st):
    """Safety net: an automatic build without agent decisions (renumbering, dedup by rules, target style, offline
    audit) so that a contract-complete, honest-partial result exists from the first minute. The agent's own build
    overwrites it. Falls back to a key-only skeleton if the automatic build fails."""
    try:
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()):
            sm, status, hc, log = build(st, {}, None, quick=True)
        res = U.read_json(U.OUT / "result.json", None)
        if isinstance(res, dict) and res.get("case_id") == st["case_id"]:
            res["status"] = "partial"
            res["status_reason"] = ("automatic pre-build by citekit init (no agent decisions yet: no claim checks, no placeholder "
                                    "fills, no requested edits applied); replaced by the agent's build")
            res.setdefault("human_confirmation", []).insert(0, "Automatic pre-build only: requested structural edits, citation insertions and claim-level checks are NOT done in this version.")
            U.write_json(U.OUT / "result.json", res)
            return
    except Exception:
        pass
    res = {"case_id": st["case_id"], "status": "in_progress"}
    for k in (st.get("contract") or {}):
        if k != "case_id":
            res[k] = "pending: citekit build not yet run"
    res["input_snapshot"] = {"case": st.get("case_path"), "files": st["files"]}
    U.write_json(U.OUT / "result.json", res)
