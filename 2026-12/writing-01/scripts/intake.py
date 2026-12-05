#!/usr/bin/env python3
"""Step 1 of the workflow: read the case and every supplied material, build a citable material index.

    python3 /skills/weekly-skill/scripts/intake.py [path/to/case.json]

Writes (under $W01_WORK, default /app/work):
  index/materials.jsonl   one line per citable unit {id, file, loc, kind, section, text}
  index/references.json   reference list parsed from the materials {rid, num, text, doi, year, first_author, unit}
  index/facts.csv         every number/unit in the materials with its unit id and context
  index/digest.md         compact map for the agent: task requirements, units, captions, references, gaps
  index/full_material_partN.md  full text with ids, in parts of <= 7000 bytes (W01_PART_BYTES)
  plan.json               proposed plan (language, sections, length, citation style) - edit it if wrong
and an early honest /app/output/result.json (status in_progress) so a crash still leaves a valid file.
Standard library only; uses pdftotext / PyMuPDF / python-docx when present.
"""
import csv
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from xml.etree import ElementTree as ET

sys.dont_write_bytecode = True  # never leave __pycache__ in the skill directory
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402
import caseio  # noqa: E402

CAPTION_RE = re.compile(r"^\s*(?:\*\*)?(Fig(?:ure)?\.?|Table|Scheme|Supplementary (?:Fig|Table)\w*|S\d+ (?:Fig|Table)|图|表)\s*([A-Z]?\d+[a-z]?)", re.I)
REF_SECTION_RE = re.compile(r"reference|bibliograph|literature cited|参考文献|引用文献", re.I)
REF_LINE_RE = re.compile(r"^\s*\[?(\d{1,3})[\].)]?\s+\S.{15,}?(?:19|20)\d{2}", re.S)
DECL_PATTERNS = {
    "data_availability": r"data availability|data are available|数据可(得|用)性|数据获取",
    "funding": r"\bfunding\b|funded by|grant|基金|资助",
    "competing_interests": r"competing interest|conflict of interest|利益冲突",
    "author_contributions": r"author contributions|作者贡献",
    "ethics": r"ethic|institutional review|informed consent|伦理",
    "acknowledgements": r"acknowledg|致谢",
}


# ---------------------------------------------------------------- extractors for non-JSON files


def _bib_clean(v):
    v = re.sub(r"[{}]", "", v or "").strip()
    return re.sub(r"\s+", " ", v)


def _fmt_ref(key, f):
    """One reference line from bibliographic fields; absent fields are omitted, never invented."""
    parts = []
    if f.get("author"):
        parts.append(f["author"].replace(" and ", "; "))
    if f.get("title"):
        parts.append(f["title"])
    venue = f.get("journal") or f.get("booktitle") or f.get("publisher") or ""
    vol = f.get("volume", "")
    tail = "%s" % f.get("year", "")
    if vol:
        tail += ";%s" % vol + ("(%s)" % f["number"] if f.get("number") else "")
    if f.get("pages"):
        tail += ":%s" % f["pages"].replace("--", "-")
    parts.append(" ".join(x for x in (venue + ".", tail) if x.strip(". ")))
    text = ". ".join(p.rstrip(".") for p in parts if p) + "."
    if f.get("doi"):
        text += " doi:%s" % f["doi"]
    missing = [x for x in ("author", "title", "year", "volume", "pages", "doi") if not f.get(x)]
    if not (f.get("journal") or f.get("booktitle") or f.get("publisher")):
        missing.insert(0, "journal/venue")
    text += " [key: %s%s]" % (key, ("; TO CONFIRM, not in the supplied library: " + ", ".join(missing)) if missing else "")
    return {"key": key, "text": text, "missing": missing}


def bib_entries(txt):
    out = []
    for m in re.finditer(r"@(\w+)\s*\{\s*([^,\s]+)\s*,", txt):
        if m.group(1).lower() in ("comment", "string", "preamble"):
            continue
        i, depth = m.end(), 1
        while i < len(txt) and depth:
            depth += {"{": 1, "}": -1}.get(txt[i], 0)
            i += 1
        body = txt[m.end():i - 1]
        f = {}
        for fm in re.finditer(r"(\w+)\s*=\s*(\{(?:[^{}]|\{[^{}]*\})*\}|\"[^\"]*\"|[^,\n]+)", body):
            f[fm.group(1).lower()] = _bib_clean(fm.group(2).strip().strip('"'))
        f = {k: v for k, v in f.items() if v}
        out.append(_fmt_ref(m.group(2), f))
    return out


def ris_entries(txt):
    out, f, n = [], {}, 0
    tagmap = {"AU": "author", "A1": "author", "TI": "title", "T1": "title", "JO": "journal", "JF": "journal",
              "T2": "journal", "PY": "year", "Y1": "year", "VL": "volume", "IS": "number", "SP": "pages", "DO": "doi"}
    for ln in txt.splitlines():
        m = re.match(r"^([A-Z][A-Z0-9])\s+-\s?(.*)$", ln)
        if not m:
            continue
        tag, val = m.group(1), m.group(2).strip()
        if tag == "ER":
            n += 1
            out.append(_fmt_ref(f.pop("id", "ris%d" % n), f))
            f = {}
        elif tag == "ID":
            f["id"] = val
        elif tag in tagmap:
            k = tagmap[tag]
            if k == "author" and f.get(k):
                f[k] += " and " + val
            elif k == "year":
                f[k] = val[:4]
            else:
                f.setdefault(k, val)
        elif tag == "EP" and f.get("pages"):
            f["pages"] += "-" + val
    return out


def pdf_pages(path):
    pages = []
    if shutil.which("pdftotext"):
        try:
            out = subprocess.run(["pdftotext", "-layout", path, "-"], capture_output=True, timeout=120)
            txt = out.stdout.decode("utf-8", "replace")
            pages = txt.split("\f")
        except Exception:
            pages = []
    if not any(p.strip() for p in pages):
        try:
            import fitz  # PyMuPDF
            doc = fitz.open(path)
            pages = [pg.get_text() for pg in doc]
        except Exception:
            pages = []
    if not any(p.strip() for p in pages):
        try:
            from pypdf import PdfReader
            pages = [p.extract_text() or "" for p in PdfReader(path).pages]
        except Exception:
            pages = []
    return pages


def split_paras(text, min_len=40):
    blocks = re.split(r"\n\s*\n", text)
    out, buf = [], ""
    for b in blocks:
        b = re.sub(r"[ \t]+", " ", b).strip()
        if not b:
            continue
        buf = (buf + " " + b).strip() if buf else b
        if len(buf) >= min_len:
            out.append(buf)
            buf = ""
    if buf:
        out.append(buf)
    return out


def docx_paras(path):
    try:
        import docx
        d = docx.Document(path)
        res = [(p.style.name if p.style is not None else "", p.text) for p in d.paragraphs if p.text.strip()]
        for ti, t in enumerate(d.tables):
            rows = [" | ".join(c.text.strip() for c in r.cells) for r in t.rows]
            res.append(("Table", "Table %d (docx):\n" % (ti + 1) + "\n".join(rows)))
        return res
    except Exception:
        pass
    try:
        with zipfile.ZipFile(path) as z:
            xml = z.read("word/document.xml").decode("utf-8", "replace")
        paras = re.findall(r"<w:p[ >].*?</w:p>", xml, re.S)
        res = []
        for p in paras:
            t = "".join(re.findall(r"<w:t[^>]*>(.*?)</w:t>", p, re.S))
            if t.strip():
                res.append(("", t))
        return res
    except Exception:
        return []


def jats_units(path, stem):
    """JATS/NLM XML (PMC, PLOS): paragraphs by section, captions, tables, references."""
    try:
        tree = ET.parse(path)
    except Exception:
        return []
    root = tree.getroot()

    def txt(el):
        return re.sub(r"\s+", " ", "".join(el.itertext())).strip()

    units = []
    title = root.find(".//article-title")
    if title is not None:
        units.append({"kind": "title", "section": "Title", "text": txt(title)})
    ab = root.find(".//abstract")
    if ab is not None:
        for p in ab.iter("p"):
            units.append({"kind": "para", "section": "Abstract", "text": txt(p)})
    body = root.find(".//body")
    if body is not None:
        def walk(sec, name):
            for ch in sec:
                tag = ch.tag
                if tag == "sec":
                    t = ch.find("title")
                    walk(ch, (name + " > " if name else "") + (txt(t) if t is not None else ""))
                elif tag == "p":
                    units.append({"kind": "para", "section": name, "text": txt(ch)})
                elif tag in ("fig", "table-wrap"):
                    lab = ch.find("label")
                    cap = ch.find("caption")
                    s = ((txt(lab) + " ") if lab is not None else "") + (txt(cap) if cap is not None else "")
                    if tag == "table-wrap":
                        rows = []
                        for tr in ch.iter("tr"):
                            rows.append(" | ".join(txt(c) for c in tr if c.tag in ("td", "th")))
                        s += ("\n" + "\n".join(rows)) if rows else ""
                    units.append({"kind": "caption" if tag == "fig" else "table", "section": name, "text": s})
        walk(body, "")
    back = root.find(".//back")
    if back is not None:
        for sec in back.iter("sec"):
            t = sec.find("title")
            name = txt(t) if t is not None else "Back matter"
            for p in sec.findall("p"):
                units.append({"kind": "para", "section": name, "text": txt(p)})
        for i, ref in enumerate(back.iter("ref")):
            lab = ref.find("label")
            num = txt(lab) if lab is not None else str(i + 1)
            units.append({"kind": "reference", "section": "References", "text": "%s. %s" % (num, txt(ref))})
    for fn in root.iter("fn"):
        units.append({"kind": "para", "section": "Notes", "text": txt(fn)})
    return units


# ---------------------------------------------------------------- classification

def classify(text, kind, section):
    k = (kind or "").lower()
    if k == "original_draft":
        return k
    if "ref" in k and "pref" not in k:
        return "reference"
    if "table" in k or "tab" == k:
        return "table"
    if "caption" in k or "fig" in k:
        return "caption"
    if "head" in k or "title" in k:
        return "heading"
    if k in ("text", "para", "paragraph", "body", "p"):
        return "para"  # the material's own type wins over the "Fig N shows ..." heuristic
    if CAPTION_RE.match(text or ""):
        return "caption" if not re.match(r"^\s*(Table|表)", text, re.I) else "table"
    if section and REF_SECTION_RE.search(section) and REF_LINE_RE.match(text or ""):
        return "reference"
    return "para"


def parse_reference(text, idx, uid=""):
    t = C.norm_text(text).strip()
    m = re.match(r"^\s*\[?(\d{1,3})[\].)]?\s+", t)
    mu = re.search(r"(?:^|[-_])(?:R|ref|b)0*(\d{1,3})$", uid or "", re.I)
    num = int(m.group(1)) if m else (int(mu.group(1)) if mu else idx)
    doi = C.DOI_RE.search(t)
    year = re.search(r"\b(19|20)\d{2}[a-z]?\b", t)
    body = t[m.end():] if m else t
    body = re.sub(r"^%d(?=[A-Z])" % num, "", body)
    fa = re.match(r"([A-Z][A-Za-z'\-]+)", body)
    t = ("%d. " % num + body) if m else body
    return {"rid": "R%d" % num, "num": num, "text": t, "doi": doi.group(0).rstrip(".") if doi else None,
            "year": year.group(0) if year else None, "first_author": fa.group(1) if fa else None}


# ---------------------------------------------------------------- plan heuristics

SECTION_WORDS = [
    ("Title", r"\btitle\b|标题|题目"),
    ("Abstract", r"abstract|摘要"),
    ("Keywords", r"keyword|关键词"),
    ("Introduction", r"introduction|引言|前言|背景"),
    ("Methods", r"\bmethod|materials and methods|方法|实验部分"),
    ("Results", r"\bresult|结果"),
    ("Discussion", r"discussion|讨论"),
    ("Conclusions", r"conclusion|结论"),
    ("References", r"reference|参考文献"),
    ("Data availability", r"data availability|数据可(得|用)"),
]


BOILERPLATE = (r"本案例用于", r"依据论文材料撰写或改写指定章节", r"仅依据包内材料", r"输出可编辑的目标产物",
               r"不得虚构材料外事实")


def specific_instruction(text):
    """The case-specific request: the task text minus the case template's generic sentences (which say 撰写或改写
    for every case and would otherwise switch every case to revise mode)."""
    sents = [x for x in re.split(r"(?<=[。！？!?；;])\s*", text or "") if x.strip()]
    keep = [x for x in sents if not any(re.search(b, x) for b in BOILERPLATE)]
    return " ".join(keep).strip() or (text or "")


def guess_plan(case, instruction_blob):
    spec = specific_instruction(case.instruction or "")
    blob = spec + "\n" + json.dumps({k: v for k, v in case.raw.items() if k not in (
        "output_contract", "task_instruction", "evaluation", "source", "domain", "topic_title")}, ensure_ascii=False)
    plan = {"_note": "Proposed by intake.py from the case text. Correct anything wrong before drafting; "
                     "check.py and build.py read this file.",
            "mode": "draft", "language": "zh", "length": {}, "citation_style": "numeric",
            "required_sections": [], "required_files": [], "declarations": [],
            "source_attribution": True, "task_specific": spec}
    has_orig = os.path.exists(os.path.join(C.WORK, "original.md"))
    if re.search(r"润色|改写|修改|修订|校对|revis|edit|proofread|polish|rewrite", spec, re.I) and (
            has_orig or re.search(r"原稿|初稿|待修改|draft to|manuscript to|given draft|以下(文本|段落)", spec, re.I)):
        plan["mode"] = "revise"
    if re.search(r"翻译|双语|translat|bilingual", spec, re.I):
        plan["mode"] = "translate" if plan["mode"] == "draft" else plan["mode"]
    # language (from the specific request first). Mentions of the SOURCE language (an "English original" or
    # "Chinese material") say nothing about the target language: drop them before deciding.
    spec_l = re.sub(r"(英文|中文|英语)(的)?(论文)?(原文|材料|论文材料|文献|PDF|资料|摘要原文)|"
                    r"(English|Chinese)\s+(source|material|paper|original|PDF)", "", spec, flags=re.I)
    if re.search(r"中文(期刊|稿件|稿|论文|版本|版|学术|正文)|撰写中文|写成中文|译成中文|翻译成中文", spec_l) and \
            not re.search(r"英文(期刊|稿件|稿|论文|版本|版)|in English|English manuscript", spec_l, re.I):
        plan["language"] = "zh"
    elif re.search(r"英文|英语|in English|English manuscript|English version", spec_l, re.I) and \
            not re.search(r"汉字|中文稿|中文论文|用中文|中文可编辑|（中文", spec_l):
        plan["language"] = "en"
    elif re.search(r"双语|bilingual|中英", spec, re.I):
        plan["language"] = "zh+en"
    elif re.search(r"中文|汉字", spec):
        plan["language"] = "zh"
    elif not C.is_chinese(spec):
        plan["language"] = "en"
    # length: the specific request first, then the other case fields (e.g. a work order)
    pat_rng = r"(\d{2,5})\s*[-–—~～至到]\s*(\d{2,5})\s*(汉字|字|words?|词|个词)"
    m = re.search(pat_rng, spec) or re.search(pat_rng, blob)
    if m:
        plan["length"] = {"min": int(m.group(1)), "max": int(m.group(2)),
                          "unit": "cjk_chars" if m.group(3) in ("汉字", "字") else "words"}
    else:
        pat_one = r"(?:约|不超过|不少于|about|at most|at least|up to)?\s*(\d{3,5})\s*(汉字|字|words?|词)"
        m = re.search(pat_one, spec) or re.search(pat_one, blob)
        if m:
            n = int(m.group(1))
            plan["length"] = {"min": int(n * 0.8), "max": int(n * 1.2),
                              "unit": "cjk_chars" if m.group(2) in ("汉字", "字") else "words"}
    # sections: organizer list first
    secs = []

    def find_sections(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k in ("sections", "required_sections", "chapters", "structure") and isinstance(v, list):
                    for s in v:
                        if isinstance(s, dict):
                            title = s.get("title") or s.get("name") or s.get("id")
                            if title:
                                secs.append({"title": str(title), "id": s.get("id"),
                                             "minimum": s.get("minimum") or s.get("requirement")})
                        elif isinstance(s, str):
                            secs.append({"title": s})
                else:
                    find_sections(v)
        elif isinstance(o, list):
            for v in o:
                find_sections(v)
    find_sections(case.organizer)
    find_sections({k: v for k, v in case.raw.items() if k not in ("output_contract",)})
    if not secs:
        rd = re.search(r"results?\s*(and|&)\s*discussion|结果与讨论|结果和讨论", spec, re.I)
        if rd:
            secs.append({"title": "Results and Discussion" if re.search(r"[A-Za-z]", rd.group(0)) else rd.group(0)})
        for name, pat in SECTION_WORDS:
            if rd and name in ("Results", "Discussion"):
                continue
            if name == "References" and not re.search(r"参考文献(列表|表)|reference list", spec, re.I):
                continue  # "keep reference numbering" is a citation rule, not a section request
            if re.search(pat, spec, re.I):
                secs.append({"title": name})
    if not secs:
        secs = [{"title": t} for t in ("Title", "Abstract", "Introduction", "Methods", "Results",
                                         "Discussion", "Conclusions", "Data availability", "References")]
        plan["_sections_note"] = "No explicit section list found; defaulted to a full IMRaD article. Narrow it if the task asks for one chapter only."
    seen = set()
    plan["required_sections"] = [s for s in secs if not (s["title"] in seen or seen.add(s["title"]))]
    # required supporting files
    def find_files(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if re.search(r"required|deliverable|supporting|files", k, re.I) and isinstance(v, list) \
                        and all(isinstance(x, str) for x in v):
                    plan["required_files"].extend(v)
                else:
                    find_files(v)
        elif isinstance(o, list):
            for v in o:
                find_files(v)
    find_files(case.organizer)
    if re.search(r"APA|author-year|作者-年|\(Author,? \d{4}\)", blob, re.I):
        plan["citation_style"] = "author-year"
    if re.search(r"GB/T\s*7714", blob, re.I):
        plan["citation_style"] = "gbt7714-numeric"
    add_section_budgets(plan)
    return plan


BUDGET_WEIGHTS = [  # share of the body length per section kind (normalised over the sections present)
    (r"abstract|摘要", 0.09), (r"keyword|关键词", 0.0), (r"intro|引言|前言|背景", 0.16),
    (r"method|材料|方法|实验", 0.21), (r"result|结果", 0.27), (r"discussion|讨论", 0.19),
    (r"conclu|结论|总结", 0.07), (r"refer|参考文献|title|题目", 0.0),
]


def add_section_budgets(plan):
    """Per-section length budget so the draft lands inside the required range (aim 40% into the range)."""
    rng = plan.get("length") or {}
    secs = plan.get("required_sections") or []
    if not rng.get("min") or not rng.get("max") or not secs:
        return
    target = rng["min"] + 0.4 * (rng["max"] - rng["min"])
    weights = []
    for sec in secs:
        key = "%s %s" % (sec.get("id", ""), sec.get("title", ""))
        w = next((wt for pat, wt in BUDGET_WEIGHTS if re.search(pat, key, re.I)), 0.03)  # declarations etc.
        weights.append(w)
    tot = sum(weights) or 1.0
    for sec, w in zip(secs, weights):
        sec["budget"] = int(round(target * w / tot, -1)) if w else 0
    plan["length"]["target"] = int(target)


# ---------------------------------------------------------------- main


def ocr_image(path, timeout=20):
    """OCR text of an image via tesseract if installed ('' otherwise). The agent may be text-only."""
    import shutil
    import subprocess
    exe = shutil.which("tesseract")
    if not exe:
        return ""
    for langs in ("eng+chi_sim", "eng"):
        try:
            r = subprocess.run([exe, path, "stdout", "-l", langs, "--psm", "3"], capture_output=True, timeout=timeout)
        except Exception:  # noqa: BLE001
            return ""
        if r.returncode == 0:
            t = r.stdout.decode("utf-8", "replace")
            t = "\n".join(x.strip() for x in t.splitlines() if len(re.sub(r"\W", "", x)) >= 2)
            return t[:3000]
    return ""

PART_BYTES = int(os.environ.get("W01_PART_BYTES", "22000"))  # each part fits one tool result


def chunk_text(text, limit=None):
    """Split text at line boundaries into chunks of <= limit UTF-8 bytes (long lines are hard-split)."""
    limit = limit or PART_BYTES
    out, cur, size = [], [], 0
    for line in text.splitlines(keepends=True):
        while len(line.encode("utf-8")) > limit:
            cut = limit // 4  # chars; safe for 4-byte code points
            head, line = line[:cut], line[cut:]
            if cur:
                out.append("".join(cur)); cur, size = [], 0
            out.append(head)
        b = len(line.encode("utf-8"))
        if size + b > limit and cur:
            out.append("".join(cur)); cur, size = [], 0
        cur.append(line); size += b
    if cur:
        out.append("".join(cur))
    return out or [""]


def write_chunked(stem, text, note_margin=120):
    """Write index/<stem>.md, or <stem>_part1..N.md when it exceeds the chunk size. Returns the file names."""
    for old in os.listdir(C.IDX):
        if old == stem + ".md" or (old.startswith(stem + "_part") and old.endswith(".md")):
            os.remove(os.path.join(C.IDX, old))
    chunks = chunk_text(text, PART_BYTES - note_margin)
    if len(chunks) == 1:
        C.write_text(os.path.join(C.IDX, stem + ".md"), chunks[0])
        return [stem + ".md"]
    names = []
    for i, ch in enumerate(chunks, 1):
        n = "%s_part%d.md" % (stem, i)
        C.write_text(os.path.join(C.IDX, n), "<!-- %s part %d of %d -->\n%s" % (stem, i, len(chunks), ch))
        names.append(n)
    return names


def main(argv):
    C.ensure_dirs()
    case_path = argv[0] if argv else None
    try:
        case = caseio.load_case(case_path)
    except Exception as e:
        C.write_json(os.path.join(C.OUTPUT, "result.json"),
                     {"case_id": None, "status": "input_error", "error": "case.json unreadable: %s" % e})
        print("INPUT ERROR: %s" % e)
        return 2

    units, used_ids = [], set()

    n_ocr = [0]

    def add(uid, file, loc, kind, section, text, primary=True):
        text = (text or "").strip()
        if not text:
            return
        base, n = uid, 1
        while uid in used_ids:
            n += 1
            uid = "%s~%d" % (base, n)
        used_ids.add(uid)
        units.append({"id": uid, "file": file, "loc": loc, "kind": classify(text, kind, section),
                      "section": section or "", "text": text, "primary": primary})

    # 1) structured material (material.json etc.) via caseio, ids kept verbatim
    for pid in case.paragraph_order:
        p = case.paragraphs[pid]
        kind = p.get("kind")
        if re.search(r"\.(references|reference_list|bibliography|refs|citations)(\[|\.|$)", p.get("path") or "", re.I):
            kind = "reference"  # e.g. material.json {"references": [{"ref_id": "X-R01", "text": "1Author ..."}]}
        add(pid, p.get("file"), "paragraph %s" % pid + (" p.%s" % p["page"] if p.get("page") else ""),
            kind, p.get("section"), p.get("text"))
    have_structured = len(units) > 0

    # 2) other files
    extra_notes = []
    for f in case.files:
        rel, ab, typ = f["path"], f["abs"], f["type"]
        if ab == str(case.path) or typ in ("json", "jsonl") or os.path.basename(rel).lower() == "task.md":
            continue
        stem = re.sub(r"[^A-Za-z0-9]+", "", os.path.splitext(os.path.basename(rel))[0])[:16] or "F"
        if typ == "pdf":
            pages = pdf_pages(ab)
            if not any(p.strip() for p in pages):
                extra_notes.append("PDF %s: no text layer extracted (scanned?). OCR may be needed; treat its content as unavailable unless OCR succeeds." % rel)
                continue
            for pi, pg in enumerate(pages, 1):
                for k, para in enumerate(split_paras(pg), 1):
                    add("%s-p%d-%d" % (stem, pi, k), rel, "page %d para %d" % (pi, k), None, None, para,
                        primary=not have_structured)
            extra_notes.append("PDF %s: %d pages extracted%s." % (rel, len(pages), " (secondary: structured material.json is the primary id space)" if have_structured else ""))
        elif typ in ("docx", "text") and re.search(r"draft|manuscript|original|revis|初稿|原稿|草稿|待修改", rel, re.I):
            txt = "\n\n".join(t for _, t in docx_paras(ab)) if typ == "docx" else caseio.read_text(ab)
            C.write_text(os.path.join(C.WORK, "original.md"), txt)
            for k, para in enumerate(split_paras(txt, 1), 1):
                add("ORIG-%03d" % k, rel, "original draft paragraph %d" % k, "original_draft", "Original draft", para, primary=False)
            extra_notes.append("%s is the author's ORIGINAL DRAFT to revise (copied to work/original.md, units ORIG-*). It is NOT evidence: anchor revised claims to material units, not ORIG-*." % rel)
        elif typ == "docx":
            for k, (style, t) in enumerate(docx_paras(ab), 1):
                add("%s-%03d" % (stem, k), rel, "paragraph %d" % k, "heading" if style.lower().startswith("heading") else ("table" if style == "Table" else None), None, t)
        elif typ == "xml":
            ju = jats_units(ab, stem)
            for k, u in enumerate(ju, 1):
                add("%s-%03d" % (stem, k), rel, "element %d" % k, u["kind"], u["section"], u["text"], primary=not have_structured)
            if not ju:
                add(stem + "-001", rel, "whole file", None, None, re.sub(r"<[^>]+>", " ", caseio.read_text(ab))[:200000])
        elif typ in ("csv", "tsv"):
            txt = caseio.read_text(ab)
            rows = list(csv.reader(txt.splitlines(), delimiter="\t" if typ == "tsv" else ","))
            body = "\n".join(" | ".join(r) for r in rows[:400])
            add(stem + "-tab", rel, "table rows 1-%d of %d" % (min(len(rows), 400), len(rows)), "table", None,
                "Data file %s:\n%s" % (rel, body))
            if len(rows) > 400:
                extra_notes.append("%s has %d rows; only the first 400 are indexed - summarise the rest with a script, do not guess." % (rel, len(rows)))
        elif typ == "text":
            txt = caseio.read_text(ab)
            for k, para in enumerate(split_paras(txt, 1), 1):
                add("%s-%03d" % (stem, k), rel, "paragraph %d" % k, None, None, para)
        elif typ == "image":
            ocr = ocr_image(ab) if n_ocr[0] < 6 else ""
            n_ocr[0] += 1
            if ocr:
                add(stem + "-ocr", rel, "OCR of image", "image_text", "Figure image text (OCR)",
                    "OCR text of image %s (machine-read, may contain errors; use only for labels/axes, confirm values "
                    "against captions/text):\n%s" % (rel, ocr))
                extra_notes.append("Image %s: the model cannot view images; its OCR text is unit %s-ocr (verify before use). "
                                   "Describe the figure from its caption and text; list it for human confirmation." % (rel, stem))
            else:
                extra_notes.append("Image %s (%d bytes): the model cannot view images and no OCR text was obtained. Describe "
                                   "it only from its caption/text; never infer values from the file name; list it for human "
                                   "confirmation." % (rel, f["size"]))
        elif typ in ("xlsx",):
            try:
                with zipfile.ZipFile(ab) as z:
                    ss = z.read("xl/sharedStrings.xml").decode("utf-8", "replace") if "xl/sharedStrings.xml" in z.namelist() else ""
                strings = re.findall(r"<t[^>]*>(.*?)</t>", ss, re.S)
                add(stem + "-xlsx", rel, "shared strings", "table", None, "Spreadsheet %s strings: %s" % (rel, " | ".join(strings[:500])))
                extra_notes.append("%s is a spreadsheet: read numeric cells with a script (openpyxl/pandas) before quoting values." % rel)
            except Exception as e:
                extra_notes.append("%s unreadable: %s" % (rel, e))
        elif typ in ("bib", "ris"):
            entries = bib_entries(caseio.read_text(ab)) if typ == "bib" else ris_entries(caseio.read_text(ab))
            for k, e in enumerate(entries, 1):
                add("%s-%s" % (stem, re.sub(r"[^A-Za-z0-9]+", "", e["key"])[:24] or str(k)), rel,
                    "entry %d (key %s)" % (k, e["key"]), "reference", "References", "%d. %s" % (k, e["text"]))
                if e["missing"]:
                    extra_notes.append("%s entry '%s' lacks %s: flag it as incomplete; never complete it by guessing."
                                       % (rel, e["key"], ", ".join(e["missing"])))
            extra_notes.append("%s: %d bibliography entries indexed as references R1..R%d in file order (key shown in "
                               "each entry). Map any other numbering (e.g. a draft's own [n]) to these ids by content."
                               % (rel, len(entries), len(entries)))
        elif typ not in ("svg", "yaml"):
            extra_notes.append("File %s of type %s not indexed." % (rel, typ))

    # 3) case text itself is a citable source (requirements, organizer facts)
    instr_blob = json.dumps({k: v for k, v in case.raw.items() if k != "output_contract"}, ensure_ascii=False, indent=1)
    add("CASE-task", "case.json", "task_instruction", "task", "Task", case.instruction or "")
    for k, v in case.organizer.items():
        add("CASE-%s" % k, "case.json", k, "task", "Task", json.dumps(v, ensure_ascii=False, indent=1))
    src = case.source or {}
    if src:
        add("CASE-source", "case.json", "source", "task", "Task", json.dumps(src, ensure_ascii=False))

    # 4) references
    refs, seen_nums = [], set()
    ref_units = [u for u in units if u["kind"] == "reference"]
    if not ref_units:  # fallback: unit text that is a numbered reference block
        for u in units:
            if REF_SECTION_RE.search(u["section"] or "") or re.match(r"^\s*(references|参考文献)\s*$", u["text"].split("\n")[0], re.I):
                for line in u["text"].split("\n"):
                    # inside a reference section a numbered line is a reference even without a year
                    # (standards, talks, incomplete entries); elsewhere require the stricter pattern
                    if REF_LINE_RE.match(line) or re.match(r"^\s*\[?\d{1,3}[\].)]\s+\S.{8,}", line):
                        ref_units.append({"id": u["id"], "text": line, "primary": u["primary"]})
    primary_refs = [u for u in ref_units if u.get("primary", True)] or ref_units
    for i, u in enumerate(primary_refs, 1):
        r = parse_reference(u["text"], i, u["id"])
        if r["num"] in seen_nums:
            continue
        seen_nums.add(r["num"])
        r["unit"] = u["id"]
        refs.append(r)
    if src.get("doi") or src.get("title"):
        au = next((re.sub(r"^(Authors?|作者)\s*[:：]\s*", "", u["text"]) for u in units
                   if re.match(r"^(Authors?|作者)\s*[:：]", u["text"])), None)
        journal = src.get("journal") or src.get("venue")
        r0 = ". ".join(x for x in (au, src.get("title"), journal, src.get("year") and str(src.get("year")),
                                   ("doi:" + src["doi"]) if src.get("doi") else None) if x)
        refs.insert(0, {"rid": "R0", "num": 0, "text": r0,
                        "doi": src.get("doi"), "year": None, "first_author": None, "unit": "CASE-source",
                        "note": "the supplied source paper itself (from case.json source); complete authors/journal/year from the material"})

    # 5) facts inventory
    fact_rows = []
    for u in units:
        if u["kind"] in ("reference", "task"):
            continue
        t = C.norm_text(u["text"])
        for n in C.extract_numbers(t):
            ctx = t[max(0, n["start"] - 60):n["end"] + 40].replace("\n", " ")
            fact_rows.append([u["id"], n["raw"], n["unit"], ctx])

    # 6) write index
    with open(os.path.join(C.IDX, "materials.jsonl"), "w", encoding="utf-8") as f:
        for u in units:
            f.write(json.dumps(u, ensure_ascii=False) + "\n")
    C.write_json(os.path.join(C.IDX, "references.json"), refs)
    with open(os.path.join(C.IDX, "facts.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["unit_id", "number", "unit", "context"])
        w.writerows(fact_rows)

    # full material, in parts of <= PART_BYTES bytes (each part fits one tool result untruncated)
    blocks, last_sec = [], None
    for u in units:
        if (not u["primary"] and have_structured) or u["kind"] in ("reference", "task") or u["id"].startswith("CASE-"):
            continue  # references are listed in the digest; task text too
        sec = u["section"] or "-"
        head = ("\n## %s\n" % sec) if sec != last_sec else ""
        last_sec = sec
        kind = "" if u["kind"] == "para" else " (%s)" % u["kind"]
        blocks.append((u, "%s[%s]%s %s\n" % (head, u["id"], kind, re.sub(r"[ \t]+", " ", u["text"]).strip())))
    for old in os.listdir(C.IDX):
        if old.startswith("full_material_part"):
            os.remove(os.path.join(C.IDX, old))
    lim = PART_BYTES - 60
    parts, cur, size = [], [], 0
    for u, blk in blocks:
        pieces = [blk] if len(blk.encode("utf-8")) <= lim else [
            (c if i == 0 else "[%s cont.]\n%s" % (u["id"], c)) for i, c in enumerate(chunk_text(blk, lim - 40))]
        for pc in pieces:
            b = len(pc.encode("utf-8"))
            if size + b > lim and cur:
                parts.append("".join(cur)); cur, size = [], 0
            cur.append(pc); size += b
    if cur:
        parts.append("".join(cur))
    for i, p in enumerate(parts, 1):
        C.write_text(os.path.join(C.IDX, "full_material_part%d.md" % i), "<!-- part %d of %d -->\n%s" % (i, len(parts), p))

    # gaps detected mechanically
    gaps = list(extra_notes)
    for m in case.missing_refs:
        gaps.append("Case mentions file '%s' (field %s) but it is not in the input." % (m["ref"], m["field"]))
    for h in case.hash_checks:
        if h["status"] != "ok":
            gaps.append("sha256 check %s for %s." % (h["status"], h["file"]))
    gaps.extend(case.problems)
    caps = [u for u in units if u["kind"] in ("caption", "table") and u["primary"]]
    images = [f["path"] for f in case.files if f["type"] == "image"]
    fig_caps = [u for u in caps if u["kind"] == "caption"]
    if images and not fig_caps:
        gaps.append("Images supplied but no figure captions found in the material: captions must be written from the image and marked as needing author confirmation.")
    if fig_caps and not images:
        gaps.append("Figure captions exist in the text but no figure image files are supplied: describe figures only from captions/text; do not invent plotted values.")
    alltext = "\n".join(u["text"] for u in units)
    body_text = "\n".join(u["text"] for u in units if u["kind"] not in ("reference", "task", "caption", "table"))
    has_ref_units = any(u["kind"] == "reference" for u in units)
    if not has_ref_units and not refs and re.search(r"\[\d+(?:\s*[-–,]\s*\d+)*\]", body_text):
        gaps.append("The text cites numbered references like [1] but the material has NO reference list: do not cite or "
                    "reconstruct them (only R0, the source paper, if present); write a {{gap}} where a citation is needed.")
    if refs and not re.search(r"\[\d+(?:\s*[-–,]\s*\d+)*\]", body_text):
        gaps.append("The material text contains no numbered citation markers (e.g. abstract only): when you cite Rn, say "
                    "only what that reference entry itself states (title, topic) and anchor the sentence to the reference's "
                    "unit id listed below, e.g. ... [@R3] {{<unit of R3>}}. Do not attribute findings it does not state.")
    def fig_nums(text):
        out = set()
        for m in re.finditer(r"(?:\bFig(?:ure)?s?\.?|图)\s*(\d+)((?:\s*(?:,|and|&|[-–]|、|和|至)\s*\d+)*)", text):
            nums = [int(m.group(1))] + [int(x) for x in re.findall(r"\d+", m.group(2))]
            if re.search(r"[-–至]", m.group(2)) and len(nums) == 2:
                nums = list(range(nums[0], nums[1] + 1))
            out.update(n for n in nums if n < 100)
        return out
    cap_nums = set()
    for u in units:
        if u["kind"] == "caption":
            m = re.match(r"\s*(?:Fig(?:ure)?\.?|图)\s*(\d+)", u["text"])
            if m:
                cap_nums.add(int(m.group(1)))
    missing_caps = sorted(fig_nums(body_text) - cap_nums)
    if cap_nums and missing_caps:
        gaps.append("Figures cited in the text without a caption in the material: %s. Do not write captions for them "
                    "from imagination; mark them {{gap}} and list them for human confirmation." %
                    ", ".join("Fig %d" % n for n in missing_caps))
    decl_found = {k: bool(re.search(p, alltext, re.I)) for k, p in DECL_PATTERNS.items()}

    plan = guess_plan(case, instr_blob)
    plan["declarations_in_material"] = decl_found
    plan_path = os.path.join(C.WORK, "plan.json")
    if not os.path.exists(plan_path):
        C.write_json(plan_path, plan)

    # 7) digest (printed to stdout by intake itself: saves one model request) + organiser fields
    O = []  # organizer blocks + other case fields
    if case.organizer:
        O.append("# Organizer blocks (verbatim JSON)\n")
        for k, v in case.organizer.items():
            O.append("## %s\n```json\n%s\n```" % (k, json.dumps(v, ensure_ascii=False, indent=1)))
    other = {k: v for k, v in case.raw.items() if k not in ("task_instruction", "output_contract") and not k.startswith("organizer")}
    O.append("\n# Other case fields\n```json\n%s\n```" % json.dumps(other, ensure_ascii=False, indent=1))
    org_files = write_chunked("case_fields", "\n".join(O) + "\n")

    L = []
    L.append("# Intake digest, case %s (source: %s)\n" % (case.case_id, (src.get("title") or "-")[:120]))
    L.append("## Task (verbatim)\n" + (case.instruction or "(no task_instruction in case.json)"))
    L.append("\n## Plan (work/plan.json; edit only if clearly wrong)\n" + json.dumps(
        {k: plan[k] for k in ("mode", "language", "length", "required_sections", "citation_style")}, ensure_ascii=False))
    L.append("\n## Files: " + "; ".join("%s (%s, %d B)" % (f["path"], f["type"], f["size"]) for f in case.files[:30]))
    L.append("Declarations in material: " + ", ".join(k for k, v in decl_found.items() if v) or "none")
    L.append("\n## Detected gaps / anomalies (copy the relevant ones into work/notes.md)")
    for g in gaps or ["none detected mechanically"]:
        L.append("- " + g)
    L.append("\n## References in the material (%d) - cite ONLY these, as [@R<n>] (n = the source's own number)" % len(refs))
    for r in refs:
        L.append("- %s (unit %s): %s%s" % (r["rid"], r.get("unit"), (lambda s: s if len(s) <= 260 else s[:250] + " [...entry continues in the material; not truncated there]")(re.sub(r"\s+", " ", r["text"])), "" if r.get("doi") else " (no DOI)"))
    digest = "\n".join(L) + "\n"
    if len(digest.encode("utf-8")) > 20000:  # very long reference lists: keep the printed digest small
        digest = digest[:15000] + "\n... (reference list continues in index/references.md)\n"
    C.write_text(os.path.join(C.IDX, "digest.md"), digest)
    Rf = ["# Reference list parsed from the material (%d)\n" % len(refs)]
    Rf += ["- %s: %s" % (r["rid"], r["text"]) for r in refs]
    write_chunked("references", "\n".join(Rf) + "\n")
    import time as _t
    t0_path = os.path.join(C.WORK, "start_time.txt")
    if not os.path.exists(t0_path):  # first intake call = start of the run (close enough: intake is call 2-3)
        C.write_text(t0_path, "%.0f\n" % _t.time())
    C.write_json(os.path.join(C.IDX, "intake_meta.json"), {
        "case_id": case.case_id, "case_path": str(case.path), "contract_keys": case.contract_keys,
        "contract": case.contract, "source": src, "units": len(units), "refs": len(refs),
        "facts": len(fact_rows), "parts": len(parts), "gaps": gaps, "images": images})

    # 8) early result.json
    import finalize
    finalize.write_result(stage="intake")

    print("intake OK: case_id=%s units=%d refs=%d numbers=%d parts=%d gaps=%d; result.json skeleton written" % (
        case.case_id, len(units), len(refs), len(fact_rows), len(parts), len(gaps)))
    print(digest)
    to_read = ["full_material_part%d.md" % i for i in range(1, len(parts) + 1)]
    orig = os.path.join(C.WORK, "original.md")
    if os.path.exists(orig):
        with open(orig, encoding="utf-8") as f:
            to_read += write_chunked("original", f.read())
    groups, cur, size = [], [], 0  # one cat per ~22 KB so every tool result stays whole
    for n in to_read:
        b_ = os.path.getsize(os.path.join(C.IDX, n))
        if cur and size + b_ > 23000:
            groups.append(cur); cur, size = [], 0
        cur.append(n); size += b_
    if cur:
        groups.append(cur)
    total = sum(os.path.getsize(os.path.join(C.IDX, n)) for n in to_read)
    if total + len(digest.encode("utf-8")) <= 26000:  # small material: print it here, no extra request needed
        for n in to_read:
            print(C.read_text(os.path.join(C.IDX, n)))
        print("NEXT: the whole material is printed above (nothing else to read). Plan briefly, then write the draft.")
        return 0
    print("NEXT (one response, %d parallel bash call(s)): %s" % (len(groups), " ; ".join(
        "cat " + " ".join("%s/%s" % (C.IDX, n) for n in g) for g in groups)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
