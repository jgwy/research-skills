"""Shared helpers for the methods-experiments skill (stdlib only; optional PyMuPDF).

Number parsing, language detection, JSON IO and timing. Imported by every me_*.py script.
"""
import json
import os
import re
import sys
import time

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_WORK = os.environ.get("ME_WORK", "/app/work")
DEFAULT_OUT = os.environ.get("ME_OUT", "/app/output")
DEFAULT_CASE = os.environ.get("ME_CASE", "/input/case.json")

UNI_MINUS = "−–—‐‑‒﹣－"

# A number token: optional sign, digits with thousands separators, decimals, optional exponent / x10^.
NUM_RE = re.compile(
    r"(?<![A-Za-z0-9_.])"                      # not glued to a word or another number
    r"(?P<sign>[-+−]?)"
    r"(?P<num>(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)"
    r"(?:\s*(?:[eE](?P<exp>[-+−]?\d+)|\s*[x×\*]\s*10\s*\^?\s*(?P<exp2>[-+−⁻]?[\d⁰-⁹¹²³]+)))?"
    r"(?P<pct>\s*%)?"
)

SUPERSCRIPT = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻", "0123456789-")


def now():
    return time.time()


def norm_text(s):
    """Normalise unicode minus signs and spaces so numbers parse consistently."""
    if not isinstance(s, str):
        s = str(s)
    for ch in UNI_MINUS:
        s = s.replace(ch, "-")
    return s.replace(" ", " ").replace(" ", " ").replace(" ", " ")


def decimals_of(numstr):
    numstr = numstr.replace(",", "")
    return len(numstr.split(".", 1)[1]) if "." in numstr else 0


def parse_numbers(text):
    """Yield dicts {raw, value, decimals, pct, start, end} for every number in text."""
    t = norm_text(text)
    out = []
    for m in NUM_RE.finditer(t):
        num = m.group("num")
        try:
            v = float(num.replace(",", ""))
        except ValueError:
            continue
        sign = m.group("sign")
        # A hyphen directly after a digit/letter is a range dash, not a minus sign.
        if sign == "-" and m.start() > 0 and (t[m.start() - 1].isalnum() or t[m.start() - 1] in ")]"):
            sign = ""
        if sign == "-":
            v = -v
        exp = m.group("exp") or m.group("exp2")
        if exp:
            try:
                v = v * (10 ** int(exp.translate(SUPERSCRIPT).replace("−", "-")))
            except ValueError:
                pass
        out.append({
            "raw": m.group(0).strip(),
            "value": v,
            "decimals": decimals_of(num),
            "pct": bool(m.group("pct")),
            "sci": bool(exp),
            "start": m.start(),
            "end": m.end(),
        })
    return out


def values_match(draft_val, draft_dec, src_val, rel_tol=0.0):
    """True when draft_val is src_val written at draft precision (rounding), incl. %<->fraction."""
    cands = [src_val, src_val * 100.0, src_val / 100.0, abs(src_val)]
    half = 0.5 * (10 ** (-draft_dec)) + 1e-12
    for c in cands:
        if abs(draft_val - c) <= half:
            return True
        if rel_tol and c != 0 and abs(draft_val - c) / abs(c) <= rel_tol:
            return True
    return False


CJK_RE = re.compile(r"[一-鿿]")


def cjk_ratio(text):
    if not text:
        return 0.0
    letters = sum(1 for ch in text if ch.isalpha())
    cjk = len(CJK_RE.findall(text))
    return cjk / max(1, letters)


def detect_language(text):
    return "zh" if cjk_ratio(text) > 0.15 else "en"


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def write_text(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def read_text(path, default=""):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return default


def elapsed_note(work, hint=True):
    st = read_json(os.path.join(work, "me_state.json"), {}) or {}
    t0 = st.get("t0")
    if not t0:
        return ""
    e = now() - t0
    msg = f"[elapsed {e:.0f}s since me_init]"
    if not hint:
        return msg
    if e > 500:
        msg += " TIME: >500 s. Run me_finalize.py now if you have not, then STOP (open items go in the final message)."
    elif e > 380:
        msg += " TIME: >380 s. Write the section files now (shorter is fine), then me_finalize.py in the same step."
    elif e > 220:
        msg += " TIME: >220 s. No more lookups: write elements.json / the sections next."
    return msg


def log(msg):
    print(msg, file=sys.stderr)
