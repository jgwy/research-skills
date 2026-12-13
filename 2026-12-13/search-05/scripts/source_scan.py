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


def compact(s):
    return " ".join(s.split())


def verify_quote(directory, name, loc, quote, cache):
    from evidence_lines import quote_match
    return quote_match(directory,name,loc,quote,cache)


def study_sources(case):
    allowed = {}
    for record in case.get("study_inventory") or []:
        if not isinstance(record, dict):
            continue
        label = record.get("study") or record.get("id")
        if not label:
            continue
        files = record.get("files") or [record.get("file")]
        if isinstance(files,str):
            files = [files]
        for name in files:
            if isinstance(name,str):
                allowed.setdefault(str(label),set()).add(name)
    return allowed


def quote_rows(value, where="$", study=None):
    if isinstance(value, list):
        for i, item in enumerate(value):
            yield from quote_rows(item,f"{where}[{i}]",study)
    if not isinstance(value,dict):
        return
    label = value.get("study",study)
    if isinstance(label,(dict,list)):
        label = study
    locator = value.get("locator")
    name = value.get("file",value.get("source_file"))
    is_anchor = isinstance(locator,str) and isinstance(name,str)
    if is_anchor or isinstance(value.get("quote"),str):
        yield where,str(label) if label is not None else None,value
    for key,item in value.items():
        if isinstance(item,(list,dict)):
            yield from quote_rows(item,f"{where}.{key}",label)


def required_fields(contract):
    if isinstance(contract,dict):
        fields = contract.get('required_fields') or contract.get('required') or contract.get('fields')
        if not isinstance(fields,list):
            return list(contract.get("properties",contract))
    else:
        fields=contract if isinstance(contract,list) else []
    required=[]
    for field in fields:
        if isinstance(field,dict):
            field=field.get("name") or field.get("field") or field.get("key")
        if isinstance(field,str):
            required.append(field)
    return required


def check(directory, target, review=None, documents=None):
    result = json.loads(target.read_text(encoding="utf-8-sig"))
    case = json.loads((directory / "case.json").read_text(encoding="utf-8-sig"))
    contract = case.get("output_contract", {})
    required = required_fields(contract)
    issues = ["missing field: " + k for k in required if k not in result]
    if case.get("case_id") is not None and result.get("case_id") != case["case_id"]:
        issues.append("case_id mismatch")
    cache = {}
    verified = 0
    unchecked = 0
    studies=study_sources(case)
    original_files={inside(directory,name) for names in studies.values() for name in names}
    reviewed = []
    from card_sources import reference_map, summarize
    cards=reference_map(directory,case,result)
    from json_cards import attach
    attach(directory,case,result,cards)
    from edition_pages import edition_matches
    custom=json.loads(documents.read_text(encoding='utf-8-sig')) if documents else {}
    edition_matches(directory,case,result,cards,custom)
    linked=summarize(cards)
    for where,label,row in quote_rows(result):
        if where in cards:continue
        quote = row.get("quote")
        name = row.get("file",row.get("source_file"))
        loc = row.get("locator")
        if not isinstance(quote,str) or not quote.strip():
            if any(isinstance(row.get(key),str) for key in ("verbatim","excerpt","quotation")):
                issues.append(f"{where}: text under an alternate field; check the requested quotation key.")
            elif "quote" in row:
                issues.append(f"{where}: empty quotation.")
            unchecked += 1
            continue
        if not isinstance(name,str) or not isinstance(loc,str):
            unchecked += 1
            continue
        path=inside(directory,name)
        check=verify_quote(directory,name,loc,quote,cache)
        entry={"target":where,"study":label,"file":name,"locator":loc,"text_match":check}
        if check=="verified" and label in studies:
            assigned={inside(directory,f) for f in studies[label]}
            if path in original_files and path not in assigned:
                check="quoted passage belongs to another study in the inventory"
            elif isinstance(case.get("reader_statements"),str) and path==inside(directory,case["reader_statements"]):
                check="reader statement cited as primary evidence; supply the actual study location"
        entry["finding"]=check
        reviewed.append(entry)
        if check=="verified":
            verified += 1
        elif check=="unsupported_format":
            unchecked += 1
        else:
            issues.append(f"{where} — {name} {loc}: {check}")
    response=dict(verified=verified, other_locator_or_format=unchecked, issues=issues, locators_checked=len(reviewed), attention=[r for r in reviewed if r["finding"]!="verified"][:16])

    if linked['references']:
        response['keyed_passages']=linked
        response['all_locations']=len(reviewed)+linked['references']
        response['matched_locations']=verified+linked['located']
        issues.extend(f"{where} {file} {loc} {finding} {attention}" for where,file,loc,finding,attention in linked['review'])
    from attribution import review_cues
    cues=review_cues(directory,result)
    if cues:response['read_again']=cues
    if review:
        if review.suffix.lower()!='.html' or review.resolve()==target.resolve():
            raise ValueError('Choose a separate HTML filename for independent review.')
        from second_reader import make_report
        response['review']=make_report(directory,result,case,reviewed,review,cards)
    return response


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--file")
    parser.add_argument("--find")
    parser.add_argument("--limit", type=int, default=12000)
    parser.add_argument("--check", type=Path)
    parser.add_argument("--documents",type=Path,help="Optional local source-ID to file and page map")
    parser.add_argument("--review", type=Path,help="Separate offline second-reader file for an existing appraisal")
    args = parser.parse_args()
    if args.check:
        print(json.dumps(check(args.directory, args.check, args.review, args.documents), ensure_ascii=False, indent=2))
    else:
        print(inventory(args.directory, args.file, args.find, args.limit))


if __name__ == "__main__":
    main()
