#!/usr/bin/env python3
"""srcdump: turn every case material into line-addressable text with stable locators (stdlib only).

Usage
  python3 srcdump.py                 # index /input, write /app/work/source/<file>.txt + ALL.txt, print the index
  python3 srcdump.py show NAME [--from N] [--to M] [--grep WORD]   # print part of one dump (NAME = dump file stem)
  python3 srcdump.py ids P101:P108   # material.json units by id range (or a single id / several ids)

Locators you can cite in records:
  material.json  ->  the unit id (paragraph_id / ref id), e.g. "C9-P103"
  PDF            ->  "file.pdf p2 L14" (page, line of `pdftotext -layout`)
  DOCX/TXT/MD/TEX/BIB/CSV -> "file L14" (line number; DOCX = paragraph number)
The model cannot see images: figures are known only from captions and text.
"""
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

import os
IN = Path(os.environ.get("SD_IN", "/input"))
DST = Path(os.environ.get("SD_DST", "/app/work/source"))
TEXT_EXT = {".txt", ".md", ".tex", ".bib", ".csv", ".tsv", ".ris", ".json", ".cls", ".sty", ".bst", ".yaml", ".yml", ".enw"}


def rd(p):
    return Path(p).read_text(encoding="utf-8", errors="replace")


def dump_material(p):
    try:
        d = json.loads(rd(p))
    except Exception:
        return None
    if not isinstance(d, dict) or not any(isinstance(d.get(k), list) for k in ("paragraphs", "units", "sections", "references")):
        return None
    L = []
    src = d.get("source") or {}
    if src:
        L.append("SOURCE: " + json.dumps(src, ensure_ascii=False)[:600])
    for k in ("paragraphs", "units", "sections"):
        for u in d.get(k) or []:
            if not isinstance(u, dict):
                continue
            uid = u.get("paragraph_id") or u.get("unit_id") or u.get("id") or "?"
            sec = u.get("section") or u.get("heading") or ""
            kind = u.get("kind") or u.get("type") or ""
            txt = (u.get("text") or u.get("content") or "").replace("\n", " / ")
            L.append("[%s] (%s%s) %s" % (uid, sec, ("; " + kind) if kind else "", txt))
    for r in d.get("references") or []:
        if isinstance(r, dict):
            rid = r.get("ref_id") or r.get("id") or "?"
            L.append("[%s] (reference) %s" % (rid, r.get("text") or json.dumps(r, ensure_ascii=False)))
    return L


def dump_pdf(p):
    try:
        out = subprocess.run(["pdftotext", "-layout", str(p), "-"], stdout=subprocess.PIPE, timeout=40).stdout.decode("utf-8", "replace")
    except Exception as e:
        return ["(pdftotext failed: %s) - try python fitz/pdfplumber" % e]
    L = []
    for pi, page in enumerate(out.split("\f"), 1):
        for li, ln in enumerate(page.splitlines(), 1):
            if ln.strip():
                L.append("p%d L%d: %s" % (pi, li, ln.rstrip()))
    if not L:
        L.append("(no text layer: scanned PDF; OCR with tesseract if installed, else record the gap)")
    return L


def dump_docx(p):
    try:
        x = zipfile.ZipFile(p).read("word/document.xml").decode("utf-8", "replace")
    except Exception as e:
        return ["(docx unreadable: %s)" % e]
    paras = re.findall(r"<w:p[ >].*?</w:p>", x, re.S)
    L = []
    for i, para in enumerate(paras, 1):
        t = "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", para))
        if t.strip():
            L.append("L%d: %s" % (i, t))
    return L


def dump_file(p):
    ext = p.suffix.lower()
    if ext == ".json":
        m = dump_material(p)
        if m is not None:
            return "material", m
    if ext == ".pdf":
        return "pdf", dump_pdf(p)
    if ext == ".docx":
        return "docx", dump_docx(p)
    if ext in TEXT_EXT or p.stat().st_size < 200000 and b"\0" not in p.read_bytes()[:2048]:
        return "text", ["L%d: %s" % (i, ln) for i, ln in enumerate(rd(p).splitlines(), 1)]
    return "binary", []


def index():
    DST.mkdir(parents=True, exist_ok=True)
    rows, allL, dataL = [], [], []
    for p in sorted(IN.rglob("*")):
        if not p.is_file():
            continue
        rel = str(p.relative_to(IN))
        if rel == "task.md":
            continue
        kind, L = dump_file(p)
        stem = re.sub(r"[^\w.-]", "_", rel)
        if L:
            (DST / (stem + ".txt")).write_text("\n".join(L) + "\n", encoding="utf-8")
            allL += ["### %s" % rel] + L
            if p.suffix.lower() not in (".tex", ".bib", ".cls", ".sty", ".bst", ".bbl", ".log") and rel != "case.json":
                dataL += ["### %s" % rel] + L
        rows.append((rel, kind, p.stat().st_size, len(L), stem))
    (DST / "ALL.txt").write_text("\n".join(allL) + "\n", encoding="utf-8")
    (DST / "DATA.txt").write_text("\n".join(dataL) + "\n", encoding="utf-8")
    print("INPUT FILES (file | kind | bytes | lines -> dump):")
    for rel, kind, sz, n, stem in rows:
        print("  %s | %s | %d | %d -> %s" % (rel, kind, sz, n, (DST / (stem + ".txt")) if n else "-"))
    total = sum(len(x) for x in allL)
    print("all dumps: %s (%d chars); material without LaTeX sources (used by texaudit numbers): %s" % (
        DST / "ALL.txt", total, DST / "DATA.txt"))
    if total < 7000:
        print("\n".join(allL))
    else:
        print("Too long to print at once: read the parts you need with `srcdump.py show NAME --from N --to M`, "
              "`srcdump.py ids A:B` or `grep -n WORD %s` (output over 8 KB is cut)." % (DST / "ALL.txt"))
    return 0


def show(args):
    name = args[0]
    fr, to, grep = 1, 10 ** 9, None
    for i, a in enumerate(args):
        if a == "--from":
            fr = int(args[i + 1])
        if a == "--to":
            to = int(args[i + 1])
        if a == "--grep":
            grep = args[i + 1].lower()
    cands = [p for p in DST.glob("*.txt") if p.stem == name or p.name == name or name in p.name]
    if not cands:
        print("no dump named %s; run srcdump.py first" % name)
        return 1
    for i, ln in enumerate(rd(cands[0]).splitlines(), 1):
        if fr <= i <= to and (grep is None or grep in ln.lower()):
            print(ln)
    return 0


def ids(args):
    want = []
    for a in args:
        for part in a.split(","):
            want.append(part.strip())
    allL = rd(DST / "ALL.txt").splitlines() if (DST / "ALL.txt").exists() else []
    units = [(re.match(r"\[([^\]]+)\]", ln).group(1), ln) for ln in allL if re.match(r"\[([^\]]+)\]", ln)]
    order = [u for u, _ in units]
    for w in want:
        if ":" in w:
            a, b = w.split(":", 1)
            ia = next((i for i, u in enumerate(order) if u == a or u.endswith("-" + a)), None)
            ib = next((i for i, u in enumerate(order) if u == b or u.endswith("-" + b)), None)
            if ia is None or ib is None:
                print("range %s not found" % w)
                continue
            for i in range(ia, ib + 1):
                print(units[i][1])
        else:
            for u, ln in units:
                if u == w or u.endswith("-" + w):
                    print(ln)
    return 0


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a:
        sys.exit(index())
    if a[0] in ("-h", "--help"):
        print(__doc__)
        sys.exit(0)
    sys.exit(show(a[1:]) if a[0] == "show" else ids(a[1:]) if a[0] == "ids" else 2)
