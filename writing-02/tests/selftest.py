#!/usr/bin/env python3
"""Self-test: runs prepare/apply on the synthetic example and checks that the gates catch planted violations.
Usage: python3 tests/selftest.py   (exit code 0 = all checks pass)"""
import json, shutil, subprocess, sys, tempfile
sys.dont_write_bytecode = True
from pathlib import Path

SK = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SK / "scripts"))
import plcore as pc  # noqa: E402

ok = fail = 0


def check(name, cond):
    global ok, fail
    if cond:
        ok += 1
    else:
        fail += 1
        print("FAIL", name)


# gate unit checks (known answers)
check("number change is hard", pc.gate("p = 0.18 in 57 plots", "p = 0.86 in 57 plots")[0])
check("unit spacing is not a change", not pc.gate("a width of 30mm", "a width of 30 mm")[0])
check("percent spacing is not a change", not pc.gate("about 71.3 % of cases", "about 71.3% of cases")[0])
check("citation range kept", not pc.gate("as shown [93–97].", "as reported [93-97].")[0])
check("citation loss is hard", pc.gate("as shown [93–97].", "as shown [93,94].")[0])
check("figure pointer loss is hard", pc.gate("see Fig 9D and Table 2", "see Table 2")[0])
check("negation loss is hard", pc.gate("did not improve yield", "improved yield")[0])
check("hedge removal is soft", pc.gate("X may enhance Y", "X enhances Y")[1])
check("booster added is soft", pc.gate("X improved Y", "X clearly improved Y")[1])
check("causal shift is soft", pc.gate("X was associated with Y", "X caused Y")[1])
check("quantifier change is soft", pc.gate("most samples dried", "all samples dried")[1])
check("pure grammar fix passes", pc.gate("The tiles was dried at 60 °C", "The tiles were dried at 60 °C") == ([], []))
check("zh negation loss", pc.gate("两组差异无统计学意义", "两组差异有统计学意义")[0] or pc.gate("两组差异无统计学意义", "两组差异有统计学意义")[1])
check("zh promo is linted", any("首次" in x for x in pc.lint("该装置为首次提出。")))
check("en split keeps et al.", len(pc.split_sentences("Smith et al. reported it. We agree.")) == 2)
check("en split keeps Fig.", len(pc.split_sentences("See Fig. 2 for details. It is clear.")) == 2)
check("zh split", len(pc.split_sentences("第一句。第二句！第三句？")) == 3)

check("latex command loss is hard", pc.gate(r"see \textbf{this} \cite{k}", r"see this \cite{k}")[0])
check("latex math kept passes", not pc.gate(r"with $d = 0.48$ we", r"with $d = 0.48$, we")[0])
check("quantifier class: a lot of -> many passes", not pc.gate("A lot of studies exist", "Many studies exist")[1])
blk = pc.split_blocks("\\subsection{Design}\nThis study were small.\n\nShort title\n\nBody text here.")
check("latex heading split off", [b["kind"] for b in blk] == ["heading", "paragraph", "heading", "paragraph"])

# end-to-end on the synthetic example
tmp = Path(tempfile.mkdtemp())
try:
    ex = SK / "examples" / "minimal"
    r = subprocess.run([sys.executable, "-B", str(SK / "scripts" / "prepare.py"), "--input", str(ex), "--work", str(tmp / "pl"), "--out", str(tmp / "out")],
                       capture_output=True, text=True, timeout=60)
    check("prepare runs", r.returncode == 0 and "BATCHES" in r.stdout)
    shutil.copy(ex / "edits_01.md", tmp / "pl" / "edits_01.md")
    (tmp / "pl" / "edits_02.md").write_text("@@ EX-P002.S02\nNEW: Moisture content clearly differed between batches (p = 0.41) [2].\nTYPE: grammar\nWHY: planted violation\n", encoding="utf-8")
    r = subprocess.run([sys.executable, "-B", str(SK / "scripts" / "apply.py"), "--work", str(tmp / "pl"), "--out", str(tmp / "out")], capture_output=True, text=True, timeout=60)
    check("check mode flags planted violation", "VERDICT: FIX" in r.stdout and "EX-P002.S02" in r.stdout)
    r = subprocess.run([sys.executable, "-B", str(SK / "scripts" / "apply.py"), "--final", "--no-render", "--work", str(tmp / "pl"), "--out", str(tmp / "out")],
                       capture_output=True, text=True, timeout=60)
    res = json.loads((tmp / "out" / "result.json").read_text(encoding="utf-8"))
    check("result.json has contract keys", all(k in res for k in ("case_id", "deliverable", "preserved_facts", "evidence_map", "change_log")))
    check("violating edit reverted", any(e["gate"] == "reverted" for e in res["change_log"]["sentence_revisions"]))
    pol = (tmp / "out" / "polished.md").read_text(encoding="utf-8")
    check("good edits applied", "an infrared camera" in pol and "tiles were dried" in pol)
    check("numbers preserved", all(f["status"] == "identical to source" for f in res["preserved_facts"]["facts"]) and res["preserved_facts"]["facts"])
    # fix files override numbered files even when a numbered file is touched later
    (tmp / "pl" / "edits_fix.md").write_text("@@ EX-P002.S01\nNEW: Many tiles (n = 24) were examined with the infrared camera.\nTYPE: word_choice\nWHY: fix wins\n", encoding="utf-8")
    import os, time as _t
    _t.sleep(0.05); os.utime(tmp / "pl" / "edits_01.md", None)
    subprocess.run([sys.executable, "-B", str(SK / "scripts" / "apply.py"), "--final", "--no-render", "--work", str(tmp / "pl"), "--out", str(tmp / "out")], capture_output=True, text=True, timeout=60)
    check("edits_fix wins over later-touched numbered file", "were examined" in (tmp / "out" / "polished.md").read_text(encoding="utf-8"))
finally:
    shutil.rmtree(tmp, ignore_errors=True)
print(f"selftest: {ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
