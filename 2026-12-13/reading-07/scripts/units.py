#!/usr/bin/env python3
"""Unit and number parsing for literature-data cleaning (stdlib only).

parse_unit("kJ mol-1")  -> Unit(factor_to_SI, dims, kind)  or None when any token is unknown
convert(value, "mg/L", "g/L") -> (new_value, factor, formula)  or raises UnitError
parse_value("1,5 ± 0,2", decimal=",") -> dict(kind, value, vmin, vmax, unc, qualifier, sig, unit_text, flags)

The unit table lives in resources/units.json so users can add units without touching code.
"""
import json
import math
import os
import re
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
UNIT_FILE = os.path.join(HERE, "..", "resources", "units.json")

SUPER = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺", "0123456789-+")
SUB = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")


class UnitError(Exception):
    pass


def _load():
    with open(UNIT_FILE, encoding="utf-8") as f:
        d = json.load(f)
    units = {}
    for sym, spec in d["units"].items():
        units[sym] = (float(spec["factor"]), dict(spec.get("dims", {})), spec.get("prefixable", True),
                      spec.get("offset"))
    for alias, sym in d.get("aliases", {}).items():
        units[alias] = units[sym][:3] + (units[sym][3],)
    prefixes = {k: float(v) for k, v in d["prefixes"].items()}
    return units, prefixes


UNITS, PREFIXES = _load()


WHOLE_ALIASES = {}


def add_aliases(aliases):
    """aliases: {"text": "unit expression"} from config.unit_aliases. Returns (accepted, rejected).
    An alias may only give meaning to an unrecognised spelling or restate the same unit; it may never bridge
    dimensions (ppm -> mg/L is a scientific assumption, not a spelling)."""
    acc, rej = {}, {}
    for k, v in (aliases or {}).items():
        u = parse_unit(v)
        if u is None:
            rej[k] = "target %r not parseable" % v
            continue
        old = parse_unit(k)
        if old is not None and old.dim_key() != u.dim_key():
            rej[k] = "%r is already a unit with other dimensions than %r" % (k, v)
            continue
        if old is not None and abs(old.factor - u.factor) > 1e-12 * abs(u.factor):
            rej[k] = "%r is already a unit with another magnitude than %r" % (k, v)
            continue
        if old is not None:
            if (old.offset or 0) != (u.offset or 0):
                rej[k] = "%r and %r use different zero points" % (k, v)
            # Equivalent existing spellings are already valid. Retaining the original
            # parser entry also prevents mutually equivalent aliases forming a cycle.
            continue
        WHOLE_ALIASES[clean_unit_text(k)] = v
        acc[k] = v
    return acc, rej


class Unit:
    def __init__(self, factor, dims, kind="multiplicative", offset=None, text=""):
        self.factor, self.dims, self.kind, self.offset, self.text = factor, dims, kind, offset, text

    def dim_key(self):
        return tuple(sorted((k, v) for k, v in self.dims.items() if v))

    def __repr__(self):
        return "Unit(%r, %g, %s)" % (self.text, self.factor, self.dim_key())


def clean_unit_text(s):
    if s is None:
        return ""
    s = unicodedata.normalize("NFKC", str(s)).translate(SUPER)
    s = s.replace("−", "-").replace("–", "-").replace("·", " ").replace("⋅", " ")
    s = s.replace("•", " ").replace("×", " ").replace("*", " ").replace("·", " ")
    s = s.replace("μ", "µ").replace("µ", "µ")
    s = s.replace("º", "°").replace("˚", "°")
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"^\[|\]$", "", s).strip()
    return s


def _token(tok):
    """'cm-1' -> (factor, dims) ; None if unknown."""
    m = re.fullmatch(r"(.+?)(?:\^?\(?([+-]?\d+(?:\.\d+)?)\)?)?", tok)
    if not m:
        return None
    base, exp = m.group(1), m.group(2)
    # a trailing digit may belong to the symbol only if no base matched; try longest symbol first
    e = float(exp) if exp else 1.0
    if base.endswith("^"):
        base = base[:-1]
    hit = UNITS.get(base)
    if hit is None and base.lower() in UNITS and base.lower() not in ("m", "s", "g", "k", "pa"):
        hit = UNITS.get(base.lower())
    if hit is None:
        for p in sorted(PREFIXES, key=len, reverse=True):
            if base.startswith(p) and len(base) > len(p):
                rest = UNITS.get(base[len(p):])
                if rest and rest[2]:
                    hit = (rest[0] * PREFIXES[p], rest[1], False, None)
                    break
    if hit is None:
        return None
    f, dims = hit[0], hit[1]
    return f ** e, {k: v * e for k, v in dims.items()}


def parse_unit(text):
    """Parse a unit expression; returns Unit or None (unknown). '' -> dimensionless Unit."""
    s = clean_unit_text(text)
    if s in WHOLE_ALIASES and WHOLE_ALIASES[s] != s:
        return parse_unit(WHOLE_ALIASES[s])
    if s in ("", "-", "1", "none", "dimensionless", "unitless", "a.u.", "au"):
        return Unit(1.0, {}, text=s) if s in ("", "1", "dimensionless", "unitless", "none") else None
    if s in UNITS and UNITS[s][3] is not None:  # affine temperature scales stand alone
        f, dims, _, off = UNITS[s]
        return Unit(f, dict(dims), kind="affine", offset=float(off), text=s)
    # Handle a grouped denominator in its own coordinate system. Compound terms
    # following the closing bracket are numerator factors again.
    s = re.sub(r"\^\(([+-]?\d+(?:\.\d+)?)\)", r"^\1", s)
    if "(" in s or ")" in s:
        tokens = re.findall(r"[^()/\s]+|[()/]", s)
        pos = 0
        def group(nested=False):
            nonlocal pos
            factor, dims, pending, used = 1.0, {}, 1, False
            while pos < len(tokens):
                tok = tokens[pos]
                pos += 1
                if tok == ")":
                    if not nested or not used or pending == -1:
                        raise UnitError("invalid closing parenthesis")
                    return factor, dims
                if tok == "/":
                    if not used or pending == -1:
                        raise UnitError("missing unit before division")
                    pending = -1
                    continue
                if tok == "(":
                    value, powers = group(True)
                else:
                    item = _token(tok)
                    if item is None:
                        raise UnitError("unknown grouped unit "+tok)
                    value, powers = item
                factor *= value ** pending
                for key, power in powers.items():
                    dims[key] = dims.get(key,0)+pending*power
                used, pending = True, 1
            if nested or not used or pending == -1:
                raise UnitError("incomplete grouping")
            return factor,dims
        try:
            factor,dims = group()
        except UnitError:
            return None
        return Unit(factor,{k:v for k,v in dims.items() if abs(v)>1e-12},text=s)
    s2 = s
    s2 = re.sub(r"\s*/\s*", " / ", s2)
    s2 = re.sub(r"(?<=[A-Za-zµ°Å%])\.(?=[A-Za-zµ°Å])", " ", s2)  # 'kJ.mol' -> 'kJ mol'
    parts = s2.split("/")
    factor, dims = 1.0, {}
    for i, part in enumerate(parts):
        toks = [t for t in part.split(" ") if t]
        if not toks:
            if i == 0:
                continue  # '/s' style
            return None
        for t in toks:
            r = _token(t)
            if r is None:
                # temperature scale inside a compound unit acts as a difference (factor only)
                if t in UNITS and UNITS[t][3] is not None:
                    r = (UNITS[t][0], dict(UNITS[t][1]))
                else:
                    return None
            f, d = r
            sign = -1.0 if i > 0 else 1.0
            factor *= f ** sign
            for k, v in d.items():
                dims[k] = dims.get(k, 0) + sign * v
    return Unit(factor, {k: v for k, v in dims.items() if abs(v) > 1e-12}, text=s)


def same_dims(a, b):
    return a.dim_key() == b.dim_key()


def convert(value, src, dst):
    """Convert value from unit text src to unit text dst. Returns (new_value, factor, offset_formula)."""
    a, b = parse_unit(src), parse_unit(dst)
    if a is None:
        raise UnitError("unknown source unit %r" % src)
    if b is None:
        raise UnitError("unknown target unit %r" % dst)
    if not same_dims(a, b):
        raise UnitError("dimension mismatch %s vs %s" % (a.dim_key(), b.dim_key()))
    if a.kind == "affine" or b.kind == "affine":
        ao = a.offset if a.kind == "affine" else 0.0
        bo = b.offset if b.kind == "affine" else 0.0
        si = value * a.factor + ao
        out = (si - bo) / b.factor
        if a.factor == 1 and b.factor == 1:
            off = ao - bo
            formula = "x_%s = x_%s %s %s" % (dst, src, "+" if off >= 0 else "-", _g(abs(off)))
        else:
            formula = "x_%s = (x_%s * %s + %s - %s) / %s" % (dst, src, _g(a.factor), _g(ao), _g(bo), _g(b.factor))
        return out, None, formula
    k = a.factor / b.factor
    inv = 1.0 / k if k else 0
    if k < 1 and inv > 1 and abs(inv - round(inv)) < 1e-9 * inv:
        return value * k, k, "x_%s = x_%s / %s" % (dst, src, _g(round(inv)))
    return value * k, k, "x_%s = x_%s * %s" % (dst, src, _g(k))


def _g(x):
    return ("%.12g" % x)


# ---------------------------------------------------------------- numbers
NUM_CHARS = r"[0-9][0-9.,'    ]*[0-9]|[0-9]"
MISSING_DEFAULT = {"", "na", "n/a", "n.a.", "nan", "none", "null", "-", "--", "—", "–", "?", "not reported",
                   "nr", "n.r.", "unknown", "missing", "未报告", "缺失", "无", "空", "/"}
BELOW_LOD = {"nd", "n.d.", "n.d", "bdl", "<lod", "< lod", "below detection", "not detected", "<dl", "< dl", "<loq", "< loq",
             "bql", "blq", "<lloq", "< lloq", "below lod", "below loq", "<mdl", "< mdl", "未检出", "低于检出限", "低于定量限"}


def sigfigs(numtxt):
    """Significant figures of a plain decimal literal ('0.0120' -> 3, '1500' -> 4 (ambiguous))."""
    t = numtxt.lstrip("+-").lower()
    mant = t.split("e")[0]
    digits = mant.replace(".", "")
    digits = digits.lstrip("0")
    if not digits:
        return 1
    if "." not in mant:
        return len(digits)  # trailing zeros counted: ambiguous, flagged by caller
    return len(digits)


def decimals_of(numtxt):
    mant = numtxt.lower().split("e")[0]
    return len(mant.split(".")[1]) if "." in mant else 0


def to_plain(tok, decimal):
    """Normalise one number token under a decimal convention. Returns (plain_text, flags)."""
    flags = []
    t = re.sub(r"[    ']", "", tok)
    has_c, has_p = "," in t, "." in t
    if decimal == ",":
        t = t.replace(".", "").replace(",", ".")
    elif decimal == ".":
        if has_c:
            t = t.replace(",", "")
            flags.append("THOUSANDS_COMMA_REMOVED")
    else:  # auto
        if has_c and has_p:
            if t.rfind(",") > t.rfind("."):
                t = t.replace(".", "").replace(",", ".")
                flags.append("DECIMAL_COMMA_INFERRED")
            else:
                t = t.replace(",", "")
        elif has_c:
            if re.fullmatch(r"\d{1,3}(,\d{3}){2,}", t):
                t = t.replace(",", "")
            elif re.fullmatch(r"\d{1,3},\d{3}", t):
                flags.append("AMBIGUOUS_SEPARATOR")
                t = t.replace(",", "")
            else:
                t = t.replace(",", ".")
                flags.append("DECIMAL_COMMA_INFERRED")
        elif has_p and re.fullmatch(r"\d{1,3}(\.\d{3}){2,}", t):
            t = t.replace(".", "")
            flags.append("THOUSANDS_POINT_INFERRED")
    if t.count(".") > 1:
        return None, flags + ["UNPARSEABLE_NUMBER"]
    return t, flags


SCI = re.compile(r"^\s*(?:x|×|\*|·)\s*10\s*\^?\s*\(?([+-]?\d+)\)?")
RANGE_SEP = re.compile(r"^\s*(?:-|–|—|~|～|to|至|\.\.\.?)\s*")


def _read_number(s, decimal):
    """Read a signed number (with scientific notation) from the start of s.
    Returns (value, plain_text, rest, flags) or None."""
    s = s.lstrip()
    m = re.match(r"([+-]?)\s*(" + NUM_CHARS + r")", s)
    if not m:
        m2 = re.match(r"10\s*\^\s*\(?([+-]?\d+)\)?", s)
        if m2:
            v = 10.0 ** int(m2.group(1))
            return v, "1e%s" % m2.group(1), s[m2.end():], []
        return None
    sign, tok = m.group(1), m.group(2)
    rest = s[m.end():]
    # do not swallow a trailing space-separated token that is not part of the number
    plain, flags = to_plain(tok.strip(), decimal)
    if plain is None:
        return None
    em = re.match(r"\s*[eE]\s*([+-]?\d+)", rest)
    if em and not re.match(r"\s*[eE][A-Za-z]", rest):
        plain = plain + "e" + em.group(1)
        rest = rest[em.end():]
    else:
        sm = SCI.match(rest)
        if sm:
            plain = plain + "e" + sm.group(1)
            rest = rest[sm.end():]
    try:
        v = float(sign + plain)
    except ValueError:
        return None
    return v, sign.replace("+", "") + plain, rest, flags


def parse_value(raw, decimal="auto", missing=None, below=None):
    """Parse a reported value string. Never invents a number: missing stays None."""
    out = {"kind": None, "value": None, "vmin": None, "vmax": None, "unc": None, "qualifier": "",
           "sig": None, "decimals": None, "unit_text": "", "flags": [], "plain": ""}
    if raw is None or (isinstance(raw, float) and math.isnan(raw)):
        out["kind"] = "missing"
        return out
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        out.update(kind="number", value=float(raw), plain=repr(raw), sig=sigfigs(repr(raw)),
                   decimals=decimals_of(repr(raw)))
        return out
    s = unicodedata.normalize("NFKC", str(raw)).replace("−", "-").strip()
    low = s.lower().strip()
    if low in (missing or MISSING_DEFAULT):
        out["kind"] = "missing"
        return out
    if low in (below or BELOW_LOD):
        out["kind"] = "below_detection"
        out["flags"].append("BELOW_DETECTION_TOKEN")
        return out
    q = ""
    qm = re.match(r"^(<=|>=|≤|≥|<|>|≈|~|～|ca\.?|approx\.?|about|约)\s*", s, re.I)
    if qm:
        q = qm.group(1).lower()
        q = {"≤": "<=", "≥": ">=", "～": "~", "≈": "~", "ca.": "~", "ca": "~", "approx.": "~", "approx": "~",
             "about": "~", "约": "~"}.get(q, q)
        s = s[qm.end():]
    r = _read_number(s, decimal)
    if r is None:
        out["kind"] = "unparsed"
        out["flags"].append("UNPARSEABLE_VALUE")
        return out
    v, plain, rest, flags = r
    out["flags"] += flags
    out["qualifier"] = q
    out["plain"] = plain
    out["sig"] = sigfigs(plain)
    out["decimals"] = decimals_of(plain)
    # concise uncertainty 5.23(4)
    cm = re.match(r"^\((\d+)\)", rest)
    if cm and "e" not in plain:
        d = decimals_of(plain)
        out["unc"] = int(cm.group(1)) * 10 ** (-d)
        rest = rest[cm.end():]
    pm = re.match(r"^\s*(?:±|\+/-|\+-)\s*", rest)
    if pm:
        r2 = _read_number(rest[pm.end():], decimal)
        if r2:
            out["unc"] = r2[0]
            rest = r2[2]
            out["flags"] += r2[3]
    rm = RANGE_SEP.match(rest)
    if rm and out["unc"] is None:
        r2 = _read_number(rest[rm.end():], decimal)
        if r2:
            lo, hi = v, r2[0]
            if "e" in r2[1] and "e" not in plain:  # '1-2 x10^3' style: shared exponent
                lo = float(plain + "e" + r2[1].split("e")[1])
            out.update(kind="range", vmin=min(lo, hi), vmax=max(lo, hi))
            if lo > hi:
                out["flags"].append("RANGE_REVERSED")
            out["unit_text"] = r2[2].strip()
            out["flags"] += r2[3]
            return out
    out["kind"] = "number"
    out["value"] = v
    out["unit_text"] = rest.strip()
    return out


def round_sig(x, n):
    if x is None or n is None or x == 0 or not math.isfinite(x):
        return x
    return float("%.*g" % (max(1, n), x))


if __name__ == "__main__":
    import sys
    for a in sys.argv[1:]:
        print(a, "->", parse_value(a), parse_unit(parse_value(a)["unit_text"]))
