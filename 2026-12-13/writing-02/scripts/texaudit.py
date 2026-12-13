#!/usr/bin/env python3
"""texaudit: static checks of a LaTeX project against itself and against the case material (stdlib only).

Usage
  python3 texaudit.py [PROJECT_DIR] [--source /app/work/source/ALL.txt]

PROJECT_DIR defaults to /app/output/latex; --source defaults to /app/work/source/DATA.txt, the srcdump text of every
material except LaTeX sources (.tex/.bib/.cls/.sty), so a supplied project is checked against the data, not itself.
Checks (each finding has file:line):
  numbers   every number typeset in the body (text, tables, captions, math) that does not occur in the material
  percent   digit followed by an unescaped % (LaTeX silently drops the rest of the line)
  escapes   unescaped & _ # in running text
  labels    \\ref/\\eqref/\\autoref/\\cref to undefined labels; labels of equations/tables/figures never referenced
  cites     \\cite keys missing from the .bib; .bib entries never cited; duplicate .bib keys; entries without
            author/title/year
  tables    rows whose cell count differs from the tabular column spec
  floats    \\includegraphics files that do not exist; floats without \\caption or \\label
  provenance text that looks like an internal note typeset in the PDF (TODO, unit ids, "src:")
Writes /app/output/build/audit.json and prints a compact list. It reports; it never edits files.
"""
import json
import os
import re
import sys
from pathlib import Path
from supplied_inputs import literal_bibitems

OUT = Path(os.environ.get("TB_OUT", "/app/output"))


def rd(p):
    try:
        return Path(p).read_text(encoding="utf-8", errors="replace")
    except Exception:
        return ""


def strip_comment(ln):
    return re.sub(r"(?<!\\)%.*", "", ln)


def norm_num(s):
    s = s.replace("\u2212", "-").replace("\u2013", "-").replace(",", "").replace("{,}", "").replace("\\,", "")
    s = s.lstrip("+")
    try:
        f = float(s)
    except ValueError:
        return None
    return f


NUM = re.compile(r"(?<![\w.])[-\u2212]?(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?![\d])")


def numbers_in_source(text):
    vals = set()
    raw = set()
    for m in NUM.finditer(text.replace("{,}", ",")):
        tok = m.group(0)
        raw.add(tok.lstrip("-\u2212"))
        v = norm_num(tok)
        if v is not None:
            vals.add(abs(v))
    return vals, raw


SKIP_CMDS = r"\\(?:label|ref|eqref|autoref|cref|Cref|pageref|cite[tp]?|citeauthor|citeyear|nocite|input|include|" \
            r"includegraphics|setcounter|addtocounter|bibliographystyle|bibliography|usepackage|documentclass|" \
            r"hspace|vspace|setlength|addplot|geometry|url|href|fontsize|linespread|captionsetup|newcommand|" \
            r"renewcommand|definecolor|rule|resizebox|scalebox|cmidrule|multicolumn|multirow|arraystretch|" \
            r"columnwidth|textwidth|linewidth|setmainfont|setCJKmainfont|graphicspath)\*?(?:\[[^\]]*\])*(?:\{[^{}]*\})*"


def body_numbers(line):
    t = re.sub(r"[-\d.]+\s*(?:\\(?:line|text|column|paper)(?:width|height)|pt|em|ex|bp|sp)\b", " ", line)
    t = re.sub(SKIP_CMDS, " ", t)
    t = re.sub(r"\[[htbpH!]+\]", " ", t)
    t = re.sub(r"\{[lcrpmbX|@{}\d.\s]*\}", lambda m: " " if re.fullmatch(r"\{[lcrX|\s]+\}", m.group(0)) else m.group(0), t)
    t = re.sub(r"\\[A-Za-z]+", " ", t)
    t = re.sub(r"[\^_]\{?\d\}?", " ", t)  # exponents / subscripts like x^2, a_1
    out = []
    for m in NUM.finditer(t):
        tok = m.group(0)
        if re.fullmatch(r"\d", tok.lstrip("-\u2212")):
            continue  # single digits: section/item counts, too ambiguous
        out.append(tok)
    return out


def tab_cols(spec):
    spec = re.sub(r"\*\{(\d+)\}\{([^{}]*)\}", lambda m: m.group(2) * int(m.group(1)), spec)
    spec = re.sub(r"[@!>< ]\{[^{}]*\}", "", spec)
    spec = re.sub(r"[pmbw]\{[^{}]*\}", "c", spec)
    spec = re.sub(r"S(\[[^\]]*\])?", "c", spec)
    return len(re.findall(r"[lcrXLCRS]", spec))


def audit(proj, source):
    proj = Path(proj)
    texs = sorted(proj.rglob("*.tex"))
    bibs = sorted(proj.rglob("*.bib"))
    src = rd(source) if source and Path(source).exists() else ""
    src_vals, src_raw = numbers_in_source(src)
    F = []

    def add(kind, f, n, msg):
        F.append({"check": kind, "file": str(Path(f).relative_to(proj)) if str(f).startswith(str(proj)) else str(f),
                  "line": n, "message": msg})

    labels, refs, cites = {}, [], []
    in_tab, tab_n, tab_start = False, 0, 0
    in_verb = False
    for f in texs:
        lines = rd(f).splitlines()
        float_open = None
        for n, raw in enumerate(lines, 1):
            ln = strip_comment(raw)
            if re.search(r"\\begin\{(verbatim|lstlisting|comment)\}", ln):
                in_verb = True
            if in_verb:
                if re.search(r"\\end\{(verbatim|lstlisting|comment)\}", ln):
                    in_verb = False
                continue
            for m in re.finditer(r"\\label\{([^}]+)\}", ln):
                if m.group(1) in labels:
                    pf, pn = labels[m.group(1)]
                    add("labels", f, n, "label '%s' defined twice (first at %s:%s)" % (m.group(1), Path(pf).relative_to(proj), pn))
                labels.setdefault(m.group(1), (f, n))
            for m in re.finditer(r"\\(?:ref|eqref|autoref|cref|Cref|pageref)\{([^}]+)\}", ln):
                for k in m.group(1).split(","):
                    refs.append((k.strip(), f, n))
            for m in re.finditer(r"\\(?:cite|citep|citet|citeauthor|citeyear|parencite|textcite|autocite|nocite)\*?(?:\[[^\]]*\])*\{([^}]+)\}", ln):
                for k in m.group(1).split(","):
                    cites.append((k.strip(), f, n))
            for m in re.finditer(r"(?<!\\)\\\\(cite[tp]?|ref|eqref|label|textbf|emph|mathrm|SI|input)\b", ln):
                add("escapes", f, n, "'\\\\%s' is a line break followed by the text '%s' (one backslash intended): %s" % (
                    m.group(1), m.group(1), raw.strip()[:80]))
            if re.search(r"(?<![\\\d])\d+(?:\.\d+)?%", raw) and not raw.lstrip().startswith("%"):
                add("percent", f, n, "unescaped %% after a number: the rest of the line is silently dropped -> write \\%%: %s" % raw.strip()[:90])
            body = ln
            if "\\begin{tabular" in body or "\\begin{tabularx" in body or "\\begin{longtable" in body:
                m = re.search(r"\\begin\{(tabularx?|longtable)\}(?:\{[^}]*\})?\{((?:[^{}]|\{[^{}]*\})*)\}", body)
                if m:
                    in_tab, tab_n, tab_start = True, tab_cols(m.group(2)), n
            if in_tab:
                if "\\end{tabular" in body or "\\end{longtable" in body:
                    in_tab = False
                else:
                    for row in re.split(r"\\\\", body):
                        if "&" in row and not re.search(r"\\multicolumn", row):
                            cells = len(re.findall(r"(?<!\\)&", row)) + 1
                            if tab_n and cells != tab_n:
                                add("tables", f, n, "row has %d cells, column spec has %d (spec at line %d)" % (cells, tab_n, tab_start))
            elif not re.search(r"\\begin\{(align|eqnarray|array|matrix|cases|split|aligned|pmatrix|bmatrix|gather)", body) \
                    and not re.match(r"\s*\\(usepackage|documentclass|PassOptionsToPackage|newcommand|renewcommand|def|hypersetup|setlength)", body):
                t = re.sub(r"\$[^$]*\$", "", body)
                if re.search(r"(?<!\\)&", t) and not re.search(r"\\\\\s*$|\\end\{", t):
                    add("escapes", f, n, "unescaped & in text -> \\&")
                if re.search(r"(?<![\\$])#", t) and not re.search(r"\\(newcommand|renewcommand|def)", t):
                    add("escapes", f, n, "unescaped # in text -> \\#")
            for tok in body_numbers(ln):
                v = norm_num(tok)
                if v is None or not src:
                    continue
                if abs(v) in src_vals or tok.lstrip("-\u2212") in src_raw:
                    continue
                add("numbers", f, n, "%s not found in the material: %s" % (tok, raw.strip()[:100]))
            m = re.search(r"\\includegraphics(?:\[[^\]]*\])?\{([^}]+)\}", ln)
            if m:
                g = m.group(1)
                cands = [f.parent / g, proj / g] + [proj / (g + e) for e in (".png", ".pdf", ".jpg", ".jpeg", ".eps")]
                if not any(c.exists() for c in cands):
                    add("floats", f, n, "image file %s does not exist in the project" % g)
            if re.search(r"\\begin\{(figure|table)\*?\}", ln):
                float_open = {"start": n, "caption": False, "label": False}
            if float_open is not None:
                float_open["caption"] |= "\\caption" in ln
                float_open["label"] |= "\\label" in ln
                if re.search(r"\\end\{(figure|table)\*?\}", ln):
                    if not float_open["caption"] or not float_open["label"]:
                        add("floats", f, float_open["start"], "float without %s" % (
                            "\\caption" if not float_open["caption"] else "\\label"))
                    float_open = None
            vis = re.sub(r"\\[A-Za-z]+\*?(\[[^\]]*\])?", " ", ln)
            if re.search(r"\bTODO\b|\bFIXME\b|\bsrc:\s|\b[A-Z]\d{0,2}-[PR]\d{2,4}\b", vis):
                add("provenance", f, n, "internal note or unit id typeset in the PDF (move it to a % comment / the records): %s" % raw.strip()[:90])
    for k, f, n in refs:
        if k not in labels:
            add("labels", f, n, "reference to undefined label '%s'" % k)
    refd = {k for k, _, _ in refs}
    for k, (f, n) in labels.items():
        if re.match(r"(eq|tab|fig)", k) and k not in refd:
            add("labels", f, n, "label '%s' is never referenced in the text" % k)
    bibkeys = {}
    for b in bibs:
        txt = rd(b)
        for m in re.finditer(r"@(\w+)\s*\{\s*([^,\s]+)\s*,(.*?)(?=\n@|\Z)", txt, re.S):
            typ, key, body = m.group(1).lower(), m.group(2), m.group(3)
            if typ in ("comment", "string", "preamble"):
                continue
            n = txt[:m.start()].count("\n") + 1
            if key in bibkeys:
                add("cites", b, n, "duplicate .bib key %s" % key)
            bibkeys[key] = (b, n)
            missing = [fld for fld in ("author", "title", "year") if not re.search(r"\b%s\s*=" % fld, body, re.I)
                       and not (fld == "author" and re.search(r"\b(editor|organization|institution)\s*=", body, re.I))]
            if missing:
                add("cites", b, n, "entry %s lacks %s (do not invent: keep and list for human check)" % (key, ", ".join(missing)))
            flines = [x.rstrip() for x in body.splitlines() if x.strip()]
            for j in range(len(flines) - 1):
                if re.match(r"\s*\w+\s*=", flines[j]) and re.match(r"\s*\w+\s*=", flines[j + 1]) and not flines[j].endswith(","):
                    add("cites", b, n + 1 + j, "entry %s: missing comma after field line '%s'" % (key, flines[j].strip()[:50]))
            if body.count("{") + 1 != body.count("}"):
                add("cites", b, n, "entry %s has unbalanced braces" % key)
    citek = {k for k, _, _ in cites}
    literal_keys = literal_bibitems(proj)
    for k, f, n in cites:
        if k not in bibkeys and k not in literal_keys:
            near = [b for b in bibkeys if b.lower() == k.lower()]
            add("cites", f, n, "\\cite{%s} not in .bib%s" % (k, (" (near-miss: %s)" % near[0]) if near else ""))
    for k, (b, n) in bibkeys.items():
        if k not in citek:
            add("cites", b, n, ".bib entry %s is never cited (prune it or \\nocite it on purpose)" % k)
    # body length of the typeset prose (comments, commands, math, floats and the preamble removed)
    cjk = words = 0
    for f in texs:
        t = rd(f)
        if "\\begin{document}" in t:
            t = t.split("\\begin{document}", 1)[1]
        t = "\n".join(strip_comment(x) for x in t.splitlines())
        t = re.sub(r"\\begin\{(figure|table|equation|align|tabular)\*?\}.*?\\end\{\1\*?\}", " ", t, flags=re.S)
        t = re.sub(r"\$[^$]*\$", " x ", t)
        t = re.sub(r"\\(?:label|ref|eqref|cite[tp]?|input|include|setcounter|section|subsection)\*?(?:\[[^\]]*\])?\{[^}]*\}", " ", t)
        t = re.sub(r"\\[A-Za-z]+\*?", " ", t)
        cjk += len(re.findall(r"[\u4e00-\u9fff]", t))
        words += len(re.findall(r"[A-Za-z]+(?:[-'][A-Za-z]+)*", re.sub(r"[\u4e00-\u9fff]", " ", t)))
    return F, {"body_cjk_chars": cjk, "body_words": words, "tex_files": [str(t.relative_to(proj)) for t in texs], "bib_files": [str(b.relative_to(proj)) for b in bibs],
               "labels": len(labels), "references": len(refs), "citations": len(cites), "bib_entries": len(bibkeys),
               "source_used": str(source) if src else None, "source_numbers": len(src_vals)}


def main(argv):
    if argv and argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    proj, source = "/app/output/latex", os.path.join(os.environ.get("SD_DST", "/app/work/source"), "DATA.txt")
    i = 0
    while i < len(argv):
        if argv[i] == "--source":
            source = argv[i + 1]; i += 2
        else:
            proj = argv[i]; i += 1
    if not Path(proj).exists():
        print("no project dir %s" % proj)
        return 2
    F, stats = audit(proj, source)
    (OUT / "build").mkdir(parents=True, exist_ok=True)
    (OUT / "build" / "audit.json").write_text(json.dumps({"stats": stats, "findings": F}, ensure_ascii=False, indent=1), encoding="utf-8")
    cnt = {}
    for x in F:
        cnt[x["check"]] = cnt.get(x["check"], 0) + 1
    print("AUDIT: %d tex, %d bib entries, %d labels, %d refs, %d cites; source numbers %s" % (
        len(stats["tex_files"]), stats["bib_entries"], stats["labels"], stats["references"], stats["citations"],
        stats["source_numbers"] if stats["source_used"] else "NOT CHECKED (run srcdump.py first)"))
    print("BODY LENGTH (typeset prose, floats/math/comments excluded): %d CJK chars, %d words - compare with the "
          "requested range" % (stats["body_cjk_chars"], stats["body_words"]))
    print("findings: " + (", ".join("%s=%d" % kv for kv in sorted(cnt.items())) or "none"))
    for x in F[:40]:
        print("  [%s] %s:%s %s" % (x["check"], x["file"], x["line"], x["message"]))
    if len(F) > 40:
        print("  ... %d more in %s" % (len(F) - 40, OUT / "build" / "audit.json"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
