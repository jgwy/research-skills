"""Boolean search-string tester (stdlib only).

Evaluates a database search string (AND / OR / NOT, quotes, brackets, * wildcards, common field tags) against the
title + abstract text of the supplied records. It approximates what the string would retrieve from a database index:
field tags are ignored (everything is matched against title + abstract), controlled-vocabulary tags are matched as
free text, and date/language limit clauses are treated as satisfied (the protocol window is checked separately).
"""
import re

_LIMIT = re.compile(r"(?i)^(pubyear|py|year|publication_year|submitteddate|date|dp|la|lang|language|from_publication_date|"
                    r"to_publication_date|filter|limit|doctype|type)\b")


_LIMIT_FIELD = r"(?:[A-Za-z_]*(?:DATE|date|YEAR|Year|year)[A-Za-z_]*|LANG|LANGUAGE|lang|language|LA|la|PY|py|DT|DOCTYPE|" \
               r"PUB_TYPE|SRC|type|doctype|filter|submittedDate|from-pub-date|until-pub-date)"


def tokenize(q):
    q = q.replace("\u201c", '"').replace("\u201d", '"')
    # limit clauses (dates, language, type) are satisfied by construction: replace them by a TRUE marker
    q = re.sub(r"\b" + _LIMIT_FIELD + r"\s*[:=]\s*(\[[^\]]*\]|\([^)]*\)|\"[^\"]*\"|[^\s()]+)", " __TRUE__ ", q)
    q = re.sub(r"(?i)\b(PUBYEAR|PY|year)\s*(>=|<=|>|<|=)\s*\d{4}", " __TRUE__ ", q)
    q = re.sub(r"\d{4}(/\d\d(/\d\d)?)?\s*(:\s*\d{4}(/\d\d(/\d\d)?)?)?\s*\[(dp|pdat|edat|Date - Publication)\]", " __TRUE__ ", q, flags=re.I)
    q = re.sub(r"\b(english|eng)\s*\[(la|lang|language)\]", " __TRUE__ ", q, flags=re.I)
    q = re.sub(r"\[[^\]]{1,40}\]", " ", q)                      # [tiab] [MeSH Terms] ...
    q = re.sub(r"(?i)\b(TITLE-ABS-KEY|TITLE-ABS|TITLE|ABS|KEY|TS|TI|AB|ALL)\s*[=(]\s*", lambda m: "(" if m.group(0).rstrip().endswith("(") else " ", q)
    q = re.sub(r"\b[A-Za-z_][A-Za-z_.\-]{0,30}\s*:(?!//)\s*", " ", q)      # any remaining field prefix (ti:, TITLE_ABS:, abs:)
    q = re.sub(r"\b[A-Za-z_][A-Za-z_.\-]{0,30}=(?=\S)", " ", q)             # query.bibliographic=...
    q = q.replace("&&", " AND ").replace("||", " OR ").replace("&", " AND ").replace("|", " OR ")
    toks, i = [], 0
    while i < len(q):
        c = q[i]
        if c.isspace() or c == ",":
            i += 1
        elif c in "()":
            toks.append(c); i += 1
        elif c == '"':
            j = q.find('"', i + 1)
            j = len(q) if j < 0 else j
            toks.append(("P", q[i + 1:j])); i = j + 1
        else:
            j = i
            while j < len(q) and not q[j].isspace() and q[j] not in '()"':
                j += 1
            w = q[i:j]; i = j
            up = w.upper()
            if w == "__TRUE__":
                toks.append(("W", "__TRUE__"))
            elif up in ("AND", "OR", "NOT", "ANDNOT", "AND_NOT"):
                toks.append("NOT" if up.startswith("AND") and up != "AND" else up)
            elif w in ("-",):
                toks.append("NOT")
            elif w.startswith("-") and len(w) > 1:
                toks += ["NOT", ("W", w[1:])]
            else:
                toks.append(("W", w))
    return toks


def _term_rx(t):
    t = t.strip().strip("'").lower()
    if not t:
        return None
    parts = [re.escape(x) for x in re.split(r"\s+", t)]
    rx = r"[\s\-]+".join(parts).replace(r"\*", r"\w*").replace(r"\?", r"\w?").replace(r"\$", r"\w*")
    return re.compile(r"(?<![a-z0-9])" + rx + (r"" if t.endswith("*") else r"(?![a-z0-9])"))


class _P:
    def __init__(self, toks):
        self.t, self.i = toks, 0

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else None

    def take(self):
        x = self.peek(); self.i += 1; return x

    def expr(self):
        node = self.term()
        while self.peek() == "OR":
            self.take(); node = ("OR", node, self.term())
        return node

    def term(self):
        node = self.factor()
        while True:
            p = self.peek()
            if p == "AND":
                self.take(); node = ("AND", node, self.factor())
            elif p == "NOT":
                self.take(); node = ("AND", node, ("NOT", self.factor()))
            elif p is not None and p not in (")", "OR"):
                node = ("AND", node, self.factor())       # implicit AND
            else:
                return node

    def factor(self):
        p = self.take()
        if p == "NOT":
            return ("NOT", self.factor())
        if p == "(":
            n = self.expr()
            if self.peek() == ")":
                self.take()
            return n
        if isinstance(p, tuple):
            txt = p[1]
            if p[0] == "W" and (txt == "__TRUE__" or _LIMIT.match(txt) or re.fullmatch(r"[\d:\-\[\]<>=./TOto]+", txt) or re.search(r"\d{4}", txt) and ":" in txt):
                return ("TRUE",)
            rx = _term_rx(txt)
            return ("T", rx) if rx else ("TRUE",)
        return ("TRUE",)


def compile_query(q):
    toks = tokenize(q or "")
    if not toks:
        raise ValueError("empty string")
    if toks.count("(") != toks.count(")"):
        raise ValueError("unbalanced brackets")
    return _P(toks).expr()


def match(node, text):
    k = node[0]
    if k == "TRUE":
        return True
    if k == "T":
        return bool(node[1].search(text))
    if k == "NOT":
        return not match(node[1], text)
    if k == "AND":
        return match(node[1], text) and match(node[2], text)
    return match(node[1], text) or match(node[2], text)


def test_strings(strings, records):
    """strings: list of dicts with database/string; records: list of dicts with rid/title/abstract."""
    out = []
    for s in strings:
        q = s.get("string") or s.get("query") or ""
        row = {"database": s.get("database") or s.get("db"), "matched": [], "error": None}
        try:
            node = compile_query(q)
            for r in records:
                txt = (str(r.get("title") or "") + " \n " + str(r.get("abstract") or "")).lower()
                if match(node, txt):
                    row["matched"].append(r["rid"])
        except (ValueError, RecursionError, re.error) as e:
            row["error"] = str(e)
        out.append(row)
    return out
