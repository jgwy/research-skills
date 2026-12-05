"""Shared helpers: paths, robust JSON, source-text normalisation, number extraction. Stdlib only."""
import hashlib
import json
import os
import re
import unicodedata

IN = os.environ.get("DECK_IN", "/input")
WORK = os.environ.get("DECK_WORK", "/app/work")
OUT = os.environ.get("DECK_OUT", "/app/output")
SKILL_VERSION = "slidekit 1.0.0"


def wpath(*p):
    path = os.path.join(WORK, "deck", *p)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    return path


def opath(*p):
    path = os.path.join(OUT, *p)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    return path


def load_json(path):
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            txt = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    try:
        return json.loads(txt)
    except json.JSONDecodeError:
        # tolerate trailing commas and // comments written by hand
        txt2 = re.sub(r"//[^\n]*", "", txt)
        txt2 = re.sub(r",\s*([}\]])", r"\1", txt2)
        return json.loads(txt2)


def dump_json(obj, path):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def case_dict(case):
    """case.json may be an object or a one-element list of objects."""
    if isinstance(case, list):
        case = next((x for x in case if isinstance(x, dict)), {})
    return case if isinstance(case, dict) else {}


CONTRACT_KEYS = ("output_contract", "outputContract", "output_schema")


def find_contract(*objs):
    """First non-empty contract object: top level of each input first, then one level down."""
    objs = [o for o in objs if isinstance(o, dict)]
    for pool in (objs, [v for o in objs for v in o.values() if isinstance(v, dict)]):
        for o in pool:
            for k in CONTRACT_KEYS:
                if o.get(k) not in (None, "", [], {}):
                    return o[k]
    return None


def contract_names(oc, _depth=0):
    """Ordered field names of any contract form: list of strings or of objects, object, JSON schema, or a string
    (JSON text, or names separated by newlines / semicolons / commas). Other types give an empty list."""
    out = []
    if isinstance(oc, str):
        s = oc.strip()
        if s[:1] in "[{" and _depth < 4:
            try:
                return contract_names(json.loads(s), _depth + 1)
            except ValueError:
                pass
        parts = [x for x in re.split(r"[\n;；]+", s) if x.strip()]
        if len(parts) < 2:
            head, sep, tail = s.partition(":") if ":" in s else s.partition("：")
            # a lead-in ending in a colon is not a field name
            parts = re.split(r"[,，、]+", tail if sep and len(head.split()) >= 3 and tail.strip() else s)
        for x in parts:
            x = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", x)
            out.append(re.split(r"[:：]", x, maxsplit=1)[0])
    elif isinstance(oc, list):
        for x in oc:
            if isinstance(x, str):
                out.append(re.split(r"[:：]", x, maxsplit=1)[0])
            elif isinstance(x, dict):
                name = next((x[k] for k in ("name", "field", "key", "id") if isinstance(x.get(k), str)), None)
                out += [name] if name else [k for k in x if isinstance(k, str)][:1] if len(x) == 1 else []
    elif isinstance(oc, dict) and _depth < 4:
        if isinstance(oc.get("properties"), dict) and oc["properties"]:
            out = list(oc["properties"])
        else:
            sub = next((oc[k] for k in ("fields", "required_fields") if isinstance(oc.get(k), (list, dict)) and oc[k]), None)
            return contract_names(sub, _depth + 1) if sub else contract_names(list(oc), _depth + 1)
    names = [x.strip().strip("`\"'").strip() for x in out if isinstance(x, str)]
    return list(dict.fromkeys(x for x in names if x))


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


_DASH = dict.fromkeys(map(ord, "‐‑‒–—―−"), "-")
_QUOTE = {ord("‘"): "'", ord("’"): "'", ord("“"): '"', ord("”"): '"', ord(" "): " "}


def norm(s):
    """Normalise text for substring matching: NFKC (ligatures), dashes, quotes, hyphenated line breaks, spaces."""
    s = unicodedata.normalize("NFKC", s or "")
    s = s.translate(_DASH).translate(_QUOTE)
    s = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip().lower()


def norm_loose(s):
    """Even looser: drop all whitespace and most punctuation (for PDF text with broken spacing)."""
    s = norm(s)
    return re.sub(r"[\s,;:()\[\]{}\"'`*_]", "", s)


NUM_RE = re.compile(r"(?<![\w.])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:e[-+]?\d+)?%?", re.I)


def numbers_in(text):
    """Numbers as they appear (keeps %, thousands separators). Skips 1-digit integers (list counters, n=1...)."""
    out = []
    for m in NUM_RE.finditer(text or ""):
        tok = m.group(0)
        core = tok.lstrip("+-").rstrip("%").replace(",", "")
        if re.fullmatch(r"\d", core):
            continue
        out.append(tok)
    return out


def num_variants(tok):
    core = tok.lstrip("+").rstrip("%")
    plain = core.replace(",", "")
    vs = {core, plain}
    if re.fullmatch(r"-?\d{4,}", plain):
        n = int(plain)
        vs.add(f"{n:,}")
        vs.add(f"{n:,}".replace(",", " "))
        vs.add(f"{n:,}".replace(",", " "))
    if plain.startswith("-"):
        vs.add(plain[1:])  # sign often typeset separately (minus glyph, "decreased by")
    return {v.lower() for v in vs if v}


def number_in_source(tok, src_norm):
    for v in num_variants(tok):
        if re.search(r"(?<![\d.])" + re.escape(v) + r"(?![\d])", src_norm):
            return True
    return False


def has_cjk(s):
    return bool(re.search(r"[㐀-鿿豈-﫿]", s or ""))


def text_width_em(s):
    """Approximate rendered width in em: CJK = 1, latin upper/digits ~0.6, lower ~0.5, space 0.28."""
    w = 0.0
    for ch in s:
        if "　" <= ch <= "鿿" or "＀" <= ch <= "￯" or "豈" <= ch <= "﫿":
            w += 1.0
        elif ch.isupper():
            w += 0.7
        elif ch.isdigit():
            w += 0.64
        elif ch == " ":
            w += 0.32
        elif ch in "ilj.,;:'|!()[]":
            w += 0.32
        else:
            w += 0.56
    return w


def png_size(path):
    import struct
    with open(path, "rb") as f:
        head = f.read(32)
        if head[:8] == b"\x89PNG\r\n\x1a\n":
            return struct.unpack(">II", head[16:24])
        f.seek(0)
        data = f.read()
    i = 2
    while i < len(data):  # JPEG SOF scan
        if data[i] != 0xFF:
            i += 1; continue
        m = data[i + 1]
        if m in (0xC0, 0xC1, 0xC2):
            h, w = struct.unpack(">HH", data[i + 5:i + 9]); return w, h
        i += 2 + struct.unpack(">H", data[i + 2:i + 4])[0]
    return 0, 0
