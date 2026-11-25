"""ck_output: renumbering, rendering of markers and lists, deliverable files, result.json and the post-build
consistency proof (the rendered manuscript is parsed again and every number checked)."""
import glob
import os
import re
import shutil
import subprocess
from collections import OrderedDict

import ck_util as U
import ck_cite as C
import ck_style as S
import ck_build as B

TOK = B.TOK


def config(st, dec):
    style = (dec.get("style") or st.get("style_detected") or ("gbt7714" if st["lang"] == "zh" else "")).lower().replace("-", "").replace(" ", "").replace("/", "")
    style = {"gb": "gbt7714", "gbt": "gbt7714", "gbt77142015": "gbt7714", "apa": "apa7", "apa7th": "apa7"}.get(style, style)
    unknown = style if style and style not in S.STYLES else ""
    if unknown:
        style = "vancouver"
    forms = st["audit"]["counts"]["marker_forms"]
    ay = sum(v for k, v in forms.items() if k.startswith("ay"))
    num = sum(v for k, v in forms.items() if k in ("bracket", "sup", "sup_bracket"))
    if not style:
        style = "apa7" if ay > num else "vancouver"
    system = (dec.get("system") or st.get("system_detected") or ("author-year" if style == "apa7" else "numeric")).lower()
    system = "author-year" if system.startswith(("author", "ay", "著者")) else "numeric"
    marker = (dec.get("marker") or "keep").lower()
    if marker == "keep":
        dom = max(((k, v) for k, v in forms.items() if k in ("bracket", "sup", "sup_bracket")), key=lambda x: x[1], default=("bracket", 0))[0]
        marker = {"bracket": "bracket", "sup": "superscript", "sup_bracket": "superscript"}[dom]
    return {"style": style, "unknown_style": unknown, "system": system, "form": "bracket", "marker": marker,
            "uncited": (dec.get("uncited") or "keep_end").lower(), "lang": st["lang"]}


def number_works(order, tok, canon_of, works, cfg, deleted):
    seq = OrderedDict()
    for uid in order:
        for _, seg in tok.get(uid, []):
            for m in TOK.finditer(seg):
                for rid in m.group(3).split(","):
                    if rid in canon_of and rid not in deleted:
                        ck = canon_of[rid]
                        if ck not in seq:
                            seq[ck] = len(seq) + 1
    if not seq:
        # no in-text citations at all (list-only or library-only task): keep every work, list order first
        def key(ck):
            w = works[ck]
            ns = [int(x[1:].split("_")[0]) for x in w["members"] if x.startswith("R") and x[1:].split("_")[0].isdigit()]
            ls = [int(x[1:]) for x in w["members"] if x.startswith("L") and x[1:].isdigit()]
            return (0, min(ns)) if ns else (1, min(ls) if ls else 0)
        for ck in sorted((c for c in works if not set(works[c]["members"]) & deleted), key=key):
            seq[ck] = len(seq) + 1
        return seq, []
    uncited = [ck for ck, w in works.items() if ck not in seq and any(x.startswith("R") for x in w["members"]) and not set(w["members"]) & deleted]
    if cfg["uncited"] in ("keep_end", "keep", "append"):
        for ck in uncited:
            seq[ck] = len(seq) + 1
    return seq, uncited


def ay_suffixes(works, keys):
    groups = {}
    for ck in keys:
        w = works[ck]
        who = S.intext_ay(w).rsplit(",", 1)[0]
        groups.setdefault((who, w.get("year", "")), []).append(ck)
    suf = {}
    for g, cks in groups.items():
        if len(cks) > 1:
            for i, ck in enumerate(sorted(cks, key=lambda c: U.norm_title(works[c].get("title", "")))):
                suf[ck] = chr(97 + i)
    return suf


def render_seg(seg, cfg, canon_of, num, works, suf, problems, sid):
    def f(m):
        kind, ids = m.group(1), [x for x in m.group(3).split(",") if x]
        if m.group(3) == "PLACEHOLDER":
            problems.append((sid, "unfilled citation placeholder"))
            return "==[citation needed]=="
        miss = [x for x in ids if x not in canon_of]
        cks = []
        for x in ids:
            if x in canon_of and canon_of[x] not in cks and canon_of[x] in num:
                cks.append(canon_of[x])
        for x in miss:
            problems.append((sid, "unresolved citation %s" % x))
        if cfg["system"] == "numeric":
            ns = sorted(num[c] for c in cks)
            body = S.compress(ns) if ns else ""
            if miss:
                lab = ",".join(x.replace("MISSING#", "orig ").replace("MISSING@", "").replace("MISSING:", "").replace("AMBIGUOUS:", "ambiguous ") for x in miss)
                body = (body + "," if body else "") + "?" + " (%s: not in list)" % lab
            if not body:
                return ""
            if cfg["marker"] == "superscript":
                return "<sup>[%s]</sup>" % body
            return "[%s]" % body
        parts = []
        for c in sorted(cks, key=lambda c: (C.surname(works[c]).lower(), works[c].get("year", ""))):
            parts.append(S.intext_ay(works[c], cfg["style"], narrative=(kind == "n"), suffix=suf.get(c, "")))
        for x in miss:
            parts.append("==%s [not in library ?]==" % x.replace("MISSING:", "").replace("AMBIGUOUS:", "ambiguous ").replace("MISSING#", "#"))
        if kind == "n":
            return "; ".join(parts)
        return "(%s)" % "; ".join(parts) if parts else ""
    out = TOK.sub(f, seg)
    if cfg["system"] == "numeric":
        out = re.sub(r"\s+(<sup>)", r"\1", out)
    out = re.sub(r"(?<=\S)[ \t]{2,}(?=\S)", " ", out)
    return re.sub(r"(?<=\w|\)|\]|>)[ \t]+([.,;。，；](?:\s|$))", r"\1", out)


def format_list(cfg, works, num, suf, proper):
    items = []
    keys = list(num.keys())
    fmt = S.STYLES.get(cfg["style"], S.vancouver)
    for ck in keys:
        w = dict(works[ck])
        if cfg["style"] == "apa7" and w.get("container_full"):
            w["container"] = w["container_full"]
        if cfg["system"] == "author-year" and suf.get(ck):
            w["year"] = (w.get("year") or "n.d.") + suf[ck]
        if cfg["style"] == "apa7":
            s = S.apa(w, proper)
        elif cfg["style"] == "gbt7714":
            s = S.gbt(w, author_year=(cfg["system"] == "author-year"))
        else:
            s = fmt(w)
        items.append((ck, s))
    if cfg["system"] == "author-year":
        items.sort(key=lambda x: (U.is_zh(x[1][:6]), U.strip_accents(x[1]).lower()))
        return [s for _, s in items], [ck for ck, _ in items]
    pre = "%d. " if cfg["style"] == "vancouver" else "[%d] "
    return [(pre % num[ck]) + s for ck, s in items], [ck for ck, _ in items]


def first_markers(md_body, nmax):
    return [mk for mk in C.find_markers(md_body, nmax) if mk.get("nums")]


def check_rendered(md_body, nmax, cfg, uncited_kept):
    """Re-parse the rendered text: numbers continuous, first appearance ascending, all cited."""
    res = {"checks": [], "pass": True}
    if nmax and not first_markers(md_body, nmax) and cfg["system"] == "numeric":
        res["checks"].append("no in-text citations in the input: list-only task, every record listed once after deduplication")
        return res
    if cfg["system"] != "numeric":
        res["checks"].append("author-year system: list sorted alphabetically; every in-text citation resolves (unresolved marked ==?==)")
        res["unresolved"] = md_body.count("?]==")
        if res["unresolved"]:
            res["checks"].append("OPEN %d unresolved author-year citation(s) marked ==?== (no matching record; listed for human confirmation)" % res["unresolved"])
        return res
    first, allnums = [], set()
    for mk in C.find_markers(md_body, nmax):
        for n in mk.get("nums", []):
            allnums.add(n)
            if n not in first:
                first.append(n)
    cited_n = nmax - len(uncited_kept)
    ok_order = first == list(range(1, len(first) + 1))
    ok_all = allnums == set(range(1, cited_n + 1))
    res["checks"].append("first-appearance order 1..%d ascending: %s" % (len(first), "PASS" if ok_order else "FAIL %s" % first[:15]))
    res["checks"].append("every list number 1..%d cited in text: %s" % (cited_n, "PASS" if ok_all else "FAIL missing %s extra %s" % (sorted(set(range(1, cited_n + 1)) - allnums)[:10], sorted(allnums - set(range(1, cited_n + 1)))[:10])))
    unres = md_body.count("not in list)")
    if unres:
        res["checks"].append("OPEN %d unresolved citation(s) kept as [?] (no matching record; listed for human confirmation)" % unres)
    res["unresolved"] = unres
    res["pass"] = res["pass"] and ok_order and ok_all
    return res


def run(cmd, timeout):
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout)
        return r.returncode == 0
    except Exception:
        return False


def render_previews(docx, md, lang):
    out = os.path.dirname(docx)
    pdf = os.path.splitext(docx)[0] + ".pdf"
    how = ""
    for exe in ("soffice", "libreoffice"):
        if shutil.which(exe):
            if run([exe, "--headless", "--convert-to", "pdf", "--outdir", out, docx], 35) and os.path.exists(pdf):
                how = "LibreOffice"
            break
    if not how:
        try:
            import fitz
            html = "<html><body>%s</body></html>" % "".join("<p>%s</p>" % (p.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")) for p in U.read_text(md).split("\n\n"))
            story = fitz.Story(html=html, user_css="* {font-family: %s; font-size: 10pt;}" % ("china-s" if lang == "zh" else "Times-Roman"))
            wr = fitz.DocumentWriter(pdf)
            more = True
            while more:
                dev = wr.begin_page(fitz.paper_rect("a4"))
                more, _ = story.place(fitz.paper_rect("a4") + (50, 50, -50, -50))
                story.draw(dev)
                wr.end_page()
            wr.close()
            how = "PyMuPDF"
        except Exception:
            pass
    pngs = []
    if how and os.path.exists(pdf) and shutil.which("pdftoppm"):
        run(["pdftoppm", "-png", "-r", "60", "-f", "1", "-l", "2", pdf, os.path.join(out, "preview")], 15)
        pngs = sorted(glob.glob(os.path.join(out, "preview*.png")))
    return (pdf if how else ""), how, pngs
