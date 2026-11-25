#!/bin/sh
# Exception tests: derive broken variants of the synthetic example and show how the kit behaves on each.
# Usage: sh tests/exceptions.sh   (from the skill directory; python3 only; prints one PASS/FAIL line per scenario)
HERE=$(cd "$(dirname "$0")/.." && pwd)
python3 - "$HERE" <<'PY'
import json, os, re, shutil, subprocess, sys, tempfile
H = sys.argv[1]
KIT = os.path.join(H, "scripts", "intro_kit.py")
EX = os.path.join(H, "examples", "minimal")
case0 = json.load(open(os.path.join(EX, "input", "case.json")))
mat0 = json.load(open(os.path.join(EX, "input", "material.json")))
ledger0 = open(os.path.join(EX, "work", "ledger.txt")).read()
draft0 = open(os.path.join(EX, "work", "draft.md")).read()
ok_all = True


def run(name, case, files, steps, expect):
    global ok_all
    d = tempfile.mkdtemp(prefix="ikx_")
    inp = os.path.join(d, "in")
    os.makedirs(inp)
    json.dump(case, open(os.path.join(inp, "case.json"), "w"), ensure_ascii=False)
    for fn, content in files.items():
        mode = "wb" if isinstance(content, bytes) else "w"
        with open(os.path.join(inp, fn), mode) as fh:
            fh.write(content)
    base = [sys.executable, KIT, "--input", inp, "--work", os.path.join(d, "work"), "--out", os.path.join(d, "out")]
    out = ""
    for st in steps:
        if st[0] == "write":
            os.makedirs(os.path.join(d, "work"), exist_ok=True)
            open(os.path.join(d, "work", st[1]), "w").write(st[2])
            continue
        r = subprocess.run(base + list(st), capture_output=True, text=True)
        out += r.stdout + r.stderr
    res = {}
    try:
        res = json.load(open(os.path.join(d, "out", "result.json")))
    except Exception:
        pass
    good = all(re.search(e, out + json.dumps(res, ensure_ascii=False)) for e in expect)
    ok_all &= good
    print("%s  %-34s result.json=%s status=%s" % ("PASS" if good else "FAIL", name, bool(res), res.get("status")))
    shutil.rmtree(d, ignore_errors=True)


full = [("init",), ("write", "ledger.jsonl", ledger0), ("write", "draft.md", draft0), ("build", "--no-render")]
run("baseline synthetic example", case0, {"material.json": json.dumps(mat0)}, full, [r"status=complete"])
m = dict(mat0, references=[])
run("empty reference list", case0, {"material.json": json.dumps(m)}, [("init",), ("refs",)],
    [r"NO REFERENCE LIST", r"never invent references"])
run("no material file at all", case0, {}, [("init",), ("build", "--no-render")],
    [r"indexed blocks: 0", r'"status": "partial"'])
m = json.loads(json.dumps(mat0))
m["paragraphs"][1]["text"] += " Later work extended this [5]."
run("citation missing from the list", case0, {"material.json": json.dumps(m)}, [("init",), ("refs",)],
    [r"ref 5: cited in the text but absent from the reference list"])
c = dict(case0, task_instruction=case0["task_instruction"] + " Use APA author-year citations.")
run("author-year style requested", c, {"material.json": json.dumps(mat0)}, full, [r"\(Alpha et al\., 2001\)"])
c = dict(case0, task_instruction="请为该研究撰写中文引言与相关工作（约100-300字）。")
run("Chinese instruction, English source", c, {"material.json": json.dumps(mat0)}, [("init",)],
    [r"instruction language: zh"])
bad = draft0.replace("[K1]", "[K9]") + "\nThis is the first filter ever built, according to the material [K2].\n"
run("bad tag, overclaim, process words", case0, {"material.json": json.dumps(mat0)},
    [("init",), ("write", "ledger.jsonl", ledger0), ("write", "draft.md", bad), ("build", "--no-render")],
    [r"unknown tag", r"overclaim", r"process language", r"status=partial"])
txt = "## Introduction\n\n" + "\n\n".join(p["text"] for p in mat0["paragraphs"][1:3]) + \
      "\n\n## Results\n\n" + mat0["paragraphs"][3]["text"] + "\n\n## References\n\n" + \
      "\n".join(r["text"] for r in mat0["references"])
run("plain-text paper, no material.json", case0, {"paper.md": txt}, [("init",), ("refs",)],
    [r"reference list entries: 4", r"\[4\] Zeta"])
run("PDF without text layer (fake)", case0, {"scan.pdf": b"%PDF-1.4\n%nothing extractable\n"}, [("init",)],
    [r"(little extractable text|no PDF text extractor|pdftotext failed|scan\.pdf)"])
print("ALL PASS" if ok_all else "SOME FAILED")
PY
