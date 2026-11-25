"""Paged reading of the source index: show, outline, get, find.

Part of evidence_kit (see evidence_kit.py for the command-line interface). Stdlib only."""
import re

from ek_util import PAGE_CHARS, Paths, elapsed_tag, load_index


def source_pages(p, include_refs=False):
    idx = load_index(p)
    pages, cur, size = [], [], 0
    refs = []
    for b in idx.values():
        if b.get("role_hint") == "reference_entry" and not include_refs:
            refs.append(b["id"])
            continue
        loc = []
        if b.get("section"):
            loc.append(str(b["section"])[:60])
        if b.get("page"):
            loc.append("p.%s" % b["page"])
        loc.append(b.get("role_hint", ""))
        if b.get("has_inline_citation"):
            loc.append("CITES-OTHERS")
        line = "[%s] (%s) %s" % (b["id"], "; ".join(loc), b["text"])
        while len(line) > PAGE_CHARS:  # very long block: split across pages
            head, line = line[:PAGE_CHARS - 200], "[%s cont.] " % b["id"] + line[PAGE_CHARS - 200:]
            if cur:
                pages.append(cur)
            pages.append([head])
            cur, size = [], 0
        if size + len(line) > PAGE_CHARS and cur:
            pages.append(cur)
            cur, size = [], 0
        cur.append(line)
        size += len(line) + 1
    if cur:
        pages.append(cur)
    return pages, refs


def cmd_show(a):
    p = Paths(a)
    pages, refs = source_pages(p, include_refs=a.refs)
    n = len(pages)
    if not n:
        print("no indexed blocks")
        return
    k = max(1, min(a.page, n))
    print("\n".join(pages[k - 1]))
    tail = "PAGE %d/%d" % (k, n)
    tail += (" -> next: show %d" % (k + 1)) if k < n else " (END)"
    if refs and not a.refs:
        tail += " | %d reference-list entries hidden (show N --refs to include)" % len(refs)
    print(tail + " " + elapsed_tag(p))


def cmd_outline(a):
    """Compact map of long material: one line per block (id, section, role, first chars)."""
    p = Paths(a)
    idx = load_index(p)
    lines = []
    for b in idx.values():
        if b.get("role_hint") == "reference_entry":
            continue
        lines.append("[%s] (%s; %s; %dc) %s" % (b["id"], str(b.get("section") or "")[:30], b.get("role_hint", ""),
                                               b["chars"], re.sub(r"\s+", " ", b["text"])[:a.width]))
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
    print("OUTLINE %d/%d%s | then: get ID ID ... (full text, <= 7000 chars per call)" % (
        k, len(pages), (" -> next: outline %d" % (k + 1)) if k < len(pages) else " (END)"))


def cmd_get(a):
    p = Paths(a)
    idx = load_index(p)
    out, size, rest = [], 0, []
    for bid in a.ids:
        b = idx.get(bid)
        if not b:
            out.append("[%s] NOT FOUND (ids are case-sensitive; see outline/show)" % bid)
            continue
        line = "[%s] (%s; %s) %s" % (b["id"], b.get("section", ""), b.get("role_hint", ""), b["text"])
        if size + len(line) > PAGE_CHARS and out:
            rest.append(bid)
            continue
        out.append(line[:PAGE_CHARS])
        size += len(line)
    print("\n".join(out))
    if rest:
        print("NOT PRINTED (size limit): get %s" % " ".join(rest))
    print(elapsed_tag(p))


def cmd_find(a):
    p = Paths(a)
    idx = load_index(p)
    terms = [t for t in re.split(r"\s+", a.query.lower()) if t]
    scored = []
    for b in idx.values():
        t = b["text"].lower()
        sc = sum(t.count(x) for x in terms)
        if sc:
            scored.append((sc, b))
    scored.sort(key=lambda x: -x[0])
    for sc, b in scored[: a.n]:
        print("[%s] (%s) %s" % (b["id"], b.get("section", ""), b["text"][:600]))
        print()
    if not scored:
        print("no block contains: %s" % a.query)
    print(elapsed_tag(p))
