#!/usr/bin/env python3
"""Write /app/output/result.json from /input/case.json and check every contract file.

usage: finish.py [--case /input/case.json] [--out /app/output] [--extra KEY=VALUE ...]
For each output_contract key the value is the contract's file name (relative to the output root). The script
reports missing or empty files, PNG pixel size, and whether PDF/SVG files contain the text 'n =' or 'n='.
"""
import argparse
import json
import re
import struct
import sys
from pathlib import Path


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--case", default="/input/case.json")
    p.add_argument("--out", default="/app/output")
    p.add_argument("--extra", nargs="*", default=[])
    a = p.parse_args()
    case = json.loads(Path(a.case).read_text(encoding="utf-8"))
    out = Path(a.out)
    result = {"case_id": case["case_id"]}
    problems = []
    for key, spec in case.get("output_contract", {}).items():
        val = spec.get("value", key) if isinstance(spec, dict) else spec
        result[key] = val
        if isinstance(spec, dict) and spec.get("type", "path") != "path":
            continue
        f = out / val
        if not f.is_file() or f.stat().st_size == 0:
            problems.append(f"MISSING or empty: {f}")
            continue
        info = f"{f.name}: {f.stat().st_size} bytes"
        data = f.read_bytes()
        if f.suffix.lower() == ".png" and data[:8] == b"\x89PNG\r\n\x1a\n":
            w, h = struct.unpack(">II", data[16:24])
            info += f", {w}x{h} px"
        if f.suffix.lower() in (".svg", ".pdf"):
            txt = data.decode("latin-1")
            info += ", contains n label" if re.search(r"n\s*=\s*\d", txt) else ", n label text not found (fonts may be outlined)"
        print(info)
    for e in a.extra:
        k, _, v = e.partition("=")
        result[k] = v
    (out / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print("result.json:", json.dumps(result, ensure_ascii=False))
    for pr in problems:
        print(pr)
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
