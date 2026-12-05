"""Verify a parsed graph spec against the source registry and build the canonical (aligned) graph.

Severity: ERROR (must fix: unverifiable quote, wrong-source citation, unknown id, number absent from the cited
paragraph, cross-paper synthesis, instance-level cross-paper merge), WARN (should fix), INFO (auto-repairs).
"""
import re
from difflib import SequenceMatcher
from decimal import Decimal, InvalidOperation

from kg_io import norm, squash
from kg_spec import INSTANCE_TYPES, EFFECT_RELS, CROSS_OK

NUM_RE = re.compile(r"(?<![A-Za-z0-9.\-])[-+−]?\d+(?:[.,]\d+)*(?:\s?%)?")
HEDGE_RE = re.compile(r"\b(may|might|could|possibly|likely|suggests?|suggested|appears?|seems?|potentially|presumably|hypothesi[sz]e)\b|可能|提示|推测|或许", re.I)
CITE_RE = re.compile(r"\[\d+(?:[–\-,\s]*\d+)*\]|\bet al\.|\(\s*[A-Z][A-Za-z\-]+(?: et al\.)?,? \d{4}\)|previous(?:ly)? (?:stud|report)|prior stud|have (?:shown|reported)|has been (?:shown|reported)|研究表明|文献报道")
STAT_RE = re.compile(r"\bp\s*[<=>≤]\s*0?\.\d|\bCI\b|95%|\bt\s*=|\bF\s*=|\bR2|\bR\^?2|\bχ2|X2\s*=|\bOR\b|\bHR\b|\d\s*%|±", re.I)


def numbers_in(s):
    out = []
    for m in NUM_RE.finditer(s or ""):
        t = m.group(0).replace(" ", "").replace("−", "-").lstrip("+").rstrip("%")
        if re.fullmatch(r"-?\d", t):
            continue
        out.append(t)
    return out


LITERAL = re.compile(r"(?<![\d.])(?P<value>[-+]?(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)(?:e[-+]?\d+)?)(?!\d|\.\d)",re.I)

def number_supported(num, text):
    try:
        expected = Decimal(norm(num).replace(",","").rstrip("%"))
    except InvalidOperation:
        return False
    return any(Decimal(m.group('value').replace(",","")) == expected for m in LITERAL.finditer(norm(text)))


def science_markers(text):
    """Punctuation can distinguish opposite signs, inequalities or different measurements."""
    return [m.group() for m in re.finditer(r"[<>≤≥±]=?|[-+]?\d+(?:\.\d+)?(?:e[-+]?\d+)?",text)]


def match_quote(quote, text):
    q, t = norm(quote), norm(text)
    if not q:
        return "none", 0.0
    offset = t.find(q)
    while offset >= 0:
        end = offset + len(q)
        left_cut = q[0].isdigit() and offset and t[offset-1] in "+-0123456789."
        right_cut = q[-1].isdigit() and (t[end:end+1].isdigit() or
                    (t[end:end+1] == "." and t[end+1:end+2].isdigit()))
        if not (left_cut or right_cut):
            return "exact", 1.0
        offset = t.find(q,offset+1)
    if q in t:
        return "partial-numeric-token", 0.0
    segs = [s.strip() for s in re.split(r"\.\.\.|…|\[\.\.\.\]", q) if len(s.strip()) >= 4]
    if len(segs) > 1:
        pos = 0
        for s in segs:
            i = t.find(s, pos)
            if i < 0:
                break
            pos = i + len(s)
        else:
            return "ellipsis", 1.0
    qs, ts = squash(quote), squash(text)
    if len(qs) >= 8 and qs in ts and not science_markers(q):
        return "formula-tolerant", 0.97
    sm = SequenceMatcher(None, q, t, autojunk=False)
    m = sm.find_longest_match(0, len(q), 0, len(t))
    score = m.size / max(1, len(q))
    if score >= 0.6:
        win = t[max(0, m.b - m.a - 5): max(0, m.b - m.a - 5) + len(q) + 10]
        score = max(score, SequenceMatcher(None, q, win, autojunk=False).ratio())
    if score >= 0.9:
        start = max(0, m.b - m.a)
        local = t[start:start+len(q)]
        if science_markers(q) != science_markers(local):
            return "conflicting-value-or-operator", score
        return "fuzzy", score
    return ("weak" if score >= 0.6 else "none"), score


class Checker:
    def __init__(self, spec, reg):
        self.spec, self.reg = spec, reg
        self.findings = []
        self.repairs = []
        self.ents = {}

    def add(self, sev, where, msg):
        self.findings.append({"severity": sev, "where": where, "msg": msg})

    # ------------------------------------------------------------ evidence
    def check_ev(self, where, ev, default_S, allowed_S=None):
        """Resolve and verify evidence items. Returns list of verified evidence dicts."""
        out = []
        for refs, quote in ev:
            for i, ref in enumerate(refs):
                S, pid = self.reg.resolve(ref, default_S)
                if S is None and allowed_S and quote:
                    # ambiguous bare id on a cross-paper item: pick the allowed paper whose paragraph holds the quote
                    for S2 in sorted(allowed_S):
                        S3, p3 = self.reg.resolve(ref, S2)
                        if S3 and match_quote(quote, self.reg.text(S3, p3))[0] in ("exact", "ellipsis", "formula-tolerant", "fuzzy"):
                            S, pid = S3, p3
                            break
                if S is None:
                    self.add("ERROR", where, pid)
                    continue
                if allowed_S and S not in allowed_S:
                    self.add("ERROR", where, "evidence %s:%s belongs to %s, but this item is about %s: cite the paper the item comes from"
                             % (S, pid, S, "/".join(sorted(allowed_S))))
                q = quote if i == 0 else None
                item = {"source": S, "source_id": self.reg.sources[S]["source_id"], "paragraph_id": pid, "quote": q or "",
                        "match": "ref-only"}
                if q:
                    st, sc = match_quote(q, self.reg.text(S, pid))
                    if st in ("exact", "ellipsis", "formula-tolerant", "fuzzy"):
                        item["match"] = st
                        if st == "fuzzy":
                            fixed = exact_window(q, self.reg.text(S, pid))
                            if fixed:
                                self.repairs.append("%s: quote corrected to the source wording %s:%s (%r -> %r)" % (where, S, pid, q[:50], fixed[:50]))
                                item["quote"], item["match"], item["quote_as_written"] = fixed, "exact", q
                    else:
                        hit = None
                        for p2, txt in self.reg.source_text(S):
                            s2, _ = match_quote(q, txt)
                            if s2 in ("exact", "ellipsis", "formula-tolerant"):
                                hit = p2
                                break
                        if hit:
                            self.repairs.append("%s: quote re-anchored %s:%s -> %s:%s" % (where, S, pid, S, hit))
                            item["paragraph_id"], item["match"], item["reanchored_from"] = hit, "exact", pid
                        else:
                            other = None
                            for S2 in self.reg.sources:
                                if S2 == S:
                                    continue
                                for p2, txt in self.reg.source_text(S2):
                                    if match_quote(q, txt)[0] in ("exact", "ellipsis", "formula-tolerant"):
                                        other = (S2, p2)
                                        break
                                if other:
                                    break
                            xml = self.reg.sources[S].get("_xml_text") or ""
                            if other:
                                self.add("ERROR", where, "quote is from %s:%s, not from %s: wrong-source citation (%s)"
                                         % (other[0], other[1], S, q[:60]))
                                item["match"] = "wrong-source"
                            elif xml and match_quote(q, xml)[0] in ("exact", "ellipsis", "formula-tolerant"):
                                item["match"] = "publisher-xml"
                                self.add("WARN", where, "quote found only in the publisher XML of %s, not in paragraph %s" % (S, pid))
                            else:
                                self.add("ERROR", where, "quote not found in %s:%s (best %.2f): copy the exact words: %s"
                                         % (S, pid, sc, q[:80]))
                                item["match"] = "not-found"
                    if CITE_RE.search(q):
                        item["cites_other_work"] = True
                    if HEDGE_RE.search(q):
                        item["hedged"] = True
                out.append(item)
        return out

    def check_numbers(self, where, text, ev_items, basis):
        if basis == "I":
            return
        txt = " ".join(self.reg.text(e["source"], e["paragraph_id"]) for e in ev_items)
        for n in numbers_in(text):
            if not number_supported(n, txt):
                self.add("ERROR", where, "number %s does not occur in the cited paragraph(s) %s" % (
                    n, ",".join("%s:%s" % (e["source"], e["paragraph_id"]) for e in ev_items) or "(none)"))

    # ------------------------------------------------------------ entities
    def run(self):
        sp = self.spec
        for p in sp["problems"]:
            self.add("WARN", "spec", p)
        for e in sp["entities"]:
            w = "entity %s (line %d)" % (e["id"], e["line"])
            if e["id"] in self.ents:
                self.add("ERROR", w, "duplicate entity id")
                continue
            S = e["id"].split(".")[0]
            if S not in self.reg.sources:
                self.add("ERROR", w, "id must start with a source alias (%s)" % "/".join(self.reg.sources))
                continue
            if not e["type"]:
                self.add("WARN", w, "unknown type %r, kept as Concept" % e["type_raw"])
                e["type"] = "Concept"
            basis = e["kv"].get("basis") or ("F" if any(q for _, q in e["ev"]) else ("S" if e["ev"] else "N"))
            evs = self.check_ev(w, e["ev"], S, {S})
            if not evs and e["type"] not in ("Paper", "Researcher"):
                self.add("ERROR", w, "no evidence: add @<paragraph_id> \"verbatim words\"")
            if basis == "I" and not e["kv"].get("reason"):
                self.add("ERROR", w, "(I) needs reason=")
            self.check_numbers(w, e["name"] + " " + e["kv"].get("value", ""), evs, basis)
            aliases = [a.strip() for a in re.split(r"[;；]", e["kv"].get("alias", "")) if a.strip()]
            # surface check: the name or an alias should occur in the paper (entity really appears)
            names = [e["name"]] + aliases
            src_txt = norm(" ".join(t for _, t in self.reg.source_text(S)))
            found = [n for n in names if len(norm(n)) >= 2 and norm(n) in src_txt]
            if e["type"] not in ("Finding", "Conclusion", "Limitation", "Hypothesis", "Paper") and not found and basis != "I":
                self.add("WARN", w, "neither the name nor an alias occurs verbatim in %s: use the paper's own term (add alias=)" % S)
            voice = e["kv"].get("voice") or ("cited" if any(x.get("cites_other_work") for x in evs) else "author")
            self.ents[e["id"]] = {"id": e["id"], "source": S, "type": e["type"], "name": e["name"], "aliases": aliases,
                                  "surface_found": found, "basis": basis, "voice": voice, "evidence": evs,
                                  "value": e["kv"].get("value", ""), "note": e["kv"].get("note", ""), "line": e["line"]}
        self.check_relations()
        self.check_alignment()
        self.check_gaps()
        self.check_semantics()
        return self

    # ------------------------------------------------------------ semantic flags (r5)
    THRESH_RE = re.compile(r"(?:(?:greater|more|higher|larger|less|lower|smaller|fewer)\s+than|over|exceed\w*|at least|up to|by(?: about| approximately| nearly)?)\s+(?:\d+\.\d+|\d+\s*(?:%|percentage points|points|fold|times))", re.I)

    AGAINST_OWN = re.compile(r"(higher|better|greater|superior|outperform\w*|exceed\w*)\b[^.;]{0,60}\bthan (our|the proposed|this)\b", re.I)

    def check_semantics(self):
        conf = {}
        for g in self.gaps:
            if g["kind"] == "conflict" and g["evidence"]:
                x = g["evidence"][0]  # the contested statement; later locations are the comparison values
                conf[(x["source"], x["paragraph_id"])] = g["text"]
        neutral = {"compared_with", "contradicts", "related_to", "distinct_from", "authored_by"}
        for r in self.rels:
            hit = [conf[(x["source"], x["paragraph_id"])] for x in r["evidence"] if (x["source"], x["paragraph_id"]) in conf]
            if hit and r["type"] not in neutral and r["strength"] != "source-conflict":
                self.add("WARN", "%s -%s-> %s (line %d)" % (r["src"], r["type"], r["dst"], r["line"]),
                         "SOURCE CONTEXT: this paragraph contains a recorded conflict. Check this edge's own proposition; "
                         "set strength=source-conflict and explain cond=/reason= only when the conflict affects this edge. "
                         "Keep uncontested outcomes and quantities distinct. For unresolved direction use compared_with.")
            if r["type"] in ("outperforms", "underperforms") and any(self.AGAINST_OWN.search(x.get("quote") or "") for x in r["evidence"]):
                self.add("WARN", "%s -%s-> %s (line %d)" % (r["src"], r["type"], r["dst"], r["line"]),
                         "DIRECTION: the quote says another model did better than the authors' own model. Check the direction word by word; "
                         "if the paper elsewhere states the opposite, add a gap kind=conflict citing this paragraph first and use compared_with")
            ts = self.ents.get(r["src"], {}).get("type")
            td = self.ents.get(r["dst"], {}).get("type")
            if r["type"] == "cites" and (r["cross_paper"] or "Paper" not in (ts, td)):
                self.add("WARN", "%s -cites-> %s (line %d)" % (r["src"], r["dst"], r["line"]),
                         "cites means a paper cites a work. Shared resource names or future-work proposals use related_to with reason=, "
                         "or a typed relation the sentence states")
            if r["type"] == "part_of" and (ts in ("Dataset", "Material", "Sample", "Instrument") or
                                           re.search(r"feed|input|preprocess|construct|convert|supplies", r.get("cond", ""), re.I)):
                self.add("WARN", "%s -part_of-> %s (line %d)" % (r["src"], r["dst"], r["line"]),
                         "part_of is a structural component. Data or a preprocessing step that supplies a model is input_to")
        seen, shown = set(), 0
        items = [x for e in self.ents.values() if e.get("voice") != "cited" for x in e["evidence"]] + \
                [x for r in self.rels if r.get("voice") != "cited" for x in r["evidence"]]
        for x in items:
            key = (x["source"], x["paragraph_id"])
            q = x.get("quote") or ""
            m = self.THRESH_RE.search(q)
            if not m or key in seen or key in conf or shown >= 8:
                continue
            seen.add(key)
            shown += 1
            self.add("WARN", "%s:%s" % key, "ARITHMETIC: the author states \"%s\". Recompute it from the reported table/result values "
                     "(subtract or divide the exact numbers). If the numbers disagree, add a gap kind=conflict quoting both "
                     "locations and the arithmetic; keep the statement as the author's claim" % m.group(0))

    # ------------------------------------------------------------ relations
    def check_relations(self):
        self.rels = []
        seen = set()
        for k, r in enumerate(self.spec["relations"], 1):
            w = "relation %s -> %s (line %d)" % (r["src"], r["dst"], r["line"])
            a, b = self.ents.get(r["src"]), self.ents.get(r["dst"])
            if not a or not b:
                self.add("ERROR", w, "unknown endpoint %s" % (r["src"] if not a else r["dst"]))
                continue
            if not r["type_ok"]:
                self.add("WARN", w, "relation type %r not in the vocabulary (docs/SCHEMA.md); kept as related_to" % r["type"])
                r["type"] = "related_to"
            key = (r["src"], r["type"], r["dst"], r["kv"].get("cond", ""))
            if key in seen:
                self.add("WARN", w, "duplicate relation")
                continue
            seen.add(key)
            basis = r["kv"].get("basis") or ("F" if any(q for _, q in r["ev"]) else ("S" if r["ev"] else "N"))
            cross = a["source"] != b["source"]
            allowed = {a["source"], b["source"]}
            evs = self.check_ev(w, r["ev"], a["source"] if not cross else None, allowed)
            if not evs:
                self.add("ERROR", w, "no evidence for the relation")
            if basis == "I" and not r["kv"].get("reason"):
                self.add("ERROR", w, "(I) needs reason=")
            if cross:
                if r["type"] not in CROSS_OK:
                    self.add("ERROR", w, "cross-paper relation of type %s: results, samples and conditions of two papers must not be "
                             "fused; use compared_with / consistent_with / contradicts / related_to with (I) reason= and evidence from both papers" % r["type"])
                if {e["source"] for e in evs} != allowed:
                    self.add("ERROR", w, "cross-paper relation needs evidence from both %s" % " and ".join(sorted(allowed)))
                if basis == "F":
                    basis = "S"
            if r["type"] in EFFECT_RELS and not any(e.get("quote") for e in evs):
                self.add("ERROR", w, "%s needs a verbatim quote that states the effect" % r["type"])
            if r["type"] == "causes" and not cross:
                self.add("WARN", w, "'causes' only when the paper states causation (experimental design); otherwise associated_with")
            self.check_numbers(w, r["kv"].get("cond", ""), evs, basis)
            hedged = any(e.get("hedged") for e in evs)
            voice = r["kv"].get("voice") or ("cited" if any(e.get("cites_other_work") for e in evs) else "author")
            quant = any(e.get("quote") and STAT_RE.search(e["quote"]) for e in evs)
            strength = r["kv"].get("strength") or (
                "inferred" if basis == "I" else "cross-paper-comparison" if cross else "secondary-report" if voice == "cited"
                else "hedged" if hedged else "direct-quantitative" if quant else "direct")
            self.rels.append({"id": "R%d" % (len(self.rels) + 1), "src": r["src"], "dst": r["dst"], "type": r["type"],
                              "symmetric": r["sym"], "cond": r["kv"].get("cond", ""), "basis": basis, "voice": voice,
                              "strength": strength, "reason": r["kv"].get("reason", ""), "cross_paper": cross,
                              "source": a["source"] if not cross else "+".join(sorted(allowed)), "evidence": evs,
                              "note": r["kv"].get("note", ""), "line": r["line"]})

    # ------------------------------------------------------------ alignment
    def check_alignment(self):
        self.align = []
        for al in self.spec["alignment"]:
            w = "%s %s (line %d)" % (al["op"], " ".join(al["ids"]), al["line"])
            ids = [i for i in al["ids"] if i in self.ents]
            for i in al["ids"]:
                if i not in self.ents:
                    self.add("ERROR", w, "unknown entity %s" % i)
            if len(ids) < 2:
                self.add("ERROR", w, "needs two known entity ids")
                continue
            ents = [self.ents[i] for i in ids]
            srcs = {e["source"] for e in ents}
            evs = self.check_ev(w, al["ev"], None, srcs) if al["ev"] else []
            if al["op"] != "merge" and ({e["source"] for e in evs if e.get("quote")} != srcs):
                self.add("ERROR", w, "alignment decision needs a defining quote from each endpoint's paper; "
                         "a reason without the endpoint evidence is not a sourced alignment edge")
            if al["op"] == "merge":
                types = {e["type"] for e in ents}
                if len(srcs) > 1 and types & INSTANCE_TYPES:
                    self.add("ERROR", w, "%s are paper-specific objects (%s): the same words in two papers are not the same "
                             "sample/cohort/result; use 'related' or 'distinct'" % (" ".join(ids), "/".join(sorted(types & INSTANCE_TYPES))))
                    continue
                if len(types) > 1:
                    self.add("WARN", w, "merging different types %s" % "/".join(sorted(types)))
                if not al["reason"]:
                    self.add("ERROR", w, "merge needs basis=<why these are the same object>")
                if len(srcs) > 1 and {e["source"] for e in evs} != srcs:
                    self.add("WARN", w, "merge evidence should quote both papers (the definition/use of the term in each)")
                if "Dataset" in types and len(srcs) > 1:
                    self.add("WARN", w, "same dataset name in two papers: merge only when name and version/source are stated in both")
            elif not al["reason"]:
                self.add("WARN", w, "%s needs reason=" % al["op"])
            self.align.append({"op": al["op"], "ids": ids, "reason": al["reason"], "evidence": evs, "sources": sorted(srcs),
                               "line": al["line"]})
        # contradictory decisions on the same pair
        ops = {}
        for a in self.align:
            for i, x in enumerate(a["ids"]):
                for y in a["ids"][i + 1:]:
                    ops.setdefault(tuple(sorted((x, y))), set()).add(a["op"])
        for pair, o in ops.items():
            if "merge" in o and len(o) > 1:
                self.add("ERROR", "alignment %s/%s" % pair, "pair is both merged and %s: keep one decision" % "/".join(sorted(o - {"merge"})))
            elif {"distinct", "related"} <= o:
                self.add("WARN", "alignment %s/%s" % pair, "pair is both distinct and related: 'related' already means different objects; keep one line")
        # unresolved cross-paper candidates
        decided = set()
        for a in self.align:
            for x in a["ids"]:
                for y in a["ids"]:
                    decided.add((x, y))
        self.candidates = []
        es = list(self.ents.values())
        for i, x in enumerate(es):
            for y in es[i + 1:]:
                if x["source"] == y["source"] or (x["id"], y["id"]) in decided:
                    continue
                why = same_term(x, y)
                if why:
                    self.candidates.append({"ids": [x["id"], y["id"]], "why": why, "types": [x["type"], y["type"]]})
        for c in self.candidates:
            self.add("WARN", "alignment", "unreviewed candidate %s ~ %s (%s): add merge / distinct / related with a reason"
                     % (c["ids"][0], c["ids"][1], c["why"]))
        # within-paper duplicates
        for i, x in enumerate(es):
            for y in es[i + 1:]:
                if x["source"] == y["source"] and x["type"] == y["type"] and norm(x["name"]) == norm(y["name"]) and (x["id"], y["id"]) not in decided:
                    self.add("WARN", "%s/%s" % (x["id"], y["id"]), "same name and type inside one paper: duplicate node?")

    def check_gaps(self):
        self.gaps = []
        for g in self.spec["gaps"]:
            evs = self.check_ev("gap line %d" % g["line"], g["ev"], None) if g["ev"] else []
            self.gaps.append({"text": g["text"], "kind": g["kind"] or "unclear", "evidence": evs})


def exact_window(quote, text):
    """Return the source substring that a fuzzy quote paraphrases (same span, source wording), or None."""
    q, t = norm(quote), norm(text)
    blocks = [b for b in SequenceMatcher(None, q, t, autojunk=False).get_matching_blocks() if b.size >= 3]
    if not blocks:
        return None
    start = max(0, blocks[0].b - blocks[0].a)
    end = min(len(t), blocks[-1].b + blocks[-1].size + (len(q) - blocks[-1].a - blocks[-1].size))
    words = t[start:end].split()
    if len(words) < 2:
        return None
    # expand to whole words of the original text, keep its case and spacing
    import unicodedata as _u
    orig = _u.normalize("NFKC", text)
    pat = r"\S*" + r"\s+".join(re.escape(w) for w in words[1:-1] or words) + r"\S*"
    m = re.search(pat, orig, re.I) if len(words) > 2 else None
    if m is None:
        return None
    cand = orig[max(0, m.start() - 0):m.end()]
    # include the first/last word partially matched
    left = orig[:m.start()].split()
    right = orig[m.end():].split()
    out = ((left[-1] + " ") if left and len(words) > 2 else "") + cand + ((" " + right[0]) if right and len(words) > 2 else "")
    return out.strip() if SequenceMatcher(None, q, norm(out)).ratio() >= 0.85 else None


def _abbr(s):
    w = re.findall(r"[A-Za-z]+", s)
    return "".join(x[0] for x in w).lower() if len(w) >= 2 else ""


def same_term(x, y):
    nx = {norm(n) for n in [x["name"]] + x["aliases"] if len(norm(n)) >= 2}
    ny = {norm(n) for n in [y["name"]] + y["aliases"] if len(norm(n)) >= 2}
    if nx & ny:
        return "same name/alias: %s" % sorted(nx & ny)[0]
    for a in nx:
        for b in ny:
            if len(a) >= 3 and len(b) >= 3 and (a == _abbr(b) or b == _abbr(a)):
                return "abbreviation %s ~ %s" % (a, b)
            if len(a) > 5 and len(b) > 5:
                ta, tb = set(re.findall(r"\w+", a)), set(re.findall(r"\w+", b))
                if ta and tb and len(ta & tb) / len(ta | tb) >= 0.75:
                    return "near-identical wording: %s ~ %s" % (a, b)
    return ""


def build_graph(chk, sources):
    """Canonical graph: merged members share one node whose id is the earliest member id (stable ids)."""
    order = {s["alias"]: i for i, s in enumerate(sources)}
    parent = {i: i for i in chk.ents}

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for a in chk.align:
        if a["op"] != "merge":
            continue
        ids = sorted(a["ids"], key=lambda i: (order.get(chk.ents[i]["source"], 9), chk.ents[i]["line"]))
        for o in ids[1:]:
            ra, rb = find(ids[0]), find(o)
            if ra != rb:
                keep, drop = sorted([ra, rb], key=lambda i: (order.get(chk.ents[i]["source"], 9), chk.ents[i]["line"]))
                parent[drop] = keep
    nodes = {}
    for i, e in chk.ents.items():
        r = find(i)
        n = nodes.setdefault(r, {"id": r, "type": chk.ents[r]["type"], "name": chk.ents[r]["name"], "aliases": [],
                                 "members": [], "sources": [], "evidence": [], "voice": chk.ents[r]["voice"],
                                 "basis": chk.ents[r]["basis"], "value": chk.ents[r]["value"], "note": chk.ents[r]["note"]})
        n["members"].append(i)
        if e["source"] not in n["sources"]:
            n["sources"].append(e["source"])
        for nm in [e["name"]] + e["aliases"]:
            if nm != n["name"] and nm not in n["aliases"]:
                n["aliases"].append(nm)
        n["evidence"].extend(dict(x, member=i) for x in e["evidence"])
    for n in nodes.values():
        n["sources"].sort(key=lambda s: order.get(s, 9))
        n["merged"] = len(n["members"]) > 1
    edges = []
    for r in chk.rels:
        edges.append(dict(r, src=find(r["src"]), dst=find(r["dst"]), src_member=r["src"], dst_member=r["dst"]))
    for a in chk.align:
        if a["op"] in ("related", "distinct"):
            x, y = find(a["ids"][0]), find(a["ids"][1])
            if x != y:
                edges.append({"id": "A%d" % (len(edges) + 1), "src": x, "dst": y, "type": "related_to" if a["op"] == "related" else "distinct_from",
                              "symmetric": True, "cond": "", "basis": "S", "voice": "curator", "strength": "alignment-decision",
                              "reason": a["reason"], "cross_paper": len(a["sources"]) > 1, "source": "+".join(a["sources"]),
                              "evidence": a["evidence"], "note": "", "alignment": True})
    return {"nodes": nodes, "edges": edges, "find": find}
