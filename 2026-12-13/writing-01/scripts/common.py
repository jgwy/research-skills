"""Shared helpers for the evidence-locked academic writing skill.

Paths default to the evaluation layout and can be overridden with environment variables:
  W01_INPUT  (default /input)       case.json and supplied materials
  W01_WORK   (default /app/work)    scratch: index, plan, draft sections, reports
  W01_OUTPUT (default /app/output)  final deliverables and result.json
Only the Python standard library is required.
"""
import json
import os
import re
import unicodedata

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL_VERSION = "2.0.0"

INPUT = os.environ.get("W01_INPUT", "/input")
WORK = os.environ.get("W01_WORK", "/app/work")
OUTPUT = os.environ.get("W01_OUTPUT", "/app/output")

IDX = os.path.join(WORK, "index")
DRAFT_DIR = os.path.join(WORK, "draft")


def ensure_dirs():
    for d in (WORK, IDX, DRAFT_DIR, OUTPUT):
        os.makedirs(d, exist_ok=True)


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def write_json(path, obj, compact=False):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        if compact:  # one record per line: large tables stay small and still diff well
            if isinstance(obj, list):
                f.write("[\n" + ",\n".join(json.dumps(x, ensure_ascii=False) for x in obj) + "\n]\n")
            else:
                json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
        else:
            json.dump(obj, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def write_text(path, text):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def read_text(path, default=""):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except Exception:
        return default


def load_units():
    """Materials index: list of dicts {id, file, loc, kind, section, text}."""
    units = []
    p = os.path.join(IDX, "materials.jsonl")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    units.append(json.loads(line))
    return units


def load_refs():
    return read_json(os.path.join(IDX, "references.json"), []) or []


def load_plan():
    return read_json(os.path.join(WORK, "plan.json"), {}) or {}


# ---------------------------------------------------------------- text normalisation

DASHES = "‒–—−﹣－"


def norm_text(s):
    s = unicodedata.normalize("NFKC", s or "")
    for d in DASHES:
        s = s.replace(d, "-")
    s = s.replace(" ", " ").replace(" ", " ").replace(" ", " ")
    return s


def cjk_count(s):
    return sum(1 for ch in s if "一" <= ch <= "鿿")


def word_count(s):
    """Words as a word processor counts them: letter and number tokens (7.15, 20, ABC:XYZ, ab12:0) all count."""
    return len(re.findall(r"[A-Za-z0-9]+(?:[-'.,:/][A-Za-z0-9]+)*", s))


def is_chinese(s):
    return cjk_count(s) > max(20, word_count(s) * 0.5)


# ---------------------------------------------------------------- numbers

# A number token: optional sign, digits with optional thousands separators, optional decimals,
# optional scientific exponent. Ranges like 10-20 are split by the caller.
NUM_RE = re.compile(
    r"(?<![A-Za-z0-9_.])([-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][-+]?\d+)?)"
    r"(\s?(?:×|x|\*)\s?10(?:\^|\*\*)\s?[-+]?\d+)?"
    r"\s?(%|‰|°C|°|[µμu]m|nm|mm|cm|m|km|kg|mg|µg|μg|ng|g|MPa|GPa|kPa|Pa|N|kN|J|kJ|W|kW|V|mV|A|mA|Hz|kHz|MHz|"
    r"s|ms|min|h|d|K|mol|mmol|µmol|μmol|M|mM|µM|μM|nM|L|mL|µL|μL|wt%|vol%|rpm|dB|eV|keV|MeV|ppm|ppb)?"
    r"(?(3)(?![A-Za-z])|(?![A-Za-z0-9]|\.\d))"  # a unit may carry an exponent digit (3.8mg/m2, 6.7kg/m3)
)

# NFKC turns the micro sign (U+00B5) into Greek mu (U+03BC): canonical units use Greek mu.
UNIT_ALIASES = {"µm": "μm", "um": "μm", "µg": "μg", "µmol": "μmol", "µM": "μM", "µL": "μL"}

# Tokens that look like numbers but are structure, not facts.
STRUCT_PREFIX = re.compile(
    r"(?:\b(?:Fig\.?|Figure|Figs\.?|Table|Tab\.?|Eq\.?|Equation|Section|Sec\.?|Ref\.?|Refs\.?|Step|Chapter|Appendix)|"
    r"图|表|式|第|步骤|附录)\s?$",
    re.I,
)


def canon_number(tok):
    t = tok.replace(",", "").lstrip("+")
    try:
        v = float(t)
    except ValueError:
        return None
    return v


def decimals_of(tok):
    t = tok.replace(",", "")
    if "e" in t.lower():
        return None
    return len(t.split(".")[1]) if "." in t else 0


def extract_numbers(text, skip_structural=True):
    """Return list of dicts {raw, value, unit, decimals, start, end}."""
    text = norm_text(text)
    # "6.2x 14.5 x120.8mm": a dimension 'x' glued to a number hides it from NUM_RE; same-length swap keeps offsets
    text = re.sub(r"(?<=\d)x(?=[\s\d])|(?<=\s)x(?=\d)", "\u00d7", text)
    out = []
    for m in NUM_RE.finditer(text):
        raw = m.group(1)
        start, end = m.span()
        before = text[max(0, start - 12):start]
        if skip_structural and STRUCT_PREFIX.search(before):
            continue
        # citation brackets [3] or [3,4] or [3-5]
        if skip_structural and re.search(r"\[[\d,\s\-–]*$", before) and re.match(r"[\d,\s\-–]*\]", text[start:start + 12]):
            continue
        val = canon_number(raw)
        if val is None:
            continue
        exp = m.group(2)
        if exp:
            e = re.search(r"([-+]?\d+)\s*$", exp)
            if e:
                val = val * (10 ** int(e.group(1)))
        unit = m.group(3) or ""
        unit = UNIT_ALIASES.get(unit, unit)
        # treat a leading minus following a digit-range as a range separator, not a sign
        if raw.startswith("-") and start > 0 and text[start - 1].isdigit():
            raw = raw[1:]
            val = abs(val)
        out.append({"raw": raw, "value": val, "unit": unit, "decimals": decimals_of(raw),
                    "start": start, "end": end})
    return out


def number_matches(num, src_nums):
    """Compare one draft number to a list of source numbers.
    Returns ('exact'|'rounded'|'scaled'|None, src_num)."""
    v = num["value"]
    for s in src_nums:
        if s["value"] == v or (v != 0 and abs(s["value"] - v) <= 1e-9 * abs(v)):
            return "exact", s
    if num["decimals"] is not None:
        for s in src_nums:
            if s["decimals"] is not None and s["decimals"] > num["decimals"]:
                if round(s["value"], num["decimals"]) == round(v, num["decimals"]):
                    return "rounded", s
    for s in src_nums:  # percent <-> fraction, sign-insensitive
        if v != 0 and (abs(s["value"] * 100 - v) < 1e-9 * abs(v) or abs(abs(s["value"]) - abs(v)) < 1e-12):
            return "scaled", s
    return None, None


# ---------------------------------------------------------------- citations in source text

SRC_CIT_RE = re.compile(r"\[(\d+(?:\s*[-–,]\s*\d+)*)\]")


def source_citation_numbers(text):
    """Numbers cited in a source paragraph: [3], [3,4], [5-7]."""
    nums = set()
    for m in SRC_CIT_RE.finditer(norm_text(text)):
        for part in m.group(1).split(","):
            part = part.strip()
            if "-" in part:
                a, _, b = part.partition("-")
                try:
                    a, b = int(a), int(b)
                    if 0 < b - a < 50:
                        nums.update(range(a, b + 1))
                except ValueError:
                    pass
            else:
                try:
                    nums.add(int(part))
                except ValueError:
                    pass
    return nums


DOI_RE = re.compile(r"10\.\d{4,9}/[^\s\"<>\]\)，。；;,]+")
