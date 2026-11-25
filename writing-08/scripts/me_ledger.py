#!/usr/bin/env python3
"""Step 2: validate work/elements.json (the element ledger) against the sources and write work/ledger.json.

Usage: python3 -B me_ledger.py [--work /app/work]

Checks (E = fix before writing the sections, W = fix or accept):
 E-JSON            elements.json missing or not valid JSON (position printed)
 E-SRC-UNKNOWN     a locator that does not exist in the materials (use the digest's ids: C01-P012, file.yaml:L7)
 E-VALUE-NOT-IN-SOURCE  a number in value/size/split that none of the cited sources contains (fabrication guard)
 E-MISSING-HAS-VALUE    status missing/author-confirm but value carries a number no source contains
 W-CONFLICT-UNHANDLED   a cross-source conflict found by me_init.py that no element or question cites
 W-MIN-*           fewer items than a complete chapter needs (steps 4, repro 5, limitations 3, one question per gap)
 W-STEP-FIELDS     a step without input / action / output / check
 W-LIMIT-GENERIC   a limitation without a concrete scenario
Writes work/ledger.json = elements + for every locator the verbatim source text (verified).
"""
import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from me_common import DEFAULT_WORK, elapsed_note, norm_text, parse_numbers, read_json, read_text, write_json  # noqa: E402

SECTIONS = ("steps", "setup", "parameters", "datasets", "controls", "reproducibility", "limitations", "questions", "changes")
WORDNUM = {1: "one|single|一", 2: "two|twice|both|double|duplicate|两|二|双", 3: "three|triplicate|third|三", 4: "four|四",
           5: "five|五", 6: "six|六", 7: "seven|七", 8: "eight|八", 9: "nine|九", 10: "ten|十", 12: "twelve|十二"}
PID_RE = re.compile(r"\b([A-Za-z]{1,4}\d{1,3}(?:-S\d+)?-P\d{2,4})\b")
FILELINE_RE = re.compile(r"([^\s\[\](),;]+?)\s*[:#]\s*(?:L|line\s*)?(\d+)(?:\s*[-–]\s*L?(\d+))?$", re.I)


def load_units(work):
    by_loc, by_file_line = {}, {}
    try:
        with open(os.path.join(work, "units.jsonl"), encoding="utf-8") as f:
            for line in f:
                u = json.loads(line)
                by_loc[u["loc"]] = u
                m = re.match(r"^(.*):L(\d+)$", u["loc"])
                if m:
                    by_file_line[(m.group(1), int(m.group(2)))] = u
                m = re.match(r"^(.*):R(\d+)$", u["loc"])
                if m:
                    by_file_line[(m.group(1), -int(m.group(2)))] = u
    except OSError:
        pass
    return by_loc, by_file_line


def resolve(loc, by_loc, by_file_line):
    """Return list of units for a locator string, [] when unknown, None for 'author'."""
    s = str(loc).strip().strip("[]").strip()
    if not s:
        return []
    if re.match(r"^(author|作者|author[- ]confirm|n/?a|none|无)$", s, re.I):
        return None
    if s in by_loc:
        return [by_loc[s]]
    m = PID_RE.search(s)
    if m and m.group(1) in by_loc:
        return [by_loc[m.group(1)]]
    m = re.match(r"^(.*?)\s*[:#]\s*R(\d+)$", s)
    if m:
        u = by_file_line.get((os.path.basename(m.group(1)), -int(m.group(2))))
        return [u] if u else []
    m = FILELINE_RE.search(s)
    if m:
        f = os.path.basename(m.group(1))
        a, b = int(m.group(2)), int(m.group(3) or m.group(2))
        out = [by_file_line[(f, i)] for i in range(a, min(b, a + 30) + 1) if (f, i) in by_file_line]
        return out
    for k, u in by_loc.items():
        if s and (k.endswith(s) or s.endswith(k)) and len(s) > 4:
            return [u]
    return []


def num_in(n, text):
    """Number n (parse_numbers dict) appears in text (same value at its precision, or as a number word)."""
    glued = re.sub(r"(?<=[A-Za-z\[\]{}=])(?=\d)", " ", text)
    for m in parse_numbers(text) + (parse_numbers(glued) if glued != text else []):
        half = 0.5 * 10 ** (-n["decimals"]) + 1e-12
        if abs(m["value"] - n["value"]) <= half or abs(abs(m["value"]) - abs(n["value"])) <= half:
            return True
        if n["value"] != 0 and abs(m["value"] - n["value"]) <= 1e-9 * abs(n["value"]):
            return True
    v = n["value"]
    if v == int(v) and int(v) in WORDNUM and re.search(r"(?i)(?<![a-z])(" + WORDNUM[int(v)] + r")(?![a-z])", text):
        return True
    return False


def value_numbers(s):
    s = norm_text(str(s or ""))
    s = re.sub(r"\b[A-Za-z]{1,8}-\d+[A-Za-z]?\b", " ", s)  # IL-6, CD-31
    s = re.sub(r"\b[A-Za-z]+\d+[A-Za-z0-9]*\b", " ", s)    # B12, k8s, v3
    return parse_numbers(s)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default=DEFAULT_WORK)
    a = ap.parse_args()
    work = a.work
    path = os.path.join(work, "elements.json")
    raw = read_text(path)
    if not raw.strip():
        print(f"E-JSON: {path} is missing or empty. Write it (schema: templates/elements_schema.md), then rerun.")
        return
    try:
        el = json.loads(raw)
    except ValueError as e:
        print(f"E-JSON: elements.json is not valid JSON: {e}. Fix that spot and rerun.")
        return
    if isinstance(el, list):
        el = {"parameters": el}
    # short form: keep the pre-filled parameter rows and only patch / drop / add (saves output tokens)
    if el.get("parameters") in (None, "draft", "from_draft") or el.get("parameters_patch") or el.get("parameters_add") \
            or el.get("parameters_drop"):
        base = el.get("parameters") if isinstance(el.get("parameters"), list) else \
            (read_json(os.path.join(work, "elements_draft.json"), {}) or {}).get("parameters", [])
        drop = {str(x) for x in el.pop("parameters_drop", []) or []}
        patch = el.pop("parameters_patch", {}) or {}
        rows = []
        for p in base:
            if str(p.get("id")) in drop:
                continue
            if str(p.get("id")) in patch and isinstance(patch[str(p.get("id"))], dict):
                p = dict(p, **patch[str(p.get("id"))])
            rows.append(p)
        rows += [p for p in el.pop("parameters_add", []) or [] if isinstance(p, dict)]
        el["parameters"] = rows
    by_loc, by_fl = load_units(work)
    state = read_json(os.path.join(work, "me_state.json"), {}) or {}
    align = read_json(os.path.join(work, "align.json"), {}) or {}
    cov = read_json(os.path.join(work, "coverage.json"), {}) or {}
    issues = []

    def add(code, eid, msg):
        issues.append({"code": code, "id": eid, "msg": msg})

    cited = set()
    n_src = n_src_ok = 0
    for sec in SECTIONS:
        items = el.get(sec) or []
        if isinstance(items, dict):
            items = [dict(v, id=k) if isinstance(v, dict) else {"id": k, "value": v} for k, v in items.items()]
        el[sec] = items
        for i, it in enumerate(items):
            if not isinstance(it, dict):
                items[i] = it = {"id": f"{sec[:1].upper()}{i + 1}", "value": str(it)}
            it.setdefault("id", f"{sec[:1].upper()}{i + 1}")
            srcs = it.get("src") or []
            if isinstance(srcs, str):
                srcs = [x for x in re.split(r"[;,]\s*|\s+\+\s+", srcs) if x.strip()]
            it["src"] = srcs
            texts, resolved = [], []
            for s in srcs:
                us = resolve(s, by_loc, by_fl)
                if us is None:
                    resolved.append({"loc": "author", "quote": None, "verified": None})
                    continue
                n_src += 1
                if not us:
                    add("E-SRC-UNKNOWN", it["id"], f"locator '{s}' not found in the materials")
                    resolved.append({"loc": s, "quote": None, "verified": False})
                    continue
                n_src_ok += 1
                for u in us:
                    cited.add(u["loc"])
                    texts.append(u["text"])
                    resolved.append({"loc": u["loc"], "quote": re.sub(r"\s+", " ", u["text"])[:300], "verified": True})
            it["_sources"] = resolved
            if sec in ("questions", "changes", "limitations", "steps"):
                continue
            status = str(it.get("status") or "sourced").lower()
            fields = [it.get("value"), it.get("size"), it.get("split"), it.get("version")]
            src_text = "\n".join(texts)
            for fv in fields:
                for n in value_numbers(fv):
                    if src_text and num_in(n, src_text):
                        continue
                    if status in ("derived",):
                        add("W-DERIVED", it["id"], f"{n['raw']} is computed: keep the formula in 'note'")
                        continue
                    code = "E-MISSING-HAS-VALUE" if status in ("missing", "author-confirm") else "E-VALUE-NOT-IN-SOURCE"
                    add(code, it["id"], f"'{n['raw']}' in {it.get('name') or it.get('item') or sec} is not in the cited "
                        f"source(s) {srcs or '(none)'}: cite the source that has it, or empty the value and add a question")
    # step fields, limitations
    for s in el.get("steps", []):
        miss = [k for k in ("input", "action", "output", "check") if not str(s.get(k) or "").strip()]
        if miss:
            add("W-STEP-FIELDS", s["id"], f"step lacks {miss} (write 'not reported' and add a question if unknown)")
    for l in el.get("limitations", []):
        if len(str(l.get("scenario") or "")) < 25:
            add("W-LIMIT-GENERIC", l["id"], "limitation needs a concrete failure scenario (what breaks, under which condition)")
    mins = {"steps": 4, "reproducibility": 5, "limitations": 3}
    for k, n in mins.items():
        if len(el.get(k) or []) < n:
            add(f"W-MIN-{k.upper()}", "-", f"{len(el.get(k) or [])} {k}; a complete chapter needs >= {n}")
    if not el.get("datasets"):
        add("W-MIN-DATASETS", "-", "no datasets/sample sets described")
    if not el.get("controls"):
        add("W-MIN-CONTROLS", "-", "no control/baseline/comparison described (if none exists, say so in one item)")
    # conflicts and gaps handled?
    qtext = json.dumps(el.get("questions", []) + el.get("parameters", []) + el.get("setup", []), ensure_ascii=False)
    for c in align.get("conflicts", []):
        if c["a_loc"] not in qtext and c["b_loc"] not in qtext and not any(x in qtext for x in c.get("also", [])):
            add("W-CONFLICT-UNHANDLED", "-", f"conflict {c['param']} {c['a_value']} [{c['a_loc']}] vs {c['b_value']} "
                f"[{c['b_loc']}] is not cited by any parameter (status conflict) or question")
    gaps = [c for c in cov.get("items", []) if c["status"] != "found"]
    if len(el.get("questions") or []) < len(gaps) + len(align.get("conflicts", [])):
        add("W-MIN-QUESTIONS", "-", f"{len(el.get('questions') or [])} questions for {len(gaps)} coverage gaps + "
            f"{len(align.get('conflicts', []))} conflicts: one question per gap/conflict")
    el["_check"] = {"sources": n_src, "sources_resolved": n_src_ok, "issues": issues}
    write_json(os.path.join(work, "ledger.json"), el)
    ne = sum(1 for i in issues if i["code"].startswith("E"))
    counts = {k: len(el.get(k) or []) for k in SECTIONS}
    print(f"me_ledger: {ne} errors, {len(issues) - ne} warnings; locators resolved {n_src_ok}/{n_src}; items {counts}")
    for i in sorted(issues, key=lambda x: not x["code"].startswith("E"))[:30]:
        print(f"  {i['code']} [{i['id']}] {i['msg']}")
    if ne:
        print("Fix the E- items in work/elements.json and rerun me_ledger.py (same bash call), then write the sections.")
    else:
        Lt = state.get("length")
        budget = ""
        if Lt:
            mid = (Lt["min"] + Lt["max"]) // 2
            unit = "Chinese characters" if Lt["unit"] == "zh_chars" else "words"
            budget = (f" Length budget: about {mid} {unit} of prose in total (tables do not count; allowed {Lt['min']}-"
                      f"{Lt['max']}), i.e. about {mid // 7} per section for 7 sections. Do not exceed it.")
        print("Next: write ALL section files under work/sections/ in ONE step (see SKILL.md), then run me_finalize.py."
              + budget)
    print(elapsed_note(work))


if __name__ == "__main__":
    main()
