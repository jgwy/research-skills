#!/usr/bin/env python3
"""Inventory every file under /input and normalise all bibliographic records found in it.

Writes /app/work/records.json (one row per record occurrence, ids R001..), /app/work/sources.json (per file: kind,
detected format, query metadata, record count, problems) and /app/work/docs/<DOC>.txt (page-marked full text of
PDFs / XML / HTML / text documents). Prints a compact summary (< 4 KB). Safe to re-run.
Usage: python3 ingest.py [--ocr-budget SECONDS] [--max-pages N]   (re-run to continue an unfinished OCR; pages are cached)
"""
import argparse
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import srclib as S  # noqa: E402

T0 = 0.0
TEXT_EXT = {".txt", ".md", ".markdown", ".text"}
XML_EXT = {".xml", ".nxml", ".html", ".htm", ".jats"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ocr-budget", type=float, default=42.0, help="seconds for OCR in this call")
    ap.add_argument("--max-pages", type=int, default=60)
    a = ap.parse_args()
    global T0
    T0 = time.time()
    os.makedirs(os.path.join(S.WORK, "docs"), exist_ok=True)
    case = S.case_json()
    sources, records, docs = [], [], []
    for path, size in S.list_input():
        r = S.rel(path)
        ext = os.path.splitext(path)[1].lower()
        ent = {"file": r, "bytes": size, "kind": "other", "format": "", "n_records": 0, "problems": []}
        if os.path.basename(path) in ("case.json", "task.md"):
            ent["kind"] = "case" if path.endswith("case.json") else "task"
            sources.append(ent)
            continue
        try:
            if ext == ".json" or ext == ".jsonl" or ext == ".ndjson":
                raw = S.read_text(path)
                objs = []
                try:
                    objs = [json.loads(raw)]
                except Exception:
                    for ln in raw.splitlines():
                        ln = ln.strip()
                        if ln:
                            try:
                                objs.append(json.loads(ln))
                            except Exception:
                                ent["problems"].append("unparseable JSON line")
                if not objs:
                    ent["problems"].append("JSON could not be parsed")
                ent["kind"] = "json"
                fmts, qinfo = [], {}
                for o in objs:
                    fmt, qi, recs = S.records_from_json(path, o)
                    fmts.append(fmt)
                    qinfo = qinfo or qi
                    records.extend(recs)
                    ent["n_records"] += len(recs)
                    if isinstance(o, dict):
                        ent.setdefault("top_keys", sorted(o.keys())[:20])
                        st = o.get("status") or o.get("http_status") or o.get("error")
                        if st and str(st).lower() not in ("ok", "200", "success"):
                            ent["problems"].append(f"response status/error: {str(st)[:120]}")
                ent["format"] = ",".join(sorted(set(fmts)))
                if qinfo:
                    ent["query_info"] = qinfo
            elif ext == ".ris" or ext == ".nbib":
                recs = S.parse_ris(S.read_text(path), path)
                ent.update(kind="export", format="ris", n_records=len(recs))
                records.extend(recs)
            elif ext == ".bib":
                recs = S.parse_bib(S.read_text(path), path)
                ent.update(kind="export", format="bibtex", n_records=len(recs))
                records.extend(recs)
            elif ext in (".csv", ".tsv"):
                recs = S.parse_csv(S.read_text(path), path)
                ent.update(kind="table", format="csv", n_records=len(recs))
                records.extend(recs)
            elif ext == ".pdf":
                pages = S.pdf_pages(path, a.max_pages)
                if not pages:   # no text extractor: count pages for OCR
                    try:
                        import subprocess
                        m = re.search(r"Pages:\s+(\d+)", subprocess.run(["pdfinfo", path], capture_output=True, text=True, timeout=30).stdout)
                        pages = [""] * min(int(m.group(1)) if m else 0, a.max_pages)
                    except Exception:
                        pages = []
                empty = [i + 1 for i, t in enumerate(pages) if len(t.strip()) < 40]
                ocrd, pending = [], []
                if empty:
                    left = max(0.0, a.ocr_budget - (time.time() - T0))
                    done, pending = S.ocr_pdf_pages(path, empty, budget_s=left)
                    for pg, txt in done.items():
                        if txt.strip():
                            pages[pg - 1] = S.tidy_tokens(txt)
                            ocrd.append(pg)
                ent.update(kind="document", format="pdf", pages=len(pages))
                if ocrd:
                    ent["ocr_pages"] = sorted(ocrd)
                if pending:
                    ent["ocr_pending"] = pending
                    ent["problems"].append(f"OCR not finished for pages {pending} (time budget); re-run ingest.py to continue (cached)")
                if not pages:
                    ent["problems"].append("no text extracted (no pdftotext/PyMuPDF/tesseract or image-only)")
                still = [i + 1 for i, t in enumerate(pages) if len(t.strip()) < 40 and (i + 1) not in pending]
                if still:
                    ent["problems"].append(f"pages without text after OCR (drawing sheets?): {still[:20]}")
                docs.append((r, "\n".join(f"\n=== page {i + 1} ===\n{t}" for i, t in enumerate(pages)), ent))
            elif ext in XML_EXT:
                t = S.xml_text(S.read_text(path))
                ent.update(kind="document", format=ext.lstrip("."))
                docs.append((r, t, ent))
            elif ext in TEXT_EXT:
                t = S.read_text(path)
                ent.update(kind="document", format="text")
                recs = S.parse_ris(t, path) if re.search(r"^TY  - ", t, re.M) else []
                if recs:
                    ent.update(kind="export", format="ris-in-text", n_records=len(recs))
                    records.extend(recs)
                else:
                    docs.append((r, t, ent))
            else:
                ent["problems"].append("binary/unknown type: not read")
        except Exception as e:  # never die on one bad file
            ent["problems"].append(f"read error: {type(e).__name__}: {str(e)[:120]}")
        sources.append(ent)

    for i, (r, t, ent) in enumerate(docs):
        did = f"D{i + 1:02d}"
        ent["doc_id"] = did
        with open(os.path.join(S.WORK, "docs", did + ".txt"), "w", encoding="utf-8") as f:
            f.write(f"# {did} source: {r}\n{t}")
        ent["chars"] = len(t)
        if S.has_mojibake(t[:20000]):
            ent["problems"].append("encoding damage (mojibake) detected")
        lang, conf, _ = S.detect_lang(t[:6000])
        ent["language_guess"] = f"{lang} ({conf})"
        m = re.search(r"\b(10\.\d{4,9}/[^\s\"<>]+)", t[:8000])
        if m:
            ent["doi_in_text"] = S.norm_doi(m.group(1))

    for i, rec in enumerate(records):
        rec["rec_id"] = f"R{i + 1:03d}"
        if S.has_mojibake(rec.get("title", "") + rec.get("abstract", "")):
            rec.setdefault("flags", []).append("encoding_damage")
        if rec.get("doi_raw") and not rec.get("doi"):
            rec.setdefault("flags", []).append("malformed_doi")
        if not rec.get("doi"):
            rec.setdefault("flags", []).append("no_doi")
        if re.search(r"not available|unavailable|no access|paywall|无法获取", rec.get("note", ""), re.I):
            rec.setdefault("flags", []).append("full_text_unavailable")
        if re.search(r"duplicate|重复", rec.get("note", ""), re.I):
            rec.setdefault("flags", []).append("marked_duplicate")
        if not rec.get("abstract") and rec.get("source_db") != "crossref-reference":
            rec.setdefault("flags", []).append("no_abstract")
        for u in rec.get("update_to") or []:
            if "retract" in str(u.get("type", "")).lower():
                rec.setdefault("flags", []).append("is_retraction_notice")
        if re.search(r"\bretract|withdrawn", (rec.get("title", "") + " " + rec.get("type", "") + " " + rec.get("note", "")).lower()):
            rec.setdefault("flags", []).append("retraction_mentioned")
        if re.search(r"preprint|posted-content", (rec.get("type", "") + rec.get("epmc_source", "")).lower()) or \
                rec.get("epmc_source") == "PPR":
            rec.setdefault("flags", []).append("preprint")
        txt = (rec.get("title", "") + " " + rec.get("abstract", ""))
        if txt.strip():
            rec["lang_guess"] = S.detect_lang(txt)[0]
        refs = rec.pop("references", None)
        if refs:
            rec["n_reference_list"] = len(refs)
            refrecs = []
            for j, rr in enumerate(refs):
                x = S.rec_crossref_ref(rr)
                x.update({"rec_id": f"{rec['rec_id']}.ref{j + 1:02d}", "source_file": rec["source_file"],
                          "locator": f"{rec['locator']}.reference[{j}]", "cited_by": rec["rec_id"]})
                if x.get("doi_raw") and not x.get("doi"):
                    x["flags"] = ["malformed_doi"]
                refrecs.append(x)
            S.save_json(os.path.join(S.WORK, "refgraph", rec["rec_id"] + ".json"),
                        {"citing": {k: rec.get(k) for k in ("rec_id", "doi", "title", "year", "source_file")},
                         "references": refrecs})
    S.save_json(os.path.join(S.WORK, "records.json"), records)
    S.save_json(os.path.join(S.WORK, "sources.json"), sources)

    # ---- summary
    print(f"[ingest] {S.KIT_VERSION}; case_id={case.get('case_id')}; files={len(sources)}; records={len(records)}; documents={len(docs)}")
    keys, _ = S.contract_keys(case)
    print("[case] keys:", ", ".join(k for k in case.keys())[:400])
    print("[case] output_contract:", ", ".join(map(str, keys))[:400])
    ti = S.norm_ws(case.get("task_instruction") or case.get("instruction") or case.get("task") or "")
    if ti:
        print("[case] instruction:", ti[:700])
    for e in sources:
        if e["kind"] in ("case", "task"):
            continue
        line = f"  {e['file']} [{e['kind']}/{e['format']}] {e['bytes']}B"
        if e.get("n_records"):
            line += f" recs={e['n_records']}"
        if e.get("pages"):
            line += f" pages={e['pages']}"
        if e.get("doc_id"):
            line += f" -> {e['doc_id']} {e.get('language_guess', '')}"
        if e.get("query_info"):
            line += " q=" + json.dumps(e["query_info"], ensure_ascii=False)[:160]
        if e["problems"]:
            line += " PROBLEMS: " + "; ".join(e["problems"])[:160]
        print(line[:330])
    nref = sum(1 for _ in os.scandir(os.path.join(S.WORK, "refgraph"))) if os.path.isdir(os.path.join(S.WORK, "refgraph")) else 0
    if nref:
        print(f"[refgraph] {nref} records carry a Crossref reference list -> /app/work/refgraph/<rec_id>.json")
    flags = {}
    for r in records:
        for f in r.get("flags", []):
            flags[f] = flags.get(f, 0) + 1
    if flags:
        print("[flags over all bibliographic rows, incl. patent export rows]", json.dumps(flags))
    pend = [e["file"] for e in sources if e.get("ocr_pending")]
    if not os.path.exists(os.path.join(S.OUTPUT, "result.json")):   # an honest, contract-complete placeholder from the first minute on
        try:
            S.write_result({"summary": {"stage": "inputs ingested; patent.py build and the analyst answers have not run yet"},
                            "results": {"inventory": [{k: e.get(k) for k in ("file", "kind", "format", "pages", "n_records", "problems")} for e in sources]},
                            "evidence": {"sources": "see /app/work/sources.json"},
                            "status": {"status": "partial: ingest only", "ocr_pending": pend},
                            "uncertainties": ["no analysis yet: this placeholder is replaced by patent.py build / check"]})
        except Exception as ex:
            print("[placeholder result.json not written]", ex)
    if pend:
        print(f"[OCR INCOMPLETE] {pend}: OCR budget reached; completed pages are cached. Go on now (patent.py build, records, topic); "
              "run `ingest.py && patent.py build` again before the claims answer to pick up the pages finished since. "
              "Never OCR by hand.")
    print("Next: python3 show.py --list   |  --file <path>  |  --rec R001  |  --doc D01 --page 1  |  --grep 'regex'")


if __name__ == "__main__":
    main()
