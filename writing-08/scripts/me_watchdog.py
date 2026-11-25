#!/usr/bin/env python3
"""Deadline safety net, started detached by me_init.py. At T0 + 600 s and T0 + 790 s (ME_WATCHDOG_AT; the run is
killed at 900 s) it finalises whatever exists, so the output never stays a placeholder:
- sections exist and are newer than result.json (or result.json is not 'complete'): run me_finalize.py;
- only elements.json exists: run me_ledger.py, then write a PARTIAL chapter made of the ledger tables;
- nothing written: write an evidence brief (coverage scan, conflicts, gaps) as a PARTIAL deliverable.
Exits as soon as the agent has finalised after its last edit. Usage: python3 -B me_watchdog.py [--work W --out O]
"""
import argparse
import glob
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from me_common import DEFAULT_OUT, DEFAULT_WORK, read_json, write_json, write_text  # noqa: E402


def finalised(a):
    rp = os.path.join(a.out, "result.json")
    try:
        if (read_json(rp, {}) or {}).get("status") != "complete":
            return False
        m = os.path.getmtime(rp)
    except OSError:
        return False
    srcs = glob.glob(os.path.join(a.work, "sections", "*.md")) + [os.path.join(a.work, "elements.json")]
    return all(os.path.getmtime(p) <= m for p in srcs if os.path.exists(p))


def check(a, t0, render):
    rp = os.path.join(a.out, "result.json")
    res = read_json(rp, {}) or {}
    rm = os.path.getmtime(rp) if os.path.exists(rp) else 0
    secs = glob.glob(os.path.join(a.work, "sections", "*.md"))
    el = os.path.join(a.work, "elements.json")
    log = os.path.join(a.work, "watchdog.log")
    newest = max([os.path.getmtime(p) for p in secs + ([el] if os.path.exists(el) else [])] or [0])
    if secs and (newest > rm or res.get("status") != "complete"):
        if os.path.exists(el) and (not os.path.exists(os.path.join(a.work, "ledger.json"))
                                   or os.path.getmtime(el) > os.path.getmtime(os.path.join(a.work, "ledger.json"))):
            subprocess.run([sys.executable, "-B", os.path.join(HERE, "me_ledger.py"), "--work", a.work],
                           capture_output=True, timeout=60)
        r = subprocess.run([sys.executable, "-B", os.path.join(HERE, "me_finalize.py"), "--work", a.work, "--out", a.out]
                           + ([] if render else ["--no-render"]), capture_output=True, text=True, timeout=110)
        write_text(log, f"watchdog finalised at {time.time() - t0:.0f} s\n{r.stdout[-1500:]}{r.stderr[-800:]}")
        res = read_json(rp, {}) or {}
        res.setdefault("run_report", {})["watchdog"] = f"me_finalize.py run automatically at {time.time() - t0:.0f} s"
        write_json(rp, res)
    elif not secs and os.path.exists(el):
        subprocess.run([sys.executable, "-B", os.path.join(HERE, "me_ledger.py"), "--work", a.work], capture_output=True, timeout=60)
        os.makedirs(os.path.join(a.work, "sections"), exist_ok=True)
        write_text(os.path.join(a.work, "sections", "99_partial.md"),
                   "# Methods and Experiments (PARTIAL: prose not written before the deadline; tables from the element ledger)\n\n"
                   "{{STEPS_TABLE}}\n\n{{PARAM_TABLE}}\n\n{{DATASET_TABLE}}\n\n{{CONTROL_TABLE}}\n\n{{REPRO_CHECKLIST}}\n\n{{QUESTIONS}}\n")
        r = subprocess.run([sys.executable, "-B", os.path.join(HERE, "me_finalize.py"), "--work", a.work, "--out", a.out,
                            "--no-render"], capture_output=True, text=True, timeout=110)
        res = read_json(rp, {}) or {}
        res["status"] = "partial"
        res.setdefault("run_report", {})["watchdog"] = "no sections before the deadline; ledger tables published"
        write_json(rp, res)
        write_text(log, "watchdog published the ledger tables\n" + r.stdout[-1000:])
    elif not secs:
        st = read_json(os.path.join(a.work, "me_state.json"), {}) or {}
        lines = ["# Methods and Experiments: PARTIAL evidence brief (the agent wrote nothing before the deadline)\n",
                 "Automatically generated from the extraction; nothing is interpreted.\n", "## Gaps, conflicts and questions\n"]
        lines += [f"- {g}" for g in st.get("gaps", [])] or ["- none detected"]
        write_text(os.path.join(a.out, "methods_experiments_PARTIAL.md"), "\n".join(lines) + "\n")
        res["status"] = "partial"
        res["deliverable_partial_file"] = "methods_experiments_PARTIAL.md"
        res.setdefault("run_report", {})["watchdog"] = "evidence brief saved"
        write_json(rp, res)
        write_text(log, "watchdog wrote the evidence brief\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default=DEFAULT_WORK)
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--at", default=os.environ.get("ME_WATCHDOG_AT", "600,790"))
    a = ap.parse_args()
    st = read_json(os.path.join(a.work, "me_state.json"), {}) or {}
    t0 = st.get("t0") or time.time()
    for at in sorted(float(x) for x in str(a.at).split(",") if x.strip()):
        while time.time() < t0 + at:
            if finalised(a):
                return
            time.sleep(min(10.0, max(0.0, t0 + at - time.time())))
        try:
            check(a, t0, render=at < 700)
        except Exception as e:  # noqa: BLE001
            write_text(os.path.join(a.work, "watchdog.log"), f"watchdog error at {at:.0f} s: {e}\n")


if __name__ == "__main__":
    main()
