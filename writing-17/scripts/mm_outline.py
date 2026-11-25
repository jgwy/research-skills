"""Parser for the evidence-anchored mind-map outline (MMO) format. See docs/OUTLINE_FORMAT.md.

A node line:      <indent>- <label> [ROLE](BASIS) {id} @REF[,REF] "verbatim quote" || note
A relation line:  {a} -> {b} : <type> (BASIS) @REF "quote" || note      (inside '## relations')
Gap line:         - <text> | kind=missing|conflict|unclear|scope @REF  (inside '## gaps')
Confirm line:     - <text> @REF                                        (inside '## confirm')
Note line:        - <free text>                                        (inside '## notes')
Header:           key: value lines before the first node (title, purpose, audience, language, mode, source, max_nodes)
"""
import re

ROLES = {
    "ROOT": "root topic",
    "Q": "research question / problem / issue",
    "B": "background / motivation / context",
    "K": "concept / term / definition",
    "H": "hypothesis / assumption / theory",
    "M": "method / approach / technique / design",
    "E": "experiment setup / material / sample / variable / condition",
    "D": "data / metric / measurement / criterion",
    "R": "result / finding / observation (usually quantitative)",
    "C": "conclusion / claim / decision",
    "L": "limitation / caveat / assumption boundary",
    "G": "gap / open question / future work",
    "T": "task / action item / to-do / step",
    "P": "plan / milestone / phase / deliverable",
    "A": "actor / owner / stakeholder / source author",
    "X": "risk / conflict / disagreement / inconsistency",
    "S": "structural grouping node (category heading)",
}
BASES = {"F": "fact (verbatim-supported by a quote)",
         "S": "summary (condenses the cited passages)",
         "I": "inference (map author's reasoning; not stated in the source)",
         "N": "navigation (structural heading, no factual content)"}
RELATIONS = {
    "causes": "A causes / produces B (causal, A -> B; direction unspecified)",
    "increases": "treatment/factor A significantly increases indicator B (state the statistic in the quote/note)",
    "decreases": "treatment/factor A significantly decreases indicator B",
    "no_effect": "A was tested and had NO significant effect on / association with B (a reported null result)",
    "associated_with": "A is statistically associated with B in observational data (no causal claim; give the direction in the label or note)",
    "enables": "A makes B possible / is a prerequisite of B",
    "depends_on": "A requires B / A is conditional on B",
    "supports": "A is evidence for claim B",
    "contradicts": "A conflicts with / weakens B",
    "compares": "A is compared or contrasted with B (symmetric)",
    "precedes": "A happens before B (time / process order)",
    "addresses": "method/solution A addresses problem B",
    "measures": "metric/test A measures property B",
    "limits": "A is a limitation/risk constraining B",
    "cites": "A refers to / builds on source B",
    "part_of": "A is a component of B (use sparingly; the tree already expresses this)",
    "alternative_to": "A is an alternative option to B",
}
REL_ALIASES = {
    "cause": "causes", "leads_to": "causes", "导致": "causes", "引起": "causes",
    "increase": "increases", "improves": "increases", "raises": "increases", "提高": "increases", "增加": "increases", "升高": "increases", "促进": "increases",
    "decrease": "decreases", "reduces": "decreases", "lowers": "decreases", "suppresses": "decreases", "降低": "decreases", "减少": "decreases", "抑制": "decreases", "下降": "decreases",
    "associated": "associated_with", "association": "associated_with", "correlates": "associated_with", "correlated": "associated_with", "相关": "associated_with", "关联": "associated_with", "正相关": "associated_with", "负相关": "associated_with",
    "none": "no_effect", "无显著关联": "no_effect", "无关联": "no_effect", "no_change": "no_effect", "null": "no_effect", "noeffect": "no_effect", "无影响": "no_effect", "无显著影响": "no_effect", "无效应": "no_effect", "无差异": "no_effect",
    "enable": "enables", "allows": "enables", "使能": "enables", "支撑": "enables",
    "depends": "depends_on", "requires": "depends_on", "依赖": "depends_on", "需要": "depends_on",
    "support": "supports", "evidence_for": "supports", "支持": "supports", "证据": "supports", "验证": "supports",
    "conflict": "contradicts", "conflicts": "contradicts", "contradict": "contradicts", "冲突": "contradicts", "矛盾": "contradicts",
    "compare": "compares", "contrast": "compares", "vs": "compares", "versus": "compares", "对比": "compares", "比较": "compares",
    "before": "precedes", "then": "precedes", "next": "precedes", "先于": "precedes", "时序": "precedes",
    "solves": "addresses", "address": "addresses", "解决": "addresses", "针对": "addresses",
    "measure": "measures", "tests": "measures", "测量": "measures", "评价": "measures",
    "limit": "limits", "constrains": "limits", "限制": "limits",
    "cite": "cites", "references": "cites", "引用": "cites",
    "partof": "part_of", "组成": "part_of",
    "alternative": "alternative_to", "替代": "alternative_to",
}
SYMMETRIC = {"compares", "alternative_to"}

QUOTE_RE = re.compile(r'"([^"]+)"|“([^”]+)”|「([^」]+)」|『([^』]+)』')
REF_RE = re.compile(r"(?<![\w@])@([A-Za-z0-9_.:#\-一-鿿]+(?:\s*,\s*[A-Za-z0-9_.:#\-]+)*)")
ID_RE = re.compile(r"\{([A-Za-z0-9_\-]+)\}")
ROLE_RE = re.compile(r"\[(ROOT|[A-Z])\]")
BASIS_RE = re.compile(r"\((F|S|I|N)\)")
SECTION_RE = re.compile(r"^\s*#{1,3}\s*(relations?|links?|关系|gaps?|缺口|confirm(?:ations?)?|人工确认|notes?|说明|requirements?|要求|checks?)\s*$", re.I)


def _strip_tokens(text):
    quotes = [next(g for g in m.groups() if g is not None).strip() for m in QUOTE_RE.finditer(text)]
    text = QUOTE_RE.sub(" ", text)
    refs = []
    for m in REF_RE.finditer(text):
        refs += [r.strip().rstrip(".,;") for r in m.group(1).split(",") if r.strip()]
    text = REF_RE.sub(" ", text)
    ids = ID_RE.findall(text)
    text = ID_RE.sub(" ", text)
    roles = ROLE_RE.findall(text)
    text = ROLE_RE.sub(" ", text)
    bases = BASIS_RE.findall(text)
    text = BASIS_RE.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip(" -:：|")
    return text, quotes, refs, ids, roles, bases


def parse(src):
    """Parse outline text. Returns dict(header, nodes, relations, gaps, confirms, notes, problems)."""
    header, nodes, relations, gaps, confirms, notes, problems, requirements = {}, [], [], [], [], [], [], []
    section = "nodes"
    stack = []  # (indent, node)
    auto = 0
    in_header = True
    # blank out HTML comments (possibly multi-line) but keep line numbers
    src = re.sub(r"<!--.*?-->", lambda m: "\n" * m.group(0).count("\n"), src, flags=re.S)
    for ln, raw in enumerate(src.splitlines(), 1):
        line = raw.rstrip()
        if not line.strip() or line.strip().startswith("<!--") or line.strip() == "---":
            continue
        ms = SECTION_RE.match(line)
        if ms:
            key = ms.group(1).lower()
            section = ("relations" if key.startswith(("relation", "link", "关系")) else
                       "gaps" if key.startswith(("gap", "缺口")) else
                       "confirm" if key.startswith(("confirm", "人工")) else
                       "requirements" if key.startswith(("requirement", "要求", "check")) else
                       "notes")
            in_header = False
            continue
        if line.lstrip().startswith("#"):
            continue  # other headings are ignored (comments)
        if in_header and section == "nodes":
            mh = re.match(r"^([A-Za-z_]+)\s*[:：]\s*(.*)$", line.strip())
            if mh and not line.lstrip().startswith(("-", "*", "+")):
                header[mh.group(1).lower()] = mh.group(2).strip()
                continue
        body_note = ""
        if "||" in line:
            line, body_note = line.split("||", 1)
            body_note = body_note.strip()
        if section == "relations":
            m = re.match(r"^\s*[-*+]?\s*(.+?)\s*(<->|-{1,2}>|=>|→)\s*(.+?)\s*[:：]\s*([^@\"“(]+?)\s*(\(.*|@.*|\".*|“.*)?$", line)
            if not m:
                problems.append(f"line {ln}: relation not understood (expected '{{a}} -> {{b}} : type @REF \"quote\"'): {raw.strip()[:80]}")
                continue
            a, arrow, b, rtype, rest = m.groups()
            rest = rest or ""
            _, quotes, refs, _, _, bases = _strip_tokens(rest)
            rt = rtype.strip().lower().replace(" ", "_").replace("-", "_")
            rt = REL_ALIASES.get(rt, rt)
            relations.append({"a": a.strip(), "b": b.strip(), "type": rt, "symmetric": arrow == "<->" or rt in SYMMETRIC,
                              "quotes": quotes, "refs": refs, "basis": bases[0] if bases else None, "note": body_note, "line": ln})
            continue
        if section == "requirements":
            t = re.sub(r"^\s*[-*+]\s*", "", line).strip()
            if not t:
                continue
            mn = re.search(r"\|\s*min\s*=\s*(\d+)", t)
            t2 = re.sub(r"\|\s*min\s*=\s*\d+", "", t)
            text, _, targets = (t2.partition("=>") if "=>" in t2 else (t2, "", ""))
            requirements.append({"text": text.strip(), "targets": ID_RE.findall(targets),
                                 "min": int(mn.group(1)) if mn else 1, "line": ln})
            continue
        if section in ("gaps", "confirm", "notes"):
            t = re.sub(r"^\s*[-*+]\s*", "", line).strip()
            if not t:
                continue
            kind = None
            mk = re.search(r"\|\s*kind\s*=\s*([A-Za-z_]+)", t)
            if mk:
                kind = mk.group(1).lower()
                t = t[:mk.start()].strip() + " " + t[mk.end():].strip()
            text, quotes, refs, _, _, _ = _strip_tokens(t)
            item = {"text": text.strip(" |"), "refs": refs, "quotes": quotes, "note": body_note, "line": ln}
            if section == "gaps":
                item["kind"] = kind or "missing"
                gaps.append(item)
            elif section == "confirm":
                confirms.append(item)
            else:
                notes.append(item)
            continue
        m = re.match(r"^(\s*)[-*+]\s+(.*)$", line)
        if not m:
            if in_header:
                problems.append(f"line {ln}: ignored (not a header 'key: value' or a '- node' line): {raw.strip()[:80]}")
            else:
                problems.append(f"line {ln}: ignored (not a '- node' line): {raw.strip()[:80]}")
            continue
        in_header = False
        indent = len(m.group(1).replace("\t", "    "))
        label, quotes, refs, ids, roles, bases = _strip_tokens(m.group(2))
        auto += 1
        nid = ids[0] if ids else f"n{auto}"
        node = {"id": nid, "label": label, "role": roles[0] if roles else None, "basis": bases[0] if bases else None,
                "refs": refs, "quotes": quotes, "note": body_note, "line": ln, "children": [], "explicit_id": bool(ids)}
        while stack and stack[-1][0] >= indent:
            stack.pop()
        node["_par"] = stack[-1][1] if stack else None
        stack.append((indent, node))
        nodes.append(node)
    # make ids unique (object references keep the tree intact while renaming)
    seen = set()
    for n in nodes:
        if n["id"] in seen:
            k = 2
            while f"{n['id']}_{k}" in seen:
                k += 1
            problems.append(f"line {n['line']}: duplicate id {{{n['id']}}} renamed to {{{n['id']}_{k}}}")
            n["id"] = f"{n['id']}_{k}"
        seen.add(n["id"])
    roots = [n for n in nodes if n["_par"] is None]
    if len(roots) > 1:
        title = header.get("title") or "Mind map"
        synth = {"id": "root" if "root" not in seen else "root_0", "label": title, "role": "ROOT", "basis": "N",
                 "refs": [], "quotes": [], "note": "", "line": 0, "children": [], "_par": None,
                 "explicit_id": True, "synthetic": True}
        for r in roots:
            r["_par"] = synth
        nodes.insert(0, synth)
        problems.append(f"{len(roots)} top-level items found; wrapped under a synthetic root '{title}' "
                        "(write exactly one root item to control it)")
    for n in nodes:
        n["children"] = []
    for n in nodes:
        par = n.pop("_par")
        n["parent"] = par["id"] if par else None
        if par:
            par["children"].append(n["id"])
    if nodes and nodes[0]["parent"] is None and not nodes[0]["role"]:
        nodes[0]["role"] = "ROOT"
    return {"header": header, "nodes": nodes, "relations": relations, "gaps": gaps, "confirms": confirms,
            "notes": notes, "problems": problems, "requirements": requirements}


def resolve_ref_node(token, nodes):
    """Resolve a relation endpoint: {id}, id, or a (normalised) label."""
    t = token.strip()
    m = ID_RE.fullmatch(t)
    if m:
        t = m.group(1)
    by_id = {n["id"]: n for n in nodes}
    if t in by_id:
        return by_id[t]
    low = re.sub(r"\s+", "", t.lower())
    for n in nodes:
        if re.sub(r"\s+", "", n["label"].lower()) == low:
            return n
    cands = [n for n in nodes if low and low in re.sub(r"\s+", "", n["label"].lower())]
    if len(cands) == 1:
        return cands[0]
    return None
