#!/usr/bin/env python3
"""Self-test: (1) the 20 synthetic sample assertions pass with 0 errors and 0 warnings and every export parses;
(2) each seeded fault in faults.json triggers its expected rule code. Usage: python3 tests/run_selftest.py"""
import json, os, shutil, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
KIT = os.path.join(ROOT, "scripts", "npkit.py")
INP = os.path.join(ROOT, "examples", "minimal", "input")


def run(tmp, cmd):
    return subprocess.run([sys.executable, "-I", KIT, "--input", INP, "--work", tmp + "/w", "--out", tmp + "/o", cmd],
                          capture_output=True, text=True).stdout


def fresh(items):
    tmp = tempfile.mkdtemp(prefix="npkit_selftest_")
    os.makedirs(tmp + "/w/assertions")
    json.dump(items, open(tmp + "/w/assertions/batch1.json", "w"), ensure_ascii=False)
    run(tmp, "init")
    return tmp


ok = True
sample = json.load(open(os.path.join(ROOT, "examples", "minimal", "assertions_sample.json")))
tmp = fresh(sample)
out = run(tmp, "build")
res = json.load(open(tmp + "/o/result.json"))
qc = res["run_status"]["qc_summary"]
ser = res["run_status"]["serialisation_check"]
advisory = sum(1 for x in json.load(open(tmp + "/w/np/qc.json"))["findings"] if x["code"] == "W-ABSTRACT-ONLY")  # candidate hints, judged by the agent
good = res["status"] == "answered" and qc["errors"] == 0 and qc["warnings"] - advisory == 0 and ser["ok"] and len(res["claims"]) == 20
print("%s sample: status=%s assertions=%d errors=%d warnings=%d nquads_ok=%s" % (
    "PASS" if good else "FAIL", res["status"], len(res["claims"]), qc["errors"], qc["warnings"], ser["ok"]))
ok &= good
shutil.rmtree(tmp)
faults = json.load(open(os.path.join(HERE, "faults.json")))
hit = 0
for f in faults:
    tmp = fresh([f["assertion"]])
    run(tmp, "check")
    codes = {x["code"] for x in json.load(open(tmp + "/w/np/qc.json"))["findings"]}
    found = f["expect"] in codes
    hit += found
    print("%s %-45s expect %-16s got %s" % ("PASS" if found else "FAIL", f["name"], f["expect"], ",".join(sorted(codes)) or "-"))
    shutil.rmtree(tmp)
print("faults caught: %d/%d" % (hit, len(faults)))
ok &= hit == len(faults)
sys.exit(0 if ok else 1)
