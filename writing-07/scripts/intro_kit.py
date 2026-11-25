#!/usr/bin/env python3
"""intro_kit.py - evidence-bound introduction and related-work writing toolkit.

Stdlib only (Python >= 3.8). Optional: pandoc, soffice/libreoffice, chromium, xelatex, pdftoppm for previews.

Subcommands
  init      index /input (case.json, material.json, PDF, DOCX, text), parse the reference list, map every in-text
            citation to its verbatim citing sentence, write case_brief.md and a skeleton result.json.
  refs [N]  compact reference table: number, first author, year, title, where the material cites it.
  ctx N ..  the reference entry plus every verbatim sentence of the material that cites reference N
            (accepts 3 7 12-15).
  show N / outline N / get ID .. / find "term"   page through the material.
  own [N]   full text of the paper's own evidence: abstract, results, tables, figure captions, discussion.
  design    sentences outside the Introduction that state design descriptors (intensity, schedule, sample,
            setting, parameters), grouped so conflicting descriptions are seen side by side.
  seeds [N] every citing sentence as a seed S<k> (refs, block, verbatim text); ledger items cite them with "from".
  check     validate /app/work/ledger.jsonl and /app/work/draft.md; refreshes a partial result.json.
  build     check, then write the clean manuscript with real citations, reference list, verification tables,
            CSVs, DOCX/HTML/PDF/PNG previews and result.json.

Paths default to /input, /app/work, /app/output; override with --input/--work/--out or IK_INPUT/IK_WORK/IK_OUT.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # sibling ik_* modules, any cwd, also under python3 -I

from ik_pages import cmd_design, cmd_find, cmd_get, cmd_outline, cmd_own, cmd_show
from ik_ingest import cmd_init
from ik_refs import cmd_ctx, cmd_refs, cmd_seeds
from ik_check import cmd_check
from ik_build import cmd_build


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input")
    ap.add_argument("--work")
    ap.add_argument("--out")
    sub = ap.add_subparsers(dest="cmd")
    s = sub.add_parser("init")
    s.add_argument("--force", action="store_true", help="overwrite an existing result.json with the skeleton")
    s = sub.add_parser("refs")
    s.add_argument("page", type=int, nargs="?", default=1)
    s = sub.add_parser("ctx")
    s.add_argument("nums", nargs="+")
    s = sub.add_parser("seeds")
    s.add_argument("page", type=int, nargs="?", default=1)
    s.add_argument("--width", type=int, default=260)
    s = sub.add_parser("own")
    s.add_argument("page", type=int, nargs="?", default=1)
    sub.add_parser("design")
    s = sub.add_parser("check")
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
    argv = sys.argv[1:]
    glob, rest, i = [], [], 0
    while i < len(argv):
        if argv[i] in ("--input", "--work", "--out") and i + 1 < len(argv):
            glob += argv[i:i + 2]
            i += 2
        else:
            rest.append(argv[i])
            i += 1
    a = ap.parse_args(glob + rest)
    fn = {"init": cmd_init, "refs": cmd_refs, "ctx": cmd_ctx, "seeds": cmd_seeds, "own": cmd_own, "design": cmd_design, "check": cmd_check, "build": cmd_build, "show": cmd_show,
          "outline": cmd_outline, "get": cmd_get, "find": cmd_find}.get(a.cmd)
    if fn:
        fn(a)
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
