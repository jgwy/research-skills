#!/usr/bin/env python3
"""Deadline safety net, started detached by rd_init.py: at T0 + 560 s and again at T0 + 780 s (RD_WATCHDOG_AT, comma-separated; the
run is killed at 900 s) it finalises whatever the agent has written, so the output never stays a placeholder.

- sections/*.md or draft.md exist and are newer than output/result.json (or result.json is not 'complete'):
  run rd_finalize.py (with rendering at the first checkpoint, --no-render at the last; the deliverable, evidence map, change log and result.json are written);
- only ledger.json exists: write a partial deliverable listing the findings with their evidence tiers.
Never touches anything when the agent finalised after its last edit. Usage: python3 -B rd_watchdog.py [--work W --out O]
"""
import argparse
import glob
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from rd_common import DEFAULT_OUT, DEFAULT_WORK, read_json, write_json, write_text  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default=DEFAULT_WORK)
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--at", default=os.environ.get("RD_WATCHDOG_AT", "560,780"))
    a = ap.parse_args()
    st = read_json(os.path.join(a.work, "rd_state.json"), {}) or {}
    t0 = st.get("t0") or time.time()
    for at in sorted(float(x) for x in str(a.at).split(",") if x.strip()):
        # Poll instead of one long sleep: exit as soon as the agent has finalised after its last edit,
        # so no process outlives the agent's own work.
        while time.time() < t0 + at:
            if finalised(a):
                return
            time.sleep(min(10.0, max(0.0, t0 + at - time.time())))
        try:
            check(a, st, t0, render=at < 700)
        except Exception as e:  # noqa: BLE001
            write_text(os.path.join(a.work, "watchdog.log"), f"watchdog error at {at:.0f} s: {e}\n")


def finalised(a):
    """True when result.json is 'complete' and newer than every section/draft file."""
    res_path = os.path.join(a.out, "result.json")
    try:
        if (read_json(res_path, {}) or {}).get("status") != "complete":
            return False
        res_m = os.path.getmtime(res_path)
    except OSError:
        return False
    srcs = glob.glob(os.path.join(a.work, "sections", "*.md")) + [os.path.join(a.work, "draft.md")]
    return all(os.path.getmtime(p) <= res_m for p in srcs if os.path.exists(p))


def check(a, st, t0, render=False):
    res_path = os.path.join(a.out, "result.json")
    res = read_json(res_path, {}) or {}
    res_m = os.path.getmtime(res_path) if os.path.exists(res_path) else 0
    srcs = glob.glob(os.path.join(a.work, "sections", "*.md")) + [p for p in [os.path.join(a.work, "draft.md")]
                                                                  if os.path.exists(p)]
    newest = max([os.path.getmtime(p) for p in srcs] or [0])
    log = os.path.join(a.work, "watchdog.log")
    if srcs and (newest > res_m or res.get("status") != "complete"):
        r = subprocess.run([sys.executable, "-B", os.path.join(HERE, "rd_finalize.py"), "--work", a.work, "--out", a.out]
                           + ([] if render else ["--no-render"]), capture_output=True, text=True, timeout=130)
        write_text(log, f"watchdog finalised at {time.time() - t0:.0f} s\n{r.stdout[-2000:]}{r.stderr[-1000:]}")
        res = read_json(res_path, {}) or {}
        res.setdefault("run_report", {})["watchdog"] = (f"rd_finalize.py run automatically at "
                                                        f"{time.time() - t0:.0f} s because the agent had not finalised its last edit")
        write_json(res_path, res)
    elif not srcs and os.path.exists(os.path.join(a.work, "ledger.json")):
        led = read_json(os.path.join(a.work, "ledger.json"), {}) or {}
        lines = ["# Results and Discussion (PARTIAL: findings list only, prose not written before the deadline)\n"]
        for f in led.get("findings", []):
            lines.append(f"- {f.get('id')} [{f.get('tier')}] {f.get('figure') or f.get('source') or ''}: "
                         f"{f.get('statement', '')} (test: {f.get('test') or 'none reported'}, p: {f.get('p') or '-'})")
        write_text(os.path.join(a.out, "results_discussion_PARTIAL.md"), "\n".join(lines) + "\n")
        res["status"] = "partial"
        res.setdefault("run_report", {})["watchdog"] = "no sections written before the deadline; findings list saved"
        res["deliverable_partial_file"] = "results_discussion_PARTIAL.md"
        write_json(res_path, res)
        write_text(log, "watchdog wrote the partial findings list\n")
    elif not srcs:
        # nothing written by the agent: save an honest evidence brief built from the extraction itself
        figs = read_json(os.path.join(a.work, "figures.json"), []) or []
        lines = ["# Results and Discussion: PARTIAL (the agent wrote no section before the deadline)\n",
                 "This file is an automatically generated evidence brief, not a finished section. Each item is copied "
                 "from the materials with its locator; nothing is interpreted.\n", "## Figures and tables\n"]
        for e in figs:
            lines.append(f"- **{e.get('label')}** (error bars: {e.get('errbar') or 'not stated'}; n: "
                         f"{', '.join(map(str, e.get('n') or [])) or 'not stated'}): {str(e.get('caption', ''))[:400]}")
        lines.append("\n## Gaps, conflicts and items for the author\n")
        lines += [f"- {g}" for g in st.get("gaps", [])] or ["- none detected"]
        write_text(os.path.join(a.out, "results_discussion_PARTIAL.md"), "\n".join(lines) + "\n")
        res["status"] = "partial"
        res["deliverable_partial_file"] = "results_discussion_PARTIAL.md"
        res.setdefault("run_report", {})["watchdog"] = "no sections or findings before the deadline; evidence brief saved"
        write_json(res_path, res)
        write_text(log, "watchdog wrote the evidence brief\n")
    else:
        write_text(log, "watchdog: nothing to do\n")


if __name__ == "__main__":
    main()
