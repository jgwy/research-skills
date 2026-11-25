#!/usr/bin/env python3
"""Step 1 of the paper-notes skill: inventory + section map + reading chunks + extractive fallback deliverable.

python3 notes_prepare.py [--input /input] [--work /app/work] [--out /app/output] [--chunk-chars 7000]

Writes (work): units.json, sections.json, digest.md, chunks/chunk_NN.md, notes.template.json, prep.json
Writes (out):  a complete, verified extractive draft (result.json, notes.md, ...) via notes_finalize --draft,
               so a valid deliverable exists from the first tool call on.
Prints a short summary (< 3.5 KB); read digest.md and the chunks next.
"""
import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True  # the skill dir may be read-only; never leave .pyc files behind
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import notes_lib as L  # noqa: E402
import notes_checks as C  # noqa: E402

SKIP_JSON = re.compile(r"(reference-anchors|anchors|whiteboard|answer|expected|truth)", re.I)


def find_case(inp):
    for c in (Path(inp) / "case.json", Path("/input/case.json"), Path("case.json")):
        if c.is_file():
            return c
    hits = sorted(Path(inp).rglob("case*.json")) if Path(inp).is_dir() else []
    return hits[0] if hits else None


def discover(inp, case, case_path, warnings):
    files = []
    if Path(inp).is_dir():
        for p in sorted(Path(inp).rglob("*")):
            if p.is_file() and p.resolve() != (case_path.resolve() if case_path else None) and p.name != "task.md":
                files.append(p)
    named = set()
    for s in re.findall(r"[\w\-./]+\.(?:json|pdf|md|txt|docx|tex|xml|html)\b", json.dumps(case, ensure_ascii=False)):
        named.add(s.split("/")[-1])
    for n in sorted(named):
        if not any(f.name == n for f in files) and not n.endswith(("task.md",)) and "anchors" not in n:
            warnings.append(f"file named in case.json not found under {inp}: {n}")
    return files


def docx_units(path, src):
    import zipfile
    import xml.etree.ElementTree as ET
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    root = ET.fromstring(zipfile.ZipFile(path).read("word/document.xml"))
    units, sec, n = [], None, 0
    for p in root.iter(ns + "p"):
        t = "".join(x.text or "" for x in p.iter(ns + "t")).strip()
        if not t:
            continue
        n += 1
        st = p.find(f"{ns}pPr/{ns}pStyle")
        style = st.get(ns + "val") if st is not None else ""
        if re.match(r"(Heading|Title|\d)", style or "") or (len(t) < 90 and L.HEADING_WORDS.match(t)):
            sec = t
            units.append({"id": f"para{n}", "text": t, "kind": "heading", "section": sec, "src": src})
        else:
            units.append({"id": f"para{n}", "text": t, "kind": "paragraph", "section": sec, "src": src})
    return units, []


def load_material(inp, case, case_path, warnings):
    files = discover(inp, case, case_path, warnings)
    inventory, cands = [], []
    for f in files:
        rel = str(f.relative_to(inp)) if str(f).startswith(str(inp)) else str(f)
        ext = f.suffix.lower()
        rec = {"file": rel, "bytes": f.stat().st_size, "sha256": L.sha256(f)[:16]}
        try:
            if ext == ".json" and not SKIP_JSON.search(f.name):
                u, r = L.units_from_json(L.load_json(f), rel)
                rec["units"] = len(u)
                if u:
                    cands.append(("json", rel, u, r, {}))
            elif ext == ".pdf":
                u, r, info = L.units_from_pdf(str(f), rel, warnings)
                rec.update(units=len(u), **{k: v for k, v in info.items()})
                cands.append(("pdf", rel, u, r, info))
            elif ext in (".md", ".txt", ".tex", ".markdown"):
                u, r = L.units_from_text(f, rel)
                rec["units"] = len(u)
                if u:
                    cands.append(("text", rel, u, r, {}))
            elif ext == ".docx":
                u, r = docx_units(f, rel)
                rec["units"] = len(u)
                if u:
                    cands.append(("docx", rel, u, r, {}))
            else:
                rec["note"] = "not read as text (image/other)"
        except Exception as e:  # keep going: one bad file must not stop the run
            rec["error"] = f"{type(e).__name__}: {e}"[:200]
            warnings.append(f"{rel}: could not be read ({rec['error']})")
        inventory.append(rec)
    if case:
        u, r = L.units_from_json({k: v for k, v in case.items() if k not in ("output_contract", "task_instruction")},
                                 "case.json")
        if len(u) >= 5:
            cands.append(("json", "case.json", u, r, {}))
    if not cands:
        return None, [], [], inventory, None
    order = {"json": 0, "docx": 1, "text": 2, "pdf": 3}
    cands.sort(key=lambda c: (order[c[0]], -sum(len(x["text"]) for x in c[2])))
    # a PDF with far more text than the JSON is the real paper (JSON may be a stub)
    best = cands[0]
    pdfs = [c for c in cands if c[0] == "pdf" and c[2]]
    if best[0] != "pdf" and pdfs:
        jl = sum(len(x["text"]) for x in best[2])
        pl = sum(len(x["text"]) for x in pdfs[0][2])
        if pl > 4 * jl and jl < 4000:
            warnings.append(f"{best[1]} has little text ({jl} chars) vs PDF ({pl}); PDF used as primary")
            best = pdfs[0]
    kind, rel, units, refs, info = best
    pdf_units = pdfs[0][2] if pdfs and pdfs[0] is not best else []
    if pdf_units:
        hit = L.map_pages(units, pdf_units)
        if hit:
            warnings.append(f"page numbers for {hit}/{len(units)} units of {rel} located in {pdfs[0][1]}")
        if not any(u.get("section") for u in units):  # borrow PDF headings when the material has no sections
            heads = [h for h in pdf_units if h["kind"] == "heading"]
            if heads and hit > 0.5 * len(units):
                _sections_from_pdf(units, pdf_units)
    secondary = [c[1] for c in cands if c is not best]
    meta = {}
    if kind == "json":
        try:
            meta = metadata_of(L.load_json(Path(inp) / rel) if rel != "case.json" else case)
        except Exception:
            meta = {}
    for k, v in metadata_of({"source": case.get("source") or {}}).items():
        meta.setdefault(k, v)
    return {"kind": kind, "file": rel, "info": info, "secondary": secondary, "metadata": meta}, units, refs, \
        inventory, pdf_units


META_KEYS = ("title", "authors", "author", "journal", "venue", "year", "date", "published", "doi", "license",
             "language", "volume", "issue", "pages", "keywords")


def metadata_of(obj):
    """Bibliographic fields from the top level or a source/metadata block (never from paragraphs)."""
    out = {}
    if not isinstance(obj, dict):
        return out
    for blk in (obj, obj.get("source"), obj.get("metadata"), obj.get("meta"), obj.get("paper")):
        if isinstance(blk, dict):
            for k in META_KEYS:
                v = blk.get(k)
                if v and k not in out and not (isinstance(v, str) and v.startswith("(see")):
                    out[k] = v if not isinstance(v, list) else "; ".join(map(str, v))[:400]
    return out


def _sections_from_pdf(units, pdf_units):
    pos = {}
    for i, pu in enumerate(pdf_units):
        pos.setdefault(pu.get("page"), []).append((i, pu))
    flat = [(L.norm(pu["text"]), pu) for pu in pdf_units]
    cur = None
    last_i = 0
    for u in units:
        t = L.norm(u["text"])[:50]
        found = None
        for i in range(last_i, len(flat)):
            if len(t) >= 20 and t[:40] in flat[i][0]:
                found = i
                break
        if found is not None:
            for j in range(last_i, found + 1):
                if flat[j][1]["kind"] == "heading":
                    cur = flat[j][1]["text"]
            last_i = found
        if cur:
            u["section"] = cur
            u["section_src"] = "pdf-heading"


def write_chunks(units, secs, work, chunk_chars):
    cdir = Path(work) / "chunks"
    cdir.mkdir(parents=True, exist_ok=True)
    for old in cdir.glob("chunk_*.md"):
        old.unlink()
    sec_by_n = {n: s for n, s in enumerate(secs, 1)}
    chunks, buf, cur_sec, first = [], [], None, None

    def flush():
        if buf:
            chunks.append({"text": "\n".join(buf), "first": first, "last": last})

    last = None
    for u in units:
        s = sec_by_n.get(u.get("sec_n"))
        head = ""
        if s and s["sec_id"] != cur_sec:
            head = f"\n## {s['sec_id']} {s['title'] or '(untitled)'} [{s['role']}]"
            cur_sec = s["sec_id"]
        pg = f" p.{u['page']}" if u.get("page") else ""
        kind = "" if u.get("kind") in ("paragraph", None) else f" {u['kind']}"
        line = f"{head}\n[{u['id']}{pg}{kind}] {u['text']}" if head else f"[{u['id']}{pg}{kind}] {u['text']}"
        pieces = [line[i:i + chunk_chars - 200] for i in range(0, len(line), chunk_chars - 200)]
        for piece in pieces:
            if buf and sum(len(b) + 1 for b in buf) + len(piece) > chunk_chars:
                flush()
                buf, first = [], None
            if first is None:
                first = u["id"]
            buf.append(piece)
            last = u["id"]
    flush()
    for i, c in enumerate(chunks, 1):
        (cdir / f"chunk_{i:02d}.md").write_text(c["text"].strip() + "\n", encoding="utf-8")
        c["file"] = str(cdir / f"chunk_{i:02d}.md")
        c["chars"] = len(c["text"])
        del c["text"]
    return chunks


def short(s, n):
    s = re.sub(r"\s+", " ", s or "").strip()
    return s if len(s) <= n else s[: n - 3] + "..."


XC_RULES = [
    ("period", r"\b((jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2},?\s+)?(19|20)\d\d|"
               r"(19|20)\d\d\s*(-|–|to)\s*(19|20)\d\d)"),
    ("sample", r"(\bn\s*=\s*\d+|\b\d{2,6}\s+(patients|participants|subjects|samples|cases|individuals|respondents|"
               r"cores|specimens|images|records)\b|(enrolled|randomi[sz]ed|analy[sz]ed|recruited|excluded|withdr[ae]w\w*))"),
    ("baseline", r"\b(baseline|pre-?intervention|before (the )?intervention|pre-?test)\b"),
]


def cross_checks(units, per_kind=5):
    """Sentences stating the same kind of fact (study period, sample flow, baseline measurement) in different
    paragraphs: base agents often merge or drop such statements instead of noticing that they disagree."""
    import re as _re
    out = []
    for kind, rx in XC_RULES:
        r = _re.compile(rx, _re.I)
        hits, seen = [], set()
        for u in units:
            if (u.get("kind") or "") in ("heading",) or u["id"] in seen:
                continue
            for snt in L.sentences(u["text"]):
                if r.search(snt) and (kind != "sample" or _re.search(r"\d", snt)):
                    hits.append((u["id"], snt))
                    seen.add(u["id"])
                    break
        if len({h[0] for h in hits}) >= 2:
            out += [f"xchk {kind}: [{uid}] {short(snt, 150)}" for uid, snt in hits[:per_kind]]
    return out


def write_digest(case, mat, units, secs, cues, abbrs, chunks, warnings, work):
    lines = []
    instr = case.get("task_instruction") or case.get("instruction") or case.get("task") or ""
    lines.append(f"# Digest for case {case.get('case_id')}  (anchor ids are exact; quote text verbatim from them)")
    lines.append(f"Instruction: {short(str(instr), 900)}")
    lines.append(f"output_contract keys: {', '.join((case.get('output_contract') or {}).keys())}")
    lines.append(f"Primary material: {mat['file']} ({mat['kind']}, {len(units)} units, "
                 f"{sum(len(u['text']) for u in units)} chars); also: {', '.join(mat['secondary']) or '-'}")
    meta = mat.get("metadata") or {}
    if meta:
        lines.append("Paper metadata (from the material/case files; cite as 'metadata' in notes): " +
                     "; ".join(f"{k}: {short(str(v), 160)}" for k, v in meta.items()))
    if warnings:
        lines.append("Warnings: " + " | ".join(short(w, 160) for w in warnings[:6]))
    lines.append("\n## Section map (paper's own order; write one section note per row except back_matter/front_matter)")
    lines.append("sec | title | role | ids | units | chars | pages")
    for s in secs:
        lines.append(f"{s['sec_id']} | {short(s['title'] or '(untitled)', 60)} | {s['role']} | {s['first']}..{s['last']} | "
                     f"{len(s['ids'])} | {s['chars']} | {s['pages']}")
    if any(s["source"] == "inferred" for s in secs):
        lines.append("NOTE: the material has NO section labels; the map above is a COARSE GUESS from cues. While reading, "
                     "note where each real part starts; then you MUST write `section_outline` [{title, role, first, last}] "
                     "in notes_sections.json (finer, in paper order) and key the section notes to it as S01, S02, ...")
    caps = [u for u in units if re.match(r"(fig|table|caption)", (u.get("kind") or ""), re.I)
            or re.match(r"^(fig(ure)?\.?|table)\s*\d", u["text"], re.I)]
    if caps:
        lines.append("\n## Figures/tables (captions)")
        for u in caps[:20]:
            lines.append(f"[{u['id']}] {short(u['text'], 110)}")
    if abbrs:
        lines.append("\n## Abbreviations defined in the text (abbr = long form @ first id, uses)")
        lines.append("; ".join(f"{a['abbr']} = {short(a['long'], 50)} @{a['first_id']} x{a['count']}" for a in abbrs[:30]))
    xc = cross_checks(units)
    if xc:
        lines.append("\n## Cross-check: the same kind of fact stated in several places (compare them; list disagreements "
                     "in `conflicts` with both ids)")
        lines += xc
    gaps = C.material_gaps(units)
    if gaps:
        lines.append("\n## Material gaps (unit announces a list/steps that are ABSENT from the material; finalize reports "
                     "them; never fill them in, and do not describe the missing items)")
        lines += [f"gap [{uid}] ...{short(t, 80)}" for uid, t in gaps]
    lines.append("\n## Cue sentences (machine-found candidates, not a summary; verify in the chunks)")
    for k, n in (("aim", 4), ("data", 4), ("condition", 4), ("limitation", 6), ("conclusion", 4)):
        for uid, s in cues.get(k, [])[:n]:
            lines.append(f"{k}: [{uid}] {short(s, 170)}")
    lines.append("\n## Reading chunks (read ALL of them, in order; each < 8 KB)")
    for i, c in enumerate(chunks, 1):
        lines.append(f"chunk_{i:02d}.md: {c['first']} .. {c['last']} ({c['chars']} chars)")
    txt = "\n".join(lines)
    while len(txt) > 7400:  # tool output over 8192 chars may be cut: trim cue lines, then captions
        cut = next((i for i in range(len(lines) - 1, -1, -1) if re.match(r"^(aim|data|condition|limitation|conclusion): ",
                                                                           lines[i])), None)
        if cut is None:
            cut = next((i for i in range(len(lines) - 1, -1, -1) if re.match(r"^\[[^\]]+\] ", lines[i])), None)
        if cut is None:
            break
        lines.pop(cut)
        txt = "\n".join(lines)
    Path(work, "digest.md").write_text(txt + "\n", encoding="utf-8")
    return txt


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--chunk-chars", type=int, default=7000)
    a = ap.parse_args()
    t0 = time.time()
    os.makedirs(a.work, exist_ok=True)
    os.makedirs(a.out, exist_ok=True)
    warnings = []
    case_path = find_case(a.input)
    case = {}
    if case_path:
        try:
            case = L.load_json(case_path)
        except Exception as e:
            warnings.append(f"case.json unreadable: {e}")
    else:
        warnings.append("case.json not found")
    if not isinstance(case, dict):
        case = {"case_id": None, "items": case}
    mat, units, refs, inventory, pdf_units = load_material(a.input, case, case_path, warnings)
    prep = {"case_id": case.get("case_id"), "case_path": str(case_path) if case_path else None,
            "instruction": case.get("task_instruction") or case.get("instruction"),
            "output_contract": case.get("output_contract") or {}, "inventory": inventory, "warnings": warnings,
            "material": mat, "t0": t0}
    if not units:
        prep["input_state"] = "no_text" if mat else "no_material"
        units, secs, chunks = [], [], []
    else:
        secs = L.build_sections(units)
        chunks = write_chunks(units, secs, a.work, a.chunk_chars)
        prep["input_state"] = "ok"
        prep["material_gaps"] = C.material_gaps(units)
    cues = L.cue_hits(units) if units else {}
    abbrs = L.abbreviations(units) if units else []
    json.dump(units, open(Path(a.work, "units.json"), "w"), ensure_ascii=False)
    json.dump(refs, open(Path(a.work, "refs.json"), "w"), ensure_ascii=False)
    json.dump(secs, open(Path(a.work, "sections.json"), "w"), ensure_ascii=False, indent=1)
    json.dump({"cues": cues, "abbreviations": abbrs}, open(Path(a.work, "cues.json"), "w"), ensure_ascii=False)
    prep["chunks"] = chunks
    json.dump(prep, open(Path(a.work, "prep.json"), "w"), ensure_ascii=False, indent=1)
    tpl_src = Path(os.path.dirname(os.path.abspath(__file__))).parent / "templates" / "notes.template.json"
    if tpl_src.is_file():
        Path(a.work, "notes.template.json").write_text(tpl_src.read_text(encoding="utf-8"), encoding="utf-8")
    digest = write_digest(case, mat or {"file": "-", "kind": "-", "secondary": []}, units, secs, cues, abbrs,
                          chunks, warnings, a.work) if units else ""
    # extractive fallback deliverable (valid result.json from call 1)
    import notes_finalize as F
    try:
        F.run(a.work, a.out, draft=True, quiet=True)
        fb = "fallback deliverable written (status partial, extractive)"
    except Exception as e:
        fb = f"fallback FAILED: {type(e).__name__}: {e}"
    print(f"case_id={case.get('case_id')} material={mat and mat['file']} kind={mat and mat['kind']} units={len(units)} "
          f"sections={len(secs)} chunks={len(chunks)} refs={len(refs)} input_state={prep['input_state']}")
    for w in warnings[:8]:
        print("WARN", short(w, 200))
    print(fb)
    print(f"NEXT: cat {a.work}/digest.md, then cat each {a.work}/chunks/chunk_NN.md "
          f"({len(chunks)} files), then write notes JSON (see SKILL.md). elapsed {time.time() - t0:.1f}s")
    if not units:
        print("NO TEXT UNITS: see warnings; finalize will report input_error/insufficient_evidence honestly.")
    _ = digest


if __name__ == "__main__":
    main()
