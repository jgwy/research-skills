"""Reference list parsing, in-text citation detection and the citation-context map (who cites what, where).

Part of intro_kit (see intro_kit.py for the command-line interface). Stdlib only.

The map answers, for every reference number: which source blocks cite it and with which verbatim sentence.
That sentence is the only evidence the material holds about what a cited work did; related-work claims are
checked against it (second-hand evidence, attributed as such)."""
import re
import unicodedata

from ik_util import PAGE_CHARS, Paths, elapsed_tag, load_index, read_text, write_json

_DASH = "‐‑‒–—−-"
NUM_CIT_RE = re.compile(r"[\[［]\s*(\d{1,3}(?:\s*[,;，%s]\s*\d{1,3})*)\s*[\]］]" % _DASH)
AY_CIT_RE = re.compile(r"([A-Z][A-Za-z'\-]+)(?:\s+(?:et al\.?|and|&)\s*(?:[A-Z][A-Za-z'\-]+)?)?,?\s*\(?((?:19|20)\d\d)[a-z]?\)?")
DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s\"<>]+)", re.I)
YEAR_RE = re.compile(r"(?<!\d)((?:19|20)\d\d)[a-z]?(?!\d)")


def expand_numbers(grp):
    out = []
    for part in re.split(r"[,;，]", grp):
        part = part.strip()
        m = re.match(r"^(\d+)\s*[%s]\s*(\d+)$" % _DASH, part)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if 0 < b - a < 60:
                out.extend(range(a, b + 1))
                continue
        if part.isdigit():
            out.append(int(part))
    return out


def parse_ref(text, num):
    """Best-effort metadata from one reference string (any common style). Missing fields stay None."""
    t = unicodedata.normalize("NFKC", text or "").strip()
    t = re.sub(r"^\s*\[?%d\]?\.?\s*" % num, "", t) if num is not None else t
    doi = DOI_RE.search(t)
    t_full, t = t, re.sub(r"\bpp?\.\s*\d+\s*[-\u2013]\s*\d+", "", re.sub(r"\s*(?:Available from:\s*)?https?://\S+", "", t))  # URL ids (X12-3456), pages (p. 412-425) are not years
    year = (re.search(r"\(((?:19|20)\d\d)[a-z]?\)", t) or re.search(r"(?<!\d)((?:19|20)\d\d)[a-z]?\s*[;:]\s*\d", t)
            or re.search(r"(?<!\d)((?:19|20)\d\d)[a-z]?(?=\s*[.;,]?\s*(?:doi|https?:|$|\d+\s*\(|vol))", t, re.I))
    if not year:
        ys = list(YEAR_RE.finditer(t))
        year = ys[-1] if ys else None
    authors = title = venue = None
    m = re.match(r"^(.*?)\s*\(((?:19|20)\d\d)[a-z]?\)\.?\s*(.*)$", t)  # APA-like: Authors (2020). Title. Venue
    if m and len(m.group(1)) < 400:
        authors = m.group(1).strip(" .,")
        rest = m.group(3)
        parts = re.split(r"(?<=[a-z0-9\)\]])\.\s+|\[J\]\.?\s*|\[[A-Z]\]\.?\s*", rest, maxsplit=1)
        title = parts[0].strip(" .") if parts else None
        venue = parts[1].strip(" .") if len(parts) > 1 else None
    else:  # Vancouver-like: Authors. Title. Venue. Year;vol:pages.
        parts = re.split(r"(?<=[a-z\)\?])\.\s+(?=[A-Z0-9\"'])|(?<=\s[A-Z])\.\s+(?=[A-Z][A-Za-z])|(?<=\s[A-Z]{2})\.\s+(?=[A-Z])|(?<=\s[A-Z]{3})\.\s+(?=[A-Z])|(?<=\bal)\.\s+", t)
        parts = [x.strip() for x in parts if x.strip()]
        if parts:
            authors = parts[0]
        if len(parts) > 1:
            title = parts[1]
        if len(parts) > 2:
            venue = re.sub(r"\s*(?:19|20)\d\d.*$", "", parts[2]).strip(" .;") or parts[2]
    first = None
    if authors:
        first = re.split(r"[,;]| and | & ", authors)[0].strip()
        first = first.split()[0] if first and len(first.split()) > 2 and not re.match(r"^[A-Z][a-z]", first.split()[-1]) else first
    surname = None
    if first:
        toks = [x for x in re.split(r"[\s,.]+", first) if x]
        cand = [x for x in toks if len(x) > 1 and not x.isupper()]
        surname = cand[0] if cand else (toks[0] if toks else None)
    t = t_full
    rec = {"num": num, "text": t, "authors": authors, "first_author": first, "surname": surname,
           "year": year.group(1) if year else None, "title": title, "venue": venue,
           "doi": doi.group(1).rstrip(".,;") if doi else None}
    rec["missing"] = [k for k in ("authors", "year", "title", "venue") if not rec.get(k)]
    if not rec["doi"]:
        rec["missing"].append("doi (not in material)")
    return rec


def _ref_num(b, fallback):
    m = re.match(r"^\s*\[?(\d{1,3})[\].\s]", b["text"]) or re.match(r"^(\d{1,3})(?=[A-Z])", b["text"])
    if m:
        return int(m.group(1))
    m = re.search(r"(?:^|[-_ ])(?:R|ref|REF|bib)0*(\d{1,3})$", str(b.get("id") or ""))
    if m:
        return int(m.group(1))
    return fallback


_REFHEAD = re.compile(r"^\s*(?:#+\s*)?(?:\d+\.?\s*)?(references|reference list|bibliography|literature cited|works cited|"
                      r"\u53c2\u8003\u6587\u732e)\s*:?\s*(?:\n|$)", re.I)


def _refs_from_tail(blocks):
    """Text/PDF/DOCX input: everything after a 'References' heading in the same file becomes reference entries."""
    out = []
    active = None
    for b in blocks:
        if active is not None and b["file"] != active:
            active = None
        m = _REFHEAD.match(b["text"])
        if m:
            active = b["file"]
            rest = b["text"][m.end():].strip()
            if not rest:
                b["role_hint"] = "reference_heading"
                continue
            b = dict(b, text=rest)
        elif active is None and str(b.get("section", "")).strip().lower() in ("references", "bibliography", "\u53c2\u8003\u6587\u732e"):
            active = b["file"]
        if active is None:
            continue
        b["role_hint"] = "reference_entry"
        parts = re.split(r"\n(?=\s*\[?\d{1,3}[\].]?\s+\S)", b["text"])
        for k, part in enumerate(parts):
            if part.strip():
                out.append(dict(b, id=b["id"] if len(parts) == 1 else "%s.%d" % (b["id"], k + 1), text=part.strip()))
    return out


def _stream_split(ref_blocks):
    """Text/PDF reference lists: entries run across blocks/pages and several share one block. Join everything and
    cut where the next expected number starts an entry (1, 2, 3 ...), keeping the block id of each entry's start."""
    stream, owners = "", []
    for b in ref_blocks:
        if stream:
            stream += " "
        owners.append((len(stream), b))
        stream += b["text"].replace("\n", " ")
    def owner(pos):
        o = owners[0][1]
        for st, b in owners:
            if st <= pos:
                o = b
        return o
    m0 = re.match(r"\s*\[?(\d{1,3})", stream)
    if not m0:
        return ref_blocks
    expect, cuts = int(m0.group(1)), [(0, int(m0.group(1)))]
    while True:
        nxt = expect + 1
        m = re.compile(r"(?:(?<=\s)|(?<=[.)\]]))\[?%d(?:\]|\.)?\s*(?=[A-Z\u4e00-\u9fff\[\u00c0-\u024f])" % nxt).search(stream, cuts[-1][0] + 5)
        if not m:
            break
        cuts.append((m.start(), nxt))
        expect = nxt
    if len(cuts) < 2:
        return ref_blocks
    out = []
    for k, (st, n) in enumerate(cuts):
        en = cuts[k + 1][0] if k + 1 < len(cuts) else len(stream)
        b = owner(st)
        out.append(dict(b, id="%s-R%02d" % (b["id"].split("#")[0], n), text=stream[st:en].strip()))
    return out


def sentences(text):
    t = re.sub(r"\b(et al|e\.g|i\.e|Fig|Figs|vs|cf|approx|No|Eq|Ref|Refs|Tab|Dr|ca)\.", lambda m: m.group(1) + "․", text)
    parts = re.split(r"(?<=[。！？!?])\s*|(?<=[.;])\s+(?=[A-Z一-鿿\[(])", t)
    return [x.replace("․", ".").strip() for x in parts if x and x.strip()]


def build_refs(p, blocks):
    """Return (refs dict num->rec, contexts list). Writes evidence/refs.json."""
    ref_blocks = [b for b in blocks if b.get("role_hint") == "reference_entry"]
    if not ref_blocks:
        ref_blocks = _refs_from_tail(blocks)
    if ref_blocks and not all(str(b.get("type", "")).startswith("json") or b.get("jpath") for b in ref_blocks):
        ref_blocks = _stream_split(ref_blocks)
    refs = {}
    for i, b in enumerate(ref_blocks, 1):
        n = _ref_num(b, i)
        if n in refs:
            n = max(refs) + 1
        rec = parse_ref(b["text"], n)
        rec["block"] = b["id"]
        refs[n] = rec
    by_ay = {}
    for n, r in refs.items():
        if r.get("surname") and r.get("year"):
            by_ay.setdefault((r["surname"].lower(), r["year"]), []).append(n)
    contexts = []
    missing_cited = set()
    for b in blocks:
        if b.get("role_hint") == "reference_entry":
            continue
        for s in sentences(b["text"]):
            nums = []
            for m in NUM_CIT_RE.finditer(s):
                grp = expand_numbers(m.group(1))
                if 0 in grp or re.match(r"\s*\d+\s*[,，]\s*0*\.\d", s[m.end():m.end() + 6]):
                    continue  # an interval such as [0, 5] or [0, 10], not a citation
                nums.extend(grp)
            for m in AY_CIT_RE.finditer(s):
                nums.extend(by_ay.get((m.group(1).lower(), m.group(2)), []))
            absent = [n for n in dict.fromkeys(nums) if refs and n not in refs]
            if absent:
                missing_cited.update(absent)
            nums = [n for n in dict.fromkeys(nums) if n in refs or not refs]
            if nums:
                contexts.append({"block": b["id"], "section": b.get("section", ""), "role": b.get("role_hint", ""),
                                 "refs": nums, "sentence": s})
    for k, c in enumerate(contexts, 1):
        c["sid"] = "S%d" % k
    for n, r in refs.items():
        cs = [c for c in contexts if n in c["refs"]]
        r["cited_in"] = list(dict.fromkeys(c["block"] for c in cs))
        r["n_contexts"] = len(cs)
        r["sections"] = list(dict.fromkeys(c["role"] for c in cs))
    audit = audit_refs(refs, contexts)
    for n in sorted(missing_cited):
        audit.insert(0, {"ref": n, "issue": "cited in the text but absent from the reference list"})
    write_json(p.refs, {"refs": {str(k): v for k, v in sorted(refs.items())}, "contexts": contexts, "audit": audit})
    return refs, contexts


STOP = set("""a an the of in on for and or to with by from at as is are was were be been this that these those its their
using use used based study studies analysis effect effects review new via among between into under over during after
patients patient case cases model models method methods approach data results result toward towards""".split())


def content_words(s):
    return {w[:5] for w in re.findall(r"[a-z][a-z\-]{3,}", (s or "").lower()) if w not in STOP}


def audit_refs(refs, contexts):
    """Deterministic metadata audit of the reference list (material only; nothing is looked up online)."""
    out = []
    cited_nums = set()
    for c in contexts:
        cited_nums.update(c["refs"])
    if refs:
        mx = max(refs)
        for n in sorted(cited_nums):
            if n not in refs:
                out.append({"ref": n, "issue": "cited in the text but absent from the reference list"})
        missing_nums = [n for n in range(1, mx + 1) if n not in refs]
        if missing_nums:
            out.append({"ref": missing_nums[:20], "issue": "numbering gap in the reference list"})
    seen = {}
    for n, r in sorted(refs.items()):
        t = re.sub(r"\W+", " ", (r.get("title") or "").lower()).strip()
        if t and len(t) > 20:
            if t in seen:
                out.append({"ref": [seen[t], n], "issue": "duplicate entry (same title)"})
            seen[t] = n
        d = r.get("doi") or ""
        if d and (re.match(r"10\.(1234|0000|9999|xxxx)/", d, re.I) or re.search(r"(123456|xxxx|placeholder)", d, re.I)):
            out.append({"ref": n, "issue": "DOI looks like a placeholder: %s" % d})
        if not r.get("year"):
            out.append({"ref": n, "issue": "no year in the entry"})
        if r.get("year") and int(r["year"]) > 2026:
            out.append({"ref": n, "issue": "year in the future: %s" % r["year"]})
        if not r.get("n_contexts"):
            out.append({"ref": n, "issue": "listed but never cited in the text (title-only)"})
        # title vs citing sentences: no shared content word at all -> possible citation mismatch in the source
        tw = content_words(r.get("title"))
        if len(tw) >= 3 and r.get("n_contexts"):
            cw = set()
            for c in contexts:
                if n in c["refs"]:
                    cw |= content_words(c["sentence"])
            if not (tw & cw) and not any(len(c["refs"]) > 3 for c in contexts if n in c["refs"]):
                out.append({"ref": n, "issue": "title shares no word with its citing sentences: possible citation mismatch "
                            "in the source (title: %s)" % (r.get("title") or "")[:70]})
    return out


def load_audit(p):
    import json
    import os
    if not os.path.exists(p.refs):
        return []
    return json.load(open(p.refs, encoding="utf-8")).get("audit", [])


def load_refs(p):
    import json
    import os
    if not os.path.exists(p.refs):
        return {}, []
    d = json.load(open(p.refs, encoding="utf-8"))
    return {int(k): v for k, v in d.get("refs", {}).items()}, d.get("contexts", [])


def _short(r, w=50):
    a = (r.get("surname") or (r.get("first_author") or "?"))[:24]
    t = (r.get("title") or r.get("text") or "")[:w]
    return "%s %s | %s" % (a, r.get("year") or "n.d.", t)


def ref_table_lines(refs):
    lines = []
    for n, r in sorted(refs.items()):
        where = ",".join(x.split("-")[-1] for x in r.get("cited_in", [])[:6]) or "-"
        flag = "" if r.get("n_contexts") else " TITLE-ONLY"
        lines.append("[%d] %s | in %s%s" % (n, _short(r, 110), where, flag))
    return lines


def cmd_refs(a):
    p = Paths(a)
    refs, contexts = load_refs(p)
    if not refs:
        print("NO REFERENCE LIST in the material (or init not run). Do not invent references: write background and"
              " related work only from what the material states, attribute it to the source paper, and list"
              " 'reference list missing' under human_confirmation. %s" % elapsed_tag(p))
        return
    lines = ref_table_lines(refs)
    aud = [x for x in load_audit(p) if "title-only" not in x["issue"]]
    if aud:
        lines.append("REFERENCE AUDIT (material only, heuristic): if you cite one, judge it and list real problems under human_confirmation")
        lines += ["  ref %s: %s" % (x["ref"], x["issue"]) for x in aud[:25]]
    pages, cur, size = [], [], 0
    for l in lines:
        if size + len(l) > PAGE_CHARS and cur:
            pages.append(cur)
            cur, size = [], 0
        cur.append(l)
        size += len(l) + 1
    if cur:
        pages.append(cur)
    k = max(1, min(a.page, len(pages)))
    print("\n".join(pages[k - 1]))
    print("REFS PAGE %d/%d%s | %d refs, %d cited in text. Next: ctx N N ... prints the verbatim citing sentences %s" % (
        k, len(pages), (" -> next: refs %d" % (k + 1)) if k < len(pages) else " (END)", len(refs),
        sum(1 for r in refs.values() if r.get("n_contexts")), elapsed_tag(p)))


def cmd_ctx(a):
    p = Paths(a)
    refs, contexts = load_refs(p)
    want = []
    for x in a.nums:
        want.extend(expand_numbers(x) if re.search(r"[-,%s]" % _DASH, x) else ([int(x)] if x.isdigit() else []))
    out, size, rest = [], 0, []
    for n in want:
        r = refs.get(n)
        chunk = ["[%d] REF: %s" % (n, (r or {}).get("text", "NOT IN REFERENCE LIST")[:400])]
        if r and r.get("missing"):
            chunk.append("    metadata missing: %s" % ", ".join(r["missing"]))
        cs = [c for c in contexts if n in c["refs"]]
        if not cs:
            chunk.append("    (no citing sentence in the material: TITLE-ONLY; do not attribute findings to it)")
        for c in cs[:6]:
            chunk.append("    %s {%s | %s} %s" % (c.get("sid", ""), c["block"], c["role"], c["sentence"][:700]))
        txt = "\n".join(chunk)
        if size + len(txt) > PAGE_CHARS and out:
            rest.append(str(n))
            continue
        out.append(txt)
        size += len(txt)
    print("\n".join(out))
    if rest:
        print("NOT PRINTED (size limit): ctx %s" % " ".join(rest))
    print(elapsed_tag(p))


def cmd_seeds(a):
    """Every citing sentence of the material as a ready-made evidence seed: S<k> [refs] block role: sentence."""
    p = Paths(a)
    refs, contexts = load_refs(p)
    if not contexts:
        print("no citing sentences found (no in-text citations or no reference list). %s" % elapsed_tag(p))
        return
    lines = []
    for c in contexts:
        rr = ",".join(map(str, c["refs"]))
        lines.append("%s [%s] %s %s: %s" % (c.get("sid"), rr, c["block"], c["role"][:5], c["sentence"][:a.width]))
    pages, cur, size = [], [], 0
    for l in lines:
        if size + len(l) > PAGE_CHARS and cur:
            pages.append(cur)
            cur, size = [], 0
        cur.append(l)
        size += len(l) + 1
    if cur:
        pages.append(cur)
    k = max(1, min(a.page, len(pages)))
    print("\n".join(pages[k - 1]))
    print("SEEDS PAGE %d/%d%s | use in the ledger as \"from\":[\"S3\",\"S4\"] (quote, block and refs are copied) %s" % (
        k, len(pages), (" -> next: seeds %d" % (k + 1)) if k < len(pages) else " (END)", elapsed_tag(p)))
