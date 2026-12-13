"""Reconcile manuscript table cells and labelled numerical statements with CSV or TSV rows."""
from collections import defaultdict
from decimal import Decimal, InvalidOperation
import csv
from pathlib import Path
import re
import unicodedata


def normalized(s):
    return unicodedata.normalize("NFKC",s).replace("−","-").replace("≤","<=").replace("≥",">=").strip()


SCALAR = re.compile(r"(?P<op><=|>=|[=<>])?\s*(?P<value>[-+]?(?:\d[\d,]*(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?)(?P<percent>%)?")
PVALUE = re.compile(r"(?<![\w])(?:(?P<kind>adjusted|corrected|unadjusted|raw|nominal|holm|adjusted for multiplicity)[ -]*)?p(?:[- ]?value)?\s*(?P<measure>(?:<=|>=|[<>=])\s*(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?)",re.I)
MISSING = {"","-", "—","na","n/a","nan","null","missing","not reported","未报告","无"}


def scalar(s):
    match=SCALAR.fullmatch(normalized(s))
    if not match:
        return None
    try:
        value=Decimal(match["value"].replace(",",""))
    except InvalidOperation:
        return None
    if not value.is_finite():
        return None
    return match["op"] or "=", value, bool(match["percent"])


def word_key(text):
    return " ".join(re.findall(r"[a-zA-Z0-9]+|[一-鿿]+",normalized(text).casefold()))


def column_key(text):
    compact=word_key(text)
    terms=compact.split()
    if not terms:
        return ""
    if any(w in terms for w in ["p","pvalue","pval"]):
        if any(t in terms for t in ["adjusted","adj","holm","corrected","padj","fdr","bonferroni"]):
            return "adjusted p"
        if any(t in terms for t in ["raw","unadjusted","nominal"]):
            return "raw p"
        return "p"
    if compact in ("n","n units","n paired","sample size","n samples","n subjects","count","n observations"):
        return "n"
    if any(w in terms for w in ("low","lower","lcl","low95","lower95")):
        return "lower bound"
    if any(w in terms for w in ("high","upper","ucl","high95","upper95")):
        return "upper bound"
    return compact


def header_match(idx, headings, source):
    key=column_key(headings[idx])
    exact=[i for i,h in enumerate(source) if word_key(h)==word_key(headings[idx])]
    if len(exact)==1:return exact[0]
    candidates=[i for i,h in enumerate(source) if column_key(h)==key]
    if not candidates and len(key)>=3:
        candidates=[i for i,h in enumerate(source) if column_key(h).startswith(key+" ") or key.startswith(column_key(h)+" ")]
    if len(candidates)==1:return candidates[0]
    return None


def read_tables(root):
    for p in sorted(Path(root).rglob("*")):
        if not p.is_file() or p.suffix.lower() not in (".csv",".tsv"):
            continue
        with p.open(encoding="utf-8-sig",errors="replace",newline="") as f:
            reader=csv.reader(f,delimiter="\t" if p.suffix.lower()==".tsv" else ",")
            try:
                headers=next(reader,[])
                if len(headers)<2:continue
                # Exact row keys require all rows. Oversized files should be queried directly.
                data=[]
                for row in reader:
                    if len(row)==len(headers):data.append((reader.line_num,[x.strip() for x in row]))
                    if len(data)>10000:break
                if not data or len(data)>10000:continue
            except csv.Error:
                continue
        labels=defaultdict(set)
        for n, row in data:
            for cell in row:
                k=word_key(cell)
                if not k or len(k)<2 or cell.casefold() in MISSING or scalar(cell) is not None:continue
                if len(k)<100 and re.search(r"[a-z一-鿿]",k):
                    labels[k].add(n)
        if not labels:continue
        yield p.relative_to(root).as_posix(),headers,dict(data),labels


def resolve(text,labels):
    haystack=" "+word_key(text)+" "
    keys=[]
    for label,rows in labels.items():
        present=label in haystack if re.search("[一-鿿]",label) else " "+label+" " in haystack
        if present:keys.append((label,rows))
    if not keys:return [],None
    # Avoid treating a short label, e.g. an abbreviation, as a second disjoint label inside a longer one.
    keys=[(k,s) for k,s in keys if not any(k!=other and " "+k+" " in " "+other+" " for other,_ in keys)]
    if not keys:return [],None
    candidates=set.intersection(*(r for _,r in keys))
    return [k for k,_ in keys],next(iter(candidates)) if len(candidates)==1 else None


def blocks(md):
    header=None
    in_refs=False
    for n,line in enumerate(md.splitlines(),1):
        line=line.strip()
        if line.startswith("#"):
            in_refs=bool(re.search(r"reference|bibliograph|参考文献",line,re.I))
        if in_refs or not line or line.startswith(("#","<!--","![")):
            header=None
            continue
        if line.count("|")>=2:
            cells=[t.strip().strip("*`").strip() for t in line.strip("|").split("|")]
            if all(re.fullmatch(r":?-+:?",t) for t in cells):continue
            if header is None:header=cells
            elif len(cells)==len(header):yield n,line,header,cells
            continue
        header=None
        for sentence in re.split(r"(?<=[。！？；;])|(?<=[.!?])\s+",line):
            if re.search(r"\d",sentence):yield n,sentence,None,None


def discrepancies(claim,header,cells,source,row):
    warnings=[]
    if cells:
        for j,got in enumerate(cells):
            idx=header_match(j,header,source)
            if idx is None:continue
            expected=row[idx]
            if scalar(expected) is not None and scalar(got)!=scalar(expected):
                warnings.append(f"{header[j]}: draft {got!r}, source {expected!r}")
            if expected.casefold() in MISSING and scalar(got) is not None:
                warnings.append(f"{header[j]}: draft {got!r}, source missing")
    else:
        for m in PVALUE.finditer(normalized(claim.replace("*",""))):
            role=m.group("kind") or ""
            key=column_key(role+" P")
            choices=[(h,v) for h,v in zip(source,row) if column_key(h)==key]
            if not choices and not role:
                choices=[(h,v) for h,v in zip(source,row) if column_key(h) in ("adjusted p","raw p")]
            if not choices:continue
            has_values=[(h,v) for h,v in choices if scalar(v)]
            if has_values and not any(scalar(v)==scalar(m["measure"]) for h,v in has_values):
                warnings.append(m[0]+": compare "+", ".join(h+"="+v for h,v in has_values))
        # Absence from the uniquely matched row is a review cue, even if the value occurs elsewhere.
        raw_values=[scalar(v)[1] for v in row if scalar(v)]
        for m in re.finditer(r"(?<![\w.])[-+]?\d+\.\d+(?!\w)",normalized(claim)):
            if raw_values and scalar(m[0])[1] not in raw_values:
                warnings.append(f"{m[0]} is absent from this row. Check the sign, calculation or group.")
    return list(dict.fromkeys(warnings))


def audit(md,root,work):
    table_rows=[]
    flags=[]
    for file,source,data,labels in read_tables(root):
        for n,claim,header,cells in blocks(md):
            keys,line=resolve(claim,labels)
            if not keys:continue
            if line is None:
                table_rows.append([n,claim,file,""," / ".join(keys),"","ambiguous row; specify both group and endpoint"])
                continue
            row=data[line]
            warnings=discrepancies(claim,header,cells,source,row)
            fields=" | ".join(f"{h}={v}" for h,v in zip(source,row))
            status="; ".join(warnings) or "candidate source row; check meaning"
            table_rows.append([n,claim,file,line," / ".join(keys),fields,status])
            if warnings:flags.append(f"{file} row {line}, manuscript line {n}: {status}")
    path=Path(work)/"row_evidence.csv"
    with path.open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.writer(f)
        w.writerow(["manuscript_line","claim","source_file","csv_row","labels","source_fields","review"])
        w.writerows(table_rows)
    return flags,len(table_rows)
