"""Assess a printed confidence interval against its null and an optional equivalence margin."""
import argparse
import json
from decimal import Decimal


def assess(low, high, null, margins=None, rounded=False, noninferiority=None):
    if not all(v.is_finite() for v in (low, high, null)) or low > high:
        raise ValueError("Require finite, ordered interval endpoints and a finite null.")
    result = {"interval": [str(low), str(high)], "null": str(null),
              "null_relation": "includes" if low <= null <= high else "excludes"}
    if margins:
        left, right = margins
        if not(left.is_finite() and right.is_finite() and left < null < right):
            raise ValueError("Equivalence limits must bracket the null.")
        contained = left < low <= high < right
        result["margin_relation"] = "strictly_inside" if contained else "not_strictly_inside"
        if rounded and left <= low <= high <= right and (low == left or high == right):
            result["margin_relation"] = "printed_at_margin_request_precision"
    if noninferiority:
        direction, bound = noninferiority
        if not bound.is_finite() or not ((direction == "higher" and bound < null) or
                                         (direction == "lower" and bound > null)):
            raise ValueError("The noninferiority limit must lie on the unfavorable side of the null.")
        endpoint = low if direction == "higher" else high
        passes = endpoint > bound if direction == "higher" else endpoint < bound
        verdict = "strict_margin_met" if passes else "strict_margin_not_met"
        if rounded and endpoint == bound:
            verdict = "printed_at_margin_request_precision"
        result["noninferiority"] = {"favorable": direction, "margin": str(bound),
                                    "decision_endpoint": str(endpoint), "relation": verdict}
    if rounded and null in (low, high):
        result["null_relation"] = "printed_at_null_request_precision"
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for field in ("low", "high", "null"):
        p.add_argument(field, type=Decimal)
    p.add_argument("--margins", nargs=2, type=Decimal)
    p.add_argument("--rounded", action="store_true")
    p.add_argument("--ni-higher", type=Decimal, help="Lower noninferiority margin; higher effects are favorable.")
    p.add_argument("--ni-lower", type=Decimal, help="Upper noninferiority margin; lower effects are favorable.")
    args = p.parse_args()
    try:
        options = [("higher", args.ni_higher), ("lower", args.ni_lower)]
        ni = [(direction, value) for direction, value in options if value is not None]
        if len(ni) > 1 or (ni and args.margins):
            raise ValueError("Choose the prespecified equivalence or one-sided noninferiority comparison.")
        print(json.dumps(assess(args.low, args.high, args.null, args.margins, args.rounded,
                                ni[0] if ni else None), indent=2))
    except ValueError as exc:
        p.exit(1, str(exc) + "\n")
