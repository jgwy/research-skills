#!/usr/bin/env python3
"""Unpack a benchmark case into a runnable case directory: python3 bench/unpack.py bench/B1-repair DEST
(LaTeX/BibTeX files are stored inside project_files.json because the skill bundle allows only text formats
md/py/json/csv/txt/html/sh)."""
import json
import shutil
import sys
from pathlib import Path

src, dst = Path(sys.argv[1]), Path(sys.argv[2])
dst.mkdir(parents=True, exist_ok=True)
for p in src.iterdir():
    if p.name == "project_files.json":
        for rel, text in json.loads(p.read_text(encoding="utf-8"))["files"].items():
            q = dst / rel
            q.parent.mkdir(parents=True, exist_ok=True)
            q.write_text(text, encoding="utf-8")
    elif p.is_file():
        shutil.copy2(p, dst / p.name)
print("unpacked %s -> %s" % (src, dst))
