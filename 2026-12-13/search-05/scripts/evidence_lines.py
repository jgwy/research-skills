"""Recover the cited passage at its exact native location, with quantitative boundaries."""
from pathlib import Path
import re
import shutil
import subprocess


def clean(value):
    return ' '.join(value.split())


def physical_page(path, number, cache):
    key=(path,'pdf',number)
    if key not in cache:
        if not 0<number<=20000:return ''
        text=''
        if shutil.which('pdftotext'):
            try:
                text=subprocess.check_output(['pdftotext','-f',str(number),'-l',str(number),'-layout','-enc','UTF-8',
                    str(path),'-'],timeout=12,stderr=subprocess.DEVNULL).decode('utf-8','replace')
            except (subprocess.SubprocessError,OSError):pass
        if not text.strip():
            try:
                import fitz
                with fitz.open(str(path)) as pdf:text=pdf[number-1].get_text()
            except (ImportError,RuntimeError,ValueError,IndexError,AttributeError):pass
        cache[key]=text.rstrip('\f').splitlines()
    return cache[key]


def recover(directory,name,loc,cache):
    from source_scan import inside, source_rows, TEXT, STRUCTURED
    if not name or not isinstance(name,str):return '', 'unavailable source'
    path=inside(directory,name)
    if path is None or not path.is_file():return '', 'unavailable source'
    if not isinstance(loc,str):return '', 'unresolved locator'
    loc=loc.strip()
    suffix=path.suffix.lower()
    if suffix=='.pdf':
        m=re.fullmatch(r'(?:p(?:age)?\.?\s*|pdf\s+p(?:age)?\.?\s*)(\d+)(?:\s*[:,#]?\s*L(\d+)(?:\s*[-–]\s*L?(\d+))?)?',loc,re.I)
        if not m:return '', 'unsupported_format'
        page,first,last=m.groups()
        lines=physical_page(path,int(page),cache)
        if not lines or not clean(' '.join(lines)):return '', 'page unavailable or needs OCR'
        if first:
            a,b=int(first),int(last or first)
            if a<1 or b<a or b>len(lines):return '', 'invalid page line interval'
            lines=lines[a-1:b]
        return clean(' '.join(lines)), ''
    if suffix not in TEXT|STRUCTURED:return '', 'unsupported_format'
    if path not in cache:cache[path]=dict(source_rows(path))
    rows=cache[path]
    if suffix=='.json' and loc.startswith('$'):
        return (clean(rows[loc]),'') if loc in rows else ('','unresolved JSON property')
    m=re.fullmatch(r'L(\d+)(?:\s*[-–]\s*L?(\d+))?',loc,re.I)
    if m and suffix!='.json':
        first,last=int(m[1]),int(m[2] or m[1])
        if first<1 or last<first or last-first>2000 or f'L{last}' not in rows:return '','invalid line interval'
        return clean(' '.join(rows.get(f'L{i}','') for i in range(first,last+1))), ''
    return '', 'unsupported_format'


def occurrences(passage, quote):
    needle=clean(quote)
    if not needle:return []
    results=[]
    for m in re.finditer(re.escape(needle),passage):
        left,right=passage[:m.start()],passage[m.end():]
        warning=''
        if needle[0].isdigit():
            if re.search(r'(?:\d[.,]?|(?:[+−-]|[≤≥<>]=?|±)\s*)$',left) or re.search(r'(?:\d[Ee]|[×x]\s*10\s*\^?)\s*$',left):
                warning='numeric fragment omits sign, bound or magnitude'
        if needle[-1].isdigit() and re.match(r'(?:[0-9]|[.,][0-9]|[Ee][+−-]?\d|\s*[×x]\s*10(?:\^|[⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]))',right):
            warning='numeric fragment omits part of the measurement'
        results.append((m.start(),m.end(),warning))
    return results


def quote_match(directory,name,loc,quote,cache):
    if not isinstance(quote,str) or not clean(quote):return 'empty quotation'
    passage,error=recover(directory,name,loc,cache)
    if error:return error
    matches=occurrences(passage,quote)
    if any(not warn for _,_,warn in matches):return 'verified'
    return matches[0][2] if matches else 'quote missing at locator'


def excerpt(directory,name,loc,quote,cache):
    passage,error=recover(directory,name,loc,cache)
    if error:return dict(left='',hit='',right='',attention=error)
    marked=occurrences(passage,quote)
    if not marked:return dict(left=passage[:300],hit='',right='',attention='quote missing at locator')
    a,b,warning=next(((a,b,f) for a,b,f in marked if not f),marked[0])
    left=passage[max(a-120,0):a]
    if not warning and len(marked)>1:warning='repeated phrase, check the intended occurrence'
    if not warning and re.search(r"\b(?:never|without|not|no|neither|unable to|failed to)\s+(?:\w+\s+){0,2}$",left,re.I):
        warning='nearby negation, read the complete sentence'
    return dict(left=left,hit=passage[a:b],right=passage[b:b+130],attention=warning)
