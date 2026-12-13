#!/usr/bin/env python3
"""slidekit CLI. Usage (paths are the runtime defaults; DECK_IN/DECK_WORK/DECK_OUT override them):

  python3 deck.py intake                 inventory /input, inspect template + starting deck, extract source text,
                                         write /app/work/deck/intake.json and a placeholder /app/output/result.json
  python3 deck.py text --pages 3-4       print source text with locators (keep each call <= ~7000 chars)
  python3 deck.py find "regex" ...       find exact numbers/phrases with their page locator
  python3 deck.py figure PAGE "Figure N" crop a figure from the first PDF by caption (preview of what build does)
  python3 deck.py build [plan.json]      build the deck from /app/work/plan.json, run checks, export PDF/PNG,
                                         write result.json and all records
  python3 deck.py finalize               finish a PDF export that was still running, re-run render checks
  python3 deck.py check                  print the current compliance checks from result.json
  python3 deck.py doctor                 report which tools are available (python-pptx, soffice, poppler, fitz)
"""
import json
import os
import shutil
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def doctor():
    out = {}
    for mod in ("pptx", "fitz", "PIL", "lxml", "pdfplumber"):
        try:
            __import__(mod)
            out[mod] = "ok"
        except Exception as e:
            out[mod] = f"missing ({type(e).__name__})"
    import render
    out["soffice"] = render._soffice() or "missing"
    for b in ("pdftotext", "pdftoppm", "pdffonts", "pdfimages", "fc-list"):
        out[b] = shutil.which(b) or "missing"
    print(json.dumps(out, indent=1))
    if out["pptx"] != "ok":
        print("python-pptx missing: try `pip install --user python-pptx` (offline images may refuse); otherwise "
              "run `python3 deck.py build-fallback` which writes a template-based PPTX with stdlib only.")


def main():
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        return
    cmd, argv = sys.argv[1], sys.argv[2:]
    if cmd == "intake":
        import sources
        sources.intake(argv)
    elif cmd == "text":
        import sources
        sources.cmd_text(argv)
    elif cmd == "find":
        import sources
        sources.cmd_find(argv)
    elif cmd == "figure":
        import figures
        from common import wpath, load_json, IN
        it = load_json(wpath("intake.json"))
        pdf = next((os.path.join(IN, s["file"]) for s in it["sources"] if s.get("kind") == "pdf"), None)
        if len(argv) > 2:
            pdf = argv[2] if os.path.exists(argv[2]) else os.path.join(IN, argv[2])
        r = figures.crop(pdf, int(argv[0]), argv[1] if len(argv) > 1 else None, out=wpath("figs", f"probe_p{argv[0]}.png"))
        print(json.dumps(r))
    elif cmd == "build":
        force = os.environ.get("DECK_FORCE_FALLBACK") or \
            os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), "FORCE_FALLBACK.txt"))
        try:
            if force:
                raise ImportError("fallback forced")
            import pptx  # noqa: F401
            import lxml  # noqa: F401
        except ImportError:
            print("python-pptx not importable -> using the stdlib fallback builder")
            import fallback
            fallback.build(argv)
            return
        import build
        build.build(argv)
    elif cmd == "build-fallback":
        import fallback
        fallback.build(argv)
    elif cmd == "finalize":
        import build
        print(build.finish_export(max_wait=50))
    elif cmd == "check":
        from common import opath, load_json
        r = load_json(opath("result.json"))
        print("status:", r.get("status"))
        for c in r.get("compliance_checks", []):
            print(f"{c['result'].upper():7s} {c['check']}: {str(c.get('detail'))[:220]}")
    elif cmd == "doctor":
        doctor()
    else:
        print(__doc__)
        sys.exit(2)


if __name__ == "__main__":
    main()
