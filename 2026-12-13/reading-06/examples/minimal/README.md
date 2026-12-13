# Minimal example (synthetic, illustrative; not a formal case result)

## Direct check with the supplied example

From the skill root, use a fresh work directory. This short example prints the two recorded commands and numerical decisions.
The reference is the rounded error in the illustrative note. The tolerance is the one in its case file.

```bash
PYTHONPATH=scripts python3 - <<'EXAMPLE'
from pathlib import Path
from tempfile import TemporaryDirectory
from rv_direct import freeze, run, difference
package = Path("examples/minimal/package").resolve()
with TemporaryDirectory() as temp:
    protocol = freeze(Path(temp)/"plan.json", {"rtol": 0.02, "reference": 4.02e-4,
                                               "source": "note.md#L4", "criterion": "case.json"})
    for name in ("cand_a.py", "cand_b.py"):
        rec = run(["python3", str(package/name)], temp)
        if rec["exit_code"] != 0:
            raise RuntimeError(rec)
        value = float(rec["stdout"].split(":")[1])
        p = protocol["protocol"]
        print(rec["command"], difference(p["reference"], value, rtol=p["rtol"])["verdict"])
EXAMPLE
```

A gives `within_tolerance` with 64 intervals and B gives `outside_tolerance` with 32.
The following full example isolates the effect of that setting.

## Full example

`package/` is a tiny two-candidate package: a note reporting a trapezoid-rule error for n = 64 and two scripts
(`cand_a.py` uses n = 64, `cand_b.py` ships the port default n = 32).

```bash
mkdir -p /tmp/ex && export RV_WORK=/tmp/ex/work RV_OUT=/tmp/ex/out   # defaults: /app/work, /app/output
S=/skills/weekly-skill/scripts; P=/skills/weekly-skill/examples/minimal/package
python3 $S/rv_prepare.py --input $P
cat > $RV_WORK/plan.json <<'J'
{"scope": "trapezoid error for n=64 on the synthetic note",
 "materials": [{"item": "note", "category": "paper", "status": "found", "source": "note.md"},
               {"item": "licence", "category": "license", "status": "missing", "source": ""}],
 "parameters": [{"name": "n", "paper_value": "64", "code_values": {"A": "64 @ cand_a.py#L2", "B": "32 @ cand_b.py#L2"},
                 "used_value": "64", "origin": "paper_explicit", "source": "note.md#L3",
                 "quote": "using n = 64 intervals", "conflict": "B default 32"}],
 "tolerances": [{"metric": "abs error", "rel": 0.02, "abs": null, "origin": "case_given", "basis": "case.json: relative 2%"}]}
J
python3 $S/rv_run.py --input $P --name A --cmd "python3 cand_a.py"
python3 $S/rv_run.py --input $P --name B --cmd "python3 cand_b.py"
python3 $S/rv_run.py --input $P --name B_n64 --cmd "python3 cand_b.py" --patch "cand_b.py::N = 32=>N = 64"
cat > $RV_WORK/compare.json <<'J'
{"comparisons": [
  {"id": "C1", "metric": "abs error A", "tolerance": "abs error", "type": "paper_vs_run",
   "reference": {"value": 4.02e-4, "source": "note.md#L4", "quote": "The absolute error is 4.02e-04."},
   "candidate": {"run": "A", "key": "abs_error"}},
  {"id": "C2", "metric": "abs error B", "tolerance": "abs error", "type": "paper_vs_run",
   "reference": {"value": 4.02e-4, "source": "note.md#L4", "quote": "The absolute error is 4.02e-04."},
   "candidate": {"run": "B", "key": "abs_error"}},
  {"id": "C3", "metric": "abs error B with n=64", "tolerance": "abs error", "type": "ablation",
   "reference": {"value": 4.02e-4, "source": "note.md#L4", "quote": "The absolute error is 4.02e-04."},
   "candidate": {"run": "B_n64", "key": "abs_error"}}],
 "attributions": [{"id": "D1", "comparisons": ["C2"], "category": "parameter", "cause": "B uses n = 32",
   "evidence": [{"source": "cand_b.py#L2", "quote": "N = 32"}], "test_comparison": "C3", "confidence": "confirmed"}],
 "conclusion": {"grade": "reproduced", "summary": "A matches; B differs only by its n default."},
 "contract": {"comparison": "C1 within 2%, C2 outside, C3 within.", "attribution": "D1: n default (confirmed by C3).",
              "conclusion": "A matches the reported claim. B matches only after setting n=64."}}
J
python3 $S/rv_finalize.py
```

Illustrative output (abridged):

```
status=success grade=reproduced (1/1 paper claims reproduced within the pre-declared tolerance by an as-shipped candidate...); comparisons=3 within=2 attributions=1
DONE
```

`$RV_OUT` then holds result.json (contract keys `comparison`, `attribution`, `conclusion` each with the text answer and
the matching table), report.md, comparison.csv (C1 rel diff 0.0010 within; C2 rel diff 3.0 outside; C3 within),
attribution.csv, parameters.csv, materials_checklist.csv, env_snapshot.json, rerun.sh and checks.json.
