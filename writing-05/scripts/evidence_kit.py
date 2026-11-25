#!/usr/bin/env python3
"""evidence_kit.py - claim ledger toolkit for evidence-driven academic writing.

Stdlib only (Python >= 3.8). Optional accelerators are used when present: pdftotext/pdftoppm (poppler),
pandoc, soffice/libreoffice, chromium/google-chrome. Every optional step degrades with an explicit note.

Subcommands
  init   read the case, index every source block with a stable id, write case_brief.md, sources.md and an
         honest skeleton result.json (status "in_progress") so a partial result exists from minute one.
  check  validate work/ledger.json (and work/draft.md when present): verbatim quotes, locators, numbers,
         strength-vs-wording, claim tags, untagged factual sentences. Prints a numbered fix list.
  build  run check, then assemble the three-part deliverable (claim list, evidence table, manuscript),
         result.json with every output_contract key, previews (DOCX, HTML, PDF when a renderer exists)
         and verification_report.md.
  find   search the source index: evidence_kit.py find "sample size" [--n 8]

Paths default to the container layout (/input, /app/work, /app/output) and can be overridden with
--input, --work, --out or the env vars EK_INPUT, EK_WORK, EK_OUT.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # sibling ek_* modules, any cwd, also under python3 -I

from ek_pages import cmd_find, cmd_get, cmd_outline, cmd_show
from ek_ingest import cmd_init
from ek_check import cmd_check
from ek_build import cmd_build


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input")
    ap.add_argument("--work")
    ap.add_argument("--out")
    sub = ap.add_subparsers(dest="cmd")
    s = sub.add_parser("init")
    s.add_argument("--force", action="store_true", help="overwrite an existing result.json with the skeleton")
    s = sub.add_parser("check")
    s.add_argument("--strict", action="store_true")
    s.add_argument("--no-partial", action="store_true", help="do not refresh result.json")
    s = sub.add_parser("build")
    s.add_argument("--no-render", action="store_true")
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
    s.add_argument("--n", type=int, default=8)
    # allow global options after the subcommand too
    argv = sys.argv[1:]
    glob = []
    rest = []
    i = 0
    while i < len(argv):
        if argv[i] in ("--input", "--work", "--out") and i + 1 < len(argv):
            glob += argv[i:i + 2]
            i += 2
        else:
            rest.append(argv[i])
            i += 1
    a = ap.parse_args(glob + rest)
    if a.cmd == "init":
        cmd_init(a)
    elif a.cmd == "check":
        cmd_check(a)
    elif a.cmd == "build":
        cmd_build(a)
    elif a.cmd == "show":
        cmd_show(a)
    elif a.cmd == "outline":
        cmd_outline(a)
    elif a.cmd == "get":
        cmd_get(a)
    elif a.cmd == "find":
        cmd_find(a)
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
