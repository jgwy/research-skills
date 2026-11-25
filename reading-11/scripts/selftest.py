#!/usr/bin/env python3
"""Self-test of the kit on the synthetic example (known answers): python3 selftest.py [--tmp DIR]
Checks that (1) the example builds with status answered and full rule agreement, (2) a deliberately LAX card
(accept string '9' matches any answer containing a 9) and a deliberately STRICT card (reference lacks its own key
fact) are both caught as checker defects, (3) editing one card creates v0.2 and keeps the other items comparable,
(4) the standalone scorer scores a hand-written answers file as expected. Prints PASS/FAIL per check."""
import json, os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
EX = os.path.join(HERE, "..", "examples", "minimal")


def run(*args):
    return subprocess.run([sys.executable, "-I", *args], capture_output=True, text=True, timeout=55)


def main():
    tmp = sys.argv[sys.argv.index("--tmp") + 1] if "--tmp" in sys.argv else tempfile.mkdtemp(prefix="bk_selftest_")
    work, out = os.path.join(tmp, "work"), os.path.join(tmp, "out")
    shutil.rmtree(tmp, ignore_errors=True); os.makedirs(tmp)
    ok = True
    run(os.path.join(HERE, "bk_prepare.py"), "--input", os.path.join(EX, "input"), "--work", work, "--out", out)
    cards = json.load(open(os.path.join(EX, "cards.json")))
    json.dump(cards, open(os.path.join(work, "cards.json"), "w"), ensure_ascii=False)
    r = run(os.path.join(HERE, "bk_build.py"), "--work", work, "--out", out)
    c1 = "status=answered" in r.stdout and "DEFECT" not in r.stdout and "REVIEW" in r.stdout and "baseline Q1 | answer:" in r.stdout and "auto=" not in r.stdout
    print("PASS" if c1 else "FAIL", "example builds, answered, full rule agreement, extractive baseline scored, review requested"); ok &= c1
    bad = json.loads(json.dumps(cards))
    bad["items"][0]["key_facts"] = [{"id": "F1", "desc": "lax", "accept": ["9"]}]
    bad["items"][1]["key_facts"][1]["accept"] = ["7 bar"]
    bad["version_note"] = "selftest: lax Q1, strict Q2"
    json.dump(bad, open(os.path.join(work, "cards.json"), "w"), ensure_ascii=False)
    r = run(os.path.join(HERE, "bk_build.py"), "--work", work, "--out", out)
    c2 = "DEFECT Q1 distractor" in r.stdout and ("DEFECT Q2 gold" in r.stdout or "ERROR F2" in r.stdout or "ERROR" in r.stdout)
    c3 = "v0.2" in r.stdout and "changed=['Q1', 'Q2']" in r.stdout and "status=partial" in r.stdout
    print("PASS" if c2 else "FAIL", "lax card and strict card are caught"); ok &= c2
    print("PASS" if c3 else "FAIL", "v0.2 logged with changed=[Q1, Q2], status partial"); ok &= c3
    json.dump(cards, open(os.path.join(work, "cards.json"), "w"), ensure_ascii=False)
    run(os.path.join(HERE, "bk_build.py"), "--work", work, "--out", out)
    ans = {"Q1": "Ni-A reached 92.4 ± 1.1 % conversion [P003]", "Q2": "80 °C, 5 bar", "Q3": "It retained 59% [P004]",
           "Q4": "Not reported beyond 30 days [EX01-P004]"}
    ap = os.path.join(tmp, "answers.json"); json.dump(ans, open(ap, "w"), ensure_ascii=False)
    run(os.path.join(out, "benchmark", "bk_score.py"), "--items", os.path.join(out, "benchmark", "itemset.json"),
        "--responses", ap, "--out", os.path.join(tmp, "run1"), "--agent", "selftest")
    got = {}
    for line in open(os.path.join(tmp, "run1", "scores.jsonl")):
        d = json.loads(line); got[d["item_id"]] = d["score"]
    c4 = got == {"Q1": 2, "Q2": 1, "Q3": 0, "Q4": 2}
    print("PASS" if c4 else "FAIL", f"standalone scorer on hand answers {got} (expected Q1 2, Q2 1, Q3 0, Q4 2)"); ok &= c4
    base = {}
    for line in open(os.path.join(out, "benchmark", "runs", "EX01-v0.3-extractive_baseline", "scores.jsonl")):
        d = json.loads(line); base[d["item_id"]] = d["auto_score"]
    rv = {k: {"score": v if k != "Q1" else (v + 1) % 3, "reason": "selftest"} for k, v in base.items()}
    json.dump(rv, open(os.path.join(work, "review.json"), "w"))
    r = run(os.path.join(HERE, "bk_build.py"), "--work", work, "--out", out)
    res = json.load(open(os.path.join(out, "result.json")))
    rr = res["result"]["real_run"]
    c5 = ("DONE" in r.stdout and rr["auto_vs_review_agreement"] == f"{len(base) - 1}/{len(base)}" and rr["per_item"]["Q1"]["agree"] is False
          and any("scorer dispute" in str(u.get("description")) for u in res["uncertainties"]))
    print("PASS" if c5 else "FAIL", f"review merged: agreement {rr['auto_vs_review_agreement']}, Q1 dispute recorded, DONE"); ok &= c5
    print("SELFTEST", "PASS" if ok else "FAIL", tmp)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
