#!/usr/bin/env python3
"""fmtkit: template-adaptation toolkit for academic manuscripts.

Commands (run in order; each finishes well inside the 60 s tool limit):
  intake     classify case files, extract a source-located format spec, detect conflicts, inventory the
             manuscript, prefill /app/work/decisions.json, write an early result.json
  scaffold   (material.json / docx / md manuscripts) convert to a faithful LaTeX source in /app/work
  build      assemble the target-template LaTeX, compile, measure the PDF, check spec + content fidelity
  finalize   previews, build.sh, checklist, change log, DELIVERY.md and the final result.json

Python 3 stdlib; PyMuPDF / python-docx used only when importable. See SKILL.md.
"""
import argparse, glob, json, os, re, shutil, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fk_common import (KIT_VERSION, find_case, load_json, save_json, read_text, write_text, run, which, out_dir,
                       work_dir, clip, numbers_in, load_state, save_state)
import fk_tex
import fk_spec

TEMPLATE_HINT = re.compile(r"(?i)template|模板|class|style|sample|guide|instructions?[-_ ]for|author[-_ ]?kit|cls")
REQ_HINT = re.compile(r"(?i)require|rule|spec|format|layout|guide|instruction|规定|要求|规范|格式|style")
TEXT_EXT = (".md", ".txt", ".json", ".yaml", ".yml", ".rst", ".html", ".csv")
IMG_EXT = (".png", ".jpg", ".jpeg", ".pdf", ".eps", ".svg", ".tif", ".tiff", ".gif", ".bmp")
FONT_EXT = (".ttf", ".otf", ".ttc")
UNNUMBERED = fk_tex.UNNUMBERED_DEFAULT
SAFE_PKGS = {"amsmath", "amssymb", "amsfonts", "amsthm", "graphicx", "booktabs", "multirow", "array", "siunitx",
             "url", "xcolor", "color", "bm", "mathtools", "upgreek", "textcomp", "gensymb", "subcaption", "float",
             "longtable", "tabularx", "threeparttable", "enumitem", "ulem", "soul", "cite", "makecell", "dcolumn",
             "algorithm", "algorithmic", "algpseudocode", "listings", "verbatim", "rotating", "pdflscape", "wrapfig",
             "chemformula", "mhchem", "physics", "esint", "nicefrac", "xfrac", "units", "natbib"}
SKIP_PKGS = {"geometry", "setspace", "fontenc", "inputenc", "times", "mathptmx", "lmodern", "caption", "titlesec",
             "fancyhdr", "hyperref", "fontspec", "newtxtext", "newtxmath", "txfonts", "helvet", "courier",
             "lineno", "showframe", "draftwatermark", "parskip", "indentfirst", "titling", "authblk", "sectsty"}


def P(*a):
    print(*a)
    sys.stdout.flush()


# ------------------------------------------------------------------ helpers

def case_root():
    p, case = find_case()
    return os.path.dirname(os.path.abspath(p)), case, p


def list_files(root):
    res = []
    for dp, dn, fn in os.walk(root):
        dn[:] = [d for d in dn if not d.startswith(".")]
        for f in fn:
            if f.startswith("."):
                continue
            ap = os.path.join(dp, f)
            res.append((ap, os.path.relpath(ap, root), os.path.getsize(ap)))
    res.sort(key=lambda x: x[1])
    return res


def has_document(p):
    try:
        return "\\begin{document}" in read_text(p, 400000)
    except Exception:
        return False


def placeholder_score(p):
    s = read_text(p, 200000)
    return len(re.findall(r"\b[A-Z]{4,}(?: [A-Z0-9]{2,}){0,4}\b", s)) + 5 * len(re.findall(r"(?i)lorem ipsum|insert|placeholder|your (title|name)|body text", s))


def classify(root, case):
    files = list_files(root)
    roles = {}
    named_in_case = json.dumps(case, ensure_ascii=False)
    tex = [f for f in files if f[1].lower().endswith(".tex")]
    for ap, rp, sz in files:
        low = rp.lower()
        ext = os.path.splitext(low)[1]
        base = os.path.basename(low)
        if base == "case.json" or base == "task.md":
            continue
        if ext in FONT_EXT:
            roles[rp] = "font"
        elif ext in (".cls", ".sty", ".bst", ".dotx", ".clo", ".bbx", ".cbx"):
            roles[rp] = "template"
        elif ext == ".bib":
            roles[rp] = "bib"
        elif ext == ".tex":
            if TEMPLATE_HINT.search(base) and "manuscript" not in base:
                roles[rp] = "template"
            elif has_document(ap):
                roles[rp] = "manuscript_candidate"
            else:
                roles[rp] = "tex_part"
        elif ext == ".docx" or ext == ".doc" or ext == ".odt":
            roles[rp] = "template" if TEMPLATE_HINT.search(base) else "manuscript_candidate"
        elif base == "material.json":
            roles[rp] = "material"
        elif ext in IMG_EXT:
            if ext == ".pdf" and REQ_HINT.search(base) and not re.search(r"fig|image|plot", base):
                roles[rp] = "requirements"
            else:
                roles[rp] = "image"
        elif ext in TEXT_EXT:
            if ext == ".json":
                try:
                    obj = load_json(ap)
                    if isinstance(obj, dict) and "paragraphs" in obj:
                        roles[rp] = "material"
                        continue
                except Exception:
                    pass
            if base in ("reference-anchors.json",):
                roles[rp] = "other"
            elif REQ_HINT.search(base) or TEMPLATE_HINT.search(base) or ext in (".json", ".yaml", ".yml"):
                roles[rp] = "requirements"
            elif ext == ".md" and re.search(r"(?i)manuscript|draft|paper|article", base):
                roles[rp] = "manuscript_candidate"
            else:
                roles[rp] = "requirements" if ext in (".md", ".txt") else "other"
        else:
            roles[rp] = "other"
    # several manuscript tex candidates: the most placeholder-like is the template
    cands = [r for r, v in roles.items() if v == "manuscript_candidate" and r.lower().endswith(".tex")]
    if len(cands) > 1 and not any(v == "template" and r.endswith(".tex") for r, v in roles.items()):
        scored = sorted(cands, key=lambda r: placeholder_score(os.path.join(root, r)))
        roles[scored[-1]] = "template"
    return files, roles


def pick_manuscript(roles):
    order = []
    for r, v in roles.items():
        if v in ("manuscript_candidate",):
            ext = os.path.splitext(r)[1].lower()
            pri = {".tex": 0, ".docx": 1, ".odt": 2, ".doc": 2, ".md": 3}.get(ext, 5)
            if re.search(r"(?i)manuscript|draft|paper|main|article|submission", r):
                pri -= 0.5
            order.append((pri, r))
    for r, v in roles.items():
        if v == "material":
            order.append((4, r))
    order.sort()
    return order[0][1] if order else None


def detect_target(roles, case, spec):
    """latex unless the template/requirements are Word-only."""
    instr = (case.get("task_instruction") or "") + json.dumps(case.get("organizer_workorder") or {}, ensure_ascii=False)
    tex_t = any(v == "template" and r.lower().endswith((".tex", ".cls", ".sty")) for r, v in roles.items())
    docx_t = any(v == "template" and r.lower().endswith((".docx", ".dotx")) for r, v in roles.items())
    if docx_t and not tex_t:
        return "docx"
    if re.search(r"(?i)\bword\b|docx|\.doc\b", instr) and not tex_t and not re.search(r"(?i)latex|\.tex", instr):
        return "docx"
    return "latex"


def font_available(name):
    if not name or not which("fc-list"):
        return None
    rc, out, _ = run(["fc-list", ":", "family"], timeout=15)
    fams = set()
    for line in out.split("\n"):
        for f in line.split(","):
            fams.add(f.strip().lower())
    return name.strip().lower() in fams


def supplied_fonts(root, roles):
    res = []
    for r, v in roles.items():
        if v == "font":
            res.append(os.path.join(root, r))
    return res


def chapter_requested(case, spec):
    instr = (case.get("task_instruction") or "") + " " + json.dumps(case.get("organizer_workorder") or {}, ensure_ascii=False)
    return bool(re.search(r"一章|章节形式|as (a|one) chapter|thesis chapter|学位论文的一章", instr)) or \
        bool(spec.get("chapter_mode", {}).get("value"))


# ------------------------------------------------------------------ material.json -> LaTeX

GREEK = ["alpha", "beta", "gamma", "delta", "epsilon", "zeta", "eta", "theta", "kappa", "lambda", "mu", "nu", "xi",
         "pi", "rho", "sigma", "tau", "phi", "chi", "psi", "omega", "Gamma", "Delta", "Theta", "Lambda", "Pi",
         "Sigma", "Phi", "Psi", "Omega"]


def tex_escape(s):
    rep = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_", "{": r"\{",
           "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"}
    s = "".join(rep.get(c, c) for c in s)
    uni = {"±": r"$\pm$", "×": r"$\times$", "≤": r"$\leq$", "≥": r"$\geq$", "°": r"$^\circ$", "µ": r"$\mu$",
           "μ": r"$\mu$", "−": "-", "–": "--", "—": "---", "→": r"$\rightarrow$", "≈": r"$\approx$", "∼": r"$\sim$",
           "·": r"$\cdot$", "²": r"$^2$", "³": r"$^3$", "‰": r"\textperthousand{}", "Δ": r"$\Delta$", "α": r"$\alpha$",
           "β": r"$\beta$", "γ": r"$\gamma$", "δ": r"$\delta$", "λ": r"$\lambda$", "σ": r"$\sigma$", "τ": r"$\tau$",
           "θ": r"$\theta$", "ρ": r"$\rho$", "η": r"$\eta$", "ε": r"$\varepsilon$", "κ": r"$\kappa$", "ν": r"$\nu$",
           "π": r"$\pi$", "ω": r"$\omega$", "Ω": r"$\Omega$", "φ": r"$\phi$", "ζ": r"$\zeta$", "χ": r"$\chi$"}
    return "".join(uni.get(c, c) for c in s)


UNI_MATH = {"±": r"\pm ", "×": r"\times ", "≤": r"\leq ", "≥": r"\geq ", "−": "-", "·": r"\cdot ", "∗": "^{*}",
            "∆": r"\Delta ", "Δ": r"\Delta ", "∂": r"\partial ", "∇": r"\nabla ", "∞": r"\infty ", "≈": r"\approx ",
            "≠": r"\neq ", "∑": r"\sum ", "∫": r"\int ", "√": r"\sqrt ", "→": r"\rightarrow ", "∈": r"\in ",
            "α": r"\alpha ", "β": r"\beta ", "γ": r"\gamma ", "δ": r"\delta ", "ε": r"\varepsilon ", "ζ": r"\zeta ",
            "η": r"\eta ", "θ": r"\theta ", "κ": r"\kappa ", "λ": r"\lambda ", "µ": r"\mu ", "μ": r"\mu ", "ν": r"\nu ",
            "ξ": r"\xi ", "π": r"\pi ", "ρ": r"\rho ", "σ": r"\sigma ", "τ": r"\tau ", "φ": r"\phi ", "χ": r"\chi ",
            "ψ": r"\psi ", "ω": r"\omega ", "Γ": r"\Gamma ", "Θ": r"\Theta ", "Λ": r"\Lambda ", "Σ": r"\Sigma ",
            "Φ": r"\Phi ", "Ψ": r"\Psi ", "Ω": r"\Omega ", "′": "'", "²": "^{2}", "³": "^{3}"}


def eq_to_tex(t):
    t = re.sub(r"\s*\(\s*([\dA-Za-z.\-]+)\s*\)\s*$", "", t.strip())
    t = re.sub(r"\s+", " ", t)
    out = t
    for g in sorted(GREEK, key=len, reverse=True):
        out = re.sub(r"(?<![A-Za-z\\])%s(?![A-Za-z])" % g, r"\\" + g + " ", out)
    out = out.replace("*", r"^{*}") if re.search(r"[A-Za-z]\*", out) else out
    for k, v in UNI_MATH.items():
        out = out.replace(k, v)
    out = out.replace("%", r"\%")
    return out


def find_image(root, n, hint=None):
    if hint:
        for c in glob.glob(os.path.join(root, "**", os.path.basename(hint)), recursive=True):
            return c
    pat = re.compile(r"(?i)(?:fig(?:ure)?|f)[-_ ]?0*%s(?!\d)" % n)
    hits = [c for c in glob.glob(os.path.join(root, "**", "*"), recursive=True)
            if os.path.splitext(c)[1].lower() in (".png", ".jpg", ".jpeg", ".pdf", ".eps") and pat.search(os.path.basename(c))]
    return sorted(hits)[0] if hits else None


def material_to_tex(mat, case, spec, chapter, root="/input"):
    """Faithful conversion; returns (tex, units map, notes)."""
    paras = mat.get("paragraphs") or []
    title = next((p["text"] for p in paras if p.get("type") == "title"), (case.get("source") or {}).get("title", ""))
    authors = next((re.sub(r"^Authors?:\s*", "", p["text"]) for p in paras if p.get("type") == "authors"), "")
    refs = [p for p in paras if p.get("type") in ("reference", "references")]
    refnum = {}
    for p in refs:
        m = re.match(r"\s*\[?(\d+)[\].]\s*", p["text"])
        if m:
            refnum[m.group(1)] = "r" + m.group(1)
    notes, units, body = [], [], []
    fig_n = tab_n = eq_n = 0
    pending_caption = None
    abstract = []

    def cite_sub(text):
        def rep(m):
            inner = m.group(1)
            keys = []
            for part in re.split(r"\s*,\s*", inner):
                r = re.match(r"(\d+)\s*[-–]\s*(\d+)$", part)
                if r:
                    keys += ["r%d" % i for i in range(int(r.group(1)), int(r.group(2)) + 1)]
                elif part.isdigit():
                    keys.append("r" + part)
                else:
                    return m.group(0)
            if refnum and not all(k[1:] in refnum for k in keys):
                return m.group(0)
            return "\x00CITE{" + ",".join(keys) + "}\x00"
        return re.sub(r"\[(\d+(?:\s*[-–]\s*\d+)?(?:\s*,\s*\d+(?:\s*[-–]\s*\d+)?)*)\]", rep, text)

    known = {"fig": set(), "tab": set(), "eq": set()}
    for q in paras:
        qt, qx = (q.get("type") or "").lower(), q.get("text") or ""
        m0 = re.match(r"^\s*(Fig\.?|Figure|Table)\s*(\d+(?:[-.]\d+)?)", qx)
        if m0 and qt in ("figure_caption", "fig_caption", "caption", "table", "figure"):
            if m0.group(1) == "Table" and (qt == "table" or any((r.get("type") or "") == "table" for r in paras)):
                known["tab"].add(m0.group(2))
            elif m0.group(1) != "Table":
                known["fig"].add(m0.group(2))
        if qt in ("equation", "formula"):
            me = re.search(r"\(\s*(\d+(?:[-.]\d+)?[a-z]?)\s*\)\s*$", qx)
            if me:
                known["eq"].add(me.group(1))

    def xref_sub(text):
        text = re.sub(r"\b(Figure|Fig\.|Figs?\.)\s+(\d+(?:[-.]\d+)?)(?![\d])", lambda m: "\x00REF{%s}{fig:%s}\x00" % (m.group(1), m.group(2)) if m.group(2) in known["fig"] else m.group(0), text)
        text = re.sub(r"\b(Table)\s+(\d+(?:[-.]\d+)?)(?![\d])", lambda m: "\x00REF{%s}{tab:%s}\x00" % (m.group(1), m.group(2)) if m.group(2) in known["tab"] else m.group(0), text)
        text = re.sub(r"\b(Eq\.|Equation|Eqs\.)\s*\((\d+(?:[-.]\d+)?[a-z]?)\)", lambda m: "\x00EQ{%s}{eq:%s}\x00" % (m.group(1), m.group(2)) if m.group(2) in known["eq"] else m.group(0), text)
        return text

    def render(text):
        t = xref_sub(cite_sub(text))
        parts = re.split(r"(\x00[^\x00]*\x00)", t)
        out = []
        for part in parts:
            if part.startswith("\x00CITE{"):
                out.append("\\cite{%s}" % part[6:-2])
            elif part.startswith("\x00REF{"):
                m = re.match(r"\x00REF\{([^}]*)\}\{([^}]*)\}\x00", part)
                out.append("%s~\\ref{%s}" % (tex_escape(m.group(1)), m.group(2)))
            elif part.startswith("\x00EQ{"):
                m = re.match(r"\x00EQ\{([^}]*)\}\{([^}]*)\}\x00", part)
                out.append("%s~(\\ref{%s})" % (tex_escape(m.group(1)), m.group(2)))
            else:
                t2 = tex_escape(part)
                t2 = re.sub(r"(?<![\w$])(\d+(?:\.\d+)?)\^(\d+|\{[^}]*\})", r"$\1^{\2}$", t2)
                out.append(t2)
        return "".join(out)
    levels = ["chapter", "section", "subsection", "subsubsection", "paragraph"] if chapter else \
        ["section", "subsection", "subsubsection", "paragraph"]
    shift = 1 if chapter else 0
    has_heading_paras = any((p.get("type") or "").lower() in ("heading", "section_heading", "title_heading") for p in paras)
    cur_path = []
    skip_secs = ("title", "front matter", "abstract", "references", "reference", "bibliography", "keywords", "authors")
    for p in paras:
        typ = (p.get("type") or "text").lower()
        pid = p.get("paragraph_id") or p.get("id") or ""
        text = p.get("text") or ""
        sec = p.get("section") or ""
        if typ in ("title", "authors", "reference", "references"):
            continue
        if sec.lower().startswith("abstract") and typ == "text":
            abstract.append((pid, text))
            continue
        if not has_heading_paras and sec and sec.strip().lower() not in skip_secs:
            path = [x.strip() for x in re.split(r"\s*>\s*", sec) if x.strip()]
            k = 0
            while k < min(len(path), len(cur_path)) and path[k] == cur_path[k]:
                k += 1
            for depth in range(k, len(path)):
                ht = path[depth]
                mnum = re.match(r"^\s*((?:\d+\.)*\d+|[A-Z]|[IVX]+)[.)]?\s+(?=\S)", ht)
                if mnum:
                    notes.append("%s: typed heading label '%s' removed from '%s'; numbering generated by the template" % (pid, mnum.group(1), ht))
                    ht = ht[mnum.end():]
                lvl = levels[min(depth + shift, len(levels) - 1)]
                star = "*" if any(ht.lower().startswith(u) for u in UNNUMBERED) else ""
                body.append("\n%% src: section field of %s\n\\%s%s{%s}\n" % (pid, lvl, star, tex_escape(ht)))
                units.append({"unit": "heading", "src": pid, "text": ht})
            cur_path = path
        if typ == "heading":
            m = re.match(r"^\s*((?:\d+\.)*\d+)\.?\s+(.*)$", text)
            depth = (m.group(1).count(".") + 1) if m else 1
            ht = m.group(2) if m else text
            lvl = levels[min(depth - 1 + shift, len(levels) - 1)]
            star = "*" if any(ht.lower().startswith(u) for u in UNNUMBERED) else ""
            body.append("\n%% src: %s\n\\%s%s{%s}\\label{sec:%s}\n" % (pid, lvl, star, tex_escape(ht), (m.group(1) if m else pid)))
            units.append({"unit": "heading", "src": pid, "text": ht})
            if m and ht != text:
                notes.append("%s: manual heading number '%s' removed; numbering now generated by the template" % (pid, m.group(1)))
            continue
        if typ in ("figure_caption", "fig_caption") or (typ == "caption" and re.match(r"^\s*(Fig\.?|Figure)\s*\d", text)
                                                         and not any((q.get("type") or "") in ("figure", "image") for q in paras)):
            m = re.match(r"^\s*(?:Figure|Fig\.?|Figs\.?)\s*(\d+(?:[-.]\d+)?)[.:]?\s*(.*)$", text, re.S)
            n = m.group(1) if m else str(fig_n + 1)
            fig_n = int(re.split(r"[-.]", n)[-1])
            ctext = m.group(2) if m else text
            ipaths = [x for x in (p.get("image_paths") or []) if os.path.isfile(x)]
            img = ipaths[0] if ipaths else find_image(root, n, p.get("image") or p.get("file"))
            if len(ipaths) > 1:
                w = 0.98 / len(ipaths)
                inc = "\n".join("\\includegraphics[width=%.2f\\linewidth]{%s}" % (w, os.path.basename(x)) for x in ipaths)
            elif img:
                inc = "\\includegraphics[width=0.85\\linewidth]{%s}" % os.path.basename(img)
            else:
                inc = "\\fbox{\\parbox[c][3cm][c]{0.8\\linewidth}{\\centering [Figure %s image not supplied]}}" % n
                notes.append("%s: no image file found for Figure %s; visible placeholder box, listed as a gap" % (pid, n))
            body.append("\n%% src: %s (figure caption%s)\n\\begin{figure}[tbp]\n\\centering\n%s\n\\caption{%s}\\label{fig:%s}\n\\end{figure}\n"
                        % (pid, ", image " + os.path.basename(img) if img else ", no image", inc, render(ctext), n))
            units.append({"unit": "figure %s" % n, "src": pid, "file": os.path.basename(img) if img else None})
            continue
        if typ == "caption":
            pending_caption = (pid, text)
            m = re.match(r"^\s*(Table|Figure|Fig\.)\s*(\d+(?:[-.]\d+)?)[.:]?\s*(.*)$", text, re.S)
            if m and m.group(1) == "Table":
                tab_n = int(re.split(r"[-.]", m.group(2))[-1])
            continue
        if typ in ("figure", "image"):
            cap_pid, cap = pending_caption or ("", "")
            m = re.match(r"^\s*(?:Figure|Fig\.)\s*(\d+(?:[-.]\d+)?)[.:]?\s*(.*)$", cap, re.S)
            n = m.group(1) if m else str(fig_n + 1)
            fig_n = int(re.split(r"[-.]", n)[-1])
            ctext = m.group(2) if m else cap
            img = os.path.basename(text.strip())
            body.append("\n%% src: %s (image), %s (caption)\n\\begin{figure}[tbp]\n\\centering\n\\includegraphics[width=0.85\\linewidth]{%s}\n\\caption{%s}\\label{fig:%s}\n\\end{figure}\n"
                        % (pid, cap_pid, img, render(ctext), n))
            units.append({"unit": "figure %s" % n, "src": "%s + %s" % (pid, cap_pid), "file": img})
            pending_caption = None
            continue
        if typ == "table":
            cap_pid, cap = pending_caption or ("", "")
            first, _, rest_rows = text.partition("\n")
            if not cap and re.match(r"^\s*Table\s*\d+", first) and "|" not in first:
                cap_pid, cap, text = pid, first, rest_rows
            m = re.match(r"^\s*Table\s*(\d+(?:[-.]\d+)?)[.:]?\s*(.*)$", cap, re.S)
            n = m.group(1) if m else str(tab_n + 1)
            tab_n = int(re.split(r"[-.]", n)[-1])
            rows = [r for r in text.split("\n") if r.strip()]
            cells = [[c.strip() for c in re.split(r"\s*\|\s*|\t", r.strip().strip("|"))] for r in rows]
            ncol = max(len(c) for c in cells) if cells else 1
            lines = ["\\toprule"]
            for i, c in enumerate(cells):
                c = c + [""] * (ncol - len(c))
                lines.append(" & ".join(render(x) for x in c) + " \\\\")
                if i == 0:
                    lines.append("\\midrule")
            lines.append("\\bottomrule")
            if p.get("reconstructed"):
                notes.append("%s: table rebuilt from the PDF column layout; check every cell against the PDF page %s" % (pid, p.get("page")))
            body.append("\n%% src: %s (table%s), %s (caption)\n\\begin{table}[tbp]\n\\centering\n\\caption{%s}\\label{tab:%s}\n\\begin{tabular}{%s}\n%s\n\\end{tabular}\n\\end{table}\n"
                        % (pid, ", RECONSTRUCTED from PDF layout" if p.get("reconstructed") else "", cap_pid, render(m.group(2) if m else cap), n, "l" + "c" * (ncol - 1), "\n".join(lines)))
            units.append({"unit": "table %s" % n, "src": "%s + %s" % (pid, cap_pid), "cells": sum(len(c) for c in cells)})
            pending_caption = None
            continue
        if typ in ("equation", "formula"):
            m = re.search(r"\(\s*(\d+(?:[-.]\d+)?[a-z]?)\s*\)\s*$", text)
            n = m.group(1) if m else str(eq_n + 1)
            eq_n = int(re.split(r"[-.]", re.sub(r"[a-z]$", "", n))[-1])
            body.append("\n%% src: %s  RECONSTRUCTED from flattened text: %s\n\\begin{equation}\n%s\n\\label{eq:%s}\n\\end{equation}\n"
                        % (pid, text.replace("\n", " "), eq_to_tex(text), n))
            units.append({"unit": "equation (%s)" % n, "src": pid, "raw": text})
            notes.append("%s: equation rebuilt from flattened text; verify symbols against the source" % pid)
            continue
        if typ in ("footnote", "note"):
            # attach to the previous text paragraph
            for i in range(len(body) - 1, -1, -1):
                if body[i].startswith("\n% src: ") and "\\begin{" not in body[i] and "\\section" not in body[i] and "\\chapter" not in body[i]:
                    body[i] = body[i].rstrip() + "\\footnote{%s %% src: %s\n}\n" % (render(text), pid)
                    break
            else:
                body.append("\\footnote{%s}%% src: %s\n" % (render(text), pid))
            units.append({"unit": "footnote", "src": pid})
            continue
        body.append("\n%% src: %s\n%s\n" % (pid, render(text)))
        units.append({"unit": "paragraph", "src": pid})
    if pending_caption:
        notes.append("%s: caption without a matching figure/table body; kept as text" % pending_caption[0])
        body.append("\n%% src: %s (caption without float)\n%s\n" % (pending_caption[0], render(pending_caption[1])))
    out = ["\\documentclass{%s}" % ("report" if chapter else "article"), "\\usepackage{graphicx}",
           "\\usepackage{amsmath}", "\\usepackage{booktabs}", "\\title{%s}" % tex_escape(title),
           "\\author{%s}" % " \\and ".join(tex_escape(a.strip()) for a in re.split(r",\s*(?![^()]*\))", authors) if a.strip()),
           "\\date{}", "\\begin{document}", "\\maketitle"]
    if abstract:
        out.append("\\begin{abstract}")
        for pid, t in abstract:
            out.append("%% src: %s\n%s\n" % (pid, render(t)))
        out.append("\\end{abstract}")
    out += body
    if refs:
        out.append("\n\\begin{thebibliography}{%d}" % max(9, len(refs)))
        for p in refs:
            m = re.match(r"\s*\[?(\d+)[\].]\s*(.*)$", p["text"], re.S)
            key = "r" + m.group(1) if m else p.get("paragraph_id")
            txt = m.group(2) if m else p["text"]
            out.append("%% src: %s\n\\bibitem{%s} %s" % (p.get("paragraph_id"), key, tex_escape(txt)))
        out.append("\\end{thebibliography}")
    out.append("\\end{document}\n")
    return "\n".join(out), units, notes


def pdf_to_material(pdf):
    rc, txt, _ = run(["pdftotext", "-enc", "UTF-8", pdf, "-"], timeout=40)
    if rc != 0:
        try:
            import fitz
            txt = "\n\n".join(pg.get_text() for pg in fitz.open(pdf))
        except Exception:
            txt = ""
    txt = txt.replace("\f", "\n\n")
    txt = re.sub(r"-\n(?=[a-z])", "", txt)
    blocks = [re.sub(r"\s*\n\s*", " ", b).strip() for b in re.split(r"\n\s*\n", txt)]
    blocks = [b for b in blocks if b and not re.fullmatch(r"\d{1,4}", b)]
    heads = re.compile(r"(?i)^(abstract|introduction|background|methods?|materials and methods|results|discussion|conclusions?|"
                       r"acknowledg\w*|references|bibliography|appendix|funding|data availability)\b")
    paras, section, in_refs, title_done = [], "Front matter", False, False
    for b in blocks:
        n = len(paras) + 1
        pid = "PDF-P%03d" % n
        if not title_done and len(b) < 250:
            paras.append({"paragraph_id": pid, "section": "Title", "type": "title", "text": b})
            title_done = True
            continue
        hm = re.match(r"^((?:\d+\.)*\d+\.?|[IVX]+\.)\s+([A-Z][^.]{2,80})$", b)
        if (hm or heads.match(b)) and len(b) < 90:
            name = hm.group(2) if hm else b
            in_refs = bool(re.match(r"(?i)references|bibliography", name))
            section = name
            if not in_refs:
                paras.append({"paragraph_id": pid, "section": name, "type": "heading", "text": b})
            continue
        if in_refs:
            for r in re.split(r"(?=\[\d+\]\s)|(?<=\.)\s+(?=\d+\.\s+[A-Z])", b):
                if r.strip():
                    paras.append({"paragraph_id": "PDF-P%03d" % (len(paras) + 1), "section": "References", "type": "reference", "text": r.strip()})
            continue
        typ = "text"
        if re.match(r"^(Fig\.?|Figure)\s*\d+", b):
            typ = "figure_caption"
        elif re.match(r"^Table\s*\d+", b):
            typ = "caption"
        if section.lower().startswith("abstract"):
            section = "Abstract"
        paras.append({"paragraph_id": pid, "section": section, "type": typ, "text": b})
    return {"paper_id": os.path.basename(pdf), "source": "pdftotext extraction", "paragraphs": paras}


# ------------------------------------------------------------------ docx manuscript inventory

def docx_inventory(path):
    import zipfile
    inv = {"file": path}
    try:
        z = zipfile.ZipFile(path)
        doc = z.read("word/document.xml").decode("utf-8", "replace")
    except Exception as ex:
        return {"error": str(ex)}
    names = z.namelist()
    inv["paragraphs"] = len(re.findall(r"<w:p[ >]", doc))
    inv["headings"] = len(re.findall(r'<w:pStyle w:val="(?:Heading|heading|Titre|berschrift)\d', doc))
    inv["tables"] = len(re.findall(r"<w:tbl>", doc))
    inv["images"] = len(re.findall(r"<w:drawing>|<w:pict>", doc))
    inv["equations"] = len(re.findall(r"<m:oMath[ >]", doc))
    inv["footnote_refs"] = len(re.findall(r"<w:footnoteReference", doc))
    inv["endnote_refs"] = len(re.findall(r"<w:endnoteReference", doc))
    inv["comments"] = len(re.findall(r"<w:commentReference", doc))
    inv["insertions"] = len(re.findall(r"<w:ins ", doc))
    inv["deletions"] = len(re.findall(r"<w:del ", doc))
    inv["fields"] = len(re.findall(r"<w:fldSimple|<w:instrText", doc))
    inv["section_breaks"] = len(re.findall(r"<w:sectPr", doc))
    inv["bookmarks"] = len(re.findall(r"<w:bookmarkStart", doc))
    inv["has_comments_part"] = "word/comments.xml" in names
    txt = re.sub(r"<w:p[ >].*?</w:p>", lambda m: " ".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", m.group(0))) + "\n", doc, flags=re.S)
    txt = re.sub(r"<[^>]+>", "", txt)
    inv["_text"] = txt
    inv["words"] = len(txt.split())
    return inv


# ------------------------------------------------------------------ intake

def default_ref_pattern(spec, req_text):
    """Field order for article references; refined by the agent in decisions.json."""
    t = req_text.lower()
    if "[j]" in t or "7714" in t:
        return "{authors}. {title}[J]. {journal}, {year}, {volume}: {pages}."
    if re.search(r"volume \(year\) pages|vol(ume)?\s*\(year\)", t):
        return "{authors}, {title}, \\textit{{journal}} {volume} ({year}) {pages}."
    if re.search(r"year;\s*vol", t):
        return "{authors}. {title}. {journal} {year};{volume}:{pages}."
    return None


def cmd_intake(a):
    root, case, cpath = case_root()
    W, O = work_dir(), out_dir()
    files, roles = classify(root, case)
    ms = pick_manuscript(roles)
    if not ms:
        pdfs = [(os.path.getsize(os.path.join(root, r)), r) for r, v in roles.items()
                if r.lower().endswith(".pdf") and v in ("image", "other") and not re.search(r"(?i)fig|image|plot|template|guide|rule|instruction", r)]
        if pdfs:
            ms = sorted(pdfs)[-1][1]
            roles[ms] = "manuscript_pdf"
    tmpl = [r for r, v in roles.items() if v == "template"]
    reqs = [r for r, v in roles.items() if v == "requirements"]
    # requirement PDFs -> text
    spec_files = []
    for r in tmpl:
        spec_files.append((os.path.join(root, r), "template"))
    for r in reqs:
        ap = os.path.join(root, r)
        if r.lower().endswith(".pdf"):
            txt = os.path.join(W, "req_" + re.sub(r"\W", "_", r) + ".txt")
            run(["pdftotext", "-layout", ap, txt], timeout=25)
            if os.path.exists(txt):
                spec_files.append((txt, "requirements"))
        else:
            spec_files.append((ap, "requirements"))
    cands = fk_spec.collect(spec_files, root, case)
    instr = case.get("task_instruction") or ""
    file_keys = set(c["key"] for c in cands)
    for c in fk_spec.from_text_line(instr, "case.json:task_instruction", "case"):
        # the instruction may describe the SOURCE layout; it sets a target value only where no
        # template or requirement file states one
        if c["key"] not in ("header", "footer", "chapter_mode", "toc", "fonts_embedded", "ref_style") and c["key"] not in file_keys:
            cands.append(c)
    spec, conflicts = fk_spec.resolve(cands)
    req_text = ""
    for p, role in spec_files:
        try:
            req_text += read_text(p, 300000) + "\n"
        except Exception:
            pass
    chapter = chapter_requested(case, spec)
    ex_pattern, ex_src = None, None
    for r in tmpl:
        if r.lower().endswith(".tex"):
            tt = read_text(os.path.join(root, r))
            for bm in re.finditer(r"\\bibitem(?:\[[^\]]*\])?\{[^}]*\}(.*?)(?=\\bibitem|\\end\{thebibliography\})", tt, re.S):
                pat = fk_tex.pattern_from_example(bm.group(1))
                if pat:
                    ex_pattern, ex_src = pat, "%s:L%d (example reference entry)" % (r, tt.count("\n", 0, bm.start()) + 1)
                    break
    target = detect_target(roles, case, spec)
    # manuscript inventory
    inv, mode = {}, None
    if ms:
        ap = os.path.join(root, ms)
        ext = os.path.splitext(ms)[1].lower()
        if ext == ".tex":
            mode = "tex"
            inv = fk_tex.inventory(read_text(ap), ms)
        elif ext in (".docx", ".odt", ".doc"):
            mode = "docx"
            inv = docx_inventory(ap)
        elif roles.get(ms) == "manuscript_pdf":
            mode = "pdf"
            inv = {"file": ms, "bytes": os.path.getsize(ap), "note": "manuscript only as PDF: scaffold extracts its text (layout and math are not recoverable exactly)"}
        elif roles.get(ms) == "material":
            mode = "material"
            mat = load_json(ap)
            ps = mat.get("paragraphs") or []
            from collections import Counter
            inv = {"file": ms, "paragraph_types": dict(Counter((p.get("type") or "text") for p in ps)),
                   "paragraphs": len(ps)}
        else:
            mode = "md"
            inv = {"file": ms, "chars": os.path.getsize(ap)}
    fonts = supplied_fonts(root, roles)
    bf = (spec.get("body_font") or {}).get("value")
    favail = font_available(bf) if bf else None
    lsep = None
    msep = re.search(r"(?:Figure|Fig\.?|Table|Eq\.?|equation)s?\s*[\"'“]?\s*\(?N\s*([-–.])\s*M", req_text)
    if msep:
        lsep = "-" if msep.group(1) in "-–" else "."
    if lsep is None:
        mz = re.search(r"[图表]\s*(?:N|\d+|[一二三])\s*([-–.．])\s*(?:M|\d+)", req_text)
        if mz:
            lsep = "-" if mz.group(1) in "-–" else "."
    zh_chap = bool(re.search(r"第\s*(?:N|\d+|[一二三])\s*章", req_text))
    if re.search(r"图\s*(?:N|\d)", req_text) and "figure_label" not in spec:
        spec["figure_label"] = {"value": "图", "source": "requirements text (图 N)", "origin": "requirements", "all_sources": []}
    if re.search(r"表\s*(?:N|\d)", req_text) and "table_label" not in spec:
        spec["table_label"] = {"value": "表", "source": "requirements text (表 N)", "origin": "requirements", "all_sources": []}
    st = {"label_sep": lsep, "zh_chapter": zh_chap, "root": root, "case_json": cpath, "case_id": case.get("case_id"), "manuscript": ms, "mode": mode,
          "templates": tmpl, "requirements": reqs, "roles": roles, "target": target, "chapter": chapter,
          "fonts_supplied": fonts, "body_font_available": favail, "spec": spec, "conflicts": conflicts,
          "t_intake": time.time(), "kit": KIT_VERSION}
    save_state(st)
    save_json(os.path.join(W, "intake.json"), {"state": st, "candidates": cands, "inventory": {k: v for k, v in inv.items() if not k.startswith("_")}})
    # prefill decisions
    dec_p = os.path.join(W, "decisions.json")
    if not os.path.exists(dec_p) or a.force:
        sv = {k: v["value"] for k, v in spec.items()}
        dec = {"spec": sv,
               "reasons": {c["key"]: "AUTO by precedence (%s); confirm or change" % c["rule"] for c in conflicts},
               "conflict_notes": [],
               "front": {"title": None, "authors": None, "affiliations": None, "abstract": None, "keywords": None,
                         "short_title": None},
               "ref_pattern": ex_pattern or default_ref_pattern(spec, req_text),
               "ref_pattern_source": ex_src or ("requirements text" if default_ref_pattern(spec, req_text) else None),
               "ref_keep_first": None,
               "ref_reorder_by_citation": bool(re.search(r"(?i)order of (first )?citation|order of appearance|按.*引用.*顺序", req_text + json.dumps(sv))),
               "heading_shift": 1 if (chapter and mode in ("tex", "md", "docx")) else 0,
               "unnumbered_headings": ["Acknowledgements", "Acknowledgments", "References", "Funding",
                                       "Data availability", "Conflict of interest", "Author contributions", "Abstract"],
               "preamble_extra": "",
               "keep_template_body_example": False}
        save_json(dec_p, dec)
    # early result.json
    write_result(st, status="in_progress", note="intake done; build pending")
    # ---- digest
    P("fmtkit %s intake | case_id=%s | manuscript=%s (mode %s) | target=%s | chapter_mode=%s" % (
        KIT_VERSION, case.get("case_id"), ms, mode, target, chapter))
    P("FILES:")
    for ap, rp, sz in files:
        if os.path.basename(rp) in ("case.json",):
            continue
        P("  %-14s %7d  %s" % (roles.get(rp, "-"), sz, rp))
    P("SPEC (resolved; key = value  <- source):")
    for k in sorted(spec):
        v = spec[k]
        P("  %-20s = %-32s <- %s%s" % (k, clip(str(v["value"]), 32), v["source"], "  [%s]" % v["origin"] if v["origin"] != "requirements" else ""))
    missing = [k for k in ("paper", "columns", "body_font", "body_size_pt", "line_spacing", "margin_top_mm",
                           "margin_left_mm", "table_caption", "figure_caption", "ref_style") if k not in spec]
    if missing:
        P("NOT FOUND in the supplied files (do not invent; the class default applies and is reported): " + ", ".join(missing))
    if conflicts:
        P("CONFLICTS (auto-resolved by precedence; confirm in decisions.json 'reasons'):")
        for c in conflicts:
            P("  %s: %s -> chosen %s" % (c["key"], " vs ".join("%s (%s)" % (x["value"], x["source"]) for x in c["candidates"]),
                                         c["auto_choice"]))
    P("REFERENCE PATTERN (decisions.json ref_pattern): %s  <- %s" % (ex_pattern or default_ref_pattern(spec, req_text),
                                                                     ex_src or "requirements text heuristics / none: set it from the style rule"))
    if bf:
        P("FONT: %s available=%s; supplied font files: %s" % (bf, favail, [os.path.relpath(f, root) for f in fonts] or "none"))
    P("MANUSCRIPT INVENTORY: " + json.dumps(inv.get("counts") or {k: v for k, v in inv.items() if not k.startswith("_") and k not in ("file",) and not isinstance(v, (list, dict))} or inv.get("paragraph_types"), ensure_ascii=False))
    if mode == "tex":
        P("  headings: " + "; ".join("%s%s %s" % (h["level"], "*" if h["starred"] else "", clip(h["title"], 40)) for h in inv["headings"][:30]))
        P("  floats: " + "; ".join("%s(%s) cap_first=%s vrules=%s" % (f["env"], f["label"], f["caption_first"], f["vrules"]) for f in inv["floats"]))
        P("  bibitems=%d bibfiles=%s" % (len(inv["bibitems"]), inv.get("bibfiles")))
    if mode == "docx":
        P("  docx units: comments=%s insertions=%s deletions=%s fields=%s footnotes=%s equations=%s images=%s tables=%s" % (
            inv.get("comments"), inv.get("insertions"), inv.get("deletions"), inv.get("fields"), inv.get("footnote_refs"),
            inv.get("equations"), inv.get("images"), inv.get("tables")))
    P("WROTE /app/work/intake.json, /app/work/decisions.json (prefilled), early /app/output/result.json")
    P("NEXT: read the template + requirement files (cat) in ONE call, then edit decisions.json only where needed, then: %s"
      % ("fmtkit wordfit (Word manuscript + Word template: restyle in Word, keep every unit)" if (mode == "docx" and target == "docx")
         else "fmtkit scaffold, then fmtkit build" if mode in ("material", "docx", "md", "pdf") else "fmtkit build"))
    if not ms:
        P("NO MANUSCRIPT FOUND among the case files: report this as a gap; do not write one. finalize will mark the case partial.")


# ------------------------------------------------------------------ scaffold (non-LaTeX manuscripts)

def cmd_scaffold(a):
    st = load_state()
    root, W = st["root"], work_dir()
    ms = st["manuscript"]
    ap = os.path.join(root, ms)
    dec = load_json(os.path.join(W, "decisions.json"), {})
    notes = []
    if st["mode"] == "material":
        tex, units, notes = material_to_tex(load_json(ap), load_json(st["case_json"]), st["spec"], st["chapter"], root)
        save_json(os.path.join(W, "material_units.json"), units)
    elif st["mode"] == "pdf":
        try:
            import fk_pdfsrc
            mat, pnotes, body_txt = fk_pdfsrc.pdf_to_material(ap, W)
        except Exception as e:  # never block the case on the layout parser
            mat, pnotes, body_txt = pdf_to_material(ap), ["layout-aware PDF extraction failed (%s); plain pdftotext fallback used" % e], ""
        save_json(os.path.join(W, "material_from_pdf.json"), mat)
        write_text(os.path.join(W, "pdf_source_body.txt"), body_txt)
        tex, units, notes = material_to_tex(mat, load_json(st["case_json"]), st["spec"], st["chapter"], root)
        notes = pnotes + notes
        notes.insert(0, "manuscript supplied only as PDF: layout-aware extraction into /app/work/material_from_pdf.json "
                        "(paragraph ids PDF-Pnnn with page numbers); tables and equations are rebuilt and flagged "
                        "RECONSTRUCTED, figure images are the PDF's own raster images; build compares the delivered PDF "
                        "with the source PDF text (check pdf_source_coverage)")
    elif st["mode"] in ("docx", "md"):
        if not which("pandoc"):
            P("ERROR: pandoc missing; cannot convert %s. Write /app/work/source.tex by hand from the manuscript text." % ms)
            return
        media = os.path.join(W, "media")
        rc, out, _ = run(["pandoc", ap, "-s", "-t", "latex", "--track-changes=all", "--extract-media=" + media,
                          "-o", os.path.join(W, "source.tex")], timeout=40)
        if rc != 0:
            P("pandoc failed: " + clip(out, 800))
            return
        tex = read_text(os.path.join(W, "source.tex"))
        notes.append("converted %s with pandoc --track-changes=all (comments/insertions/deletions kept as marks)" % ms)
    else:
        P("manuscript is already LaTeX; scaffold not needed")
        return
    write_text(os.path.join(W, "source.tex"), tex)
    st["source_tex"] = os.path.join(W, "source.tex")
    st["scaffold_notes"] = notes
    save_state(st)
    inv = fk_tex.inventory(tex, "source.tex")
    P("WROTE /app/work/source.tex (%d chars) from %s; units: %s" % (len(tex), ms, json.dumps(inv["counts"])))
    for n in notes[:12]:
        P("  note: " + n)
    eqs = [l for l in tex.split("\n") if "RECONSTRUCTED" in l]
    if eqs:
        P("EQUATIONS rebuilt from flattened text (fix the LaTeX lines under these comments in /app/work/source.tex if wrong):")
        for l in eqs[:12]:
            P("  " + clip(l, 160))
    P("NEXT: fmtkit build")


# ------------------------------------------------------------------ assemble

def fill_front(front_block, fr, changes):
    out = front_block
    rules = [(r"(?<![A-Z])SHORT TITLE[^{}\n]*", "short_title"), (r"(?<![A-Z])(?:FULL )?TITLE(?! [A-Z]*\))(?:[^{}\n\\]*)?", "title"),
             (r"AUTHOR(?:S| LIST| NAMES?)?[^{}\n\\]*", "authors"),
             (r"AFFILIATIONS?[^{}\n\\]*", "affiliations"), (r"ABSTRACT[^{}\n\\]*", "abstract"),
             (r"KEYWORD[^{}\n\\]*", "keywords")]
    for pat, key in rules:
        val = fr.get(key)
        m = re.search(pat, out)
        if not m:
            continue
        if key == "keywords":
            m2 = re.search(r"KEYWORD[^{}\n]*", out)
            if m2 and val:
                out = out[:m2.start()] + val + out[m2.end():]
                changes.append({"action": "front matter: keywords filled", "after": clip(val, 120)})
            continue
        if val:
            out = out[:m.start()] + val + out[m.end():]
            if "TO BE SUPPLIED" in val:
                changes.append({"action": "front matter: %s not in the manuscript; visible placeholder left (human check)" % key, "after": clip(val, 120)})
            else:
                changes.append({"action": "front matter: %s filled from manuscript" % key, "after": clip(val, 120)})
        else:
            out = out[:m.start()] + "[TO BE SUPPLIED: %s]" % key + out[m.end():]
            changes.append({"action": "front matter: %s not in manuscript; visible placeholder left" % key, "human_check": True})
    return out


def patch_preamble(pre, spec_dec, st, changes, conflicts_fixed):
    """Apply decided spec values to a template preamble where the template differs."""
    def geo_set(pre, key, val):
        m = re.search(r"\\usepackage\[([^\]]*)\]\{geometry\}", pre)
        if not m:
            return pre, False
        opts = m.group(1)
        if re.search(r"\b%s\s*=" % key, opts):
            new = re.sub(r"\b%s\s*=\s*[\d.]+\s*\w+" % key, "%s=%smm" % (key, val), opts)
        else:
            new = opts + ",%s=%smm" % (key, val)
        if new == opts:
            return pre, False
        return pre[:m.start(1)] + new + pre[m.end(1):], True
    adds = []
    bf = spec_dec.get("body_font")
    if bf and not re.search(r"\\setmainfont|\\usepackage(\[[^\]]*\])?\{(times|mathptmx|newtxtext|tgtermes|lmodern|libertine|ctex)\}|\\documentclass(\[[^\]]*\])?\{ctex", pre):
        if which("xelatex"):
            adds += ["\\usepackage{fontspec}", "\\setmainfont{%s}" % bf]
            changes.append({"action": "template sets no body font; added \\setmainfont{%s} (decided spec)" % bf, "rule": "body_font"})
    ls = spec_dec.get("line_spacing")
    if isinstance(ls, (int, float)) and ls != 1 and not re.search(r"\\linespread|\\setstretch|spacing\b", pre):
        adds += ["\\usepackage{setspace}", "\\setstretch{%s}" % ls]
        changes.append({"action": "template sets no line spacing; added \\setstretch{%s} (decided spec)" % ls, "rule": "line_spacing"})
    if spec_dec.get("paragraph_indent") == "none" and "\\parindent" not in pre:
        adds.append("\\setlength{\\parindent}{0pt}")
        changes.append({"action": "paragraph first-line indent removed (decided spec)", "rule": "paragraph_indent"})
    if spec_dec.get("paragraph_space_pt") is not None and "\\parskip" not in pre:
        adds.append("\\setlength{\\parskip}{%spt}" % spec_dec["paragraph_space_pt"])
        changes.append({"action": "paragraph spacing %s pt (decided spec)" % spec_dec["paragraph_space_pt"], "rule": "paragraph_space_pt"})
    if adds:
        hm = re.search(r"\\usepackage(\[[^\]]*\])?\{hyperref\}", pre)
        block = "% added by fmtkit from the decided spec (the template does not set these)\n" + "\n".join(adds) + "\n"
        pre = pre[:hm.start()] + block + pre[hm.start():] if hm else pre + block
    bs = spec_dec.get("body_size_pt")
    dm = re.search(r"\\documentclass\[([^\]]*)\]", pre)
    if isinstance(bs, (int, float)) and bs in (10, 11, 12) and dm:
        om = re.search(r"\b(1[012])pt\b", dm.group(1))
        if om and int(om.group(1)) != int(bs):
            opts = dm.group(1)[:om.start()] + "%dpt" % int(bs) + dm.group(1)[om.end():]
            pre = pre[:dm.start(1)] + opts + pre[dm.end(1):]
            changes.append({"action": "class option %spt -> %dpt (decided spec body_size_pt)" % (om.group(1), int(bs)), "rule": "body_size_pt"})
    for k, gk in (("margin_top_mm", "top"), ("margin_bottom_mm", "bottom"), ("margin_left_mm", "left"),
                  ("margin_right_mm", "right"), ("column_gap_mm", "columnsep")):
        v = spec_dec.get(k)
        if v is None:
            continue
        m = re.search(r"\b%s\s*=\s*([\d.]+)\s*mm" % gk, pre)
        if m and abs(float(m.group(1)) - float(v)) > 0.05:
            pre, ok = geo_set(pre, gk, v)
            if ok:
                changes.append({"action": "template geometry %s %s mm -> %s mm (decided spec)" % (gk, m.group(1), v), "rule": k})
    return pre


def font_fix(pre, st, changes, human):
    m = re.search(r"\\setmainfont(\[[^\]]*\])?\{([^}]*)\}(\[[^\]]*\])?", pre)
    if not m:
        return pre
    fam = m.group(2).strip()
    avail = font_available(fam)
    files = st.get("fonts_supplied") or []
    if avail is False or avail is None:
        fam_key = fam.replace(" ", "").lower()
        hits = [f for f in files if fam_key in os.path.basename(f).replace(" ", "").replace("-", "").lower()]
        if hits:
            d = os.path.dirname(hits[0]) + "/"
            names = [os.path.splitext(os.path.basename(h))[0] for h in hits]
            reg = next((n for n in names if re.search(r"(?i)regular|roman|book", n)), names[0])
            ext = os.path.splitext(hits[0])[1]
            opt = "[Path=%s, Extension=%s, UprightFont=%s" % (d, ext, reg)
            for style, keys in (("BoldFont", ("bold",)), ("ItalicFont", ("italic",)), ("BoldItalicFont", ("bolditalic",))):
                for n in names:
                    nl = n.lower().replace("-", "").replace("_", "")
                    if style == "BoldFont" and "bold" in nl and "italic" not in nl:
                        opt += ", BoldFont=%s" % n
                    elif style == "ItalicFont" and "italic" in nl and "bold" not in nl:
                        opt += ", ItalicFont=%s" % n
                    elif style == "BoldItalicFont" and "bold" in nl and "italic" in nl:
                        opt += ", BoldItalicFont=%s" % n
            opt += "]"
            new = "\\setmainfont{%s}%s" % (reg, opt)
            pre = pre[:m.start()] + new + pre[m.end():]
            changes.append({"action": "font '%s' not registered with fontconfig; loaded from the supplied files %s" % (fam, ", ".join(os.path.basename(h) for h in hits))})
        elif avail is False:
            human.append("Required font '%s' is neither installed nor supplied; compiled with a fallback (see build log) - confirm before submission" % fam)
            fbline = fallback_font_line(fam)
            if fbline:
                pre = pre[:m.start()] + fbline + pre[m.end():]
                changes.append({"action": "font '%s' unavailable -> fallback %s" % (fam, fbline), "human_check": True})
    return pre


def fallback_font_line(fam):
    serif = not re.search(r"(?i)sans|arial|helvetica|calibri", fam or "")
    for fb in (("Liberation Serif", "TeX Gyre Termes", "Nimbus Roman", "DejaVu Serif") if serif else
               ("Liberation Sans", "TeX Gyre Heros", "Nimbus Sans", "DejaVu Sans")):
        if font_available(fb):
            return "\\setmainfont{%s}" % fb
    stem = "texgyretermes" if serif else "texgyreheros"
    rc, out, _ = run(["kpsewhich", stem + "-regular.otf"], timeout=10)
    if rc == 0 and out.strip():
        return "\\setmainfont{%s}[Extension=.otf, UprightFont=*-regular, BoldFont=*-bold, ItalicFont=*-italic, BoldItalicFont=*-bolditalic]" % stem
    return None


def gen_preamble(spec, st, dec, needed_pkgs, changes, human):
    """Preamble generated from the decided spec when no LaTeX template is supplied."""
    chapter = st.get("chapter")
    size = spec.get("body_size_pt")
    opts = []
    extra_size = None
    if size in (10, 11, 12):
        opts.append("%dpt" % size)
    elif size:
        extra_size = size
    paper = str(spec.get("paper") or "A4").lower()
    opts.append({"a4": "a4paper", "letter": "letterpaper", "a5": "a5paper", "b5": "b5paper"}.get(paper, "a4paper"))
    if spec.get("columns") == 2:
        opts.append("twocolumn")
    if chapter:
        opts.append("openany")
    cls = "report" if chapter else "article"
    L = ["%% Generated by fmtkit %s from the decided format spec (decisions.json); every value below is traced in checklist.md" % KIT_VERSION,
         "\\documentclass[%s]{%s}" % (",".join(opts), cls)]
    font = spec.get("body_font")
    if font:
        L.append("\\usepackage{fontspec}")
        avail = font_available(font)
        files = st.get("fonts_supplied") or []
        if avail or not files:
            L.append("\\setmainfont{%s}" % font)
        else:
            L.append("\\setmainfont{%s}" % font)
    geo = []
    for k, g in (("margin_top_mm", "top"), ("margin_bottom_mm", "bottom"), ("margin_left_mm", "left"),
                 ("margin_right_mm", "right"), ("column_gap_mm", "columnsep")):
        if spec.get(k) is not None:
            geo.append("%s=%smm" % (g, spec[k]))
    if spec.get("header") or spec.get("footer"):
        geo.append("headheight=14pt")
    if geo:
        L.append("\\usepackage[%s]{geometry}" % ",".join(geo))
    L += ["\\usepackage{graphicx}", "\\usepackage{amsmath}", "\\usepackage{amssymb}", "\\usepackage{booktabs}"]
    for p in needed_pkgs:
        if p not in ("graphicx", "amsmath", "amssymb", "booktabs"):
            L.append("\\usepackage{%s}" % p)
    ls = spec.get("line_spacing")
    if isinstance(ls, (int, float)) and ls != 1:
        L += ["\\usepackage{setspace}", "\\setstretch{%s}" % ls]
    if extra_size:
        L.append("\\AtBeginDocument{\\fontsize{%s}{%s}\\selectfont}" % (extra_size, round(extra_size * 1.2, 1)))
    pin = spec.get("paragraph_indent")
    if pin == "none":
        L.append("\\setlength{\\parindent}{0pt}")
    elif isinstance(pin, str):
        mm_ = re.match(r"([\d.]+)\s*(mm|cm|pt|em|char)", pin)
        if mm_:
            L.append("\\setlength{\\parindent}{%s%s}" % (float(mm_.group(1)) if mm_.group(2) != "char" else float(mm_.group(1)), "em" if mm_.group(2) == "char" else mm_.group(2)))
    if spec.get("paragraph_space_pt") is not None:
        L.append("\\setlength{\\parskip}{%spt}" % spec["paragraph_space_pt"])
    capfont = "small"
    cs = spec.get("caption_size")
    if isinstance(cs, str) and cs in ("small", "footnotesize", "normalsize", "scriptsize"):
        capfont = cs
    L.append("\\usepackage[font=%s,labelsep=space]{caption}" % capfont)
    tpos = "top" if spec.get("table_caption", "above") == "above" else "bottom"
    fpos = "bottom" if spec.get("figure_caption", "below") == "below" else "top"
    L.append("\\captionsetup[table]{position=%s%s}" % (tpos, ",name=%s" % spec["table_label"] if spec.get("table_label") else ""))
    L.append("\\captionsetup[figure]{position=%s%s}" % (fpos, ",name=%s" % spec["figure_label"] if spec.get("figure_label") else ""))
    if chapter:
        L.append("\\usepackage{titlesec}")
        L.append("\\titleformat{\\chapter}[block]{\\normalfont\\fontsize{16}{20}\\bfseries\\centering}{%s}{1em}{}" % (
            "第\\thechapter 章" if st.get("zh_chapter") else "Chapter \\thechapter"))
        L.append("\\titlespacing*{\\chapter}{0pt}{0pt}{18pt}")
        L.append("\\titleformat{\\section}{\\normalfont\\fontsize{14}{17}\\bfseries}{\\thesection}{1em}{}")
        L.append("\\titleformat{\\subsection}{\\normalfont\\fontsize{12}{15}\\bfseries}{\\thesubsection}{1em}{}")
        L.append("\\setcounter{secnumdepth}{3}")
        hy = st.get("label_sep") or "."
        for ctr in ("figure", "table", "equation"):
            L.append("\\renewcommand{\\the%s}{\\thechapter%s\\arabic{%s}}" % (ctr, hy, ctr))
    if spec.get("footnote_size_pt"):
        f = spec["footnote_size_pt"]
        L.append("\\renewcommand{\\footnotesize}{\\fontsize{%s}{%s}\\selectfont}" % (f, round(f * 1.2, 1)))
    if spec.get("header") or spec.get("footer"):
        L += ["\\usepackage{fancyhdr}", "\\pagestyle{fancy}", "\\fancyhf{}"]
        if spec.get("header"):
            htxt = str(spec.get("header"))
            lit = re.search(r"[“\"「『]([^”\"」』]{2,60})[”\"」』]", htxt)
            if lit and re.search(r"(?i)期刊|刊名|journal|学校|大学|university|学位论文|thesis|conference|会议", htxt):
                # the rule quotes the running-head text literally: use it verbatim
                L.append("\\fancyhead[C]{\\small %s}" % lit.group(1).replace("\\", "").replace("&", "\\&"))
                changes.append({"action": "running head set to the literal text named by the rule: %s" % lit.group(1), "rule": "header"})
            else:
                L.append("\\fancyhead[C]{\\small %s}" % ("\\leftmark" if chapter else (dec.get("front") or {}).get("short_title") or "\\shorttitle"))
        else:
            L.append("\\renewcommand{\\headrulewidth}{0pt}")
        L.append("\\fancyfoot[C]{\\small\\thepage}")
        if chapter:
            L.append("\\renewcommand{\\chaptermark}[1]{\\markboth{Chapter \\thechapter\\quad #1}{}}")
            L.append("\\fancypagestyle{plain}{\\fancyhf{}\\fancyhead[C]{\\small\\leftmark}\\fancyfoot[C]{\\small\\thepage}}")
    if spec.get("title_size_pt") and not chapter:
        tsz = spec["title_size_pt"]
        L += ["\\usepackage{titling}", "\\pretitle{\\begin{center}\\fontsize{%s}{%s}\\selectfont\\bfseries}" % (tsz, round(tsz * 1.2, 1)),
              "\\posttitle{\\par\\end{center}}"]
    if dec.get("preamble_extra"):
        L.append("% preamble_extra from decisions.json")
        L.append(dec["preamble_extra"])
    L.append("\\usepackage[hidelinks]{hyperref}")
    return font_fix("\n".join(L) + "\n", st, changes, human)


def transform_body(body, spec, dec, changes, src_name, numbered):
    unn = [u.lower() for u in (dec.get("unnumbered_headings") or [])]
    shift = int(dec.get("heading_shift") or 0)
    levels = ["chapter", "section", "subsection", "subsubsection", "paragraph"]

    def head(m):
        lvl, star, title = m.group(1), m.group(2), m.group(3)
        new_lvl = lvl
        if shift and lvl in levels:
            i = levels.index(lvl)
            new_lvl = levels[min(i + shift, len(levels) - 1)] if lvl != "chapter" else lvl
        t = re.sub(r"\\[a-zA-Z]+\{([^}]*)\}", r"\1", title).strip().lower()
        want_star = any(t.startswith(u) for u in unn) or not numbered
        new_star = "*" if want_star else ""
        if not want_star:
            mnum = re.match(r"^\s*(?:Chapter\s+)?(\d+(?:\.\d+)*|[IVX]+)\.?\s+(?=\S)", title)
            if mnum:
                changes.append({"action": "typed heading number '%s' removed from '%s' (numbering now automatic)" % (mnum.group(1), clip(title, 50)),
                                "rule": "heading_numbering"})
                title = title[mnum.end():]
        if spec.get("heading_case") == "sentence" and re.search(r"[A-Z]{3}", title) and title == title.upper() and not re.search(r"\\", title):
            words = title.split()
            # all-capital heading -> sentence case; words that occur in upper case in the body are kept (acronyms)
            fixed = [w if (len(w) <= 5 and re.search(r"\b%s\b" % re.escape(w.strip(":,.")), body_upper)) else w.lower() for w in words]
            fixed[0] = fixed[0][:1].upper() + fixed[0][1:]
            ntitle = " ".join(fixed)
            changes.append({"action": "heading case '%s' -> '%s' (rule: sentence case)" % (clip(title, 50), clip(ntitle, 50)),
                            "rule": "heading_case"})
            title = ntitle
        new = "\\%s%s{%s}" % (new_lvl, new_star, title)
        if new != m.group(0):
            changes.append({"action": "heading \\%s%s{%s} -> \\%s%s" % (lvl, star, clip(title, 50), new_lvl, new_star),
                            "rule": "heading_numbering/secnumdepth" if star != new_star else "heading_shift"})
        return new
    body_upper = re.sub(r"\\(?:chapter|section|subsection|subsubsection|paragraph)\*?\{[^\n]*", " ", body)
    body = re.sub(r"\\(chapter|section|subsection|subsubsection|paragraph)(\*?)\{((?:[^{}]|\{[^{}]*\})*)\}", head, body)
    tpos = spec.get("table_caption")
    fpos = spec.get("figure_caption")
    three = "three" in str(spec.get("table_rules") or "").lower() or "booktabs" in str(spec.get("table_rules") or "").lower()

    def flt(m):
        env, opt, content = m.group(1), m.group(2) or "", m.group(3)
        label = re.search(r"\\label\{([^}]*)\}", content)
        lab = label.group(1) if label else env
        new = content
        if env.startswith("table"):
            if three:
                new, ch = fk_tex.to_booktabs(new)
                for c in ch:
                    changes.append({"action": "%s: %s" % (lab, c), "rule": "table_rules"})
            if tpos in ("above", "below"):
                new, ch = fk_tex.move_caption(new, tpos)
                for c in ch:
                    changes.append({"action": "%s: %s" % (lab, c), "rule": "table_caption"})
        elif env.startswith("figure") and fpos in ("above", "below"):
            new, ch = fk_tex.move_caption(new, fpos)
            for c in ch:
                changes.append({"action": "%s: %s" % (lab, c), "rule": "figure_caption"})
        if env == "table" and spec.get("columns") == 2:
            tspec = re.search(r"\\begin\{tabular\}\{([^}]*)\}", new)
            ncol = len(re.findall(r"[lcrpXmb]", tspec.group(1))) if tspec else 0
            tb_ = re.search(r"\\begin\{tabular\}.*?\\end\{tabular\}", new, re.S)
            est = 0
            if tb_:
                rows_ = [r_ for r_ in re.split(r"\\\\", tb_.group(0)) if "&" in r_]
                widths_ = {}
                for r_ in rows_:
                    for ci, cell in enumerate(r_.split("&")):
                        widths_[ci] = max(widths_.get(ci, 0), len(fk_tex.plain(cell)))
                est = sum(widths_.values()) * 4.6 + 12 * max(1, len(widths_))  # pt, ~small text in a 10 pt body
            colw = (float(spec.get("body_size_pt") or 10) / 10) * 240
            if ncol >= 6 or est > colw:
                env = "table*"
                changes.append({"action": "%s: estimated width %.0f pt exceeds one column (~%.0f pt): set as a double-column float (table*)" % (lab, est, colw), "rule": "columns"})
        nopt = opt
        if opt.strip() in ("[h]", "[H]", "[h!]", "[!h]", "[ht]"):
            nopt = "[htbp]"
            changes.append({"action": "%s: float placement %s -> [htbp] (stays near its first mention when it fits)" % (lab, opt), "rule": "layout"})
        return "\\begin{%s}%s%s\\end{%s}" % (env, nopt, new, env)
    body = re.sub(r"\\begin\{(table\*?|figure\*?)\}(\[[^\]]*\])?(.*?)\\end\{\1\}", flt, body, flags=re.S)
    return body


def reformat_bib(body, spec, dec, cite_order, changes, human):
    m = re.search(r"\\begin\{thebibliography\}\{[^}]*\}(.*?)\\end\{thebibliography\}", body, re.S)
    if not m:
        return body
    items = []
    for im in re.finditer(r"(\\bibitem(?:\[[^\]]*\])?\{([^}]*)\})(.*?)(?=\\bibitem|$)", m.group(1), re.S):
        items.append({"cmd": im.group(1), "key": im.group(2).strip(), "text": im.group(3).strip()})
    if not items:
        return body
    pattern = dec.get("ref_pattern")
    limit = dec.get("spec", {}).get("ref_author_limit") or spec.get("ref_author_limit")
    keep = dec.get("ref_keep_first") or limit
    out_items = []
    nparsed = 0
    for it in items:
        txt = re.sub(r"\s*%[^\n]*", "", it["text"]).strip()
        new = txt
        if pattern or limit:
            plain_txt = re.sub(r"\\textit\{([^}]*)\}|\\emph\{([^}]*)\}", lambda mm: mm.group(1) or mm.group(2), txt)
            f = fk_tex.parse_reference(plain_txt)
            if f and f.get("type") == "article" and pattern:
                new, trunc = fk_tex.format_reference(f, pattern, limit, keep)
                nparsed += 1
            elif f and limit and len(f["authors"]) > limit:
                head = ", ".join(f["authors"][:keep]) + ", et al"
                new = txt.replace(f["authors_raw"], head, 1)
                nparsed += 1
            elif not f:
                human.append("reference %s not parsed; kept verbatim - check its style by hand" % it["key"])
        if new != txt:
            changes.append({"action": "reference %s restyled" % it["key"], "before": clip(txt, 200), "after": clip(new, 200),
                            "rule": "ref_pattern/ref_author_limit"})
        out_items.append((it["cmd"], new, it["key"]))
    if dec.get("ref_reorder_by_citation"):
        order = []
        for k in cite_order:
            if k not in order:
                order.append(k)
        pos = {k: i for i, k in enumerate(order)}
        before = [x[2] for x in out_items]
        out_items.sort(key=lambda x: pos.get(x[2], 10 ** 6))
        after = [x[2] for x in out_items]
        if before != after:
            changes.append({"action": "bibliography reordered by first citation", "before": ", ".join(before), "after": ", ".join(after),
                            "rule": "ref_style"})
        uncited = [x[2] for x in out_items if x[2] not in pos]
        if uncited:
            human.append("references never cited in the text (kept at the end): " + ", ".join(uncited))
    newbib = "\n".join("%s %s" % (c, t) for c, t, k in out_items)
    return body[:m.start(1)] + "\n" + newbib + "\n" + body[m.end(1):]


def cjk_font():
    if not which("fc-list"):
        return None
    rc, out, _ = run(["fc-list", ":lang=zh", "family"], timeout=15)
    fams = [l.split(",")[0].strip() for l in out.split("\n") if l.strip()]
    for pref in ("Noto Serif CJK SC", "Source Han Serif SC", "SimSun", "Songti SC", "AR PL UMing CN", "Noto Sans CJK SC",
                 "WenQuanYi Micro Hei", "Source Han Sans SC"):
        if pref in fams:
            return pref
    return fams[0] if fams else None


def cjk_fix(tex, changes, human):
    """Chinese text needs xeCJK (or ctex) with an installed CJK font, else the characters vanish."""
    pre, body, _ = fk_tex.split_doc(tex)
    if not re.search(r"[\u4e00-\u9fff]", re.sub(r"(?m)%.*$", "", tex)) or re.search(r"\\usepackage(\[[^\]]*\])?\{(xeCJK|ctex)\}|\\documentclass(\[[^\]]*\])?\{ctex", pre):
        return tex
    f = cjk_font()
    if not f:
        human.append("Chinese text present but no CJK font is installed; characters may be missing from the PDF")
        return tex
    add = "\\usepackage{xeCJK}\n\\setCJKmainfont{%s}\n" % f
    if "\\usepackage{fontspec}" not in pre and "fontspec" not in pre:
        add = "\\usepackage{fontspec}\n" + add
    hm = re.search(r"\\usepackage(\[[^\]]*\])?\{hyperref\}", tex)
    i = hm.start() if hm else tex.find("\\begin{document}")
    changes.append({"action": "Chinese text found: xeCJK with CJK font '%s' added (Latin font unchanged)" % f, "rule": "body_font"})
    return tex[:i] + add + tex[i:]


def bib_style_fix(tex, spec, changes, human):
    """BibTeX-based manuscripts: apply the required .bst and citation mode."""
    if not re.search(r"\\bibliography\{", tex):
        return tex
    rs = str(spec.get("ref_style") or "").lower()
    bst = spec.get("bib_style")
    natbib = re.search(r"\\usepackage(\[[^\]]*\])?\{natbib\}", tex)
    numeric = "numeric" in rs or (bst or "") in ("unsrt", "plain", "abbrv", "ieeetr", "unsrtnat", "plainnat", "abbrvnat") and "author-year" not in rs
    if natbib and "numeric" in rs:
        new = "\\usepackage[numbers,square]{natbib}"
        if natbib.group(0) != new:
            tex = tex[:natbib.start()] + new + tex[natbib.end():]
            changes.append({"action": "natbib switched to numeric square-bracket citations", "before": natbib.group(0), "after": new, "rule": "ref_style"})
    if bst:
        eff = bst
        if natbib and bst in ("unsrt", "plain", "abbrv"):
            eff = bst + "nat"
            human.append("required BibTeX style '%s' applied as '%s' (natbib-compatible equivalent, same ordering) because the manuscript uses \\citet/\\citep" % (bst, eff))
        rc, out, _ = run(["kpsewhich", eff + ".bst"], timeout=10)
        if rc != 0 or not out.strip():
            if not glob.glob(os.path.join(out_dir(), eff + ".bst")):
                human.append("BibTeX style %s.bst not installed and not supplied; kept the manuscript's style" % eff)
                return tex
        m = re.search(r"\\bibliographystyle\{([^}]*)\}", tex)
        if m and m.group(1) != eff:
            tex = tex[:m.start()] + "\\bibliographystyle{%s}" % eff + tex[m.end():]
            changes.append({"action": "bibliography style %s -> %s" % (m.group(1), eff), "rule": "bib_style/ref_style"})
        elif not m:
            b = re.search(r"\\bibliography\{", tex)
            tex = tex[:b.start()] + "\\bibliographystyle{%s}\n" % eff + tex[b.start():]
            changes.append({"action": "bibliography style set to %s" % eff, "rule": "bib_style"})
    return tex


def assemble(st, dec):
    root, W, O = st["root"], work_dir(), out_dir()
    spec = dict(dec.get("spec") or {k: v["value"] for k, v in st["spec"].items()})
    changes, human = [], []
    if not st.get("manuscript"):
        raise SystemExit("no manuscript in the case files: nothing to adapt. Write notes.json (gaps) and run finalize.")
    if st["mode"] == "tex":
        src_path = os.path.join(root, st["manuscript"])
    else:
        src_path = st.get("source_tex") or os.path.join(W, "source.tex")
        if not os.path.exists(src_path):
            raise SystemExit("run fmtkit scaffold first (no /app/work/source.tex)")
    src = read_text(src_path)
    src_nc = src
    s_pre, s_body, _ = fk_tex.split_doc(src_nc)
    inv = fk_tex.inventory(src, os.path.basename(src_path))
    tmpl_tex = [os.path.join(root, r) for r in st["templates"] if r.lower().endswith(".tex")]
    # manuscript packages and macros to carry
    needed = []
    for p in inv["packages"]:
        if p["name"] in SAFE_PKGS and p["name"] not in needed:
            needed.append(p["name"])
    macros = re.findall(r"(\\(?:newcommand|renewcommand|DeclareMathOperator|providecommand)\*?\{?\\[A-Za-z]+\}?(?:\[[^\]]*\])*\{.*\})", fk_tex.strip_comments(s_pre))
    front = dict(dec.get("front") or {})
    au = fk_tex.cmd_args(fk_tex.strip_comments(src), "author")
    auth_raw = au[0][3] if au else ""
    thanks = re.findall(r"\\thanks\{([^}]*)\}", auth_raw)
    authors = re.sub(r"\\thanks\{[^}]*\}", "", auth_raw).replace("\\and", ",")
    aff_lines = []
    if "\\\\" in authors:
        # an author block written as "names \\ affiliation \\ ... \\ corresponding": keep names, move the rest
        parts = [x.strip() for x in re.split(r"\\\\(?:\[[^\]]*\])?", authors) if x.strip()]
        if len(parts) > 1:
            authors, aff_lines = parts[0], parts[1:]
    authors = re.sub(r"\s*,\s*", ", ", re.sub(r"\s+", " ", authors)).strip(" ,")
    front.setdefault("title", None)
    front["title"] = front.get("title") or inv.get("title")
    front["authors"] = front.get("authors") or authors or None
    if not front.get("affiliations"):
        aff = [t for t in thanks + aff_lines if not re.search(r"(?i)corresponding|e-?mail|@", t)]
        corr = [t for t in thanks + aff_lines if t not in aff]
        if aff_lines:
            changes.append({"action": "author block split: %d affiliation/contact line(s) moved from the author line to the affiliation slot" % len(aff_lines)})
        if aff:
            front["affiliations"] = (" \\\\ " if aff_lines else "; ").join(aff + corr)
        else:
            front["affiliations"] = "[TO BE SUPPLIED: author affiliations - not in the manuscript]" + ("; " + "; ".join(corr) if corr else "")
    affv = front.get("affiliations") or ""
    if affv and "TO BE SUPPLIED" not in affv and not re.search(r"(?i)univ|institut|department|dept\.|college|school|laborator|centre|center|faculty|hospital|academy|company|inc\.|ltd|大学|学院|研究所|研究院|中心|公司|实验室", affv):
        front["affiliations"] = "[TO BE SUPPLIED: author affiliations - not in the manuscript]; " + affv
    front["abstract"] = front.get("abstract") or inv.get("abstract")
    front["keywords"] = front.get("keywords") or inv.get("keywords")
    if not front.get("short_title") and front.get("title"):
        t = re.sub(r"\s+", " ", front["title"])
        if len(t) > 60:
            cut = t[:60].rsplit(" ", 1)[0].rstrip(":,;-")
            front["short_title"] = cut
        else:
            front["short_title"] = t
    # body of manuscript without its front matter
    b = s_body
    b = re.sub(r"\\maketitle", "", b)
    b = re.sub(r"\\begin\{abstract\}.*?\\end\{abstract\}", "", b, flags=re.S)
    b = re.sub(r"\\(?:textbf|emph|textit)\{Keywords?:?\}:?[^\n]*\n|^\s*\\keywords\{[^}]*\}\s*$|^\s*Keywords?:[^\n]*$", "", b, flags=re.M)
    # template preamble / front block
    if tmpl_tex:
        t = read_text(tmpl_tex[0])
        t_pre, t_body, _ = fk_tex.split_doc(t)
        pre = t_pre
        pre = patch_preamble(pre, spec, st, changes, None)
        pre = font_fix(pre, st, changes, human)
        # short-title macro
        mm = re.search(r"(\\newcommand\{\\[A-Za-z]*short[A-Za-z]*\}\{)([^}]*)(\})", pre, re.I)
        if mm and front.get("short_title"):
            pre = pre[:mm.start(2)] + front["short_title"] + pre[mm.end(2):]
            changes.append({"action": "running-head short title set", "after": front["short_title"], "rule": "header"})
        # add needed packages and macros before \begin{document}, before hyperref if present
        tp = [p.strip() for st_, en_, o, arg, s_ in fk_tex.cmd_args(fk_tex.strip_comments(pre), "usepackage") for p in arg.split(",")]
        add = [p for p in needed if p not in tp]
        add_lines = "".join("\\usepackage{%s}%% carried over from the manuscript (used in the body)\n" % p for p in add)
        defined = set(re.findall(r"\\(?:newcommand|renewcommand|providecommand)\*?\{?(\\[A-Za-z]+)", pre))
        mac_lines = "".join(m_ + "\n" for m_ in macros if re.search(r"\{?(\\[A-Za-z]+)", m_.split("command", 1)[-1]).group(1) not in defined)
        if add:
            changes.append({"action": "packages carried over from the manuscript: " + ", ".join(add)})
        if mac_lines:
            changes.append({"action": "manuscript macros carried over: %d" % mac_lines.count("\n")})
        hm = re.search(r"\\usepackage(\[[^\]]*\])?\{hyperref\}", pre)
        ins = add_lines + mac_lines
        if dec.get("preamble_extra"):
            ins += "% preamble_extra from decisions.json\n" + dec["preamble_extra"] + "\n"
        pre = pre[:hm.start()] + ins + pre[hm.start():] if hm else pre + ins
        # front block = template body up to the first sectioning command
        fm = re.search(r"\\(section|chapter)\*?\{", t_body)
        fb = t_body[: fm.start()] if fm else ""
        fb = fill_front(fb, front, changes)
        if "\\maketitle" in fb:
            pre += "\\title{%s}\n\\author{%s}\n\\date{}\n" % (front.get("title") or "", front.get("authors") or "")
        tail_bib = ""
        tbm = re.search(r"\\bibliographystyle\{[^}]*\}", t_body)
        if tbm and inv.get("bibfiles"):
            tail_bib = tbm.group(0)
        if "\\begin{abstract}" not in fb and front.get("abstract"):
            fb += "\n\\begin{abstract}\n%s\n\\end{abstract}\n" % front["abstract"]
            changes.append({"action": "abstract inserted (template front block has no abstract slot)"})
        kwv = front.get("keywords")
        if kwv and kwv.strip()[:20] not in fb:
            m_ab = fb.rfind("\\end{abstract}")
            kl = "\\par\\noindent\\textbf{Keywords:} %s\\par\n" % kwv
            fb = (fb[:m_ab + len("\\end{abstract}")] + "\n" + kl + fb[m_ab + len("\\end{abstract}"):]) if m_ab >= 0 else fb + "\n" + kl
            changes.append({"action": "keywords line placed after the abstract (template front block has no keyword slot)", "after": clip(kwv, 120)})
        if st.get("chapter"):
            pass
        numbered = True
        sd = spec.get("secnumdepth")
        if isinstance(sd, int) and sd <= 0:
            numbered = False
        doc_body = fb + "\n" + b
        changes.insert(0, {"action": "template preamble and front block taken from %s" % st["templates"][0]})
    else:
        pre = gen_preamble(spec, st, dec, needed, changes, human)
        if macros:
            pre += "\n".join(macros) + "\n"
        fb = ""
        if st.get("chapter"):
            title = front.get("title") or "Chapter"
            fb = "\\chapter{%s}\\label{chap:main}\n" % title
            if front.get("short_title") and front["short_title"] != title:
                fb += "\\chaptermark{%s}\n" % front["short_title"]
                changes.append({"action": "running header uses the short chapter title", "after": front["short_title"], "rule": "header"})
            if front.get("authors"):
                fb += "%% Original authors: %s\n" % front["authors"]
            if spec.get("toc"):
                fb = "\\pagenumbering{roman}\n\\tableofcontents\n\\clearpage\n\\pagenumbering{arabic}\n" + fb
                changes.append({"action": "table of contents inserted before the chapter", "rule": "toc"})
            if front.get("abstract"):
                fb += "\\section*{Abstract}\n%s\n" % front["abstract"]
                changes.append({"action": "paper abstract kept as an unnumbered section 'Abstract' of the chapter", "human_check": True})
                human.append("The paper abstract is kept as an unnumbered 'Abstract' section at the chapter start; the thesis may want it moved to the thesis abstract")
            changes.append({"action": "paper title used as the chapter title", "after": title})
        else:
            fb = "\\title{%s}\n\\author{%s}\n\\date{}\n\\maketitle\n" % (front.get("title") or "", front.get("authors") or "")
            if spec.get("toc"):
                fb += "\\tableofcontents\n"
            if front.get("abstract"):
                fb += "\\begin{abstract}\n%s\n\\end{abstract}\n" % front["abstract"]
            if front.get("keywords"):
                fb += "\\noindent\\textbf{Keywords:} %s\n" % front["keywords"]
        if not st.get("chapter") and not front.get("short_title"):
            pass
        if not st.get("chapter"):
            pre = pre.replace("\\shorttitle", (front.get("short_title") or ""))
        numbered = True
        doc_body = fb + "\n" + b
        changes.insert(0, {"action": "no LaTeX template supplied: preamble generated from the decided spec (%s)" %
                           ", ".join(st["requirements"]) })
    if st["mode"] != "tex" and st.get("chapter"):
        dec = dict(dec)
        dec["heading_shift"] = 0  # scaffold already placed levels
    if not spec.get("heading_case"):
        rtxt = ""
        for r in (st.get("requirements") or []) + (st.get("templates") or []):
            try:
                rtxt += read_text(os.path.join(root, r))[:200000] + "\n"
            except Exception:  # noqa: BLE001
                pass
        if re.search(r"(?i)sentence[- ]case|not (?:in )?(?:all )?capitals|no all[- ]caps|句首字母大写", rtxt):
            spec["heading_case"] = "sentence"
    doc_body = transform_body(doc_body, spec, dec, changes, os.path.basename(src_path), numbered)
    doc_body = reformat_bib(doc_body, spec, dec, inv["cites"], changes, human)
    tex = pre + "\\begin{document}\n" + doc_body.strip("\n") + "\n\\end{document}\n"
    if "TO BE SUPPLIED: author affiliations" in tex:
        human.append("The manuscript gives no author affiliations; a visible [TO BE SUPPLIED] placeholder is in the affiliation slot")
    if front.get("short_title") and front["short_title"] in tex.split("\\begin{document}")[0] + "".join(re.findall(r"\\chaptermark\{[^}]*\}", tex)):
        human.append("running-head short title '%s' was derived from the title; confirm it with the authors" % clip(front["short_title"], 70))
    tex = bib_style_fix(tex, spec, changes, human)
    tex = cjk_fix(tex, changes, human)
    # images next to the output source
    for g in inv["graphics"]:
        cand = [os.path.join(os.path.dirname(src_path), g), os.path.join(root, g)]
        cand += glob.glob(os.path.join(root, "**", os.path.basename(g)), recursive=True)
        cand += glob.glob(os.path.join(root, "**", os.path.basename(g) + ".*"), recursive=True)
        cand += glob.glob(os.path.join(W, "media", "**", os.path.basename(g)), recursive=True)
        hit = next((c for c in cand if os.path.isfile(c)), None)
        if hit:
            shutil.copy2(hit, os.path.join(O, os.path.basename(hit)))
            if g != os.path.basename(hit) and not os.path.basename(hit).startswith(os.path.basename(g)):
                tex = tex.replace("{%s}" % g, "{%s}" % os.path.basename(hit))
            elif g != os.path.basename(g):
                tex = tex.replace("{%s}" % g, "{%s}" % os.path.basename(g))
        else:
            human.append("image '%s' referenced by the manuscript was not found in the case files" % g)
    for bf in inv.get("bibfiles") or []:
        for c in glob.glob(os.path.join(root, "**", os.path.basename(bf) + "*.bib"), recursive=True) + \
                glob.glob(os.path.join(root, "**", os.path.basename(bf)), recursive=True):
            if os.path.isfile(c):
                shutil.copy2(c, os.path.join(O, os.path.basename(c)))
    for r, v in st["roles"].items():
        if v == "template" and r.lower().endswith((".cls", ".sty", ".bst", ".clo")):
            shutil.copy2(os.path.join(root, r), os.path.join(O, os.path.basename(r)))
    return tex, changes, human, src, src_path


# ------------------------------------------------------------------ compile

def engine_for(tex):
    if re.search(r"\\usepackage(\[[^\]]*\])?\{(fontspec|xeCJK|ctex|unicode-math)\}|\\documentclass(\[[^\]]*\])?\{ctex", tex):
        return "xelatex"
    if re.search(r"[\u4e00-\u9fff]", tex):
        return "xelatex"
    return "pdflatex"


def parse_log(log):
    errs = []
    for m in re.finditer(r"^! (.*?)$(?:.*?^l\.(\d+) (.*?)$)?", log, re.M | re.S):
        errs.append({"msg": m.group(1).strip()[:160], "line": int(m.group(2)) if m.group(2) else None,
                     "src": (m.group(3) or "").strip()[:120]})
        if len(errs) >= 8:
            break
    missing = sorted(set(re.findall(r"File `([^']+)' not found", log)))
    fonts = sorted(set(re.findall(r'The font "([^"]+)" cannot be\s+found', log)))
    undef_ref = sorted(set(re.findall(r"Reference `([^']+)' on page \d+ undefined", log)))
    undef_cite = sorted(set(re.findall(r"Citation `([^']+)' on page \d+ undefined", log)))
    overfull = [float(x) for x in re.findall(r"Overfull \\hbox \(([\d.]+)pt too wide\)", log)]
    return {"errors": errs, "missing_files": missing, "missing_fonts": fonts, "undefined_refs": undef_ref,
            "undefined_cites": undef_cite, "overfull_count": len(overfull),
            "overfull_max_pt": max(overfull) if overfull else 0, "rerun": "Rerun to get" in log or "Label(s) may have changed" in log,
            "float_too_large": len(re.findall(r"Float too large", log))}


SIUNITX_FALLBACK = r"""% fmtkit fallback for siunitx (not installed here): values and units unchanged, simplified typography
\providecommand{\si}[2][]{\ensuremath{\mathrm{#2}}}
\providecommand{\SI}[3][]{#2\,\ensuremath{\mathrm{#3}}}
\providecommand{\num}[2][]{#2}
\providecommand{\unit}[2][]{\ensuremath{\mathrm{#2}}}
\providecommand{\qty}[3][]{#2\,\ensuremath{\mathrm{#3}}}
\providecommand{\micro}{\mu}\providecommand{\milli}{m}\providecommand{\kilo}{k}\providecommand{\mega}{M}
\providecommand{\nano}{n}\providecommand{\centi}{c}\providecommand{\giga}{G}
\providecommand{\gram}{g}\providecommand{\liter}{L}\providecommand{\litre}{L}\providecommand{\metre}{m}
\providecommand{\meter}{m}\providecommand{\second}{s}\providecommand{\kelvin}{K}\providecommand{\watt}{W}
\providecommand{\mole}{mol}\providecommand{\pascal}{Pa}\providecommand{\joule}{J}\providecommand{\newton}{N}
\providecommand{\hour}{h}\providecommand{\minute}{min}\providecommand{\hertz}{Hz}\providecommand{\volt}{V}
\providecommand{\ampere}{A}\providecommand{\percent}{\%}\providecommand{\celsius}{{}^{\circ}\mathrm{C}}
\providecommand{\degree}{{}^{\circ}}\providecommand{\per}{/}\providecommand{\squared}{^{2}}\providecommand{\cubed}{^{3}}
"""


def compile_tex(name, budget=48):
    O = out_dir()
    W = work_dir()
    bdir = os.path.join(W, "build")
    os.makedirs(bdir, exist_ok=True)
    for f in os.listdir(O):
        fp = os.path.join(O, f)
        if os.path.isfile(fp) and not f.endswith((".pdf", ".json", ".md", ".png")) or f.endswith(tuple(IMG_EXT)) and os.path.isfile(fp):
            shutil.copy2(fp, os.path.join(bdir, f))
    tex = read_text(os.path.join(bdir, name + ".tex"))
    for stale in (os.path.join(bdir, name + ".pdf"), os.path.join(O, name + ".pdf")):
        if os.path.exists(stale):
            os.remove(stale)  # never measure or deliver a PDF from an earlier build
    eng = engine_for(tex)
    if not which(eng):
        alt = "xelatex" if which("xelatex") else ("pdflatex" if which("pdflatex") else None)
        if not alt:
            return {"ok": False, "engine": None, "error": "no LaTeX engine installed"}
        eng = alt
    t0 = time.time()
    passes, logs = 0, ""
    need_bib = bool(re.search(r"\\bibliography\{", tex))
    info = {}
    env = {}
    repairs = []
    st_prev = load_state()
    if st_prev.get("tfm_shim"):
        env["TFMFONTS"] = st_prev["tfm_shim"] + "//:"
    i = 0
    while i < 4:
        left = budget - (time.time() - t0)
        if left < 6:
            break
        rc, out, sec = run([eng, "-interaction=nonstopmode", "-halt-on-error", name + ".tex"],
                           cwd=bdir, timeout=min(30, left), env=env)
        passes += 1
        log = read_text(os.path.join(bdir, name + ".log")) if os.path.exists(os.path.join(bdir, name + ".log")) else out
        info = parse_log(log)
        errtxt = " ".join(e["msg"] + " " + e["src"] for e in info["errors"])
        if info["errors"] and re.search(r"pzdr|XeTeXLink@font", errtxt) and "TFMFONTS" not in env:
            # hyperref under XeTeX loads the 1sp link font pzdr; some TeX installs lack its metric file
            shim = os.path.join(W, "texmf-shim")
            os.makedirs(shim, exist_ok=True)
            rc2, cm, _ = run(["kpsewhich", "cmr10.tfm"], timeout=10)
            if rc2 == 0 and cm.strip():
                shutil.copy2(cm.strip(), os.path.join(shim, "pzdr.tfm"))
                env["TFMFONTS"] = shim + "//:"
                st_prev["tfm_shim"] = shim
                save_state(st_prev)
                repairs.append("TeX install lacks pzdr.tfm (hyperref XeTeX link font, 1sp, never visible): metric-only shim "
                               "pzdr.tfm = cmr10.tfm via TFMFONTS; no glyph from it appears in the PDF")
                continue
        missing = [m for m in info["missing_files"] if m.endswith(".sty")]
        if info["errors"] and "siunitx.sty" in missing:
            src_tex = read_text(os.path.join(bdir, name + ".tex"))
            src_tex = re.sub(r"(?m)^(\\usepackage(\[[^\]]*\])?\{siunitx\})", lambda m_: "% [fmtkit: siunitx not installed] " + m_.group(1) + "\n" + SIUNITX_FALLBACK, src_tex, count=1)
            write_text(os.path.join(bdir, name + ".tex"), src_tex)
            write_text(os.path.join(O, name + ".tex"), src_tex)
            repairs.append("siunitx.sty not installed: minimal unit macros (\\si, \\SI, \\num and common units) render the same values and units as text; check unit typography")
            i += 1
            continue
        optional = {"hyperref.sty", "titling.sty", "lineno.sty", "microtype.sty", "bookmark.sty", "cleveref.sty", "xcolor.sty"}
        if info["errors"] and missing and all(m in optional for m in missing):
            src_tex = read_text(os.path.join(bdir, name + ".tex"))
            for m in missing:
                pk = m[:-4]
                src_tex = re.sub(r"(?m)^(\\usepackage(\[[^\]]*\])?\{%s\})" % re.escape(pk), r"% [fmtkit: package not installed] \1", src_tex)
                if pk == "titling":
                    src_tex = re.sub(r"(?m)^(\\(pretitle|posttitle)\{.*)$", r"% \1", src_tex)
                repairs.append("optional package %s not installed: disabled" % pk)
            write_text(os.path.join(bdir, name + ".tex"), src_tex)
            write_text(os.path.join(O, name + ".tex"), src_tex)
            i += 1
            continue
        i += 1
        if rc != 0 and not os.path.exists(os.path.join(bdir, name + ".pdf")):
            break
        if info["errors"]:
            break
        if need_bib and not os.path.exists(os.path.join(bdir, name + ".bbl")) and which("bibtex"):
            run(["bibtex", name], cwd=bdir, timeout=15)
            continue
        if not info["rerun"] and i >= 2:
            break
    pdf = os.path.join(bdir, name + ".pdf")
    ok = os.path.exists(pdf) and not info.get("errors")
    if os.path.exists(pdf):
        shutil.copy2(pdf, os.path.join(O, name + ".pdf"))
    if os.path.exists(os.path.join(bdir, name + ".log")):
        shutil.copy2(os.path.join(bdir, name + ".log"), os.path.join(W, name + ".log"))
    if env.get("TFMFONTS"):
        sh = os.path.join(O, "texmf-shim")
        os.makedirs(sh, exist_ok=True)
        if os.path.exists(os.path.join(W, "texmf-shim", "pzdr.tfm")):
            shutil.copy2(os.path.join(W, "texmf-shim", "pzdr.tfm"), os.path.join(sh, "pzdr.tfm"))
    return {"ok": ok, "engine": eng, "passes": passes, "seconds": round(time.time() - t0, 1), "log": info, "repairs": repairs,
            "env": {k: v.replace(W, "/app/work") for k, v in env.items()},
            "pdf": os.path.join(O, name + ".pdf") if os.path.exists(pdf) else None}


# ------------------------------------------------------------------ verify

def mm_ok(meas, req, tol=2.5):
    try:
        return abs(float(meas) - float(req)) <= tol
    except Exception:
        return None


def verify(st, dec, tex_out, src, comp, out_name):
    import fk_pdf
    spec = dec.get("spec") or {k: v["value"] for k, v in st["spec"].items()}
    srcmap = {k: v["source"] for k, v in st["spec"].items()}
    for k, r in (dec.get("reasons") or {}).items():
        if k in spec and not str(r).startswith("AUTO"):
            srcmap[k] = srcmap.get(k, "") + " | decision: " + clip(str(r), 120)
    meas = fk_pdf.measure(comp["pdf"]) if comp.get("pdf") else {"error": "no PDF"}
    oinv = fk_tex.inventory(tex_out, out_name + ".tex")
    sinv = fk_tex.inventory(src, "source")
    items = []

    def add(key, required, measured, status, how):
        items.append({"item": key, "required": required, "source": srcmap.get(key, "-"), "measured": measured,
                      "status": status, "method": how})
    if "error" not in meas:
        if spec.get("paper"):
            want = {"A4": (210, 297), "LETTER": (215.9, 279.4), "A5": (148, 210), "B5": (176, 250)}.get(str(spec["paper"]).upper())
            pm = meas["page_mm"]
            add("paper", spec["paper"], "%s x %s mm" % tuple(pm), ("pass" if want and abs(pm[0] - want[0]) < 2 and abs(pm[1] - want[1]) < 2 else "FAIL") if want else "check", "PDF page box")
        if spec.get("columns"):
            add("columns", spec["columns"], meas.get("columns"), "pass" if meas.get("columns") == spec["columns"] else "FAIL", "x-clusters of body lines")
        tb = meas.get("text_block_mm") or {}
        for side in ("top", "left", "right"):
            k = "margin_%s_mm" % side
            if spec.get(k) is not None and side in tb:
                ok = mm_ok(tb[side], spec[k], 3.0)
                add(k, spec[k], tb[side], "pass" if ok else "check", "outermost body-text glyphs (glyph edge sits up to ~3 mm inside the margin)")
        if spec.get("margin_bottom_mm") is not None and "bottom" in tb:
            tol = round(0.35 * float(meas.get("body_size_pt") or 10) * 0.3528 + 0.6, 1)
            ok = tb["bottom"] >= float(spec["margin_bottom_mm"]) - tol
            add("margin_bottom_mm", spec["margin_bottom_mm"], tb["bottom"], "pass" if ok else "FAIL",
                "lowest text line (descenders may reach %s mm into the margin; last pages may end higher)" % tol)
        if spec.get("body_font"):
            fam = str(spec["body_font"]).replace(" ", "").lower()
            used = [f["name"] for f in meas.get("fonts", [])]
            hit = any(fam in u.replace(" ", "").replace("-", "").lower() for u in used) or fam in str(meas.get("body_font")).replace(" ", "").replace("-", "").lower()
            add("body_font", spec["body_font"], "%s (body); fonts: %s" % (meas.get("body_font"), ", ".join(sorted(set(re.sub(r"^[A-Z]{6}\+", "", u) for u in used)))[:200]),
                "pass" if hit else "FAIL", "PDF font table + dominant body span font")
        if spec.get("body_size_pt"):
            ok = abs(float(meas.get("body_size_pt") or 0) - float(spec["body_size_pt"])) <= 0.35
            add("body_size_pt", spec["body_size_pt"], meas.get("body_size_pt"), "pass" if ok else "FAIL", "dominant span size in PDF")
        if spec.get("line_spacing") is not None and meas.get("pitch_over_size"):
            ls = spec["line_spacing"]
            try:
                exp = float(ls) * 1.2
                ok = abs(meas["pitch_over_size"] - exp) <= 0.12 * exp
                add("line_spacing", ls, "baseline pitch %s pt = %s x size (LaTeX single = 1.2 x size; expected %.2f)" % (
                    meas.get("line_pitch_pt"), meas["pitch_over_size"], exp), "pass" if ok else "check", "baseline distances in PDF")
            except Exception:
                add("line_spacing", ls, "pitch %s pt" % meas.get("line_pitch_pt"), "check", "baseline distances in PDF")
        if spec.get("fonts_embedded") or True:
            add("fonts_embedded", True, "all embedded" if meas.get("all_fonts_embedded") else "NOT embedded: %s" % meas.get("not_embedded"),
                "pass" if meas.get("all_fonts_embedded") else "FAIL", "PDF font dictionary (FontFile)")
        add("unresolved_refs", 0, "%d '??', %d '[?]'" % (meas.get("unresolved_refs", 0), meas.get("unresolved_cites", 0)),
            "pass" if not meas.get("unresolved_refs") and not meas.get("unresolved_cites") else "FAIL", "PDF text")
        if spec.get("toc"):
            add("toc", True, meas.get("has_contents"), "pass" if meas.get("has_contents") else "FAIL", "'Contents' heading in PDF text")
        if spec.get("header") or spec.get("footer"):
            add("header_footer", "%s | %s" % (clip(str(spec.get("header") or "-"), 60), clip(str(spec.get("footer") or "-"), 60)),
                "header: %s | footer: %s" % (meas.get("header_text_p2"), meas.get("footer_text_p2")),
                "pass" if (meas.get("footer_text_p2") or meas.get("header_text_p2")) else "check", "text above/below the body block on page 2")
    else:
        add("pdf", "compiled PDF", meas.get("error"), "FAIL", "-")
    # ---- integrity of cross-references, citations and figures in the delivered output
    labels = set(oinv["labels"])
    dangling = sorted(set(r for r in oinv["refs"] if r not in labels))
    add("xref_integrity", "every \\ref/\\eqref target exists", "%d refs, %d labels, dangling: %s" % (len(oinv["refs"]), len(labels), dangling or "none"),
        "pass" if not dangling else "FAIL", "label/ref sets of the output source")
    bibkeys = set(b["key"] for b in oinv["bibitems"])
    if bibkeys or oinv["cites"]:
        if not bibkeys and oinv.get("bibfiles"):
            bibkeys = set()
            for bf in oinv["bibfiles"]:
                for c in glob.glob(os.path.join(out_dir(), os.path.basename(bf) + "*.bib")) + glob.glob(os.path.join(out_dir(), os.path.basename(bf))):
                    if os.path.isfile(c):
                        bibkeys |= set(re.findall(r"@\w+\s*\{\s*([^,\s]+)\s*,", read_text(c)))
        undefined = sorted(set(k for k in oinv["cites"] if k not in bibkeys))
        uncited = sorted(k for k in bibkeys if k not in set(oinv["cites"])) if oinv["bibitems"] else []
        add("citation_integrity", "every cited key has an entry; entries cited", "%d citation calls, %d entries; undefined %s; never cited %s" % (
            len(oinv["cites"]), len(bibkeys), undefined or "none", uncited or "none"), "pass" if not undefined else "FAIL", "\\cite keys vs bibliography keys")
    if "error" not in meas and meas.get("images_in_pdf") is not None:
        ng = len(oinv["graphics"])
        add("figures_rendered", "%d included graphics" % ng, "%s image objects in the PDF" % meas.get("images_in_pdf"),
            "pass" if meas["images_in_pdf"] >= ng else "FAIL", "PDF image XObjects (a missing figure renders as nothing)")
    if "error" not in meas:
        bad = meas.get("text_outside_block") or []
        empt = meas.get("near_empty_pages") or []
        add("page_layout", "no text outside the text block, no empty pages", "outside: %s; near-empty pages: %s" % (bad[:3] or "none", empt or "none"),
            "pass" if not bad and not empt else "check", "rendered PDF line boxes")
        if (comp.get("log") or {}).get("overfull_count"):
            lg_ = comp["log"]
            add("overfull_lines", "no line wider than the column", "%d overfull boxes, max %.1f pt" % (lg_["overfull_count"], lg_["overfull_max_pt"]),
                "pass" if lg_["overfull_max_pt"] < 5 else "check", "LaTeX log")
    if spec.get("title_size_pt") and meas.get("max_size_p1"):
        ok = abs(float(meas["max_size_p1"]) - float(spec["title_size_pt"])) <= 0.5
        add("title_size_pt", spec["title_size_pt"], meas["max_size_p1"], "pass" if ok else "FAIL", "largest text size on page 1")
    tabs = [f for f in oinv["floats"] if f["env"].startswith("table")]
    figs = [f for f in oinv["floats"] if f["env"].startswith("figure")]
    if spec.get("table_caption") and tabs:
        bad = [f["label"] for f in tabs if f["caption_first"] != (spec["table_caption"] == "above")]
        add("table_caption", spec["table_caption"], "%d/%d tables OK%s" % (len(tabs) - len(bad), len(tabs), (" bad: %s" % bad) if bad else ""),
            "pass" if not bad else "FAIL", "caption order in output source")
    if spec.get("figure_caption") and figs:
        bad = [f["label"] for f in figs if f["caption_first"] != (spec["figure_caption"] == "above")]
        add("figure_caption", spec["figure_caption"], "%d/%d figures OK%s" % (len(figs) - len(bad), len(figs), (" bad: %s" % bad) if bad else ""),
            "pass" if not bad else "FAIL", "caption order in output source")
    if spec.get("table_rules") and tabs:
        bad = [f["label"] for f in tabs if f["vrules"] or (f["hlines"] and not f["booktabs"])]
        add("table_rules", spec["table_rules"], "%d/%d tables three-line" % (len(tabs) - len(bad), len(tabs)), "pass" if not bad else "FAIL", "tabular spec + rules")
    hn = [h for h in oinv["headings"] if not h["starred"]]
    if "error" not in meas:
        add("heading_numbering", spec.get("heading_numbering") or spec.get("secnumdepth") or "numbered",
            "%d numbered headings in source; PDF shows e.g. %s" % (len(hn), meas.get("numbered_headings", [])[:4]),
            "pass" if hn and meas.get("numbered_headings") else "check", "unstarred headings + bold numbered lines in PDF")
    bbl = os.path.join(work_dir(), "build", out_name + ".bbl")
    if not oinv["bibitems"] and os.path.exists(bbl):
        btxt = read_text(bbl)
        for m in re.finditer(r"\\bibitem(?:\[(?:[^\[\]]|\[[^\]]*\])*\])?\{([^}]*)\}(.*?)(?=\\bibitem|\\end\{thebibliography\})", btxt, re.S):
            oinv["bibitems"].append({"key": m.group(1), "text": re.sub(r"\s+", " ", m.group(2)).strip(), "line": 0})
        sinv["bibitems_from_bib"] = True
    if oinv["bibitems"] and (dec.get("spec") or {}).get("ref_author_limit"):
        lim = dec["spec"]["ref_author_limit"]
        over = []
        for b in oinv["bibitems"]:
            f = fk_tex.parse_with_pattern(b["text"], dec.get("ref_pattern")) or \
                fk_tex.parse_reference(re.sub(r"\\textit\{([^}]*)\}", r"\1", b["text"]))
            if f and len(f["authors"]) > lim:
                over.append(b["key"])
        add("ref_author_limit", lim, "%d entries exceed the limit%s" % (len(over), (": %s" % over) if over else ""),
            "pass" if not over else "FAIL", "authors parsed per reference")
    if oinv["bibitems"] and dec.get("ref_reorder_by_citation"):
        order = []
        for k in oinv["cites"]:
            if k not in order:
                order.append(k)
        keys = [b["key"] for b in oinv["bibitems"]]
        cited_keys = [k for k in keys if k in order]
        ok = cited_keys == [k for k in order if k in keys]
        add("ref_order", "order of first citation", "matches" if ok else "differs", "pass" if ok else "FAIL", "bibitem order vs \\cite order")
    if spec.get("abstract_max_words"):
        ab = oinv.get("abstract") or ""
        n = len(fk_tex.plain(ab).split())
        add("abstract_words", "<= %s" % spec["abstract_max_words"], n, "pass" if n <= int(spec["abstract_max_words"]) else "FAIL", "word count of abstract")
    # -------- fidelity
    fid = {"counts_source": sinv["counts"], "counts_output": oinv["counts"]}
    diffs = {k: (sinv["counts"][k], oinv["counts"][k]) for k in sinv["counts"] if sinv["counts"][k] != oinv["counts"][k]}
    if diffs.get("headings") and st.get("chapter") and not [r for r in st["templates"] if r.endswith(".tex")]:
        if oinv["counts"]["headings"] - sinv["counts"]["headings"] in (1, 2):
            diffs.pop("headings")  # chapter heading / abstract section added on purpose
    fid["count_diffs"] = diffs
    seq = lambda inv_, key: [e.get(key) for e in inv_]
    fid["equations_identical"] = sorted(seq(sinv["equations"], "tex")) == sorted(seq(oinv["equations"], "tex"))
    fid["captions_identical"] = sorted(str(f["caption"]) for f in sinv["floats"]) == sorted(str(f["caption"]) for f in oinv["floats"])
    fid["footnotes_identical"] = sorted(f["text"] for f in sinv["footnotes"]) == sorted(f["text"] for f in oinv["footnotes"])
    from collections import Counter
    fid["cite_calls_identical"] = Counter(sinv["cites"]) == Counter(oinv["cites"])
    gen = [l for l in oinv["labels"] if l == "chap:main"]
    fid["labels_identical"] = Counter(sinv["labels"]) == Counter([l for l in oinv["labels"] if l not in gen])
    if diffs.get("labels") and diffs["labels"][1] - diffs["labels"][0] == len(gen):
        diffs.pop("labels")
    fid["front_matter_identical"] = {"title": (sinv.get("title") or "").strip() in tex_out,
                                     "abstract": fk_tex.plain(sinv.get("abstract") or "") in fk_tex.plain(tex_out),
                                     "keywords": (sinv.get("keywords") or "") in tex_out}
    import difflib
    def strip_nums(t):
        return re.sub(r"(\\(?:chapter|section|subsection|subsubsection)\*?\{)\s*(?:Chapter\s+)?(?:\d+(?:\.\d+)*|[IVX]+)\.?\s+(?=\S)", r"\1", t)
    typed = len(re.findall(r"\\(?:chapter|section|subsection|subsubsection)\*?\{\s*(?:\d+(?:\.\d+)*|[IVX]+)\.?\s+\S", src))
    src_cmp = strip_nums(src)
    fid["typed_heading_numbers_excluded"] = typed
    first = sinv["headings"][0]["title"] if sinv["headings"] else None
    if first:
        first = re.sub(r"^\s*(?:Chapter\s+)?(?:\d+(?:\.\d+)*|[IVX]+)\.?\s+(?=\S)", "", first)
    a = fk_tex.body_text_for_compare(src_cmp, first).split()
    b = fk_tex.body_text_for_compare(tex_out, first).split()
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    ops = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        ops.append({"op": tag, "source": " ".join(a[i1:i2])[:160], "output": " ".join(b[j1:j2])[:160]})
    fid["word_ratio"] = round(sm.ratio(), 4)
    fid["source_words"] = len(a)
    fid["output_words"] = len(b)
    fid["text_edits"] = ops[:40]
    fid["text_edit_count"] = len(ops)
    sn = Counter(numbers_in(" ".join(a)))
    on = Counter(numbers_in(" ".join(b)))
    fid["numbers_missing_in_output"] = sorted((sn - on).elements())[:40]
    fid["numbers_added_in_output"] = sorted((on - sn).elements())[:40]
    if meas.get("_text"):
        pt = re.sub(r"-\n", "", meas["_text"])
        pt = re.sub(r"\s+", " ", pt)
        miss = [n for n in sorted(set(sn)) if n not in pt and n.replace("-", "−") not in pt]
        fid["numbers_missing_in_pdf"] = miss[:40]
        fid["numbers_checked_in_pdf"] = len(set(sn))
    srcbody = os.path.join(work_dir(), "pdf_source_body.txt")
    if st.get("mode") == "pdf" and meas.get("_text") and os.path.exists(srcbody):
        # end-to-end: the source PDF's own text (furniture removed) against the delivered PDF's text
        def norm_units(t):
            t = re.sub(r"-\n(?=[a-z])", "", t)
            t = re.sub(r"(?i)\b(Figure|Fig\.|Table|Eq\.|Eqs\.|Equation)\s*\(?\d+(?:[-.]\d+)?\)?", r"\1", t)
            t = re.sub(r"\(\s*\d+(?:[-.]\d+)?[a-z]?\s*\)\s*$", "", t, flags=re.M)          # equation tags
            t = re.sub(r"^[ \t]*(?:Chapter[ \t]+\d+|(?:\d+\.){0,3}\d+\.?)[ \t]+(?=[A-Z][a-z]{2,}[^\n]{0,70}$)", "", t, flags=re.M)  # heading numbers
            t = re.sub(r"(?m)^\s*\[\d+\]\s*", "", t)
            t = re.sub(r"(?im)^\s*(references|bibliography|参考文献)\s*$", "", t)                                          # reference labels
            return t
        st_ = norm_units(read_text(srcbody))
        ot_ = norm_units(meas["_text"])
        sw = Counter(w.lower() for w in re.findall(r"[A-Za-z]{3,}", st_))
        ow = Counter(w.lower() for w in re.findall(r"[A-Za-z]{3,}", ot_))
        cov = sum(min(c, ow[w]) for w, c in sw.items()) / float(sum(sw.values()) or 1)
        snum = Counter(numbers_in(st_))
        onum = Counter(numbers_in(ot_))
        nmiss = sorted((snum - onum).elements())
        wmiss = sorted(w for w, c in sw.items() if ow[w] == 0)
        fid["pdf_source_coverage"] = {"word_coverage": round(cov, 4), "source_words": sum(sw.values()),
                                      "words_absent_in_output": wmiss[:40], "numbers_absent_in_output": nmiss[:40],
                                      "method": "pdftotext of the source PDF (running heads, page numbers, TOC removed) vs pdftotext of the delivered PDF; figure/table/equation/section numbers and reference labels excluded because the template renumbers them"}
        add("pdf_source_coverage", "every word and number of the source PDF is in the delivered PDF",
            "word coverage %.3f of %d; absent words %s; absent numbers %s" % (cov, sum(sw.values()), wmiss[:8] or "none", nmiss[:8] or "none"),
            "pass" if cov >= 0.985 and not nmiss else "check", "source PDF text vs delivered PDF text (independent of the extraction)")
    allok = not diffs and fid["equations_identical"] and fid["captions_identical"] and fid["footnotes_identical"] \
        and fid["cite_calls_identical"] and not fid["numbers_missing_in_output"]
    add("content_fidelity", "no unit lost/merged/rewritten", "word ratio %.4f, %d text edits, unit count diffs %s, numbers missing %d" % (
        fid["word_ratio"], fid["text_edit_count"], diffs or "none", len(fid["numbers_missing_in_output"])),
        "pass" if allok else "check", "source vs output inventory + word diff + number multiset")
    meas.pop("_text", None)
    return items, fid, meas


# ------------------------------------------------------------------ build

def out_name(st):
    base = os.path.splitext(os.path.basename(st.get("manuscript") or "manuscript"))[0]
    if base == "material":
        base = "manuscript"
    return re.sub(r"[^A-Za-z0-9_-]", "_", base) + "_formatted"


def cmd_build(a):
    st = load_state()
    if not st:
        raise SystemExit("run fmtkit intake first")
    W, O = work_dir(), out_dir()
    dec = load_json(os.path.join(W, "decisions.json"), {})
    name = out_name(st)
    tex_path = os.path.join(O, name + ".tex")
    t0 = time.time()
    if a.no_assemble and os.path.exists(tex_path):
        tex = read_text(tex_path)
        src_path = os.path.join(st["root"], st["manuscript"]) if st["mode"] == "tex" else os.path.join(W, "source.tex")
        src = read_text(src_path)
        prev = load_json(os.path.join(W, "build_record.json"), {})
        changes, human = prev.get("changes", []), prev.get("human_checks", [])
        if not any(c.get("action", "").startswith("manual edit") for c in changes):
            changes.append({"action": "manual edit of %s.tex after assembly (see changes.diff)" % name})
    else:
        tex, changes, human, src, src_path = assemble(st, dec)
        write_text(tex_path, tex)
    comp = compile_tex(name, budget=max(20, 50 - (time.time() - t0) - 6))
    for r in comp.get("repairs") or []:
        changes.append({"action": "build environment repair: " + r})
        if "pzdr" not in r:  # the pzdr metric shim has no visible effect: a change record, not a human check
            human.append(r)
    if comp.get("repairs"):
        tex = read_text(tex_path)
    items, fid, meas = ([], {}, {})
    if comp.get("pdf"):
        items, fid, meas = verify(st, dec, tex, src, comp, name)
    human = list(dict.fromkeys(human))
    rec = {"name": name, "tex": tex_path, "pdf": comp.get("pdf"), "compile": comp, "checklist": items, "fidelity": fid,
           "measure": {k: v for k, v in meas.items() if k != "fonts"}, "fonts": meas.get("fonts"), "changes": changes,
           "human_checks": human, "src_path": src_path, "time": time.time()}
    save_json(os.path.join(W, "build_record.json"), rec)
    st["built"] = True
    save_state(st)
    write_result(st, status="in_progress", note="build done; finalize pending")
    # ---- print
    lg = comp.get("log") or {}
    P("BUILD %s.tex -> %s | engine %s, %s passes, %ss | errors %d, missing files %s, missing fonts %s, undefined refs %s cites %s, overfull %d (max %.1fpt)" % (
        name, "PDF ok" if comp.get("pdf") else "NO PDF", comp.get("engine"), comp.get("passes"), comp.get("seconds"),
        len(lg.get("errors", [])), lg.get("missing_files"), lg.get("missing_fonts"), lg.get("undefined_refs", [])[:5],
        lg.get("undefined_cites", [])[:5], lg.get("overfull_count", 0), lg.get("overfull_max_pt", 0)))
    for e in lg.get("errors", [])[:5]:
        P("  ERROR l.%s: %s | %s" % (e["line"], e["msg"], e["src"]))
    P("CHANGES applied: %d (first 12):" % len(changes))
    for c in changes[:12]:
        P("  - " + clip(c.get("action", ""), 150))
    if items:
        bad = [i for i in items if i["status"] != "pass"]
        P("CHECKLIST: %d items, %d pass, %d FAIL, %d check" % (len(items), sum(i["status"] == "pass" for i in items),
                                                             sum(i["status"] == "FAIL" for i in items), sum(i["status"] == "check" for i in items)))
        for i in items:
            P("  [%s] %-18s req=%s | got=%s" % (i["status"], i["item"], clip(str(i["required"]), 40), clip(str(i["measured"]), 110)))
    if fid:
        P("FIDELITY: word ratio %s (%d->%d words), text edits %d, count diffs %s, eq same %s, captions same %s, footnotes same %s, cites same %s" % (
            fid.get("word_ratio"), fid.get("source_words", 0), fid.get("output_words", 0), fid.get("text_edit_count"),
            fid.get("count_diffs"), fid.get("equations_identical"), fid.get("captions_identical"), fid.get("footnotes_identical"),
            fid.get("cite_calls_identical")))
        for o in fid.get("text_edits", [])[:8]:
            P("  %s: '%s' -> '%s'" % (o["op"], clip(o["source"], 70), clip(o["output"], 70)))
        if fid.get("numbers_missing_in_output") or fid.get("numbers_missing_in_pdf"):
            P("  numbers missing: in output source %s; in PDF text %s" % (fid.get("numbers_missing_in_output"), fid.get("numbers_missing_in_pdf")))
    if human:
        P("HUMAN CHECKS so far: " + " | ".join(clip(h, 110) for h in human[:8]))
    P("NEXT: fix FAIL items (decisions.json then `fmtkit build`, or edit %s then `fmtkit build --no-assemble`); then finalize." % tex_path)


# ------------------------------------------------------------------ finalize / result

def write_result(st, status, note="", extra=None):
    O = out_dir()
    W = work_dir()
    p = os.path.join(O, "result.json")
    case = load_json(st["case_json"]) if st.get("case_json") else {}
    contract = case.get("output_contract") or {}
    res = load_json(p, {}) if os.path.exists(p) and status == "in_progress" else {}
    res.setdefault("case_id", case.get("case_id"))
    for k in contract:
        if k not in res:
            res[k] = {"status": "pending", "note": note} if k != "case_id" else case.get("case_id")
    res["status"] = status
    res["toolkit"] = "fmtkit %s (skill weekly-skill)" % KIT_VERSION
    if extra:
        res.update(extra)
    save_json(p, res)


def previews(pdf, O, n=3):
    made = []
    if not pdf or not os.path.exists(pdf):
        return made
    if which("pdftoppm"):
        run(["pdftoppm", "-png", "-r", "60", "-f", "1", "-l", str(n), pdf, os.path.join(O, "preview")], timeout=25)
        made = sorted(glob.glob(os.path.join(O, "preview*.png")))
    if not made:
        try:
            import fitz
            d = fitz.open(pdf)
            for i in range(min(n, len(d))):
                fn = os.path.join(O, "preview-%d.png" % (i + 1))
                d[i].get_pixmap(dpi=60).save(fn)
                made.append(fn)
        except Exception:
            pass
    return made


APPLY_PATTERNS = {
    "paper": r"a4paper|letterpaper|a5paper|b5paper|paper=", "columns": r"twocolumn|onecolumn|multicol",
    "column_gap_mm": r"columnsep", "margin_top_mm": r"geometry", "margin_bottom_mm": r"geometry",
    "margin_left_mm": r"geometry", "margin_right_mm": r"geometry", "body_font": r"setmainfont|setCJKmainfont|times|mathptmx",
    "body_size_pt": r"documentclass|AtBeginDocument\{\\fontsize", "line_spacing": r"setstretch|linespread|spacing",
    "title_size_pt": r"pretitle|\\fontsize\{1[4-9]|\\fontsize\{2", "heading_numbering": r"secnumdepth|titleformat|\\(chapter|section)\{",
    "secnumdepth": r"secnumdepth", "table_caption": r"captionsetup\[table\]|\\begin\{table", "figure_caption": r"captionsetup\[figure\]|\\begin\{figure",
    "table_label": r"captionsetup\[table\]", "figure_label": r"captionsetup\[figure\]", "caption_size": r"usepackage\[[^\]]*\]\{caption\}",
    "table_rules": r"toprule|booktabs", "ref_style": r"thebibliography|bibliographystyle|natbib", "bib_style": r"bibliographystyle",
    "ref_author_limit": r"\\bibitem", "header": r"fancyhead|chaptermark|shorttitle", "footer": r"fancyfoot",
    "toc": r"tableofcontents", "paragraph_indent": r"parindent", "paragraph_space_pt": r"parskip",
    "footnote_size_pt": r"footnotesize", "equation_numbering": r"theequation|numberwithin", "abstract_max_words": r"begin\{abstract\}|section\*\{Abstract",
    "fonts_embedded": None, "chapter_mode": r"\\chapter\{|documentclass", "document_class": r"documentclass"}


def build_requirement_map(st, dec, items, tex_path, rec):
    """One row per requirement: rule text and source line -> decided value -> output lines applying it -> measured status.
    Plus one row per content unit: source location -> output location."""
    W = work_dir()
    intake = load_json(os.path.join(W, "intake.json"), {})
    cands = intake.get("candidates") or []
    tex_lines = read_text(tex_path).split("\n") if os.path.exists(tex_path) else []
    dspec = dec.get("spec") or {}
    by_item = {}
    for i in items:
        by_item.setdefault(i["item"], i)
    rows = []
    for k, v in sorted(st["spec"].items()):
        cs = [c for c in cands if c["key"] == k]
        chosen = dspec.get(k, v["value"])
        win = next((c for c in cs if c["source"] == v["source"]), cs[0] if cs else None)
        pat = APPLY_PATTERNS.get(k)
        applied = []
        if pat:
            for n, line in enumerate(tex_lines, 1):
                if re.search(pat, line) and not line.lstrip().startswith("%"):
                    applied.append("%s:L%d %s" % (os.path.basename(tex_path), n, clip(line.strip(), 70)))
                    if len(applied) >= 3:
                        break
        chk = by_item.get(k) or by_item.get({"header": "header_footer", "footer": "header_footer", "secnumdepth": "heading_numbering",
                                             "abstract_max_words": "abstract_words", "ref_style": "ref_order"}.get(k, ""), None)
        rows.append({"requirement": k, "rule_text": win["text"] if win else None, "source": v["source"],
                     "other_sources": [{"value": c["value"], "source": c["source"]} for c in cs if c is not win][:4],
                     "decided_value": chosen, "decision": (dec.get("reasons") or {}).get(k, "single source" if len(cs) <= 1 else "precedence rule"),
                     "applied_at": applied or (["PDF build (embedding)"] if k == "fonts_embedded" else ["not a LaTeX setting / see checklist"]),
                     "measured": chk["measured"] if chk else None, "status": chk["status"] if chk else "not measured"})
    units = []
    src_path = rec.get("src_path")
    if src_path and os.path.exists(src_path) and tex_lines:
        sinv = fk_tex.inventory(read_text(src_path), os.path.basename(src_path))
        out_text = "\n".join(tex_lines)

        def out_line(needle):
            i = out_text.find(needle)
            return "%s:L%d" % (os.path.basename(tex_path), out_text.count("\n", 0, i) + 1) if i >= 0 else "NOT FOUND"
        sname = os.path.basename(src_path)
        for h in sinv["headings"][:60]:
            t = re.sub(r"^\s*(?:\d+(?:\.\d+)*|[IVX]+)\.?\s+", "", h["title"])
            units.append({"unit": "heading", "text": clip(t, 60), "source": "%s:L%d" % (sname, h["line"]), "output": out_line("{%s}" % t)})
        for f in sinv["floats"]:
            units.append({"unit": f["env"], "label": f["label"], "caption": clip(f["caption"] or "", 60), "source": "%s:L%d" % (sname, f["line"]),
                          "output": out_line("\\label{%s}" % f["label"]) if f["label"] else out_line(f["caption"] or "@@")})
        for e in sinv["equations"]:
            units.append({"unit": "equation", "label": e["label"], "source": "%s:L%d" % (sname, e["line"]),
                          "output": out_line("\\label{%s}" % e["label"]) if e["label"] else out_line(e["tex"][:30])})
        for fn in sinv["footnotes"]:
            units.append({"unit": "footnote", "text": clip(fn["text"], 50), "source": "%s:L%d" % (sname, fn["line"]), "output": out_line(fn["text"][:40])})
        for b in sinv["bibitems"]:
            units.append({"unit": "reference", "key": b["key"], "source": "%s:L%d" % (sname, b["line"]), "output": out_line("\\bibitem{%s}" % b["key"])})
        if st.get("mode") in ("material", "pdf"):
            slines = read_text(src_path).split("\n")
            for n, line in enumerate(slines, 1):
                m = re.match(r"% src: (\S+)", line)
                if m and len(units) < 400:
                    o = out_line("%% src: %s" % m.group(1))
                    if o == "NOT FOUND" and n < len(slines):
                        nxt = slines[n].strip()
                        bm = re.match(r"\\bibitem\{([^}]*)\}", nxt)
                        o = out_line("\\bibitem{%s}" % bm.group(1)) if bm else out_line(nxt[:40]) if len(nxt) > 10 else o
                    units.append({"unit": "material paragraph", "source": "%s (material.json paragraph_id)" % m.group(1), "output": o})
    missing = [u for u in units if u.get("output") == "NOT FOUND"]
    return {"requirements": rows, "content_units": units, "units_not_found_in_output": len(missing),
            "how_to_read": "requirements: rule text at its source line -> decided value (conflicts with reason) -> output lines that implement it -> value measured on the PDF; content_units: every heading, float, equation, footnote and reference from its source line to its line in the formatted source"}


def deliverable_title(tex):
    """Plain-text title of the formatted manuscript (\\title{...}, or the first \\chapter for thesis chapters)."""
    for cmd in ("title", "chapter"):
        m = re.search(r"\\%s\*?(?:\[[^\]]*\])?\{" % cmd, tex)
        if not m:
            continue
        i, depth, out = m.end(), 1, []
        while i < len(tex) and depth:
            c = tex[i]
            depth += (c == "{") - (c == "}")
            if depth:
                out.append(c)
            i += 1
        t = tex_to_plain("".join(out))
        if t and t.lower() not in ("title", "chapter") and "TITLE" not in t:
            return t
    return None


def dedupe_checks(items):
    """Drop restatements: an item whose word set mostly overlaps an earlier one (same check, other wording)."""
    out, seen = [], []
    for it in items:
        if not isinstance(it, str) or not it.strip():
            continue
        w = set(re.findall(r"[a-z0-9]{3,}|[\u4e00-\u9fff]", it.lower()))
        if any(w and len(w & v) / float(min(len(w), len(v)) or 1) >= 0.6 for v in seen):
            continue
        seen.append(w)
        out.append(it)
    return out


def tex_to_plain(t):
    t = re.sub(r"\\(?:thanks|footnote)\{[^{}]*\}", "", t or "")
    t = re.sub(r"\\\\|\\newline", " ", t)
    t = re.sub(r"\\[a-zA-Z]+\*?", "", t).replace("{", "").replace("}", "").replace("~", " ")
    return re.sub(r"\s+", " ", t).strip().replace("---", "\u2014").replace("--", "\u2013")


def cmd_finalize(a):
    st = load_state()
    W, O = work_dir(), out_dir()
    rec = load_json(os.path.join(W, "build_record.json"), {})
    dec = load_json(os.path.join(W, "decisions.json"), {})
    notes = load_json(os.path.join(W, "notes.json"), {}) if os.path.exists(os.path.join(W, "notes.json")) else {}
    case = load_json(st["case_json"])
    name = rec.get("name") or out_name(st)
    tex_path = os.path.join(O, name + ".tex")
    is_word = bool(rec.get("word"))
    pdf = rec.get("pdf")
    if pdf and os.path.exists(pdf):
        # the delivered PDF must be the measured one: re-check it (a manual one-pass recompile leaves ?? behind)
        bpdf = os.path.join(W, "build", name + ".pdf")
        rc_, t_, _ = run(["pdftotext", pdf, "-"], timeout=20)
        if rc_ == 0 and re.search(r"\?\?|\[\?", t_):
            if os.path.exists(bpdf):
                rcb, tb_, _ = run(["pdftotext", bpdf, "-"], timeout=20)
                if rcb == 0 and not re.search(r"\?\?|\[\?", tb_):
                    shutil.copy2(bpdf, pdf)
                    P("NOTE: delivered PDF had unresolved references (changed after build); restored the measured build PDF")
                else:
                    rec.setdefault("checklist", []).append({"item": "delivered_pdf_refs", "required": 0, "source": "-", "measured": "?? in delivered PDF",
                                                            "status": "FAIL", "method": "pdftotext of delivered PDF at finalize"})
    for junk in glob.glob(os.path.join(O, name + ".aux")) + glob.glob(os.path.join(O, name + ".log")) + glob.glob(os.path.join(O, name + ".out")):
        os.remove(junk)
    inp = os.path.join(O, "inputs")
    os.makedirs(inp, exist_ok=True)
    for r, v in st["roles"].items():
        if v in ("manuscript_candidate", "material", "manuscript_pdf", "template", "requirements", "bib") and os.path.getsize(os.path.join(st["root"], r)) < 5_000_000:
            d = os.path.join(inp, r)
            os.makedirs(os.path.dirname(d), exist_ok=True)
            shutil.copy2(os.path.join(st["root"], r), d)
    write_text(os.path.join(inp, "README.txt"), "Unmodified copies of the case inputs (manuscript, template, rules) so that changes.diff and checklist.md can be checked offline.\n")
    tools = os.path.join(O, "tools")
    os.makedirs(tools, exist_ok=True)
    here = os.path.dirname(os.path.abspath(__file__))
    for f in ("fmtkit.py", "fk_common.py", "fk_tex.py", "fk_spec.py", "fk_pdf.py"):
        shutil.copy2(os.path.join(here, f), os.path.join(tools, f))
    write_text(os.path.join(O, "verify.sh"), "#!/bin/sh\n# Re-measure the delivered PDF with the same checker that produced checklist.md\n"
               "cd \"$(dirname \"$0\")\" && python3 -B tools/fmtkit.py measure %s.pdf\n" % name)
    prev = previews(pdf, O)
    # build.sh for reproduction
    eng = (rec.get("compile") or {}).get("engine") or "xelatex"
    if is_word:
        eng = "xelatex"
    bib = "bibtex %s\n" % name if os.path.exists(tex_path) and "\\bibliography{" in read_text(tex_path) else ""
    shim_line = "export TFMFONTS=\"$(pwd)/texmf-shim//:\"   # only needed where pzdr.tfm is missing\n" if os.path.isdir(os.path.join(O, "texmf-shim")) else ""
    write_text(os.path.join(O, "build.sh"), "#!/bin/sh\n# Rebuild the PDF from the editable source (run in this directory)\nset -e\n" + shim_line + "%s -interaction=nonstopmode %s.tex\n%s%s -interaction=nonstopmode %s.tex\n%s -interaction=nonstopmode %s.tex\npdffonts %s.pdf\n" % (
        eng, name, bib, eng, name, eng, name, name))
    if is_word:
        write_text(os.path.join(O, "build.sh"), "#!/bin/sh\n# Re-render the PDF from the editable DOCX (run in this directory)\nset -e\n"
                   "soffice --headless --convert-to pdf %s.docx\npdffonts %s.pdf\n" % (name, name))
    # diff source -> output
    try:
        import difflib
        src_path = rec.get("src_path")
        if src_path and src_path.endswith(".tex") and os.path.exists(src_path) and os.path.exists(tex_path):
            d = difflib.unified_diff(read_text(src_path).split("\n"), read_text(tex_path).split("\n"),
                                     fromfile=os.path.relpath(src_path, st["root"]) if src_path.startswith(st["root"]) else src_path,
                                     tofile=os.path.basename(tex_path), lineterm="", n=1)
            write_text(os.path.join(O, "changes.diff"), "\n".join(d) + "\n")
    except Exception:
        pass
    items = rec.get("checklist") or []
    fid = rec.get("fidelity") or {}
    human = dedupe_checks((rec.get("human_checks") or []) + (notes.get("human_checks") or []))
    conflicts = st.get("conflicts") or []
    conf_out = []
    for c in conflicts:
        chosen = (dec.get("spec") or {}).get(c["key"], c["auto_choice"])
        reason = (dec.get("reasons") or {}).get(c["key"], "")
        conf_out.append({"item": c["key"], "candidates": [{"value": x["value"], "source": x["source"], "text": x["text"]} for x in c["candidates"]],
                         "applied": chosen, "reason": reason, "needs_confirmation": True})
        human.append("conflict '%s': applied %s (%s); confirm with the journal/school" % (c["key"], chosen, clip(reason, 100)))
    fails = [i for i in items if i["status"] == "FAIL"]
    checks = [i for i in items if i["status"] == "check"]
    comp = rec.get("compile") or {}
    status = "complete" if pdf and not fails and comp.get("ok") else "partial"
    files = []
    for f in sorted(os.listdir(O)):
        role = {".tex": "editable source", ".pdf": "compiled PDF", ".png": "rendered preview", ".diff": "source->output diff",
                ".sh": "rebuild script", ".md": "report / checklist", ".json": "structured record", ".bib": "bibliography",
                ".cls": "template class", ".sty": "template package", ".bst": "bibliography style"}.get(os.path.splitext(f)[1].lower(), "asset")
        if f.endswith(tuple(IMG_EXT)) and not f.startswith("preview") and not f.endswith(".pdf"):
            role = "figure file (unchanged)"
        files.append({"path": "/app/output/" + f, "role": role})
    spec_rows = []
    for k, v in sorted(st["spec"].items()):
        spec_rows.append({"item": k, "value": (dec.get("spec") or {}).get(k, v["value"]), "source": v["source"],
                          "origin": v["origin"]})
    checklist_md = ["| # | item | required | source | measured | status |", "|---|---|---|---|---|---|"]
    for i, it in enumerate(items, 1):
        checklist_md.append("| %d | %s | %s | %s | %s | %s |" % (i, it["item"], clip(str(it["required"]), 50).replace("|", "/"),
                                                         clip(str(it["source"]), 70).replace("|", "/"), clip(str(it["measured"]), 90).replace("|", "/"), it["status"]))
    write_text(os.path.join(O, "checklist.md"), "# Format checklist (%s)\n\nEvery required value is traced to its source file and location; every measured value comes from the compiled PDF or the output source.\n\n%s\n" % (name, "\n".join(checklist_md)))
    save_json(os.path.join(O, "format_spec.json"), {"resolved": spec_rows, "conflicts": conf_out})
    changes = (rec.get("changes") or []) + [{"action": c} if isinstance(c, str) else c for c in (notes.get("changes") or [])]
    lg = comp.get("log") or {}
    # The deliverable leads with the finished manuscript itself: its real title, what was delivered, a compact
    # spec-conformance table (required value + source -> measured value -> status) and the formatted text.
    title, body_txt = None, ""
    if is_word:
        try:
            import fk_word
            wp, wc, wst = fk_word.texts(os.path.join(O, name + ".docx"))
            title = next((t_ for t_, sn in wst if sn and sn.lower() == "title"), None)
            if title:
                title = next((p_ for p_ in wp if p_.startswith(title)), title)
            title = title or (wp[0] if wp else None)
            body_txt = "\n\n".join(wp)
        except Exception:
            pass
    else:
        body_txt = read_text(tex_path) if os.path.exists(tex_path) else ""
        title = deliverable_title(body_txt)
        if not title:
            try:
                if rec.get("src_path") and str(rec["src_path"]).endswith(".tex") and os.path.exists(rec["src_path"]):
                    title = tex_to_plain(fk_tex.inventory(read_text(rec["src_path"]), "s").get("title") or "")
            except Exception:
                title = None
    title = title or tex_to_plain((dec.get("front") or {}).get("title") or "") or tex_to_plain((case.get("source") or {}).get("title") or "") or name
    npages = (rec.get("measure") or {}).get("pages")
    docx_rec = rec.get("docx") if isinstance(rec.get("docx"), dict) else {}
    conformance = []
    for it in items:
        conformance.append("%s: required %s [%s] -> measured %s: %s" % (
            it["item"], clip(str(it["required"]), 60), clip(str(it["source"]), 60), clip(str(it["measured"]), 90), it["status"]))
    fid_line = "body word ratio %s, text edits %s, unit counts source %s -> output %s" % (
        fid.get("word_ratio"), fid.get("text_edit_count"), fid.get("counts_source"), fid.get("counts_output"))
    if not is_word:
        fid_line += ", numbers missing in output %s / in PDF %s" % (len(fid.get("numbers_missing_in_output") or []), len(fid.get("numbers_missing_in_pdf") or []))
    ext = "docx" if is_word else "tex"
    src_inline = body_txt if len(body_txt) <= 16000 else (body_txt[:12000] + "\n... [truncated here; full file: /app/output/%s.%s]\n" % (name, ext))
    meas = rec.get("measure")
    if meas:
        save_json(os.path.join(O, "pdf_measurements.json"), meas)
    deliverable = {
        "title": title,
        "manuscript": "/app/output/%s.%s (%s with the target template applied)%s%s" % (
            name, ext, "editable Word document" if is_word else "editable LaTeX",
            (" + /app/output/%s.pdf (%s pages, rendered and measured)" % (name, npages if npages else "?")) if pdf else " (PDF not produced: see status_reasons)",
            (" + %s (Word version) + %s" % (docx_rec.get("docx"), docx_rec.get("pdf"))) if docx_rec.get("docx") else ""),
        "spec_conformance": conformance,
        "content_fidelity": fid_line,
        "open_items": human[:12],
        "summary": notes.get("summary") or "Manuscript %s re-typeset to the target template/rules (%s); editable LaTeX source + compiled PDF + previews." % (
            st.get("manuscript"), ", ".join(st.get("templates") + st.get("requirements"))),
        "files": files,
        "editable_source": "/app/output/%s.%s" % (name, "docx" if is_word else "tex"), "pdf": ("/app/output/%s.pdf" % name) if pdf else None,
        "previews": ["/app/output/" + os.path.basename(p) for p in prev],
        "build": {"engine": comp.get("engine"), "passes": comp.get("passes"), "seconds": comp.get("seconds"),
                  "errors": lg.get("errors"), "undefined_refs": lg.get("undefined_refs"), "undefined_cites": lg.get("undefined_cites"),
                  "overfull_boxes": lg.get("overfull_count"), "rebuild": "sh /app/output/build.sh"},
        "pdf_measurements": "/app/output/pdf_measurements.json" if meas else None,
        "word_version": rec.get("docx"),
        "checklist_summary": {"items": len(items), "pass": sum(i["status"] == "pass" for i in items), "fail": [i["item"] for i in fails],
                              "needs_check": [i["item"] for i in checks]},
        ("formatted_text" if is_word else "formatted_source"): src_inline,
    }
    preserved = {
        "method": "inventory of the source manuscript vs the formatted source (headings, floats, equations, footnotes, citations, labels, references), word-level diff of body text, multiset of numbers in the text, and number presence in the compiled PDF text",
        "unit_counts_source": fid.get("counts_source"), "unit_counts_output": fid.get("counts_output"),
        "count_differences": fid.get("count_diffs"),
        "equations_identical": fid.get("equations_identical"), "captions_identical": fid.get("captions_identical"),
        "footnotes_identical": fid.get("footnotes_identical"), "citation_calls_identical": fid.get("cite_calls_identical"),
        "labels_identical": fid.get("labels_identical"),
        "body_word_ratio": fid.get("word_ratio"), "text_edits": fid.get("text_edits"),
        "numbers_missing_in_output": fid.get("numbers_missing_in_output"), "numbers_added_in_output": fid.get("numbers_added_in_output"),
        "numbers_missing_in_pdf": fid.get("numbers_missing_in_pdf"), "numbers_checked_in_pdf": fid.get("numbers_checked_in_pdf"),
        "note": "Formatting only: no sentence, number, equation or citation was added, removed or reworded unless listed in text_edits / change_log.",
    }
    req_map = build_requirement_map(st, dec, items, tex_path, rec)
    if is_word:
        for row in req_map["requirements"]:
            if row["applied_at"] and row["applied_at"][0].startswith("not a"):
                row["applied_at"] = ["%s.docx: template style definitions / section properties imported (styles.xml, sectPr)" % name]
    save_json(os.path.join(O, "evidence_map.json"), req_map)
    evidence = {"requirements": req_map["requirements"], "content_units": req_map["content_units"],
                "file": "/app/output/evidence_map.json", "spec_file": "/app/output/format_spec.json", "checklist_file": "/app/output/checklist.md"}
    change_log = {"changes": changes, "conflicts": conf_out, "human_checks": human,
                  "gaps": notes.get("gaps") or [i["item"] + ": " + str(i["measured"]) for i in fails],
                  "decisions": notes.get("decisions") or [], "not_found_in_spec": [k for k in ("paper", "columns", "body_font", "body_size_pt", "line_spacing", "table_caption", "figure_caption", "ref_style") if k not in st["spec"]],
                  "diff_file": "/app/output/changes.diff"}
    contract = case.get("output_contract") or {}
    res = {"case_id": case.get("case_id")}
    mapping = {"deliverable": deliverable, "preserved_facts": preserved, "evidence_map": evidence, "change_log": change_log}
    for k in contract:
        if k == "case_id":
            continue
        if k in mapping:
            res[k] = mapping[k]
        else:
            kl = k.lower()
            res[k] = deliverable if re.search(r"deliver|artifact|product|output|manuscript|产物", kl) else \
                preserved if re.search(r"fact|preserv|fidel|content", kl) else \
                evidence if re.search(r"evidence|source|map|trace|check", kl) else change_log
    for k, v in mapping.items():
        res.setdefault(k, v)
    res["status"] = status
    res["status_reasons"] = [i["item"] + " FAIL: " + str(i["measured"]) for i in fails] + ([] if comp.get("ok") else ["compile not clean"])
    res["uncertainty"] = notes.get("uncertainty") or ["measured margins use outermost glyph edges (+-3 mm)", "line spacing compared as baseline pitch / font size"] + [i["item"] + " needs a visual check" for i in checks]
    def items_of(*keys):
        return [{"item": i["item"], "status": i["status"], "measured": clip(str(i["measured"]), 120)} for i in items
                if any(i["item"].startswith(k) for k in keys)]
    res["rubric_evidence"] = {
        "recognise_spec (认得准)": {"spec_items_with_source": len(spec_rows), "conflicts_disclosed": len(conf_out),
                                   "not_found_in_spec": change_log["not_found_in_spec"], "file": "/app/output/format_spec.json"},
        "apply_correctly (排得对)": items_of("paper", "columns", "margin", "body_", "line_spacing", "title_size", "heading", "table_", "figure_caption",
                                           "ref_", "header", "toc", "xref", "citation"),
        "convert_completely (转得全)": {"fidelity": items_of("content_fidelity", "figures_rendered"),
                                       "unit_counts": [fid.get("counts_source"), fid.get("counts_output")],
                                       "numbers_missing_in_pdf": fid.get("numbers_missing_in_pdf")},
        "deliverable (交得出)": items_of("fonts_embedded", "unresolved", "page_layout", "overfull", "delivered_pdf") +
                              [{"editable_source": "/app/output/%s.tex" % name, "rebuild": "sh /app/output/build.sh",
                                "inputs_copy": "/app/output/inputs/", "diff": "/app/output/changes.diff"}],
    }
    res["toolkit"] = "fmtkit %s" % KIT_VERSION
    res.update(notes.get("result_extra") or {})
    save_json(os.path.join(O, "result.json"), res)
    # DELIVERY.md
    md = ["# %s" % title, "", "Delivery: `%s.%s` + `%s.pdf` (target template applied, measured below)." % (name, ext, name), "", "Status: **%s**%s" % (status, (" - " + "; ".join(res["status_reasons"])) if res["status_reasons"] else ""), "",
          "## Files", ""] + ["- `%s` - %s" % (f["path"], f["role"]) for f in files] + ["", "## Reproduce", "",
          "```", "cd /app/output && sh build.sh   # %s, then pdffonts to confirm embedding" % eng, "```", "",
          "## Rubric view", "",
          "- Spec recognised: %d items with source locations, %d conflicts disclosed, not stated by any file: %s" % (len(spec_rows), len(conf_out), ", ".join(change_log["not_found_in_spec"]) or "none"),
          "- Applied and measured: %d/%d checklist items pass (%s FAIL)" % (sum(i["status"] == "pass" for i in items), len(items), ", ".join(i["item"] for i in fails) or "no"),
          "- Converted completely: body word ratio %s, text edits %s, unit counts %s -> %s" % (fid.get("word_ratio"), fid.get("text_edit_count"), fid.get("counts_source"), fid.get("counts_output")),
          "- Deliverable: editable source, PDF with embedded fonts, rebuild script, input copies, diff", "",
          "## Format checklist", ""] + checklist_md + ["", "## Conflicts between template and rules", ""] + \
         (["- **%s**: %s -> applied **%s** (%s)" % (c["item"], " vs ".join("%s [%s]" % (x["value"], x["source"]) for x in c["candidates"]), c["applied"], c["reason"]) for c in conf_out] or ["- none detected"]) + \
         ["", "## Content preservation", "", "- unit counts source -> output: %s -> %s" % (fid.get("counts_source"), fid.get("counts_output")),
          "- body word ratio %s, text edits %s, numbers missing in output %s, in PDF %s" % (fid.get("word_ratio"), fid.get("text_edit_count"), fid.get("numbers_missing_in_output"), fid.get("numbers_missing_in_pdf")),
          "", "## Changes", ""] + ["- " + clip(c.get("action", "") + ((" | before: " + c["before"]) if c.get("before") else "") + ((" | after: " + c["after"]) if c.get("after") else ""), 400) for c in changes[:80]] + \
         ["", "## Human confirmation needed", ""] + ["- " + h for h in human] + [""]
    write_text(os.path.join(O, "DELIVERY.md"), "\n".join(md))
    P("FINALIZE status=%s | result.json keys: %s | files: %d | previews: %d | checklist %d items (%d FAIL) | human checks %d" % (
        status, ", ".join(k for k in res), len(files), len(prev), len(items), len(fails), len(human)))
    if fails:
        P("FAIL items: " + "; ".join("%s (%s)" % (i["item"], clip(str(i["measured"]), 60)) for i in fails))
    P("Done. Answer in 3-6 lines and stop." if status == "complete" else "Fix the listed items once if cheap, re-run build + finalize, then stop.")


def cmd_docx(a):
    """Word deliverable: pandoc (template as reference doc) from the formatted LaTeX, then LibreOffice PDF + measure."""
    st = load_state()
    W, O = work_dir(), out_dir()
    rec = load_json(os.path.join(W, "build_record.json"), {})
    name = rec.get("name") or out_name(st)
    tex = os.path.join(O, name + ".tex")
    if not os.path.exists(tex):
        raise SystemExit("run fmtkit build first")
    ref = None
    for r, v in st["roles"].items():
        if v == "template" and r.lower().endswith((".docx", ".dotx")):
            ref = os.path.join(st["root"], r)
            if ref.lower().endswith(".dotx"):
                # a .dotx is a .docx package with another content type; pandoc accepts it after a rename
                cp = os.path.join(W, "reference.docx")
                shutil.copy2(ref, cp)
                ref = cp
    if not which("pandoc"):
        P("pandoc missing: Word output not possible here; deliver the LaTeX source + PDF and list this gap.")
        return
    outd = os.path.join(O, name + ".docx")
    cmd = ["pandoc", os.path.basename(tex), "-o", outd, "--resource-path=%s" % O]
    if ref:
        cmd.append("--reference-doc=" + ref)
    rc, out, sec = run(cmd, cwd=O, timeout=40)
    if rc != 0:
        P("pandoc failed: " + clip(out, 600))
        return
    inv = docx_inventory(outd)
    src_inv = fk_tex.inventory(read_text(tex), "tex")
    P("DOCX %s (reference doc: %s) %ss | headings %s (tex %s) tables %s (tex %s) images %s (tex %s) equations %s (tex %s) footnotes %s (tex %s)" % (
        outd, os.path.basename(ref) if ref else "pandoc default", round(sec, 1), inv.get("headings"), src_inv["counts"]["headings"],
        inv.get("tables"), src_inv["counts"]["tables"], inv.get("images"), src_inv["counts"]["graphics"], inv.get("equations"),
        src_inv["counts"]["equations"], inv.get("footnote_refs"), src_inv["counts"]["footnotes"]))
    pdfdir = os.path.join(W, "docx_pdf")
    os.makedirs(pdfdir, exist_ok=True)
    if which("soffice"):
        rc, out, sec = run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", pdfdir, outd], timeout=50)
        pdf = os.path.join(pdfdir, name + ".pdf")
        if os.path.exists(pdf):
            shutil.copy2(pdf, os.path.join(O, name + "_docx.pdf"))
            import fk_pdf
            m = fk_pdf.measure(pdf)
            m.pop("_text", None)
            P("DOCX->PDF measured: page %s mm, body %s pt %s, text block %s, fonts embedded %s" % (
                m.get("page_mm"), m.get("body_size_pt"), m.get("body_font"), m.get("text_block_mm"), m.get("all_fonts_embedded")))
            rec["docx"] = {"docx": outd, "pdf": os.path.join(O, name + "_docx.pdf"), "inventory": {k: v for k, v in inv.items() if not k.startswith("_")},
                           "measure": {k: v for k, v in m.items() if k != "fonts"}}
            save_json(os.path.join(W, "build_record.json"), rec)
        else:
            P("LibreOffice conversion failed: " + clip(out, 400))
    P("Record in notes.json which checks were measured on the LaTeX PDF and which on the Word PDF; then finalize.")


def cmd_wordfit(a):
    """Word manuscript + Word template: restyle in Word, render with LibreOffice, measure, check fidelity."""
    st = load_state()
    W, O = work_dir(), out_dir()
    root = st["root"]
    ms = st.get("manuscript") or ""
    tpls = [r for r, v in st["roles"].items() if v == "template" and r.lower().endswith((".docx", ".dotx"))]
    if not ms.lower().endswith(".docx") or not tpls:
        raise SystemExit("wordfit needs a .docx manuscript and a .docx/.dotx template; use scaffold + build (+ docx) instead")
    try:
        import fk_word
    except Exception as ex:
        raise SystemExit("python-docx not importable (%s): use scaffold + build + docx instead" % ex)
    dec = load_json(os.path.join(W, "decisions.json"), {})
    spec = dict(dec.get("spec") or {k: v["value"] for k, v in st["spec"].items()})
    name = out_name(st)
    tpl = os.path.join(root, tpls[0])
    if tpl.lower().endswith(".dotx"):
        cp = os.path.join(W, "template_from_dotx.docx")
        shutil.copy2(tpl, cp)
        tpl = cp
    outd = os.path.join(O, name + ".docx")
    src = os.path.join(root, ms)
    r = fk_word.fit(src, tpl, outd, spec.get("table_caption") or "above")
    changes, human = r["changes"], r["human"]
    pdf = None
    if which("soffice"):
        pdfdir = os.path.join(W, "word_pdf")
        os.makedirs(pdfdir, exist_ok=True)
        rc, out, sec = run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", pdfdir, outd], timeout=55)
        cand = os.path.join(pdfdir, name + ".pdf")
        if os.path.exists(cand):
            pdf = os.path.join(O, name + ".pdf")
            shutil.copy2(cand, pdf)
        else:
            human.append("LibreOffice could not render the DOCX: " + clip(out, 200))
    else:
        human.append("LibreOffice not installed: no PDF rendering of the Word file")
    import fk_pdf
    meas = fk_pdf.measure(pdf) if pdf else {"error": "no PDF"}
    items = []

    def add(key, req, got, status, how):
        items.append({"item": key, "required": req, "source": (st["spec"].get(key) or {}).get("source", "-"), "measured": got,
                      "status": status, "method": how})
    if "error" not in meas:
        if spec.get("paper"):
            want = {"A4": (210, 297), "LETTER": (215.9, 279.4)}.get(str(spec["paper"]).upper())
            pm = meas["page_mm"]
            add("paper", spec["paper"], "%s x %s mm" % tuple(pm), "pass" if want and abs(pm[0] - want[0]) < 2 and abs(pm[1] - want[1]) < 2 else "check", "PDF page box")
        tb = meas.get("text_block_mm") or {}
        for side in ("top", "left", "right"):
            k = "margin_%s_mm" % side
            if spec.get(k) is not None and side in tb:
                add(k, spec[k], tb[side], "pass" if abs(tb[side] - float(spec[k])) <= 3 else "check", "outermost text glyphs in the rendered PDF")
        if spec.get("body_font"):
            fam = str(spec["body_font"]).replace(" ", "").lower()
            used = [f["name"] for f in meas.get("fonts", [])]
            add("body_font", spec["body_font"], ", ".join(sorted(set(re.sub(r"^[A-Z]{6}\+", "", u) for u in used)))[:160],
                "pass" if any(fam in u.replace(" ", "").replace("-", "").lower() for u in used) else "FAIL", "PDF font table")
            fb = sorted(set(re.sub(r"^[A-Z]{6}\+", "", u) for u in used if "dejavu" in u.lower() and fam not in u.replace(" ", "").replace("-", "").lower()))
            if fb:
                # LibreOffice substitutes DejaVu for any font a style names that is not installed
                add("fallback_fonts", "every font in the PDF is the one the style names", "substitute font(s) in the PDF: %s" % ", ".join(fb),
                    "check", "PDF font table: DejaVu = LibreOffice substitute for a font that is not installed")
                human.append("The rendered PDF contains substitute font(s) %s: a template style (usually Title/Heading via a theme font) names a font that is not installed. "
                             "The DOCX keeps the template's font; set that style to an installed font or install it before final export." % ", ".join(fb))
        if spec.get("body_size_pt"):
            add("body_size_pt", spec["body_size_pt"], meas.get("body_size_pt"), "pass" if abs(float(meas.get("body_size_pt") or 0) - float(spec["body_size_pt"])) <= 0.4 else "FAIL", "dominant span size")
        if isinstance(spec.get("line_spacing"), (int, float)) and meas.get("pitch_over_size"):
            exp = float(spec["line_spacing"]) * 1.15
            add("line_spacing", spec["line_spacing"], "pitch %s pt = %s x size (Word multiple x ~1.15 for this font; expected %.2f)" % (meas.get("line_pitch_pt"), meas["pitch_over_size"], exp),
                "pass" if abs(meas["pitch_over_size"] - exp) <= 0.15 * exp else "check", "baseline distances")
        add("fonts_embedded", True, "all embedded" if meas.get("all_fonts_embedded") else "NOT embedded: %s" % meas.get("not_embedded"),
            "pass" if meas.get("all_fonts_embedded") else "FAIL", "PDF font dictionary")
    else:
        add("pdf", "rendered PDF", meas.get("error"), "FAIL", "-")
    c = r["counts"]
    add("heading_styles", "headings use real Heading styles", "%d headings styled (%d were bold-only pseudo-headings)" % (c["heading"], c["pseudo_heading"]),
        "pass" if c["heading"] else "check", "paragraph styles in the output DOCX")
    add("table_caption", spec.get("table_caption") or "above", "caption order OK" if r["caption_order_ok"] else "caption not adjacent",
        "pass" if r["caption_order_ok"] else "FAIL", "block order in the output DOCX")
    p0, c0, _ = fk_word.texts(src)
    p1, c1, styles = fk_word.texts(outd)
    i0, i1 = docx_inventory(src), docx_inventory(outd)
    unit_keys = ("tables", "images", "equations", "footnote_refs", "endnote_refs", "comments", "insertions", "deletions", "fields", "bookmarks")
    udiff = {k: (i0.get(k), i1.get(k)) for k in unit_keys if i0.get(k) != i1.get(k)}
    same = p0 == p1 and c0 == c1
    fid = {"paragraphs_identical": p0 == p1, "table_cells_identical": c0 == c1, "unit_count_diffs": udiff,
           "counts_source": {k: i0.get(k) for k in unit_keys}, "counts_output": {k: i1.get(k) for k in unit_keys},
           "word_ratio": 1.0 if same else None, "text_edit_count": 0 if same else sum(1 for a_, b_ in zip(p0, p1) if a_ != b_) + abs(len(p0) - len(p1))}
    add("content_fidelity", "every paragraph, cell, image, footnote, comment, revision and field kept", "paragraphs same %s, cells same %s, unit diffs %s" % (
        p0 == p1, c0 == c1, udiff or "none"), "pass" if same and not udiff else "FAIL", "python-docx text + OOXML element counts, source vs output")
    rec = {"name": name, "tex": None, "docx": outd, "pdf": pdf, "compile": {"ok": bool(pdf), "engine": "LibreOffice (DOCX)", "log": {}},
           "checklist": items, "fidelity": fid, "measure": {k: v for k, v in meas.items() if k not in ("fonts", "_text")},
           "fonts": meas.get("fonts"), "changes": changes, "human_checks": human, "src_path": src, "word": True, "time": time.time()}
    save_json(os.path.join(W, "build_record.json"), rec)
    P("WORDFIT %s -> %s | %s" % (ms, outd, json.dumps(c)))
    for i in items:
        P("  [%s] %-16s req=%s | got=%s" % (i["status"], i["item"], clip(str(i["required"]), 40), clip(str(i["measured"]), 110)))
    if human:
        P("HUMAN CHECKS: " + " | ".join(human[:6]))
    P("NEXT: notes.json + finalize. Deliverable is the DOCX (editable) + its rendered PDF.")


def cmd_measure(a):
    """Re-measure any PDF (no case state needed): python3 fmtkit.py measure file.pdf"""
    import fk_pdf
    m = fk_pdf.measure(a.pdf)
    m.pop("_text", None)
    print(json.dumps({k: v for k, v in m.items() if k != "fonts"}, ensure_ascii=False, indent=1))
    print("fonts:", ", ".join("%s%s" % (f["name"], "" if f["embedded"] else " (NOT embedded)") for f in m.get("fonts", [])))


def main():
    ap = argparse.ArgumentParser(prog="fmtkit")
    sp = ap.add_subparsers(dest="cmd")
    p = sp.add_parser("intake")
    p.add_argument("--force", action="store_true", help="overwrite decisions.json")
    sp.add_parser("scaffold")
    p = sp.add_parser("build")
    p.add_argument("--no-assemble", action="store_true", help="recompile the edited output .tex without re-assembling")
    sp.add_parser("finalize")
    sp.add_parser("docx")
    sp.add_parser("wordfit")
    p = sp.add_parser("measure")
    p.add_argument("pdf")
    a = ap.parse_args()
    if a.cmd == "intake":
        cmd_intake(a)
    elif a.cmd == "scaffold":
        cmd_scaffold(a)
    elif a.cmd == "build":
        cmd_build(a)
    elif a.cmd == "finalize":
        cmd_finalize(a)
    elif a.cmd == "docx":
        cmd_docx(a)
    elif a.cmd == "wordfit":
        cmd_wordfit(a)
    elif a.cmd == "measure":
        cmd_measure(a)
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
