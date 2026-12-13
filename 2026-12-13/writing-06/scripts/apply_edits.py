"""Apply unique, non-overlapping manuscript edits against an immutable source."""
import argparse
import json
from pathlib import Path


def apply_edits(source, edits, allowed=None, protected=()):
    if not isinstance(edits, list):
        raise ValueError("The edit plan must be a JSON array.")
    ranges = []
    if allowed is not None:
        lines = source.splitlines(keepends=True)
        ends = [0]
        for line in lines:
            ends.append(ends[-1] + len(line))
        for first, last in allowed:
            if not (1 <= first <= last <= len(lines)):
                raise ValueError("Permission range falls outside source lines.")
            ranges.append((ends[first - 1], ends[last]))
    locks = []
    for literal in protected:
        if not literal or literal not in source:
            raise ValueError("A protected source quotation was empty or missing.")
        offset = 0
        while (pos := source.find(literal, offset)) >= 0:
            locks.append((pos, pos + len(literal)))
            offset = pos + 1
    spans = []
    for index, edit in enumerate(edits, 1):
        before = edit["before"]
        after = edit["after"]
        if not isinstance(before, str) or not before or not isinstance(after, str):
            raise ValueError(f"Edit {index} requires a nonempty before string and an after string.")
        candidates = []
        regions = ranges if allowed is not None else [(0, len(source))]
        for left, right in regions:
            pos = source.find(before, left, right)
            while pos >= 0:
                if not any(pos < b and pos + len(before) > a for a, b in locks):
                    candidates.append(pos)
                pos = source.find(before, pos + 1, right)
        starts = set(candidates)
        if len(starts) != 1:
            raise ValueError(f"Edit {index} has a missing or ambiguous authorized source span.")
        start = starts.pop()
        spans.append((start, start + len(before), after))
    pieces = []
    cursor = 0
    for start, end, replacement in sorted(spans):
        if start < cursor:
            raise ValueError("The edit plan contains overlapping source spans.")
        pieces.extend((source[cursor:start], replacement))
        cursor = end
    pieces.append(source[cursor:])
    return "".join(pieces)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("plan", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--allow-lines", action="append", metavar="FIRST:LAST",
                        help="Inclusive 1-based source line interval; repeat for additional spans.")
    parser.add_argument("--protect", type=Path, help="JSON array of exact inline source quotations to preserve.")
    args = parser.parse_args()
    try:
        source = args.source.read_bytes().decode("utf-8")
        plan = json.loads(args.plan.read_text(encoding="utf-8"))
        ranges = None
        if args.allow_lines:
            ranges = [tuple(map(int, interval.split(":"))) for interval in args.allow_lines]
        protected = json.loads(args.protect.read_text(encoding="utf-8")) if args.protect else []
        if not isinstance(protected, list) or any(not isinstance(q, str) for q in protected):
            raise ValueError("Supply inline locks as a JSON array of source strings.")
        output = apply_edits(source, plan, ranges, protected)
        with args.output.open("xb") as target:
            target.write(output.encode("utf-8"))
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.exit(1, f"Revision could not be assembled: {exc}\n")


if __name__ == "__main__":
    main()
