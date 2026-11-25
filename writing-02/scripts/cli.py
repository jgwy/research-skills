#!/usr/bin/env python3
"""cli: agent tool limits that every pwkit CLI respects.

* A bash tool call times out after 60 s. Each CLI run stays inside PWKIT_TIME_BUDGET (default 50 s): every
  subprocess gets `tleft(cap)` seconds at most, so a slow converter fails over to the next route instead of
  killing the whole call. For a longer job, run the CLI in the background and poll its output file.
* Long tool results may be truncated. `emit()` prints at most PWKIT_STDOUT_MAX
  (default 3500) chars and spills the full text to a file under /app/work/pwkit_out (or $PWKIT_OUT), naming it.
* The agent may be text-only: it cannot look at images or rendered pages. Image content must come from captions in
  the material, OCR or pixel statistics, never from "looking".
"""
import json
import os
import time
from pathlib import Path

_T0 = time.monotonic()
TIME_BUDGET = float(os.environ.get("PWKIT_TIME_BUDGET", "50"))
STDOUT_MAX = int(os.environ.get("PWKIT_STDOUT_MAX", "3500"))
TEXT_ONLY_MODEL = os.environ.get("PWKIT_TEXT_ONLY", "1") != "0"


def tleft(cap=None, floor=3.0):
    """Seconds a subprocess may still take: min(cap, budget remaining), never below `floor`."""
    left = TIME_BUDGET - (time.monotonic() - _T0)
    if cap is not None:
        left = min(left, cap)
    return max(floor, left)


def out_dir():
    for d in (os.environ.get("PWKIT_OUT"), "/app/work/pwkit_out"):
        if not d:
            continue
        try:
            Path(d).mkdir(parents=True, exist_ok=True)
            return Path(d)
        except OSError:
            continue
    import tempfile
    return Path(tempfile.mkdtemp(prefix="pwkit_out_"))


def emit(obj, name="output"):
    """Print obj (str or JSON-able) to stdout, capped; spill the full text to a file when longer."""
    s = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False, indent=1)
    if len(s) <= STDOUT_MAX:
        print(s)
        return None
    p = out_dir() / ("%s.%d.%s" % (name, int(time.time() * 1000) % 10 ** 9, "txt" if isinstance(obj, str) else "json"))
    p.write_text(s, encoding="utf-8")
    head = s[:STDOUT_MAX - 600]
    print(head)
    print("... [%d of %d chars shown; full output in %s - read it in slices, e.g. sed -n '1,80p']" % (len(head), len(s), p))
    return p
