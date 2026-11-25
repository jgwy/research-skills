"""ck_cite: sentence splitting, in-text citation detection and resolution, consistency audit, and explainable
deduplication of reference records. Stdlib only."""
import re

import ck_util as U

# ------------------------------------------------------------------ sentences

ABBR = r"(?:et al|e\.g|i\.e|Fig|Figs|Eq|Eqs|Ref|Refs|vs|approx|ca|cf|No|Vol|pp|Dr|Mr|Ms|St|Jr|Sr|Inc|Ltd|Co|resp|al|U\.S|Sect|Tab|Suppl)"


def split_sentences(text):
    """Returns list of (start, end) spans. English: split after . ! ? followed by space + capital/digit/[ ;
    Chinese: after 。！？；. Citation markers placed right after the full stop stay with the previous sentence."""
    spans, start = [], 0
    pat = re.compile(r"(?:(?<=[.!?])(?:\s*(?:\[[\d,\-–\s]+\]|\^[^^]{1,30}\^|<sup>[^<]{1,30}</sup>|[¹²³⁰-⁹]+))?\s+(?=[A-Z0-9(\[“\"\u3400-\u9fff])|(?<=[。！？；])(?:\s*(?:\[[\d,\-–\s]+\]|\^[^^]{1,30}\^|<sup>[^<]{1,30}</sup>))?)")
    for m in pat.finditer(text):
        end = m.end()
        before = text[max(0, m.start() - 12):m.start() + 1]
        if re.search(r"\b" + ABBR + r"\.\s*$", before) or re.search(r"\b[A-Z]\.\s*$", before) and not re.search(r"[a-z]{2}[A-Z]\.$", before):
            continue
        seg = text[start:end].strip()
        if seg:
            spans.append((start, end))
        start = end
    if text[start:].strip():
        spans.append((start, len(text)))
    return spans


# ------------------------------------------------------------------ markers

SUP_MAP = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻", "0123456789-")
NUM_GROUP = r"\d{1,4}(?:\s*[-–—~]\s*\d{1,4})?(?:\s*[,，、;]\s*\d{1,4}(?:\s*[-–—~]\s*\d{1,4})?)*"
MARKER_RES = [
    ("sup_bracket", re.compile(r"\^\[(" + NUM_GROUP + r")\]\^|<sup>\s*\[(" + NUM_GROUP + r")\]\s*</sup>")),
    ("sup", re.compile(r"\^(" + NUM_GROUP + r")\^|<sup>\s*(" + NUM_GROUP + r")\s*</sup>|([¹²³⁰⁴-⁹]+(?:[,⁻–-][¹²³⁰⁴-⁹]+)*)")),
    ("bracket", re.compile(r"\[(" + NUM_GROUP + r")\]|［(" + NUM_GROUP + r")］")),
    ("latex", re.compile(r"\\(?:cite|citep|citet|parencite|textcite|autocite)\*?(?:\[[^\]]*\])*\{([^}]+)\}")),
    ("pandoc", re.compile(r"\[(@[\w:.\-/]+(?:\s*;\s*-?@[\w:.\-/]+)*)\]")),
    ("placeholder", re.compile(r"\[(?:citation needed|CITATION NEEDED|Citation needed|citation|CITE|cite|REF|ref|\?+|待引|需引用|待补引用|引用待补|x|X|\*)\]|【(?:待引|需引用|引用)】|\((?:ref|citation needed)\)")),
]
NAME = r"(?:(?:van|von|de|der|den|da|di|la|le|du)\s)*[A-Z\u00c0-\u024f][\w'’\-\u00c0-\u024f]+(?:\s(?:van|von|de|der|den|da|di|la|le)?\s?[A-Z][\w'’\-]+)?"
AY_ITEM = r"(?:" + NAME + r"(?:\s(?:et al\.?|and|&)\s?(?:" + NAME + r")?)?|[\u3400-\u9fff]{2,4}(?:等|和[\u3400-\u9fff]{2,4})?)\s*,?\s*(?:\d{4}[a-z]?|n\.d\.)(?:\s*,\s*\d{4}[a-z]?)*"
AY_PAREN = re.compile(r"[（(]((?:see |e\.g\.,? |cf\. )?" + AY_ITEM + r"(?:\s*[;；]\s*(?:see |e\.g\.,? )?" + AY_ITEM + r")*)[)）]")
AY_NARR = re.compile(r"(" + NAME + r"(?:\s(?:et al\.?|and|&)\s?(?:" + NAME + r")?)?|[\u3400-\u9fff]{2,4}等?)\s*[（(](\d{4}[a-z]?)[)）]")


def expand_nums(s):
    s = s.translate(SUP_MAP)
    out = []
    for part in re.split(r"\s*[,，、;]\s*", s.strip()):
        m = re.match(r"^(\d+)\s*[-–—~]\s*(\d+)$", part)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if 0 < b - a < 60:
                out += list(range(a, b + 1))
            else:
                out += [a, b]
        elif part.isdigit():
            out.append(int(part))
    return out


KEY_RX = re.compile(r"[\[【［]((?:[A-Za-z][\w:.\-]*\d[\w:.\-]*|[A-Za-z]+_[\w:.\-]+)(?:\s*[,;，；]\s*(?:[A-Za-z][\w:.\-]*))*)[\]】］]")
KNOWN_KEYS = set()


def find_markers(text, max_n=None, numeric_allowed=True):
    """Return list of markers {start,end,form,raw,nums|keys|ay|placeholder}. Overlaps resolved by priority."""
    found, taken = [], []

    def free(a, b):
        return all(b <= x or a >= y for x, y in taken)
    for form, rx in MARKER_RES:
        if form in ("sup_bracket", "sup", "bracket") and not numeric_allowed:
            continue
        for m in rx.finditer(text):
            if not free(m.start(), m.end()):
                continue
            g = next((x for x in m.groups() if x), "")
            mk = {"start": m.start(), "end": m.end(), "form": form, "raw": m.group(0)}
            if form in ("sup_bracket", "sup", "bracket"):
                nums = expand_nums(g)
                if not nums or (max_n and max(nums) > max(3 * max_n, max_n + 20)):
                    continue
                if form == "sup" and m.group(0)[0] not in "^<" and not re.search(r"[A-Za-z\u3400-\u9fff.,)\]]$", text[:m.start()]):
                    continue
                if form == "bracket" and re.match(r"^\s*(?:19|20)\d{2}\s*$", g):
                    continue
                mk["nums"] = nums
            elif form in ("latex", "pandoc"):
                mk["keys"] = [k.strip().lstrip("-@") for k in re.split(r"[,;]", g) if k.strip()]
            elif form == "placeholder":
                mk["placeholder"] = True
            found.append(mk)
            taken.append((m.start(), m.end()))
    if KNOWN_KEYS:
        for m in KEY_RX.finditer(text):
            ks = [k.strip() for k in re.split(r"[,;，；]", m.group(1)) if k.strip()]
            if ks and all(k in KNOWN_KEYS for k in ks) and free(m.start(), m.end()):
                found.append({"start": m.start(), "end": m.end(), "form": "key", "raw": m.group(0), "keys": ks})
                taken.append((m.start(), m.end()))
    for rx, narr in ((AY_PAREN, False), (AY_NARR, True)):
        for m in rx.finditer(text):
            if not free(m.start(), m.end()):
                continue
            items = []
            if narr:
                items.append((m.group(1), m.group(2)))
            else:
                for it in re.split(r"\s*[;；]\s*", m.group(1)):
                    it = re.sub(r"^(?:see |e\.g\.,? |cf\. )", "", it)
                    im = re.match(r"^(.*?)[,，]?\s*((?:\d{4}[a-z]?|n\.d\.)(?:\s*,\s*\d{4}[a-z]?)*)$", it.strip())
                    if im:
                        for y in re.split(r"\s*,\s*", im.group(2)):
                            items.append((im.group(1).strip(), y))
            if items:
                found.append({"start": m.start(), "end": m.end(), "form": "ay_narrative" if narr else "ay", "raw": m.group(0),
                              "ay": [{"names": a, "year": y} for a, y in items]})
                taken.append((m.start(), m.end()))
    found.sort(key=lambda x: x["start"])
    return found


# ------------------------------------------------------------------ records and resolution

def surname(r):
    if not r.get("authors"):
        return ""
    a = r["authors"][0]
    return a.get("family") or a.get("literal") or ""


def label(r, n=60):
    a0 = (r.get("authors") or [{}])[0]
    if a0.get("cjk"):
        au = a0.get("family", "") + a0.get("given", "")
        if len(r.get("authors") or []) > 1 or r.get("et_al"):
            au += "等"
        return "%s %s. %s" % (au, r.get("year") or "n.d.", U.truncate(r.get("title") or r.get("raw", ""), n))
    au = surname(r) or "(no author)"
    if len(r.get("authors") or []) > 2 or r.get("et_al"):
        au += " et al." if not U.is_zh(au) else "等"
    elif len(r.get("authors") or []) == 2:
        a2 = r["authors"][1]
        au += " & " + (a2.get("family") or a2.get("literal") or "")
    return "%s %s. %s" % (au, r.get("year") or "n.d.", U.truncate(r.get("title") or r.get("raw", ""), n))


def ay_match(item, recs):
    names, year = item["names"], item["year"]
    first = re.split(r"\s(?:et al\.?|and|&)\s?|等|和", names)[0].strip()
    fn = U.strip_accents(first).lower()
    hits = []
    for r in recs:
        s = U.strip_accents(surname(r)).lower()
        if not s:
            continue
        a0 = (r.get("authors") or [{}])[0] if isinstance((r.get("authors") or [None])[0], dict) else {}
        full = ((a0.get("family") or "") + (a0.get("given") or "")) if a0.get("cjk") else ""
        if (s == fn or (full and full == first) or s.split()[-1] == fn.split()[-1] if fn and s else False) \
                and (r.get("year") or "")[:4] == year[:4]:
            hits.append(r)
    if not hits:
        for r in recs:
            s = U.strip_accents(surname(r)).lower()
            ry = (r.get("year") or "")[:4]
            if not s or not fn or not ry.isdigit() or not year[:4].isdigit():
                continue
            close_name = s == fn or s.split()[-1] == fn.split()[-1] or (_lev(s, fn) <= 1 and min(len(s), len(fn)) >= 4)
            if close_name and abs(int(ry) - int(year[:4])) <= 1 and (s != fn or ry != year[:4]):
                hits.append(r)
        if hits:
            item["fuzzy"] = "cited as '%s %s' but the record is '%s %s'" % (names, year, surname(hits[0]), hits[0].get("year"))
    if len(hits) > 1 and len(year) == 5:
        # a/b suffix: order by title
        hits.sort(key=lambda r: U.norm_title(r.get("title", "")))
        idx = ord(year[4]) - ord("a")
        return [hits[idx]] if 0 <= idx < len(hits) else hits
    return hits


def _lev(a, b):
    if abs(len(a) - len(b)) > 2:
        return 9
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def build_sentences(units, list_refs, libs, rid_keys=False):
    """Annotate units with sentences + markers; resolve markers to record ids."""
    by_n = {}
    for r in list_refs:
        if r.get("n") is not None:
            by_n.setdefault(r["n"], r)
    if not by_n and libs and any(r.get("n") for r in libs):
        for r in libs:
            if r.get("n") is not None:
                by_n.setdefault(r["n"], r)
    by_key = {r["key"]: r for r in list_refs + libs if r.get("key")}
    if rid_keys:
        by_key.update({r["rid"]: r for r in list_refs + libs})
    KNOWN_KEYS.clear()
    KNOWN_KEYS.update(by_key)
    all_recs = list_refs + libs
    max_n = max(by_n) if by_n else None
    sents = []
    for u in units:
        if u["kind"] == "heading":
            continue
        text = u["text"]
        for k, (a, b) in enumerate(split_sentences(text), 1):
            seg = text[a:b]
            mks = find_markers(seg, max_n)
            res = []
            for mk in mks:
                if mk.get("nums"):
                    mk["rids"] = [by_n[n]["rid"] if n in by_n else "MISSING#%d" % n for n in mk["nums"]]
                elif mk.get("keys"):
                    mk["rids"] = [by_key[k2]["rid"] if k2 in by_key else "MISSING@" + k2 for k2 in mk["keys"]]
                elif mk.get("ay"):
                    rids = []
                    for it in mk["ay"]:
                        h = ay_match(it, all_recs)
                        if len(h) == 1 or (h and len({x.get("cluster") for x in h}) == 1):
                            rids.append(h[0]["rid"])
                        elif h:
                            rids.append("AMBIGUOUS:" + "|".join(x["rid"] for x in h))
                        else:
                            rids.append("MISSING:%s %s" % (it["names"], it["year"]))
                    mk["rids"] = rids
                else:
                    mk["rids"] = []
                res.append(mk)
            sents.append({"sid": "%s.S%d" % (u["id"], k), "unit": u["id"], "section": u["section"], "kind": u["kind"],
                          "text": seg.strip(), "markers": res})
    return sents


# ------------------------------------------------------------------ dedup

def _first_author_key(r):
    return U.strip_accents(surname(r)).lower().replace(" ", "")


PREPRINT_DOI = re.compile(r"^10\.(48550|1101|31234|21203|20944|26434|22541|31219|36227|2139/ssrn|21assets|31223|3390/preprints|21428|26502)")


def is_preprint(r):
    return r.get("type") == "preprint" or bool(r.get("arxiv")) or bool(PREPRINT_DOI.match(r.get("doi") or "")) or \
        bool(re.search(r"rxiv|preprint|research square|ssrn|preprints\.org|预印本", (r.get("container") or "") + " " + (r.get("url") or "") + " " + (r.get("note") or ""), re.I))


def compare(a, b):
    """Return (decision, rule, evidence) for one pair. decision in merge|candidate|distinct|None."""
    da, db = a.get("doi"), b.get("doi")
    ta, tb = U.tokens(a.get("title", "")), U.tokens(b.get("title", ""))
    tsim = U.jaccard(ta, tb)
    fa, fb = _first_author_key(a), _first_author_key(b)
    same_fa = bool(fa and fb and (fa == fb or fa[:5] == fb[:5]))
    ya, yb = (a.get("year") or "")[:4], (b.get("year") or "")[:4]
    ydiff = abs(int(ya) - int(yb)) if ya.isdigit() and yb.isdigit() else None
    ev = "title sim %.2f; first author %s/%s; year %s/%s; DOI %s/%s" % (tsim, surname(a) or "-", surname(b) or "-", ya or "-", yb or "-", da or "-", db or "-")
    if da and db and da == db:
        if ta and tb and tsim < 0.6 and U.is_zh(a.get("title", "")) == U.is_zh(b.get("title", "")):
            return "candidate", "D1x same DOI but different titles (sim %.2f): one record is mis-cited or the DOI " \
                                "is wrong; do not merge without checking which title the DOI belongs to" % tsim, ev
        return "merge", "D1 same DOI", ev
    if a.get("arxiv") and a.get("arxiv", "").split("v")[0] == (b.get("arxiv") or "").split("v")[0]:
        return "merge", "D2 same arXiv id", ev
    pa, pb = is_preprint(a), is_preprint(b)
    if (pa != pb) and tsim >= 0.7 and same_fa and (ydiff is None or ydiff <= 2):
        return "merge", "D3 preprint and published version of the same work (keep the published record, note the preprint)", ev
    if da and db and da != db and not (pa or pb):
        if tsim >= 0.9 and same_fa:
            return "candidate", "D7 near-identical title and author but different DOIs (erratum/reprint/conference vs journal?)", ev
        return None, "", ""
    if tsim >= 0.88 and same_fa and (ydiff is None or ydiff <= 1):
        return "merge", "D4 same title (normalised) + same first author + year within 1", ev
    if tsim >= 0.88 and not fa and not fb and ydiff == 0:
        return "merge", "D4b same title + same year (no author on either record)", ev
    zh_a, zh_b = U.is_zh(a.get("title", "")), U.is_zh(b.get("title", ""))
    if zh_a != zh_b and ya and ya == yb and a.get("volume") and a.get("volume") == b.get("volume") and \
            a.get("pages") and _pg(a.get("pages")) == _pg(b.get("pages")):
        return "merge", "D6 Chinese/English title variants: same year, volume and pages", ev
    if zh_a != zh_b and ya and ya == yb and _pg(a.get("pages")) and _pg(a.get("pages")) == _pg(b.get("pages")):
        return "candidate", "D6b Chinese/English titles with the same year and pages (confirm the journal)", ev
    if tsim >= 0.65 and (same_fa or not (fa and fb)) and (ydiff is None or ydiff <= 2):
        return "candidate", "D5 similar title (%.2f): possible version/edition - confirm" % tsim, ev
    if same_fa and ydiff == 0 and tsim < 0.4:
        return "distinct", "G1 same first author and year but different titles: different works, not merged", ev
    return None, "", ""


def _pg(p):
    m = re.match(r"\D*(\d+)", p or "")
    return m.group(1) if m else ""


def completeness(r):
    keys = [k for k in ("authors", "title", "container", "year", "volume", "issue", "pages", "doi", "publisher", "url") if r.get(k)]
    return len(keys) + (3 if not is_preprint(r) else 0) + (1 if r.get("origin") == "manuscript_list" else 0)


def dedup(recs):
    """Union-find over records. Returns (clusters, pairs) where clusters maps canonical rid -> member rids."""
    parent = {r["rid"]: r["rid"] for r in recs}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    pairs = []
    idx = {}
    for r in recs:
        for k in {"doi:" + r["doi"] if r.get("doi") else "", "fa:" + _first_author_key(r)[:5], "t:" + " ".join(sorted(U.tokens(r.get("title", "")))[:2]),
                  "y:" + (r.get("year") or "") + (r.get("pages") or "")[:4] if r.get("pages") else ""}:
            if k and len(k) > 3:
                idx.setdefault(k, []).append(r)
    seen = set()
    for k, group in idx.items():
        if len(group) > 60:
            continue
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                a, b = group[i], group[j]
                key = tuple(sorted((a["rid"], b["rid"])))
                if key in seen:
                    continue
                seen.add(key)
                dec, rule, ev = compare(a, b)
                if not dec:
                    continue
                # two entries of the same numbered list are both real list items: merging them changes numbering
                pairs.append({"a": a["rid"], "b": b["rid"], "decision": dec, "rule": rule, "evidence": ev})
                if dec == "merge":
                    ra, rb = find(a["rid"]), find(b["rid"])
                    if ra != rb:
                        parent[rb] = ra
    clusters = {}
    for r in recs:
        clusters.setdefault(find(r["rid"]), []).append(r["rid"])
    return clusters, pairs


def pick_canonical(members, recmap):
    return max(members, key=lambda rid: (completeness(recmap[rid]), -members.index(rid)))
