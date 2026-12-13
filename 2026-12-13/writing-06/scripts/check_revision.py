"""Compare a revised manuscript with its original before delivery.

Usage: python3 check_revision.py ORIGINAL REVISED [--locks locks.json] [--work /app/work]

Hard failures (exit 1): a lock string or a quotation of the original is missing
from the revision, the revision is empty, or a paragraph count change exceeds one.
Warnings (exit 0, read every one): numbers that disappeared or appeared, removed
sentences that carried a null result, a design or scope limit, or a future step,
and a change of script (Chinese vs. Latin). Writes WORK/check.txt and appends a
step to WORK/run_record.json when it exists.
"""
import argparse
import json
import re
from collections import Counter
from pathlib import Path

NUM_RE = r"\d+(?:\.\d+)?"
QUOTE_RE = r"“[^”]{2,}”|「[^」]{2,}」|\"[^\"\n]{6,}\""
KEEP_CUES = {
    "null result": r"无(统计学)?(显著)?差异|差异无统计学意义|未见|no (statistically )?significant|did not|not significant",
    "design limit": r"非随机|观察性|体外|横断面|关联|non-?random|observational|in vitro|cross-sectional|association",
    "scope/measurement limit": r"仅|未测量|未纳入|未能|只有|单一|only|not measured|not included|unknown|single",
    "future step": r"未来|今后|下一步|后续|next step|future|should be tested|will test",
}


def paragraphs(t):
    return [p for p in re.split(r"\n\s*\n|\r?\n", t) if p.strip()]


def sentences(t):
    parts = re.split(r"(?<=[。！？；!?;])|(?<=[.!?])\s+(?=[A-Z\"“])", t)
    return [p.strip() for p in parts if p and p.strip()]


def cjk_ratio(t):
    letters = [c for c in t if c.isalpha()]
    return sum(1 for c in letters if "一" <= c <= "鿿") / max(1, len(letters))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("original")
    ap.add_argument("revised")
    ap.add_argument("--locks", help="JSON array of strings that must survive verbatim")
    ap.add_argument("--work", default="/app/work")
    a = ap.parse_args()
    o = Path(a.original).read_text(encoding="utf-8")
    r = Path(a.revised).read_text(encoding="utf-8")
    fails, warns = [], []
    if not r.strip():
        fails.append("revision is empty")
    locks = json.loads(Path(a.locks).read_text(encoding="utf-8")) if a.locks else []
    for q in re.findall(QUOTE_RE, o):
        if q not in locks:
            locks.append(q)
    for s in locks:
        if s not in r:
            fails.append(f"lock/quotation not verbatim in revision: {s[:80]}")
    po, pr = len(paragraphs(o)), len(paragraphs(r))
    if abs(po - pr) > 1:
        fails.append(f"paragraph count changed {po} -> {pr}")
    elif po != pr:
        warns.append(f"paragraph count changed {po} -> {pr}")
    no, nr = Counter(re.findall(NUM_RE, o)), Counter(re.findall(NUM_RE, r))
    lost = no - nr
    new = nr - no
    if lost:
        warns.append("numbers lost (confirm each was redundant, not data): " + " ".join(sorted(lost.elements())))
    if new:
        warns.append("numbers added (each must be in the record): " + " ".join(sorted(new.elements())))
    kept = set(sentences(r))
    for s in sentences(o):
        if s in kept:
            continue
        hits = [k for k, pat in KEEP_CUES.items() if re.search(pat, s, re.I)]
        if hits:
            warns.append(f"changed/removed sentence carried {', '.join(hits)}; confirm its content survives: {s[:120]}")
    if abs(cjk_ratio(o) - cjk_ratio(r)) > 0.3:
        warns.append("script of the revision differs from the original; check the requested language")
    ratio = len(r) / max(1, len(o))
    report = [f"length original {len(o)} chars, revised {len(r)} chars, ratio {ratio:.2f}",
              f"paragraphs {po} -> {pr}", f"locks/quotations checked: {len(locks)}"]
    report += [f"FAIL: {x}" for x in fails] + [f"WARN: {x}" for x in warns]
    report.append("RESULT: " + ("FAIL" if fails else "PASS (read the warnings)"))
    text = "\n".join(report)
    print(text)
    work = Path(a.work)
    if work.is_dir():
        (work / "check.txt").write_text(text + "\n", encoding="utf-8")
        rec = work / "run_record.json"
        if rec.exists():
            d = json.loads(rec.read_text(encoding="utf-8"))
            d.setdefault("steps", []).append({"step": "check", "command": f"python3 scripts/check_revision.py {a.original} {a.revised}" + (f" --locks {a.locks}" if a.locks else ""), "result": "FAIL" if fails else "PASS", "warnings": len(warns)})
            rec.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    raise SystemExit(1 if fails else 0)


if __name__ == "__main__":
    main()
