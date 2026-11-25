"""Material extraction helpers for me_init.py: file discovery, PDF/DOCX/XLSX/text extraction, OCR, number
kinds, units and caption parsing. Imported by me_init.py; not run directly."""
import csv
import glob
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from me_common import (DEFAULT_CASE, DEFAULT_OUT, DEFAULT_WORK, detect_language, norm_text, now,  # noqa: E402,F401
                       parse_numbers, read_json, read_text, write_json, write_text)

try:
    import fitz  # PyMuPDF
except Exception:  # pragma: no cover
    fitz = None


TEXT_EXT = {".txt", ".md", ".tex", ".csv", ".tsv", ".json", ".xml", ".html", ".htm", ".rst", ".bib", ".yaml", ".yml"}
IMG_EXT = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".gif", ".webp"}

CAPTION_RE = re.compile(
    r"^\s*(?P<label>(?:Supplementary|Suppl\.?|Extended\s+Data)?\s*(?:Fig(?:ure)?s?\.?|FIGURE|FIG\.?|Table|TABLE)\s*S?\d+[A-Za-z]?"
    r"|(?:图|表|附图|附表)\s*S?\d+)",
    re.I)
SECTION_RE = re.compile(
    r"^\s*(?:\d+(?:\.\d+)*\.?\s*|[IVX]+\.\s*)?(?P<h>abstract|introduction|background|results?(?:\s+and\s+discussion)?|discussion|"
    r"conclusions?|methods?|materials\s+and\s+methods|experimental(?:\s+section)?|limitations?|references|bibliography|"
    r"acknowledg(?:e)?ments?|supplementary\s+(?:information|materials?)|"
    r"摘要|引言|结果(?:与讨论)?|讨论|结论|方法|材料与方法|参考文献|局限性?)\s*:?\s*$",
    re.I)
ERRBAR_PATTERNS = [
    ("SD", r"\b(?:s\.?d\.?|standard deviations?)\b|标准差"),
    ("SEM", r"\b(?:s\.?e\.?m\.?|s\.?e\.?|standard errors?(?: of the mean)?)\b|标准误"),
    ("95% CI", r"\b(?:95\s*%\s*(?:c\.?i\.?|confidence)|confidence intervals?)\b|置信区间"),
    ("IQR/median", r"\b(?:interquartile|iqr|median)\b|四分位|中位数"),
    ("min-max/range", r"\b(?:min(?:imum)?\s*(?:to|-)\s*max(?:imum)?|whiskers?)\b"),
]
TEST_RE = re.compile(
    r"(t[- ]?tests?|student'?s|welch|anova|kruskal|mann[- ]whitney|wilcoxon|chi[- ]?squared?|χ\s*2|fisher'?s exact|"
    r"tukey|bonferroni|holm|sidak|dunnett|benjamini|fdr|log[- ]?rank|cox|regression|pearson|spearman|"
    r"mixed[- ]effects?|linear model|glm|permutation|bootstrap|检验|方差分析|回归|相关)", re.I)
P_RE = re.compile(r"(?<![A-Za-z])[pP]\s*(?:-?\s*value)?\s*(?P<cmp>[<>=≤≥]|&lt;|&gt;)\s*(?P<val>[0-9.]+(?:\s*[x×]\s*10\s*\^?\s*[-−⁻]?[\d⁰-⁹¹²³]+|[eE][-−]?\d+)?)")
N_RE = re.compile(r"\b[nN]\s*=\s*(\d+)")
SIG_RE = re.compile(r"(\*{1,4}\s*(?:p|P)\s*[<≤]|\bn\.?s\.?\b|not significant|无显著|差异显著)")
STAT_LINE_RE = re.compile(
    r"([pP]\s*[<>=≤≥]|\b[nN]\s*=|95\s*%|\bCI\b|±|\b(?:r|R\^?2|R²|rho|OR|HR|RR|F|t|U|z|χ\s*2)\s*[\(=]|"
    r"\bSD\b|\bSEM\b|\bs\.e\.m\b|\bmean\b|\bmedian\b|\bsignifican|显著|均值|标准差)")
UNIT_RE = re.compile(r"^\s*(%|[°℃][CF]?|[a-zA-ZµμΩ][a-zA-ZµμΩ/·\-\^0-9²³]{0,11})")
REF_START_RE = re.compile(r"^\s*(?:\[(\d{1,3})\]|(\d{1,3})\.\s+(?=[A-Z一-鿿]))")


def sh(cmd, timeout=60):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout
    except Exception as e:  # noqa: BLE001
        return 1, str(e)


def discover_materials(case_path, case):
    roots = [os.path.dirname(os.path.abspath(case_path))]
    found = []
    seen = set()

    def add(p):
        p = os.path.abspath(p)
        if p in seen or not os.path.isfile(p):
            return
        seen.add(p)
        found.append(p)

    def walk_json(o):
        if isinstance(o, dict):
            for v in o.values():
                walk_json(v)
        elif isinstance(o, list):
            for v in o:
                walk_json(v)
        elif isinstance(o, str) and len(o) < 400 and ("/" in o or "." in o):
            # resolve against the case directory first; never against the cwd (it may hold unrelated files)
            bases = [""] if os.path.isabs(o) else list(roots) + ["/input", "/app/input"]
            for base in bases:
                cand = o if not base else os.path.join(base, o)
                if os.path.isfile(cand):
                    add(cand)
                    break
                if os.path.isdir(cand) and cand not in ("/", "/app"):
                    roots.append(cand)
    walk_json(case)
    for root in list(dict.fromkeys(roots + ["/input"])):
        if not os.path.isdir(root):
            continue
        n = 0
        for dp, dn, fn in os.walk(root):
            dn[:] = [d for d in dn if not d.startswith(".")]
            for f in sorted(fn):
                if f.startswith("."):
                    continue
                add(os.path.join(dp, f))
                n += 1
                if n > 300:
                    break
    return [p for p in found if os.path.abspath(p) != os.path.abspath(case_path)]


def flatten_case(o, path="$"):
    """Yield (jsonpath, text) for every string leaf of case.json (inline materials count as sources)."""
    if isinstance(o, dict):
        for k, v in o.items():
            yield from flatten_case(v, f"{path}.{k}")
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield from flatten_case(v, f"{path}[{i}]")
    elif isinstance(o, (int, float)) and not isinstance(o, bool):
        yield path, str(o)
    elif isinstance(o, str) and o.strip():
        yield path, o


# ----------------------------------------------------------------------------------------------------------- extraction
def extract_pdf(path, work, warnings):
    """Return list of (page_no, [block_text,...]) and write tables; uses fitz, else pdftotext."""
    pages = []
    tables = []
    base = os.path.splitext(os.path.basename(path))[0]
    if fitz is not None:
        try:
            doc = fitz.open(path)
            for i, page in enumerate(doc, 1):
                blocks = []
                for b in page.get_text("blocks", sort=True):
                    if len(b) >= 7 and b[6] != 0:
                        continue
                    t = b[4].strip()
                    if t:
                        blocks.append(t)
                pages.append((i, blocks))
                try:
                    ft = page.find_tables()
                    for j, tb in enumerate(ft.tables, 1):
                        rows = tb.extract()
                        if not rows or len(rows) < 2:
                            continue
                        name = f"{base}_p{i}_t{j}.csv"
                        os.makedirs(os.path.join(work, "tables"), exist_ok=True)
                        with open(os.path.join(work, "tables", name), "w", newline="", encoding="utf-8") as f:
                            w = csv.writer(f)
                            for r in rows:
                                w.writerow([("" if c is None else str(c).replace("\n", " ")) for c in r])
                        tables.append({"file": os.path.basename(path), "page": i, "csv": f"tables/{name}",
                                       "rows": len(rows), "cols": max(len(r) for r in rows),
                                       "head": [[("" if c is None else str(c))[:30] for c in r] for r in rows[:3]]})
                except Exception:  # noqa: BLE001
                    pass
            doc.close()
        except Exception as e:  # noqa: BLE001
            warnings.append(f"PyMuPDF failed on {os.path.basename(path)}: {e}")
            pages = []
    if not pages and shutil.which("pdftotext"):
        rc, out = sh(["pdftotext", "-layout", path, "-"], timeout=120)
        if rc == 0:
            for i, ptxt in enumerate(out.split("\f"), 1):
                blocks = [b.strip() for b in re.split(r"\n\s*\n", ptxt) if b.strip()]
                if blocks:
                    pages.append((i, blocks))
    total_chars = sum(len(b) for _, bl in pages for b in bl)
    if total_chars < 200:
        warnings.append(f"{os.path.basename(path)}: little or no text layer ({total_chars} chars); trying OCR.")
        ocr_pages = ocr_pdf(path, work)
        if ocr_pages:
            pages = ocr_pages
        else:
            warnings.append(f"{os.path.basename(path)}: OCR unavailable or empty; content must be confirmed by a human.")
    return pages, tables


OCR_T0 = time.time()
OCR_BUDGET_S = float(os.environ.get("RD_OCR_BUDGET", "30"))  # the agent's bash call dies at about 60 s
OCR_SKIPPED = []


def ocr_image(img):
    if not shutil.which("tesseract"):
        return ""
    left = OCR_BUDGET_S - (time.time() - OCR_T0)
    if left < 3:
        OCR_SKIPPED.append(os.path.basename(img))
        return ""
    text = ""
    for lang in ("eng+chi_sim", "eng"):
        rc, out = sh(["tesseract", img, "-", "-l", lang, "--psm", "11"], timeout=max(3, min(20, left)))
        if rc == 0 and out.strip():
            text = out
            break
    left = OCR_BUDGET_S - (time.time() - OCR_T0)
    if text and left > 4:  # second layout (block mode) so the agent never needs to re-run OCR itself
        rc, out = sh(["tesseract", img, "-", "-l", "eng", "--psm", "6"], timeout=max(3, min(15, left)))
        if rc == 0 and out.strip():
            text += "\n\n[OCR pass 2, block layout]\n\n" + out
    return text


def ocr_pdf(path, work):
    if not (shutil.which("pdftoppm") and shutil.which("tesseract")):
        return []
    d = os.path.join(work, "ocr")
    os.makedirs(d, exist_ok=True)
    base = os.path.join(d, os.path.splitext(os.path.basename(path))[0])
    sh(["pdftoppm", "-r", "150", "-l", "12", "-png", path, base], timeout=25)
    pages = []
    for i, img in enumerate(sorted(glob.glob(base + "*.png")), 1):
        txt = ocr_image(img)
        blocks = [b.strip() for b in re.split(r"\n\s*\n", txt) if b.strip()]
        pages.append((i, blocks))
    return pages


def extract_docx(path):
    try:
        with zipfile.ZipFile(path) as z:
            xml = z.read("word/document.xml").decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        return []
    paras = []
    for p in re.findall(r"<w:p[ >].*?</w:p>", xml, flags=re.S):
        t = "".join(re.findall(r"<w:t[^>]*>(.*?)</w:t>", p, flags=re.S))
        t = re.sub(r"&lt;", "<", re.sub(r"&gt;", ">", re.sub(r"&amp;", "&", t)))
        if t.strip():
            paras.append(t.strip())
    return paras


def extract_xlsx(path, work):
    """Minimal xlsx reader (shared strings + sheet values) -> csv files; returns list of (sheet, rows)."""
    out = []
    try:
        with zipfile.ZipFile(path) as z:
            ss = []
            if "xl/sharedStrings.xml" in z.namelist():
                sx = z.read("xl/sharedStrings.xml").decode("utf-8", "replace")
                for si in re.findall(r"<si>(.*?)</si>", sx, flags=re.S):
                    ss.append("".join(re.findall(r"<t[^>]*>(.*?)</t>", si, flags=re.S)))
            for name in sorted(n for n in z.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml", n)):
                x = z.read(name).decode("utf-8", "replace")
                rows = []
                for row in re.findall(r"<row[^>]*>(.*?)</row>", x, flags=re.S):
                    cells = []
                    for c in re.findall(r"<c([^>]*)>(.*?)</c>", row, flags=re.S):
                        attrs, body = c
                        v = re.search(r"<v>(.*?)</v>", body, flags=re.S)
                        val = v.group(1) if v else "".join(re.findall(r"<t[^>]*>(.*?)</t>", body, flags=re.S))
                        if 't="s"' in attrs and v:
                            try:
                                val = ss[int(val)]
                            except (ValueError, IndexError):
                                pass
                        cells.append(val)
                    rows.append(cells)
                out.append((os.path.basename(name), rows))
    except Exception:  # noqa: BLE001
        return []
    return out


def read_textfile(path):
    with open(path, "rb") as f:
        raw = f.read(5_000_000)
    for enc in ("utf-8", "gb18030", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


# ------------------------------------------------------------------------------------------------------------- analysis
def unit_after(text, end):
    m = UNIT_RE.match(text[end:end + 16].split("\n", 1)[0])
    if not m:
        return ""
    u = m.group(1)
    if u.lower() in {"and", "or", "the", "of", "in", "to", "vs", "at", "for", "with", "was", "were", "is", "a", "an"}:
        return ""
    return u


def kind_of(text, num):
    before = text[max(0, num["start"] - 14):num["start"]]
    kinds = []
    if re.search(r"[pP]\s*(?:-?\s*value)?\s*[<>=≤≥]\s*$", before):
        kinds.append("p")
    if re.search(r"\b[nN]\s*=\s*$", before):
        kinds.append("n")
    if re.search(r"±\s*$|\+/-\s*$", before):
        kinds.append("spread")
    if re.search(r"(?:95\s*%\s*)?CI[:,]?\s*\[?\(?\s*$|confidence interval[^0-9]{0,6}$|置信区间[^0-9]{0,4}$", before, re.I):
        kinds.append("ci")
    if re.search(r"\b(?:r|rho|R2|R\^2|R²|OR|HR|RR|F|t|U|z|χ\s*2|β|beta|d|g)\s*(?:\([^)]{0,12}\))?\s*=\s*$", before):
        kinds.append("stat")
    if num["pct"]:
        kinds.append("percent")
    return kinds


def caption_info(text):
    info = {"errbar": [], "tests": [], "n": [], "panels": [],
            "sig_markers": bool(SIG_RE.search(text) or P_RE.search(text) or re.search(r"\*{1,4}\s*\S{0,12}\s*[pP]\s*[<\u2264=]", text))}
    low = text.lower()
    for name, pat in ERRBAR_PATTERNS:
        if re.search(pat, low, re.I):
            info["errbar"].append(name)
    info["tests"] = sorted({m.group(0).lower() for m in TEST_RE.finditer(text)})[:8]
    info["n"] = sorted(set(N_RE.findall(text)))[:8]
    panels = re.findall(r"\(([A-Ha-h])\)|\b([A-H])[,.:)]\s", text)
    info["panels"] = sorted({(a or b).upper() for a, b in panels})
    mentions_bars = bool(re.search(r"error bars?|±|whisker|shaded|误差", text, re.I))
    info["errbar_defined"] = bool(info["errbar"])
    info["errbar_mentioned_undefined"] = mentions_bars and not info["errbar"]
    return info


def label_key(label):
    l = re.sub(r"\s+", " ", label.strip())
    l = re.sub(r"(?i)^(figure|fig\.?|figs?\.?)", "Fig", l)
    l = re.sub(r"(?i)^table", "Table", l)
    return re.sub(r"\s+", " ", l).replace("Fig ", "Fig ").strip()
