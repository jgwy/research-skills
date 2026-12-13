#!/usr/bin/env python3
"""Step 3: merge the agent's answers.json into the parse, verify every quote/locator, set status, write deliverables.

  python3 pa08_finalize.py [--work /app/work] [--out /app/output] [--answers /app/work/answers.json]

Each evidence item needs an existing block/table id and a quote found verbatim there (whitespace, hyphens, ligatures
normalised); a quote found elsewhere is re-pointed, nowhere fails. Answer numbers must occur in the evidence unless
basis is 'reasonable_inference' (flagged). Prints DONE or FAILED lines.
"""
import argparse, csv, json, os, re, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.dont_write_bytecode = True  # the skill dir may be read-only; never leave __pycache__
sys.path.insert(0, HERE)


def norm(s):
    s = (s or "").replace("­", "").replace("ﬁ", "fi").replace("ﬂ", "fl").replace("‐", "-").replace("‑", "-")
    s = re.sub(r"\^\{([^}]*)\}|_\{([^}]*)\}", lambda m: m.group(1) or m.group(2) or "", s)
    s = re.sub(r"(\w)-\s+(\w)", r"\1\2", s)
    s = s.replace("−", "-").replace("–", "-").replace("—", "-").replace("’", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", s).strip().lower()


def nospace(s):
    return re.sub(r"[\s\-]", "", norm(s))


def load_docs(out, st):
    docs = []
    for dm in st["docs_meta"]:
        if dm.get("structure") and os.path.exists(os.path.join(out, dm["structure"])):
            d = json.load(open(os.path.join(out, dm["structure"]), encoding="utf-8"))
            if not d.get("files"):  # structure.json is written before prepare records the deliverable paths
                import pa08_assist as AS
                d["files"] = AS.deliverable_files(out, dm["structure"], d.get("stem"))
            docs.append(d)
    return docs


def block_index(docs):
    idx = {}
    multi = len(docs) > 1
    for k, d in enumerate(docs):
        pre = ("D%d:" % (k + 1)) if multi else ""
        for b in d.get("blocks", []):
            idx[pre + b["id"]] = (d, b["text"] + " " + b.get("marked", ""), b)
        for t in d.get("tables", []):
            txt = t["caption"] + " " + " ".join(" ".join(r) for r in t["cells"]) + " " + " ".join(t.get("notes", []))
            rows=[]
            for rowno,(cells,origin) in enumerate(zip(t["cells"],t.get("row_sources",[])),1):
                rowid=f"{t['id']}:r{rowno}"
                metadata={"id":rowid,"page":origin["page"],"source_row":origin["source_row"],"source_block":origin.get("block_id"),"role":"table_row"}
                row=(d," ".join(cells),metadata)
                idx[pre+rowid]=row
                rows.append(row)
            idx[pre + t["id"]] = (d, txt, {"id": t["id"], "page": t["page"], "pages":t.get("pages",[]),"rows":rows,"bbox": t["bbox"], "role": "table"})
        for e in d.get("equations", []):
            if e.get("number"):
                idx[pre + "Eq(%s)" % e["number"]] = (d, " ".join(e["raw_lines"]) + " " + e["linear"], {"id": e["block_id"], "page": e["page"], "bbox": e["bbox"], "role": "equation",
                                                     "raw": " ".join(e["raw_lines"]), "rebuilt": bool(e.get("warnings"))})
        for r in d.get("references", []):
            idx[pre + r["id"]] = (d, r["text"], {"id": r["block_id"], "page": r["page"], "bbox": None, "role": "reference"})
        for p in d.get("logical_paragraphs", []):
            # paragraph split by a break: verify against the joined text
            idx[pre + p["id"]] = (d, p["text"] + " " + p["marked"], {"id": "+".join(p["blocks"]), "page": p["pages"][0], "bbox": p["segments"][0]["bbox"],
                                                                 "role": "paragraph", "segments": p["segments"]})
    return idx


def loc(d, b):
    src=d.get("source_file") or d["stem"]
    if b.get("role")=="table_row":
        return f"{src} p.{b['page']} {b.get('source_block') or ''} source row {b['source_row']} [{b['id']}]"
    if b.get("role")=="table" and len(b.get("pages",[]))>1:
        return f"{src} pp.{b['pages'][0]}–{b['pages'][-1]} {b['id']} (table-level reference)"
    if b.get("segments"):
        return "%s %s" % (d.get("source_file") or d["stem"], " + ".join("p.%s %s bbox[%d,%d,%d,%d]" % (s["page"], s["block_id"], *s["bbox"]) for s in b["segments"]))
    bb = b.get("bbox")
    return "%s p.%s %s%s" % (d.get("source_file") or d["stem"], b.get("page"), b.get("id"),
                            (" bbox[%d,%d,%d,%d]" % tuple(bb)) if bb else "")


def short(s, n=220):
    s = re.sub(r"\s+", " ", s or "").strip()
    return s if len(s) <= n else s[:n - 3] + "..."


def auto_claims(docs):
    """Claims produced from the parse itself (structure facts with locators)."""
    cl = []
    for d in docs:
        src = d.get("source_file") or d["stem"]
        bmap = {b["id"]: b for b in d.get("blocks", [])}
        m = d.get("metadata", {})
        if m.get("title_block") in bmap:
            b = bmap[m["title_block"]]
            cl.append({"kind": "metadata.title", "statement": "Title: " + short(m["title"], 300), "evidence": short(b["text"], 300),
                       "source_id": src, "location": loc(d, b), "basis": "directly_readable"})
        if m.get("authors"):
            ab = next((b for b in d["blocks"] if b["role"] == "authors"), None)
            if ab:
                cl.append({"kind": "metadata.authors", "statement": "%d authors: %s" % (len(m["authors"]), "; ".join(m["authors"])[:400]),
                           "evidence": short(ab["marked"], 300), "source_id": src, "location": loc(d, ab), "basis": "directly_readable"})
        for b in [b for b in d["blocks"] if b["role"] == "affiliation"][:12]:
            cl.append({"kind": "metadata.affiliation", "statement": "Affiliation block", "evidence": short(b["marked"], 300), "source_id": src,
                       "location": loc(d, b), "basis": "directly_readable"})
        if m.get("abstract"):
            b = bmap.get((m.get("abstract_blocks") or [None])[0])
            if b:
                cl.append({"kind": "metadata.abstract", "statement": "Abstract (%d chars) in blocks %s" % (len(m["abstract"]), ", ".join(m["abstract_blocks"])),
                           "evidence": short(b["text"], 200), "source_id": src, "location": loc(d, b), "basis": "directly_readable"})
        for s in d.get("sections", []):
            b = bmap.get(s["block_id"])
            if b:
                cl.append({"kind": "structure.heading", "statement": "Heading level %d%s: %s" % (s["level"], (" (number %s)" % s["number"]) if s.get("number") else "", short(s["title"], 160)),
                           "evidence": short(b["text"], 160), "source_id": src, "location": loc(d, b), "basis": "directly_readable"})
        for t in d.get("tables", []):
            cl.append({"kind": "structure.table", "statement": "%s (%s): %d rows x %d columns, %d header row(s), pages %s, method %s; cells in %s" % (
                t["label"], t["id"], t["n_rows"], t["n_cols"], t["header_rows"], ",".join(map(str, t["pages"])), t["method"], t.get("csv")),
                "evidence": short(t["caption"], 220), "source_id": src, "location": "%s p.%s %s bbox[%d,%d,%d,%d]" % (src, t["page"], t["id"], *t["bbox"]),
                "basis": "directly_readable"})
        for f in d.get("figures", []):
            cl.append({"kind": "structure.figure", "statement": "%s on page %d; graphic: %s" % (f["label"], f["page"], f["graphic"]),
                       "evidence": short(f["caption"], 220), "source_id": src, "location": "%s p.%d %s caption bbox[%d,%d,%d,%d]%s" % (
                           src, f["page"], f["caption_block"], *f["caption_bbox"], (" graphic bbox[%d,%d,%d,%d]" % tuple(f["graphic_bbox"])) if f.get("graphic_bbox") else ""),
                       "basis": "directly_readable"})
        for e in d.get("equations", []):
            cl.append({"kind": "structure.equation", "statement": "Equation %s: %s" % (("(%s)" % e["number"]) if e["number"] else "(unnumbered)", short(e["linear"], 200)),
                       "evidence": short(" / ".join(e["raw_lines"]), 220), "source_id": src, "location": "%s p.%d %s bbox[%d,%d,%d,%d]" % (src, e["page"], e["block_id"], *e["bbox"]),
                       "basis": "directly_readable" if not e["warnings"] else "reasonable_inference"})
        for b in [b for b in d["blocks"] if b["role"] == "footnote"][:15]:
            cl.append({"kind": "structure.footnote", "statement": "Footnote", "evidence": short(b["text"], 200), "source_id": src, "location": loc(d, b),
                       "basis": "directly_readable"})
        bm = {b["id"]: b for b in d.get("blocks", [])}
        for c in d.get("continuations", [])[:12]:
            a, z = bm.get(c["from"]), bm.get(c["to"])
            if a and z:
                cl.append({"kind": "structure.reading_order", "statement": "Paragraph %s continues across a %s break: %s (p.%d) -> %s (p.%d); read as one paragraph in parsed.md" % (
                    a.get("para", ""), c["break"], a["id"], a["page"], z["id"], z["page"]),
                    "evidence": "... %s | %s ..." % (short(a["text"][-70:], 80), short(z["text"][:70], 80)), "source_id": src,
                    "location": loc(d, {"segments": [{"block_id": a["id"], "page": a["page"], "bbox": a["bbox"]}, {"block_id": z["id"], "page": z["page"], "bbox": z["bbox"]}]}),
                    "basis": "directly_readable"})
        if d.get("references"):
            r0 = d["references"][0]
            cl.append({"kind": "structure.references", "statement": "%d reference entries (R1-R%d), pages %s" % (
                len(d["references"]), len(d["references"]), ",".join(sorted({str(r["page"]) for r in d["references"]}))),
                "evidence": short(r0["text"], 200), "source_id": src, "location": "%s p.%s %s" % (src, r0["page"], r0["block_id"]), "basis": "directly_readable"})
    return cl


def _norm_unc(u):
    """Agent-written uncertainty -> the same {type, item, detail} shape as the automatic ones (keeps other keys)."""
    if not isinstance(u, dict):
        return {"type": "agent_note", "item": "", "detail": str(u)}
    u = dict(u)
    u.setdefault("type", "agent_note")
    if not u.get("item"):
        u["item"] = str(u.get("block_id") or u.get("locator") or u.get("location") or u.get("question") or "")
    if not u.get("detail"):
        u["detail"] = str(u.get("note") or u.get("description") or u.get("reason") or u.get("issue") or "")
    return u


def auto_uncertainties(st, docs):
    u = []
    for p in st.get("problems", []):
        u.append({"type": "input_error", "item": p["file"], "detail": p["detail"]})
    if st.get("case_error"):
        u.append({"type": "input_error", "item": "case.json", "detail": st["case_error"]})
    if not docs:
        u.append({"type": "input_error", "item": "material", "detail": "no PDF or image material could be parsed"})
    for d in docs:
        src = d.get("source_file") or d["stem"]
        for e in d.get("errors", []):
            u.append({"type": "parse_error", "item": src, "detail": e})
        for w in d.get("warnings", []):
            u.append({"type": "warning", "item": src, "detail": w})
        for p in d.get("pages", []):
            if p.get("ocr"):
                u.append({"type": "ocr_page", "item": "%s p.%d" % (src, p["page"]), "detail": p["note"] + "; OCR text may contain recognition errors; blocks carry confidence and low-confidence words"})
            elif p.get("note"):
                u.append({"type": "unreadable_page", "item": "%s p.%d" % (src, p["page"]), "detail": p["note"]})
            if p.get("garble", 0) > 0.01 and not p.get("ocr"):
                u.append({"type": "garbled_text", "item": "%s p.%d" % (src, p["page"]), "detail": "%.1f%% unmapped glyphs in the text layer" % (100 * p["garble"])})
            c = p.get("coverage_vs_pdftotext")
            if c is not None and c < 0.97:
                u.append({"type": "needs_human_review", "item": "%s p.%d" % (src, p["page"]),
                          "detail": "only %.0f%% of pdftotext content words found in our blocks (often text inside figures, which is excluded on purpose); words not found: %s" % (
                              100 * c, ", ".join(p.get("coverage_missing_sample", [])[:10]))})
        for t in d.get("tables", []):
            for w in t["warnings"]:
                u.append({"type": "table_structure", "item": "%s %s (%s) p.%s" % (src, t["label"], t["id"], t["page"]), "detail": w})
            if t["method"] != "ruled-grid(pymupdf)" and t["n_rows"]:
                u.append({"type": "table_structure", "item": "%s %s (%s)" % (src, t["label"], t["id"]),
                          "detail": "cell grid rebuilt from text alignment (%s); merged/spanning cells and multi-line cells should be spot-checked" % t["method"]})
        for name, chk in (d.get("layout_checks") or {}).items():
            if not chk.get("passed", True):
                det = {k: v for k, v in chk.items() if k not in ("passed", "rule")}
                u.append({"type": "needs_human_review", "item": "%s self-check %s" % (src, name),
                          "detail": "%s failed: %s" % (chk.get("rule", name), json.dumps(det, ensure_ascii=False)[:300])})
        # one line per distinct warning (listing the equations), not one line per equation
        eqw = {}
        for e in d.get("equations", []):
            for w in e["warnings"]:
                eqw.setdefault(w, []).append("%s p.%d" % (("(%s)" % e["number"]) if e["number"] else "unnumbered", e["page"]))
        for w, items in eqw.items():
            u.append({"type": "equation_fidelity", "item": "%s equations %s" % (src, ", ".join(items[:30]) + (" ..." if len(items) > 30 else "")),
                      "detail": w})
        for f in d.get("figures", []):
            if not f.get("graphic_bbox"):
                u.append({"type": "figure_region", "item": "%s %s p.%d" % (src, f["label"], f["page"]), "detail": f["graphic"]})
        m = d.get("metadata", {})
        for k in ("title", "abstract"):
            if not m.get(k):
                u.append({"type": "not_detected", "item": "%s %s" % (src, k), "detail": "not detected by layout rules; check page 1 manually"})
        if not m.get("authors"):
            u.append({"type": "not_detected", "item": "%s authors" % src, "detail": "author line not detected"})
        if not m.get("keywords"):
            u.append({"type": "not_reported", "item": "%s keywords" % src, "detail": "no keywords line found in the document"})
        if not d.get("references"):
            u.append({"type": "not_detected", "item": "%s references" % src, "detail": "no reference list found (none, or heading not recognised)"})
        if any(f["role"] == "footnote" for f in d.get("blocks", [])) is False:
            u.append({"type": "not_reported", "item": "%s footnotes" % src, "detail": "no page footnotes detected"})
    return u


def verify(ans, idx):
    """Return (verified answers, failures, notes)."""
    fails, notes = [], []
    out = []
    for i, a in enumerate(ans.get("answers", []) or []):
        a = dict(a)
        evs = a.get("evidence") or []
        if isinstance(evs, dict):
            evs = [evs]
        good, ev_text = [], ""
        for ev in evs:
            bid = str(ev.get("block_id") or ev.get("location") or "").strip()
            q = ev.get("quote") or ""
            hit = idx.get(bid)
            if hit and q and hit[2].get("role")=="table":
                row_hits=[r for r in hit[2].get("rows",[]) if norm(q) in norm(r[1]) or nospace(q) in nospace(r[1])]
                if len(row_hits)==1:
                    hit=row_hits[0]
                    ev["block_id"]=bid+":"+hit[2]["id"].rsplit(":",1)[-1]
            if hit and q and norm(q) and (norm(q) in norm(hit[1]) or nospace(q) in nospace(hit[1])):
                raw = hit[2].get("raw")
                if raw is not None and hit[2].get("rebuilt") and not (norm(q) in norm(raw) or nospace(q) in nospace(raw)):
                    # matches only the parser's 2-D rebuild (limits, accents, scripts placed from glyph positions)
                    ev["verified"] = "matches_rebuilt_equation (not verbatim text-layer; check against the PDF page image)"
                    notes.append("A%d: quote matches the rebuilt form of %s, not the raw text layer" % (i + 1, bid))
                else:
                    ev["verified"] = "exact"
                ev["location"] = loc(hit[0], hit[2])
                good.append(ev); ev_text += " " + hit[1]
                continue
            found = None
            if q and len(norm(q)) >= 6:
                for k, (d, txt, b) in idx.items():
                    if norm(q) in norm(txt) or nospace(q) in nospace(txt):
                        found = (k, d, txt, b); break
            if found:
                ev["verified"] = "found_in_other_block"
                fr = found[3].get("raw")
                if fr is not None and found[3].get("rebuilt") and not (norm(q) in norm(fr) or nospace(q) in nospace(fr)):
                    ev["verified"] = "matches_rebuilt_equation (not verbatim text-layer; check against the PDF page image)"
                notes.append("A%d: quote found in %s, not in %s (re-pointed)" % (i + 1, found[0], bid))
                ev["block_id"] = found[0]; ev["location"] = loc(found[1], found[3])
                good.append(ev); ev_text += " " + found[2]
            elif hit and not q:
                ev["verified"] = "locator_only"
                ev["location"] = loc(hit[0], hit[2])
                good.append(ev); ev_text += " " + hit[1]
            else:
                ev["verified"] = "not_found"
                fails.append("A%d: quote not found verbatim (%s): %s" % (i + 1, bid or "no block_id", short(q, 80)))
        a["evidence"] = evs
        basis = a.get("basis", "directly_readable")
        if basis not in ("not_reported", "undeterminable", "conflict") and not a.get("auto"):  # auto items carry parse counts
            nums = re.findall(r"(?<![\w.])[-−]?\d+(?:[.,]\d+)?", str(a.get("answer", "")))
            hay = nospace(ev_text)
            miss = [n for n in nums if nospace(n) not in hay and len(n.strip("-")) > 1]
            if miss and good:
                if basis == "reasonable_inference":
                    notes.append("A%d: numbers %s are derived (not verbatim in evidence)" % (i + 1, ", ".join(miss[:5])))
                else:
                    fails.append("A%d: numbers %s not in the cited evidence (cite the block/table holding them or set basis reasonable_inference)" % (i + 1, ", ".join(miss[:5])))
        if not good and basis not in ("not_reported", "undeterminable"):
            fails.append("A%d: no verified evidence (give block_id + verbatim quote, or basis not_reported/undeterminable)" % (i + 1))
        a["verified"] = bool(good) or basis in ("not_reported", "undeterminable")
        out.append(a)
    return out, fails, notes


def apply_table_fixes(ans, docs, out, fails, notes):
    """Agent-supplied corrected grids: every token must exist on the table's page(s); writes <csv>.corrected.csv."""
    done = []
    for fx in ans.get("table_fixes", []) or []:
        tid = str(fx.get("table", "")); cells = fx.get("cells") or []
        pre, _, tid0 = tid.rpartition(":")
        di = int(pre[1:]) - 1 if pre.startswith("D") else 0
        if not (0 <= di < len(docs)):
            fails.append("table_fix %s: unknown document" % tid); continue
        d = docs[di]
        t = next((x for x in d.get("tables", []) if x["id"] == tid0), None)
        if t is None or not cells:
            fails.append("table_fix %s: unknown table or empty cells" % tid); continue
        page_txt = " ".join(b["text"] for b in d.get("blocks", []) if b["page"] in t["pages"]) + " " + \
            " ".join(" ".join(r) for r in t["cells"]) + " " + " ".join(t.get("notes", []))
        hay = nospace(page_txt)
        ocr_page = any(p.get("ocr") for p in d.get("pages", []) if p["page"] in t["pages"])
        bad = [tok for r in cells for v in r for tok in str(v).split() if nospace(tok) and nospace(tok) not in hay]
        if bad and not ocr_page:
            fails.append("table_fix %s: tokens not found in the page text: %s - copy cell text exactly from 'pa08_find.py table %s' "
                         "or 'pa08_find.py raw %s' (fixes may move/merge/split cells, not retype them)" % (tid, ", ".join(bad[:6]), tid0, t["page"]))
            continue
        p = os.path.join(out, t.get("csv") or ("parsed/tables/%s_%s.csv" % (d["stem"], tid0)))
        p = p[:-4] + ".corrected.csv" if p.endswith(".csv") else p + ".corrected.csv"
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows(cells)
        t["cells_corrected"] = cells
        t["n_rows_corrected"] = len(cells)
        done.append({"locator": "%s %s (%s) p.%s" % (d.get("source_file"), t["label"], tid, ",".join(map(str, t["pages"]))),
                     "issue": fx.get("reason", "grid corrected"), "corrected": "corrected grid %d rows x %d cols" % (len(cells), max(len(r) for r in cells)),
                     "file": os.path.relpath(p, out),
                     "verified": ("OCR page: %d token(s) differ from the automatic OCR text (re-OCR readings, not verifiable against a text layer)" % len(bad))
                     if bad else "every token found on the page"})
        notes.append("table_fix %s applied -> %s" % (tid, os.path.relpath(p, out)))
    return done


def build_and_write(work, out, interp=None, answers_path=None):
    st = json.load(open(os.path.join(work, "pa08_state.json"), encoding="utf-8"))
    case = st["case"]
    docs = load_docs(out, st)
    for d, dm in zip(docs, st["docs_meta"]):
        d["source_file"] = dm["source_file"]
    idx = block_index(docs)
    ans = None
    if answers_path and os.path.exists(answers_path):
        try:
            ans = json.load(open(answers_path, encoding="utf-8"))
        except Exception as e:
            print("FAILED answers.json is not valid JSON: %s" % e)
            return None
    answers, fails, notes = verify(ans or {}, idx)
    fixes = apply_table_fixes(ans or {}, docs, out, fails, notes)
    claims = auto_claims(docs)
    for a in answers:
        for ev in a.get("evidence", []):
            if ev.get("verified") in ("exact", "found_in_other_block", "locator_only") or str(ev.get("verified", "")).startswith("matches_rebuilt"):
                claims.append({"kind": "answer", "statement": short("%s -> %s" % (a.get("question", ""), a.get("answer", "")), 500),
                               "evidence": short(ev.get("quote", ""), 300), "source_id": (ev.get("location") or "").split(" p.")[0],
                               "location": ev.get("location"), "basis": a.get("basis", "directly_readable")})
    for c in (ans or {}).get("claims", []) or []:
        claims.append(c)
    unc = auto_uncertainties(st, docs) + [_norm_unc(u) for u in (ans or {}).get("uncertainties", []) or []]
    for a in answers:
        if a.get("basis") in ("not_reported", "undeterminable", "conflict"):
            unc.append({"type": a["basis"], "item": short(a.get("question", ""), 120), "detail": short(a.get("answer", ""), 300)})
    # status
    allowed = st.get("statuses") or ["answered", "partial", "insufficient_evidence", "input_error"]
    parsed_ok = bool(docs) and all(d.get("blocks") for d in docs)
    if any(p["type"] in ("missing_file", "sha256_mismatch", "unreadable_pdf") for p in st.get("problems", [])) or (not docs and st.get("case_error")):
        status = "input_error"
    elif not docs or not any(len(b["text"]) for d in docs for b in d.get("blocks", [])):
        status = "insufficient_evidence"
    elif ans is None:
        status = "partial"
    elif fails or not parsed_ok or (st.get("questions") and len([a for a in answers if a.get("verified") and not a.get("auto")]) < len(st["questions"])):
        status = "partial"
    else:
        status = "answered"
    internal_status = status
    status_reason = {
        "input_error": "a required input file is missing, unreadable or does not match its declared sha256 (see uncertainties)",
        "insufficient_evidence": "no readable text could be extracted (no text layer and OCR unavailable or empty)",
        "partial": "draft from the automatic parse; " + ("question answers not yet merged" if ans is None else "%d verification failure(s) or unanswered item(s)" % len(fails)),
        "answered": "document parsed and every requested item answered with verified locators; limits listed in uncertainties",
    }[internal_status]
    aliases = {
        "answered": ("answered", "success", "successful", "complete", "completed", "ok", "成功", "完成"),
        "partial": ("partial", "partially_completed", "incomplete", "部分完成"),
        "insufficient_evidence": ("insufficient_evidence", "unknown", "undetermined", "undeterminable", "无法判断"),
        "input_error": ("input_error", "error", "failed", "failure", "refused", "拒答", "失败"),
    }
    status = next((value for value in allowed if str(value).lower() in aliases[internal_status]), internal_status)
    if status not in allowed:
        status_reason += "; the contract supplies no recognized enum for this state, so the internal state is retained"
    docs_summary = []
    for d in docs:
        m = d.get("metadata", {})
        docs_summary.append({
            "source_file": d.get("source_file"), "pages_parsed": len(d.get("pages", [])), "pages_total": d.get("pages_total"),
            "backend": d.get("backend"), "encrypted": d.get("encrypted"), "body_font_size": d.get("body_font_size"),
            "metadata": {k: m.get(k) for k in ("title", "authors", "affiliations", "abstract", "keywords", "doi", "title_block", "abstract_blocks")},
            "sections": [{k: s.get(k) for k in ("id", "number", "title", "level", "parent", "page", "block_id")} for s in d.get("sections", [])],
            "tables": [{k: t.get(k) for k in ("id", "label", "caption", "pages", "bbox", "n_rows", "n_cols", "header_rows", "method", "token_coverage",
                                                 "cross_page", "notes", "warnings", "csv", "row_source_csv", "block_id", "cells", "cells_marked", "cells_corrected") if k not in ("cells", "cells_marked", "cells_corrected") or t["n_rows"] <= 40}
                       for t in d.get("tables", [])],
            "figures": [{k: f.get(k) for k in ("label", "caption", "page", "caption_block", "caption_bbox", "graphic_bbox", "graphic")} for f in d.get("figures", [])],
            "equations": [{k: e.get(k) for k in ("number", "page", "block_id", "bbox", "linear", "raw_lines", "warnings")} for e in d.get("equations", [])],
            "footnotes": [{"block_id": b["id"], "page": b["page"], "text": short(b["text"], 300)} for b in d.get("blocks", []) if b["role"] == "footnote"][:40],
            "references": [{"id": r["id"], "page": r["page"], "block_id": r["block_id"], "text": short(r["text"], 320), "doi": r.get("doi"), "year": r.get("year")}
                           for r in d.get("references", [])][:150],
            "headers_footers_removed": {"count": len(d.get("headers_footers_removed", [])),
                                        "distinct": sorted({h["text"][:80] for h in d.get("headers_footers_removed", [])})[:12]},
            "page_layout": [{k: p.get(k) for k in ("page", "columns", "column_ranges", "text_chars", "ocr", "ocr_conf", "garble", "coverage_vs_pdftotext", "note")}
                            for p in d.get("pages", [])],
            "quality": {"coverage_vs_pdftotext_mean": d.get("coverage_mean"), "parse_seconds": d.get("elapsed_s"),
                        "block_roles": _count([b["role"] for b in d.get("blocks", [])]),
                        "self_checks": d.get("layout_checks", {})},
            "reading_order": {
                "paragraphs_joined_across_breaks": [{"paragraph": p["id"], "blocks": p["blocks"], "pages": p["pages"]} for p in d.get("logical_paragraphs", [])][:60],
                "line_end_hyphens_decided_by_document_vocabulary": len(d.get("dehyphenation_by_vocabulary", [])),
                "urls_repaired_from_pdf_link_targets": d.get("url_repairs", 0),
                "caption_identifier_lines": d.get("caption_identifiers", 0),
                "rule": "paragraph cut by a column/page break or inserted figure/table: linked (blocks.csv paragraph/continues), rendered once in parsed.md"},
            "deliverables": d.get("files", {}),
            "_leaks": sum(1 for b in d.get("blocks", []) if b["role"] in ("paragraph", "heading") and
                          b["text"].strip()[:60] in {h["text"][:60] for h in d.get("headers_footers_removed", [])}),
        })
    result = {
        "task": short(case.get("task_instruction") or "", 600),
        "summary": (ans or {}).get("summary") or _auto_summary(docs),
        "answers": answers,
        "documents": docs_summary,
        "method": "literature-document-parsing skill: PyMuPDF/pdfplumber/poppler text layer (OCR with tesseract for pages without a usable layer) -> "
                  "header/footer removal by cross-page repetition -> gutter detection and XY-cut reading order -> paragraph/heading/caption/"
                  "equation/footnote/reference roles -> caption-anchored table grids (ruled grid or text alignment, best by token coverage) -> "
                  "independent coverage check against pdftotext; every block keeps page + bbox",
        "corrections": (ans or {}).get("corrections", []) + fixes,
        "deliverables": ["result.json", "report.md", "evidence_map.csv"] + [v for d in docs_summary for v in
                                                                            ([d["deliverables"].get("markdown"), d["deliverables"].get("structure"), d["deliverables"].get("blocks_csv")] + (d["deliverables"].get("tables_csv") or [])) if v],
    }
    res = {}
    oc = case.get("output_contract") if isinstance(case.get("output_contract"), dict) else {}
    keys = list(oc.keys()) or ["case_id", "status", "result", "claims", "uncertainties"]
    for k in keys:
        res[k] = None
    res.update({"case_id": case.get("case_id"), "status": status, "internal_status": internal_status, "status_reason": status_reason, "result": result,
                "claims": claims, "uncertainties": unc})
    for k in keys:
        if res.get(k) is None:
            if k in result:
                res[k] = result[k]
            elif re.search(r"evidence|claim|source|locator", k, re.I):
                res[k] = claims
            elif re.search(r"uncertaint|limitation|gap|warning", k, re.I):
                res[k] = unc
            elif re.search(r"parse|document|structure|deliverable|output|artifact", k, re.I):
                res[k] = result
            elif re.search(r"quality|validation|check", k, re.I):
                res[k] = {"documents": [d["quality"] for d in docs_summary], "verification_failures": fails}
            else:
                res[k] = {"status": "needs_contract_mapping", "description": oc.get(k), "available_result": "result"}
    res["run_info"] = {"finalized": ans is not None, "verification_failures": fails, "verification_notes": notes,
                       "elapsed_since_prepare_s": round(time.time() - st.get("t_start", time.time()), 1) if st.get("t_start") else None,
                       "parse_seconds": st.get("parse_seconds"), "skill": "literature-document-parsing 1.2.0"}
    tmp = os.path.join(out, "result.json.tmp")
    json.dump(res, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    os.replace(tmp, os.path.join(out, "result.json"))
    write_evidence_csv(out, claims)
    write_report(out, res, docs)
    if interp is None and not os.path.exists(os.path.join(work, "answers.template.json")):
        import pa08_assist as AS
        tpl = {"_rules": ["one entry per question/item of the task instruction (copy its wording into 'question')",
                          "[parse] entries are pre-filled from the automatic parse (auto=true) with verified quotes: keep, correct or drop them",
                          "table_fixes: [{'table': 'T1', 'cells': [[...], ...], 'reason': '...'}] replaces a mis-gridded table; every token must exist on the page",
                          "evidence: block_id from parsed/<doc>.blocks.csv or pa08_find.py output (pN-bMM, T1, Eq(3), R12) + a VERBATIM quote <= 30 words",
                          "basis: directly_readable | reasonable_inference | not_reported | undeterminable | conflict",
                          "not_reported/undeterminable answers need no quote but must say what was checked",
                          "corrections: fixes you made to the automatic parse (wrong heading level, merged table cell, misordered block), with locator"],
               "summary": "", "answers": ([{"question": q, "answer": "", "basis": "directly_readable", "evidence": [{"block_id": "", "quote": ""}]} for q in st.get("questions", [])] or
               [{"question": "", "answer": "", "basis": "directly_readable", "evidence": [{"block_id": "", "quote": ""}]}]) + AS.prefill_items(docs),
               "table_fixes": [], "corrections": [], "uncertainties": []}
        json.dump(tpl, open(os.path.join(work, "answers.template.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return res, fails, notes


def _count(xs):
    c = {}
    for x in xs:
        c[x] = c.get(x, 0) + 1
    return c


def _auto_summary(docs):
    parts = []
    for d in docs:
        m = d.get("metadata", {})
        cols = sorted({p["columns"] for p in d.get("pages", [])})
        parts.append("Parsed %s (%d pages, %s-column layout%s): title %s; %d sections, %d tables, %d figures, %d equations, %d references; "
                     "%d header/footer lines removed; text coverage vs pdftotext %s." % (
                         d.get("source_file") or d["stem"], len(d.get("pages", [])), "/".join(map(str, cols)),
                         ", OCR on %d page(s)" % sum(1 for p in d.get("pages", []) if p.get("ocr")) if any(p.get("ocr") for p in d.get("pages", [])) else "",
                         "detected" if m.get("title") else "NOT detected", len(d.get("sections", [])), len(d.get("tables", [])), len(d.get("figures", [])),
                         len(d.get("equations", [])), len(d.get("references", [])), len(d.get("headers_footers_removed", [])), d.get("coverage_mean")))
    return " ".join(parts) or "No document could be parsed."


def write_evidence_csv(out, claims):
    with open(os.path.join(out, "evidence_map.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["n", "kind", "statement", "evidence", "source_id", "location", "basis"])
        for i, c in enumerate(claims, 1):
            w.writerow([i, c.get("kind"), c.get("statement"), c.get("evidence"), c.get("source_id"), c.get("location"), c.get("basis")])


def write_report(out, res, docs):
    r = res["result"]
    L = ["# Literature document parsing report", "", "Case `%s` - status **%s** (%s)" % (res.get("case_id"), res["status"], res["status_reason"]), "",
         "## Summary", "", r["summary"], ""]
    if r["answers"]:
        L += ["## Answers", "", "| # | question | answer | basis | evidence (locator: quote) |", "|---|---|---|---|---|"]
        for i, a in enumerate(r["answers"], 1):
            ev = "; ".join("%s: \"%s\" (%s)" % (e.get("location") or e.get("block_id"), short(e.get("quote", ""), 90), e.get("verified")) for e in a.get("evidence", []))
            L.append("| %d | %s | %s | %s | %s |" % (i, short(a.get("question", ""), 120).replace("|", "/"), short(str(a.get("answer", "")), 300).replace("|", "/"),
                                                    a.get("basis"), ev.replace("|", "/")))
        L.append("")
    for d, ds in zip(docs, r["documents"]):
        m = ds["metadata"]
        L += ["## Document: %s" % ds["source_file"], "",
              "- Pages parsed: %s of %s; backend %s; body font %s pt" % (ds["pages_parsed"], ds["pages_total"], ds["backend"], ds["body_font_size"]),
              "- Title: %s (%s)" % (m.get("title"), m.get("title_block")), "- Authors: %s" % "; ".join(m.get("authors") or []) or "not detected",
              "- Affiliations: %d; DOI: %s; keywords: %s" % (len(m.get("affiliations") or []), m.get("doi"), m.get("keywords") or "none")] + \
             ["  - %s" % a for a in (m.get("affiliations") or [])[:12]] + [

              "- Deliverables: %s" % ", ".join("`%s`" % v for v in ([ds["deliverables"].get("markdown"), ds["deliverables"].get("structure"), ds["deliverables"].get("blocks_csv")]) if v), "",
              "### Section hierarchy", ""]
        for s in ds["sections"]:
            L.append("%s- %s (p.%s, %s)" % ("  " * (s["level"] - 1), s["title"], s["page"], s["block_id"]))
        L += ["", "### Tables", "", "| id | label | pages | rows x cols | method | warnings |", "|---|---|---|---|---|---|"]
        for t in ds["tables"]:
            L.append("| %s | %s | %s | %dx%d | %s | %s |" % (t["id"], t["label"], ",".join(map(str, t["pages"])), t["n_rows"], t["n_cols"], t["method"], "; ".join(t["warnings"]).replace("|", "/")))
        # the cell grids themselves (corrected grid when the agent fixed one), so a reader can check cell attribution
        for t in ds["tables"]:
            cells = t.get("cells_corrected") or t.get("cells") or []
            if not cells:
                continue
            ncol = min(10, max(len(r) for r in cells))
            hdr = max(1, min(int(t.get("header_rows") or 1), len(cells)))
            esc = lambda v: (str(v) if v is not None else "").replace("|", "/").replace("\n", " ").strip()
            L += ["", "#### %s %s (p.%s)%s: %s" % (t["id"], t["label"], ",".join(map(str, t["pages"])),
                                                 " - corrected grid" if t.get("cells_corrected") else "", short(t.get("caption") or "", 120)), ""]
            rows = [[esc(c) for c in (r + [""] * ncol)[:ncol]] for r in cells]
            head = [" / ".join(x for x in col if x) or " " for col in zip(*rows[:hdr])] if hdr > 1 else rows[0]
            L.append("| " + " | ".join(head) + " |")
            L.append("|" + "---|" * ncol)
            for r in rows[hdr:hdr + 15]:
                L.append("| " + " | ".join(r) + " |")
            if len(rows) - hdr > 15 or max(len(r) for r in cells) > ncol:
                L.append("")
                L.append("(first %d rows / %d columns shown; full grid in the table CSV)" % (min(15, len(rows) - hdr), ncol))
        L += ["", "### Figures", ""] + ["- %s (p.%d, %s): %s" % (f["label"], f["page"], f["caption_block"], short(f["caption"], 160)) for f in ds["figures"]]
        L += ["", "### Equations", ""] + ["- (%s) p.%d %s: `%s`%s" % (e["number"] or "-", e["page"], e["block_id"], short(e["linear"], 160),
                                                                     (" - " + "; ".join(e["warnings"])) if e["warnings"] else "") for e in ds["equations"]]
        L += ["", "### Layout and quality", "", "| page | columns | chars | OCR | coverage vs pdftotext |", "|---|---|---|---|---|"]
        for p in ds["page_layout"]:
            L.append("| %s | %s | %s | %s | %s |" % (p["page"], p["columns"], p["text_chars"], ("yes, conf %s" % p["ocr_conf"]) if p.get("ocr") else "no", p.get("coverage_vs_pdftotext")))
        L += ["", "References: %d entries. Header/footer lines removed: %d." % (len(ds["references"]), ds["headers_footers_removed"]["count"]), ""]
    L += ["## Uncertainties and limits", ""] + ["- [%s] %s: %s" % (u.get("type"), u.get("item", ""), short(u.get("detail", ""), 300)) for u in res["uncertainties"][:80]]
    L += ["", "## Verification", "", "- failures: %s" % (res["run_info"]["verification_failures"] or "none"),
          "- notes: %s" % (res["run_info"]["verification_notes"] or "none")]
    open(os.path.join(out, "report.md"), "w", encoding="utf-8").write("\n".join(L) + "\n")


def qa_summary(res, st, out):
    """Checks the agent would otherwise do by hand (contract keys, files, layout, leaks) - printed once."""
    L = []
    oc = st["case"].get("output_contract") if isinstance(st["case"].get("output_contract"), dict) else {}
    miss = [k for k in oc if k not in res]
    L.append("QA contract: case_id %s, keys %s, missing %s" % ("ok" if res.get("case_id") == st["case"].get("case_id") else "MISMATCH",
                                                          len(oc), miss or "none"))
    for d in res["result"]["documents"]:
        pl = d["page_layout"]
        cov = [p["coverage_vs_pdftotext"] for p in pl if p.get("coverage_vs_pdftotext") is not None]
        L.append("QA %s: %d pages; columns %s; OCR pages %s; content-word coverage vs pdftotext min %s; header/footer lines removed %d; "
                 "body blocks containing running-header text %d" % (
                     d["source_file"], len(pl), "/".join(str(p["columns"]) for p in pl), [p["page"] for p in pl if p.get("ocr")] or "none",
                     min(cov) if cov else "n/a", d["headers_footers_removed"]["count"], d.get("_leaks", 0)))
        sc = d.get("quality", {}).get("self_checks") or {}
        if sc:
            L.append("QA self-checks: " + "; ".join("%s %s" % (k, "pass" if v.get("passed") else "FLAG") for k, v in sc.items()))
        L.append("QA tables: " + "; ".join("%s %dx%d%s%s" % (t["label"], t["n_rows"], t["n_cols"], " corrected" if t.get("cells_corrected") else "",
                                                            " (warn)" if t["warnings"] else "") for t in d["tables"]) if d["tables"] else "QA tables: none")
    files = []
    for root, _, fs in os.walk(out):
        files += [os.path.relpath(os.path.join(root, f), out) for f in fs]
    L.append("QA deliverables (%d files): %s" % (len(files), ", ".join(sorted(files))[:400]))
    L.append("Finalize already verified quotes, numbers, contract keys and files: do not re-check them by hand.")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--answers", default=None)
    ap.add_argument("--watchdog", type=float, default=None, help=argparse.SUPPRESS)
    a = ap.parse_args()
    flag = os.path.join(a.work, "pa08_finalized.flag")
    if a.watchdog is not None:
        # watchdog: merge what exists before the 900 s limit if the agent never finalizes
        while time.time() < a.watchdog:
            if os.path.exists(flag):
                return
            time.sleep(5)
        if os.path.exists(flag):
            return
        ans = os.path.join(a.work, "answers.json")
        try:
            json.load(open(ans, encoding="utf-8"))
        except Exception:
            ans = os.path.join(a.work, "answers.watchdog.json")
            try:
                t = json.load(open(os.path.join(a.work, "answers.template.json"), encoding="utf-8"))
                t["answers"] = [x for x in t.get("answers", []) if x.get("auto")]
                json.dump(t, open(ans, "w", encoding="utf-8"), ensure_ascii=False)
            except Exception:
                return
        build_and_write(a.work, a.out, interp=True, answers_path=ans)
        open(flag, "w").write("watchdog %d\n" % time.time())
        return
    ans = a.answers or os.path.join(a.work, "answers.json")
    t0f = os.path.join(a.work, "pa08_t0.txt")
    r = build_and_write(a.work, a.out, interp=True, answers_path=ans if os.path.exists(ans) else None)
    if r is None:
        return
    res, fails, notes = r
    open(flag, "w").write("agent %d\n" % time.time())
    el = (time.time() - float(open(t0f).read())) if os.path.exists(t0f) else None
    for n in notes:
        print("NOTE " + n)
    if fails:
        for f in fails:
            print("FAILED " + f)
        print("status=%s. Fix answers.json (copy quotes exactly from pa08_find.py output) and rerun; elapsed %s s" % (res["status"], int(el) if el else "?"))
    else:
        st = json.load(open(os.path.join(a.work, "pa08_state.json"), encoding="utf-8"))
        nq = len(st.get("questions") or [])
        na = len([x for x in res["result"]["answers"] if x.get("verified") and not x.get("auto")])
        if res.get("internal_status", res["status"]) == "partial" and nq and na < nq:
            print("UNANSWERED: %d of %d detected questions have no verified answer entry (add them to answers.json, or answer "
                  "not_reported with what you checked)" % (nq - na, nq))
        print(qa_summary(res, st, a.out))
        print("DONE status=%s answers=%d claims=%d uncertainties=%d elapsed %s s" % (res["status"], len(res["result"]["answers"]), len(res["claims"]),
                                                                                 len(res["uncertainties"]), int(el) if el else "?"))


if __name__ == "__main__":
    main()
