"""Parse the anchored draft (work/draft/*.md) into sections, paragraphs and claim spans.

Draft syntax (see SKILL.md):
  # Title / ## Section / ### Subsection         Markdown headings (kept as Word heading levels)
  ... sentence {{M01-P012}}.                      evidence anchor(s): material unit ids, comma/semicolon separated
  ... {{calc: 36.9/18.0 = 2.05 | M01-P012}}       derived number, verified by evaluating the expression
  ... {{inference}} / {{plan}} / {{task}}         interpretation / proposed work / requirement from the case
  {{gap: what is missing}}                        visible placeholder for missing material (human confirmation)
  [@R3] or [@R3; @R5]                             citation of reference R3 from index/references.json
  > NOTE: ...                                     author note, dropped from the manuscript, kept in the change log
A claim span is the text between two anchors in one paragraph; the anchor closing a span covers it.
"""
import glob
import os
import re

import common as C

ANCHOR_RE = re.compile(r"\{\{\s*([^{}]*?)\s*\}\}")
CITE_RE = re.compile(r"\[(@R\d+(?:\s*[;,]\s*@R\d+)*)\]")
HEAD_RE = re.compile(r"^(#{1,4})\s+(.*\S)\s*$")
# A caption starts with its label and number followed by caption punctuation ("Figure 2.", "Table 3:", "**Fig 1**"),
# or for Chinese "图2 ..." not followed by a verb ("图2 显示 ..." is a sentence, not a caption).
CAPTION_LINE_RE = re.compile(
    r"^\s*(?:\*\*)?(?:(?:Figure|Fig\.?|Table|Scheme)\s*[A-Z]?\d+[a-z]?(?:\s*[.:：．|]|\*\*)"
    r"|(?:图|表)\s*\d+[a-z]?\s*(?:\*\*)?(?![\s　]*(?:显示|表明|给出|所示|中|列出|可见|说明|汇总|总结|比较|对比|展示|描述|呈现|反映|揭示|概括|进一步|则|也|还|可|为|是|对|的|和|与|及|、|，|,)))", re.I)
SPECIAL = ("inference", "plan", "task", "gap", "calc", "derived", "general")


def draft_files():
    return sorted(glob.glob(os.path.join(C.DRAFT_DIR, "*.md")))


def read_draft():
    parts = []
    for p in draft_files():
        parts.append(C.read_text(p).rstrip() + "\n")
    return "\n".join(parts)


def parse_anchor(body):
    """Return dict {type, ids, expr, text}."""
    b = body.strip()
    low = b.lower()
    for sp in SPECIAL:
        if low.startswith(sp):
            rest = b[len(sp):].lstrip(" :：")
            if sp == "calc" or sp == "derived":
                expr, _, ids = rest.partition("|")
                return {"type": "calc", "expr": expr.strip(),
                        "ids": [i.strip() for i in re.split(r"[,;，；\s]+", ids) if i.strip()]}
            if sp == "gap":
                return {"type": "gap", "text": rest, "ids": []}
            ids = [i.strip() for i in re.split(r"[,;，；\s]+", rest.lstrip("|")) if i.strip()] if rest else []
            return {"type": sp, "ids": ids, "text": rest}
    ids = [i.strip() for i in re.split(r"[,;，；]+|\s+", b) if i.strip()]
    return {"type": "source", "ids": ids}


def strip_markup(text, keep_gap=True, lang="en"):
    """Remove anchors and notes for the clean manuscript; gaps become visible placeholders."""
    def rep(m):
        a = parse_anchor(m.group(1))
        if a["type"] == "gap" and keep_gap:
            return ("【待补充：%s】" if lang.startswith("zh") else "[TO CONFIRM: %s]") % a["text"]
        if a["type"] == "calc":
            # The writer may put {{calc: 36.9/18.0 = 2.05 | id}} where the number belongs: render the stated result
            # unless that number already stands right before the anchor (the normal "2.05 {{calc …}}" form).
            rhs = (a.get("expr") or "").partition("=")[2].strip()
            if rhs:
                before = m.string[max(0, m.start() - 30):m.start()]
                before = ANCHOR_RE.sub("", before).split("}}")[-1]  # ignore (partial) earlier anchors
                if rhs not in before:
                    return rhs
        return ""
    t = ANCHOR_RE.sub(rep, text)
    t = re.sub(r"[ \t]+([，。；：,.;:!?！？)])", r"\1", t)
    t = re.sub(r"[ \t]{2,}", " ", t)
    return t


def parse(text=None):
    """Return {'blocks': [...], 'spans': [...]}.
    block: {kind: heading|para|caption|note|image|table, level, text, section, idx}
    span:  {sid, section, block, text, anchors:[...], cites:[...], kind}"""
    if text is None:
        text = read_draft()
    lines = text.split("\n")
    blocks, buf = [], []
    section, subsection = "", ""

    def flush():
        if buf:
            t = "\n".join(buf).strip()
            if t:
                kind = "para"
                if CAPTION_LINE_RE.match(t):
                    kind = "caption"
                elif t.startswith("|"):
                    kind = "table"
                elif t.startswith("!["):
                    kind = "image"
                blocks.append({"kind": kind, "text": t, "section": section, "subsection": subsection})
            buf.clear()

    in_code = False
    for ln in lines:
        if ln.strip().startswith("```"):
            in_code = not in_code
            buf.append(ln)
            continue
        if in_code:
            buf.append(ln)
            continue
        m = HEAD_RE.match(ln)
        if m:
            flush()
            level = len(m.group(1))
            title = m.group(2).strip()
            if level <= 2:
                section, subsection = title, ""
            else:
                subsection = title
            blocks.append({"kind": "heading", "level": level, "text": title, "section": section,
                           "subsection": subsection})
            continue
        if ln.strip().startswith("> NOTE") or ln.strip().startswith(">NOTE"):
            flush()
            blocks.append({"kind": "note", "text": ln.strip().lstrip(">").strip(), "section": section,
                           "subsection": subsection})
            continue
        if not ln.strip():
            flush()
            continue
        if ln.strip().startswith("|"):
            # consecutive table lines form one table block
            if buf and not buf[-1].strip().startswith("|"):
                flush()
            buf.append(ln)
            continue
        if buf and buf[-1].strip().startswith("|"):
            flush()
        if re.match(r"^\s*([-*+]|\d+[.)])\s", ln):
            # tables and list items: one line per block keeps spans local
            flush()
            buf.append(ln)
            flush()
            continue
        buf.append(ln)
    flush()

    spans = []
    for bi, b in enumerate(blocks):
        if b["kind"] == "table" and not ANCHOR_RE.search(b["text"]) and bi > 0 and blocks[bi - 1]["kind"] == "caption":
            prev = ANCHOR_RE.findall(blocks[bi - 1]["text"])
            if prev:
                b["text"] = b["text"].rstrip() + "\n{{%s}}" % prev[-1]
                b["inherited_anchor"] = True
        b["idx"] = bi
        if b["kind"] in ("heading", "note", "image"):
            continue
        t = b["text"]
        pos = 0
        for m in ANCHOR_RE.finditer(t):
            seg = t[pos:m.start()]
            a = parse_anchor(m.group(1))
            spans.append(_span(len(spans), b, seg, [a]))
            pos = m.end()
        tail = t[pos:]
        if re.search(r"\w", re.sub(r"[\s.,;:。，；：!?！？)）]", "", tail)) and len(tail.strip()) > 1:
            spans.append(_span(len(spans), b, tail, []))
    # merge: consecutive anchors with empty text between belong to the preceding span
    merged = []
    for s in spans:
        if merged and not re.sub(r"[\s.,;:。，；：!?！？]", "", ANCHOR_RE.sub("", s["text"])) and s["anchors"] \
                and merged[-1]["block"] == s["block"]:
            merged[-1]["anchors"].extend(s["anchors"])
        else:
            merged.append(s)
    for i, s in enumerate(merged):
        s["sid"] = "S%03d" % (i + 1)
    return {"blocks": blocks, "spans": merged}


def _span(i, b, seg, anchors):
    cites = []
    for m in CITE_RE.finditer(seg):
        cites.extend(re.findall(r"@(R\d+)", m.group(1)))
    return {"sid": "", "section": b["section"], "subsection": b.get("subsection", ""), "block": b["idx"],
            "block_kind": b["kind"], "text": seg.strip().lstrip("。．.，,；;：:！!？? ").strip(), "anchors": anchors, "cites": cites}


def span_plain(text):
    t = CITE_RE.sub("", text)
    t = re.sub(r"[*_`]", "", t)
    return t.strip()
