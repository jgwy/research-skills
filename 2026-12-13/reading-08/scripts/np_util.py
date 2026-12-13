"""Shared helpers for npkit: file I/O, text normalisation, numbers, paths, sentence splitting, index loading.

Part of npkit (see npkit.py for the command-line interface). Python 3 standard library only."""
import datetime as _dt
import json
import os
import re
import shutil
import unicodedata

VERSION = "1.4.1"
HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_ROOT = os.path.dirname(HERE)
PAGE_CHARS = 7000  # tool output above ~8 KB may be pruned: keep every printed page below that


def now_iso():
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_text(path, limit=None):
    with open(path, "rb") as fh:
        raw = fh.read() if limit is None else fh.read(limit)
    for enc in ("utf-8-sig", "utf-16", "gb18030", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def write_json(path, obj):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def write_text(path, text):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


def load_json_lenient(path):
    """Load JSON written by a model: tolerate BOM, code fences, trailing commas, // comments, JSON lines."""
    txt = read_text(path).strip()
    if txt.startswith("```"):
        txt = re.sub(r"^```[a-zA-Z]*\n", "", txt)
        txt = re.sub(r"\n```\s*$", "", txt)
    try:
        return json.loads(txt), None
    except json.JSONDecodeError as exc:
        first_err = exc
    fixed = re.sub(r",(\s*[}\]])", r"\1", txt)
    fixed = re.sub(r"(?m)^\s*//.*$", "", fixed)
    try:
        return json.loads(fixed), "repaired (trailing commas/comments removed)"
    except json.JSONDecodeError:
        pass
    rows = []
    try:  # one object per line
        for line in txt.splitlines():
            if line.strip():
                rows.append(json.loads(line))
        return rows, "read as one JSON object per line"
    except json.JSONDecodeError:
        pass
    lines = txt.splitlines()
    ln = first_err.lineno
    ctx = "\n".join("%5d| %s" % (i + 1, lines[i][:300]) for i in range(max(0, ln - 2), min(len(lines), ln + 1)))
    raise ValueError("JSON parse error in %s: %s\n%s\nHint: inside JSON strings write “ ” instead of ASCII double quotes."
                     % (path, first_err, ctx))


def which(*names):
    for n in names:
        p = shutil.which(n)
        if p:
            return p
    return None


_DASHES = dict.fromkeys(map(ord, "\u2010\u2011\u2012\u2013\u2014\u2015\u2212\ufe63\uff0d"), "-")
_QUOTES = {ord("\u2018"): "'", ord("\u2019"): "'", ord("\u201a"): "'", ord("\u201b"): "'",
           ord("\u201c"): '"', ord("\u201d"): '"', ord("\u201e"): '"', ord("\u00b4"): "'", ord("`"): "'"}


def norm(s):
    """Normalisation for verbatim matching: NFKC, dashes, quotes, whitespace, spacing around punctuation, case."""
    if not s:
        return ""
    s = unicodedata.normalize("NFKC", str(s))
    s = s.replace("\u00ad", "").replace("\u200b", "").replace("\ufeff", "")
    s = s.translate(_DASHES).translate(_QUOTES)
    s = s.replace("\u00b1", "+/-").replace("\u00d7", "x")
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"\s*([-/(),;:%\[\]=<>])\s*", r"\1", s)
    return s.strip().lower()


def norm_loose(s):
    """Second-chance verbatim test: drops punctuation and spaces but keeps number boundaries and signs."""
    s = norm(s)
    s = re.sub(r"(?<=\d)\.(?=\d)", "\u2024", s)
    s = re.sub(r"-(?=\d)", "\u2212", s)
    s = re.sub(r"(\d)(?=\D|$)", "\\1\u2016", s)
    return re.sub(r"[^\w\u2024\u2212\u2016]+|_", "", s)


_NUM_RE = re.compile(r"(?<![\d.])[-+]?\d+(?:,\d{3})*(?:\.\d+)?(?:[eE][-+]?\d+)?")


def numbers_in(s):
    out = []
    src = unicodedata.normalize("NFKC", s or "").translate(_DASHES)
    for m in _NUM_RE.finditer(src):
        tok = m.group(0).replace(",", "").lstrip("+")
        if tok.startswith("-") and m.start() > 0 and (src[m.start() - 1].isalnum() or src[m.start() - 1] in ")%"):
            tok = tok[1:]
        out.append(tok)
    return out


def num_equal(a, b):
    try:
        return abs(float(a) - float(b)) < 1e-9 * max(1.0, abs(float(a)))
    except ValueError:
        return a == b


def is_trivial_number(tok):
    try:
        v = float(tok)
    except ValueError:
        return True
    return ("." not in tok) and v.is_integer() and 0 <= v <= 10


_ABBR = r"\b(et al|e\.g|i\.e|Fig|Figs|vs|cf|approx|No|Eq|Eqs|Ref|Refs|Tab|Dr|ca|resp|min|max|Co|Inc|Ltd|St|sp|spp|var|cv|wt|vol)\."


def sentence_spans(text):
    """Split a source paragraph into sentences; return [(start, end)] character spans into text."""
    if not text:
        return []
    prot = re.sub(_ABBR, lambda m: m.group(0)[:-1] + "\u2024", text)
    prot = re.sub(r"(?<=\d)\.(?=\d)", "\u2024", prot)
    prot = re.sub(r"(?<=\b[A-Z])\.(?=\s?[A-Z]\.)", "\u2024", prot)  # initials like J. R.
    spans, start = [], 0
    for m in re.finditer(r"(?<=[.!?])[\"')\]]*\s+(?=[A-Z0-9\u0391-\u03a9(\[\"\u201c])|(?<=[\u3002\uff01\uff1f\uff1b])", prot):
        end = m.start() if prot[m.start() - 1:m.start()] not in "\u3002\uff01\uff1f\uff1b" else m.end()
        if end - start > 1:
            spans.append((start, end))
        start = m.end()
    if len(text) - start > 0 and text[start:].strip():
        spans.append((start, len(text)))
    out = []
    for a, b in spans:  # trim whitespace
        while a < b and text[a].isspace():
            a += 1
        while b > a and text[b - 1].isspace():
            b -= 1
        if b > a:
            out.append((a, b))
    return out


class Paths:
    def __init__(self, a):
        self.input = getattr(a, "input", None) or os.environ.get("NP_INPUT") or "/input"
        self.work = getattr(a, "work", None) or os.environ.get("NP_WORK") or "/app/work"
        self.out = getattr(a, "out", None) or os.environ.get("NP_OUT") or "/app/output"
        self.np = os.path.join(self.work, "np")
        self.index = os.path.join(self.np, "source_index.json")
        self.brief = os.path.join(self.np, "case_brief.md")
        self.meta = os.path.join(self.np, "case_meta.json")
        self.adir = os.path.join(self.work, "assertions")
        self.user_meta = os.path.join(self.work, "np_meta.json")
        self.result = os.path.join(self.out, "result.json")


def find_case_json(p):
    c = os.path.join(p.input, "case.json")
    if os.path.isfile(c):
        return c
    for root, _, files in os.walk(p.input):
        if "case.json" in files:
            return os.path.join(root, "case.json")
    return None


def load_index(p):
    if not os.path.exists(p.index):
        return {}
    blocks = json.load(open(p.index, encoding="utf-8"))
    return {b["id"]: b for b in blocks}


def elapsed(p):
    try:
        t0 = json.load(open(p.meta, encoding="utf-8")).get("init_at")
        return (_dt.datetime.now(_dt.timezone.utc) - _dt.datetime.strptime(t0, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=_dt.timezone.utc)).total_seconds()
    except Exception:
        return None


def elapsed_tag(p):
    el = elapsed(p)
    if el is None:
        return "[t+? (run init first)]"
    msg = "[t+%ds since init]" % el
    if el > 480:
        msg += " TIME: past 480 s -> stop adding assertions; run build now"
    elif el > 380:
        msg += " TIME: past 380 s -> at most one more batch, then build"
    return msg


def has_cjk(s):
    return bool(re.search(r"[\u4e00-\u9fff]", s or ""))


def slug(s, n=40):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode()
    s = re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_")
    return (s[:n] or "x")
