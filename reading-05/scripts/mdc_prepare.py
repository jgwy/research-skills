#!/usr/bin/env python3
"""Step 1 of multi-doc-compare: corpus inventory, paragraph anchors, per-document digests, draft deliverable.

python3 mdc_prepare.py [--input /input] [--work /app/work] [--out /app/output]

Reads case.json, the comparison work order (any *workorder*.json, or a case.json key containing "workorder") and
every corpus document (JSON paragraphs, PDF, Markdown/TXT, DOCX). Each document gets a document id (from the work
order, the file's own id field, or the file stem) and every paragraph a stable paragraph id (the source's own id when
present). Writes, under --work:
  corpus.json              document index (ids, files, titles, sizes, anchor scheme, relevance, duplicate flags)
  docs/<DOC>.units.json    every paragraph unit {id, text, section, page, kind}
  docs/<DOC>.digest.md     <= 7 KB reading digest (full text when the document is short)
  docs/<DOC>.full.md       every paragraph as "[pid] text" (grep target)
  workorder.json           the work order as found, plus workorder_digest.md (fields, dimensions, question)
  cells.template.json, synthesis.template.json   shapes to copy
and a contract-complete draft result.json under --out (status partial), so a deliverable exists from call one.
Prints a summary below 4 KB.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mdc_lib as L  # noqa: E402

SKIP = re.compile(r"(reference-anchors|anchors|whiteboard|answer|expected|truth|gold)", re.I)
DOC_ID_KEYS = ("source_document_id", "document_id", "doc_id", "source_id", "paper_id", "id", "key")
FILE_KEYS = ("file", "path", "filename", "file_name", "files", "source_file", "material", "location", "uri", "url")
STOP = set("""a an the of and or to in on for with by from at as is are was were be been this that these those it its
into than then which who whom whose what when where how why not no all any each per via vs using use used between
across within under over their there such may can should must will would could do does did done also only more most
less least other same study studies paper papers document documents report reported field fields value values
compare comparison comparable task tasks result results case data method methods condition conditions metric
metrics unit units""".split())
DEFAULT_TERMS = ["dataset", "sample", "accuracy", "f1", "auc", "rmse", "error", "removal", "adsorption", "capacity",
                 "efficiency", "degradation", "kinetic", "isotherm", "ph", "dose", "dosage", "concentration",
                 "temperature", "time", "budget", "baseline", "limitation", "conclude", "significant", "compared",
                 "outperform", "condition", "material", "catalyst", "pollutant", "dye", "metric", "split", "train",
                 "test", "n ="]
UNIT_RX = re.compile(r"\d\s*(%|mg\s*/\s*g|mmol\s*/\s*g|mg\s*/\s*l|mg\s*l-1|ppm|ppb|μg|ug|ng|mol|mm\b|nm\b|μm|"
                     r"°c|k\b|min\b|h\b|hours?|s\b|m2\s*/\s*g|m²|ev\b|mw|kw|gpu|epochs?|tokens?|params?|"
                     r"[kmb]\b|w\b|v\b|ma|hz|kg|g\s*/\s*l|l\s*/\s*mg|mg|ml|μl)", re.I)


COMPARATOR = re.compile(r"(compared (with|to)|versus|\bvs\.?\s|than\b|relative to|\bcontrol\b|baseline|\bbare\b|"
                        r"undoped|uncoated|unmodified|pristine|without|closed-book|reference (sample|material)|"
                        r"same conditions|\bover\b the|outperform|对照|相比)", re.I)
METHOD_CUE = re.compile(r"(prepared|synthesi[sz]ed|fabricated|purchased|obtained (from|commercially)|as received|"
                        r"deposited|calcin|anneal|pyrolys|activated (with|at)|fine-tuned|trained (on|with|for)|"
                        r"recruited|enrolled|assembled|we (use|used|adopt|apply|train)|was (used|performed|measured) "
                        r"(by|with|using)|were (cycled|tested|irradiated|measured|assembled))", re.I)
NOT_DONE = re.compile(r"\b(not|never) (been )?(assessed|measured|tested|examined|studied|determined|evaluated|"
                      r"investigated|identified|performed|reported|considered)|outside the scope|beyond the scope", re.I)
RESULT_VERB = re.compile(r"(improv|increas|decreas|reach|achiev|retain|remov|degrad|reduc|yield|gave|obtain|"
                         r"significan|higher|lower|faster|slower|exceed|drop|fell|rose|declin)", re.I)


def find_case(inp):
    for c in (Path(inp) / "case.json", Path("/input/case.json")):
        if c.is_file():
            return c
    hits = sorted(Path(inp).rglob("case*.json")) if Path(inp).is_dir() else []
    return hits[0] if hits else None


def find_workorder(inp, case):
    for p in sorted(Path(inp).rglob("*.json")) if Path(inp).is_dir() else []:
        if re.search(r"work[-_ ]?order", p.name, re.I):
            try:
                return L.load_json(p), str(p)
            except Exception:
                pass
    for k, v in (case or {}).items():
        if re.search(r"work[-_ ]?order", k, re.I) and isinstance(v, (dict, list)):
            return v, f"case.json:{k}"
    return None, None


def walk_dicts(o):
    if isinstance(o, dict):
        yield o
        for v in o.values():
            yield from walk_dicts(v)
    elif isinstance(o, list):
        for v in o:
            yield from walk_dicts(v)


def doc_map_from(obj):
    """{file basename -> doc id} and {doc id -> title} from any dict that pairs an id with a file name."""
    fmap, titles, order = {}, {}, []
    for d in walk_dicts(obj):
        did = next((str(d[k]) for k in DOC_ID_KEYS if isinstance(d.get(k), (str, int)) and str(d[k]).strip()), None)
        if not did:
            continue
        files = []
        for k in FILE_KEYS:
            v = d.get(k)
            if isinstance(v, str):
                files.append(v)
            elif isinstance(v, list):
                files += [x for x in v if isinstance(x, str)]
        files = [f for f in files if re.search(r"\.(json|pdf|md|txt|docx|markdown|tex|html|xml)$", f, re.I)]
        if files:
            for f in files:
                fmap[f.split("/")[-1]] = did
            if did not in order:
                order.append(did)
            t = d.get("title") or d.get("name")
            if isinstance(t, str):
                titles[did] = t
    return fmap, titles, order


def wo_digest(wo):
    """Best-effort extraction of question, requested fields and comparability dimensions."""
    out = {"question": [], "fields": [], "dimensions": [], "documents": [], "other_lists": []}

    def rec(o, key):
        if isinstance(o, dict):
            for k, v in o.items():
                rec(v, k)
        elif isinstance(o, list):
            kl = (key or "").lower()
            items = []
            for x in o:
                if isinstance(x, str):
                    items.append(x)
                elif isinstance(x, dict):
                    fid = next((str(x[k]) for k in ("field_id", "field", "id", "name", "key", "dimension",
                                                     "source_document_id", "document_id") if isinstance(x.get(k), (str, int))), None)
                    desc = next((str(x[k]) for k in ("definition", "description", "rule", "desc", "label", "title",
                                                      "question") if isinstance(x.get(k), str)), "")
                    if fid:
                        items.append(f"{fid}: {desc}"[:200] if desc else fid)
            if not items:
                for x in o:
                    rec(x, key)
                return
            if re.search(r"(document|corpus|paper|source)", kl):
                out["documents"] += items
            elif re.search(r"(field|column|attribute|variable|item|schema|extract)", kl):
                out["fields"] += items
            elif re.search(r"(compar|dimension|align|check|axis|axes|condition)", kl):
                out["dimensions"] += items
            else:
                out["other_lists"].append(f"{key}: " + "; ".join(items)[:400])
            for x in o:
                if isinstance(x, dict):
                    rec(x, key)
        elif isinstance(o, str):
            kl = (key or "").lower()
            if re.search(r"(question|topic|objective|task|goal|instruction|scope|purpose)", kl) and len(o) > 15:
                out["question"].append(f"{key}: {o}"[:600])
    rec(wo, None)
    return out


def terms_of(texts):
    terms = {}
    for t in texts:
        for w in re.findall(r"[A-Za-z][A-Za-z0-9\-]{2,}|[一-鿿]{2,6}", t or ""):
            w = w.lower()
            if w not in STOP and not re.fullmatch(r"(d|doc|p|c)\d+", w):
                terms[w] = terms.get(w, 0) + 1
    return [w for w, _ in sorted(terms.items(), key=lambda x: -x[1])][:60]


def load_file(f, rel, warnings):
    ext = f.suffix.lower()
    if ext == ".json":
        u, r = L.units_from_json(L.load_json(f), rel)
        return "json", u, r, {}
    if ext == ".pdf":
        u, r, info = L.units_from_pdf(str(f), rel, warnings)
        return "pdf", u, r, info
    if ext in (".md", ".txt", ".tex", ".markdown"):
        u, r = L.units_from_text(f, rel)
        return "text", u, r, {}
    if ext == ".docx":
        u, r = L.units_from_docx(f, rel)
        return "docx", u, r, {}
    if ext in (".html", ".htm", ".xml"):
        txt = re.sub(r"<[^>]+>", "\n\n", L.read_text_file(f))
        tmp = Path("/tmp") / (f.stem + ".mdc.txt")
        tmp.write_text(txt, encoding="utf-8")
        u, r = L.units_from_text(tmp, rel)
        return "text", u, r, {}
    return None, [], [], {}


def shingles(text, n=5):
    w = re.findall(r"\w+", L.norm(text))[:3000]
    return {" ".join(w[i:i + n]) for i in range(max(0, len(w) - n + 1))}


def trim_around(text, terms, limit):
    if len(text) <= limit:
        return text
    tl = text.lower()
    pos = [tl.find(t) for t in terms if tl.find(t) >= 0]
    m = UNIT_RX.search(text)
    if m:
        pos.append(m.start())
    c = min(pos) if pos else 0
    a = max(0, c - limit // 3)
    b = min(len(text), a + limit)
    return ("... " if a else "") + text[a:b] + (" ..." if b < len(text) else "")


def make_digest(doc, units, terms, budget=6800):
    head = (f"# {doc['doc_id']} | {doc.get('title') or '(title not found)'}\n"
            f"files: {', '.join(doc['files'])} | {len(units)} units | anchors: {doc['anchor_scheme']}"
            f"{' | pages ' + str(doc['pages']) if doc.get('pages') else ''}\n"
            "Line format: [paragraph_id|page|section] text. Cite paragraph_id exactly as shown.\n\n")
    body_units = [u for u in units if u["kind"] != "heading"]
    full = sum(len(u["text"]) + 30 for u in body_units)

    def line(u, lim):
        loc = u["id"] + (f"|p.{u['page']}" if u.get("page") else "") + (f"|{u['section'][:28]}" if u.get("section") else "")
        return f"[{loc}] {trim_around(u['text'], terms, lim)}\n"
    if full + len(head) <= budget:
        return head + "(complete text)\n" + "".join(line(u, 10 ** 6) for u in body_units), True
    stems = sorted({t[:6] for t in terms if len(t) >= 4})
    sents = []
    for i, u in enumerate(body_units):
        sec = (u.get("section") or "").lower()
        if re.search(r"refer|acknowledg|funding|bibliograph", sec):
            continue
        for k, snt in enumerate(L.sentences(u["text"]) or [u["text"]]):
            t = snt.lower()
            sc = 3 * min(3, sum(1 for st in stems if st in t))
            sc += 4 if COMPARATOR.search(snt) else 0
            sc += 2 if RESULT_VERB.search(snt) else 0
            sc += 2 if UNIT_RX.search(snt) else 0
            sc += 3 if re.search(r"abstract|summary|result|conclu|discussion|摘要|结果|结论", sec) or i < 2 else 0
            sc += 3 if (L.CUE_RE["limitation"].search(snt) or L.CUE_RE["conclusion"].search(snt) or NOT_DONE.search(snt)) else 0
            sc += 2 if u["kind"] in ("caption", "table") else 0
            sc += (8 if re.search(r"method|experiment|material|setup|procedure|方法|实验", sec) else 5) if METHOD_CUE.search(snt) else 0
            sents.append((sc, i, k, snt))
    keep, used = {}, len(head) + 200
    for sc, i, k, snt in sorted(sents, key=lambda x: (-x[0], x[1], x[2])):
        if sc < 4:
            break
        add = len(snt) + (40 if i not in keep else 1)
        if used + add > budget:
            continue
        keep.setdefault(i, []).append((k, snt[:600]))
        used += add
    n_s = sum(len(v) for v in keep.values())
    txt = head + (f"(key sentences: {n_s} of {len(sents)} sentences from {len(keep)} of {len(body_units)} paragraphs; "
                  "'...' marks omitted sentences; read whole paragraphs with mdc_find.py --show, search with mdc_find.py)\n")
    for i in sorted(keep):
        u = body_units[i]
        loc = u["id"] + (f"|p.{u['page']}" if u.get("page") else "") + (f"|{u['section'][:28]}" if u.get("section") else "")
        parts, last = [], -1
        for k, snt in sorted(keep[i]):
            parts.append(("... " if k != last + 1 else "") + snt)
            last = k
        txt += f"[{loc}] " + " ".join(parts) + "\n"
    return txt, False


UNIT_RE = r"(%|[A-Za-z\u00b5\u03bc\u00b0][A-Za-z\u00b5\u03bc\u00b0/]*(?:-1)?)"
PAIR_RE = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*" + UNIT_RE + r"?[^\d.;]{0,40}?\b(?:to|and|versus|vs\.?|compared with)\s+(\d+(?:\.\d+)?)\s*" + UNIT_RE)
DELTA_RE = re.compile(r"\b(?:by|difference(?: of)?|change of)\s+(\d+(?:\.\d+)?)\s*" + UNIT_RE)


def _tol(*xs):
    t = 0.0
    for x in xs:
        dec = len(x.split(".")[1]) if "." in x else 0
        t += 0.5 * 10 ** (-dec)
    return t


def arithmetic_checks(doc_id, units, limit=4):
    """Stated differences ('by 12 mg') vs value pairs ('40 mg ... and 54 mg') in the same document: a difference
    that is close to, but outside rounding of, the stated one is printed as a tension to verify (never a verdict)."""
    pairs, deltas, out = [], [], []
    for u in units:
        t = u.get("text") or ""
        for m in PAIR_RE.finditer(t):
            a, ua, b, ub = m.group(1), m.group(2), m.group(3), m.group(4)
            if ua and ua.lower() != ub.lower():
                continue
            pairs.append((a, b, ub.lower(), u["id"]))
        for m in DELTA_RE.finditer(t):
            deltas.append((m.group(1), m.group(2).lower(), u["id"]))
    seen = set()
    for z, uz, pz in deltas:
        for a, b, ub, pp in pairs:
            if ub != uz:
                continue
            d = abs(float(b) - float(a))
            zz = float(z)
            if zz <= 0 or abs(d - zz) <= _tol(z, a, b) + 1e-9 or not (0.5 * zz <= d <= 1.5 * zz):
                continue
            key = (z, a, b)
            if key in seen:
                continue
            seen.add(key)
            out.append(f"{doc_id}: stated difference {z} {uz} ({pz}) vs {a} -> {b} {ub} ({pp}) = {d:g} {ub} - verify; "
                       "if both refer to the same comparison it is conflict_within_doc")
            if len(out) >= limit:
                return out
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    a = ap.parse_args()
    inp, work, out = Path(a.input), Path(a.work), Path(a.out)
    (work / "docs").mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    warnings = []
    case_path = find_case(inp)
    case = L.load_json(case_path) if case_path else {}
    if not case_path:
        warnings.append("case.json not found")
    wo, wo_src = find_workorder(inp, case)
    if wo is None:
        warnings.append("no comparison work order found (*workorder*.json); fields come from case.json/task only")
    (work / "workorder.json").write_text(json.dumps({"source": wo_src, "workorder": wo}, ensure_ascii=False, indent=1))
    fmap, titles, order = doc_map_from(wo or {})
    f2, t2, o2 = doc_map_from({k: v for k, v in case.items() if k != "output_contract"})
    for k, v in f2.items():
        fmap.setdefault(k, v)
    for k, v in t2.items():
        titles.setdefault(k, v)
    order += [x for x in o2 if x not in order]

    files = []
    for p in sorted(inp.rglob("*")) if inp.is_dir() else []:
        if not p.is_file() or p.name == "task.md" or (case_path and p.resolve() == case_path.resolve()):
            continue
        if re.search(r"work[-_ ]?order", p.name, re.I) or SKIP.search(p.name):
            continue
        files.append(p)
    groups, inventory = {}, []
    for f in files:
        rel = str(f.relative_to(inp))
        rec = {"file": rel, "bytes": f.stat().st_size, "sha256": L.sha256(f)[:16]}
        try:
            kind, units, refs, info = load_file(f, rel, warnings)
        except Exception as e:
            kind, units, refs, info = None, [], [], {}
            rec["error"] = f"{type(e).__name__}: {e}"[:200]
            warnings.append(f"{rel}: could not be parsed ({rec['error']}) -> record as extraction_failed")
        rec.update(kind=kind, units=len(units), **{k: v for k, v in info.items() if k in ("pages", "ocr", "encrypted")})
        inventory.append(rec)
        if kind is None and "error" not in rec:
            continue
        if kind == "json" and len(units) < 2:
            rec["note"] = "metadata/manifest JSON, not a document"
            continue
        did = fmap.get(f.name)
        if kind == "json":
            try:
                obj = L.load_json(f)
                if isinstance(obj, dict):
                    did = did or next((str(obj[k]) for k in DOC_ID_KEYS[:5] if isinstance(obj.get(k), (str, int))), None)
                    if isinstance(obj.get("title"), str) and not titles.get(did):
                        titles[did] = obj["title"]
            except Exception:
                pass
        if not did:
            stem = re.sub(r"[-_.](full|text|paper|main|material|paragraphs?|v\d+)$", "", f.stem, flags=re.I)
            did = next((v for k, v in fmap.items() if Path(k).stem == f.stem), None) or stem
        rec["doc_id"] = did
        groups.setdefault(did, []).append((kind, rel, units, refs, info, rec))

    rank = {"json": 0, "docx": 1, "text": 2, "pdf": 3, None: 9}
    docs, all_units = [], {}
    for did, cands in groups.items():
        cands.sort(key=lambda c: (rank[c[0]], -sum(len(x["text"]) for x in c[2])))
        best = cands[0]
        pdfs = [c for c in cands if c[0] == "pdf" and c[2] and c is not best]
        units = best[2]
        for u in units:
            u["doc"] = did
        if pdfs and best[0] != "pdf":
            L.map_pages(units, pdfs[0][2])
        scheme = {"json": "source paragraph ids", "pdf": "p<page>.<block>", "docx": "para<n>"}.get(best[0])
        if best[0] == "text":
            scheme = "source markers" if units and not any(u["id"].startswith("L") for u in units if u["kind"] != "heading") else "L<line>"
        title = titles.get(did)
        if not title:
            h = [u["text"] for u in units[:3] if 12 < len(u["text"]) < 220 and not re.match(
                r"^\s*(abstract|摘要|summary|\d+\.?\s|introduction)", u["text"], re.I) and not u["text"].endswith(".")]
            title = h[0] if h else None
        chars = sum(len(u["text"]) for u in units)
        status = "parsed" if chars > 300 else ("extraction_failed" if chars == 0 else "very_short")
        doc = {"doc_id": did, "title": title, "files": [c[1] for c in cands], "primary_file": best[1],
               "kind": best[0], "anchor_scheme": scheme, "paragraphs": len(units), "chars": chars,
               "pages": best[4].get("pages") or (pdfs[0][4].get("pages") if pdfs else None), "parse_status": status}
        if best[4].get("ocr"):
            doc["parse_status"] = "ocr_text"
        docs.append(doc)
        all_units[did] = units
    if order:
        docs.sort(key=lambda d: (order.index(d["doc_id"]) if d["doc_id"] in order else 999, d["doc_id"]))
    else:
        docs.sort(key=lambda d: d["doc_id"])
    for did in order:
        if did not in groups:
            docs.append({"doc_id": did, "title": titles.get(did), "files": [], "paragraphs": 0, "chars": 0,
                         "parse_status": "missing", "anchor_scheme": None, "kind": None})
            warnings.append(f"work order lists {did} but no file for it was found -> material missing")

    wd = wo_digest(wo) if wo is not None else {"question": [], "fields": [], "dimensions": [], "documents": [], "other_lists": []}
    qtexts = wd["question"] + wd["fields"] + wd["dimensions"] + [str(case.get("task_instruction", ""))]
    terms = terms_of(qtexts)
    terms_all = terms + [t for t in DEFAULT_TERMS if t not in terms]
    # relevance and duplicates
    rel_scores = {}
    for d in docs:
        txt = " ".join(u["text"].lower() for u in all_units.get(d["doc_id"], []))
        rel_scores[d["doc_id"]] = sum(1 for t in terms[:30] if t in txt)
    med = sorted(rel_scores.values())[len(rel_scores) // 2] if rel_scores else 0
    for d in docs:
        d["topic_term_hits"] = rel_scores.get(d["doc_id"], 0)
        if med >= 4 and rel_scores.get(d["doc_id"], 0) < 0.4 * med:
            d["flag_offtopic"] = True
            warnings.append(f"{d['doc_id']}: few topic terms ({rel_scores[d['doc_id']]} vs median {med}) - check relevance")
    sh = {d["doc_id"]: shingles(" ".join(u["text"] for u in all_units.get(d["doc_id"], []))) for d in docs}
    ids = [d["doc_id"] for d in docs]
    for i in range(len(ids)):
        for j in range(i + 1, len(ids)):
            A, B = sh[ids[i]], sh[ids[j]]
            if A and B:
                jac = len(A & B) / max(1, min(len(A), len(B)))
                if jac > 0.5:
                    warnings.append(f"{ids[i]} and {ids[j]} share {jac:.0%} of their 5-word sequences - possibly versions of one "
                                    "study (count it once; compare versions explicitly)")
                    for d in docs:
                        if d["doc_id"] in (ids[i], ids[j]):
                            d.setdefault("flag_overlap_with", []).append(ids[j] if d["doc_id"] == ids[i] else ids[i])

    for d in docs:
        warnings.extend(arithmetic_checks(d["doc_id"], all_units.get(d["doc_id"], [])))
    for d in docs:
        units = all_units.get(d["doc_id"], [])
        (work / "docs" / f"{d['doc_id']}.units.json").write_text(json.dumps(units, ensure_ascii=False, indent=0))
        full = "".join(f"[{u['id']}{'|p.' + str(u['page']) if u.get('page') else ''}] {u['text']}\n" for u in units)
        (work / "docs" / f"{d['doc_id']}.full.md").write_text(full, encoding="utf-8")
        if units:
            dg, complete = make_digest(d, units, terms_all)
            d["digest_complete"] = complete
            (work / "docs" / f"{d['doc_id']}.digest.md").write_text(dg, encoding="utf-8")
    corpus = {"case_id": case.get("case_id"), "workorder_source": wo_src, "docs": docs, "inventory": inventory,
              "warnings": warnings, "search_terms": terms_all[:40], "workorder_digest": wd}
    (work / "corpus.json").write_text(json.dumps(corpus, ensure_ascii=False, indent=1))
    wo_txt = json.dumps(wo, ensure_ascii=False, separators=(",", ":")) if wo is not None else "(none)"
    (work / "workorder_digest.md").write_text(
        "# Work order\n" + wo_txt + "\n\n# Extracted\n" + json.dumps(wd, ensure_ascii=False, indent=1), encoding="utf-8")

    # templates
    sd = Path(__file__).resolve().parent.parent / "templates"
    for n in ("plan.template.json", "cells.template.json", "synthesis.template.json"):
        if (sd / n).is_file():
            (work / n).write_text((sd / n).read_text(encoding="utf-8"), encoding="utf-8")
    # draft output
    fin = Path(__file__).resolve().parent / "mdc_finalize.py"
    r = subprocess.run([sys.executable, str(fin), "--work", str(work), "--out", str(out), "--input", str(inp),
                        "--draft", "--quiet"], capture_output=True, text=True, timeout=50)
    draft = "draft result.json written" if r.returncode == 0 else f"draft FAILED: {r.stderr[-300:]}"

    # summary
    lines = [f"case_id={case.get('case_id')} | work order: {wo_src or 'NONE'} | {len(docs)} documents | {draft}"]
    lines.append("doc_id | parse | anchors | paras | chars | pages | title")
    for d in docs:
        flag = (" OFFTOPIC?" if d.get("flag_offtopic") else "") + (
            f" OVERLAP:{','.join(d['flag_overlap_with'])}" if d.get("flag_overlap_with") else "")
        lines.append(f"{d['doc_id']} | {d['parse_status']} | {d.get('anchor_scheme')} | {d['paragraphs']} | "
                     f"{d['chars']} | {d.get('pages') or '-'} | {(d.get('title') or '')[:70]}{flag}")
    lines.append("work order (compact): " + (wo_txt[:1800] + (" ...[see /app/work/workorder_digest.md]" if len(wo_txt) > 1800 else "")))
    if wd["fields"]:
        lines.append("requested fields: " + " ; ".join(wd["fields"])[:600])
    if wd["dimensions"]:
        lines.append("comparability dimensions: " + " ; ".join(wd["dimensions"])[:500])
    for w in warnings[:12]:
        lines.append("WARNING: " + w[:220])
    lines.append("next: cat /app/work/docs/<DOC>.digest.md (one per call), then mdc_find.py for missing fields")
    print("\n".join(lines)[:3900])


if __name__ == "__main__":
    main()
