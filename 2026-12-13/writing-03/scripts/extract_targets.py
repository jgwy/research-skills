#!/usr/bin/env python3
"""Step 1 of the faithful-rewrite skill: read the case and its Word manuscript, list every numbered target.

Usage:
    python3 extract_targets.py [/input/case.json | input.json | manuscript.docx] [--work /app/work] [--out /app/output]

Standard library only (zipfile + ElementTree). Reads body paragraphs, table cells, yellow/other highlights,
native Word comments (with the text they anchor), footnotes and tracked insertions (deletions are skipped).
Writes:
    WORK/targets.json        every target: id, location, full paragraph text, highlights, commissions, context,
                             protected tokens (numbers, citations, status/hedge words), author requirements
    WORK/edits_template.json one entry per target to fill in (step 2)
    OUT/result.json          contract-complete placeholder (status "partial") so a timeout never leaves nothing
and prints a compact brief to stdout. Exit code 0 even when targets are missing (the brief says so).
"""
import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from zipfile import BadZipFile, ZipFile
from xml.etree import ElementTree as ET

VERSION = "1.2.0"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
ID_RE = re.compile(r"(?<![A-Za-z0-9])E\s?(\d{1,2})(?!\d)")
LABEL_RE = re.compile(r"^\s*[\[【（(〔]?\s*E\s?(\d{1,2})\s*[\]】）)〕]?\s*[:：.、]?\s*")


# ---------------------------------------------------------------- protected tokens
NUM_RE = re.compile(r"[-−–+]?\d+(?:[.,]\d+)*(?:\s?[%％‰])?(?:×10[⁻\-−]?[⁰¹²³⁴⁵⁶⁷⁸⁹\d]+)?")
CITE_RE = re.compile(
    r"［[^［］]{1,30}］|\[[0-9][0-9,\-–— ]*\]|〔[^〔〕]{1,30}〕"
    r"|\((?:[A-Z][A-Za-zÀ-ſ'\-]+(?: et al\.)?(?:,? (?:&|and) [A-Z][A-Za-zÀ-ſ'\-]+)?,? (?:19|20)\d{2}[a-z]?(?:; )?)+\)"
    r"|[A-Z][A-Za-zÀ-ſ'\-]+(?: et al\.)?(?: (?:&|and) [A-Z][A-Za-zÀ-ſ'\-]+)? \((?:19|20)\d{2}[a-z]?\)")
STATUS_WORDS_ZH = ["拟", "计划", "预计", "预期", "待", "尚未", "未经", "未", "设计值", "建议", "暂", "初步", "可能", "或许",
                   "推测", "提示", "部分", "约", "不超过", "至少", "仅", "只", "无显著", "不显著", "构造", "示例", "假设",
                   "自述", "报告称", "认为", "表示"]
STATUS_WORDS_EN = ["plan", "will", "would", "propose", "intend", "expected", "pending", "not yet", "may", "might",
                   "could", "suggest", "appear", "likely", "possibly", "partly", "about", "approximately", "only",
                   "constructed", "illustrat", "hypothe", "said", "reported", "described", "according to", "not ",
                   "no ", "however", "whereas", "rather than"]


def protected_tokens(text):
    cites = [m.group(0) for m in CITE_RE.finditer(text)]
    codes = sorted(set(re.findall(r"\b[A-Z]{1,4}\s?\d{1,4}[A-Za-z]?\b", text)))
    stripped = CITE_RE.sub(" ", text)
    for c in codes:
        stripped = re.sub(r"\b" + re.escape(c) + r"\b", " ", stripped)
    nums = [m.group(0).strip() for m in NUM_RE.finditer(stripped) if re.search(r"\d", m.group(0))]
    low = text.lower()
    status = [w for w in STATUS_WORDS_ZH if w in text] + [w.strip() for w in STATUS_WORDS_EN if w in low]
    quotes = re.findall(r"[“\"]([^”\"]{2,80})[”\"]", text)
    return {"numbers": nums, "citations": cites, "status_words": status, "quoted": quotes, "codes": codes}


# ---------------------------------------------------------------- docx reading
def load_xml(z, name):
    try:
        return ET.fromstring(z.read(name))
    except KeyError:
        return None


def text_of(node):
    out = []
    for el in node.iter():
        if el.tag == W + "t" and el.text:
            out.append(el.text)
        elif el.tag == W + "tab":
            out.append("\t")
    return "".join(out)


def read_comments(z):
    root = load_xml(z, "word/comments.xml")
    res = {}
    if root is None:
        return res
    for c in root.findall(W + "comment"):
        paras = ["".join(t.text or "" for t in p.iter(W + "t")) for p in c.findall(".//" + W + "p")]
        res[c.get(W + "id")] = {"id": c.get(W + "id"), "author": c.get(W + "author"),
                                "text": "\n".join(x for x in paras if x).strip()}
    return res


def read_notes(z):
    notes = {}
    for kind in ("footnotes", "endnotes"):
        root = load_xml(z, f"word/{kind}.xml")
        if root is None:
            continue
        for n in root:
            nid = n.get(W + "id")
            t = text_of(n).strip()
            if t:
                notes[(kind[:-1], nid)] = t
    return notes


class Walker:
    def __init__(self, notes):
        self.paras = []
        self.open_comments = set()
        self.comment_spans = {}
        self.notes = notes

    def para(self, p, loc):
        pieces, hls, refs = [], [], []
        pos = 0
        pidx = len(self.paras)

        def add(s, color):
            nonlocal pos
            if not s:
                return
            for cid in self.open_comments:
                span = self.comment_spans.setdefault(cid, {"para": pidx, "text": ""})
                span["text"] += s
                span.setdefault("paras", set()).add(pidx)
            if color:
                if hls and hls[-1]["end"] == pos and hls[-1]["color"] == color:
                    hls[-1]["end"] = pos + len(s)
                else:
                    hls.append({"start": pos, "end": pos + len(s), "color": color})
            pieces.append(s)
            pos += len(s)

        def walk(node, color=None):
            tag = node.tag
            if tag in (W + "pPr", W + "del", W + "moveFrom", W + "instrText", W + "delText"):
                return
            if tag == W + "commentRangeStart":
                cid = node.get(W + "id")
                self.open_comments.add(cid)
                self.comment_spans.setdefault(cid, {"para": pidx, "text": ""}).setdefault("paras", set()).add(pidx)
                return
            if tag == W + "commentRangeEnd":
                self.open_comments.discard(node.get(W + "id"))
                return
            if tag == W + "commentReference":
                self.comment_spans.setdefault(node.get(W + "id"), {"para": pidx, "text": ""}).setdefault(
                    "paras", set()).add(pidx)
                return
            if tag in (W + "footnoteReference", W + "endnoteReference"):
                kind = "footnote" if tag == W + "footnoteReference" else "endnote"
                refs.append({"kind": kind, "id": node.get(W + "id"), "at": pos,
                             "note": self.notes.get((kind, node.get(W + "id")))})
                return
            if tag == W + "r":
                rpr = node.find(W + "rPr")
                if rpr is not None:
                    h = rpr.find(W + "highlight")
                    shd = rpr.find(W + "shd")
                    if h is not None and h.get(W + "val") not in (None, "none"):
                        color = h.get(W + "val")
                    elif shd is not None and (shd.get(W + "fill") or "").upper() in ("FFFF00", "FFFF66", "FFF200"):
                        color = "yellow"
            if tag == W + "t":
                add(node.text or "", color)
                return
            if tag == W + "tab":
                add("\t", color)
                return
            if tag in (W + "br", W + "cr"):
                add("\n", color)
                return
            for ch in node:
                walk(ch, color)

        walk(p)
        text = "".join(pieces)
        style = p.find(W + "pPr/" + W + "pStyle")
        for h in hls:
            h["text"] = text[h["start"]:h["end"]]
        self.paras.append({"index": pidx, "loc": loc, "style": style.get(W + "val") if style is not None else None,
                           "text": text, "highlights": hls, "notes": refs})

    def block(self, node, loc_prefix, tcount=[0]):
        for ch in node:
            if ch.tag == W + "p":
                self.para(ch, loc_prefix or "body")
            elif ch.tag == W + "tbl":
                tcount[0] += 1
                t = tcount[0]
                for ri, tr in enumerate(ch.findall(W + "tr"), 1):
                    for ci, tc in enumerate(tr.findall(W + "tc"), 1):
                        self.block(tc, f"table{t}.r{ri}c{ci}")
            elif ch.tag in (W + "sdt", W + "sdtContent", W + "customXml"):
                self.block(ch, loc_prefix)


def read_docx(path):
    with ZipFile(path) as z:
        comments = read_comments(z)
        notes = read_notes(z)
        body = load_xml(z, "word/document.xml").find(W + "body")
        w = Walker(notes)
        w.block(body, None)
    for cid, span in w.comment_spans.items():
        if cid in comments:
            comments[cid]["anchor_text"] = span.get("text", "")
            comments[cid]["paras"] = sorted(span.get("paras", {span["para"]}))
    return w.paras, comments


# ---------------------------------------------------------------- case resolution
def find_case(arg):
    p = Path(arg)
    if p.suffix.lower() == ".docx":
        return None, p
    try:
        case = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        case = None
    base = p.parent if p.parent.exists() else Path("/input")
    if case is None:
        found = sorted(base.rglob("*.docx")) if base.exists() else []
        return None, (found[0] if found else None)
    cands = []
    mat = case.get("material") or {}
    if isinstance(mat, dict) and mat.get("path"):
        cands += [base / mat["path"], base / "materials" / Path(mat["path"]).name, base / Path(mat["path"]).name]
    if isinstance(mat, dict) and mat.get("filename"):
        cands += [base / "materials" / mat["filename"], base / mat["filename"]]
    materials = case.get("materials") or []
    if isinstance(materials, dict): materials = list(materials.values())
    if isinstance(materials, str): materials = [materials]
    for m in materials:
        if isinstance(m, dict): m = m.get("path") or m.get("filename")
        if isinstance(m, str): cands.append(base / m)
    for c in cands:
        if c.is_file() and c.suffix.lower() == ".docx":
            return case, c
    found = sorted(base.rglob("*.docx"))
    if not found and Path("/input").exists():
        found = sorted(Path("/input").rglob("*.docx"))
    return case, (found[0] if found else None)


def read_common(case, case_path):
    out = {}
    if not case:
        return out
    base = Path(case_path).parent
    for key in ("common_task", "common_output", "instructions", "output_requirements"):
        v = case.get(key)
        if not v or not isinstance(v, str) or len(v)>200 or "\n" in v:
            continue
        for c in (base / v, base / "common" / Path(v).name, Path("/input/common") / Path(v).name):
            if c.is_file():
                out[key] = {"path": str(c), "text": c.read_text(encoding="utf-8")}
                break
    return out


# ---------------------------------------------------------------- targets
def locate_targets(paras, comments):
    labelled = {}
    for p in paras:
        m = LABEL_RE.match(p["text"])
        if m and not p["loc"].startswith("table"):
            labelled.setdefault(f"E{int(m.group(1)):02d}", p["index"])
    for p in paras:  # labels inside tables (targets in a table cell)
        m = LABEL_RE.match(p["text"])
        if m:
            labelled.setdefault(f"E{int(m.group(1)):02d}", p["index"])
    by_comment = {}
    for c in comments.values():
        m = ID_RE.match(c["text"].strip()) or ID_RE.search(c["text"][:12])
        if m and c.get("paras"):
            by_comment.setdefault(f"E{int(m.group(1)):02d}", []).append(c)
    ids = sorted(set(labelled) | set(by_comment), key=lambda s: int(s[1:]))
    targets = []
    for eid in ids:
        idx = labelled.get(eid)
        if idx is None:
            idx = by_comment[eid][0]["paras"][0]
        p = paras[idx]
        m = LABEL_RE.match(p["text"])
        label = m.group(0) if m and f"E{int(m.group(1)):02d}" == eid else ""
        body = p["text"][len(label):]
        coms = [c for c in comments.values() if idx in (c.get("paras") or [])]
        def ctx(i):
            return paras[i]["text"] if 0 <= i < len(paras) else ""
        targets.append({
            "id": eid, "paragraph_index": idx, "location": p["loc"], "label": label.strip(),
            "original": body.strip(),
            "highlights": [h["text"] for h in p["highlights"] if h["text"].strip() and h["text"].strip() != label.strip()],
            "commissions": [{"comment_id": c["id"], "author": c["author"], "text": c["text"],
                             "anchor": c.get("anchor_text", "")} for c in coms],
            "footnotes": p["notes"],
            "context_before": ctx(idx - 1), "context_after": ctx(idx + 1),
            "protected": protected_tokens(body),
            "language": "en" if len(re.findall(r"[A-Za-z]", body)) > 2 * len(re.findall(r"[一-鿿]", body)) else "zh",
        })
    return targets


def requirement_rows(paras, comments, targets):
    target_idx = {t["paragraph_index"] for t in targets}
    keys = ("要求", "范围", "锁定", "不得", "保留", "语言", "文体", "体裁", "交付", "说明", "提醒", "scope", "lock",
            "require", "do not", "must", "language", "genre")
    rows = []
    for p in paras:
        if p["index"] in target_idx:
            continue
        t = p["text"].strip()
        if not t:
            continue
        if p["loc"].startswith("table1") or any(k in t.lower() for k in keys) and len(t) < 400 and (
                p["loc"].startswith("table") or p["index"] < 12):
            rows.append({"loc": p["loc"], "text": t})
    general_comments = [c["text"] for c in comments.values()
                        if not ID_RE.search(c["text"][:12]) and not set(c.get("paras") or []) & target_idx]
    return rows[:40], general_comments


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("case", nargs="?", default="/input/case.json")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    a = ap.parse_args()
    case_arg = a.case
    if not Path(case_arg).exists():
        alts = [Path("/input/case.json"), Path("/input/input.json")]
        if Path("/input").exists():
            alts += sorted(Path("/input").rglob("input.json")) + sorted(Path("/input").rglob("case.json"))
        for alt in alts:
            if alt.exists():
                case_arg = str(alt)
                break
    work, out = Path(a.work), Path(a.out)
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    case, docx = find_case(case_arg)
    case_id = (case or {}).get("case_id") or (Path(docx).stem.split("_")[0] if docx else "unknown")
    problems = []
    paras, comments, targets, reqs, gcom = [], {}, [], [], []
    if docx is None:
        problems.append("Word manuscript not found next to the case file or under /input.")
    else:
        try:
            paras, comments = read_docx(docx)
        except (BadZipFile, KeyError, ET.ParseError) as e:
            problems.append(f"Word manuscript unreadable: {e}")
    if paras:
        targets = locate_targets(paras, comments)
        reqs, gcom = requirement_rows(paras, comments, targets)
        if not targets:
            problems.append("No numbered targets (E01...) found in paragraphs or comments.")
        nums = [int(t["id"][1:]) for t in targets]
        if nums and nums != list(range(1, max(nums) + 1)):
            problems.append(f"Target numbering has gaps: {[t['id'] for t in targets]}")
    declared = ((case or {}).get("material") or {}).get("sha256") if isinstance((case or {}).get("material"), dict) else None
    actual = sha256(docx) if docx else None
    if declared and actual and declared != actual:
        problems.append("SHA-256 of the Word file differs from the case declaration; record it, continue with the file supplied.")
    data = {
        "skill_version": VERSION, "case_id": case_id, "case_file": str(Path(case_arg).resolve()) if case else None,
        "case": case, "common": read_common(case, case_arg) if case else {},
        "docx": str(docx) if docx else None, "docx_sha256": actual, "declared_sha256": declared,
        "sha256_match": (declared == actual) if declared and actual else None,
        "paragraph_count": len(paras), "comment_count": len(comments),
        "requirements": reqs, "general_comments": gcom, "targets": targets, "problems": problems,
        "paragraphs": paras,
    }
    (work / "targets.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    template = {t["id"]: {"replacement": "", "kept_unchanged": False, "issue": "", "change": "",
                          "fidelity": [{"point": "", "original": "", "revised": ""}], "review_flag": ""}
                for t in targets}
    tpath = work / "edits.json"
    if not tpath.exists():
        tpath.write_text(json.dumps(template, ensure_ascii=False, indent=1), encoding="utf-8")
    placeholder = {
        "case_id": case_id,
        "result": {"passages": [{"id": t["id"], "replacement": t["original"], "status": "not_yet_rewritten"}
                                for t in targets]},
        "evidence": [{"id": t["id"], "location": f"{t['location']} paragraph {t['paragraph_index']}",
                      "source_quote": t["original"][:120]} for t in targets],
        "status": ({"code": "partial", "reason": "placeholder written at extraction; rewriting not finished"}
                   if targets else {"code": "unable_to_determine", "reason": "; ".join(problems) or "no targets"}),
        "uncertainties": problems,
    }
    rp = out / "result.json"
    if not rp.exists():
        rp.write_text(json.dumps(placeholder, ensure_ascii=False, indent=1), encoding="utf-8")

    # ---------------- brief
    pr = print
    pr(f"case_id={case_id}  docx={docx}  paragraphs={len(paras)}  comments={len(comments)}  targets={len(targets)}")
    pr(f"sha256 actual={actual} declared={declared} match={data['sha256_match']}")
    if case and case.get("case_specific_instruction"):
        pr(f"CASE-SPECIFIC: {case['case_specific_instruction']}")
    for p in problems:
        pr(f"PROBLEM: {p}")
    pr("\n== Author requirements / scope / locks (read-only)")
    for r in reqs:
        pr(f"- [{r['loc']}] {r['text']}")
    for c in gcom:
        pr(f"- [comment] {c}")
    from relations import cited_records
    for t in targets:
        pr(f"\n== {t['id']}  ({t['location']} p{t['paragraph_index']}, {t['language']})")
        pr(f"TEXT: {t['original']}")
        for h in t["highlights"]:
            pr(f"HIGHLIGHT: {h}")
        for c in t["commissions"]:
            pr(f"COMMISSION: {c['text']}")
        pk = t["protected"]
        keep = pk["numbers"] + pk["citations"] + pk["codes"]
        if keep:
            pr(f"KEEP EXACT: {' | '.join(dict.fromkeys(keep))}")
        scoped=cited_records(t["original"], CITE_RE)
        if any(len(facts)>1 for facts in scoped.values()) or len(scoped)>1:
            pr("CITED GROUPS: " + " | ".join(cite+" → "+", ".join(" ".join(q).strip() for q in facts) for cite,facts in scoped.items()))
        if pk["status_words"]:
            pr(f"STATUS/HEDGE/NEGATION words present: {' '.join(dict.fromkeys(pk['status_words']))}")
        for fn in t["footnotes"]:
            pr(f"NOTE: {fn}")
    pr(f"\nWrote {work/'targets.json'} (full paragraphs incl. unnumbered context), {tpath}, placeholder {rp}")


if __name__ == "__main__":
    main()
