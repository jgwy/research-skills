"""LaTeX parsing, inventory and template-mapping transforms (stdlib only)."""
import re

UNNUMBERED_DEFAULT = ["acknowledg", "reference", "bibliograph", "funding", "data availab", "conflict",
                      "competing", "author contribution", "declaration", "appendix", "supplementary"]
FLOAT_ENVS = ("figure", "figure*", "table", "table*")
EQ_ENVS = ("equation", "equation*", "align", "align*", "gather", "gather*", "multline", "multline*",
           "eqnarray", "eqnarray*", "displaymath")


def strip_comments(s):
    out = []
    for line in s.split("\n"):
        m = re.search(r"(?<!\\)%", line)
        out.append(line[: m.start()] if m else line)
    return "\n".join(out)


def line_of(s, idx):
    return s.count("\n", 0, idx) + 1


def split_doc(s):
    """Return (preamble, body, tail) around \\begin{document} ... \\end{document}."""
    b = s.find("\\begin{document}")
    e = s.rfind("\\end{document}")
    if b < 0:
        return "", s, ""
    if e < 0:
        e = len(s)
    return s[: b], s[b + len("\\begin{document}"): e], s[e:]


def braced(s, i):
    """s[i] == '{' ; return (content, index after closing brace)."""
    if i >= len(s) or s[i] != "{":
        return None, i
    depth, j = 0, i
    while j < len(s):
        c = s[j]
        if c == "\\":
            j += 2
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return s[i + 1: j], j + 1
        j += 1
    return s[i + 1:], len(s)


def cmd_args(s, name):
    """All occurrences of \\name[opt]{arg}: list of (start, end, opt, arg)."""
    res = []
    for m in re.finditer(r"\\" + re.escape(name) + r"(?![A-Za-z])\s*(\*?)", s):
        j = m.end()
        opt = None
        while j < len(s) and s[j] in " \t":
            j += 1
        if j < len(s) and s[j] == "[":
            k = s.find("]", j)
            if k > 0:
                opt = s[j + 1: k]
                j = k + 1
        while j < len(s) and s[j] in " \t\n":
            j += 1
        if j < len(s) and s[j] == "{":
            arg, k = braced(s, j)
            res.append((m.start(), k, opt, arg, m.group(1)))
    return res


def envs(s, names):
    res = []
    for name in names:
        pat = re.compile(r"\\begin\{" + re.escape(name) + r"\}(.*?)\\end\{" + re.escape(name) + r"\}", re.S)
        for m in pat.finditer(s):
            res.append((m.start(), m.end(), name, m.group(1)))
    res.sort()
    return res


def plain(s):
    """Very rough LaTeX -> plain text for fidelity comparison."""
    s = strip_comments(s)
    s = re.sub(r"\\(begin|end)\{[^}]*\}(\[[^\]]*\])?(\{[^}]*\})?", " ", s)
    s = re.sub(r"\\(label|ref|eqref|cite[a-z]*|includegraphics|bibitem|usepackage|documentclass|"
               r"vspace|hspace|setlength|captionsetup|fontsize|selectfont|thanks|url|href|bibliographystyle|bibliography)\*?(\[[^\]]*\])?(\{[^}]*\})?(\{[^}]*\})?", " ", s)
    s = re.sub(r"\\[a-zA-Z]+\*?", " ", s)
    s = s.replace("~", " ").replace("$", " ").replace("{", " ").replace("}", " ").replace("\\", " ")
    s = re.sub(r"--+", "-", s)
    s = re.sub(r"[&_^]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def inventory(tex, fname="source.tex"):
    """Content units of a LaTeX document."""
    s = strip_comments(tex)
    pre, body, _ = split_doc(s)
    off = len(pre) + len("\\begin{document}") if "\\begin{document}" in s else 0
    inv = {"file": fname, "headings": [], "floats": [], "equations": [], "footnotes": [], "cites": [],
           "refs": [], "labels": [], "bibitems": [], "graphics": [], "title": None, "abstract": None,
           "keywords": None, "packages": [], "documentclass": None}
    dc = cmd_args(pre, "documentclass")
    if dc:
        inv["documentclass"] = {"opt": dc[0][2], "name": dc[0][3]}
    for st, en, opt, arg, star in cmd_args(pre, "usepackage"):
        for p in arg.split(","):
            inv["packages"].append({"name": p.strip(), "opt": opt})
    t = cmd_args(s, "title")
    if t:
        inv["title"] = t[0][3]
    a = envs(body, ["abstract"])
    if a:
        inv["abstract"] = a[0][3].strip()
    kw = re.search(r"(?:\\keywords\{([^}]*)\}|\\textbf\{Keywords?:?\}:?\s*([^\n]+)|Keywords?:\s*([^\n]+))", body)
    if kw:
        inv["keywords"] = next(g for g in kw.groups() if g).strip()
    for lvl, name in enumerate(["part", "chapter", "section", "subsection", "subsubsection", "paragraph"]):
        for st, en, opt, arg, star in cmd_args(body, name):
            lab = re.match(r"\s*\\label\{([^}]*)\}", body[en: en + 80])
            inv["headings"].append({"level": name, "title": arg.strip(), "starred": bool(star),
                                    "line": line_of(s, off + st), "pos": st, "label": lab.group(1) if lab else None})
    inv["headings"].sort(key=lambda h: h["pos"])
    for st, en, name, content in envs(body, FLOAT_ENVS):
        caps = cmd_args(content, "caption")
        cap = caps[0][3] if caps else None
        cap_pos = caps[0][0] if caps else -1
        body_pos = -1
        for key in ("\\includegraphics", "\\begin{tabular", "\\begin{tabularx", "\\begin{longtable", "\\input", "\\fbox"):
            k = content.find(key)
            if k >= 0 and (body_pos < 0 or k < body_pos):
                body_pos = k
        labs = re.findall(r"\\label\{([^}]*)\}", content)
        tabspec = re.search(r"\\begin\{tabular\*?\}(?:\{[^}]*\})?\{([^}]*)\}", content)
        inv["floats"].append({"env": name, "caption": cap, "label": labs[0] if labs else None,
                              "caption_first": (cap_pos >= 0 and body_pos >= 0 and cap_pos < body_pos),
                              "graphics": re.findall(r"\\includegraphics(?:\[[^\]]*\])?\{([^}]*)\}", content),
                              "vrules": bool(tabspec and "|" in tabspec.group(1)),
                              "hlines": content.count("\\hline"), "booktabs": "\\toprule" in content,
                              "line": line_of(s, off + st), "pos": st})
    for st, en, name, content in envs(body, EQ_ENVS):
        labs = re.findall(r"\\label\{([^}]*)\}", content)
        inv["equations"].append({"env": name, "label": labs[0] if labs else None, "line": line_of(s, off + st),
                                 "tex": re.sub(r"\s+", " ", re.sub(r"\\label\{[^}]*\}", "", content)).strip()})
    for m in re.finditer(r"\\\[(.*?)\\\]", body, re.S):
        inv["equations"].append({"env": "\\[", "label": None, "line": line_of(s, off + m.start()),
                                 "tex": re.sub(r"\s+", " ", m.group(1)).strip()})
    for st, en, opt, arg, star in cmd_args(body, "footnote"):
        inv["footnotes"].append({"text": arg, "line": line_of(s, off + st)})
    for m in re.finditer(r"\\cite[a-zA-Z]*\*?(?:\[[^\]]*\])*\{([^}]*)\}", body):
        for k in m.group(1).split(","):
            inv["cites"].append(k.strip())
    for m in re.finditer(r"\\(?:ref|eqref|autoref|cref|Cref|pageref)\{([^}]*)\}", body):
        inv["refs"].append(m.group(1))
    inv["labels"] = re.findall(r"\\label\{([^}]*)\}", body)
    for m in re.finditer(r"\\bibitem(?:\[[^\]]*\])?\{([^}]*)\}(.*?)(?=\\bibitem|\\end\{thebibliography\}|$)", body, re.S):
        inv["bibitems"].append({"key": m.group(1).strip(), "text": re.sub(r"\s+", " ", m.group(2)).strip(),
                                "line": line_of(s, off + m.start())})
    bibf = re.findall(r"\\(?:bibliography|addbibresource)\{([^}]*)\}", s)
    inv["bibfiles"] = bibf
    inv["graphics"] = re.findall(r"\\includegraphics(?:\[[^\]]*\])?\{([^}]*)\}", body)
    inv["comments_todo"] = len(re.findall(r"(?i)%\s*(todo|fixme|xxx)", tex))
    inv["counts"] = {
        "headings": len(inv["headings"]), "figures": sum(1 for f in inv["floats"] if f["env"].startswith("figure")),
        "tables": sum(1 for f in inv["floats"] if f["env"].startswith("table")),
        "equations": len(inv["equations"]), "footnotes": len(inv["footnotes"]),
        "citation_calls": len(inv["cites"]), "distinct_cited": len(set(inv["cites"])),
        "bibitems": len(inv["bibitems"]), "labels": len(inv["labels"]), "cross_refs": len(inv["refs"]),
        "graphics": len(inv["graphics"])}
    return inv


def body_text_for_compare(tex, first_heading=None):
    """Plain text of document body without bibliography (for word-level diff)."""
    s = strip_comments(tex)
    _, body, _ = split_doc(s)
    body = re.sub(r"\\begin\{thebibliography\}.*?\\end\{thebibliography\}", " ", body, flags=re.S)
    # floats are compared unit by unit (captions, graphics, labels); front matter by fields
    body = re.sub(r"\\begin\{(figure\*?|table\*?)\}.*?\\end\{\1\}", " ", body, flags=re.S)
    m = None
    if first_heading:
        m = re.search(r"\\(chapter|section|subsection|subsubsection)\*?\{" + re.escape(first_heading) + r"\}", body)
    m = m or re.search(r"\\(chapter|section|subsection)\*?\{", body)
    if m:
        body = body[m.start():]
    return plain(body)


# ---------------- reference parsing / formatting ----------------

AUTH_SPLIT = re.compile(r",\s*(?:and\s+|&\s*)?|\s+and\s+|;\s*")


def parse_reference(text):
    """Parse a Vancouver/APA/Elsevier-like reference into fields; returns dict or None.
    Recognised shapes (article): 'Authors. Title. Journal Year;Vol(Issue):Pages.', 'Authors. Title. Journal,
    Year, Vol: Pages.', 'Authors. Title. Journal Vol (Year) Pages.', 'Authors (Year) Title. Journal Vol: Pages.'
    Anything else is returned as type 'other' (kept verbatim by the formatter)."""
    t = re.sub(r"\s+", " ", text).strip()
    t = re.sub(r"^\[\d+\]\s*", "", t)
    t = re.sub(r"^\d+\.\s+", "", t)
    best = None
    for apa in (False, True):
        r = _parse_ref(t, apa)
        if r and r.get("type") == "article":
            r["raw"] = text
            return r
        if r and best is None:
            best = r
    if best:
        best["raw"] = text
    return best


def _parse_ref(t, apa):
    year = None
    if apa:
        m = re.match(r"^(?P<authors>[^.()]{2,300}?)\s*\((?P<year>\d{4})[a-z]?\)\.?\s*(?P<rest>.+)$", t)
        if not m:
            return None
        authors, year, rest = m.group("authors"), m.group("year"), m.group("rest")
        parts = re.split(r"(?<=[a-z0-9\)\?])\.\s+", rest, maxsplit=1)
        title = parts[0].strip()
        tail = parts[1] if len(parts) > 1 else ""
    else:
        parts = re.split(r"(?<=[a-z0-9\)\?\]A-Z])\.\s+(?=[A-Z0-9\"'])", t, maxsplit=2)
        if len(parts) < 3:
            return None
        authors, title, tail = parts[0], parts[1], parts[2]
    fields = {"authors_raw": authors.strip().rstrip("."), "title": title.strip().rstrip(".")}
    tail = tail.strip().rstrip(".")
    P = r"(?P<pages>[\w\-–]+(?:--\w+)?)"
    jm = (re.match(r"^(?P<journal>[^;0-9]+?)[\s,]+(?P<year>\d{4})\s*[;,]\s*(?P<vol>\d+)(?:\((?P<iss>[^)]+)\))?\s*[:,]\s*" + P + "$", tail)
          or re.match(r"^(?P<journal>[^;0-9]+?)[\s,]+(?P<vol>\d+)(?:\((?P<iss>[^)]+)\))?\s*\((?P<year>\d{4})\)[\s,:]*" + P + "$", tail)
          or re.match(r"^(?P<journal>[^;0-9]+?)[\s,]+(?P<vol>\d+)(?:\((?P<iss>[^)]+)\))?\s*[:,]\s*" + P + "$", tail))
    if jm:
        g = jm.groupdict()
        fields.update({"type": "article", "journal": g["journal"].strip().rstrip(","), "volume": g.get("vol"),
                       "issue": g.get("iss"), "pages": g.get("pages"), "year": g.get("year") or year})
    else:
        ym = re.search(r"(\d{4})[a-z]?\s*$", tail)
        fields.update({"type": "other", "publisher_etc": tail, "year": year or (ym.group(1) if ym else None)})
    alist = [a.strip() for a in AUTH_SPLIT.split(fields["authors_raw"]) if a.strip()]
    etal = False
    if alist and re.match(r"(?i)^et\.? al\.?$", alist[-1]):
        alist, etal = alist[:-1], True
    fields["authors"] = alist
    fields["source_et_al"] = etal or bool(re.search(r"(?i)et al", fields["authors_raw"]))
    if not fields["authors"] or not fields["title"]:
        return None
    return fields


def format_reference(f, pattern, author_limit=None, keep_first=None, et_al="et al."):
    """Render parsed fields with a pattern such as
    '{authors} ({year}) {title}. \\textit{{journal}} {volume}({issue}): {pages}.'"""
    authors = list(f["authors"])
    truncated = False
    if author_limit and len(authors) > author_limit:
        authors = authors[: (keep_first or author_limit)]
        truncated = True
    a = ", ".join(authors)
    if truncated or f.get("source_et_al"):
        a += ", " + et_al
    vals = {"authors": a, "title": f.get("title", ""), "journal": f.get("journal", ""),
            "volume": f.get("volume") or "", "issue": f.get("issue") or "", "pages": re.sub(r"(?<=\w)[-–](?=\w)", "--", f.get("pages") or ""),
            "year": f.get("year") or "", "publisher_etc": f.get("publisher_etc", "")}
    if f.get("type") != "article":
        pat_other = "{authors}. {title}. {publisher_etc}."
        out = pat_other.format(**vals)
    else:
        out = pattern
        for k, v in vals.items():
            out = out.replace("{" + k + "}", "\x00" + k + "\x01")
        for k, v in vals.items():
            out = out.replace("\x00" + k + "\x01", v)
        out = re.sub(r"\\textit\{\s*\}|\\emph\{\s*\}", "", out)
        out = re.sub(r"\(\s*\)", "", out)
    out = re.sub(r"\s+([,.;:])", r"\1", out)
    out = re.sub(r"\.\.+", ".", out)
    return re.sub(r"\s+", " ", out).strip(), truncated


# ---------------- transforms ----------------

def to_booktabs(content):
    """Convert one table float's tabular: drop vertical rules, map \\hline to booktabs rules."""
    changes = []

    def fix_spec(m):
        spec = m.group(2)
        new = spec.replace("|", "")
        if new != spec:
            changes.append("column spec {%s} -> {%s} (no vertical rules)" % (spec, new))
        return m.group(1) + "{" + new + "}"
    content = re.sub(r"(\\begin\{tabular\*?\}(?:\{[^}]*\})?)\{([^}]*)\}", fix_spec, content)
    n = content.count("\\hline")
    if n:
        idx = [m.start() for m in re.finditer(r"\\hline", content)]
        parts, last = [], 0
        for i, p in enumerate(idx):
            parts.append(content[last:p])
            if i == 0:
                parts.append("\\toprule")
            elif i == len(idx) - 1:
                parts.append("\\bottomrule")
            else:
                parts.append("\\midrule")
            last = p + len("\\hline")
        parts.append(content[last:])
        content = "".join(parts)
        changes.append("%d \\hline -> \\toprule/\\midrule/\\bottomrule" % n)
    return content, changes


def move_caption(content, where):
    """Move the caption (+ following label) of a float to the top ('above') or bottom ('below')."""
    caps = cmd_args(content, "caption")
    if not caps:
        return content, []
    st, en, opt, arg, star = caps[0]
    bpos = -1
    for key in ("\\includegraphics", "\\begin{tabular", "\\begin{tabularx", "\\begin{longtable", "\\fbox"):
        k = content.find(key)
        if k >= 0 and (bpos < 0 or k < bpos):
            bpos = k
    if bpos >= 0 and ((where == "above" and st < bpos) or (where == "below" and st > bpos)):
        return content, []  # already on the required side
    tail = content[en:]
    lab = re.match(r"\s*\\label\{[^}]*\}", tail)
    if lab:
        en += lab.end()
    block = content[st:en].strip()
    rest = content[:st] + content[en:]
    rest = re.sub(r"\n\s*\n\s*\n", "\n\n", rest)
    lines = rest.split("\n")
    if where == "above":
        # after \centering if present, else at the start
        m = re.search(r"\\centering\s*\n?", rest)
        k = m.end() if m else 0
        while k < len(rest) and rest[k] in " \n":
            k += 1
        new = rest[:k] + block + "\n" + rest[k:]
    else:
        new = rest.rstrip() + "\n" + block + "\n"
    if new.strip() == content.strip():
        return content, []
    return new, ["caption moved %s the float body" % where]


def pattern_from_example(raw):
    """Turn a template's example reference entry into a field pattern, e.g.
    'Kowal T, Ennis R (1987) Lichen cover on slate roofs. \\textit{Roof Lichen Bulletin} 14(2): 55--61.' ->
    '{authors} ({year}) {title}. \\textit{{journal}} {volume}({issue}): {pages}.'  Returns None if not parseable."""
    txt = re.sub(r"\s+", " ", raw).strip()
    f = parse_reference(re.sub(r"\\(?:textit|emph|textbf)\{([^}]*)\}", r"\1", txt))
    if not f or f.get("type") != "article":
        return None
    out = txt
    a = f["authors_raw"]
    i = out.find(a)
    if i < 0:
        return None
    out = out[:i] + "\x00A" + out[i + len(a):]
    for key, val in (("title", f.get("title")), ("journal", f.get("journal")), ("volume", f.get("volume")),
                     ("year", f.get("year")), ("issue", f.get("issue")), ("pages", f.get("pages"))):
        if not val:
            continue
        j = out.find(val)
        if j < 0:
            return None
        out = out[:j] + "\x00" + key + "\x01" + out[j + len(val):]
    out = out.replace("\x00A", "{authors}")
    out = re.sub("\x00(\\w+)\x01", lambda m: "{" + m.group(1) + "}", out)
    out = re.sub(r"\{authors\}[,.]?\s*et al\.?", "{authors}", out)
    return out


def parse_with_pattern(text, pattern):
    """Inverse of format_reference for entries produced with `pattern`; returns dict or None."""
    if not pattern:
        return None
    rx = ""
    i = 0
    for m in re.finditer(r"\{(authors|title|journal|volume|issue|year|pages|publisher_etc)\}", pattern):
        rx += re.escape(pattern[i:m.start()])
        rx += "(?P<%s>.+?)" % m.group(1)
        i = m.end()
    rx += re.escape(pattern[i:].rstrip(".")) + r"\.?$"
    rx = rx.replace("\\ ", "\\s*")
    mm = re.match(rx, re.sub(r"\s+", " ", text).strip())
    if not mm:
        return None
    d = mm.groupdict()
    a = d.get("authors", "")
    etal = bool(re.search(r"(?i)et al", a))
    a = re.sub(r"(?i),?\s*et al\.?", "", a)
    d["authors"] = [x.strip() for x in AUTH_SPLIT.split(a) if x.strip()]
    d["source_et_al"] = etal
    return d
