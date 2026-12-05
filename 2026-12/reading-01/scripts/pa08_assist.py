#!/usr/bin/env python3
"""Helpers for the case driver: evidence candidates per question and pre-filled structure answers.

question_candidates(questions, docs) -> (short lines for the digest, full Markdown for /app/work/question_evidence.md)
prefill_items(docs) -> answer entries (auto=True) covering the parse deliverable, each with verbatim evidence.
"""
import re

STOP = set("what which where when does have with from that this their there these those into about after before between "
           "table figure section equation value values number numbers mean result results paper study give list what's "
           "the and for are was were how many much is of in on to a an".split())


def _short(s, n):
    s = re.sub(r"\s+", " ", s or "").strip()
    return s if len(s) <= n else s[:n - 3] + "..."


def _words(t, n=12):
    w = (t or "").split()
    return " ".join(w[:n])


def _pre(docs, k):
    return ("D%d:" % (k + 1)) if len(docs) > 1 else ""


def _table_compact(t, rows=10, cell=36):
    cells = t.get("cells_marked") or t["cells"]
    out = []
    for r in cells[:rows]:
        out.append(" | ".join(_short(v, cell) for v in r))
    if len(cells) > rows:
        out.append("... (%d more rows: pa08_find.py table %s)" % (len(cells) - rows, t["id"]))
    return out


def question_candidates(questions, docs):
    short, full = [], ["# Evidence candidates per question (automatic; verify before citing)", ""]
    for qi, q in enumerate(questions, 1):
        hits_s, hits_f = [], []
        for k, d in enumerate(docs):
            pre = _pre(docs, k)
            for m in re.finditer(r"(?:表|Table|TABLE|Tab\.?)\s*([A-Z]?\d+)", q):
                for t in d.get("tables", []):
                    if re.search(r"\b%s$" % re.escape(m.group(1)), t["label"]):
                        hits_s.append("%s%s %s p%s %dx%d" % (pre, t["id"], t["label"], t["page"], t["n_rows"], t["n_cols"]))
                        hits_f += ["%s%s %s (p%s, %s)" % (pre, t["id"], t["label"], t["page"], t["method"])] + _table_compact(t) + [""]
            for m in re.finditer(r"(?:公式|式|方程|Eq\.?|Equation|equation)\s*[（(]?\s*(\d+[a-z]?)", q):
                for e in d.get("equations", []):
                    if e.get("number") == m.group(1):
                        hits_s.append("%sEq(%s) %s p%d: %s" % (pre, e["number"], e["block_id"], e["page"], _short(e["linear"], 120)))
                        hits_f += ["%sEq(%s) block %s p%d: %s" % (pre, e["number"], e["block_id"], e["page"], e["linear"]),
                                   "raw lines: " + " / ".join(e["raw_lines"]), ""]
            for m in re.finditer(r"(?:第\s*)?(\d+(?:\.\d+)+)\s*节|(?:第\s*)(\d+)\s*节|[Ss]ection\s*(\d+(?:\.\d+)*)|§\s*(\d+(?:\.\d+)*)", q):
                num = next(g for g in m.groups() if g)
                sec = next((s for s in d.get("sections", []) if s.get("number") == num), None)
                if sec:
                    kids = {sec["id"]} | {s["id"] for s in d.get("sections", []) if s.get("parent") == sec["id"]}
                    bl = [b for b in d.get("blocks", []) if b.get("section") in kids and b["role"] in ("paragraph", "caption", "equation", "table")]
                    hits_s.append("%s%s '%s' p%d: blocks %s" % (pre, sec["id"], _short(sec["title"], 50), sec["page"], ", ".join(b["id"] for b in bl[:6])))
                    hits_f += ["%sSection %s '%s' (p%d)" % (pre, num, sec["title"], sec["page"])] + ["[%s] %s" % (b["id"], _short(b["text"], 700)) for b in bl[:4]] + [""]
            for m in re.finditer(r"(?:图|Fig\.?|Figure)\s*([A-Z]?\d+)", q):
                for f in d.get("figures", []):
                    if re.search(r"\b%s$" % re.escape(m.group(1)), f["label"]):
                        hits_s.append("%s%s %s p%d" % (pre, f["label"], f["caption_block"], f["page"]))
                        hits_f += ["%s%s [%s] p%d: %s" % (pre, f["label"], f["caption_block"], f["page"], f["caption"]), ""]
            # free-text terms (Latin words / numbers) -> best paragraphs
            terms = [w for w in re.findall(r"[A-Za-z][A-Za-z\-]{2,}|\d+(?:\.\d+)?", q) if w.lower() not in STOP]
            cjk = re.findall(r"[一-鿿]{2,}", q)
            if terms and not hits_s:
                scored = []
                for b in d.get("blocks", []):
                    if b["role"] in ("header", "footer", "reference"):
                        continue
                    tl = b["text"].lower()
                    sc = sum(1 for w in set(terms) if w.lower() in tl)
                    if sc:
                        scored.append((sc, -len(b["text"]), b))
                scored.sort(key=lambda x: (-x[0], x[1]))
                for sc, _, b in scored[:3]:
                    if sc >= max(1, min(2, len(set(terms)))):
                        pos = min((b["text"].lower().find(w.lower()) for w in terms if w.lower() in b["text"].lower()), default=0)
                        snip = b["text"][max(0, pos - 80): pos + 220]
                        hits_s.append("%s[%s] p%d %s: ...%s..." % (pre, b["id"], b["page"], b["role"], _short(snip, 150)))
                        hits_f.append("%s[%s] p%d %s (terms matched %d): %s" % (pre, b["id"], b["page"], b["role"], sc, _short(b["text"], 900)))
            elif cjk and not hits_s:
                hits_s.append("(Chinese-only question: translate its key terms to the paper's language and use pa08_find.py grep)")
        short.append("  Q%d candidates: %s" % (qi, " || ".join(dict.fromkeys(hits_s)) if hits_s else "none found automatically - use pa08_find.py grep"))
        full += ["## Q%d %s" % (qi, q), ""] + (list(dict.fromkeys(hits_f)) or ["(none)"]) + [""]
    return short, "\n".join(full)


def prefill_items(docs):
    """Structure answers built from the parse, with verbatim evidence (the agent reviews and edits them)."""
    items = []
    for k, d in enumerate(docs):
        pre = _pre(docs, k)
        src = d.get("source_file") or d.get("stem")
        bmap = {b["id"]: b for b in d.get("blocks", [])}
        m = d.get("metadata", {})
        ev = []
        if m.get("title_block") in bmap:
            ev.append({"block_id": pre + m["title_block"], "quote": _words(bmap[m["title_block"]]["text"], 14)})
        ab = next((b for b in d.get("blocks", []) if b["role"] == "authors"), None)
        if ab:
            ev.append({"block_id": pre + ab["id"], "quote": _words(ab["text"], 10)})
        af = [b for b in d.get("blocks", []) if b["role"] == "affiliation"]
        if af:
            ev.append({"block_id": pre + af[0]["id"], "quote": _words(af[0]["text"], 10)})
        items.append({"question": "[parse] %s: title, authors, affiliations, DOI" % src, "auto": True,
                      "answer": "Title: %s | Authors (%d, ^{n} = affiliation number, * = corresponding/marked): %s | Affiliations (%d): %s | DOI: %s" % (
                          m.get("title") or "not detected", len(m.get("authors") or []), "; ".join(m.get("authors") or []) or "not detected",
                          len(m.get("affiliations") or []), " ; ".join(_short(a, 160) for a in (m.get("affiliations") or [])[:12]) or "not detected",
                          m.get("doi") or "not found"),
                      "basis": "directly_readable" if ev else "undeterminable", "evidence": ev})
        if m.get("abstract_blocks"):
            b0 = bmap.get(m["abstract_blocks"][0])
            items.append({"question": "[parse] %s: abstract" % src, "auto": True,
                          "answer": "Abstract in blocks %s (%d characters): %s" % (", ".join(m["abstract_blocks"]), len(m.get("abstract") or ""), _short(m.get("abstract"), 300)),
                          "basis": "directly_readable", "evidence": [{"block_id": pre + b0["id"], "quote": _words(b0["text"], 12)}] if b0 else []})
        secs = d.get("sections", [])
        if secs:
            items.append({"question": "[parse] %s: section hierarchy (level, number, title, page)" % src, "auto": True,
                          "answer": " ; ".join("L%d %s (p%d)" % (s["level"], _short(s["title"], 70), s["page"]) for s in secs),
                          "basis": "directly_readable",
                          "evidence": [{"block_id": pre + s["block_id"], "quote": _words(bmap[s["block_id"]]["text"], 10)} for s in secs[:40] if s["block_id"] in bmap]})
        for t in d.get("tables", []):
            hdr = " / ".join(" | ".join(r) for r in (t.get("cells") or [])[: t.get("header_rows") or 0]) or "none (no header row; every row is data)"
            items.append({"question": "[parse] %s: %s structure" % (src, t["label"]), "auto": True,
                          "answer": "%s: %d rows x %d columns, %d header row(s)%s; header: %s; cells in %s; method %s%s" % (
                              t["label"], t["n_rows"], t["n_cols"], t["header_rows"], ", continued across pages %s" % t["pages"] if t.get("cross_page") else "",
                              _short(hdr, 200), t.get("csv"), t["method"], ("; warnings: " + "; ".join(t["warnings"])) if t["warnings"] else ""),
                          "basis": "directly_readable" if t["n_rows"] else "undeterminable",
                          "evidence": [{"block_id": pre + t["id"], "quote": _words(t["caption"], 10)}]})
        figs = d.get("figures", [])
        if figs:
            items.append({"question": "[parse] %s: figures and captions" % src, "auto": True,
                          "answer": " ; ".join("%s p%d [%s]: %s" % (f["label"], f["page"], "graphic located" if f.get("graphic_bbox") else "no graphic region",
                                                                   _short(bmap[f["caption_block"]]["text"] if f.get("caption_block") in bmap else "", 110)) for f in figs[:40]),
                          "basis": "directly_readable",
                          "evidence": [{"block_id": pre + f["caption_block"], "quote": _words(bmap[f["caption_block"]]["text"], 8)} for f in figs[:30] if f["caption_block"] in bmap]})
        eqs = d.get("equations", [])
        if eqs:
            items.append({"question": "[parse] %s: equations and numbering" % src, "auto": True,
                          "answer": " ; ".join("(%s) p%d: %s%s" % (e["number"] or "-", e["page"], _short(e["linear"], 120), " [check symbols]" if e["warnings"] else "") for e in eqs[:30]),
                          "basis": "directly_readable",
                          "evidence": [{"block_id": pre + e["block_id"], "quote": _words(bmap[e["block_id"]]["text"], 6)} for e in eqs[:30] if e["block_id"] in bmap]})
        refs = d.get("references", [])
        items.append({"question": "[parse] %s: reference list" % src, "auto": True,
                      "answer": ("%d entries (R1-R%d), pages %s" % (len(refs), len(refs), ",".join(sorted({str(r["page"]) for r in refs})))) if refs else "no reference list found",
                      "basis": "directly_readable" if refs else "not_reported",
                      "evidence": ([{"block_id": pre + refs[0]["id"], "quote": _words(refs[0]["text"], 10)},
                                    {"block_id": pre + refs[-1]["id"], "quote": _words(refs[-1]["text"], 10)}] if refs else [])})
        fn = [b for b in d.get("blocks", []) if b["role"] == "footnote"]
        hf = d.get("headers_footers_removed", [])
        items.append({"question": "[parse] %s: page headers/footers and footnotes" % src, "auto": True,
                      "answer": "%d running header/footer lines removed (%s); %d footnote block(s)%s" % (
                          len(hf), _short("; ".join(sorted({h["text"][:50] for h in hf})[:4]), 200), len(fn),
                          (": " + ", ".join(b["id"] for b in fn[:10])) if fn else " (none detected)"),
                      "basis": "directly_readable",
                      "evidence": [{"block_id": pre + b["id"], "quote": _words(b["text"], 8)} for b in
                                   (fn[:6] + [b for b in d.get("blocks", []) if b["role"] in ("header", "footer")][:1])]})
    return items


def deliverable_files(out, structure, stem):
    """Paths (relative to out) of one document's parse deliverables, rebuilt from its structure.json path."""
    import os
    if not structure.endswith(".structure.json"):
        return {}
    base = structure[: -len(".structure.json")]
    f = {k: v for k, v in (("markdown", base + ".parsed.md"), ("structure", structure), ("blocks_csv", base + ".blocks.csv"))
         if os.path.exists(os.path.join(out, v))}
    td = os.path.join(out, "parsed", "tables")
    f["tables_csv"] = ["parsed/tables/" + x for x in sorted(os.listdir(td)) if x.startswith((stem or "\0") + "_T")] if os.path.isdir(td) else []
    return f
