"""Length/count constraint detection from the case and PASS/FAIL evaluation against the draft.

Part of evidence_kit (see evidence_kit.py for the command-line interface). Stdlib only."""
import re

from ek_util import TAG_RE, norm



# ----------------------------------------------------------------------------------------------------------
# case constraints -> PASS/FAIL checks
# ----------------------------------------------------------------------------------------------------------

_RANGE_RE = re.compile(r"(\d{2,5})\s*(?:[-~–—〜～]|to|至|到)\s*(\d{2,5})\s*(个?汉字|中文字|字|words?|单词|characters?)", re.I)
_ABOUT_RE = re.compile(r"(?:约|大约|左右|about|around|approximately|~)\s*(\d{2,5})\s*(个?汉字|中文字|字|words?|单词)", re.I)
_MAX_RE = re.compile(r"(?:不超过|不多于|至多|最多|no more than|at most|up to|<=)\s*(\d{2,5})\s*(个?汉字|中文字|字|words?|单词)", re.I)
_MIN_RE = re.compile(r"(?:不少于|至少|最少|at least|no fewer than|>=)\s*(\d{1,5})\s*(个?汉字|中文字|字|words?|单词|条|项|个|claims?|items?)", re.I)


def _unit(u):
    u = u.lower()
    return "words" if u.startswith("word") or u == "单词" else "zh_chars"


def suggest_constraints(case):
    """Derive checkable constraints from the instruction and organizer blocks (suggestions; ledger may override)."""
    texts = []
    def walk(v, key=""):
        if isinstance(v, str):
            texts.append((key, v))
        elif isinstance(v, dict):
            for k, x in v.items():
                if k != "output_contract":
                    walk(x, k)
        elif isinstance(v, list):
            for x in v:
                walk(x, key)
    walk(case)
    out = []
    seen = set()
    for key, t in texts:
        for m in _RANGE_RE.finditer(t):
            lo, hi = int(m.group(1)), int(m.group(2))
            k = ("length", lo, hi)
            if k not in seen and lo < hi:
                seen.add(k)
                out.append({"type": "length", "min": lo, "max": hi, "unit": _unit(m.group(3)), "source_text": t[max(0, m.start() - 30): m.end() + 10]})
        for m in _ABOUT_RE.finditer(t):
            v = int(m.group(1))
            k = ("length", v)
            if k not in seen and not any(c["type"] == "length" for c in out):
                seen.add(k)
                out.append({"type": "length", "min": int(v * 0.8), "max": int(v * 1.25), "unit": _unit(m.group(2)),
                            "source_text": t[max(0, m.start() - 30): m.end() + 10], "note": "'about N' read as N -20%/+25%"})
        for m in _MAX_RE.finditer(t):
            if not any(c["type"] == "length" for c in out):
                out.append({"type": "length", "min": 0, "max": int(m.group(1)), "unit": _unit(m.group(2)), "source_text": t[max(0, m.start() - 30): m.end() + 10]})
    # organizer section lists
    def find_sections(v):
        if isinstance(v, dict):
            for k, x in v.items():
                if k in ("sections", "required_sections") and isinstance(x, list) and x:
                    names = []
                    for it in x:
                        if isinstance(it, dict):
                            names.append(str(it.get("title") or it.get("name") or it.get("id")))
                        else:
                            names.append(str(it))
                    out.append({"type": "sections", "required": names, "source_text": "organizer %s" % k})
                else:
                    find_sections(x)
        elif isinstance(v, list):
            for x in v:
                find_sections(x)
    find_sections(case)
    out.append({"type": "min_count", "field": "claims", "min": 1, "source_text": "skill default: a claim list exists"})
    out.append({"type": "manuscript_present", "source_text": "skill default: a finished manuscript, not an outline"})
    return out


def text_len(md, unit):
    t = TAG_RE.sub("", md)
    t = re.sub(r"(?m)^#+.*$", "", t)
    if unit == "words":
        return len(re.findall(r"[A-Za-z][A-Za-z'\-]*|\d+(?:\.\d+)?", t))
    if unit == "chars":
        return len(re.sub(r"\s", "", t))
    return len(re.findall(r"[一-鿿]", t))


def eval_constraints(cons, ledger, draft_md):
    res = []
    heads = [h.strip() for h in re.findall(r"(?m)^#{1,6}\s+(.*)$", draft_md)]
    body = re.sub(r"(?m)^#{1,6}\s+.*$", "", draft_md)
    for i, c in enumerate(cons or [], 1):
        typ = c.get("type")
        r = {"id": c.get("id") or "K%d" % i, "type": typ, "requirement": c.get("source_text") or c.get("text") or ""}
        try:
            if typ == "length":
                n = text_len(body, c.get("unit", "zh_chars"))
                ok = c.get("min", 0) <= n <= c.get("max", 10 ** 9)
                r.update(status="PASS" if ok else "FAIL", measured="%d %s (target %s-%s)" % (n, c.get("unit", "zh_chars"), c.get("min"), c.get("max")))
            elif typ == "sections":
                miss = [s for s in c.get("required", []) if not any(norm(s) in norm(h) for h in heads)]
                r.update(status="PASS" if not miss else "FAIL", measured="missing: %s" % miss if miss else "all %d present" % len(c.get("required", [])))
            elif typ == "min_count":
                v = ledger.get(c.get("field"), [])
                n = len(v) if isinstance(v, (list, dict)) else 0
                r.update(status="PASS" if n >= c.get("min", 1) else "FAIL", measured="%s=%d (min %s)" % (c.get("field"), n, c.get("min")))
            elif typ == "contains":
                miss = [s for s in c.get("all", []) if norm(s) not in norm(draft_md)]
                r.update(status="PASS" if not miss else "FAIL", measured="missing: %s" % miss if miss else "ok")
            elif typ == "manuscript_present":
                n = len(re.sub(r"\s", "", TAG_RE.sub("", body)))
                r.update(status="PASS" if n >= 150 else "FAIL", measured="%d non-space chars" % n)
            else:
                r.update(status=str(c.get("status") or "SELF-REPORTED"), measured=c.get("evidence") or c.get("note") or "manual item (not machine-checked)")
        except Exception as exc:
            r.update(status="ERROR", measured=str(exc))
        res.append(r)
    return res
