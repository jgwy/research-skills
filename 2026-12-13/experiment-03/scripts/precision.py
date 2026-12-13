"""Enumerate approved averaging settings and independent replicate counts under a measurement-time cap."""
import json
import math
import sys

def positive(value, allow_zero=False):
    if isinstance(value, bool) or not isinstance(value, (int,float)) or not math.isfinite(value):
        raise ValueError("Expected a finite numeric input.")
    if value < 0 or (not allow_zero and value == 0):
        raise ValueError("Input falls outside its physical domain.")
    return value

def evaluate(model):
    limit = positive(model["available_minutes"])
    target = positive(model["maximum_standard_uncertainty"])
    common = positive(model["shared_standard_uncertainty"], True)
    rows = []
    for setting in model["settings"]:
        sigma = positive(setting["repeatability_sd"], True)
        setup = positive(setting["setup_minutes"], True)
        per_read = positive(setting["minutes_per_independent_unit"])
        for n in setting["independent_counts"]:
            if isinstance(n, bool) or not isinstance(n,int) or n < 1:
                raise ValueError("Independent counts must be positive integers.")
            time = setup + n * per_read
            u = math.hypot(common, sigma / math.sqrt(n))
            rows.append(dict(setting=setting["id"], independent_units=n, minutes=time, standard_uncertainty=u,
                             time_margin=limit-time, uncertainty_margin=target-u, fits=time <= limit and u <= target,
                             provenance=setting["source"]))
    feasible = [r for r in rows if r["fits"]]
    return {"rows":rows, "least_time_feasible": min(feasible,key=lambda r:(r["minutes"],r["standard_uncertainty"])) if feasible else None}

if __name__ == "__main__":
    with open(sys.argv[1]) as f:
        print(json.dumps(evaluate(json.load(f)), indent=2, ensure_ascii=False, allow_nan=False))
