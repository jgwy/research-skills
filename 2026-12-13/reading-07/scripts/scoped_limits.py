"""Locate compatible source limits without transferring a threshold between analytes or conditions."""
import re
from units import UnitError


def labels(row):
    candidates=[row.get('material_raw'),row.get('property_raw'),*row.get('context',{}).values()]
    return {str(v).strip().casefold() for v in candidates if v is not None and
            len(str(v).strip())>=2 and re.search(r'[^\d\s.]',str(v))}


def mentions(text,label):
    return bool(re.search(r'(?<!\w)'+re.escape(label)+r'(?!\w)',text.casefold()))


def collect(pages, pattern):
    results=[]
    for page,text in enumerate(pages,1):
        for sentence in re.split(r'[;\n]|(?<=[.!?])\s+(?=\D)',text):
            matches=list(pattern.finditer(sentence))
            for m in matches:
                lab=m.group(1).lower()
                kind='q' if 'q' in lab or 'quant' in lab else 'd'
                # Multiple stated limits in a single unsplit clause need explicit adjudication.
                results.append((kind,page,sentence.strip(),m,len(matches)>1))
    return results


def choose(entries, row, vocabulary, kind, output_unit, convert):
    own=labels(row);options=[]
    for k,page,clause,m,compound in entries:
        if k!=kind:continue
        tags={t for t in vocabulary if mentions(clause,t)}
        if tags-own:continue
        if compound:continue
        number=float(m.group(2).replace(',','.'))
        source_unit=(m.group(3) or '').strip()
        if not source_unit:continue
        try:value=convert(number,source_unit,output_unit)[0]
        except (UnitError,ValueError,TypeError,ArithmeticError):continue
        options.append((len(tags&own),value,page,clause))
    if not options:return None
    specificity=max(x[0] for x in options)
    best=[x for x in options if x[0]==specificity]
    if len({x[1] for x in best})!=1:return None
    if not specificity:
        all_k=[z for z in entries if z[0]==kind]
        global_wording=all(re.search(r'\b(?:all|every|each) (?:samples?|channels?|analytes?|runs?|measurements?)\b',x[3],re.I) for x in best)
        if len(all_k)!=1 and not global_wording:return None
    return best[0][1:]
