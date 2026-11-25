"""Shared helpers for the academic-talk-organizer scripts (stdlib only)."""
import argparse, json, re, shutil, unicodedata
from pathlib import Path


def parse_args(extra=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    for a, kw in (extra or []):
        ap.add_argument(a, **kw)
    return ap.parse_args()


def walk_dicts(o):
    if isinstance(o, dict):
        yield o
        for v in o.values():
            yield from walk_dicts(v)
    elif isinstance(o, list):
        for v in o:
            yield from walk_dicts(v)


def contract_keys(case):
    oc = case.get("output_contract")
    keys = []
    if isinstance(oc, dict):
        keys = list(oc.keys())
    elif isinstance(oc, list):
        keys = [k if isinstance(k, str) else (k.get("name") or k.get("field") or json.dumps(k)) for k in oc]
    elif isinstance(oc, str):
        keys = [k.strip() for k in re.split(r"[,;\s]+", oc) if k.strip()]
    if "case_id" not in keys:
        keys.insert(0, "case_id")
    return keys


def probe_tools():
    t = {}
    for exe in ("soffice", "libreoffice", "pdftoppm", "pdftotext", "pdffonts", "fc-list", "tesseract", "convert", "rsvg-convert", "inkscape"):
        t[exe] = bool(shutil.which(exe))
    for mod in ("pptx", "fitz", "PIL"):
        try:
            __import__(mod)
            t["py:" + mod] = True
        except Exception:
            t["py:" + mod] = False
    return t


def load_json(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf8"))
    except Exception:
        return default


LIG = {"ﬁ": "fi", "ﬂ": "fl", "ﬀ": "ff", "ﬃ": "ffi", "ﬄ": "ffl", "’": "'", "‘": "'",
       "“": '"', "”": '"', "–": "-", "—": "-", "−": "-", " ": " ", " ": " ", "×": "x",
       "∼": "~", "˚": "", "̊": "", "°": "", "Å": "a", "å": "a", "Å": "a", "′": "'",
       "·": ".", "‐": "-", "‑": "-", "‒": "-", "­": "", "％": "%", "≈": "~"}


def norm(s):
    s = s or ""
    for a, b in LIG.items():
        s = s.replace(a, b)
    s = unicodedata.normalize("NFKC", s)
    for a, b in LIG.items():
        s = s.replace(a, b)
    s = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip().lower()


def squash(s):
    """Whitespace-free normalised form for robust substring checks (handles PDF spacing/CJK)."""
    return re.sub(r"[\s]", "", norm(s))


def source_texts(insp):
    """Return {sid: [page_text,...]} from the pages.txt files written by inspect_case."""
    out = {}
    for s in (insp or {}).get("sources", []):
        try:
            raw = Path(s["pages_txt"]).read_text(encoding="utf8")
        except Exception:
            continue
        parts = re.split(r"\n=== \[[^\]]+\] page \d+ ===\n", raw)
        out[s["source_id"]] = parts[1:] if len(parts) > 1 else [raw]
    return out


def write_skeleton(case, out, insp):
    res = {}
    for k in contract_keys(case):
        if k == "case_id":
            res[k] = case.get("case_id")
        elif k == "status":
            res[k] = "partial"
        else:
            res[k] = {"status": "pending", "note": "skeleton written at start of run; replaced by finalize.py"}
    res.setdefault("case_id", case.get("case_id"))
    res["run_status"] = "partial: inputs inspected, deck not built yet"
    Path(out, "result.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf8")


def is_cjk(s):
    return bool(re.search(r"[぀-ヿ㐀-鿿가-힯]", s or ""))


def text_units(s):
    """Approximate display width in 'latin-char' units (CJK counts ~1.8)."""
    n = 0.0
    for ch in s or "":
        n += 1.8 if re.match(r"[　-鿿가-힯＀-￯]", ch) else 1.0
    return n


def elapsed_note(work):
    """Seconds since inspect_case.py started (clock file in work dir) and a budget instruction."""
    import time
    try:
        t0 = float(Path(work, ".t0").read_text())
    except Exception:
        return ""
    e = int(time.time() - t0)
    if e > 600:
        return f"CLOCK {e} s since start (limit 900 s): STOP polishing. Fix only ERRORs, then build+render+finalize in one call and finish."
    if e > 420:
        return f"CLOCK {e} s since start: fix ERRORs only (ignore warnings), then build."
    return f"CLOCK {e} s since start."


ABBREV_RE = re.compile(r"(?i)(?:\b(?:figs?|eqs?|refs?|secs?|tabs?|nos?|vs|cf|approx|ca|resp|suppl|al|e\.g|i\.e|etc|ext|dr|prof|st))\.$")


def split_sentences(text, pattern=r"(?<=[.!?。；;])\s+"):
    """Split on sentence ends but never after an abbreviation such as 'Fig.', 'Eq.', 'Ref.', 'et al.', 'e.g.'
    (otherwise 'See Fig. 9 for the map' becomes the fragment '9 for the map' and loses its figure label)."""
    out = []
    for part in re.split(pattern, text):
        if out and ABBREV_RE.search(out[-1]):
            out[-1] = out[-1] + " " + part
        else:
            out.append(part)
    return out


def label_pattern(ref):
    """Regex that finds a figure/table label such as 'Fig. 7', 'FIG. 7', 'Figs. 2 and 7', 'Table VI', '图7' in text.
    Returns None when ref is not a figure/table reference."""
    m = re.match(r"(?i)\s*(fig(?:ure)?s?\.?|tab(?:le)?s?\.?|图|表)\s*([A-Z]?\d+[a-z]?|[IVXL]+)\s*$", str(ref or ""))
    if not m:
        return None
    kind = r"(?:tab(?:le)?s?\.?|表)" if re.match(r"(?i)(tab|表)", m.group(1)) else r"(?:fig(?:ure)?s?\.?|图)"
    return re.compile(r"(?i)" + kind + r"\s*(?:[A-Z]?\d+[a-z]?(?:\([a-z]\))?\s*(?:,|and|&|–|-|to)\s*)*"
                      + re.escape(m.group(2)) + r"(?![\dA-Za-z])")


def master_fixed_text(pptx_path):
    """Non-placeholder text boxes baked into the first slide master: [{text, x, y, w, h, sz, color}] (EMU, pt)."""
    import zipfile
    out = []
    try:
        with zipfile.ZipFile(pptx_path) as z:
            ms = sorted(n for n in z.namelist() if re.match(r"ppt/slideMasters/slideMaster\d+\.xml$", n))
            if not ms:
                return out, "FFFFFF"
            x = z.read(ms[0]).decode("utf8", "ignore")
            th = sorted(n for n in z.namelist() if re.match(r"ppt/theme/theme\d+\.xml$", n))
            thx = z.read(th[0]).decode("utf8", "ignore") if th else ""
    except Exception:
        return out, "FFFFFF"
    bgx = re.search(r"<p:bg>(.*?)</p:bg>", x, re.S)
    bg = re.search(r"<a:srgbClr val=\"([0-9A-Fa-f]{6})\"", bgx.group(1)) if bgx else None
    if not bg and bgx and re.search(r'schemeClr val="(?:bg1|lt1)"', bgx.group(1)):
        bg = re.search(r"<a:lt1>\s*<a:(?:srgbClr val|sysClr val=\"\w+\" lastClr)=\"([0-9A-Fa-f]{6})\"", thx)
    for b in re.findall(r"<p:sp>.*?</p:sp>", x, re.S):
        if "<p:ph" in b:
            continue
        t = "".join(re.findall(r"<a:t>([^<]*)</a:t>", b)).strip()
        off = re.search(r'<a:off x="(\d+)" y="(\d+)"/>\s*<a:ext cx="(\d+)" cy="(\d+)"/>', b)
        if not t or not off:
            continue
        sz = re.search(r'<a:rPr[^>]*\bsz="(\d+)"', b)
        col = re.search(r"<a:rPr[^>]*>.*?<a:srgbClr val=\"([0-9A-Fa-f]{6})\"", b, re.S)
        spp = re.search(r"<p:spPr>(.*?)</p:spPr>", b, re.S)
        fill = re.search(r"<a:solidFill>\s*<a:srgbClr val=\"([0-9A-Fa-f]{6})\"", spp.group(1)) if spp else None
        out.append({"text": t, "x": int(off.group(1)), "y": int(off.group(2)), "w": int(off.group(3)), "h": int(off.group(4)),
                    "sz": int(sz.group(1)) / 100 if sz else 12, "color": col.group(1) if col else "595959",
                    "fill": fill.group(1) if fill else None})
    return out, (bg.group(1) if bg else "FFFFFF")


def template_text_covers(pptx_path, mapping):
    """Slide-level covers for master text the plan replaces ({"old text": "new text"}): an opaque box in the
    background colour over the master text with the replacement in the same size and colour. The master itself
    stays byte-identical. Returns a list of <p:sp> XML strings (with namespaces) and a log list."""
    from xml.sax.saxutils import escape as _esc
    if not isinstance(mapping, dict) or not mapping:
        return [], []
    boxes, bg = master_fixed_text(pptx_path)
    xs, log = [], []
    norm = lambda s: re.sub(r"\s+", " ", str(s)).strip().lower()
    for b in boxes:
        new = next((v for k, v in mapping.items() if norm(k) == norm(b["text"])), None)
        if new is None or norm(new) == norm(b["text"]):
            continue
        fill = b["fill"] or bg
        run = (f'<a:r><a:rPr lang="en-US" sz="{int(b["sz"] * 100)}" dirty="0"><a:solidFill><a:srgbClr val="{b["color"]}"/>'
               f'</a:solidFill></a:rPr><a:t>{_esc(str(new))}</a:t></a:r>') if str(new).strip() else ""
        xs.append('<p:sp xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                  'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                  '<p:nvSpPr><p:cNvPr id="9000" name="template-text-cover"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>'
                  f'<p:spPr><a:xfrm><a:off x="{b["x"]}" y="{b["y"]}"/><a:ext cx="{b["w"]}" cy="{b["h"]}"/></a:xfrm>'
                  f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:solidFill><a:srgbClr val="{fill}"/></a:solidFill><a:ln><a:noFill/></a:ln></p:spPr>'
                  f'<p:txBody><a:bodyPr wrap="square" lIns="0" tIns="0" rIns="0" bIns="0" anchor="ctr"/><a:lstStyle/><a:p>{run}</a:p></p:txBody></p:sp>')
        log.append({"old": b["text"], "new": new})
    return xs, log
