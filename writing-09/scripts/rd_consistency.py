"""Source-consistency scan for rd_init.py (stdlib only). Not run directly.

Finds problems inside the supplied materials that a writer must not copy silently:
  SCOPE            figures/tables the instruction or supplied files put in scope
  MISSING-CAPTION  an in-scope figure/table whose caption is absent (only body text cites it, or nothing does)
  MISSING-FILE     a file listed in case.json that is not present
  IMPOSSIBLE-STAT  p outside [0, 1], |r| > 1, R2 > 1, negative SD/SEM
  SWAPPED-STAT     a (t, p) pair in one place appears with t and p exchanged in another (e.g. abstract vs table)
  N-MISMATCH       several different sample sizes (randomised / allocated / analysed) that the text must reconcile
  DUPLICATE-ROW    identical value strings printed for two different table rows (possible copy error)
Each issue = {"code", "loc", "msg"}; rd_init.py writes them to work/consistency.json and to the digest gaps.
"""
import os
import re

LABEL_RE = re.compile(r"(?:Fig(?:ure)?s?\.?|Table|Tab\.)\s*(S?\d+)(?:\s*(?:[-–—~至]|to|and|&|,|、|和|与)\s*(S?\d+))?", re.I)
ZH_LABEL_RE = re.compile(r"(图|表)\s*(S?\d+)(?:\s*(?:[-–—~至]|、|和|与)\s*(S?\d+))?")
BODY_START_RE = re.compile(r"^\s*(?:Fig(?:ure)?s?\.?|Table|图|表)\s*S?\d+[A-Za-z]?\s*[,(]?\s*(?:shows?|presents?|summari[sz]es?|"
                           r"illustrates?|depicts?|displays?|gives?|compares?|reports?|indicates?|demonstrates?|reveals?|lists?|"
                           r"is|are|was|were|and|also|further|plots?|provides?|显示|表明|给出|展示|"
                           r"可见|中|为|列出)\b", re.I)
NUM = r"(-?\d+(?:\.\d+)?|-?\.\d+)"
P_RE = re.compile(r"(?<![A-Za-z])[pP]\s*(?:-?value)?\s*[=<>≤≥]\s*" + NUM)
R_RE = re.compile(r"(?<![A-Za-z])(r|R\^?2|R²|r²)\s*=\s*" + NUM)
TP_RE = re.compile(r"\bt\s*(?:\(\s*\d+\s*\))?\s*=\s*" + NUM + r"\s*[,;]\s*[pP]\s*[=<>]\s*" + NUM)
N_RE = re.compile(r"(?:\b[nN]\s*=\s*(\d{1,5})\b)|(?:\b(\d{1,5})\s+(?:patients|participants|subjects|individuals|"
                  r"children|adults|women|men|mice|rats|animals|samples|cases|volunteers)\b)|(?:(\d{1,5})\s*(?:例|名|只|人))")
SDNEG_RE = re.compile(r"±\s*-\s*\d")


def _labels(text):
    out = []
    for m in LABEL_RE.finditer(text):
        kind = "Table" if m.group(0).lower().startswith("tab") else "Fig"
        a, b = m.group(1), m.group(2)
        out.append(f"{kind} {a}")
        if b and a.isdigit() and b.isdigit() and 0 < int(b) - int(a) < 15:
            out += [f"{kind} {k}" for k in range(int(a) + 1, int(b) + 1)]
        elif b:
            out.append(f"{kind} {b}")
    for m in ZH_LABEL_RE.finditer(text):
        kind = "Table" if m.group(1) == "表" else "Fig"
        a, b = m.group(2), m.group(3)
        out.append(f"{kind} {a}")
        if b and a.isdigit() and b.isdigit() and 0 < int(b) - int(a) < 15:
            out += [f"{kind} {k}" for k in range(int(a) + 1, int(b) + 1)]
    return out


def in_scope(instruction, supplied):
    labs = _labels(instruction or "")
    for f in supplied or []:
        m = re.search(r"(fig(?:ure)?|table|tab)[_\-\s]?(S?\d+)", os.path.basename(str(f)), re.I)
        if m:
            labs.append(("Table " if m.group(1).lower().startswith("tab") else "Fig ") + m.group(2))
    seen, out = set(), []
    for l in labs:
        if l not in seen:
            seen.add(l)
            out.append(l)
    return out


def _loc(u):
    return u.get("pid") or (u.get("file", "") + (f" p{u['page']}" if u.get("page") is not None else ""))


def _fl(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def scan(units, figures, instruction, case, case_dir):
    issues = []
    supplied = case.get("supplied_files") or case.get("files") or case.get("materials") or []
    if isinstance(supplied, dict):
        supplied = list(supplied.values())
    supplied = [s if isinstance(s, str) else (s.get("path") or s.get("file") or "") for s in supplied
                if isinstance(s, (str, dict))]
    scope = in_scope(instruction, supplied)
    body = [u for u in units if u.get("kind") != "reference" and not str(u.get("kind", "")).startswith("case:")]

    for s in supplied:
        if s and not os.path.exists(os.path.join(case_dir, s)) and not os.path.exists(s):
            issues.append({"code": "MISSING-FILE", "loc": "case.json", "msg": f"supplied file '{s}' is listed but not present: "
                           "do not describe its content; say it is missing and list it for the author."})

    # captions: a real caption unit starts with the label and is not a body sentence ("Fig N shows ...")
    for lab in scope:
        num = lab.split()[1]
        pat = re.compile(r"^\s*(?:" + ("Fig(?:ure)?s?\\.?|图" if lab.startswith("Fig") else "Table|Tab\\.|表")
                         + r")\s*" + re.escape(num) + r"(?![\d])", re.I)
        caps = [u for u in body if pat.match(u["text"]) and not BODY_START_RE.match(u["text"])]
        cites = [u for u in body if re.search(r"(?:Fig(?:ure)?s?\.?|Table|图|表)\s*" + re.escape(num) + r"(?![\d])",
                                              u["text"], re.I) and u not in caps]
        if lab.startswith("Fig"):
            cites = [u for u in cites if re.search(r"(?:Fig|图)", u["text"], re.I)]
        if not caps:
            where = ", ".join(_loc(u) for u in cites[:4]) or "nowhere in the text"
            issues.append({"code": "MISSING-CAPTION", "loc": lab, "msg": f"{lab} is in scope but the materials hold no caption "
                           f"for it (cited in: {where}). Say in the text that the caption is not supplied; describe {lab} only "
                           "through the cited body text; give no axis units, error-bar type, n or panel letters it does not state; "
                           "list it for author confirmation."})
            if lab in figures:
                figures[lab]["caption_missing"] = True
    # impossible statistics and (t, p) pairs
    pairs = []
    for u in body:
        t = u["text"]
        for m in P_RE.finditer(t):
            v = _fl(m.group(1))
            if re.match(r"\s*(?:[eE][-+]?\d|[x×]\s*10)", t[m.end():m.end() + 8]):
                continue  # scientific notation (4.3e-07, 2.1 × 10^-5) is a valid small P value
            if v is not None and (v > 1 or v < 0):
                issues.append({"code": "IMPOSSIBLE-STAT", "loc": _loc(u), "msg": f"'{t[max(0, m.start() - 40):m.end() + 10].strip()}': "
                               f"a P value of {m.group(1)} is impossible. Do not report it; say the source value is invalid "
                               "(check the table for the correct value) and list it for the author."})
        for m in R_RE.finditer(t):
            v = _fl(m.group(2))
            if v is not None and abs(v) > 1:
                issues.append({"code": "IMPOSSIBLE-STAT", "loc": _loc(u), "msg": f"'{m.group(0)}' exceeds 1 in magnitude: invalid; "
                               "flag it, do not interpret it."})
        if SDNEG_RE.search(t):
            issues.append({"code": "IMPOSSIBLE-STAT", "loc": _loc(u), "msg": "a negative spread after ± (SD/SEM cannot be negative)."})
        for m in TP_RE.finditer(t):
            pairs.append((m.group(1), m.group(2), u, t[max(0, m.start() - 50):m.end()].strip()))
    for tv, pv, u, ctx in pairs:
        a, b = _fl(tv), _fl(pv)
        if a is None or b is None or abs(a) == abs(b):
            continue
        swapped = re.compile(r"(?<![\d.])-?" + re.escape(pv.lstrip("-")) + r"\s*\|\s*" + re.escape(tv.lstrip("-")) + r"(?![\d])"
                             r"|\bt\s*=\s*-?" + re.escape(pv.lstrip("-")) + r"\s*[,;]\s*[pP]\s*[=<>]\s*" + re.escape(tv.lstrip("-")) + r"(?![\d])")
        for v in body:
            if v is u:
                continue
            sm = swapped.search(v["text"])
            if sm:
                issues.append({"code": "SWAPPED-STAT", "loc": f"{_loc(u)} vs {_loc(v)}", "msg": f"{_loc(u)} reports '{ctx[-60:]}' but "
                               f"{_loc(v)} prints '{sm.group(0)}' (t | p) for what looks like the same comparison: t and p appear "
                               f"exchanged. Use the table value ({_loc(v)}) and state the inconsistency; list it for the author."})
                break
    # sample sizes: only n with a design role (enrolled / randomised / analysed / required / per group), never
    # subgroup counts such as "subgroup (n = X, Y%)" or table cells
    ROLE = [("required", r"required|power|calculated|\u6837\u672c\u91cf"),
            ("randomised", r"randomi[sz]|allocated|assigned|\u968f\u673a"),
            ("enrolled", r"enrol|recruit|included|eligible|screened|\u7eb3\u5165|\u62db\u52df"),
            ("analysed", r"analy[sz]|after (?:the )?(?:dropout|withdraw|exclusion)|completed|final sample|per-protocol|intention|\u5206\u6790|\u5b8c\u6210"),
            ("withdrawn", r"withdr|drop|lost to|excluded|discontinu|\u8131\u843d|\u5254\u9664")]
    roles = {}
    for u in body:
        if u.get("kind") == "table":
            continue
        t = u["text"]
        for m in N_RE.finditer(t):
            v = m.group(1) or m.group(2) or m.group(3)
            if not v or not (2 <= int(v) <= 100000):
                continue
            if re.match(r"\s*[,;(]\s*\d+(?:\.\d+)?\s*%", t[m.end():m.end() + 12]):
                continue  # subgroup count with a percentage
            ctx = t[max(0, m.start() - 45):m.end() + 60]
            if re.search(r"group|arm|\u7ec4", t[max(0, m.start() - 30):m.end() + 15], re.I) and m.group(1):
                ctx = "per-group " + ctx
            pg = ctx.startswith("per-group ")
            for role, rx in ROLE:
                if re.search(rx, ctx, re.I):
                    roles.setdefault(role, {}).setdefault(v + (" per group" if pg else ""), set()).add(_loc(u))
                    break
    core = {v for r in ("randomised", "enrolled", "analysed") for v in roles.get(r, {})}
    if len(core) >= 2 or roles.get("withdrawn"):
        issues.append({"code": "N-MISMATCH", "loc": "materials", "msg": "candidate sample sizes (role guessed from nearby "
            "words: verify each in its paragraph before using the role label; 'per-group' counts are not totals): " + "; ".join(
            f"{r} " + ", ".join(f"{v} ({', '.join(sorted(l)[:2])})" for v, l in roles[r].items())
            for r, _ in ROLE if r in roles) + ". Use the analysed n for results and give the flow (enrolled -> "
            "randomised -> analysed, dropouts) once, in Methods-style wording in the first Results sentence."})
    # duplicated value strings in different table rows
    seen = {}
    for u in body:
        if u.get("kind") != "table":
            continue
        for row in u["text"].split("\n")[1:]:
            cells = [c.strip() for c in row.split("|")]
            vals = [c for c in cells[1:] if re.search(r"\d", c)]
            sig = re.findall(r"-?\d+(?:\.\d+)?\s*±\s*\d+(?:\.\d+)?|[dr]\s*=\s*-?\.?\d[\d.]*\s*,?\s*CI\s*\[[^\]]+\]", row)
            for sgl in sig:
                key = re.sub(r"\s+", "", sgl)
                lab = cells[0] or "(continuation row)"
                if key in seen and seen[key][1] != lab:
                    issues.append({"code": "DUPLICATE-ROW", "loc": f"{seen[key][0]} vs {_loc(u)}", "msg": f"'{sgl}' is printed "
                                   f"for '{seen[key][1]}' and again for '{lab}': possible copy error. Report it as printed, "
                                   "say the two rows are identical, do not interpret the duplicate; list for the author."})
                else:
                    seen.setdefault(key, (_loc(u), lab))
            _ = vals
    # de-duplicate messages
    out, keys = [], set()
    for i in issues:
        k = (i["code"], i["msg"][:90])
        if k not in keys:
            keys.add(k)
            out.append(i)
    return scope, out[:20]
