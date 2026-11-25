"""Paged reading of the source index: show, outline, get, find.

Part of intro_kit (see intro_kit.py for the command-line interface). Stdlib only."""
import re

from ik_util import PAGE_CHARS, Paths, elapsed_tag, load_index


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


OWN_ROLES = ("abstract", "results", "table", "figure_caption", "discussion")


def cmd_own(a):
    """Full text of everything except the Introduction and the reference list (the paper's own methods and evidence)."""
    p = Paths(a)
    idx = load_index(p)
    lines = []
    for b in idx.values():
        sec = str(b.get("section") or "").lower()
        if b.get("role_hint") not in ("introduction", "reference_entry", "reference_heading"):
            lines.append("[%s] (%s; %s) %s" % (b["id"], str(b.get("section") or "")[:40], b.get("role_hint", ""), b["text"]))
    if not lines:
        print("no abstract/results/table/figure blocks recognised; use show N")
        return
    pages, cur, size = [], [], 0
    for l in lines:
        while len(l) > PAGE_CHARS:
            pages.append([l[:PAGE_CHARS - 100]])
            l = "(cont.) " + l[PAGE_CHARS - 100:]
        if size + len(l) > PAGE_CHARS and cur:
            pages.append(cur)
            cur, size = [], 0
        cur.append(l)
        size += len(l) + 1
    if cur:
        pages.append(cur)
    k = max(1, min(a.page, len(pages)))
    print("\n".join(pages[k - 1]))
    print("OWN PAGE %d/%d%s %s" % (k, len(pages), (" -> next: own %d" % (k + 1)) if k < len(pages) else " (END)", elapsed_tag(p)))


DESIGN_FAMILIES = [
    ("intensity/strength", r"intensit|\blight\b|\bmoderate\b|vigorous|heart rate|workload|\bdose\b|dosage|concentration"),
    ("duration/schedule", r"\d+\s*(?:-\s*)?(?:min|minute|hour|h\b|day|week|month|year|session|epoch|iteration|step|cycle)s?\b|per week|times a|frequency|duration"),
    ("sample/allocation", r"\bn\s*=|\d+\s+(?:participants|patients|subjects|specimens|samples|cores|languages|articles)|sample size|randomi[sz]ed to|allocat|analy[sz]ed|withdr|dropout|drop out|excluded|lost to|enrolled|recruited"),
    ("setting/site", r"\bcent(?:er|re)s?\b|hospital|\bsite\b|multi-?cent|single-?cent|laborator|field site"),
    ("conditions/parameters", r"temperature|pressure|learning rate|batch size|\bseed\b|hyperparameter|wavelength|voltage|resolution|rank\b|\bratio\b"),
]


def cmd_design(a):
    """Every sentence outside the Introduction and reference list that states a design descriptor, grouped by family,
    so that two passages describing the same parameter differently are seen side by side."""
    p = Paths(a)
    idx = load_index(p)
    sent_re = re.compile(r"(?<=[.!?。；;])\s+")
    rows = {name: [] for name, _ in DESIGN_FAMILIES}
    for b in idx.values():
        if b.get("role_hint") in ("introduction", "reference_entry", "reference_heading"):
            continue
        for s in sent_re.split(b["text"]):
            s = s.strip()
            if len(s) < 12:
                continue
            for name, rx in DESIGN_FAMILIES:
                if re.search(rx, s, re.I):
                    rows[name].append((b["id"], "  [%s] %s" % (b["id"], s[:150])))
    out = ["DESIGN DESCRIPTORS (abstract, methods, results, discussion). Compare sentences in each family: when two"
           " passages give a different value or qualifier for the same parameter (e.g. 'low' vs 'low-to-medium',"
           " 20 vs 12 cycles, analysed n vs allocated n), use only what both support or the methods value, and record"
           " a conflict in meta.json with both block ids."]
    budget = PAGE_CHARS - 600
    for name, _ in DESIGN_FAMILIES:
        # round-robin over blocks, so a methods sentence and a discussion sentence on the same parameter both show
        bysec = {}
        for sec, line in rows[name]:
            bysec.setdefault(sec, []).append(line)
        lst, k = [], 0
        while len(lst) < 12 and any(k < len(v) for v in bysec.values()):
            lst += [v[k] for v in bysec.values() if k < len(v)]
            k += 1
        lst = lst[:12]
        if not lst:
            continue
        chunk = ["%s (%d sentences%s):" % (name.upper(), len(rows[name]), ", 12 shown, one per passage first; find \"term\" for more" if len(rows[name]) > 12 else "")] + lst
        txt = "\n".join(chunk)
        if len(txt) > budget:
            txt = txt[:max(0, budget)]
        out.append(txt)
        budget -= len(txt)
    print("\n".join(out))
    print("DESIGN END %s" % elapsed_tag(p))
