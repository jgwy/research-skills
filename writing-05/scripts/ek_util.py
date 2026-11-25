"""Shared helpers: file I/O, text normalisation, number matching, paths, sentence splitting, index loading.

Part of evidence_kit (see evidence_kit.py for the command-line interface). Stdlib only."""
import datetime as _dt
import json
import os
import re
import shutil
import unicodedata

VERSION = "1.4.3"
HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_ROOT = os.path.dirname(HERE)

# ----------------------------------------------------------------------------------------------------------
# small utilities
# ----------------------------------------------------------------------------------------------------------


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
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def write_text(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


def load_json_lenient(path):
    """Load JSON written by a model: tolerate BOM, code fences, trailing commas, // comments."""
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
    lines = txt.splitlines()
    ln = first_err.lineno
    ctx = "\n".join("%5d| %s" % (i + 1, lines[i]) for i in range(max(0, ln - 3), min(len(lines), ln + 2)))
    raise ValueError("JSON parse error in %s: %s\n%s" % (path, first_err, ctx))


def elapsed_tag(p):
    try:
        t0 = json.load(open(p.meta, encoding="utf-8")).get("init_at")
        el = (_dt.datetime.now(_dt.timezone.utc) - _dt.datetime.strptime(t0, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=_dt.timezone.utc)).total_seconds()
        msg = "[t+%ds since init]" % el
        if el > 480:
            msg += " TIME: past 480 s -> finish the draft now and run build"
        elif el > 300:
            msg += " TIME: past 300 s -> stop appraising; write claims/draft now"
        return msg
    except Exception:
        return "[t+? (run init first)]"


def which(*names):
    for n in names:
        p = shutil.which(n)
        if p:
            return p
    return None


# text normalisation used for verbatim-quote matching -------------------------------------------------------
_DASHES = dict.fromkeys(map(ord, "‐‑‒–—―−﹣－"), "-")
_QUOTES = {ord("‘"): "'", ord("’"): "'", ord("‚"): "'", ord("‛"): "'",
           ord("“"): '"', ord("”"): '"', ord("„"): '"', ord("´"): "'", ord("`"): "'"}


def norm(s):
    if not s:
        return ""
    s = unicodedata.normalize("NFKC", str(s))
    s = s.replace("­", "").replace("​", "").replace("﻿", "")
    s = s.translate(_DASHES).translate(_QUOTES)
    s = s.replace("±", "+/-").replace("×", "x")
    s = re.sub(r"-\s*\n\s*", "-", s)  # line-break hyphenation keeps the hyphen (safer than joining)
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"\s*([-/(),;:%])\s*", r"\1", s)
    return s.strip().lower()


def norm_loose(s):
    """Also drops all punctuation and spaces; used as a second-chance verbatim test."""
    s = norm(s)
    s = re.sub(r"(?<=\d)\.(?=\d)", "\u2024", s)   # protect decimal points
    s = re.sub(r"-(?=\d)", "\u2212", s)             # protect minus signs
    s = re.sub(r"(\d)(?=\D|$)", "\\1\u2016", s)    # number boundary marker
    return re.sub(r"[^\w\u2024\u2212\u2016]+|_", "", s)


_NUM_RE = re.compile(r"(?<![\d.])[-+]?\d+(?:,\d{3})*(?:\.\d+)?(?:[eE][-+]?\d+)?")


def numbers_in(s):
    """Return normalised numeric tokens (strings) found in s."""
    out = []
    s = unicodedata.normalize("NFKC", s or "").translate(_DASHES)
    for m in _NUM_RE.finditer(s):
        tok = m.group(0).replace(",", "").replace(" ", "").lstrip("+")
        src = unicodedata.normalize("NFKC", s or "")
        if tok.startswith("-") and m.start() > 0 and (src[m.start() - 1].isalnum() or src[m.start() - 1] in ")%"):
            tok = tok[1:]  # ranges like 3-5, 1988-1993
        out.append(tok)
    return out


def num_equal(a, b):
    try:
        return abs(float(a) - float(b)) < 1e-9 * max(1.0, abs(float(a)))
    except ValueError:
        return a == b


_N_CUE = re.compile(r"(\bn\s*=\s*|\bN\s*=\s*)$|(例|名|只|次|个样|组|批|replicates?|samples?|specimens?|patients?|participants?)", re.I)


def is_trivial_number(tok):
    """Small integers (list numbering, 'two groups') and claim ids are not checked."""
    try:
        v = float(tok)
    except ValueError:
        return True
    return ("." not in tok) and v.is_integer() and 0 <= v <= 10


# ----------------------------------------------------------------------------------------------------------
# paths and case loading
# ----------------------------------------------------------------------------------------------------------


class Paths:
    def __init__(self, a):
        self.input = a.input or os.environ.get("EK_INPUT") or "/input"
        self.work = a.work or os.environ.get("EK_WORK") or "/app/work"
        self.out = a.out or os.environ.get("EK_OUT") or "/app/output"
        self.ev = os.path.join(self.work, "evidence")
        self.index = os.path.join(self.ev, "source_index.jsonl")
        self.sources_md = os.path.join(self.ev, "sources.md")
        self.brief = os.path.join(self.ev, "case_brief.md")
        self.meta = os.path.join(self.ev, "case_meta.json")
        self.ledger = os.path.join(self.work, "ledger.json")
        self.draft = os.path.join(self.work, "draft.md")
        self.result = os.path.join(self.out, "result.json")


def find_case_json(p):
    cands = [os.path.join(p.input, "case.json")]
    for root, _, files in os.walk(p.input):
        for f in files:
            if f == "case.json":
                cands.append(os.path.join(root, f))
    for c in cands:
        if os.path.isfile(c):
            return c
    return None


def load_index(p):
    idx = {}
    if os.path.exists(p.index):
        for line in open(p.index, encoding="utf-8"):
            if line.strip():
                b = json.loads(line)
                idx[b["id"]] = b
    return idx


def split_sentences(md):
    """Split a Markdown manuscript into (line_no, sentence) units; headings/tables/blank lines skipped."""
    units = []
    md = re.sub(r"\b(et al|e\.g|i\.e|Fig|Figs|vs|cf|approx|No|Eq|Ref|Refs|Tab|Dr|ca)\.", lambda m: m.group(1) + "\u2024", md)
    for ln, line in enumerate(md.splitlines(), 1):
        s = line.strip()
        if not s or s.startswith("#") or s.startswith("|") or s.startswith("<!--") or s.startswith("---"):
            continue
        s = re.sub(r"^([-*+]|\d+[.)])\s+", "", s)
        parts = re.split(r"(?<=[。！？!?])\s*|(?<=[.;])\s+(?=[A-Z一-鿿\[(])", s)
        buf = ""
        for part in parts:
            if not part:
                continue
            # a bare tag group following the sentence end belongs to that sentence
            if re.fullmatch(r"\s*(\[[A-Za-z]*\d+[^\]]*\]\s*)+[。.]?\s*", part) and units and not buf:
                ln0, prev = units[-1]
                units[-1] = (ln0, prev + " " + part.strip())
                continue
            buf = part.replace("\u2024", ".")
            units.append((ln, buf.strip()))
            buf = ""
    return units


TAG_RE = re.compile(r"[\[\uff3b\u3010]((?:C|c)\d+(?:\s*[,;\uff0c\u3001\-\u2013~]\s*(?:C|c)?\d+)*)[\]\uff3d\u3011]")


def tags_of(sentence):
    out = []
    for m in TAG_RE.finditer(sentence):
        grp = m.group(1)
        for a_, b_ in re.findall(r"[Cc]?(\d+)\s*[\-\u2013~]\s*[Cc]?(\d+)", grp):
            if 0 < int(b_) - int(a_) < 50:
                grp += "," + ",".join("C%d" % k for k in range(int(a_), int(b_) + 1))
        for t in re.split(r"[,;\uff0c\u3001\-\u2013~]", grp):
            t = t.strip().upper()
            if t and not t.startswith("C"):
                t = "C" + t
            if t:
                out.append(t)
    return out


PAGE_CHARS = 7000  # keep every page below 8192 chars so one tool call shows it whole
