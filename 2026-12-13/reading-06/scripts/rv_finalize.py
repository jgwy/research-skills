#!/usr/bin/env python3
"""Step 5 of repro-verify: merge plan.json (+ its pre-registered snapshot), the run records and compare.json; compute
every difference and verdict from recorded numbers; verify quotes and code-line evidence; check that tolerances
were declared before the runs; grade the conclusion by rule; write result.json (all output_contract keys + case_id)
and the report/table/rerun files to /app/output.

usage: rv_finalize.py [--work /app/work] [--out /app/output]
Prints FAILED/MISSING/WARN lines to fix, then DONE.
"""
import argparse
import csv
import json
import math
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rv_dimensions import convert_comparison
from rv_direct import declared_type, contract_value
import rv_common as C  # noqa: E402

GRADES = ["reproduced", "partially_reproduced", "not_reproduced", "undeterminable"]
CATEGORIES = ["parameter", "implementation", "environment", "data", "paper_underspecified", "paper_inconsistency",
              "randomness", "numerical_precision", "evaluation_protocol", "unknown"]
ORIGINS = ["paper_explicit", "case_given", "code_default", "inferred_from_code", "self_set", "not_reported"]
ZH = {"reproduced": "可复现（在给定范围内）", "partially_reproduced": "部分复现", "not_reproduced": "不可复现",
      "undeterminable": "无法判定"}


class Ctx:
    def __init__(self, work, inp="/input"):
        self.work, self.inp = work, inp
        self.units = C.read_json(os.path.join(work, "source_units.json"), {}) or {}
        self.meta = C.read_json(os.path.join(work, "case_meta.json"), {}) or {}
        self.issues = []  # (level, text)

    def issue(self, level, text):
        self.issues.append((level, text))

    def anchor_text(self, source):
        """Text at an anchor; file#L<n> tolerates +-2 lines; bare file -> whole file text."""
        if not source:
            return ""
        source = source.strip()
        if source in self.units:
            return self.units[source]
        f, _, frag = source.partition("#")
        m = re.fullmatch(r"L(\d+)(?:-L?(\d+))?", frag or "")
        if m:
            lo, hi = int(m.group(1)), int(m.group(2) or m.group(1))
            return " ".join(self.units.get(f"{f}#L{i}", "") for i in range(lo - 2, hi + 3))
        m = re.fullmatch(r"p(\d+)(?:\.(\d+))?", frag or "")
        if m:
            pre = f"{f}#p{m.group(1)}."
            if m.group(2):
                j = int(m.group(2))
                return " ".join(self.units.get(f"{pre}{k}", "") for k in range(j - 1, j + 2))
            return " ".join(v for k, v in self.units.items() if k.startswith(pre))
        if frag and not m:
            # case.json#field or other named fragments: search the whole file
            pass
        return " ".join(v for k, v in self.units.items() if k.split("#")[0] == f) or self.file_text(f)

    def file_text(self, f):
        for base in (self.inp, self.work):
            p = os.path.join(base, f)
            if os.path.isfile(p) and os.path.getsize(p) < 3_000_000:
                return C.read_text(p)
        return ""

    def check_quote(self, source, quote, what):
        if not quote:
            return None
        txt = self.anchor_text(source)
        if not txt:
            self.issue("WARN", f"{what}: anchor '{source}' not found in the extracted sources")
            return False
        ok = C.quote_in(quote, txt)
        if not ok:
            # accept when the quote exists elsewhere in the same file and repair the anchor
            f = (source or "").split("#")[0]
            for k, v in self.units.items():
                if k.split("#")[0] == f and C.quote_in(quote, v):
                    self.issue("INFO", f"{what}: quote found at {k}, not at {source}; anchor repaired")
                    return k
            self.issue("FAILED", f"{what}: quote not found verbatim at {source}: \"{quote[:90]}\"")
        return ok


def load_runs(work):
    runs = {}
    rdir = os.path.join(work, "runs")
    if os.path.isdir(rdir):
        for n in sorted(os.listdir(rdir)):
            rec = C.read_json(os.path.join(rdir, n, "run.json"))
            if rec:
                runs[n] = rec
    return runs


def resolve_value(ctx, side, runs, cid, label):
    """side = {"value", "source", "quote"} or {"run", "key"} -> (value, provenance dict)."""
    if not isinstance(side, dict):
        ctx.issue("FAILED", f"{cid}: {label} must be an object")
        return None, {}
    if side.get("formula"):
        vals, provs = {}, {}
        for nm, sub in (side.get("inputs") or {}).items():
            v, pv = resolve_value(ctx, sub, runs, cid, f"{label}.{nm}")
            vals[nm], provs[nm] = v, pv
        expr = str(side["formula"])
        if not re.fullmatch(r"[\w\s.+\-*/()]+", expr) or any(v is None for v in vals.values()):
            ctx.issue("FAILED", f"{cid}: {label} formula '{expr}' invalid or has unresolved inputs")
            return None, {"formula": expr, "inputs": provs}
        try:
            v = float(eval(expr, {"__builtins__": {}}, {"sqrt": math.sqrt, "log": math.log, "exp": math.exp,
                                                       "abs": abs, **vals}))
        except Exception as e:  # noqa: BLE001
            ctx.issue("FAILED", f"{cid}: {label} formula '{expr}' failed: {e}")
            return None, {"formula": expr, "inputs": provs}
        noise = [p.get("run_to_run_max_abs_diff") for p in provs.values() if p.get("run_to_run_max_abs_diff")]
        return v, {"formula": expr, "derived": True, "inputs": provs,
                   "run": "+".join(sorted({p.get("run") for p in provs.values() if p.get("run")})) or None,
                   "run_to_run_max_abs_diff": None if not noise else None}
    if side.get("run"):
        rn, key = side["run"], side.get("key")
        rec = runs.get(rn)
        if not rec:
            ctx.issue("FAILED", f"{cid}: {label} run '{rn}' has no record (runs: {', '.join(runs) or 'none'})")
            return None, {"run": rn, "key": key}
        ms = rec.get("metrics", {})
        if key not in ms:
            near = [k for k in ms if key and (key.lower() in k.lower() or k.lower() in key.lower())][:5]
            ctx.issue("FAILED", f"{cid}: {label} key '{key}' not in run {rn} metrics"
                      + (f"; did you mean {near}" if near else f"; keys: {list(ms)[:12]}"))
            return None, {"run": rn, "key": key}
        noise = (rec.get("run_to_run_max_abs_diff") or {}).get(key)
        return ms[key], {"run": rn, "key": key, "cmd": rec.get("cmd"), "status": rec.get("status"),
                         "run_to_run_max_abs_diff": noise, "patches": [p.get("spec") for p in rec.get("patches", [])]}
    v = C.parse_number(side.get("value"))
    prov = {"source": side.get("source"), "quote": side.get("quote")}
    if v is None:
        ctx.issue("FAILED", f"{cid}: {label} value missing or not numeric")
        return None, prov
    q = side.get("quote")
    if q:
        r = ctx.check_quote(side.get("source"), q, f"{cid} {label}")
        if isinstance(r, str):
            prov["source"] = r
        prov["quote_verified"] = bool(r)
        if r and not (C.number_in_text(v, q) or ("%" in q and C.number_in_text(v * 100, q))):
            ctx.issue("WARN", f"{cid}: {label} value {v} does not appear in its quote (derived value? say so)")
            prov["value_in_quote"] = False
    else:
        # Reconstruct a literal missing quotation only from the exact indexed anchor.
        anchor = str(side.get("source") or "")
        located = ctx.units.get(anchor) if "#" in anchor else None
        if located and len(located) <= 240 and C.numbers_in(located) == [v]:
            prov.update(quote=located, quote_verified=True, quote_origin="exact_source_anchor")
            return v, prov
        prov["quote_verified"] = False
        if not str(side.get("source", "")).startswith("case.json"):
            ctx.issue("WARN", f"{cid}: {label} paper/case value without a verbatim quote")
    return v, prov


def tol_lookup(plan_tols, name):
    for t in plan_tols or []:
        if str(t.get("metric", "")).strip().lower() == str(name or "").strip().lower():
            return t
    return None


def fmt(v):
    if v is None:
        return "n/a"
    if isinstance(v, float):
        if v == 0:
            return "0"
        if abs(v) < 1e-3 or abs(v) >= 1e5:
            return f"{v:.4g}"
        return f"{v:.6g}"
    return str(v)


def effect_row(ctx, comp, runs, note=""):
    """A measured quantity with no reference to match (effect size, difference, ratio): value only, no verdict."""
    cid = comp.get("id") or "C?"
    side = comp.get("candidate") or comp.get("value") or comp.get("reference")
    v, prov = resolve_value(ctx, side, runs, cid, "value")
    return {"id": cid, "metric": comp.get("metric"), "type": "effect", "reference": None, "candidate": v,
            "reference_from": {}, "candidate_from": prov, "tolerance_name": None, "tolerance_rel": None,
            "tolerance_abs": None, "tolerance_basis": None, "tolerance_origin": None, "tolerance_status": "n/a",
            "abs_diff": None, "rel_diff": None, "verdict": "measured_effect", "note": note}


def compare(ctx, comp, runs, plan, prereg):
    cid = comp.get("id") or "C?"
    if comp.get("type") == "effect" or not comp.get("reference"):
        return effect_row(ctx, comp, runs)
    rs, cs = comp.get("reference") or {}, comp.get("candidate") or {}
    if (comp.get("type") == "run_vs_run" and isinstance(rs, dict) and isinstance(cs, dict)
            and bool(rs.get("formula")) != bool(cs.get("formula"))
            and (rs.get("run") or cs.get("run"))):
        side = rs if rs.get("formula") else cs
        ctx.issue("INFO", f"{cid}: one side is a derived formula and the other a raw metric (not the same quantity); "
                  "recorded as a measured effect without a verdict")
        return effect_row(ctx, {"id": cid, "metric": comp.get("metric"), "candidate": side}, runs,
                          note="sides were not the same quantity; reported as a measured value")
    ref, refp = resolve_value(ctx, comp.get("reference"), runs, cid, "reference")
    cand, candp = resolve_value(ctx, comp.get("candidate"), runs, cid, "candidate")
    tname = comp.get("tolerance")
    tol = tol_lookup((prereg or {}).get("tolerances"), tname)
    tol_status = "pre-registered"
    if tol is None:
        tol = tol_lookup((plan or {}).get("tolerances"), tname)
        tol_status = "declared after the first run (not pre-registered)" if prereg else "not pre-registered"
        if tol is None:
            ctx.issue("FAILED", f"{cid}: tolerance '{tname}' not in plan.json tolerances")
            tol = {}
            tol_status = "missing"
        else:
            ctx.issue("WARN", f"{cid}: tolerance '{tname}' {tol_status}")
    else:
        now = tol_lookup((plan or {}).get("tolerances"), tname)
        if now and (now.get("rel"), now.get("abs"), now.get("unit")) != (tol.get("rel"), tol.get("abs"), tol.get("unit")):
            ctx.issue("WARN", f"{cid}: tolerance '{tname}' was changed after the first run; the frozen value is used")
    row = {"id": cid, "metric": comp.get("metric"), "type": comp.get("type", ""), "reference": ref,
           "candidate": cand, "reference_from": refp, "candidate_from": candp, "tolerance_name": tname,
           "tolerance_rel": tol.get("rel"), "tolerance_abs": tol.get("abs"), "tolerance_basis": tol.get("basis"),
           "tolerance_origin": tol.get("origin"), "tolerance_status": tol_status}
    if refp.get("run") and row["type"] not in ("ablation", "diagnostic", "effect"):
        # A local reference implementation can check a method without recovering a published number.
        row["type"] = "run_vs_run"
    if ref is None or cand is None or (tol.get("rel") is None and tol.get("abs") is None):
        row.update({"abs_diff": None, "rel_diff": None, "verdict": "not_compared"})
        return row
    # A numerical match cannot recover a missing paper value or a contradicted citation.
    def unsupported(prov):
        if prov.get("formula"):
            return any(unsupported(p) for p in prov.get("inputs", {}).values())
        # A run operand carries a real execution record. A paper-side numeric operand
        # requires a located quotation, including when the worksheet omitted its text.
        return prov.get("quote_verified") is False or prov.get("value_in_quote") is False
    if unsupported(refp) or unsupported(candp):
        row.update(abs_diff=None, rel_diff=None, verdict="not_compared",
                   evidence_issue="A quoted operand could not be verified against its cited value.")
        ctx.issue("WARN", f"{cid}: withheld numerical verdict until the cited operand can be reproduced")
        return row
    try:
        cand,noise_factor,abs_tol=convert_comparison(comp,row,tol)
    except ValueError as exc:
        row.update(abs_diff=None,rel_diff=None,verdict="not_compared",evidence_issue=str(exc))
        ctx.issue("WARN",f"{cid}: {exc}")
        return row
    row["candidate"]=cand
    d = abs(cand - ref)
    rel = d / abs(ref) if ref != 0 else (0.0 if d == 0 else math.inf)
    allowed = (abs_tol or 0.0) + (tol.get("rel") or 0.0) * abs(ref)
    noise = max([x for x in (refp.get("run_to_run_max_abs_diff"), (candp.get("run_to_run_max_abs_diff") or 0)*noise_factor) if x] or [0.0])
    row.update({"abs_diff": d, "rel_diff": rel, "allowed_abs": allowed, "run_to_run_noise": noise})
    if d <= allowed:
        row["verdict"] = "within_tolerance"
    elif noise and d <= 3 * noise:
        row["verdict"] = "outside_tolerance_but_within_run_noise"
    else:
        row["verdict"] = "outside_tolerance"
    return row


def rule_grade(rows, runs):
    """Claim-level grade. A paper claim (one tolerance / reference value) is reproduced when at least one as-shipped
    candidate that the claim applies to lands within its pre-declared tolerance. A candidate that misses is reported
    per candidate (per_run) and explained by attributions; it does not by itself make a reproduced claim fail."""
    main = [r for r in rows if r.get("type") not in ("ablation", "run_vs_run", "diagnostic", "effect")]
    judged = [r for r in main if r["verdict"] != "not_compared"]
    if not runs:
        return "undeterminable", "no candidate run was recorded"
    if not judged:
        paired = [r for r in rows if r.get("type") == "run_vs_run" and r["verdict"] != "not_compared"]
        if paired:
            n = sum(r["verdict"] == "within_tolerance" for r in paired)
            return "undeterminable", (f"{n}/{len(paired)} comparable local run pairs agree within tolerance. "
                                       "No comparable published result was tested.")
        return "undeterminable", "no comparable published result was tested"
    claims = {}
    for r in judged:
        k = (r.get("tolerance_name") or r.get("metric"), json.dumps(r.get("reference"), sort_keys=True, default=str))
        claims.setdefault(k, []).append(r)
    ok = [k for k, rs in claims.items() if any(x["verdict"] == "within_tolerance" for x in rs)]
    miss = [r["candidate_from"].get("run") for r in judged if r["verdict"] != "within_tolerance"]
    miss = sorted({m for m in miss if m})
    failed = [n for n, r in runs.items() if r.get("status") != "ok" and not r.get("patches")]
    tail = (f"; as-shipped candidate(s) outside tolerance on some claim: {', '.join(miss)} (see per-candidate "
            f"verdicts and attributions)" if miss else "")
    if len(ok) == len(claims) and failed:
        return "partially_reproduced", (f"{len(ok)}/{len(claims)} paper claims reproduced by an as-shipped candidate, "
                                        f"but shipped run(s) {', '.join(failed)} failed" + tail)
    if len(ok) == len(claims):
        return "reproduced", (f"{len(ok)}/{len(claims)} paper claims reproduced within the pre-declared tolerance by "
                              f"an as-shipped candidate" + tail)
    if not ok:
        return "not_reproduced", f"0/{len(claims)} paper claims reproduced by any as-shipped candidate" + tail
    return "partially_reproduced", f"{len(ok)}/{len(claims)} paper claims reproduced by an as-shipped candidate" + tail


def script_of(cmd):
    m = re.search(r"[\w./-]+\.(?:py|R|r|jl|m|sh)\b", cmd or "")
    return m.group(0) if m else (cmd or "")


def shipped_runs(runs):
    """Names of runs that execute a candidate as shipped: no patch, no extra env, and the shortest command of its
    script (CLI-argument ablations of the same script are not 'as shipped')."""
    order = sorted(runs, key=lambda k: (runs[k].get("started") or "", k))
    best = {}
    for rn in order:
        rec = runs[rn]
        if rec.get("patches") or rec.get("extra_env") or not re.search(r"\.(?:py|R|r|jl|m|sh)\b", rec.get("cmd") or ""):
            continue
        c = (rec.get("cmd") or "").strip()
        if " -c " in f" {c} ":
            continue
        sc = script_of(c)
        if sc not in best or len(c) < len(best[sc][1]):
            best[sc] = (rn, c)
    return {rn for rn, _ in best.values()}


def tol_runs_filter(t, runs):
    """A tolerance may name the candidates it applies to: `runs` (list), or `keys` whose values all equal `key`
    (then `keys` only restricts). A run matches a named candidate if it is that run, an ablation named
    '<name>_...', or a run of the same script. No restriction -> every run that prints the key."""
    names = t.get("runs")
    keys = t.get("keys") or {}
    if not names and keys and t.get("key") and all(v == t.get("key") for v in keys.values()):
        names = list(keys)
    if not names:
        return lambda rn: True
    names = [str(x) for x in names]
    # Only an as-shipped named run (no patches, no extra env) extends the match to other runs of its script; a named
    # ablation must not pull in the shipped run it modifies (that run belongs to a different condition).
    scripts = {script_of(runs[x].get("cmd")) for x in names
               if x in runs and not runs[x].get("patches") and not runs[x].get("extra_env")}
    scripts.discard("")
    return lambda rn: (rn in names or any(rn.startswith(x + "_") for x in names)
                       or script_of(runs[rn].get("cmd")) in scripts)


def shared_key_conflicts(plan):
    """Two tolerances that read the same printed key but carry different paper values describe different conditions
    (e.g. a metric reported with and without a preprocessing step). Without `runs` every run would be judged against
    both values, producing spurious outside-tolerance rows. Each such tolerance must name its candidates."""
    groups = {}
    for t in (plan or {}).get("tolerances", []) or []:
        ref = t.get("reference")
        if not isinstance(ref, dict) or not t.get("key") or t.get("runs") or t.get("keys"):
            continue
        groups.setdefault(t.get("key"), []).append(t)
    out = []
    for key, ts in groups.items():
        vals = {str(t["reference"].get("value")) for t in ts}
        if len(ts) > 1 and len(vals) > 1:
            names = ", ".join(f"'{t.get('metric')}' ({t['reference'].get('value')})" for t in ts)
            out.append(f"tolerances {names} all read key '{key}' with different paper values: each describes a "
                       f"different condition; add \"runs\": [the candidate(s) that implement that condition] to each "
                       f"in tolerances.json (ablations named <run>_* follow their run), then rerun")
    return out


def auto_comparisons(plan, runs):
    """Paper-vs-run rows built from plan.json tolerances that carry `reference` + `key`: one per run that printed
    the key. IDs T1, T2, ... in tolerance order, then run start order (stable for a given set of runs)."""
    out, n = [], 0
    order = sorted(runs, key=lambda k: (runs[k].get("started") or "", k))
    shipped_set = shipped_runs(runs)
    for t in (plan or {}).get("tolerances", []) or []:
        ref = t.get("reference")
        keys = t.get("keys") or {}
        if not isinstance(ref, dict) or not (t.get("key") or keys):
            continue
        applies = tol_runs_filter(t, runs)
        for rn in order:
            if not applies(rn):
                continue
            key = keys.get(rn, t.get("key"))
            if not key or key not in (runs[rn].get("metrics") or {}):
                continue
            n += 1
            rec = runs[rn]
            shipped = rn in shipped_set
            out.append({"id": f"T{n}", "metric": f"{t.get('metric')} [{rn}]", "tolerance": t.get("metric"),
                        "type": "paper_vs_run" if shipped else "ablation", "auto": True,
                        "reference": ref, "candidate": {"run": rn, "key": key, **({"unit": t["output_unit"]} if t.get("output_unit") else {})}})
    return out


KEYMAP = [
    (r"conclu|结论|grade|分级|verdict|判定", "conclusion"),
    (r"attribut|归因|差异原因|cause|discrepan|diff|偏差", "attributions"),
    (r"compar|比较|对比|tolerance|容差|metric|指标|验算|核对", "comparisons"),
    (r"param|参数|超参|config", "parameters"),
    (r"env|环境|依赖|depend|hardware|硬件", "environment"),
    (r"run|运行|执行|command|命令|log|日志|code|代码|step|步骤", "runs"),
    (r"material|材料|清单|checklist|inventory|resource|source|来源|原始", "materials"),
    (r"evidence|证据|定位|anchor|trace|出处", "evidence"),
    (r"status|状态", "status"),
    (r"uncertain|不确定|limit|局限|缺失|missing|未报告|risk|风险", "uncertainties"),
    (r"change|变更|修改|record|记录|人工|handoff|接管", "change_log"),
    (r"result|结果|答案|answer|summary|摘要|主结果", "conclusion"),
]



def note_zh(n):
    """Chinese rendering of the rule-set confidence notes (report only; JSON keeps the English note)."""
    pats = [(r"^two verified statements of the paper disagree$", "论文两处已核验的表述相互矛盾"),
            (r"^ablation (\S+) moves the value \((.+) -> (.+)\) and closes the gap$", r"消融 \1 使数值从 \2 变为 \3，并闭合差距"),
            (r"^ablation (\S+) matches the reference within tolerance$", r"消融 \1 在容差内与参考值一致"),
            (r"^run-vs-run test (\S+) shows a measurable effect \((.+) -> (.+)\)$", r"运行间对照 \1 显示可测效应（\2 -> \3）"),
            (r"^ablation (\S+) measurably changes the value \((.+) -> (.+)\) but does not close the gap alone$",
             r"消融 \1 使数值可测地变化（\2 -> \3），但不能单独闭合差距"),
            (r"^measured effect (\S+) = (.+)$", r"测得效应 \1 = \2"),
            (r"^test (\S+) \((\S+)\) leaves the value unchanged: this cause does not explain the gap on its own$",
             r"验证 \1（\2）未改变数值：该原因不能单独解释差距"),
            (r"^test (\S+) \((\S+)\) does not isolate this cause$", r"验证 \1（\2）不能单独隔离该原因"),
            (r"^no ablation run recorded for this cause$", "该原因没有对应的消融运行"),
            (r"^confirmed by the failure record of run\(s\) (.+)$", r"由运行 \1 的失败记录确认")]
    for a, b in pats:
        if re.match(a, n or ""):
            return re.sub(a, b, n)
    return n


def reason_zh(r):
    """Chinese rendering of the deterministic check summary (report only)."""
    m = re.match(r"^checks run: (\d+)/(\d+) quotes/code lines verified at their anchors; (\d+) comparisons computed from run "
                 r"records; tolerances (frozen before the first run|NOT frozen); (\d+)/(\d+) runs ok; (\d+) warnings \(checks.json\)$", r or "")
    if not m:
        return r
    g = m.groups()
    return (f"已执行检查：{g[0]}/{g[1]} 条引文/代码行在其锚点处核验通过；{g[2]} 项比较由运行记录计算；容差"
            f"{'已在首次运行前冻结' if g[3].startswith('frozen') else '未冻结'}；{g[4]}/{g[5]} 次运行成功；{g[6]} 条警告（checks.json）")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default=C.WORK)
    ap.add_argument("--out", default=C.OUT)
    ap.add_argument("--input", default="/input")
    ap.add_argument("--table", action="store_true", help="print the auto comparison table and exit (no writes)")
    a = ap.parse_args()
    ctx = Ctx(a.work, a.input)
    meta = ctx.meta
    lang = meta.get("language", "en")
    plan = C.read_json(os.path.join(a.work, "plan.json"))
    tolj = C.read_json(os.path.join(a.work, "tolerances.json"))
    if tolj is not None:
        plan = dict(plan or {})
        plan["tolerances"] = tolj.get("tolerances", []) if isinstance(tolj, dict) else tolj
    prereg = C.read_json(os.path.join(a.work, "plan.preregistered.json"))
    comp = C.read_json(os.path.join(a.work, "compare.json"))
    env = C.read_json(os.path.join(a.work, "env_snapshot.json"), {}) or {}
    runs = load_runs(a.work)
    if plan is None:
        ctx.issue("MISSING", "/app/work/plan.json (materials, parameters, tolerances) missing or invalid JSON")
        plan = {}
    if prereg is None:
        ctx.issue("WARN", "no plan.preregistered.json: tolerances were not frozen before the runs")
    if comp is None:
        if not a.table:
            ctx.issue("MISSING", "/app/work/compare.json missing or invalid JSON")
        comp = {}

    # parameters
    params = []
    for p in plan.get("parameters", []) or []:
        p = dict(p)
        if p.get("origin") not in ORIGINS:
            ctx.issue("WARN", f"parameter '{p.get('name')}': origin must be one of {ORIGINS}")
        if p.get("quote"):
            r = ctx.check_quote(p.get("source"), p.get("quote"), f"parameter '{p.get('name')}'")
            if isinstance(r, str):
                p["source"] = r
            p["quote_verified"] = bool(r)
        if isinstance(p.get("code_values"), dict):
            p["code_values"] = {k: fix_code_anchor(ctx, v, f"parameter '{p.get('name')}' code value {k}")
                                for k, v in p["code_values"].items()}
        params.append(p)
    # materials
    inv_paths = {it["path"] for it in meta.get("inventory", [])}
    mats = []
    for m in plan.get("materials", []) or []:
        m = dict(m)
        f = str(m.get("source") or "").split("#")[0]
        if m.get("status") == "found" and f and f not in inv_paths and not f.startswith("case.json"):
            ctx.issue("WARN", f"material '{m.get('item')}' marked found but '{f}' is not in the inventory")
        sha = next((it["sha256_16"] for it in meta.get("inventory", []) if it["path"] == f), None)
        if sha and not m.get("version") and m.get("status") in ("found", "partial"):
            m["version"] = f"sha256:{sha}"
        mats.append(m)
    if not mats:
        ctx.issue("MISSING", "plan.json materials checklist is empty")
    # comparisons
    for msg in shared_key_conflicts(plan):
        ctx.issue("FAILED", msg)
        if a.table:
            print("FAILED " + msg)
    autos = auto_comparisons(plan, runs)
    if a.table:
        print("Auto comparisons (from plan.json tolerances with reference + key); cite these ids, do not repeat them:")
        for c in autos:
            r = compare(ctx, c, runs, plan, prereg)
            print(f"  {r['id']} {r['metric']} ({r['type']}): ref {fmt(r['reference'])} vs {fmt(r['candidate'])} "
                  f"abs {fmt(r.get('abs_diff'))} rel {fmt(r.get('rel_diff'))} -> {r['verdict']}")
        if not autos:
            print("  (none: add reference + key to plan tolerances, or write every comparison in compare.json)")
        print("Run metrics: " + "; ".join(f"{n}: {', '.join(list((r.get('metrics') or {}).keys())[:8])}"
                                          for n, r in runs.items()))
        return
    own = comp.get("comparisons", []) or []
    seen = {(json.dumps(c.get("reference"), sort_keys=True), json.dumps(c.get("candidate"), sort_keys=True))
            for c in own}
    autos = [c for c in autos if (json.dumps(c["reference"], sort_keys=True),
                                  json.dumps(c["candidate"], sort_keys=True)) not in seen]
    rows = [compare(ctx, c, runs, plan, prereg) for c in autos + own]
    for rn, rec in runs.items():
        for pt in rec.get("patches", []) or []:
            old, new = str(pt.get("old") or ""), str(pt.get("new") or "")
            fit = re.findall(r"(?<![\w.*])\d*\.?\d+\s*\*(?!\*)\s*|(?<!\*)\*\s*\d*\.?\d+(?![\w.])", new)
            if fit and not any(f.strip() in old for f in fit):
                ctx.issue("WARN", f"run {rn}: patch multiplies by a constant ({fit[0].strip()}): an ablation must restore a "
                          "stated setting, not scale the result toward the paper value; report the factor as an effect")
    shipped_set = shipped_runs(runs)
    for r in rows[len(autos):]:
        if r.get("type") in ("ablation", "run_vs_run", "diagnostic", "effect"):
            continue
        cr = r["candidate_from"].get("run")
        if r["candidate_from"].get("formula") or (cr and cr not in shipped_set) or not cr:
            ctx.issue("INFO", f"{r['id']}: candidate is not a candidate run as shipped ({cr or 'formula'}); "
                      "counted as a cross-check/ablation, not in the as-shipped grade")
            r["type"] = "ablation"
    for r in rows:
        if (r.get("rel_diff") not in (None, math.inf) and r["rel_diff"] > 5 and r.get("type") == "run_vs_run"
                and r["reference_from"].get("key") != r["candidate_from"].get("key")):
            ctx.issue("WARN", f"{r['id']}: sides differ by {r['rel_diff']:.0f}x - are both sides the same quantity? "
                      "(a derived difference needs a formula on the candidate side too; else drop the row)")
    if not rows:
        ctx.issue("MISSING", "no comparisons (neither auto rows from plan tolerances nor compare.json comparisons)")
    by_id = {r["id"]: r for r in rows}
    # attributions
    atts = []
    for d in comp.get("attributions", []) or []:
        d = dict(d)
        if d.get("category") not in CATEGORIES:
            ctx.issue("WARN", f"{d.get('id')}: category must be one of {CATEGORIES}")
        ev_ok = []
        for e in d.get("evidence", []) or []:
            r = ctx.check_quote(e.get("source"), e.get("quote"), f"{d.get('id')} evidence")
            if isinstance(r, str):
                e["source"] = r
            e["verified"] = bool(r)
            ev_ok.append(bool(r))
        claimed = d.get("confidence")
        tc = d.get("test_comparison")
        t = by_id.get(tc)
        failed_env = [n for n, r in runs.items() if r.get("status") != "ok"
                      and str(r.get("diagnosis") or "").startswith(("environment", "network", "data", "hardware"))]
        paper_q = [e for e in d.get("evidence", []) or [] if e.get("verified")
                   and not re.search(r"\.(py|R|r|jl|m|sh|ipynb|c|cpp|f90)(#|$)", str(e.get("source") or ""))]
        base = [by_id[c] for c in d.get("comparisons", []) if c in by_id and c != tc
                and t and by_id[c].get("tolerance_name") == t.get("tolerance_name")]  # same quantity only
        band = (t or {}).get("allowed_abs") or 0.0
        moved = [b for b in base if t and b.get("candidate") is not None and t.get("candidate") is not None
                 and abs(b["candidate"] - t["candidate"]) > band and b["candidate"] != t["candidate"]]
        is_test = bool(t) and t.get("type") != "paper_vs_run"
        ref_is_run = bool(t) and not t["reference_from"].get("source") and t.get("type") != "effect"
        # confidence is set by rule from the recorded runs and verified quotes (the agent's own label is ignored)
        if d.get("category") in ("environment", "data") and failed_env and not (t and t["verdict"] == "within_tolerance"):
            conf, note = "confirmed", "confirmed by the failure record of run(s) " + ", ".join(failed_env)
        elif d.get("category") == "paper_inconsistency" and len({e.get("source") for e in paper_q}) >= 2:
            conf, note = "confirmed", "two verified statements of the paper disagree"
        elif is_test and t["verdict"] == "within_tolerance" and moved:
            conf, note = "confirmed", (f"ablation {tc} moves the value ({fmt(moved[0]['candidate'])} -> "
                                       f"{fmt(t['candidate'])}) and closes the gap")
        elif is_test and t["verdict"] == "within_tolerance" and not base and not ref_is_run:
            conf, note = "confirmed", f"ablation {tc} matches the reference within tolerance"
        elif is_test and ref_is_run and str(t["verdict"]).startswith("outside"):
            conf, note = "confirmed_partial", (f"run-vs-run test {tc} shows a measurable effect "
                                               f"({fmt(t['reference'])} -> {fmt(t['candidate'])})")
        elif is_test and t["verdict"] != "not_compared" and moved:
            conf, note = "confirmed_partial", (f"ablation {tc} measurably changes the value ({fmt(moved[0]['candidate'])}"
                                               f" -> {fmt(t['candidate'])}) but does not close the gap alone")
        elif is_test and t.get("type") == "effect" and t.get("candidate") not in (None, 0, 0.0):
            conf, note = "confirmed_partial", f"measured effect {tc} = {fmt(t['candidate'])}"
        elif t:
            conf, note = "likely", (f"test {tc} ({t['verdict']}) leaves the value unchanged: this cause does not "
                                    "explain the gap on its own" if t["verdict"] == "within_tolerance" and base else
                                    f"test {tc} ({t['verdict']}) does not isolate this cause")
            if claimed == "confirmed":
                ctx.issue("WARN", f"{d.get('id')}: test {tc} does not isolate the cause ({t['verdict']}); set to likely")
        else:
            conf, note = ("likely" if paper_q or any(e.get("verified") for e in d.get("evidence", []) or [])
                          else "hypothesis"), "no ablation run recorded for this cause"
            if claimed == "confirmed":
                ctx.issue("WARN", f"{d.get('id')}: 'confirmed' needs test_comparison -> an ablation run; set to {conf}")
        d["confidence"] = conf
        d["confidence_note"] = note
        if ev_ok and not all(ev_ok) and d.get("confidence") == "confirmed":
            d["confidence"] = "likely"
        atts.append(d)
    known = set(by_id) | {d.get("id") for d in atts}
    texts = [json.dumps(atts, ensure_ascii=False), json.dumps(comp.get("conclusion") or {}, ensure_ascii=False),
             json.dumps(comp.get("contract") or {}, ensure_ascii=False), json.dumps(comp.get("unresolved") or [],
                                                                                    ensure_ascii=False)]
    for ref in sorted(set(re.findall(r"\b([CD]\d+[a-z]?)\b", " ".join(texts)))):
        if ref not in known:
            ctx.issue("FAILED", f"text cites {ref}, which is not a comparison or attribution id")
    outside = [r["id"] for r in rows if r["verdict"].startswith("outside") and r.get("type") != "ablation"]
    explained = {c for d in atts for c in d.get("comparisons", [])}
    for cid in outside:
        if cid not in explained:
            ctx.issue("MISSING", f"{cid} is outside tolerance but no attribution covers it")
    # conclusion
    concl = dict(comp.get("conclusion") or {})
    rg, why = rule_grade(rows, runs)
    g = concl.get("grade")
    if g not in GRADES:
        ctx.issue("WARN", f"conclusion.grade '{g}' not in {GRADES}; rule grade used")
        g = rg
    if GRADES.index(g) > GRADES.index(rg) and g != "undeterminable" and rg == "reproduced":
        ctx.issue("FAILED", f"conclusion.grade '{g}' is lower than the rule grade '{rg}' ({why}). If a paper claim is "
                  f"really not reproduced, add its tolerance (reference + key + runs) so the failing row exists; if a "
                  f"candidate implements a different condition than a claim, restrict that tolerance with runs. "
                  f"Otherwise set grade '{rg}' and make summary/contract say the same")
    if GRADES.index(g) < GRADES.index(rg) and g != "undeterminable":
        concl["grade_note"] = f"author grade '{g}' is more favourable than the rule grade '{rg}' ({why}); rule grade kept"
        g = rg
    concl["grade"] = g
    concl["rule"] = why
    per_run = {}
    for r in rows:
        if r.get("type") in ("run_vs_run", "ablation", "diagnostic", "effect") or r["verdict"] == "not_compared":
            continue
        rn = r["candidate_from"].get("run") or "?"
        pr = per_run.setdefault(rn, {"within": 0, "total": 0, "comparisons": []})
        pr["total"] += 1
        pr["within"] += r["verdict"] == "within_tolerance"
        pr["comparisons"].append(f"{r['id']}:{r['verdict']}")
    for rn, pr in per_run.items():
        pr["verdict"] = ("matches_reference" if pr["within"] == pr["total"] else
                         "does_not_match" if pr["within"] == 0 else "partly_matches")
    concl["per_run"] = per_run
    local_checks = {}
    for row in rows:
        if row["type"] == "run_vs_run":
            name = row["candidate_from"].get("run") or row["id"]
            local_checks.setdefault(name, {}).setdefault(row["verdict"], []).append(row["id"])
    if local_checks:
        concl["local_checks"] = local_checks
    envd = plan.get("environment_differences") or []
    if envd:
        env["differences_vs_paper"] = envd
    concl["grade_label"] = ZH.get(g, g) if lang == "zh" else g
    if lang == "zh":
        concl["rule"] = re.sub(r"(\d+)/(\d+) key comparisons within (?:the pre-declared )?tolerance",
                               r"\1/\2 项关键比较（论文值 vs 原样运行）落在事前容差内", concl["rule"])
        rr = concl["rule"]
        rr = re.sub(r"(\d+)/(\d+) comparable local run pairs agree within tolerance\. No comparable published result was tested\.",
                    r"\1/\2 组可比的本地运行结果落在容差内。暂无可核对的论文实测值。", rr)
        rr = rr.replace("no candidate run was recorded", "暂无候选运行记录").replace(
            "no comparable published result was tested", "暂无可核对的论文实测值")
        rr = re.sub(r"(\d+)/(\d+) paper claims reproduced (?:within the pre-declared tolerance )?by (?:an|any) "
                    r"as-shipped candidate", r"\1/\2 项论文结论由原样运行的候选在事前容差内复现", rr)
        rr = re.sub(r"; as-shipped candidate\(s\) outside tolerance on some claim: (.+?) \(see per-candidate "
                    r"verdicts and attributions\)", r"；原样运行时部分指标超出容差的候选：\1（见逐候选判定与差异归因）", rr)
        concl["rule"] = rr
        concl["rule"] = concl["rule"].replace(", but shipped run(s) ", "，但原样运行失败：").replace(
            " paper comparison(s) of modified runs outside tolerance", " 项修改后运行与论文值的比较超出容差")

    if lang == "zh":
        prose = [("conclusion.summary", concl.get("summary")), ("conclusion.paper_level", concl.get("paper_level")),
                 ("plan.scope", plan.get("scope"))] + [(f"{d.get('id')}.cause", d.get("cause")) for d in atts]
        en = [k for k, v in prose if isinstance(v, str) and len(v) > 40 and not C.is_zh(v * 3)]
        if en:
            ctx.issue("WARN", "case language is Chinese but these prose fields are English (rewrite in Chinese): "
                      + ", ".join(en))
    # status
    hard = [x for x in ctx.issues if x[0] in ("FAILED", "MISSING")]
    keys = meta.get("contract_keys", [])
    answers = dict(comp.get("contract") or {})
    specs = meta.get("output_contract") or {}
    typed = {k for k in keys if declared_type(specs.get(k))}
    if "reproduction_grade" in typed:
        answers["reproduction_grade"] = g
    for k in sorted(typed):
        try:
            answers[k] = contract_value(k, specs[k], answers.get(k), prereg)
        except ValueError as error:
            ctx.issue("WARN", f"contract field {k}: {error}")
            answers[k] = None
    missing_keys = [k for k in keys if answers.get(k) is None or
                    (isinstance(answers[k], str) and not answers[k].strip())]
    for k in missing_keys:
        ctx.issue("MISSING", f"compare.json contract['{k}'] (supply the requested JSON value)")
    failed_runs = [n for n, r in runs.items() if r.get("status") != "ok"]
    status = "success" if not hard and not missing_keys and not failed_runs else "partial"
    if not runs:
        status = "partial"
    reason = []
    if failed_runs:
        reason.append("runs not ok: " + ", ".join(f"{n} ({runs[n].get('status')}: {runs[n].get('diagnosis')})"
                                                  for n in failed_runs))
    if hard:
        reason.append(f"{len(hard)} unresolved check(s), see checks.json")
    if missing_keys:
        reason.append("contract keys without answer: " + ", ".join(missing_keys))

    nq = [e for e in (p.get("quote_verified") for p in params) if e is not None]
    nq += [r["reference_from"].get("quote_verified") for r in rows if "quote_verified" in r["reference_from"]]
    nq += [e.get("verified") for d in atts for e in d.get("evidence", [])]
    checks_summary = (f"checks run: {sum(bool(x) for x in nq)}/{len(nq)} quotes/code lines verified at their anchors; "
                      f"{len(rows)} comparisons computed from run records; tolerances "
                      f"{'frozen before the first run' if prereg else 'NOT frozen'}; {sum(r.get('status') == 'ok' for r in runs.values())}/{len(runs)} runs ok; "
                      f"{len([x for x in ctx.issues if x[0] == 'WARN'])} warnings (checks.json)")
    runs_out = []
    for n, r in runs.items():
        runs_out.append({"name": n, "cmd": r.get("cmd"), "cwd": r.get("cwd"), "status": r.get("status"),
                         "patches": [p.get("spec") for p in r.get("patches", [])], "extra_env": r.get("extra_env"),
                         "reps": [{"rep": x["rep"], "exit_code": x["exit_code"], "wall_s": x["wall_s"],
                                   "stdout_sha256_16": x.get("stdout_sha256_16"), "output_files": x.get("output_files")}
                                  for x in r.get("reps", [])],
                         "deterministic": r.get("deterministic"), "diagnosis": r.get("diagnosis"),
                         "metrics": dict(list((r.get("metrics") or {}).items())[:40]), "note": r.get("note"),
                         "log": f"/app/work/runs/{n}/stdout_rep1.txt"})
    evidence = []
    for p in params:
        if p.get("source"):
            evidence.append({"claim": f"parameter {p.get('name')} = {p.get('used_value', p.get('paper_value'))}",
                             "source": p.get("source"), "quote": p.get("quote"), "verified": p.get("quote_verified")})
    for r in rows:
        rp = r["reference_from"]
        if rp.get("source"):
            evidence.append({"claim": f"{r['id']} reference {fmt(r['reference'])}", "source": rp.get("source"),
                             "quote": rp.get("quote"), "verified": rp.get("quote_verified")})
    for d in atts:
        for e in d.get("evidence", []):
            evidence.append({"claim": f"{d.get('id')} {d.get('category')}", "source": e.get("source"),
                             "quote": e.get("quote"), "verified": e.get("verified")})
    uncertainties = list(comp.get("unresolved") or [])
    for m in mats:
        if m.get("status") in ("missing", "needs_request", "partial"):
            if lang == "zh":
                st = {"missing": "缺失", "needs_request": "需申请", "partial": "部分可得"}.get(m.get("status"), m.get("status"))
                uncertainties.append(f"材料{st}：{m.get('item')}（{m.get('note', '')}）".strip())
            else:
                uncertainties.append(f"material {m.get('status')}: {m.get('item')} ({m.get('note', '')})".strip())
    for lvl, t in ctx.issues:
        if lvl in ("FAILED", "MISSING"):
            uncertainties.append(f"check {lvl}: {t}")
    env_out = {k: env.get(k) for k in ("python", "platform", "machine", "cpu_count", "gpu", "packages",
                                       "missing_packages", "env_vars")}
    from_runs = next(iter(runs.values()), {})
    env_out["fixed_run_env"] = from_runs.get("fixed_env")
    env_out["differences_vs_paper"] = plan.get("environment_differences") or []
    change_log = [f"prepare: inventory of {len(meta.get('inventory', []))} files, text extraction, code analysis",
                  f"plan: {len(params)} parameters, {len(mats)} materials, {len((plan or {}).get('tolerances', []))} "
                  f"tolerances; frozen before first run: {bool(prereg)} ({(prereg or {}).get('_frozen_at', '-')})"]
    for n, r in runs.items():
        change_log.append(f"run {n}: {r.get('cmd')} patches={[p.get('spec') for p in r.get('patches', [])]} "
                          f"status={r.get('status')} at {r.get('started')}")
    change_log.append(f"finalize: {len(rows)} comparisons, {len(atts)} attributions, grade {g} ({why})")
    if concl.get("grade_note"):
        change_log.append(concl["grade_note"])

    def r6(x):
        return float(f"{x:.6g}") if isinstance(x, float) and math.isfinite(x) else (None if isinstance(x, float) else x)

    def compact_row(r):
        rf, cf = r["reference_from"], r["candidate_from"]
        out = {"id": r["id"], "metric": r["metric"], "type": r["type"], "reference": r["reference"], "comparison_unit": r.get("comparison_unit"),
               "candidate_as_reported": r.get("candidate_as_reported"), "candidate_source_unit":r.get("candidate_source_unit"),
               "reference_from": ({"source": rf.get("source"), "quote": rf.get("quote"),
                                   "quote_verified": rf.get("quote_verified")} if rf.get("source") else
                                  {k: rf.get(k) for k in ("run", "key", "formula") if rf.get(k)}),
               "candidate": r["candidate"],
               "candidate_from": {k: cf.get(k) for k in ("run", "key", "formula", "patches", "status")
                                  if cf.get(k) not in (None, [], "")},
               "abs_diff": r6(r.get("abs_diff")), "rel_diff": r6(r.get("rel_diff")),
               "tolerance": {k: v for k, v in (("rel", r.get("tolerance_rel")), ("abs", r.get("tolerance_abs")),
                                               ("origin", r.get("tolerance_origin")),
                                               ("frozen", r.get("tolerance_status"))) if v is not None},
               "run_to_run_noise": r6(r.get("run_to_run_noise")), "verdict": r["verdict"]}
        if r.get("note"):
            out["note"] = r["note"]
        return {k: v for k, v in out.items() if v not in (None, {}, [])}

    def compact_run(r):
        return {"name": r["name"], "cmd": r["cmd"], "cwd": r.get("cwd"), "patches": r["patches"],
                "extra_env": r.get("extra_env") or None, "status": r["status"],
                "exit_codes": [x["exit_code"] for x in r["reps"]], "wall_s": [x["wall_s"] for x in r["reps"]],
                "deterministic": r.get("deterministic"), "diagnosis": r.get("diagnosis"),
                "metrics": r.get("metrics"), "note": r.get("note") or None,
                "log": f"run_logs/{r['name']}.stdout_rep1.txt"}

    structured = {"conclusion": concl, "attributions": atts, "comparisons": [compact_row(r) for r in rows],
                  "parameters": params,
                  "environment": env_out, "runs": [{k: v for k, v in compact_run(r).items() if v is not None}
                                                   for r in runs_out], "materials": mats, "evidence": evidence,
                  "status": {"status": status, "reason": "; ".join(reason) or checks_summary},
                  "uncertainties": uncertainties, "change_log": change_log}
    headline = build_headline(lang, concl, rows, atts)
    if local_checks:
        headline["local_checks"] = local_checks
    result = {"case_id": meta.get("case_id"), "headline": headline}
    used_kinds = set()
    for k in keys:
        if k in typed or isinstance(answers.get(k), (int, float, bool, list, dict)):
            result[k] = answers.get(k)
            continue
        desc = str(specs.get(k, ""))
        kind = None
        for pat, kd in KEYMAP:
            if re.search(pat, k, re.I):
                kind = kd
                break
        if kind is None:
            for pat, kd in KEYMAP:
                if re.search(pat, desc, re.I):
                    kind = kd
                    break
        ans = answers.get(k)
        if kind:
            used_kinds.add(kind)
        if kind and ans:
            result[k] = {"answer": ans, "details": structured[kind]}
        elif ans:
            result[k] = ans
        elif kind:
            result[k] = structured[kind]
        else:
            result[k] = None
    extra = {"status": status, "status_reason": structured["status"]["reason"], "reproduction_grade": g}
    for name, kind in (("conclusion", "conclusion"), ("materials_checklist", "materials"),
                       ("environment_snapshot", "environment"), ("parameter_table", "parameters"),
                       ("runs", "runs"), ("comparison_table", "comparisons"), ("attributions", "attributions"),
                       ("evidence_map", "evidence"), ("uncertainties", "uncertainties"), ("change_log", "change_log")):
        if kind in used_kinds:  # already attached under its output_contract key: no second copy
            continue
        extra[name] = structured[kind]
    for k, value in extra.items():
        if k in ("status", "reproduction_grade") and k not in typed:
            result[k] = value
        else:
            result.setdefault(k, value)
    result.setdefault("deliverables", ["result.json", "report.md", "parameters.csv", "comparison.csv",
                                    "attribution.csv", "materials_checklist.csv", "env_snapshot.json",
                                    "rerun.sh", "checks.json", "run_logs/", "plan.json", "plan.preregistered.json", "compare.json"])
    os.makedirs(a.out, exist_ok=True)
    C.write_json(os.path.join(a.out, "result.json"), result)
    C.write_json(os.path.join(a.out, "env_snapshot.json"), env)
    if prereg:
        C.write_json(os.path.join(a.out, "plan.preregistered.json"), prereg)
    if plan:
        C.write_json(os.path.join(a.out, "plan.json"), plan)
    if comp:
        C.write_json(os.path.join(a.out, "compare.json"), comp)
    C.write_json(os.path.join(a.out, "checks.json"), [{"level": l, "check": t} for l, t in ctx.issues])
    write_csvs(a.out, params, rows, atts, mats)
    write_rerun(a.out, runs)
    logd = os.path.join(a.out, "run_logs")
    os.makedirs(logd, exist_ok=True)
    for n in runs:
        for fn in sorted(os.listdir(os.path.join(a.work, "runs", n))):
            if fn.startswith(("stdout_rep", "stderr_rep")) or fn == "run.json":
                src = os.path.join(a.work, "runs", n, fn)
                if os.path.getsize(src) < 200_000:
                    with open(src, "rb") as fi, open(os.path.join(logd, f"{n}.{fn}"), "wb") as fo:
                        fo.write(fi.read())
    write_report(a.out, meta, lang, concl, mats, env_out, params, runs_out, rows, atts, uncertainties, status,
                 structured["status"]["reason"], comp, plan, prereg)
    for lvl, t in ctx.issues:
        print(f"{lvl}: {t}")
    print(f"status={status} grade={g} ({why}); comparisons={len(rows)} "
          f"within={sum(r['verdict'] == 'within_tolerance' for r in rows)} attributions={len(atts)} {C.elapsed()}")
    print("DONE" if not hard and not missing_keys else "FIX the FAILED/MISSING lines above, then rerun finalize")


VZH = {"within_tolerance": "复现（容差内）", "outside_tolerance": "未复现（超容差）",
       "outside_tolerance_but_within_run_noise": "超容差但在运行噪声内", "not_compared": "未比较"}


def clip(text, n):
    """Shorten at a sentence or clause end, never mid-word; text up to n characters is kept whole."""
    t = str(text or "").strip()
    if len(t) <= n:
        return t
    cut = max(t.rfind(ch, 0, n) for ch in ("。", ". ", "；", "; ", "，", ", "))
    return (t[:cut + 1] if cut > n // 3 else t[:n].rsplit(" ", 1)[0]).rstrip(",，;； ") + " …"


def fix_code_anchor(ctx, val, what):
    """`value @ file#Lnn`: check that line nn of file mentions the value's leading token; if not, move the anchor to
    the first line that does (INFO), or flag it (WARN). Other formats pass unchanged."""
    m = re.match(r"\s*(.*?)\s*@\s*([^#\s]+)#L(\d+)\s*$", str(val or ""))
    if not m:
        return val
    v, f, n = m.group(1), m.group(2), int(m.group(3))
    lines = ctx.file_text(f).splitlines()
    if not lines:
        return val
    if not 1 <= n <= len(lines):
        ctx.issue("WARN", f"{what}: {f}#L{n} is beyond the end of the file ({len(lines)} lines); fix the anchor")
    tok = re.findall(r"\d*\.?\d+(?:[eE][-+]?\d+)?", v)
    tok = tok[0] if tok else ""
    if not tok or (1 <= n <= len(lines) and tok in lines[n - 1]):
        return val
    hits = [i + 1 for i, ln in enumerate(lines) if tok in ln]
    if hits:
        ctx.issue("INFO", f"{what}: '{tok}' not at {f}#L{n}; anchor moved to {f}#L{hits[0]}")
        return f"{v} @ {f}#L{hits[0]}"
    ctx.issue("WARN", f"{what}: '{tok}' not found in {f} (file has {len(lines)} lines)")
    return val


def change_of(r, runs_by_name=None):
    """Short label of what a row's run changed relative to the shipped candidate, for tables: the run's --note
    when given, else the patches (old => new, clipped), else the command."""
    cf = r.get("candidate_from") or {}
    if cf.get("formula"):
        ins = sorted({str(v.get("run")) for v in (cf.get("inputs") or {}).values() if isinstance(v, dict) and v.get("run")})
        return f"formula `{clip(cf.get('formula'), 40)}` over {', '.join(ins)}" if ins else f"formula `{clip(cf.get('formula'), 40)}`"
    rec = (runs_by_name or {}).get(cf.get("run")) or {}
    if rec.get("note"):
        return clip(rec.get("note"), 90)
    bits = []
    for p in (cf.get("patches") or []):
        p = str(p)
        f, _, rest = p.partition("::")
        old, _, new = rest.partition("=>")
        bits.append(f"{f}: `{clip(old, 35)}` -> `{clip(new, 35)}`" if new else clip(p, 80))
    if bits:
        return "; ".join(bits)
    cmd = str(cf.get("cmd") or rec.get("cmd") or "")
    return "independent check (inline script)" if " -c " in f" {cmd} " else (f"`{clip(cmd, 70)}`" if cmd else "")


def build_headline(lang, concl, rows, atts):
    """Short summary: grade, then each key result with numbers, then the main causes."""
    zh = lang == "zh"
    V = {"within_tolerance": "复现" if zh else "reproduced",
         "outside_tolerance": "未复现" if zh else "not reproduced",
         "outside_tolerance_but_within_run_noise": "超容差但在运行噪声内" if zh else "outside tolerance, within run noise",
         "not_compared": "未比较" if zh else "not compared"}
    key = [r for r in rows if r.get("type") not in ("diagnostic", "effect")]
    main = ([r for r in key if r.get("type") == "paper_vs_run"]
            + [r for r in key if r["reference_from"].get("source") and r.get("type") != "paper_vs_run"]) or key
    lines = []
    effects = [f"{r['id']} {r['metric']}: {fmt(r['candidate'])}" for r in rows if r.get("type") == "effect"][:4]
    for r in (main + [r for r in key if r not in main])[:8]:
        rel = r.get("rel_diff")
        reld = "" if rel is None or rel == math.inf else (f"，相对差 {rel * 100:.2g}%" if zh else f", rel diff {rel * 100:.2g}%")
        cand = r["candidate_from"].get("run") or r["candidate_from"].get("formula") or ""
        if r.get("type") == "run_vs_run":
            lines.append(f"{r['id']} {r['metric']}: {fmt(r['reference'])} vs {fmt(r['candidate'])} "
                         f"({cand}{reld}) -> {r['verdict']}")
            continue
        lines.append(f"{r['id']} {r['metric']}: " + (f"论文/参考 {fmt(r['reference'])} vs 复算 {fmt(r['candidate'])}"
                                                     if zh else f"paper/ref {fmt(r['reference'])} vs run {fmt(r['candidate'])}")
                     + f" ({cand}{reld}) -> {V.get(r['verdict'], r['verdict'])}")
    causes = [f"{d.get('id')} [{d.get('category')}, {d.get('confidence')}] {clip(d.get('cause'), 320)}"
              for d in atts[:4]]
    vs_paper = [r for r in key if r["reference_from"].get("source")]  # every row whose reference is a paper value

    def ids(rs, good):
        return [f"{r['id']} ({r['metric']})" for r in rs
                if (r["verdict"] == "within_tolerance") == good and r["verdict"] != "not_compared"]
    shipped = [r for r in vs_paper if r.get("type") == "paper_vs_run"]
    modified = [r for r in vs_paper if r.get("type") != "paper_vs_run"]
    ok = {("原样运行" if zh else "as_shipped"): ids(shipped, True),
          ("修改后运行" if zh else "after_changes"): ids(modified, True)}
    bad = {("原样运行" if zh else "as_shipped"): ids(shipped, False),
           ("修改后运行" if zh else "after_changes"): ids(modified, False)}
    return {"grade": concl.get("grade_label", concl.get("grade")), "rule": concl.get("rule"),
            ("复现的指标" if zh else "reproduced"): ok, ("未复现的指标" if zh else "not_reproduced"): bad,
            ("关键结果" if zh else "key_results"): lines, ("测得效应" if zh else "measured_effects"): effects, ("主要差异原因" if zh else "main_causes"): causes,
            ("一句话结论" if zh else "one_line"): clip(concl.get("summary"), 900)}


def write_csvs(out, params, rows, atts, mats):
    def w(name, head, data):
        with open(os.path.join(out, name), "w", newline="", encoding="utf-8") as f:
            wr = csv.writer(f)
            wr.writerow(head)
            wr.writerows(data)
    w("parameters.csv", ["name", "paper_value", "code_values", "used_value", "origin", "source", "quote",
                         "quote_verified", "conflict"],
      [[p.get("name"), p.get("paper_value"), json.dumps(p.get("code_values"), ensure_ascii=False),
        p.get("used_value"), p.get("origin"), p.get("source"), p.get("quote"), p.get("quote_verified"),
        p.get("conflict")] for p in params])
    w("comparison.csv", ["id", "metric", "type", "reference", "reference_from", "candidate", "candidate_from",
                         "abs_diff", "rel_diff", "tolerance_rel", "tolerance_abs", "tolerance_status",
                         "run_to_run_noise", "verdict", "comparison_unit", "candidate_as_reported", "candidate_source_unit", "candidate_unit_factor", "evidence_issue"],
      [[r["id"], r["metric"], r["type"], fmt(r["reference"]), json.dumps(r["reference_from"], ensure_ascii=False),
        fmt(r["candidate"]), json.dumps(r["candidate_from"], ensure_ascii=False), fmt(r.get("abs_diff")),
        fmt(r.get("rel_diff")), r.get("tolerance_rel"), r.get("tolerance_abs"), r.get("tolerance_status"),
        fmt(r.get("run_to_run_noise")), r["verdict"], r.get("comparison_unit"), r.get("candidate_as_reported"), r.get("candidate_source_unit"), r.get("candidate_unit_factor"),r.get("evidence_issue")] for r in rows])
    w("attribution.csv", ["id", "comparisons", "category", "cause", "evidence", "test_comparison", "confidence"],
      [[d.get("id"), ";".join(d.get("comparisons", [])), d.get("category"), d.get("cause"),
        json.dumps(d.get("evidence"), ensure_ascii=False), d.get("test_comparison"), d.get("confidence")]
       for d in atts])
    w("materials_checklist.csv", ["done", "item", "category", "status", "source", "version", "note"],
      [["[x]" if m.get("status") == "found" else "[ ]", m.get("item"), m.get("category"), m.get("status"),
        m.get("source"), m.get("version"), m.get("note")] for m in mats])


def write_rerun(out, runs):
    L = ["#!/bin/bash", "# Re-run every recorded candidate/ablation exactly as in this report.",
         "# Usage: bash rerun.sh /path/to/case_package   (a copy of the original /input)", "set -u",
         'SRC=${1:-/input}; W=$(mktemp -d)']
    from_runs = next(iter(runs.values()), {})
    for k, v in (from_runs.get("fixed_env") or {}).items():
        L.append(f"export {k}={v}")
    for n, r in runs.items():
        L.append(f"\n# run {n} (status {r.get('status')}) {r.get('note') or ''}")
        L.append(f'rm -rf "$W/{n}"; cp -r "$SRC" "$W/{n}"; cd "$W/{n}/{r.get("cwd") or "."}"')
        for p in r.get("patches", []):
            if p.get("ok"):
                L.append(f"python3 - <<'PYEOF'\nimport pathlib\np = pathlib.Path({p['file']!r})\n"
                         f"p.write_text(p.read_text().replace({p['old']!r}, {p['new']!r}, 1))\nPYEOF")
        envs = " ".join(f"{k}={v}" for k, v in (r.get("extra_env") or {}).items())
        L.append(f"{envs + ' ' if envs else ''}{r.get('cmd')} > \"$W/{n}.stdout.txt\" 2>&1; echo \"{n} exit=$?\"")
    L.append('echo "outputs under $W"')
    with open(os.path.join(out, "rerun.sh"), "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")


def write_report(out, meta, lang, concl, mats, env, params, runs, rows, atts, unc, status, reason, comp, plan,
                 prereg):
    zh = lang == "zh"
    T = (lambda e, z: z if zh else e)
    L = [f"# {T('Reproduction / verification report', '复现与方法验证报告')}: {meta.get('case_id')}", ""]
    L.append(f"**{T('Grade', '结论分级')}: {concl.get('grade_label', concl.get('grade'))}** ({concl.get('rule')}). "
             f"{T('Run status', '运行状态')}: {({'success': '成功', 'partial': '部分完成', 'failed': '失败'}.get(status, status)) if zh else status} "
             f"({reason_zh(reason) if zh else reason})")
    hl = build_headline(lang, concl, rows, atts)
    L.append(f"\n## 0. {T('Key results', '关键结果')}\n")

    def tol_of(r):
        return " + ".join(x for x in (f"rel {r.get('tolerance_rel')}" if r.get("tolerance_rel") is not None else "",
                                      f"abs {r.get('tolerance_abs')}" if r.get("tolerance_abs") is not None else "") if x)

    def rel_of(r):
        rel = r.get("rel_diff")
        return "" if rel is None or rel == math.inf else f"{rel * 100:.2g}%"

    def verdict_of(r):
        return VZH.get(r["verdict"], r["verdict"]) if zh else r["verdict"]
    shipped = [r for r in rows if r.get("type") == "paper_vs_run"]
    others = [r for r in rows if r.get("type") not in ("paper_vs_run", "diagnostic", "effect")]
    runs_by_name = {x.get("name"): x for x in runs}
    effects = [r for r in rows if r.get("type") == "effect"]
    if shipped:
        L.append(f"**{T('A. Candidates as shipped vs the paper', 'A. 候选原样运行 vs 论文值')}**\n")
        L.append(f"| id | {T('metric [run]', '指标 [运行]')} | {T('paper', '论文值')} | {T('reproduced', '复算值')} | "
                 f"{T('rel diff', '相对差')} | {T('tolerance', '容差')} | {T('verdict', '判定')} |\n|---|---|---|---|---|---|---|")
        for r in shipped:
            L.append(f"| {r['id']} | {r['metric']} | {fmt(r['reference'])} | {fmt(r['candidate'])} | {rel_of(r)} | "
                     f"{tol_of(r)} | **{verdict_of(r)}** |")
    if others:
        L.append(f"\n**{T('B. Ablations and cross-checks (the change column names what each run changed)', 'B. 消融与交叉核对（“改动”列写明每次运行改了什么）')}**\n")
        L.append(f"| id | {T('metric [run]', '指标 [运行]')} | {T('change', '改动')} | {T('reference', '参考值')} | "
                 f"{T('value', '复算值')} | {T('rel diff', '相对差')} | {T('tolerance', '容差')} | {T('verdict', '判定')} |\n"
                 "|---|---|---|---|---|---|---|---|")
        for r in others:
            L.append(f"| {r['id']} | {r['metric']} | {change_of(r, runs_by_name) or '-'} | {fmt(r['reference'])} | {fmt(r['candidate'])} | "
                     f"{rel_of(r)} | {tol_of(r)} | **{verdict_of(r)}** |")
    if effects:
        L.append(f"\n**{T('C. Measured effects (values, no verdict)', 'C. 测得效应（仅数值，不判定）')}**\n")
        for r in effects:
            L.append(f"- {r['id']} {r['metric']}: {fmt(r['candidate'])}")
    if hl[T("main_causes", "主要差异原因")]:
        L.append("\n" + T("Main causes:", "主要差异原因：") + "\n")
        L.extend(f"- {c}" for c in hl[T("main_causes", "主要差异原因")])
    if concl.get("per_run"):
        L.append("\n" + T("Per run: ", "逐运行判定：") + "; ".join(
            f"{k} {v['verdict']} ({v['within']}/{v['total']})" for k, v in concl["per_run"].items()))
    if concl.get("summary"):
        L.append("\n" + str(concl["summary"]))
    if concl.get("paper_level"):
        L.append("\n" + T("Paper-level scope: ", "论文层面范围：") + str(concl["paper_level"]))
    if plan.get("scope"):
        L.append("\n" + T("Scope: ", "范围：") + str(plan["scope"]))
    L.append(f"\n## 1. {T('Materials checklist', '材料清单')}\n")
    L.append(T("| | item | category | status | source | version | note |", "| | 项目 | 类别 | 状态 | 来源 | 版本 | 说明 |") + "\n|---|---|---|---|---|---|---|")
    for m in mats:
        L.append(f"| {'[x]' if m.get('status') == 'found' else '[ ]'} | {m.get('item')} | {m.get('category')} | "
                 f"{m.get('status')} | {m.get('source') or ''} | {m.get('version') or ''} | {m.get('note') or ''} |")
    L.append(f"\n## 2. {T('Environment snapshot (measured)', '环境快照（实测）')}\n")
    L.append(f"python {env.get('python')}; {env.get('platform')}; cpu_count {env.get('cpu_count')}; gpu: {env.get('gpu')}")
    L.append("packages: " + ", ".join(f"{k}={v}" for k, v in (env.get("packages") or {}).items()))
    if env.get("missing_packages"):
        L.append(T("missing packages: ", "缺失依赖：") + ", ".join(env["missing_packages"]))
    L.append(T("fixed run env: ", "固定运行环境变量：") + f"{env.get('fixed_run_env')}")
    if env.get("differences_vs_paper"):
        L.append("\n" + T("| item | paper | this run | impact |", "| 项目 | 论文声明 | 本次运行 | 影响 |") + "\n|---|---|---|---|")
        for e in env["differences_vs_paper"]:
            L.append(f"| {e.get('item')} | {e.get('paper')} | {e.get('actual')} | {e.get('impact', '')} |")
    L.append(f"\n## 3. {T('Parameter table', '参数表')}\n")
    L.append(T("| name | paper | code | used | origin | source | conflict |", "| 参数 | 论文值 | 代码值 | 采用值 | 依据类别 | 来源 | 冲突 |") + "\n|---|---|---|---|---|---|---|")
    for p in params:
        L.append(f"| {p.get('name')} | {p.get('paper_value', '')} | {'; '.join(f'{k}: {v}' for k, v in (p.get('code_values') or {}).items()) if isinstance(p.get('code_values'), dict) else (p.get('code_values') or '')} | "
                 f"{p.get('used_value', '')} | {p.get('origin')} | {p.get('source', '')} | {p.get('conflict') or ''} |")
    L.append(f"\n## 4. {T('Runs', '运行记录')}\n")
    L.append(T("| run | command | patches | status | reps (wall s) | deterministic |", "| 运行 | 命令 | 补丁 | 状态 | 重复（耗时 s） | 确定性 |") + "\n|---|---|---|---|---|---|")
    for r in runs:
        L.append(f"| {r['name']} | `{r['cmd']}` | {'; '.join(r['patches']) or '-'} | {r['status']} | "
                 f"{', '.join(str(x['wall_s']) for x in r['reps'])} | {r.get('deterministic')} |")
    L.append(f"\n## 5. {T('Comparison (tolerances frozen before the first run)', '结果比较（容差在首次运行前冻结）')}\n")
    if prereg:
        L.append(T(f"Tolerances frozen at {prereg.get('_frozen_at')}.", f"容差冻结时间 {prereg.get('_frozen_at')}。"))
    L.append(T("| id | metric | type | reference | candidate | abs diff | rel diff | tolerance | verdict |", "| id | 指标 | 类型 | 参考值 | 复算值 | 绝对差 | 相对差 | 容差 | 判定 |") + "\n"
             "|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        src = r["reference_from"].get("source") or f"run {r['reference_from'].get('run')}"
        tol = " + ".join(x for x in (f"rel {r.get('tolerance_rel')}" if r.get("tolerance_rel") is not None else "",
                                     f"abs {r.get('tolerance_abs')}" if r.get("tolerance_abs") is not None else "") if x)
        L.append(f"| {r['id']} | {r['metric']} | {r['type']} | {fmt(r['reference'])} ({src}) | {fmt(r['candidate'])} "
                 f"(run {r['candidate_from'].get('run', '-')}) | {fmt(r.get('abs_diff'))} | {fmt(r.get('rel_diff'))} | "
                 f"{tol} [{r.get('tolerance_status')}] | **{r['verdict']}** |")
    L.append(f"\n## 6. {T('Attribution of differences', '差异归因')}\n")
    for d in atts:
        ev = "; ".join(f"{e.get('source')} \"{e.get('quote')}\"{'' if e.get('verified') else ' (UNVERIFIED)'}"
                       for e in d.get("evidence", []))
        L.append(f"- **{d.get('id')}** [{d.get('category')}, {d.get('confidence')}] {d.get('cause')} "
                 f"({T('comparisons', '对应比较')} {', '.join(d.get('comparisons', []))}; "
                 f"{T('test', '验证')} {d.get('test_comparison') or '-'}). {T('Evidence', '证据')}: {ev}"
                 + (f" ({note_zh(d['confidence_note']) if zh else d['confidence_note']})" if d.get("confidence_note") else ""))
    L.append(f"\n## 7. {T('Missing items, uncertainties, hand-over points', '缺失项、不确定项与人工接管点')}\n")
    for u in unc:
        L.append(f"- {u}")
    L.append(f"\n## 8. {T('How to re-check', '如何复核')}\n")
    L.append(T("`bash rerun.sh <copy of the case package>` re-runs every recorded command with the same environment "
               "variables and patches; compare its stdout with comparison.csv. Per-run logs and records: run_logs/<name>.*",
               "`bash rerun.sh <案例包副本>` 按相同环境变量与补丁重跑全部记录的命令；把输出与 comparison.csv 对照。"
               "逐次运行日志与记录见 run_logs/<name>.*。"))
    with open(os.path.join(out, "report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")


if __name__ == "__main__":
    main()
