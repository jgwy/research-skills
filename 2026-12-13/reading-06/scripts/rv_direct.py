"""Small-case helpers. The caller selects the documented protocol and supplies the reference calculation."""
import json
import math
from pathlib import Path
import platform
import shlex
import subprocess

from rv_dimensions import convert_comparison


def freeze(path, protocol):
    """Write once before execution. On resume, read a matching protocol without changing it."""
    path = Path(path)
    record = dict(protocol=protocol, python=platform.python_version(), platform=platform.platform())
    serial = json.dumps(record, ensure_ascii=False, indent=2, allow_nan=False)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf8") as out:
            out.write(serial + "\n")
    except FileExistsError:
        if json.loads(path.read_text(encoding="utf8")) != json.loads(serial):
            raise ValueError("The protocol or environment changed. Keep the original and document any new run separately.")
    return record


def run(argv, cwd, timeout=45):
    """Run one reviewed local numeric program without shell expansion. Caller saves the record."""
    argv = [str(arg) for arg in argv]
    rec = dict(command=shlex.join(argv), cwd=str(Path(cwd).resolve()))
    try:
        proc = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, errors="replace", timeout=timeout)
        rec.update(exit_code=proc.returncode, stdout=proc.stdout, stderr=proc.stderr)
    except (OSError, subprocess.TimeoutExpired) as exc:
        rec.update(exit_code=None, error=str(exc))
    return rec


def difference(reference, candidate, *, ref_unit=None, candidate_unit=None, atol=0, rtol=0, abs_unit=None):
    """Compare real scalars with the additive absolute-plus-relative rule in the reference unit."""
    row = dict(reference=reference, candidate_as_reported=candidate, candidate_source_unit=candidate_unit,
               comparison_unit=ref_unit, abs_diff=None, rel_diff=None, verdict="not_compared")
    finite = lambda x: type(x) in (float, int) and math.isfinite(x)
    if not (finite(reference) and finite(candidate)):
        row["reason"] = "undefined or non-finite operand"
        for k in ("reference", "candidate_as_reported"):
            if not finite(row[k]):
                row[k] = None
        return row
    if not (finite(atol) and finite(rtol) and min(atol, rtol) >= 0):
        raise ValueError("Specify a finite, nonnegative tolerance.")
    row["candidate"] = candidate
    try:
        x, factor, absolute = convert_comparison(
            {"reference": {"unit": ref_unit}, "candidate": {"unit": candidate_unit}}, row,
            {"abs": atol, "unit": abs_unit})
    except ValueError as exc:
        row.pop("candidate", None)
        row["reason"] = str(exc)
        return row
    delta, limit = abs(x-reference), absolute + rtol*abs(reference)
    if not all(finite(v) for v in (delta, limit, x)):
        raise ValueError("Overflow after conversion. Use a suitable numerical representation.")
    row.update(candidate=x, candidate_unit_factor=factor, abs_diff=delta,
               rel_diff=delta/abs(reference) if reference else None, allowed_abs=limit,
               verdict="within_tolerance" if delta <= limit else "outside_tolerance")
    return row


def declared_type(spec):
    """Recognize explicit JSON types only. Other descriptions are free-form instructions."""
    if isinstance(spec, dict):
        spec = spec.get("type")
    t = str(spec).strip().lower()
    t = {"numeric": "number", "float": "number", "int": "integer", "bool": "boolean",
         "list": "array", "dict": "object", "str": "string"}.get(t, t)
    return t if t in ("integer", "number", "boolean", "array", "object", "string") else None


def contract_value(key, spec, answer, prereg=None):
    """Recover an unambiguous scalar without mining numbers from a sentence."""
    kind = declared_type(spec)
    if not kind:
        return answer
    if kind in ("number", "integer"):
        code = {"absolute_tolerance": "abs", "abs_tol": "abs", "atol": "abs",
                "relative_tolerance": "rel", "rel_tol": "rel", "rtol": "rel"}.get(key.lower())
        frozen = [item for item in (prereg or {}).get("tolerances", []) if code and item.get(code) is not None]
        amounts = {(item[code], item.get("unit") if code == "abs" else None) for item in frozen}
        if len(amounts) == 1:
            # The frozen plan is authoritative for a single global tolerance, including exact zero.
            answer = next(iter(amounts))[0]
        elif len(amounts) > 1:
            raise ValueError("multiple frozen tolerances or units, supply per-metric values")
    if kind in ("number", "integer", "boolean") and isinstance(answer, str):
        try:
            answer = json.loads(answer.strip())
        except ValueError:
            pass
    if kind == "integer" and type(answer) is float and answer.is_integer():
        answer = int(answer)
    types = dict(integer=(int,), number=(float, int), boolean=(bool,), string=(str,), array=(list,), object=(dict,))
    if type(answer) not in types[kind] or (type(answer) is float and not math.isfinite(answer)):
        raise ValueError("expected a native JSON " + kind)
    return answer
