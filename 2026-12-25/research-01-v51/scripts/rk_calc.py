#!/usr/bin/env python3
"""rk_calc.py: deterministic arithmetic, interval, quadrature, z-score, and unit helper for research synthesis.

Stdlib only (no eval). Every calculation records formula, operands (with optional evidence_id / source:anchor),
unit, assumptions, and rounded + full numeric outputs to /app/work/calculations.json, and appends a logged
entry to /app/work/tool_log.json.

Usage:
  python3 rk_calc.py /app/work/calc_spec.json [--work /app/work]
  python3 rk_calc.py --expr "73.04 - 67.4" --id diff --unit "km/s/Mpc" --assumptions "rounded abstracts" [--work /app/work]

Supported ops in spec JSON (list or {"calculations": [...]}):
  diff          a - b
  ratio         a / b
  pct_change    100 * (a - b) / b
  quadrature    sqrt(sum(v**2 for v in values))
  z_score       (a - b) / sqrt(sa**2 + sb**2)  (or (a - b) / s_combined)
  interval      [center - lower, center + upper]  (lower/upper stored as positive magnitudes)
  weighted_mean sum(w*x)/sum(w), se = 1/sqrt(sum(w)) where w = 1/sigma**2 if sigma supplied
  unit_scale    value * factor
  expr          safe AST expression (+, -, *, /, **, sqrt, abs, min, max, log, log10, exp, hypot, round)
"""
import argparse
import ast
import json
import math
import operator
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True

BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.Mod: operator.mod,
}
UNARY_OPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}
FUNCS = {
    "sqrt": math.sqrt,
    "abs": abs,
    "min": min,
    "max": max,
    "log": math.log,
    "log10": math.log10,
    "exp": math.exp,
    "hypot": math.hypot,
    "round": round,
}


def safe_eval(expr, names=None):
    names = names or {}
    tree = ast.parse(str(expr), mode="eval")

    def _ev(node):
        if isinstance(node, ast.Expression):
            return _ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return float(node.value)
        if isinstance(node, ast.Name):
            if node.id in names:
                return float(names[node.id])
            if node.id == "pi":
                return math.pi
            raise ValueError(f"unknown name '{node.id}'")
        if isinstance(node, ast.BinOp) and type(node.op) in BIN_OPS:
            a, b = _ev(node.left), _ev(node.right)
            if isinstance(node.op, ast.Pow) and abs(b) > 100:
                raise ValueError("exponent too large")
            return BIN_OPS[type(node.op)](a, b)
        if isinstance(node, ast.UnaryOp) and type(node.op) in UNARY_OPS:
            return UNARY_OPS[type(node.op)](_ev(node.operand))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in FUNCS:
            args = [_ev(arg) for arg in node.args]
            return FUNCS[node.func.id](*args)
        raise ValueError(f"unsupported expression node: {type(node).__name__}")

    val = _ev(tree)
    if not isinstance(val, (int, float)) or not math.isfinite(val):
        raise ValueError(f"non-finite result: {val}")
    return float(val)


def num_of(x):
    if isinstance(x, dict):
        x = x.get("value")
    if isinstance(x, bool) or x is None:
        raise ValueError("missing numeric operand")
    return float(x)


def compute_one(item):
    cid = str(item.get("id") or "calc")
    op = str(item.get("op") or ("expr" if item.get("expr") else "")).lower()
    ops = item.get("operands") or {}
    nd = int(item.get("decimals", 4))
    res = {
        "id": cid,
        "op": op,
        "unit": item.get("unit") or "",
        "assumptions": item.get("assumptions") or "",
        "operands": ops,
        "evidence_ids": sorted({
            str(v.get("evidence_id")) for v in (ops.values() if isinstance(ops, dict) else ops)
            if isinstance(v, dict) and v.get("evidence_id")
        } | {str(e) for e in (item.get("evidence_ids") or [])}),
        "status": "ok",
    }
    try:
        if op == "diff":
            a, b = num_of(ops["a"]), num_of(ops["b"])
            val = a - b
            res["formula"] = f"{a} - {b}"
            res["value"] = round(val, nd)
            res["value_full"] = repr(val)
        elif op == "ratio":
            a, b = num_of(ops["a"]), num_of(ops["b"])
            if b == 0:
                raise ValueError("division by zero")
            val = a / b
            res["formula"] = f"{a} / {b}"
            res["value"] = round(val, nd)
            res["value_full"] = repr(val)
        elif op == "pct_change":
            a, b = num_of(ops["a"]), num_of(ops["b"])
            if b == 0:
                raise ValueError("division by zero (baseline=0)")
            val = 100.0 * (a - b) / b
            res["formula"] = f"100 * ({a} - {b}) / {b}"
            res["value"] = round(val, nd)
            res["value_full"] = repr(val)
            if not res["unit"]:
                res["unit"] = "%"
        elif op == "quadrature":
            vals = [num_of(v) for v in (ops.get("values") if isinstance(ops, dict) else ops)]
            if not vals:
                raise ValueError("empty values")
            val = math.sqrt(sum(v * v for v in vals))
            res["formula"] = "sqrt(" + " + ".join(f"{v}^2" for v in vals) + ")"
            res["value"] = round(val, nd)
            res["value_full"] = repr(val)
        elif op == "z_score":
            a, b = num_of(ops["a"]), num_of(ops["b"])
            if "s_combined" in ops:
                se = num_of(ops["s_combined"])
                res["formula"] = f"({a} - {b}) / {se}"
            else:
                sa, sb = num_of(ops["sa"]), num_of(ops["sb"])
                se = math.hypot(sa, sb)
                res["formula"] = f"({a} - {b}) / sqrt({sa}^2 + {sb}^2)"
            if se <= 0:
                raise ValueError("non-positive standard error")
            val = (a - b) / se
            res["diff"] = round(a - b, nd)
            res["combined_error"] = round(se, nd)
            res["value"] = round(val, nd)
            res["value_full"] = repr(val)
        elif op == "interval":
            c = num_of(ops["center"])
            lo = abs(num_of(ops["lower"]))
            hi = abs(num_of(ops["upper"]))
            res["formula"] = f"[{c} - {lo}, {c} + {hi}]"
            res["low"] = round(c - lo, nd)
            res["high"] = round(c + hi, nd)
            res["value"] = [res["low"], res["high"]]
        elif op == "weighted_mean":
            entries = ops.get("items") if isinstance(ops, dict) else ops
            if not entries:
                raise ValueError("empty items")
            ws, xs = [], []
            for e in entries:
                xv = num_of(e["value"] if isinstance(e, dict) else e)
                if isinstance(e, dict) and e.get("sigma") is not None:
                    sg = num_of(e["sigma"])
                    if sg <= 0:
                        raise ValueError("sigma must be > 0")
                    wv = 1.0 / (sg * sg)
                else:
                    wv = num_of(e.get("weight", 1.0)) if isinstance(e, dict) else 1.0
                ws.append(wv)
                xs.append(xv)
            sw = sum(ws)
            if sw <= 0:
                raise ValueError("sum of weights must be > 0")
            mean = sum(w * x for w, x in zip(ws, xs)) / sw
            res["formula"] = "sum(w_i * x_i) / sum(w_i)"
            res["value"] = round(mean, nd)
            res["value_full"] = repr(mean)
            res["se_if_inverse_variance"] = round(1.0 / math.sqrt(sw), nd)
        elif op == "unit_scale":
            v, f = num_of(ops["value"]), num_of(ops["factor"])
            val = v * f
            res["formula"] = f"{v} * {f}"
            res["value"] = round(val, nd)
            res["value_full"] = repr(val)
        elif op == "expr":
            expr = item.get("expr") or ""
            names = {k: num_of(v) for k, v in ops.items()} if isinstance(ops, dict) else {}
            val = safe_eval(expr, names)
            res["formula"] = str(expr)
            res["value"] = round(val, nd)
            res["value_full"] = repr(val)
        else:
            raise ValueError(f"unknown op '{op}'")
    except Exception as e:
        res["status"] = "error"
        res["error"] = f"{type(e).__name__}: {e}"
    return res


def append_log(work, args, summary):
    lp = Path(work) / "tool_log.json"
    try:
        rows = json.loads(lp.read_text(encoding="utf-8")) if lp.is_file() else []
    except Exception:
        rows = []
    rows.append({
        "step": len(rows) + 1,
        "time_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "tool": "rk_calc.py",
        "args": args,
        "result": summary,
    })
    lp.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description="Deterministic calculation helper for deep research synthesis.")
    ap.add_argument("spec", nargs="?", help="JSON spec file (list of calcs or {'calculations': [...]})")
    ap.add_argument("--expr", default="", help="Single safe math expression")
    ap.add_argument("--id", default="calc1")
    ap.add_argument("--unit", default="")
    ap.add_argument("--assumptions", default="")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out-file", default="")
    ap.add_argument("--append", action="store_true", help="Append to existing calculations.json")
    a = ap.parse_args()
    work = Path(a.work)
    work.mkdir(parents=True, exist_ok=True)
    items = []
    if a.spec:
        raw = json.loads(Path(a.spec).read_text(encoding="utf-8"))
        items = raw.get("calculations", []) if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
    elif a.expr:
        items = [{"id": a.id, "op": "expr", "expr": a.expr, "unit": a.unit, "assumptions": a.assumptions}]
    else:
        ap.error("provide a spec JSON file or --expr")
    results = [compute_one(it) for it in items]
    out_path = Path(a.out_file) if a.out_file else (work / "calculations.json")
    existing = []
    if a.append and out_path.is_file():
        try:
            old = json.loads(out_path.read_text(encoding="utf-8"))
            existing = old.get("calculations", []) if isinstance(old, dict) else (old if isinstance(old, list) else [])
        except Exception:
            existing = []
    by_id = {x["id"]: x for x in existing if isinstance(x, dict) and x.get("id")}
    for r in results:
        by_id[r["id"]] = r
    merged = list(by_id.values())
    payload = {"updated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "calculations": merged}
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    ok = sum(1 for r in results if r["status"] == "ok")
    err = len(results) - ok
    summary = f"{ok}/{len(results)} calculations ok" + (f", {err} error(s)" if err else "")
    append_log(work, {"spec": a.spec or a.expr, "count": len(results)}, summary)
    print(f"rk_calc.py: {summary} -> {out_path}")
    for r in results:
        if r["status"] == "ok":
            print(f"  {r['id']} [{r['op']}]: {r.get('value')} {r.get('unit','')}  ({r.get('formula','')})" + (f" | assumes: {r['assumptions']}" if r.get("assumptions") else ""))
        else:
            print(f"  {r['id']} ERROR: {r.get('error')}")
    sys.exit(1 if err else 0)


if __name__ == "__main__":
    main()
