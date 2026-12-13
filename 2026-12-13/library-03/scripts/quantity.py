"""Compute a signed difference or a ratio from explicitly selected original source fields."""
import argparse
import csv
from decimal import Decimal, Inexact, localcontext, DecimalException
import json
from pathlib import Path
import re
import unicodedata


def decimal_literal(raw):
    text = unicodedata.normalize("NFKC", str(raw)).strip().replace("−", "-")
    text = re.sub(r"\s*[×xX·]\s*10\s*\^?\s*([+-]?\s*\d+)\s*$",lambda m:"e"+m[1].replace(" ",""),text)
    if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?",text):
        raise ValueError(f"Field is not a single unambiguous decimal: {raw!r}")
    number = Decimal(text)
    if abs(number.as_tuple().exponent)>10000 or len(number.as_tuple().digits)>10000:
        raise ValueError("Printed value exceeds decimal work limits")
    return number


def unit_basis(label):
    u = unicodedata.normalize("NFKC", str(label)).strip().replace("µ", "μ")
    if not u:
        raise ValueError("The source unit is missing")
    if u in ("1","dimensionless","unitless"):
        return "1",0
    # No guesses for unsupported compound units: exact labels remain comparable.
    for base in ("mol","Pa","Hz","m","g","s","A","V","N","J","W","K"):
        if u==base:return base,0
        for prefix,exp in (("p",-12),("n",-9),("μ",-6),("u",-6),("m",-3),("c",-2),("k",3),("M",6),("G",9)):
            if u==prefix+base:return base,exp
    return u,0


def safe_file(root, name, allowed):
    if not isinstance(name,str) or Path(name).is_absolute():
        raise ValueError("Use the full input-relative source path")
    path=(root/name).resolve()
    if not path.is_relative_to(root) or (allowed is not None and path.relative_to(root).as_posix() not in allowed):
        raise ValueError("Source is outside the readable inventory")
    if not path.is_file():raise ValueError(f"Unreadable source file: {name}")
    return path


def json_pointer(doc, pointer):
    if not isinstance(pointer,str) or not pointer.startswith("/"):raise ValueError("Use a JSON Pointer beginning with /")
    for token in pointer[1:].split("/"):
        key=token.replace("~1","/").replace("~0","~")
        doc=doc[int(key)] if isinstance(doc,list) else doc[key]
    if isinstance(doc,(dict,list)) or doc is None:raise ValueError("Select one scalar source field")
    return str(doc)


def select_fields(root, spec, fields, allowed):
    """Use an exact record key rather than locating a number anywhere in the file."""
    name=spec['file']
    p=safe_file(root,name,allowed)
    if all(k.endswith('_pointer') for k in fields):
        doc=json.loads(p.read_text(encoding="utf-8-sig"),parse_float=str,parse_int=str)
        return {k:json_pointer(doc,spec[k]) for k in fields},{"file":name,"pointers":{k:spec[k] for k in fields}}
    delim=spec.get("delimiter", "\t" if p.suffix.lower()==".tsv" else ",")
    if not isinstance(delim,str) or len(delim)!=1:raise ValueError("Specify a one-character delimiter")
    conditions=spec.get("where")
    if not isinstance(conditions,dict) or not conditions:raise ValueError("Supply exact row key(s) under where")
    header=spec.get("header",True)
    with p.open(encoding="utf-8-sig",newline="") as f:
        reader=csv.reader(f,delimiter=delim)
        names=[v.strip() for v in next(reader,[])] if header else []
        def index(col):
            if not header:return int(col)
            if names.count(col)!=1:raise ValueError(f"Unresolved column {col!r} in {name}")
            return names.index(col)
        matches=[]
        keys=[(index(k),str(v).strip()) for k,v in conditions.items()]
        selected={k:index(spec[k]) for k in fields}
        if any(i<0 for i in [*(i for i,_ in keys),*selected.values()]):raise ValueError("Column indices start at zero")
        for row in reader:
            if all(i<len(row) and row[i].strip()==v for i,v in keys):
                matches.append(({k:row[i].strip() for k,i in selected.items()},reader.line_num))
    if len(matches)!=1:raise ValueError(f"{name}: record key {conditions} selected {len(matches)} rows")
    values,line=matches[0]
    return values,{"file":name,"line":line,"where":conditions,"columns":{k:spec[k] for k in fields}}


def operand(root,spec,allowed):
    suffix='_pointer' if 'value_pointer' in spec else '_field'
    fields=['value'+suffix,'unit'+suffix]
    if 'edition'+suffix in spec:fields.append('edition'+suffix)
    values,locator=select_fields(root,spec,fields,allowed)
    edition=values.get('edition'+suffix)
    edition_locator=locator if edition else None
    if 'edition_source' in spec:
        e=spec['edition_source']
        field='edition_pointer' if 'edition_pointer' in e else 'edition_field'
        values2,edition_locator=select_fields(root,e,[field],allowed)
        edition=values2[field]
    if 'expected_edition' in spec and edition!=spec['expected_edition']:
        raise ValueError(f"{spec['file']}: selected edition does not match the requested edition")
    token=values['value'+suffix];unit=values['unit'+suffix]
    value=decimal_literal(token);basis,power=unit_basis(unit)
    return value,basis,power,{"printed":token,"unit":unit,"locator":locator,"edition":edition,"edition_locator":edition_locator}


def compute(root,spec,allowed=None):
    root=Path(root).resolve()
    left,ld,lp,lrec=operand(root,spec['left'],allowed)
    right,rd,rp,rrec=operand(root,spec['right'],allowed)
    if ld!=rd:raise ValueError(f"Units cannot be reconciled: {lrec['unit']} and {rrec['unit']}")
    op=spec['operation']
    if op not in ('difference','ratio'):raise ValueError("Operation must be difference or ratio")
    if op=='ratio' and (ld in ('°C','°F','degC','degF','dB','dBm') or rd in ('°C','°F','degC','degF','dB','dBm')):
        raise ValueError("An offset or logarithmic unit requires an explicitly justified physical transformation before taking a ratio")
    if op=='ratio' and right.is_zero():raise ValueError("Ratio denominator is zero")
    unit=spec.get('output_unit',lrec['unit']) if op=='difference' else '1'
    if op=='ratio' and unit_basis(spec.get('output_unit','1'))[0]!='1':raise ValueError('A same-quantity ratio is dimensionless')
    ud,up=unit_basis(unit)
    if op=='difference' and ld!=ud:raise ValueError("Output unit is incompatible with the source units")
    digits=spec.get('ratio_precision',34)
    if type(digits) is not int or not 1<=digits<=1000:raise ValueError("ratio_precision must be 1..1000 significant digits")
    # Align the full coefficient spans before subtraction. Cancellation below
    # the leading significant digits must remain exact even for long raw fields.
    prec=max(left.adjusted()+lp,right.adjusted()+rp)-min(left.as_tuple().exponent+lp,right.as_tuple().exponent+rp)+4
    with localcontext() as ctx:
        ctx.prec=max(digits,prec,len(left.as_tuple().digits),len(right.as_tuple().digits))
        a=left.scaleb(lp);b=right.scaleb(rp)
        ctx.clear_flags()
        if op=='difference': value=(a-b).scaleb(-up)
        else:
            ctx.prec=digits
            value=a/b
        rounded=ctx.flags[Inexact]
    return {"id":spec['id'],"operation":"left minus right" if op=='difference' else "left divided by right",
            "left":lrec,"right":rrec,"result":str(value),"unit":unit,"precision":"rounded to "+str(digits)+" significant digits" if rounded else "exact for the printed operands"}


def bind_answer(root,answer,allowed):
    specs=answer.get('calculations') or []
    if not specs:return []
    results=[];issues=[];seen=set()
    for spec in specs:
        identifier=spec.get('id','') if isinstance(spec,dict) else ''
        if not isinstance(identifier,str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,39}',identifier) or identifier in seen:
            reason='Each calculation needs a distinct short identifier'
            results.append({'id':identifier,'status':'unresolved','reason':reason})
            issues.append(reason)
            continue
        seen.add(identifier)
        token='{{'+identifier+'}}'
        try:
            if token not in (answer.get('answer') or ''):
                raise ValueError(f"Place {token} in the answer where the derived value belongs")
            row=compute(root,spec,allowed)
        except (ValueError,KeyError,IndexError,OSError,TypeError,DecimalException) as exc:
            row={'id':identifier,'status':'unresolved','reason':str(exc),'result':'[unresolved]'}
            issues.append(f'{identifier}: {exc}')
        answer['answer']=(answer.get('answer') or '').replace(token,row['result'])
        for cl in answer.get('claims',[]):
            if isinstance(cl,dict) and isinstance(cl.get('text'),str):
                cl['text']=cl['text'].replace(token,row['result'])
        results.append(row)
    answer['calculations']=results
    if issues:answer['status']='partial'
    return issues


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input_directory',type=Path);parser.add_argument('calculation_json',type=Path)
    args=parser.parse_args()
    print(json.dumps(compute(args.input_directory,json.loads(args.calculation_json.read_text())),ensure_ascii=False,indent=2))
