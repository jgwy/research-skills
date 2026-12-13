"""Paged reading of the source index: show, outline, get, find (every page < 7000 chars).

Part of npkit (see npkit.py for the command-line interface). Python 3 standard library only."""
import re

from np_util import Paths, elapsed_tag, load_index

PAGE_CHARS = 7000


def _blen(s):
    return len(s.encode("utf-8"))


def _cut(s, nbytes):
    return s.encode("utf-8")[:nbytes].decode("utf-8", "ignore")


def _line(b):
    loc = []
    if b.get("section"):
        loc.append(str(b["section"])[:50])
    if b.get("page"):
        loc.append("p.%s" % b["page"])
    loc.append(b.get("role_hint", ""))
    if b.get("cites_others"):
        loc.append("CITES-OTHERS")
    return "[%s] (%s) %s" % (b["id"], "; ".join(loc), b["text"])


def pages_of(p, include_refs=False):
    pages, cur, size = [], [], 0
    for b in load_index(p).values():
        if (b.get("role_hint") == "reference_entry" and not include_refs) or b.get("role_hint") == "table_layout":
            continue
        line = _line(b)
        while _blen(line) > PAGE_CHARS:
            head = _cut(line, PAGE_CHARS - 200)
            line = "[%s cont.] " % b["id"] + line[len(head):]
            if cur:
                pages.append(cur)
            pages.append([head])
            cur, size = [], 0
        if size + _blen(line) > PAGE_CHARS and cur:
            pages.append(cur)
            cur, size = [], 0
        cur.append(line)
        size += _blen(line) + 1
    if cur:
        pages.append(cur)
    return pages


def cmd_show(a):
    p = Paths(a)
    pages = pages_of(p, include_refs=a.refs)
    if not pages:
        print("no indexed blocks")
        return
    k = max(1, min(a.page, len(pages)))
    print("\n".join(pages[k - 1]))
    print("PAGE %d/%d%s %s" % (k, len(pages), (" -> next: show %d" % (k + 1)) if k < len(pages) else " (END)", elapsed_tag(p)))


def cmd_outline(a):
    p = Paths(a)
    lines = ["[%s] (%s; %s; %dc) %s" % (b["id"], str(b.get("section") or "")[:30], b.get("role_hint", ""), b["chars"],
                                         re.sub(r"\s+", " ", b["text"])[:a.width])
             for b in load_index(p).values() if b.get("role_hint") != "reference_entry"]
    pages, cur, size = [], [], 0
    for l in lines:
        if size + len(l) > PAGE_CHARS and cur:
            pages.append(cur)
            cur, size = [], 0
        cur.append(l)
        size += len(l) + 1
    if cur:
        pages.append(cur)
    k = max(1, min(a.page, len(pages) or 1))
    print("\n".join(pages[k - 1]) if pages else "no blocks")
    print("OUTLINE %d/%d%s | full text: get ID ID ..." % (k, len(pages), (" -> next: outline %d" % (k + 1)) if k < len(pages) else " (END)"))


def cmd_get(a):
    p = Paths(a)
    idx = load_index(p)
    out, size, rest = [], 0, []
    for bid in a.ids:
        b = idx.get(bid)
        if not b:
            out.append("[%s] NOT FOUND (ids are case-sensitive; see outline)" % bid)
            continue
        line = _line(b)
        if size + _blen(line) > PAGE_CHARS and out:
            rest.append(bid)
            continue
        head = _cut(line, PAGE_CHARS)
        out.append(head + (" ...[block truncated; use show N for the full text]" if len(head) < len(line) else ""))
        size += _blen(out[-1])
    print("\n".join(out))
    if rest:
        print("NOT PRINTED (size limit): get %s" % " ".join(rest))
    print(elapsed_tag(p))


def cmd_find(a):
    p = Paths(a)
    terms = [t for t in re.split(r"\s+", a.query.lower()) if t]
    scored = []
    for b in load_index(p).values():
        t = b["text"].lower()
        sc = sum(t.count(x) for x in terms)
        if sc:
            scored.append((sc, b))
    scored.sort(key=lambda x: -x[0])
    for sc, b in scored[: a.n]:
        print("[%s] (%s) %s\n" % (b["id"], b.get("section", ""), b["text"][:700]))
    if not scored:
        print("no block contains: %s" % a.query)
    print(elapsed_tag(p))


def cmd_layout(a):
    """Column-preserving text of one PDF page with tables (index block <file>-p<P>-layout), byte-bounded parts."""
    p = Paths(a)
    blocks = [b for b in load_index(p).values() if b.get("role_hint") == "table_layout" and str(b.get("page")) == str(a.page)]
    if not blocks:
        pages = sorted({b.get("page") for b in load_index(p).values() if b.get("role_hint") == "table_layout"})
        print("no table layout for page %s; pages with tables: %s (material.json tables: use get ID)" % (a.page, pages or "none"))
        return
    b = blocks[0]
    raw = b["text"].encode("utf-8")
    parts = max(1, -(-len(raw) // PAGE_CHARS))
    k = max(1, min(a.part, parts))
    print("[%s] (page %s layout; cite this id for table rows, quote one row as printed)" % (b["id"], a.page))
    print(raw[(k - 1) * PAGE_CHARS:k * PAGE_CHARS].decode("utf-8", "ignore"))
    print("LAYOUT page %s part %d/%d%s %s" % (a.page, k, parts, (" -> next: layout %s --part %d" % (a.page, k + 1)) if k < parts else "", elapsed_tag(p)))
