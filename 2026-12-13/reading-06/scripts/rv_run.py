#!/usr/bin/env python3
"""Step 3 of repro-verify: run one candidate (or one ablation of it) in an isolated copy of /input, with a fixed,
recorded environment, repeated to measure run-to-run variation; capture stdout/stderr, exit code, wall time, output
files (sha256) and every printed metric. Records go to /app/work/runs/<name>/run.json and /app/work/runs_index.json.

usage:
  rv_run.py --name A --cmd "python3 solver_a.py" [--cwd SUBDIR] [--reps 2] [--timeout 25]
            [--env KEY=VAL ...] [--patch "file.py::old text=>new text" ...] [--metrics-file out.json ...]
            [--note "why this run"]
  rv_run.py --name A_long --cmd "..." --background --timeout 600     # longer than ~50 s: detach, then
  rv_run.py --collect A_long                                         # wait <= 45 s and print the record
  rv_run.py --list                                                   # one line per recorded run
"""
import argparse
import csv
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rv_common as C  # noqa: E402

RUNS = os.path.join(C.WORK, "runs")
INDEX = os.path.join(C.WORK, "runs_index.json")
FIXED_ENV = {"PYTHONHASHSEED": "0", "OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1",
             "NUMEXPR_NUM_THREADS": "1", "MPLBACKEND": "Agg", "PYTHONDONTWRITEBYTECODE": "1", "LC_ALL": "C.UTF-8"}
KV_RE = re.compile(r"^\s*([A-Za-z_一-鿿][\w .=\-/()\[\]一-鿿^²]*?)\s*(?::|=|\t|,)\s*(" + C.NUM_RE + r")\s*"
                   r"(?:[A-Za-z%/一-鿿]*\s*)?$")


def flatten(obj, prefix="", out=None, depth=0):
    out = {} if out is None else out
    if depth > 5 or len(out) > 400:
        return out
    if isinstance(obj, dict):
        for k, v in obj.items():
            flatten(v, f"{prefix}.{k}" if prefix else str(k), out, depth + 1)
    elif isinstance(obj, list):
        if len(obj) <= 50:
            for i, v in enumerate(obj):
                flatten(v, f"{prefix}[{i}]", out, depth + 1)
    elif isinstance(obj, bool):
        return out
    elif isinstance(obj, (int, float)):
        out[prefix] = float(obj)
    elif isinstance(obj, str):
        v = C.parse_number(obj)
        if v is not None and re.fullmatch(C.NUM_RE, obj.strip()):
            out[prefix] = v
    return out


def parse_stdout(text):
    metrics = {}
    s = text.strip()
    if s.startswith("{") or s.startswith("["):
        try:
            return flatten(json.loads(s))
        except ValueError:
            pass
    for line in text.splitlines():
        t = line.strip()
        if t.startswith("{") and t.endswith("}"):
            try:
                metrics.update(flatten(json.loads(t)))
                continue
            except ValueError:
                pass
        m = KV_RE.match(t)
        if m:
            key = re.sub(r"\s+", " ", m.group(1)).strip()
            v = C.parse_number(m.group(2))
            if v is not None:
                if key in metrics:
                    n = 2
                    while f"{key}#{n}" in metrics:
                        n += 1
                    key = f"{key}#{n}"
                metrics[key] = v
            continue
        # several "k=v" pairs on one line: "n=40 loss=0.31 acc=0.87"
        pairs = re.findall(r"([A-Za-z_][\w.\-]*)\s*=\s*(" + C.NUM_RE + r")", t)
        if len(pairs) >= 2:
            k0, v0 = pairs[0]
            for k, v in pairs[1:]:
                val = C.parse_number(v)
                if val is not None:
                    metrics[f"{k}@{k0}={v0.strip()}"] = val
    return metrics


def parse_file(path, rel):
    out = {}
    low = path.lower()
    try:
        if os.path.getsize(path) > 300_000:
            return out
        if low.endswith(".json"):
            out = flatten(C.read_json(path, {}))
        elif low.endswith(".csv") or low.endswith(".tsv") or low.endswith(".txt"):
            txt = C.read_text(path)
            if low.endswith(".txt"):
                return parse_stdout(txt)
            dl = "\t" if low.endswith(".tsv") else ","
            rows = list(csv.reader(io.StringIO(txt), delimiter=dl))
            if len(rows) >= 2 and len(rows) <= 200:
                head = rows[0]
                for r_i, row in enumerate(rows[1:], 1):
                    label = row[0] if row and C.parse_number(row[0]) is None else str(r_i)
                    for h, cell in zip(head, row):
                        v = C.parse_number(cell)
                        if v is not None:
                            out[f"{h}[{label}]"] = v
    except Exception:  # noqa: BLE001
        return {}
    return {f"{rel}:{k}": v for k, v in out.items()}


def snapshot(root):
    snap = {}
    for r, d, files in os.walk(root):
        d[:] = [x for x in d if x != "__pycache__"]
        for f in files:
            p = os.path.join(r, f)
            try:
                st = os.stat(p)
                snap[os.path.relpath(p, root)] = (st.st_size, st.st_mtime_ns)
            except OSError:
                pass
    return snap


def apply_patch(src_root, spec):
    """'file.py::old=>new' -> replace exactly one occurrence; returns a record."""
    if "::" not in spec or "=>" not in spec:
        return {"spec": spec, "ok": False, "error": "format is file::old=>new"}
    f, rest = spec.split("::", 1)
    old, new = rest.split("=>", 1)
    path = os.path.join(src_root, f)
    txt = C.read_text(path)
    n = txt.count(old)
    if n != 1:
        return {"spec": spec, "ok": False, "error": f"old text found {n} times in {f} (must be exactly 1)"}
    line = txt[:txt.index(old)].count("\n") + 1
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(txt.replace(old, new, 1))
    return {"spec": spec, "ok": True, "file": f, "line": line, "old": old, "new": new}


def load_plan(work):
    """plan.json, with tolerances.json (a list, or {"tolerances": [...]}) merged in when present."""
    plan = C.read_json(os.path.join(work, "plan.json"), None)
    tol = C.read_json(os.path.join(work, "tolerances.json"), None)
    if tol is not None:
        plan = dict(plan or {})
        plan["tolerances"] = tol.get("tolerances", []) if isinstance(tol, dict) else tol
    return plan


def preregister():
    snap = os.path.join(C.WORK, "plan.preregistered.json")
    if os.path.exists(snap):
        return "plan.preregistered.json exists (frozen at first run)"
    obj = load_plan(C.WORK)
    if obj is None:
        return "WARNING no valid /app/work/plan.json yet: tolerances are NOT pre-registered (write it before running)"
    if not obj.get("tolerances"):
        return "WARNING no tolerances yet (tolerances.json): NOT pre-registered; write them before the next run"
    obj["_frozen_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    obj["_sha256_16"] = C.sha256_text(json.dumps(obj, sort_keys=True, ensure_ascii=False))
    C.write_json(snap, obj)
    return "plan + tolerances frozen as plan.preregistered.json (pre-registered before the first run)"


def do_run(a):
    rdir = os.path.join(RUNS, a.name)
    if os.path.exists(rdir):
        shutil.rmtree(rdir)
    src = os.path.join(rdir, "src")
    shutil.copytree(a.input, src, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"), symlinks=False)
    os.chmod(src, 0o755)
    for r, d, files in os.walk(src):
        for x in d:
            os.chmod(os.path.join(r, x), 0o755)
        for x in files:
            os.chmod(os.path.join(r, x), 0o644)
    unp = os.path.join(C.WORK, "unpacked")
    if os.path.isdir(unp):
        shutil.copytree(unp, os.path.join(src, "_unpacked"), dirs_exist_ok=True)
    specs = []
    for p in a.patch or []:  # tolerate several patches chained in one --patch with "||" or ";;"
        specs += [x.strip() for x in re.split(r"\|\||;;", p) if x.strip()]
    patches = [apply_patch(src, p) for p in specs]
    for p in patches:
        if p.get("ok") and ("=>" in p["new"] or "::" in p["new"]):
            p["ok"] = False
            p["error"] = "replacement text contains '=>' or '::' (two patches merged?): pass each as its own --patch"
    env = dict(os.environ)
    env.update(FIXED_ENV)
    extra_env = {}
    for kv in a.env or []:
        k, _, v = kv.partition("=")
        env[k] = v
        extra_env[k] = v
    if a.cwd:
        c = a.cwd.strip()
        if c.startswith(a.input.rstrip("/") + "/") or c == a.input.rstrip("/"):
            c = os.path.relpath(c, a.input)
        if os.path.isabs(c):
            print(f"note: --cwd {a.cwd} is absolute; runs always happen inside the run copy, using its root")
            c = "."
        a.cwd = None if c in (".", "") else c
    cwd = os.path.join(src, a.cwd) if a.cwd else src
    rec = {"name": a.name, "cmd": a.cmd, "cwd": os.path.relpath(cwd, src) if a.cwd else ".",
           "fixed_env": FIXED_ENV, "extra_env": extra_env, "patches": patches, "note": a.note,
           "reps": [], "started": time.strftime("%Y-%m-%dT%H:%M:%S"), "prereg": preregister()}
    if any(not p["ok"] for p in patches):
        rec["status"] = "patch_failed"
    else:
        for i in range(a.reps):
            before = snapshot(src)
            t0 = time.time()
            rc, out, err = C.run_cmd(a.cmd, timeout=a.timeout, cwd=cwd, env=env, shell=True)
            wall = round(time.time() - t0, 3)
            after = snapshot(src)
            changed = sorted(k for k in after if before.get(k) != after[k])
            files = {k: C.sha256_file(os.path.join(src, k)) for k in changed[:40]}
            metrics = parse_stdout(out)
            for k in changed[:20]:
                metrics.update(parse_file(os.path.join(src, k), k))
            for mf in a.metrics_file or []:
                p = os.path.join(cwd, mf)
                if os.path.exists(p):
                    metrics.update(parse_file(p, mf))
            rep = {"rep": i + 1, "exit_code": rc, "wall_s": wall, "metrics": metrics, "output_files": files,
                   "stdout_tail": out[-1500:], "stderr_tail": err[-1200:], "stdout_sha256_16":
                   C.sha256_text(out)}
            with open(os.path.join(rdir, f"stdout_rep{i + 1}.txt"), "w", encoding="utf-8") as fh:
                fh.write(out)
            with open(os.path.join(rdir, f"stderr_rep{i + 1}.txt"), "w", encoding="utf-8") as fh:
                fh.write(err)
            rec["reps"].append(rep)
            if rc != 0:
                break
        last = rec["reps"][-1]
        rec["status"] = ("ok" if last["exit_code"] == 0 else
                         "timeout" if last["exit_code"] == "timeout" else "failed")
        rec["metrics"] = last["metrics"]
        # run-to-run variation
        var = {}
        ok_reps = [r for r in rec["reps"] if r["exit_code"] == 0]
        if len(ok_reps) >= 2:
            for k, v in ok_reps[0]["metrics"].items():
                vals = [r["metrics"].get(k) for r in ok_reps]
                if all(x is not None for x in vals):
                    var[k] = max(vals) - min(vals)
            rec["run_to_run_max_abs_diff"] = var
            rec["deterministic"] = all(v == 0 for v in var.values()) and all(
                r["output_files"] == ok_reps[0]["output_files"] for r in ok_reps)
        rec["diagnosis"] = diagnose(last.get("stderr_tail", ""), last["exit_code"])
        if rec.get("deterministic") is False:
            rec["nondeterminism_note"] = ("outputs differ between reps: the run is not seeded/deterministic; do not "
                                          "describe it as seeded, compare against its stochastic error")
    rec["finished"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    C.write_json(os.path.join(rdir, "run.json"), rec)
    idx = C.read_json(INDEX, {}) or {}
    idx[a.name] = {"cmd": a.cmd, "status": rec["status"], "patches": [p["spec"] for p in patches],
                   "env": extra_env, "n_metrics": len(rec.get("metrics", {})), "note": a.note}
    C.write_json(INDEX, idx)
    return rec


def diagnose(err, rc):
    if rc == 0:
        return None
    if rc == "timeout":
        return "timeout: rerun with --background --timeout <s> --reps 1, or reduce problem size and record it"
    pats = [(r"ModuleNotFoundError: No module named '([^']+)'", "environment: missing package {0} (no network: record "
             "as missing dependency; do not fake results)"),
            (r"FileNotFoundError.*?'([^']+)'", "data/material: file {0} not found (check paths, or register as missing)"),
            (r"(?:ImportError|AttributeError).*", "environment: version/API mismatch -> {m}"),
            (r"MemoryError|Killed", "resources: out of memory"),
            (r"CUDA|cuda|GPU", "hardware: GPU required/unavailable"),
            (r"SyntaxError.*", "implementation: syntax error -> {m}"),
            (r"(?:URLError|ConnectionError|getaddrinfo|Name or service not known|HTTPError)", "network: no access "
             "(data/repo download impossible; register as missing)")]
    for pat, msg in pats:
        m = re.search(pat, err)
        if m:
            return msg.format(*(m.groups() or [""]), m=m.group(0)[:160])
    tail = err.strip().splitlines()[-1:] if err.strip() else ["(no stderr)"]
    return "failed: " + tail[0][:200]


def show(rec):
    print(f"RUN {rec['name']}: status={rec['status']} prereg: {rec.get('prereg')}")
    for p in rec.get("patches", []):
        print(f"  patch {'OK' if p['ok'] else 'FAILED'}: {p['spec'][:160]} {p.get('error', '')}")
    for r in rec.get("reps", []):
        print(f"  rep{r['rep']}: exit={r['exit_code']} wall={r['wall_s']}s files_changed={len(r['output_files'])}")
    ms = rec.get("metrics", {})
    print(f"  metrics ({len(ms)}; use these exact keys in compare.json):")
    for k, v in list(ms.items())[:60]:
        print(f"    {k} = {v!r}")
    if len(ms) > 60:
        print(f"    ... {len(ms) - 60} more in /app/work/runs/{rec['name']}/run.json")
    if "deterministic" in rec:
        nz = {k: v for k, v in rec.get("run_to_run_max_abs_diff", {}).items() if v}
        print(f"  deterministic across reps: {rec['deterministic']}" + (f"; varying: {dict(list(nz.items())[:8])}"
                                                                         if nz else ""))
    if rec.get("diagnosis"):
        print("  DIAGNOSIS: " + rec["diagnosis"])
    if rec.get("nondeterminism_note"):
        print("  WARNING: " + rec["nondeterminism_note"])
    last = (rec.get("reps") or [{}])[-1]
    if last.get("stderr_tail", "").strip():
        print("  stderr tail:\n    " + last["stderr_tail"][-600:].replace("\n", "\n    "))
    if not ms and last.get("stdout_tail"):
        print("  stdout tail (no metric parsed; add --metrics-file or read the stdout file):\n    "
              + last["stdout_tail"][-900:].replace("\n", "\n    "))
    print(C.elapsed())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name")
    ap.add_argument("--cmd")
    ap.add_argument("--cwd")
    ap.add_argument("--input", default="/input")
    ap.add_argument("--reps", type=int, default=2)
    ap.add_argument("--timeout", type=float, default=25)
    ap.add_argument("--env", action="append")
    ap.add_argument("--patch", action="append")
    ap.add_argument("--metrics-file", action="append")
    ap.add_argument("--note", default="")
    ap.add_argument("--background", action="store_true")
    ap.add_argument("--collect")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    if a.list:
        for k, v in (C.read_json(INDEX, {}) or {}).items():
            print(f"{k}: {v['status']} cmd={v['cmd']} patches={v['patches']} env={v['env']} metrics={v['n_metrics']}")
        return
    if a.collect:
        p = os.path.join(RUNS, a.collect, "run.json")
        for _ in range(45):
            if os.path.exists(p):
                show(C.read_json(p, {}))
                return
            time.sleep(1)
        print(f"{a.collect}: still running; collect again later")
        return
    if not a.name or not a.cmd:
        ap.error("--name and --cmd are required")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", a.name):
        ap.error("--name: letters, digits, _ . - only")
    if a.background:
        argv = [sys.executable, os.path.abspath(__file__)] + [x for x in sys.argv[1:] if x != "--background"]
        os.makedirs(os.path.join(RUNS), exist_ok=True)
        stale = os.path.join(RUNS, a.name, "run.json")
        if os.path.exists(stale):
            os.remove(stale)
        subprocess.Popen(argv, stdout=open(os.path.join(RUNS, f"{a.name}.bg.log"), "w"), stderr=subprocess.STDOUT,
                         start_new_session=True)
        print(f"started {a.name} in background; collect with: rv_run.py --collect {a.name}")
        return
    if a.reps * a.timeout > 55:
        a.reps = max(1, int(55 // a.timeout))
        print(f"note: reps reduced to {a.reps} to stay under the 60 s tool limit (use --background for long runs)")
    show(do_run(a))


if __name__ == "__main__":
    main()
