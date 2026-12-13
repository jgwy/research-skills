#!/usr/bin/env python3
"""npkit: build verifiable nanopublications from a paper (Python 3 standard library only).

Commands:
  init               index /input (case.json + material.json / PDF / DOCX / XML / text), provenance metadata, brief,
                     skeleton /app/output/result.json
  show N [--refs]    page N of the source text (< 7000 chars per page)
  layout P [--part K] column-preserving text of PDF page P (tables; read-only aid)
  outline N          one line per block (long material); get ID [ID ...] prints full blocks; find "terms"
  check              verify the assertion batches in /app/work/assertions/*.json; refresh a partial result.json
  build              final checks + exports (TriG, N-Quads, JSON-LD, CSV, report .md/.html, qc_report.json, result.json)
Paths default to /input, /app/work, /app/output (override with --input/--work/--out or NP_INPUT/NP_WORK/NP_OUT)."""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from np_util import VERSION  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(prog="npkit", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input")
    ap.add_argument("--work")
    ap.add_argument("--out")
    ap.add_argument("--version", action="version", version="npkit " + VERSION)
    sub = ap.add_subparsers(dest="cmd")
    s = sub.add_parser("init")
    s.add_argument("--force", action="store_true", help="overwrite an existing result.json skeleton")
    s = sub.add_parser("show")
    s.add_argument("page", type=int, nargs="?", default=1)
    s.add_argument("--refs", action="store_true")
    s = sub.add_parser("outline")
    s.add_argument("page", type=int, nargs="?", default=1)
    s.add_argument("--width", type=int, default=110)
    s = sub.add_parser("get")
    s.add_argument("ids", nargs="+")
    s = sub.add_parser("find")
    s.add_argument("query")
    s.add_argument("-n", type=int, default=8)
    s = sub.add_parser("layout")
    s.add_argument("page", type=int)
    s.add_argument("--part", type=int, default=1)
    s.add_argument("--file")
    sub.add_parser("check")
    sub.add_parser("build")
    a = ap.parse_args(argv)
    for k in ("input", "work", "out"):
        if getattr(a, k):
            setattr(a, k, os.path.abspath(getattr(a, k)))
    if a.cmd == "init":
        from np_ingest import cmd_init
        cmd_init(a)
    elif a.cmd == "show":
        from np_pages import cmd_show
        cmd_show(a)
    elif a.cmd == "outline":
        from np_pages import cmd_outline
        cmd_outline(a)
    elif a.cmd == "get":
        from np_pages import cmd_get
        cmd_get(a)
    elif a.cmd == "find":
        from np_pages import cmd_find
        cmd_find(a)
    elif a.cmd == "layout":
        from np_pages import cmd_layout
        cmd_layout(a)
    elif a.cmd == "check":
        from np_check import cmd_check
        cmd_check(a)
    elif a.cmd == "build":
        from np_export import cmd_build
        cmd_build(a)
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
