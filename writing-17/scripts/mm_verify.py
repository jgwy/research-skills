"""Evidence verification, structural lint and coverage analysis for a parsed outline.

Findings have a severity: ERROR (must fix: unsupported fact, unknown source id, broken link, duplicate),
WARN (should fix: weak structure, missing role coverage), INFO (stats / auto-repairs).
Auto-repairs are applied in place and recorded so they show up in the change log.
"""
import re
from difflib import SequenceMatcher

from mm_io import norm, has_cjk, unit_alias_map
from mm_outline import RELATIONS, ROLES, resolve_ref_node

NUM_RE = re.compile(r"(?<![A-WYZa-wyz0-9.\-])[-+±]?\d+(?:[.,]\d+)*(?:\s?%)?")
GENERIC = {"其他", "其它", "相关内容", "概述", "简介", "总结", "小结", "内容", "介绍", "引言", "方法", "结果", "讨论",
           "misc", "other", "others", "overview", "introduction", "summary", "content", "details", "various", "etc"}
MODE_ROLES = {
    "paper": [("Q", "research question/problem"), ("M", "method/approach"), ("R", "results/findings"),
              ("C", "conclusions"), ("L", "limitations")],
    "review": [("Q", "review question/scope"), ("K", "concepts/themes"), ("R", "findings per theme"),
               ("X", "conflicts/disagreements"), ("G", "gaps/future work")],
    "experiment": [("Q", "objective/question"), ("E", "variables/conditions/controls"), ("T", "steps"),
                   ("D", "metrics/decision criteria"), ("X", "risks")],
    "project": [("Q", "goal"), ("P", "milestones/deliverables"), ("T", "tasks"), ("A", "owners"), ("X", "risks")],
    "meeting": [("Q", "agenda issues"), ("C", "decisions"), ("X", "disagreements"), ("T", "action items"),
                ("A", "owners")],
    "concept": [("K", "concepts"), ("K", "concepts")],
}


def numbers_in(s):
    out = []
    for m in NUM_RE.finditer(s or ""):
        t = m.group(0).replace(" ", "").replace("±", "").lstrip("+")
        t = t.rstrip("%")
        if re.fullmatch(r"-?\d+", t) and len(t.lstrip("-")) == 1:
            continue  # single digits are too ambiguous (list numbering, 'Fig 3')
        out.append(t)
    return out


def number_supported(num, text):
    t = norm(text).replace(",", "")
    n = num.replace(",", "")
    variants = {n, n.lstrip("-")}
    try:
        f = float(n)
        if f == int(f):
            variants.add(str(int(f)))
        variants.add(("%g" % f))
    except ValueError:
        pass
    for v in variants:
        if re.search(r"(?<![\d.])" + re.escape(v) + r"(?![\d])", t):
            return True
    return False


def match_quote(quote, text):
    """Return (status, score). status: exact | ellipsis | fuzzy | weak | none."""
    q, t = norm(quote), norm(text)
    if not q:
        return "none", 0.0
    if q in t:
        return "exact", 1.0
    segs = [s.strip() for s in re.split(r"\.\.\.|…|\[\.\.\.\]", q) if len(s.strip()) >= 4]
    if len(segs) > 1:
        pos, ok = 0, True
        for s in segs:
            i = t.find(s, pos)
            if i < 0:
                ok = False
                break
            pos = i + len(s)
        if ok:
            return "ellipsis", 1.0
    sm = SequenceMatcher(None, q, t, autojunk=False)
    m = sm.find_longest_match(0, len(q), 0, len(t))
    score = m.size / max(1, len(q))
    if score >= 0.6:
        # check a window around the best match for overall similarity
        start = max(0, m.b - m.a - 5)
        win = t[start:start + len(q) + 10]
        r = SequenceMatcher(None, q, win, autojunk=False).ratio()
        score = max(score, r)
    if score >= 0.88:
        return "fuzzy", score
    if score >= 0.6:
        return "weak", score
    return "none", score


_ADVICE_HEAD = re.compile(r"使用要点|使用建议|使用提示|写作提示|引用要点|引用提示|注意事项|how to (use|cite)|usage|for the reader|reader notes", re.I)


def _is_advice(n, byid):
    """Gap nodes and everything under a usage/advice heading."""
    if n.get("role") == "G":
        return True
    p = byid.get(n.get("parent"))
    while p is not None:
        if _ADVICE_HEAD.search(p.get("label") or ""):
            return True
        p = byid.get(p.get("parent"))
    return False


class Checker:
    def __init__(self, model, units, mode="paper", max_nodes=90, min_nodes=12):
        self.m, self.units = model, units
        self.by_id = {u["id"]: u for u in units}
        self.alias = unit_alias_map(units)
        self.mode = mode
        self.max_nodes, self.min_nodes = max_nodes, min_nodes
        self.findings, self.repairs = [], []

    def f(self, sev, code, msg, where=None):
        self.findings.append({"severity": sev, "code": code, "message": msg, "where": where})
        if sev == "ERROR" and where and where.startswith("node {"):
            nid = where[6:where.index("}")]
            for n in self.m["nodes"]:
                if n["id"] == nid:
                    n["_error"] = code

    def canon(self, ref):
        r = ref.strip()
        if r in self.by_id:
            return r
        return self.alias.get(r) or self.alias.get(r.lower())

    # -------------------------------------------------------------- evidence
    def _locate(self, quote, prefer):
        """Search every unit for a quote; prefer structured (non-PDF) units and the cited ones."""
        best = (None, "none", 0.0)
        order = list(prefer) + [u["id"] for u in self.units if u["id"] not in prefer]
        for uid in order:
            st, sc = match_quote(quote, self.by_id[uid]["text"])
            rank = {"exact": 3, "ellipsis": 3, "fuzzy": 2, "weak": 1, "none": 0}[st]
            brank = {"exact": 3, "ellipsis": 3, "fuzzy": 2, "weak": 1, "none": 0}[best[1]]
            if rank > brank or (rank == brank and sc > best[2] + 0.02):
                if rank == brank and best[0] and self.by_id[best[0]].get("type") != "pdf-paragraph" \
                        and self.by_id[uid].get("type") == "pdf-paragraph":
                    continue
                best = (uid, st, sc)
            if rank == 3 and uid in prefer:
                break
        return best

    def verify_item(self, item, kind, where):
        """Verify refs + quotes of a node or relation. Fills item['evidence'] list and item['verified']."""
        refs, bad = [], []
        for r in item.get("refs", []):
            c = self.canon(r)
            (refs if c else bad).append(c or r)
        for b in bad:
            self.f("ERROR", "unknown_ref", f"{kind} cites @{b}, which is not a source id in the material", where)
        ev = []
        for q in item.get("quotes", []):
            uid, st, sc = self._locate(q, refs)
            if st in ("exact", "ellipsis", "fuzzy"):
                if refs and uid not in refs:
                    self.repairs.append({"where": where, "action": "relocated_quote", "from": refs, "to": uid,
                                         "quote": q[:80]})
                    self.f("INFO", "relocated", f"quote found in {uid}, not in cited {','.join(refs)}; evidence re-anchored to {uid}", where)
                ev.append({"source_id": uid, "quote": q, "match": st, "score": round(sc, 2),
                           "section": self.by_id[uid].get("section"), "page": self.by_id[uid].get("page"),
                           "file": self.by_id[uid].get("file")})
            else:
                ev.append({"source_id": refs[0] if refs else None, "quote": q, "match": "unverified", "score": round(sc, 2)})
                self.f("ERROR", "quote_not_found",
                       f"quote not found verbatim in the material (best similarity {sc:.2f}{', near ' + uid if uid and st == 'weak' else ''}): \"{q[:70]}\" -> copy the exact source wording or drop the quote and mark (S)",
                       where)
        quoted = {e["source_id"] for e in ev}
        for r in refs:
            if r not in quoted:
                ev.append({"source_id": r, "quote": None, "match": "ref_only", "section": self.by_id[r].get("section"),
                           "page": self.by_id[r].get("page"), "file": self.by_id[r].get("file")})
        item["evidence"] = ev
        item["verified"] = any(e["match"] in ("exact", "ellipsis", "fuzzy") for e in ev)
        return ev

    def run(self):
        m = self.m
        nodes = m["nodes"]
        by = {n["id"]: n for n in nodes}
        for p in m.get("problems", []):
            self.f("WARN", "parse", p)
        if not nodes:
            self.f("ERROR", "empty", "outline has no nodes")
            return self.summary()
        # -------- nodes
        _byid = {n["id"]: n for n in nodes}
        for n in nodes:
            where = f"node {{{n['id']}}} '{n['label'][:30]}' (line {n['line']})"
            if not n["label"]:
                self.f("ERROR", "empty_label", "node has no label text", where)
            if not n["role"]:
                n["role"] = "S" if n["children"] and not n["refs"] and not n["quotes"] else ("ROOT" if n["parent"] is None else "S" if not n["refs"] else "R")
                n["role_inferred"] = True
            if n["role"] not in ROLES:
                self.f("WARN", "role", f"unknown role [{n['role']}]", where)
            self.verify_item(n, "node", where)
            if not n["basis"]:
                n["basis"] = ("F" if n["verified"] else "S" if n["evidence"] else "N" if n["role"] in ("S", "ROOT") else None)
                n["basis_inferred"] = True
            if n["basis"] == "F" and _is_advice(n, _byid):
                # advice / usage guidance / proposed gaps combine facts: a quote proves only what it quotes
                if not n.get("basis_inferred"):
                    self.f("WARN", "basis_advice", "advice, usage or gap node marked (F); recorded as (S) summary "
                           "(a quote proves only the fact it quotes)", where)
                n["basis"] = "S" if n["evidence"] else "I"
                n["basis_adjusted"] = "advice/usage/gap nodes are summaries or inferences, never facts"
            if n["basis"] is None:
                if n["role"] in ("G", "T", "P", "H") and n.get("note"):
                    n["basis"] = "I"
                else:
                    n["basis"] = "I"
                    self.f("ERROR", "no_evidence",
                           "content node without @REF evidence: add @SOURCE_ID (+ short verbatim quote), or mark (I) with a '|| reason' note, or make it a [S] heading",
                           where)
            if n["basis"] == "F" and not n["verified"]:
                self.f("ERROR", "fact_unverified", "marked (F) but no verified verbatim quote", where)
            if n["basis"] == "I" and not n.get("note"):
                self.f("WARN", "inference_no_reason", "(I) inference node needs a '|| reason' note naming its basis", where)
            if n["basis"] == "S" and not n["evidence"] and not n["children"]:
                self.f("ERROR", "summary_no_ref", "(S) summary leaf must cite @REF", where)
            # numbers must be in the cited sources
            if n["role"] not in ("S", "ROOT") or n["evidence"]:
                srcs = " ".join((e.get("quote") or "") + " " + self.by_id.get(e["source_id"], {}).get("text", "")
                                for e in n["evidence"] if e.get("source_id"))
                bad = [x for x in numbers_in(n["label"]) if not number_supported(x, srcs)]
                if bad and n["basis"] != "I":
                    self.f("ERROR", "number_unsupported",
                           f"number(s) {', '.join(bad)} in the label do not occur in the cited source text; fix the value or cite the paragraph that states it",
                           where)
                elif bad:
                    self.f("WARN", "number_inferred", f"inferred number(s) {', '.join(bad)} not in sources (allowed for (I) only; say how it was derived)", where)
            # label hygiene
            lab = n["label"]
            width = sum(2 if has_cjk(c) else 1 for c in lab)
            if width > 96:
                self.f("WARN", "long_label", f"label is long ({width} width units); keep a node to one idea, move detail to '|| note' or children", where)
            if n["children"] == [] and norm(lab) in GENERIC:
                self.f("WARN", "generic_leaf", f"generic leaf label '{lab}' carries no content", where)
        # -------- structure
        root = next(n for n in nodes if n["parent"] is None)
        depth = {root["id"]: 0}
        order = [root]
        for n in order:
            for c in n["children"]:
                depth[c] = depth[n["id"]] + 1
                order.append(by[c])
        maxd = max(depth.values())
        N = len(nodes)
        if N > self.max_nodes:
            self.f("WARN", "node_explosion", f"{N} nodes > budget {self.max_nodes}: merge siblings or move detail into notes; previews will also add an overview page")
        if N < self.min_nodes:
            self.f("WARN", "too_small", f"only {N} nodes; the map probably misses required content")
        if maxd > 5:
            self.f("WARN", "too_deep", f"depth {maxd} > 5; flatten chains")
        for n in nodes:
            k = len(n["children"])
            where = f"node {{{n['id']}}} '{n['label'][:30]}'"
            if k > 9:
                self.f("WARN", "wide", f"{k} children (> 9): group them under 2-4 intermediate headings", where)
            if k == 1 and n["parent"] is not None and by[n["children"][0]]["children"] == []:
                self.f("INFO", "single_child", "single child: consider merging it into the parent", where)
        top = root["children"]
        if len(top) < 3 and N > 15:
            self.f("WARN", "few_branches", f"root has only {len(top)} main branches; a mind map reads best with 4-8")
        if len(top) > 9:
            self.f("WARN", "many_branches", f"root has {len(top)} main branches (> 9); group them")
        # duplicates
        labs = {}
        for n in nodes:
            key = norm(n["label"])
            if key in labs and n["role"] != "S":
                self.f("ERROR", "duplicate", f"duplicate label also at {{{labs[key]}}}: merge or distinguish", f"node {{{n['id']}}} '{n['label'][:30]}'")
            labs.setdefault(key, n["id"])
        items = [(n["id"], norm(n["label"])) for n in nodes if len(n["label"]) >= 6]
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                a, b = items[i][1], items[j][1]
                if a != b and abs(len(a) - len(b)) < 8 and SequenceMatcher(None, a, b).ratio() >= 0.88:
                    self.f("WARN", "near_duplicate", f"near-duplicate labels {{{items[i][0]}}} / {{{items[j][0]}}}")
        # role coverage for the mode
        present = {n["role"] for n in nodes}
        for code, what in MODE_ROLES.get(self.mode, []):
            if code not in present:
                self.f("WARN", "coverage_role", f"mode '{self.mode}' expects {what} nodes [{code}] but none is tagged; add them if the material has them, else record the gap in '## gaps'")
        # -------- relations
        tree_pairs = {(n["parent"], n["id"]) for n in nodes if n["parent"]}
        for r in m["relations"]:
            where = f"relation line {r['line']} '{r['a'][:20]} -> {r['b'][:20]}'"
            na, nb = resolve_ref_node(r["a"], nodes), resolve_ref_node(r["b"], nodes)
            if not na or not nb:
                self.f("ERROR", "relation_endpoint", f"endpoint not found: {r['a'] if not na else r['b']} (use {{id}} of an existing node)", where)
                r["valid"] = False
                continue
            r["a_id"], r["b_id"] = na["id"], nb["id"]
            r["valid"] = True
            if na["id"] == nb["id"]:
                self.f("ERROR", "relation_self", "relation from a node to itself", where)
                r["valid"] = False
            if (na["id"], nb["id"]) in tree_pairs or (nb["id"], na["id"]) in tree_pairs:
                self.f("WARN", "relation_redundant", "relation duplicates a parent-child edge; keep cross-links for non-tree relations", where)
            if r["type"] not in RELATIONS:
                self.f("WARN", "relation_type", f"unknown relation type '{r['type']}' (allowed: {', '.join(RELATIONS)})", where)
            self.verify_item(r, "relation", where)
            if not r["basis"]:
                r["basis"] = "F" if r["verified"] else "S" if r["evidence"] else None
            if r["basis"] is None:
                r["basis"] = "I"
                self.f("ERROR", "relation_no_evidence",
                       "relation has no evidence: cite @REF (+ quote) stating the link, or mark (I) with '|| reason', or delete it", where)
            elif r["basis"] == "I" and not r.get("note"):
                self.f("WARN", "inference_no_reason", "(I) relation needs a '|| reason' note", where)
            if r["basis"] == "F" and not r["verified"]:
                self.f("ERROR", "fact_unverified", "relation marked (F) without verified quote", where)
        seen = set()
        for r in m["relations"]:
            if r.get("valid"):
                key = (r["a_id"], r["b_id"], r["type"])
                if key in seen:
                    self.f("WARN", "relation_dup", f"duplicate relation {key}")
                seen.add(key)
        # -------- gaps / confirms
        for g in m["gaps"] + m["confirms"]:
            self.verify_item(g, "gap", f"gap line {g['line']}")
        self.findings = [x for x in self.findings if not (x["code"] == "unknown_ref" and False)]
        return self.summary(depth=maxd, root=root)

    # -------------------------------------------------------------- coverage
    def coverage(self):
        cited = set()
        for n in self.m["nodes"]:
            cited |= {e["source_id"] for e in n.get("evidence", []) if e.get("source_id")}
        for r in self.m["relations"]:
            cited |= {e["source_id"] for e in r.get("evidence", []) if e.get("source_id")}
        prim = [u for u in self.units if u.get("type") != "pdf-paragraph"] or self.units
        prim = [u for u in prim if not u.get("ref")] or prim
        sections = {}
        for u in prim:
            s = u.get("section") or "(none)"
            sections.setdefault(s, [0, 0])
            sections[s][0] += 1
            if u["id"] in cited:
                sections[s][1] += 1
        uncited_numeric = []
        for u in prim:
            if u["id"] in cited:
                continue
            nums = numbers_in(u["text"])
            if len(nums) >= 3 or u.get("type") in ("table",):
                uncited_numeric.append({"id": u["id"], "section": u.get("section"), "type": u.get("type"),
                                        "numbers": len(nums), "start": u["text"][:90]})
        uncited_numeric.sort(key=lambda x: -x["numbers"])
        sec_uncited = [s for s, (tot, c) in sections.items() if c == 0 and tot >= 1]
        return {"units_total": len(prim), "units_cited": len([u for u in prim if u["id"] in cited]),
                "sections": {s: {"units": t, "cited": c} for s, (t, c) in sections.items()},
                "sections_uncited": sec_uncited, "uncited_numeric_units": uncited_numeric[:15]}

    def summary(self, depth=None, root=None):
        sev = {"ERROR": 0, "WARN": 0, "INFO": 0}
        for x in self.findings:
            sev[x["severity"]] += 1
        nodes = self.m["nodes"]
        content = [n for n in nodes if n["role"] not in ("S", "ROOT")]
        return {
            "errors": sev["ERROR"], "warnings": sev["WARN"], "infos": sev["INFO"],
            "nodes": len(nodes), "content_nodes": len(content), "depth": depth,
            "main_branches": len(root["children"]) if root else 0,
            "relations": len([r for r in self.m["relations"] if r.get("valid")]),
            "nodes_with_verified_quote": len([n for n in content if n.get("verified")]),
            "nodes_with_evidence": len([n for n in content if n.get("evidence")]),
            "basis_counts": {b: len([n for n in nodes if n.get("basis") == b]) for b in "FSIN"},
            "role_counts": {r: len([n for n in nodes if n.get("role") == r]) for r in ROLES if any(n.get("role") == r for n in nodes)},
            "auto_repairs": len(self.repairs),
        }
