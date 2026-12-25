#!/usr/bin/env python3
"""Runnable synthetic example for deep-research-evidence-kit 2.0.0 (invented placeholders only)."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent.parent / "scripts"


def main():
    inp = HERE / "input"
    with tempfile.TemporaryDirectory(prefix="res_kit_ex_") as td:
        work = Path(td) / "work"
        out = Path(td) / "out"
        work.mkdir()
        out.mkdir()

        def run(*cmd):
            r = subprocess.run([sys.executable, *cmd], capture_output=True, text=True)
            if r.returncode != 0:
                print("FAILED:", " ".join(cmd), "\n", r.stdout, "\n", r.stderr)
                sys.exit(1)
            return r.stdout

        print("=== 1. rk_prepare.py ===")
        print(run(str(SCRIPTS / "rk_prepare.py"), "--profile", "deep", "--input", str(inp), "--work", str(work), "--out", str(out))[:1200])

        (work / "screening.json").write_text(json.dumps({
            "criteria": [
                {"id": "IC1", "type": "include", "text": "reports outcome Y with and without treatment X", "basis": "derived from synthetic case"},
                {"id": "EC-DUP", "type": "exclude", "text": "duplicate or version of an already included record", "basis": "standard rule"}
            ],
            "decisions": [
                {"id": "R1", "source": "SA", "decision": "include", "criterion": "IC1", "reason": "reports Y change at site A"},
                {"id": "R2", "source": "SB", "decision": "include", "criterion": "IC1", "reason": "reports null Y change at site B"},
                {"id": "R3", "source": "", "decision": "not_retrievable", "criterion": "IC1", "reason": "metadata only; no full text or abstract supplied"}
            ]
        }, indent=1), encoding="utf-8")

        (work / "search_plan.json").write_text(json.dumps([
            {"id": "SQ1", "topic": "effect of X on Y", "query": "outcome Y|did not change|raised", "scope": "all", "depends_on": [], "stop_rule": "check all sources once"},
            {"id": "SQ2", "topic": "site conditions and controls", "query": "second example site|control|n =", "scope": "all", "depends_on": ["SQ1"], "stop_rule": "verify whether conditions match"},
            {"id": "SQ3", "topic": "long-term durability", "query": "long-term|12-month|follow-up", "scope": "all", "depends_on": ["SQ1"], "stop_rule": "gap check"}
        ], indent=1), encoding="utf-8")

        print("=== 2. rk_find.py --plan ===")
        print(run(str(SCRIPTS / "rk_find.py"), "--plan", "--work", str(work)))

        (work / "calc_spec.json").write_text(json.dumps({
            "calculations": [
                {"id": "diff_AB", "op": "diff", "operands": {"a": {"value": 10.0, "evidence_id": "E1"}, "b": {"value": 0.5, "evidence_id": "E2"}},
                 "unit": "units", "assumptions": "illustrative unpooled subtraction across two synthetic sites"}
            ]
        }, indent=1), encoding="utf-8")

        print("=== 3. rk_calc.py ===")
        print(run(str(SCRIPTS / "rk_calc.py"), str(work / "calc_spec.json"), "--work", str(work)))

        (work / "evidence.json").write_text(json.dumps([
            {"id": "E1", "source": "SA", "pid": "A1", "quote": "treatment X raised outcome Y by 10 units compared with the untreated control",
             "field": "effect", "value": "+10 units vs control (n = 3)", "unit": "units", "answers": "SQ1", "direction": "increase", "strength": "weak", "note": "synthetic example"},
            {"id": "E2", "source": "SB", "pid": "B1", "quote": "Treatment X did not change outcome Y at the second example site",
             "field": "effect", "value": "0.5 units, not significant", "unit": "units", "answers": "SQ1", "direction": "no_effect", "strength": "weak", "note": "synthetic example"}
        ], indent=1), encoding="utf-8")

        (work / "synthesis.json").write_text(json.dumps({
            "question": "EXAMPLE: Does placeholder treatment X change outcome Y in system Z?",
            "mode": "offline_corpus",
            "status": "complete",
            "status_reason": "All three synthetic sub-questions were searched; evidence is thin, conflicting, and R3 has no text.",
            "summary": "In this synthetic example, evidence is contested: SA reports +10 units while SB reports no clear effect (0.5 units, n.s.), and R3 is metadata-only. No long-term follow-up exists in the packet.",
            "subquestions": [
                {"id": "SQ1", "text": "Does X change Y?", "facets": {"object": "system Z", "comparison": "X vs control"}, "depends_on": [], "order": 1, "parallel_group": "A",
                 "search": {"query": "outcome Y|did not change|raised", "scope": "all", "stop_rule": "all sources checked"}, "status": "answered", "answer": "SA reports +10 units (E1); SB reports no clear effect (E2)."},
                {"id": "SQ2", "text": "Are conditions comparable?", "facets": {"object": "site conditions"}, "depends_on": ["SQ1"], "order": 2, "parallel_group": "B",
                 "search": {"query": "second example site|control|n =", "scope": "all", "stop_rule": "checked"}, "status": "partial", "answer": "SB omits sample size; R3 has no text."},
                {"id": "SQ3", "text": "Is there long-term follow-up?", "facets": {"time_range": "12-month"}, "depends_on": ["SQ1"], "order": 2, "parallel_group": "B",
                 "search": {"query": "long-term|12-month|follow-up", "scope": "all", "stop_rule": "gap check"}, "status": "gap", "answer": "No long-term rows found."}
            ],
            "claims": [
                {"id": "C1", "subquestion": "SQ1", "text": "Reported effects of X on Y disagree across the two synthetic sites (+10 units in SA vs 0.5 units n.s. in SB).",
                 "evidence": ["E1", "E2"], "outcome_terms": ["outcome Y"], "label": "fact", "strength": "contested", "scope": "synthetic sites A and B"},
                {"id": "C2", "subquestion": "SQ2", "text": "Comparability across sites cannot be established because SB lacks sample-size details and R3 has no text.",
                 "evidence": ["E1", "E2"], "label": "uncertain", "strength": "insufficient", "scope": "synthetic packet"}
            ],
            "conflicts": [
                {"id": "K1", "topic": "effect of X on Y", "sides": [{"position": "increase (+10 units)", "evidence": ["E1"]}, {"position": "no clear effect (0.5 units, n.s.)", "evidence": ["E2"]}],
                 "explanation": "different synthetic sites; conditions not fully reported in SB", "status": "unresolved"}
            ],
            "gaps": [
                {"id": "G1", "text": "No long-term follow-up in the synthetic packet", "kind": "evidence_gap",
                 "basis": "SQ3 checked both full-text sources", "searched": "long-term|12-month|follow-up", "hits_explained": "0 hits across packet"}
            ],
            "uncertainty": [{"type": "missing_material", "item": "R3", "detail": "Metadata-only record; no text supplied."}],
            "cannot_determine": ["Long-term durability of X on Y beyond the synthetic single-run descriptions."],
            "exceptions": [{"kind": "no_fulltext", "item": "R3", "detail": "metadata-only record", "action": "marked not_retrievable; excluded from effect synthesis"}],
            "human_review": ["Verify site comparability between SA and SB if full methods become available."],
            "contract": {}
        }, indent=1), encoding="utf-8")

        print("=== 4. rk_finalize.py ===")
        print(run(str(SCRIPTS / "rk_finalize.py"), "--profile", "deep", "--work", str(work), "--out", str(out)))
        ver = json.loads((out / "verification.json").read_text(encoding="utf-8"))
        assert ver["errors"] == 0, f"Unexpected errors: {ver['issues']}"
        assert ver["evidence_verified"] == 2
        assert (out / "claim_ledger.json").is_file()
        assert (out / "evidence_matrix.json").is_file()
        assert (out / "calculations.json").is_file()
        print("EXAMPLE PASSED: 0 errors, 2/2 evidence verified, claim_ledger.json + evidence_matrix.json + calculations.json written.")


if __name__ == "__main__":
    main()
