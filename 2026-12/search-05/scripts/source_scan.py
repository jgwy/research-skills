"""Read original research materials at portable locators and check a case deliverable."""
import argparse
import json
import re
from pathlib import Path

TEXT = {".txt", ".md", ".csv", ".tsv", ".log"}
STRUCTURED = {".json", ".jsonl"}
PATH_TOKEN = re.compile(r"^[A-Za-z_][A-Za-z_0-9-]*$")


def leaves(value, path="$"):
    if isinstance(value, dict):
        for key, child in value.items():
            part = "." + key if PATH_TOKEN.fullmatch(key) else "[" + json.dumps(key, ensure_ascii=False) + "]"
            yield from leaves(child, path + part)
    elif isinstance(value, list):
        for i, child in enumerate(value):
            yield from leaves(child, path + f"[{i}]")
    elif isinstance(value, (str, int, float, bool)):
        yield path, str(value)


def source_rows(path):
    text = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".json":
        yield from leaves(json.loads(text))
    else:
        for i, line in enumerate(text.splitlines(), 1):
            if line.strip():
                yield f"L{i}", line


def inside(directory, name):
    path = (directory / name).resolve()
    return path if path.is_relative_to(directory.resolve()) else None


def inventory(directory, file_name, find, cap):
    directory = directory.resolve()
    if file_name:
        path = inside(directory, file_name)
        if path is None or not path.is_file():
            raise ValueError("Requested file is unavailable")
        paths = [path]
    else:
        paths = sorted(p for p in directory.rglob("*") if p.is_file() and not p.is_symlink())
    lines = []
    skipped = []
    for path in paths:
        if path.suffix.lower() not in TEXT | STRUCTURED:
            skipped.append(str(path.relative_to(directory)))
            continue
        if path.stat().st_size > 2_000_000:
            skipped.append(str(path.relative_to(directory)) + " (large; inspect separately)")
            continue
        rel = path.relative_to(directory)
        for loc, value in source_rows(path):
            if find and find.casefold() not in value.casefold():
                continue
            line = f"{rel} {loc}  {value[:1400]}"
            lines.append(line)
            cap -= len(line) + 1
            if cap <= 0:
                return "\n".join(lines) + "\n[more material: select --file and --find]"
    if skipped:
        lines.append("Additional sources: " + ", ".join(skipped))
    return "\n".join(lines)


def nodes(obj):
    if isinstance(obj, dict):
        yield obj
        for child in obj.values():
            yield from nodes(child)
    elif isinstance(obj, list):
        for child in obj:
            yield from nodes(child)


def compact(s):
    return " ".join(s.split())


def verify_quote(directory, name, loc, quote, cache):
    """Return a phrase match result at its cited location in an original source."""
    path = inside(directory, name)
    if path is None or not path.is_file():
        return "unavailable source"
    suffix = path.suffix.lower()
    if suffix not in TEXT | STRUCTURED:
        return "unsupported_format"
    if path not in cache:
        cache[path] = dict(source_rows(path))
    rows = cache[path]
    bounds = re.fullmatch(r"L(\d+)(?:\s*[-–]\s*L?(\d+))?", loc, re.I)
    if bounds and suffix != ".json":
        first = int(bounds[1])
        last = int(bounds[2] or first)
        if first < 1 or last < first or last-first > 2000 or f"L{last}" not in rows:
            return "invalid line interval"
        passage = " ".join(rows.get(f"L{i}", "") for i in range(first, last + 1))
    elif suffix == ".json" and loc.startswith("$"):
        passage = rows.get(loc, "")
    else:
        return "unsupported_format"
    return "verified" if quote.strip() and compact(quote) in compact(passage) else "quote missing at locator"


def check(directory, target):
    result = json.loads(target.read_text(encoding="utf-8-sig"))
    case = json.loads((directory / "case.json").read_text(encoding="utf-8-sig"))
    contract = case.get("output_contract", {})
    required = contract.get("required", list(contract)) if isinstance(contract, dict) else contract
    required = [k for k in required if isinstance(k, str)]
    issues = ["missing field: " + k for k in required if k not in result]
    if case.get("case_id") is not None and result.get("case_id") != case["case_id"]:
        issues.append("case_id mismatch")
    cache = {}
    verified = 0
    unchecked = 0
    for row in nodes(result):
        quote = row.get("quote")
        if not isinstance(quote, str) or not quote.strip():
            continue
        name = row.get("file", row.get("source_file"))
        loc = row.get("locator")
        if not isinstance(name, str) or not isinstance(loc, str):
            unchecked += 1
            continue
        state = verify_quote(directory, name, loc, quote, cache)
        if state == "verified":
            verified += 1
        elif state == "unsupported_format":
            unchecked += 1
        else:
            issues.append(f"{name} {loc}: {state}")
    return dict(verified=verified, other_locator_or_format=unchecked, issues=issues)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--file")
    parser.add_argument("--find")
    parser.add_argument("--limit", type=int, default=12000)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    if args.check:
        print(json.dumps(check(args.directory, args.check), ensure_ascii=False, indent=2))
    else:
        print(inventory(args.directory, args.file, args.find, args.limit))


if __name__ == "__main__":
    main()
