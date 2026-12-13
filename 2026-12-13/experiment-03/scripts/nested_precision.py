"""Balanced two-level pilot: separate variance of remounts from within-remount repeats."""
import json
import math
import statistics
import sys


def quantitative(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError("Non-numeric or non-finite quantity")
    return value


def design(model):
    pilot = [[quantitative(v) for v in group] for group in model["pilot"]]
    sizes = [len(g) for g in pilot]
    if len(pilot) < 2 or min(sizes) < 1 or sum(sizes) <= len(pilot):
        raise ValueError("Need two independent groups and at least one within-group residual degree of freedom")
    total = sum(sizes)
    means = [statistics.mean(group) for group in pilot]
    grand = sum(n*x for n,x in zip(sizes,means))/total
    ms_within = sum(sum((x-m)**2 for x in group) for group,m in zip(pilot,means))/(total-len(pilot))
    ms_between = sum(n*(m-grand)**2 for n,m in zip(sizes,means))/(len(pilot)-1)
    effective_repeats = (total-sum(n*n for n in sizes)/total)/(len(pilot)-1)
    repeat_var = ms_within
    raw_between = (ms_between-ms_within)/effective_repeats
    unit_var = max(0.,raw_between)
    for key in ("shared_u", "setup_min", "remount_min", "read_min", "max_min", "target_u"):
        if quantitative(model[key]) < 0:
            raise ValueError("Negative physical magnitude: " + key)
    options = []
    for n in model["independent_units"]:
        for k in model["repeat_reads"]:
            if any(type(x) is not int or x < 1 for x in (n, k)):
                raise ValueError("Counts must be positive integers")
            u = math.sqrt(model["shared_u"] ** 2 + unit_var / n + repeat_var / (n * k))
            t = model["setup_min"] + n * (model["remount_min"] + k * model["read_min"])
            options.append(dict(units=n, reads_each=k, predicted_u=u, minutes=t, fits=u <= model["target_u"] and t <= model["max_min"]))
    feasible = [r for r in options if r["fits"]]
    return dict(source=model["source"], unit=model["unit"], within_variance=repeat_var, between_variance=unit_var,
                pilot_group_sizes=sizes, effective_repeats=effective_repeats, between_variance_truncated=(raw_between < 0), options=options,
                fastest=min(feasible, key=lambda r:(r["minutes"],r["predicted_u"])) if feasible else None)


if __name__ == "__main__":
    with open(sys.argv[1]) as stream:
        print(json.dumps(design(json.load(stream)), indent=2, allow_nan=False))
