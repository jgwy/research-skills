"""ck_util: shared helpers for citekit (paths, JSON I/O, clock, text normalisation). Stdlib only."""
import json
import os
import re
import sys
import time
import unicodedata
from pathlib import Path

VERSION = "1.6.0"
INPUT = Path(os.environ.get("CK_INPUT", "/input"))
OUT = Path(os.environ.get("CK_OUTPUT", "/app/output"))
WORK = Path(os.environ.get("CK_WORK", "/app/work")) / "ck"
DECISIONS = Path(os.environ.get("CK_WORK", "/app/work")) / "decisions.json"
T0_FILE = WORK / "t0.txt"


def ensure_dirs():
    for d in (OUT, WORK):
        d.mkdir(parents=True, exist_ok=True)
    if not T0_FILE.exists():
        T0_FILE.write_text(str(time.time()))


def elapsed():
    try:
        return int(time.time() - float(T0_FILE.read_text().strip()))
    except Exception:
        return 0


def clock(stage=""):
    t = elapsed()
    msg = "[t+%ds]" % t
    if t > 480:
        msg += " TIME: stop checking, run `build` now (a partial build beats none)."
    elif t > 330:
        msg += " time: write decisions.json now and build."
    print(msg + (" " + stage if stage else ""))


def decode_bytes(data):
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            pass
    for enc in ("utf-8-sig", "gb18030", "big5"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def read_text(path):
    return decode_bytes(Path(path).read_bytes())


def read_json(path, default=None):
    try:
        txt = read_text(path)
    except OSError:
        return default
    try:
        return json.loads(txt)
    except json.JSONDecodeError:
        pass
    cleaned = re.sub(r",(\s*[}\]])", r"\1", re.sub(r"^\s*//.*$", "", txt, flags=re.M))
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        rows = []
        for ln in txt.splitlines():
            ln = ln.strip()
            if ln:
                try:
                    rows.append(json.loads(ln))
                except json.JSONDecodeError:
                    return default
        return rows if rows else default


def write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def write_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


CJK_RE = re.compile(r"[㐀-鿿豈-﫿]")


def cjk_count(s):
    return len(CJK_RE.findall(s or ""))


def is_zh(s):
    s = s or ""
    return cjk_count(s) > max(5, 0.15 * len(re.sub(r"\s", "", s)))


def strip_accents(s):
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


STOP = set("""a an the of and or in on for to with by from at as is are was were be been this that these those its
their our we via using use used into over under between among within without than then also not no but which who
whom whose what when where how why do does did can could may might should would will shall study studies based new
de la le les des et du en""".split())


def norm_title(s):
    s = strip_accents(unicodedata.normalize("NFKC", s or "")).lower()
    s = re.sub(r"<[^>]+>", " ", s)
    s = re.sub(r"[{}\\$^_]", "", s)
    s = re.sub(r"[^\w㐀-鿿]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def tokens(s, drop_stop=True):
    toks = []
    for t in norm_title(s).split():
        if CJK_RE.search(t):
            chars = CJK_RE.findall(t)
            toks += ["".join(chars[i:i + 2]) for i in range(max(1, len(chars) - 1))]
        elif not drop_stop or (t not in STOP and len(t) > 1):
            toks.append(t)
    return toks


def jaccard(a, b):
    a, b = set(a), set(b)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def stem(t):
    for suf in ("ations", "ation", "ings", "ing", "ies", "es", "s", "ed", "al"):
        if len(t) > len(suf) + 3 and t.endswith(suf):
            return t[: -len(suf)]
    return t


def overlap_score(sentence, text):
    a = {stem(t) for t in tokens(sentence)}
    b = {stem(t) for t in tokens(text)}
    if not a or not b:
        return 0.0
    hit = sum(1 for x in b if x in a or (len(x) >= 5 and any(len(y) >= 5 and (x in y or y in x) for y in a)))
    return round(hit / min(len(a), len(b)), 2)


def norm_doi(s):
    if not s:
        return ""
    s = s.strip()
    s = re.sub(r"^(https?://)?(dx\.)?doi\.org/", "", s, flags=re.I)
    s = re.sub(r"^doi:\s*", "", s, flags=re.I)
    s = s.strip().rstrip(".,;)")
    return s.lower() if s.lower().startswith("10.") else ""


DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s\"<>，。；]+)", re.I)


def find_doi(text):
    m = DOI_RE.search(text or "")
    return norm_doi(m.group(1)) if m else ""


def truncate(s, n):
    s = s or ""
    return s if len(s) <= n else s[: n - 1] + "…"


def die(msg, code=2):
    print("ERROR: " + msg)
    sys.exit(code)
