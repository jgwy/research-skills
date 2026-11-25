"""Shared helpers for the research-proposal skill (stdlib only, Python >= 3.8).

Paths default to the evaluation layout (/input, /app/work, /app/output) and can be overridden with
environment variables RP_INPUT, RP_WORK, RP_OUTPUT so the same scripts run in local tests.
"""
import hashlib
import json
import os
import re
import tempfile
import unicodedata

SKILL_VERSION = "3.1.2"
SKILL_NAME = "research-proposal-planner"

INPUT_DIR = os.environ.get("RP_INPUT", "/input")
WORK_DIR = os.environ.get("RP_WORK", "/app/work")
OUTPUT_DIR = os.environ.get("RP_OUTPUT", "/app/output")
RP_DIR = os.path.join(WORK_DIR, "rp")  # all intermediate files of this skill


def ensure_dirs():
    for d in (WORK_DIR, OUTPUT_DIR, RP_DIR):
        os.makedirs(d, exist_ok=True)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def write_json(path, obj):
    """Atomic JSON write (a crash never leaves a half-written result.json)."""
    d = os.path.dirname(path) or "."
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp_", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def write_text(path, text):
    d = os.path.dirname(path) or "."
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp_")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


_WS = re.compile(r"\s+")
_DASHES = dict.fromkeys(map(ord, "‐‑‒–—―−"), "-")
_QUOTES = {ord("‘"): "'", ord("’"): "'", ord("“"): '"', ord("”"): '"',
           ord(" "): " ", ord("·"): ".", ord(" "): " ", ord(" "): " "}


def norm(s):
    """Normalisation used for verbatim-quote matching: NFKC, unified dashes/quotes, collapsed whitespace,
    case-folded, hyphenated line breaks joined."""
    if s is None:
        return ""
    s = unicodedata.normalize("NFKC", str(s))
    s = s.translate(_DASHES).translate(_QUOTES)
    s = re.sub(r"-\s*\n\s*", "", s)  # de-hyphenate PDF line breaks
    s = _WS.sub(" ", s).strip().casefold()
    return s


def norm_tight(s):
    """Whitespace-free variant (PDF extraction often inserts or drops spaces)."""
    return re.sub(r"\s+", "", norm(s))


CJK = re.compile(r"[一-鿿]")


def is_chinese(text):
    if not text:
        return False
    return len(CJK.findall(text)) >= max(5, 0.05 * len(text))


def cjk_count(text):
    return len(CJK.findall(text or ""))


NUM_RE = re.compile(r"(?<![A-Za-z0-9_.])(?<![A-Za-z]-)[-+]?\d+(?:[.,]\d+)*(?:\.\d+)?(?![A-Z](?![A-Za-z]))(?![0-9])")


def numbers_in(text):
    out = []
    for m in NUM_RE.finditer(text or ""):
        v = m.group(0).replace(",", "")
        out.append(v)
    return out


def num_variants(v):
    """Equivalent spellings of a number string ('45.0' == '45')."""
    vs = {v}
    try:
        f = float(v)
        if f == int(f):
            vs.add(str(int(f)))
        vs.add(("%g" % f))
    except ValueError:
        pass
    return vs


def load_sources():
    path = os.path.join(RP_DIR, "sources.jsonl")
    units = {}
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    u = json.loads(line)
                except ValueError:
                    continue
                units[u["id"]] = u
    return units


def find_case_path(arg=None):
    cands = [arg] if arg else []
    cands += [os.path.join(INPUT_DIR, "case.json"), "/input/case.json", os.path.join(WORK_DIR, "case.json")]
    for c in cands:
        if c and os.path.isfile(c):
            return c
    return None


def contract_dict(c):
    """output_contract as {key: description}, whatever shape the case uses (dict, list of keys, list of
    {name/key/field: ..., description: ...}, or a comma/space separated string)."""
    if isinstance(c, dict):
        return c
    out = {}
    if isinstance(c, str):
        c = [x for x in re.split(r"[,;，；\s]+", c) if x]
    if isinstance(c, list):
        for x in c:
            if isinstance(x, str) and x.strip():
                out[x.strip()] = ""
            elif isinstance(x, dict):
                k = x.get("name") or x.get("key") or x.get("field") or x.get("id")
                if k:
                    out[str(k)] = x.get("description") or x.get("desc") or x.get("type") or ""
    return out
