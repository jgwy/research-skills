#!/usr/bin/env python3
"""texbuild: clean-room multi-pass LaTeX build with a log doctor (stdlib only).

Usage
  python3 texbuild.py probe                      # engines, TeX Live year, packages, CJK fonts, smoke compiles
  python3 texbuild.py build [PROJECT_DIR] [--main main.tex] [--engine auto|pdflatex|xelatex|lualatex]

build copies PROJECT_DIR (default /app/output/latex) to /app/work/texbuild/clean (stale .aux files cannot hide
errors), runs engine -> bibtex -> engine ... until the .aux is stable (max 5 passes), then classifies every log
error with file:line, the offending source line, a root-cause class and a fix hint; lists undefined references
and citations (with near-miss keys), overfull boxes, missing glyphs and BibTeX problems. It copies the PDF to
/app/output/<main>.pdf (only when the build has no error), renders preview PNGs when pdftoppm exists, and writes
/app/output/build/build_report.json + the .log/.blg (commands, passes, engine and TeX Live version, package
versions, PDF sha256) for the reproducibility record. Exit code 0 = PDF built without errors.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from supplied_inputs import supplied_bibliographies, literal_bibitems

OUT = Path(os.environ.get("TB_OUT", "/app/output"))
WORK = Path(os.environ.get("TB_WORK", "/app/work")) / "texbuild"

CMD_PKG = {
    "SI": "siunitx", "si": "siunitx", "num": "siunitx", "qty": "siunitx", "unit": "siunitx", "SIrange": "siunitx",
    "ang": "siunitx", "ce": "mhchem", "cref": "cleveref", "Cref": "cleveref", "toprule": "booktabs",
    "midrule": "booktabs", "bottomrule": "booktabs", "cmidrule": "booktabs", "multirow": "multirow",
    "text": "amsmath", "eqref": "amsmath", "mathbb": "amssymb", "mathfrak": "amssymb", "bm": "bm", "url": "url",
    "href": "hyperref", "citep": "natbib", "citet": "natbib", "citeauthor": "natbib", "textcelsius": "textcomp",
    "degree": "gensymb", "celsius": "gensymb", "makecell": "makecell", "diagbox": "diagbox",
    "includegraphics": "graphicx", "rotatebox": "graphicx", "resizebox": "graphicx", "textcolor": "xcolor",
    "color": "xcolor", "subcaption": "subcaption", "captionof": "caption", "ul": "soul", "uline": "ulem",
    "SetKwInOut": "algorithm2e", "State": "algpseudocode", "Require": "algpseudocode", "boldsymbol": "amsmath",
    "dfrac": "amsmath", "tfrac": "amsmath", "operatorname": "amsmath", "coloneqq": "mathtools", "mathscr": "mathrsfs",
    "printbibliography": "biblatex", "addbibresource": "biblatex", "autocite": "biblatex", "parencite": "biblatex",
    "textcite": "biblatex", "linenumbers": "lineno", "doublespacing": "setspace", "tnote": "threeparttable",
    "tablenotes": "threeparttable", "landscape": "pdflscape", "sidewaystable": "rotating", "lstinline": "listings",
    "tikz": "tikz", "thead": "makecell", "unit": "siunitx", "micro": "siunitx", "upmu": "upgreek",
}
CLASSES = [
    (r"File `([^']+\.(?:sty|cls))' not found", "missing_package",
     "'{0}' is not installed (kpsewhich). Remove the \\usepackage and replace its commands with core LaTeX "
     "(references/error_catalog.md), or ship the file only if the case supplied it. Never download."),
    (r"File `([^']+)' not found", "missing_file",
     "file '{0}' is not in the project; look for the real name/extension (candidates listed) or mark the figure as "
     "not supplied. Never invent content."),
    (r"Unable to load picture or PDF file '([^']+)'", "missing_file", "graphics file '{0}' missing or unreadable."),
    (r"Undefined control sequence", "undefined_command",
     "command {0} is not defined: load its package (if installed) or replace it; for a template command read the class."),
    (r"Missing \$ inserted", "math_mode",
     "math-only token in text (an unescaped _ or ^, a math command) or text inside math: escape \\_ / wrap in $...$."),
    (r"Misplaced alignment tab character &", "unescaped_ampersand", "an & outside a tabular/align: write \\&."),
    (r"Extra alignment tab has been changed", "table_columns",
     "a row has more cells than the column spec: compare the & count of the row with the tabular spec."),
    (r"\\begin\{([^}]+)\} on input line (\d+) ended by \\end\{([^}]+)\}", "environment_mismatch",
     "\\begin{{{0}}} (input line {1}) is not closed before \\end{{{2}}}: add the missing \\end{{{0}}}."),
    (r"Environment (\S+) undefined", "undefined_environment", "environment {0} needs a package or a definition."),
    (r"Unicode character (.) \(U\+([0-9A-Fa-f]+)\)", "unicode_char",
     "pdfLaTeX cannot set U+{1} '{0}': use the LaTeX command (\\ensuremath{{\\pm}}, $\\rho$, --) or compile with XeLaTeX (CJK)."),
    (r"Option clash for package (\S+)", "option_clash",
     "{0} is loaded twice with different options (often the class already loads it): load it once."),
    (r"Class (\S+) Error: (.+)", "class_error", "template class {0} requires: {1}. Read the class/guide; supply the field "
     "from the material or a visible [TO BE SUPPLIED BY AUTHORS] placeholder listed for human confirmation."),
    (r"Font \\?(\S+?)=(\S+) (?:at \S+ )?not loadable: Metric \(TFM\) file", "missing_font",
     "font file '{1}' is not installed (TFM missing). Under XeLaTeX, hyperref needs pzdr.tfm: drop hyperref "
     "(cross-references still work) or switch to pdfLaTeX if there is no CJK text; otherwise avoid the font."),
    (r"Package fontspec Error: The font \"([^\"]+)\" cannot be found", "missing_font",
     "font '{0}' is not installed: use one listed in env.json cjk_fonts (fc-list) and record the substitution."),
    (r"Package (\S+) Error: (.+)", "package_error", "package {0}: {1}"),
    (r"Paragraph ended before (\S+) was complete|Runaway argument", "runaway_argument",
     "an argument is not closed (missing '}') before a blank line."),
    (r"Missing \} inserted|Extra \}, or forgotten|Missing \{ inserted|Too many \}'s", "brace_imbalance",
     "unbalanced braces or \\left/\\right; check the l.N context."),
    (r"Something's wrong--perhaps a missing \\item|Lonely \\item", "list_structure",
     "list text without \\item, or a list not closed."),
    (r"Not in outer par mode|Float\(s\) lost", "float_nesting", "a float inside a float/box, or a float in a minipage."),
    (r"Too many unprocessed floats", "float_queue", "too many floats pending: add \\clearpage or use [htbp]."),
    (r"Missing number, treated as zero|Illegal unit of measure", "bad_length", "a length/number argument is malformed."),
    (r"Can be used only in preamble", "preamble_only", "a preamble-only command is in the body."),
    (r"Display math should end with \$\$|Bad math environment delimiter", "math_delimiter", "unbalanced math delimiters."),
    (r"Emergency stop|Fatal error occurred|File ended while scanning", "fatal_stop",
     "consequence of an earlier error (or an unclosed group at end of file)."),
    (r"I can't find file `([^']+)'", "missing_file", "input file '{0}' not found."),
]
ERR_RE = re.compile(r"^(?P<f>(?:\./|/|[A-Za-z0-9_\-])[^:\n]*\.(?:tex|cls|sty|bbl|aux|ltx|clo|def|cfg|toc)):(?P<l>\d+): (?P<m>.*)$")


ERR_RE = re.compile(r"^(?P<f>(?:\./|/|[A-Za-z0-9_\-])[^:\n]*\.(?:tex|cls|sty|bbl|aux|ltx|clo|def|cfg|toc)):(?P<l>\d+): (?P<m>.*)$")
PROBE_PKGS = ["amsmath", "amssymb", "mathtools", "booktabs", "graphicx", "hyperref", "natbib", "cleveref", "siunitx",
              "biblatex", "tabularx", "longtable", "threeparttable", "multirow", "makecell", "caption", "subcaption",
              "float", "placeins", "geometry", "xcolor", "ctex", "xeCJK", "fontspec", "unicode-math", "bm", "upgreek",
              "mhchem", "algorithm2e", "algorithmic", "algpseudocode", "listings", "lineno", "setspace", "pdflscape",
              "lmodern", "newtxmath", "mathptmx", "authblk", "enumitem", "microtype", "gensymb", "textcomp"]


def read(p):
    try:
        return Path(p).read_text(encoding="utf-8", errors="replace")
    except Exception:
        return ""


def which(x):
    return shutil.which(x)


def run(cmd, cwd=None, timeout=40, env=None):
    t = time.time()
    try:
        p = subprocess.run(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           stdin=subprocess.DEVNULL, timeout=timeout)
        return p.returncode, p.stdout.decode("utf-8", "replace"), time.time() - t
    except subprocess.TimeoutExpired as e:
        return 124, (e.stdout or b"").decode("utf-8", "replace"), time.time() - t
    except FileNotFoundError:
        return 127, "not found: %s" % cmd[0], time.time() - t


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 16), b""):
            h.update(b)
    return h.hexdigest()


def env_vars(bdir):
    e = dict(os.environ)
    for k in ("TEXINPUTS", "BIBINPUTS", "BSTINPUTS"):
        e[k] = "%s//:" % bdir + e.get(k, "")
    e.setdefault("SOURCE_DATE_EPOCH", "1700000000")
    e.setdefault("FORCE_SOURCE_DATE", "1")
    e["max_print_line"] = "100000"
    e["error_line"] = "254"
    e["half_error_line"] = "238"
    return e


def strip_comment(ln):
    return re.sub(r"(?<!\\)%.*", "", ln)


def src_line(bdir, f, n):
    lines = read(Path(bdir) / f).splitlines()
    return lines[n - 1].strip()[:160] if n and 0 < n <= len(lines) else ""


def texlive_version(engine="pdflatex"):
    rc, out, _ = run([engine, "--version"], timeout=10)
    m = re.search(r"TeX Live (\d{4})", out)
    return (m.group(1) if m else "unknown"), (out.splitlines()[0] if out else "")


def probe():
    info = {"engines": {}, "bibtex": bool(which("bibtex")), "biber": bool(which("biber")),
            "latexmk": bool(which("latexmk")), "pdftoppm": bool(which("pdftoppm")), "pdftotext": bool(which("pdftotext"))}
    for e in ("pdflatex", "xelatex", "lualatex"):
        info["engines"][e] = bool(which(e))
    info["texlive"], info["engine_banner"] = texlive_version()
    missing, present = [], []
    if which("kpsewhich"):
        rc, out, _ = run(["kpsewhich"] + [p + ".sty" for p in PROBE_PKGS], timeout=20)
        found = {Path(x).stem for x in out.split()}
        present = [p for p in PROBE_PKGS if p in found]
        missing = [p for p in PROBE_PKGS if p not in found]
    info["packages_present"], info["packages_missing"] = present, missing
    rc, out, _ = run(["fc-list", ":lang=zh", "family"], timeout=15)
    fams = sorted({f.split(",")[0].strip() for f in out.splitlines() if f.strip()}) if rc == 0 else []
    info["cjk_fonts"] = fams[:12]
    smoke = {}
    d = WORK / "smoke"
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True, exist_ok=True)
    tests = {
        "pdflatex+article+hyperref": ("pdflatex", "\\documentclass{article}\\usepackage{hyperref}\\begin{document}x\\end{document}"),
        "xelatex+article+hyperref": ("xelatex", "\\documentclass{article}\\usepackage{hyperref}\\begin{document}x\\end{document}"),
        "xelatex+ctexart": ("xelatex", "\\documentclass{ctexart}\\begin{document}中文 x\\end{document}"),
        "xelatex+ctexart+hyperref": ("xelatex", "\\documentclass{ctexart}\\usepackage{hyperref}\\begin{document}中文 x\\end{document}"),
    }
    for name, (eng, body) in tests.items():
        if not which(eng):
            smoke[name] = "no engine"
            continue
        f = d / (re.sub(r"\W", "_", name) + ".tex")
        f.write_text(body, encoding="utf-8")
        rc, out, sec = run([eng, "-interaction=nonstopmode", "-halt-on-error", f.name], cwd=str(d), timeout=40)
        ok = rc == 0 and f.with_suffix(".pdf").exists()
        reason = ""
        if not ok:
            m = re.search(r"^! (.*)$", read(f.with_suffix(".log")) or out, re.M)
            reason = m.group(1)[:120] if m else ("timeout" if rc == 124 else "rc %s" % rc)
        smoke[name] = "OK" if ok else "FAILED: " + reason
    info["smoke"] = smoke
    WORK.mkdir(parents=True, exist_ok=True)
    (WORK / "probe.json").write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
    print("TeX Live %s | engines %s | bibtex %s biber %s | pdftoppm %s pdftotext %s" % (
        info["texlive"], ",".join(k for k, v in info["engines"].items() if v) or "NONE", info["bibtex"], info["biber"],
        info["pdftoppm"], info["pdftotext"]))
    print("missing packages: " + (", ".join(missing) or "none of the probed"))
    print("CJK fonts: " + (", ".join(fams[:6]) or "none"))
    for k, v in smoke.items():
        print("smoke %-28s %s" % (k, v))
    print("(saved %s) Use only combinations marked OK; replace missing packages with core LaTeX." % (WORK / "probe.json"))
    return 0


def parse_log(log, bdir):
    lines = log.splitlines()
    errors, warns, stack, cur_file, by_line = [], [], [], None, []

    def rel(f):
        for pre in (str(bdir).rstrip("/") + "/", str(Path(bdir).resolve()).rstrip("/") + "/", "./"):
            if f.startswith(pre):
                return f[len(pre):]
        return f

    for i, ln in enumerate(lines):
        for tok in re.finditer(r"\((\.?/[^\s()]+)?|\)", ln):
            if tok.group(0) == ")":
                if stack:
                    stack.pop()
            else:
                stack.append(tok.group(1) or "")
        cur_file = next((s for s in reversed(stack) if s.endswith(".tex")), cur_file)
        by_line.append(cur_file or "?")
        m = ERR_RE.match(ln)
        msg = None
        if m:
            f, n, msg = m.group("f"), int(m.group("l")), m.group("m")
        elif ln.startswith("! "):
            f, n, msg = (cur_file or "?"), None, ln[2:]
        if msg is None:
            continue
        ctx = []
        for k in range(i + 1, min(i + 8, len(lines))):
            if lines[k].startswith("l.") or ctx:
                ctx.append(lines[k])
            if len(ctx) >= 2:
                break
        if n is None and ctx:
            lm = re.match(r"l\.(\d+)", ctx[0])
            n = int(lm.group(1)) if lm else None
        cls, hint = "other", ""
        for rx, c, h in CLASSES:
            mm = re.search(rx, msg) or (re.search(rx, " ".join(lines[i:i + 3])) if c == "environment_mismatch" else None)
            if mm:
                cls = c
                g = [x for x in mm.groups() if x is not None] if mm.groups() else []
                if c == "undefined_command":
                    cs = re.findall(r"\\[A-Za-z@]+", ctx[0] if ctx else "")
                    cmd = cs[-1] if cs else "?"
                    pk = CMD_PKG.get(cmd.lstrip("\\"))
                    g = [cmd + (" (from package %s)" % pk if pk else "")]
                try:
                    hint = h.format(*g)
                except (IndexError, KeyError):
                    hint = h
                break
        f = rel(f)
        e = {"file": f, "line": n, "message": msg[:200], "class": cls, "hint": hint,
             "log_context": " ".join(x.strip() for x in ctx)[:220]}
        if n and not f.startswith("/"):
            e["source"] = src_line(bdir, f, n)
        errors.append(e)
    W = [(r"Reference `([^']+)' on page \d+ undefined on input line (\d+)", "undefined_reference"),
         (r"Citation `([^']+)' on page \d+ undefined on input line (\d+)", "undefined_citation"),
         (r"Label `([^']+)' multiply defined", "duplicate_label"),
         (r"There is no (.+?) in font (\S+?)!", "missing_glyph"),
         (r"Class (\S+) Warning: (.+)", "class_warning"),
         (r"Font shape `([^']+)' undefined", "font_substitution"),
         (r"File `([^']+)' not found", "file_not_found")]
    for i, ln in enumerate(lines):
        for rx, c in W:
            m = re.search(rx, ln)
            if m:
                w = {"class": c, "text": ln.strip()[:200]}
                if c in ("undefined_reference", "undefined_citation"):
                    w["key"], w["input_line"] = m.group(1), int(m.group(2))
                warns.append(w)
                break
        m = re.match(r"Overfull \\[hv]box \(([\d.]+)pt too (?:wide|high)\)(.*)", ln)
        if m and float(m.group(1)) > 2.0:
            warns.append({"class": "overfull", "pt": float(m.group(1)), "file": rel(by_line[i]),
                          "text": ln.strip()[:160]})
    pkgs = sorted({"%s %s %s" % (m.group(2), m.group(3), m.group(4)) for m in
                   re.finditer(r"^(Package|Document Class): (\S+) (\d{4}/\d\d/\d\d)\s*(\S*)", log, re.M)})
    out = re.search(r"Output written on (\S+) \((\d+) pages?", log)
    return errors, warns, pkgs, (int(out.group(2)) if out else 0)


def parse_blg(blg):
    issues = []
    for ln in blg.splitlines():
        for rx, c in ((r"I didn't find a database entry for \"([^\"]+)\"", "bib_missing_entry"),
                      (r"Warning--(.+)", "bib_warning"), (r"I couldn't open (?:database|style) file (\S+)", "bib_missing_file"),
                      (r"I found no \\citation commands", "bib_no_citations"), (r"I found no \\bibdata", "bib_no_bibdata"),
                      (r"Repeated entry", "bib_repeated_entry"), (r"I was expecting a .*", "bib_syntax"),
                      (r"You're missing a field name", "bib_syntax"), (r"illegal, I'm skipping", "bib_syntax")):
            if re.search(rx, ln):
                issues.append({"class": c, "text": ln.strip()[:200]})
                break
    return issues


def keys(bdir):
    labels, bib = set(), set()
    for p in Path(bdir).rglob("*.tex"):
        for ln in read(p).splitlines():
            labels |= set(re.findall(r"\\label\{([^}]+)\}", strip_comment(ln)))
    for p in Path(bdir).rglob("*.bib"):
        bib |= set(re.findall(r"@\w+\s*\{\s*([^,\s]+)\s*,", read(p)))
    return labels, bib | literal_bibitems(bdir)


def pick_engine(src_dir, main):
    txt = read(Path(src_dir) / main)
    allt = txt + "".join(read(p) for p in Path(src_dir).rglob("*.tex"))
    if re.search(r"\\documentclass(\[[^]]*\])?\{ctex|\\usepackage(\[[^]]*\])?\{(ctex|xeCJK|fontspec)\}", txt) or \
            re.search(r"[\u4e00-\u9fff]", allt):
        return "xelatex"
    if re.search(r"%\s*!TEX\s+(TS-)?program\s*=\s*(\w+)", txt):
        return re.search(r"%\s*!TEX\s+(TS-)?program\s*=\s*(\w+)", txt).group(2)
    return "pdflatex"


def build(src_dir, main, engine, max_passes=5):
    src_dir = Path(src_dir)
    if not (src_dir / main).exists():
        print("NO MAIN FILE: %s" % (src_dir / main))
        return 2, {}
    if engine == "auto":
        engine = pick_engine(src_dir, main)
    if not which(engine):
        print("ENGINE %s NOT INSTALLED. Deliver sources + BUILD.md with status partial; do not claim a PDF." % engine)
        return 3, {"status": "no_engine", "engine": engine}
    bdir = WORK / "clean"
    shutil.rmtree(bdir, ignore_errors=True)
    shutil.copytree(src_dir, bdir, ignore=shutil.ignore_patterns(
        "*.aux", "*.log", "*.bbl", "*.blg", "*.out", "*.toc", "*.fls", "*.fdb_latexmk", "*.synctex.gz", "*.xdv", "*.pdf"))
    job = Path(main).stem
    excluded_pdf = src_dir / (job + ".pdf")
    pdf_inputs = [p.relative_to(src_dir) for p in src_dir.rglob("*.pdf") if p != excluded_pdf]
    bbl_inputs = supplied_bibliographies(src_dir)
    for relative in [*pdf_inputs, *bbl_inputs]:
        target = bdir / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_dir / relative, target)
    env = env_vars(str(bdir))
    cmds, passes, log, blg, bib_ran, prev_aux, status = [], 0, "", "", False, None, "ok"
    while passes < max_passes:
        cmd = [engine, "-interaction=nonstopmode", "-file-line-error", "-synctex=0", main]
        rc, out, sec = run(cmd, cwd=str(bdir), timeout=45, env=env)
        passes += 1
        cmds.append({"cmd": " ".join(cmd), "rc": rc, "seconds": round(sec, 1)})
        log = read(bdir / (job + ".log")) or out
        if rc == 124:
            status = "timeout"
            break
        if [ln for ln in log.splitlines() if ERR_RE.match(ln) or ln.startswith("! ")]:
            status = "errors"
            break
        auxt = read(bdir / (job + ".aux"))
        if not bib_ran and "\\bibdata" in auxt:
            tool = "biber" if ("\\abx@aux" in auxt or (bdir / (job + ".bcf")).exists()) else "bibtex"
            if which(tool):
                benv = {k: v for k, v in env.items() if k not in ("max_print_line", "error_line", "half_error_line")}
                rc2, out2, s2 = run([tool, job], cwd=str(bdir), timeout=25, env=benv)
                cmds.append({"cmd": "%s %s" % (tool, job), "rc": rc2, "seconds": round(s2, 1)})
                blg = read(bdir / (job + ".blg")) or out2
            else:
                blg = "I couldn't open database file: %s is not installed" % tool
            bib_ran, prev_aux = True, None
            continue
        rerun = re.search(r"Rerun to get|Label\(s\) may have changed|Please rerun", log)
        if prev_aux == auxt and (not rerun or passes >= 4):
            break
        prev_aux = auxt
    errors, warns, pkgs, pages = parse_log(log, str(bdir))
    labels, bibkeys = keys(bdir)
    for w in warns:
        pool = labels if w["class"] == "undefined_reference" else bibkeys if w["class"] == "undefined_citation" else None
        if pool is not None:
            if w["key"] in pool:
                w["hint"] = "defined; unresolved only because the build stopped early (fix the errors first)"
                continue
            near = [k for k in pool if k.lower() == w["key"].lower() or k.replace("-", "") == w["key"].replace("-", "")]
            w["hint"] = ("near-miss key exists: %s" % near[0]) if near else "no definition with this name"
    tl, banner = texlive_version(engine)
    res = {"engine": engine, "engine_banner": banner, "texlive": tl, "main": main, "passes": passes,
           "commands": cmds, "status": status, "preserved_source_inputs": {"pdf_assets": [p.as_posix() for p in pdf_inputs], "explicit_bibliographies": [p.as_posix() for p in bbl_inputs]}, "errors": errors, "warnings": warns,
           "bibtex": parse_blg(blg) if blg else [], "packages": pkgs, "pages": pages}
    if status == "ok" and any(w["class"] in ("undefined_reference", "undefined_citation") for w in warns):
        res["status"] = "ok_with_undefined"
    pdf = bdir / (job + ".pdf")
    OUT.mkdir(parents=True, exist_ok=True)
    if pdf.exists() and status == "ok":
        shutil.copy2(pdf, OUT / (job + ".pdf"))
        res["pdf"], res["pdf_sha256"] = str(OUT / (job + ".pdf")), sha256(pdf)
        if which("pdftoppm"):
            pv = OUT / "preview"
            shutil.rmtree(pv, ignore_errors=True)
            pv.mkdir(parents=True, exist_ok=True)
            run(["pdftoppm", "-png", "-r", "60", "-f", "1", "-l", "3", str(pdf), str(pv / "page")], timeout=30)
            res["previews"] = sorted(str(p.relative_to(OUT)) for p in pv.glob("*.png"))
        if which("pdftotext"):
            rc, txt, _ = run(["pdftotext", "-layout", str(pdf), "-"], timeout=20)
            res["pdf_unresolved_marks"] = len(re.findall(r"\?\?|\[\?\]", txt))
            res["pdf_text_chars"] = len(txt)
    elif (OUT / (job + ".pdf")).exists() and status != "ok":
        (OUT / (job + ".pdf")).unlink()  # never leave a PDF from an older source state
    bd = OUT / "build"
    bd.mkdir(parents=True, exist_ok=True)
    for ext in (".log", ".blg"):
        if (bdir / (job + ext)).exists():
            shutil.copy2(bdir / (job + ext), bd / (job + ext))
    res["build_dir_note"] = "clean-room copy at %s" % bdir
    (bd / "build_report.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return (0 if res.get("pdf") else 1), res


def summary(res):
    L = ["BUILD: %s | engine %s | passes %d | pages %s | TeX Live %s | %s" % (
        res["status"].upper(), res["engine"], res["passes"], res["pages"], res.get("texlive"),
        " -> ".join(c["cmd"].split()[0] + "(rc %s)" % c["rc"] for c in res["commands"]))]
    if res["errors"]:
        L.append("ERRORS (%d). Fix the FIRST first; later ones are often cascades of it:" % len(res["errors"]))
        seen = set()
        for e in res["errors"][:12]:
            k = (e["file"], e["line"], e["class"])
            if k in seen:
                continue
            seen.add(k)
            L.append("  %s:%s [%s] %s" % (e["file"], e["line"], e["class"], e["message"][:110]))
            if e.get("source"):
                L.append("      line: %s" % e["source"][:130])
            if e["hint"]:
                L.append("      fix : %s" % e["hint"][:220])
    cnt = {}
    for w in res["warnings"]:
        cnt[w["class"]] = cnt.get(w["class"], 0) + 1
    if cnt:
        L.append("WARNINGS: " + ", ".join("%s=%d" % kv for kv in sorted(cnt.items())))
        for w in [w for w in res["warnings"] if w["class"] != "font_substitution"][:10]:
            L.append("  [%s] %s%s" % (w["class"], w.get("key") or w["text"][:110],
                                      (" -> " + w["hint"]) if w.get("hint") else ""))
    if res["bibtex"]:
        L.append("BIBTEX: " + " | ".join(b["text"][:100] for b in res["bibtex"][:6]))
    if res.get("pdf"):
        L.append("PDF: %s (%s pages) sha256 %s..., unresolved ??/[?] in PDF text: %s" % (
            res["pdf"], res["pages"], res["pdf_sha256"][:16], res.get("pdf_unresolved_marks", "n/a")))
    L.append("report: %s" % (OUT / "build" / "build_report.json"))
    return "\n".join(L)


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if argv[0] == "probe":
        return probe()
    if argv[0] == "build":
        rest = argv[1:]
        main_f, engine, proj = "main.tex", "auto", "/app/output/latex"
        i = 0
        while i < len(rest):
            if rest[i] == "--main":
                main_f = rest[i + 1]; i += 2
            elif rest[i] == "--engine":
                engine = rest[i + 1]; i += 2
            else:
                proj = rest[i]; i += 1
        rc, res = build(proj, main_f, engine)
        if res.get("commands"):
            print(summary(res))
        return rc
    print("unknown command %s" % argv[0])
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
