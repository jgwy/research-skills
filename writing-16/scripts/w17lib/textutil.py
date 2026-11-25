"""Text helpers shared by the w17 scripts (stdlib only)."""
import json
import os
import re
import tempfile

CJK = re.compile(r"[㐀-䶿一-鿿豈-﫿]")

# Number with optional unit. Captures values like 62%, 8.3, 1,200, 3.5e-3, ±0.2, 25 MPa.
NUM = re.compile(
    r"(?<![A-Za-z0-9_.\-])([-−±]?\d+(?:,\d{3})*(?:\.\d+)?(?:[eE][-+]?\d+)?)"
    r"(\s?(?:%|％|wt%|vol%|MPa|GPa|kPa|Pa|N·m|N-m|Nm|N|kN|mm|cm|nm|μm|um|m|kg|mg|g|°C|K|h|min|s|ms|Hz|kHz|MHz|"
    r"mL|ml|L|mol|mM|μM|nM|fold|x|倍|万|亿|千|百万|公斤|克|毫米|厘米|米|小时|分钟|秒|天|年|个|样|例|名|人|次|组|项|度))?(?![A-Za-z])"
)

CN_MULT = {"万": 1e4, "亿": 1e8, "千": 1e3, "百万": 1e6}

TAG = re.compile(r"\[\[([^\[\]]+?)\]\]")


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def write_json(path, obj):
    """Atomic JSON write so a crash never leaves a half-written result.json."""
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def write_text(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def norm_space(s):
    return re.sub(r"\s+", " ", s or "").strip()


def split_sentences(text):
    """Split English or Chinese text into sentences, keeping inline [[tags]] with their sentence."""
    text = text.replace("\n", " ")
    parts = re.split(r"(?<=[。！？!?])\s*|(?<=[.])\s+(?=[A-Z一-鿿(\[])", text)
    out, buf = [], ""
    for p in parts:
        if not p:
            continue
        # a tag that got separated from its sentence is glued back
        if TAG.fullmatch(p.strip()) and out:
            out[-1] += " " + p.strip()
            continue
        buf = p.strip()
        if buf:
            out.append(buf)
    # move leading tags to the previous sentence ("... sentence. [[P1]] Next" case)
    fixed = []
    for s in out:
        m = re.match(r"^((?:\[\[[^\]]+\]\]\s*)+)(.*)$", s)
        if m and fixed:
            fixed[-1] += " " + m.group(1).strip()
            s = m.group(2).strip()
            if not s:
                continue
        fixed.append(s)
    return fixed


def to_float(tok):
    t = tok.replace(",", "").replace("−", "-").replace("±", "")
    try:
        return float(t)
    except ValueError:
        return None


def numbers_in(text):
    """Return [(value, raw, unit)] for numbers in text; Chinese multipliers applied."""
    res = []
    text = re.sub(r"(\d)\s*(?:多|余)\s*(万|亿|千)", r"\1\2", text or "")  # "50多万" -> "50万" (approximate count)
    for m in NUM.finditer(text):
        raw, unit = m.group(1), (m.group(2) or "").strip()
        v = to_float(raw)
        if v is None:
            continue
        if unit in CN_MULT:
            v = v * CN_MULT[unit]
        res.append((v, raw, unit))
    return res


def count_length(text):
    """Character/word counts used for length limits. Markdown markup and tags excluded."""
    t = TAG.sub("", text)
    t = re.sub(r"[#>*`_|\-]{1,}", " ", t)
    han = len(CJK.findall(t))
    nonspace = len(re.sub(r"\s", "", t))
    words = len(re.findall(r"[A-Za-z][A-Za-z'\-]*", t))
    return {"han_chars": han, "nonspace_chars": nonspace, "latin_words": words}


def is_cjk_text(text):
    t = text or ""
    return len(CJK.findall(t)) > 0.2 * max(1, len(re.sub(r"\s", "", t)))


def split_heading_blocks(md):
    """Put every Markdown heading line in its own block (blank line before and after), so that text written
    directly under a heading is audited, linked and quoted as a paragraph, not as part of the heading."""
    out = []
    for line in (md or "").split("\n"):
        if re.match(r"^\s{0,3}#{1,6}\s", line):
            if out and out[-1].strip():
                out.append("")
            out.append(line)
            out.append("")
        else:
            if line.strip() == "" and out and out[-1] == "":
                continue
            out.append(line)
    return "\n".join(out)
