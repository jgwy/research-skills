"""Shared helpers for the repro-verify scripts (stdlib only; optional imports are guarded)."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import time

T0 = time.time()
WORK = os.environ.get("RV_WORK", "/app/work")
OUT = os.environ.get("RV_OUT", "/app/output")

CODE_EXT = {".py": "python", ".r": "r", ".jl": "julia", ".m": "matlab", ".c": "c", ".cpp": "cpp", ".cc": "cpp",
            ".f90": "fortran", ".f": "fortran", ".sh": "shell", ".ipynb": "notebook", ".js": "javascript",
            ".java": "java", ".rs": "rust", ".go": "go"}
TEXT_EXT = {".md", ".txt", ".rst", ".tex", ".html", ".htm", ".xml", ".yaml", ".yml", ".toml", ".cfg", ".ini",
            ".bib", ".log", ".out"}
DATA_EXT = {".csv", ".tsv", ".json", ".jsonl", ".npy", ".npz", ".h5", ".hdf5", ".parquet", ".xlsx", ".xls", ".dat",
            ".mat", ".pkl", ".gz", ".arff"}
ARCHIVE_EXT = {".zip", ".tar", ".tgz", ".gz", ".bz2", ".xz"}


def elapsed():
    """Seconds since rv_prepare.py started this case (the run's clock), else since this script started."""
    t0 = T0
    try:
        with open(os.path.join(WORK, ".t0")) as f:
            t0 = float(f.read().strip())
    except (OSError, ValueError):
        pass
    used = time.time() - t0
    warn = " -> past 600 s: finish now (compare.json, finalize)" if used > 600 else ""
    return f"[case clock {used:.0f}s of 900{warn}]"


def sha256_file(path, n=16):
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for blk in iter(lambda: f.read(1 << 20), b""):
                h.update(blk)
    except OSError:
        return None
    return h.hexdigest()[:n]


def sha256_text(s, n=16):
    return hashlib.sha256((s or "").encode("utf-8", "replace")).hexdigest()[:n]


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def write_json(path, obj):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, default=str)
    os.replace(tmp, path)


def read_text(path, limit=4_000_000):
    try:
        with open(path, "rb") as f:
            raw = f.read(limit)
    except OSError:
        return ""
    for enc in ("utf-8", "gb18030", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def kind_of(path):
    low = path.lower()
    ext = os.path.splitext(low)[1]
    base = os.path.basename(low)
    if ext == ".pdf":
        return "pdf"
    if ext == ".docx":
        return "docx"
    if ext in CODE_EXT:
        return "code:" + CODE_EXT[ext]
    if base in ("makefile", "dockerfile", "requirements.txt", "environment.yml", "environment.yaml", "setup.py",
                "pyproject.toml", "setup.cfg", "license", "license.txt", "license.md", "readme", "readme.md",
                "description", "renv.lock", "pipfile", "pipfile.lock", "conda.yml"):
        return "meta"
    if ext in (".zip", ".tar", ".tgz") or low.endswith(".tar.gz"):
        return "archive"
    if ext in TEXT_EXT:
        return "text"
    if ext in DATA_EXT:
        return "data"
    if ext in (".png", ".jpg", ".jpeg", ".gif", ".svg", ".tif", ".tiff", ".bmp"):
        return "image"
    return "other"


def run_cmd(cmd, timeout=40, cwd=None, env=None, shell=False):
    try:
        p = subprocess.run(cmd, cwd=cwd, env=env, shell=shell, capture_output=True, timeout=timeout)
        return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")
    except subprocess.TimeoutExpired as e:
        out = (e.stdout or b"").decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        err = (e.stderr or b"").decode("utf-8", "replace") if isinstance(e.stderr, bytes) else (e.stderr or "")
        return "timeout", out, err
    except Exception as e:  # noqa: BLE001
        return "error", "", repr(e)


def which(name):
    return shutil.which(name)


NUM_RE = r"[-+−]?(?:\d+(?:[.,]\d+)?|\.\d+)(?:\s*(?:[eE][-+−]?\d+|[x×·]\s*10\s*\^?\s*[-+−]?\d+|[x×]\s*10[⁻⁰¹²³⁴⁵⁶⁷⁸⁹]+))?"
SUP = str.maketrans("⁻⁰¹²³⁴⁵⁶⁷⁸⁹", "-0123456789")


def parse_number(s):
    """Parse '1.2e-6', '1.2 × 10^-6', '1.2×10⁻⁶', '−3.5', '45%' -> float (percent kept as number)."""
    if s is None:
        return None
    if isinstance(s, (int, float)):
        return float(s)
    t = str(s).strip().replace("−", "-").replace(" ", "").replace(" ", "")
    t = t.translate(SUP)
    t = t.rstrip("%")
    m = re.fullmatch(r"([-+]?(?:\d+(?:\.\d+)?|\.\d+))(?:[x×·]10\^?([-+]?\d+)|[eE]([-+]?\d+))?", t)
    if not m:
        try:
            return float(t.replace(",", ""))
        except ValueError:
            return None
    ex = m.group(2) or m.group(3)
    return float(m.group(1) + ("e" + str(int(ex)) if ex is not None else ""))


def numbers_in(text):
    vals = []
    for m in re.finditer(NUM_RE, text or ""):
        v = parse_number(m.group(0))
        if v is not None:
            vals.append(v)
    return vals


def shown_tolerance(raw):
    """Half a unit of the last shown digit of a printed number (e.g. '1.23e-4' -> 5e-7)."""
    t = str(raw).replace("−", "-").translate(SUP).replace(" ", "")
    m = re.fullmatch(r"[-+]?(\d*)(?:\.(\d+))?(?:(?:[x×·]10\^?|[eE])([-+]?\d+))?%?", t)
    if not m:
        return 0.0
    dec = len(m.group(2) or "")
    ex = int(m.group(3) or 0)
    return 0.5 * 10.0 ** (-dec + ex)


def number_in_text(value, text, rel=1e-9):
    """True when `value` appears in `text` as a number (any notation; rounding to the shown digits allowed)."""
    if value is None or not text:
        return False
    try:
        value = float(value)
    except (TypeError, ValueError):
        return False
    for m in re.finditer(NUM_RE, text):
        raw = m.group(0)
        v = parse_number(raw)
        if v is None:
            continue
        if abs(v - value) <= max(rel * abs(value), shown_tolerance(raw) * 1.0000001):
            return True
    return False


def norm_ws(s):
    return re.sub(r"\s+", " ", (s or "")).strip()


def quote_in(quote, text):
    q = norm_ws(quote).replace("−", "-").lower()
    t = norm_ws(text).replace("−", "-").lower()
    if not q:
        return False
    if q in t:
        return True
    # tolerate hyphenation / ligature breaks in PDFs
    q2 = re.sub(r"[^0-9a-z一-鿿]", "", q)
    t2 = re.sub(r"[^0-9a-z一-鿿]", "", t)
    return bool(q2) and q2 in t2


def is_zh(text):
    return len(re.findall(r"[一-鿿]", text or "")) > 20
