#!/usr/bin/env python3
"""slcore: shared helpers for the structure-logic review skill (stdlib only).

- load_manuscript(): turn /input (material.json paragraphs, PDF, DOCX, Markdown/TeX/TXT, or long inline strings in
  case.json) into an ordered list of units {pid, section, role, kind, text, sents}.
- sentence splitting, role guessing, text normalisation used by prepare.py and build.py.
"""
import json
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import caseio  # noqa: E402

WORK = Path(os.environ.get("SL_WORK", "/app/work/sl"))
OUT = Path(os.environ.get("SL_OUT", "/app/output"))

CJK = re.compile(r"[\u4e00-\u9fff]")

ROLE_PATTERNS = [
    ("references", r"^(references?|bibliography|literature cited|works cited|参考文献|引用文献)\b"),
    ("abstract", r"^(abstract|summary of the article|摘要|中文摘要|英文摘要)\b"),
    ("limitations", r"(limitation|局限|不足之处|caveat)"),
    ("conclusion", r"(conclu|结论|结语|总结|concluding|summary)"),
    ("discussion", r"(discussion|讨论|implication|future direction|展望|analysis and discussion)"),
    ("results", r"(result|finding|结果|outcome|performance|evaluation|实验结果|分析结果)"),
    ("methods", r"(method|material|experiment|procedure|protocol|design|participant|sample|data collection|"
                r"data analysis|statistic|measurement|setup|set-up|implementation|apparatus|instrument|tool|"
                r"randomi[sz]ation|blinding|ethic|inclusion|exclusion|registration|testing|方法|材料|实验|试验|"
                r"样品|数据|统计|测定|模型构建|研究设计|对象)"),
    ("related_work", r"(related work|literature review|prior work|state of the art|文献综述|研究现状|相关工作)"),
    ("introduction", r"(introduction|background|motivation|引言|前言|绪论|背景|问题提出)"),
    ("acknowledgements", r"(acknowledg|funding|author contribution|competing interest|conflict of interest|"
                         r"data availability|supporting information|致谢|基金)"),
]
BODY_ROLES = ("introduction", "related_work", "methods", "results", "discussion", "limitations", "conclusion", "other")


def norm(s):
    """Normalise text for quote matching: unify quotes/dashes/spaces, lower-case."""
    s = s.replace("\u00a0", " ").replace("\u2009", " ").replace("\u202f", " ")
    s = re.sub(r"[\u2018\u2019\u201a\u2032`]", "'", s)
    s = re.sub(r"[\u201c\u201d\u201e\u2033]", '"', s)
    s = re.sub(r"[\u2010-\u2015\u2212]", "-", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip().lower()


def guess_role(section, kind=None):
    k = (kind or "").lower()
    if "abstract" in k:
        return "abstract"
    if "caption" in k or k.startswith("fig"):
        return "figure"
    if k.startswith("table"):
        return "table"
    if "reference" in k:
        return "references"
    s = re.sub(r"^[\s\dIVXivx.、一二三四五六七八九十()（）A-H]*[.)、\s]+", "", (section or "").strip())
    s = s.lower()
    ws = s.split()
    if len(ws) > 4:  # long descriptive headings: only the first words decide
        s = " ".join(ws[:3])
    for role, pat in ROLE_PATTERNS:
        if re.search(pat, s):
            return role
    return None


ABBR = r"(?:e\.g|i\.e|et al|etc|vs|Fig|Figs|Eq|Eqs|Ref|Refs|No|Nos|approx|ca|cf|resp|Dr|Mr|Ms|Prof|St|Inc|Ltd|Co|Jr|Sr|al|min|max|Tab|Sect|Sec|Vol|pp|p|n|N)"


def split_sentences(text):
    t = re.sub(r"\s+", " ", text.strip())
    if not t:
        return []
    if len(CJK.findall(t)) > len(t) * 0.3:
        parts = re.split(r"(?<=[。！？；!?])\s*", t)
        out = []
        for p in parts:
            p = p.strip()
            if p:
                out.append(p)
        return _merge_short(out)
    # protect abbreviations and decimals
    prot = re.sub(r"\b(%s)\.(?=\s)" % ABBR, lambda m: m.group(1) + "\u0001", t)
    prot = re.sub(r"(\d)\.(\d)", "\\1\u0002\\2", prot)
    prot = re.sub(r"\b([A-Z])\.(?=\s?[A-Z]\.?)", "\\1\u0001", prot)  # initials
    parts = re.split(r"(?<=[.!?])[\"')\]]?\s+(?=[\"'(\[]?[A-Z0-9\u4e00-\u9fff])", prot)
    out = [p.replace("\u0001", ".").replace("\u0002", ".").strip() for p in parts if p.strip()]
    return _merge_short(out)


def _merge_short(sents):
    out = []
    for s in sents:
        if out and (len(s) < 12 or re.match(r"^[a-z(\[]", s)):
            out[-1] = out[-1] + " " + s
        else:
            out.append(s)
    return out


# ---------------------------------------------------------------- text-document loaders
HEAD_RE = [
    re.compile(r"^#{1,6}\s+(.+)$"),
    re.compile(r"^\\(?:sub)*section\*?\{(.+?)\}"),
    re.compile(r"^((?:\d{1,2}(?:\.\d{1,2}){0,3}\.?\s+|[IVX]+\.\s*|[一二三四五六七八九十]+、|第[一二三四五六七八九十\d]+[章节]\s*)[A-Z\u4e00-\u9fff][^,;:()（），。；]{0,70})$"),
]
KNOWN_HEAD = re.compile(r"^(abstract|introduction|background|related work|methods?|materials and methods|methodology|"
                        r"results?|results and discussion|discussion|conclusions?|limitations|references|"
                        r"acknowledg(e)?ments?|摘要|引言|前言|方法|结果|讨论|结论|参考文献|致谢)\s*:?$", re.I)


def _is_heading(line):
    s = line.strip()
    if not s or len(s) > 90:
        return None
    for rx in HEAD_RE:
        m = rx.match(s)
        if m:
            h = m.group(1).strip()
            if rx is HEAD_RE[2]:
                if s.endswith((".", "。", ",", ";", ")")) or len(h.split()) > 9:
                    return None
                body_words = re.sub(r"^[\dIVX.\s、第章节一二三四五六七八九十]+", "", h).split()
                if body_words and not CJK.search(h) and not KNOWN_HEAD.match(" ".join(body_words)):
                    long_w = [w for w in body_words if len(w) > 3]
                    caps = sum(1 for w in long_w if w[0].isupper())
                    if len(body_words) > 6 or (len(long_w) >= 3 and caps < len(long_w) * 0.5 and len(body_words) > 4):
                        return None
            return h
            if rx is HEAD_RE[2] and re.match(r"^\d+(\.\d+)?\s*(%|mm|cm|kg|g|ml|mg|s|h)\b", s):
                return None
            return h
    if KNOWN_HEAD.match(s):
        return s.rstrip(":")
    return None


def text_to_units(text, prefix="M"):
    """Segment free text into heading-aware paragraphs."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"-\n(?=[a-z])", "", text)  # de-hyphenate PDF line breaks
    lines = text.split("\n")
    units, section, buf = [], None, []
    parent = None

    def flush():
        if buf:
            para = " ".join(x.strip() for x in buf).strip()
            if para:
                units.append({"section": section, "parent": parent, "text": para})
            buf.clear()

    for li, ln in enumerate(lines):
        h = _is_heading(ln)
        if h and HEAD_RE[2].match(ln.strip()):
            nxt = next((x.strip() for x in lines[li + 1:li + 3] if x.strip()), "")
            if nxt and re.match(r"^[a-z]", nxt):
                h = None
        if h:
            flush()
            section = h
            lvl_md = re.match(r"^(#+)", ln.strip())
            if (lvl_md and len(lvl_md.group(1)) <= 2) or re.match(r"^(\d+|[IVX]+|[一二三四五六七八九十]+)[.、\s]", h) \
                    and not re.match(r"^\d+\.\d", h):
                parent = h
            continue
        if not ln.strip():
            flush()
            continue
        buf.append(ln)
        # PDF text without blank lines: a line ending a sentence followed by a short line is a paragraph end
    flush()
    # very long single "paragraphs" (PDF without blank lines): re-split at sentence-final line ends
    out = []
    for u in units:
        if len(u["text"]) > 4000:
            sents = split_sentences(u["text"])
            cur = ""
            for s in sents:
                if len(cur) + len(s) > 1500 and cur:
                    out.append({"section": u["section"], "parent": u.get("parent"), "text": cur.strip()})
                    cur = ""
                cur += " " + s
            if cur.strip():
                out.append({"section": u["section"], "parent": u.get("parent"), "text": cur.strip()})
        else:
            out.append(u)
    for i, u in enumerate(out, 1):
        u["pid"] = "%s-P%03d" % (prefix, i)
        u["kind"] = "paragraph"
    return out


def pdf_text(path):
    notes = []
    try:
        r = subprocess.run(["pdftotext", "-enc", "UTF-8", str(path), "-"], capture_output=True, timeout=50)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.decode("utf-8", "replace"), "pdftotext"
        notes.append("pdftotext rc=%s" % r.returncode)
    except Exception as e:  # tool missing
        notes.append("pdftotext unavailable: %s" % e)
    try:
        import fitz  # PyMuPDF
        doc = fitz.open(str(path))
        return "\n\n".join(p.get_text() for p in doc), "pymupdf"
    except Exception as e:
        notes.append("pymupdf failed: %s" % e)
    try:
        import pdfplumber
        with pdfplumber.open(str(path)) as pdf:
            return "\n\n".join((p.extract_text() or "") for p in pdf.pages), "pdfplumber"
    except Exception as e:
        notes.append("pdfplumber failed: %s" % e)
    return "", "; ".join(notes)


def docx_units(path, prefix="M"):
    z = zipfile.ZipFile(path)
    xml = z.read("word/document.xml").decode("utf-8", "replace")
    units, section = [], None
    for p in re.findall(r"<w:p[ >].*?</w:p>", xml, flags=re.S):
        style = re.search(r'<w:pStyle w:val="([^"]+)"', p)
        txt = "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", p))
        txt = txt.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"')
        if not txt.strip():
            continue
        st = style.group(1).lower() if style else ""
        if "heading" in st or st.startswith("title") or re.match(r"^\d$", st) or _is_heading(txt):
            section = txt.strip()
            continue
        units.append({"section": section, "text": txt.strip(), "kind": "paragraph"})
    for i, u in enumerate(units, 1):
        u["pid"] = "%s-P%03d" % (prefix, i)
    return units


SKIP_KEYS = {"task_instruction", "instruction", "output_contract", "evaluation", "case_id", "topic_id",
             "topic_title", "domain", "difficulty", "material_version", "case_input_version", "adaptation_flags",
             "source", "supplied_files"}


def load_manuscript(case):
    """Return (units, info). units: ordered list with pid/section/kind/text; info: provenance + problems."""
    info = {"sources": [], "problems": list(case.problems), "references": []}
    units = []
    # 1) segmented material (material.json and other JSON)
    for pid in case.paragraph_order:
        p = case.paragraphs[pid]
        if p.get("path", "").startswith("root.references") or re.search(r"\breferences?\b", p.get("path", "")):
            info["references"].append({"id": pid, "text": p["text"][:300]})
            continue
        units.append({"pid": pid, "section": p.get("section"), "kind": p.get("kind") or "paragraph",
                      "text": p["text"], "file": p.get("file")})
    if units:
        info["sources"].append("segmented JSON material (%d units)" % len(units))
    # the case.json itself contributes paragraphs through caseio only if it is not case.json; long inline strings:
    if not units:
        inline = []
        for path, s in caseio.iter_strings(case.raw):
            if path and path[0] in SKIP_KEYS:
                continue
            if len(s) > 400:
                inline.append((".".join(path), s))
        for key, s in inline:
            us = text_to_units(s, prefix="M")
            for u in us:
                u["file"] = "case.json:" + key
            units.extend(us)
            info["sources"].append("inline text in case.json field %s" % key)
    # 2) documents
    if not units:
        refd = {Path(r).name for _, r in caseio.referenced_paths(case.raw)}
        docs = [f for f in case.files if f["type"] in ("pdf", "docx", "text") or
                Path(f["abs"]).suffix.lower() in (".tex", ".md", ".txt")]
        docs = [f for f in docs if Path(f["abs"]).name not in ("case.json", "task.md")
                and not Path(f["abs"]).name.lower().startswith(("organizer", "readme", "review"))]
        if any(Path(f["abs"]).name in refd for f in docs):
            docs = [f for f in docs if Path(f["abs"]).name in refd]
        for f in docs:
            t, path = f["type"], Path(f["abs"])
            us = []
            if t == "pdf":
                txt, how = pdf_text(path)
                if not txt.strip():
                    info["problems"].append("PDF %s yielded no text (%s); scanned PDF? OCR not attempted" % (f["path"], how))
                    continue
                us = text_to_units(txt, prefix="M")
                info["sources"].append("PDF %s via %s" % (f["path"], how))
            elif t == "docx":
                try:
                    us = docx_units(path)
                    info["sources"].append("DOCX %s" % f["path"])
                except Exception as e:
                    info["problems"].append("cannot read DOCX %s: %s" % (f["path"], e))
            elif t == "text" or path.suffix.lower() in (".tex", ".md", ".txt"):
                txt = caseio.read_text(path)
                if path.suffix.lower() == ".tex":
                    txt = re.sub(r"(?m)^%.*$", "", txt)
                    txt = re.sub(r"\\(begin|end)\{(document|abstract)\}", "", txt)
                us = text_to_units(txt, prefix="M")
                info["sources"].append("text file %s" % f["path"])
            for u in us:
                u["file"] = f["path"]
            if us:
                # keep pids unique across files
                base = len(units)
                for i, u in enumerate(us, 1):
                    u["pid"] = "M-P%03d" % (base + i)
                units.extend(us)
    # 3) split off reference lists that came in as body units (heading or a run of citation-like units)
    REFLIKE = re.compile(r"^\s*(\[\d{1,3}\]|\d{1,3}\.)\s+\S.*((19|20)\d\d|doi|et al)", re.I)
    run = 0
    for i, u in enumerate(units):
        run = run + 1 if REFLIKE.match(u["text"]) and len(u["text"]) < 700 else 0
        if run >= 3 and i > len(units) * 0.5:
            start = i - 2
            for v in units[start:]:
                v["kind"] = "reference"
            break
    body, in_refs = [], False
    for u in units:
        role = guess_role(u.get("section"), u.get("kind"))
        if role == "references":
            in_refs = True
        elif role and role != "references" and in_refs and role not in ("acknowledgements",):
            in_refs = False
        if in_refs or role == "references":
            info["references"].append({"id": u["pid"], "text": u["text"][:300]})
            continue
        body.append(u)
    # 4) roles (parent heading, then numbered parent, then inherit from the previous unit)
    prev = None
    top_roles = {}
    for u in body:
        m = re.match(r"^\s*(\d+)\s*\.?\s+\D", u.get("section") or "")
        if m:
            rr = guess_role(u["section"], u.get("kind"))
            if rr:
                top_roles.setdefault(m.group(1), rr)
    for i, u in enumerate(body):
        r = guess_role(u.get("section"), u.get("kind"))
        if r is None and u.get("parent") and u.get("parent") != u.get("section"):
            r = guess_role(u.get("parent"))
        if r is None and u.get("section"):
            m = re.match(r"^\s*(\d+)\.\d", u["section"])
            if m and m.group(1) in top_roles:
                r = top_roles[m.group(1)]
        u["role_src"] = "heading" if r else "inherited"
        if r in (None,):
            if i == 0 and not u.get("section"):
                r = "abstract" if len(body) > 3 and re.match(r"^(abstract|摘要|background:)", u["text"].strip(), re.I) else (prev or "other")
            else:
                r = prev or "other"
        u["role"] = r
        if r not in ("figure", "table"):
            prev = r if r != "abstract" else "introduction" if prev is None else prev
        k = (u.get("kind") or "").lower()
        if r in ("figure", "table") or "table" in k:
            u["sents"] = [u["text"]]
        else:
            u["sents"] = split_sentences(u["text"]) or [u["text"]]
    if not body:
        info["problems"].append("no manuscript text found in /input")
    return body, info


def unit_index(units):
    idx = {}
    for u in units:
        idx[u["pid"]] = u["text"]
        for j, s in enumerate(u["sents"], 1):
            idx["%s.s%d" % (u["pid"], j)] = s
    return idx


def is_zh(text):
    return len(CJK.findall(text or "")) > 20


def dump_json(path, obj):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
