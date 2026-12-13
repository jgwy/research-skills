#!/usr/bin/env python3
"""Step 1 of the context-judgment workflow: read a case and its Word manuscript, resolve every candidate.

Usage:
  python3 extract_candidates.py /input/case.json --work /app/work --out /app/output
  python3 extract_candidates.py manuscript.docx --work DIR --out DIR        (no case.json)
Options: --ids X01-1,X01-2 (override the candidate list)   --genre TEXT   --context N (neighbour paragraphs, default 1)

Writes (stdlib only, Python 3.8+):
  WORK/manuscript.md     whole document, numbered paragraphs [P12], table cells [T2 r3c1], candidates marked
                         ⟦X01-3: text⟧, comments listed under their paragraph. Read this once, in full.
  WORK/candidates.json   per candidate: id, marked text, comment, script trigger, paragraph(s), neighbours,
                         section, cross-reference paragraphs; author requirements; groups; input hashes.
  WORK/decisions_template.json   one row per candidate to fill in (then run finalize.py).
  OUT/result.json        contract-complete placeholder (status "partial") so a deliverable exists from minute one.
"""
import argparse
import hashlib
import json
import re
import sys
import time
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

VERSION = "5.0"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
ID_RE = re.compile(r"(?<![A-Za-z0-9])([A-Z]\d{2}-\d{1,3}|P\d{2}-\d{1,3})(?![0-9])")
HL_SKIP = {None, "", "none", "auto"}


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_xml(z, name):
    try:
        return ET.fromstring(z.read(name))
    except KeyError:
        return None


def comment_texts(z):
    root = load_xml(z, "word/comments.xml")
    out = {}
    if root is None:
        return out
    for c in root.iter(W + "comment"):
        txt = "".join(t.text or "" for t in c.iter(W + "t"))
        out[c.get(W + "id")] = {"text": txt.strip(), "author": c.get(W + "author")}
    return out


class Para:
    def __init__(self, n, loc, style):
        self.n, self.loc, self.style = n, loc, style
        self.text = ""
        self.highlights = []   # [start, end, color]
        self.comments = {}     # comment id -> [start, end]
        self.bookmarks = []


def walk_paragraph(p, para, open_comments):
    def add(text, color):
        if not text:
            return
        s = len(para.text)
        para.text += text
        e = len(para.text)
        for cid in open_comments:
            para.comments.setdefault(cid, [s, s])[1] = e
        if color not in HL_SKIP:
            if para.highlights and para.highlights[-1][1] == s and para.highlights[-1][2] == color:
                para.highlights[-1][1] = e
            else:
                para.highlights.append([s, e, color])

    def run_color(r):
        rpr = r.find(W + "rPr")
        if rpr is None:
            return None
        h = rpr.find(W + "highlight")
        if h is not None:
            return h.get(W + "val")
        shd = rpr.find(W + "shd")
        if shd is not None and (shd.get(W + "fill") or "").upper() in ("FFFF00", "FFFF99", "FFF200"):
            return "yellow-shading"
        return None

    def rec(node):
        tag = node.tag
        if tag in (W + "pPr", W + "del", W + "moveFrom", W + "instrText"):
            return
        if tag == W + "commentRangeStart":
            cid = node.get(W + "id")
            open_comments.add(cid)
            para.comments.setdefault(cid, [len(para.text), len(para.text)])
            return
        if tag == W + "commentRangeEnd":
            open_comments.discard(node.get(W + "id"))
            return
        if tag == W + "commentReference":
            para.comments.setdefault(node.get(W + "id"), [len(para.text), len(para.text)])
            return
        if tag == W + "bookmarkStart":
            para.bookmarks.append([node.get(W + "name"), len(para.text)])
            return
        if tag == W + "r":
            color = run_color(node)
            for ch in node:
                if ch.tag == W + "t":
                    add(ch.text or "", color)
                elif ch.tag == W + "tab":
                    add("\t", color)
                elif ch.tag in (W + "br", W + "cr"):
                    add("\n", color)
            return
        for ch in node:
            rec(ch)

    for ch in p:
        rec(ch)


def read_docx(path):
    with zipfile.ZipFile(path) as z:
        doc = load_xml(z, "word/document.xml")
        comments = comment_texts(z)
    body = doc.find(W + "body")
    paras, open_comments = [], set()
    tables = []

    def style_of(p):
        ppr = p.find(W + "pPr")
        if ppr is not None and ppr.find(W + "pStyle") is not None:
            return ppr.find(W + "pStyle").get(W + "val")
        return None

    tcount = 0
    for el in body:
        if el.tag == W + "p":
            para = Para(len(paras) + 1, f"P{len(paras) + 1}", style_of(el))
            walk_paragraph(el, para, open_comments)
            paras.append(para)
        elif el.tag == W + "tbl":
            tcount += 1
            rows = []
            for ri, tr in enumerate(el.iter(W + "tr"), 1):
                row = []
                for ci, tc in enumerate(tr.findall(W + "tc"), 1):
                    cell_text = []
                    for p in tc.iter(W + "p"):
                        para = Para(len(paras) + 1, f"T{tcount} r{ri}c{ci}", "table")
                        walk_paragraph(p, para, open_comments)
                        paras.append(para)
                        cell_text.append(para.text)
                    row.append("\n".join(cell_text).strip())
                rows.append(row)
            tables.append({"table": tcount, "rows": rows, "first_para": len(paras)})
    return paras, comments, tables


def find_case(arg):
    p = Path(arg)
    case, base = {}, p.parent
    if p.suffix.lower() == ".json":
        case = json.loads(p.read_text(encoding="utf-8"))
        mat = case.get("material") or {}
        cands = []
        for key in ("path", "filename"):
            if mat.get(key):
                cands += [base / mat[key], base / "materials" / Path(mat[key]).name]
        cands += sorted(base.rglob("*.docx"))
        docx = next((c for c in cands if c.is_file()), None)
    else:
        docx = p
    return case, docx


def heading_for(paras, idx):
    for q in range(idx, -1, -1):
        st = (paras[q].style or "").lower()
        if st.startswith("heading") or st.startswith("title") or re.match(r"^\s*([一二三四五六七八九十]+、|\d+(\.\d+)*\s)", paras[q].text or "") and len(paras[q].text) < 40:
            return paras[q].text.strip()
    return ""


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input", help="case.json / input.json or a .docx")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--ids", default="", help="comma-separated candidate ids (overrides discovery)")
    ap.add_argument("--genre", default="")
    ap.add_argument("--context", type=int, default=1)
    a = ap.parse_args()
    t0 = time.time()
    work, out = Path(a.work), Path(a.out)
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    case, docx = find_case(a.input)
    exceptions = []
    if not docx or not Path(docx).is_file():
        exceptions.append("Word manuscript not found next to the case file")
        print("ERROR: no .docx found; report status unable_to_determine and name the missing file", file=sys.stderr)
        paras, comments, tables = [], {}, []
    else:
        paras, comments, tables = read_docx(docx)
    case_id = case.get("case_id") or ""
    groups = {g["id"]: g for g in case.get("candidate_groups", []) if g.get("id")}

    # 1. candidate ids: explicit > candidate table > comments > groups > inline tokens
    table_rows = {}
    for t in tables:
        for row in t["rows"]:
            if row and ID_RE.fullmatch(row[0].strip()):
                table_rows[row[0].strip()] = {"table": t["table"], "cells": row, "header": t["rows"][0]}
    comment_ids = {}
    for cid, c in comments.items():
        found = sorted(set(ID_RE.findall(c["text"])))
        if len(found) == 1:   # a comment naming several ids (e.g. a scope note) is not an anchor
            comment_ids.setdefault(found[0], []).append(cid)
    manifest_ids=case.get("candidate_ids") or []
    if a.ids:
        ids = [x.strip() for x in a.ids.split(",") if x.strip()]
    elif manifest_ids and all(isinstance(k,str) for k in manifest_ids):
        ids=list(dict.fromkeys(manifest_ids))
    else:
        ids = list(table_rows) or []
        for x in (list(comment_ids) if not table_rows else []) + list(groups):
            if x not in ids:
                ids.append(x)
        if case_id:
            ids = [x for x in ids if x.startswith(case_id + "-")] or ids

    def idkey(x):
        m = re.match(r"(.*?)(\d+)$", x)
        return (m.group(1), int(m.group(2))) if m else (x, 0)
    ids.sort(key=idkey)

    # 2. locate each candidate in the body (not in tables listing the candidates)
    body_paras = [p for p in paras if not p.loc.startswith("T")]
    by_comment = {}
    for p in paras:
        for cid, (s, e) in p.comments.items():
            by_comment.setdefault(cid, []).append((p, s, e))
    candidates = []
    used_hl = set()
    for cid_ in ids:
        rec = {"id": cid_, "marked_text": "", "locations": [], "comment": "", "script_trigger": "",
               "candidate_table_row": None, "group": None}
        if cid_ in table_rows:
            row = table_rows[cid_]
            rec["candidate_table_row"] = dict(zip(row["header"], row["cells"])) if len(row["header"]) == len(row["cells"]) else row["cells"]
            cols = [k for k, h in enumerate(row["header"]) if re.search(r"触发|类型|规则|特征|命中|trigger|rule", h, re.I)]
            rec["script_trigger"] = " | ".join(row["cells"][k] for k in cols if k < len(row["cells"])) or \
                " | ".join(row["cells"][1:])
        hits = []
        for k in comment_ids.get(cid_, []):
            rec["comment"] = (rec["comment"] + " / " if rec["comment"] else "") + comments[k]["text"]
            for (p, s, e) in by_comment.get(k, []):
                if p.loc.startswith("T") and p.text.strip() == cid_:
                    continue
                hits.append((p, s, e))
        if cid_ in groups:
            g = groups[cid_]
            rec["group"] = g
            anchor = g.get("paragraph_anchor", "")
            anchored=[p for p in body_paras if anchor and anchor in p.text]
            marked=[p for p,_,_ in hits if not p.loc.startswith("T")]
            if len(marked)==1:
                gp=marked[0]
                if anchored and gp not in anchored:
                    exceptions.append(f"{cid_}: the group comment and anchor disagree")
            elif len(anchored)==1:
                gp=anchored[0]
            else:
                matching=[p for p in anchored if all(any(p.text[s:e]==label for s,e,_ in p.highlights) for label in g.get("members",[]))]
                gp=matching[0] if len(matching)==1 else None
                if gp is None:
                    hits=[]
                    exceptions.append(f"{cid_}: group anchor ambiguous or absent")
            if gp is not None:
                members, pos = [], 0
                for mtxt in g.get("members", []):
                    i = gp.text.find(mtxt, pos)
                    if i >= 0:
                        members.append({"member": mtxt, "start": i, "end": i + len(mtxt)})
                        used_hl.add((gp.n, i))
                        pos = i + len(mtxt)
                    else:
                        members.append({"member": mtxt, "start": None, "end": None, "note": "not found"})
                if members:
                    hits=[(gp,m["start"],m["end"]) for m in members if m["start"] is not None]
                    if len(hits)!=len(members):
                        exceptions.append(f"{cid_}: incomplete group. Check the missing ordinal in the manuscript.")
                rec["group_members_found"] = members
        if not hits and rec["candidate_table_row"] and not rec["group"]:
            # excerpt fallback: match the first fragment of a table excerpt against highlighted body text
            cells = row["cells"][1:] if cid_ in table_rows else []
            for cell in cells:
                frag = re.split(r"…+|\.{3,}", cell.strip())[0].strip()
                if len(frag) < 2:
                    continue
                matches=[]
                highlighted=[]
                for p in body_paras:
                    for occurrence in re.finditer(re.escape(frag),p.text):
                        i=occurrence.start()
                        matches.append((p,i,i+len(frag)))
                        for start,end,_ in p.highlights:
                            if start<=i<end:
                                highlighted.append((p,start,end))
                choices=highlighted or matches
                if len(choices)==1:
                    hits=choices
                elif len(choices)>1:
                    rec["ambiguous_excerpt"]=frag
                if hits:
                    break
        if not hits:
            # inline id token fallback
            for p in body_paras:
                if re.search(re.escape(cid_) + r"(?![0-9])", p.text):
                    hits.append((p, 0, len(p.text)))
                    break
        for (p, s, e) in hits:
            used_hl.add((p.n, s))
            rec["locations"].append({"paragraph": p.n, "locator": p.loc, "start": s, "end": e,
                                     "highlights_in_paragraph": [p.text[h[0]:h[1]] for h in p.highlights]})
        if hits:
            p, s, e = hits[0]
            rec["marked_text"] = " / ".join(q.text[start:end] for q,start,end in hits if end>start)
            if rec.get("group"):
                rec["group_context"]=p.text
            idx = paras.index(p)
            rec["section"] = heading_for(paras, idx)
            rec["paragraph_text"] = p.text
            before = [q for q in paras[max(0, idx - a.context):idx]]
            after = [q for q in paras[idx + 1: idx + 1 + a.context]]
            rec["neighbours"] = [{"paragraph": q.n, "text": q.text} for q in before + after if q.text.strip()]
        else:
            rec["status"] = "not located in the manuscript; search manuscript.md by the candidate-table excerpt"
            exceptions.append(f"{cid_}: no anchor located")
        candidates.append(rec)

    # 3. cross-references: later/earlier paragraphs that point back (见…/第…部分/上述/该定义) or share a long term
    for rec in candidates:
        if not rec.get("locations"):
            continue
        pn = rec["locations"][0]["paragraph"]
        terms = set(re.findall(r"[一-鿿A-Za-z]{4,8}", rec.get("marked_text", "")))
        xs = []
        for p in body_paras:
            if abs(p.n - pn) <= a.context or not p.text.strip():
                continue
            shared = [t for t in terms if t in p.text]
            pointer = re.search(r"见[^。；]{0,12}(部分|节|表|图|研究内容|方法)|上述|前述|第[一二三四五六七八九十\d]+(类|部分|阶段|步)|该定义|这一界定", p.text)
            ordinal_link=bool(rec.get("group") and re.search(
                r"第[一二三四五六七八九十0-9]+(?:项|步|类|阶段|部分)|(?:first|second|third|fourth|fifth) (?:step|stage|item|criterion|condition|component)|(?:step|stage|item) [1-9]",p.text,re.I))
            if len(shared) >= 2 or (pointer and shared) or ordinal_link:
                xs.append({"paragraph": p.n, "shared_terms": shared[:6], "text": p.text[:300]})
        rec["cross_reference_candidates"] = xs[:4]

    unassigned = []
    for p in body_paras:
        for h in p.highlights:
            if (p.n, h[0]) not in used_hl and not any(
                    loc["paragraph"] == p.n and loc["start"] <= h[0] < max(loc["end"], loc["start"] + 1)
                    for r in candidates for loc in r["locations"]):
                unassigned.append({"paragraph": p.n, "text": p.text[h[0]:h[1]]})

    # 4. author requirements: first 2-column table whose rows are key/value
    requirements = []
    for t in tables:
        if t["rows"] and all(len(r) == 2 for r in t["rows"]) and not any(ID_RE.fullmatch(r[0].strip()) for r in t["rows"]):
            requirements = [{"key": r[0], "value": r[1]} for r in t["rows"]]
            break

    # 5. manuscript.md
    mark = {}
    for r in candidates:
        for loc in r["locations"]:
            mark.setdefault(loc["paragraph"], []).append((loc["start"], loc["end"], r["id"]))
    lines = [f"# Manuscript view ({Path(docx).name if docx else 'missing'}) — candidates marked ⟦ID: text⟧, other highlights ⟦hl: text⟧", ""]
    for p in paras:
        txt = p.text
        spans = sorted(mark.get(p.n, []), reverse=True)
        done = set()
        for s, e, cid_ in spans:
            if (s, e) in done:
                continue
            done.add((s, e))
            if e > s:
                txt = txt[:s] + f"⟦{cid_}: " + txt[s:e] + "⟧" + txt[e:]
        if p.n not in mark:
            for s, e, _c in sorted(p.highlights, reverse=True):
                txt = txt[:s] + "⟦hl: " + txt[s:e] + "⟧" + txt[e:]
        if not txt.strip():
            continue
        prefix = "##" if (p.style or "").lower().startswith("heading") else ""
        lines.append(f"{prefix}[{p.loc}] {txt}".strip())
        for cid, (s, e) in p.comments.items():
            if cid in comments and e >= s:
                lines.append(f"    (comment {cid} on \"{p.text[s:e][:40]}\": {comments[cid]['text']})")
    (work / "manuscript.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    in_sha = sha256(docx) if docx and Path(docx).is_file() else None
    declared = (case.get("material") or {}).get("sha256")
    packet = {
        "tool": f"extract_candidates.py {VERSION}", "case_id": case_id, "genre": a.genre or case.get("difficulty", ""),
        "input": {"case_file": str(a.input), "docx": str(docx) if docx else None, "sha256": in_sha,
                  "declared_sha256": declared, "sha256_match": (in_sha == declared) if declared and in_sha else None},
        "requirements": requirements, "candidate_ids": ids, "candidates": candidates,
        "paragraph_index": [{"paragraph":p.n,"locator":p.loc,"text":p.text} for p in paras],
        "unassigned_highlights": unassigned, "exceptions": exceptions,
        "counts": {"paragraphs": len(paras), "comments": len(comments), "candidates": len(ids)},
        "elapsed_s": round(time.time() - t0, 2),
    }
    (work / "candidates.json").write_text(json.dumps(packet, ensure_ascii=False, indent=1), encoding="utf-8")
    template = [{"id": r["id"], "observed_feature": "",
                 "trigger_vs_rule": "script trigger: " + (r.get("script_trigger") or "n/a") + (
                     "; group note: " + r["group"].get("reference_boundary", "") if r.get("group") else "") + " -> ",
                 "decision": "应修改 | 应保留", "function": "",
                 "evidence": [{"paragraph": (r["locations"][0]["paragraph"] if r["locations"] else None),
                               "quote": r.get("marked_text", "")[:60]}],
                 "direction": "", "protect": ""} for r in candidates]
    (work / "decisions_template.json").write_text(json.dumps(template, ensure_ascii=False, indent=1), encoding="utf-8")
    placeholder = {
        "case_id": case_id,
        "result": {"decisions": [{"id": r["id"], "decision": None, "note": "pending judgement"} for r in candidates]},
        "evidence": [{"id": r["id"], "locator": [l["locator"] for l in r["locations"]], "marked_text": r.get("marked_text", "")} for r in candidates],
        "status": "partial: candidates located, judgements pending",
        "uncertainties": exceptions,
    }
    res = out / "result.json"
    if not res.exists():
        res.write_text(json.dumps(placeholder, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"case {case_id or '?'}: {len(paras)} paragraphs, {len(comments)} comments, {len(ids)} candidates: {', '.join(ids)}")
    for r in candidates:
        loc = r["locations"][0]["locator"] if r["locations"] else "NOT FOUND"
        if r.get("group") and r.get("cross_reference_candidates"):
            print("  Navigation evidence to read:", ", ".join(f"P{v['paragraph']}" for v in r["cross_reference_candidates"]))
        print(f"  {r['id']:8s} [{loc}] {r.get('marked_text', '')[:50]!r}  trigger: {r['script_trigger'][:40]}")
    if unassigned:
        print(f"  unassigned highlights: {len(unassigned)} (see candidates.json; do not add them as candidates)")
    if declared and in_sha and in_sha != declared:
        print("  WARNING: Word sha256 differs from the declared value; record it in uncertainties")
    print(f"wrote {work/'manuscript.md'}, {work/'candidates.json'}, {work/'decisions_template.json'}, placeholder {res}")


if __name__ == "__main__":
    main()
