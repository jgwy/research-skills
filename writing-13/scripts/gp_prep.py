#!/usr/bin/env python3
"""gp_prep.py - step 1 of the grant-proposal skill (stdlib only; optional pdftotext/PyMuPDF/pypdf).

What it does
  1. Finds the case (default /input/case.json) and every material file under the input dir.
  2. Extracts text from PDF / XML / HTML / TXT / MD / DOCX / JSON files and splits it into numbered
     source blocks  <tag>.p<page>.<n>  (e.g. "A.p3.4" = file A, page 3, block 4) so that every claim
     in the draft can later be anchored to a block and a verbatim quote.
  3. Reads the writing constraints (organizer work order: sections, draft size, months, unit cap,
     number of goals, required supporting files, scientific limits) into constraints.json.
  4. Writes source_digest.md (what the agent reads), facts_candidates.md (sentences with numbers/units),
     and an honest early result.json skeleton in the output dir (status "in_progress").

Usage
  python3 gp_prep.py [--case /input/case.json] [--input-dir /input] [--work /app/work/gp] [--out /app/output]
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import zipfile

sys.dont_write_bytecode = True  # skill dir may be read-only; keep it text-only
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gp_lib as L  # noqa: E402

TEXT_EXT = {".pdf", ".xml", ".nxml", ".html", ".htm", ".txt", ".md", ".docx", ".json", ".csv", ".tex"}
SKIP_NAMES = {"result.json"}


def run(cmd, timeout=90):
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout)
        return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")
    except Exception as e:  # noqa: BLE001
        return 1, "", str(e)


def pdf_pages(path):
    """Return (list_of_page_texts, method). Tries pdftotext, PyMuPDF, pypdf, pdfminer."""
    rc, out, _ = run(["pdftotext", "-enc", "UTF-8", path, "-"], timeout=120)
    if rc == 0 and len(out.strip()) > 200:
        return out.split("\f"), "pdftotext"
    try:
        import fitz  # type: ignore
        doc = fitz.open(path)
        pages = [pg.get_text() for pg in doc]
        if sum(len(p) for p in pages) > 200:
            return pages, "pymupdf"
    except Exception:  # noqa: BLE001
        pass
    try:
        from pypdf import PdfReader  # type: ignore
        r = PdfReader(path)
        pages = [(pg.extract_text() or "") for pg in r.pages]
        if sum(len(p) for p in pages) > 200:
            return pages, "pypdf"
    except Exception:  # noqa: BLE001
        pass
    try:
        from pdfminer.high_level import extract_text  # type: ignore
        t = extract_text(path)
        if len(t.strip()) > 200:
            return t.split("\f"), "pdfminer"
    except Exception:  # noqa: BLE001
        pass
    return [], "none (scanned PDF? OCR needed - record as material gap)"


def xml_blocks(raw):
    raw = re.sub(r"<ref-list.*?</ref-list>", lambda m: "\n\n[REFERENCES]\n\n" + m.group(0), raw, flags=re.S)
    raw = re.sub(r"</(p|title|article-title|caption|td|th|li|ref|abstract|sec)>", "\n\n", raw)
    raw = re.sub(r"<[^>]+>", " ", raw)
    for a, b in (("&lt;", "<"), ("&gt;", ">"), ("&amp;", "&"), ("&#x2013;", "-"), ("&nbsp;", " ")):
        raw = raw.replace(a, b)
    return [raw]


def docx_text(path):
    try:
        with zipfile.ZipFile(path) as z:
            x = z.read("word/document.xml").decode("utf-8", "replace")
        x = re.sub(r"</w:p>", "\n\n", x)
        return [re.sub(r"<[^>]+>", "", x)]
    except Exception:  # noqa: BLE001
        return []


def json_paragraphs(obj):
    """Find pre-segmented material (e.g. material.json): dicts with an id-like and a text-like key.
    Returns list of (id, page, text) or [] when the JSON is not paragraph-shaped."""
    found = []

    def walk(o, depth=0):
        if depth > 6:
            return
        if isinstance(o, dict):
            idk = next((k for k in ("paragraph_id", "pid", "para_id", "block_id", "id") if isinstance(o.get(k), (str, int))), None)
            txk = next((k for k in ("text", "content", "paragraph", "body", "caption", "markdown") if isinstance(o.get(k), str)), None)
            if idk and txk and len(o[txk].strip()) >= 15:
                pg = o.get("page") or o.get("page_no") or 0
                label = " ".join(str(o[k]) for k in ("section", "heading", "type", "kind") if isinstance(o.get(k), str))
                found.append((str(o[idk]), pg, (f"({label}) " if label else "") + o[txk].strip()))
                return
            for v in o.values():
                walk(v, depth + 1)
        elif isinstance(o, list):
            for v in o:
                walk(v, depth + 1)
    walk(obj)
    return found if len(found) >= 3 else []


def split_blocks(page_text):
    page_text = page_text.replace("\r", "")
    parts = re.split(r"\n\s*\n", page_text)
    out = []
    for p in parts:
        t = re.sub(r"[ \t]+", " ", p.replace("\n", " ")).strip()
        if len(t) < 15:
            continue
        if re.match(r"^(PLOS ONE|PLoS ONE) \| DOI", t) and len(t) < 160:
            continue
        # very long blocks (no blank lines in extraction) are cut at sentence ends ~900 chars
        while len(t) > 1400:
            cut = t.rfind(". ", 0, 900)
            if cut < 300:
                cut = t.rfind("。", 0, 900)
            if cut < 300:
                cut = 900
            out.append(t[: cut + 1].strip())
            t = t[cut + 1:].strip()
        out.append(t)
    return out


_STOP = set("this that with from were was have been which their there these those than into over under about after "
             "before between both each more most less other such only also used using than when where while study "
             "results result data were based shows show".split())


def _sents(t):
    return [s.strip() for s in re.split(r"(?<=[.;。；!?])\s+", t) if s.strip()]


def _words(s):
    return {w[:6] for w in re.findall(r"[a-z]{4,}", s.lower()) if w not in _STOP} | set(re.findall(r"[一-鿿]{2}", s))


def abstract_crosscheck(body):
    """Numbers stated in the abstract/summary that never appear in the rest of the body.
    Such a number is either reported only in the abstract or conflicts with the main text (a source conflict the
    draft must not resolve silently). Returns rows with the closest body sentence for comparison."""
    if not body:
        return []
    head = re.compile(r"^\s*(?:\([^)]*\)\s*)?(?:abstract|summary|摘要|内容摘要)\b", re.I)
    lab = re.compile(r"^\s*\((?:[^)]*\b)?(?:abstract|summary|摘要)\b[^)]*\)", re.I)
    abs_ids = [i for i, b in enumerate(body[:12]) if head.match(b["text"]) or lab.match(b["text"])]
    if not abs_ids and len(body) > 3 and len(L.numbers_in(body[0]["text"])) >= 2:
        abs_ids = [0]  # unlabelled pre-segmented material: the first paragraph is usually the abstract
    if not abs_ids:
        return []
    abs_set = set(abs_ids)
    rest = [b for i, b in enumerate(body) if i not in abs_set]
    rest_nums = set()
    rest_sents = []
    for b in rest:
        rest_nums |= L.numbers_in(b["text"])
        rest_sents += [(b["id"], s) for s in _sents(b["text"])]
    rows = []
    for i in abs_ids:
        b = body[i]
        for s in _sents(b["text"]):
            miss = sorted(n for n in L.numbers_in(s) - rest_nums if not re.fullmatch(r"(19|20)\d\d", n))
            if not miss:
                continue
            ws = _words(s)
            best, bid, sc = "", "", 0
            for rid, rs in rest_sents:
                k = len(ws & _words(rs))
                if k > sc:
                    best, bid, sc = rs, rid, k
            rows.append({"abs_id": b["id"], "nums": miss, "sent": s, "near": best if sc >= 2 else "",
                         "near_id": bid})
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", default=os.environ.get("GP_CASE", "/input/case.json"))
    ap.add_argument("--input-dir", default=None)
    ap.add_argument("--work", default=os.environ.get("GP_WORK", "/app/work/gp"))
    ap.add_argument("--out", default=os.environ.get("GP_OUT", "/app/output"))
    ap.add_argument("--digest-cap", type=int, default=60000, help="max chars of source text in the digest")
    ap.add_argument("--part-chars", type=int, default=6500, help="max chars per digest part (tool output >8 KB may be pruned)")
    a = ap.parse_args()
    t0 = time.time()
    os.makedirs(a.work, exist_ok=True)
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.work, "clock.json"), "w") as f:
        json.dump({"prep_started": t0}, f)

    case = {}
    problems = []
    if os.path.exists(a.case):
        try:
            case = json.load(open(a.case, encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            problems.append(f"case.json unreadable: {e}")
    else:
        problems.append(f"case file not found: {a.case}")
    in_dir = a.input_dir or os.path.dirname(os.path.abspath(a.case)) or "/input"

    # ---- locate material files ----
    files = []
    for root, dirs, names in os.walk(in_dir):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for n in sorted(names):
            p = os.path.join(root, n)
            ext = os.path.splitext(n)[1].lower()
            if n in SKIP_NAMES or os.path.abspath(p) == os.path.abspath(a.case):
                continue
            if ext in TEXT_EXT and os.path.getsize(p) < 80_000_000:
                files.append(p)
    # paths referenced inside case.json
    for s in re.findall(r'"(/[^"\s]+\.(?:pdf|xml|txt|md|json|docx|html))"', json.dumps(case, ensure_ascii=False)):
        if os.path.exists(s) and s not in files:
            files.append(s)

    # ---- organizer work order (inline or separate file) ----
    workorder = case.get("organizer_workorder") or {}
    for p in files:
        if re.search(r"workorder|work_order|guideline|guide|指南", os.path.basename(p), re.I) and p.endswith(".json"):
            try:
                wo = json.load(open(p, encoding="utf-8"))
                if isinstance(wo, dict):
                    workorder = {**wo, **workorder} if workorder else wo
            except Exception as e:  # noqa: BLE001
                problems.append(f"work order {p} unreadable: {e}")
    cons = L.derive_constraints(case, workorder)
    json.dump(cons, open(os.path.join(a.work, "constraints.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    # ---- extract sources ----
    blocks = []
    inventory = []
    tag_i = 0
    for p in files:
        ext = os.path.splitext(p)[1].lower()
        if ext == ".json" and ("workorder" in os.path.basename(p).lower()):
            inventory.append({"file": p, "tag": "-", "method": "work order (constraints.json)", "blocks": 0})
            continue
        tag = chr(ord("A") + tag_i) if tag_i < 26 else f"F{tag_i}"
        tag_i += 1
        method = "text"
        pages = []
        try:
            if ext == ".pdf":
                pages, method = pdf_pages(p)
            elif ext in (".xml", ".nxml", ".html", ".htm"):
                pages = xml_blocks(open(p, encoding="utf-8", errors="replace").read())
                method = "markup-strip"
            elif ext == ".docx":
                pages = docx_text(p)
                method = "docx-xml"
            elif ext == ".json":
                pages = [json.dumps(json.load(open(p, encoding="utf-8")), ensure_ascii=False, indent=1)]
                method = "json"
            else:
                pages = [open(p, encoding="utf-8", errors="replace").read()]
        except Exception as e:  # noqa: BLE001
            problems.append(f"{p}: extraction failed: {e}")
        n_before = len(blocks)
        in_refs = False
        if ext == ".json":
            try:
                paras = json_paragraphs(json.load(open(p, encoding="utf-8")))
            except Exception:  # noqa: BLE001
                paras = []
            if paras:
                seen = set()
                for pid, pg, txt in paras:
                    bid = pid if pid not in seen else f"{pid}#{len(seen)}"
                    seen.add(bid)
                    if re.match(r"^(\([^)]*\) )?(References|REFERENCES|参考文献)", txt):
                        in_refs = True
                    blocks.append({"id": bid, "file": p, "page": pg, "refs": in_refs, "text": txt})
                inventory.append({"file": p, "tag": "(own ids)", "method": "pre-segmented json paragraphs", "pages": 0,
                                  "blocks": len(blocks) - n_before})
                continue
        for pi, pt in enumerate(pages, start=1):
            for bi, bt in enumerate(split_blocks(pt), start=1):
                if re.match(r"^(\[REFERENCES\]|References|REFERENCES|参考文献)\b", bt):
                    in_refs = True
                blocks.append({"id": f"{tag}.p{pi}.{bi}", "file": p, "page": pi, "refs": in_refs, "text": bt})
        inventory.append({"file": p, "tag": tag, "method": method, "pages": len(pages), "blocks": len(blocks) - n_before})
        if len(blocks) == n_before:
            problems.append(f"{p}: no text extracted ({method}) - treat its content as unavailable, do not guess")

    with open(os.path.join(a.work, "sources.jsonl"), "w", encoding="utf-8") as f:
        for b in blocks:
            f.write(json.dumps(b, ensure_ascii=False) + "\n")

    # ---- digest ----
    src = case.get("source") or {}
    lines = ["# SOURCE DIGEST (generated by gp_prep.py) - cite blocks by their [id]", ""]
    lines.append("## Case")
    for k in ("case_id", "topic_title", "domain", "difficulty", "material_version"):
        if k in case:
            lines.append(f"- {k}: {case[k]}")
    if src:
        lines.append(f"- source: {json.dumps(src, ensure_ascii=False)}")
    if case.get("task_instruction"):
        lines.append(f"- task_instruction: {case['task_instruction']}")
    lines.append("")
    lines.append("## Constraints (full: constraints.json) - gp_build.py checks the draft against these")
    lines.append(f"- sections (in order): " + "; ".join(f"{x['id']}={x['title']}" for x in cons["sections"]))
    lines.append(f"- body size: {cons['size_min']}-{cons['size_max']} {cons['size_unit']} over the sections")
    lines.append(f"- plan: exactly {cons['n_goals']} goals G1..G{cons['n_goals']}, each -> work package(s) WP, milestone(s) M, metric(s) K; "
                 f"all months within 1-{cons['months']}; planning units total <= {cons['unit_cap']} ({cons.get('unit_meaning','')})")
    lines.append(f"- >= {cons['min_risks']} risks with fallback; >= {cons['min_confirms']} human confirmations incl. real applicant evidence and real funder requirements")
    lines.append(f"- applicant-owned results supplied: {cons['applicant_evidence_supplied']}; funder notice supplied: {cons['funder_notice_supplied']}; "
                 f"resource evidence supplied: {cons['resource_evidence_supplied']}; external (paper) authors: {', '.join(cons['external_authors']) or 'see source'}")
    if cons.get("consistency"):
        lines.append(f"- consistency rule: {cons['consistency']}")
    for lim in cons.get("scientific_limits", []):
        lines.append(f"- limit: {lim}")
    for rf in cons.get("required_supporting_files", []):
        lines.append(f"- required: {rf}")
    lines.append("")
    lines.append("## Material inventory")
    for it in inventory:
        lines.append(f"- [{it['tag']}] {it['file']} via {it['method']}, blocks={it['blocks']}")
    for pr in problems:
        lines.append(f"- PROBLEM: {pr}")
    lines.append("")
    lines.append("## Source blocks (body first; reference list after)")
    used = 0
    seg_files = {it["file"] for it in inventory if it.get("method", "").startswith("pre-segmented")}
    # pre-segmented material (its own paragraph ids) first; PDF text of the same paper after it
    if seg_files:  # PDF text of the same paper stays searchable in sources.jsonl but is not repeated in the digest
        body = [b for b in blocks if not b["refs"] and b["file"] in seg_files]
        refs = [b for b in blocks if b["refs"] and b["file"] in seg_files]
        lines.append(f"(non-segmented duplicates such as the PDF text are omitted here; they are in {os.path.join(a.work, 'sources.jsonl')})")
        lines.append("")
    else:
        body = [b for b in blocks if not b["refs"]]
        refs = [b for b in blocks if b["refs"]]
    xc = abstract_crosscheck(body)
    lines.append("## Consistency scan: summary numbers vs main text (automatic, read before planning)")
    if xc:
        lines.append("Numbers below occur in the abstract/summary but nowhere else in the body. Each is either a value "
                     "reported only there (fine) or a SOURCE CONFLICT with a different value in the main text (compare "
                     "with the closest body sentence shown). For a conflict: cite both claims, say so in the text, add a "
                     "`@gap` naming both values and locations; never pick one silently.")
        for row in xc[:12]:
            lines.append(f"- [{row['abs_id']}] numbers {row['nums']} in: \"{row['sent'][:220]}\"")
            if row.get("near"):
                lines.append(f"  closest body sentence [{row['near_id']}]: \"{row['near'][:220]}\"")
    else:
        lines.append("- no abstract/summary number is missing from the main text (or no abstract block was found).")
    lines.append("")
    truncated = 0
    for b in body + refs:
        s = f"[{b['id']}] {b['text']}"
        if used + len(s) > a.digest_cap:
            truncated += 1
            continue
        lines.append(s)
        lines.append("")
        used += len(s)
    if truncated:
        lines.append(f"(digest cap reached: {truncated} blocks omitted; search them with: "
                     f"grep -i 'word' {os.path.join(a.work, 'sources.jsonl')})")
    full = "\n".join(lines)
    open(os.path.join(a.work, "source_digest.md"), "w", encoding="utf-8").write(full)
    # tool results over ~8 KB may be pruned: also write parts of <= part_chars each
    parts, cur = [], ""
    for ln in full.split("\n"):
        if len(cur) + len(ln) + 1 > a.part_chars and cur:
            parts.append(cur)
            cur = ""
        cur += ln + "\n"
    if cur.strip():
        parts.append(cur)
    for old_p in [n for n in os.listdir(a.work) if n.startswith("digest_part_")]:
        os.remove(os.path.join(a.work, old_p))
    part_paths = []
    for i, ptxt in enumerate(parts, 1):
        pp = os.path.join(a.work, f"digest_part_{i:02d}.md")
        open(pp, "w", encoding="utf-8").write(f"<!-- part {i}/{len(parts)} -->\n" + ptxt)
        part_paths.append(pp)

    # ---- fact candidates: sentences with numbers + units ----
    fc = ["# Numeric fact candidates (sentence -> block id). Copy numbers exactly; keep units/conditions.", ""]
    unit_re = re.compile(r"\d[\d.,]*\s?(%|MPa|GPa|kPa|Pa|mm|cm|μm|um|nm|m\b|kg|g\b|N\b|kN|°C|K\b|h\b|min|s\b|wt|vol|n\s?=|×|x\b|fold|倍|个|次|例|天|年|月)")
    for b in body:
        for sent in re.split(r"(?<=[.;。；])\s+", b["text"]):
            if unit_re.search(sent) and len(sent) < 400:
                fc.append(f"- [{b['id']}] {sent.strip()}")
    open(os.path.join(a.work, "facts_candidates.md"), "w", encoding="utf-8").write("\n".join(fc[:400]))

    # ---- early honest result.json ----
    L.write_skeleton_result(a.out, case, cons, inventory, problems)

    tot = sum(len(b["text"]) for b in blocks)
    print(f"[gp_prep] case_id={case.get('case_id')} files={len(files)} blocks={len(blocks)} chars={tot} "
          f"digest_chars={used} omitted_blocks={truncated} lang={cons['language']} ({time.time()-t0:.1f}s)")
    for it in inventory:
        print(f"  [{it['tag']}] {os.path.basename(it['file'])}: {it['method']}, {it['blocks']} blocks")
    for pr in problems:
        print("  PROBLEM:", pr)
    print(f"  constraints: sections={[s['id'] for s in cons['sections']]} size={cons['size_min']}-{cons['size_max']} "
          f"{cons['size_unit']} months<={cons['months']} units<={cons['unit_cap']} goals={cons['n_goals']}")
    print(f"  READ NEXT (all parts; issue the reads as parallel tool calls in ONE turn): " + " ".join(part_paths))
    print(f"  optional: {os.path.join(a.work, 'facts_candidates.md')}  search: grep -i WORD {os.path.join(a.work, 'sources.jsonl')}")
    print(f"  skeleton written: {os.path.join(a.out, 'result.json')}")


if __name__ == "__main__":
    main()
