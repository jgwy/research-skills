#!/usr/bin/env python3
"""docroles: document-level roles on ordered blocks - title, authors, affiliations, abstract (incl. structured
abstracts), keywords, DOI, footnotes, margin notes, heading levels + section tree, reference list splitting."""
import re
from collections import Counter

import layout as LY

AFFIL_RE = re.compile(r"Universit|Institut|Department|Dept\.|Laborator|College|School|Cent(er|re)|Hospital|Academy|"
                      r"Faculty|Division|GmbH|Inc\.|Ltd|Corporation|Agency|Observatory|Foundation|Ministry|大学|研究所|学院|医院|实验室", re.I)
STRUCT_ABS = re.compile(r"^(background|objectives?|aims?|purpose|methods?|methodology|design|setting|participants|"
                        r"interventions?|results?|findings|conclusions?|interpretation|significance|trial registration|registration|"
                        r"funding|context|main outcome measures?|背景|目的|方法|结果|结论)\s*[:.]?$", re.I)

def assign_document_roles(blocks, bsize, size1, res):
    """Title / authors / affiliations / abstract / keywords / headings tree / references / footnotes."""
    w1, h1 = size1
    p1 = [b for b in blocks if b["page"] == blocks[0]["page"] and b["role"] not in ("header", "footer")] if blocks else []
    meta = {"title": None, "authors": [], "affiliations": [], "abstract": None, "keywords": None, "doi": None,
            "title_block": None, "abstract_blocks": []}
    # title: largest font in the top 60% of page 1
    cands = [b for b in p1 if b["bbox"][1] < 0.6 * h1 and len(b["text"]) > 8 and b["role"] in ("paragraph", "heading")
             and (b.get("src") != "ocr" or (b.get("conf") or 0) >= 80)]
    if cands:
        tb = max(cands, key=lambda b: (b["size"], -b["bbox"][1]))
        if tb["size"] >= bsize + 1.5:
            tb["role"] = "title"
            k = blocks.index(tb)
            tol = 0.3 * tb["size"] if tb.get("src") == "ocr" else 0.3
            while k + 1 < len(blocks) and blocks[k + 1]["page"] == tb["page"] and abs(blocks[k + 1]["size"] - tb["size"]) < tol \
                    and 0 <= blocks[k + 1]["bbox"][1] - tb["bbox"][3] < 0.8 * tb["size"]:
                nb = blocks.pop(k + 1)
                tb["text"] += " " + nb["text"]; tb["marked"] += " " + nb["marked"]
                tb["bbox"] = [min(tb["bbox"][0], nb["bbox"][0]), tb["bbox"][1], max(tb["bbox"][2], nb["bbox"][2]), nb["bbox"][3]]
                tb["lines"] += nb["lines"]
            while k > 0 and blocks[k - 1]["page"] == tb["page"] and blocks[k - 1]["role"] in ("heading", "paragraph") and \
                    abs(blocks[k - 1]["size"] - tb["size"]) < tol and 0 <= tb["bbox"][1] - blocks[k - 1]["bbox"][3] < 0.8 * tb["size"]:
                pb = blocks.pop(k - 1); k -= 1
                tb["text"] = pb["text"] + " " + tb["text"]; tb["marked"] = pb["marked"] + " " + tb["marked"]
                tb["bbox"] = [min(tb["bbox"][0], pb["bbox"][0]), pb["bbox"][1], max(tb["bbox"][2], pb["bbox"][2]), tb["bbox"][3]]
                tb["lines"] = pb["lines"] + tb["lines"]; tb["id"] = pb["id"]
            meta["title"] = tb["text"]; meta["title_block"] = tb["id"]
    # abstract
    abs_start = None
    for i, b in enumerate(blocks):
        if re.match(r"^\s*(abstract|summary|摘要)\b[\s.:—-]*", b["text"], re.I) and b["page"] <= blocks[0]["page"] + 1:
            abs_start = i
            break
    if abs_start is not None:
        b = blocks[abs_start]
        parts = []
        if len(b["text"]) < 20:  # heading-only
            b["role"] = "heading"; b["level"] = 1
            j = abs_start + 1
        else:
            b["role"] = "abstract"; parts.append(b); j = abs_start + 1
        while j < len(blocks) and blocks[j]["role"] in ("paragraph", "heading", "margin_note", "header", "footer", "sidebar") and len(parts) < 12 and blocks[j]["page"] <= b["page"] + 1:
            if blocks[j]["role"] in ("margin_note", "header", "footer", "sidebar"):
                j += 1; continue
            if blocks[j]["role"] == "heading":
                if STRUCT_ABS.match(blocks[j]["text"].strip()):
                    blocks[j]["abstract_sub"] = True; j += 1; continue
                break
            if LY.is_heading_line({"text": blocks[j]["text"], "size": blocks[j]["size"], "bold": blocks[j]["bold"]}, bsize):
                break
            if re.match(r"^\s*(keywords?|key words|index terms|关键词)", blocks[j]["text"], re.I):
                break
            blocks[j]["role"] = "abstract"; parts.append(blocks[j]); j += 1
            if parts and blocks[j - 1]["text"].rstrip().endswith(".") and j < len(blocks) and (
                    (blocks[j]["role"] == "heading" and not STRUCT_ABS.match(blocks[j]["text"].strip())) or
                    (blocks[j]["role"] != "heading" and abs(blocks[j]["size"] - parts[0]["size"]) > 0.6)):
                break
        meta["abstract"] = re.sub(r"^\s*(abstract|summary|摘要)[\s.:—-]*", "", LY.join_lines([p["text"] for p in parts]), flags=re.I) or None
        meta["abstract_blocks"] = [p["id"] for p in parts]
    for b in blocks:
        if re.match(r"^\s*(keywords?|key words|index terms|关键词)\s*[:.—-]", b["text"], re.I):
            b["role"] = "keywords"; meta["keywords"] = b["text"]
            break
    # authors/affiliations: page-1 blocks between title and abstract/first heading
    if meta["title_block"]:
        ti = next(i for i, b in enumerate(blocks) if b["id"] == meta["title_block"])
        auth_blk = None
        for b in blocks[ti + 1: ti + 25]:
            if b["page"] != blocks[ti]["page"] or b["role"] in ("abstract",) or (b["role"] == "heading" and LY.KNOWN_HEADS.match(b["text"])) or (abs_start is not None and blocks.index(b) >= abs_start):
                break
            if b["role"] not in ("paragraph", "heading"):
                continue
            t = b["text"]
            if AFFIL_RE.search(t) or re.match(r"^\s*(\^\{)?[0-9a-z†*]{1,2}(\})?\s*[A-Z]", b["marked"]) and AFFIL_RE.search(t):
                b["role"] = "affiliation"
                parts = [x.strip() for x in re.split(r"(?=\^\{[0-9a-z*\u2020\u2021]{1,3}\})|(?<=[a-z\)])\s+(?=[0-9]{1,2}\s?[A-Z][a-z])|(?<=,)\s*(?=[0-9]{1,2}[\u2000-\u200b\u00a0 ]+[A-Z])", b["marked"]) if x.strip()]
                meta["affiliations"].extend(parts if len(parts) > 1 else [b["marked"]])
            elif re.search(r"@|correspond", t, re.I):
                b["role"] = "front_matter"
            elif meta["authors"] and not meta["affiliations"] and auth_blk is not None and abs(b["size"] - auth_blk["size"]) < 0.6 \
                    and 0 <= b["bbox"][1] - auth_blk["bbox"][3] < 2.0 * b["size"] and ("^{" in b["marked"] or t.count(",") >= 1) \
                    and len(t) < 600 and not t.endswith(".") and not re.search(r"\b(19|20)\d\d\b", t):
                # author list wrapped into a second block (often mis-read as a heading)
                b["role"] = "authors"; b.pop("level", None)
                meta["authors"].extend(split_authors(re.sub(r"^\s*and\s+", "", b["marked"])))
                meta.setdefault("author_blocks", [auth_blk["id"]]).append(b["id"])
                auth_blk = b
            elif not meta["authors"] and (t.count(",") >= 1 or " and " in t or "^{" in b["marked"] or "，" in t or "、" in t) and len(t) < 900 and not t.endswith("."):
                b["role"] = "authors"; meta["authors"] = split_authors(b["marked"]); auth_blk = b
    if meta["authors"]:
        meta["authors"] = clean_authors(meta["authors"], blocks, auth_blk)
    for b in blocks:
        m = re.search(r"\b(10\.\d{4,9}/[^\s\"<>]+[^\s\"<>.,;)])", b["text"])
        if m:
            meta["doi"] = m.group(1); break
    if not meta["doi"]:
        for h in res.get("headers_footers_removed", []):
            m = re.search(r"\b(10\.\d{4,9}/\S+[^\s.,;)])", h["text"])
            if m:
                meta["doi"] = m.group(1); break
    # footnotes / margin notes
    for b in blocks:
        if b["role"] == "paragraph" and b["size"] <= bsize - 1.2:
            if b["bbox"][1] > 0.78 * h1:
                b["role"] = "footnote"
            elif b["page"] == blocks[0]["page"] and (b["bbox"][2] - b["bbox"][0]) < 0.3 * w1:
                b["role"] = "margin_note"
    # headings: levels and section tree
    hs = Counter(round(b["size"] * 2) / 2 for b in blocks if b["role"] == "heading" and not LY.NUM_HEAD_RE.match(b["text"]))
    multi = sorted([z for z, c in hs.items() if c >= 2], reverse=True) or sorted(hs, reverse=True)
    head_sizes = multi[:3]
    sections, stack, in_refs = [], [], False
    refs_lines = []
    for b in blocks:
        if b["role"] == "heading":
            num = re.match(r"^(\d+(?:\.\d+)*)", b["text"])
            z = round(b["size"] * 2) / 2
            rank = min(range(len(head_sizes)), key=lambda k: abs(head_sizes[k] - z)) if head_sizes else 0
            if head_sizes and z > head_sizes[0]:
                rank = 0
            if not b["bold"] and rank == len(head_sizes) - 1 and len(head_sizes) > 1:
                rank = min(rank + 1, 3)
            lvl, number = LY.heading_level(b["text"], b["size"], bsize, rank if not num else None)
            if LY.KNOWN_HEADS.match(b["text"]) and not num:
                lvl = 1
            if b.get("abstract_sub"):
                lvl = 2
            b["level"] = lvl
            sec = {"id": "S%d" % (len(sections) + 1), "title": b["text"], "number": number, "level": lvl, "page": b["page"], "block_id": b["id"]}
            while stack and stack[-1]["level"] >= lvl:
                stack.pop()
            sec["parent"] = stack[-1]["id"] if stack else None
            stack.append(sec); sections.append(sec)
            in_refs = bool(LY.REF_HEAD.match(b["text"].strip()))
            if not in_refs and re.match(r"^(appendix|supplement)", b["text"], re.I):
                in_refs = False
            continue
        b["section"] = stack[-1]["id"] if stack else None
        if in_refs and b["role"] in ("paragraph", "footnote", "heading"):
            b["role"] = "reference"
            refs_lines.append(b)
    res["metadata"] = meta
    res["sections"] = sections
    res["references"] = split_references(refs_lines)


def clean_authors(authors, blocks, auth_blk):
    """Author-list repairs [M: two single-column journal PDFs]: (1) a marker fragment ('3*') set apart on the author
    line's last baseline (after an ORCID icon) belongs to the last author; (2) the ORCID icon text 'ID' read as a
    script before the affiliation number ('Lee_{ID2}*') is dropped; (3) narrow/figure spaces become plain spaces."""
    out = list(authors)
    if auth_blk is not None:
        for b in blocks:
            if b is auth_blk or b["page"] != auth_blk["page"] or b.get("role") not in ("margin_note", "paragraph", "footnote", "heading"):
                continue
            t = b["text"].strip()
            if re.fullmatch(r"(ID)?[0-9a-z]{0,3}(,[0-9a-z]{1,3})*\s*[*\u2020\u2021\u00a7#]*", t) and t and \
                    abs(b["bbox"][3] - auth_blk["bbox"][3]) < 6 and 0 <= b["bbox"][0] - auth_blk["bbox"][0]:
                num = re.sub(r"^ID", "", t)
                m = re.match(r"([0-9a-z,]*)\s*(.*)$", num)
                out[-1] = out[-1].rstrip() + ("^{%s}" % m.group(1) if m.group(1) else "") + m.group(2)
                b["role"] = "authors"
                break
    res = []
    for a in out:
        a = re.sub(r"[\u202f\u2002\u2003\u2009\u00a0]+", " ", a)
        a = re.sub(r"[_^]\{ID\s*([0-9a-z,]*)\}", lambda m: "^{%s}" % m.group(1) if m.group(1) else "", a)
        a = re.sub(r"(?<=[a-z])ID(?=\^\{|$|\*)", "", a)
        res.append(re.sub(r"\s+", " ", a).strip())
    return res


def split_authors(m):
    out, depth, cur = [], 0, ""
    for ch in m:
        depth += ch == "{"
        depth -= ch == "}"
        if ch in ",，、;；" and depth == 0:
            out.append(cur); cur = ""
        else:
            cur += ch
    out.append(cur)
    res = []
    for a in out:
        for b in re.split(r"\s+and\s+|\s*&\s*", a.strip()):
            b = re.sub(r"^and\s+", "", b.strip())
            if b:
                res.append(b)
    return res


def split_references(blocks):
    lines = [(b, l) for b in blocks for l in b["lines"]]
    if not lines:
        return []
    numbered = sum(1 for _, l in lines if re.match(r"^\s*(\[\d+\]|\d+\.\s|\d+\s+[A-Z])", l["text"]))
    items = []
    if numbered >= 0.25 * len(blocks) and numbered >= 3:
        for b, l in lines:
            if re.match(r"^\s*(\[\d+\]|\d+\.\s|\d+\s+[A-Z])", l["text"]) or not items:
                items.append({"page": b["page"], "block_id": b["id"], "lines": [l["text"]]})
            else:
                items[-1]["lines"].append(l["text"])
    else:
        # hanging indent: first line at the column's left edge, continuation lines indented
        by_col = {}
        for b, l in lines:
            by_col.setdefault((b["page"], b["col"]), []).append(l["x0"])
        left = {k: min(v) for k, v in by_col.items()}
        for b, l in lines:
            first = l["x0"] <= left[(b["page"], b["col"])] + 2.5
            if first or not items:
                items.append({"page": b["page"], "block_id": b["id"], "lines": [l["text"]]})
            else:
                items[-1]["lines"].append(l["text"])
    out = []
    for k, it in enumerate(items):
        t = LY.join_lines(it["lines"])
        doi = re.search(r"(10\.\d{4,9}/[^\s]+[^\s.,;)])", t)
        yr = re.search(r"\b(19|20)\d{2}[a-z]?\b", t)
        out.append({"id": "R%d" % (k + 1), "page": it["page"], "block_id": it["block_id"], "text": t,
                    "doi": doi.group(1) if doi else None, "year": yr.group(0) if yr else None})
    return out
